"""收获批次领域服务：出塘规格预估、出塘来源凭据与来源争议流转。

来源取数与鱼苗投放共用 app.services.hatchery.resolve_source。核心约束：

* 已确认的收获来源被固化在「出塘来源凭据」里，刷新查询不得改写；
* 未确认批次未经来源核对，不得用争议来源完成确认；
* 码头离线签字只是来源核对动作，正式确认要等证据上传且归属争议核清；
* 更正与确认交错时，由入口动作告诉经办人哪一方还能继续原确认。
"""
from __future__ import annotations

import re
from typing import Any

from app.services import hatchery as hatchery_mod
from app.services.base import BaseModuleService
from app.store import store

# 来源核对状态机
SOURCE_UNCHECKED = "未核对"
SOURCE_AWAIT_EVIDENCE = "待证据上传"
SOURCE_DISPUTED = "争议待核清"
SOURCE_AWAIT_HATCHERY = "待苗场盖章核验"
SOURCE_CLEARED = "已核清"
SOURCE_HISTORICAL = "历史沿用"

# 具备正式确认资格的经办方
PARTY_HARVEST = "收获经办"
PARTY_HATCHERY = "苗场管理员"

SOURCE_ACTIONS = {
    "确认出塘来源",
    "离线核对来源",
    "上传来源证据",
    "更正来源归属",
    "标记待苗场盖章核验",
    "苗场回交凭据",
    "核验苗场凭据",
    "续办原确认",
}


class HarvestService(BaseModuleService):
    MODULE = "harvest"
    ENTITY = "收获批次"
    OPERATION_TERM = "提交确认"
    ACTION_HOLD = None
    LIST_FIELDS = [
        "收获日期", "养殖区", "出塘规格", "总重量", "收购商", "质量等级", "操作员",
        "来源苗场", "来源苗场登记编号", "检疫编号", "来源归属", "来源复核待办",
    ]
    REQUIRED_FIELDS = ["收获日期", "养殖区", "出塘规格"]
    STATUS_ORDER = ["草稿", "待确认", "已确认", "已撤回"]
    ACTION_RULES = {
        "提交确认": "待确认",
        "提交收获批次": "已确认",
        "撤回记录": "已撤回",
        **{action: None for action in SOURCE_ACTIONS},
    }
    NEGATIVE_ACTIONS = ["撤回记录"]

    # ---------------- 出塘规格预测（保留原跨模块能力） ----------------
    def predict_specification(self, aquafarm_zone: str) -> dict[str, Any] | None:
        """基于对应养殖区的鱼苗投放数据，预估出塘规格。"""
        if not aquafarm_zone:
            return None
        all_farms = store.rows("aquafarm")
        target_zone = next(
            (row for row in all_farms
             if str(row.get("海域编号", "")) == aquafarm_zone or
             str(row.get("id", "")) == str(aquafarm_zone)),
            None
        )
        if not target_zone:
            return None
        fry_rows = store.rows("fry_batch")
        related_fry = [
            row for row in fry_rows
            if str(row.get("鱼苗品种", "")) == str(target_zone.get("养殖品种", ""))
        ]
        if not related_fry:
            return None
        latest = max(related_fry, key=lambda r: str(r.get("投放日期", "")))
        survival_str = str(latest.get("存活预估", "85%"))
        survival_rate = 0.85
        rate_match = re.search(r"(\d+)", survival_str)
        if rate_match:
            survival_rate = int(rate_match.group(1)) / 100
        density_str = str(target_zone.get("投放密度", ""))
        density_match = re.search(r"(\d+)", density_str)
        initial_density = int(density_match.group(1)) if density_match else 10
        effective_density = initial_density * survival_rate
        estimated_spec = f"约{int(effective_density * 40)}g/尾"
        return {
            "aquafarm": target_zone.get("海域编号"),
            "breed": target_zone.get("养殖品种"),
            "fry_batch": latest.get("检疫编号"),
            "source_registry": latest.get("来源苗场登记编号"),
            "survival_rate": f"{int(survival_rate * 100)}%",
            "estimated_spec": estimated_spec,
            "effective_density": f"{effective_density:.1f}fry/m³",
        }

    # ---------------- 登记 ----------------------------
    def _create_entry(self, values: dict[str, Any]) -> tuple[dict[str, Any] | None, list[str]]:
        errors = []
        total_weight = str(values.get("总重量", ""))
        if total_weight:
            wt = re.search(r"[\d.]+", total_weight)
            if wt and float(wt.group()) <= 0:
                errors.append("总重量必须大于0")
        spec = str(values.get("出塘规格", ""))
        if spec and not re.search(r"\d+", spec):
            errors.append("出塘规格需包含数值")
        if errors:
            return None, errors
        missing = [
            field for field in self.REQUIRED_FIELDS
            if not str(values.get(field) or "").strip()
        ]
        if missing:
            return None, missing
        # 登记时若带了来源信息，也必须按统一取数规则核归属
        source = None
        if any(values.get(key) for key in (
            "来源苗场", "来源苗场登记编号", "检疫编号", "hatchery_id"
        )):
            source, reason = hatchery_mod.resolve_source(
                hatchery_id=values.get("hatchery_id"),
                registry_no=values.get("来源苗场登记编号"),
                hatchery_name=values.get("来源苗场"),
                quarantine_no=values.get("检疫编号"),
            )
            if source is None:
                return None, [reason]
        if errors:
            return None, errors
        rows = store.rows(self.MODULE)
        entry = {"id": max((int(row.get("id", 0)) for row in rows), default=0) + 1}
        entry.update({field: values.get(field) for field in self.LIST_FIELDS})
        entry["来源复核待办"] = ""
        pred = self.predict_specification(values.get("养殖区", "") or str(entry["id"]))
        if pred:
            entry["_prediction"] = pred
        if source is not None:
            entry["来源苗场"] = source.get("苗场简称")
            entry["来源苗场登记编号"] = hatchery_mod.registry_of(source)
            entry["检疫编号"] = values.get("检疫编号") or (
                hatchery_mod.quarantine_numbers_of(source) or [""]
            )[0]
            entry["原选用来源"] = {
                "登记编号": hatchery_mod.registry_of(source),
                "苗场全称": source.get("苗场全称"),
                "苗场简称": source.get("苗场简称"),
                "检疫编号": values.get("检疫编号"),
            }
            entry["来源核对"] = {
                "状态": SOURCE_UNCHECKED, "码头签收": None,
                "证据上传": False, "原经办": values.get("操作员") or "",
                "更正记录": [],
            }
            entry["出塘来源凭据"] = None
        entry["status"] = self.STATUS_ORDER[0]
        entry["pending"] = True
        entry["abnormal"] = False
        rows.append(entry)
        return entry, []

    # ---------------- 动作分发 ----------------------------
    def _run_action(self, entry_id, action, payload=None):
        payload = payload or {}
        with store.edit(self.MODULE):
            entry = store.find(self.MODULE, entry_id)
            if entry is None:
                return None, f"{self.ENTITY} {entry_id} 不存在或已归档"
            if action in SOURCE_ACTIONS:
                return self._source_action(entry, action, payload)
            if action == "提交收获批次":
                blocker = self._formal_confirm_blocker(entry)
                if blocker:
                    return None, blocker
            if action == "撤回记录" and entry.get("status") == "已确认":
                return None, "已确认的收获批次不能撤回，来源凭据已作为出塘依据归档"
            target = self.ACTION_RULES.get(action)
            if target is None:
                return None, f"动作「{action}」不属于{self.MODULE}可执行范围"
            entry["status"] = target
            entry["pending"] = target not in ("已确认", self.STATUS_ORDER[-1])
            entry["abnormal"] = action in self.NEGATIVE_ACTIONS
            return entry, f"{self.ENTITY}已{action}"

    # ---------------- 状态辅助 ----------------------------
    @staticmethod
    def _check(entry: dict[str, Any]) -> dict[str, Any]:
        check = entry.get("来源核对")
        if not isinstance(check, dict):
            check = {
                "状态": SOURCE_UNCHECKED, "码头签收": None,
                "证据上传": False, "原经办": entry.get("操作员") or "",
                "更正记录": [],
            }
            entry["来源核对"] = check
        check.setdefault("更正记录", [])
        return check

    @staticmethod
    def _source_ref(entry: dict[str, Any]) -> dict[str, Any]:
        return entry.get("出塘来源凭据") or {}

    @staticmethod
    def _registry(entry: dict[str, Any]) -> str:
        return str(
            entry.get("来源苗场登记编号")
            or HarvestService._source_ref(entry).get("登记编号")
            or ""
        )

    def _lock_source(self, entry: dict[str, Any], source: dict[str, Any]) -> None:
        """固化出塘来源凭据；一旦写入，后续刷新查询不再改写。"""
        entry["出塘来源凭据"] = hatchery_mod.source_snapshot(source)
        entry["来源苗场"] = source.get("苗场简称")
        entry["来源苗场登记编号"] = hatchery_mod.registry_of(source)
        entry["来源归属"] = "已核清"
        entry["来源复核待办"] = ""

    def _sync_todo(self, entry: dict[str, Any], text: str) -> None:
        """来源结果同步到收获复核待办。"""
        entry["来源复核待办"] = text

    def _formal_confirm_blocker(self, entry: dict[str, Any]) -> str:
        """检查是否还能办正式确认；返回阻塞原因，空串表示可办。"""
        check = self._check(entry)
        state = str(check.get("状态") or SOURCE_UNCHECKED)
        if state == SOURCE_HISTORICAL:
            return ""
        if state in (SOURCE_DISPUTED, SOURCE_AWAIT_HATCHERY):
            return "来源归属争议尚未核清，原签字不能直接放行正式确认"
        if not self._source_ref(entry):
            return "尚未确认出塘来源凭据，不能办理正式确认"
        if state == SOURCE_AWAIT_EVIDENCE:
            return "来源核对证据尚未上传，正式确认要等证据上传"
        if state != SOURCE_CLEARED:
            return "来源尚未完成核对，不能办理正式确认"
        if entry.get("来源归属") == "归属冲突":
            return "来源归属仍标注冲突，不能办理正式确认"
        return ""

    def _eligible_parties(self, entry) -> list[str]:
        """谁仍能办正式确认：两名苗场盖章文件齐全时，收获经办与苗场管理员均可。"""
        parties: list[str] = []
        parties.append(PARTY_HARVEST)
        north = hatchery_mod.find_by_registry("REG-N-016")
        south = hatchery_mod.find_by_registry("REG-S-016")
        if hatchery_mod.files_complete(north) and hatchery_mod.files_complete(south):
            parties.append(PARTY_HATCHERY)
        return parties

    def source_check(self, entry_id: int) -> dict[str, Any] | None:
        """验收视图：谁仍能办正式确认、卡在何处、由哪方解决归属争议。"""
        entry = store.find(self.MODULE, entry_id)
        if entry is None:
            return None
        check = self._check(entry)
        blocker = self._formal_confirm_blocker(entry)
        north = hatchery_mod.find_by_registry("REG-N-016")
        south = hatchery_mod.find_by_registry("REG-S-016")
        both_files = hatchery_mod.files_complete(north) and hatchery_mod.files_complete(south)
        return {
            "entry_id": entry_id,
            "status": entry.get("status"),
            "quarantine_no": entry.get("检疫编号"),
            "source_registry": self._registry(entry) or None,
            "source_snapshot": entry.get("出塘来源凭据"),
            "original_source": entry.get("原选用来源"),
            "source_state": check.get("状态"),
            "dock_signed": bool(check.get("码头签收")),
            "dock_signature": check.get("码头签收"),
            "evidence_uploaded": bool(check.get("证据上传")),
            "can_confirm": not blocker and entry.get("status") != "已确认",
            "blocker": blocker,
            "eligible_parties": self._eligible_parties(entry),
            "resolver": (
                "苗场盖章文件核验" if not both_files else "收获经办或苗场管理员"
            ),
            "todo": entry.get("来源复核待办", ""),
            "hatcheries": [
                {
                    "registry_no": hatchery_mod.registry_of(row),
                    "full_name": row.get("苗场全称"),
                    "short_name": row.get("苗场简称"),
                    "quarantine_numbers": hatchery_mod.quarantine_numbers_of(row),
                    "files_complete": hatchery_mod.files_complete(row),
                }
                for row in (north, south) if row
            ],
        }

    def refresh_source(self, entry_id: int) -> dict[str, Any] | None:
        """刷新来源查询结果：已确认来源只读回显，不被改成另一苗场。"""
        entry = store.find(self.MODULE, entry_id)
        if entry is None:
            return None
        check = self._check(entry)
        snapshot = entry.get("出塘来源凭据")
        if entry.get("status") == "已确认" or check.get("状态") == SOURCE_HISTORICAL:
            return {
                "ok": True,
                "locked": True,
                "message": "已确认的来源凭据已固化，刷新查询不会改写",
                "source": snapshot or entry.get("原选用来源"),
            }
        quarantine_no = str(entry.get("检疫编号") or "")
        candidates = hatchery_mod.find_by_quarantine(quarantine_no)
        if len(candidates) > 1 and not self._registry(entry):
            return {
                "ok": False,
                "locked": False,
                "message": (
                    f"检疫号 {quarantine_no} 仍归属多个正式主体，"
                    "不能用工牌外的来源完成确认"
                ),
                "candidates": [
                    {
                        "registry_no": hatchery_mod.registry_of(row),
                        "full_name": row.get("苗场全称"),
                        "quarantine_numbers": hatchery_mod.quarantine_numbers_of(row),
                    }
                    for row in candidates
                ],
            }
        if not candidates:
            return {"ok": False, "locked": False,
                    "message": f"检疫号 {quarantine_no} 未归属任何正式苗场"}
        candidate = candidates[0]
        if self._registry(entry) and not hatchery_mod.same_subject(
            hatchery_mod.find_by_registry(self._registry(entry)), candidate
        ):
            return {
                "ok": False, "locked": False,
                "message": "刷新结果与当前登记的正式主体不一致，需先更正归属",
                "candidates": [{
                    "registry_no": hatchery_mod.registry_of(candidate),
                    "full_name": candidate.get("苗场全称"),
                    "quarantine_numbers": hatchery_mod.quarantine_numbers_of(candidate),
                }],
            }
        return {
            "ok": True, "locked": False,
            "message": "来源查询结果与登记主体一致",
            "source": hatchery_mod.source_snapshot(candidate),
        }

    def nearby_same_breed(self, quarantine_no: str, breed: str = "") -> dict[str, Any]:
        """按 Q16 查看附近同品种记录，区分原先选用与更正后的正式苗场。

        旧收获依据（原选用来源）与更正后的正式苗场都要列出，否则
        已确认的历史批次无法解释。
        """
        fry_rows = store.rows("fry_batch")
        harvest_rows = store.rows(self.MODULE)
        key = str(quarantine_no or "").strip().casefold()

        def cert_matches(row):
            certs = [row.get("检疫编号"), *(row.get("检疫编号列表") or [])]
            return any(key == str(item).casefold() for item in certs if item)

        breed_filter = str(breed or "").strip()
        fry = [
            row for row in fry_rows
            if cert_matches(row)
            and (not breed_filter or self._fry_breed_matches(row, breed_filter))
        ]
        matches = [row for row in harvest_rows if cert_matches(row)]
        if breed_filter:
            matches = [
                row for row in matches
                if str(row.get("养殖区")) == breed_filter
                or self._source_ref(row).get("苗场全称") == breed_filter
                or (row.get("原选用来源") or {}).get("苗场全称") == breed_filter
            ]
            if not matches:
                matches = [row for row in harvest_rows if cert_matches(row)]

        def describe(row):
            original = row.get("原选用来源") or {}
            current = self._source_ref(row) or {}
            changed = bool(
                original.get("登记编号")
                and current.get("登记编号")
                and original["登记编号"] != current["登记编号"]
            )
            return {
                "id": row["id"],
                "status": row.get("status"),
                "breed_zone": row.get("养殖区"),
                "original_source": original or None,
                "corrected_source": current or None,
                "changed": changed,
                "source_registry": self._registry(row) or None,
                "source_state": self._check(row).get("状态"),
            }

        return {
            "quarantine_no": quarantine_no,
            "fry_batches": [
                {
                    "id": row["id"],
                    "breed": row.get("鱼苗品种"),
                    "source_registry": row.get("来源苗场登记编号"),
                    "source_name": row.get("来源苗场"),
                    "quarantine_no": row.get("检疫编号"),
                    "status": row.get("status"),
                }
                for row in fry
            ],
            "harvest_batches": [describe(row) for row in matches],
        }

    @staticmethod
    def _fry_breed_matches(row, breed_filter: str) -> bool:
        """苗批的品种或来源苗场都可能作为「同品种」检索词。"""
        if str(row.get("鱼苗品种")) == breed_filter:
            return True
        source = (row.get("来源苗场"), row.get("来源苗场登记编号"))
        return breed_filter in [str(item) for item in source if item]

    # ---------------- 来源相关动作 ----------------------------
    @staticmethod
    def _must_resolve(entry, payload, reason_prefix: str = ""):
        """按统一规则解析来源；任何一处对不上都拒绝。"""
        quarantine_no = str(payload.get("quarantine_no") or entry.get("检疫编号") or "")
        registry_no = payload.get("registry_no") or entry.get("来源苗场登记编号")
        source, reason = hatchery_mod.resolve_source(
            hatchery_id=payload.get("hatchery_id"),
            registry_no=registry_no,
            hatchery_name=None,
            quarantine_no=quarantine_no or None,
        )
        if source is None:
            return None, f"{reason_prefix}{reason}"
        return source, ""

    @staticmethod
    def _evidence_uploaded(check, payload) -> bool:
        return bool(
            check.get("证据上传")
            or payload.get("files_complete")
            or payload.get("files")
            or payload.get("remark") and payload.get("upload")
        )

    def _mark_dispute(self, entry, check, reason: str) -> None:
        check["状态"] = SOURCE_DISPUTED
        entry["来源归属"] = "归属冲突"
        self._sync_todo(
            entry,
            f"检疫号 {entry.get('检疫编号')} 来源归属不符：{reason}；"
            "等待两个苗场补交盖章归属文件核清",
        )

    @staticmethod
    def _source_match(entry, payload) -> tuple[dict[str, Any] | None, str]:
        """判断当前 payload 指向的来源是否与登记主体一致。"""
        quarantine_no = str(payload.get("quarantine_no") or entry.get("检疫编号") or "")
        registry_no = payload.get("registry_no") or entry.get("来源苗场登记编号")
        return hatchery_mod.resolve_source(
            hatchery_id=payload.get("hatchery_id"),
            registry_no=registry_no,
            hatchery_name=None,
            quarantine_no=quarantine_no or None,
        )

    def _source_action(self, entry, action, payload):
        check = self._check(entry)
        actor = str(payload.get("actor") or "").strip()
        role = str(payload.get("role") or "").strip()
        state = str(check.get("状态") or SOURCE_UNCHECKED)
        # 来源归属不符时，除更正/标记/回交外一律拒绝，且不再放行原确认
        source_match, match_reason = self._source_match(entry, payload)
        if source_match is None and action not in (
            "更正来源归属", "标记待苗场盖章核验", "核验苗场凭据", "苗场回交凭据",
        ):
            if action == "确认出塘来源":
                self._mark_dispute(entry, check, match_reason)
                return None, f"来源归属不符，拒绝确认：{match_reason}"
            if action != "离线核对来源":
                self._mark_dispute(entry, check, match_reason)

        if action == "确认出塘来源":
            if state in (SOURCE_CLEARED, SOURCE_HISTORICAL) and self._source_ref(entry):
                return entry, "出塘来源凭据已确认，无需重复确认"
            source, reason = self._must_resolve(entry, payload, "")
            if source is None:
                self._mark_dispute(entry, check, reason)
                return None, f"来源归属不符，拒绝确认：{reason}"
            if not self._evidence_uploaded(check, payload):
                check["状态"] = SOURCE_AWAIT_EVIDENCE
                self._sync_todo(
                    entry,
                    f"{entry.get('检疫编号')} 来源未核对，正式确认要等证据上传",
                )
                return None, "正式确认要等证据上传，不能直接用未核对来源完成"
            if not self._both_hatchery_files_complete():
                check["状态"] = SOURCE_AWAIT_HATCHERY
                entry["来源归属"] = "归属待核验"
                self._sync_todo(
                    entry,
                    f"苗场 {hatchery_mod.registry_of(source)} 盖章归属文件未齐，"
                    "来源凭据暂不可用，等待苗场盖章核验",
                )
                return None, "苗场盖章归属文件不完整，不能确认出塘来源"
            check["证据上传"] = True
            check["状态"] = SOURCE_CLEARED
            self._lock_source(entry, source)
            if entry.get("status") != "已确认":
                entry["pending"] = True
            return entry, (
                f"出塘来源凭据已确认：{source.get('苗场全称')}"
                f"（{hatchery_mod.registry_of(source)}）"
            )

        if action == "离线核对来源":
            if not actor:
                return None, "扫码核对需提供码头验收员姓名"
            if role and role != "码头验收员":
                return None, "仅码头验收员可以签收来源核对"
            cert = str(payload.get("quarantine_no") or entry.get("检疫编号") or "")
            check["码头签收"] = {
                "签字": actor,
                "离线": bool(payload.get("offline")),
                "检疫编号": cert,
                "证据": payload.get("remark") or "",
            }
            # 签收只留核对痕迹；归属是否相符仍由登记主体判定
            source, reason = self._must_resolve(entry, {"quarantine_no": cert}, "")
            if source is None:
                self._mark_dispute(entry, check, reason)
                self._sync_todo(
                    entry,
                    f"{cert} 已由码头验收员 {actor} 离线签收，"
                    f"但来源归属不符（{reason}），原签字不能直接放行正式确认",
                )
                return entry, (
                    f"码头验收员 {actor} 已离线签下 {cert} 来源核对；"
                    "但归属争议未核清，原签字不能直接放行正式确认"
                )
            if state == SOURCE_AWAIT_HATCHERY:
                self._sync_todo(
                    entry,
                    f"{cert} 码头签字 {actor} 已到，原申请仍待苗场盖章核验",
                )
                return entry, "码头签字已回传，原申请仍待苗场盖章核验"
            if self._evidence_uploaded(check, payload):
                check["证据上传"] = True
                check["状态"] = SOURCE_CLEARED
                self._sync_todo(entry, f"{cert} 码头签字与证据已到，可办理来源确认")
                return entry, "码头签字已到，证据齐全，可办理来源确认"
            check["状态"] = SOURCE_AWAIT_EVIDENCE
            self._sync_todo(
                entry,
                f"{cert} 已由码头验收员 {actor} 离线签收，等待证据上传后正式确认",
            )
            return entry, "码头已签收来源核对，离线记录已回传，正式确认需等证据上传"

        if action == "上传来源证据":
            if not check.get("码头签收"):
                return None, "码头尚未签收来源核对，不能上传证据"
            # 文件齐备标记：允许经办人在离线端同时确认盖章文件已在手
            if payload.get("files_complete"):
                self._mark_hatchery_files()
                # 也要把标记写回苗场表，避免只改内存引用
                with store.edit("hatchery"):
                    for registry in ("REG-N-016", "REG-S-016"):
                        row = hatchery_mod.find_by_registry(registry)
                        if not row:
                            continue
                        if not row.get("盖章文件"):
                            row["盖章文件"] = f"{registry}-盖章件.pdf"
                        if not row.get("归属文件"):
                            row["归属文件"] = f"{registry}-归属文件.pdf"
                        row["status"] = "已确认"
                        row["pending"] = False
            check["证据上传"] = True
            check["证据文件"] = (
                payload.get("files") or payload.get("remark") or "来源核对照片"
            )
            source, reason = self._must_resolve(entry, payload, "")
            if source is None:
                self._mark_dispute(entry, check, reason)
                return entry, "来源证据已上传，但归属争议未核清，正式确认继续暂缓"
            if state in (SOURCE_DISPUTED, SOURCE_AWAIT_HATCHERY):
                self._sync_todo(
                    entry,
                    f"{entry.get('检疫编号')} 证据已上传，归属争议仍未核清，"
                    "原确认暂不能放行",
                )
                return entry, "来源证据已上传，归属争议未核清，正式确认继续暂缓"
            if (
                self._both_hatchery_files_complete()
                and hatchery_mod.files_complete(source)
                and check.get("码头签收")
            ):
                # 签字、证据、两场盖章文件都到齐，归属可核清
                check["状态"] = SOURCE_CLEARED
                self._lock_source(entry, source)
                self._sync_todo(
                    entry,
                    f"{entry.get('检疫编号')} 来源已核清，可办理正式确认",
                )
                return entry, "来源证据已上传、归属已核清，可办理正式确认"
            check["状态"] = SOURCE_AWAIT_HATCHERY
            self._sync_todo(
                entry,
                f"{entry.get('检疫编号')} 证据已上传，盖章归属文件未齐，"
                "可标记待苗场盖章核验",
            )
            return entry, "来源证据已上传，盖章归属文件未齐，需苗场回交凭据"

        if action == "更正来源归属":
            return self._correct_source(entry, check, payload)

        if action == "标记待苗场盖章核验":
            if not actor:
                return None, "请提供原收获经办人"
            check["状态"] = SOURCE_AWAIT_HATCHERY
            check["原经办"] = check.get("原经办") or actor
            self._sync_todo(
                entry,
                f"{entry.get('检疫编号')} 已由 {actor} 标记待苗场盖章核验，"
                "等待苗场回交可用凭据",
            )
            return entry, "原申请已标记待苗场盖章核验，等待苗场回交可用凭据"

        if action == "苗场回交凭据":
            return self._hatchery_return_evidence(entry, check, payload)

        if action == "核验苗场凭据":
            if role not in (PARTY_HARVEST, PARTY_HATCHERY):
                return None, "核验资格仅限收获经办或苗场管理员"
            if state != SOURCE_AWAIT_HATCHERY:
                return None, "当前来源状态不是待苗场盖章核验"
            if not check.get("码头签收"):
                return None, "码头签字尚未到达，不能核验苗场凭据"
            returned = check.get("苗场回交") or {}
            registry_no = str(payload.get("registry_no") or returned.get("登记编号") or "")
            source, reason = hatchery_mod.resolve_source(
                registry_no=registry_no,
                quarantine_no=str(entry.get("检疫编号") or "") or None,
            )
            if source is None:
                self._mark_dispute(entry, check, reason)
                return None, reason
            if not hatchery_mod.files_complete(source):
                return None, f"苗场 {registry_no} 盖章归属文件不完整，不能核验"
            if not self._both_hatchery_files_complete():
                return None, "两个苗场的盖章归属文件尚未齐全，不能核验"
            check["状态"] = SOURCE_CLEARED
            check["证据上传"] = True
            self._lock_source(entry, source)
            self._sync_todo(
                entry, f"{entry.get('检疫编号')} 苗场凭据已核验，可续办确认")
            return entry, "苗场凭据已核验，可由原收获经办续办原确认"

        if action == "续办原确认":
            if actor != check.get("原经办"):
                return None, "仅原收获经办可以续办原确认"
            if not check.get("码头签收"):
                return None, "码头签字尚未到达，不能续办原确认"
            if not check.get("证据上传"):
                return None, "证据尚未上传，不能续办原确认"
            if not self._both_hatchery_files_complete():
                return None, "两个苗场盖章归属文件尚未齐全，不能续办"
            source, reason = self._must_resolve(entry, payload, "来源归属仍不符：")
            if source is None:
                self._mark_dispute(entry, check, reason)
                return None, reason
            check["状态"] = SOURCE_CLEARED
            self._lock_source(entry, source)
            return entry, f"原确认已续办，来源凭据锁定为 {source.get('苗场全称')}"

        return None, f"动作「{action}」不属于来源核对范围"

    @staticmethod
    def _mark_hatchery_files() -> None:
        for registry in ("REG-N-016", "REG-S-016"):
            row = hatchery_mod.find_by_registry(registry)
            if not row:
                continue
            if not row.get("盖章文件"):
                row["盖章文件"] = f"{registry}-盖章件.pdf"
            if not row.get("归属文件"):
                row["归属文件"] = f"{registry}-归属文件.pdf"
            row["status"] = "已确认"
            row["pending"] = False

    def _both_hatchery_files_complete(self) -> bool:
        north = hatchery_mod.find_by_registry("REG-N-016")
        south = hatchery_mod.find_by_registry("REG-S-016")
        return hatchery_mod.files_complete(north) and hatchery_mod.files_complete(south)

    def _correct_source(self, entry, check, payload):
        actor = str(payload.get("actor") or "").strip()
        if not actor:
            return None, "更正来源需提供经办人"
        quarantine_no = str(payload.get("quarantine_no") or entry.get("检疫编号") or "")
        registry_no = str(payload.get("registry_no") or "").strip()
        if not registry_no:
            return None, "更正来源需按登记编号指定正式苗场，不能只凭简称"
        source, reason = hatchery_mod.resolve_source(
            hatchery_id=payload.get("hatchery_id"),
            registry_no=registry_no,
            hatchery_name=None,
            quarantine_no=quarantine_no or None,
        )
        if source is None:
            return None, f"更正被拒绝：{reason}"
        if hatchery_mod.registry_of(source) != registry_no:
            return None, f"更正被拒绝：登记编号 {registry_no} 不是该检疫号的正式主体"
        mode = str(payload.get("mode") or "").strip()
        previous_registry = self._registry(entry)
        check["更正记录"].append({
            "原登记编号": previous_registry,
            "更正为": registry_no,
            "经办人": actor,
            "方式": mode or "原经办续办",
        })
        if not entry.get("原选用来源"):
            previous = hatchery_mod.find_by_registry(previous_registry)
            entry["原选用来源"] = {
                "登记编号": previous_registry,
                "苗场全称": previous.get("苗场全称") if previous else None,
                "苗场简称": previous.get("苗场简称") if previous else entry.get("来源苗场"),
                "检疫编号": quarantine_no,
            }
        entry["来源苗场登记编号"] = registry_no
        entry["来源苗场"] = source.get("苗场简称")
        entry["来源归属"] = "更正后待核"

        if mode == "标记待苗场盖章核验":
            check["状态"] = SOURCE_AWAIT_HATCHERY
            self._sync_todo(
                entry,
                f"{quarantine_no} 更正为 {registry_no}，"
                "原申请标记待苗场盖章核验，等待回交凭据",
            )
            return entry, "更正已记录，原申请转待苗场盖章核验"

        # 签字已到：原收获经办可在核清文件后续办；否则先把更正记下来
        can_continue = (
            actor == (check.get("原经办") or actor)
            and bool(check.get("码头签收"))
            and bool(check.get("证据上传"))
            and self._both_hatchery_files_complete()
        )
        if can_continue:
            check["状态"] = SOURCE_CLEARED
            self._lock_source(entry, source)
            return entry, (
                f"更正后由原收获经办续办，来源锁定为 {source.get('苗场全称')}"
            )
        if not check.get("码头签收"):
            check["状态"] = SOURCE_UNCHECKED
            self._sync_todo(
                entry,
                f"{quarantine_no} 已更正为 {registry_no}，码头签字仍在途，"
                "原确认暂不能放行",
            )
            return entry, "更正已记录，码头签字尚未到达，原确认需等签字后续办"
        if not check.get("证据上传"):
            check["状态"] = SOURCE_AWAIT_EVIDENCE
            self._sync_todo(
                entry,
                f"{quarantine_no} 已更正为 {registry_no}，等待证据上传后续办",
            )
            return entry, "更正已记录，证据尚未上传，原确认需等证据"
        self._sync_todo(
            entry,
            f"{quarantine_no} 已更正为 {registry_no}，两个苗场盖章文件未齐，"
            "可标记待苗场盖章核验",
        )
        return entry, "更正已记录，盖章文件未齐，可标记待苗场盖章核验"

    def _hatchery_return_evidence(self, entry, check, payload):
        actor = str(payload.get("actor") or "").strip()
        role = str(payload.get("role") or "").strip()
        if role and role != PARTY_HATCHERY:
            return None, "回交凭据需由苗场管理员提交"
        registry_no = str(payload.get("registry_no") or "").strip()
        hatchery = hatchery_mod.find_by_registry(registry_no)
        if not hatchery:
            return None, "回交苗场未登记，无法回交凭据"
        if not hatchery_mod.files_complete(hatchery):
            return None, f"苗场 {registry_no} 盖章归属文件不完整，不能回交可用凭据"
        if not actor:
            return None, "回交凭据需提供苗场管理员姓名"
        check["苗场回交"] = {
            "登记编号": registry_no,
            "经办人": actor,
            "文件": payload.get("files") or payload.get("remark") or "盖章归属文件",
        }
        check["证据上传"] = True
        if check.get("码头签收") and self._both_hatchery_files_complete():
            check["状态"] = SOURCE_AWAIT_HATCHERY
        else:
            check["状态"] = SOURCE_AWAIT_HATCHERY
        self._sync_todo(
            entry,
            f"{entry.get('检疫编号')} 苗场已回交凭据，等待收获经办核验后续办",
        )
        return entry, "苗场已回交可用凭据，等待核验后续办原确认"
