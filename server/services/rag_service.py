# -*- coding: utf-8 -*-
"""
server/services/rag_service.py
==============================
Hệ thống Hybrid RAG Hành chính (Multi-Vector Parent Retrieval + FTS5 Song ngữ + Đồ thị 2 chiều)
cho Văn phòng Đảng uỷ xã Công Hải, tỉnh Khánh Hoà:
1. Chốt chặn tài liệu MẬT (Secret Gatekeeper).
2. Quy chuẩn nạp thống nhất (Batch & Web UI Preview/Commit) theo `boc-tach-van-ban-rag`:
   - Lược bỏ tiêu ngữ/nơi nhận/chữ ký (bảo vệ Phụ lục) thành 1 dòng định danh pháp lý kèm Người ký.
   - Phân loại chuẩn 6 nhóm vòng đời (`CORE_DIRECTIVE`, `THEMATIC_CASE`, `TASK_ASSIGNMENT`,
     `ROUTINE_ADMIN`, `EPHEMERAL_EVENT`, `BI_THAY_THE`).
   - Kiến trúc 2 bề mặt tri thức: 100% lưu `so_van_ban` + kho `.md` sạch trong
     `references/Văn bản Đảng uỷ Ban hành 25-30/`; CHỈ nạp RAG vector nhóm `CORE_DIRECTIVE` & `THEMATIC_CASE`.
   - Giữ nguyên 1 văn bản = 1 bản toàn văn trong `van_ban_chunks` (hoặc 2 bản nếu > 20 trang)
     kèm Multi-Vector 3.072 chiều (`RETRIEVAL_DOCUMENT`) trong `van_ban_vectors`.
3. Truy xuất True Hybrid RAG (Multi-Vector NumPy Cache `RETRIEVAL_QUERY` + FTS5 Song ngữ + RRF + 1-Hop Citation Graph).
4. Kiểm soát ngân sách ngữ cảnh an toàn (~60.000 ký tự tổng, cắt thông minh siêu văn bản > 45.000 ký tự).
5. Cảnh báo hiệu lực `BI_THAY_THE` tự động khi tra cứu văn bản cũ và cơ chế Negative Rejection chống nhiễu.
"""

import hashlib
import re
from datetime import datetime
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

from scripts.doc_reader import extract_document_text
from server.config import BASE_DIR
from server.logger import get_logger
from server.services import db_service
from server.services.query_analyzer import (
    analyze_query,
    expand_party_query,
    normalize_vn_spelling,
    strip_vn_accents,
)

logger = get_logger("rag_service")

# Ngưỡng ngân sách ngữ cảnh an toàn (chống tràn context window khi failover DeepSeek/Ollama)
MAX_TOTAL_CONTEXT_CHARS = 60000
SUPER_DOC_CHAR_THRESHOLD = 45000
MAX_PARENT_CHUNK_CHARS = 36000  # ~20 trang chuẩn A4; vượt ngưỡng tách làm đúng 2 parent chunks
EMBEDDING_TIMEOUT_SECONDS = 10.0
NEGATIVE_REJECTION_VECTOR_THRESHOLD = 0.635

# 6 nhóm vòng đời chuẩn theo quy chuẩn `boc-tach-van-ban-rag`
VALID_LIFECYCLE_GROUPS = {
    "CORE_DIRECTIVE",
    "THEMATIC_CASE",
    "TASK_ASSIGNMENT",
    "ROUTINE_ADMIN",
    "EPHEMERAL_EVENT",
    "BI_THAY_THE",
}
RAG_ELIGIBLE_GROUPS = {"CORE_DIRECTIVE", "THEMATIC_CASE"}

# Cây 15 thư mục lưu trữ Markdown chuẩn tại `references/Văn bản Đảng uỷ Ban hành 25-30/`
MD_ARCHIVE_ROOT = BASE_DIR / "references" / "Văn bản Đảng uỷ Ban hành 25-30"
DOC_TYPE_FOLDERS = {
    "BC": "Báo cáo",
    "CT": "Chỉ thị",
    "CTr": "Chương trình",
    "CV": "Công văn",
    "ĐA": "Đề án",
    "HD": "Hướng dẫn",
    "KH": "Kế hoạch",
    "KL": "Kết luận",
    "NQ": "Nghị quyết",
    "PA": "Phương án",
    "QC": "Quy chế",
    "QĐi": "Quy định",
    "QĐ": "Quyết định",
    "TB": "Thông báo",
    "TTr": "Tờ trình",
}

DOC_TYPE_NAMES = {
    "CV": "Công văn", "BS": "Bản sao", "BC": "Báo cáo", "KH": "Kế hoạch",
    "TB": "Thông báo", "QĐ": "Quyết định", "CTr": "Chương trình", "TTr": "Tờ trình",
    "HD": "Hướng dẫn", "NQ": "Nghị quyết", "KL": "Kết luận", "QĐi": "Quy định",
    "QC": "Quy chế", "GM": "Giấy mời", "ĐA": "Đề án", "CT": "Chỉ thị",
    "GGT": "Giấy giới thiệu", "PA": "Phương án", "GNP": "Giấy nghỉ phép",
}

MAP_KEYWORDS_THE_LOAI = {
    "quyết định": ("QĐ", "Quyết định"),
    "công văn": ("CV", "Công văn"),
    "kế hoạch": ("KH", "Kế hoạch"),
    "nghị quyết": ("NQ", "Nghị quyết"),
    "báo cáo": ("BC", "Báo cáo"),
    "thông báo": ("TB", "Thông báo"),
    "chương trình": ("CTr", "Chương trình"),
    "tờ trình": ("TTr", "Tờ trình"),
    "hướng dẫn": ("HD", "Hướng dẫn"),
    "kết luận": ("KL", "Kết luận"),
    "quy định": ("QĐi", "Quy định"),
    "quy chế": ("QC", "Quy chế"),
    "đề án": ("ĐA", "Đề án"),
    "giấy mời": ("GM", "Giấy mời"),
    "chỉ thị": ("CT", "Chỉ thị"),
}


# ==============================================================================
# 1. QUẢN LÝ KHO & LÀM SẠCH DỮ LIỆU RAG
# ==============================================================================

def clear_rag_data() -> Dict[str, Any]:
    """Xoá sạch toàn bộ dữ liệu RAG trong SQLite DB để thực hiện lại từ đầu."""
    with db_service.get_db_connection() as conn:
        cursor = conn.cursor()
        cursor.execute("DELETE FROM van_ban_vectors;")
        cursor.execute("DELETE FROM van_ban_fts;")
        cursor.execute("DELETE FROM van_ban_fts_nodiacritic;")
        cursor.execute("DELETE FROM van_ban_chunks;")
        cursor.execute("DELETE FROM van_ban_lien_ket;")
        cursor.execute("DELETE FROM so_van_ban;")
        logger.info("Đã xoá sạch toàn bộ bảng dữ liệu RAG (bao gồm Multi-Vector và FTS5 song ngữ).")
    db_service.invalidate_vector_cache()
    return {"success": True, "message": "Đã xoá sạch toàn bộ dữ liệu trong kho RAG."}


def append_outgoing_document_to_master(
    so_hieu: str,
    trich_yeu: str,
    the_loai: str,
    nguoi_ky: str = "",
    ngay_ban_hanh: str = "",
    file_name: str = ""
) -> bool:
    """
    Tự động ghi nối 1 dòng mới vào tệp Excel Master `data/danh_muc_van_ban_di_master.xlsx`.
    Đảm bảo STT luôn được tăng tiến tự động và cập nhật ngày chốt số liệu.
    """
    try:
        import openpyxl
        from server.config import DATA_DIR
        master_path = DATA_DIR / "danh_muc_van_ban_di_master.xlsx"
        if not master_path.exists():
            return False

        wb = openpyxl.load_workbook(master_path)
        ws = wb.active

        current_max_stt = 0
        try:
            val_stt = ws.cell(10, 1).value
            current_max_stt = int(val_stt) if val_stt else (ws.max_row - 9)
        except Exception:
            current_max_stt = ws.max_row - 9

        new_stt = current_max_stt + 1
        ws.insert_rows(10)

        now_str = datetime.now().strftime("%d/%m/%Y 00:00:00")
        if ngay_ban_hanh and "-" in ngay_ban_hanh:
            parts = ngay_ban_hanh.split("-")
            if len(parts) == 3:
                now_str = f"{parts[2]}/{parts[1]}/{parts[0]} 00:00:00"

        ws.cell(10, 1, new_stt)
        ws.cell(10, 2, f"AUTO_{int(datetime.now().timestamp())}")
        ws.cell(10, 3, trich_yeu)
        ws.cell(10, 4, so_hieu)
        ws.cell(10, 5, "Thường")
        ws.cell(10, 6, "Thường")
        ws.cell(10, 7, "SỔ VĂN BẢN ĐI ĐẢNG UỶ NHIỆM KỲ 2025-2030")
        ws.cell(10, 8, the_loai)
        ws.cell(10, 9, nguoi_ky or "Vũ Thị Thuỳ Trang")
        ws.cell(10, 10, now_str)
        ws.cell(10, 11, file_name or f"{so_hieu}.pdf")

        ws["H7"] = f"Ngày chốt dữ liệu báo cáo: {datetime.now().strftime('%d/%m/%Y')}"

        wb.save(master_path)
        logger.info(f"✓ Đã tự động chèn văn bản '{so_hieu}' vào tệp Excel Master (STT mới: {new_stt})")
        return True
    except Exception as ex:
        logger.warning(f"Lỗi khi nối văn bản vào Excel Master: {ex}")
        return False


def get_rag_stats() -> Dict[str, Any]:
    """Lấy số liệu thống kê tổng thể của kho RAG (bao gồm Multi-Vector & FTS5 song ngữ)."""
    with db_service.get_db_connection() as conn:
        cursor = conn.cursor()
        total_docs = cursor.execute("SELECT COUNT(*) FROM so_van_ban;").fetchone()[0]
        total_chunks = cursor.execute("SELECT COUNT(*) FROM van_ban_chunks;").fetchone()[0]
        total_vectors = cursor.execute("SELECT COUNT(*) FROM van_ban_vectors;").fetchone()[0]
        fts_nodiacritic_count = cursor.execute("SELECT COUNT(*) FROM van_ban_fts_nodiacritic;").fetchone()[0]
        core_docs = cursor.execute("SELECT COUNT(*) FROM so_van_ban WHERE nhom_vong_doi = 'CORE_DIRECTIVE';").fetchone()[0]
        thematic_docs = cursor.execute("SELECT COUNT(*) FROM so_van_ban WHERE nhom_vong_doi = 'THEMATIC_CASE';").fetchone()[0]
        links_count = cursor.execute("SELECT COUNT(*) FROM van_ban_lien_ket;").fetchone()[0]
        replaced_docs = cursor.execute("SELECT COUNT(*) FROM so_van_ban WHERE trang_thai_hieu_luc = 'BI_THAY_THE';").fetchone()[0]

    return {
        "total_documents": total_docs,
        "total_docs": total_docs,
        "total_chunks": total_chunks,
        "total_vectors": total_vectors,
        "multivector_enabled": total_vectors > 0,
        "fts_nodiacritic_count": fts_nodiacritic_count,
        "core_directives": core_docs,
        "core_docs": core_docs,
        "thematic_cases": thematic_docs,
        "thematic_docs": thematic_docs,
        "replaced_docs": replaced_docs,
        "links_count": links_count,
    }


def list_rag_documents(
    limit: int = 1000,
    the_loai: Optional[str] = None,
    nam: Optional[int] = None,
    nhom_vong_doi: Optional[str] = None,
    co_quan: Optional[str] = None,
    search: Optional[str] = None,
) -> List[Dict[str, Any]]:
    """Liệt kê danh sách các văn bản đã nạp chính thức trong kho RAG với bộ lọc tuỳ chọn."""
    where_clauses = []
    params: List[Any] = []

    if the_loai and the_loai.strip():
        where_clauses.append("vb.the_loai_vb = ?")
        params.append(the_loai.strip())

    if nam and nam > 0:
        where_clauses.append("vb.nam_ban_hanh = ?")
        params.append(nam)

    if nhom_vong_doi and nhom_vong_doi.strip():
        where_clauses.append("vb.nhom_vong_doi = ?")
        params.append(nhom_vong_doi.strip())

    if co_quan and co_quan.strip():
        where_clauses.append("(vb.co_quan_ban_hanh LIKE ? OR vb.co_quan_ban_hanh_code LIKE ?)")
        params.extend([f"%{co_quan.strip()}%", f"%{co_quan.strip()}%"])

    if search and search.strip():
        kw = f"%{search.strip()}%"
        where_clauses.append("(vb.so_hieu_vb LIKE ? OR vb.trich_yeu LIKE ? OR vb.nguoi_ky LIKE ?)")
        params.extend([kw, kw, kw])

    where_sql = ("WHERE " + " AND ".join(where_clauses)) if where_clauses else ""

    sql = f"""
    SELECT 
        vb.doc_id,
        vb.so_hieu_vb,
        vb.the_loai_vb,
        vb.co_quan_ban_hanh,
        vb.co_quan_ban_hanh_code,
        vb.ngay_ban_hanh,
        vb.nam_ban_hanh,
        vb.trich_yeu,
        vb.nhom_vong_doi,
        vb.ma_chuyen_de,
        COALESCE(cd.ten_chuyen_de, vb.ma_chuyen_de) AS ten_chuyen_de,
        vb.trang_thai_hieu_luc,
        vb.file_path,
        COUNT(c.chunk_id) AS chunk_count
    FROM so_van_ban vb
    LEFT JOIN danh_muc_chuyen_de cd ON vb.ma_chuyen_de = cd.ma_chuyen_de
    LEFT JOIN van_ban_chunks c ON vb.doc_id = c.doc_id
    {where_sql}
    GROUP BY vb.doc_id
    ORDER BY vb.ngay_ban_hanh DESC, vb.created_at DESC
    """
    if limit and limit > 0:
        sql += " LIMIT ?"
        params.append(limit)

    with db_service.get_db_connection() as conn:
        cursor = conn.cursor()
        cursor.execute(sql, params)
        return [dict(row) for row in cursor.fetchall()]


def delete_document_from_rag(doc_id: str) -> bool:
    """Xoá một văn bản và toàn bộ chunks/vectors/FTS/links của nó khỏi kho RAG."""
    with db_service.get_db_connection() as conn:
        cursor = conn.cursor()
        cursor.execute("DELETE FROM van_ban_vectors WHERE doc_id = ?;", (doc_id,))
        cursor.execute("DELETE FROM van_ban_fts WHERE doc_id = ?;", (doc_id,))
        cursor.execute("DELETE FROM van_ban_fts_nodiacritic WHERE doc_id = ?;", (doc_id,))
        cursor.execute("DELETE FROM van_ban_chunks WHERE doc_id = ?;", (doc_id,))
        cursor.execute("DELETE FROM van_ban_lien_ket WHERE vb_nguon_doc_id = ?;", (doc_id,))
        cursor.execute("DELETE FROM so_van_ban WHERE doc_id = ?;", (doc_id,))
        deleted = cursor.rowcount > 0
        logger.info(f"Đã xoá văn bản {doc_id} khỏi kho RAG (deleted={deleted}).")
    if deleted:
        db_service.invalidate_vector_cache()
    return deleted


def get_document_detail(doc_id: str) -> Optional[Dict[str, Any]]:
    """Lấy thông tin chi tiết đầy đủ của một văn bản trong kho RAG (kèm chunks, vector count và links)."""
    with db_service.get_db_connection() as conn:
        cursor = conn.cursor()
        cursor.execute("""
        SELECT 
            vb.*,
            COALESCE(cd.ten_chuyen_de, vb.ma_chuyen_de) AS ten_chuyen_de
        FROM so_van_ban vb
        LEFT JOIN danh_muc_chuyen_de cd ON vb.ma_chuyen_de = cd.ma_chuyen_de
        WHERE vb.doc_id = ?;
        """, (doc_id,))
        doc_row = cursor.fetchone()
        if not doc_row:
            return None

        doc_dict = dict(doc_row)

        cursor.execute("""
        SELECT chunk_id, sub_doc_owner, section_path, chunk_type, context_header, chunk_text
        FROM van_ban_chunks
        WHERE doc_id = ?
        ORDER BY chunk_id ASC;
        """, (doc_id,))
        doc_dict["chunks"] = [dict(r) for r in cursor.fetchall()]

        cursor.execute("SELECT COUNT(*) FROM van_ban_vectors WHERE doc_id = ?;", (doc_id,))
        doc_dict["vector_count"] = cursor.fetchone()[0]

        cursor.execute("""
        SELECT link_id, vb_dich_so_hieu, loai_quan_he, ghi_chu_quan_he
        FROM van_ban_lien_ket
        WHERE vb_nguon_doc_id = ?;
        """, (doc_id,))
        doc_dict["citations"] = [dict(r) for r in cursor.fetchall()]

        return doc_dict


def update_document_metadata(doc_id: str, updates: Dict[str, Any]) -> Tuple[bool, str, Dict[str, Any]]:
    """
    Cập nhật siêu dữ liệu của văn bản đã có trong kho RAG (Update).
    Đồng bộ sang cả 2 bảng FTS5 (`van_ban_fts` & `van_ban_fts_nodiacritic`) và invalidate Vector Cache.
    """
    with db_service.get_db_connection() as conn:
        cursor = conn.cursor()
        cursor.execute("SELECT * FROM so_van_ban WHERE doc_id = ?;", (doc_id,))
        existing = cursor.fetchone()
        if not existing:
            return False, f"Không tìm thấy văn bản {doc_id} để cập nhật.", {}

        so_hieu = updates.get("so_hieu_vb", existing["so_hieu_vb"]).strip()
        ngay = updates.get("ngay_ban_hanh", existing["ngay_ban_hanh"])
        co_quan = updates.get("co_quan_ban_hanh", existing["co_quan_ban_hanh"])
        co_quan_code = updates.get("co_quan_ban_hanh_code", existing["co_quan_ban_hanh_code"])
        the_loai = updates.get("the_loai_vb", existing["the_loai_vb"])
        nhom_vong_doi = normalize_lifecycle_group(updates.get("nhom_vong_doi", existing["nhom_vong_doi"]))
        ma_chuyen_de = updates.get("ma_chuyen_de", existing["ma_chuyen_de"])
        trich_yeu = normalize_vn_spelling(updates.get("trich_yeu", existing["trich_yeu"]).strip())
        trang_thai = updates.get("trang_thai_hieu_luc", existing["trang_thai_hieu_luc"])
        thay_the_boi = updates.get("bi_thay_the_boi_so_hieu", existing["bi_thay_the_boi_so_hieu"])

        cursor.execute("""
        UPDATE so_van_ban
        SET so_hieu_vb = ?,
            ngay_ban_hanh = ?,
            co_quan_ban_hanh = ?,
            co_quan_ban_hanh_code = ?,
            the_loai_vb = ?,
            nhom_vong_doi = ?,
            ma_chuyen_de = ?,
            trich_yeu = ?,
            trang_thai_hieu_luc = ?,
            bi_thay_the_boi_so_hieu = ?
        WHERE doc_id = ?;
        """, (so_hieu, ngay, co_quan, co_quan_code, the_loai, nhom_vong_doi, ma_chuyen_de, trich_yeu, trang_thai, thay_the_boi, doc_id))

        # Đồng bộ sang cả 2 bảng FTS5
        cursor.execute("""
        UPDATE van_ban_fts
        SET so_hieu_vb = ?,
            trich_yeu = ?
        WHERE doc_id = ?;
        """, (so_hieu, trich_yeu, doc_id))

        cursor.execute("""
        UPDATE van_ban_fts_nodiacritic
        SET so_hieu_vb = ?,
            trich_yeu_nodiacritic = ?
        WHERE doc_id = ?;
        """, (so_hieu, strip_vn_accents(trich_yeu), doc_id))

        logger.info(f"Đã cập nhật siêu dữ liệu văn bản: {doc_id} - {so_hieu}")

    db_service.invalidate_vector_cache()
    updated_detail = get_document_detail(doc_id)
    return True, f"Cập nhật thông tin văn bản '{so_hieu}' thành công!", updated_detail or {}


# ==============================================================================
# 2. QUY CHUẨN PHÂN LOẠI 6 NHÓM, LÀM SẠCH VĂN BẢN & LƯU TRỮ MARKDOWN
# ==============================================================================

def normalize_lifecycle_group(raw_group: Optional[str]) -> str:
    """Đồng nhất taxonomy cũ sang đúng 6 nhóm vòng đời chuẩn của hệ thống."""
    g = (raw_group or "").strip().upper()
    legacy_map = {
        "LONG_TERM_DIRECTIVE": "CORE_DIRECTIVE",
        "ANNUAL_ASSESSMENT": "THEMATIC_CASE",
    }
    g = legacy_map.get(g, g)
    return g if g in VALID_LIFECYCLE_GROUPS else "THEMATIC_CASE"


def classify_document_lifecycle(the_loai_code: str, trich_yeu: str, full_text: str = "") -> str:
    """
    Phân loại văn bản vào đúng 6 nhóm vòng đời chuẩn theo quy chuẩn `boc-tach-van-ban-rag`:
    1. CORE_DIRECTIVE  : Nghị quyết, Quy chế, Quy định, Đề án, Chỉ thị, Phương án;
                         Chương trình hành động / toàn khoá / năm; QĐ ban hành quy chế / thành lập BCĐ;
                         Báo cáo tổng kết/sơ kết nghị quyết, chỉ thị, kết luận.
    2. THEMATIC_CASE   : Kế hoạch chuyên đề lớn; Kết luận BCH/BTV; Tờ trình chủ trương;
                         Hướng dẫn chuyên môn; Báo cáo chuyên đề / kiểm điểm năm / đoàn kiểm tra.
    3. TASK_ASSIGNMENT : Công văn giao việc, đôn đốc, triển khai thời vụ.
    4. ROUTINE_ADMIN   : Báo cáo tuần/tháng định kỳ; QĐ nâng lương/phụ cấp/kết nạp đảng viên lẻ;
                         Thông báo lịch trực, xếp loại chi bộ hàng tháng; CTr công tác tuần.
    5. EPHEMERAL_EVENT : Giấy mời (GM), Bản sao (BS), Giấy giới thiệu (GGT), Giấy nghỉ phép (GNP).
    6. BI_THAY_THE     : Đánh dấu khi văn bản đã bị văn bản mới hơn thay thế/bãi bỏ.
    """
    tl = (the_loai_code or "").strip()
    ty = normalize_vn_spelling(trich_yeu or "").lower()

    if tl in ("GM", "BS", "GGT", "GNP"):
        return "EPHEMERAL_EVENT"
    if any(k in ty for k in ("giấy mời", "mời dự", "mời họp", "thăm, chúc mừng", "chúc tết", "nghỉ phép")):
        return "EPHEMERAL_EVENT"

    if tl in ("NQ", "QC", "QĐi", "ĐA", "CT", "PA"):
        return "CORE_DIRECTIVE"

    if tl == "CTr":
        if any(k in ty for k in ("tuần ", "tuần thứ")):
            return "ROUTINE_ADMIN"
        if any(k in ty for k in ("hành động", "toàn khoá", "toàn khóa", "năm 202", "kiểm tra, giám sát")):
            return "CORE_DIRECTIVE"
        return "THEMATIC_CASE"

    if tl == "QĐ":
        if any(k in ty for k in ("quy chế", "quy định", "thành lập", "kiện toàn", "ban chỉ đạo", "phân công nhiệm vụ", "chức năng")):
            return "CORE_DIRECTIVE"
        if any(k in ty for k in ("nâng bậc lương", "nâng lương", "phụ cấp", "kết nạp đảng viên", "chính thức", "xếp loại", "khen thưởng", "trợ cấp", "hỗ trợ")):
            return "ROUTINE_ADMIN"
        return "THEMATIC_CASE"

    if tl == "BC":
        if any(k in ty for k in ("tổng kết", "sơ kết", "thực hiện nghị quyết", "thực hiện chỉ thị", "thực hiện kết luận")):
            return "CORE_DIRECTIVE"
        if any(k in ty for k in ("tuần ", "tháng ", "giao ban", "tình hình thực hiện nhiệm vụ tháng")):
            return "ROUTINE_ADMIN"
        return "THEMATIC_CASE"

    if tl == "CV":
        return "TASK_ASSIGNMENT"

    if tl == "TB":
        if any(k in ty for k in ("lịch trực", "phân công trực", "xếp loại chi bộ tháng", "nghỉ lễ")):
            return "ROUTINE_ADMIN"
        return "THEMATIC_CASE"

    if tl in ("KH", "KL", "TTr", "HD"):
        return "THEMATIC_CASE"

    return "THEMATIC_CASE"


def classify_thematic_domain(trich_yeu: str, full_text: str = "") -> str:
    """
    Tự động xác định chuyên đề công tác của văn bản.
    Quét qua danh mục chuyên đề trong CSDL để tính điểm khớp tốt nhất.
    """
    categories = db_service.get_all_chuyen_de()
    if not categories:
        return "VAN_PHONG_THI_DUA"

    trich_yeu_lower = normalize_vn_spelling(trich_yeu).lower()
    text_to_scan = f"{trich_yeu_lower} {normalize_vn_spelling(full_text[:3500]).lower()}"

    best_code = "VAN_PHONG_THI_DUA"
    max_score = 0

    for cat in categories:
        score = 0
        ten = cat["ten_chuyen_de"].lower()
        if ten in trich_yeu_lower:
            score += 25

        raw_kw = (cat.get("tu_khoa_nhan_dien") or "").split(",")
        keywords = [k.strip().lower() for k in raw_kw if k.strip()]

        for kw in keywords:
            if not kw:
                continue
            if kw in trich_yeu_lower:
                score += 15 if len(kw.split()) > 1 else 6
            elif kw in text_to_scan:
                score += 4 if len(kw.split()) > 1 else 2

        if score > max_score:
            max_score = score
            best_code = cat["ma_chuyen_de"]

    return best_code


def _format_ddmmyyyy(ngay_iso: str) -> str:
    """Chuyển ISO YYYY-MM-DD sang dd/mm/yyyy."""
    s = (ngay_iso or "").strip()
    if re.match(r"^\d{4}-\d{2}-\d{2}$", s):
        y, m, d = s.split("-")
        return f"{d}/{m}/{y}"
    return s


def _build_legal_header_line(
    the_loai: str,
    so_hieu: str,
    ngay_iso: str,
    co_quan: str,
    trich_yeu: str,
    nguoi_ky: str = "",
) -> str:
    """
    Tạo đúng 1 dòng định danh pháp lý đầu bài theo quy chuẩn `boc-tach-van-ban-rag`:
    `[Thể loại] số [Số hiệu] ngày [dd/mm/yyyy] của [Cơ quan] về "[Trích yếu]". Người ký: [Họ tên].`
    """
    ten_loai = DOC_TYPE_NAMES.get(the_loai, the_loai or "Văn bản")
    ngay_fmt = _format_ddmmyyyy(ngay_iso)
    cq = normalize_vn_spelling(co_quan or "Đảng uỷ xã Công Hải").strip()
    ty = normalize_vn_spelling(trich_yeu or "").strip().strip('"').strip("'")
    nk = normalize_vn_spelling(nguoi_ky or "Đảng uỷ xã Công Hải").strip()
    return f'{ten_loai} số {so_hieu} ngày {ngay_fmt} của {cq} về "{ty}". Người ký: {nk}.'


_HEADER_NOISE_PATTERNS = [
    re.compile(r'^\s*ĐẢNG\s+BỘ\s+TỈNH\s+KHÁNH\s+HO[ÀA]\s*$', re.IGNORECASE),
    re.compile(r'^\s*ĐẢNG\s+U[ỶY]\s+XÃ\s+CÔNG\s+HẢI\s*$', re.IGNORECASE),
    re.compile(r'^\s*ĐẢNG\s+CỘNG\s+SẢN\s+VIỆT\s+NAM\s*$', re.IGNORECASE),
    re.compile(r'^\s*CỘNG\s+HO[ÀA]\s+XÃ\s+HỘI\s+CHỦ\s+NGHĨA\s+VIỆT\s+NAM\s*$', re.IGNORECASE),
    re.compile(r'^\s*Độc\s+lập\s*[-–]\s*Tự\s+do\s*[-–]\s*Hạnh\s+phúc\s*$', re.IGNORECASE),
    re.compile(r'^\s*\*+\s*$'),
    re.compile(r'^\s*[-_=—–]{3,}\s*$'),
    re.compile(r'^\s*Số\s*[:\s]*\d+[a-zA-Z]?\s*[-–]\s*[A-Za-zÀ-Ỹà-ỹ/]+\s*$', re.IGNORECASE),
    re.compile(r'^\s*Công\s+Hải\s*,\s*ngày\s+\d+\s+tháng\s+\d+\s+năm\s+\d{4}\s*$', re.IGNORECASE),
    re.compile(r'^\s*(?:NGHỊ\s+QUYẾT|KẾ\s+HOẠCH|BÁO\s+CÁO|QUYẾT\s+ĐỊNH|THÔNG\s+BÁO|KẾT\s+LUẬN|CHƯƠNG\s+TRÌNH|TỜ\s+TRÌNH|HƯỚNG\s+DẪN|QUY\s+CHẾ|QUY\s+ĐỊNH|ĐỀ\s+ÁN|CHỈ\s+THỊ|PHƯƠNG\s+ÁN)\s*$', re.IGNORECASE),
]

_VNPT_TIMESTAMP_RE = re.compile(r'\b\d{2}[-/]\d{2}[-/]\d{4}\s+\d{2}:\d{2}:\d{2}(?:\+07:00)?\b')
_APPENDIX_PROTECT_RE = re.compile(
    r'^\s*(?:PHỤ\s+LỤC|BIỂU\s+(?:SỐ\s+)?[0-9IVX]+|QUY\s+CHẾ|DANH\s+SÁCH|BÁO\s+CÁO\s+KIỂM\s+ĐIỂM\s+CÁ\s+NHÂN|B\.\s+ĐỐI\s+VỚI\s+CÁ\s+NHÂN)\b',
    re.IGNORECASE,
)


def clean_party_document_text(
    full_text: str,
    so_hieu: str,
    the_loai: str,
    co_quan: str,
    ngay_iso: str,
    trich_yeu: str,
    nguoi_ky: str = "",
) -> str:
    """
    Chuẩn hoá toàn văn văn bản Đảng theo đúng quy chuẩn `boc-tach-van-ban-rag`:
    - Lược bỏ tiêu đề/tiêu ngữ lặp lại, số trang đứng lẻ, timestamp ký số VNPT.
    - Lược bỏ khối `Nơi nhận:` và khối chữ ký (NHƯNG bảo vệ tuyệt đối Phụ lục/Quy chế/Báo cáo cá nhân phía sau).
    - Đặt đúng 1 dòng định danh pháp lý chuẩn ở đầu bài.
    - Chuẩn hoá chính tả Khối Đảng (`oà`, `uỷ`, `uý`).
    """
    text_norm = normalize_vn_spelling(full_text or "")
    lines = text_norm.splitlines()

    cleaned_lines: List[str] = []
    in_noi_nhan = False
    header_zone = True

    for idx, raw_line in enumerate(lines):
        ln = re.sub(r'[ \t]{2,}', ' ', raw_line).strip()
        ln = _VNPT_TIMESTAMP_RE.sub("", ln).strip()

        if not ln:
            if cleaned_lines and cleaned_lines[-1] != "":
                cleaned_lines.append("")
            continue

        # Bỏ số trang đứng riêng lẻ
        if re.match(r'^(?:Trang\s+)?\d{1,3}$', ln, re.IGNORECASE):
            continue

        # Bảo vệ Phụ lục / Quy chế / Báo cáo cá nhân sau chữ ký -> thoát khỏi vùng Nơi nhận/Chữ ký ngay!
        if in_noi_nhan and _APPENDIX_PROTECT_RE.match(ln):
            in_noi_nhan = False

        # Phát hiện vùng Nơi nhận / Chữ ký cuối thân bài
        if re.match(r'^Nơi\s+nhận\s*:', ln, re.IGNORECASE):
            in_noi_nhan = True
            continue

        if in_noi_nhan:
            continue

        # Lọc tiêu ngữ/header khuôn mẫu trong 25 dòng đầu
        if header_zone and idx < 25:
            if any(pat.match(ln) for pat in _HEADER_NOISE_PATTERNS):
                continue
            if re.match(r'^(?:I\.|1\.|Căn\s+cứ|Thực\s+hiện|Điều\s+1|PHẦN\s+)', ln, re.IGNORECASE):
                header_zone = False

        # Bỏ các dòng thẩm quyền ký đứng lẻ nếu không ở trong Phụ lục
        if re.match(r'^(?:T/M\s+(?:BAN\s+THƯỜNG\s+VỤ|ĐẢNG\s+UỶ|BAN\s+CHỈ\s+ĐẠO)|T/L\s+BAN\s+THƯỜNG\s+VỤ|K/T\s+CHÁNH\s+VĂN\s+PHÒNG)\s*$', ln, re.IGNORECASE):
            in_noi_nhan = True
            continue

        cleaned_lines.append(ln)

    body = "\n".join(cleaned_lines).strip()
    body = re.sub(r'\n{3,}', '\n\n', body)

    header_line = _build_legal_header_line(the_loai, so_hieu, ngay_iso, co_quan, trich_yeu, nguoi_ky)
    if body.lower().startswith(header_line[:40].lower()):
        return body
    return f"{header_line}\n\n{body}" if body else header_line


def save_clean_markdown_archive(
    doc_id: str,
    so_hieu: str,
    the_loai: str,
    co_quan: str,
    co_quan_code: str,
    ngay_iso: str,
    nguoi_ky: str,
    trich_yeu: str,
    nhom_vong_doi: str,
    ma_chuyen_de: str,
    clean_text: str,
    so_chunks: int = 1,
    nguon_file: str = "",
) -> Optional[str]:
    """
    Lưu tệp `.md` sạch kèm YAML Frontmatter vào đúng cây 15 thư mục thể loại tại
    `references/Văn bản Đảng uỷ Ban hành 25-30/` với tên file chuẩn Windows-safe.
    """
    try:
        folder_name = DOC_TYPE_FOLDERS.get(the_loai, "Công văn")
        target_dir = MD_ARCHIVE_ROOT / folder_name
        target_dir.mkdir(parents=True, exist_ok=True)

        # Trích số 4 chữ số & năm
        m_num = re.match(r'^(\d+)([a-zA-Z]?)', so_hieu.strip())
        if m_num:
            num_pad = f"{int(m_num.group(1)):04d}{m_num.group(2)}"
        else:
            num_pad = "0000"
        nam = ngay_iso.split("-")[0] if "-" in ngay_iso else str(datetime.now().year)

        # Sanitize trích yếu chống lỗi Windows [Errno 22]
        safe_ty = re.sub(r'[\/\\:\*\?"<>\|\n\r]', ' ', normalize_vn_spelling(trich_yeu))
        safe_ty = re.sub(r'\s+', ' ', safe_ty).strip()[:60]
        cq_tag = "BCĐ" if "BCĐ" in so_hieu.upper() else ("ĐU" if co_quan_code in ("DU", "ĐU") else co_quan_code)
        filename = f"A32.65-{cq_tag}-{the_loai}-{num_pad}-{nam} {safe_ty}.md"
        filename = re.sub(r'[\/\\:\*\?"<>\|\n\r]', ' ', filename).strip()

        out_path = target_dir / filename
        ngay_fmt = _format_ddmmyyyy(ngay_iso)
        esc_ty = normalize_vn_spelling(trich_yeu).replace('"', '\\"')
        esc_nk = normalize_vn_spelling(nguoi_ky or "").replace('"', '\\"')

        md_content = (
            f"---\n"
            f'doc_id: "{doc_id}"\n'
            f'so_hieu: "{so_hieu}"\n'
            f'the_loai: "{the_loai}"\n'
            f'co_quan_ban_hanh: "{normalize_vn_spelling(co_quan)}"\n'
            f'ngay_ban_hanh: "{ngay_fmt}"\n'
            f'nguoi_ky: "{esc_nk}"\n'
            f'nhom_vong_doi: "{nhom_vong_doi}"\n'
            f'ma_chuyen_de: "{ma_chuyen_de}"\n'
            f'trang_thai_hieu_luc: "CON_HIEU_LUC"\n'
            f'so_chunks: {so_chunks}\n'
            f'nguon_file: "{nguon_file}"\n'
            f"---\n\n"
            f"{clean_text}\n"
        )
        out_path.write_text(md_content, encoding="utf-8")
        logger.info(f"✓ Đã lưu tệp Markdown sạch: {out_path}")
        return str(out_path)
    except Exception as ex:
        logger.warning(f"Không thể lưu tệp Markdown sạch cho {so_hieu}: {ex}")
        return None


def sync_outgoing_catalog_to_rag(catalog_path: Optional[str] = None) -> Dict[str, Any]:
    """
    Đồng bộ toàn bộ danh mục văn bản đi từ tệp Excel Master vào kho CSDL SQLite RAG:
    - Đồng nhất taxonomy chuẩn 6 nhóm (`CORE_DIRECTIVE`, `THEMATIC_CASE`, `TASK_ASSIGNMENT`,
      `ROUTINE_ADMIN`, `EPHEMERAL_EVENT`, `BI_THAY_THE` — không còn `LONG_TERM_DIRECTIVE` hay `ANNUAL_ASSESSMENT`).
    - Kiến trúc 2 bề mặt: 100% cập nhật `so_van_ban`; chỉ tạo chunk tóm tắt cho nhóm lõi nếu chưa có bản `.md` toàn văn.
    """
    try:
        import openpyxl
        from server.config import DATA_DIR

        target_path = Path(catalog_path) if catalog_path else (DATA_DIR / "danh_muc_van_ban_di_master.xlsx")
        if not target_path.exists():
            fallback = BASE_DIR / "references" / "Danh mục vị trí việc làm" / "Danh mục văn bản đi Đảng uỷ xã Công Hải (Toàn bộ 2025 - 11-11-2026).xlsx"
            if fallback.exists():
                target_path = fallback
            else:
                return {"success": False, "message": f"Không tìm thấy tệp danh mục: {target_path}", "total_synced": 0}

        wb = openpyxl.load_workbook(target_path, read_only=True)
        ws = wb.active

        map_the_loai = {
            "Công văn": "CV", "Báo cáo": "BC", "Kế hoạch": "KH", "Thông báo": "TB",
            "Quyết định": "QĐ", "Chương trình": "CTr", "Tờ trình": "TTr", "Hướng dẫn": "HD",
            "Nghị quyết": "NQ", "Kết luận": "KL", "Quy định": "QĐi", "Quy chế": "QC",
            "Giấy mời": "GM", "Đề án": "ĐA", "Chỉ thị": "CT", "Bản sao": "BS",
            "Giấy giới thiệu": "GGT", "Phương án": "PA", "Giấy nghỉ phép": "GNP",
        }

        total_scanned = 0
        total_synced = 0

        with db_service.get_db_connection() as conn:
            cursor = conn.cursor()

            # Tập số hiệu đã có bản toàn văn .md trong CSDL (không ghi đè bằng bản tóm tắt Excel)
            cursor.execute("SELECT DISTINCT UPPER(so_hieu_vb) FROM so_van_ban WHERE doc_id NOT LIKE 'VB-DI-%';")
            existing_fulltext_so = {r[0] for r in cursor.fetchall() if r[0]}

            for r in ws.iter_rows(min_row=10, values_only=True):
                if not r or not any(r):
                    continue

                stt = r[0] if len(r) > 0 and r[0] is not None else (total_scanned + 1)
                id_eoffice = str(r[1] or "").strip() if len(r) > 1 else ""
                trich_yeu = normalize_vn_spelling(str(r[2] or "").strip()) if len(r) > 2 else ""
                so_hieu = str(r[3] or "").strip().replace("\u00d0", "Đ") if len(r) > 3 else ""
                so_van_ban_col = str(r[6] or "SỔ VĂN BẢN ĐI ĐẢNG UỶ NHIỆM KỲ 2025-2030").strip() if len(r) > 6 else ""
                ten_the_loai = str(r[7] or "Công văn").strip() if len(r) > 7 else "Công văn"
                nguoi_ky = normalize_vn_spelling(str(r[8] or "").strip()) if len(r) > 8 else ""
                ngay_tao_raw = str(r[9] or "").strip() if len(r) > 9 else ""
                file_van_ban = str(r[10] or "").strip() if len(r) > 10 else ""

                if not so_hieu or not trich_yeu:
                    continue

                total_scanned += 1

                iso_date = "2026-01-01"
                nam_ban_hanh = 2026
                if ngay_tao_raw:
                    date_part = ngay_tao_raw.split()[0]
                    if "/" in date_part:
                        parts = date_part.split("/")
                        if len(parts) == 3:
                            try:
                                iso_date = f"{parts[2]}-{int(parts[1]):02d}-{int(parts[0]):02d}"
                                nam_ban_hanh = int(parts[2])
                            except Exception:
                                pass
                    elif "-" in date_part:
                        parts = date_part.split("-")
                        if len(parts) == 3:
                            try:
                                iso_date = date_part
                                nam_ban_hanh = int(parts[0])
                            except Exception:
                                pass

                the_loai_code = map_the_loai.get(ten_the_loai, "CV")

                if the_loai_code in ("NQ", "QC", "QĐi", "ĐA"):
                    trong_so = 100
                elif the_loai_code in ("CT", "CTr", "KH", "KL", "QĐ", "PA"):
                    trong_so = 80
                elif the_loai_code in ("BC", "TTr", "HD"):
                    trong_so = 60
                elif the_loai_code in ("CV", "TB", "GM"):
                    trong_so = 40
                else:
                    trong_so = 30

                if "/BCĐ" in so_hieu.upper():
                    co_quan_ban_hanh = "Ban Chỉ đạo 57 Đảng uỷ xã Công Hải"
                    co_quan_code = "BCD57"
                else:
                    co_quan_ban_hanh = "Đảng uỷ xã Công Hải"
                    co_quan_code = "DU"

                # Đồng nhất taxonomy chuẩn 6 nhóm (KHÔNG dùng LONG_TERM_DIRECTIVE / ANNUAL_ASSESSMENT)
                nhom_vong_doi = classify_document_lifecycle(the_loai_code, trich_yeu)
                ma_chuyen_de = classify_thematic_domain(trich_yeu)

                doc_id = f"VB-DI-{id_eoffice}" if id_eoffice else f"VB-DI-{stt}"
                file_hash = hashlib.sha256(f"CATALOG_{id_eoffice}_{so_hieu}_{stt}".encode("utf-8")).hexdigest()
                file_path = f"master_catalog:row_{stt}:{file_van_ban[:200]}"

                cursor.execute("""
                INSERT INTO so_van_ban (
                    doc_id, file_hash, ma_ho_so_eoffice, so_hieu_vb, loai_luong,
                    the_loai_vb, cap_ban_hanh, co_quan_ban_hanh, co_quan_ban_hanh_code,
                    ngay_ban_hanh, nam_ban_hanh, giai_doan_lich_su, trich_yeu,
                    nhom_vong_doi, trong_so_tham_quyen, ma_chuyen_de, trang_thai_hieu_luc,
                    nguoi_ky, file_path, created_at
                ) VALUES (?, ?, ?, ?, 'VAN_BAN_DI', ?, 'XA_CONG_HAI', ?, ?, ?, ?, 'SAU_SAP_NHAP', ?, ?, ?, ?, 'CON_HIEU_LUC', ?, ?, CURRENT_TIMESTAMP)
                ON CONFLICT(doc_id) DO UPDATE SET
                    so_hieu_vb=excluded.so_hieu_vb,
                    trich_yeu=excluded.trich_yeu,
                    the_loai_vb=excluded.the_loai_vb,
                    nhom_vong_doi=excluded.nhom_vong_doi,
                    ngay_ban_hanh=excluded.ngay_ban_hanh,
                    nam_ban_hanh=excluded.nam_ban_hanh,
                    nguoi_ky=excluded.nguoi_ky,
                    ma_chuyen_de=excluded.ma_chuyen_de;
                """, (
                    doc_id, file_hash, id_eoffice, so_hieu, the_loai_code,
                    co_quan_ban_hanh, co_quan_code, iso_date, nam_ban_hanh,
                    trich_yeu, nhom_vong_doi, trong_so, ma_chuyen_de,
                    nguoi_ky, file_path,
                ))

                # Bề mặt 2: Chỉ nạp chunk tóm tắt vào RAG nếu thuộc CORE_DIRECTIVE/THEMATIC_CASE và chưa có bản toàn văn
                if nhom_vong_doi in RAG_ELIGIBLE_GROUPS and so_hieu.upper() not in existing_fulltext_so:
                    cursor.execute("DELETE FROM van_ban_vectors WHERE doc_id = ?;", (doc_id,))
                    cursor.execute("DELETE FROM van_ban_chunks WHERE doc_id = ?;", (doc_id,))
                    cursor.execute("DELETE FROM van_ban_fts WHERE doc_id = ?;", (doc_id,))
                    cursor.execute("DELETE FROM van_ban_fts_nodiacritic WHERE doc_id = ?;", (doc_id,))

                    context_hdr = _build_legal_header_line(the_loai_code, so_hieu, iso_date, co_quan_ban_hanh, trich_yeu, nguoi_ky)
                    chunk_text = (
                        f"{context_hdr}\n"
                        f"- Số ký hiệu: {so_hieu}\n"
                        f"- Thể loại văn bản: {ten_the_loai} ({the_loai_code})\n"
                        f"- Ngày ban hành: {_format_ddmmyyyy(iso_date)}\n"
                        f"- Người ký: {nguoi_ky}\n"
                        f"- Cơ quan ban hành: {co_quan_ban_hanh}\n"
                        f"- Sổ văn bản: {so_van_ban_col}\n"
                        f"- Trích yếu nội dung: {trich_yeu}"
                    )

                    cursor.execute("""
                    INSERT INTO van_ban_chunks (
                        doc_id, sub_doc_owner, section_path, chunk_type, context_header, chunk_text
                    ) VALUES (?, 'TAP_THE', 'Thông tin định danh & Trích yếu', 'PROSE', ?, ?);
                    """, (doc_id, context_hdr, chunk_text))
                    chunk_id = cursor.lastrowid

                    cursor.execute("""
                    INSERT INTO van_ban_fts (
                        chunk_id, doc_id, so_hieu_vb, trich_yeu, section_path, chunk_text
                    ) VALUES (?, ?, ?, ?, 'Thông tin định danh & Trích yếu', ?);
                    """, (chunk_id, doc_id, so_hieu, trich_yeu, chunk_text))

                    cursor.execute("""
                    INSERT INTO van_ban_fts_nodiacritic (
                        chunk_id, doc_id, so_hieu_vb, trich_yeu_nodiacritic, section_path_nodiacritic, search_text_nodiacritic
                    ) VALUES (?, ?, ?, ?, 'Thong tin dinh danh & Trich yeu', ?);
                    """, (chunk_id, doc_id, so_hieu, strip_vn_accents(trich_yeu), strip_vn_accents(chunk_text)))

                total_synced += 1

        db_service.invalidate_vector_cache()
        logger.info(f"Đã đồng bộ {total_synced}/{total_scanned} văn bản đi từ Master Excel vào kho RAG.")
        return {
            "success": True,
            "message": f"Đã đồng bộ thành công {total_synced} văn bản đi vào kho RAG (đồng nhất 6 nhóm vòng đời).",
            "total_synced": total_synced,
            "file_source": str(target_path.name),
        }
    except Exception as ex:
        logger.error(f"Lỗi khi đồng bộ danh mục văn bản đi vào RAG: {ex}", exc_info=True)
        return {"success": False, "message": f"Lỗi đồng bộ: {str(ex)}", "total_synced": 0}


def preview_document_for_review(file_path: str) -> Tuple[bool, str, Dict[str, Any]]:
    """
    Bước 1 của quy trình có kiểm soát (Web UI Preview):
    Đọc tệp, chốt chặn độ MẬT, làm sạch tiêu ngữ/nơi nhận/chữ ký theo quy chuẩn `boc-tach-van-ban-rag`,
    phân loại 6 nhóm vòng đời, ước tính số Parent Chunk & Multi-Vector sub-windows,
    nhưng CHƯA LƯU VÀO CSDL để cán bộ kiểm duyệt.
    """
    abs_path = Path(file_path).resolve()
    if not abs_path.exists():
        return False, f"Không tìm thấy tệp: {file_path}", {}

    try:
        doc_data = extract_document_text(str(abs_path))

        if doc_data.get("is_secret"):
            logger.warning(f"Chốt chặn độ mật phát hiện: {abs_path.name}")
            return False, doc_data.get("secret_warning", "Tài liệu đóng dấu MẬT không được nạp vào hệ thống."), {}

        full_text = doc_data.get("text", "")
        if not full_text.strip():
            return False, "Văn bản không có nội dung chữ (có thể là file scan ảnh hoặc mờ).", {}

        meta = doc_data.get("metadata", {})
        fn_meta = doc_data.get("filename_metadata", {})

        so_hieu = meta.get("so_hieu") or fn_meta.get("so_hieu") or f"-{fn_meta.get('the_loai', 'VB')}/ĐU"
        so_hieu = re.sub(r"\s+", "", so_hieu).replace("\u00d0", "Đ")

        raw_date = meta.get("ngay_thang", "")
        iso_date = datetime.now().strftime("%Y-%m-%d")
        if raw_date:
            parts = raw_date.split("/")
            if len(parts) == 3:
                iso_date = f"{parts[2]}-{int(parts[1]):02d}-{int(parts[0]):02d}"

        co_quan_code = fn_meta.get("co_quan_code") or (
            "BCD57" if "/BCĐ" in so_hieu.upper()
            else ("DU" if "ĐU" in so_hieu.upper() else ("UBND" if "UBND" in so_hieu.upper() else "TU"))
        )
        co_quan_name = normalize_vn_spelling(
            meta.get("co_quan_ban_hanh")
            or (
                "Ban Chỉ đạo 57 Đảng uỷ xã Công Hải" if co_quan_code == "BCD57"
                else ("Ban Thường vụ Đảng uỷ xã Công Hải" if co_quan_code == "DU" else "Uỷ ban nhân dân xã")
            )
        )
        the_loai = fn_meta.get("the_loai") or (
            "NQ" if "-NQ" in so_hieu.upper()
            else ("KH" if "-KH" in so_hieu.upper()
                  else ("BC" if "-BC" in so_hieu.upper()
                        else ("QĐi" if "-QĐi" in so_hieu else ("QĐ" if "-QĐ" in so_hieu.upper() else "CV"))))
        )
        trich_yeu = normalize_vn_spelling(fn_meta.get("trich_yeu") or meta.get("trich_yeu") or abs_path.stem)
        nguoi_ky = normalize_vn_spelling(meta.get("nguoi_ky") or "")

        nhom_vong_doi = classify_document_lifecycle(the_loai, trich_yeu, full_text)
        detected_chuyen_de = classify_thematic_domain(trich_yeu, full_text)
        all_categories = db_service.get_all_chuyen_de()

        # Làm sạch văn bản theo quy chuẩn `boc-tach-van-ban-rag`
        cleaned_text = clean_party_document_text(
            full_text=full_text,
            so_hieu=so_hieu,
            the_loai=the_loai,
            co_quan=co_quan_name,
            ngay_iso=iso_date,
            trich_yeu=trich_yeu,
            nguoi_ky=nguoi_ky,
        )

        # Bóc tách thử các căn cứ liên kết
        citations = []
        can_cu_matches = re.findall(
            r'(?:Căn\s+cứ|Thực\s+hiện)\s+([^\n\r;]+?(?:số\s+)?([0-9]+[A-Za-z0-9\-\/]*(?:NQ|KH|QĐ|TB|KL|CT|CTr|CV|ĐA|QC|QĐi)[A-Za-z0-9\-\/]*)[^\n\r;]*)',
            full_text[:4000], re.IGNORECASE
        )
        seen_cits = set()
        for full_phrase, matched_so in can_cu_matches:
            matched_so = matched_so.strip().replace("\u00d0", "Đ")
            if matched_so and matched_so != so_hieu and matched_so.upper() not in seen_cits:
                seen_cits.add(matched_so.upper())
                citations.append({
                    "vb_dich_so_hieu": matched_so,
                    "loai_quan_he": "THUC_HIEN_CHI_DAO" if "thực hiện" in full_phrase.lower() else "CAN_CU_PHAP_LY",
                    "ghi_chu": normalize_vn_spelling(full_phrase[:150]),
                })

        # Tạo Parent chunks chuẩn (1 chunk <= 20 trang, 2 chunks > 20 trang) + ước tính Multi-Vector
        preview_chunks = generate_chunks_preview(
            so_hieu=so_hieu,
            trich_yeu=trich_yeu,
            co_quan=co_quan_name,
            ngay_iso=iso_date,
            full_text=cleaned_text,
            the_loai=the_loai,
            nguoi_ky=nguoi_ky,
        )
        estimated_vectors = sum(
            len(db_service.split_text_for_multivector(ch["chunk_text"], ch["context_header"]))
            for ch in preview_chunks
        ) if nhom_vong_doi in RAG_ELIGIBLE_GROUPS else 0

        preview_payload = {
            "file_path": str(abs_path),
            "file_name": abs_path.name,
            "file_size_kb": round(abs_path.stat().st_size / 1024, 1),
            "so_hieu_vb": so_hieu,
            "ngay_ban_hanh": iso_date,
            "co_quan_ban_hanh": co_quan_name,
            "co_quan_ban_hanh_code": co_quan_code,
            "the_loai_vb": the_loai,
            "nguoi_ky": nguoi_ky,
            "nhom_vong_doi": nhom_vong_doi,
            "rag_eligible": nhom_vong_doi in RAG_ELIGIBLE_GROUPS,
            "ma_chuyen_de": detected_chuyen_de,
            "thematic_categories": all_categories,
            "trich_yeu": trich_yeu,
            "thay_the_so_hieu": "",
            "estimated_chunks": len(preview_chunks),
            "estimated_vectors": estimated_vectors,
            "preview_chunks": preview_chunks[:2],
            "citations": citations,
            "full_text": cleaned_text,
        }

        thay_the_match = re.search(
            r'(?:thay\s+thế|bãi\s+bỏ)\s+(?:quyết\s+định|thông\s+báo|kế\s+hoạch|chương\s+trình|quy\s+chế)?\s*số\s*([0-9A-Za-zÀ-Ỹà-ỹ\-\/]+)',
            full_text[:3000], re.IGNORECASE,
        )
        if thay_the_match:
            preview_payload["thay_the_so_hieu"] = thay_the_match.group(1).strip()

        return True, "Trích xuất xem trước thành công (chuẩn hoá theo quy chuẩn RAG). Chờ cán bộ kiểm duyệt.", preview_payload

    except Exception as ex:
        logger.error(f"Lỗi xem trước văn bản: {ex}", exc_info=True)
        return False, f"Lỗi phân tích văn bản: {str(ex)}", {}


def generate_chunks_preview(
    so_hieu: str,
    trich_yeu: str,
    co_quan: str,
    ngay_iso: str,
    full_text: str,
    the_loai: str = "VB",
    nguoi_ky: str = "",
) -> List[Dict[str, Any]]:
    """
    Sinh Parent Chunks theo quy chuẩn bất biến `boc-tach-van-ban-rag`:
    - Văn bản <= 20 trang (~36.000 ký tự): GIỮ NGUYÊN 1 văn bản = 1 bản toàn văn (`chunk_text`)
      để AI đọc không mất ngữ cảnh.
    - Văn bản > 20 trang: Chia làm ĐÚNG 2 Parent Chunks tại ranh giới tự nhiên gần giữa văn bản nhất
      (Phần La Mã / Phụ lục / Báo cáo cá nhân), tuyệt đối không cắt ngang bảng biểu.
    """
    text_clean = (full_text or "").strip()
    if not text_clean:
        return []

    base_header = _build_legal_header_line(the_loai, so_hieu, ngay_iso, co_quan, trich_yeu, nguoi_ky)
    if not text_clean.lower().startswith(base_header[:35].lower()):
        text_with_hdr = f"{base_header}\n\n{text_clean}"
    else:
        text_with_hdr = text_clean

    # Ngưỡng <= 20 trang: đúng 1 parent chunk toàn văn
    if len(text_with_hdr) <= MAX_PARENT_CHUNK_CHARS:
        return [{
            "sub_doc_owner": "TAP_THE",
            "section_path": "Toàn văn",
            "chunk_type": "PROSE",
            "context_header": base_header,
            "chunk_text": text_with_hdr,
        }]

    # Văn bản > 20 trang: tìm điểm cắt tự nhiên gần trung điểm nhất (không cắt giữa dòng bảng Markdown)
    lines = text_with_hdr.splitlines()
    mid_char = len(text_with_hdr) // 2
    best_split_line = len(lines) // 2
    best_score = -10**9

    cum_chars = 0
    for idx, ln in enumerate(lines):
        cum_chars += len(ln) + 1
        if idx < 5 or idx > len(lines) - 5:
            continue
        # Không cắt giữa bảng Markdown
        if ln.strip().startswith("|") or (idx > 0 and lines[idx - 1].strip().startswith("|")):
            continue
        dist_penalty = abs(cum_chars - mid_char) / max(1, mid_char)
        is_heading = bool(db_service._SECTION_BOUNDARY_RE.match(ln.strip()))
        bonus = 1.0 if is_heading else (0.3 if not ln.strip() else 0.0)
        score = bonus - dist_penalty
        if score > best_score:
            best_score = score
            best_split_line = idx

    part1_body = "\n".join(lines[:best_split_line]).strip()
    part2_raw = "\n".join(lines[best_split_line:]).strip()
    part2_first_heading = lines[best_split_line].strip()[:80] if best_split_line < len(lines) else "Tiếp theo"
    part2_hdr = f"{base_header} (Phần 2/2 - Tiếp theo: {part2_first_heading})"
    part2_body = f"{part2_hdr}\n\n{part2_raw}"

    return [
        {
            "sub_doc_owner": "TAP_THE",
            "section_path": "Phần 1/2",
            "chunk_type": "PROSE",
            "context_header": f"{base_header} (Phần 1/2)",
            "chunk_text": part1_body,
        },
        {
            "sub_doc_owner": "TAP_THE",
            "section_path": f"Phần 2/2 - {part2_first_heading}",
            "chunk_type": "PROSE",
            "context_header": part2_hdr,
            "chunk_text": part2_body,
        },
    ]


def commit_reviewed_document(reviewed: Dict[str, Any]) -> Tuple[bool, str, Dict[str, Any]]:
    """
    Bước 2 của quy trình có kiểm soát (Web UI Commit — hợp nhất hoàn toàn quy chuẩn `boc-tach-van-ban-rag`):
    1. Chuẩn hoá văn bản (lược tiêu ngữ/nơi nhận/chữ ký, 1 dòng định danh đầu bài, chính tả Khối Đảng).
    2. Phân loại đúng 6 nhóm vòng đời và lưu tệp `.md` sạch vào `references/Văn bản Đảng uỷ Ban hành 25-30/`.
    3. Lưu 100% metadata vào `so_van_ban` và đồ thị `van_ban_lien_ket`.
    4. Chỉ nạp vào kho RAG (`van_ban_chunks` toàn văn + `van_ban_fts` + `van_ban_fts_nodiacritic`
       + Multi-Vector 3.072 chiều `RETRIEVAL_DOCUMENT` vào `van_ban_vectors`) đối với `CORE_DIRECTIVE` & `THEMATIC_CASE`.
    """
    try:
        file_path = reviewed.get("file_path", "")
        so_hieu = reviewed.get("so_hieu_vb", "").strip().replace("\u00d0", "Đ")
        ngay_ban_hanh = reviewed.get("ngay_ban_hanh", datetime.now().strftime("%Y-%m-%d"))
        co_quan_code = reviewed.get("co_quan_ban_hanh_code", "DU")
        co_quan_name = normalize_vn_spelling(reviewed.get("co_quan_ban_hanh", "Đảng uỷ xã Công Hải"))
        the_loai = reviewed.get("the_loai_vb", "CV")
        nhom_vong_doi = normalize_lifecycle_group(reviewed.get("nhom_vong_doi", "THEMATIC_CASE"))
        trich_yeu = normalize_vn_spelling(reviewed.get("trich_yeu", "").strip())
        nguoi_ky = normalize_vn_spelling(reviewed.get("nguoi_ky", "").strip())
        full_text = reviewed.get("full_text", "")
        if not full_text and file_path and Path(file_path).exists():
            doc_data = extract_document_text(str(file_path))
            if doc_data.get("is_secret"):
                return False, doc_data.get("secret_warning", "Tài liệu MẬT không được nạp vào hệ thống."), {}
            full_text = doc_data.get("text", "")
        thay_the_so_hieu = reviewed.get("thay_the_so_hieu", "").strip()

        if not so_hieu or not trich_yeu:
            return False, "Thiếu số hiệu văn bản hoặc trích yếu nội dung.", {}

        # Làm sạch toàn văn theo đúng quy chuẩn `boc-tach-van-ban-rag`
        cleaned_text = clean_party_document_text(
            full_text=full_text,
            so_hieu=so_hieu,
            the_loai=the_loai,
            co_quan=co_quan_name,
            ngay_iso=ngay_ban_hanh,
            trich_yeu=trich_yeu,
            nguoi_ky=nguoi_ky,
        )

        # Tính toán trọng số thẩm quyền
        trong_so = 60
        if the_loai in ("NQ", "QC", "QĐi", "ĐA"):
            trong_so = 100
        elif the_loai in ("CTr", "KH", "KL", "CT", "QĐ", "PA"):
            trong_so = 80
        elif the_loai in ("CV", "TB"):
            trong_so = 40

        if file_path and Path(file_path).exists():
            with open(file_path, "rb") as f:
                file_hash = hashlib.sha256(f.read()).hexdigest()
        else:
            file_hash = hashlib.sha256(f"{so_hieu}_{ngay_ban_hanh}_{trich_yeu}".encode("utf-8")).hexdigest()

        ma_chuyen_de = reviewed.get("ma_chuyen_de") or classify_thematic_domain(trich_yeu, cleaned_text)

        # Tạo Parent chunks (1 hoặc 2 chunks)
        chunks = generate_chunks_preview(
            so_hieu=so_hieu,
            trich_yeu=trich_yeu,
            co_quan=co_quan_name,
            ngay_iso=ngay_ban_hanh,
            full_text=cleaned_text,
            the_loai=the_loai,
            nguoi_ky=nguoi_ky,
        )

        doc_id_preview = db_service.make_canonical_doc_key(so_hieu, ngay_ban_hanh, co_quan_code)
        md_saved_path = save_clean_markdown_archive(
            doc_id=doc_id_preview,
            so_hieu=so_hieu,
            the_loai=the_loai,
            co_quan=co_quan_name,
            co_quan_code=co_quan_code,
            ngay_iso=ngay_ban_hanh,
            nguoi_ky=nguoi_ky,
            trich_yeu=trich_yeu,
            nhom_vong_doi=nhom_vong_doi,
            ma_chuyen_de=ma_chuyen_de,
            clean_text=cleaned_text,
            so_chunks=len(chunks) if nhom_vong_doi in RAG_ELIGIBLE_GROUPS else 0,
            nguon_file=Path(file_path).name if file_path else "",
        )

        # Bề mặt 1: Lưu 100% văn bản vào so_van_ban
        doc_record = {
            "doc_id": doc_id_preview,
            "file_path": md_saved_path or file_path,
            "file_hash": file_hash,
            "so_hieu_vb": so_hieu,
            "loai_luong": "VAN_BAN_DEN" if "van_ban_den" in (file_path or "") else "VAN_BAN_DI",
            "the_loai_vb": the_loai,
            "cap_ban_hanh": "XA_CONG_HAI" if co_quan_code in ("DU", "ĐU", "UBND", "BCD57") else "TINH_KHANH_HOA",
            "co_quan_ban_hanh": co_quan_name,
            "co_quan_ban_hanh_code": co_quan_code,
            "ngay_ban_hanh": ngay_ban_hanh,
            "trich_yeu": trich_yeu,
            "nhom_vong_doi": nhom_vong_doi,
            "trong_so_tham_quyen": trong_so,
            "ma_chuyen_de": ma_chuyen_de,
            "nguoi_ky": nguoi_ky,
            "thay_the_so_hieu": thay_the_so_hieu,
        }
        doc_id = db_service.add_or_update_document(doc_record)

        # Lưu liên kết căn cứ đã duyệt
        citations = reviewed.get("citations", [])
        for c in citations:
            matched_so = c.get("vb_dich_so_hieu", "").strip()
            if matched_so and matched_so != so_hieu:
                db_service.add_document_link(
                    doc_id, so_hieu, matched_so,
                    c.get("loai_quan_he", "CAN_CU_PHAP_LY"),
                    c.get("ghi_chu", ""),
                )

        # Xoá chunks/vectors/FTS cũ của doc_id này nếu đang nạp lại
        with db_service.get_db_connection() as conn:
            cur = conn.cursor()
            cur.execute("DELETE FROM van_ban_vectors WHERE doc_id = ?;", (doc_id,))
            cur.execute("DELETE FROM van_ban_fts WHERE doc_id = ?;", (doc_id,))
            cur.execute("DELETE FROM van_ban_fts_nodiacritic WHERE doc_id = ?;", (doc_id,))
            cur.execute("DELETE FROM van_ban_chunks WHERE doc_id = ?;", (doc_id,))

        saved_chunks = 0
        saved_vectors = 0

        # Bề mặt 2: CHỈ nạp kho RAG vector đối với CORE_DIRECTIVE và THEMATIC_CASE
        if nhom_vong_doi in RAG_ELIGIBLE_GROUPS:
            from server.services import embedding_service

            for ch in chunks:
                # Băm sub-window tìm kiếm phủ kín 100% độ dài Parent chunk
                sub_windows = db_service.split_text_for_multivector(
                    chunk_text=ch["chunk_text"],
                    context_header=ch["context_header"],
                    max_chars=4500,
                )
                sub_texts = [w["text"] for w in sub_windows]
                sub_titles = [f"{so_hieu} - {w['section_label']}" for w in sub_windows]

                if len(sub_texts) > 1:
                    emb_results = embedding_service.get_embeddings_batch(
                        texts=sub_texts,
                        timeout=30.0,
                        task_type=embedding_service.TASK_TYPE_DOCUMENT,
                        titles=sub_titles,
                        allow_ollama_fallback=True,
                    )
                elif len(sub_texts) == 1:
                    emb_results = [
                        embedding_service.get_embedding_with_meta(
                            text=sub_texts[0],
                            timeout=EMBEDDING_TIMEOUT_SECONDS,
                            task_type=embedding_service.TASK_TYPE_DOCUMENT,
                            title=sub_titles[0],
                            allow_ollama_fallback=True,
                        )
                    ]
                else:
                    emb_results = []

                sub_vector_records: List[Dict[str, Any]] = []
                primary_blob = None
                primary_model = "gemini-embedding-001"
                primary_dim = 3072

                for w, (blob, model_name, dim) in zip(sub_windows, emb_results):
                    if blob:
                        if primary_blob is None:
                            primary_blob = blob
                            primary_model = model_name or primary_model
                            primary_dim = dim or primary_dim
                        sub_vector_records.append({
                            "sub_index": w["sub_index"],
                            "section_label": w["section_label"],
                            "embedding": blob,
                            "embedding_dim": dim,
                            "embedding_model": model_name,
                        })

                db_service.insert_chunk(
                    doc_id=doc_id,
                    so_hieu_vb=so_hieu,
                    trich_yeu=trich_yeu,
                    section_path=ch["section_path"],
                    context_header=ch["context_header"],
                    chunk_text=ch["chunk_text"],
                    sub_doc_owner=ch["sub_doc_owner"],
                    chunk_type=ch["chunk_type"],
                    embedding_blob=primary_blob,
                    embedding_dim=primary_dim,
                    embedding_model=primary_model,
                    sub_vectors=sub_vector_records,
                )
                saved_chunks += 1
                saved_vectors += len(sub_vector_records)
        else:
            db_service.invalidate_vector_cache()

        logger.info(
            f"Cán bộ đã duyệt và nạp văn bản chính thức: {so_hieu} "
            f"(Doc ID: {doc_id}, nhóm={nhom_vong_doi}, {saved_chunks} parent chunks, {saved_vectors} sub-vectors)"
        )

        # Tự động nối dòng vào Excel Master nếu là văn bản đi của xã
        if "VAN_BAN_DI" in doc_record.get("loai_luong", "") or "ĐU" in so_hieu.upper():
            try:
                append_outgoing_document_to_master(
                    so_hieu=so_hieu,
                    trich_yeu=trich_yeu,
                    the_loai=the_loai,
                    nguoi_ky=nguoi_ky,
                    ngay_ban_hanh=ngay_ban_hanh,
                    file_name=Path(file_path).name if file_path else "",
                )
            except Exception as ex_excel:
                logger.warning(f"Lỗi khi nối vào file Excel Master: {ex_excel}")

        return True, (
            f"Đã phê duyệt và nạp thành công văn bản {so_hieu} "
            f"(Nhóm {nhom_vong_doi}: {saved_chunks} bản toàn văn, {saved_vectors} sub-vector 3.072 chiều)."
        ), {
            "doc_id": doc_id,
            "so_hieu": so_hieu,
            "nhom_vong_doi": nhom_vong_doi,
            "chunks": saved_chunks,
            "vectors": saved_vectors,
            "markdown_path": md_saved_path,
        }

    except Exception as ex:
        logger.error(f"Lỗi khi phê duyệt văn bản: {ex}", exc_info=True)
        return False, f"Lỗi nạp văn bản: {str(ex)}", {}


# ==============================================================================
# 3. KIỂM SOÁT NGÂN SÁCH NGỮ CẢNH AN TOÀN CHO SIÊU VĂN BẢN (> 45.000 KÝ TỰ)
# ==============================================================================

def _extract_focused_super_doc(
    full_text: str,
    max_chars: int,
    query: str = "",
    matched_section_label: str = "",
    matched_sub_index: Optional[int] = None,
) -> str:
    """
    Khi một văn bản quá dài (> 45.000 ký tự hoặc làm tổng ngữ cảnh vượt ~60.000 ký tự),
    ưu tiên giữ trọn:
    1. Phần đầu văn bản (~40% ngân sách slot): dòng định danh, căn cứ, mục tiêu chung.
    2. Đoạn trúng đích liền kề (~60% ngân sách slot): quanh `matched_sub_index` / `matched_section_label`
       hoặc vị trí mật độ từ khoá câu hỏi cao nhất.
    Đảm bảo AI đọc đầy đủ cả khung văn bản lẫn chi tiết trúng đích mà không tràn context model failover.
    """
    if len(full_text) <= max_chars:
        return full_text

    head_budget = max(2500, int(max_chars * 0.40))
    focus_budget = max(2500, max_chars - head_budget - 120)

    # Cắt đầu văn bản tại ranh giới dòng đẹp
    head_cut = full_text.rfind("\n", 0, head_budget)
    if head_cut < head_budget * 0.6:
        head_cut = head_budget
    head_part = full_text[:head_cut].rstrip()

    # Tìm tâm đoạn trúng đích (sau head_cut)
    anchor_pos = -1
    if matched_section_label and matched_section_label not in ("Toàn văn", "Phần mở đầu"):
        # Bỏ hậu tố "(Phần N)" nếu có
        clean_lbl = re.sub(r'\s*\(Phần\s+\d+\)\s*$', '', matched_section_label).strip()
        if clean_lbl:
            pos = full_text.lower().find(clean_lbl.lower(), head_cut)
            if pos != -1:
                anchor_pos = pos

    if anchor_pos == -1 and matched_sub_index and matched_sub_index > 0:
        est_pos = matched_sub_index * 4200
        if est_pos >= head_cut and est_pos < len(full_text):
            anchor_pos = est_pos

    if anchor_pos == -1 and query:
        # Tìm vị trí khớp từ khoá có mật độ cao nhất trong phần sau của văn bản
        q_tokens = [
            strip_vn_accents(t).lower()
            for t in re.findall(r'[A-Za-z0-9À-Ỹà-ỹ\-\/]+', expand_party_query(query)["expanded_query"])
            if len(t) >= 3 and strip_vn_accents(t).lower() not in db_service._FTS_STOPWORDS
        ]
        if q_tokens:
            tail_nd = strip_vn_accents(full_text[head_cut:]).lower()
            best_hits = 0
            best_offset = 0
            step = 1200
            for off in range(0, max(1, len(tail_nd) - focus_budget + 1), step):
                win = tail_nd[off:off + focus_budget]
                hits = sum(1 for tk in set(q_tokens) if tk in win)
                if hits > best_hits:
                    best_hits = hits
                    best_offset = off
            if best_hits > 0:
                anchor_pos = head_cut + best_offset

    if anchor_pos == -1:
        # Fallback: giữ phần đuôi (thường chứa kiến nghị / tổ chức thực hiện / phụ lục)
        anchor_pos = max(head_cut, len(full_text) - focus_budget)

    start_pos = max(head_cut, anchor_pos - 600)
    end_pos = min(len(full_text), start_pos + focus_budget)
    if end_pos - start_pos < focus_budget and start_pos > head_cut:
        start_pos = max(head_cut, end_pos - focus_budget)

    # Căn lề dòng gọn
    nl_start = full_text.find("\n", start_pos)
    if nl_start != -1 and nl_start - start_pos < 200:
        start_pos = nl_start + 1

    focus_part = full_text[start_pos:end_pos].strip()
    if not focus_part:
        return head_part

    omitted_before = start_pos - head_cut
    omitted_after = len(full_text) - end_pos
    parts = [head_part]
    if omitted_before > 200:
        parts.append(f"\n[... lược bớt ~{omitted_before:,} ký tự phần giữa để đảm bảo ngân sách ngữ cảnh; chuyển tới đoạn trúng đích ...]\n")
    parts.append(focus_part)
    if omitted_after > 200:
        parts.append(f"\n[... còn tiếp ~{omitted_after:,} ký tự ở cuối văn bản gốc ...]")
    return "\n".join(parts)


def apply_context_budget(
    slots: List[Dict[str, Any]],
    query: str = "",
    total_budget: int = MAX_TOTAL_CONTEXT_CHARS,
    super_doc_threshold: int = SUPER_DOC_CHAR_THRESHOLD,
) -> List[Dict[str, Any]]:
    """
    Kiểm soát ngân sách ngữ cảnh an toàn trên danh sách các Parent slot trả về cho LLM:
    - Văn bản bình thường (<= 45.000 ký tự) được giữ NGUYÊN BẢN TOÀN VĂN nếu tổng <= 60.000 ký tự.
    - Siêu văn bản bất thường (> 45.000 ký tự, VD 166-KH/ĐU 160K ký tự) hoặc khi tổng ngữ cảnh
      vượt `total_budget` (~60.000 ký tự): tự động giữ trọn phần đầu văn bản + đoạn trúng đích liền kề.
    """
    if not slots:
        return []

    out: List[Dict[str, Any]] = [dict(s) for s in slots]

    # Bước 1: Kiểm soát riêng siêu văn bản > 45.000 ký tự (giới hạn mỗi siêu văn bản <= 26.000 ký tự)
    per_super_cap = min(26000, max(14000, total_budget // max(1, min(len(out), 3))))
    for s in out:
        txt = s.get("chunk_text") or ""
        if len(txt) > super_doc_threshold:
            s["chunk_text"] = _extract_focused_super_doc(
                full_text=txt,
                max_chars=per_super_cap,
                query=query,
                matched_section_label=s.get("matched_section_label", ""),
                matched_sub_index=s.get("matched_sub_index"),
            )
            s["was_budget_trimmed"] = True

    # Bước 2: Kiểm tra tổng dung lượng toàn bộ các slot <= total_budget
    total_chars = sum(len(s.get("chunk_text") or "") for s in out)
    if total_chars <= total_budget:
        return out

    # Phân bổ ngân sách ưu tiên các slot xếp hạng đầu (Top 1-2 được nhiều dung lượng hơn)
    n = len(out)
    weights = [1.4 if i == 0 else (1.2 if i == 1 else 0.85) for i in range(n)]
    w_sum = sum(weights)

    for i, s in enumerate(out):
        txt = s.get("chunk_text") or ""
        slot_cap = max(5000, int(total_budget * (weights[i] / w_sum)))
        if len(txt) > slot_cap:
            s["chunk_text"] = _extract_focused_super_doc(
                full_text=txt,
                max_chars=slot_cap,
                query=query,
                matched_section_label=s.get("matched_section_label", ""),
                matched_sub_index=s.get("matched_sub_index"),
            )
            s["was_budget_trimmed"] = True

    return out


# ==============================================================================
# 4. TRUY XUẤT ĐÍCH DANH (KÈM CẢNH BÁO BI_THAY_THE) & GIỎ NGỮ CẢNH HYBRID RAG
# ==============================================================================

def retrieve_direct_hit(entities: List[Dict[str, Any]], query: str = "") -> Dict[str, Any]:
    """
    Tra cứu đích danh văn bản theo thực thể số hiệu đã phân tích từ `query_analyzer`.
    Tích hợp kiểm tra Đồ thị Hiệu lực (`lookup_citation_graph`):
    - Nếu văn bản được hỏi đã `BI_THAY_THE` / `HET_HIEU_LUC`: phát cảnh báo rõ ràng
      và tự động kéo văn bản thay thế mới nhất vào ngữ cảnh!
    """
    if not entities:
        return {
            "context_text": "",
            "citations": [],
            "total_slots": 0,
            "not_found": [],
            "replaced_warnings": [],
        }

    all_patterns: List[str] = []
    canonical_names: List[str] = []
    for ent in entities:
        all_patterns.extend(ent.get("search_patterns", []))
        if ent.get("canonical"):
            canonical_names.append(ent["canonical"])

    # 1. Kiểm tra trạng thái hiệu lực / BI_THAY_THE qua Đồ thị 2 chiều cho từng thực thể
    replaced_warnings: List[Dict[str, Any]] = []
    replacement_patterns: List[str] = []
    for canon in canonical_names:
        graph = db_service.lookup_citation_graph(canon)
        if graph.get("is_replaced"):
            replaced_warnings.append({
                "so_hieu": graph["so_hieu"],
                "trang_thai": graph["trang_thai_hieu_luc"],
                "replaced_by": [r["so_hieu"] for r in graph.get("replaced_by", [])],
                "warning": graph.get("warning"),
            })
            for rb in graph.get("replaced_by", []):
                rb_so = rb.get("so_hieu")
                if rb_so:
                    replacement_patterns.extend([f"{rb_so}%", f"%{rb_so}%"])

    matched_chunks = db_service.lookup_by_so_hieu_patterns(all_patterns, limit=4, include_replaced=False)

    # Nếu văn bản được hỏi bị thay thế -> tự động kéo văn bản thay thế mới nhất
    if replacement_patterns:
        rep_chunks = db_service.lookup_by_so_hieu_patterns(replacement_patterns, limit=3, include_replaced=False)
        existing_so = {(c.get("so_hieu_vb") or "").strip().upper() for c in matched_chunks}
        for rc in rep_chunks:
            rc_so = (rc.get("so_hieu_vb") or "").strip().upper()
            if rc_so not in existing_so:
                rc["is_replacement_doc"] = True
                matched_chunks.append(rc)
                existing_so.add(rc_so)

    # Nếu không có chunk toàn văn nhưng có bản ghi sổ bộ (ví dụ Báo cáo 185-BC/ĐU)
    catalog_fallback_docs: List[Dict[str, Any]] = []
    if not matched_chunks:
        for canon in canonical_names:
            doc_rec = db_service.lookup_by_so_hieu(canon, include_replaced=False)
            if doc_rec and not doc_rec.get("chunk_text"):
                catalog_fallback_docs.append(doc_rec)

    if not matched_chunks and not replaced_warnings and not catalog_fallback_docs:
        logger.info(f"Tra cứu đích danh không tìm thấy văn bản trong kho: {canonical_names}")
        return {
            "context_text": "",
            "citations": [],
            "total_slots": 0,
            "not_found": canonical_names,
            "replaced_warnings": [],
        }

    # Kiểm soát ngân sách ngữ cảnh an toàn
    budgeted_chunks = apply_context_budget(matched_chunks, query=query)

    context_lines = [
        "=== KHO TRI THỨC VĂN BẢN — TRA CỨU ĐÍCH DANH (DIRECT HIT) ===",
        "[LƯU Ý: Đây là văn bản đích danh được truy xuất trực tiếp từ CSDL lưu trữ chính thức của Đảng uỷ xã Công Hải.]",
    ]
    if replaced_warnings:
        context_lines.append("\n=== CẢNH BÁO HIỆU LỰC VĂN BẢN (BI_THAY_THE) ===")
        for rw in replaced_warnings:
            context_lines.append(f"⚠️ {rw['warning']}")

    citations: List[Dict[str, Any]] = []
    for idx, doc in enumerate(budgeted_chunks, 1):
        so = doc.get("so_hieu_vb", "")
        trich_yeu = doc.get("trich_yeu", "")
        vong_doi = doc.get("nhom_vong_doi", "CORE_DIRECTIVE")
        tier_label = (
            "VĂN BẢN THAY THẾ HIỆN HÀNH" if doc.get("is_replacement_doc")
            else ("NỀN TẢNG" if vong_doi == "CORE_DIRECTIVE" else "CHUYÊN ĐỀ")
        )
        body = doc.get("chunk_text", "")
        header = doc.get("context_header", "")

        context_lines.append(f"\n[VĂN BẢN ĐÍCH DANH {idx} - {so} - TẦNG {tier_label}]:\n{body}")
        citations.append({
            "slot_index": idx,
            "so_hieu": so,
            "trich_yeu": trich_yeu,
            "tier": tier_label,
            "header": header,
        })

    for idx, cdoc in enumerate(catalog_fallback_docs, len(citations) + 1):
        so = cdoc.get("so_hieu_vb", "")
        ty = cdoc.get("trich_yeu", "")
        ngay = _format_ddmmyyyy(cdoc.get("ngay_ban_hanh", ""))
        nk = cdoc.get("nguoi_ky") or ""
        context_lines.append(
            f"\n[SỔ ĐĂNG KÝ VĂN BẢN {idx} - {so}]: Ngày ban hành: {ngay} | Người ký: {nk} | Trích yếu: {ty}"
        )
        citations.append({
            "slot_index": idx,
            "so_hieu": so,
            "trich_yeu": ty,
            "tier": "SỔ ĐĂNG KÝ",
            "header": f"{so} ({ngay})",
        })

    return {
        "context_text": "\n".join(context_lines),
        "citations": citations,
        "total_slots": len(citations),
        "not_found": [],
        "replaced_warnings": replaced_warnings,
    }


def _compute_lexical_overlap_ratio(query: str, text_sample: str) -> float:
    """Tính tỷ lệ từ khoá nội dung đặc thù trong câu hỏi xuất hiện trong văn bản (hỗ trợ không dấu)."""
    if not query or not text_sample:
        return 0.0
    exp = expand_party_query(query)
    raw_tokens = [
        strip_vn_accents(w).lower()
        for w in re.findall(r'[A-Za-z0-9À-Ỹà-ỹ\-\/]+', exp["expanded_query"])
    ]
    meaningful = [
        t for t in set(raw_tokens)
        if len(t) >= 2 and t not in db_service._FTS_STOPWORDS
    ]
    if not meaningful:
        return 0.0
    haystack = strip_vn_accents(text_sample).lower()
    hits = sum(1 for t in meaningful if t in haystack)
    return hits / len(meaningful)


def _compute_bigram_overlap_ratio(query: str, text_sample: str) -> float:
    """
    Tính tỷ lệ khớp cụm 2 từ (bigram) không dấu giữa câu hỏi và văn bản ứng viên.
    Tránh khớp giả theo từng âm tiết tiếng Việt đơn lẻ (như 'hoa', 'thi', 'ket') ở các câu hỏi ngoài phạm vi.
    """
    if not query or not text_sample:
        return 0.0
    exp = expand_party_query(query)
    raw_tokens = [
        strip_vn_accents(w).lower()
        for w in re.findall(r'[A-Za-z0-9À-Ỹà-ỹ\-\/]+', exp["normalized_query"])
    ]
    content_tokens = [t for t in raw_tokens if len(t) >= 2 and t not in db_service._FTS_STOPWORDS]
    if len(content_tokens) < 2:
        return _compute_lexical_overlap_ratio(query, text_sample)

    bigrams = [f"{content_tokens[i]} {content_tokens[i + 1]}" for i in range(len(content_tokens) - 1)]
    haystack = re.sub(r'\s+', ' ', strip_vn_accents(text_sample).lower())
    hits = sum(1 for bg in set(bigrams) if bg in haystack)
    return hits / len(set(bigrams))


def _has_unmatched_explicit_year(query: str, texts: List[str]) -> bool:
    """Kiểm tra câu hỏi có nêu đích danh 1 năm cụ thể (VD 2099, 1980...) mà KHÔNG xuất hiện trong bất kỳ ứng viên nào."""
    years = re.findall(r'\b(19\d{2}|20\d{2}|21\d{2})\b', query or "")
    if not years:
        return False
    combined = " ".join(texts)
    return all(y not in combined for y in years)


def retrieve_hybrid_context(
    query: str,
    workflow_type: Optional[str] = None,
    max_slots: int = 6,
) -> Dict[str, Any]:
    """
    Chiến lược truy xuất True Hybrid RAG (Multi-Vector Parent Retrieval + FTS5 Song ngữ + RRF):
    - Bước 1: Truy xuất song song FTS5 Song ngữ (Có dấu + Không dấu + Query Expander) Top 35
              VÀ Multi-Vector Semantic Search (`RETRIEVAL_QUERY`, 3.072 chiều, In-Memory NumPy Cache) Top 25.
    - Bước 2: Hợp nhất ứng viên theo RRF, kiểm tra chốt Negative Rejection chống trả nhiễu ngoài phạm vi.
    - Bước 3: Phân bổ Slot chống trùng số hiệu + Sàn Đa dạng (Diversity Floor) + 1-Hop Citation Graph 2 chiều.
    - Bước 4: Kiểm soát ngân sách ngữ cảnh an toàn (~60.000 ký tự, bảo toàn đầu + đoạn trúng đích cho siêu văn bản).
    """
    empty_resp = {
        "context_text": "",
        "citations": [],
        "total_slots": 0,
        "negative_rejected": False,
        "slot_breakdown": {"core_directive": 0, "thematic_case": 0, "citation_linked": 0},
    }
    if not query or not query.strip():
        return empty_resp

    exp_info = expand_party_query(query)
    normalized_q = exp_info["normalized_query"]

    # BƯỚC 1: FTS5 Song ngữ (Có dấu + Không dấu + Đồng nghĩa)
    bm25_candidates = db_service.search_fts_bm25(query=normalized_q, limit=35)

    # BƯỚC 2: MULTI-VECTOR SEMANTIC SEARCH (RETRIEVAL_QUERY, timeout 10.0s)
    from server.services import embedding_service

    vec_query_text = exp_info["expanded_query"] or normalized_q
    query_emb_blob, _emb_model, _emb_dim = embedding_service.get_embedding_with_meta(
        text=vec_query_text,
        timeout=EMBEDDING_TIMEOUT_SECONDS,
        task_type=embedding_service.TASK_TYPE_QUERY,
        allow_ollama_fallback=True,
    )
    query_vec = embedding_service.unpack_embedding(query_emb_blob) if query_emb_blob else []
    vec_candidates = db_service.search_vector_candidates(query_vec, limit=25) if query_vec else []

    if not bm25_candidates and not vec_candidates:
        catalog_refs = db_service.search_catalog_references(normalized_q, limit=6)
        if not catalog_refs:
            return {**empty_resp, "negative_rejected": True}
        cat_lines = [
            "=== DANH MỤC VĂN BẢN LIÊN QUAN TRONG SỔ ĐĂNG KÝ (SO_VAN_BAN) ===",
            "[LƯU Ý: Các văn bản dưới đây đã được ghi nhận ban hành trong sổ đăng ký nhưng chưa nạp toàn văn chunk:]",
        ]
        for idx, cr in enumerate(catalog_refs, 1):
            cat_lines.append(f"{idx}. Số {cr.get('so_hieu_vb')} ngày {_format_ddmmyyyy(cr.get('ngay_ban_hanh', ''))}: {cr.get('trich_yeu')}")
        return {
            "context_text": "\n".join(cat_lines),
            "citations": [
                {"slot_index": i, "so_hieu": cr.get("so_hieu_vb", ""), "trich_yeu": cr.get("trich_yeu", ""), "tier": "SỔ ĐĂNG KÝ", "header": ""}
                for i, cr in enumerate(catalog_refs, 1)
            ],
            "total_slots": len(catalog_refs),
            "negative_rejected": False,
            "slot_breakdown": {"core_directive": 0, "thematic_case": 0, "citation_linked": 0},
        }

    # Gộp ứng viên theo chunk_id (bảo toàn thông tin matched_section_label / matched_sub_index / vector_score)
    merged_map: Dict[Any, Dict[str, Any]] = {}
    bm25_ranks: Dict[Any, int] = {}
    vector_ranks: Dict[Any, int] = {}

    for idx, c in enumerate(bm25_candidates, 1):
        cid = c["chunk_id"]
        bm25_ranks[cid] = idx
        merged_map[cid] = dict(c)

    for idx, c in enumerate(vec_candidates, 1):
        cid = c["chunk_id"]
        vector_ranks[cid] = idx
        if cid not in merged_map:
            merged_map[cid] = dict(c)
        else:
            merged_map[cid]["vector_score"] = c.get("vector_score", 0.0)
            merged_map[cid]["matched_section_label"] = c.get("matched_section_label", "")
            merged_map[cid]["matched_sub_index"] = c.get("matched_sub_index", 0)

    candidates = list(merged_map.values())

    # CHỐT NEGATIVE REJECTION: Chống trả tài liệu nhiễu cho câu hỏi hoàn toàn ngoài phạm vi kho
    top_vec_score = max((c.get("vector_score", 0.0) for c in candidates), default=0.0)
    top_samples = [
        f"{c.get('so_hieu_vb', '')} {c.get('trich_yeu', '')} {(c.get('chunk_text') or '')[:8000]}"
        for c in candidates[:8]
    ]
    top_lexical = max((_compute_lexical_overlap_ratio(normalized_q, smp) for smp in top_samples), default=0.0)
    top_bigram = max((_compute_bigram_overlap_ratio(normalized_q, smp) for smp in top_samples), default=0.0)
    unmatched_year = _has_unmatched_explicit_year(normalized_q, top_samples)

    is_out_of_scope = False
    off_topic_re = re.compile(
        r"(xổ\s*số|soi\s*cầu|cặp\s*lô|bóng\s*đá|champions\s*league|uefa|công\s*thức\s*nấu|phở\s*bò|bún\s*chả|lẩu\s*cá|"
        r"ly\s*hôn|sân\s*bay\s*quốc\s*tế|tàu\s*điện\s*ngầm)",
        re.IGNORECASE,
    )
    if off_topic_re.search(normalized_q):
        is_out_of_scope = True
    elif query_vec:
        if top_vec_score < NEGATIVE_REJECTION_VECTOR_THRESHOLD and top_bigram < 0.20:
            is_out_of_scope = True
        elif unmatched_year and top_bigram < 0.25 and top_vec_score < 0.72:
            is_out_of_scope = True
    else:
        if (top_bigram < 0.10 and top_lexical < 0.80) or (unmatched_year and top_bigram < 0.25):
            is_out_of_scope = True

    if is_out_of_scope:
        logger.info(
            f"Negative Rejection kích hoạt cho truy vấn '{normalized_q[:80]}' "
            f"(top_vec={top_vec_score:.3f}, top_lex={top_lexical:.2f}, top_bigram={top_bigram:.2f}, unmatched_year={unmatched_year})."
        )
        return {**empty_resp, "negative_rejected": True}

    # Chấm điểm RRF kết hợp ưu tiên bản toàn văn .md và độ khớp vector
    for c in candidates:
        cid = c["chunk_id"]
        r_bm25 = bm25_ranks.get(cid, 60)
        r_vec = vector_ranks.get(cid, 60) if query_vec else r_bm25
        full_text_bonus = 0.005 if not str(c.get("doc_id", "")).startswith("VB-DI-") else 0.0
        v_score = c.get("vector_score", 0.0)
        vec_bonus = 0.006 if v_score >= 0.72 else 0.0
        c["rrf_score"] = (1.0 / (60.0 + r_bm25)) + (1.0 / (60.0 + r_vec)) + full_text_bonus + vec_bonus

    candidates.sort(key=lambda x: x.get("rrf_score", 0.0), reverse=True)

    # BƯỚC 3: PHÂN BỔ SLOT CHỐNG TRÙNG SỐ HIỆU + SÀN ĐA DẠNG
    selected_slots: List[Dict[str, Any]] = []
    selected_doc_ids = set()
    selected_so_hieus = set()

    for cand in candidates:
        so_key = (cand.get("so_hieu_vb") or "").strip().upper()
        if cand["doc_id"] in selected_doc_ids:
            continue
        if so_key and so_key in selected_so_hieus:
            continue
        selected_slots.append(cand)
        selected_doc_ids.add(cand["doc_id"])
        if so_key:
            selected_so_hieus.add(so_key)
        if len(selected_slots) >= max_slots:
            break

    has_core = any(s.get("nhom_vong_doi") == "CORE_DIRECTIVE" for s in selected_slots)
    if not has_core and len(selected_slots) >= 2:
        top_score = selected_slots[0].get("rrf_score", 0.0)
        best_core = next(
            (
                c for c in candidates
                if c.get("nhom_vong_doi") == "CORE_DIRECTIVE"
                and c["doc_id"] not in selected_doc_ids
                and ((c.get("so_hieu_vb") or "").strip().upper() not in selected_so_hieus)
            ),
            None,
        )
        if best_core and best_core.get("rrf_score", 0.0) >= top_score * 0.3:
            selected_slots[-1] = best_core
            selected_doc_ids.add(best_core["doc_id"])
            so_bc = (best_core.get("so_hieu_vb") or "").strip().upper()
            if so_bc:
                selected_so_hieus.add(so_bc)

    # Kéo theo 1-Hop Citation Graph 2 chiều (nếu còn chỗ)
    citation_limit = 1 if max_slots >= 4 else 0
    slot_citations: List[Dict[str, Any]] = []
    if citation_limit > 0:
        for item in selected_slots[:3]:
            so_hieu = item.get("so_hieu_vb")
            if not so_hieu:
                continue
            graph = db_service.lookup_citation_graph(so_hieu)
            linked_targets = [x["so_hieu"] for x in (graph.get("can_cu", []) + graph.get("trien_khai_boi", [])) if x.get("doc_id")]
            for linked_so in linked_targets:
                if linked_so.strip().upper() in selected_so_hieus:
                    continue
                lc = db_service.lookup_by_so_hieu(linked_so, include_replaced=False)
                if lc and lc.get("chunk_text") and lc["doc_id"] not in selected_doc_ids:
                    lc["is_citation_hop"] = True
                    slot_citations.append(lc)
                    selected_doc_ids.add(lc["doc_id"])
                    selected_so_hieus.add(linked_so.strip().upper())
                    if len(slot_citations) >= citation_limit:
                        break
            if len(slot_citations) >= citation_limit:
                break

    if slot_citations:
        final_slots = (selected_slots[:max_slots - len(slot_citations)] + slot_citations)[:max_slots]
    else:
        final_slots = selected_slots[:max_slots]

    # BƯỚC 4: KIỂM SOÁT NGÂN SÁCH NGỮ CẢNH AN TOÀN (~60.000 KÝ TỰ)
    final_slots = apply_context_budget(final_slots, query=normalized_q)

    context_lines = [
        "=== KHO TRI THỨC VÀ CĂN CỨ VĂN BẢN ĐÃ ĐỐI SOÁT (HYBRID RAG MULTI-VECTOR) ===",
        "[LƯU Ý QUAN TRỌNG: Kho CSDL văn bản Đảng uỷ xã lưu trữ các văn bản nhiệm kỳ 2025-2030. Các văn bản dưới đây là kết quả đối soát Hybrid RAG Multi-Vector 3.072 chiều + FTS5 Song ngữ.]",
    ]
    citations: List[Dict[str, Any]] = []

    core_count = 0
    thematic_count = 0
    for idx, slot in enumerate(final_slots, 1):
        is_cit = bool(slot.get("is_citation_hop"))
        vong_doi = slot.get("nhom_vong_doi", "THEMATIC_CASE")
        if is_cit:
            tier_label = "VĂN BẢN GỐC LIÊN QUAN"
        elif vong_doi == "CORE_DIRECTIVE":
            tier_label = "NỀN TẢNG"
            core_count += 1
        else:
            tier_label = "CHUYÊN ĐỀ"
            thematic_count += 1

        header = slot.get("context_header", "")
        body = slot.get("chunk_text", "")
        so = slot.get("so_hieu_vb", "")
        trich_yeu = slot.get("trich_yeu", "")
        sec_hint = slot.get("matched_section_label", "")
        sec_note = f" | Khớp mục: {sec_hint}" if sec_hint and sec_hint != "Toàn văn" else ""

        context_lines.append(f"\n[TRÍCH DẪN {idx} - {so} - TẦNG {tier_label}{sec_note}]:\n{body}")
        citations.append({
            "slot_index": idx,
            "so_hieu": so,
            "trich_yeu": trich_yeu,
            "tier": tier_label,
            "header": header,
            "vector_score": slot.get("vector_score"),
            "matched_section_label": sec_hint,
        })

    # Bổ sung danh mục văn bản liên quan trong Sổ đăng ký (chưa nạp toàn văn)
    try:
        catalog_extra = [
            cr for cr in db_service.search_catalog_references(normalized_q, limit=6)
            if (cr.get("so_hieu_vb") or "").strip().upper() not in selected_so_hieus
        ][:4]
        if catalog_extra:
            context_lines.append("\n=== VĂN BẢN LIÊN QUAN KHÁC TRONG SỔ ĐĂNG KÝ (CHƯA NẠP TOÀN VĂN) ===")
            for cr in catalog_extra:
                context_lines.append(
                    f"- Số {cr.get('so_hieu_vb')} ngày {_format_ddmmyyyy(cr.get('ngay_ban_hanh', ''))}: {cr.get('trich_yeu')}"
                )
    except Exception:
        pass

    return {
        "context_text": "\n".join(context_lines),
        "citations": citations,
        "total_slots": len(final_slots),
        "negative_rejected": False,
        "slot_breakdown": {
            "core_directive": core_count,
            "thematic_case": thematic_count,
            "citation_linked": len(slot_citations),
        },
    }


def search_hybrid(
    query: str,
    max_slots: int = 6,
    workflow_type: Optional[str] = None,
    history: Optional[List[Dict[str, str]]] = None,
) -> Dict[str, Any]:
    """
    Điểm vào công khai hợp nhất (Unified Hybrid RAG Entrypoint) cho Agentic Tools / MCP / Chatbot:
    Tự động phân tích truy vấn (`analyze_query`), điều hướng `DIRECT_HIT` (kèm cảnh báo `BI_THAY_THE`),
    `AGGREGATE` (thống kê SQL thực chứng) hoặc `THEMATIC` (Multi-Vector Parent Retrieval + FTS5 Song ngữ).
    """
    analysis = analyze_query(query, history=history)
    qtype = analysis["type"]

    if qtype == "DIRECT_HIT":
        res = retrieve_direct_hit(analysis["entities"], query=query)
        if res.get("context_text"):
            return {**res, "query_type": "DIRECT_HIT", "analysis": analysis}
        # Fallback sang Hybrid RAG nếu số hiệu không có trực tiếp trong kho
        hyb = retrieve_hybrid_context(analysis["enriched_query"], workflow_type=workflow_type, max_slots=max_slots)
        return {**hyb, "query_type": "DIRECT_HIT_FALLBACK", "analysis": analysis}

    if qtype == "AGGREGATE":
        stats = check_and_get_aggregate_stats(query)
        if stats:
            return {
                "context_text": stats["stats_text"],
                "citations": [],
                "total_slots": 0,
                "total_docs": stats["total_docs"],
                "query_type": "AGGREGATE",
                "negative_rejected": False,
                "analysis": analysis,
            }

    hyb = retrieve_hybrid_context(analysis["enriched_query"], workflow_type=workflow_type, max_slots=max_slots)
    return {**hyb, "query_type": "THEMATIC", "analysis": analysis}


# ==============================================================================
# 5. TRUY VẤN THỐNG KÊ & TỔNG HỢP VĂN BẢN (AGGREGATE STATS QUERY)
# ==============================================================================

def check_and_get_aggregate_stats(query: str) -> Optional[Dict[str, Any]]:
    """
    Nhận diện câu hỏi thống kê / đếm số lượng văn bản trong kho (Aggregation / Stats Query)
    và truy vấn trực tiếp CSDL SQLite để trả về số liệu tổng thể chính xác 100%.
    """
    if not query:
        return None

    q_norm = normalize_vn_spelling(query)
    has_stat_intent = bool(re.search(
        r'(số\s+lượng|bao\s+nhiêu|tổng\s+số|thống\s+kê|danh\s+sách\s+tổng|tổng\s+hợp\s+số\s+lượng|đã\s+ban\s+hành\s+bao\s+nhiêu|có\s+bao\s+nhiêu|được\s+bao\s+nhiêu|toàn\s+bộ\s+văn\s+bản)',
        q_norm,
        re.IGNORECASE,
    ))
    has_doc_term = bool(re.search(
        r'(văn\s+bản|công\s+văn|quyết\s+định|kế\s+hoạch|nghị\s+quyết|thông\s+báo|báo\s+cáo|tờ\s+trình|hướng\s+dẫn|kết\s+luận|chương\s+trình|đề\s+án|quy\s+chế|quy\s+định|giấy\s+mời|hồ\s+sơ)',
        q_norm,
        re.IGNORECASE,
    ))

    if not (has_stat_intent and has_doc_term):
        return None

    try:
        with db_service.get_db_connection() as conn:
            cursor = conn.cursor()

            cursor.execute("SELECT COUNT(*) AS total FROM so_van_ban;")
            total_docs = cursor.fetchone()["total"]
            if total_docs == 0:
                return None

            cursor.execute("SELECT MIN(ngay_ban_hanh) AS d_min, MAX(ngay_ban_hanh) AS d_max FROM so_van_ban WHERE ngay_ban_hanh != '';")
            row_date = cursor.fetchone()
            d_min = row_date["d_min"] if row_date else "04/08/2025"
            d_max = row_date["d_max"] if row_date else "11/11/2026"

            d_min_fmt = _format_ddmmyyyy(d_min)
            d_max_fmt = _format_ddmmyyyy(d_max)

            cursor.execute("SELECT nam_ban_hanh, COUNT(*) AS cnt FROM so_van_ban GROUP BY nam_ban_hanh ORDER BY nam_ban_hanh ASC;")
            by_year = [(r["nam_ban_hanh"], r["cnt"]) for r in cursor.fetchall()]

            cursor.execute("SELECT the_loai_vb, COUNT(*) AS cnt FROM so_van_ban GROUP BY the_loai_vb ORDER BY cnt DESC;")
            by_type = [(r["the_loai_vb"], r["cnt"]) for r in cursor.fetchall()]

            cursor.execute("SELECT nguoi_ky, COUNT(*) AS cnt FROM so_van_ban WHERE nguoi_ky IS NOT NULL AND nguoi_ky != '' GROUP BY nguoi_ky ORDER BY cnt DESC LIMIT 5;")
            by_signer = [(r["nguoi_ky"], r["cnt"]) for r in cursor.fetchall()]

            target_the_loai = None
            q_lower = q_norm.lower()
            for kw, (code, name) in MAP_KEYWORDS_THE_LOAI.items():
                if kw in q_lower and "văn bản" not in kw:
                    target_the_loai = (code, name)
                    break

            lines = [
                "=== THỐNG KÊ THỰC CHỨNG CHÍNH THỨC TỪ KHO CSDL VĂN BẢN ĐẢNG UỶ (SQLITE WAL) ===",
                f"- Tổng số lượng văn bản đi của Đảng uỷ xã Công Hải nhiệm kỳ 2025-2030 đã ban hành và lưu trữ trong CSDL: {total_docs:,} văn bản.",
                f"- Giai đoạn ban hành: Từ ngày {d_min_fmt} đến ngày {d_max_fmt}.",
                "- Phân bổ theo năm: " + ", ".join([f"Năm {y}: {cnt:,} văn bản" for y, cnt in by_year]),
                "- Cơ cấu phân bổ chi tiết theo thể loại văn bản:",
            ]

            for code, cnt in by_type:
                tname = DOC_TYPE_NAMES.get(code, code)
                lines.append(f"  + {tname}: {cnt:,} văn bản")

            if by_signer:
                lines.append("- Một số cán bộ/lãnh đạo ký văn bản chủ yếu:")
                for sname, cnt in by_signer:
                    lines.append(f"  + Đ/c {sname}: {cnt:,} văn bản")

            if target_the_loai:
                code, name = target_the_loai
                cursor.execute("SELECT COUNT(*) AS cnt FROM so_van_ban WHERE the_loai_vb = ?;", (code,))
                tcnt = cursor.fetchone()["cnt"]
                cursor.execute("SELECT so_hieu_vb, trich_yeu, ngay_ban_hanh, nguoi_ky FROM so_van_ban WHERE the_loai_vb = ? ORDER BY ngay_ban_hanh DESC LIMIT 5;", (code,))
                samples = cursor.fetchall()
                lines.append(f"\n[SỐ LIỆU RIÊNG CHO THỂ LOẠI '{name.upper()}']:")
                lines.append(f"- Tổng số {name.lower()} đã ban hành: {tcnt:,} văn bản.")
                lines.append(f"- Một số {name.lower()} tiêu biểu gần đây:")
                for row in samples:
                    lines.append(f"  • {row['so_hieu_vb']} ({_format_ddmmyyyy(row['ngay_ban_hanh'])}): {row['trich_yeu']}")

            lines.append(
                f"\n[CHỈ DẪN NGHIỆP VỤ BẮT BUỘC DÀNH CHO TRỢ LÝ AI]:\n"
                f"1. Cán bộ đang hỏi về số lượng/thống kê văn bản đã ban hành.\n"
                f"2. BẮT BUỘC sử dụng con số TỔNG CỘNG CHÍNH THỨC LÀ {total_docs:,} VĂN BẢN (và bảng cơ cấu thể loại ở trên) để trả lời cán bộ rõ ràng, đầy đủ, chia nhóm số liệu khoa học.\n"
                f"3. TUYỆT ĐỐI KHÔNG được trả lời số lượng chỉ là 5 hay 6 văn bản."
            )

            return {
                "stats_text": "\n".join(lines),
                "total_docs": total_docs,
                "is_stats_query": True,
            }

    except Exception as ex:
        logger.warning(f"Lỗi khi truy vấn thống kê văn bản: {ex}")
        return None
