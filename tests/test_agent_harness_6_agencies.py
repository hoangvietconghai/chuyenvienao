#!/usr/bin/env python
# -*- coding: utf-8 -*-
"""
tests/test_agent_harness_6_agencies.py
======================================
Bộ kiểm thử giả lập đa lượt 06 Cơ quan cho Agent Harness Văn phòng Đảng uỷ xã Công Hải:
- Pha 0: Chuẩn hoá 06 đầu mối (UBND, BXDD, UBKT, MTTQ, CAX, QSX) & Quy hoạch chung 2050 không bị cắt cụt.
- Pha 1: Chuỗi nhân sự 3 tầng (uỷ quyền vắng mặt), Message Evaluator 5 chốt, Outbox HITL STRICT_ALL,
         chống gửi trùng idempotency, APPROVED_MANUAL_SEND, send_file.
- Pha 2: 7 tình huống con người thực tế (MẬT, bức xúc Circuit Breaker, hỏi ngang SIDE_QUESTION,
         không phát sinh, đổi người phụ trách, hẹn giờ lùi hạn, nộp thiếu số liệu & chống ghi đè slot),
         Cổng Nộp Nhanh 1 chạm `/nop/{magic_token}`.
- Pha 3: 5 công cụ MCP Harness trên `conghai-vpdu` (tổng 16 tools), Zalo Admin `/duyet_tin` & `/tien_do`,
         Gold Diff tự học phong cách nhắn tin, phân quyền RBAC `/api/harness/*`.
- Pha 4: Chốt chặn cứng Báo cáo UBND xã & xuất dự thảo `.docx` tổng hợp chuẩn HD 05.
"""

import asyncio
import json
import os
import shutil
import sys
import tempfile
import unittest
from datetime import datetime, timedelta
from pathlib import Path
from unittest.mock import patch

BASE_DIR = Path(__file__).resolve().parent.parent
if str(BASE_DIR) not in sys.path:
    sys.path.insert(0, str(BASE_DIR))

from fastapi.testclient import TestClient

from scripts import mcp_conghai_server
from server.app import app
from server.routers import zalo_webhook
from server.services import (
    db_service,
    harness_service,
    intake_analyzer,
    knowledge_loader,
    scheduler_service,
    zalo_api,
)


class _IsolatedHarnessDBMixin:
    """Cô lập 100% CSDL SQLite WAL tạm thời cho từng bài kiểm thử — không chạm production DB."""

    def setUp(self):
        self._tmp_dir = Path(tempfile.mkdtemp(prefix="harness_test_"))
        self._orig_db = db_service.DB_FILE
        db_service.DB_FILE = self._tmp_dir / "test_harness.db"
        db_service.init_database()

    def tearDown(self):
        db_service.DB_FILE = self._orig_db
        shutil.rmtree(self._tmp_dir, ignore_errors=True)


class Test01Phase0FoundationAndSixAgencies(_IsolatedHarnessDBMixin, unittest.TestCase):
    def test_01_six_agencies_seeded_cleanly(self):
        liaisons = db_service.get_agency_liaisons()
        codes = {r["co_quan_code"] for r in liaisons}
        self.assertEqual(codes, {"UBND", "BXDD", "UBKT", "MTTQ", "CAX", "QSX"})
        by_code = {r["co_quan_code"]: r for r in liaisons}
        self.assertEqual(by_code["UBND"]["ho_ten"], "Nguyễn Duy Lĩnh")
        self.assertEqual(by_code["UBND"]["so_dien_thoai"], "0356160106")
        self.assertEqual(by_code["BXDD"]["ho_ten"], "Phạm Cao Thuận")
        self.assertEqual(by_code["UBKT"]["ho_ten"], "Đường Sĩ Nguyên")
        self.assertEqual(by_code["MTTQ"]["ho_ten"], "Patâu A xá Quốc")
        self.assertEqual(by_code["CAX"]["ho_ten"], "Nguyễn Thành Phú")
        self.assertEqual(by_code["QSX"]["ho_ten"], "Nguyễn Ngọc Quế")

    def test_02_legacy_mislabeled_vpdu_auto_migrated_preserving_zalo(self):
        # Giả lập dữ liệu cũ bị gán nhầm co_quan_code='VPDU' nhưng đã có zalo_chat_id thật
        with db_service.get_db_connection() as conn:
            conn.execute("DELETE FROM danh_ba_can_bo WHERE can_bo_id = 'CB-BXDD-THUAN'")
            conn.execute("""
                INSERT INTO danh_ba_can_bo (
                    can_bo_id, ho_ten, chuc_vu, co_quan, co_quan_code, co_quan_loai,
                    zalo_chat_id, so_dien_thoai, vai_tro, is_active
                ) VALUES (
                    'CB-VPDU-BBC02A', 'Phạm Cao Thuận', 'Trưởng Ban Xây dựng Đảng',
                    'Ban Xây dựng Đảng Đảng uỷ xã', 'VPDU', 'co_quan_dang',
                    'zalo_real_thuan_999', '0912345678', 'can_bo', 1
                )
            """)
        db_service.init_database()
        bxdd = db_service.get_cadres_by_agency("BXDD")
        self.assertEqual(len(bxdd), 1)
        self.assertEqual(bxdd[0]["can_bo_id"], "CB-VPDU-BBC02A")
        self.assertEqual(bxdd[0]["zalo_chat_id"], "zalo_real_thuan_999")
        self.assertEqual(bxdd[0]["so_dien_thoai"], "0912345678")

    def test_03_knowledge_loader_preserves_master_plan_2050(self):
        knowledge_loader._LOCAL_KNOWLEDGE_CACHE = None
        summary = knowledge_loader.get_local_knowledge_summary()
        for kw in ("01 Trung tâm", "Phân vùng", "758 MW", "Hồ Sông Trâu", "VQG Núi Chúa", "78-CTr/ĐU"):
            self.assertIn(kw, summary, msg=f"Thiếu mốc Quy hoạch 2050 '{kw}' trong knowledge_loader")


class Test02Phase1CoreHarnessEvaluatorAndOutbox(_IsolatedHarnessDBMixin, unittest.TestCase):
    def test_04_resolve_active_contact_switches_to_delegate_when_primary_away(self):
        # Thêm người dự phòng UBND
        db_service.add_or_update_can_bo({
            "can_bo_id": "CB-UBND-BACKUP",
            "ho_ten": "Trần Văn Dự Phòng",
            "chuc_vu": "Chuyên viên VP UBND",
            "co_quan": "Uỷ ban nhân dân xã",
            "co_quan_code": "UBND",
            "co_quan_loai": "chinh_quyen",
            "zalo_chat_id": "zalo_ubnd_bk",
            "so_dien_thoai": "0900111222",
            "vai_tro": "can_bo",
            "is_active": 1,
        })
        db_service.upsert_can_bo_context("CB-UBND-BACKUP", vai_tro_dau_moi="BACKUP", xung_ho_uu_tien="Anh Dự Phòng")
        db_service.upsert_can_bo_context(
            "CB-UBND-LINH",
            trang_thai_hien_dien="CONG_TAC",
            vang_mat_den="2099-12-31",
            nguoi_thay_the_id="CB-UBND-BACKUP",
        )
        contact, notes = harness_service.resolve_active_contact("UBND")
        self.assertEqual(contact["can_bo_id"], "CB-UBND-BACKUP")
        self.assertTrue(any("uỷ quyền" in n.lower() for n in notes))

    def test_05_evaluator_blocks_secret_and_credentials(self):
        ev1 = harness_service.evaluate_outbound_message("Gửi anh báo cáo TUYỆT MẬT tuần này")
        self.assertTrue(ev1["blocked"])
        ev2 = harness_service.evaluate_outbound_message("Đăng nhập bằng password=Secret123")
        self.assertTrue(ev2["blocked"])

    def test_06_evaluator_blocks_harsh_tone(self):
        ev = harness_service.evaluate_outbound_message(
            "Trợ lý Văn phòng Đảng uỷ thông báo: Sao chưa nộp báo cáo? Sẽ báo cáo lên Bí thư phê bình!"
        )
        self.assertTrue(ev["blocked"])
        self.assertTrue(any(f["code"] == "HARSH_TONE" for f in ev["flags"]))

    def test_07_evaluator_flags_dnd_lunch_night_and_sunday(self):
        ev_lunch = harness_service.evaluate_outbound_message(
            "Trợ lý Văn phòng Đảng uỷ kính gửi anh.", now_dt=datetime(2026, 12, 21, 12, 15)
        )
        self.assertFalse(ev_lunch["blocked"])
        self.assertTrue(any(f["code"] == "DND_WINDOW" for f in ev_lunch["flags"]))

        ev_night = harness_service.evaluate_outbound_message(
            "Trợ lý Văn phòng Đảng uỷ kính gửi anh.", now_dt=datetime(2026, 12, 21, 21, 0)
        )
        self.assertTrue(any(f["code"] == "DND_WINDOW" for f in ev_night["flags"]))

        ev_sun = harness_service.evaluate_outbound_message(
            "Trợ lý Văn phòng Đảng uỷ kính gửi anh.", now_dt=datetime(2026, 12, 20, 9, 0)
        )
        self.assertTrue(any(f["code"] == "DND_WINDOW" for f in ev_sun["flags"]))

        ev_work = harness_service.evaluate_outbound_message(
            "Trợ lý Văn phòng Đảng uỷ kính gửi anh.", now_dt=datetime(2026, 12, 21, 9, 0)
        )
        self.assertFalse(any(f["code"] == "DND_WINDOW" for f in ev_work["flags"]))

    def test_08_create_campaign_strict_all_never_auto_sends(self):
        with patch.object(zalo_api, "send_message") as mock_send:
            res = harness_service.create_campaign_and_draft_outbox(
                ten_chien_dich="Báo cáo tuần 52 năm 2026",
                han_chot="14:30 ngày 25/12/2026",
            )
            self.assertTrue(res["success"])
            self.assertEqual(res["targets_count"], 6)
            self.assertEqual(res["outbox_count"], 6)
            mock_send.assert_not_called()
            pending = db_service.list_outbound_messages(status="PENDING_APPROVAL")
            self.assertEqual(len(pending), 6)

    def test_09_outbox_idempotency_blocks_duplicate_enqueue_and_double_send(self):
        # Gắn zalo_chat_id cho UBND để test gửi thật (mocked)
        cb = db_service.get_can_bo_by_id("CB-UBND-LINH")
        cb["zalo_chat_id"] = "zalo_linh_001"
        db_service.add_or_update_can_bo(cb)

        res = harness_service.create_campaign_and_draft_outbox("BC tuần test idem", agency_codes=["UBND"])
        msg_id = res["outbox_messages"][0]["msg_id"]
        idem_key = res["outbox_messages"][0]["idempotency_key"]

        # Thử xếp trùng idempotency_key -> không tạo dòng mới
        created2, row2 = db_service.enqueue_outbound_message({
            "idempotency_key": idem_key,
            "draft_text": "duplicate",
        })
        self.assertFalse(created2)
        self.assertEqual(row2["msg_id"], msg_id)

        with patch.object(zalo_api, "send_message", return_value={"ok": True, "result": {"message_id": "zm_101"}}) as mock_send:
            r1 = harness_service.approve_and_send_outbound(msg_id, approved_by="Ngô Hoàng Việt")
            self.assertTrue(r1["sent"])
            r2 = harness_service.approve_and_send_outbound(msg_id, approved_by="Ngô Hoàng Việt")
            self.assertTrue(r2["already_sent"])
            self.assertEqual(mock_send.call_count, 1)

    def test_10_unlinked_agency_gracefully_returns_manual_copy_text(self):
        res = harness_service.create_campaign_and_draft_outbox("BC tuần test manual", agency_codes=["UBKT"])
        msg_id = res["outbox_messages"][0]["msg_id"]
        r = harness_service.approve_and_send_outbound(msg_id, approved_by="Ngô Hoàng Việt")
        self.assertTrue(r["success"])
        self.assertTrue(r["manual_send_required"])
        self.assertEqual(r["status"], "APPROVED_MANUAL_SEND")
        self.assertIn("/nop/", r["copy_text"])

    def test_11_approve_with_edit_records_gold_diff_episode(self):
        res = harness_service.create_campaign_and_draft_outbox("BC tuần test gold diff", agency_codes=["CAX"])
        msg_id = res["outbox_messages"][0]["msg_id"]
        edited = "Chào anh Phú, Văn phòng Đảng uỷ xã nhờ Công an xã gửi nhanh số liệu ANTT tuần này trước 14h30 nhé!"
        r = harness_service.approve_and_send_outbound(msg_id, approved_by="Ngô Hoàng Việt", edited_text=edited)
        self.assertTrue(r["success"])
        with db_service.get_db_connection() as conn:
            tel = conn.execute("SELECT COUNT(*) FROM agent_telemetry_events WHERE event_type='OUTBOX_GOLD_DIFF'").fetchone()[0]
            eps = conn.execute("SELECT COUNT(*) FROM agent_episodes WHERE tags LIKE '%gold_diff%'").fetchone()[0]
        self.assertGreaterEqual(tel, 1)
        self.assertGreaterEqual(eps, 1)

    def test_12_reject_and_expire_stale_outbox_messages(self):
        res = harness_service.create_campaign_and_draft_outbox("BC tuần test expire", agency_codes=["QSX", "MTTQ"])
        m1, m2 = res["outbox_messages"][0]["msg_id"], res["outbox_messages"][1]["msg_id"]

        rej = harness_service.reject_outbound_message(m1, reason="Không cần hỏi đợt này")
        self.assertTrue(rej["success"])
        self.assertEqual(db_service.get_outbound_message(m1)["status"], "REJECTED")

        # Ép expires_at về quá khứ để kiểm tra hết hạn tự động
        with db_service.get_db_connection() as conn:
            conn.execute("UPDATE outbound_message_queue SET expires_at = '2020-01-01 00:00:00' WHERE msg_id = ?", (m2,))
        expired_cnt = db_service.expire_stale_outbound_messages(datetime.now().strftime("%Y-%m-%d %H:%M:%S"))
        self.assertEqual(expired_cnt, 1)
        self.assertEqual(db_service.get_outbound_message(m2)["status"], "EXPIRED")

    def test_13_zalo_send_file_helper_uses_multipart_endpoint(self):
        tmp_doc = self._tmp_dir / "mau.txt"
        tmp_doc.write_text("Noi dung bieu mau", encoding="utf-8")

        class _DummyResp:
            def json(self):
                return {"ok": True, "result": {"message_id": "file_ok_1"}}

        with patch.object(zalo_api, "ZALO_API_TOKEN", "dummy_tok"), patch("requests.post", return_value=_DummyResp()) as mock_post:
            res = zalo_api.send_file("zalo_123", file_path=str(tmp_doc), caption="Biểu mẫu tuần")
            self.assertTrue(res["ok"])
            self.assertIn("/sendFile", mock_post.call_args[0][0])


class Test03Phase2SixAgencyInboundHumanFactorsAndMagicLink(_IsolatedHarnessDBMixin, unittest.TestCase):
    def _create_campaign_and_get_target(self, code: str):
        res = harness_service.create_campaign_and_draft_outbox("Báo cáo tuần 52 năm 2026", agency_codes=[code])
        cid = res["campaign"]["campaign_id"]
        tgt = db_service.list_collection_targets(cid)[0]
        return cid, tgt

    def test_14_secret_document_blocked_immediately_without_storing_text(self):
        _, tgt = self._create_campaign_and_get_target("CAX")
        with patch.object(harness_service, "notify_admin_zalo") as mock_adm:
            out = intake_analyzer.analyze_inbound_reply(
                tgt, raw_text="Báo cáo\nTỐI MẬT\nKế hoạch tuần tra đặc biệt"
            )
            self.assertTrue(out["intercepted"])
            self.assertEqual(out["intent"], "SECRET_BLOCKED")
            mock_adm.assert_called_once()
        refreshed = db_service.get_collection_target(tgt["target_id"])
        self.assertEqual(refreshed["trang_thai"], "HUMAN_HANDOFF")
        self.assertEqual(refreshed["collected_text"], "")

    def test_15_frustration_triggers_human_handoff_circuit_breaker(self):
        _, tgt = self._create_campaign_and_get_target("UBND")
        with patch.object(harness_service, "notify_admin_zalo") as mock_adm:
            out = intake_analyzer.analyze_inbound_reply(
                tgt, raw_text="Sao cứ giục mãi thế, anh đang rất bận, đừng nhắn nữa!"
            )
            self.assertTrue(out["intercepted"])
            self.assertEqual(out["intent"], "HUMAN_HANDOFF")
            mock_adm.assert_called_once()
        self.assertEqual(db_service.get_collection_target(tgt["target_id"])["trang_thai"], "HUMAN_HANDOFF")

    def test_16_side_question_does_not_corrupt_campaign_slot(self):
        _, tgt = self._create_campaign_and_get_target("BXDD")
        out = intake_analyzer.analyze_inbound_reply(tgt, raw_text="Em ơi chiều nay mấy giờ họp BTV?")
        self.assertFalse(out["intercepted"])
        self.assertEqual(out["intent"], "SIDE_QUESTION")
        refreshed = db_service.get_collection_target(tgt["target_id"])
        self.assertEqual(refreshed["trang_thai"], "CHO_DUYET_GUI")
        self.assertEqual(refreshed["collected_text"], "")

    def test_17_no_incident_marks_complete_cleanly(self):
        _, tgt = self._create_campaign_and_get_target("UBKT")
        out = intake_analyzer.analyze_inbound_reply(tgt, raw_text="Tuần này UBKT không có gì phát sinh em nhé")
        self.assertTrue(out["intercepted"])
        self.assertEqual(out["intent"], "NO_INCIDENT")
        self.assertEqual(db_service.get_collection_target(tgt["target_id"])["trang_thai"], "KHONG_PHAT_SINH")

    def test_18_promise_time_parsed_and_scheduler_queues_reminder_when_due(self):
        _, tgt = self._create_campaign_and_get_target("MTTQ")
        now_dt = datetime(2026, 12, 25, 10, 0)
        out = intake_analyzer.analyze_inbound_reply(
            tgt, raw_text="Anh đang họp trên tỉnh, 15h30 anh gửi báo cáo nhé", now_dt=now_dt
        )
        self.assertTrue(out["intercepted"])
        self.assertEqual(out["intent"], "PROMISE_TIME")
        self.assertEqual(out["promised_time"], "2026-12-25 15:30")
        self.assertEqual(db_service.get_collection_target(tgt["target_id"])["trang_thai"], "DA_HEN_GIO")

        # Giả lập đã quá giờ hẹn -> scheduler tự tạo tin nhắc vào Outbox (PENDING_APPROVAL)
        db_service.update_collection_target(tgt["target_id"], hen_nhac_lai_luc="2020-01-01 09:00")
        with patch.object(harness_service, "notify_admin_zalo") as mock_adm:
            queued = asyncio.run(scheduler_service.check_harness_promised_reminders())
            self.assertEqual(queued, 1)
            mock_adm.assert_called_once()

    def test_19_delegation_update_finds_colleague_and_queues_intro_draft(self):
        db_service.add_or_update_can_bo({
            "can_bo_id": "CB-MTTQ-LAN",
            "ho_ten": "Nguyễn Thị Lan",
            "chuc_vu": "Chuyên viên MTTQ",
            "co_quan": "Cơ quan UBMTTQVN xã",
            "co_quan_code": "MTTQ",
            "co_quan_loai": "doan_the",
            "zalo_chat_id": "zalo_lan_88",
            "so_dien_thoai": "0911222333",
            "vai_tro": "can_bo",
            "is_active": 1,
        })
        _, tgt = self._create_campaign_and_get_target("MTTQ")
        with patch.object(harness_service, "notify_admin_zalo"):
            out = intake_analyzer.analyze_inbound_reply(
                tgt, raw_text="Anh đi công tác tuần này, việc báo cáo giao cho chị Lan làm thay nhé"
            )
            self.assertEqual(out["intent"], "DELEGATION_UPDATE")
            self.assertIsNotNone(out["outbox_msg"])
            self.assertEqual(out["outbox_msg"]["can_bo_id"], "CB-MTTQ-LAN")
            self.assertEqual(out["outbox_msg"]["status"], "PENDING_APPROVAL")

    def test_20_ubnd_partial_submission_triggers_missing_info_and_preserves_prior_text(self):
        _, tgt = self._create_campaign_and_get_target("UBND")
        with patch.object(harness_service, "notify_admin_zalo"):
            # Lượt 1: Chỉ gửi 1 mảng KT-XH, thiếu ngân sách, đất đai, an sinh/CĐS
            r1 = intake_analyzer.analyze_inbound_reply(
                tgt, raw_text="Tình hình kinh tế, sản xuất nông nghiệp tuần này ổn định, thu hoạch vụ mùa đạt 85%."
            )
            self.assertEqual(r1["status"], "DA_NOP_THIEU")
            self.assertGreaterEqual(len(r1["missing_items"]), 2)
            self.assertIsNotNone(r1["outbox_followup"])
            self.assertEqual(r1["outbox_followup"]["status"], "PENDING_APPROVAL")

            # Lượt 2: Bổ sung ngân sách + đất đai + hành chính công -> phải GỘP giữ nguyên lượt 1 (chống ghi đè!)
            tgt2 = db_service.get_collection_target(tgt["target_id"])
            r2 = intake_analyzer.analyze_inbound_reply(
                tgt2, raw_text="Bổ sung: Thu ngân sách đạt 15 tỷ đồng, giải ngân đầu tư công 80%, quản lý đất đai GPMB tốt, dịch vụ công hành chính công đạt 95%."
            )
            self.assertEqual(r2["status"], "HOAN_THANH")
            final_text = db_service.get_collection_target(tgt["target_id"])["collected_text"]
            self.assertIn("thu hoạch vụ mùa đạt 85%", final_text)
            self.assertIn("15 tỷ đồng", final_text)

    def test_21_magic_link_get_and_post_no_incident_and_secret_block(self):
        _, tgt = self._create_campaign_and_get_target("QSX")
        token = tgt["magic_token"]
        client = TestClient(app)

        g = client.get(f"/nop/{token}")
        self.assertEqual(g.status_code, 200)
        self.assertIn("Ban Chỉ huy Quân sự xã", g.text)

        # Gửi nội dung MẬT qua Magic Link -> bị chặn bảo mật
        with patch.object(harness_service, "notify_admin_zalo"):
            p_sec = client.post(f"/nop/{token}", data={"summary_text": "Tài liệu TUYỆT MẬT quân sự", "action": "submit"})
            self.assertEqual(p_sec.status_code, 200)
            self.assertIn("Từ chối tiếp nhận", p_sec.text)

        # Tạo token mới test nút Không phát sinh
        _, tgt2 = self._create_campaign_and_get_target("UBKT")
        p_ok = client.post(f"/nop/{tgt2['magic_token']}", data={"action": "no_incident"})
        self.assertEqual(p_ok.status_code, 200)
        self.assertEqual(db_service.get_collection_target(tgt2["target_id"])["trang_thai"], "KHONG_PHAT_SINH")

        # Token không tồn tại -> 404
        self.assertEqual(client.get("/nop/token_khong_ton_tai").status_code, 404)


class Test04Phase3And4McpZaloAdminRbacAndSynthesize(_IsolatedHarnessDBMixin, unittest.TestCase):
    def test_22_mcp_lists_16_tools_and_runs_full_harness_lifecycle(self):
        list_resp = mcp_conghai_server.handle_jsonrpc_request({"jsonrpc": "2.0", "id": 1, "method": "tools/list"})
        tools = list_resp["result"]["tools"]
        self.assertEqual(len(tools), 16)
        names = {t["name"] for t in tools}
        for req_name in (
            "quan_ly_dau_moi_co_quan",
            "khoi_tao_chien_dich_thu_thap",
            "xem_hang_doi_duyet_tin",
            "duyet_va_gui_tin_zalo",
            "xem_tien_do_thu_thap",
        ):
            self.assertIn(req_name, names)

        # Cô lập tuyệt đối khỏi VPS live khi chạy unit test (tránh tạo chiến dịch thật trên VPS)
        with patch.object(
            mcp_conghai_server,
            "_call_vps_memory_api",
            return_value={"used": False, "fallback_reason": "unit_test_isolated"},
        ):
            # 1. Xem danh sách 6 cơ quan qua MCP
            r_list = mcp_conghai_server._dispatch_mcp_tool("quan_ly_dau_moi_co_quan", {"action": "list"})
            self.assertTrue(r_list["ok"])
            self.assertEqual(r_list["count"], 6)

            # 2. Khởi tạo chiến dịch qua MCP
            r_camp = mcp_conghai_server._dispatch_mcp_tool(
                "khoi_tao_chien_dich_thu_thap",
                {"ten_chien_dich": "Báo cáo tuần 52 MCP", "han_chot": "14:30 ngày 25/12/2026"},
            )
            self.assertTrue(r_camp["ok"])
            cid = r_camp["campaign"]["campaign_id"]

            # 3. Xem hàng đợi duyệt tin qua MCP
            r_q = mcp_conghai_server._dispatch_mcp_tool("xem_hang_doi_duyet_tin", {"campaign_id": cid})
            self.assertEqual(r_q["count"], 6)

            # 4. Duyệt 1 tin (UBND chưa link Zalo -> APPROVED_MANUAL_SEND)
            first_id = r_q["messages"][0]["msg_id"]
            r_app = mcp_conghai_server._dispatch_mcp_tool("duyet_va_gui_tin_zalo", {"msg_id": first_id, "action": "approve"})
            self.assertTrue(r_app["ok"])

            # 5. Xem tiến độ 6 cơ quan qua MCP
            r_prog = mcp_conghai_server._dispatch_mcp_tool("xem_tien_do_thu_thap", {"campaign_id": cid})
            self.assertTrue(r_prog["ok"])
            self.assertFalse(r_prog["summary"]["ready_to_synthesize"])
            self.assertIn("UBND", r_prog["summary"]["missing_mandatory"])

    def test_23_zalo_admin_commands_duyet_tin_and_tien_do(self):
        harness_service.create_campaign_and_draft_outbox("BC tuần Zalo Cmd", agency_codes=["UBND", "BXDD"])
        out_list = zalo_webhook._handle_admin_zalo_harness_command("/duyet_tin")
        self.assertIn("HÀNG ĐỢI DUYỆT TIN NHẮN", out_list)

        out_td = zalo_webhook._handle_admin_zalo_harness_command("/tien_do")
        self.assertIn("UBND", out_td)
        self.assertIn("BXDD", out_td)

        pending = db_service.list_outbound_messages(status="PENDING_APPROVAL")
        out_huy = zalo_webhook._handle_admin_zalo_harness_command(f"/duyet_tin huy {pending[0]['msg_id']} test")
        self.assertIn("Đã huỷ tin", out_huy)

    def test_24_harness_api_enforces_admin_rbac(self):
        client = TestClient(app)
        self.assertIn(client.get("/api/harness/liaisons").status_code, (401, 403))
        self.assertIn(client.get("/api/harness/outbox").status_code, (401, 403))
        self.assertIn(client.post("/api/harness/campaigns", json={"ten_chien_dich": "Test"}).status_code, (401, 403))

    def test_25_mandatory_ubnd_gate_and_hd05_docx_synthesis(self):
        res = harness_service.create_campaign_and_draft_outbox("Báo cáo tuần 52 Tổng hợp", agency_codes=["UBND", "UBKT"])
        cid = res["campaign"]["campaign_id"]

        # Chưa có UBND -> bị chốt chặn cứng từ chối tổng hợp
        blocked = harness_service.synthesize_campaign_draft_docx(cid, force=False, upload_to_drive_urgent=False)
        self.assertFalse(blocked["success"])
        self.assertTrue(blocked["blocked_by_mandatory_gate"])

        # Nộp đủ UBND và UBKT -> tổng hợp xuất file .docx chuẩn HD 05 thành công!
        targets = {t["co_quan_code"]: t for t in db_service.list_collection_targets(cid)}
        with patch.object(harness_service, "notify_admin_zalo"):
            intake_analyzer.analyze_inbound_reply(
                targets["UBND"],
                raw_text="Kinh tế nông nghiệp ổn định; thu ngân sách 15 tỷ đồng, giải ngân đầu tư công 80%; đất đai GPMB đúng tiến độ; an sinh xã hội và chuyển đổi số hành chính công đạt 96%.",
            )
            intake_analyzer.analyze_inbound_reply(targets["UBKT"], raw_text="Không phát sinh vụ việc mới.")

        ok_syn = harness_service.synthesize_campaign_draft_docx(cid, force=False, upload_to_drive_urgent=False)
        self.assertTrue(ok_syn["success"])
        out_path = Path(ok_syn["output_file_path"])
        self.assertTrue(out_path.exists())
        # Dọn file Word test vừa sinh để không để rác trong van_ban_du_thao/
        if out_path.exists():
            out_path.unlink()


if __name__ == "__main__":
    unittest.main()
