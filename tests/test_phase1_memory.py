#!/usr/bin/env python
# -*- coding: utf-8 -*-
"""
tests/test_phase1_memory.py
=============================
Kiểm thử toàn diện Pha 1 (Trí nhớ làm việc bền vững, Nhận diện cán bộ & Cảm biến Telemetry):
1. Migration an toàn phien_hoi_thoai_state (rolling_summary, summary_turn_count) & bảng agent_telemetry_events.
2. Bảo toàn rolling_summary khi gọi save_chat_session_state không truyền tham số mới.
3. Khôi phục history từ nhat_ky_hoi_thoai sau khi mất RAM (gỡ disclaimer/footer, bỏ qua tin MẬT).
4. Nén trượt _update_rolling_summary() giữ nguyên số hiệu văn bản và từ chối nội dung MẬT.
5. Nhận diện danh tính cán bộ (Identity-Aware Prompting) & tiêm rolling_summary vào _chat().
6. doc_linter.lint_and_fix_payload() sinh fix_events chuẩn, ghi telemetry LINTER_FIX/LINTER_WARN/CHAT_REVISE,
   gắn is_trusted=0 cho khách, chặn nội dung MẬT và tổng hợp get_telemetry_summary().
7. Tra cứu get_can_bo_by_zalo() và tránh khớp chuỗi rỗng.
"""

import asyncio
import os
import sqlite3
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import AsyncMock, patch

if hasattr(sys.stdout, "reconfigure"):
    sys.stdout.reconfigure(encoding="utf-8")

BASE_DIR = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(BASE_DIR))

from server import chat_engine
from server.services import db_service, doc_linter


class TestPhase1MemoryAndTelemetry(unittest.TestCase):
    def setUp(self):
        self._tmpdir = tempfile.TemporaryDirectory()
        self._orig_db_file = db_service.DB_FILE
        db_service.DB_FILE = Path(self._tmpdir.name) / "test_phase1.db"
        chat_engine.SESSIONS.clear()
        db_service.init_database()

    def tearDown(self):
        chat_engine.SESSIONS.clear()
        db_service.DB_FILE = self._orig_db_file
        self._tmpdir.cleanup()

    def test_01_schema_migration_and_preserve_summary(self):
        # Giả lập DB cũ chưa có cột rolling_summary / summary_turn_count
        legacy_db = Path(self._tmpdir.name) / "legacy.db"
        conn = sqlite3.connect(str(legacy_db))
        conn.execute("""
            CREATE TABLE phien_hoi_thoai_state (
                session_id TEXT PRIMARY KEY,
                attachments_json TEXT DEFAULT '[]',
                pending_json TEXT,
                awaiting TEXT,
                last_active REAL NOT NULL,
                updated_at TEXT DEFAULT CURRENT_TIMESTAMP
            );
        """)
        conn.commit()
        conn.close()

        db_service.DB_FILE = legacy_db
        db_service.init_database()

        with db_service.get_db_connection() as c:
            cols = {r["name"] for r in c.execute("PRAGMA table_info(phien_hoi_thoai_state);").fetchall()}
            self.assertIn("rolling_summary", cols)
            self.assertIn("summary_turn_count", cols)
            tbl = c.execute(
                "SELECT name FROM sqlite_master WHERE type='table' AND name='agent_telemetry_events';"
            ).fetchone()
            self.assertIsNotNone(tbl)

        # Lưu có rolling_summary rồi gọi lại kiểu cũ (không truyền 2 tham số mới)
        db_service.save_chat_session_state(
            "s-keep", [], None, None, rolling_summary="- Cán bộ: Nhắc KH 144-KH/ĐU", summary_turn_count=4
        )
        db_service.save_chat_session_state("s-keep", [{"name": "a.docx"}], None, "wf1")
        st = db_service.get_chat_session_state("s-keep")
        self.assertEqual(st["rolling_summary"], "- Cán bộ: Nhắc KH 144-KH/ĐU")
        self.assertEqual(st["summary_turn_count"], 4)
        self.assertEqual(len(st["attachments"]), 1)

    def test_02_restore_history_after_ram_clear_and_clear_session(self):
        sid = "zalo_test_restore"
        db_service.save_chat_log({
            "session_id": sid,
            "channel": "zalo",
            "ho_ten": "Ngô Hoàng Việt",
            "message_text": "Hỏi về Kế hoạch 144-KH/ĐU",
            "attachment_names": "kh144.pdf",
            "bot_reply": (
                "Kế hoạch 144-KH/ĐU giao Ban Xây dựng Đảng chủ trì.\n\n"
                "*Lưu ý: Cán bộ tham mưu chịu trách nhiệm toàn diện về tính chính xác và tính pháp lý của thông tin khi sử dụng thông tin từ AI.*\n"
                "🤖 *Trợ lý Chuyên viên ảo — VP Đảng uỷ xã Công Hải*"
            ),
        })
        # Lượt bị chặn độ MẬT phải bị bỏ qua khi khôi phục
        db_service.save_chat_log({
            "session_id": sid,
            "channel": "zalo",
            "message_text": "Đây là văn bản TỐI MẬT nội bộ",
            "bot_reply": "🔒 Từ chối xử lý văn bản mật.",
        })
        # Lượt thường thứ 2
        db_service.save_chat_log({
            "session_id": sid,
            "channel": "zalo",
            "message_text": "Hạn hoàn thành ngày nào?",
            "bot_reply": "Hạn hoàn thành trước ngày 25/12/2026.",
        })
        db_service.save_chat_session_state(
            sid, [], None, None, rolling_summary="- Cán bộ: Đang theo dõi KH 144-KH/ĐU", summary_turn_count=2
        )

        # Mô phỏng VPS restart / mất RAM
        chat_engine.SESSIONS.clear()
        _, s = chat_engine.get_session(sid)

        self.assertEqual(s["rolling_summary"], "- Cán bộ: Đang theo dõi KH 144-KH/ĐU")
        self.assertEqual(s["summary_turn_count"], 2)
        self.assertEqual(len(s["history"]), 4)
        self.assertIn("Kế hoạch 144-KH/ĐU", s["history"][0]["content"])
        self.assertIn("[Đính kèm: kh144.pdf]", s["history"][0]["content"])
        self.assertNotIn("Lưu ý: Cán bộ tham mưu", s["history"][1]["content"])
        self.assertNotIn("🤖", s["history"][1]["content"])
        self.assertEqual(s["history"][2]["content"], "Hạn hoàn thành ngày nào?")
        self.assertIn("25/12/2026", s["history"][3]["content"])

        # UUID mới sinh không bị truy vấn lịch sử rỗng sai
        new_sid, new_s = chat_engine.get_session(None)
        self.assertTrue(new_sid)
        self.assertEqual(new_s["history"], [])

        # Xoá lịch sử phiên (delete_logs_in_db=False) phải ghi rỗng rolling_summary xuống DB
        chat_engine.clear_session_history(sid, delete_logs_in_db=False)
        st_cleared = db_service.get_chat_session_state(sid)
        self.assertIsNotNone(st_cleared)
        self.assertEqual(st_cleared["rolling_summary"], "")
        self.assertEqual(st_cleared["summary_turn_count"], 0)

        # Xoá toàn bộ phiên (delete_logs_in_db=True) phải xoá hẳn bản ghi DB và đặt rỗng trên RAM
        chat_engine.clear_session_history(sid, delete_logs_in_db=True)
        self.assertIsNone(db_service.get_chat_session_state(sid))
        self.assertEqual(s["rolling_summary"], "")
        self.assertEqual(s["summary_turn_count"], 0)

    def test_03_rolling_summary_compression_and_secret_filter(self):
        _, s = chat_engine.get_session("s-roll")
        for i in range(1, 8):
            role = "user" if i % 2 == 1 else "assistant"
            msg = f"Lượt {i}: Văn bản số 10{i}-CV/ĐU hạn 2{i}/12/2026."
            if i == 1:
                msg = "Tài liệu TỐI MẬT số 99-CV/ĐU"
            s["history"].append({"role": role, "content": msg})
        # Thêm thêm để vượt RECENT_HISTORY_WINDOW (10)
        for i in range(8, 15):
            role = "user" if i % 2 == 1 else "assistant"
            s["history"].append({"role": role, "content": f"Lượt {i}: Theo dõi tiến độ thôn Kà Rôm."})

        chat_engine._update_rolling_summary(s)

        self.assertEqual(len(s["history"]), chat_engine.RECENT_HISTORY_WINDOW)
        self.assertEqual(s["summary_turn_count"], 4)
        self.assertIn("102-CV/ĐU", s["rolling_summary"])
        self.assertNotIn("TỐI MẬT", s["rolling_summary"])

    def test_04_identity_aware_and_summary_injection_in_chat(self):
        _, s = chat_engine.get_session("s-ident")
        s["can_bo"] = {
            "can_bo_id": "CB-ADMIN-01",
            "ho_ten": "Ngô Hoàng Việt",
            "chuc_vu": "Phó Chánh Văn phòng Đảng uỷ",
            "co_quan": "Văn phòng Đảng uỷ",
            "co_quan_code": "VPDU",
            "vai_tro": "admin",
        }
        s["rolling_summary"] = "- Cán bộ: Tra cứu Kế hoạch số 69-KH/ĐU."
        s["history"].append({"role": "user", "content": "Tóm tắt nhiệm vụ chính của kế hoạch đó?"})

        fake_ai = AsyncMock(return_value={"content": "Kế hoạch 69-KH/ĐU gồm 3 nhiệm vụ.", "web_sources": []})
        with patch.object(chat_engine.default_ai_client, "call_chat_async", fake_ai), \
             patch.object(chat_engine.default_ai_client, "get_last_web_sources", return_value=[]):
            asyncio.run(chat_engine._chat(s, "Tóm tắt nhiệm vụ chính của kế hoạch đó?"))

        called_msgs = fake_ai.call_args.args[0]
        system_joined = "\n".join(m["content"] for m in called_msgs if m["role"] == "system")
        self.assertIn("Ngô Hoàng Việt", system_joined)
        self.assertIn("Phó Chánh Văn phòng Đảng uỷ", system_joined)
        self.assertIn("Kế hoạch số 69-KH/ĐU", system_joined)

        # Kiểm tra nhánh khách vãng lai
        guest_prompt = chat_engine._build_cadre_identity_prompt(None)
        self.assertIn("Khách vãng lai", guest_prompt)

    def test_05_doc_linter_fix_events_and_telemetry(self):
        payload = {
            "doc_type": "CV",
            "co_quan_cap_tren": "ĐẢNG UỶ XÃ CÔNG HẢI",
            "co_quan_ban_hanh": "VĂN PHÒNG ĐẢNG UỶ",
            "trich_yeu": "V/v triển khai tại Tỉnh ủy Khánh Hòa",
            "kinh_gui": ["UBND huyện Thuận Bắc."],
            "noi_dung": ["Thực hiện ngày 5 tháng 3 năm 2026."],
            "tham_quyen": "VĂN PHÒNG ĐẢNG UỶ",
            "chuc_vu": "PHÓ CHÁNH VĂN PHÒNG",
            "nguoi_ky": "Ngô Hoàng Việt",
        }
        res = doc_linter.lint_and_fix_payload(payload)
        fix_codes = {e["code"] for e in res["fix_events"]}
        self.assertIn("PARTY_SPELLING", fix_codes)
        self.assertIn("CV_REMOVE_VV", fix_codes)
        self.assertIn("BODY_DATE_FORMAT", fix_codes)
        self.assertIn("VPDU_SIGNATURE_AUTH", fix_codes)
        self.assertIn("VPDU_AGENCY_HEADER", fix_codes)
        self.assertIn("CAP_HUYEN_RESIDUAL", fix_codes)

        # Ghi telemetry từ cán bộ đã đăng nhập (is_trusted=1)
        _, s_admin = chat_engine.get_session("s-tel-admin")
        s_admin["can_bo"] = {"can_bo_id": "CB-ADMIN-01", "vai_tro": "admin", "ho_ten": "Ngô Hoàng Việt"}
        chat_engine._apply_doc_linter(payload, source_text="", session=s_admin, emit_telemetry=True)
        chat_engine._record_revise_telemetry(
            s_admin, "party_doc", "CV", "Bổ sung Thường trực BCĐ 57 vào nơi nhận", "Đã cập nhật nơi nhận"
        )

        # Ghi telemetry từ khách (is_trusted=0)
        _, s_guest = chat_engine.get_session("s-tel-guest")
        chat_engine._record_revise_telemetry(
            s_guest, "party_doc", "CV", "Đổi thời hạn sang 30/12/2026", "Đã đổi hạn"
        )

        # Chặn nội dung MẬT
        sec_id = db_service.log_telemetry_event(
            event_type="CHAT_REVISE",
            rule_code="REVISE_GENERAL",
            detail={"instruction": "Tài liệu TỐI MẬT cần bảo vệ"},
        )
        self.assertEqual(sec_id, 0)

        # Tổng hợp chỉ tính trusted
        trusted_sum = db_service.get_telemetry_summary(days=30, trusted_only=True)
        all_sum = db_service.get_telemetry_summary(days=30, trusted_only=False)
        self.assertEqual(trusted_sum["by_event_type"].get("CHAT_REVISE"), 1)
        self.assertEqual(all_sum["by_event_type"].get("CHAT_REVISE"), 2)
        self.assertEqual(trusted_sum["recent_revisions"][0]["rule_code"], "REVISE_NOI_NHAN")
        self.assertGreaterEqual(trusted_sum["by_event_type"].get("LINTER_FIX", 0), 6)

    def test_06_get_can_bo_by_zalo(self):
        db_service.add_or_update_can_bo({
            "can_bo_id": "CB-ZALO-01",
            "ho_ten": "Nguyễn Văn Test",
            "chuc_vu": "Chuyên viên",
            "co_quan": "Văn phòng Đảng uỷ",
            "co_quan_code": "VPDU",
            "co_quan_loai": "co_quan_dang",
            "zalo_chat_id": "zchat-123",
            "zalo_user_id": "zuser-456",
            "so_dien_thoai": "0900000001",
            "vai_tro": "can_bo",
            "is_active": 1,
        })
        self.assertIsNotNone(db_service.get_can_bo_by_zalo("zchat-123", ""))
        self.assertIsNotNone(db_service.get_can_bo_by_zalo("", "zuser-456"))
        self.assertIsNone(db_service.get_can_bo_by_zalo("", ""))
        self.assertIsNone(db_service.get_can_bo_by_zalo("unknown", "unknown"))


if __name__ == "__main__":
    unittest.main()
