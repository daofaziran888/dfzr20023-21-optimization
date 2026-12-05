"""来源苗场与出塘来源凭据链路测试。"""
from __future__ import annotations

import json
import os
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from fastapi.testclient import TestClient


class SourceTraceTests(unittest.TestCase):
    """按 Q16 覆盖同名苗场、码头离线签字、盖章更正与正式确认资格。"""

    @classmethod
    def setUpClass(cls):
        cls.sandbox = tempfile.TemporaryDirectory()
        os.environ["WORKBENCH_DB"] = str(
            Path(cls.sandbox.name) / "source.sqlite3"
        )
        from app import store as store_module
        from app.main import app
        from app.store import Store
        # 其它测试类可能已用过期临时库创建了单例；这里换成本类自己的库，
        # 并把所有已导入服务的模块级 store 引用一并替换。
        fresh = Store()
        store_module.store = fresh
        for name, module in list(sys.modules.items()):
            if name.startswith("app.services") and getattr(module, "store", None) is not None:
                module.store = fresh
        cls.store = fresh
        cls.client = TestClient(app)

    @classmethod
    def tearDownClass(cls):
        cls.sandbox.cleanup()

    def setUp(self):
        """每个用例回到种子状态，避免来源更正与盖章文件互相污染。"""
        from app.seed import SEED_ROWS
        with self.store.connect() as db, db:
            for module in ("harvest", "hatchery", "fry_batch"):
                db.execute(
                    "UPDATE modules SET records=? WHERE name=?",
                    (json.dumps(SEED_ROWS[module], ensure_ascii=False), module),
                )

    def action(self, entry_id: int, action: str, **extra) -> dict:
        payload = {"action": action, **extra}
        response = self.client.post(f"/api/harvest/{entry_id}/actions", json=payload)
        self.assertEqual(response.status_code, 200)
        return response.json()

    def check(self, entry_id: int = 6) -> dict:
        response = self.client.get(f"/api/cross/harvest/{entry_id}/source-check")
        self.assertEqual(response.status_code, 200)
        return response.json()["check"]

    def complete_both_files(self) -> None:
        for hatchery_id, actor in ((1, "周海"), (2, "何蓝")):
            response = self.client.post(
                f"/api/hatchery/{hatchery_id}/actions",
                json={"action": "补交盖章文件", "actor": actor,
                      "盖章文件": f"{actor}-盖章件.pdf"},
            )
            self.assertEqual(response.status_code, 200)

    # ---------------- 查询与归属 ----------------

    def test_same_short_name_keeps_registry_separate(self):
        response = self.client.get("/api/cross/hatchery/search?query=海蓝")
        data = response.json()
        self.assertTrue(data["ok"])
        self.assertEqual(data["total"], 2)
        registries = {item["registry_no"] for item in data["items"]}
        self.assertEqual(registries, {"REG-N-016", "REG-S-016"})
        certs = {tuple(item["quarantine_numbers"]) for item in data["items"]}
        self.assertIn(("Q16", "Q23"), certs)
        self.assertIn(("Q18",), certs)

    def test_search_by_quarantine_locates_single_subject(self):
        data = self.client.get("/api/cross/hatchery/search?query=Q16").json()
        self.assertEqual(data["total"], 1)
        self.assertEqual(data["items"][0]["registry_no"], "REG-N-016")

    def test_source_rule_rejects_wrong_registry(self):
        data = self.client.get(
            "/api/cross/hatchery/source?registry_no=REG-S-016&quarantine_no=Q16"
        ).json()
        self.assertFalse(data["ok"])
        self.assertIn("来源归属不符", data["message"])

    def test_short_name_alone_is_not_a_subject(self):
        data = self.client.get("/api/cross/hatchery/source?query=海蓝").json()
        self.assertFalse(data["ok"])
        self.assertEqual(len(data["items"]), 2)

    def test_nearby_distinguishes_original_and_corrected(self):
        data = self.client.get("/api/cross/harvest/nearby?quarantine_no=Q16").json()
        self.assertTrue(data["ok"])
        by_id = {row["id"]: row for row in data["harvest_batches"]}
        # 历史已确认批次保留原苗场依据
        self.assertEqual(by_id[1]["source_state"], "历史沿用")
        self.assertEqual(by_id[1]["original_source"]["登记编号"], "REG-S-016")
        # 待确认批次能看出原先选用与更正后的登记主体
        self.assertEqual(by_id[6]["original_source"]["登记编号"], "REG-S-016")
        self.assertIn("Q16", data["fry_batches"][0]["quarantine_no"])

    # ---------------- 正式确认资格 ----------------

    def test_unconfirmed_batch_cannot_confirm_without_source_check(self):
        data = self.action(6, "提交收获批次")
        self.assertFalse(data["ok"])
        self.assertIn("来源", data["message"])
        self.assertFalse(self.check()["can_confirm"])

    def test_dock_offline_signature_does_not_release_formal_confirm(self):
        data = self.action(
            6, "离线核对来源", actor="郭师傅", role="码头验收员", offline=True,
        )
        self.assertTrue(data["ok"])
        check = self.check()
        self.assertTrue(check["dock_signed"])
        self.assertFalse(check["evidence_uploaded"])
        self.assertFalse(check["can_confirm"])
        # 签字只是核对痕迹：争议未核清时不得据此放行正式确认
        self.assertIn("争议", check["blocker"])
        self.assertIn("码头", check["todo"])

    def test_confirming_disputed_source_is_rejected(self):
        data = self.action(6, "确认出塘来源", actor="陈海生", registry_no="REG-S-016")
        self.assertFalse(data["ok"])
        self.assertIn("拒绝确认", data["message"])
        self.assertEqual(self.check()["source_state"], "争议待核清")
        self.assertIn("原签字不能直接放行", self.check()["blocker"])

    def test_eligibility_requires_both_sealed_files(self):
        self.assertEqual(self.check()["eligible_parties"], ["收获经办"])
        self.complete_both_files()
        check = self.check()
        self.assertEqual(
            sorted(check["eligible_parties"]), sorted(["收获经办", "苗场管理员"])
        )
        self.assertEqual(check["resolver"], "收获经办或苗场管理员")

    def test_original_handler_can_continue_after_files_cleared(self):
        self.complete_both_files()
        self.action(6, "离线核对来源", actor="郭师傅", role="码头验收员", offline=True)
        self.action(6, "更正来源归属", actor="陈海生", registry_no="REG-N-016")
        self.action(6, "上传来源证据", actor="陈海生", files="码头签收单.jpg")
        continued = self.action(
            6, "续办原确认", actor="陈海生", registry_no="REG-N-016",
        )
        self.assertTrue(continued["ok"])
        check = self.check()
        self.assertTrue(check["can_confirm"])
        self.assertEqual(check["source_snapshot"]["登记编号"], "REG-N-016")
        confirmed = self.action(6, "提交收获批次")
        self.assertTrue(confirmed["ok"])
        self.assertEqual(confirmed["entry"]["status"], "已确认")

    def test_hatchery_return_branch(self):
        self.complete_both_files()
        self.action(6, "离线核对来源", actor="郭师傅", role="码头验收员", offline=True)
        self.action(6, "上传来源证据", actor="陈海生", files="签收单.jpg")
        self.action(
            6, "更正来源归属", actor="陈海生", registry_no="REG-N-016",
            mode="标记待苗场盖章核验",
        )
        self.assertEqual(self.check()["source_state"], "待苗场盖章核验")
        returned = self.action(
            6, "苗场回交凭据", actor="周海", role="苗场管理员",
            registry_no="REG-N-016", files="盖章归属.pdf",
        )
        self.assertTrue(returned["ok"])
        verified = self.action(
            6, "核验苗场凭据", actor="周海", role="苗场管理员",
            registry_no="REG-N-016",
        )
        self.assertTrue(verified["ok"])
        self.assertEqual(self.check()["source_snapshot"]["登记编号"], "REG-N-016")

    def test_confirmed_source_is_locked_against_refresh(self):
        # 已确认的历史批次来源固化在凭据里
        data = self.client.get("/api/cross/harvest/1/source-refresh").json()
        self.assertTrue(data["ok"])
        self.assertTrue(data["locked"])
        self.assertEqual(data["source"]["登记编号"], "REG-S-016")

    def test_confirmed_harvest_cannot_be_withdrawn_to_switch_source(self):
        data = self.action(1, "撤回记录")
        self.assertFalse(data["ok"])
        self.assertIn("已确认", data["message"])

    def test_correction_while_signature_in_transit_waits(self):
        data = self.action(6, "更正来源归属", actor="陈海生", registry_no="REG-N-016")
        self.assertTrue(data["ok"])
        check = self.check()
        self.assertEqual(check["source_state"], "未核对")
        self.assertFalse(check["can_confirm"])
        # 签字到达后可继续，但证据未传时仍不能正式确认
        self.action(6, "离线核对来源", actor="郭师傅", role="码头验收员", offline=True)
        check = self.check()
        self.assertEqual(check["source_state"], "待证据上传")
        self.assertFalse(check["can_confirm"])

    def test_hatchery_registry_formatted(self):
        response = self.client.post("/api/hatchery", json={
            "values": {"苗场全称": "东港育苗场", "苗场简称": "东港", "登记编号": "BAD"},
        })
        data = response.json()
        self.assertFalse(data["ok"])
        self.assertIn("登记编号格式", data["message"])
