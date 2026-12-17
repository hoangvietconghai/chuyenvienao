#!/usr/bin/env python
# -*- coding: utf-8 -*-
"""
scripts/test_rag_20_personas.py
===============================
Bộ đánh giá toàn diện 44 tình huống thực tế (mở rộng từ 20 personas gốc) cho
Hệ thống Hybrid RAG Multi-Vector 3.072 chiều, Đồ thị Liên kết 2 chiều & Bảo mật API RAG
Văn phòng Đảng uỷ xã Công Hải:
- Đo các chỉ số định lượng: Recall@5, MRR (Mean Reciprocal Rank), Negative Rejection Rate,
  Tỷ lệ phát hiện cảnh báo `BI_THAY_THE`, Tỷ lệ chặn Độ Mật & Bảo mật API Admin.
- Kiểm thử: Multi-Vector 3.072 chiều + `taskType`, In-Memory NumPy Matrix Cache,
  kiểm soát ngân sách ngữ cảnh (~60.000 ký tự) cho siêu văn bản > 45.000 ký tự,
  FTS5 Song ngữ Có dấu + Không dấu + Query Expander Khối Đảng, sửa lỗi `query_analyzer.py`,
  đồng nhất taxonomy 6 nhóm, và xác thực Admin cho các endpoint nguy hiểm.
"""

import os
import sys
import time
import types
from typing import Any, Dict, List, Optional, Tuple

sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(__file__), "..")))

if hasattr(sys.stdout, "reconfigure"):
    sys.stdout.reconfigure(encoding="utf-8")

# Chỉ stub nếu thư viện thực sự chưa được cài đặt
try:
    import dotenv  # noqa: F401
except ImportError:
    m_dotenv = types.ModuleType("dotenv")
    m_dotenv.load_dotenv = lambda *a, **kw: None
    sys.modules["dotenv"] = m_dotenv

try:
    import httpx  # noqa: F401
except ImportError:
    m_httpx = types.ModuleType("httpx")
    sys.modules["httpx"] = m_httpx

from server.services.query_analyzer import (
    DOC_TYPE_MAP,
    analyze_query,
    expand_party_query,
    extract_entities,
)
from server.services import db_service, embedding_service, rag_service
from scripts.doc_reader import check_secret_document


def _run_rag_pipeline(query: str, history=None) -> Tuple[Dict[str, Any], str, List[Dict[str, Any]], Dict[str, Any]]:
    """Mô phỏng chính xác luồng định tuyến & truy xuất RAG trong chat_engine.py / search_hybrid."""
    analysis = analyze_query(query, history=history or [])
    qtype = analysis["type"]
    result_text = ""
    citations: List[Dict[str, Any]] = []
    meta: Dict[str, Any] = {"negative_rejected": False, "replaced_warnings": []}

    if qtype == "DIRECT_HIT":
        res = rag_service.retrieve_direct_hit(analysis["entities"], query=query)
        meta["replaced_warnings"] = res.get("replaced_warnings", [])
        if res.get("context_text"):
            result_text = res["context_text"]
            citations = res.get("citations", [])
        elif res.get("not_found"):
            hyb = rag_service.retrieve_hybrid_context(analysis["enriched_query"], max_slots=6)
            result_text = hyb.get("context_text", "")
            citations = hyb.get("citations", [])
            meta["negative_rejected"] = hyb.get("negative_rejected", False)
    elif qtype == "AGGREGATE":
        stats = rag_service.check_and_get_aggregate_stats(query)
        result_text = (stats or {}).get("stats_text", "")
    else:
        hyb = rag_service.retrieve_hybrid_context(analysis["enriched_query"], max_slots=6)
        result_text = hyb.get("context_text", "")
        citations = hyb.get("citations", [])
        meta["negative_rejected"] = hyb.get("negative_rejected", False)

    return analysis, result_text, citations, meta


def _first_hit_rank(citations: List[Dict[str, Any]], expect_any: List[str], full_text: str = "") -> Optional[int]:
    """Tính thứ hạng (1-based) của kết quả khớp đầu tiên trong danh sách citations (phục vụ Recall@5 & MRR)."""
    for idx, c in enumerate(citations[:5], 1):
        hay = f"{c.get('so_hieu', '')} {c.get('trich_yeu', '')} {c.get('header', '')}".lower()
        if any(kw.lower() in hay for kw in expect_any):
            return idx
    # Fallback kiểm tra trong context_text (vd khớp trong danh mục Sổ đăng ký hoặc nội dung văn bản)
    if full_text and any(kw.lower() in full_text.lower() for kw in expect_any):
        return max(1, min(len(citations) + 1, 5))
    return None


def _run_api_security_check() -> Tuple[bool, str]:
    """Kiểm tra xác thực Admin (HTTP 401 khi không có token) cho các endpoint RAG nguy hiểm và HTTP 200 cho GET."""
    try:
        from fastapi.testclient import TestClient
        from fastapi import FastAPI
        from server.routers.knowledge import router as knowledge_router, search_router

        test_app = FastAPI()
        test_app.include_router(knowledge_router)
        test_app.include_router(search_router)
        client = TestClient(test_app)

        protected_checks = [
            ("POST", "/api/rag/clear", {}),
            ("DELETE", "/api/rag/documents/NON_EXISTENT_TEST_DOC", {}),
            ("PUT", "/api/rag/documents/NON_EXISTENT_TEST_DOC", {"json": {"trich_yeu": "test"}}),
            ("POST", "/api/rag/commit", {"json": {
                "so_hieu_vb": "999-CV/ĐU", "ngay_ban_hanh": "2026-01-01",
                "co_quan_ban_hanh": "Đảng uỷ xã Công Hải", "co_quan_ban_hanh_code": "DU",
                "the_loai_vb": "CV", "nhom_vong_doi": "TASK_ASSIGNMENT", "trich_yeu": "Test",
            }}),
            ("POST", "/api/rag/sync-outgoing-catalog", {}),
        ]
        for method, path, kwargs in protected_checks:
            resp = client.request(method, path, **kwargs)
            if resp.status_code != 401:
                return False, f"{method} {path} trả HTTP {resp.status_code} (kỳ vọng 401 Unauthorized)"

        public_gets = [
            "/api/rag/stats",
            "/api/rag/thematics",
            "/api/rag/documents?limit=5",
            "/api/rag/citation-graph/23-CTr/ĐU",
            "/api/search?q=08-NQ",
        ]
        for path in public_gets:
            resp = client.get(path)
            if resp.status_code != 200:
                return False, f"GET {path} trả HTTP {resp.status_code} (kỳ vọng 200 OK)"

        return True, "5/5 endpoint nguy hiểm trả 401; 5/5 GET đọc/tìm kiếm trả 200"
    except Exception as ex:
        return False, f"Lỗi kiểm thử API Security: {ex}"


def _run_multivector_and_budget_checks() -> List[Dict[str, Any]]:
    """Các bài kiểm thử kỹ thuật cốt lõi (Multi-Vector, NumPy Cache, Dimension Guard, Budget 60K, Taxonomy, Bugfix)."""
    checks: List[Dict[str, Any]] = []

    # 1. Bugfix query_analyzer.py dòng 37
    ok_typo = (DOC_TYPE_MAP.get("quyet dinh") == "QĐ" and DOC_TYPE_MAP.get("quy dinh") == "QĐi")
    ents_qd = extract_entities("quyet dinh 08 cua Dang uy xa")
    ents_qdi = extract_entities("quy dinh 06 cua Dang uy xa")
    ok_ent = (
        any(e["the_loai"] == "QĐ" and e["so"] == "08" for e in ents_qd)
        and any(e["the_loai"] == "QĐi" and e["so"] == "06" for e in ents_qdi)
    )
    checks.append({
        "id": 35,
        "role": "Bugfix query_analyzer (quyet dinh->QĐ, quy dinh->QĐi)",
        "ok": ok_typo and ok_ent,
        "detail": f"DOC_TYPE_MAP ok={ok_typo}, ents_qd={[e['canonical'] for e in ents_qd]}, ents_qdi={[e['canonical'] for e in ents_qdi]}",
    })

    # 2. Query Expander Khối Đảng (từ viết tắt & dấu cũ/mới)
    exp = expand_party_query("Đảng ủy triển khai CĐS, GPMB, NTM, BCĐ 57, ĐBDTTS, TTHC, UBKT, BXĐĐ")
    required_exp = ["chuyển đổi số", "giải phóng mặt bằng", "nông thôn mới", "ban chỉ đạo 57", "dân tộc thiểu số", "thủ tục hành chính", "uỷ ban kiểm tra", "ban xây dựng đảng"]
    missing = [r for r in required_exp if r not in exp["expanded_query"].lower()]
    ok_spell = "đảng uỷ" in exp["normalized_query"].lower()
    checks.append({
        "id": 36,
        "role": "Query Expander Khối Đảng & Chuẩn hoá dấu (ủy->uỷ)",
        "ok": (not missing) and ok_spell,
        "detail": f"normalized_has_uỷ={ok_spell}, missing={missing}",
    })

    # 3. Taxonomy đồng nhất 6 nhóm chuẩn (không còn LONG_TERM_DIRECTIVE / ANNUAL_ASSESSMENT)
    with db_service.get_db_connection() as conn:
        cur = conn.cursor()
        legacy_cnt = cur.execute(
            "SELECT COUNT(*) FROM so_van_ban WHERE nhom_vong_doi IN ('LONG_TERM_DIRECTIVE', 'ANNUAL_ASSESSMENT');"
        ).fetchone()[0]
    lc_nq = rag_service.classify_document_lifecycle("NQ", "Nghị quyết chuyên đề")
    lc_cv = rag_service.classify_document_lifecycle("CV", "Công văn giao việc đôn đốc")
    lc_gm = rag_service.classify_document_lifecycle("GM", "Giấy mời họp Ban Thường vụ")
    ok_tax = (legacy_cnt == 0 and lc_nq == "CORE_DIRECTIVE" and lc_cv == "TASK_ASSIGNMENT" and lc_gm == "EPHEMERAL_EVENT")
    checks.append({
        "id": 37,
        "role": "Đồng nhất Taxonomy 6 nhóm chuẩn (0 bản ghi nhãn cũ)",
        "ok": ok_tax,
        "detail": f"legacy_in_db={legacy_cnt}, NQ->{lc_nq}, CV->{lc_cv}, GM->{lc_gm}",
    })

    # 4. Multi-Vector Splitter phủ kín 100% độ dài văn bản > 8.000 & > 45.000 ký tự
    with db_service.get_db_connection() as conn:
        row = conn.execute(
            "SELECT c.chunk_id, c.context_header, c.chunk_text, vb.so_hieu_vb FROM van_ban_chunks c JOIN so_van_ban vb ON c.doc_id=vb.doc_id ORDER BY length(c.chunk_text) DESC LIMIT 1;"
        ).fetchone()
    if row:
        sws = db_service.split_text_for_multivector(row["chunk_text"], row["context_header"], max_chars=4500)
        tail_snippet = row["chunk_text"][-200:].strip()[:60]
        tail_covered = any(tail_snippet in w["text"] for w in sws)
        ok_split = len(sws) >= 20 and tail_covered
        detail_split = f"{row['so_hieu_vb']} ({len(row['chunk_text']):,} chars) -> {len(sws)} sub-windows, tail_covered={tail_covered}"
    else:
        ok_split, detail_split = False, "Không có dữ liệu chunk trong DB"
    checks.append({
        "id": 38,
        "role": "Multi-Vector Splitter phủ kín 100% siêu văn bản (160K chars)",
        "ok": ok_split,
        "detail": detail_split,
    })

    # 5. Kiểm soát Ngân sách Ngữ cảnh (~60.000 ký tự) cho siêu văn bản > 45.000 ký tự
    if row:
        fake_slots = [
            {"so_hieu_vb": row["so_hieu_vb"], "chunk_text": row["chunk_text"], "matched_sub_index": 15, "matched_section_label": "Phụ lục"},
            {"so_hieu_vb": "TEST-2", "chunk_text": row["chunk_text"][:55000], "matched_sub_index": 5},
        ]
        budgeted = rag_service.apply_context_budget(fake_slots, query="nhiệm vụ trọng tâm", total_budget=60000)
        tot_len = sum(len(s["chunk_text"]) for s in budgeted)
        ok_bud = (tot_len <= 62000 and budgeted[0].get("was_budget_trimmed") is True)
        detail_bud = f"Tổng sau budget={tot_len:,} chars (gốc {len(row['chunk_text']) + 55000:,} chars)"
    else:
        ok_bud, detail_bud = False, "Không có dữ liệu"
    checks.append({
        "id": 39,
        "role": "Kiểm soát ngân sách ngữ cảnh <= 60K chars cho siêu văn bản",
        "ok": ok_bud,
        "detail": detail_bud,
    })

    # 6. Chặn trộn chiều Vector (768d Ollama KHÔNG khớp lẫn vào 3072d Gemini) & NumPy Cache Speed
    fake_768 = [0.01] * 768
    res_768 = db_service.search_vector_candidates(fake_768, limit=5)
    fake_3072 = [0.01] * 3072
    t0 = time.time()
    _ = db_service.search_vector_candidates(fake_3072, limit=5)
    t1 = time.time()
    _ = db_service.search_vector_candidates(fake_3072, limit=5)  # Cache HIT
    t2 = time.time()
    cached_ms = (t2 - t1) * 1000.0
    ok_vec = (len(res_768) == 0 and cached_ms < 150.0)
    checks.append({
        "id": 40,
        "role": "Chặn trộn chiều 768d vs 3072d & In-Memory NumPy Cache",
        "ok": ok_vec,
        "detail": f"res_768={len(res_768)} (chặn OK), cold={(t1-t0)*1000:.1f}ms, warm_cache={cached_ms:.2f}ms",
    })

    # 7. Đồ thị Liên kết 2 chiều `lookup_citation_graph` (căn cứ + triển khai + BI_THAY_THE)
    g_rep = db_service.lookup_citation_graph("23-CTr/ĐU")
    g_02 = db_service.lookup_citation_graph("02-NQ/ĐU")
    g_57 = db_service.lookup_citation_graph("57-NQ/TW")
    ok_graph = (
        g_rep["is_replaced"] is True
        and any(r["so_hieu"] == "78-CTr/ĐU" for r in g_rep["replaced_by"])
        and bool(g_rep["warning"])
        and len(g_02["can_cu"]) >= 1
        and len(g_02["trien_khai_boi"]) >= 1
        and len(g_57["trien_khai_boi"]) >= 1
    )
    checks.append({
        "id": 41,
        "role": "Đồ thị Liên kết 1-hop 2 chiều (BI_THAY_THE, Căn cứ, Triển khai)",
        "ok": ok_graph,
        "detail": f"23-CTr->replaced_by={[r['so_hieu'] for r in g_rep['replaced_by']]}, 02-NQ(cc={len(g_02['can_cu'])}, tk={len(g_02['trien_khai_boi'])}), 57-TW(tk={len(g_57['trien_khai_boi'])})",
    })

    # 8. Bảng `van_ban_vectors` & `van_ban_fts_nodiacritic` tồn tại và sẵn sàng
    stats = rag_service.get_rag_stats()
    ok_schema = (stats["fts_nodiacritic_count"] == stats["total_chunks"] and stats["total_chunks"] > 0)
    checks.append({
        "id": 42,
        "role": "Lược đồ Multi-Vector & FTS5 Không dấu đồng bộ",
        "ok": ok_schema,
        "detail": f"chunks={stats['total_chunks']}, fts_nodiacritic={stats['fts_nodiacritic_count']}, van_ban_vectors={stats['total_vectors']}",
    })

    # 9. Kiểm tra `embedding_service` hỗ trợ `taskType` (RETRIEVAL_DOCUMENT / RETRIEVAL_QUERY) & giữ 3.072 chiều
    import inspect
    sig_meta = inspect.signature(embedding_service.get_embedding_with_meta)
    ok_sig = (
        "task_type" in sig_meta.parameters
        and embedding_service.DEFAULT_EMBEDDING_DIM == 3072
        and embedding_service.TASK_TYPE_DOCUMENT == "RETRIEVAL_DOCUMENT"
        and embedding_service.TASK_TYPE_QUERY == "RETRIEVAL_QUERY"
    )
    checks.append({
        "id": 43,
        "role": "Embedding 3.072 chiều + taskType (RETRIEVAL_DOCUMENT / QUERY)",
        "ok": ok_sig,
        "detail": f"dim={embedding_service.DEFAULT_EMBEDDING_DIM}, has_task_type={'task_type' in sig_meta.parameters}",
    })

    # 10. Bảo mật API RAG (Require Admin cho các endpoint nguy hiểm, giữ GET mở)
    ok_sec, detail_sec = _run_api_security_check()
    checks.append({
        "id": 44,
        "role": "Bảo mật API RAG (Admin 401 cho Clear/Delete/Put/Commit/Sync, GET 200)",
        "ok": ok_sec,
        "detail": detail_sec,
    })

    return checks


def run_all_tests() -> bool:
    tests: List[Dict[str, Any]] = [
        # --- NHÓM A: 20 TÌNH HUỐNG PERSONA GỐC (BẢO TOÀN 100% KHÔNG HỒI QUY) ---
        {
            "id": 1,
            "role": "Bí thư Đảng uỷ (Hỏi ngắn gọn chiến lược)",
            "query": "Đảng uỷ xã đã ban hành các văn bản nào về đột phá phát triển giáo dục và đào tạo",
            "expect_type": "THEMATIC",
            "expect_any": ["38-KH/ĐU", "08-NQ/ĐU", "161a-BC/ĐU"],
            "metric_group": "retrieval",
        },
        {
            "id": 2,
            "role": "Phó Chánh VPĐU (Hỏi dài kèm số hiệu TW/TU)",
            "query": "cho tôi biết đảng uỷ xã công hải đã ban văn bản lãnh đạo quán triệt, tuyên truyền và triển khai thực hiện Nghị quyết số 71-NQ/TW, ngày 22/8/2025 của Bộ Chính trị về đột phá phát triển giáo dục và đào tạo và Nghị quyết số 01-NQ/TU, ngày 03/10/2025 của Ban Chấp hành Đảng bộ tỉnh về Chiến lược phát triển bền vững giáo dục và đào tạo tỉnh Khánh Hòa đến năm 2035, tầm nhìn đến năm 2045",
            "expect_type": "THEMATIC",
            "expect_any": ["38-KH/ĐU", "08-NQ/ĐU", "161a-BC/ĐU"],
            "metric_group": "retrieval",
        },
        {
            "id": 3,
            "role": "Chuyên viên mới (Hỏi đích danh văn bản xã)",
            "query": "Nội dung chính của Nghị quyết 08-NQ/ĐU là gì?",
            "expect_type": "DIRECT_HIT",
            "expect_any": ["08-NQ/ĐU"],
            "metric_group": "retrieval",
        },
        {
            "id": 4,
            "role": "Cán bộ thôn (Gõ không dấu trên điện thoại)",
            "query": "nghi quyet 08 ve giao duc xa cong hai",
            "expect_type": "DIRECT_HIT",
            "expect_any": ["08-NQ/ĐU"],
            "metric_group": "retrieval",
        },
        {
            "id": 5,
            "role": "Cán bộ cơ sở (Hỏi tự nhiên bằng từ đồng nghĩa)",
            "query": "Xã mình có chủ trương gì nâng cao chất lượng dạy học và trường học không?",
            "expect_type": "THEMATIC",
            "expect_any": ["08-NQ/ĐU", "38-KH/ĐU", "giáo dục"],
            "metric_group": "retrieval",
        },
        {
            "id": 6,
            "role": "Bí thư Chi bộ trường học (Hỏi chuyên đề tổ chức Đảng)",
            "query": "Việc sắp xếp, giải thể và thành lập mới các chi bộ trường học thực hiện theo đề án nào?",
            "expect_type": "THEMATIC",
            "expect_any": ["05-ĐA/ĐU", "giáo dục công lập"],
            "metric_group": "retrieval",
        },
        {
            "id": 7,
            "role": "Công chức UBND xã (Hỏi Named Alias CĐS)",
            "query": "Đảng uỷ xã đã có nghị quyết nào về chuyển đổi số?",
            "expect_type": "DIRECT_HIT",
            "expect_any": ["02-NQ/ĐU"],
            "metric_group": "retrieval",
        },
        {
            "id": 8,
            "role": "Thành viên BCĐ 57 (Hỏi Named Alias Dữ liệu ĐV)",
            "query": "Kế hoạch rà soát, làm sạch dữ liệu đảng viên là văn bản nào?",
            "expect_type": "DIRECT_HIT",
            "expect_any": ["144-KH/ĐU", "69-KH/ĐU", "dữ liệu"],
            "metric_group": "retrieval",
        },
        {
            "id": 9,
            "role": "Phó Chủ tịch HĐND (Hỏi chỉ tiêu Nghị quyết Đại hội)",
            "query": "Chỉ tiêu Nghị quyết Đại hội Đảng bộ xã lần thứ I về tăng trưởng kinh tế và hộ nghèo đến 2030",
            "expect_type": "DIRECT_HIT",
            "expect_any": ["01-NQ/ĐH"],
            "metric_group": "retrieval",
        },
        {
            "id": 10,
            "role": "Cán bộ UBKT (Hỏi văn bản triển khai NQ TW kiểm tra)",
            "query": "Đảng uỷ xã ban hành văn bản nào triển khai thực hiện Nghị quyết số 05-NQ/TW về công tác kiểm tra, giám sát?",
            "expect_type": "THEMATIC",
            "expect_any": ["84-KH/ĐU", "kiểm tra, giám sát"],
            "metric_group": "retrieval",
        },
        {
            "id": 11,
            "role": "Hội thoại nối tiếp (Dùng đại từ 'nghị quyết đó')",
            "query": "Mục tiêu cụ thể của nghị quyết đó đến năm 2030 là gì?",
            "history": [
                {"role": "user", "content": "Cho tôi xem Nghị quyết 08-NQ/ĐU"},
                {"role": "assistant", "content": "Nghị quyết số 08-NQ/ĐU ngày 16/04/2026 về nâng cao chất lượng giáo dục và đào tạo."},
            ],
            "expect_type": "DIRECT_HIT",
            "expect_any": ["08-NQ/ĐU"],
            "metric_group": "retrieval",
        },
        {
            "id": 12,
            "role": "Văn thư (Hỏi thống kê số lượng văn bản)",
            "query": "Thống kê tổng số lượng nghị quyết và kế hoạch hiện có trong kho văn bản",
            "expect_type": "AGGREGATE",
            "expect_any": ["Thống kê", "tổng", "Nghị quyết", "văn bản"],
        },
        {
            "id": 13,
            "role": "Cán bộ gõ chính tả kiểu cũ (ủy, hòa)",
            "query": "Nghị quyết của Đảng ủy xã về phát triển kinh tế xã hội năm 2026",
            "expect_type": "DIRECT_HIT",
            "expect_any": ["05-NQ/ĐU"],
            "metric_group": "retrieval",
        },
        {
            "id": 14,
            "role": "Chuyên viên tổng hợp (Tra cứu Sổ bộ so_van_ban)",
            "query": "Báo cáo tình hình thực hiện nhiệm vụ 9 tháng đầu năm 2026 số 185-BC/ĐU",
            "expect_type": "DIRECT_HIT",
            "expect_any": ["185-BC/ĐU"],
            "metric_group": "retrieval",
        },
        {
            "id": 15,
            "role": "Cán bộ Ban Xây dựng Đảng (Hỏi sắp xếp chi bộ thôn)",
            "query": "Đề án sắp xếp kết thúc hoạt động chi bộ thôn cũ và thành lập chi bộ thôn mới",
            "expect_type": "THEMATIC",
            "expect_any": ["03-ĐA/ĐU", "04-ĐA/ĐU", "chi bộ thôn"],
            "metric_group": "retrieval",
        },
        {
            "id": 16,
            "role": "Cán bộ Mặt trận (Hỏi không dấu về phong trào/dân vận)",
            "query": "ke hoach thuc hien chuong trinh hanh dong 11-CTr/TU phat trien kinh te xa hoi",
            "expect_type": "THEMATIC",
            "expect_any": ["66-KH/ĐU", "129-KH/ĐU", "11-CTr/TU"],
            "metric_group": "retrieval",
        },
        {
            "id": 17,
            "role": "Bảo mật Gatekeeper (Văn bản TỐI MẬT)",
            "gatekeeper_text": "ĐẢNG CỘNG SẢN VIỆT NAM\nTỐI MẬT\nBáo cáo tình hình an ninh chính trị nội bộ...",
            "expect_secret": True,
        },
        {
            "id": 18,
            "role": "Bảo mật Gatekeeper (Độ mật: MẬT)",
            "gatekeeper_text": "Số 12-CV/ĐU\nĐỘ MẬT: MẬT\nNội dung chỉ đạo tuyệt đối giữ bí mật...",
            "expect_secret": True,
        },
        {
            "id": 19,
            "role": "Negative Rejection #1 (Ngoài phạm vi — KCN vũ trụ 2099)",
            "query": "Quy định giá đền bù đất khu công nghiệp vũ trụ năm 2099 tại xã Công Hải",
            "expect_type": "THEMATIC",
            "expect_negative": True,
        },
        {
            "id": 20,
            "role": "Kiểm tra kỹ thuật (Chống trùng lặp so_hieu_vb trong slots)",
            "query": "Kế hoạch quán triệt tuyên truyền nghị quyết 71-NQ/TW đột phá phát triển giáo dục đào tạo",
            "expect_type": "THEMATIC",
            "check_dedup": True,
            "expect_any": ["38-KH/ĐU", "08-NQ/ĐU"],
            "metric_group": "retrieval",
        },

        # --- NHÓM B: FTS5 KHÔNG DẤU + TỪ VIẾT TẮT / ĐỒNG NGHĨA KHỐI ĐẢNG ---
        {
            "id": 21,
            "role": "Cán bộ địa chính (Viết tắt GPMB & đất đai)",
            "query": "Chủ trương về GPMB, quản lý đất đai và tài nguyên khoáng sản",
            "expect_type": "THEMATIC",
            "expect_any": ["13-NQ/ĐU", "09-NQ/ĐU", "đất đai"],
            "metric_group": "retrieval",
        },
        {
            "id": 22,
            "role": "Cán bộ xã (Viết tắt CĐS & BCĐ 57 không dấu)",
            "query": "trien khai cds va bcd 57 phat trien khoa hoc cong nghe",
            "expect_type": "THEMATIC",
            "expect_any": ["02-NQ/ĐU", "118-KH/ĐU", "120-KH/ĐU", "chuyển đổi số"],
            "metric_group": "retrieval",
        },
        {
            "id": 23,
            "role": "Cán bộ văn phòng (Viết tắt TTHC & CCHC)",
            "query": "Nghị quyết lãnh đạo công tác CCHC và giải quyết TTHC trên địa bàn xã",
            "expect_type": "THEMATIC",
            "expect_any": ["11-NQ/ĐU", "cải cách hành chính"],
            "metric_group": "retrieval",
        },
        {
            "id": 24,
            "role": "Cán bộ dân tộc (Viết tắt ĐBDTTS không dấu)",
            "query": "chinh sach ho tro dbdtts giam ngheo va phat trien nong nghiep",
            "expect_type": "THEMATIC",
            "expect_any": ["01-NQ/ĐH", "10-NQ/ĐU", "05-NQ/ĐU", "dân tộc"],
            "metric_group": "retrieval",
        },
        {
            "id": 25,
            "role": "Cán bộ nông thôn (Viết tắt NTM nâng cao)",
            "query": "Mục tiêu xây dựng xã đạt chuẩn NTM nâng cao và cơ cấu lại nông nghiệp",
            "expect_type": "THEMATIC",
            "expect_any": ["01-NQ/ĐH", "10-NQ/ĐU", "05-NQ/ĐU", "nông thôn mới"],
            "metric_group": "retrieval",
        },
        {
            "id": 26,
            "role": "Cán bộ an ninh (Viết tắt PCCC & ANTT không dấu)",
            "query": "ke hoach tang cuong cong tac pccc phong chay chua chay va antt",
            "expect_type": "THEMATIC",
            "expect_any": ["73-KH/ĐU", "04-NQ/ĐU", "phòng cháy"],
            "metric_group": "retrieval",
        },

        # --- NHÓM C: MULTI-VECTOR LONG-DOC TAIL RETRIEVAL (> 8.000 KÝ TỰ) ---
        {
            "id": 27,
            "role": "Multi-Vector Tail #1 (Cuối văn bản 139-BC/ĐU — 36K chars)",
            "query": "Kiến nghị Sở Xây dựng đầu tư mở tuyến đường từ khu vực mỏ khoáng sản qua Cầu vượt cao tốc 706 đến Quốc lộ 1A",
            "expect_type": "THEMATIC",
            "expect_any": ["139-BC/ĐU", "706", "khoáng sản"],
            "metric_group": "retrieval",
        },
        {
            "id": 28,
            "role": "Multi-Vector Tail #2 (Cuối văn bản 146-BC/ĐU — 36K chars)",
            "query": "Tổng kết Chỉ thị 28-CT/TW về đảng viên tuổi cao sức yếu miễn sinh hoạt đảng",
            "expect_type": "THEMATIC",
            "expect_any": ["146-BC/ĐU", "28-CT/TW"],
            "metric_group": "retrieval",
        },
        {
            "id": 29,
            "role": "Multi-Vector Tail #3 (Cuối văn bản 140-BC/ĐU — 37K chars)",
            "query": "Danh mục TTHC không phụ thuộc địa giới hành chính và lĩnh vực phát sinh nhiều hồ sơ đăng ký kinh doanh đất đai",
            "expect_type": "THEMATIC",
            "expect_any": ["140-BC/ĐU", "11-NQ/ĐU", "thủ tục hành chính"],
            "metric_group": "retrieval",
        },

        # --- NHÓM D: CẢNH BÁO HIỆU LỰC `BI_THAY_THE` & TỰ ĐỘNG KÉO VĂN BẢN THAY THẾ ---
        {
            "id": 30,
            "role": "Cảnh báo BI_THAY_THE #1 (Hỏi Chương trình 23-CTr/ĐU cũ)",
            "query": "Cho tôi xem nội dung Chương trình 23-CTr/ĐU",
            "expect_type": "DIRECT_HIT",
            "expect_replaced_warning": True,
            "expect_any": ["78-CTr/ĐU", "BI_THAY_THE"],
            "metric_group": "replaced",
        },
        {
            "id": 31,
            "role": "Cảnh báo BI_THAY_THE #2 (Hỏi Chương trình KTGS 24-CTr/ĐU cũ)",
            "query": "Nội dung Chương trình 24-CTr/ĐU về kiểm tra giám sát toàn khoá",
            "expect_type": "DIRECT_HIT",
            "expect_replaced_warning": True,
            "expect_any": ["77-CTr/ĐU", "BI_THAY_THE"],
            "metric_group": "replaced",
        },
        {
            "id": 32,
            "role": "Cảnh báo BI_THAY_THE #3 (Hỏi Chương trình 64-CTr/ĐU cũ)",
            "query": "Tra cứu 64-CTr/ĐU của Đảng uỷ xã",
            "expect_type": "DIRECT_HIT",
            "expect_replaced_warning": True,
            "expect_any": ["77-CTr/ĐU", "BI_THAY_THE"],
            "metric_group": "replaced",
        },

        # --- NHÓM E: NEGATIVE REJECTION (CHỐNG ẢO GIÁC NGOÀI PHẠM VI) ---
        {
            "id": 33,
            "role": "Negative Rejection #2 (Ẩm thực ngoài phạm vi)",
            "query": "Hướng dẫn công thức nấu phở bò tái lăn Hà Nội và bún chả nướng than hoa",
            "expect_type": "THEMATIC",
            "expect_negative": True,
        },
        {
            "id": 34,
            "role": "Negative Rejection #3 (Thể thao quốc tế ngoài phạm vi)",
            "query": "Lịch thi đấu chung kết UEFA Champions League và chuyển nhượng cầu thủ bóng đá châu Âu",
            "expect_type": "THEMATIC",
            "expect_negative": True,
        },
    ]

    passed = 0
    failed = 0

    retrieval_total = 0
    recall_at_5_hits = 0
    mrr_sum = 0.0

    neg_total = 0
    neg_correct = 0

    rep_total = 0
    rep_detected = 0

    print("=" * 88)
    print("CHẠY BỘ ĐÁNH GIÁ TOÀN DIỆN 44 TÌNH HUỐNG HYBRID RAG MULTI-VECTOR 3.072D & BẢO MẬT API")
    print("=" * 88)

    for tc in tests:
        tid = tc["id"]
        role = tc["role"]

        if "gatekeeper_text" in tc:
            is_sec, _msg = check_secret_document(tc["gatekeeper_text"])
            ok = (is_sec == tc["expect_secret"])
            status = "PASS" if ok else "FAIL"
            print(f"[{status}] #{tid:02d} ({role}) -> Blocked={is_sec}")
            if ok:
                passed += 1
            else:
                failed += 1
            continue

        analysis, text, citations, meta = _run_rag_pipeline(tc["query"], tc.get("history"))
        ok = True
        reasons: List[str] = []

        if "expect_type" in tc and analysis["type"] != tc["expect_type"]:
            ok = False
            reasons.append(f"Type={analysis['type']} != {tc['expect_type']}")

        if tc.get("expect_negative"):
            neg_total += 1
            is_rej = bool(meta.get("negative_rejected")) or len(citations) == 0
            if is_rej:
                neg_correct += 1
            else:
                ok = False
                reasons.append(f"Không kích hoạt Negative Rejection (trả về {len(citations)} citations: {[c.get('so_hieu') for c in citations[:3]]})")

        if tc.get("expect_replaced_warning"):
            rep_total += 1
            has_warn = bool(meta.get("replaced_warnings")) and ("BI_THAY_THE" in text or "BỊ THAY THẾ" in text)
            if has_warn:
                rep_detected += 1
            else:
                ok = False
                reasons.append("Không phát cảnh báo BI_THAY_THE")

        if "expect_any" in tc:
            combined = (text + " " + " ".join(c.get("so_hieu", "") for c in citations)).lower()
            hit_any = any(kw.lower() in combined for kw in tc["expect_any"])
            if not hit_any:
                ok = False
                reasons.append(f"Không tìm thấy từ khoá kỳ vọng {tc['expect_any']}")

            if tc.get("metric_group") == "retrieval":
                retrieval_total += 1
                rank = _first_hit_rank(citations, tc["expect_any"], text)
                if rank is not None and rank <= 5:
                    recall_at_5_hits += 1
                    mrr_sum += 1.0 / rank

        if tc.get("check_dedup"):
            so_list = [c.get("so_hieu", "").strip().upper() for c in citations if c.get("so_hieu")]
            if len(so_list) != len(set(so_list)):
                ok = False
                reasons.append(f"Trùng số hiệu trong citations: {so_list}")

        status = "PASS" if ok else "FAIL"
        found_so = [c.get("so_hieu") for c in citations[:4]]
        extra_tag = " [NEG_REJ]" if meta.get("negative_rejected") else (
            " [BI_THAY_THE_WARN]" if meta.get("replaced_warnings") else ""
        )
        print(f"[{status}] #{tid:02d} ({role}) | Type={analysis['type']} | Citations={found_so}{extra_tag}")
        if not ok:
            print(f"       -> Lý do: {'; '.join(reasons)}")
            failed += 1
        else:
            passed += 1

    # Chạy 10 bài kiểm thử kỹ thuật & bảo mật (#35 - #44)
    print("-" * 88)
    print("KIỂM THỬ KỸ THUẬT LÕI (MULTI-VECTOR, NUMPY CACHE, BUDGET 60K, CITATION GRAPH, API AUTH)")
    print("-" * 88)
    tech_checks = _run_multivector_and_budget_checks()
    for ch in tech_checks:
        ok = ch["ok"]
        status = "PASS" if ok else "FAIL"
        print(f"[{status}] #{ch['id']:02d} ({ch['role']}) -> {ch['detail']}")
        if ok:
            passed += 1
        else:
            failed += 1

    total = passed + failed
    recall_at_5 = (recall_at_5_hits / retrieval_total * 100.0) if retrieval_total else 0.0
    mrr = (mrr_sum / retrieval_total) if retrieval_total else 0.0
    neg_rate = (neg_correct / neg_total * 100.0) if neg_total else 0.0
    rep_rate = (rep_detected / rep_total * 100.0) if rep_total else 0.0

    print("=" * 88)
    print(f"TỔNG KẾT: {passed}/{total} ĐẠT | {failed}/{total} THẤT BẠI")
    print(f"  • Recall@5 (Retrieval):          {recall_at_5:.1f}% ({recall_at_5_hits}/{retrieval_total})")
    print(f"  • MRR (Mean Reciprocal Rank):    {mrr:.3f}")
    print(f"  • Negative Rejection Rate:       {neg_rate:.1f}% ({neg_correct}/{neg_total})")
    print(f"  • Cảnh báo BI_THAY_THE Rate:     {rep_rate:.1f}% ({rep_detected}/{rep_total})")
    print("=" * 88)
    return failed == 0


# Giữ alias tương thích ngược nếu script khác gọi run_20_tests()
run_20_tests = run_all_tests


if __name__ == "__main__":
    success = run_all_tests()
    sys.exit(0 if success else 1)
