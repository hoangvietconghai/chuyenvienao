#!/usr/bin/env python
# -*- coding: utf-8 -*-
"""
tests/test_antigravity_first_bridge.py
========================================
Kiểm thử toàn diện gói "Nối mạch Antigravity-First & Song hành Ngang sức với VPS":
1. `mcp_config.json` của Antigravity có đăng ký `conghai-vpdu` (vẫn giữ `blender`) & handshake stdio trả đủ 11 công cụ.
2. `export_docx.py` tích hợp `doc_linter` (giữ Kính gửi cho GM, gỡ cho BC, gỡ V/v cho CV, chuẩn hoá oà/uỷ/uý & dd/mm/yyyy)
   và ghi `telemetry` qua `emit_telemetry=True` / MCP `xuat_word_hd05`.
3. Đối xứng Twin-Brain: VPS `agent_tools` có 8 công cụ (thêm `query_org_memory`) và MCP có 11 công cụ (thêm `tra_chi_tieu_dai_hoi`).
4. `push_rag_to_vps.py --memory-only` đóng gói và gộp an toàn `ORG` facts (lưỡng thời SUPERSEDED) + `agent_episodes` + FTS5
   sang DB VPS giả lập, bảo toàn 100% SHA-256 ký ức cá nhân `CADRE`, RAG và `so_nhiem_vu`.
5. CLI `scripts/export_docx.py --input ... --output ... --no-telemetry` hoạt động chuẩn.
"""

import hashlib
import json
import sqlite3
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

import docx

if hasattr(sys.stdout, "reconfigure"):
    sys.stdout.reconfigure(encoding="utf-8")

BASE_DIR = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(BASE_DIR))

from scripts import export_docx, mcp_conghai_server, push_rag_to_vps
from server.services import agent_tools, db_service, memory_service


class TestAntigravityFirstBridge(unittest.TestCase):
    def setUp(self):
        self._tmpdir = tempfile.TemporaryDirectory()
        self.tmp_root = Path(self._tmpdir.name)
        self._orig_db_file = db_service.DB_FILE
        db_service.DB_FILE = self.tmp_root / "test_ag_bridge.db"
        db_service.init_database()

    def tearDown(self):
        db_service.DB_FILE = self._orig_db_file
        self._tmpdir.cleanup()

    def test_01_antigravity_mcp_config_and_stdio_handshake(self):
        cfg_path = Path(r"C:\Users\Viet_Long\.gemini\antigravity\mcp_config.json")
        self.assertTrue(cfg_path.is_file(), f"Không tìm thấy {cfg_path}")
        cfg = json.loads(cfg_path.read_text(encoding="utf-8-sig"))
        servers = cfg.get("mcpServers", {})
        self.assertIn("blender", servers)
        self.assertIn("conghai-vpdu", servers)

        server_cfg = servers["conghai-vpdu"]
        cmd = [server_cfg["command"], *server_cfg["args"]]
        requests = [
            {"jsonrpc": "2.0", "id": 1, "method": "initialize", "params": {"protocolVersion": "2024-11-05"}},
            {"jsonrpc": "2.0", "method": "notifications/initialized"},
            {"jsonrpc": "2.0", "id": 2, "method": "tools/list"},
        ]
        stdin_payload = "\n".join(json.dumps(r, ensure_ascii=False) for r in requests) + "\n"
        proc = subprocess.run(
            cmd,
            input=stdin_payload,
            capture_output=True,
            text=True,
            encoding="utf-8",
            cwd=server_cfg.get("cwd") or str(BASE_DIR),
            timeout=15,
            check=False,
        )
        self.assertEqual(proc.returncode, 0, msg=f"MCP stderr: {proc.stderr}")
        lines = [ln.strip() for ln in proc.stdout.splitlines() if ln.strip()]
        self.assertEqual(len(lines), 2, msg=f"Expected 2 JSON-RPC responses, got: {lines}")
        init_resp = json.loads(lines[0])
        list_resp = json.loads(lines[1])
        self.assertEqual(init_resp["result"]["serverInfo"]["name"], "conghai-vpdu-mcp")
        tool_names = {t["name"] for t in list_resp["result"]["tools"]}
        self.assertEqual(len(tool_names), 16)
        self.assertIn("tra_chi_tieu_dai_hoi", tool_names)
        self.assertIn("quan_ly_ban_va_skill", tool_names)

    def test_02_export_docx_integrated_linter_and_telemetry(self):
        # 1. CV với emit_telemetry=False -> tự sửa V/v, oà/uỷ/uý, dd/mm/yyyy nhưng không ghi DB
        cv_out = self.tmp_root / "test_cv_lint.docx"
        export_docx.export_party_document(
            {
                "doc_type": "CV",
                "trich_yeu": "V/v triển khai kế hoạch của Đảng ủy tỉnh Khánh Hòa",
                "kinh_gui": ["UBND xã."],
                "noi_dung": ["Hoàn thành báo cáo trước ngày 5 tháng 3 năm 2026."],
                "noi_nhan": ["- Như trên;", "- Lưu VPĐU."],
                "tham_quyen": "T/M BAN THƯỜNG VỤ",
                "chuc_vu": "BÍ THƯ",
                "nguoi_ky": "Vũ Thị Thuỳ Trang",
            },
            str(cv_out),
            run_linter=True,
            emit_telemetry=False,
        )
        doc_cv = docx.Document(str(cv_out))
        all_cv_txt = "\n".join(
            [p.text for p in doc_cv.paragraphs]
            + [c.text for t in doc_cv.tables for r in t.rows for c in r.cells]
        )
        self.assertNotIn("V/v", all_cv_txt)
        self.assertIn("Đảng uỷ", all_cv_txt)
        self.assertIn("Khánh Hoà", all_cv_txt)
        self.assertIn("05/03/2026", all_cv_txt)
        self.assertEqual(db_service.get_telemetry_summary(days=30, trusted_only=False)["total_events"], 0)

        # 2. GM (Giấy mời) PHẢI giữ nguyên khối Kính gửi (Header + Kính gửi + Footer = 3 bảng)
        gm_out = self.tmp_root / "test_gm.docx"
        export_docx.export_party_document(
            {
                "doc_type": "GM",
                "trich_yeu": "Họp Ban Thường vụ Đảng uỷ",
                "kinh_gui": ["Các đồng chí Uỷ viên Ban Thường vụ Đảng uỷ xã."],
                "noi_dung": ["Trân trọng kính mời các đồng chí dự họp vào lúc 08:00 ngày 22/12/2026."],
                "noi_nhan": ["- Như trên;", "- Lưu VPĐU."],
                "tham_quyen": "T/L BAN THƯỜNG VỤ",
                "chuc_vu": "PHÓ CHÁNH VĂN PHÒNG",
                "nguoi_ky": "Ngô Hoàng Việt",
            },
            str(gm_out),
            run_linter=True,
            emit_telemetry=False,
        )
        doc_gm = docx.Document(str(gm_out))
        self.assertEqual(len(doc_gm.tables), 3, "Giấy mời (GM) phải giữ nguyên bảng Kính gửi!")

        # 3. BC (Báo cáo) PHẢI gỡ bỏ Kính gửi (chỉ còn 2 bảng Header & Footer) và ghi telemetry khi emit_telemetry=True
        bc_out = self.tmp_root / "test_bc_tel.docx"
        export_docx.export_party_document(
            {
                "doc_type": "BC",
                "trich_yeu": "Báo cáo tuần",
                "kinh_gui": ["Ban Thường vụ Tỉnh uỷ."],
                "noi_dung": ["Tình hình an ninh chính trị ổn định."],
                "noi_nhan": ["- Thường trực Đảng uỷ;", "- Lưu VPĐU."],
                "tham_quyen": "T/M BAN THƯỜNG VỤ",
                "chuc_vu": "BÍ THƯ",
                "nguoi_ky": "Vũ Thị Thuỳ Trang",
            },
            str(bc_out),
            run_linter=True,
            emit_telemetry=True,
            telemetry_session_id="test_ag_export",
        )
        doc_bc = docx.Document(str(bc_out))
        self.assertEqual(len(doc_bc.tables), 2)
        summary = db_service.get_telemetry_summary(days=30, trusted_only=True)
        self.assertGreaterEqual(summary["total_events"], 1)

        # 4. MCP xuat_word_hd05 cũng phải ghi telemetry & trả về auto_fixes
        mcp_out = self.tmp_root / "test_mcp_export.docx"
        resp = mcp_conghai_server.handle_jsonrpc_request({
            "jsonrpc": "2.0",
            "id": 10,
            "method": "tools/call",
            "params": {
                "name": "xuat_word_hd05",
                "arguments": {
                    "doc_payload": {
                        "doc_type": "CV",
                        "trich_yeu": "V/v đôn đốc tiến độ báo cáo",
                        "kinh_gui": ["UBND xã."],
                        "noi_dung": ["Báo cáo trước ngày 25/12/2026."],
                    },
                    "output_path": str(mcp_out),
                },
            },
        })
        self.assertFalse(resp["result"]["isError"])
        data = json.loads(resp["result"]["content"][0]["text"])
        self.assertTrue(data["ok"])
        self.assertGreaterEqual(data["telemetry_logged"], 1)
        self.assertTrue(any("V/v" in fx for fx in data["auto_fixes"]))

    def test_03_twin_brain_tool_parity_vps_and_mcp(self):
        # VPS Agentic tools có đúng 8 công cụ, gồm query_org_memory
        vps_tool_names = {t["function"]["name"] for t in agent_tools.TOOL_SCHEMAS}
        self.assertEqual(len(vps_tool_names), 8)
        self.assertIn("query_org_memory", vps_tool_names)

        memory_service.seed_default_org_facts()
        memory_service.add_episode(
            category="DHTN_ROUTING",
            doc_type="CV",
            context_summary="Văn bản kiểm tra tổ chức Đảng",
            action_taken="Chuyển Cơ quan UBKT Đảng uỷ chủ trì",
            lesson_learned="Mọi văn bản kiểm tra giám sát chuyển UBKT.",
            tags="ubkt, kiem tra",
            compute_embedding=False,
        )
        res_mem = agent_tools.execute_tool("query_org_memory", {"query": "UBKT", "category": "DHTN_ROUTING"})
        self.assertTrue(res_mem["ok"])
        self.assertGreaterEqual(len(res_mem["org_facts"]), 1)
        self.assertEqual(len(res_mem["similar_episodes"]), 1)

        # MCP tra_chi_tieu_dai_hoi hoạt động chuẩn
        mcp_resp = mcp_conghai_server.handle_jsonrpc_request({
            "jsonrpc": "2.0",
            "id": 11,
            "method": "tools/call",
            "params": {"name": "tra_chi_tieu_dai_hoi", "arguments": {"linh_vuc": "hộ nghèo"}},
        })
        self.assertFalse(mcp_resp["result"]["isError"])
        ind_data = json.loads(mcp_resp["result"]["content"][0]["text"])
        self.assertTrue(ind_data["ok"])
        self.assertGreaterEqual(ind_data["total_matched"], 1)

    def test_04_push_memory_to_vps_staging_and_merge_isolation(self):
        local_db = self.tmp_root / "local_ag.db"
        remote_db = self.tmp_root / "remote_vps.db"
        staging_db = self.tmp_root / "staging_mem.db"
        backup_db = self.tmp_root / "remote_backup.db"

        # Khởi tạo 2 CSDL riêng biệt
        orig_db = db_service.DB_FILE
        try:
            db_service.DB_FILE = remote_db
            db_service.init_database()
            memory_service.upsert_memory_fact(
                scope="ORG",
                subject="Đảng bộ xã Công Hải",
                predicate="so_chi_bo_truc_thuoc",
                object_value="23 chi bộ trực thuộc",
                valid_from="2025-07-01",
                source_type="ADMIN_MANUAL",
            )
            with db_service.get_db_connection() as conn:
                conn.execute(
                    "INSERT INTO danh_ba_can_bo (can_bo_id, ho_ten, chuc_vu, co_quan, co_quan_code, co_quan_loai, so_dien_thoai, vai_tro) "
                    "VALUES ('CB-VPS-ONLY', 'Cán bộ VPS', 'Chuyên viên', 'Văn phòng Đảng uỷ', 'VPDU', 'DANG', '0900000001', 'can_bo');"
                )
            memory_service.upsert_memory_fact(
                scope="CADRE",
                owner_can_bo_id="CB-VPS-ONLY",
                subject="Sở thích cá nhân",
                predicate="phong_cach",
                object_value="Ưu tiên bảng biểu gọn gàng",
            )
            with db_service.get_db_connection() as conn:
                conn.execute(
                    "INSERT INTO so_van_ban ("
                    "doc_id, file_hash, so_hieu_vb, loai_luong, the_loai_vb, cap_ban_hanh, "
                    "co_quan_ban_hanh, co_quan_ban_hanh_code, ngay_ban_hanh, nam_ban_hanh, "
                    "trich_yeu, nhom_vong_doi, file_path"
                    ") VALUES ("
                    "'D-VPS-1', 'hash_vps_1', '01-NQ/DH', 'VB_DEN', 'NQ', 'XA', "
                    "'Đảng uỷ xã Công Hải', 'DU', '2025-08-01', 2025, "
                    "'Nghị quyết mẫu VPS', 'CORE_DIRECTIVE', 'references/nq01.md'"
                    ");"
                )
                conn.execute(
                    "INSERT INTO so_nhiem_vu ("
                    "task_id, task_fingerprint, noi_dung_nhiem_vu, co_quan_chu_tri, co_quan_chu_tri_code, ngay_giao"
                    ") VALUES ("
                    "'T-VPS-1', 'fp_vps_1', 'Nhiệm vụ riêng trên VPS', 'UBND xã', 'UBND', '2026-12-01'"
                    ");"
                )

            db_service.DB_FILE = local_db
            db_service.init_database()
            memory_service.upsert_memory_fact(
                scope="ORG",
                subject="Đảng bộ xã Công Hải",
                predicate="so_chi_bo_truc_thuoc",
                object_value="22 chi bộ trực thuộc và 01 Đảng bộ Quân sự xã",
                valid_from="2026-11-12",
                source_type="ADMIN_MANUAL",
                source_ref="07-ĐA/ĐU",
                supersede_existing=False,
            )
            with db_service.get_db_connection() as conn:
                conn.execute(
                    "INSERT INTO danh_ba_can_bo (can_bo_id, ho_ten, chuc_vu, co_quan, co_quan_code, co_quan_loai, so_dien_thoai, vai_tro) "
                    "VALUES ('CB-LOCAL-SHOULD-NOT-LEAK', 'Cán bộ Local', 'Chuyên viên', 'Văn phòng Đảng uỷ', 'VPDU', 'DANG', '0900000002', 'can_bo');"
                )
            memory_service.upsert_memory_fact(
                scope="CADRE",
                owner_can_bo_id="CB-LOCAL-SHOULD-NOT-LEAK",
                subject="Bí mật local",
                predicate="test",
                object_value="Không được rò rỉ sang VPS",
            )
            memory_service.add_episode(
                category="DRAFT_STYLE",
                doc_type="CV",
                context_summary="Soạn công văn giao UBND xã",
                action_taken="Ghi rõ mốc giờ trước hạn nộp tỉnh",
                lesson_learned="Hạn gấp luôn nêu rõ trước 11:00.",
                tags="cv, deadline",
                compute_embedding=False,
            )
        finally:
            db_service.DB_FILE = orig_db

        # Chụp trạng thái CADRE & RAG trên remote trước khi đồng bộ
        r_conn = sqlite3.connect(str(remote_db))
        pre_cadre = r_conn.execute("SELECT * FROM agent_memory_facts WHERE scope='CADRE' ORDER BY fact_id").fetchall()
        pre_rag = r_conn.execute("SELECT * FROM so_van_ban ORDER BY doc_id").fetchall()
        pre_tasks = r_conn.execute("SELECT * FROM so_nhiem_vu ORDER BY task_id").fetchall()
        r_conn.close()

        # Đóng gói --memory-only và thực thi remote merge script qua subprocess
        counts, sha = push_rag_to_vps.build_rag_staging_db(
            local_db, staging_db, include_tasks=False, include_memory=True, skip_rag=True
        )
        self.assertEqual(counts["staging_org_facts"], 1)
        self.assertEqual(counts["staging_episodes"], 1)

        merge_proc = subprocess.run(
            [sys.executable, "-u", "-", str(remote_db), str(staging_db), sha, str(backup_db)],
            input=push_rag_to_vps.build_remote_merge_script(),
            capture_output=True,
            text=True,
            encoding="utf-8",
            check=False,
        )
        self.assertEqual(merge_proc.returncode, 0, msg=f"Merge lỗi: {merge_proc.stderr}\n{merge_proc.stdout}")
        merge_info = json.loads(merge_proc.stdout.strip().splitlines()[-1])
        self.assertEqual(merge_info["memory_merged"]["org_facts_added"], 1)
        self.assertEqual(merge_info["memory_merged"]["org_facts_superseded"], 1)
        self.assertEqual(merge_info["memory_merged"]["episodes_added"], 1)

        r_conn = sqlite3.connect(str(remote_db))
        post_cadre = r_conn.execute("SELECT * FROM agent_memory_facts WHERE scope='CADRE' ORDER BY fact_id").fetchall()
        post_rag = r_conn.execute("SELECT * FROM so_van_ban ORDER BY doc_id").fetchall()
        post_tasks = r_conn.execute("SELECT * FROM so_nhiem_vu ORDER BY task_id").fetchall()
        org_rows = r_conn.execute(
            "SELECT object_value, status FROM agent_memory_facts WHERE scope='ORG' ORDER BY valid_from ASC"
        ).fetchall()
        ep_fts_cnt = r_conn.execute("SELECT COUNT(*) FROM agent_episodes_fts WHERE agent_episodes_fts MATCH 'deadline'").fetchone()[0]
        r_conn.close()

        self.assertEqual(pre_cadre, post_cadre, "CADRE facts trên VPS phải được bảo toàn 100%!")
        self.assertEqual(pre_rag, post_rag, "RAG trên VPS phải được bảo toàn 100% khi chạy --memory-only!")
        self.assertEqual(pre_tasks, post_tasks, "so_nhiem_vu trên VPS phải được bảo toàn 100%!")
        self.assertEqual(len(org_rows), 2)
        self.assertEqual(org_rows[0][1], "SUPERSEDED")
        self.assertEqual(org_rows[1][1], "ACTIVE")
        self.assertEqual(ep_fts_cnt, 1)

    def test_05_cli_export_docx_flags(self):
        in_json = self.tmp_root / "cli_cv.json"
        out_docx = self.tmp_root / "cli_cv.docx"
        in_json.write_text(
            json.dumps(
                {
                    "doc_type": "CV",
                    "trich_yeu": "V/v kiểm tra tiến độ chuyển đổi số Đảng ủy xã",
                    "kinh_gui": ["UBND xã."],
                    "noi_dung": ["Hoàn thành trước ngày 9 tháng 4 năm 2026."],
                },
                ensure_ascii=False,
            ),
            encoding="utf-8",
        )
        proc = subprocess.run(
            [sys.executable, str(BASE_DIR / "scripts" / "export_docx.py"), "--input", str(in_json), "--output", str(out_docx), "--no-telemetry"],
            capture_output=True,
            text=True,
            encoding="utf-8",
            check=False,
        )
        self.assertEqual(proc.returncode, 0, msg=f"CLI stderr: {proc.stderr}")
        self.assertTrue(out_docx.is_file())
        self.assertIn("[DOC_LINTER]", proc.stdout)
        doc_cli = docx.Document(str(out_docx))
        txt = "\n".join(
            [p.text for p in doc_cli.paragraphs]
            + [c.text for t in doc_cli.tables for r in t.rows for c in r.cells]
        )
        self.assertNotIn("V/v", txt)
        self.assertIn("Đảng uỷ", txt)
        self.assertIn("09/04/2026", txt)


if __name__ == "__main__":
    unittest.main()
