# -*- coding: utf-8 -*-
"""
server/services/db_service.py
=============================
Hệ quản trị CSDL SQLite hợp nhất (WAL Mode) cho Chuyên viên ảo Văn phòng Đảng uỷ xã Công Hải.
Quản lý 06 bảng nghiệp vụ:
  1. danh_ba_can_bo     : Danh bạ cán bộ, lãnh đạo, 08 thôn, 21 chi bộ
  2. so_nhiem_vu        : Quản lý công việc 5 Rõ, deadline, chống trùng khi trượt tháng
  3. lich_su_nhac_nho   : Nhật ký nhắc việc, chống spam Zalo
  4. so_van_ban         : Kho văn bản hành chính phân tầng vòng đời & hiệu lực
  5. van_ban_lien_ket   : Đồ thị quan hệ căn cứ, thay thế, sửa đổi
  6. van_ban_chunks     : Vector BLOB + FTS5 BM25 phục vụ Hybrid RAG
"""

import json
import re
import sqlite3
import hashlib
import threading
from contextlib import contextmanager
from datetime import datetime
from pathlib import Path
from typing import Any, Dict, Generator, List, Optional, Tuple, Union

from server.config import BASE_DIR, DATA_DIR
from server.logger import get_logger

logger = get_logger("db_service")

DB_FILE = DATA_DIR / "chuyen_vien_ao.db"


@contextmanager
def get_db_connection() -> Generator[sqlite3.Connection, None, None]:
    """
    Context manager cung cấp kết nối SQLite với cấu hình chuẩn:
    - WAL Mode (Write-Ahead Logging) cho khả năng đọc/ghi đồng thời
    - Row factory sqlite3.Row để truy xuất dữ liệu theo tên cột
    - Bật Foreign Keys
    """
    DATA_DIR.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(str(DB_FILE), timeout=30.0)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA journal_mode=WAL;")
    conn.execute("PRAGMA synchronous=NORMAL;")
    conn.execute("PRAGMA foreign_keys=ON;")
    try:
        yield conn
        conn.commit()
    except Exception as e:
        conn.rollback()
        logger.error(f"Lỗi giao dịch SQLite: {e}")
        raise
    finally:
        conn.close()


def init_database() -> None:
    """Khởi tạo toàn bộ lược đồ CSDL chuẩn hóa 07 bảng nếu chưa tồn tại."""
    with get_db_connection() as conn:
        cursor = conn.cursor()

        # 1. Bảng Danh bạ Cán bộ & Tổ chức
        cursor.execute("""
        CREATE TABLE IF NOT EXISTS danh_ba_can_bo (
            can_bo_id TEXT PRIMARY KEY,
            ho_ten TEXT NOT NULL,
            chuc_vu TEXT NOT NULL,
            co_quan TEXT NOT NULL,
            co_quan_code TEXT NOT NULL,
            co_quan_loai TEXT NOT NULL,
            zalo_chat_id TEXT,
            zalo_user_id TEXT,
            so_dien_thoai TEXT,
            vai_tro TEXT DEFAULT 'chuyen_vien',
            is_active INTEGER DEFAULT 1,
            updated_at TEXT DEFAULT CURRENT_TIMESTAMP
        );
        """)

        # 2. Bảng Sổ Nhiệm vụ Cơ quan (Theo dõi tiến độ các công việc lớn của UBND xã)
        cursor.execute("""
        CREATE TABLE IF NOT EXISTS so_nhiem_vu (
            task_id TEXT PRIMARY KEY,
            task_fingerprint TEXT UNIQUE,
            so_hieu_vb TEXT,
            doc_id TEXT,
            can_bo_id TEXT,
            co_quan_chu_tri TEXT NOT NULL,
            co_quan_chu_tri_code TEXT NOT NULL,
            co_quan_phoi_hop TEXT DEFAULT '[]',
            lanh_dao_chi_dao TEXT,
            cap_trinh TEXT,
            noi_dung_nhiem_vu TEXT NOT NULL,
            ngay_giao TEXT NOT NULL,
            deadline_date TEXT,
            deadline_time TEXT DEFAULT '17:00',
            deadline_type TEXT DEFAULT 'EXACT',
            che_do_bao_cao TEXT,
            trang_thai TEXT DEFAULT 'Chưa thực hiện',
            muc_do_uu_tien TEXT DEFAULT 'Bình thường',
            linh_vuc TEXT,
            ket_qua_bao_cao TEXT,
            so_hieu_vb_ket_qua TEXT,
            created_from_wf TEXT DEFAULT 'manual',
            created_at TEXT DEFAULT CURRENT_TIMESTAMP,
            completed_at TEXT,
            FOREIGN KEY (can_bo_id) REFERENCES danh_ba_can_bo(can_bo_id) ON DELETE SET NULL
        );
        """)
        # Migration an toàn: nếu bảng cũ còn rỗng và deadline_date bị ép NOT NULL thì tái tạo chuẩn
        cursor.execute("PRAGMA table_info(so_nhiem_vu);")
        snv_cols = {r["name"]: dict(r) for r in cursor.fetchall()}
        if snv_cols.get("deadline_date", {}).get("notnull") == 1:
            cnt_snv = cursor.execute("SELECT COUNT(*) FROM so_nhiem_vu").fetchone()[0]
            if cnt_snv == 0:
                cursor.execute("DROP TABLE so_nhiem_vu;")
                cursor.execute("""
                CREATE TABLE so_nhiem_vu (
                    task_id TEXT PRIMARY KEY,
                    task_fingerprint TEXT UNIQUE,
                    so_hieu_vb TEXT,
                    doc_id TEXT,
                    can_bo_id TEXT,
                    co_quan_chu_tri TEXT NOT NULL,
                    co_quan_chu_tri_code TEXT NOT NULL,
                    co_quan_phoi_hop TEXT DEFAULT '[]',
                    lanh_dao_chi_dao TEXT,
                    cap_trinh TEXT,
                    noi_dung_nhiem_vu TEXT NOT NULL,
                    ngay_giao TEXT NOT NULL,
                    deadline_date TEXT,
                    deadline_time TEXT DEFAULT '17:00',
                    deadline_type TEXT DEFAULT 'EXACT',
                    che_do_bao_cao TEXT,
                    trang_thai TEXT DEFAULT 'Chưa thực hiện',
                    muc_do_uu_tien TEXT DEFAULT 'Bình thường',
                    linh_vuc TEXT,
                    ket_qua_bao_cao TEXT,
                    so_hieu_vb_ket_qua TEXT,
                    created_from_wf TEXT DEFAULT 'manual',
                    created_at TEXT DEFAULT CURRENT_TIMESTAMP,
                    completed_at TEXT,
                    FOREIGN KEY (can_bo_id) REFERENCES danh_ba_can_bo(can_bo_id) ON DELETE SET NULL
                );
                """)
        elif "so_hieu_vb_ket_qua" not in snv_cols:
            cursor.execute("ALTER TABLE so_nhiem_vu ADD COLUMN so_hieu_vb_ket_qua TEXT;")

        cursor.execute("CREATE INDEX IF NOT EXISTS idx_tasks_deadline ON so_nhiem_vu(deadline_date, trang_thai);")
        cursor.execute("CREATE INDEX IF NOT EXISTS idx_tasks_unit ON so_nhiem_vu(co_quan_chu_tri_code, trang_thai);")

        # 3. Bảng Lịch sử Nhắc việc
        cursor.execute("""
        CREATE TABLE IF NOT EXISTS lich_su_nhac_nho (
            log_id INTEGER PRIMARY KEY AUTOINCREMENT,
            remind_key TEXT UNIQUE NOT NULL,
            task_id TEXT,
            can_bo_id TEXT,
            loai_nhac TEXT NOT NULL,
            hinh_thuc TEXT DEFAULT 'zalo_1_1',
            noi_dung_nhac TEXT,
            thoi_gian_nhac TEXT DEFAULT CURRENT_TIMESTAMP,
            ket_qua TEXT DEFAULT 'pending'
        );
        """)

        # 4. Loại bỏ bảng Sổ Tiêu chí cũ (nếu có)
        cursor.execute("DROP TABLE IF EXISTS so_tieu_chi;")

        # 4B. Bảng Mốc kép (Dual Watermark) đồng bộ ĐHTN Văn bản đi định kỳ
        cursor.execute("""
        CREATE TABLE IF NOT EXISTS dhtn_sync_state (
            sync_key TEXT PRIMARY KEY,
            last_synced_date TEXT,
            last_run_at TEXT,
            last_doc_id TEXT,
            notes TEXT
        );
        """)
        cursor.execute("""
        CREATE TABLE IF NOT EXISTS dhtn_vb_di_processed (
            eoffice_id TEXT PRIMARY KEY,
            so_ky_hieu TEXT,
            ngay_tao TEXT,
            the_loai TEXT,
            status TEXT DEFAULT 'OK',
            rag_ingested INTEGER DEFAULT 0,
            tasks_created INTEGER DEFAULT 0,
            processed_at TEXT DEFAULT CURRENT_TIMESTAMP
        );
        """)
        cursor.execute("CREATE INDEX IF NOT EXISTS idx_vbdi_proc_date ON dhtn_vb_di_processed(ngay_tao);")

        # 5. Bảng Kho Văn bản Hành chính
        cursor.execute("""
        CREATE TABLE IF NOT EXISTS so_van_ban (
            doc_id TEXT PRIMARY KEY,
            file_hash TEXT UNIQUE NOT NULL,
            ma_ho_so_eoffice TEXT,
            so_hieu_vb TEXT NOT NULL,
            loai_luong TEXT NOT NULL,
            the_loai_vb TEXT NOT NULL,
            cap_ban_hanh TEXT NOT NULL,
            co_quan_ban_hanh TEXT NOT NULL,
            co_quan_ban_hanh_code TEXT NOT NULL,
            ngay_ban_hanh TEXT NOT NULL,
            nam_ban_hanh INTEGER NOT NULL,
            giai_doan_lich_su TEXT DEFAULT 'SAU_SAP_NHAP',
            trich_yeu TEXT NOT NULL,
            nhom_vong_doi TEXT NOT NULL,
            trong_so_tham_quyen INTEGER DEFAULT 50,
            ma_chuyen_de TEXT,
            trang_thai_hieu_luc TEXT DEFAULT 'CON_HIEU_LUC',
            bi_thay_the_boi_so_hieu TEXT,
            nguoi_ky TEXT,
            file_path TEXT NOT NULL,
            gdrive_url TEXT,
            created_at TEXT DEFAULT CURRENT_TIMESTAMP
        );
        """)
        cursor.execute("CREATE INDEX IF NOT EXISTS idx_vb_so_hieu ON so_van_ban(so_hieu_vb);")
        cursor.execute("CREATE INDEX IF NOT EXISTS idx_vb_filter ON so_van_ban(trang_thai_hieu_luc, nhom_vong_doi, ma_chuyen_de, ngay_ban_hanh DESC);")

        # 6. Bảng Đồ thị Liên kết Văn bản
        cursor.execute("""
        CREATE TABLE IF NOT EXISTS van_ban_lien_ket (
            link_id INTEGER PRIMARY KEY AUTOINCREMENT,
            vb_nguon_doc_id TEXT NOT NULL,
            vb_nguon_so_hieu TEXT NOT NULL,
            vb_dich_so_hieu TEXT NOT NULL,
            loai_quan_he TEXT NOT NULL,
            ghi_chu_quan_he TEXT,
            UNIQUE(vb_nguon_doc_id, vb_dich_so_hieu, loai_quan_he)
        );
        """)
        cursor.execute("CREATE INDEX IF NOT EXISTS idx_link_nguon ON van_ban_lien_ket(vb_nguon_so_hieu);")
        cursor.execute("CREATE INDEX IF NOT EXISTS idx_link_dich ON van_ban_lien_ket(vb_dich_so_hieu);")
        cursor.execute("CREATE INDEX IF NOT EXISTS idx_lienket_nguon_id ON van_ban_lien_ket(vb_nguon_doc_id);")

        # 7. Bảng Phân đoạn Văn bản (Chunks), Multi-Vector (`van_ban_vectors`) & Bảng ảo FTS5 Song ngữ
        cursor.execute("""
        CREATE TABLE IF NOT EXISTS van_ban_chunks (
            chunk_id INTEGER PRIMARY KEY AUTOINCREMENT,
            doc_id TEXT NOT NULL,
            sub_doc_owner TEXT DEFAULT 'TAP_THE',
            section_path TEXT,
            chunk_type TEXT DEFAULT 'PROSE',
            context_header TEXT NOT NULL,
            chunk_text TEXT NOT NULL,
            embedding BLOB,
            embedding_dim INTEGER DEFAULT 3072,
            embedding_model TEXT DEFAULT 'gemini-embedding-001',
            FOREIGN KEY (doc_id) REFERENCES so_van_ban(doc_id) ON DELETE CASCADE
        );
        """)
        # Migration an toàn cho DB cũ chưa có cột embedding_dim / embedding_model trên van_ban_chunks
        cursor.execute("PRAGMA table_info(van_ban_chunks);")
        chunk_cols = {row["name"] for row in cursor.fetchall()}
        if "embedding_dim" not in chunk_cols:
            cursor.execute("ALTER TABLE van_ban_chunks ADD COLUMN embedding_dim INTEGER DEFAULT 3072;")
        if "embedding_model" not in chunk_cols:
            cursor.execute("ALTER TABLE van_ban_chunks ADD COLUMN embedding_model TEXT DEFAULT 'gemini-embedding-001';")

        cursor.execute("CREATE INDEX IF NOT EXISTS idx_chunks_doc_id ON van_ban_chunks(doc_id);")
        cursor.execute("CREATE INDEX IF NOT EXISTS idx_chunks_type ON van_ban_chunks(chunk_type);")

        # Bảng Multi-Vector Parent Retrieval (3.072 chiều phủ kín 100% độ dài văn bản gốc)
        cursor.execute("""
        CREATE TABLE IF NOT EXISTS van_ban_vectors (
            vec_id INTEGER PRIMARY KEY AUTOINCREMENT,
            chunk_id INTEGER NOT NULL,
            doc_id TEXT NOT NULL,
            section_label TEXT,
            sub_index INTEGER DEFAULT 0,
            embedding BLOB NOT NULL,
            embedding_dim INTEGER DEFAULT 3072,
            embedding_model TEXT DEFAULT 'gemini-embedding-001',
            FOREIGN KEY(chunk_id) REFERENCES van_ban_chunks(chunk_id) ON DELETE CASCADE
        );
        """)
        cursor.execute("CREATE INDEX IF NOT EXISTS idx_vectors_chunk_id ON van_ban_vectors(chunk_id);")
        cursor.execute("CREATE INDEX IF NOT EXISTS idx_vectors_doc_id ON van_ban_vectors(doc_id);")
        cursor.execute("CREATE INDEX IF NOT EXISTS idx_vectors_dim ON van_ban_vectors(embedding_dim);")

        # Bảng ảo FTS5 có dấu sử dụng unicode61 hỗ trợ tiếng Việt có dấu và ký hiệu văn bản "-/."
        cursor.execute("""
        CREATE VIRTUAL TABLE IF NOT EXISTS van_ban_fts USING fts5(
            chunk_id UNINDEXED,
            doc_id UNINDEXED,
            so_hieu_vb,
            trich_yeu,
            section_path,
            chunk_text,
            tokenize="unicode61 remove_diacritics 0 tokenchars '-/.'"
        );
        """)

        # Bảng phụ FTS5 không dấu (tương thích ngược 100%, không làm hỏng van_ban_fts cũ)
        cursor.execute("""
        CREATE VIRTUAL TABLE IF NOT EXISTS van_ban_fts_nodiacritic USING fts5(
            chunk_id UNINDEXED,
            doc_id UNINDEXED,
            so_hieu_vb,
            trich_yeu_nodiacritic,
            section_path_nodiacritic,
            search_text_nodiacritic,
            tokenize="unicode61 remove_diacritics 2 tokenchars '-/.'"
        );
        """)

        # Tự động đồng bộ bảng FTS5 không dấu nếu DB cũ vừa được nâng cấp
        cnt_chunks = cursor.execute("SELECT COUNT(*) FROM van_ban_chunks;").fetchone()[0]
        cnt_fts_nd = cursor.execute("SELECT COUNT(*) FROM van_ban_fts_nodiacritic;").fetchone()[0]
        if cnt_chunks > 0 and cnt_fts_nd < cnt_chunks:
            _sync_fts_nodiacritic_with_cursor(cursor)

        # 8. Bảng Danh mục Chuyên đề Quản lý
        cursor.execute("""
        CREATE TABLE IF NOT EXISTS danh_muc_chuyen_de (
            ma_chuyen_de TEXT PRIMARY KEY,
            ten_chuyen_de TEXT NOT NULL,
            mo_ta TEXT,
            tu_khoa_nhan_dien TEXT,
            thu_tu INTEGER DEFAULT 0,
            is_active INTEGER DEFAULT 1,
            created_at TEXT DEFAULT CURRENT_TIMESTAMP
        );
        """)

        # Khởi tạo 08 chuyên đề công tác mặc định nếu bảng đang trống
        cursor.execute("SELECT COUNT(*) AS cnt FROM danh_muc_chuyen_de;")
        if cursor.fetchone()["cnt"] == 0:
            default_chuyen_de = [
                ("CDS_DEAN06", "Chuyển đổi số & Đề án 06", "Ban Chỉ đạo 57, chuyển đổi số, Đề án 06, CNTT, cải cách hành chính", "chuyển đổi số, đề án 06, nq57, số hoá, căn cước, dịch vụ công, ban chỉ đạo 57, phần mềm, trực tuyến", 1),
                ("XD_DANG_CAN_BO", "Xây dựng Đảng & Cán bộ", "Tổ chức cán bộ, phát triển đảng viên, bảo vệ chính trị nội bộ, sinh hoạt chi bộ", "xây dựng đảng, tổ chức, đảng viên, kết nạp, cán bộ, chi bộ, sinh hoạt, chính trị nội bộ, đào tạo, bồi dưỡng", 2),
                ("KT_GIAM_SAT", "Kiểm tra & Giám sát", "Uỷ ban Kiểm tra, giám sát chuyên đề, thi hành kỷ luật Đảng, phòng chống tham nhũng", "kiểm tra, giám sát, kỷ luật, ubkt, uỷ ban kiểm tra, khiếu nại, tố cáo, vi phạm, phòng chống tham nhũng", 3),
                ("KINH_TE_NGAN_SACH", "Kinh tế & Ngân sách", "Tài chính ngân sách xã, đầu tư công, phát triển kinh tế, nông thôn mới nâng cao", "kinh tế, ngân sách, thu chi, tài chính, đầu tư công, nông thôn mới, tăng trưởng, dự toán, quyết toán, thuế", 4),
                ("DAT_DAI_MOI_TRUONG", "Đất đai & Tài nguyên", "Quản lý đất đai, bồi thường giải phóng mặt bằng, tài nguyên khoáng sản, môi trường", "đất đai, tài nguyên, môi trường, khoáng sản, quy hoạch, gcn, bồi thường, tái định cư, trật tự xây dựng", 5),
                ("VAN_HOA_XA_HOI", "Văn hoá & Xã hội", "Văn hoá, giáo dục, y tế, an sinh xã hội, giảm nghèo, chính sách dân tộc Raglai", "văn hoá, giáo dục, y tế, an sinh, giảm nghèo, hộ nghèo, dân tộc, tôn giáo, raglai, chính sách xã hội, người có công", 6),
                ("QUOC_PHONG_AN_NINH", "Quốc phòng & An ninh", "Quốc phòng quân sự địa phương, an ninh trật tự, công an xã, tuyển quân, PCCC", "quốc phòng, an ninh, trật tự, quân sự, công an, tuyển quân, nghĩa vụ quân sự, pccc, phòng cháy, an toàn giao thông", 7),
                ("VAN_PHONG_THI_DUA", "Nội bộ Văn phòng & Quy chế", "Công tác văn phòng cấp uỷ, quy chế làm việc, thi đua khen thưởng, văn thư", "văn phòng, quy chế làm việc, thi đua, khen thưởng, văn thư, lưu trữ, nội bộ, phân công công tác, giao ban", 8),
            ]
            cursor.executemany("""
            INSERT INTO danh_muc_chuyen_de (ma_chuyen_de, ten_chuyen_de, mo_ta, tu_khoa_nhan_dien, thu_tu)
            VALUES (?, ?, ?, ?, ?);
            """, default_chuyen_de)

        # 9. Bảng Xác thực OTP qua Zalo (Zalo Phone Login)
        cursor.execute("""
        CREATE TABLE IF NOT EXISTS xac_thuc_otp (
            phone TEXT PRIMARY KEY,
            otp_code TEXT NOT NULL,
            created_at REAL NOT NULL,
            expires_at REAL NOT NULL,
            attempts INTEGER DEFAULT 0
        );
        """)

        # 9.5 Bảng Phiên Đăng Nhập Cán Bộ (Session Tokens bền vững)
        cursor.execute("""
        CREATE TABLE IF NOT EXISTS phien_dang_nhap (
            token TEXT PRIMARY KEY,
            can_bo_id TEXT NOT NULL,
            so_dien_thoai TEXT NOT NULL,
            ho_ten TEXT NOT NULL,
            chuc_vu TEXT,
            co_quan TEXT,
            co_quan_code TEXT,
            vai_tro TEXT DEFAULT 'can_bo',
            created_at REAL NOT NULL,
            expires_at REAL NOT NULL,
            FOREIGN KEY (can_bo_id) REFERENCES danh_ba_can_bo(can_bo_id) ON DELETE CASCADE
        );
        """)
        cursor.execute("CREATE INDEX IF NOT EXISTS idx_token_expires ON phien_dang_nhap(expires_at);")

        # 9.6 Bảng Trạng Thái Phiên Hội Thoại (Session State & Attachments bền vững đa worker)
        cursor.execute("""
        CREATE TABLE IF NOT EXISTS phien_hoi_thoai_state (
            session_id TEXT PRIMARY KEY,
            attachments_json TEXT DEFAULT '[]',
            pending_json TEXT,
            awaiting TEXT,
            rolling_summary TEXT DEFAULT '',
            summary_turn_count INTEGER DEFAULT 0,
            last_active REAL NOT NULL,
            updated_at TEXT DEFAULT CURRENT_TIMESTAMP
        );
        """)
        # Migration an toàn cho DB cũ chưa có cột rolling_summary / summary_turn_count
        cursor.execute("PRAGMA table_info(phien_hoi_thoai_state);")
        state_cols = {row["name"] for row in cursor.fetchall()}
        if "rolling_summary" not in state_cols:
            cursor.execute("ALTER TABLE phien_hoi_thoai_state ADD COLUMN rolling_summary TEXT DEFAULT '';")
        if "summary_turn_count" not in state_cols:
            cursor.execute("ALTER TABLE phien_hoi_thoai_state ADD COLUMN summary_turn_count INTEGER DEFAULT 0;")

        # 10. Bảng Nhật ký Hội thoại Đa kênh (Web Chat & Zalo Bot)
        cursor.execute("""
        CREATE TABLE IF NOT EXISTS nhat_ky_hoi_thoai (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            session_id TEXT NOT NULL,
            channel TEXT NOT NULL DEFAULT 'web',
            can_bo_id TEXT,
            so_dien_thoai TEXT,
            ho_ten TEXT,
            co_quan TEXT,
            vai_tro TEXT DEFAULT 'can_bo',
            message_text TEXT NOT NULL,
            attachment_names TEXT DEFAULT '',
            bot_reply TEXT NOT NULL,
            model_used TEXT,
            latency_ms INTEGER DEFAULT 0,
            created_at TEXT DEFAULT CURRENT_TIMESTAMP,
            FOREIGN KEY (can_bo_id) REFERENCES danh_ba_can_bo(can_bo_id) ON DELETE SET NULL
        );
        """)
        cursor.execute("CREATE INDEX IF NOT EXISTS idx_chat_log_session ON nhat_ky_hoi_thoai(session_id);")
        cursor.execute("CREATE INDEX IF NOT EXISTS idx_chat_log_canbo ON nhat_ky_hoi_thoai(can_bo_id);")
        cursor.execute("CREATE INDEX IF NOT EXISTS idx_chat_log_channel ON nhat_ky_hoi_thoai(channel, created_at);")

        # Tự động dọn dẹp các bản ghi log giả lập kênh 'web' bị trùng lặp của phiên Zalo (do lỗi phiên bản trước)
        cursor.execute("DELETE FROM nhat_ky_hoi_thoai WHERE channel = 'web' AND session_id LIKE 'zalo_%';")

        # Tự động nâng cấp cột rag_sources cho bảng nhat_ky_hoi_thoai nếu chưa có
        cursor.execute("PRAGMA table_info(nhat_ky_hoi_thoai);")
        chat_log_cols = {row["name"] for row in cursor.fetchall()}
        if "rag_sources" not in chat_log_cols:
            cursor.execute("ALTER TABLE nhat_ky_hoi_thoai ADD COLUMN rag_sources TEXT DEFAULT '';")

        # 11. Bảng Cảm biến Telemetry Học hỏi (Ghi nhận lỗi linter & chỉ đạo sửa dự thảo)
        cursor.execute("""
        CREATE TABLE IF NOT EXISTS agent_telemetry_events (
            event_id INTEGER PRIMARY KEY AUTOINCREMENT,
            event_type TEXT NOT NULL,
            doc_type TEXT DEFAULT '',
            rule_code TEXT NOT NULL,
            severity TEXT DEFAULT 'info',
            session_id TEXT DEFAULT '',
            can_bo_id TEXT,
            vai_tro TEXT DEFAULT 'can_bo',
            is_trusted INTEGER DEFAULT 1,
            detail_json TEXT DEFAULT '{}',
            created_at TEXT DEFAULT CURRENT_TIMESTAMP
        );
        """)
        cursor.execute("""
        CREATE INDEX IF NOT EXISTS idx_telemetry_type_rule
            ON agent_telemetry_events(event_type, rule_code, created_at DESC);
        """)
        cursor.execute("""
        CREATE INDEX IF NOT EXISTS idx_telemetry_created
            ON agent_telemetry_events(created_at DESC);
        """)

        # 12. Bảng Trí nhớ Sự thật Lưỡng thời & Hồ sơ Cán bộ (Bi-Temporal Semantic Memory)
        cursor.execute("""
        CREATE TABLE IF NOT EXISTS agent_memory_facts (
            fact_id INTEGER PRIMARY KEY AUTOINCREMENT,
            scope TEXT NOT NULL DEFAULT 'ORG',
            owner_can_bo_id TEXT,
            subject TEXT NOT NULL,
            predicate TEXT NOT NULL,
            object_value TEXT NOT NULL,
            valid_from TEXT NOT NULL,
            valid_to TEXT,
            status TEXT NOT NULL DEFAULT 'ACTIVE',
            superseded_by INTEGER,
            source_type TEXT DEFAULT 'ADMIN_MANUAL',
            source_ref TEXT DEFAULT '',
            pinned INTEGER DEFAULT 0,
            confidence REAL DEFAULT 1.0,
            approved_by TEXT,
            created_at TEXT DEFAULT CURRENT_TIMESTAMP,
            updated_at TEXT DEFAULT CURRENT_TIMESTAMP,
            FOREIGN KEY (owner_can_bo_id) REFERENCES danh_ba_can_bo(can_bo_id) ON DELETE CASCADE
        );
        """)
        cursor.execute("""
        CREATE INDEX IF NOT EXISTS idx_facts_scope_status
            ON agent_memory_facts(scope, status, owner_can_bo_id);
        """)
        cursor.execute("""
        CREATE INDEX IF NOT EXISTS idx_facts_subject_pred
            ON agent_memory_facts(subject, predicate, status);
        """)
        cursor.execute("""
        CREATE INDEX IF NOT EXISTS idx_facts_valid_dates
            ON agent_memory_facts(valid_from, valid_to);
        """)

        # 13. Bảng Trí nhớ Kinh nghiệm Ca (Episodic Memory & Case-Based Reasoning)
        cursor.execute("""
        CREATE TABLE IF NOT EXISTS agent_episodes (
            episode_id INTEGER PRIMARY KEY AUTOINCREMENT,
            category TEXT NOT NULL DEFAULT 'DHTN_ROUTING',
            doc_type TEXT DEFAULT 'ALL',
            context_summary TEXT NOT NULL,
            action_taken TEXT NOT NULL,
            lesson_learned TEXT NOT NULL,
            tags TEXT DEFAULT '',
            source_ref TEXT DEFAULT '',
            embedding BLOB,
            embedding_dim INTEGER DEFAULT 0,
            embedding_model TEXT DEFAULT '',
            hit_count INTEGER DEFAULT 0,
            pinned INTEGER DEFAULT 0,
            status TEXT NOT NULL DEFAULT 'ACTIVE',
            approved_by TEXT,
            created_at TEXT DEFAULT CURRENT_TIMESTAMP,
            last_used_at TEXT
        );
        """)
        cursor.execute("""
        CREATE INDEX IF NOT EXISTS idx_episodes_cat_status
            ON agent_episodes(category, status, doc_type);
        """)

        # 14. Bảng ảo FTS5 Song ngữ cho Trí nhớ Kinh nghiệm Ca
        cursor.execute("""
        CREATE VIRTUAL TABLE IF NOT EXISTS agent_episodes_fts USING fts5(
            episode_id UNINDEXED,
            category UNINDEXED,
            doc_type UNINDEXED,
            context_summary,
            action_taken,
            lesson_learned,
            tags,
            search_nodiacritic,
            tokenize="unicode61 remove_diacritics 0 tokenchars '-/.'"
        );
        """)

        # 15. Bảng Hàng đợi Đề xuất Học hỏi & Tự tiến hoá (Sleep-Time Compute HITL Queue)
        cursor.execute("""
        CREATE TABLE IF NOT EXISTS agent_learning_proposals (
            proposal_id INTEGER PRIMARY KEY AUTOINCREMENT,
            proposal_key TEXT UNIQUE,
            target_layer TEXT NOT NULL DEFAULT 'EPISODE',
            target_ref TEXT DEFAULT '',
            title TEXT NOT NULL,
            rationale TEXT NOT NULL,
            proposed_payload_json TEXT NOT NULL DEFAULT '{}',
            evidence_count INTEGER DEFAULT 1,
            source_type TEXT DEFAULT 'SLEEP_CONSOLIDATION',
            status TEXT NOT NULL DEFAULT 'PENDING_REVIEW',
            reviewed_by TEXT,
            review_note TEXT DEFAULT '',
            reviewed_at TEXT,
            applied_ref TEXT DEFAULT '',
            created_at TEXT DEFAULT CURRENT_TIMESTAMP,
            updated_at TEXT DEFAULT CURRENT_TIMESTAMP
        );
        """)
        cursor.execute("""
        CREATE INDEX IF NOT EXISTS idx_proposals_status_layer
            ON agent_learning_proposals(status, target_layer, created_at DESC);
        """)

        # 16. Bảng Hồ sơ Giao tiếp & Ngữ cảnh Con người Động (`can_bo_context`)
        cursor.execute("""
        CREATE TABLE IF NOT EXISTS can_bo_context (
            can_bo_id TEXT PRIMARY KEY,
            vai_tro_dau_moi TEXT NOT NULL DEFAULT 'PRIMARY',
            xung_ho_uu_tien TEXT DEFAULT 'Đồng chí',
            giong_van TEXT NOT NULL DEFAULT 'THAN_THIEN',
            trang_thai_hien_dien TEXT NOT NULL DEFAULT 'BINH_THUONG',
            vang_mat_den TEXT DEFAULT '',
            nguoi_thay_the_id TEXT DEFAULT '',
            gio_tranh_lam_phien_json TEXT DEFAULT '{"lunch": ["11:30", "13:30"], "night": ["18:00", "07:00"], "sunday": true}',
            kenh_uu_tien TEXT DEFAULT 'zalo_magic_link',
            ghi_chu_con_nguoi TEXT DEFAULT '',
            updated_at TEXT DEFAULT CURRENT_TIMESTAMP
        );
        """)

        # 17. Bảng Chiến dịch Thu thập Thông tin Chủ động (`collection_campaigns`)
        cursor.execute("""
        CREATE TABLE IF NOT EXISTS collection_campaigns (
            campaign_id TEXT PRIMARY KEY,
            ten_chien_dich TEXT NOT NULL,
            loai TEXT NOT NULL DEFAULT 'BC_TUAN',
            mo_ta_yeu_cau TEXT DEFAULT '',
            han_chot TEXT DEFAULT '',
            bat_buoc_co_quans_json TEXT NOT NULL DEFAULT '["UBND"]',
            approval_mode TEXT NOT NULL DEFAULT 'STRICT_ALL',
            trang_thai TEXT NOT NULL DEFAULT 'DANG_THU',
            drive_output_url TEXT DEFAULT '',
            output_file_path TEXT DEFAULT '',
            created_by TEXT DEFAULT 'Ngô Hoàng Việt',
            created_at TEXT DEFAULT CURRENT_TIMESTAMP,
            updated_at TEXT DEFAULT CURRENT_TIMESTAMP
        );
        """)
        cursor.execute("""
        CREATE INDEX IF NOT EXISTS idx_campaigns_status
            ON collection_campaigns(trang_thai, created_at DESC);
        """)

        # 18. Bảng Đầu mối Theo dõi từng Cơ quan trong Chiến dịch (`collection_targets`)
        cursor.execute("""
        CREATE TABLE IF NOT EXISTS collection_targets (
            target_id TEXT PRIMARY KEY,
            campaign_id TEXT NOT NULL,
            co_quan_code TEXT NOT NULL,
            co_quan_name TEXT DEFAULT '',
            can_bo_id TEXT NOT NULL,
            trang_thai TEXT NOT NULL DEFAULT 'CHUA_HOI',
            hen_nhac_lai_luc TEXT DEFAULT '',
            so_lan_nhac INTEGER NOT NULL DEFAULT 0,
            magic_token TEXT UNIQUE,
            magic_token_expires_at TEXT DEFAULT '',
            rubric_json TEXT DEFAULT '[]',
            collected_text TEXT DEFAULT '',
            collected_files_json TEXT DEFAULT '[]',
            missing_items_json TEXT DEFAULT '[]',
            ly_do_ghi_nhan TEXT DEFAULT '',
            last_inbound_at TEXT DEFAULT '',
            updated_at TEXT DEFAULT CURRENT_TIMESTAMP,
            UNIQUE(campaign_id, co_quan_code)
        );
        """)
        cursor.execute("""
        CREATE INDEX IF NOT EXISTS idx_targets_campaign_status
            ON collection_targets(campaign_id, trang_thai);
        """)
        cursor.execute("""
        CREATE INDEX IF NOT EXISTS idx_targets_magic_token
            ON collection_targets(magic_token);
        """)

        # 19. Bảng Hàng đợi Duyệt & Gửi Tin nhắn Đi HITL (`outbound_message_queue`)
        cursor.execute("""
        CREATE TABLE IF NOT EXISTS outbound_message_queue (
            msg_id INTEGER PRIMARY KEY AUTOINCREMENT,
            idempotency_key TEXT UNIQUE NOT NULL,
            campaign_id TEXT DEFAULT '',
            target_id TEXT DEFAULT '',
            co_quan_code TEXT DEFAULT '',
            can_bo_id TEXT DEFAULT '',
            recipient_name TEXT DEFAULT '',
            zalo_chat_id TEXT DEFAULT '',
            msg_type TEXT NOT NULL DEFAULT 'INITIAL_ASK',
            draft_text TEXT NOT NULL,
            final_text TEXT DEFAULT '',
            attachment_path TEXT DEFAULT '',
            evaluator_flags_json TEXT DEFAULT '[]',
            status TEXT NOT NULL DEFAULT 'PENDING_APPROVAL',
            approved_by TEXT DEFAULT '',
            approved_at TEXT DEFAULT '',
            sent_at TEXT DEFAULT '',
            zalo_msg_id TEXT DEFAULT '',
            error_detail TEXT DEFAULT '',
            expires_at TEXT DEFAULT '',
            created_at TEXT DEFAULT CURRENT_TIMESTAMP,
            updated_at TEXT DEFAULT CURRENT_TIMESTAMP
        );
        """)
        cursor.execute("""
        CREATE INDEX IF NOT EXISTS idx_outbox_status_created
            ON outbound_message_queue(status, created_at DESC);
        """)

        # Đảm bảo tài khoản Quản trị viên của đồng chí Ngô Hoàng Việt luôn tồn tại
        cursor.execute("""
        INSERT INTO danh_ba_can_bo (can_bo_id, ho_ten, chuc_vu, co_quan, co_quan_code, co_quan_loai, so_dien_thoai, vai_tro, is_active)
        VALUES ('CB-ADMIN-01', 'Ngô Hoàng Việt', 'Phó Chánh Văn phòng Đảng uỷ', 'Văn phòng Đảng uỷ', 'VPDU', 'co_quan_dang', '0327777707', 'admin', 1)
        ON CONFLICT(can_bo_id) DO UPDATE SET 
            ho_ten = 'Ngô Hoàng Việt',
            chuc_vu = 'Phó Chánh Văn phòng Đảng uỷ',
            so_dien_thoai = '0327777707',
            vai_tro = 'admin';
        """)

        # Chuẩn hoá co_quan_code bị gán nhầm và đảm bảo đủ 06 đầu mối cơ quan chính thức
        _ensure_six_agency_liaisons_cursor(cursor)

        logger.info(f"Đã khởi tạo và kết nối thành công CSDL SQLite WAL: {DB_FILE}")


# ==============================================================================
# 1. CÁC HÀM CRUD CHO DANH BẠ CÁN BỘ & ĐƠN VỊ (`danh_ba_can_bo`)
# ==============================================================================

def add_or_update_can_bo(can_bo: Dict[str, Any]) -> bool:
    """Thêm mới hoặc cập nhật thông tin cán bộ."""
    with get_db_connection() as conn:
        cursor = conn.cursor()
        cursor.execute("""
        INSERT INTO danh_ba_can_bo (
            can_bo_id, ho_ten, chuc_vu, co_quan, co_quan_code, co_quan_loai,
            zalo_chat_id, zalo_user_id, so_dien_thoai, vai_tro, is_active, updated_at
        ) VALUES (
            :can_bo_id, :ho_ten, :chuc_vu, :co_quan, :co_quan_code, :co_quan_loai,
            :zalo_chat_id, :zalo_user_id, :so_dien_thoai, :vai_tro, :is_active, CURRENT_TIMESTAMP
        )
        ON CONFLICT(can_bo_id) DO UPDATE SET
            ho_ten = excluded.ho_ten,
            chuc_vu = excluded.chuc_vu,
            co_quan = excluded.co_quan,
            co_quan_code = excluded.co_quan_code,
            co_quan_loai = excluded.co_quan_loai,
            zalo_chat_id = COALESCE(excluded.zalo_chat_id, danh_ba_can_bo.zalo_chat_id),
            zalo_user_id = COALESCE(excluded.zalo_user_id, danh_ba_can_bo.zalo_user_id),
            so_dien_thoai = COALESCE(excluded.so_dien_thoai, danh_ba_can_bo.so_dien_thoai),
            vai_tro = excluded.vai_tro,
            is_active = excluded.is_active,
            updated_at = CURRENT_TIMESTAMP;
        """, {
            "can_bo_id": can_bo["can_bo_id"],
            "ho_ten": can_bo["ho_ten"],
            "chuc_vu": can_bo["chuc_vu"],
            "co_quan": can_bo["co_quan"],
            "co_quan_code": can_bo["co_quan_code"],
            "co_quan_loai": can_bo.get("co_quan_loai", "chuyen_vien"),
            "zalo_chat_id": can_bo.get("zalo_chat_id"),
            "zalo_user_id": can_bo.get("zalo_user_id"),
            "so_dien_thoai": can_bo.get("so_dien_thoai"),
            "vai_tro": can_bo.get("vai_tro", "chuyen_vien"),
            "is_active": can_bo.get("is_active", 1),
        })
        return True


def delete_can_bo(can_bo_id: str) -> bool:
    """Xoá cán bộ khỏi danh bạ (Bảo vệ: không cho phép xoá tài khoản Admin 0327777707)."""
    with get_db_connection() as conn:
        cursor = conn.cursor()
        cursor.execute("SELECT vai_tro, so_dien_thoai FROM danh_ba_can_bo WHERE can_bo_id = ?", (can_bo_id,))
        row = cursor.fetchone()
        if not row:
            return False
        if row["so_dien_thoai"] == "0327777707":
            raise ValueError("Không thể xoá tài khoản Quản trị viên (Admin) chính của hệ thống!")
        cursor.execute("DELETE FROM danh_ba_can_bo WHERE can_bo_id = ?", (can_bo_id,))
        return cursor.rowcount > 0


def get_all_can_bo(only_active: bool = True) -> List[Dict[str, Any]]:
    """Lấy danh sách cán bộ toàn hệ thống."""
    with get_db_connection() as conn:
        cursor = conn.cursor()
        query = "SELECT * FROM danh_ba_can_bo"
        if only_active:
            query += " WHERE is_active = 1"
        query += " ORDER BY co_quan_loai, co_quan_code, can_bo_id"
        cursor.execute(query)
        return [dict(row) for row in cursor.fetchall()]


def get_can_bo_by_id(can_bo_id: str) -> Optional[Dict[str, Any]]:
    """Lấy thông tin cán bộ theo ID."""
    with get_db_connection() as conn:
        cursor = conn.cursor()
        cursor.execute("SELECT * FROM danh_ba_can_bo WHERE can_bo_id = ?", (can_bo_id,))
        row = cursor.fetchone()
        return dict(row) if row else None


def get_can_bo_by_unit(co_quan_code: str) -> List[Dict[str, Any]]:
    """Lấy danh sách cán bộ thuộc một cơ quan/đơn vị."""
    with get_db_connection() as conn:
        cursor = conn.cursor()
        cursor.execute("SELECT * FROM danh_ba_can_bo WHERE co_quan_code = ? AND is_active = 1", (co_quan_code,))
        return [dict(row) for row in cursor.fetchall()]


def get_cadres_by_agency(co_quan_code: str) -> List[Dict[str, Any]]:
    """Alias cho get_can_bo_by_unit."""
    return get_can_bo_by_unit(co_quan_code)


def get_leadership_cadres() -> List[Dict[str, Any]]:
    """Lấy danh sách cán bộ lãnh đạo Thường trực Đảng uỷ và Trưởng các cơ quan."""
    with get_db_connection() as conn:
        cursor = conn.cursor()
        cursor.execute("""
        SELECT * FROM danh_ba_can_bo 
        WHERE vai_tro IN ('lanh_dao_thuong_truc', 'lanh_dao_co_quan') 
          AND is_active = 1
        ORDER BY can_bo_id ASC;
        """)
        return [dict(row) for row in cursor.fetchall()]


# ==============================================================================
# 3. CÁC HÀM CRUD CHO SỔ NHIỆM VỤ CƠ QUAN (`so_nhiem_vu`)
# ==============================================================================

def generate_task_fingerprint(co_quan_code: str, noi_dung: str, so_hieu_vb: Optional[str] = None) -> str:
    """Tạo mã băm chuẩn hoá để chống tạo nhiệm vụ trùng lặp khi trượt tiến độ qua các tháng."""
    norm = "".join(noi_dung.lower().split())
    sh = "".join((so_hieu_vb or "").upper().split())
    raw = f"{co_quan_code.upper()}::{sh}::{norm[:120]}"
    return hashlib.sha256(raw.encode("utf-8")).hexdigest()[:24]


def add_or_update_task(task: Dict[str, Any]) -> Tuple[bool, str, str]:
    """
    Thêm mới hoặc cập nhật nhiệm vụ.
    Hỗ trợ khử trùng lặp (Deduplication) khi nhiệm vụ trượt qua các tháng.
    Trả về: (thành_công, task_id, hành_động: 'created' | 'rescheduled' | 'updated')
    """
    co_quan_code = task.get("co_quan_chu_tri_code", "UBND")
    noi_dung = task.get("noi_dung_nhiem_vu", "").strip()
    so_hieu_vb = task.get("so_hieu_vb")
    fingerprint = task.get("task_fingerprint") or generate_task_fingerprint(co_quan_code, noi_dung, so_hieu_vb)

    with get_db_connection() as conn:
        cursor = conn.cursor()
        # Kiểm tra fingerprint trùng lặp
        cursor.execute("SELECT task_id, deadline_date, trang_thai FROM so_nhiem_vu WHERE task_fingerprint = ?", (fingerprint,))
        existing = cursor.fetchone()

        if existing:
            # Nhiệm vụ đã tồn tại -> cập nhật lùi hạn (Rescheduled)
            old_task_id = existing["task_id"]
            new_deadline = task.get("deadline_date") or existing["deadline_date"]
            cursor.execute("""
            UPDATE so_nhiem_vu
            SET deadline_date = ?,
                cap_trinh = COALESCE(?, cap_trinh),
                so_hieu_vb = COALESCE(?, so_hieu_vb),
                so_hieu_vb_ket_qua = COALESCE(?, so_hieu_vb_ket_qua),
                trang_thai = CASE WHEN trang_thai = 'Hoàn thành' THEN 'Hoàn thành' ELSE 'Chuyển tiếp tháng sau' END
            WHERE task_id = ?;
            """, (new_deadline, task.get("cap_trinh"), so_hieu_vb, task.get("so_hieu_vb_ket_qua"), old_task_id))
            return True, old_task_id, "rescheduled"

        # Nếu chưa tồn tại -> tạo mới (dùng MAX số thứ tự để không trùng ID khi có xoá bản ghi)
        task_id = task.get("task_id")
        if not task_id:
            year = datetime.now().year
            prefix = f"NV-{year}-"
            cursor.execute(
                "SELECT MAX(CAST(SUBSTR(task_id, ?) AS INTEGER)) AS max_seq FROM so_nhiem_vu WHERE task_id LIKE ?",
                (len(prefix) + 1, f"{prefix}%"),
            )
            row_max = cursor.fetchone()
            next_seq = (row_max["max_seq"] or 0) + 1
            task_id = f"{prefix}{next_seq:04d}"

        co_quan_phoi_hop = task.get("co_quan_phoi_hop", "[]")
        if isinstance(co_quan_phoi_hop, (list, tuple)):
            co_quan_phoi_hop = json.dumps(co_quan_phoi_hop, ensure_ascii=False)

        deadline_val = task.get("deadline_date")
        if isinstance(deadline_val, str) and not deadline_val.strip():
            deadline_val = None

        cursor.execute("""
        INSERT INTO so_nhiem_vu (
            task_id, task_fingerprint, so_hieu_vb, doc_id, can_bo_id,
            co_quan_chu_tri, co_quan_chu_tri_code, co_quan_phoi_hop,
            lanh_dao_chi_dao, cap_trinh, noi_dung_nhiem_vu, ngay_giao,
            deadline_date, deadline_time, deadline_type, che_do_bao_cao,
            trang_thai, muc_do_uu_tien, linh_vuc, ket_qua_bao_cao,
            so_hieu_vb_ket_qua, created_from_wf, created_at
        ) VALUES (
            :task_id, :task_fingerprint, :so_hieu_vb, :doc_id, :can_bo_id,
            :co_quan_chu_tri, :co_quan_chu_tri_code, :co_quan_phoi_hop,
            :lanh_dao_chi_dao, :cap_trinh, :noi_dung_nhiem_vu, :ngay_giao,
            :deadline_date, :deadline_time, :deadline_type, :che_do_bao_cao,
            :trang_thai, :muc_do_uu_tien, :linh_vuc, :ket_qua_bao_cao,
            :so_hieu_vb_ket_qua, :created_from_wf, CURRENT_TIMESTAMP
        );
        """, {
            "task_id": task_id,
            "task_fingerprint": fingerprint,
            "so_hieu_vb": so_hieu_vb,
            "doc_id": task.get("doc_id"),
            "can_bo_id": task.get("can_bo_id"),
            "co_quan_chu_tri": task.get("co_quan_chu_tri", "UBND xã"),
            "co_quan_chu_tri_code": co_quan_code,
            "co_quan_phoi_hop": co_quan_phoi_hop,
            "lanh_dao_chi_dao": task.get("lanh_dao_chi_dao"),
            "cap_trinh": task.get("cap_trinh"),
            "noi_dung_nhiem_vu": noi_dung,
            "ngay_giao": task.get("ngay_giao", datetime.now().strftime("%Y-%m-%d")),
            "deadline_date": deadline_val,
            "deadline_time": task.get("deadline_time", "17:00"),
            "deadline_type": task.get("deadline_type", "EXACT"),
            "che_do_bao_cao": task.get("che_do_bao_cao"),
            "trang_thai": task.get("trang_thai", "Chưa thực hiện"),
            "muc_do_uu_tien": task.get("muc_do_uu_tien", "Bình thường"),
            "linh_vuc": task.get("linh_vuc", "Chung"),
            "ket_qua_bao_cao": task.get("ket_qua_bao_cao"),
            "so_hieu_vb_ket_qua": task.get("so_hieu_vb_ket_qua"),
            "created_from_wf": task.get("created_from_wf", "manual"),
        })
        return True, task_id, "created"


def get_tasks(
    trang_thai: Optional[str] = None,
    co_quan_code: Optional[str] = None,
    cap_trinh: Optional[str] = None,
    tu_ngay: Optional[str] = None,
    den_ngay: Optional[str] = None,
    limit: int = 100
) -> List[Dict[str, Any]]:
    """Truy vấn danh sách nhiệm vụ theo nhiều tiêu chí lọc."""
    with get_db_connection() as conn:
        cursor = conn.cursor()
        clauses = []
        params = []

        if trang_thai:
            clauses.append("trang_thai = ?")
            params.append(trang_thai)
        if co_quan_code:
            clauses.append("co_quan_chu_tri_code = ?")
            params.append(co_quan_code)
        if cap_trinh:
            clauses.append("cap_trinh LIKE ?")
            params.append(f"%{cap_trinh}%")
        if tu_ngay:
            clauses.append("deadline_date >= ?")
            params.append(tu_ngay)
        if den_ngay:
            clauses.append("deadline_date <= ?")
            params.append(den_ngay)

        where_sql = (" WHERE " + " AND ".join(clauses)) if clauses else ""
        sql = f"SELECT * FROM so_nhiem_vu{where_sql} ORDER BY CASE WHEN deadline_date IS NULL OR deadline_date = '' THEN 1 ELSE 0 END, deadline_date ASC, muc_do_uu_tien DESC LIMIT ?"
        params.append(limit)

        cursor.execute(sql, tuple(params))
        results = []
        for row in cursor.fetchall():
            d = dict(row)
            try:
                d["co_quan_phoi_hop"] = json.loads(d["co_quan_phoi_hop"])
            except Exception:
                pass
            results.append(d)
        return results


def update_task_status(task_id: str, trang_thai: str, ket_qua: str = "") -> bool:
    """
    Cập nhật trạng thái nhiệm vụ (Hoàn thành / Đang thực hiện / Chưa thực hiện / Quá hạn).
    Chuẩn hoá nhất quán giữa `trang_thai` và `completed_at`:
    - Nếu là trạng thái hoàn thành -> chuẩn hoá 'Hoàn thành' và bảo đảm có `completed_at`.
    - Nếu chuyển về chưa hoàn thành -> đặt `completed_at = NULL` để tránh mâu thuẫn dữ liệu.
    """
    norm_raw = str(trang_thai or "").strip()
    is_done = norm_raw.lower() in ("hoàn thành", "hoan_thanh", "đã hoàn thành", "da_hoan_thanh", "done", "completed")
    final_status = "Hoàn thành" if is_done else norm_raw
    with get_db_connection() as conn:
        cursor = conn.cursor()
        if is_done:
            completed_at = datetime.now().isoformat()
            cursor.execute("""
            UPDATE so_nhiem_vu
            SET trang_thai = ?,
                ket_qua_bao_cao = CASE WHEN ? != '' THEN ? ELSE ket_qua_bao_cao END,
                completed_at = COALESCE(completed_at, ?)
            WHERE task_id = ?;
            """, (final_status, ket_qua, ket_qua, completed_at, task_id))
        else:
            cursor.execute("""
            UPDATE so_nhiem_vu
            SET trang_thai = ?,
                ket_qua_bao_cao = CASE WHEN ? != '' THEN ? ELSE ket_qua_bao_cao END,
                completed_at = NULL
            WHERE task_id = ?;
            """, (final_status, ket_qua, ket_qua, task_id))
        return cursor.rowcount > 0


def delete_task(task_id: str) -> bool:
    """Xoá một nhiệm vụ theo ID."""
    with get_db_connection() as conn:
        cursor = conn.cursor()
        cursor.execute("DELETE FROM so_nhiem_vu WHERE task_id = ?", (task_id,))
        return cursor.rowcount > 0


# ==============================================================================
# 4. CÁC HÀM QUẢN LÝ KHO VĂN BẢN & ĐỒ THỊ LIÊN KẾT (`so_van_ban`, `van_ban_lien_ket`)
# ==============================================================================

def make_canonical_doc_key(so_hieu: str, ngay_iso: str, co_quan_code: str) -> str:
    """Tạo canonical key chuẩn chống trùng số hiệu: {so_hieu}_{ngay_ISO}_{co_quan}."""
    norm_so = "".join(so_hieu.upper().split())
    norm_ngay = ngay_iso.strip()
    norm_cq = co_quan_code.upper().strip()
    return f"{norm_so}_{norm_ngay}_{norm_cq}"


def add_or_update_document(doc: Dict[str, Any]) -> str:
    """
    Thêm mới hoặc cập nhật văn bản vào so_van_ban.
    Đồng thời tự động xử lý quan hệ thay thế/sửa đổi văn bản cũ.
    """
    doc_id = doc.get("doc_id")
    so_hieu = doc["so_hieu_vb"].strip()
    ngay_ban_hanh = doc.get("ngay_ban_hanh", datetime.now().strftime("%Y-%m-%d"))
    co_quan_code = doc.get("co_quan_ban_hanh_code", "DU")
    
    if not doc_id:
        doc_id = make_canonical_doc_key(so_hieu, ngay_ban_hanh, co_quan_code)

    file_path = doc.get("file_path", "")
    file_hash = doc.get("file_hash")
    if not file_hash and file_path and Path(file_path).exists():
        with open(file_path, "rb") as f:
            file_hash = hashlib.sha256(f.read()).hexdigest()
    elif not file_hash:
        file_hash = hashlib.sha256(f"{doc_id}_{datetime.now()}".encode("utf-8")).hexdigest()

    nam_ban_hanh = int(ngay_ban_hanh.split("-")[0]) if "-" in ngay_ban_hanh else 2026
    giai_doan = "TRUOC_SAP_NHAP" if ngay_ban_hanh < "2025-07-01" else "SAU_SAP_NHAP"

    with get_db_connection() as conn:
        cursor = conn.cursor()
        cursor.execute("""
        INSERT INTO so_van_ban (
            doc_id, file_hash, ma_ho_so_eoffice, so_hieu_vb, loai_luong,
            the_loai_vb, cap_ban_hanh, co_quan_ban_hanh, co_quan_ban_hanh_code,
            ngay_ban_hanh, nam_ban_hanh, giai_doan_lich_su, trich_yeu,
            nhom_vong_doi, trong_so_tham_quyen, ma_chuyen_de,
            trang_thai_hieu_luc, bi_thay_the_boi_so_hieu, nguoi_ky,
            file_path, gdrive_url, created_at
        ) VALUES (
            :doc_id, :file_hash, :ma_ho_so_eoffice, :so_hieu_vb, :loai_luong,
            :the_loai_vb, :cap_ban_hanh, :co_quan_ban_hanh, :co_quan_ban_hanh_code,
            :ngay_ban_hanh, :nam_ban_hanh, :giai_doan_lich_su, :trich_yeu,
            :nhom_vong_doi, :trong_so_tham_quyen, :ma_chuyen_de,
            :trang_thai_hieu_luc, :bi_thay_the_boi_so_hieu, :nguoi_ky,
            :file_path, :gdrive_url, CURRENT_TIMESTAMP
        )
        ON CONFLICT(doc_id) DO UPDATE SET
            so_hieu_vb = excluded.so_hieu_vb,
            trich_yeu = excluded.trich_yeu,
            nhom_vong_doi = excluded.nhom_vong_doi,
            trong_so_tham_quyen = excluded.trong_so_tham_quyen,
            ma_chuyen_de = excluded.ma_chuyen_de,
            trang_thai_hieu_luc = excluded.trang_thai_hieu_luc,
            bi_thay_the_boi_so_hieu = excluded.bi_thay_the_boi_so_hieu,
            file_path = excluded.file_path,
            gdrive_url = excluded.gdrive_url;
        """, {
            "doc_id": doc_id,
            "file_hash": file_hash,
            "ma_ho_so_eoffice": doc.get("ma_ho_so_eoffice"),
            "so_hieu_vb": so_hieu,
            "loai_luong": doc.get("loai_luong", "VAN_BAN_DI"),
            "the_loai_vb": doc.get("the_loai_vb", "CV"),
            "cap_ban_hanh": doc.get("cap_ban_hanh", "XA_CONG_HAI"),
            "co_quan_ban_hanh": doc.get("co_quan_ban_hanh", "Đảng uỷ xã Công Hải"),
            "co_quan_ban_hanh_code": co_quan_code,
            "ngay_ban_hanh": ngay_ban_hanh,
            "nam_ban_hanh": nam_ban_hanh,
            "giai_doan_lich_su": giai_doan,
            "trich_yeu": doc.get("trich_yeu", ""),
            "nhom_vong_doi": doc.get("nhom_vong_doi", "THEMATIC_CASE"),
            "trong_so_tham_quyen": doc.get("trong_so_tham_quyen", 50),
            "ma_chuyen_de": doc.get("ma_chuyen_de"),
            "trang_thai_hieu_luc": doc.get("trang_thai_hieu_luc", "CON_HIEU_LUC"),
            "bi_thay_the_boi_so_hieu": doc.get("bi_thay_the_boi_so_hieu"),
            "nguoi_ky": doc.get("nguoi_ky"),
            "file_path": file_path,
            "gdrive_url": doc.get("gdrive_url"),
        })

        # Nếu văn bản mới thay thế văn bản cũ -> cập nhật trạng thái văn bản cũ
        bi_thay_the = doc.get("thay_the_so_hieu")
        if bi_thay_the:
            cursor.execute("""
            UPDATE so_van_ban
            SET trang_thai_hieu_luc = 'BI_THAY_THE',
                bi_thay_the_boi_so_hieu = ?
            WHERE so_hieu_vb = ?;
            """, (so_hieu, bi_thay_the))

            # Ghi vào bảng đồ thị liên kết
            cursor.execute("""
            INSERT OR IGNORE INTO van_ban_lien_ket (vb_nguon_doc_id, vb_nguon_so_hieu, vb_dich_so_hieu, loai_quan_he)
            VALUES (?, ?, ?, 'THAY_THE');
            """, (doc_id, so_hieu, bi_thay_the))

        return doc_id


def add_document_link(doc_id: str, vb_nguon_so: str, vb_dich_so: str, loai_quan_he: str, ghi_chu: str = "") -> bool:
    """Thêm quan hệ giữa 2 văn bản (Căn cứ, Thực hiện, Thay thế, Báo cáo cho)."""
    with get_db_connection() as conn:
        cursor = conn.cursor()
        cursor.execute("""
        INSERT OR REPLACE INTO van_ban_lien_ket (
            vb_nguon_doc_id, vb_nguon_so_hieu, vb_dich_so_hieu, loai_quan_he, ghi_chu_quan_he
        ) VALUES (?, ?, ?, ?, ?);
        """, (doc_id, vb_nguon_so, vb_dich_so, loai_quan_he, ghi_chu))
        return True


def get_linked_documents(so_hieu: str) -> List[Dict[str, Any]]:
    """Lấy danh sách các văn bản có liên kết trực tiếp (1-hop) với số hiệu văn bản này."""
    with get_db_connection() as conn:
        cursor = conn.cursor()
        cursor.execute("""
        SELECT * FROM van_ban_lien_ket
        WHERE vb_nguon_so_hieu = ? OR vb_dich_so_hieu = ?;
        """, (so_hieu, so_hieu))
        return [dict(row) for row in cursor.fetchall()]


def _so_hieu_variants(so_hieu: str) -> List[str]:
    """Sinh các biến thể chuẩn hoá của số hiệu (01-NQ/ĐH <-> 1-NQ/ĐH, Ð -> Đ)."""
    clean = (so_hieu or "").strip().replace("\u00d0", "Đ").replace("\u00f0", "đ")
    clean = re.sub(r"\s+", "", clean)
    if not clean:
        return []
    variants = [clean]
    m = re.match(r"^(\d+)([a-zA-Z]?[-/].+)$", clean)
    if m:
        num_str, rest = m.group(1), m.group(2)
        try:
            num_val = int(num_str)
            v_pad = f"{num_val:02d}{rest}"
            v_raw = f"{num_val}{rest}"
            for v in (v_pad, v_raw):
                if v not in variants:
                    variants.append(v)
        except ValueError:
            pass
    return variants


def lookup_citation_graph(so_hieu: str) -> Dict[str, Any]:
    """
    Tra cứu Đồ thị Liên kết Văn bản 1-hop 2 chiều theo số hiệu văn bản:
    - Trạng thái hiệu lực & cảnh báo nếu văn bản đã BỊ THAY THẾ (`BI_THAY_THE`).
    - `replaced_by`: Danh sách văn bản mới hơn thay thế văn bản này.
    - `replaces`: Danh sách văn bản cũ bị văn bản này thay thế.
    - `can_cu`: Danh sách văn bản cấp trên / pháp lý mà văn bản này căn cứ hoặc thực hiện.
    - `trien_khai_boi`: Danh sách văn bản cấp dưới / triển khai dẫn chiếu tới văn bản này (chiều ngược).
    - `other_links`: Các quan hệ khác (`THAM_MUU_BAN_HANH`, `SUA_DOI_BO_SUNG`...).
    """
    variants = _so_hieu_variants(so_hieu)
    if not variants:
        return {
            "so_hieu": "",
            "found_in_db": False,
            "document": None,
            "trang_thai_hieu_luc": "UNKNOWN",
            "is_replaced": False,
            "replaced_by": [],
            "replaces": [],
            "can_cu": [],
            "trien_khai_boi": [],
            "other_links": [],
            "warning": None,
        }

    primary_so = variants[0]
    upper_variants = [v.upper() for v in variants]

    with get_db_connection() as conn:
        cursor = conn.cursor()

        placeholders = ",".join(["?"] * len(upper_variants))

        # 1. Tìm metadata văn bản trong so_van_ban
        cursor.execute(f"""
        SELECT doc_id, so_hieu_vb, the_loai_vb, co_quan_ban_hanh, ngay_ban_hanh,
               trich_yeu, nhom_vong_doi, trang_thai_hieu_luc, bi_thay_the_boi_so_hieu,
               nguoi_ky, file_path
        FROM so_van_ban
        WHERE UPPER(REPLACE(so_hieu_vb, ' ', '')) IN ({placeholders})
        ORDER BY
            CASE WHEN doc_id NOT LIKE 'VB-DI-%' THEN 1 ELSE 0 END DESC,
            ngay_ban_hanh DESC
        LIMIT 1;
        """, upper_variants)
        doc_row = cursor.fetchone()
        doc_info = dict(doc_row) if doc_row else None

        # 2. Lấy toàn bộ liên kết 1-hop 2 chiều trong van_ban_lien_ket
        cursor.execute(f"""
        SELECT link_id, vb_nguon_doc_id, vb_nguon_so_hieu, vb_dich_so_hieu, loai_quan_he, ghi_chu_quan_he
        FROM van_ban_lien_ket
        WHERE UPPER(REPLACE(vb_nguon_so_hieu, ' ', '')) IN ({placeholders})
           OR UPPER(REPLACE(vb_dich_so_hieu, ' ', '')) IN ({placeholders});
        """, upper_variants + upper_variants)
        link_rows = [dict(r) for r in cursor.fetchall()]

        # Helper làm giàu metadata từ so_van_ban cho từng số hiệu liên quan
        meta_cache: Dict[str, Optional[Dict[str, Any]]] = {}

        def _fetch_brief(target_so: str) -> Dict[str, Any]:
            key = (target_so or "").strip().upper()
            if key not in meta_cache:
                t_vars = [v.upper() for v in _so_hieu_variants(target_so)]
                if t_vars:
                    ph = ",".join(["?"] * len(t_vars))
                    cursor.execute(f"""
                    SELECT doc_id, so_hieu_vb, ngay_ban_hanh, trich_yeu,
                           nhom_vong_doi, trang_thai_hieu_luc, bi_thay_the_boi_so_hieu
                    FROM so_van_ban
                    WHERE UPPER(REPLACE(so_hieu_vb, ' ', '')) IN ({ph})
                    ORDER BY CASE WHEN doc_id NOT LIKE 'VB-DI-%' THEN 1 ELSE 0 END DESC, ngay_ban_hanh DESC
                    LIMIT 1;
                    """, t_vars)
                    r = cursor.fetchone()
                    meta_cache[key] = dict(r) if r else None
                else:
                    meta_cache[key] = None
            m = meta_cache[key]
            if m:
                return {
                    "so_hieu": m["so_hieu_vb"],
                    "doc_id": m["doc_id"],
                    "ngay_ban_hanh": m["ngay_ban_hanh"],
                    "trich_yeu": m["trich_yeu"],
                    "trang_thai_hieu_luc": m["trang_thai_hieu_luc"],
                }
            return {
                "so_hieu": target_so,
                "doc_id": None,
                "ngay_ban_hanh": "",
                "trich_yeu": "",
                "trang_thai_hieu_luc": "EXTERNAL",
            }

        replaced_by: List[Dict[str, Any]] = []
        replaces: List[Dict[str, Any]] = []
        can_cu: List[Dict[str, Any]] = []
        trien_khai_boi: List[Dict[str, Any]] = []
        other_links: List[Dict[str, Any]] = []

        seen_rb, seen_rep, seen_cc, seen_tk, seen_oth = set(), set(), set(), set(), set()

        # Kiểm tra trường bi_thay_the_boi_so_hieu trực tiếp trên bảng so_van_ban
        if doc_info and doc_info.get("bi_thay_the_boi_so_hieu"):
            rb_so = str(doc_info["bi_thay_the_boi_so_hieu"]).strip()
            if rb_so and rb_so.upper() not in seen_rb:
                seen_rb.add(rb_so.upper())
                entry = _fetch_brief(rb_so)
                entry["loai_quan_he"] = "THAY_THE"
                entry["ghi_chu"] = "Ghi nhận thay thế trong Sổ văn bản"
                replaced_by.append(entry)

        for lrow in link_rows:
            src_so = (lrow.get("vb_nguon_so_hieu") or "").strip()
            dst_so = (lrow.get("vb_dich_so_hieu") or "").strip()
            rel = (lrow.get("loai_quan_he") or "").strip().upper()
            note = lrow.get("ghi_chu_quan_he") or ""

            src_is_me = src_so.replace(" ", "").upper() in upper_variants
            dst_is_me = dst_so.replace(" ", "").upper() in upper_variants

            if rel in ("THAY_THE", "BAI_BO", "HUY_BO"):
                if dst_is_me and src_so and src_so.upper() not in seen_rb:
                    seen_rb.add(src_so.upper())
                    entry = _fetch_brief(src_so)
                    entry["loai_quan_he"] = rel
                    entry["ghi_chu"] = note
                    replaced_by.append(entry)
                elif src_is_me and dst_so and dst_so.upper() not in seen_rep:
                    seen_rep.add(dst_so.upper())
                    entry = _fetch_brief(dst_so)
                    entry["loai_quan_he"] = rel
                    entry["ghi_chu"] = note
                    replaces.append(entry)
            elif rel in ("CAN_CU", "CAN_CU_PHAP_LY", "THUC_HIEN_CHI_DAO"):
                if src_is_me and dst_so and dst_so.upper() not in seen_cc:
                    seen_cc.add(dst_so.upper())
                    entry = _fetch_brief(dst_so)
                    entry["loai_quan_he"] = rel
                    entry["ghi_chu"] = note
                    can_cu.append(entry)
                elif dst_is_me and src_so and src_so.upper() not in seen_tk:
                    seen_tk.add(src_so.upper())
                    entry = _fetch_brief(src_so)
                    entry["loai_quan_he"] = rel
                    entry["ghi_chu"] = note
                    trien_khai_boi.append(entry)
            else:
                other_so = dst_so if src_is_me else src_so
                direction = "OUTGOING" if src_is_me else "INCOMING"
                okey = f"{direction}:{rel}:{other_so.upper()}"
                if other_so and okey not in seen_oth:
                    seen_oth.add(okey)
                    entry = _fetch_brief(other_so)
                    entry["loai_quan_he"] = rel
                    entry["direction"] = direction
                    entry["ghi_chu"] = note
                    other_links.append(entry)

        trang_thai = (doc_info.get("trang_thai_hieu_luc") if doc_info else None) or "UNKNOWN"
        is_replaced = (trang_thai in ("BI_THAY_THE", "HET_HIEU_LUC", "BI_BAI_BO")) or bool(replaced_by)

        warning = None
        if is_replaced:
            if replaced_by:
                rep_names = ", ".join(r["so_hieu"] for r in replaced_by)
                warning = (
                    f"CẢNH BÁO HIỆU LỰC: Văn bản {doc_info['so_hieu_vb'] if doc_info else primary_so} "
                    f"đã BỊ THAY THẾ (trạng thái: {trang_thai}) bởi văn bản mới: {rep_names}. "
                    f"Đề nghị sử dụng văn bản thay thế mới nhất!"
                )
            else:
                warning = (
                    f"CẢNH BÁO HIỆU LỰC: Văn bản {doc_info['so_hieu_vb'] if doc_info else primary_so} "
                    f"đã hết hiệu lực / bị thay thế (trạng thái: {trang_thai})."
                )

        return {
            "so_hieu": doc_info["so_hieu_vb"] if doc_info else primary_so,
            "found_in_db": doc_info is not None,
            "document": doc_info,
            "trang_thai_hieu_luc": trang_thai,
            "is_replaced": is_replaced,
            "replaced_by": replaced_by,
            "replaces": replaces,
            "can_cu": can_cu,
            "trien_khai_boi": trien_khai_boi,
            "other_links": other_links,
            "warning": warning,
        }


# ==============================================================================
# 5. CÁC HÀM CHO HYBRID RAG (MULTI-VECTOR PARENT RETRIEVAL & FTS5 SONG NGỮ)
# ==============================================================================

_VECTOR_CACHE_LOCK = threading.Lock()
_VECTOR_CACHE: Dict[str, Any] = {
    "source": None,
    "dim": 0,
    "count": 0,
    "max_id": 0,
    "matrix": None,       # np.ndarray float32 (N, D) đã chuẩn hoá L2
    "chunk_ids": [],      # List[int]
    "doc_ids": [],        # List[str]
    "section_labels": [], # List[str]
    "sub_indices": [],    # List[int]
}


def invalidate_vector_cache() -> None:
    """Xoá cache ma trận vector trên RAM khi dữ liệu RAG thay đổi."""
    with _VECTOR_CACHE_LOCK:
        _VECTOR_CACHE["source"] = None
        _VECTOR_CACHE["dim"] = 0
        _VECTOR_CACHE["count"] = 0
        _VECTOR_CACHE["max_id"] = 0
        _VECTOR_CACHE["matrix"] = None
        _VECTOR_CACHE["chunk_ids"] = []
        _VECTOR_CACHE["doc_ids"] = []
        _VECTOR_CACHE["section_labels"] = []
        _VECTOR_CACHE["sub_indices"] = []


def _strip_vn_accents(text: str) -> str:
    """Chuyển chuỗi tiếng Việt có dấu sang không dấu để hỗ trợ tìm kiếm linh hoạt."""
    import unicodedata
    if not text:
        return ""
    text = unicodedata.normalize("NFC", text)
    text = text.replace("\u00d0", "Đ").replace("\u00f0", "đ")
    text = text.replace("đ", "d").replace("Đ", "D")
    nfkd = unicodedata.normalize("NFKD", text)
    return "".join(c for c in nfkd if not unicodedata.combining(c))


def _sync_fts_nodiacritic_with_cursor(cursor: sqlite3.Cursor) -> int:
    """Đồng bộ toàn bộ bảng `van_ban_fts_nodiacritic` từ `van_ban_chunks` + `so_van_ban`."""
    cursor.execute("DELETE FROM van_ban_fts_nodiacritic;")
    cursor.execute("""
    SELECT c.chunk_id, c.doc_id, vb.so_hieu_vb, vb.trich_yeu, c.section_path, c.chunk_text
    FROM van_ban_chunks c
    JOIN so_van_ban vb ON c.doc_id = vb.doc_id;
    """)
    rows = cursor.fetchall()
    batch = []
    for r in rows:
        so_hieu = r["so_hieu_vb"] or ""
        ty_nd = _strip_vn_accents(r["trich_yeu"] or "")
        sp_nd = _strip_vn_accents(r["section_path"] or "")
        txt_nd = _strip_vn_accents(r["chunk_text"] or "")
        batch.append((r["chunk_id"], r["doc_id"], so_hieu, ty_nd, sp_nd, txt_nd))
    if batch:
        cursor.executemany("""
        INSERT INTO van_ban_fts_nodiacritic (
            chunk_id, doc_id, so_hieu_vb, trich_yeu_nodiacritic, section_path_nodiacritic, search_text_nodiacritic
        ) VALUES (?, ?, ?, ?, ?, ?);
        """, batch)
    return len(batch)


def sync_fts_nodiacritic() -> int:
    """Công cụ công khai để đồng bộ lại toàn bộ chỉ mục FTS5 không dấu."""
    with get_db_connection() as conn:
        cursor = conn.cursor()
        cnt = _sync_fts_nodiacritic_with_cursor(cursor)
        logger.info(f"Đã đồng bộ {cnt} bản ghi sang bảng FTS5 không dấu (van_ban_fts_nodiacritic).")
        return cnt


# Regex nhận diện ranh giới mục lớn trong văn bản Đảng (Phần La Mã / Điều / Phụ lục / Heading Markdown)
_SECTION_BOUNDARY_RE = re.compile(
    r'^(?:'
    r'#{1,4}\s+.+'
    r'|(?:PHẦN\s+)?(?:I|II|III|IV|V|VI|VII|VIII|IX|X)[\.\:]\s+.+'
    r'|Điều\s+\d+[\.\:\s].*'
    r'|PHỤ\s+LỤC(?:\s+[IVX0-9A-Za-z]+)?.*'
    r'|BIỂU\s+(?:SỐ\s+)?[0-9IVX]+.*'
    r'|B\.\s+ĐỐI\s+VỚI\s+CÁ\s+NHÂN.*'
    r'|BÁO\s+CÁO\s+KIỂM\s+ĐIỂM\s+CÁ\s+NHÂN.*'
    r')$',
    re.IGNORECASE,
)


def split_text_for_multivector(
    chunk_text: str,
    context_header: str = "",
    max_chars: int = 4500,
    overlap_chars: int = 300,
) -> List[Dict[str, Any]]:
    """
    Băm một Parent Chunk toàn văn thành các sub-window tìm kiếm (~4.500 ký tự/đoạn),
    ưu tiên cắt tại ranh giới Phần La Mã / Điều / Phụ lục / đoạn văn, kèm 1 dòng `context_header`
    ở đầu mỗi đoạn để sinh Multi-Vector 3.072 chiều phủ kín 100% độ dài văn bản.
    Parent Chunk toàn văn gốc trong `van_ban_chunks` vẫn giữ nguyên vẹn 100%.
    """
    raw = (chunk_text or "").strip()
    if not raw:
        return []

    hdr = (context_header or "").strip()
    if not hdr:
        first_line = raw.splitlines()[0].strip() if raw.splitlines() else ""
        hdr = first_line[:240]

    # Nếu văn bản ngắn <= max_chars -> 1 sub-window duy nhất phủ trọn 100%
    if len(raw) <= max_chars:
        text_out = raw if (hdr and raw.startswith(hdr[:40])) else (f"{hdr}\n{raw}" if hdr else raw)
        return [{
            "sub_index": 0,
            "section_label": "Toàn văn",
            "text": text_out[:6500],
            "char_start": 0,
            "char_end": len(raw),
        }]

    lines = raw.splitlines()
    # Gom các dòng thành các khối (blocks) tại ranh giới Phần La Mã / Điều / Phụ lục
    blocks: List[Tuple[str, str]] = []
    cur_label = "Phần mở đầu"
    cur_lines: List[str] = []

    for ln in lines:
        ln_strip = ln.strip()
        if ln_strip and _SECTION_BOUNDARY_RE.match(ln_strip):
            if cur_lines:
                blocks.append((cur_label, "\n".join(cur_lines)))
                cur_lines = []
            cur_label = re.sub(r'^#+\s*', '', ln_strip)[:100]
            cur_lines.append(ln)
        else:
            cur_lines.append(ln)
    if cur_lines:
        blocks.append((cur_label, "\n".join(cur_lines)))

    # Ghép các khối vào từng cửa sổ <= max_chars; nếu 1 khối dài > max_chars thì cắt theo đoạn/dòng kèm overlap
    windows: List[Dict[str, Any]] = []
    buf_text = ""
    buf_label = blocks[0][0] if blocks else "Toàn văn"
    hdr_prefix = f"{hdr}\n" if hdr else ""
    effective_limit = max(1200, max_chars - len(hdr_prefix) - 40)

    def _flush(label: str, body: str) -> None:
        clean_body = body.strip()
        if not clean_body:
            return
        idx = len(windows)
        if hdr and not clean_body.startswith(hdr[:40]):
            full_sub = f"{hdr} | Mục: {label}\n{clean_body}"
        else:
            full_sub = clean_body
        windows.append({
            "sub_index": idx,
            "section_label": label[:120],
            "text": full_sub[:6500],
        })

    for blk_label, blk_text in blocks:
        blk_text = blk_text.strip()
        if not blk_text:
            continue

        if len(blk_text) <= effective_limit:
            if not buf_text:
                buf_label = blk_label
                buf_text = blk_text
            elif len(buf_text) + 2 + len(blk_text) <= effective_limit:
                buf_text = f"{buf_text}\n\n{blk_text}"
            else:
                _flush(buf_label, buf_text)
                tail_overlap = buf_text[-overlap_chars:].strip() if overlap_chars > 0 and len(buf_text) > overlap_chars else ""
                buf_label = blk_label
                buf_text = f"{tail_overlap}\n{blk_text}".strip() if (tail_overlap and len(tail_overlap) + len(blk_text) + 1 <= effective_limit) else blk_text
        else:
            # Flush buffer hiện tại trước
            if buf_text:
                _flush(buf_label, buf_text)
                buf_text = ""

            # Cắt khối siêu dài theo dòng/đoạn với gối đầu overlap_chars
            blk_lines = blk_text.splitlines()
            sub_buf = ""
            part_no = 1
            for bl in blk_lines:
                if len(bl) > effective_limit:
                    # Dòng cực dài không có xuống dòng -> cắt cứng theo khoảng trắng
                    if sub_buf:
                        _flush(f"{blk_label} (Phần {part_no})", sub_buf)
                        part_no += 1
                        sub_buf = ""
                    pos = 0
                    step = max(800, effective_limit - overlap_chars)
                    while pos < len(bl):
                        piece = bl[pos:pos + effective_limit]
                        _flush(f"{blk_label} (Phần {part_no})", piece)
                        part_no += 1
                        if pos + effective_limit >= len(bl):
                            break
                        pos += step
                elif not sub_buf:
                    sub_buf = bl
                elif len(sub_buf) + 1 + len(bl) <= effective_limit:
                    sub_buf = f"{sub_buf}\n{bl}"
                else:
                    _flush(f"{blk_label} (Phần {part_no})", sub_buf)
                    part_no += 1
                    tail = sub_buf[-overlap_chars:].strip() if overlap_chars > 0 and len(sub_buf) > overlap_chars else ""
                    sub_buf = f"{tail}\n{bl}".strip() if (tail and len(tail) + len(bl) + 1 <= effective_limit) else bl
            if sub_buf:
                _flush(f"{blk_label} (Phần {part_no})" if part_no > 1 else blk_label, sub_buf)

    if buf_text:
        _flush(buf_label, buf_text)

    return windows


def replace_chunk_vectors(
    chunk_id: int,
    doc_id: str,
    vectors: List[Dict[str, Any]],
) -> int:
    """
    Ghi mới (thay thế) danh sách sub-vectors cho 1 Parent `chunk_id` vào bảng `van_ban_vectors`.
    Mỗi phần tử trong `vectors`:
    `{"sub_index": int, "section_label": str, "embedding": bytes, "embedding_dim": int, "embedding_model": str}`.
    """
    with get_db_connection() as conn:
        cursor = conn.cursor()
        cursor.execute("DELETE FROM van_ban_vectors WHERE chunk_id = ?;", (chunk_id,))
        inserted = 0
        for item in vectors:
            blob = item.get("embedding")
            if not blob:
                continue
            dim = int(item.get("embedding_dim") or (len(blob) // 4))
            model = str(item.get("embedding_model") or "gemini-embedding-001")
            cursor.execute("""
            INSERT INTO van_ban_vectors (
                chunk_id, doc_id, section_label, sub_index, embedding, embedding_dim, embedding_model
            ) VALUES (?, ?, ?, ?, ?, ?, ?);
            """, (
                chunk_id,
                doc_id,
                item.get("section_label") or f"Đoạn {item.get('sub_index', 0)}",
                int(item.get("sub_index", 0)),
                blob,
                dim,
                model,
            ))
            inserted += 1
    invalidate_vector_cache()
    return inserted


def insert_chunk_vectors(
    chunk_id: int,
    doc_id: str,
    vectors: List[Dict[str, Any]],
) -> int:
    """Alias gọi replace_chunk_vectors cho việc nạp Multi-Vector."""
    return replace_chunk_vectors(chunk_id=chunk_id, doc_id=doc_id, vectors=vectors)


def insert_chunk(
    doc_id: str,
    so_hieu_vb: str,
    trich_yeu: str,
    section_path: str,
    context_header: str,
    chunk_text: str,
    sub_doc_owner: str = "TAP_THE",
    chunk_type: str = "PROSE",
    embedding_blob: Optional[bytes] = None,
    embedding_dim: Optional[int] = None,
    embedding_model: str = "gemini-embedding-001",
    sub_vectors: Optional[List[Dict[str, Any]]] = None,
) -> int:
    """
    Thêm một Parent Chunk toàn văn vào bảng `van_ban_chunks`,
    đồng bộ cả 2 bảng FTS5 (`van_ban_fts` có dấu + `van_ban_fts_nodiacritic` không dấu)
    và tuỳ chọn nạp Multi-Vector vào `van_ban_vectors`.
    """
    eff_dim = embedding_dim if embedding_dim is not None else ((len(embedding_blob) // 4) if embedding_blob else 3072)

    with get_db_connection() as conn:
        cursor = conn.cursor()
        cursor.execute("""
        INSERT INTO van_ban_chunks (
            doc_id, sub_doc_owner, section_path, chunk_type, context_header, chunk_text,
            embedding, embedding_dim, embedding_model
        ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?);
        """, (
            doc_id, sub_doc_owner, section_path, chunk_type, context_header, chunk_text,
            embedding_blob, eff_dim, embedding_model,
        ))
        chunk_id = cursor.lastrowid

        # Ghi vào bảng FTS5 có dấu
        cursor.execute("""
        INSERT INTO van_ban_fts (
            chunk_id, doc_id, so_hieu_vb, trich_yeu, section_path, chunk_text
        ) VALUES (?, ?, ?, ?, ?, ?);
        """, (chunk_id, doc_id, so_hieu_vb, trich_yeu, section_path, chunk_text))

        # Ghi vào bảng FTS5 không dấu
        cursor.execute("""
        INSERT INTO van_ban_fts_nodiacritic (
            chunk_id, doc_id, so_hieu_vb, trich_yeu_nodiacritic, section_path_nodiacritic, search_text_nodiacritic
        ) VALUES (?, ?, ?, ?, ?, ?);
        """, (
            chunk_id,
            doc_id,
            so_hieu_vb,
            _strip_vn_accents(trich_yeu or ""),
            _strip_vn_accents(section_path or ""),
            _strip_vn_accents(chunk_text or ""),
        ))

        # Ghi Multi-Vector nếu có truyền vào
        if sub_vectors:
            for item in sub_vectors:
                blob = item.get("embedding")
                if not blob:
                    continue
                v_dim = int(item.get("embedding_dim") or (len(blob) // 4))
                v_model = str(item.get("embedding_model") or embedding_model)
                cursor.execute("""
                INSERT INTO van_ban_vectors (
                    chunk_id, doc_id, section_label, sub_index, embedding, embedding_dim, embedding_model
                ) VALUES (?, ?, ?, ?, ?, ?, ?);
                """, (
                    chunk_id,
                    doc_id,
                    item.get("section_label") or f"Đoạn {item.get('sub_index', 0)}",
                    int(item.get("sub_index", 0)),
                    blob,
                    v_dim,
                    v_model,
                ))

    invalidate_vector_cache()
    return chunk_id


_FTS_STOPWORDS = {
    "của", "và", "các", "những", "này", "đó", "cho", "về", "trong",
    "được", "có", "là", "ai", "gì", "nào", "theo", "đối", "với",
    "từ", "đến", "tại", "khi", "đã", "sẽ", "cần", "phải", "nên",
    "như", "thì", "vào", "bị", "do", "lại", "hay", "hoặc", "mà", "nếu",
    "tôi", "biết", "xin", "hãy", "vui", "lòng", "đồng", "chí",
    "đảng", "uỷ", "ủy", "xã", "công", "hải", "tỉnh", "khánh", "hoà", "hòa",
    "văn", "bản", "ban", "hành", "số", "ngày", "tháng", "năm", "hiện",
    # Không dấu
    "cua", "va", "cac", "nhung", "nay", "do", "cho", "ve", "trong",
    "duoc", "co", "la", "ai", "gi", "nao", "theo", "doi", "voi",
    "tu", "den", "tai", "khi", "da", "se", "can", "phai", "nen",
    "nhu", "thi", "vao", "bi", "lai", "hay", "hoac", "ma", "neu",
    "toi", "biet", "xin", "hay", "vui", "long", "dong", "chi",
    "dang", "uy", "xa", "cong", "hai", "tinh", "khanh", "hoa",
    "van", "ban", "hanh", "so", "ngay", "thang", "nam", "hien",
}


def _build_fts_match_expr(raw_text: str, strip_accents: bool = False, extra_phrases: Optional[List[str]] = None) -> str:
    """Xây dựng biểu thức MATCH an toàn cho SQLite FTS5 (có dấu hoặc không dấu + từ mở rộng)."""
    base_txt = _strip_vn_accents(raw_text) if strip_accents else raw_text
    safe_q = base_txt.replace('"', '""').strip()
    if not safe_q:
        return ""

    clean_words = [re.sub(r'[^A-Za-z0-9À-Ỹà-ỹ\-\/\.]', '', w) for w in safe_q.split()]
    words = [w for w in clean_words if len(w) > 0]
    if not words:
        return ""

    # Thu thập các cụm từ mở rộng đồng nghĩa (nếu có)
    exp_clauses: List[str] = []
    if extra_phrases:
        for ph in extra_phrases[:6]:
            p_clean = _strip_vn_accents(ph) if strip_accents else ph
            p_tokens = [re.sub(r'[^A-Za-z0-9À-Ỹà-ỹ\-\/\.]', '', t) for t in p_clean.split()]
            p_tokens = [t for t in p_tokens if t]
            if p_tokens:
                exp_clauses.append('"' + " ".join(p_tokens) + '"')

    if len(words) == 1 and not exp_clauses:
        return f'"{words[0]}"*'
    if len(words) <= 3 and not exp_clauses:
        return " AND ".join(f'"{w}"' for w in words[:-1]) + f' AND "{words[-1]}"*'

    meaningful_words = [w for w in words if w.lower() not in _FTS_STOPWORDS]
    target_words = meaningful_words if len(meaningful_words) >= 2 else words

    seen_w = set()
    prioritized_codes: List[str] = []
    normal_words: List[str] = []
    for w in target_words:
        wl = w.lower()
        if wl in seen_w:
            continue
        seen_w.add(wl)
        if any(ch.isdigit() for ch in w) or "-" in w or "/" in w:
            prioritized_codes.append(w)
        else:
            normal_words.append(w)

    ordered_words = (prioritized_codes + normal_words)[:18]
    clauses = [f'"{w}"*' for w in ordered_words] + exp_clauses
    return " OR ".join(clauses)


def search_fts_bm25(query: str, limit: int = 30) -> List[Dict[str, Any]]:
    """
    Tìm kiếm văn bản toàn văn Song ngữ (Có dấu + Không dấu) bằng SQLite FTS5 BM25:
    - Tự động chuẩn hoá dấu cũ/mới Khối Đảng (`ủy -> uỷ`, `hòa -> hoà`, `hóa -> hoá`).
    - Tự động mở rộng từ viết tắt & từ đồng nghĩa chuyên ngành xã Công Hải (`CĐS`, `ĐV`, `NTM`, `GPMB`, `BCĐ 57`...).
    - Truy vấn song song cả `van_ban_fts` (có dấu) và `van_ban_fts_nodiacritic` (không dấu),
      hợp nhất kết quả theo RRF để vừa chính xác tuyệt đối với câu có dấu, vừa không bỏ sót câu gõ không dấu.
    """
    if not query or not query.strip():
        return []

    from server.services.query_analyzer import expand_party_query

    exp = expand_party_query(query)
    norm_q = exp["normalized_query"]
    extra_terms = exp["expanded_terms"]

    fts_acc_query = _build_fts_match_expr(norm_q, strip_accents=False, extra_phrases=extra_terms)
    fts_nd_query = _build_fts_match_expr(norm_q, strip_accents=True, extra_phrases=extra_terms)

    if not fts_acc_query and not fts_nd_query:
        return []

    acc_rows: List[Dict[str, Any]] = []
    nd_rows: List[Dict[str, Any]] = []

    with get_db_connection() as conn:
        cursor = conn.cursor()

        # 1. Tìm trên bảng FTS5 có dấu (van_ban_fts)
        if fts_acc_query:
            try:
                cursor.execute("""
                SELECT 
                    fts.chunk_id,
                    fts.doc_id,
                    fts.so_hieu_vb,
                    fts.trich_yeu,
                    fts.section_path,
                    fts.chunk_text,
                    bm25(van_ban_fts, 10.0, 8.0, 3.0, 1.0) AS bm25_rank,
                    c.context_header,
                    c.sub_doc_owner,
                    c.chunk_type,
                    vb.nhom_vong_doi,
                    vb.trang_thai_hieu_luc,
                    vb.ngay_ban_hanh,
                    vb.trong_so_tham_quyen
                FROM van_ban_fts fts
                JOIN van_ban_chunks c ON fts.chunk_id = c.chunk_id
                JOIN so_van_ban vb ON fts.doc_id = vb.doc_id
                WHERE van_ban_fts MATCH ?
                  AND vb.trang_thai_hieu_luc NOT IN ('BI_THAY_THE', 'HET_HIEU_LUC', 'BI_BAI_BO')
                ORDER BY bm25(van_ban_fts, 10.0, 8.0, 3.0, 1.0) ASC, vb.trong_so_tham_quyen DESC
                LIMIT ?;
                """, (fts_acc_query, limit))
                acc_rows = [dict(row) for row in cursor.fetchall()]
            except Exception as e:
                logger.warning(f"Lỗi FTS5 có dấu với '{fts_acc_query}': {e}")

        # 2. Tìm trên bảng FTS5 không dấu (van_ban_fts_nodiacritic)
        if fts_nd_query:
            try:
                cursor.execute("""
                SELECT 
                    c.chunk_id,
                    c.doc_id,
                    vb.so_hieu_vb,
                    vb.trich_yeu,
                    c.section_path,
                    c.chunk_text,
                    bm25(van_ban_fts_nodiacritic, 10.0, 8.0, 3.0, 1.0) AS bm25_rank,
                    c.context_header,
                    c.sub_doc_owner,
                    c.chunk_type,
                    vb.nhom_vong_doi,
                    vb.trang_thai_hieu_luc,
                    vb.ngay_ban_hanh,
                    vb.trong_so_tham_quyen
                FROM van_ban_fts_nodiacritic fnd
                JOIN van_ban_chunks c ON fnd.chunk_id = c.chunk_id
                JOIN so_van_ban vb ON fnd.doc_id = vb.doc_id
                WHERE van_ban_fts_nodiacritic MATCH ?
                  AND vb.trang_thai_hieu_luc NOT IN ('BI_THAY_THE', 'HET_HIEU_LUC', 'BI_BAI_BO')
                ORDER BY bm25(van_ban_fts_nodiacritic, 10.0, 8.0, 3.0, 1.0) ASC, vb.trong_so_tham_quyen DESC
                LIMIT ?;
                """, (fts_nd_query, limit))
                nd_rows = [dict(row) for row in cursor.fetchall()]
            except Exception as e:
                logger.warning(f"Lỗi FTS5 không dấu với '{fts_nd_query}': {e}")

        # 3. Fallback LIKE nếu cả 2 FTS đều rỗng
        if not acc_rows and not nd_rows:
            safe_like = f"%{norm_q}%"
            cursor.execute("""
            SELECT 
                c.chunk_id, c.doc_id, vb.so_hieu_vb, vb.trich_yeu,
                c.section_path, c.chunk_text, 0.0 AS bm25_rank,
                c.context_header, c.sub_doc_owner, c.chunk_type,
                vb.nhom_vong_doi, vb.trang_thai_hieu_luc, vb.ngay_ban_hanh, vb.trong_so_tham_quyen
            FROM van_ban_chunks c
            JOIN so_van_ban vb ON c.doc_id = vb.doc_id
            WHERE (c.chunk_text LIKE ? OR vb.trich_yeu LIKE ? OR vb.so_hieu_vb LIKE ?)
              AND vb.trang_thai_hieu_luc NOT IN ('BI_THAY_THE', 'HET_HIEU_LUC', 'BI_BAI_BO')
            ORDER BY vb.trong_so_tham_quyen DESC
            LIMIT ?;
            """, (safe_like, safe_like, safe_like, limit))
            return [dict(row) for row in cursor.fetchall()]

    # Hợp nhất có dấu + không dấu theo trọng số RRF (ưu tiên nhẹ khớp có dấu chuẩn)
    merged: Dict[int, Dict[str, Any]] = {}
    scores: Dict[int, float] = {}

    for rank, row in enumerate(acc_rows, 1):
        cid = row["chunk_id"]
        merged[cid] = row
        scores[cid] = scores.get(cid, 0.0) + 1.15 / (50.0 + rank)

    for rank, row in enumerate(nd_rows, 1):
        cid = row["chunk_id"]
        if cid not in merged:
            merged[cid] = row
        scores[cid] = scores.get(cid, 0.0) + 1.0 / (50.0 + rank)

    ordered_ids = sorted(scores.keys(), key=lambda cid: scores[cid], reverse=True)
    return [merged[cid] for cid in ordered_ids[:limit]]


def _ensure_vector_matrix_cache(conn: sqlite3.Connection, q_dim: int) -> Tuple[str, Any, List[int], List[str], List[str], List[int]]:
    """
    Nạp hoặc tái sử dụng In-Memory NumPy Matrix Cache (ma trận chuẩn hoá L2 trên RAM).
    Tự động invalidate ngay khi COUNT(*) hoặc MAX(vec_id / chunk_id) thay đổi.
    Chiến lược Union thông minh:
    - Ưu tiên mọi sub-vector trong `van_ban_vectors` (Multi-Vector 3.072 chiều).
    - Tự động hợp nhất fallback từ `van_ban_chunks.embedding` đối với các chunk chưa có bản ghi
      trong `van_ban_vectors` (đảm bảo KHÔNG BAO GIỜ bỏ sót văn bản khi đang reindex dần hoặc chưa reindex).
    - Lọc tuyệt đối `embedding_dim == q_dim` / `length(embedding) == q_dim * 4` để chặn trộn chiều.
    """
    from server.services import embedding_service

    cursor = conn.cursor()
    expected_bytes = q_dim * 4

    row_mv = cursor.execute(
        "SELECT COUNT(*) AS cnt, COALESCE(MAX(vec_id), 0) AS max_id FROM van_ban_vectors WHERE embedding_dim = ?;",
        (q_dim,),
    ).fetchone()
    mv_cnt = row_mv["cnt"] if row_mv else 0
    mv_max = row_mv["max_id"] if row_mv else 0

    row_fb = cursor.execute(
        "SELECT COUNT(*) AS cnt, COALESCE(MAX(chunk_id), 0) AS max_id FROM van_ban_chunks WHERE embedding IS NOT NULL AND length(embedding) = ?;",
        (expected_bytes,),
    ).fetchone()
    fb_cnt = row_fb["cnt"] if row_fb else 0
    fb_max = row_fb["max_id"] if row_fb else 0

    if mv_cnt == 0 and fb_cnt == 0:
        return "empty", None, [], [], [], []

    source = "van_ban_vectors" if mv_cnt > 0 else "van_ban_chunks"
    cache_sig_count = mv_cnt * 1000000 + fb_cnt
    cache_sig_max = mv_max * 1000000 + fb_max

    with _VECTOR_CACHE_LOCK:
        if (
            _VECTOR_CACHE["source"] == source
            and _VECTOR_CACHE["dim"] == q_dim
            and _VECTOR_CACHE["count"] == cache_sig_count
            and _VECTOR_CACHE["max_id"] == cache_sig_max
            and _VECTOR_CACHE["matrix"] is not None
        ):
            return (
                source,
                _VECTOR_CACHE["matrix"],
                _VECTOR_CACHE["chunk_ids"],
                _VECTOR_CACHE["doc_ids"],
                _VECTOR_CACHE["section_labels"],
                _VECTOR_CACHE["sub_indices"],
            )

    # Cache miss -> đọc UNION từ SQLite (van_ban_vectors + phần fallback chưa có trong van_ban_vectors)
    rows = []
    if mv_cnt > 0:
        cursor.execute("""
        SELECT v.chunk_id, v.doc_id, v.section_label, v.sub_index, v.embedding
        FROM van_ban_vectors v
        JOIN so_van_ban vb ON v.doc_id = vb.doc_id
        WHERE v.embedding_dim = ?
          AND vb.trang_thai_hieu_luc NOT IN ('BI_THAY_THE', 'HET_HIEU_LUC', 'BI_BAI_BO')
        UNION ALL
        SELECT c.chunk_id, c.doc_id, COALESCE(c.section_path, 'Toàn văn') AS section_label, 0 AS sub_index, c.embedding
        FROM van_ban_chunks c
        JOIN so_van_ban vb ON c.doc_id = vb.doc_id
        WHERE c.embedding IS NOT NULL
          AND length(c.embedding) = ?
          AND vb.trang_thai_hieu_luc NOT IN ('BI_THAY_THE', 'HET_HIEU_LUC', 'BI_BAI_BO')
          AND NOT EXISTS (
              SELECT 1 FROM van_ban_vectors v2
              WHERE v2.chunk_id = c.chunk_id AND v2.embedding_dim = ?
          );
        """, (q_dim, expected_bytes, q_dim))
        rows = cursor.fetchall()
    else:
        cursor.execute("""
        SELECT c.chunk_id, c.doc_id, COALESCE(c.section_path, 'Toàn văn') AS section_label, 0 AS sub_index, c.embedding
        FROM van_ban_chunks c
        JOIN so_van_ban vb ON c.doc_id = vb.doc_id
        WHERE c.embedding IS NOT NULL
          AND length(c.embedding) = ?
          AND vb.trang_thai_hieu_luc NOT IN ('BI_THAY_THE', 'HET_HIEU_LUC', 'BI_BAI_BO');
        """, (expected_bytes,))
        rows = cursor.fetchall()

    if not rows:
        return source, None, [], [], [], []

    chunk_ids: List[int] = []
    doc_ids: List[str] = []
    section_labels: List[str] = []
    sub_indices: List[int] = []

    if embedding_service.HAS_NUMPY:
        np = embedding_service.np
        vecs = []
        for r in rows:
            arr = embedding_service.blob_to_numpy(r["embedding"])
            if arr is None or arr.shape[0] != q_dim:
                continue
            vecs.append(arr)
            chunk_ids.append(int(r["chunk_id"]))
            doc_ids.append(str(r["doc_id"]))
            section_labels.append(str(r["section_label"] or "Toàn văn"))
            sub_indices.append(int(r["sub_index"] or 0))
        if not vecs:
            return source, None, [], [], [], []
        mat = np.vstack(vecs).astype(np.float32, copy=False)
        norms = np.linalg.norm(mat, axis=1, keepdims=True)
        norms[norms == 0] = 1.0
        mat = mat / norms
    else:
        mat = []
        for r in rows:
            v = embedding_service.unpack_embedding(r["embedding"])
            if len(v) != q_dim:
                continue
            norm = sum(x * x for x in v) ** 0.5
            if norm == 0.0:
                continue
            mat.append([x / norm for x in v])
            chunk_ids.append(int(r["chunk_id"]))
            doc_ids.append(str(r["doc_id"]))
            section_labels.append(str(r["section_label"] or "Toàn văn"))
            sub_indices.append(int(r["sub_index"] or 0))

    with _VECTOR_CACHE_LOCK:
        _VECTOR_CACHE["source"] = source
        _VECTOR_CACHE["dim"] = q_dim
        _VECTOR_CACHE["count"] = cache_sig_count
        _VECTOR_CACHE["max_id"] = cache_sig_max
        _VECTOR_CACHE["matrix"] = mat
        _VECTOR_CACHE["chunk_ids"] = chunk_ids
        _VECTOR_CACHE["doc_ids"] = doc_ids
        _VECTOR_CACHE["section_labels"] = section_labels
        _VECTOR_CACHE["sub_indices"] = sub_indices

    logger.info(f"Đã nạp NumPy Vector Cache trên RAM: nguồn={source}, tổng sub-vectors={len(chunk_ids)}, chiều={q_dim}")
    return source, mat, chunk_ids, doc_ids, section_labels, sub_indices


def search_vector_candidates(query_vec: List[float], limit: int = 25, min_score: float = 0.25) -> List[Dict[str, Any]]:
    """
    Tìm kiếm ngữ nghĩa Multi-Vector Parent Retrieval bằng In-Memory NumPy Matrix Cache:
    - Tìm trên `van_ban_vectors` (tự fallback sang `van_ban_chunks.embedding` nếu bảng mới chưa nạp).
    - Lọc tuyệt đối đúng `embedding_dim == len(query_vec)` (chặn trộn chiều 3072 vs 768).
    - Gom điểm theo **max-sim trên mỗi `chunk_id` gốc** rồi trả về NGUYÊN BẢN TOÀN VĂN `chunk_text`
      của Parent chunk đó (kèm `vector_score`, `matched_section_label`, `matched_sub_index`).
    """
    if not query_vec:
        return []
    from server.services import embedding_service

    q_dim = len(query_vec)
    with get_db_connection() as conn:
        source, mat, chunk_ids, _doc_ids, section_labels, sub_indices = _ensure_vector_matrix_cache(conn, q_dim)
        if mat is None or not chunk_ids:
            return []

        if embedding_service.HAS_NUMPY:
            np = embedding_service.np
            q_arr = np.asarray(query_vec, dtype=np.float32)
            q_norm = float(np.linalg.norm(q_arr))
            if q_norm == 0.0:
                return []
            q_unit = q_arr / q_norm
            sims = mat @ q_unit  # Tích vô hướng trên ma trận chuẩn hoá L2 -> Cosine similarity
            sim_list = sims.tolist()
        else:
            q_norm = sum(x * x for x in query_vec) ** 0.5
            if q_norm == 0.0:
                return []
            q_unit = [x / q_norm for x in query_vec]
            sim_list = [sum(a * b for a, b in zip(row_v, q_unit)) for row_v in mat]

        # Gom điểm theo max-sim trên mỗi Parent chunk_id
        best_per_chunk: Dict[int, Tuple[float, str, int]] = {}
        for idx, sim in enumerate(sim_list):
            if sim <= min_score:
                continue
            cid = chunk_ids[idx]
            prev = best_per_chunk.get(cid)
            if prev is None or sim > prev[0]:
                best_per_chunk[cid] = (float(sim), section_labels[idx], sub_indices[idx])

        if not best_per_chunk:
            return []

        top_items = sorted(best_per_chunk.items(), key=lambda kv: kv[1][0], reverse=True)[:limit]
        top_cids = [cid for cid, _ in top_items]
        placeholders = ",".join(["?"] * len(top_cids))

        cursor = conn.cursor()
        cursor.execute(f"""
        SELECT
            c.chunk_id,
            c.doc_id,
            vb.so_hieu_vb,
            vb.trich_yeu,
            c.section_path,
            c.chunk_text,
            0.0 AS bm25_rank,
            c.context_header,
            c.sub_doc_owner,
            c.chunk_type,
            vb.nhom_vong_doi,
            vb.trang_thai_hieu_luc,
            vb.ngay_ban_hanh,
            vb.trong_so_tham_quyen
        FROM van_ban_chunks c
        JOIN so_van_ban vb ON c.doc_id = vb.doc_id
        WHERE c.chunk_id IN ({placeholders})
          AND vb.trang_thai_hieu_luc NOT IN ('BI_THAY_THE', 'HET_HIEU_LUC', 'BI_BAI_BO');
        """, top_cids)

        row_map = {int(r["chunk_id"]): dict(r) for r in cursor.fetchall()}
        results: List[Dict[str, Any]] = []
        for cid, (sim, sec_label, sub_idx) in top_items:
            d = row_map.get(cid)
            if not d:
                continue
            d["vector_score"] = round(sim, 6)
            d["matched_section_label"] = sec_label
            d["matched_sub_index"] = sub_idx
            d["vector_source"] = source
            results.append(d)
        return results


def search_catalog_references(query: str, limit: int = 8) -> List[Dict[str, Any]]:
    """
    Tra cứu bổ trợ trực tiếp trên Sổ đăng ký văn bản (`so_van_ban`) theo trích yếu và số hiệu
    (hỗ trợ cả không dấu tiếng Việt và mở rộng đồng nghĩa) để không bỏ sót văn bản chưa cắt chunk.
    """
    if not query or not query.strip():
        return []

    from server.services.query_analyzer import expand_party_query
    exp = expand_party_query(query)
    scan_q = exp["nodiacritic_expanded_query"] or query

    raw_tokens = [re.sub(r'[^A-Za-z0-9À-Ỹà-ỹ\-\/\.]', '', w) for w in scan_q.split()]
    tokens = []
    for w in raw_tokens:
        wn = _strip_vn_accents(w).lower()
        if len(wn) >= 2 and wn not in _FTS_STOPWORDS and w.lower() not in _FTS_STOPWORDS:
            tokens.append(wn)
    if not tokens:
        return []

    with get_db_connection() as conn:
        cursor = conn.cursor()
        cursor.execute("""
        SELECT doc_id, so_hieu_vb, the_loai_vb, ngay_ban_hanh, trich_yeu, nguoi_ky, nhom_vong_doi, trang_thai_hieu_luc
        FROM so_van_ban
        WHERE trang_thai_hieu_luc NOT IN ('BI_THAY_THE', 'HET_HIEU_LUC', 'BI_BAI_BO')
        ORDER BY ngay_ban_hanh DESC;
        """)
        scored: List[Tuple[int, Dict[str, Any]]] = []
        seen_so = set()
        unique_tokens = set(tokens)
        for row in cursor.fetchall():
            d = dict(row)
            so_key = (d.get("so_hieu_vb") or "").strip().upper()
            if not so_key or so_key in seen_so:
                continue
            haystack = _strip_vn_accents(f"{so_key} {d.get('trich_yeu') or ''}").lower()
            hits = sum(1 for t in unique_tokens if t in haystack)
            code_hits = sum(1 for t in unique_tokens if (any(ch.isdigit() for ch in t) or "-" in t) and t in haystack)
            score = hits + code_hits * 3
            if hits >= 2 or code_hits >= 1:
                seen_so.add(so_key)
                scored.append((score, d))

        scored.sort(key=lambda x: x[0], reverse=True)
        return [item[1] for item in scored[:limit]]


def lookup_by_so_hieu_patterns(patterns: List[str], limit: int = 4, include_replaced: bool = False) -> List[Dict[str, Any]]:
    """
    Tra cứu đích danh văn bản theo danh sách mẫu LIKE của số hiệu (ví dụ: '11-NQ%', '%11-NQ%').
    Luôn ưu tiên bản toàn văn (.md) trước bản tóm tắt Excel Master (VB-DI-*) và chống trùng số hiệu.
    """
    if not patterns:
        return []

    with get_db_connection() as conn:
        cursor = conn.cursor()
        where_clauses = ["vb.so_hieu_vb LIKE ?" for _ in patterns]
        where_sql = " OR ".join(where_clauses)
        status_filter = "" if include_replaced else "AND vb.trang_thai_hieu_luc NOT IN ('BI_THAY_THE', 'HET_HIEU_LUC', 'BI_BAI_BO')"

        sql = f"""
        SELECT 
            c.chunk_id,
            c.doc_id,
            vb.so_hieu_vb,
            vb.trich_yeu,
            vb.the_loai_vb,
            vb.co_quan_ban_hanh,
            vb.ngay_ban_hanh,
            vb.nhom_vong_doi,
            vb.trang_thai_hieu_luc,
            vb.bi_thay_the_boi_so_hieu,
            vb.trong_so_tham_quyen,
            c.section_path,
            c.chunk_text,
            c.context_header,
            c.sub_doc_owner,
            c.chunk_type,
            0.0 AS bm25_rank
        FROM so_van_ban vb
        JOIN van_ban_chunks c ON vb.doc_id = c.doc_id
        WHERE ({where_sql})
          {status_filter}
        ORDER BY
            CASE WHEN vb.doc_id NOT LIKE 'VB-DI-%' THEN 1 ELSE 0 END DESC,
            length(c.chunk_text) DESC,
            vb.trong_so_tham_quyen DESC,
            vb.ngay_ban_hanh DESC
        LIMIT ?;
        """
        params = list(patterns) + [limit * 3]
        cursor.execute(sql, params)
        rows = [dict(row) for row in cursor.fetchall()]

        # Chống trùng lặp giữa bản .md và bản VB-DI-* cùng số hiệu
        deduped: List[Dict[str, Any]] = []
        seen_so = set()
        for r in rows:
            so_key = (r.get("so_hieu_vb") or "").strip().upper()
            if so_key and so_key in seen_so:
                continue
            if so_key:
                seen_so.add(so_key)
            deduped.append(r)
            if len(deduped) >= limit:
                break
        return deduped


def lookup_by_so_hieu(so_hieu: str, include_replaced: bool = False) -> Optional[Dict[str, Any]]:
    """
    Tra cứu đích danh 1 văn bản theo số hiệu (ưu tiên bản toàn văn trong `van_ban_chunks`,
    nếu chưa có chunk thì trả về bản ghi từ `so_van_ban`).
    """
    variants = _so_hieu_variants(so_hieu)
    if not variants:
        return None
    patterns = [f"{v}%" for v in variants] + [f"%{variants[0]}%"]
    hits = lookup_by_so_hieu_patterns(patterns, limit=1, include_replaced=include_replaced)
    if hits:
        return hits[0]

    # Fallback tìm trong sổ đăng ký so_van_ban (chưa có chunk toàn văn)
    upper_variants = [v.upper() for v in variants]
    placeholders = ",".join(["?"] * len(upper_variants))
    status_filter = "" if include_replaced else "AND trang_thai_hieu_luc NOT IN ('BI_THAY_THE', 'HET_HIEU_LUC', 'BI_BAI_BO')"
    with get_db_connection() as conn:
        cursor = conn.cursor()
        cursor.execute(f"""
        SELECT doc_id, so_hieu_vb, trich_yeu, the_loai_vb, co_quan_ban_hanh,
               ngay_ban_hanh, nhom_vong_doi, trang_thai_hieu_luc,
               bi_thay_the_boi_so_hieu, nguoi_ky, file_path
        FROM so_van_ban
        WHERE UPPER(REPLACE(so_hieu_vb, ' ', '')) IN ({placeholders})
          {status_filter}
        ORDER BY CASE WHEN doc_id NOT LIKE 'VB-DI-%' THEN 1 ELSE 0 END DESC, ngay_ban_hanh DESC
        LIMIT 1;
        """, upper_variants)
        row = cursor.fetchone()
        return dict(row) if row else None



# ==============================================================================
# 6. KHÓA CHỐNG GỬI LẶP THÔNG BÁO / ZALO (`lich_su_nhac_nho`)
# ==============================================================================

def acquire_remind_lock(remind_key: str, task_id: Optional[str], can_bo_id: Optional[str], loai_nhac: str) -> bool:
    """
    Cố gắng giành khóa gửi nhắc việc.
    Nếu remind_key đã tồn tại trong ngày -> trả về False (chống gửi trùng tin nhắn).
    """
    with get_db_connection() as conn:
        cursor = conn.cursor()
        try:
            cursor.execute("""
            INSERT INTO lich_su_nhac_nho (remind_key, task_id, can_bo_id, loai_nhac, ket_qua)
            VALUES (?, ?, ?, ?, 'pending');
            """, (remind_key, task_id, can_bo_id, loai_nhac))
            return True
        except sqlite3.IntegrityError:
            # Khóa đã tồn tại
            return False


def update_remind_result(remind_key: str, ket_qua: str, noi_dung: str = "") -> None:
    """Cập nhật kết quả gửi thông báo nhắc việc (success | failed)."""
    with get_db_connection() as conn:
        cursor = conn.cursor()
        cursor.execute("""
        UPDATE lich_su_nhac_nho
        SET ket_qua = ?,
            noi_dung_nhac = CASE WHEN ? != '' THEN ? ELSE noi_dung_nhac END,
            thoi_gian_nhac = CURRENT_TIMESTAMP
        WHERE remind_key = ?;
        """, (ket_qua, noi_dung, noi_dung, remind_key))


# ==============================================================================
# 6. QUẢN LÝ DANH MỤC CHUYÊN ĐỀ ĐỘNG
# ==============================================================================

def get_all_chuyen_de(only_active: bool = True) -> List[Dict[str, Any]]:
    """Lấy danh mục các chuyên đề công tác hiện có."""
    with get_db_connection() as conn:
        cursor = conn.cursor()
        sql = "SELECT * FROM danh_muc_chuyen_de"
        if only_active:
            sql += " WHERE is_active = 1"
        sql += " ORDER BY thu_tu ASC, created_at ASC;"
        cursor.execute(sql)
        return [dict(row) for row in cursor.fetchall()]


def add_chuyen_de(ten_chuyen_de: str, ma_chuyen_de: Optional[str] = None, mo_ta: str = "", tu_khoa: str = "") -> Dict[str, Any]:
    """
    Thêm mới một chuyên đề công tác vào hệ thống.
    Nếu cán bộ không nhập mã, hệ thống tự động sinh mã dạng CD_TEN_RUT_GON.
    """
    import re
    import unicodedata

    ten_clean = ten_chuyen_de.strip()
    if not ma_chuyen_de or not ma_chuyen_de.strip():
        # Bỏ dấu tiếng Việt để tạo mã slug ngắn gọn
        nfkd = unicodedata.normalize('NFKD', ten_clean)
        no_diacritics = "".join([c for c in nfkd if not unicodedata.combining(c)]).replace('đ', 'd').replace('Đ', 'D')
        slug = re.sub(r'[^A-Z0-9]+', '_', no_diacritics.upper()).strip('_')
        ma_code = f"CD_{slug[:25]}"
    else:
        ma_code = ma_chuyen_de.strip().upper()

    # Tự động sinh danh sách từ khoá nhận diện phong phú nếu không truyền
    if not tu_khoa or not tu_khoa.strip():
        kw_list = [ten_clean.lower()]
        # Tách theo các liên từ &, và, +, phẩy, gạch chéo
        sub_phrases = re.split(r'[\&\,\+\/\-]|\bvà\b', ten_clean.lower())
        for sp in sub_phrases:
            sp_clean = sp.strip()
            if len(sp_clean) >= 3 and sp_clean not in kw_list:
                kw_list.append(sp_clean)
            # Tách các từ con có nghĩa
            words = sp_clean.split()
            if len(words) >= 2:
                for w in words:
                    if len(w) >= 4 and w not in ["công", "tác", "việc", "đảng", "phòng"]:
                        kw_list.append(w)
        tu_khoa_val = ", ".join(kw_list)
    else:
        tu_khoa_val = tu_khoa.strip().lower()

    with get_db_connection() as conn:
        cursor = conn.cursor()
        cursor.execute("""
        INSERT INTO danh_muc_chuyen_de (ma_chuyen_de, ten_chuyen_de, mo_ta, tu_khoa_nhan_dien, thu_tu)
        VALUES (?, ?, ?, ?, (SELECT COALESCE(MAX(thu_tu), 0) + 1 FROM danh_muc_chuyen_de))
        ON CONFLICT(ma_chuyen_de) DO UPDATE SET
            ten_chuyen_de = excluded.ten_chuyen_de,
            tu_khoa_nhan_dien = excluded.tu_khoa_nhan_dien,
            mo_ta = CASE WHEN excluded.mo_ta != '' THEN excluded.mo_ta ELSE danh_muc_chuyen_de.mo_ta END,
            is_active = 1;
        """, (ma_code, ten_clean, mo_ta, tu_khoa_val))

    logger.info(f"Đã lưu chuyên đề mới: {ma_code} - {ten_clean} (Từ khoá: {tu_khoa_val})")
    return {"ma_chuyen_de": ma_code, "ten_chuyen_de": ten_clean, "mo_ta": mo_ta}


# ==============================================================================
# 9. XÁC THỰC CÁN BỘ BẰNG SỐ ĐIỆN THOẠI ZALO & OTP (ZERO PII TO AI)
# ==============================================================================

def normalize_phone_number(phone: str) -> str:
    """Chuẩn hoá số điện thoại về định dạng 10 số (bắt đầu bằng 0)."""
    p = re.sub(r'[^0-9]', '', str(phone or ''))
    if p.startswith('84') and len(p) == 11:
        p = '0' + p[2:]
    elif not p.startswith('0') and len(p) == 9:
        p = '0' + p
    return p


def get_can_bo_by_phone(phone: str) -> Optional[Dict[str, Any]]:
    """Tìm thông tin cán bộ trong danh bạ theo số điện thoại."""
    clean_p = normalize_phone_number(phone)
    if not clean_p:
        return None
    with get_db_connection() as conn:
        cursor = conn.cursor()
        cursor.execute("""
        SELECT * FROM danh_ba_can_bo 
        WHERE so_dien_thoai = ? OR so_dien_thoai = ? OR so_dien_thoai LIKE ?
        LIMIT 1;
        """, (clean_p, '84' + clean_p[1:], f"%{clean_p}%"))
        row = cursor.fetchone()
        return dict(row) if row else None


def link_can_bo_zalo(phone: str, zalo_chat_id: str, zalo_user_id: str = "") -> Tuple[bool, Optional[Dict[str, Any]]]:
    """Liên kết định danh Zalo (chat_id, user_id) vào hồ sơ cán bộ theo số điện thoại."""
    clean_p = normalize_phone_number(phone)
    if not clean_p:
        return False, None
    with get_db_connection() as conn:
        cursor = conn.cursor()
        cursor.execute("""
        UPDATE danh_ba_can_bo
        SET zalo_chat_id = ?, zalo_user_id = ?, updated_at = CURRENT_TIMESTAMP
        WHERE so_dien_thoai = ? OR so_dien_thoai = ? OR so_dien_thoai LIKE ?;
        """, (str(zalo_chat_id), str(zalo_user_id or zalo_chat_id), clean_p, '84' + clean_p[1:], f"%{clean_p}%"))
        if cursor.rowcount > 0:
            cursor.execute("""
            SELECT * FROM danh_ba_can_bo 
            WHERE so_dien_thoai = ? OR so_dien_thoai = ? 
            LIMIT 1;
            """, (clean_p, '84' + clean_p[1:]))
            row = cursor.fetchone()
            return True, dict(row) if row else None
    return False, None


def create_zalo_otp(phone: str) -> Tuple[str, Optional[Dict[str, Any]], str]:
    """Sinh mã xác thực OTP 6 số (CSPRNG an toàn mật mã) và lưu vào CSDL (hạn dùng 5 phút, giới hạn 60s/lần)."""
    import secrets
    import time
    clean_p = normalize_phone_number(phone)
    can_bo = get_can_bo_by_phone(clean_p)
    if not can_bo:
        return "", None, "Số điện thoại chưa có trong danh bạ cán bộ xã Công Hải."

    now = time.time()
    with get_db_connection() as conn:
        cursor = conn.cursor()
        # Chống spam OTP (Rate limiting 60 giây)
        cursor.execute("SELECT created_at FROM xac_thuc_otp WHERE phone = ?;", (clean_p,))
        existing = cursor.fetchone()
        if existing:
            elapsed = now - existing["created_at"]
            if elapsed < 60:
                wait_sec = int(60 - elapsed)
                return "", can_bo, f"Mã OTP vừa được gửi. Vui lòng đợi {wait_sec} giây trước khi yêu cầu mã mới."

        otp_code = f"{secrets.randbelow(900000) + 100000}"
        expires_at = now + 300.0  # 5 phút

        cursor.execute("""
        INSERT INTO xac_thuc_otp (phone, otp_code, created_at, expires_at, attempts)
        VALUES (?, ?, ?, ?, 0)
        ON CONFLICT(phone) DO UPDATE SET
            otp_code = excluded.otp_code,
            created_at = excluded.created_at,
            expires_at = excluded.expires_at,
            attempts = 0;
        """, (clean_p, otp_code, now, expires_at))

    logger.info(f"Đã tạo OTP CSPRNG bảo mật cho số {clean_p} (Cán bộ: {can_bo.get('ho_ten')})")
    return otp_code, can_bo, ""


def verify_zalo_otp(phone: str, otp_code: str) -> Tuple[bool, str, Optional[Dict[str, Any]]]:
    """Xác thực mã OTP 6 số do cán bộ nhập vào."""
    import time
    clean_p = normalize_phone_number(phone)
    clean_otp = str(otp_code or '').strip()

    with get_db_connection() as conn:
        cursor = conn.cursor()
        cursor.execute("SELECT * FROM xac_thuc_otp WHERE phone = ?;", (clean_p,))
        row = cursor.fetchone()
        if not row:
            return False, "Chưa yêu cầu mã OTP hoặc mã đã hết hiệu lực.", None

        now = time.time()
        if now > row["expires_at"]:
            cursor.execute("DELETE FROM xac_thuc_otp WHERE phone = ?;", (clean_p,))
            return False, "Mã OTP đã hết hạn (5 phút). Vui lòng bấm gửi lại mã mới.", None

        if row["attempts"] >= 5:
            cursor.execute("DELETE FROM xac_thuc_otp WHERE phone = ?;", (clean_p,))
            return False, "Đã nhập sai quá 5 lần. Vui lòng bấm gửi lại mã mới.", None

        if row["otp_code"] != clean_otp:
            cursor.execute("UPDATE xac_thuc_otp SET attempts = attempts + 1 WHERE phone = ?;", (clean_p,))
            return False, f"Mã xác thực không chính xác (còn {4 - row['attempts']} lần thử).", None

        # Xác thực thành công -> Xoá OTP
        cursor.execute("DELETE FROM xac_thuc_otp WHERE phone = ?;", (clean_p,))

    can_bo = get_can_bo_by_phone(clean_p)
    return True, "Xác thực thành công", can_bo


def save_auth_session(token: str, can_bo: Dict[str, Any], duration_days: int = 7) -> bool:
    """Lưu phiên đăng nhập bền vững của cán bộ vào SQLite (mặc định 7 ngày)."""
    import time
    now = time.time()
    expires_at = now + (duration_days * 86400)
    with get_db_connection() as conn:
        cursor = conn.cursor()
        cursor.execute("""
        INSERT OR REPLACE INTO phien_dang_nhap (
            token, can_bo_id, so_dien_thoai, ho_ten, chuc_vu, co_quan, co_quan_code, vai_tro, created_at, expires_at
        ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?);
        """, (
            token,
            can_bo.get("can_bo_id", ""),
            can_bo.get("so_dien_thoai", ""),
            can_bo.get("ho_ten", ""),
            can_bo.get("chuc_vu", ""),
            can_bo.get("co_quan", ""),
            can_bo.get("co_quan_code", ""),
            can_bo.get("vai_tro", "can_bo"),
            now,
            expires_at,
        ))
    return True


def get_auth_session(token: str) -> Optional[Dict[str, Any]]:
    """Truy vấn thông tin cán bộ từ token còn hiệu lực trong CSDL."""
    if not token:
        return None
    import time
    now = time.time()
    with get_db_connection() as conn:
        cursor = conn.cursor()
        cursor.execute("""
        SELECT can_bo_id, so_dien_thoai, ho_ten, chuc_vu, co_quan, co_quan_code, vai_tro, created_at, expires_at
        FROM phien_dang_nhap
        WHERE token = ? AND expires_at > ?;
        """, (token, now))
        row = cursor.fetchone()
        if row:
            return dict(row)
    return None


def delete_auth_session(token: str) -> bool:
    """Xoá phiên đăng nhập khi cán bộ đăng xuất."""
    if not token:
        return False
    with get_db_connection() as conn:
        cursor = conn.cursor()
        cursor.execute("DELETE FROM phien_dang_nhap WHERE token = ?;", (token,))
    return True


def save_chat_session_state(
    session_id: str,
    attachments: List[Dict[str, Any]],
    pending: Any = None,
    awaiting: Any = None,
    rolling_summary: Optional[str] = None,
    summary_turn_count: Optional[int] = None,
) -> bool:
    """Lưu trữ bền vững tệp đính kèm, trạng thái phiên và tóm tắt trượt vào SQLite WAL."""
    if not session_id:
        return False
    import time
    now = time.time()
    att_json = json.dumps(attachments or [], ensure_ascii=False)
    pending_json = json.dumps(pending, ensure_ascii=False) if pending else None
    awaiting_str = str(awaiting) if awaiting else None
    insert_summary = rolling_summary if rolling_summary is not None else ""
    insert_turn_count = int(summary_turn_count) if summary_turn_count is not None else 0

    with get_db_connection() as conn:
        cursor = conn.cursor()
        cursor.execute("""
        INSERT INTO phien_hoi_thoai_state (
            session_id, attachments_json, pending_json, awaiting,
            rolling_summary, summary_turn_count, last_active, updated_at
        ) VALUES (?, ?, ?, ?, ?, ?, ?, datetime('now', 'localtime'))
        ON CONFLICT(session_id) DO UPDATE SET
            attachments_json = excluded.attachments_json,
            pending_json = excluded.pending_json,
            awaiting = excluded.awaiting,
            rolling_summary = COALESCE(?, phien_hoi_thoai_state.rolling_summary),
            summary_turn_count = COALESCE(?, phien_hoi_thoai_state.summary_turn_count),
            last_active = excluded.last_active,
            updated_at = datetime('now', 'localtime');
        """, (
            session_id,
            att_json,
            pending_json,
            awaiting_str,
            insert_summary,
            insert_turn_count,
            now,
            rolling_summary,
            int(summary_turn_count) if summary_turn_count is not None else None,
        ))
    return True


def get_chat_session_state(session_id: str) -> Optional[Dict[str, Any]]:
    """Đọc trạng thái phiên hội thoại, tệp đính kèm và tóm tắt trượt bền vững từ SQLite."""
    if not session_id:
        return None
    with get_db_connection() as conn:
        cursor = conn.cursor()
        cursor.execute("""
        SELECT session_id, attachments_json, pending_json, awaiting,
               rolling_summary, summary_turn_count, last_active
        FROM phien_hoi_thoai_state
        WHERE session_id = ?;
        """, (session_id,))
        row = cursor.fetchone()
        if not row:
            return None

        atts = []
        try:
            if row["attachments_json"]:
                atts = json.loads(row["attachments_json"])
        except Exception:
            atts = []

        pending = None
        try:
            if row["pending_json"]:
                pending = json.loads(row["pending_json"])
        except Exception:
            pending = None

        return {
            "session_id": row["session_id"],
            "attachments": atts,
            "pending": pending,
            "awaiting": row["awaiting"],
            "rolling_summary": row["rolling_summary"] or "",
            "summary_turn_count": int(row["summary_turn_count"] or 0),
            "last_active": row["last_active"],
        }


def get_can_bo_by_zalo(zalo_chat_id: str, zalo_user_id: str = "") -> Optional[Dict[str, Any]]:
    """Tra cứu cán bộ theo Zalo chat_id hoặc user_id (tránh khớp chuỗi rỗng)."""
    chat_id_clean = str(zalo_chat_id or "").strip()
    user_id_clean = str(zalo_user_id or "").strip()
    if not chat_id_clean and not user_id_clean:
        return None

    with get_db_connection() as conn:
        cursor = conn.cursor()
        cursor.execute("""
        SELECT * FROM danh_ba_can_bo
        WHERE is_active = 1
          AND ((? != '' AND zalo_chat_id = ?) OR (? != '' AND zalo_user_id = ?))
        LIMIT 1;
        """, (chat_id_clean, chat_id_clean, user_id_clean, user_id_clean))
        row = cursor.fetchone()
        return dict(row) if row else None


def get_recent_session_history(session_id: str, limit: int = 8) -> List[Dict[str, Any]]:
    """Lấy các lượt hội thoại gần nhất của một phiên theo thứ tự thời gian tăng dần."""
    sid = str(session_id or "").strip()
    if not sid:
        return []
    safe_limit = max(1, min(int(limit or 8), 50))
    with get_db_connection() as conn:
        cursor = conn.cursor()
        cursor.execute("""
        SELECT id, session_id, channel, message_text, attachment_names, bot_reply, created_at
        FROM nhat_ky_hoi_thoai
        WHERE session_id = ?
        ORDER BY id DESC
        LIMIT ?;
        """, (sid, safe_limit))
        rows = [dict(r) for r in cursor.fetchall()]
    rows.reverse()
    return rows


def log_telemetry_event(
    event_type: str,
    rule_code: str,
    doc_type: str = "",
    severity: str = "info",
    session_id: str = "",
    can_bo_id: Optional[str] = None,
    vai_tro: str = "can_bo",
    is_trusted: int = 1,
    detail: Optional[Dict[str, Any]] = None,
) -> int:
    """Ghi nhận sự kiện telemetry (lỗi linter, chỉ đạo sửa dự thảo) kèm chốt chặn văn bản MẬT."""
    detail_dict = detail or {}
    detail_str = json.dumps(detail_dict, ensure_ascii=False)[:2000]
    raw_values_text = "\n".join(str(v) for v in detail_dict.values()) if isinstance(detail_dict, dict) else str(detail_dict)
    try:
        from scripts.doc_reader import check_secret_document
        is_sec_raw, _ = check_secret_document(raw_values_text)
        is_sec_json, _ = check_secret_document(detail_str)
        if is_sec_raw or is_sec_json:
            logger.warning(f"[Telemetry] Từ chối ghi sự kiện {event_type}/{rule_code} vì phát hiện dấu hiệu MẬT.")
            return 0
    except ImportError:
        pass
    except Exception as sec_ex:
        logger.debug(f"[Telemetry] Lỗi kiểm tra độ mật: {sec_ex}")

    import re as _re
    for _pat in (
        r"(?:mật\s*khẩu|mat\s*khau|password)\s*[:=]\s*\S+",
        r"AIza[0-9A-Za-z\-_]{20,}",
        r"sk-[A-Za-z0-9]{20,}",
        r"\botp\s*[:=]?\s*\d{6}\b",
    ):
        if _re.search(_pat, raw_values_text, _re.IGNORECASE) or _re.search(_pat, detail_str, _re.IGNORECASE):
            logger.warning(f"[Telemetry] Từ chối ghi sự kiện {event_type}/{rule_code} vì phát hiện thông tin nhạy cảm/credentials.")
            return 0

    with get_db_connection() as conn:
        cursor = conn.cursor()
        cursor.execute("""
        INSERT INTO agent_telemetry_events (
            event_type, doc_type, rule_code, severity, session_id,
            can_bo_id, vai_tro, is_trusted, detail_json
        ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?);
        """, (
            str(event_type or "").strip(),
            str(doc_type or "").strip(),
            str(rule_code or "").strip(),
            str(severity or "info").strip(),
            str(session_id or "").strip(),
            can_bo_id,
            str(vai_tro or "can_bo").strip(),
            1 if is_trusted else 0,
            detail_str,
        ))
        return int(cursor.lastrowid or 0)


def get_telemetry_summary(
    days: int = 30,
    trusted_only: bool = True,
    limit_recent: int = 20,
) -> Dict[str, Any]:
    """Tổng hợp thống kê telemetry học hỏi theo khoảng ngày và mức độ tin cậy."""
    safe_days = max(1, min(int(days or 30), 365))
    safe_recent = max(1, min(int(limit_recent or 20), 100))
    window_expr = f"-{safe_days} days"
    trust_clause = "AND is_trusted = 1" if trusted_only else ""

    with get_db_connection() as conn:
        cursor = conn.cursor()
        cursor.execute(f"""
        SELECT COUNT(*) AS cnt
        FROM agent_telemetry_events
        WHERE created_at >= datetime('now', ?) {trust_clause};
        """, (window_expr,))
        total_events = int(cursor.fetchone()["cnt"] or 0)

        cursor.execute(f"""
        SELECT event_type, COUNT(*) AS cnt
        FROM agent_telemetry_events
        WHERE created_at >= datetime('now', ?) {trust_clause}
        GROUP BY event_type
        ORDER BY cnt DESC;
        """, (window_expr,))
        by_event_type = {row["event_type"]: int(row["cnt"]) for row in cursor.fetchall()}

        cursor.execute(f"""
        SELECT event_type, rule_code, doc_type, COUNT(*) AS cnt, MAX(created_at) AS last_seen
        FROM agent_telemetry_events
        WHERE created_at >= datetime('now', ?) {trust_clause}
        GROUP BY event_type, rule_code, doc_type
        ORDER BY cnt DESC, last_seen DESC
        LIMIT 15;
        """, (window_expr,))
        top_rules = [dict(row) for row in cursor.fetchall()]

        cursor.execute(f"""
        SELECT event_id, doc_type, rule_code, severity, session_id, can_bo_id,
               vai_tro, is_trusted, detail_json, created_at
        FROM agent_telemetry_events
        WHERE event_type = 'CHAT_REVISE'
          AND created_at >= datetime('now', ?) {trust_clause}
        ORDER BY event_id DESC
        LIMIT ?;
        """, (window_expr, safe_recent))
        recent_revisions = []
        for row in cursor.fetchall():
            item = dict(row)
            try:
                item["detail"] = json.loads(item.pop("detail_json") or "{}")
            except Exception:
                item["detail"] = {}
                item.pop("detail_json", None)
            recent_revisions.append(item)

    return {
        "window_days": safe_days,
        "trusted_only": bool(trusted_only),
        "total_events": total_events,
        "by_event_type": by_event_type,
        "top_rules": top_rules,
        "recent_revisions": recent_revisions,
    }


def delete_chat_session_state(session_id: str) -> bool:
    """Xoá trạng thái phiên hội thoại khi làm mới phiên."""
    if not session_id:
        return False
    with get_db_connection() as conn:
        cursor = conn.cursor()
        cursor.execute("DELETE FROM phien_hoi_thoai_state WHERE session_id = ?;", (session_id,))
    return True


def delete_chat_session(session_id: str) -> bool:
    """Xoá toàn bộ nhật ký hội thoại và trạng thái của một phiên làm việc."""
    if not session_id:
        return False
    with get_db_connection() as conn:
        cursor = conn.cursor()
        cursor.execute("DELETE FROM nhat_ky_hoi_thoai WHERE session_id = ?;", (session_id,))
        cursor.execute("DELETE FROM phien_hoi_thoai_state WHERE session_id = ?;", (session_id,))
    return True


# ==============================================================================
# 10. NHẬT KÝ HỘI THOẠI ĐA KÊNH & QUẢN TRỊ ADMIN (`nhat_ky_hoi_thoai`)
# ==============================================================================

def save_chat_log(log_data: Dict[str, Any]) -> int:
    """Lưu nhật ký hội thoại chính danh (chống trùng lặp tin nhắn đa kênh)."""
    with get_db_connection() as conn:
        cursor = conn.cursor()

        session_id = str(log_data.get("session_id", "")).strip()
        message_text = str(log_data.get("message_text", "")).strip()
        channel = log_data.get("channel", "web")

        # 1. Chống trùng lặp: Nếu trong cùng 1 session và nội dung tin nhắn đã được ghi gần nhất
        if session_id and message_text:
            cursor.execute("""
            SELECT id, channel FROM nhat_ky_hoi_thoai
            WHERE session_id = ? AND message_text = ?
            ORDER BY id DESC LIMIT 1;
            """, (session_id, message_text))
            last_dup = cursor.fetchone()
            if last_dup:
                # Nếu bản cũ là kênh 'web' tạm và bản mới là kênh 'zalo' chính thức -> Nâng cấp bản ghi cũ
                if last_dup["channel"] == "web" and channel == "zalo":
                    cursor.execute("""
                    UPDATE nhat_ky_hoi_thoai
                    SET channel = 'zalo',
                        can_bo_id = COALESCE(:can_bo_id, can_bo_id),
                        so_dien_thoai = COALESCE(:so_dien_thoai, so_dien_thoai),
                        ho_ten = :ho_ten,
                        co_quan = :co_quan,
                        vai_tro = :vai_tro,
                        bot_reply = :bot_reply
                    WHERE id = :id;
                    """, {
                        "id": last_dup["id"],
                        "can_bo_id": log_data.get("can_bo_id"),
                        "so_dien_thoai": log_data.get("so_dien_thoai", ""),
                        "ho_ten": log_data.get("ho_ten", "Khách"),
                        "co_quan": log_data.get("co_quan", ""),
                        "vai_tro": log_data.get("vai_tro", "can_bo"),
                        "bot_reply": log_data.get("bot_reply", "")[:4000],
                    })
                    return last_dup["id"]
                # Nếu đã có bản ghi y hệt thì bỏ qua không ghi đúp
                return last_dup["id"]

        raw_rag = log_data.get("rag_sources", "")
        rag_str = json.dumps(raw_rag, ensure_ascii=False) if isinstance(raw_rag, (list, dict)) else str(raw_rag or "")

        cursor.execute("""
        INSERT INTO nhat_ky_hoi_thoai (
            session_id, channel, can_bo_id, so_dien_thoai, ho_ten, co_quan, vai_tro,
            message_text, attachment_names, bot_reply, model_used, latency_ms, rag_sources
        ) VALUES (
            :session_id, :channel, :can_bo_id, :so_dien_thoai, :ho_ten, :co_quan, :vai_tro,
            :message_text, :attachment_names, :bot_reply, :model_used, :latency_ms, :rag_sources
        );
        """, {
            "session_id": session_id,
            "channel": channel,
            "can_bo_id": log_data.get("can_bo_id"),
            "so_dien_thoai": log_data.get("so_dien_thoai", ""),
            "ho_ten": log_data.get("ho_ten", "Khách"),
            "co_quan": log_data.get("co_quan", ""),
            "vai_tro": log_data.get("vai_tro", "can_bo"),
            "message_text": message_text,
            "attachment_names": log_data.get("attachment_names", ""),
            "bot_reply": log_data.get("bot_reply", "")[:15000],
            "model_used": log_data.get("model_used", ""),
            "latency_ms": log_data.get("latency_ms", 0),
            "rag_sources": rag_str,
        })
        return cursor.lastrowid


def get_chat_logs(
    channel: Optional[str] = None,
    can_bo_id: Optional[str] = None,
    search: Optional[str] = None,
    limit: int = 50,
    offset: int = 0
) -> List[Dict[str, Any]]:
    """Truy vấn nhật ký hội thoại phục vụ trang quản trị Admin."""
    with get_db_connection() as conn:
        cursor = conn.cursor()
        conditions = []
        params = []

        if channel:
            conditions.append("channel = ?")
            params.append(channel)
        if can_bo_id:
            conditions.append("can_bo_id = ?")
            params.append(can_bo_id)
        if search and search.strip():
            kw = f"%{search.strip()}%"
            conditions.append("(message_text LIKE ? OR bot_reply LIKE ? OR ho_ten LIKE ?)")
            params.extend([kw, kw, kw])

        where_clause = f"WHERE {' AND '.join(conditions)}" if conditions else ""
        query = f"""
        SELECT * FROM nhat_ky_hoi_thoai 
        {where_clause}
        ORDER BY created_at DESC 
        LIMIT ? OFFSET ?;
        """
        params.extend([limit, offset])
        cursor.execute(query, params)
        return [dict(row) for row in cursor.fetchall()]


def get_chat_logs_count(
    channel: Optional[str] = None,
    can_bo_id: Optional[str] = None,
    search: Optional[str] = None
) -> int:
    """Đếm tổng số bản ghi hội thoại."""
    with get_db_connection() as conn:
        cursor = conn.cursor()
        conditions = []
        params = []
        if channel:
            conditions.append("channel = ?")
            params.append(channel)
        if can_bo_id:
            conditions.append("can_bo_id = ?")
            params.append(can_bo_id)
        if search and search.strip():
            kw = f"%{search.strip()}%"
            conditions.append("(message_text LIKE ? OR bot_reply LIKE ? OR ho_ten LIKE ?)")
            params.extend([kw, kw, kw])

        where_clause = f"WHERE {' AND '.join(conditions)}" if conditions else ""
        cursor.execute(f"SELECT COUNT(*) as cnt FROM nhat_ky_hoi_thoai {where_clause};", params)
        return cursor.fetchone()["cnt"]


def get_chat_sessions_summary(
    channel: Optional[str] = None,
    search: Optional[str] = None,
    limit: int = 50,
    offset: int = 0
) -> List[Dict[str, Any]]:
    """
    Truy vấn danh sách các phiên làm việc (Session-Centric Aggregation) phục vụ Bảng Giám Sát Hội Thoại mới.
    Mỗi dòng đại diện cho 1 phiên: người trao đổi, kênh, số lượt tin, tin đầu/cuối, thời gian.
    """
    with get_db_connection() as conn:
        cursor = conn.cursor()
        conditions = []
        params = []

        if channel:
            conditions.append("channel = ?")
            params.append(channel)
        if search and search.strip():
            kw = f"%{search.strip()}%"
            conditions.append("(ho_ten LIKE ? OR so_dien_thoai LIKE ? OR message_text LIKE ? OR bot_reply LIKE ?)")
            params.extend([kw, kw, kw, kw])

        where_clause = f"WHERE {' AND '.join(conditions)}" if conditions else ""

        query = f"""
        SELECT 
            session_id,
            channel,
            COALESCE(MAX(can_bo_id), '') AS can_bo_id,
            COALESCE(MAX(ho_ten), 'Cán bộ') AS ho_ten,
            COALESCE(MAX(so_dien_thoai), '') AS so_dien_thoai,
            COALESCE(MAX(co_quan), '') AS co_quan,
            COALESCE(MAX(vai_tro), 'can_bo') AS vai_tro,
            COUNT(*) AS total_messages,
            MIN(created_at) AS started_at,
            MAX(created_at) AS last_activity,
            -- Lấy tin nhắn người dùng đầu tiên làm gợi ý chủ đề phiên
            (SELECT message_text FROM nhat_ky_hoi_thoai sub 
             WHERE sub.session_id = m.session_id 
             ORDER BY sub.created_at ASC, sub.id ASC LIMIT 1) AS first_user_message,
            -- Lấy tin nhắn người dùng gần nhất
            (SELECT message_text FROM nhat_ky_hoi_thoai sub 
             WHERE sub.session_id = m.session_id 
             ORDER BY sub.created_at DESC, sub.id DESC LIMIT 1) AS last_user_message,
            -- Lấy phản hồi bot gần nhất
            (SELECT bot_reply FROM nhat_ky_hoi_thoai sub 
             WHERE sub.session_id = m.session_id 
             ORDER BY sub.created_at DESC, sub.id DESC LIMIT 1) AS last_bot_reply,
            -- Tên mô hình dùng gần nhất
            (SELECT model_used FROM nhat_ky_hoi_thoai sub 
             WHERE sub.session_id = m.session_id 
             ORDER BY sub.created_at DESC, sub.id DESC LIMIT 1) AS last_model_used
        FROM nhat_ky_hoi_thoai m
        {where_clause}
        GROUP BY session_id
        ORDER BY last_activity DESC
        LIMIT ? OFFSET ?;
        """
        params.extend([limit, offset])
        cursor.execute(query, params)
        rows = [dict(r) for r in cursor.fetchall()]
        return rows


def get_chat_sessions_count(
    channel: Optional[str] = None,
    search: Optional[str] = None
) -> int:
    """Đếm tổng số phiên làm việc duy nhất."""
    with get_db_connection() as conn:
        cursor = conn.cursor()
        conditions = []
        params = []
        if channel:
            conditions.append("channel = ?")
            params.append(channel)
        if search and search.strip():
            kw = f"%{search.strip()}%"
            conditions.append("(ho_ten LIKE ? OR so_dien_thoai LIKE ? OR message_text LIKE ? OR bot_reply LIKE ?)")
            params.extend([kw, kw, kw, kw])

        where_clause = f"WHERE {' AND '.join(conditions)}" if conditions else ""
        cursor.execute(f"SELECT COUNT(DISTINCT session_id) as cnt FROM nhat_ky_hoi_thoai {where_clause};", params)
        return cursor.fetchone()["cnt"]


def get_session_messages(session_id: str) -> List[Dict[str, Any]]:
    """Lấy toàn bộ dòng chảy tin nhắn (thread messages) theo thứ tự thời gian của 1 phiên cụ thể."""
    with get_db_connection() as conn:
        cursor = conn.cursor()
        cursor.execute("""
            SELECT * FROM nhat_ky_hoi_thoai 
            WHERE session_id = ? 
            ORDER BY created_at ASC, id ASC;
        """, (session_id,))
        return [dict(r) for r in cursor.fetchall()]


def get_system_metrics() -> Dict[str, Any]:
    """Lấy số liệu tài nguyên máy chủ / VPS (RAM, CPU, Ổ đĩa) và thống kê hệ thống."""
    import shutil
    import sys
    from server.config import BASE_DIR

    disk = shutil.disk_usage(BASE_DIR)
    total_gb = round(disk.total / (1024**3), 1)
    used_gb = round(disk.used / (1024**3), 1)
    free_gb = round(disk.free / (1024**3), 1)
    disk_percent = round((disk.used / disk.total) * 100, 1)

    # Thống kê CSDL SQLite
    db_size_mb = 0.0
    if DB_FILE.exists():
        db_size_mb = round(DB_FILE.stat().st_size / (1024**2), 2)

    with get_db_connection() as conn:
        c = conn.cursor()
        c.execute("SELECT COUNT(*) as cnt FROM danh_ba_can_bo;")
        total_cadres = c.fetchone()["cnt"]
        c.execute("SELECT COUNT(*) as cnt FROM nhat_ky_hoi_thoai;")
        total_messages = c.fetchone()["cnt"]
        c.execute("SELECT COUNT(*) as cnt FROM so_van_ban;")
        total_docs = c.fetchone()["cnt"]
        c.execute("SELECT COUNT(*) as cnt FROM so_nhiem_vu;")
        total_tasks = c.fetchone()["cnt"]

    return {
        "disk": {
            "total_gb": total_gb,
            "used_gb": used_gb,
            "free_gb": free_gb,
            "percent": disk_percent,
        },
        "database": {
            "size_mb": db_size_mb,
            "cadres": total_cadres,
            "messages": total_messages,
            "docs": total_docs,
            "tasks": total_tasks,
        },
        "python_version": sys.version.split()[0],
    }


def get_recent_system_logs(max_lines: int = 80) -> List[str]:
    """Đọc các dòng nhật ký hệ thống gần nhất để xem trên Admin UI."""
    from server.config import LOGS_DIR
    log_file = LOGS_DIR / "chuyen_vien_ao.log"
    if not log_file.exists():
        log_files = list(LOGS_DIR.glob("*.log"))
        if log_files:
            log_file = log_files[0]
        else:
            return ["[INFO] Hệ thống chưa tạo tệp nhật ký ghi đĩa."]

    try:
        with open(log_file, "r", encoding="utf-8", errors="replace") as f:
            lines = f.readlines()
            return [line.strip() for line in lines[-max_lines:]]
    except Exception as ex:
        return [f"[ERROR] Không thể đọc tệp log: {ex}"]


# ==============================================================================
# CÁC HÀM QUẢN LÝ MỐC KÉP ĐỒNG BỘ ĐHTN (DUAL WATERMARK)
# ==============================================================================

def get_dhtn_sync_state(sync_key: str = "vb_di_dang_uy") -> Optional[Dict[str, Any]]:
    """Lấy trạng thái mốc đồng bộ ĐHTN gần nhất theo sync_key."""
    with get_db_connection() as conn:
        row = conn.execute(
            "SELECT * FROM dhtn_sync_state WHERE sync_key = ?",
            (sync_key,),
        ).fetchone()
        return dict(row) if row else None


def update_dhtn_sync_state(
    sync_key: str,
    last_synced_date: str,
    last_doc_id: Optional[str] = None,
    notes: Optional[str] = None,
) -> None:
    """Cập nhật mốc ngày đã đồng bộ xong 100%."""
    now_str = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
    with get_db_connection() as conn:
        conn.execute("""
            INSERT INTO dhtn_sync_state (sync_key, last_synced_date, last_run_at, last_doc_id, notes)
            VALUES (?, ?, ?, ?, ?)
            ON CONFLICT(sync_key) DO UPDATE SET
                last_synced_date = excluded.last_synced_date,
                last_run_at = excluded.last_run_at,
                last_doc_id = COALESCE(excluded.last_doc_id, dhtn_sync_state.last_doc_id),
                notes = COALESCE(excluded.notes, dhtn_sync_state.notes)
        """, (sync_key, last_synced_date, now_str, last_doc_id, notes))


def is_vb_di_processed(eoffice_id: str) -> bool:
    """Kiểm tra văn bản đi đã được xử lý (nạp RAG / rà soát nhiệm vụ) chưa."""
    if not eoffice_id:
        return False
    with get_db_connection() as conn:
        row = conn.execute(
            "SELECT 1 FROM dhtn_vb_di_processed WHERE eoffice_id = ?",
            (str(eoffice_id).strip(),),
        ).fetchone()
        return row is not None


def mark_vb_di_processed(
    eoffice_id: str,
    so_ky_hieu: str = "",
    ngay_tao: str = "",
    the_loai: str = "",
    status: str = "OK",
    rag_ingested: int = 0,
    tasks_created: int = 0,
) -> None:
    """Checkpoint từng văn bản đi ngay khi xử lý xong để chống lặp và phục hồi khi gián đoạn."""
    with get_db_connection() as conn:
        conn.execute("""
            INSERT INTO dhtn_vb_di_processed (
                eoffice_id, so_ky_hieu, ngay_tao, the_loai, status, rag_ingested, tasks_created, processed_at
            ) VALUES (?, ?, ?, ?, ?, ?, ?, CURRENT_TIMESTAMP)
            ON CONFLICT(eoffice_id) DO UPDATE SET
                status = excluded.status,
                rag_ingested = MAX(dhtn_vb_di_processed.rag_ingested, excluded.rag_ingested),
                tasks_created = MAX(dhtn_vb_di_processed.tasks_created, excluded.tasks_created),
                processed_at = CURRENT_TIMESTAMP
        """, (str(eoffice_id).strip(), so_ky_hieu, ngay_tao, the_loai, status, int(rag_ingested), int(tasks_created)))


# ==============================================================================
# 16. AGENT HARNESS: 06 ĐẦU MỐI CƠ QUAN, NGỮ CẢNH CON NGƯỜI, CHIẾN DỊCH & OUTBOX
# ==============================================================================

_SIX_AGENCY_SEED = [
    {
        "can_bo_id": "CB-UBND-LINH",
        "ho_ten": "Nguyễn Duy Lĩnh",
        "chuc_vu": "Phó Chánh Văn phòng HĐND - UBND xã",
        "co_quan": "Uỷ ban nhân dân xã",
        "co_quan_code": "UBND",
        "co_quan_loai": "chinh_quyen",
        "so_dien_thoai": "0356160106",
        "vai_tro": "can_bo",
        "xung_ho_uu_tien": "Anh Lĩnh",
        "giong_van": "THAN_THIEN",
        "ghi_chu_con_nguoi": "Đầu mối tổng hợp chính của UBND xã (chốt chặn bắt buộc cho báo cáo tuần/tháng).",
    },
    {
        "can_bo_id": "CB-BXDD-THUAN",
        "ho_ten": "Phạm Cao Thuận",
        "chuc_vu": "Trưởng Ban Xây dựng Đảng",
        "co_quan": "Ban Xây dựng Đảng Đảng uỷ xã",
        "co_quan_code": "BXDD",
        "co_quan_loai": "co_quan_dang",
        "so_dien_thoai": "",
        "vai_tro": "lanh_dao_co_quan",
        "xung_ho_uu_tien": "Anh Thuận",
        "giong_van": "TRANG_TRONG",
        "ghi_chu_con_nguoi": "Trưởng Ban Xây dựng Đảng — đã liên kết Zalo trên hệ thống.",
    },
    {
        "can_bo_id": "CB-UBKT-NGUYEN",
        "ho_ten": "Đường Sĩ Nguyên",
        "chuc_vu": "Phó Chủ nhiệm UBKT Đảng uỷ",
        "co_quan": "Uỷ ban Kiểm tra Đảng uỷ",
        "co_quan_code": "UBKT",
        "co_quan_loai": "co_quan_dang",
        "so_dien_thoai": "",
        "vai_tro": "lanh_dao_co_quan",
        "xung_ho_uu_tien": "Anh Nguyên",
        "giong_van": "TRANG_TRONG",
        "ghi_chu_con_nguoi": "Đầu mối Uỷ ban Kiểm tra Đảng uỷ (tạm trống SĐT, bổ sung sau).",
    },
    {
        "can_bo_id": "CB-MTTQ-QUOC",
        "ho_ten": "Patâu A xá Quốc",
        "chuc_vu": "Phó Chủ tịch UBMTTQVN xã",
        "co_quan": "Cơ quan UBMTTQVN xã",
        "co_quan_code": "MTTQ",
        "co_quan_loai": "doan_the",
        "so_dien_thoai": "",
        "vai_tro": "lanh_dao_co_quan",
        "xung_ho_uu_tien": "Anh Quốc",
        "giong_van": "THAN_THIEN",
        "ghi_chu_con_nguoi": "Đầu mối Cơ quan UBMTTQVN xã & công tác dân vận (tạm trống SĐT, bổ sung sau).",
    },
    {
        "can_bo_id": "CB-CAX-PHU",
        "ho_ten": "Nguyễn Thành Phú",
        "chuc_vu": "Cán bộ đầu mối Công an xã",
        "co_quan": "Công an xã",
        "co_quan_code": "CAX",
        "co_quan_loai": "luc_luong_vu_trang",
        "so_dien_thoai": "",
        "vai_tro": "can_bo",
        "xung_ho_uu_tien": "Anh Phú",
        "giong_van": "NGAN_GON",
        "ghi_chu_con_nguoi": "Đầu mối Công an xã — lưu ý chặn tuyệt đối tài liệu Mật (ANTT, Đề án 06).",
    },
    {
        "can_bo_id": "CB-QSX-QUE",
        "ho_ten": "Nguyễn Ngọc Quế",
        "chuc_vu": "Cán bộ đầu mối Ban CHQS xã",
        "co_quan": "Ban Chỉ huy Quân sự xã",
        "co_quan_code": "QSX",
        "co_quan_loai": "luc_luong_vu_trang",
        "so_dien_thoai": "",
        "vai_tro": "can_bo",
        "xung_ho_uu_tien": "Anh Quế",
        "giong_van": "NGAN_GON",
        "ghi_chu_con_nguoi": "Đầu mối Ban Chỉ huy Quân sự xã — lưu ý chặn tuyệt đối tài liệu Mật quốc phòng.",
    },
]


def _ensure_six_agency_liaisons_cursor(cursor) -> None:
    """
    Chuẩn hoá co_quan_code bị gán nhầm 'VPDU' ở dữ liệu cũ và bảo đảm 06 đầu mối cơ quan
    luôn tồn tại kèm hồ sơ can_bo_context (tuyệt đối bảo toàn zalo_chat_id và SĐT hiện có).
    """
    # 1. Sửa các bản ghi cũ bị gán nhầm co_quan_code = 'VPDU'
    cursor.execute("""
        UPDATE danh_ba_can_bo
        SET co_quan_code = 'BXDD', updated_at = CURRENT_TIMESTAMP
        WHERE co_quan_code = 'VPDU'
          AND (lower(co_quan) LIKE '%xây dựng đảng%' OR lower(chuc_vu) LIKE '%xây dựng đảng%')
    """)
    cursor.execute("""
        UPDATE danh_ba_can_bo
        SET co_quan_code = 'DU', vai_tro = 'lanh_dao_thuong_truc', updated_at = CURRENT_TIMESTAMP
        WHERE co_quan_code = 'VPDU'
          AND (lower(chuc_vu) LIKE '%bí thư đảng%' OR lower(co_quan) IN ('đảng ủy xã', 'đảng uỷ xã'))
    """)
    cursor.execute("""
        UPDATE danh_ba_can_bo
        SET co_quan_code = 'HDND', updated_at = CURRENT_TIMESTAMP
        WHERE co_quan_code = 'VPDU'
          AND (lower(co_quan) LIKE '%hội đồng nhân dân%' OR lower(chuc_vu) LIKE '%hđnd%')
    """)

    # 2. Seed/đồng bộ 06 đầu mối cơ quan (không tạo trùng người đã có theo họ tên)
    for item in _SIX_AGENCY_SEED:
        cursor.execute(
            "SELECT can_bo_id, so_dien_thoai FROM danh_ba_can_bo WHERE can_bo_id = ? OR lower(trim(ho_ten)) = lower(trim(?)) LIMIT 1",
            (item["can_bo_id"], item["ho_ten"]),
        )
        existing = cursor.fetchone()
        if existing:
            target_cb_id = existing["can_bo_id"]
            cur_phone = (existing["so_dien_thoai"] or "").strip()
            new_phone = cur_phone if cur_phone else item["so_dien_thoai"]
            cursor.execute("""
                UPDATE danh_ba_can_bo
                SET co_quan = ?, co_quan_code = ?, co_quan_loai = ?,
                    so_dien_thoai = ?, updated_at = CURRENT_TIMESTAMP
                WHERE can_bo_id = ?
            """, (item["co_quan"], item["co_quan_code"], item["co_quan_loai"], new_phone, target_cb_id))
        else:
            target_cb_id = item["can_bo_id"]
            cursor.execute("""
                INSERT INTO danh_ba_can_bo (
                    can_bo_id, ho_ten, chuc_vu, co_quan, co_quan_code, co_quan_loai,
                    so_dien_thoai, vai_tro, is_active
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, 1)
            """, (
                target_cb_id,
                item["ho_ten"],
                item["chuc_vu"],
                item["co_quan"],
                item["co_quan_code"],
                item["co_quan_loai"],
                item["so_dien_thoai"],
                item["vai_tro"],
            ))

        cursor.execute("""
            INSERT INTO can_bo_context (
                can_bo_id, vai_tro_dau_moi, xung_ho_uu_tien, giong_van, ghi_chu_con_nguoi
            ) VALUES (?, 'PRIMARY', ?, ?, ?)
            ON CONFLICT(can_bo_id) DO NOTHING
        """, (target_cb_id, item["xung_ho_uu_tien"], item["giong_van"], item["ghi_chu_con_nguoi"]))


def get_can_bo_with_context(can_bo_id: str) -> Optional[Dict[str, Any]]:
    """Lấy thông tin cán bộ kết hợp ngữ cảnh giao tiếp động `can_bo_context`."""
    with get_db_connection() as conn:
        row = conn.execute("""
            SELECT c.*,
                   COALESCE(ctx.vai_tro_dau_moi, 'PRIMARY') AS vai_tro_dau_moi,
                   COALESCE(ctx.xung_ho_uu_tien, 'Đồng chí') AS xung_ho_uu_tien,
                   COALESCE(ctx.giong_van, 'THAN_THIEN') AS giong_van,
                   COALESCE(ctx.trang_thai_hien_dien, 'BINH_THUONG') AS trang_thai_hien_dien,
                   COALESCE(ctx.vang_mat_den, '') AS vang_mat_den,
                   COALESCE(ctx.nguoi_thay_the_id, '') AS nguoi_thay_the_id,
                   COALESCE(ctx.gio_tranh_lam_phien_json, '{}') AS gio_tranh_lam_phien_json,
                   COALESCE(ctx.kenh_uu_tien, 'zalo_magic_link') AS kenh_uu_tien,
                   COALESCE(ctx.ghi_chu_con_nguoi, '') AS ghi_chu_con_nguoi
            FROM danh_ba_can_bo c
            LEFT JOIN can_bo_context ctx ON ctx.can_bo_id = c.can_bo_id
            WHERE c.can_bo_id = ?
        """, (can_bo_id,)).fetchone()
        return dict(row) if row else None


def get_agency_liaisons(co_quan_code: Optional[str] = None) -> List[Dict[str, Any]]:
    """Lấy danh sách đầu mối kèm hồ sơ con người động (ưu tiên PRIMARY -> BACKUP -> HEAD)."""
    with get_db_connection() as conn:
        sql = """
            SELECT c.*,
                   COALESCE(ctx.vai_tro_dau_moi, 'PRIMARY') AS vai_tro_dau_moi,
                   COALESCE(ctx.xung_ho_uu_tien, 'Đồng chí') AS xung_ho_uu_tien,
                   COALESCE(ctx.giong_van, 'THAN_THIEN') AS giong_van,
                   COALESCE(ctx.trang_thai_hien_dien, 'BINH_THUONG') AS trang_thai_hien_dien,
                   COALESCE(ctx.vang_mat_den, '') AS vang_mat_den,
                   COALESCE(ctx.nguoi_thay_the_id, '') AS nguoi_thay_the_id,
                   COALESCE(ctx.gio_tranh_lam_phien_json, '{}') AS gio_tranh_lam_phien_json,
                   COALESCE(ctx.kenh_uu_tien, 'zalo_magic_link') AS kenh_uu_tien,
                   COALESCE(ctx.ghi_chu_con_nguoi, '') AS ghi_chu_con_nguoi
            FROM danh_ba_can_bo c
            LEFT JOIN can_bo_context ctx ON ctx.can_bo_id = c.can_bo_id
            WHERE c.is_active = 1
        """
        params: List[Any] = []
        if co_quan_code:
            sql += " AND upper(c.co_quan_code) = ?"
            params.append(co_quan_code.strip().upper())
        else:
            sql += " AND upper(c.co_quan_code) IN ('UBND', 'BXDD', 'UBKT', 'MTTQ', 'CAX', 'QSX')"
        sql += """
            ORDER BY c.co_quan_code,
                     CASE COALESCE(ctx.vai_tro_dau_moi, 'PRIMARY')
                         WHEN 'PRIMARY' THEN 1
                         WHEN 'BACKUP' THEN 2
                         WHEN 'HEAD' THEN 3
                         ELSE 4
                     END,
                     c.can_bo_id
        """
        return [dict(r) for r in conn.execute(sql, params).fetchall()]


def upsert_can_bo_context(can_bo_id: str, **fields) -> Dict[str, Any]:
    """Cập nhật trạng thái con người động (vắng mặt, uỷ quyền, xưng hô, giọng văn, ghi chú)."""
    allowed = {
        "vai_tro_dau_moi",
        "xung_ho_uu_tien",
        "giong_van",
        "trang_thai_hien_dien",
        "vang_mat_den",
        "nguoi_thay_the_id",
        "gio_tranh_lam_phien_json",
        "kenh_uu_tien",
        "ghi_chu_con_nguoi",
    }
    clean = {k: v for k, v in fields.items() if k in allowed and v is not None}
    with get_db_connection() as conn:
        conn.execute("INSERT OR IGNORE INTO can_bo_context (can_bo_id) VALUES (?)", (can_bo_id,))
        if clean:
            set_clause = ", ".join(f"{k} = ?" for k in clean)
            vals = list(clean.values()) + [can_bo_id]
            conn.execute(
                f"UPDATE can_bo_context SET {set_clause}, updated_at = CURRENT_TIMESTAMP WHERE can_bo_id = ?",
                vals,
            )
    return get_can_bo_with_context(can_bo_id) or {"can_bo_id": can_bo_id}


def create_collection_campaign(campaign: Dict[str, Any]) -> Dict[str, Any]:
    """Tạo mới chiến dịch thu thập thông tin cho 06 cơ quan."""
    with get_db_connection() as conn:
        conn.execute("""
            INSERT INTO collection_campaigns (
                campaign_id, ten_chien_dich, loai, mo_ta_yeu_cau, han_chot,
                bat_buoc_co_quans_json, approval_mode, trang_thai, created_by
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
        """, (
            campaign["campaign_id"],
            campaign["ten_chien_dich"],
            campaign.get("loai", "BC_TUAN"),
            campaign.get("mo_ta_yeu_cau", ""),
            campaign.get("han_chot", ""),
            json.dumps(campaign.get("bat_buoc_co_quans", ["UBND"]), ensure_ascii=False),
            campaign.get("approval_mode", "STRICT_ALL"),
            campaign.get("trang_thai", "DANG_THU"),
            campaign.get("created_by", "Ngô Hoàng Việt"),
        ))
    return get_collection_campaign(campaign["campaign_id"]) or campaign


def get_collection_campaign(campaign_id: str) -> Optional[Dict[str, Any]]:
    with get_db_connection() as conn:
        row = conn.execute(
            "SELECT * FROM collection_campaigns WHERE campaign_id = ?",
            (campaign_id,),
        ).fetchone()
        return dict(row) if row else None


def list_collection_campaigns(trang_thai: Optional[str] = None, limit: int = 20) -> List[Dict[str, Any]]:
    with get_db_connection() as conn:
        sql = "SELECT * FROM collection_campaigns"
        params: List[Any] = []
        if trang_thai:
            sql += " WHERE trang_thai = ?"
            params.append(trang_thai)
        sql += " ORDER BY created_at DESC LIMIT ?"
        params.append(int(limit))
        return [dict(r) for r in conn.execute(sql, params).fetchall()]


def update_collection_campaign(campaign_id: str, **fields) -> Optional[Dict[str, Any]]:
    allowed = {"trang_thai", "approval_mode", "han_chot", "drive_output_url", "output_file_path", "mo_ta_yeu_cau"}
    clean = {k: v for k, v in fields.items() if k in allowed and v is not None}
    if not clean:
        return get_collection_campaign(campaign_id)
    with get_db_connection() as conn:
        set_clause = ", ".join(f"{k} = ?" for k in clean)
        conn.execute(
            f"UPDATE collection_campaigns SET {set_clause}, updated_at = CURRENT_TIMESTAMP WHERE campaign_id = ?",
            list(clean.values()) + [campaign_id],
        )
    return get_collection_campaign(campaign_id)


def upsert_collection_target(target: Dict[str, Any]) -> Dict[str, Any]:
    with get_db_connection() as conn:
        conn.execute("""
            INSERT INTO collection_targets (
                target_id, campaign_id, co_quan_code, co_quan_name, can_bo_id,
                trang_thai, hen_nhac_lai_luc, so_lan_nhac, magic_token, magic_token_expires_at,
                rubric_json, collected_text, collected_files_json, missing_items_json, ly_do_ghi_nhan
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            ON CONFLICT(campaign_id, co_quan_code) DO UPDATE SET
                can_bo_id = excluded.can_bo_id,
                trang_thai = excluded.trang_thai,
                hen_nhac_lai_luc = excluded.hen_nhac_lai_luc,
                so_lan_nhac = excluded.so_lan_nhac,
                rubric_json = excluded.rubric_json,
                collected_text = excluded.collected_text,
                collected_files_json = excluded.collected_files_json,
                missing_items_json = excluded.missing_items_json,
                ly_do_ghi_nhan = excluded.ly_do_ghi_nhan,
                updated_at = CURRENT_TIMESTAMP
        """, (
            target["target_id"],
            target["campaign_id"],
            target["co_quan_code"].upper(),
            target.get("co_quan_name", ""),
            target["can_bo_id"],
            target.get("trang_thai", "CHUA_HOI"),
            target.get("hen_nhac_lai_luc", ""),
            int(target.get("so_lan_nhac", 0)),
            target.get("magic_token"),
            target.get("magic_token_expires_at", ""),
            target.get("rubric_json", "[]"),
            target.get("collected_text", ""),
            target.get("collected_files_json", "[]"),
            target.get("missing_items_json", "[]"),
            target.get("ly_do_ghi_nhan", ""),
        ))
    return get_collection_target(target["target_id"]) or target


def get_collection_target(target_id: str) -> Optional[Dict[str, Any]]:
    with get_db_connection() as conn:
        row = conn.execute(
            "SELECT * FROM collection_targets WHERE target_id = ?",
            (target_id,),
        ).fetchone()
        return dict(row) if row else None


def get_collection_target_by_token(magic_token: str) -> Optional[Dict[str, Any]]:
    if not magic_token:
        return None
    with get_db_connection() as conn:
        row = conn.execute(
            "SELECT * FROM collection_targets WHERE magic_token = ?",
            (magic_token.strip(),),
        ).fetchone()
        return dict(row) if row else None


def list_collection_targets(campaign_id: str) -> List[Dict[str, Any]]:
    with get_db_connection() as conn:
        return [
            dict(r)
            for r in conn.execute(
                """
                SELECT t.*, c.ho_ten AS can_bo_ten, c.chuc_vu, c.zalo_chat_id, c.so_dien_thoai
                FROM collection_targets t
                LEFT JOIN danh_ba_can_bo c ON c.can_bo_id = t.can_bo_id
                WHERE t.campaign_id = ?
                ORDER BY CASE t.co_quan_code
                    WHEN 'UBND' THEN 1
                    WHEN 'BXDD' THEN 2
                    WHEN 'UBKT' THEN 3
                    WHEN 'MTTQ' THEN 4
                    WHEN 'CAX' THEN 5
                    WHEN 'QSX' THEN 6
                    ELSE 7
                END
                """,
                (campaign_id,),
            ).fetchall()
        ]


def get_open_target_for_cadre(can_bo_id: str) -> Optional[Dict[str, Any]]:
    """Tìm đầu mối chiến dịch đang mở gần nhất gắn với 1 cán bộ cụ thể (cho Inbound Interceptor)."""
    if not can_bo_id:
        return None
    with get_db_connection() as conn:
        row = conn.execute("""
            SELECT t.*, cp.ten_chien_dich, cp.loai AS campaign_loai, cp.han_chot, cp.approval_mode
            FROM collection_targets t
            JOIN collection_campaigns cp ON cp.campaign_id = t.campaign_id
            WHERE t.can_bo_id = ?
              AND cp.trang_thai IN ('DANG_THU', 'DU_DIEU_KIEN')
              AND t.trang_thai NOT IN ('HOAN_THANH', 'KHONG_PHAT_SINH', 'HUMAN_HANDOFF')
            ORDER BY cp.created_at DESC
            LIMIT 1
        """, (can_bo_id,)).fetchone()
        return dict(row) if row else None


def update_collection_target(target_id: str, **fields) -> Optional[Dict[str, Any]]:
    allowed = {
        "can_bo_id",
        "trang_thai",
        "hen_nhac_lai_luc",
        "so_lan_nhac",
        "collected_text",
        "collected_files_json",
        "missing_items_json",
        "ly_do_ghi_nhan",
        "last_inbound_at",
    }
    clean = {k: v for k, v in fields.items() if k in allowed and v is not None}
    if not clean:
        return get_collection_target(target_id)
    with get_db_connection() as conn:
        set_clause = ", ".join(f"{k} = ?" for k in clean)
        conn.execute(
            f"UPDATE collection_targets SET {set_clause}, updated_at = CURRENT_TIMESTAMP WHERE target_id = ?",
            list(clean.values()) + [target_id],
        )
    return get_collection_target(target_id)


def enqueue_outbound_message(msg: Dict[str, Any]) -> Tuple[bool, Dict[str, Any]]:
    """
    Xếp tin nhắn vào Hàng đợi Duyệt HITL (`outbound_message_queue`) với chống trùng `idempotency_key`.
    Trả về `(created_new: bool, row: dict)`.
    """
    idem_key = str(msg["idempotency_key"]).strip()
    with get_db_connection() as conn:
        existing = conn.execute(
            "SELECT * FROM outbound_message_queue WHERE idempotency_key = ?",
            (idem_key,),
        ).fetchone()
        if existing:
            return False, dict(existing)

        cur = conn.execute("""
            INSERT INTO outbound_message_queue (
                idempotency_key, campaign_id, target_id, co_quan_code, can_bo_id,
                recipient_name, zalo_chat_id, msg_type, draft_text, final_text,
                attachment_path, evaluator_flags_json, status, expires_at
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
        """, (
            idem_key,
            msg.get("campaign_id", ""),
            msg.get("target_id", ""),
            msg.get("co_quan_code", ""),
            msg.get("can_bo_id", ""),
            msg.get("recipient_name", ""),
            msg.get("zalo_chat_id", ""),
            msg.get("msg_type", "INITIAL_ASK"),
            msg["draft_text"],
            msg.get("final_text", ""),
            msg.get("attachment_path", ""),
            json.dumps(msg.get("evaluator_flags", []), ensure_ascii=False),
            msg.get("status", "PENDING_APPROVAL"),
            msg.get("expires_at", ""),
        ))
        row = conn.execute(
            "SELECT * FROM outbound_message_queue WHERE msg_id = ?",
            (cur.lastrowid,),
        ).fetchone()
        return True, dict(row)


def get_outbound_message(msg_id: int) -> Optional[Dict[str, Any]]:
    with get_db_connection() as conn:
        row = conn.execute(
            "SELECT * FROM outbound_message_queue WHERE msg_id = ?",
            (int(msg_id),),
        ).fetchone()
        return dict(row) if row else None


def list_outbound_messages(
    status: Optional[str] = "PENDING_APPROVAL",
    campaign_id: Optional[str] = None,
    limit: int = 50,
) -> List[Dict[str, Any]]:
    with get_db_connection() as conn:
        sql = "SELECT * FROM outbound_message_queue WHERE 1=1"
        params: List[Any] = []
        if status:
            sql += " AND status = ?"
            params.append(status)
        if campaign_id:
            sql += " AND campaign_id = ?"
            params.append(campaign_id)
        sql += " ORDER BY msg_id ASC LIMIT ?"
        params.append(int(limit))
        return [dict(r) for r in conn.execute(sql, params).fetchall()]


def update_outbound_message(msg_id: int, **fields) -> Optional[Dict[str, Any]]:
    allowed = {
        "final_text",
        "status",
        "approved_by",
        "approved_at",
        "sent_at",
        "zalo_msg_id",
        "error_detail",
        "zalo_chat_id",
        "attachment_path",
    }
    clean = {k: v for k, v in fields.items() if k in allowed and v is not None}
    if not clean:
        return get_outbound_message(msg_id)
    with get_db_connection() as conn:
        set_clause = ", ".join(f"{k} = ?" for k in clean)
        conn.execute(
            f"UPDATE outbound_message_queue SET {set_clause}, updated_at = CURRENT_TIMESTAMP WHERE msg_id = ?",
            list(clean.values()) + [int(msg_id)],
        )
    return get_outbound_message(msg_id)


def expire_stale_outbound_messages(now_iso: str) -> int:
    """Đánh dấu EXPIRED cho các tin chờ duyệt đã quá hạn để không bao giờ gửi tin lỗi thời."""
    with get_db_connection() as conn:
        cur = conn.execute("""
            UPDATE outbound_message_queue
            SET status = 'EXPIRED', updated_at = CURRENT_TIMESTAMP
            WHERE status = 'PENDING_APPROVAL'
              AND expires_at != ''
              AND expires_at < ?
        """, (now_iso,))
        return cur.rowcount


# Khởi tạo bảng ngay khi import module
init_database()
