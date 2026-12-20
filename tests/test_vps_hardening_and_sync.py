# -*- coding: utf-8 -*-
"""
tests/test_vps_hardening_and_sync.py
====================================
Kiểm thử cho các nâng cấp gia cố VPS & đồng bộ 2 phân vùng:
1. Gemini fallback list sạch (không còn gemini-2.0-flash / gemini-1.5-flash trả 404) & Smart Grounding.
2. Backup 2 tầng (Full cục bộ + Operational Offsite loại 4 bảng RAG, giữ đủ Phân vùng A).
3. Tính nhất quán `trang_thai` <-> `completed_at` trong `update_task_status`.
4. Kéo đồng bộ Phân vùng A (`merge_ops_snapshot_into_local`) bảo toàn 100% RAG & ĐHTN cục bộ.
"""

import gzip
import os
import sqlite3
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

BASE_DIR = Path(__file__).resolve().parent.parent
if str(BASE_DIR) not in sys.path:
    sys.path.insert(0, str(BASE_DIR))

from server import ai_connector
from server.services import backup_service, db_service
from scripts import push_rag_to_vps


class TestVPSHardeningAndSync(unittest.TestCase):
    def test_gemini_fallback_list_clean(self):
        for deprecated in ("gemini-2.0-flash", "gemini-1.5-flash"):
            self.assertNotIn(deprecated, ai_connector.GEMINI_CHAT_FALLBACK_MODELS)
            self.assertNotIn(deprecated, ai_connector.GEMINI_VISION_FALLBACK_MODELS)
        self.assertIn("gemini-3.5-flash-lite", ai_connector.GEMINI_CHAT_FALLBACK_MODELS)
        self.assertIn("gemini-2.5-flash-lite", ai_connector.GEMINI_CHAT_FALLBACK_MODELS)

    def test_smart_web_search_gating(self):
        with mock.patch.object(ai_connector, "ENABLE_WEB_SEARCH", True):
            # Câu hỏi nội bộ / soạn thảo -> tắt Grounding để tránh 429
            self.assertFalse(
                ai_connector.should_enable_web_search(
                    [{"role": "user", "content": "Soạn thảo Công văn giao việc cho UBND xã Công Hải theo mẫu HD 05"}],
                    json_mode=False,
                )
            )
            self.assertFalse(
                ai_connector.should_enable_web_search(
                    [{"role": "user", "content": "Xã Công Hải có bao nhiêu chi bộ trực thuộc?"}],
                    json_mode=False,
                )
            )
            # json_mode=True luôn tắt Grounding
            self.assertFalse(
                ai_connector.should_enable_web_search(
                    [{"role": "user", "content": "Tra cứu mạng quy định mới nhất về phụ cấp"}],
                    json_mode=True,
                )
            )
            # Nhu cầu tra cứu thời sự / quy định mới ngoài kho -> bật Grounding
            self.assertTrue(
                ai_connector.should_enable_web_search(
                    [{"role": "user", "content": "Quy định mới nhất của Chính phủ về chế độ lương hiện nay là gì?"}],
                    json_mode=False,
                )
            )
            self.assertTrue(
                ai_connector.should_enable_web_search(
                    [{"role": "user", "content": "Hãy tra cứu mạng giúp tôi tin tức thời tiết Khánh Hoà hôm nay"}],
                    json_mode=False,
                )
            )

    def test_backup_two_tier_operational_snapshot(self):
        with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as tmp:
            tmp_path = Path(tmp)
            test_db = tmp_path / "test_full.db"
            bkp_dir = tmp_path / "backups"

            with mock.patch.object(db_service, "DB_FILE", test_db):
                db_service.init_database()
                doc_id = db_service.add_or_update_document({
                    "doc_id": "DOC-1",
                    "so_hieu_vb": "01-CV/ĐU",
                    "ngay_ban_hanh": "2026-12-10",
                    "co_quan_ban_hanh_code": "DU",
                    "loai_luong": "VAN_BAN_DI",
                    "the_loai_vb": "Công văn",
                    "trich_yeu": "Test RAG Backup",
                })
                conn = sqlite3.connect(str(test_db))
                try:
                    blob_payload = os.urandom(200_000)
                    cur_i = conn.execute(
                        "INSERT INTO van_ban_chunks (doc_id, context_header, chunk_text) VALUES (?, 'Header mẫu', 'Nội dung mẫu')",
                        (doc_id,),
                    )
                    ck_id = cur_i.lastrowid
                    conn.execute(
                        "INSERT INTO van_ban_vectors (chunk_id, doc_id, embedding, embedding_dim) VALUES (?, ?, ?, 3072)",
                        (ck_id, doc_id, blob_payload),
                    )
                    conn.execute(
                        "INSERT INTO agent_memory_facts (scope, subject, predicate, object_value, valid_from, status) "
                        "VALUES ('ORG', 'Xã Công Hải', 'test_key', 'Giá trị vận hành quan trọng', '2026-01-01', 'ACTIVE')"
                    )
                    conn.commit()
                finally:
                    conn.close()

            with mock.patch.object(backup_service, "DB_FILE", test_db), \
                 mock.patch.object(backup_service, "BACKUP_DIR", bkp_dir):
                res = backup_service.perform_full_backup(
                    upload_gdrive=False,
                    retention_days=7,
                    offsite_mode="operational",
                )

            self.assertTrue(res["success"])
            self.assertIsNotNone(res["ops_local_path"])
            self.assertLess(res["ops_size_bytes"], res["size_bytes"])

            # Giải nén gói Operational để xác minh: mất bảng RAG, còn nguyên Phân vùng A
            ops_extracted = tmp_path / "ops_extracted.db"
            with gzip.open(res["ops_local_path"], "rb") as f_in:
                ops_extracted.write_bytes(f_in.read())

            oconn = sqlite3.connect(str(ops_extracted))
            tables = {r[0] for r in oconn.execute("SELECT name FROM sqlite_master WHERE type='table'").fetchall()}
            self.assertNotIn("so_van_ban", tables)
            self.assertNotIn("van_ban_vectors", tables)
            self.assertNotIn("van_ban_chunks", tables)
            self.assertIn("agent_memory_facts", tables)
            self.assertIn("danh_ba_can_bo", tables)
            fact_val = oconn.execute("SELECT object_value FROM agent_memory_facts WHERE predicate='test_key'").fetchone()[0]
            self.assertEqual(fact_val, "Giá trị vận hành quan trọng")
            oconn.close()

    def test_update_task_status_consistency(self):
        with tempfile.TemporaryDirectory() as tmp:
            test_db = Path(tmp) / "tasks.db"
            with mock.patch.object(db_service, "DB_FILE", test_db):
                db_service.init_database()
                ok, tid, _ = db_service.add_or_update_task({
                    "task_id": "NV-TEST-01",
                    "so_hieu_vb": "99-CV/ĐU",
                    "co_quan_chu_tri": "Ban Xây dựng Đảng",
                    "co_quan_chu_tri_code": "BXDD",
                    "noi_dung_nhiem_vu": "Kiểm thử nhất quán trạng thái",
                    "deadline_date": "2026-12-25",
                })
                self.assertTrue(ok)

                # Hoàn thành (kể cả truyền không dấu) -> chuẩn hoá 'Hoàn thành' + có completed_at
                self.assertTrue(db_service.update_task_status(tid, "hoan_thanh", "Đã báo cáo"))
                t1 = [t for t in db_service.get_tasks() if t["task_id"] == tid][0]
                self.assertEqual(t1["trang_thai"], "Hoàn thành")
                self.assertIsNotNone(t1["completed_at"])

                # Mở lại 'Chưa thực hiện' -> phải xoá completed_at về None (không mâu thuẫn)
                self.assertTrue(db_service.update_task_status(tid, "Chưa thực hiện"))
                t2 = [t for t in db_service.get_tasks() if t["task_id"] == tid][0]
                self.assertEqual(t2["trang_thai"], "Chưa thực hiện")
                self.assertIsNone(t2["completed_at"])

    def test_merge_ops_snapshot_into_local_preserves_rag_and_dhtn(self):
        with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as tmp:
            tmp_path = Path(tmp)
            local_db = tmp_path / "local.db"
            vps_db = tmp_path / "vps.db"
            ops_db = tmp_path / "vps_ops.db"
            bkp_db = tmp_path / "local_before_pull.db"

            # Khởi tạo Local DB có sẵn RAG + ĐHTN cục bộ, nhưng 0 facts & 0 tasks
            with mock.patch.object(db_service, "DB_FILE", local_db):
                db_service.init_database()
                db_service.add_or_update_document({
                    "doc_id": "LOCAL-DOC-1",
                    "so_hieu_vb": "100-CV/ĐU",
                    "ngay_ban_hanh": "2026-12-10",
                    "co_quan_ban_hanh_code": "DU",
                    "loai_luong": "VAN_BAN_DI",
                    "the_loai_vb": "Công văn",
                    "trich_yeu": "Kho RAG cục bộ",
                })
                c = sqlite3.connect(str(local_db))
                try:
                    c.execute(
                        "INSERT INTO dhtn_vb_di_processed (eoffice_id, so_ky_hieu, ngay_tao, the_loai, status) "
                        "VALUES ('EO-100', '100-CV/ĐU', '11/12/2026', 'Công văn', 'DONE')"
                    )
                    c.commit()
                finally:
                    c.close()

            # Khởi tạo VPS DB có thêm ORG facts & nhiệm vụ mới từ VPS
            with mock.patch.object(db_service, "DB_FILE", vps_db):
                db_service.init_database()
                c = sqlite3.connect(str(vps_db))
                try:
                    c.execute(
                        "INSERT INTO agent_memory_facts (scope, subject, predicate, object_value, valid_from, status) "
                        "VALUES ('ORG', 'Đảng bộ xã', 'so_chi_bo', '22 chi bộ + 01 Đảng bộ Quân sự', '2026-11-12', 'ACTIVE')"
                    )
                    c.commit()
                finally:
                    c.close()
                db_service.add_or_update_task({
                    "task_id": "NV-VPS-NEW",
                    "so_hieu_vb": "128-KH/ĐU",
                    "co_quan_chu_tri": "Văn phòng Đảng uỷ",
                    "co_quan_chu_tri_code": "VPDU",
                    "noi_dung_nhiem_vu": "Nhiệm vụ phát sinh trực tiếp trên VPS",
                    "deadline_date": "2026-12-20",
                })

            backup_service.create_operational_snapshot(vps_db, ops_db)
            res = push_rag_to_vps.merge_ops_snapshot_into_local(local_db, ops_db, backup_path=bkp_db)
            self.assertTrue(res["ok"])
            self.assertTrue(res["protected_verified"])
            self.assertTrue(bkp_db.exists())

            # Kiểm tra Local DB sau khi pull-ops: có đủ dữ liệu VPS, bảo toàn nguyên RAG & ĐHTN
            lc = sqlite3.connect(str(local_db))
            self.assertEqual(lc.execute("SELECT COUNT(*) FROM so_van_ban WHERE doc_id='LOCAL-DOC-1'").fetchone()[0], 1)
            self.assertEqual(lc.execute("SELECT COUNT(*) FROM dhtn_vb_di_processed WHERE so_ky_hieu='100-CV/ĐU'").fetchone()[0], 1)
            self.assertEqual(lc.execute("SELECT COUNT(*) FROM agent_memory_facts WHERE predicate='so_chi_bo'").fetchone()[0], 1)
            self.assertEqual(lc.execute("SELECT COUNT(*) FROM so_nhiem_vu WHERE task_id='NV-VPS-NEW'").fetchone()[0], 1)
            lc.close()

    def test_gdrive_service_prefers_rclone_and_clean_fallback(self):
        from server.services import gdrive_service

        with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as tmp:
            sample = Path(tmp) / "test_backup.db.gz"
            sample.write_bytes(b"gz-sample-data")

            # Trường hợp 1: rclone đã cấu hình -> gọi copyto + link, KHÔNG chạm Apps Script
            fake_list = mock.Mock(returncode=0, stdout="gdrive:\n", stderr="")
            fake_copy = mock.Mock(returncode=0, stdout="", stderr="")
            fake_link = mock.Mock(returncode=0, stdout="https://drive.google.com/open?id=FAKE_FILE_123\n", stderr="")

            with mock.patch.object(gdrive_service.shutil, "which", return_value="/usr/bin/rclone"), \
                 mock.patch.object(gdrive_service.subprocess, "run", side_effect=[fake_list, fake_copy, fake_link]) as m_run, \
                 mock.patch.object(gdrive_service, "upload_via_apps_script") as m_gas:
                res = gdrive_service.upload_to_gdrive(str(sample), filename="ops.db.gz", folder_id="FOLDER_98")
                self.assertTrue(res["success"])
                self.assertEqual(res["method"], "rclone")
                self.assertIn("FAKE_FILE_123", res["file_url"])
                m_gas.assert_not_called()
                # Kiểm tra cờ --drive-root-folder-id được truyền đúng vào copyto
                copy_cmd = m_run.call_args_list[1].args[0]
                self.assertIn("--drive-root-folder-id", copy_cmd)
                self.assertIn("FOLDER_98", copy_cmd)

            # Trường hợp 2: rclone chưa có remote & tắt Apps Script -> fallback sạch, không lỗi
            with mock.patch.object(gdrive_service, "is_rclone_configured", return_value=False), \
                 mock.patch.object(gdrive_service, "upload_via_service_account", return_value=None), \
                 mock.patch.object(gdrive_service, "GDRIVE_WEB_APP_URL", ""):
                res2 = gdrive_service.upload_to_gdrive(str(sample), filename="ops.db.gz", folder_id="FOLDER_98")
                self.assertFalse(res2["success"])
                self.assertIn("FOLDER_98", res2["folder_url"])


if __name__ == "__main__":
    unittest.main()
