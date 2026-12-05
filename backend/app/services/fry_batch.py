"""鱼苗投放领域服务：存活率预估计算和检疫校验。"""
from __future__ import annotations

import re
from typing import Any

from app.services import hatchery as hatchery_mod
from app.services.base import BaseModuleService
from app.store import store


class FryBatchService(BaseModuleService):
    MODULE = "fry_batch"
    ENTITY = "鱼苗批次"
    OPERATION_TERM = "提交确认"
    ACTION_HOLD = None
    LIST_FIELDS = [
        "鱼苗品种", "投放数量", "来源苗场", "来源苗场登记编号", "检疫编号",
        "投放日期", "负责人", "存活预估",
    ]
    REQUIRED_FIELDS = ["鱼苗品种", "投放数量", "来源苗场"]
    STATUS_ORDER = ["草稿", "待确认", "已确认", "已撤回"]
    ACTION_RULES = {"提交确认": "待确认", "提交鱼苗批次": "已确认", "撤回记录": "已撤回"}
    NEGATIVE_ACTIONS = ["撤回记录"]

    def _run_action(self, entry_id, action, payload=None):
        payload = payload or {}
        with store.edit("fry_batch"):
            entry = store.find(self.MODULE, entry_id)
            if entry is None:
                return None, f"{self.ENTITY} {entry_id} 不存在或已归档"
            if action == "撤回记录" and entry.get("status") == "已确认":
                return None, "已确认的鱼苗批次被收获凭据引用，请先在收获批次更正来源后再撤回"
            if action in ("提交鱼苗批次", "确认出塘来源"):
                source, reason = hatchery_mod.resolve_source(
                    registry_no=entry.get("来源苗场登记编号"),
                    quarantine_no=entry.get("检疫编号"),
                )
                if source is None:
                    return None, f"来源归属不符，拒绝确认：{reason}"
            return super()._run_action(entry_id, action, payload)

    # 不同品种基准存活率
    BASE_SURVIVAL_RATES = {
        "大黄鱼": 0.85,
        "海鲈鱼": 0.88,
        "真鲷": 0.78,
        "石斑鱼": 0.75,
        "鲍鱼": 0.68,
    }

    def estimate_survival(self, breed: str, quantity: int, fry_source: str) -> str:
        """根据品种、数量和苗场来源预估存活率。"""
        base_rate = self.BASE_SURVIVAL_RATES.get(breed, 0.80)
        # 投放量越大存活率微调
        if quantity > 30000:
            base_rate -= 0.05
        elif quantity < 10000:
            base_rate += 0.03
        # 来源苗场质量影响
        quality_sources = {"宁德育苗中心", "舟山水产研究所", "海南热带苗场"}
        if fry_source in quality_sources:
            base_rate += 0.02
        return f"{max(0.60, min(0.95, base_rate)):.0%}"

    def _create_entry(self, values: dict[str, Any]) -> tuple[dict[str, Any] | None, list[str]]:
        errors = []
        qty_val = values.get("投放数量", 0)
        try:
            qty = int(qty_val)
            if qty <= 0:
                errors.append("投放数量必须大于0")
            if qty > 500000:
                errors.append("单批次投放数量不宜超过50万尾")
        except (ValueError, TypeError):
            errors.append("投放数量需为有效整数")
        # 检疫编号格式: FRY-XX-日期码
        cert = str(values.get("检疫编号", ""))
        if cert and not re.match(r"^FRY-[A-Z]{2,4}-\d{6,8}$", cert):
            errors.append("检疫编号格式应为FRY-XX-日期码")
        if errors:
            return None, errors
        missing = [
            field for field in self.REQUIRED_FIELDS
            if not str(values.get(field) or "").strip()
        ]
        if missing:
            return None, missing
        # 来源苗场与收获批次共用同一份取数规则，归属不符就拒绝登记
        source_row, source_reason = hatchery_mod.resolve_source(
            hatchery_id=values.get("hatchery_id"),
            registry_no=values.get("来源苗场登记编号"),
            hatchery_name=values.get("来源苗场"),
            quarantine_no=values.get("检疫编号"),
        )
        if source_row is None:
            # 登记阶段按苗场名称定位；检疫号尚未在苗场档案登记的，先按名称落库，
            # 正式提交确认时再按检疫号严格核归属。
            known_names = hatchery_mod.find_by_full_name(str(values.get("来源苗场", "")))
            if len(known_names) == 1:
                source_row = known_names[0]
            else:
                return None, [source_reason]
        # 自动计算存活预估
        breed = str(values.get("鱼苗品种", ""))
        source = str(values.get("来源苗场", ""))
        est = self.estimate_survival(breed, int(qty_val), source)
        values["存活预估"] = est
        rows = store.rows(self.MODULE)
        entry = {"id": max((int(row.get("id", 0)) for row in rows), default=0) + 1}
        entry.update({field: values.get(field) for field in self.LIST_FIELDS})
        entry["来源苗场"] = source_row.get("苗场简称") or source
        entry["来源苗场登记编号"] = hatchery_mod.registry_of(source_row)
        entry["status"] = self.STATUS_ORDER[0]
        entry["pending"] = True
        entry["abnormal"] = est < "70%"
        rows.append(entry)
        return entry, []