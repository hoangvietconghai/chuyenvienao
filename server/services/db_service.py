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

        # 7. Bảng Phân đoạn Văn bản (Chunks) & Bảng ảo FTS5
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
            FOREIGN KEY (doc_id) REFERENCES so_van_ban(doc_id) ON DELETE CASCADE
        );
        """)
        cursor.execute("CREATE INDEX IF NOT EXISTS idx_chunks_doc_id ON van_ban_chunks(doc_id);")
        cursor.execute("CREATE INDEX IF NOT EXISTS idx_chunks_type ON van_ban_chunks(chunk_type);")

        # Bảng ảo FTS5 sử dụng unicode61 hỗ trợ tiếng Việt có dấu và ký hiệu văn bản "-/."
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
            last_active REAL NOT NULL,
            updated_at TEXT DEFAULT CURRENT_TIMESTAMP
        );
        """)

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
    """Cập nhật trạng thái nhiệm vụ (Hoàn thành / Đang thực hiện / v.v.)."""
    with get_db_connection() as conn:
        cursor = conn.cursor()
        completed_at = datetime.now().isoformat() if trang_thai == "Hoàn thành" else None
        cursor.execute("""
        UPDATE so_nhiem_vu
        SET trang_thai = ?,
            ket_qua_bao_cao = CASE WHEN ? != '' THEN ? ELSE ket_qua_bao_cao END,
            completed_at = COALESCE(?, completed_at)
        WHERE task_id = ?;
        """, (trang_thai, ket_qua, ket_qua, completed_at, task_id))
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


# ==============================================================================
# 5. CÁC HÀM CHO HYBRID RAG (CHUNKS & FTS5 BM25 SEARCH)
# ==============================================================================

def insert_chunk(
    doc_id: str,
    so_hieu_vb: str,
    trich_yeu: str,
    section_path: str,
    context_header: str,
    chunk_text: str,
    sub_doc_owner: str = "TAP_THE",
    chunk_type: str = "PROSE",
    embedding_blob: Optional[bytes] = None
) -> int:
    """Thêm một đoạn văn bản (chunk) vào bảng chunks và bảng ảo FTS5."""
    with get_db_connection() as conn:
        cursor = conn.cursor()
        cursor.execute("""
        INSERT INTO van_ban_chunks (
            doc_id, sub_doc_owner, section_path, chunk_type, context_header, chunk_text, embedding
        ) VALUES (?, ?, ?, ?, ?, ?, ?);
        """, (doc_id, sub_doc_owner, section_path, chunk_type, context_header, chunk_text, embedding_blob))
        chunk_id = cursor.lastrowid

        # Ghi vào bảng FTS5
        cursor.execute("""
        INSERT INTO van_ban_fts (
            chunk_id, doc_id, so_hieu_vb, trich_yeu, section_path, chunk_text
        ) VALUES (?, ?, ?, ?, ?, ?);
        """, (chunk_id, doc_id, so_hieu_vb, trich_yeu, section_path, chunk_text))

        return chunk_id


def search_fts_bm25(query: str, limit: int = 30) -> List[Dict[str, Any]]:
    """
    Tìm kiếm văn bản toàn văn bằng SQLite FTS5 BM25.
    Hỗ trợ tiếng Việt có dấu, tìm theo số hiệu hoặc nội dung.
    """
    with get_db_connection() as conn:
        cursor = conn.cursor()
        # Chuẩn hoá query FTS5: nếu có ký tự đặc biệt, bọc trong ngoặc kép
        safe_q = query.replace('"', '""').strip()
        if not safe_q:
            return []

        # Tách và làm sạch các từ khoá tìm kiếm
        clean_words = [re.sub(r'[^A-Za-z0-9À-Ỹà-ỹ\-\/\.]', '', w) for w in safe_q.split()]
        words = [w for w in clean_words if len(w) > 0]

        if not words:
            return []

        # Ghép query FTS5 linh hoạt:
        # 1. Nếu câu ngắn (<= 3 từ): Dùng AND để khớp chính xác
        # 2. Nếu câu dài (câu hỏi tự nhiên của cán bộ): Chuyển sang OR kết hợp prefix matching
        #    để không bị rớt kết quả chỉ vì 1-2 từ đệm/từ nối không xuất hiện trong tài liệu.
        if len(words) == 1:
            fts_query = f'"{words[0]}"*'
        elif len(words) <= 3:
            fts_query = " AND ".join(f'"{w}"' for w in words[:-1]) + f' AND "{words[-1]}"*'
        else:
            # Lọc bỏ các hư từ / từ đệm và từ rào đón thông thường để giữ lại từ khoá nội dung thực sự
            stopwords = {
                "của", "và", "các", "những", "này", "đó", "cho", "về", "trong",
                "được", "có", "là", "ai", "gì", "nào", "theo", "đối", "với",
                "từ", "đến", "tại", "khi", "đã", "sẽ", "cần", "phải", "nên",
                "như", "thì", "vào", "bị", "do", "lại", "hay", "hoặc", "mà", "nếu",
                "tôi", "biết", "xin", "hãy", "vui", "lòng", "đồng", "chí",
                "đảng", "uỷ", "ủy", "xã", "công", "hải", "tỉnh", "khánh", "hoà", "hòa",
                "văn", "bản", "ban", "hành", "số", "ngày", "tháng", "năm", "hiện"
            }
            meaningful_words = [w for w in words if w.lower() not in stopwords]
            target_words = meaningful_words if len(meaningful_words) >= 2 else words
            # Ưu tiên token chứa số hiệu hoặc dấu gạch nối/chéo lên đầu, bỏ trùng lặp giữ thứ tự
            seen_w = set()
            prioritized_codes = []
            normal_words = []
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
            fts_query = " OR ".join(f'"{w}"*' for w in ordered_words)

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
                c.embedding,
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
            """, (fts_query, limit))
            return [dict(row) for row in cursor.fetchall()]
        except Exception as e:
            logger.warning(f"Lỗi FTS5 MATCH với query '{fts_query}': {e}. Thử fallback LIKE...")
            cursor.execute("""
            SELECT 
                c.chunk_id, c.doc_id, vb.so_hieu_vb, vb.trich_yeu,
                c.section_path, c.chunk_text, 0.0 AS bm25_rank,
                c.context_header, c.sub_doc_owner, c.chunk_type,
                c.embedding,
                vb.nhom_vong_doi, vb.trang_thai_hieu_luc, vb.ngay_ban_hanh, vb.trong_so_tham_quyen
            FROM van_ban_chunks c
            JOIN so_van_ban vb ON c.doc_id = vb.doc_id
            WHERE (c.chunk_text LIKE ? OR vb.trich_yeu LIKE ? OR vb.so_hieu_vb LIKE ?)
              AND vb.trang_thai_hieu_luc NOT IN ('BI_THAY_THE', 'HET_HIEU_LUC', 'BI_BAI_BO')
            ORDER BY vb.trong_so_tham_quyen DESC
            LIMIT ?;
            """, (f"%{safe_q}%", f"%{safe_q}%", f"%{safe_q}%", limit))
            return [dict(row) for row in cursor.fetchall()]


def _strip_vn_accents(text: str) -> str:
    """Chuyển chuỗi tiếng Việt có dấu sang không dấu để hỗ trợ tìm kiếm linh hoạt."""
    import unicodedata
    if not text:
        return ""
    text = text.replace("đ", "d").replace("Đ", "D")
    nfkd = unicodedata.normalize("NFKD", text)
    return "".join(c for c in nfkd if not unicodedata.combining(c))


def search_vector_candidates(query_vec: List[float], limit: int = 25) -> List[Dict[str, Any]]:
    """
    Tìm kiếm ngữ nghĩa trực tiếp trên toàn bộ các chunk đã có Vector Embedding.
    Giúp bắt được các câu hỏi dùng từ đồng nghĩa hoặc diễn đạt tự nhiên mà FTS5 bỏ sót.
    """
    if not query_vec:
        return []
    from server.services import embedding_service

    with get_db_connection() as conn:
        cursor = conn.cursor()
        cursor.execute("""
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
            c.embedding,
            vb.nhom_vong_doi,
            vb.trang_thai_hieu_luc,
            vb.ngay_ban_hanh,
            vb.trong_so_tham_quyen
        FROM van_ban_chunks c
        JOIN so_van_ban vb ON c.doc_id = vb.doc_id
        WHERE c.embedding IS NOT NULL
          AND vb.trang_thai_hieu_luc NOT IN ('BI_THAY_THE', 'HET_HIEU_LUC', 'BI_BAI_BO');
        """)
        scored: List[Tuple[float, Dict[str, Any]]] = []
        for row in cursor.fetchall():
            d = dict(row)
            c_vec = embedding_service.unpack_embedding(d.get("embedding"))
            if not c_vec:
                continue
            sim = embedding_service.cosine_similarity(query_vec, c_vec)
            if sim > 0.25:
                d["vector_score"] = sim
                scored.append((sim, d))

        scored.sort(key=lambda x: x[0], reverse=True)
        return [item[1] for item in scored[:limit]]


def search_catalog_references(query: str, limit: int = 8) -> List[Dict[str, Any]]:
    """
    Tra cứu bổ trợ trực tiếp trên Sổ đăng ký văn bản (`so_van_ban`) theo trích yếu và số hiệu
    (hỗ trợ cả không dấu tiếng Việt) để không bỏ sót các Công văn/Báo cáo chưa cắt chunk.
    """
    if not query or not query.strip():
        return []

    stopwords = {
        "của", "và", "các", "những", "này", "đó", "cho", "về", "trong",
        "được", "có", "là", "ai", "gì", "nào", "theo", "đối", "với",
        "từ", "đến", "tại", "khi", "đã", "sẽ", "cần", "phải", "nên",
        "như", "thì", "vào", "bị", "do", "lại", "hay", "hoặc", "mà", "nếu",
        "tôi", "biết", "xin", "hãy", "vui", "lòng", "đồng", "chí",
        "đảng", "uỷ", "ủy", "xã", "công", "hải", "tỉnh", "khánh", "hoà", "hòa",
        "văn", "bản", "ban", "hành", "số", "ngày", "tháng", "năm", "hiện",
        "cua", "va", "cac", "nhung", "nay", "do", "cho", "ve", "trong",
        "duoc", "co", "la", "nao", "dang", "uy", "xa", "cong", "hai", "van", "ban", "hanh"
    }
    raw_tokens = [re.sub(r'[^A-Za-z0-9À-Ỹà-ỹ\-\/\.]', '', w) for w in query.split()]
    tokens = []
    for w in raw_tokens:
        wn = _strip_vn_accents(w).lower()
        if len(wn) >= 2 and wn not in stopwords and w.lower() not in stopwords:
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
        for row in cursor.fetchall():
            d = dict(row)
            so_key = (d.get("so_hieu_vb") or "").strip().upper()
            if not so_key or so_key in seen_so:
                continue
            haystack = _strip_vn_accents(f"{so_key} {d.get('trich_yeu') or ''}").lower()
            hits = sum(1 for t in set(tokens) if t in haystack)
            # Ưu tiên khớp số hiệu hoặc khớp >= 2 từ khoá đặc thù
            code_hits = sum(1 for t in set(tokens) if (any(ch.isdigit() for ch in t) or "-" in t) and t in haystack)
            score = hits + code_hits * 3
            if hits >= 2 or code_hits >= 1:
                seen_so.add(so_key)
                scored.append((score, d))

        scored.sort(key=lambda x: x[0], reverse=True)
        return [item[1] for item in scored[:limit]]


def lookup_by_so_hieu_patterns(patterns: List[str], limit: int = 4) -> List[Dict[str, Any]]:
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
            vb.trong_so_tham_quyen,
            c.section_path,
            c.chunk_text,
            c.context_header,
            c.sub_doc_owner,
            c.chunk_type,
            c.embedding,
            0.0 AS bm25_rank
        FROM so_van_ban vb
        JOIN van_ban_chunks c ON vb.doc_id = c.doc_id
        WHERE ({where_sql})
          AND vb.trang_thai_hieu_luc NOT IN ('BI_THAY_THE', 'HET_HIEU_LUC', 'BI_BAI_BO')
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


def save_chat_session_state(session_id: str, attachments: List[Dict[str, Any]], pending: Any = None, awaiting: Any = None) -> bool:
    """Lưu trữ bền vững danh sách tệp đính kèm và trạng thái phiên hội thoại vào SQLite WAL."""
    if not session_id:
        return False
    import time
    now = time.time()
    att_json = json.dumps(attachments or [], ensure_ascii=False)
    pending_json = json.dumps(pending, ensure_ascii=False) if pending else None
    awaiting_str = str(awaiting) if awaiting else None

    with get_db_connection() as conn:
        cursor = conn.cursor()
        cursor.execute("""
        INSERT OR REPLACE INTO phien_hoi_thoai_state (
            session_id, attachments_json, pending_json, awaiting, last_active, updated_at
        ) VALUES (?, ?, ?, ?, ?, datetime('now', 'localtime'));
        """, (session_id, att_json, pending_json, awaiting_str, now))
    return True


def get_chat_session_state(session_id: str) -> Optional[Dict[str, Any]]:
    """Đọc trạng thái phiên hội thoại và tệp đính kèm bền vững từ SQLite."""
    if not session_id:
        return None
    with get_db_connection() as conn:
        cursor = conn.cursor()
        cursor.execute("""
        SELECT session_id, attachments_json, pending_json, awaiting, last_active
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
            "last_active": row["last_active"],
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


# Khởi tạo bảng ngay khi import module
init_database()
