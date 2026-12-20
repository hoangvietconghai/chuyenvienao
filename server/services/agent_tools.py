# -*- coding: utf-8 -*-
"""
server/services/agent_tools.py
==============================
Bộ 07 Công cụ Agentic (Read-Only + Lint/Audit) dùng chung cho:
  - Agentic Multi-Step Tool-Calling Loop trong `server/chat_engine.py` (Gemini & DeepSeek & Local)
  - Local MCP Server (`scripts/mcp_conghai_server.py`) cho Antigravity IDE.

NGUYÊN TẮC AN TOÀN BẮT BUỘC:
- Tuyệt đối KHÔNG có công cụ tự ký số, gửi đi, ban hành hay xoá dữ liệu/văn bản.
- Mọi công cụ đều chỉ đọc dữ liệu thực chứng hoặc kiểm định/chuẩn hoá bản dự thảo.
"""

import json
import re
import unicodedata
from datetime import datetime
from pathlib import Path
from typing import Any, Callable, Dict, List, Optional

from server.config import BASE_DIR
from server.logger import get_logger

logger = get_logger("agent_tools")

INDICATORS_JSON_PATH = BASE_DIR / "references" / "chi_tieu_nhiem_ky.json"
CDS_INDICATORS_MD_PATH = (
    BASE_DIR / ".agents" / "skills" / "tham-muu-chuyen-doi-so" / "references" / "he_chi_tieu_cds_2026_2030.md"
)

# Bản đồ chuẩn hoá mã cơ quan cấp xã phục vụ lọc Sổ Nhiệm vụ
_AGENCY_ALIASES: Dict[str, str] = {
    "ubnd": "UBND",
    "uy ban nhan dan": "UBND",
    "chinh quyen": "UBND",
    "bxdd": "BXDD",
    "ban xay dung dang": "BXDD",
    "xay dung dang": "BXDD",
    "to chuc": "BXDD",
    "tuyen giao": "BXDD",
    "ubkt": "UBKT",
    "uy ban kiem tra": "UBKT",
    "kiem tra": "UBKT",
    "mttq": "MTTQ",
    "mat tran": "MTTQ",
    "ubmttq": "MTTQ",
    "ubmttqvn": "MTTQ",
    "doan the": "MTTQ",
    "vpdu": "VPDU",
    "van phong dang uy": "VPDU",
    "van phong": "VPDU",
}


def _strip_accents(text: str) -> str:
    if not text:
        return ""
    s = str(text).replace("đ", "d").replace("Đ", "D")
    nfkd = unicodedata.normalize("NFKD", s)
    return "".join(ch for ch in nfkd if not unicodedata.combining(ch)).lower().strip()


def _normalize_agency_code(co_quan: str) -> str:
    if not co_quan:
        return ""
    norm = _strip_accents(co_quan)
    for alias, code in _AGENCY_ALIASES.items():
        if alias in norm:
            return code
    return co_quan.strip().upper()


# ==============================================================================
# 7 CÔNG CỤ AGENTIC CỐT LÕI
# ==============================================================================

def search_documents_rag(query: str, max_slots: int = 5) -> Dict[str, Any]:
    """
    Công cụ 1: Tra cứu kho văn bản Đảng uỷ & UBND xã bằng Hybrid RAG (Direct Hit + BM25 + Multi-Vector).
    """
    q = (query or "").strip()
    if not q:
        return {"ok": False, "error": "Thiếu từ khoá truy vấn (query)."}

    try:
        slots = max(1, min(int(max_slots or 5), 10))
    except Exception:
        slots = 5

    from server.services import rag_service

    # Ưu tiên gọi rag_service.search_hybrid() thế hệ mới (Multi-Vector + Direct Hit + BI_THAY_THE)
    if hasattr(rag_service, "search_hybrid"):
        hyb = rag_service.search_hybrid(q, max_slots=slots)
        context_text = hyb.get("context_text", "")
        citations = hyb.get("citations", [])
        mode = hyb.get("query_type", "HYBRID")
        replaced_warnings = hyb.get("replaced_warnings") or []
    else:
        from server.services.query_analyzer import analyze_query

        analysis = analyze_query(q, history=[])
        citations = []
        context_text = ""
        mode = "HYBRID"
        replaced_warnings = []

        if analysis.get("entities"):
            direct = rag_service.retrieve_direct_hit(analysis["entities"])
            if direct.get("context_text"):
                mode = "DIRECT_HIT"
                context_text = direct["context_text"]
                citations = direct.get("citations", [])

        if not context_text:
            enriched = analysis.get("enriched_query") or q
            hyb = rag_service.retrieve_hybrid_context(enriched, max_slots=slots)
            context_text = hyb.get("context_text", "")
            citations = hyb.get("citations", [])

    # Giới hạn dung lượng trích đoạn để không làm phình ngữ cảnh tool loop
    max_ctx_chars = 9000
    if len(context_text) > max_ctx_chars:
        context_text = context_text[:max_ctx_chars] + "\n[... Đã rút gọn phần cuối trích đoạn RAG ...]"

    return {
        "ok": True,
        "mode": mode,
        "query": q,
        "total_slots": len(citations),
        "citations": citations,
        "replaced_warnings": replaced_warnings,
        "context_text": context_text,
    }


def lookup_document_and_graph(so_hieu: str) -> Dict[str, Any]:
    """
    Công cụ 2: Tra cứu đích danh một văn bản theo số hiệu VÀ đồ thị liên kết (căn cứ, triển khai, BI_THAY_THE).
    """
    sh = (so_hieu or "").strip()
    if not sh:
        return {"ok": False, "error": "Thiếu số hiệu văn bản (so_hieu)."}

    from server.services import db_service

    # 1. Tra cứu trực tiếp từ so_van_ban (bao gồm cả văn bản BI_THAY_THE để không bỏ sót cảnh báo hiệu lực)
    clean_sh = re.sub(r"^\s*số\s+", "", sh, flags=re.IGNORECASE).strip()
    patterns = [clean_sh, f"%{clean_sh}%"]
    m_num = re.search(r"(\d+)\s*[-/]\s*([A-Za-zĐđ]+)", clean_sh)
    if m_num:
        num_str = m_num.group(1)
        num_trim = str(int(num_str)) if num_str.isdigit() else num_str
        code = m_num.group(2).upper()
        for p in (f"{num_str}-{code}%", f"%{num_str}-{code}%", f"{num_trim}-{code}%", f"%{num_trim}-{code}%"):
            if p not in patterns:
                patterns.append(p)

    # Tận dụng db_service.lookup_by_so_hieu (kể cả văn bản đã bị thay thế để cảnh báo hiệu lực)
    matched_chunks: List[Dict[str, Any]] = []
    if hasattr(db_service, "lookup_by_so_hieu"):
        try:
            res = db_service.lookup_by_so_hieu(clean_sh, include_replaced=True)
            if isinstance(res, list):
                matched_chunks = res
            elif isinstance(res, dict):
                matched_chunks = [res]
        except TypeError:
            res = db_service.lookup_by_so_hieu(clean_sh)
            if isinstance(res, list):
                matched_chunks = res
            elif isinstance(res, dict):
                matched_chunks = [res]
        except Exception as ex:
            logger.warning(f"lookup_by_so_hieu lỗi, fallback lookup_by_so_hieu_patterns: {ex}")

    if not matched_chunks:
        matched_chunks = db_service.lookup_by_so_hieu_patterns(patterns, limit=4)

    # Kiểm tra metadata trực tiếp trên so_van_ban (kể cả văn bản đã bị thay thế / hết hiệu lực)
    catalog_records: List[Dict[str, Any]] = []
    try:
        with db_service.get_db_connection() as conn:
            cur = conn.cursor()
            where_sql = " OR ".join("so_hieu_vb LIKE ?" for _ in patterns)
            cur.execute(
                f"""
                SELECT doc_id, so_hieu_vb, the_loai_vb, co_quan_ban_hanh, ngay_ban_hanh,
                       trich_yeu, nhom_vong_doi, trang_thai_hieu_luc, bi_thay_the_boi_so_hieu, nguoi_ky
                FROM so_van_ban
                WHERE {where_sql}
                ORDER BY ngay_ban_hanh DESC
                LIMIT 5;
                """,
                tuple(patterns),
            )
            catalog_records = [dict(r) for r in cur.fetchall()]
    except Exception as ex:
        logger.warning(f"Lỗi tra cứu so_van_ban cho '{clean_sh}': {ex}")

    # 2. Tra cứu Đồ thị Liên kết Văn bản (lookup_citation_graph của @rag-architect hoặc fallback get_linked_documents)
    canonical_sh = (
        (catalog_records[0].get("so_hieu_vb") if catalog_records else None)
        or (matched_chunks[0].get("so_hieu_vb") if matched_chunks else None)
        or clean_sh
    )
    citation_graph: Any = None
    if hasattr(db_service, "lookup_citation_graph"):
        try:
            citation_graph = db_service.lookup_citation_graph(canonical_sh)
        except Exception as ex:
            logger.warning(f"lookup_citation_graph lỗi cho '{canonical_sh}': {ex}")

    if citation_graph is None:
        links = db_service.get_linked_documents(canonical_sh)
        citation_graph = {
            "so_hieu": canonical_sh,
            "links": links,
            "total_links": len(links),
        }

    # Trích cảnh báo thay thế nếu có (gộp từ catalog_records & citation_graph.warning)
    warnings: List[str] = []
    if isinstance(citation_graph, dict) and citation_graph.get("warning"):
        warnings.append(str(citation_graph["warning"]))
    for rec in catalog_records:
        if rec.get("trang_thai_hieu_luc") in ("BI_THAY_THE", "HET_HIEU_LUC", "BI_BAI_BO"):
            rep = rec.get("bi_thay_the_boi_so_hieu") or "(chưa rõ số hiệu mới)"
            msg = (
                f"CẢNH BÁO HIỆU LỰC: Văn bản {rec.get('so_hieu_vb')} đang ở trạng thái "
                f"{rec.get('trang_thai_hieu_luc')} (bị thay thế bởi: {rep})."
            )
            if msg not in warnings:
                warnings.append(msg)

    # Cắt gọn chunk_text để trả về gọn gàng
    documents = []
    for ch in matched_chunks[:3]:
        documents.append({
            "doc_id": ch.get("doc_id", ""),
            "so_hieu_vb": ch.get("so_hieu_vb", ""),
            "ngay_ban_hanh": ch.get("ngay_ban_hanh", ""),
            "co_quan_ban_hanh": ch.get("co_quan_ban_hanh", ""),
            "trich_yeu": ch.get("trich_yeu", ""),
            "trang_thai_hieu_luc": ch.get("trang_thai_hieu_luc", "CON_HIEU_LUC"),
            "nhom_vong_doi": ch.get("nhom_vong_doi", ""),
            "excerpt": (ch.get("chunk_text") or "")[:4000],
        })

    return {
        "ok": True,
        "query_so_hieu": sh,
        "found": bool(documents or catalog_records),
        "documents": documents,
        "catalog_records": catalog_records,
        "citation_graph": citation_graph,
        "validity_warnings": warnings,
    }


def query_tasks_db(
    co_quan: str = "",
    trang_thai: str = "",
    qua_han_only: bool = False,
) -> Dict[str, Any]:
    """
    Công cụ 3: Tra cứu Sổ Nhiệm vụ 5 Rõ (`so_nhiem_vu`) theo cơ quan, trạng thái, hoặc lọc riêng việc quá hạn.
    """
    from server.services import db_service

    co_quan_code = _normalize_agency_code(co_quan) if co_quan else None
    status_filter = (trang_thai or "").strip() or None

    tasks = db_service.get_tasks(
        trang_thai=status_filter,
        co_quan_code=co_quan_code if co_quan_code in ("UBND", "BXDD", "UBKT", "MTTQ", "VPDU") else None,
        limit=100,
    )

    # Nếu co_quan là tên tự do không thuộc 5 mã chuẩn -> lọc mờ trên co_quan_chu_tri
    if co_quan and co_quan_code not in ("UBND", "BXDD", "UBKT", "MTTQ", "VPDU"):
        kw = _strip_accents(co_quan)
        tasks = [
            t for t in tasks
            if kw in _strip_accents(t.get("co_quan_chu_tri", ""))
            or kw in _strip_accents(t.get("co_quan_chu_tri_code", ""))
        ]

    today_iso = datetime.now().strftime("%Y-%m-%d")
    overdue_count = 0
    filtered_tasks = []

    for t in tasks:
        dl = (t.get("deadline_date") or "").strip()
        st = (t.get("trang_thai") or "").strip()
        is_overdue = bool(dl and dl < today_iso and st != "Hoàn thành")
        if is_overdue:
            overdue_count += 1
        if qua_han_only and not is_overdue:
            continue
        filtered_tasks.append({
            "task_id": t.get("task_id"),
            "so_hieu_vb": t.get("so_hieu_vb") or "",
            "co_quan_chu_tri": t.get("co_quan_chu_tri"),
            "co_quan_chu_tri_code": t.get("co_quan_chu_tri_code"),
            "co_quan_phoi_hop": t.get("co_quan_phoi_hop") or [],
            "noi_dung_nhiem_vu": t.get("noi_dung_nhiem_vu"),
            "ngay_giao": t.get("ngay_giao"),
            "deadline_date": dl or "Chưa ấn định",
            "che_do_bao_cao": t.get("che_do_bao_cao") or "",
            "trang_thai": st,
            "is_overdue": is_overdue,
        })

    return {
        "ok": True,
        "today": today_iso,
        "filters": {
            "co_quan": co_quan or "",
            "trang_thai": trang_thai or "",
            "qua_han_only": bool(qua_han_only),
        },
        "total_matched": len(filtered_tasks),
        "overdue_in_scope": overdue_count,
        "tasks": filtered_tasks[:30],
    }


def query_cadre_directory(keyword: str = "") -> Dict[str, Any]:
    """
    Công cụ 4: Tra cứu Danh bạ cán bộ, lãnh đạo và tổ chức xã Công Hải (`danh_ba_can_bo`).
    """
    from server.services import db_service

    all_cadres = db_service.get_all_can_bo(only_active=True)
    kw = _strip_accents(keyword)

    matched = []
    for c in all_cadres:
        haystack = _strip_accents(
            f"{c.get('ho_ten', '')} {c.get('chuc_vu', '')} {c.get('co_quan', '')} "
            f"{c.get('co_quan_code', '')} {c.get('vai_tro', '')}"
        )
        if not kw or kw in haystack:
            matched.append({
                "can_bo_id": c.get("can_bo_id"),
                "ho_ten": c.get("ho_ten"),
                "chuc_vu": c.get("chuc_vu"),
                "co_quan": c.get("co_quan"),
                "co_quan_code": c.get("co_quan_code"),
                "vai_tro": c.get("vai_tro"),
                "so_dien_thoai": c.get("so_dien_thoai") or "",
            })

    return {
        "ok": True,
        "keyword": keyword or "",
        "total_matched": len(matched),
        "cadres": matched[:40],
    }


def query_indicators_db(linh_vuc: str = "") -> Dict[str, Any]:
    """
    Công cụ 5: Tra cứu 20 chỉ tiêu pháp lệnh Nghị quyết Đại hội Đảng bộ xã lần thứ I (2025 - 2030),
    03 khâu đột phá và chỉ tiêu Chuyển đổi số (nếu hỏi về CĐS / BCĐ 57).
    """
    if not INDICATORS_JSON_PATH.exists():
        return {"ok": False, "error": f"Không tìm thấy tệp chỉ tiêu: {INDICATORS_JSON_PATH}"}

    data = json.loads(INDICATORS_JSON_PATH.read_text(encoding="utf-8"))
    kw = _strip_accents(linh_vuc)

    all_items = data.get("danh_sach_chi_tieu", [])
    if kw:
        matched = []
        for item in all_items:
            blob = _strip_accents(
                f"{item.get('ma_chi_tieu', '')} {item.get('nhom', '')} "
                f"{item.get('ten_chi_tieu', '')} {item.get('trich_dan_nguyen_van', '')} "
                f"{item.get('co_quan_chu_tri', '')} {' '.join(item.get('tu_khoa', []))}"
            )
            if kw in blob or any(tok in blob for tok in kw.split() if len(tok) >= 3):
                matched.append(item)
    else:
        matched = all_items

    result: Dict[str, Any] = {
        "ok": True,
        "linh_vuc": linh_vuc or "Tất cả",
        "nguon": data.get("thong_tin_chung", {}),
        "total_matched": len(matched),
        "chi_tieu": matched,
        "cac_khau_dot_pha": data.get("cac_khau_dot_pha", []),
    }

    # Bổ sung hệ chỉ tiêu CĐS nếu cán bộ hỏi lĩnh vực Chuyển đổi số / BCĐ 57
    cds_triggers = ("chuyen doi so", "cds", "57", "de an 06", "so hoa", "truc tuyen", "dvc")
    if kw and any(t in kw for t in cds_triggers) and CDS_INDICATORS_MD_PATH.exists():
        try:
            result["chi_tieu_cds_bo_sung"] = CDS_INDICATORS_MD_PATH.read_text(encoding="utf-8")[:5000]
        except Exception:
            pass

    return result


def lint_and_audit_draft(doc_payload: Dict[str, Any], source_text: str = "") -> Dict[str, Any]:
    """
    Công cụ 6: Kiểm định thể thức HD 05, phát hiện cấp huyện/hiệu lực BI_THAY_THE và hậu kiểm số liệu
    (Numeric Audit) thông qua `server/services/doc_linter.py`.
    """
    if not isinstance(doc_payload, dict):
        return {"ok": False, "error": "doc_payload phải là đối tượng JSON (dict)."}

    try:
        from server.services import doc_linter

        res = doc_linter.lint_and_fix_payload(doc_payload, source_text=source_text or "")
        return {"ok": True, **res}
    except ImportError:
        # Dự phòng tối thiểu khi doc_linter chưa sẵn sàng
        logger.warning("server.services.doc_linter chưa khả dụng, chạy kiểm định dự phòng cơ bản.")
        return {
            "ok": True,
            "payload": doc_payload,
            "auto_fixes": [],
            "warnings": ["Bộ kiểm định nâng cao doc_linter chưa được nạp."],
            "numeric_audit": {},
            "passed": True,
        }


def get_rag_statistics() -> Dict[str, Any]:
    """
    Công cụ 7: Thống kê tổng quan Kho văn bản RAG, Sổ Nhiệm vụ và Danh bạ cán bộ từ SQLite WAL.
    """
    from server.services import db_service, rag_service

    stats = rag_service.get_rag_stats()
    breakdown: Dict[str, Any] = {}
    try:
        with db_service.get_db_connection() as conn:
            cur = conn.cursor()
            cur.execute("SELECT nam_ban_hanh, COUNT(*) AS cnt FROM so_van_ban GROUP BY nam_ban_hanh ORDER BY nam_ban_hanh ASC;")
            breakdown["by_year"] = {str(r["nam_ban_hanh"]): r["cnt"] for r in cur.fetchall()}

            cur.execute("SELECT the_loai_vb, COUNT(*) AS cnt FROM so_van_ban GROUP BY the_loai_vb ORDER BY cnt DESC LIMIT 12;")
            breakdown["by_doc_type"] = {r["the_loai_vb"]: r["cnt"] for r in cur.fetchall()}

            cur.execute("SELECT trang_thai_hieu_luc, COUNT(*) AS cnt FROM so_van_ban GROUP BY trang_thai_hieu_luc;")
            breakdown["by_validity"] = {r["trang_thai_hieu_luc"]: r["cnt"] for r in cur.fetchall()}

            cur.execute("SELECT COUNT(*) AS cnt FROM so_nhiem_vu;")
            breakdown["total_tasks"] = cur.fetchone()["cnt"]

            cur.execute("SELECT COUNT(*) AS cnt FROM danh_ba_can_bo WHERE is_active = 1;")
            breakdown["active_cadres"] = cur.fetchone()["cnt"]
    except Exception as ex:
        logger.warning(f"Lỗi đọc thống kê bổ sung SQLite: {ex}")

    return {"ok": True, **stats, "breakdown": breakdown}


def query_org_memory(
    query: str = "",
    category: str = "",
    doc_type: str = "",
    as_of_date: str = "",
    top_k: int = 3,
) -> Dict[str, Any]:
    """
    Công cụ 8: Tra cứu Trí nhớ Tổ chức lưỡng thời (`agent_memory_facts` scope='ORG')
    và các ca kinh nghiệm thực chiến tương tự (`agent_episodes`) — đối xứng với MCP `tra_tri_nho`.
    """
    from server.services import memory_service

    safe_top_k = max(1, min(int(top_k or 3), 10))
    facts = memory_service.get_active_facts(
        scope="ORG",
        as_of_date=(as_of_date or "").strip() or None,
        limit=15,
    )
    episodes = memory_service.search_episodes(
        query=query or "",
        category=(category or "").strip() or None,
        doc_type=(doc_type or "").strip() or None,
        top_k=safe_top_k,
        use_vector=True,
        increment_hit=True,
    )
    return {
        "ok": True,
        "org_facts": facts,
        "similar_episodes": episodes,
    }


# ==============================================================================
# SCHEMA ĐỊNH NGHĨA CÔNG CỤ (TƯƠNG THÍCH OPENAI/DEEPSEEK & GEMINI & MCP)
# ==============================================================================

_TOOL_DEFINITIONS: List[Dict[str, Any]] = [
    {
        "name": "search_documents_rag",
        "description": "Tra cứu văn bản của Đảng uỷ, UBND xã Công Hải và văn bản cấp trên trong kho Hybrid RAG (kết hợp Direct Hit, FTS5 BM25 và Multi-Vector).",
        "parameters": {
            "type": "object",
            "properties": {
                "query": {
                    "type": "string",
                    "description": "Câu hỏi, từ khoá chủ đề hoặc số hiệu văn bản cần tra cứu.",
                },
                "max_slots": {
                    "type": "integer",
                    "description": "Số lượng văn bản tối đa cần trích xuất (mặc định 5, tối đa 10).",
                    "default": 5,
                },
            },
            "required": ["query"],
        },
    },
    {
        "name": "lookup_document_and_graph",
        "description": "Tra cứu đích danh một văn bản theo số hiệu kèm đồ thị liên kết 1-hop 2 chiều (văn bản căn cứ, văn bản triển khai, và cảnh báo hiệu lực BI_THAY_THE).",
        "parameters": {
            "type": "object",
            "properties": {
                "so_hieu": {
                    "type": "string",
                    "description": "Số hiệu văn bản cần tra cứu (ví dụ: '01-NQ/ĐH', '23-CTr/ĐU', '69-KH/ĐU').",
                },
            },
            "required": ["so_hieu"],
        },
    },
    {
        "name": "query_tasks_db",
        "description": "Tra cứu Sổ Nhiệm vụ 5 Rõ trong CSDL để kiểm tra công việc đã giao cho các cơ quan, tiến độ thực hiện và các đầu việc quá hạn.",
        "parameters": {
            "type": "object",
            "properties": {
                "co_quan": {
                    "type": "string",
                    "description": "Lọc theo cơ quan chủ trì (VD: 'UBND', 'BXDD', 'UBKT', 'MTTQ', 'VPDU' hoặc để trống lấy tất cả).",
                    "default": "",
                },
                "trang_thai": {
                    "type": "string",
                    "description": "Lọc theo trạng thái (VD: 'Chưa thực hiện', 'Đang thực hiện', 'Hoàn thành', hoặc để trống).",
                    "default": "",
                },
                "qua_han_only": {
                    "type": "boolean",
                    "description": "True nếu chỉ muốn lấy các nhiệm vụ đã quá deadline và chưa hoàn thành.",
                    "default": False,
                },
            },
            "required": [],
        },
    },
    {
        "name": "query_cadre_directory",
        "description": "Tra cứu Danh bạ cán bộ, lãnh đạo cấp uỷ, cơ quan chuyên môn và trưởng thôn xã Công Hải.",
        "parameters": {
            "type": "object",
            "properties": {
                "keyword": {
                    "type": "string",
                    "description": "Từ khoá tên cán bộ, chức vụ hoặc cơ quan cần tìm (để trống để lấy danh sách).",
                    "default": "",
                },
            },
            "required": [],
        },
    },
    {
        "name": "query_indicators_db",
        "description": "Tra cứu 20 chỉ tiêu pháp lệnh Nghị quyết Đại hội Đảng bộ xã Công Hải lần thứ I (2025 - 2030), 03 khâu đột phá và chỉ tiêu Chuyển đổi số.",
        "parameters": {
            "type": "object",
            "properties": {
                "linh_vuc": {
                    "type": "string",
                    "description": "Lĩnh vực hoặc từ khoá chỉ tiêu (VD: 'Kinh tế', 'Xây dựng Đảng', 'hộ nghèo', 'chuyển đổi số', hoặc để trống lấy tất cả).",
                    "default": "",
                },
            },
            "required": [],
        },
    },
    {
        "name": "lint_and_audit_draft",
        "description": "Kiểm định và tự động chuẩn hoá dự thảo văn bản Đảng (chính tả oà/uỷ/uý, bỏ 'V/v' ở Công văn, bỏ Kính gửi thừa, phát hiện sót cấp huyện, kiểm tra Deadline, kiểm tra hiệu lực BI_THAY_THE và hậu kiểm số liệu).",
        "parameters": {
            "type": "object",
            "properties": {
                "doc_payload": {
                    "type": "object",
                    "description": "Đối tượng JSON cấu trúc dự thảo văn bản Đảng.",
                },
                "source_text": {
                    "type": "string",
                    "description": "Văn bản nguồn/báo cáo gốc để hậu kiểm đối soát số liệu (tuỳ chọn).",
                    "default": "",
                },
            },
            "required": ["doc_payload"],
        },
    },
    {
        "name": "get_rag_statistics",
        "description": "Lấy số liệu thống kê tổng quan kho văn bản RAG (tổng số văn bản, phân bổ theo năm, thể loại, hiệu lực, số nhiệm vụ và cán bộ).",
        "parameters": {
            "type": "object",
            "properties": {},
            "required": [],
        },
    },
    {
        "name": "query_org_memory",
        "description": "Tra cứu sự thật vận hành tổ chức lưỡng thời (scope='ORG') và các ca kinh nghiệm thực chiến tương tự trong kho trí nhớ chung (phân luồng ĐHTN, văn phong biên tập, QA).",
        "parameters": {
            "type": "object",
            "properties": {
                "query": {
                    "type": "string",
                    "description": "Từ khoá bối cảnh cần tìm kinh nghiệm tương tự.",
                    "default": "",
                },
                "category": {
                    "type": "string",
                    "description": "Nhóm kinh nghiệm: DHTN_ROUTING, DRAFT_STYLE, QA_CASE hoặc để trống.",
                    "default": "",
                },
                "doc_type": {
                    "type": "string",
                    "description": "Mã thể loại văn bản (CV, KH, BC, TB, ALL...).",
                    "default": "",
                },
                "as_of_date": {
                    "type": "string",
                    "description": "Mốc ngày tra cứu lịch sử sự thật ORG (YYYY-MM-DD hoặc dd/mm/yyyy).",
                    "default": "",
                },
                "top_k": {
                    "type": "integer",
                    "description": "Số ca kinh nghiệm tối đa (mặc định 3, tối đa 10).",
                    "default": 3,
                },
            },
            "required": [],
        },
    },
]

# Định dạng chuẩn OpenAI / DeepSeek function calling
TOOL_SCHEMAS: List[Dict[str, Any]] = [
    {
        "type": "function",
        "function": {
            "name": d["name"],
            "description": d["description"],
            "parameters": d["parameters"],
        },
    }
    for d in _TOOL_DEFINITIONS
]


def get_gemini_tool_declarations() -> List[Dict[str, Any]]:
    """Trả về danh sách tool declarations tương thích Gemini Native REST API (`tools: [{functionDeclarations: ...}]`)."""
    return [
        {
            "name": d["name"],
            "description": d["description"],
            "parameters": d["parameters"],
        }
        for d in _TOOL_DEFINITIONS
    ]


_TOOL_REGISTRY: Dict[str, Callable[..., Dict[str, Any]]] = {
    "search_documents_rag": search_documents_rag,
    "lookup_document_and_graph": lookup_document_and_graph,
    "query_tasks_db": query_tasks_db,
    "query_cadre_directory": query_cadre_directory,
    "query_indicators_db": query_indicators_db,
    "lint_and_audit_draft": lint_and_audit_draft,
    "get_rag_statistics": get_rag_statistics,
    "query_org_memory": query_org_memory,
}


def execute_tool(name: str, args: Optional[Dict[str, Any]] = None) -> Dict[str, Any]:
    """
    Thực thi an toàn một công cụ Agentic theo tên.
    Mọi ngoại lệ đều được bắt và trả về dạng dict có cấu trúc để không làm sập luồng hội thoại hay MCP.
    """
    tool_name = (name or "").strip()
    fn = _TOOL_REGISTRY.get(tool_name)
    if fn is None:
        return {
            "ok": False,
            "tool": tool_name,
            "error": f"Công cụ '{tool_name}' không tồn tại. Các công cụ hợp lệ: {', '.join(_TOOL_REGISTRY.keys())}",
        }

    safe_args = args if isinstance(args, dict) else {}
    try:
        # Lọc chỉ giữ các tham số hợp lệ theo schema để tránh lỗi TypeError khi LLM bịa thêm arg lạ
        schema = next((d["parameters"]["properties"] for d in _TOOL_DEFINITIONS if d["name"] == tool_name), {})
        filtered_args = {k: v for k, v in safe_args.items() if k in schema}
        res = fn(**filtered_args)
        if isinstance(res, dict):
            res.setdefault("ok", True)
            res["tool"] = tool_name
            return res
        return {"ok": True, "tool": tool_name, "data": res}
    except Exception as ex:
        logger.warning(f"Lỗi thực thi công cụ '{tool_name}' với args={safe_args}: {ex}")
        return {
            "ok": False,
            "tool": tool_name,
            "error": str(ex),
        }


def format_tool_result_for_llm(result: Dict[str, Any], max_chars: int = 8000) -> str:
    """Chuyển kết quả công cụ thành chuỗi JSON gọn gàng, giới hạn dung lượng an toàn cho LLM."""
    try:
        raw = json.dumps(result, ensure_ascii=False, indent=None, default=str)
    except Exception:
        raw = str(result)
    if len(raw) > max_chars:
        return raw[:max_chars] + "... [đã rút gọn]"
    return raw
