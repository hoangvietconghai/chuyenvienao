#!/usr/bin/env python
# -*- coding: utf-8 -*-
"""
tests/test_phase3_consolidator.py
===================================
Kiểm thử toàn diện Pha 3 (Sleep-Time Compute, Gold Diff ĐHTN & Duyệt học HITL `/duyet_hoc`):
1. CRUD hàng đợi `agent_learning_proposals`, chốt bảo mật MẬT/password/API key, duyệt FACT_ORG/EPISODE/SKILL_PATCH và chống nhắc lại khi đã REJECTED.
2. `run_sleep_consolidation()` tuân thủ OWASP ASI06 (chỉ quét `is_trusted=1`), gom cụm LINTER_FIX -> SKILL_PATCH, CHAT_REVISE -> EPISODE, idempotent & chạy decay.
3. Gold Diff: khớp dự thảo AI (.docx) với văn bản chính thức đã ký ĐHTN, phát hiện đổi Nơi nhận/phân công/deadline/thẩm quyền ký/căn cứ, chống trùng & chặn TỐI MẬT.
4. Lệnh Zalo Admin `/duyet_hoc` (`list`, `xem`, `dong_y`, `tu_choi`, `chay`) và RBAC trong `zalo_webhook.process_zalo_event()`.
5. Scheduler `check_nightly_memory_consolidation()` & `check_learning_proposals_digest()` chống spam bằng lock SQLite.
6. Router `/api/memory/proposals*` & `/api/memory/consolidate/run` đăng ký đầy đủ trong OpenAPI và hoạt động chuẩn.
7. MCP Server `tools/list` (9 công cụ, có `xem_de_xuat_hoc`) & `tools/call` cho `xem_de_xuat_hoc`.
"""

import asyncio
import json
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import AsyncMock, patch

from docx import Document
from fastapi import HTTPException

if hasattr(sys.stdout, "reconfigure"):
    sys.stdout.reconfigure(encoding="utf-8")

BASE_DIR = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(BASE_DIR))

from scripts import mcp_conghai_server
from server.routers import memory as memory_router
from server.routers import zalo_webhook
from server.services import db_service, memory_consolidator, memory_service, scheduler_service


class TestPhase3Consolidator(unittest.TestCase):
    def setUp(self):
        self._tmpdir = tempfile.TemporaryDirectory()
        self._orig_db_file = db_service.DB_FILE
        db_service.DB_FILE = Path(self._tmpdir.name) / "test_phase3.db"
        db_service.init_database()
        self.admin_user = {"can_bo_id": "CB-ADMIN-01", "ho_ten": "Ngô Hoàng Việt", "vai_tro": "admin"}

    def tearDown(self):
        db_service.DB_FILE = self._orig_db_file
        self._tmpdir.cleanup()

    def test_01_proposal_crud_secret_gate_and_hitl_approval(self):
        # Chốt chặn bảo mật
        for bad_text in (
            "Nội dung thuộc diện TỐI MẬT",
            "password=MatKhauSieuBiMat99",
            "AIzaSyA123456789012345678901234567890",
        ):
            with self.assertRaises(ValueError):
                memory_consolidator.create_or_update_proposal(
                    proposal_key=f"BAD:{bad_text[:8]}",
                    target_layer="EPISODE",
                    title="Đề xuất thử nghiệm",
                    rationale=bad_text,
                    proposed_payload={"category": "QA_CASE"},
                )

        # Tạo đề xuất FACT_ORG và duyệt -> ghi vào agent_memory_facts
        p_fact = memory_consolidator.create_or_update_proposal(
            proposal_key="FACT:TEST_1",
            target_layer="FACT_ORG",
            target_ref="12-QD/DU",
            title="Cập nhật đầu mối theo dõi CĐS",
            rationale="Có 3 ca xác nhận thay đổi đầu mối.",
            proposed_payload={
                "subject": "Ban Chỉ đạo 57",
                "predicate": "dau_moi_tong_hop",
                "object_value": "Văn phòng Đảng uỷ xã Công Hải",
                "valid_from": "2026-12-01",
                "pinned": 1,
            },
            evidence_count=3,
        )
        self.assertTrue(p_fact["created"])
        ap_fact = memory_consolidator.approve_proposal(p_fact["proposal_id"], reviewer="Ngô Hoàng Việt")
        self.assertEqual(ap_fact["status"], "APPLIED")
        self.assertTrue(ap_fact["applied_ref"].startswith("fact_id="))
        facts = memory_service.get_active_facts(scope="ORG", subject="Ban Chỉ đạo 57")
        self.assertTrue(any(f["predicate"] == "dau_moi_tong_hop" for f in facts))

        # Tạo đề xuất EPISODE và duyệt -> ghi vào agent_episodes
        p_ep = memory_consolidator.create_or_update_proposal(
            proposal_key="EP:TEST_1",
            target_layer="EPISODE",
            target_ref="45-CV/DU",
            title="Lưu kinh nghiệm soạn CV đôn đốc",
            rationale="Phát hiện từ Diff VB đã ký.",
            proposed_payload={
                "category": "DRAFT_STYLE",
                "doc_type": "CV",
                "context_summary": "Công văn đôn đốc nộp báo cáo tuần",
                "action_taken": "Ghi rõ hạn nộp trước 14:30 Thứ Sáu",
                "lesson_learned": "Luôn nêu rõ mốc giờ cụ thể trước thời điểm tổng hợp.",
                "tags": "don doc, bao cao tuan",
            },
            evidence_count=2,
        )
        ap_ep = memory_consolidator.approve_proposal(p_ep["proposal_id"], reviewer="Ngô Hoàng Việt", compute_embedding=False)
        self.assertEqual(ap_ep["status"], "APPLIED")
        self.assertTrue(ap_ep["applied_ref"].startswith("episode_id="))
        eps = memory_service.search_episodes("bao cao tuan", category="DRAFT_STYLE", use_vector=False)
        self.assertEqual(len(eps), 1)

        # Tạo đề xuất SKILL_PATCH -> duyệt chỉ chuyển APPROVED, KHÔNG đụng tới file SKILL.md
        skill_file = BASE_DIR / ".agents" / "skills" / "cong-van" / "SKILL.md"
        orig_mtime = skill_file.stat().st_mtime if skill_file.exists() else None
        p_sk = memory_consolidator.create_or_update_proposal(
            proposal_key="SKILL:TEST_1",
            target_layer="SKILL_PATCH",
            target_ref=".agents/skills/cong-van/SKILL.md",
            title="Bổ sung lưu ý trích yếu CV",
            rationale="Lặp lại 4 lần trong doc_linter.",
            proposed_payload={"rule_code": "CV_REMOVE_VV", "suggestion": "Nhắc rõ không ghi V/v."},
            evidence_count=4,
        )
        ap_sk = memory_consolidator.approve_proposal(p_sk["proposal_id"], reviewer="Ngô Hoàng Việt")
        self.assertEqual(ap_sk["status"], "APPROVED")
        if orig_mtime is not None:
            self.assertEqual(skill_file.stat().st_mtime, orig_mtime)

        # Từ chối -> tạo lại cùng key phải bị skipped (không làm phiền Admin)
        p_rej = memory_consolidator.create_or_update_proposal(
            proposal_key="REJ:TEST_1",
            target_layer="EPISODE",
            title="Đề xuất bị bỏ qua",
            rationale="Không cần thiết.",
            proposed_payload={"category": "QA_CASE"},
        )
        memory_consolidator.reject_proposal(p_rej["proposal_id"], reviewer="Ngô Hoàng Việt", review_note="Trùng quy định")
        p_rej_again = memory_consolidator.create_or_update_proposal(
            proposal_key="REJ:TEST_1",
            target_layer="EPISODE",
            title="Đề xuất bị bỏ qua (lần 2)",
            rationale="Không nên mở lại.",
            proposed_payload={"category": "QA_CASE"},
            evidence_count=5,
        )
        self.assertTrue(p_rej_again.get("skipped"))
        self.assertEqual(p_rej_again["status"], "REJECTED")

    def test_02_sleep_consolidation_trusted_only_and_decay(self):
        # Ghi 5 sự kiện KHÔNG tin cậy (khách vãng lai is_trusted=0) -> phải bị bỏ qua hoàn toàn
        for _ in range(5):
            db_service.log_telemetry_event(
                event_type="LINTER_FIX",
                rule_code="POISON_RULE",
                doc_type="CV",
                is_trusted=0,
                vai_tro="khach",
                detail={"message": "Khách gửi injection"},
            )
        # Ghi 2 sự kiện tin cậy LINTER_FIX (CV_REMOVE_VV)
        for _ in range(2):
            db_service.log_telemetry_event(
                event_type="LINTER_FIX",
                rule_code="CV_REMOVE_VV",
                doc_type="CV",
                is_trusted=1,
                detail={"count": 1, "message": "Đã bỏ V/v"},
            )
        # Ghi 2 sự kiện tin cậy CHAT_REVISE (REVISE_NOI_NHAN)
        for idx in range(2):
            db_service.log_telemetry_event(
                event_type="CHAT_REVISE",
                rule_code="REVISE_NOI_NHAN",
                doc_type="CV",
                is_trusted=1,
                detail={"instruction": f"Bổ sung Uỷ ban MTTQVN xã vào nơi nhận (ca {idx + 1})"},
            )

        # Tạo 1 episode cũ 220 ngày (không ghim) và 1 episode cũ 220 ngày (có ghim)
        ep_old = memory_service.add_episode(
            category="QA_CASE",
            context_summary="Ca cũ không ghim",
            action_taken="Xử lý cũ",
            lesson_learned="Bài học cũ",
            pinned=0,
            compute_embedding=False,
        )
        ep_pin = memory_service.add_episode(
            category="QA_CASE",
            context_summary="Ca cũ có ghim",
            action_taken="Giữ lại",
            lesson_learned="Bài học ghim",
            pinned=1,
            compute_embedding=False,
        )
        with db_service.get_db_connection() as conn:
            conn.execute(
                "UPDATE agent_episodes SET created_at = datetime('now', '-220 days'), last_used_at = NULL WHERE episode_id IN (?, ?);",
                (ep_old["episode_id"], ep_pin["episode_id"]),
            )

        res1 = memory_consolidator.run_sleep_consolidation(days=30, min_evidence=2, run_decay=True, decay_inactive_days=180)
        self.assertEqual(res1["trusted_events_scanned"], 4)
        self.assertEqual(res1["proposals_created"], 2)
        self.assertEqual(res1["decay"]["archived_episodes"], 1)

        pending = memory_consolidator.list_proposals(status="PENDING_REVIEW")
        keys = {p["proposal_key"] for p in pending}
        self.assertIn("TELEMETRY:LINTER_FIX:CV_REMOVE_VV:CV", keys)
        self.assertIn("REVISE:REVISE_NOI_NHAN:CV", keys)
        self.assertFalse(any("POISON_RULE" in k for k in keys))

        # Chạy lần 2 phải idempotent (không tạo đề xuất trùng)
        res2 = memory_consolidator.run_sleep_consolidation(days=30, min_evidence=2, run_decay=False)
        self.assertEqual(res2["proposals_created"], 0)
        self.assertEqual(res2["proposals_updated"], 2)

    def test_03_gold_diff_docx_matching_and_secret_block(self):
        drafts_root = Path(self._tmpdir.name) / "van_ban_du_thao"
        cv_dir = drafts_root / "Cong_van"
        cv_dir.mkdir(parents=True, exist_ok=True)

        draft_path = cv_dir / "CV trien khai NQ 19 TU ve CDS.docx"
        doc = Document()
        doc.add_paragraph("ĐẢNG UỶ XÃ CÔNG HẢI")
        doc.add_paragraph("Công văn triển khai thực hiện Nghị quyết số 19-NQ/TU của Tỉnh uỷ về chuyển đổi số.")
        doc.add_paragraph("Giao UBND xã triển khai thực hiện và báo cáo trước ngày 20/12/2026.")
        doc.add_paragraph("T/M BAN THƯỜNG VỤ")
        doc.add_paragraph("Nơi nhận:\n- Như trên;\n- Lưu Văn phòng Đảng uỷ.")
        doc.save(str(draft_path))

        signed_text = (
            "ĐẢNG UỶ XÃ CÔNG HẢI\n"
            "Số 215-CV/ĐU\n"
            "Triển khai thực hiện Nghị quyết số 19-NQ/TU ngày 10/11/2026 của Tỉnh uỷ và Kế hoạch 144-KH/ĐU về chuyển đổi số.\n"
            "Giao UBND xã và Uỷ ban MTTQ Việt Nam xã phối hợp tuyên truyền, báo cáo trước ngày 25/12/2026.\n"
            "T/L BAN THƯỜNG VỤ\n"
            "Nơi nhận:\n"
            "- Như trên;\n"
            "- Thường trực Đảng uỷ;\n"
            "- Uỷ ban Kiểm tra Đảng uỷ;\n"
            "- Lưu Văn phòng Đảng uỷ.\n"
        )

        diff_res = memory_consolidator.compare_signed_doc_with_local_drafts(
            so_ky_hieu="215-CV/ĐU",
            doc_type="CV",
            trich_yeu="Triển khai Nghị quyết số 19-NQ/TU về chuyển đổi số",
            signed_text=signed_text,
            eoffice_id="EOFFICE-215",
            drafts_root=drafts_root,
        )
        self.assertTrue(diff_res["ok"])
        self.assertTrue(diff_res["matched"])
        self.assertEqual(diff_res["draft_name"], draft_path.name)
        codes = {c["rule_code"] for c in diff_res["changes"]}
        self.assertIn("DIFF_NOI_NHAN", codes)
        self.assertIn("DIFF_PHAN_CONG", codes)
        self.assertIn("DIFF_DEADLINE", codes)
        self.assertIn("DIFF_THAM_QUYEN", codes)
        self.assertIn("DIFF_CAN_CU", codes)
        self.assertTrue(diff_res["proposal"]["created"])

        # Gọi lặp lại cùng eoffice_id -> chống phân tích trùng
        dup_res = memory_consolidator.analyze_draft_vs_signed_diff(
            so_ky_hieu="215-CV/ĐU",
            doc_type="CV",
            trich_yeu="Triển khai Nghị quyết số 19-NQ/TU về chuyển đổi số",
            signed_text=signed_text,
            draft_text="Noi dung gia",
            eoffice_id="EOFFICE-215",
        )
        self.assertTrue(dup_res.get("already_analyzed"))

        # Chốt chặn TỐI MẬT
        sec_res = memory_consolidator.analyze_draft_vs_signed_diff(
            so_ky_hieu="216-CV/ĐU",
            doc_type="CV",
            trich_yeu="TỐI MẬT - bảo vệ nội bộ",
            signed_text="Nội dung thuộc danh mục TỐI MẬT",
            draft_text="Bản nháp",
            eoffice_id="EOFFICE-216",
        )
        self.assertFalse(sec_res["ok"])
        self.assertEqual(sec_res["skipped_reason"], "SECRET_BLOCKED")

    def test_04_zalo_duyet_hoc_command_and_rbac(self):
        p = memory_consolidator.create_or_update_proposal(
            proposal_key="ZALO:PROP:1",
            target_layer="EPISODE",
            title="Kinh nghiệm kiểm tra nơi nhận",
            rationale="Bổ sung Thường trực Đảng uỷ.",
            proposed_payload={
                "category": "DRAFT_STYLE",
                "doc_type": "CV",
                "context_summary": "CV giao việc",
                "action_taken": "Thêm Thường trực Đảng uỷ",
                "lesson_learned": "Luôn kiểm tra nơi nhận cấp trên nội bộ.",
            },
            evidence_count=2,
        )
        pid = p["proposal_id"]

        # Test command handler trực tiếp
        list_txt = memory_consolidator.handle_admin_zalo_duyet_hoc("/duyet_hoc")
        self.assertIn(f"#{pid}", list_txt)
        detail_txt = memory_consolidator.handle_admin_zalo_duyet_hoc(f"/duyet_hoc xem {pid}")
        self.assertIn("CHI TIẾT ĐỀ XUẤT", detail_txt)
        approve_txt = memory_consolidator.handle_admin_zalo_duyet_hoc(f"/duyet_hoc dong_y {pid}", reviewer_name="Ngô Hoàng Việt")
        self.assertIn("APPLIED", approve_txt)
        run_txt = memory_consolidator.handle_admin_zalo_duyet_hoc("/duyet_hoc chay")
        self.assertIn("SLEEP-TIME COMPUTE", run_txt)

        # Test RBAC trong zalo_webhook.process_zalo_event
        sent_messages = []

        def fake_send(cid, msg):
            sent_messages.append((str(cid), msg))

        non_admin_payload = {
            "event_name": "user_send_text",
            "message": {"chat": {"id": "guest_999"}, "from": {"id": "guest_999", "display_name": "Khách"}, "text": "/duyet_hoc"},
        }
        admin_payload = {
            "event_name": "user_send_text",
            "message": {"chat": {"id": "admin_001"}, "from": {"id": "admin_001", "display_name": "Admin"}, "text": "/duyet_hoc"},
        }

        with patch.object(zalo_webhook, "ADMIN_ZALO_IDS", ["admin_001"]), \
             patch.object(zalo_webhook, "send_message", side_effect=fake_send), \
             patch.object(zalo_webhook, "send_typing_action"), \
             patch.object(zalo_webhook.chat_engine, "handle_chat", new_callable=AsyncMock) as mock_chat:
            asyncio.run(zalo_webhook.process_zalo_event(non_admin_payload))
            asyncio.run(zalo_webhook.process_zalo_event(admin_payload))
            mock_chat.assert_not_awaited()

        self.assertEqual(len(sent_messages), 2)
        self.assertIn("🔒", sent_messages[0][1])
        self.assertIn("ĐỀ XUẤT TỰ HỌC", sent_messages[1][1])

    def test_05_scheduler_consolidation_and_digest_locks(self):
        # Đủ 2 sự kiện tin cậy để consolidation tạo 1 đề xuất
        for _ in range(2):
            db_service.log_telemetry_event(
                event_type="LINTER_WARN",
                rule_code="DEADLINE_WEEKEND",
                doc_type="CV",
                is_trusted=1,
            )

        res1 = asyncio.run(scheduler_service.check_nightly_memory_consolidation())
        self.assertTrue(res1["ok"])
        self.assertEqual(res1["proposals_created"], 1)

        # Chạy lần 2 cùng ngày -> bị khoá lock chống lặp
        res2 = asyncio.run(scheduler_service.check_nightly_memory_consolidation())
        self.assertTrue(res2.get("skipped"))

        sent_digest = []
        with patch.object(scheduler_service, "ENABLE_ZALO_REMINDERS", True), \
             patch.object(scheduler_service, "ADMIN_ZALO_IDS", ["admin_001"]), \
             patch.object(scheduler_service.zalo_api, "send_message", side_effect=lambda c, m: sent_digest.append((c, m))):
            ok1 = asyncio.run(scheduler_service.check_learning_proposals_digest())
            ok2 = asyncio.run(scheduler_service.check_learning_proposals_digest())

        self.assertTrue(ok1)
        self.assertFalse(ok2)  # Anti-spam lock
        self.assertEqual(len(sent_digest), 1)
        self.assertIn("DEADLINE_WEEKEND", sent_digest[0][1])

    def test_06_memory_router_proposals_and_openapi(self):
        from server import app as main_app

        paths = main_app.app.openapi()["paths"]
        for expected_path in (
            "/api/memory/proposals",
            "/api/memory/proposals/{proposal_id}/approve",
            "/api/memory/proposals/{proposal_id}/reject",
            "/api/memory/consolidate/run",
        ):
            self.assertIn(expected_path, paths)

        # Chạy trực tiếp endpoint handler với quyền Admin
        run_res = asyncio.run(
            memory_router.run_sleep_consolidation_endpoint(
                memory_router.ConsolidateRunRequest(days=30, min_evidence=2, run_decay=False),
                admin=self.admin_user,
            )
        )
        self.assertTrue(run_res["success"])

        p = memory_consolidator.create_or_update_proposal(
            proposal_key="API:PROP:1",
            target_layer="SKILL_PATCH",
            target_ref=".agents/skills/cong-van/SKILL.md",
            title="Kiểm thử API duyệt đề xuất",
            rationale="Bằng chứng kiểm thử.",
            proposed_payload={"rule_code": "TEST_API"},
        )
        list_res = asyncio.run(memory_router.list_learning_proposals_endpoint(admin=self.admin_user))
        self.assertEqual(list_res["count"], 1)

        rej_res = asyncio.run(
            memory_router.reject_learning_proposal_endpoint(
                p["proposal_id"],
                memory_router.ProposalReviewRequest(review_note="Từ chối thử"),
                admin=self.admin_user,
            )
        )
        self.assertEqual(rej_res["status"], "REJECTED")

        with self.assertRaises(HTTPException) as ctx:
            asyncio.run(
                memory_router.approve_learning_proposal_endpoint(
                    99999,
                    memory_router.ProposalReviewRequest(),
                    admin=self.admin_user,
                )
            )
        self.assertEqual(ctx.exception.status_code, 404)

    def test_07_mcp_xem_de_xuat_hoc(self):
        tools_resp = mcp_conghai_server.handle_jsonrpc_request({"jsonrpc": "2.0", "id": 1, "method": "tools/list"})
        tool_names = [t["name"] for t in tools_resp["result"]["tools"]]
        self.assertGreaterEqual(len(tool_names), 9)
        self.assertIn("xem_de_xuat_hoc", tool_names)

        memory_consolidator.create_or_update_proposal(
            proposal_key="MCP:PROP:1",
            target_layer="SKILL_PATCH",
            target_ref=".agents/skills/ke-hoach/SKILL.md",
            title="Đề xuất hiển thị trên MCP",
            rationale="Test MCP tool xem_de_xuat_hoc.",
            proposed_payload={"doc_type": "KH"},
        )
        call_resp = mcp_conghai_server.handle_jsonrpc_request({
            "jsonrpc": "2.0",
            "id": 2,
            "method": "tools/call",
            "params": {"name": "xem_de_xuat_hoc", "arguments": {"status": "PENDING_REVIEW", "limit": 5, "local_only": True}},
        })
        self.assertFalse(call_resp["result"]["isError"])
        data = json.loads(call_resp["result"]["content"][0]["text"])
        self.assertTrue(data["ok"])
        self.assertEqual(data["count"], 1)
        self.assertEqual(data["proposals"][0]["proposal_key"], "MCP:PROP:1")


if __name__ == "__main__":
    unittest.main()
