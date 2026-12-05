"""鱼苗来源苗场登记与出塘来源凭据：鱼苗投放和收获批次共用同一份取数规则。

苗场以「正式登记主体」为准，不用简称做主键：南北两个苗场的简称都叫
「海蓝」，但登记编号不同（REG-N-016 / REG-S-016）。按简称检索时两条
记录必须并列返回，不得把检疫号合并成一条。
"""
from __future__ import annotations

import re
from typing import Any

from app.store import store

MODULE = "hatchery"

# 苗场登记与文件核验的合法状态
HATCHERY_STATUS_ORDER = ["草稿", "待核验", "已确认", "已撤回"]
FILES_COMPLETE_STATUS = "已确认"


def rows() -> list[dict[str, Any]]:
    """读取苗场登记；运行时补充历史苗场，避免旧库缺行。"""
    seed_rows = store.rows(MODULE)
    if not seed_rows:
        seed_rows.extend(default_hatcheries())
    return seed_rows


def default_hatcheries() -> list[dict[str, Any]]:
    return []


def find_by_id(hatchery_id: int | str | None) -> dict[str, Any] | None:
    if hatchery_id in (None, ""):
        return None
    return next(
        (row for row in rows() if str(row.get("id")) == str(hatchery_id)),
        None,
    )


def find_by_registry(registry_no: str | None) -> dict[str, Any] | None:
    if not registry_no:
        return None
    key = str(registry_no).strip().casefold()
    return next(
        (row for row in rows() if str(row.get("登记编号", "")).casefold() == key),
        None,
    )


def find_by_full_name(name: str | None) -> list[dict[str, Any]]:
    """按苗场全称精确匹配；同名主体可能有多条，做全称筛选时要能分开。"""
    if not name:
        return []
    key = str(name).strip().casefold()
    return [
        row for row in rows()
        if str(row.get("苗场全称", "")).strip().casefold() == key
        or str(row.get("苗场简称", "")).strip().casefold() == key
    ]


def has_files(hatchery: dict[str, Any] | None) -> bool:
    """是否已交齐归属文件与盖章文件（不要求已确认状态）。"""
    if not hatchery:
        return False
    return bool(hatchery.get("盖章文件")) and bool(hatchery.get("归属文件"))


def files_complete(hatchery: dict[str, Any] | None) -> bool:
    """盖章归属文件是否完整可用：已确认且未缺件。"""
    if not hatchery:
        return False
    if str(hatchery.get("status", "")) != FILES_COMPLETE_STATUS:
        return False
    return has_files(hatchery)


def registry_of(hatchery: dict[str, Any] | None) -> str:
    return str((hatchery or {}).get("登记编号", ""))


def same_subject(left: dict[str, Any] | None, right: dict[str, Any] | None) -> bool:
    """两个苗场记录是否指向同一正式登记主体。"""
    if not left or not right:
        return False
    left_registry = registry_of(left)
    right_registry = registry_of(right)
    return bool(left_registry) and left_registry == right_registry


def matches_query(hatchery: dict[str, Any], query: str) -> bool:
    """按全称、简称或检疫号定位苗场。"""
    key = str(query or "").strip().casefold()
    if not key:
        return False
    haystacks = [
        str(hatchery.get("苗场全称", "")),
        str(hatchery.get("苗场简称", "")),
        str(hatchery.get("登记编号", "")),
    ]
    if any(key in value.casefold() for value in haystacks if value):
        return True
    for cert in hatchery.get("检疫编号列表", []) or []:
        if key in str(cert).casefold():
            return True
    return False


def quarantine_numbers_of(hatchery: dict[str, Any] | None) -> list[str]:
    if not hatchery:
        return []
    certs = [str(item) for item in (hatchery.get("检疫编号列表") or [])]
    if hatchery.get("主检疫编号"):
        certs.append(str(hatchery["主检疫编号"]))
    return sorted({item for item in certs if item})


def find_by_quarantine(quarantine_no: str | None) -> list[dict[str, Any]]:
    """按检疫号查苗场；同一检疫号只允许归属一个正式主体。"""
    if not quarantine_no:
        return []
    key = str(quarantine_no).strip().casefold()
    return [
        row for row in rows()
        if any(key == str(cert).casefold() for cert in quarantine_numbers_of(row))
    ]


def search(query: str = "", *, registry_no: str = "") -> list[dict[str, Any]]:
    """来源苗场查询：按全称/检疫号筛选并定位苗批，保留同名苗场的独立身份。"""
    results = rows()
    if registry_no:
        key = str(registry_no).strip().casefold()
        results = [
            row for row in results
            if str(row.get("登记编号", "")).casefold() == key
        ]
    if query:
        results = [row for row in results if matches_query(row, query)]
    return results


def resolve_source(
    *, hatchery_id: int | str | None = None,
    registry_no: str | None = None,
    hatchery_name: str | None = None,
    quarantine_no: str | None = None,
) -> tuple[dict[str, Any] | None, str]:
    """统一的来源归属取数规则，鱼苗投放与收获批次都必须经过这里。

    返回 (苗场记录, 失败原因)；归属不唯一或检疫号对不上就拒绝。
    """
    hatchery = None
    if hatchery_id not in (None, ""):
        hatchery = find_by_id(hatchery_id)
        if hatchery is None:
            return None, f"来源苗场 id={hatchery_id} 未登记"
    if registry_no:
        by_registry = find_by_registry(registry_no)
        if by_registry is None:
            return None, f"来源苗场登记编号 {registry_no} 未登记"
        if hatchery is not None and not same_subject(hatchery, by_registry):
            return None, (
                f"来源苗场归属冲突：id={hatchery_id} 属 {registry_of(hatchery)}，"
                f"登记编号 {registry_no} 属 {registry_of(by_registry)}"
            )
        hatchery = by_registry
    if quarantine_no:
        by_cert = find_by_quarantine(quarantine_no)
        if not by_cert:
            return None, f"检疫号 {quarantine_no} 未归属任何正式登记苗场"
        if len(by_cert) > 1:
            names = "、".join(registry_of(row) for row in by_cert)
            return None, f"检疫号 {quarantine_no} 同时归属 {names}，请按登记主体先核清"
        if hatchery is not None and not same_subject(hatchery, by_cert[0]):
            return None, (
                f"来源归属不符：检疫号 {quarantine_no} 属 {registry_of(by_cert[0])}，"
                f"与所选苗场 {registry_of(hatchery)} 不一致"
            )
        hatchery = by_cert[0]
    if hatchery is None and hatchery_name:
        candidates = find_by_full_name(hatchery_name)
        if not candidates:
            return None, f"来源苗场「{hatchery_name}」未登记"
        if len(candidates) > 1:
            registries = "、".join(registry_of(row) for row in candidates)
            return None, (
                f"来源苗场「{hatchery_name}」对应多个正式登记主体（{registries}），"
                "请按登记编号定位，不能凭简称合并"
            )
        hatchery = candidates[0]
    if hatchery is None:
        return None, "缺少来源苗场登记信息"
    return hatchery, ""


def source_snapshot(hatchery: dict[str, Any]) -> dict[str, Any]:
    """把苗场登记固化成出塘来源凭据，之后查询刷新不会改写已确认依据。"""
    return {
        "苗场id": hatchery.get("id"),
        "登记编号": registry_of(hatchery),
        "苗场全称": hatchery.get("苗场全称"),
        "苗场简称": hatchery.get("苗场简称"),
        "检疫编号": quarantine_numbers_of(hatchery),
        "归属文件": hatchery.get("归属文件"),
        "盖章文件": hatchery.get("盖章文件"),
        "登记状态": hatchery.get("status"),
    }


def register(
    values: dict[str, Any],
) -> tuple[dict[str, Any] | None, list[str]]:
    """登记/补交苗场归属材料；同名简称允许并存，但登记编号必须唯一。"""
    full_name = str(values.get("苗场全称") or "").strip()
    short_name = str(values.get("苗场简称") or "").strip()
    registry_no = str(values.get("登记编号") or "").strip()
    errors: list[str] = []
    if not full_name:
        errors.append("缺少苗场全称")
    if not registry_no:
        errors.append("缺少登记编号")
    elif not re.match(r"^REG-[A-Z]{1,2}-\d{3,}$", registry_no):
        errors.append("登记编号格式应为REG-XX-序号")
    if errors:
        return None, errors
    current = rows()
    if any(
        str(row.get("登记编号", "")).casefold() == registry_no.casefold()
        for row in current
    ):
        return None, [f"登记编号 {registry_no} 已被其他苗场占用"]
    entry = {
        "id": max((int(row.get("id", 0)) for row in current), default=0) + 1,
        "status": "待核验",
        "pending": True,
        "abnormal": False,
        "苗场全称": full_name,
        "苗场简称": short_name,
        "登记编号": registry_no,
        "所在地": values.get("所在地", ""),
        "管理人": values.get("管理人", ""),
        "主检疫编号": values.get("主检疫编号", ""),
        "检疫编号列表": [str(values.get("主检疫编号"))] if values.get("主检疫编号") else [],
        "归属文件": values.get("归属文件", ""),
        "盖章文件": values.get("盖章文件", ""),
    }
    store_rows = store.rows(MODULE)
    store_rows.append(entry)
    return entry, []


class HatcheryService:
    """苗场登记服务：通用资源路由复用同一套查询/动作契约。"""

    MODULE = MODULE
    ENTITY = "来源苗场"
    OPERATION_TERM = "提交确认"
    ACTION_HOLD = None
    LIST_FIELDS = [
        "苗场全称", "苗场简称", "登记编号", "所在地", "管理人",
        "主检疫编号", "检疫编号列表", "归属文件", "盖章文件",
    ]
    REQUIRED_FIELDS = ["苗场全称", "登记编号"]
    STATUS_ORDER = HATCHERY_STATUS_ORDER
    ACTION_RULES = {
        "提交确认": "待核验",
        "补交盖章文件": "已确认",
        "更正简称归属": "已确认",
        "撤回记录": "已撤回",
    }
    NEGATIVE_ACTIONS = ["撤回记录"]

    def list_entries(self, *, filters=None, keyword=None, status=None, page=1, size=20):
        filters = filters or {}
        query = (
            str(filters.get("苗场简称") or "")
            or str(filters.get("苗场全称") or "")
            or str(filters.get("检疫编号列表") or "")
            or str(filters.get("主检疫编号") or "")
            or str(keyword or "")
        )
        results = search(
            query=query,
            registry_no=str(filters.get("登记编号") or ""),
        )
        if status:
            results = [row for row in results if row.get("status") == status]
        total = len(results)
        start = (page - 1) * size
        return results[start:start + size], total

    def get_entry(self, entry_id: int):
        return find_by_id(entry_id)

    def create_entry(self, values):
        with store.edit(MODULE):
            return register(values)

    def _create_entry(self, values):
        return register(values)

    def run_action(self, entry_id, action, payload=None):
        with store.edit(MODULE):
            return self._run_action(entry_id, action, payload or {})

    def _run_action(self, entry_id, action, payload=None):
        payload = payload or {}
        entry = find_by_id(entry_id)
        if entry is None:
            return None, f"{self.ENTITY} {entry_id} 不存在或已归档"
        if action not in self.ACTION_RULES:
            return None, f"动作「{action}」不属于{self.MODULE}可执行范围"
        actor = str(payload.get("actor") or "")
        if action in ("补交盖章文件", "更正简称归属"):
            if not actor:
                return None, "请以苗场管理员身份提交，缺少经办人"
            if not payload.get("盖章文件") and not entry.get("盖章文件"):
                return None, "缺少盖章文件，无法完成归属核验"
            if payload.get("盖章文件"):
                entry["盖章文件"] = payload["盖章文件"]
            if payload.get("归属文件"):
                entry["归属文件"] = payload["归属文件"]
            if not entry.get("归属文件"):
                return None, "缺少归属文件，无法完成归属核验"
            if action == "更正简称归属":
                corrected = str(payload.get("苗场简称") or "").strip()
                if not corrected:
                    return None, "缺少更正后的苗场简称"
                entry["苗场简称"] = corrected
                entry["简称更正记录"] = {
                    "原简称": payload.get("原简称") or "海蓝",
                    "更正为": corrected,
                    "经办人": actor,
                }
            # 两个简称相同的苗场要求两份盖章归属文件都齐全才放行正式归属
            twin_rows = [
                row for row in rows()
                if str(row.get("苗场简称", "")).strip() == str(entry.get("苗场简称", "")).strip()
            ]
            if len(twin_rows) > 1 and not all(has_files(row) for row in twin_rows):
                entry["status"] = "待核验"
                entry["pending"] = True
                return entry, (
                    f"{self.ENTITY}盖章文件已收，但同为「{entry.get('苗场简称')}」的另一苗场"
                    "盖章归属文件尚未齐全，暂不能确认归属"
                )
            for row in twin_rows:
                if has_files(row):
                    row["status"] = "已确认"
                    row["pending"] = False
                    row["abnormal"] = False
            return entry, f"{self.ENTITY}归属材料已核验，盖章文件齐全"
        if action == "撤回记录":
            entry["status"] = "已撤回"
            entry["pending"] = True
            entry["abnormal"] = True
            return entry, f"{self.ENTITY}已撤回"
        entry["status"] = "待核验"
        entry["pending"] = True
        return entry, f"{self.ENTITY}已提交核验"
