#!/usr/bin/env python
# -*- coding: utf-8 -*-
"""
tests/test_phase2_memory.py
=============================
Kiểm thử toàn diện Pha 2 (Trí nhớ Thực thể Lưỡng thời, Kinh nghiệm Ca & MCP / ĐHTN):
1. seed_default_org_facts() (idempotent) + truy vấn lưỡng thời as_of_date (23 chi bộ cũ vs 22 chi bộ + 01 ĐB Quân sự).
2. Cô lập tuyệt đối CADRE giữa các cán bộ & chặn dữ liệu MẬT / mật khẩu / API key.
3. Hybrid Retrieval cho agent_episodes (FTS5 có dấu & không dấu + Vector RRF mock) + suggest_dhtn_routing().
4. Cơ chế quên có chủ đích decay_stale_memories() bảo toàn bản ghi pinned=1.
5. Tiêm ngữ cảnh trí nhớ Pha 2 vào chat_engine._chat() & 2 công cụ MCP mới (tra_tri_nho, ghi_nhan_kinh_nghiem).
6. Phân quyền RBAC trên router /api/memory/* và đăng ký đầy đủ 8 endpoints trong OpenAPI.
"""

import asyncio
import json
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import AsyncMock, patch

from fastapi import HTTPException

if hasattr(sys.stdout, "reconfigure"):
    sys.stdout.reconfigure(encoding="utf-8")

BASE_DIR = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(BASE_DIR))

from scripts import mcp_conghai_server
from server import chat_engine
from server.routers import memory as memory_router
from server.services import db_service, embedding_service, memory_service


class TestPhase2Memory(unittest.TestCase):
    def setUp(self):
        self._tmpdir = tempfile.TemporaryDirectory()
        self._orig_db_file = db_service.DB_FILE
        db_service.DB_FILE = Path(self._tmpdir.name) / "test_phase2.db"
        chat_engine.SESSIONS.clear()
        db_service.init_database()

        # Tạo 2 cán bộ thử nghiệm phục vụ test cô lập CADRE (bật foreign keys)
        for cid, name, role in (
            ("CB-TEST-A", "Đồng chí A", "can_bo"),
            ("CB-TEST-B", "Đồng chí B", "can_bo"),
        ):
            db_service.add_or_update_can_bo({
                "can_bo_id": cid,
                "ho_ten": name,
                "chuc_vu": "Chuyên viên",
                "co_quan": "Văn phòng Đảng uỷ",
                "co_quan_code": "VPDU",
                "co_quan_loai": "co_quan_dang",
                "vai_tro": role,
                "is_active": 1,
            })

    def tearDown(self):
        chat_engine.SESSIONS.clear()
        db_service.DB_FILE = self._orig_db_file
        self._tmpdir.cleanup()

    def test_01_bitemporal_facts_seed_and_supersede(self):
        created_1 = memory_service.seed_default_org_facts()
        created_2 = memory_service.seed_default_org_facts()
        self.assertGreaterEqual(created_1, 6)
        self.assertEqual(created_2, 0)  # Idempotent

        # Truy vấn lịch sử ngày 15/08/2026 -> phải thấy mốc 23 chi bộ cũ
        old_facts = memory_service.get_active_facts(
            scope="ORG", as_of_date="2026-08-15", subject="Đảng bộ xã Công Hải"
        )
        self.assertTrue(any("23 chi bộ" in f["object_value"] for f in old_facts))
        self.assertFalse(any("01 Đảng bộ Quân sự" in f["object_value"] for f in old_facts))

        # Truy vấn hiện tại -> phải thấy 22 chi bộ + 01 Đảng bộ Quân sự
        cur_facts = memory_service.get_active_facts(scope="ORG", subject="Đảng bộ xã Công Hải")
        self.assertTrue(any("22 chi bộ" in f["object_value"] and "01 Đảng bộ Quân sự" in f["object_value"] for f in cur_facts))

        # Cập nhật sự thật mới -> bản cũ chuyển SUPERSEDED kèm valid_to
        r1 = memory_service.upsert_memory_fact(
            scope="ORG",
            subject="Ban Chỉ đạo 57",
            predicate="thu_ky_to_giup_viec",
            object_value="Đồng chí X",
            valid_from="2026-01-01",
            source_ref="01-QD/DU",
        )
        r2 = memory_service.upsert_memory_fact(
            scope="ORG",
            subject="Ban Chỉ đạo 57",
            predicate="thu_ky_to_giup_viec",
            object_value="Đồng chí Y",
            valid_from="2026-06-01",
            source_ref="15-QD/DU",
        )
        self.assertTrue(r1["created"])
        self.assertTrue(r2["created"])
        self.assertIn(r1["fact_id"], r2["superseded_ids"])

        # Kiểm tra bản cũ có valid_to = 2026-05-31
        hist_old = memory_service.get_active_facts(scope="ORG", as_of_date="2026-05-31", subject="Ban Chỉ đạo 57")
        self.assertEqual(len(hist_old), 1)
        self.assertEqual(hist_old[0]["object_value"], "Đồng chí X")
        self.assertEqual(hist_old[0]["status"], "SUPERSEDED")
        self.assertEqual(hist_old[0]["valid_to"], "2026-05-31")

        # Idempotent nếu nạp lại đúng giá trị hiện hành
        r3 = memory_service.upsert_memory_fact(
            scope="ORG",
            subject="Ban Chỉ đạo 57",
            predicate="thu_ky_to_giup_viec",
            object_value="Đồng chí Y",
            valid_from="2026-06-01",
        )
        self.assertFalse(r3["created"])
        self.assertEqual(r3["fact_id"], r2["fact_id"])

    def test_02_cadre_isolation_and_secret_gatekeeper(self):
        memory_service.upsert_memory_fact(
            scope="CADRE",
            owner_can_bo_id="CB-TEST-A",
            subject="Phong cách",
            predicate="dinh_dang_bao_cao",
            object_value="Ưu tiên bảng 3 cột ngắn gọn.",
        )
        memory_service.upsert_memory_fact(
            scope="CADRE",
            owner_can_bo_id="CB-TEST-B",
            subject="Phong cách",
            predicate="dinh_dang_bao_cao",
            object_value="Ưu tiên diễn giải chi tiết theo thôn Raglai.",
        )

        facts_a = memory_service.get_active_facts(scope="CADRE", owner_can_bo_id="CB-TEST-A")
        facts_b = memory_service.get_active_facts(scope="CADRE", owner_can_bo_id="CB-TEST-B")
        facts_none = memory_service.get_active_facts(scope="CADRE", owner_can_bo_id=None)

        self.assertEqual(len(facts_a), 1)
        self.assertIn("3 cột", facts_a[0]["object_value"])
        self.assertEqual(len(facts_b), 1)
        self.assertIn("Raglai", facts_b[0]["object_value"])
        self.assertEqual(facts_none, [])

        # Secret Gatekeeper: chặn MẬT, mật khẩu, API key
        for bad_val in (
            "Nội dung thuộc danh mục TỐI MẬT",
            "password=SuperSecretValue123",
            "Key là AIzaSyD123456789012345678901234567890",
        ):
            with self.assertRaises(ValueError):
                memory_service.upsert_memory_fact(
                    scope="ORG", subject="Test", predicate="bad", object_value=bad_val
                )
            with self.assertRaises(ValueError):
                memory_service.add_episode(
                    category="QA_CASE",
                    context_summary="Kiểm tra mật",
                    action_taken="Chặn",
                    lesson_learned=bad_val,
                    compute_embedding=False,
                )

    def test_03_episodes_fts5_hybrid_and_dhtn_routing(self):
        vec_land = [1.0, 0.0, 0.0, 0.0]
        vec_cds = [0.0, 1.0, 0.0, 0.0]

        ep1 = memory_service.add_episode(
            category="DHTN_ROUTING",
            doc_type="CV",
            context_summary="Sở Tài nguyên gửi công văn bồi thường GPMB hồ Sông Trâu",
            action_taken="Chuyển Katơr Vế theo dõi phối hợp UBND xã",
            lesson_learned="Văn bản đất đai, GPMB giao chuyên viên phụ trách mảng kinh tế - đất đai.",
            tags="dat dai, gpmb, song trau",
            compute_embedding=False,
            embedding_blob=embedding_service.pack_embedding(vec_land),
            embedding_dim=4,
            embedding_model="mock-4d",
        )
        memory_service.add_episode(
            category="DHTN_ROUTING",
            doc_type="KH",
            context_summary="Tỉnh uỷ gửi kế hoạch chuyển đổi số và Đề án 06",
            action_taken="Dừng chờ ý kiến đồng chí Ngô Hoàng Việt",
            lesson_learned="Mọi văn bản CĐS / BCĐ 57 không giao chuyên viên khác.",
            tags="cds, de an 06, bcd 57",
            compute_embedding=False,
            embedding_blob=embedding_service.pack_embedding(vec_cds),
            embedding_dim=4,
            embedding_model="mock-4d",
        )

        # Tìm kiếm FTS5 không dấu (tắt vector để test thuần lexical)
        hits_nd = memory_service.search_episodes(
            "boi thuong song trau", category="DHTN_ROUTING", top_k=2, use_vector=False, increment_hit=True
        )
        self.assertGreaterEqual(len(hits_nd), 1)
        self.assertEqual(hits_nd[0]["episode_id"], ep1["episode_id"])
        self.assertEqual(hits_nd[0]["hit_count"], 1)

        # Tìm kiếm Hybrid RRF với mock vector (không cần từ khoá trùng FTS5)
        fake_q_blob = embedding_service.pack_embedding([0.95, 0.05, 0.0, 0.0])
        with patch.object(
            embedding_service, "get_embedding_with_meta", return_value=(fake_q_blob, "mock-4d", 4)
        ):
            hits_hyb = memory_service.search_episodes("giải phóng mặt bằng thu hồi đất", category="DHTN_ROUTING", top_k=2, use_vector=True)
        self.assertEqual(hits_hyb[0]["episode_id"], ep1["episode_id"])
        self.assertIn("vector_score", hits_hyb[0])

        # Gợi ý phân luồng ĐHTN
        memory_service.seed_default_org_facts()
        routing = memory_service.suggest_dhtn_routing(
            trich_yeu="Rà soát hồ sơ đất đai vùng hồ Sông Trâu",
            co_quan_gui="Sở Tài nguyên",
            use_vector=False,
        )
        self.assertTrue(routing["has_precedent"])
        self.assertGreaterEqual(len(routing["routing_facts"]), 1)

        # Archive gỡ khỏi FTS5
        self.assertTrue(memory_service.archive_episode(ep1["episode_id"]))
        hits_after = memory_service.search_episodes("boi thuong song trau", category="DHTN_ROUTING", use_vector=False)
        self.assertFalse(any(h["episode_id"] == ep1["episode_id"] for h in hits_after))

    def test_04_decay_stale_memories(self):
        old_ep = memory_service.add_episode(
            category="QA_CASE",
            context_summary="Ca cũ không ghim",
            action_taken="Trả lời mẫu",
            lesson_learned="Bài học tạm thời",
            pinned=0,
            compute_embedding=False,
        )
        pin_ep = memory_service.add_episode(
            category="QA_CASE",
            context_summary="Ca cốt lõi đã ghim",
            action_taken="Trả lời chuẩn",
            lesson_learned="Bài học lâu dài",
            pinned=1,
            compute_embedding=False,
        )
        old_fact = memory_service.upsert_memory_fact(
            scope="ORG", subject="Test", predicate="temp", object_value="Giá trị cũ", pinned=0
        )

        # Tua ngược timestamp 250 ngày
        with db_service.get_db_connection() as conn:
            conn.execute(
                "UPDATE agent_episodes SET created_at = datetime('now', '-250 days'), last_used_at = NULL WHERE episode_id IN (?, ?);",
                (old_ep["episode_id"], pin_ep["episode_id"]),
            )
            conn.execute(
                "UPDATE agent_memory_facts SET updated_at = datetime('now', '-250 days') WHERE fact_id = ?;",
                (old_fact["fact_id"],),
            )

        decayed = memory_service.decay_stale_memories(inactive_days=180)
        self.assertEqual(decayed["archived_episodes"], 1)
        self.assertEqual(decayed["archived_facts"], 1)

        remaining = memory_service.search_episodes("", category="QA_CASE", top_k=5, use_vector=False)
        rem_ids = {r["episode_id"] for r in remaining}
        self.assertIn(pin_ep["episode_id"], rem_ids)
        self.assertNotIn(old_ep["episode_id"], rem_ids)

    def test_05_chat_engine_memory_injection_and_mcp_tools(self):
        memory_service.seed_default_org_facts()
        memory_service.upsert_memory_fact(
            scope="CADRE",
            owner_can_bo_id="CB-TEST-A",
            subject="Ưu tiên",
            predicate="cach_trinh_bay",
            object_value="Luôn tóm tắt gọn trong 3 gạch đầu dòng.",
        )
        memory_service.add_episode(
            category="QA_CASE",
            doc_type="CV",
            context_summary="Hỏi về quy trình lấy ý kiến BTV đối với dự thảo",
            action_taken="Không tạo mẫu phiếu giấy thừa, chỉ xuất CV góp ý BTV",
            lesson_learned="Bỏ hoàn toàn Phiếu xin ý kiến BTV giấy.",
            tags="btv, lay y kien, phieu gop y",
            compute_embedding=False,
        )

        _, s = chat_engine.get_session("s-mem-chat")
        s["can_bo"] = {
            "can_bo_id": "CB-TEST-A",
            "ho_ten": "Đồng chí A",
            "chuc_vu": "Chuyên viên",
            "co_quan": "Văn phòng Đảng uỷ",
            "co_quan_code": "VPDU",
            "vai_tro": "can_bo",
        }
        s["history"].append({"role": "user", "content": "Quy trình lấy ý kiến BTV dự thảo như thế nào?"})

        fake_ai = AsyncMock(return_value={"content": "Xuất CV góp ý BTV, không tạo phiếu giấy.", "web_sources": []})
        with patch.object(chat_engine.default_ai_client, "call_chat_async", fake_ai), \
             patch.object(chat_engine.default_ai_client, "get_last_web_sources", return_value=[]):
            asyncio.run(chat_engine._chat(s, "Quy trình lấy ý kiến BTV dự thảo như thế nào?"))

        called_msgs = fake_ai.call_args.args[0]
        sys_text = "\n".join(m["content"] for m in called_msgs if m["role"] == "system")
        self.assertIn("TRÍ NHỚ VẬN HÀNH & KINH NGHIỆM THỰC CHIẾN", sys_text)
        self.assertIn("07-ĐA/ĐU", sys_text)
        self.assertIn("3 gạch đầu dòng", sys_text)
        self.assertIn("Bỏ hoàn toàn Phiếu xin ý kiến BTV giấy", sys_text)

        # Kiểm tra MCP Server đủ 8 công cụ & gọi tra_tri_nho / ghi_nhan_kinh_nghiem
        list_resp = mcp_conghai_server.handle_jsonrpc_request({"jsonrpc": "2.0", "id": 1, "method": "tools/list"})
        tool_names = {t["name"] for t in list_resp["result"]["tools"]}
        self.assertGreaterEqual(len(tool_names), 8)
        self.assertIn("tra_tri_nho", tool_names)
        self.assertIn("ghi_nhan_kinh_nghiem", tool_names)

        with patch.object(embedding_service, "get_embedding_with_meta", return_value=(None, "", 0)), \
             patch.object(mcp_conghai_server, "_call_vps_memory_api", return_value={"used": False, "fallback_reason": "unit_test_isolated"}):
            add_resp = mcp_conghai_server.handle_jsonrpc_request({
                "jsonrpc": "2.0",
                "id": 2,
                "method": "tools/call",
                "params": {
                    "name": "ghi_nhan_kinh_nghiem",
                    "arguments": {
                        "category": "DHTN_ROUTING",
                        "context_summary": "Văn bản kiểm tra giám sát từ UBKT Tỉnh uỷ",
                        "action_taken": "Chuyển Cơ quan UBKT Đảng uỷ xã chủ trì",
                        "lesson_learned": "Mọi VB kiểm tra giám sát ưu tiên giao UBKT.",
                        "doc_type": "CV",
                    },
                },
            })
            self.assertFalse(add_resp["result"]["isError"])

            query_resp = mcp_conghai_server.handle_jsonrpc_request({
                "jsonrpc": "2.0",
                "id": 3,
                "method": "tools/call",
                "params": {
                    "name": "tra_tri_nho",
                    "arguments": {"query": "UBKT kiem tra giam sat", "category": "DHTN_ROUTING"},
                },
            })
        self.assertFalse(query_resp["result"]["isError"])
        parsed = json.loads(query_resp["result"]["content"][0]["text"])
        self.assertGreaterEqual(len(parsed["similar_episodes"]), 1)
        self.assertGreaterEqual(len(parsed["org_facts"]), 1)

    def test_06_memory_router_rbac_and_openapi(self):
        from server.app import app
        paths = app.openapi()["paths"]
        expected = {
            "/api/memory/facts",
            "/api/memory/facts/{fact_id}",
            "/api/memory/episodes/search",
            "/api/memory/episodes",
            "/api/memory/episodes/{episode_id}",
            "/api/memory/dhtn/suggest",
            "/api/memory/decay",
        }
        for p in expected:
            self.assertIn(p, paths, f"Thiếu endpoint {p}")

        # Cán bộ thường không được phép tạo ORG fact (HTTP 403)
        req = memory_router.MemoryFactUpsertRequest(
            scope="ORG", subject="Test", predicate="role", object_value="Thử vượt quyền"
        )
        normal_cadre = {"can_bo_id": "CB-TEST-A", "ho_ten": "Đồng chí A", "vai_tro": "can_bo"}
        with self.assertRaises(HTTPException) as ctx:
            asyncio.run(memory_router.upsert_memory_fact_endpoint(req, cadre=normal_cadre))
        self.assertEqual(ctx.exception.status_code, 403)

        # Cán bộ thường chỉ xem được CADRE của chính mình (HTTP 403 nếu xem của B)
        with self.assertRaises(HTTPException) as ctx2:
            asyncio.run(
                memory_router.list_memory_facts(
                    scope="CADRE", owner_can_bo_id="CB-TEST-B", cadre=normal_cadre
                )
            )
        self.assertEqual(ctx2.exception.status_code, 403)


if __name__ == "__main__":
    unittest.main()
