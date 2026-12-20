# -*- coding: utf-8 -*-
"""
server/services/memory_service.py
=================================
Dịch vụ Trí nhớ AI Agent Pha 2 cho Văn phòng Đảng uỷ xã Công Hải:
1. Bi-Temporal Semantic & Cadre Profile Memory (`agent_memory_facts`):
   - Cô lập tuyệt đối ký ức cá nhân (`scope='CADRE'`) theo `can_bo_id`.
   - Quản lý sự thật tổ chức (`scope='ORG'`) theo thời hiệu lưỡng thời (`valid_from`, `valid_to`),
     không xoá lịch sử khi có thay đổi (`SUPERSEDED`).
2. Episodic Memory & Case-Based Reasoning (`agent_episodes` + `agent_episodes_fts`):
   - Hybrid Retrieval: FTS5 song ngữ (có dấu + không dấu) + Vector 3.072 chiều (khi có vector) + RRF k=60.
   - Hỗ trợ tra cứu tiền lệ phân luồng ĐHTN (`suggest_dhtn_routing`).
3. Hàng rào bảo mật bắt buộc (Pre-Memory Gatekeeper):
   - Chặn lưu văn bản MẬT/TỐI MẬT/TUYỆT MẬT, mật khẩu, API key, OTP.
   - Cơ chế quên có chủ đích (`decay_stale_memories`) giữ lại bản ghi `pinned=1`.
"""

import re
import unicodedata
from datetime import date, datetime, timedelta
from typing import Any, Dict, List, Optional, Tuple

from server.logger import get_logger
from server.services import db_service

logger = get_logger("memory_service")

VALID_SCOPES = {"ORG", "CADRE"}
VALID_EPISODE_CATEGORIES = {"DHTN_ROUTING", "DRAFT_STYLE", "QA_CASE"}
RRF_K = 60

_CREDENTIAL_PATTERNS: List[Tuple[re.Pattern, str]] = [
    (re.compile(r"(?:mật\s*khẩu|mat\s*khau|password)\s*[:=]\s*\S+", re.IGNORECASE), "mật khẩu"),
    (re.compile(r"AIza[0-9A-Za-z\-_]{20,}"), "Google API key"),
    (re.compile(r"sk-[A-Za-z0-9]{20,}"), "API key"),
    (re.compile(r"\botp\s*[:=]?\s*\d{6}\b", re.IGNORECASE), "mã OTP"),
]


# ==============================================================================
# TIỆN ÍCH BẢO MẬT & CHUẨN HOÁ CHUỖI
# ==============================================================================

def _strip_accents(text: str) -> str:
    if not text:
        return ""
    s = str(text).replace("đ", "d").replace("Đ", "D")
    nfkd = unicodedata.normalize("NFKD", s)
    return "".join(ch for ch in nfkd if not unicodedata.combining(ch)).lower().strip()


def _contains_secret_or_credential(text: str) -> Tuple[bool, str]:
    """Chốt chặn Pre-Memory Gatekeeper: kiểm tra dấu hiệu MẬT và thông tin đăng nhập/bí mật."""
    if not text:
        return False, ""
    try:
        from scripts.doc_reader import check_secret_document
        is_sec, warn = check_secret_document(text)
        if is_sec:
            return True, warn or "Phát hiện nội dung có dấu hiệu MẬT."
    except ImportError:
        pass
    except Exception as ex:
        logger.debug(f"Lỗi kiểm tra check_secret_document: {ex}")

    for pat, label in _CREDENTIAL_PATTERNS:
        if pat.search(text):
            return True, f"Phát hiện thông tin nhạy cảm ({label}); từ chối ghi vào trí nhớ."
    return False, ""


def _validate_no_secret(*texts: str) -> None:
    joined = "\n".join(str(t or "") for t in texts if t)
    blocked, reason = _contains_secret_or_credential(joined)
    if blocked:
        raise ValueError(f"Chốt chặn bảo mật trí nhớ: {reason}")


def _parse_iso_date(value: Optional[str], default_today: bool = False) -> Optional[str]:
    raw = str(value or "").strip()
    if not raw:
        return date.today().isoformat() if default_today else None
    # Chấp nhận cả YYYY-MM-DD và dd/mm/yyyy
    m_iso = re.match(r"^(\d{4})-(\d{2})-(\d{2})$", raw)
    if m_iso:
        return raw
    m_dmy = re.match(r"^(\d{1,2})/(\d{1,2})/(\d{4})$", raw)
    if m_dmy:
        d, m, y = int(m_dmy.group(1)), int(m_dmy.group(2)), int(m_dmy.group(3))
        return date(y, m, d).isoformat()
    raise ValueError(f"Định dạng ngày không hợp lệ: '{raw}'. Vui lòng dùng YYYY-MM-DD hoặc dd/mm/yyyy.")


def _prev_day_iso(iso_date: str) -> str:
    d = date.fromisoformat(iso_date)
    return (d - timedelta(days=1)).isoformat()


def _build_fts_query(query: str) -> str:
    """Xây dựng biểu thức FTS5 an toàn (có dấu + không dấu, chặn lỗi cú pháp ký tự đặc biệt)."""
    raw = str(query or "").strip()
    if not raw:
        return ""
    tokens_seen = set()
    tokens: List[str] = []

    for tok in re.findall(r"[0-9A-Za-zÀ-ỹĐđ]+(?:[-/\.][0-9A-Za-zÀ-ỹĐđ]+)*", raw):
        clean = tok.strip("-/.").lower()
        if len(clean) < 2:
            continue
        for variant in (clean, _strip_accents(clean)):
            if variant and len(variant) >= 2 and variant not in tokens_seen:
                tokens_seen.add(variant)
                safe = variant.replace('"', "")
                tokens.append(f'"{safe}"')
        if len(tokens) >= 24:
            break

    return " OR ".join(tokens)


# ==============================================================================
# 1. BI-TEMPORAL SEMANTIC & CADRE PROFILE MEMORY (`agent_memory_facts`)
# ==============================================================================

def upsert_memory_fact(
    scope: str,
    subject: str,
    predicate: str,
    object_value: str,
    valid_from: Optional[str] = None,
    valid_to: Optional[str] = None,
    owner_can_bo_id: Optional[str] = None,
    source_type: str = "ADMIN_MANUAL",
    source_ref: str = "",
    pinned: int = 0,
    confidence: float = 1.0,
    approved_by: Optional[str] = None,
    supersede_existing: bool = True,
) -> Dict[str, Any]:
    """
    Thêm hoặc cập nhật sự thật lưỡng thời (Bi-temporal):
    - Nếu trùng giá trị đang ACTIVE -> idempotent, không chèn thêm.
    - Nếu giá trị mới khác giá trị ACTIVE cũ cùng (scope, owner, subject, predicate) ->
      chuyển bản cũ sang SUPERSEDED kèm valid_to = ngày trước valid_from (không xoá lịch sử).
    """
    norm_scope = str(scope or "ORG").strip().upper()
    if norm_scope not in VALID_SCOPES:
        raise ValueError(f"scope không hợp lệ: '{scope}'. Chỉ chấp nhận {sorted(VALID_SCOPES)}.")

    subj = str(subject or "").strip()
    pred = str(predicate or "").strip()
    obj = str(object_value or "").strip()
    src_ref = str(source_ref or "").strip()

    if not subj or not pred or not obj:
        raise ValueError("subject, predicate và object_value không được để trống.")

    _validate_no_secret(subj, pred, obj, src_ref)

    owner_id: Optional[str]
    if norm_scope == "CADRE":
        owner_id = str(owner_can_bo_id or "").strip()
        if not owner_id:
            raise ValueError("Ký ức scope='CADRE' bắt buộc có owner_can_bo_id.")
    else:
        owner_id = None

    v_from = _parse_iso_date(valid_from, default_today=True)
    v_to = _parse_iso_date(valid_to, default_today=False)
    pin_int = 1 if pinned else 0
    conf_val = max(0.0, min(1.0, float(confidence)))

    with db_service.get_db_connection() as conn:
        cur = conn.cursor()

        # Kiểm tra trùng lặp idempotent
        cur.execute(
            """
            SELECT fact_id, object_value, valid_from
            FROM agent_memory_facts
            WHERE scope = ?
              AND COALESCE(owner_can_bo_id, '') = COALESCE(?, '')
              AND subject = ?
              AND predicate = ?
              AND status = 'ACTIVE';
            """,
            (norm_scope, owner_id, subj, pred),
        )
        active_rows = [dict(r) for r in cur.fetchall()]

        for r in active_rows:
            if r["object_value"].strip() == obj and (not valid_from or r["valid_from"] == v_from):
                return {
                    "ok": True,
                    "fact_id": int(r["fact_id"]),
                    "superseded_ids": [],
                    "created": False,
                }

        # Chèn bản ghi mới
        cur.execute(
            """
            INSERT INTO agent_memory_facts (
                scope, owner_can_bo_id, subject, predicate, object_value,
                valid_from, valid_to, status, source_type, source_ref,
                pinned, confidence, approved_by, updated_at
            ) VALUES (?, ?, ?, ?, ?, ?, ?, 'ACTIVE', ?, ?, ?, ?, ?, CURRENT_TIMESTAMP);
            """,
            (
                norm_scope, owner_id, subj, pred, obj,
                v_from, v_to, str(source_type or "ADMIN_MANUAL").strip(), src_ref,
                pin_int, conf_val, approved_by,
            ),
        )
        new_fact_id = int(cur.lastrowid or 0)

        superseded_ids: List[int] = []
        if supersede_existing and active_rows:
            for r in active_rows:
                old_id = int(r["fact_id"])
                old_from = str(r["valid_from"] or v_from)
                try:
                    computed_to = _prev_day_iso(v_from) if v_from > old_from else v_from
                except Exception:
                    computed_to = v_from
                cur.execute(
                    """
                    UPDATE agent_memory_facts
                    SET status = 'SUPERSEDED',
                        superseded_by = ?,
                        valid_to = ?,
                        updated_at = CURRENT_TIMESTAMP
                    WHERE fact_id = ?;
                    """,
                    (new_fact_id, computed_to, old_id),
                )
                superseded_ids.append(old_id)

        return {
            "ok": True,
            "fact_id": new_fact_id,
            "superseded_ids": superseded_ids,
            "created": True,
        }


def get_active_facts(
    scope: str = "ORG",
    owner_can_bo_id: Optional[str] = None,
    as_of_date: Optional[str] = None,
    subject: Optional[str] = None,
    limit: int = 30,
) -> List[Dict[str, Any]]:
    """
    Truy vấn sự thật theo thời hiệu lưỡng thời:
    - Cô lập tuyệt đối CADRE: không truyền owner_can_bo_id -> trả [].
    - Không truyền as_of_date -> trả các bản ghi ACTIVE đang còn hiệu lực.
    - Truyền as_of_date -> trả cả ACTIVE/SUPERSEDED có hiệu lực tại mốc ngày đó.
    """
    norm_scope = str(scope or "ORG").strip().upper()
    if norm_scope not in VALID_SCOPES:
        return []
    if norm_scope == "CADRE" and not str(owner_can_bo_id or "").strip():
        return []

    safe_limit = max(1, min(int(limit or 30), 100))
    conditions: List[str] = ["scope = ?"]
    params: List[Any] = [norm_scope]

    if norm_scope == "CADRE":
        conditions.append("owner_can_bo_id = ?")
        params.append(str(owner_can_bo_id).strip())
    else:
        conditions.append("owner_can_bo_id IS NULL")

    if subject and str(subject).strip():
        conditions.append("subject LIKE ?")
        params.append(f"%{str(subject).strip()}%")

    if as_of_date and str(as_of_date).strip():
        target_date = _parse_iso_date(as_of_date, default_today=False)
        conditions.append("status IN ('ACTIVE', 'SUPERSEDED')")
        conditions.append("valid_from <= ?")
        conditions.append("(valid_to IS NULL OR valid_to = '' OR valid_to >= ?)")
        params.extend([target_date, target_date])
    else:
        today_iso = date.today().isoformat()
        conditions.append("status = 'ACTIVE'")
        conditions.append("(valid_to IS NULL OR valid_to = '' OR valid_to >= ?)")
        params.append(today_iso)

    where_sql = " AND ".join(conditions)
    with db_service.get_db_connection() as conn:
        cur = conn.cursor()
        cur.execute(
            f"""
            SELECT fact_id, scope, owner_can_bo_id, subject, predicate, object_value,
                   valid_from, valid_to, status, superseded_by, source_type, source_ref,
                   pinned, confidence, approved_by, created_at, updated_at
            FROM agent_memory_facts
            WHERE {where_sql}
            ORDER BY pinned DESC, valid_from DESC, fact_id DESC
            LIMIT ?;
            """,
            (*params, safe_limit),
        )
        return [dict(r) for r in cur.fetchall()]


def archive_memory_fact(fact_id: int) -> bool:
    """Chuyển bản ghi sự thật sang ARCHIVED (không xoá cứng để giữ dấu vết kiểm toán)."""
    with db_service.get_db_connection() as conn:
        cur = conn.cursor()
        cur.execute(
            """
            UPDATE agent_memory_facts
            SET status = 'ARCHIVED', updated_at = CURRENT_TIMESTAMP
            WHERE fact_id = ? AND status != 'ARCHIVED';
            """,
            (int(fact_id),),
        )
        return cur.rowcount > 0


def seed_default_org_facts() -> int:
    """
    Nạp tự động (idempotent) 05 sự thật cốt lõi của Đảng bộ xã Công Hải,
    bao gồm cả 01 mốc lịch sử SUPERSEDED (23 chi bộ trước 12/11/2026) để chứng minh truy vấn lưỡng thời.
    Không ghi đè nếu Admin đã tuỳ biến fact cùng (subject, predicate).
    """
    created_count = 0

    with db_service.get_db_connection() as conn:
        cur = conn.cursor()
        existing_pairs = {
            (r["subject"], r["predicate"])
            for r in cur.execute(
                "SELECT DISTINCT subject, predicate FROM agent_memory_facts WHERE scope = 'ORG' AND status IN ('ACTIVE', 'SUPERSEDED');"
            ).fetchall()
        }

    # 1. Cơ cấu tổ chức Đảng (kèm lịch sử 23 chi bộ trước 12/11/2026)
    if ("Đảng bộ xã Công Hải", "co_cau_to_chuc_dang") not in existing_pairs:
        upsert_memory_fact(
            scope="ORG",
            subject="Đảng bộ xã Công Hải",
            predicate="co_cau_to_chuc_dang",
            object_value="Gồm 23 chi bộ trực thuộc, tổng 382 đảng viên (giai đoạn trước Đề án 07-ĐA/ĐU).",
            valid_from="2025-07-01",
            source_type="HISTORICAL_SEED",
            source_ref="truoc_07-DA/DU",
            pinned=1,
            approved_by="SYSTEM_SEED",
            supersede_existing=False,
        )
        upsert_memory_fact(
            scope="ORG",
            subject="Đảng bộ xã Công Hải",
            predicate="co_cau_to_chuc_dang",
            object_value="Trực tiếp lãnh đạo 22 chi bộ trực thuộc và 01 Đảng bộ Quân sự xã trực thuộc (gọi tắt: các tổ chức Đảng / các chi, đảng bộ trực thuộc Đảng uỷ), tổng 382 đảng viên.",
            valid_from="2026-11-12",
            source_type="ADMIN_SEED",
            source_ref="07-ĐA/ĐU",
            pinned=1,
            approved_by="SYSTEM_SEED",
            supersede_existing=True,
        )
        created_count += 2

    static_seeds = [
        (
            "Đảng bộ xã Công Hải",
            "ket_thuc_dang_bo_co_quan",
            "Đã kết thúc hoạt động của Đảng bộ các cơ quan Đảng và Đảng bộ UBND xã từ ngày 30/09/2026.",
            "2026-09-30",
            "06-ĐA/ĐU",
        ),
        (
            "Cơ quan UBMTTQVN xã",
            "chuc_nang_dan_van",
            "Chức năng tham mưu công tác dân vận đã bàn giao từ Ban Xây dựng Đảng sang Cơ quan Uỷ ban Mặt trận Tổ quốc Việt Nam xã từ ngày 24/08/2026.",
            "2026-08-24",
            "117-KH/ĐU",
        ),
        (
            "Văn phòng Đảng uỷ",
            "phan_cong_chuyen_vien_vpdu",
            "04 chuyên viên VPĐU: Katơr Vế, Mai Thị Thuỷ, Lê Thị Bích Thuỷ, Hồ Thị Thuý Nhi. Phó Chánh VP Ngô Hoàng Việt điều phối chung và trực tiếp phụ trách mảng Chuyển đổi số / Đề án 06 / BCĐ 57.",
            "2026-01-01",
            "Phan_cong_VPDU",
        ),
        (
            "Xã Công Hải",
            "mo_hinh_chinh_quyen",
            "Mô hình chính quyền địa phương 02 cấp (Tỉnh Khánh Hoà -> Xã Công Hải), hoàn toàn không còn cấp huyện; gồm 08 thôn, biên chế 72 cán bộ, công chức.",
            "2025-07-01",
            "01-NQ/ĐH",
        ),
    ]

    for subj, pred, obj, v_from, src_ref in static_seeds:
        if (subj, pred) in existing_pairs:
            continue
        res = upsert_memory_fact(
            scope="ORG",
            subject=subj,
            predicate=pred,
            object_value=obj,
            valid_from=v_from,
            source_type="ADMIN_SEED",
            source_ref=src_ref,
            pinned=1,
            approved_by="SYSTEM_SEED",
            supersede_existing=False,
        )
        if res.get("created"):
            created_count += 1

    if created_count > 0:
        logger.info(f"[Memory] Đã khởi tạo {created_count} sự thật cốt lõi (ORG) vào agent_memory_facts.")
    return created_count


# ==============================================================================
# 2. EPISODIC MEMORY & CASE-BASED REASONING (`agent_episodes` + FTS5)
# ==============================================================================

def _sync_episode_fts(
    cursor,
    episode_id: int,
    category: str,
    doc_type: str,
    context_summary: str,
    action_taken: str,
    lesson_learned: str,
    tags: str,
) -> None:
    cursor.execute("DELETE FROM agent_episodes_fts WHERE episode_id = ?;", (episode_id,))
    nd_text = _strip_accents(f"{context_summary} {action_taken} {lesson_learned} {tags}")
    cursor.execute(
        """
        INSERT INTO agent_episodes_fts (
            episode_id, category, doc_type, context_summary, action_taken,
            lesson_learned, tags, search_nodiacritic
        ) VALUES (?, ?, ?, ?, ?, ?, ?, ?);
        """,
        (episode_id, category, doc_type, context_summary, action_taken, lesson_learned, tags, nd_text),
    )


def add_episode(
    category: str,
    context_summary: str,
    action_taken: str,
    lesson_learned: str,
    doc_type: str = "ALL",
    tags: str = "",
    source_ref: str = "",
    pinned: int = 0,
    approved_by: Optional[str] = None,
    compute_embedding: bool = True,
    embedding_blob: Optional[bytes] = None,
    embedding_dim: int = 0,
    embedding_model: str = "",
) -> Dict[str, Any]:
    """Lưu hoặc cập nhật một ca kinh nghiệm thực chiến vào `agent_episodes` + FTS5."""
    cat = str(category or "").strip().upper()
    if cat not in VALID_EPISODE_CATEGORIES:
        raise ValueError(f"category không hợp lệ: '{category}'. Chỉ chấp nhận {sorted(VALID_EPISODE_CATEGORIES)}.")

    ctx = str(context_summary or "").strip()
    act = str(action_taken or "").strip()
    lesson = str(lesson_learned or "").strip()
    dt = str(doc_type or "ALL").strip().upper() or "ALL"
    tag_str = str(tags or "").strip()
    src_str = str(source_ref or "").strip()

    if not ctx or not act or not lesson:
        raise ValueError("context_summary, action_taken và lesson_learned không được để trống.")

    _validate_no_secret(ctx, act, lesson, tag_str, src_str)

    blob_to_store = embedding_blob
    dim_to_store = int(embedding_dim or 0)
    model_to_store = str(embedding_model or "")

    if compute_embedding and blob_to_store is None:
        try:
            from server.services import embedding_service
            embed_text = f"[{cat} | {dt}] {ctx}\nXử lý: {act}\nBài học: {lesson}\nTừ khoá: {tag_str}"
            b, m, d = embedding_service.get_embedding_with_meta(
                embed_text,
                timeout=6.0,
                task_type=embedding_service.TASK_TYPE_DOCUMENT,
                allow_ollama_fallback=False,
            )
            if b and d > 0:
                blob_to_store, model_to_store, dim_to_store = b, m, d
        except Exception as ex:
            logger.debug(f"[Memory] Bỏ qua sinh vector cho episode (dùng FTS5): {ex}")

    pin_int = 1 if pinned else 0
    with db_service.get_db_connection() as conn:
        cur = conn.cursor()
        cur.execute(
            """
            SELECT episode_id FROM agent_episodes
            WHERE category = ? AND doc_type = ? AND context_summary = ? AND action_taken = ? AND status = 'ACTIVE'
            LIMIT 1;
            """,
            (cat, dt, ctx, act),
        )
        existing = cur.fetchone()
        if existing:
            ep_id = int(existing["episode_id"])
            cur.execute(
                """
                UPDATE agent_episodes
                SET lesson_learned = ?,
                    tags = ?,
                    source_ref = COALESCE(NULLIF(?, ''), source_ref),
                    pinned = MAX(pinned, ?),
                    embedding = COALESCE(?, embedding),
                    embedding_dim = CASE WHEN ? > 0 THEN ? ELSE embedding_dim END,
                    embedding_model = CASE WHEN ? != '' THEN ? ELSE embedding_model END
                WHERE episode_id = ?;
                """,
                (lesson, tag_str, src_str, pin_int, blob_to_store, dim_to_store, dim_to_store, model_to_store, model_to_store, ep_id),
            )
            _sync_episode_fts(cur, ep_id, cat, dt, ctx, act, lesson, tag_str)
            return {"ok": True, "episode_id": ep_id, "created": False, "embedding_dim": dim_to_store}

        cur.execute(
            """
            INSERT INTO agent_episodes (
                category, doc_type, context_summary, action_taken, lesson_learned,
                tags, source_ref, embedding, embedding_dim, embedding_model,
                pinned, status, approved_by
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, 'ACTIVE', ?);
            """,
            (
                cat, dt, ctx, act, lesson, tag_str, src_str,
                blob_to_store, dim_to_store, model_to_store, pin_int, approved_by,
            ),
        )
        ep_id = int(cur.lastrowid or 0)
        _sync_episode_fts(cur, ep_id, cat, dt, ctx, act, lesson, tag_str)
        return {"ok": True, "episode_id": ep_id, "created": True, "embedding_dim": dim_to_store}


def search_episodes(
    query: str,
    category: Optional[str] = None,
    doc_type: Optional[str] = None,
    top_k: int = 3,
    use_vector: bool = True,
    increment_hit: bool = False,
) -> List[Dict[str, Any]]:
    """
    Truy hồi kinh nghiệm ca theo Hybrid RRF (FTS5 song ngữ + Vector 3.072 chiều nếu DB đã có vector).
    Độ trễ mạng = 0ms nếu bảng chưa có vector nào mang embedding_dim > 0.
    """
    safe_k = max(1, min(int(top_k or 3), 20))
    cat_filter = str(category or "").strip().upper() or None
    dt_filter = str(doc_type or "").strip().upper() or None
    q_clean = str(query or "").strip()

    def _base_where(alias: str = "e") -> Tuple[str, List[Any]]:
        conds = [f"{alias}.status = 'ACTIVE'"]
        vals: List[Any] = []
        if cat_filter:
            conds.append(f"{alias}.category = ?")
            vals.append(cat_filter)
        if dt_filter and dt_filter != "ALL":
            conds.append(f"{alias}.doc_type IN (?, 'ALL')")
            vals.append(dt_filter)
        return " AND ".join(conds), vals

    lexical_ranks: Dict[int, int] = {}
    vector_ranks: Dict[int, int] = {}
    candidates: Dict[int, Dict[str, Any]] = {}

    with db_service.get_db_connection() as conn:
        cur = conn.cursor()
        where_sql, where_vals = _base_where("e")

        # 1. Nhánh FTS5 song ngữ (BM25)
        fts_expr = _build_fts_query(q_clean)
        if fts_expr:
            try:
                cur.execute(
                    f"""
                    SELECT e.episode_id, e.category, e.doc_type, e.context_summary,
                           e.action_taken, e.lesson_learned, e.tags, e.source_ref,
                           e.hit_count, e.pinned, e.status, e.approved_by, e.created_at, e.last_used_at,
                           bm25(agent_episodes_fts) AS fts_score
                    FROM agent_episodes_fts f
                    JOIN agent_episodes e ON e.episode_id = f.episode_id
                    WHERE agent_episodes_fts MATCH ? AND {where_sql}
                    ORDER BY fts_score ASC
                    LIMIT 20;
                    """,
                    (fts_expr, *where_vals),
                )
                for rank, row in enumerate(cur.fetchall(), 1):
                    d = dict(row)
                    eid = int(d["episode_id"])
                    lexical_ranks[eid] = rank
                    candidates[eid] = d
            except Exception as ex:
                logger.debug(f"[Memory] FTS5 search lỗi cho query '{q_clean}': {ex}")

        # 2. Nhánh Vector Cosine (chỉ chạy khi DB thực sự có ít nhất 1 vector ACTIVE)
        if use_vector and q_clean:
            cur.execute(
                f"""
                SELECT e.episode_id, e.embedding_dim
                FROM agent_episodes e
                WHERE {where_sql} AND e.embedding IS NOT NULL AND e.embedding_dim > 0
                LIMIT 1;
                """,
                tuple(where_vals),
            )
            has_vec_row = cur.fetchone()
            if has_vec_row:
                target_dim = int(has_vec_row["embedding_dim"])
                try:
                    from server.services import embedding_service
                    q_blob, _, q_dim = embedding_service.get_embedding_with_meta(
                        q_clean,
                        timeout=2.5,
                        task_type=embedding_service.TASK_TYPE_QUERY,
                        allow_ollama_fallback=False,
                        expected_dim=target_dim,
                    )
                    if q_blob and q_dim == target_dim:
                        q_vec = embedding_service.unpack_embedding(q_blob)
                        cur.execute(
                            f"""
                            SELECT e.episode_id, e.category, e.doc_type, e.context_summary,
                                   e.action_taken, e.lesson_learned, e.tags, e.source_ref,
                                   e.embedding, e.embedding_dim, e.hit_count, e.pinned,
                                   e.status, e.approved_by, e.created_at, e.last_used_at
                            FROM agent_episodes e
                            WHERE {where_sql} AND e.embedding IS NOT NULL AND e.embedding_dim = ?;
                            """,
                            (*where_vals, target_dim),
                        )
                        scored_vecs: List[Tuple[float, Dict[str, Any]]] = []
                        for row in cur.fetchall():
                            d = dict(row)
                            emb_blob = d.pop("embedding", None)
                            ep_vec = embedding_service.unpack_embedding(emb_blob)
                            sim = embedding_service.cosine_similarity(q_vec, ep_vec)
                            if sim > 0.25:
                                scored_vecs.append((sim, d))
                        scored_vecs.sort(key=lambda x: x[0], reverse=True)
                        for rank, (sim, d) in enumerate(scored_vecs[:20], 1):
                            eid = int(d["episode_id"])
                            vector_ranks[eid] = rank
                            d["vector_score"] = round(sim, 4)
                            if eid not in candidates:
                                candidates[eid] = d
                            else:
                                candidates[eid]["vector_score"] = round(sim, 4)
                except Exception as ex:
                    logger.debug(f"[Memory] Vector search episode lỗi (fallback FTS5): {ex}")

        # 3. Nếu query rỗng và có lọc category -> trả top gần nhất
        if not candidates and not q_clean:
            cur.execute(
                f"""
                SELECT e.episode_id, e.category, e.doc_type, e.context_summary,
                       e.action_taken, e.lesson_learned, e.tags, e.source_ref,
                       e.hit_count, e.pinned, e.status, e.approved_by, e.created_at, e.last_used_at
                FROM agent_episodes e
                WHERE {where_sql}
                ORDER BY e.pinned DESC, e.hit_count DESC, e.episode_id DESC
                LIMIT ?;
                """,
                (*where_vals, safe_k),
            )
            results = [dict(r) for r in cur.fetchall()]
        else:
            # Dung hợp RRF
            ranked: List[Tuple[float, Dict[str, Any]]] = []
            for eid, item in candidates.items():
                score = 0.0
                if eid in lexical_ranks:
                    score += 1.0 / (RRF_K + lexical_ranks[eid])
                if eid in vector_ranks:
                    score += 1.2 / (RRF_K + vector_ranks[eid])
                if item.get("pinned"):
                    score += 0.005
                score += min(0.003, float(item.get("hit_count") or 0) * 0.0003)
                item["rrf_score"] = round(score, 6)
                ranked.append((score, item))
            ranked.sort(key=lambda x: x[0], reverse=True)
            results = [item for _, item in ranked[:safe_k]]

        # 4. Cập nhật hit_count nếu được yêu cầu
        if increment_hit and results:
            hit_ids = [int(r["episode_id"]) for r in results]
            placeholders = ",".join("?" for _ in hit_ids)
            cur.execute(
                f"""
                UPDATE agent_episodes
                SET hit_count = hit_count + 1,
                    last_used_at = CURRENT_TIMESTAMP
                WHERE episode_id IN ({placeholders});
                """,
                tuple(hit_ids),
            )
            for r in results:
                r["hit_count"] = int(r.get("hit_count") or 0) + 1

    return results


def archive_episode(episode_id: int) -> bool:
    """Chuyển một ca kinh nghiệm sang ARCHIVED và gỡ khỏi chỉ mục FTS5."""
    with db_service.get_db_connection() as conn:
        cur = conn.cursor()
        cur.execute(
            "UPDATE agent_episodes SET status = 'ARCHIVED' WHERE episode_id = ? AND status != 'ARCHIVED';",
            (int(episode_id),),
        )
        changed = cur.rowcount > 0
        if changed:
            cur.execute("DELETE FROM agent_episodes_fts WHERE episode_id = ?;", (int(episode_id),))
        return changed


def decay_stale_memories(inactive_days: int = 180) -> Dict[str, int]:
    """Cơ chế quên có chủ đích: tự archive các episode/fact không ghim (pinned=0) quá lâu không dùng."""
    days = max(1, int(inactive_days or 180))
    window = f"-{days} days"
    with db_service.get_db_connection() as conn:
        cur = conn.cursor()
        cur.execute(
            """
            SELECT episode_id FROM agent_episodes
            WHERE status = 'ACTIVE'
              AND pinned = 0
              AND COALESCE(last_used_at, created_at) < datetime('now', ?);
            """,
            (window,),
        )
        stale_ep_ids = [int(r["episode_id"]) for r in cur.fetchall()]
        for eid in stale_ep_ids:
            cur.execute("UPDATE agent_episodes SET status = 'ARCHIVED' WHERE episode_id = ?;", (eid,))
            cur.execute("DELETE FROM agent_episodes_fts WHERE episode_id = ?;", (eid,))

        cur.execute(
            """
            UPDATE agent_memory_facts
            SET status = 'ARCHIVED', updated_at = CURRENT_TIMESTAMP
            WHERE status = 'ACTIVE'
              AND pinned = 0
              AND updated_at < datetime('now', ?);
            """,
            (window,),
        )
        archived_facts = int(cur.rowcount or 0)

    return {
        "archived_episodes": len(stale_ep_ids),
        "archived_facts": archived_facts,
    }


# ==============================================================================
# 3. GHÉP NGỮ CẢNH ĐỘNG & GỢI Ý PHÂN LUỒNG ĐHTN
# ==============================================================================

def build_memory_context_prompt(
    query: str,
    can_bo: Optional[Dict[str, Any]] = None,
    doc_type: Optional[str] = None,
    category: Optional[str] = None,
    max_chars: int = 2400,
) -> str:
    """
    Tổng hợp ngữ cảnh trí nhớ (ORG facts + CADRE facts riêng + Top-3 episodes)
    kèm quy tắc Tháp Chân lý (ưu tiên văn kiện chính thống trong kho RAG).
    """
    sections: List[str] = []

    org_facts = get_active_facts(scope="ORG", limit=10)
    if org_facts:
        lines = ["**Sự thật vận hành hiện hành (ORG):**"]
        for f in org_facts:
            ref = f" *(căn cứ: {f['source_ref']})*" if f.get("source_ref") else ""
            lines.append(f"- {f['subject']} [{f['predicate']}]: {f['object_value']}{ref}")
        sections.append("\n".join(lines))

    # Cô lập tuyệt đối: chỉ nạp CADRE facts khi có can_bo_id hợp lệ
    can_bo_id = str(can_bo.get("can_bo_id") or "").strip() if isinstance(can_bo, dict) else ""
    if can_bo_id:
        cadre_facts = get_active_facts(scope="CADRE", owner_can_bo_id=can_bo_id, limit=6)
        if cadre_facts:
            lines = ["**Lưu ý phong cách / ưu tiên riêng của cán bộ đang trao đổi:**"]
            for f in cadre_facts:
                lines.append(f"- {f['predicate']}: {f['object_value']}")
            sections.append("\n".join(lines))

    if str(query or "").strip():
        episodes = search_episodes(
            query=query,
            category=category,
            doc_type=doc_type,
            top_k=3,
            use_vector=True,
            increment_hit=True,
        )
        if episodes:
            lines = ["**Kinh nghiệm xử lý các ca tương tự đã kiểm chứng:**"]
            for ep in episodes:
                lines.append(
                    f"- [{ep['category']}/{ep['doc_type']}] Bối cảnh: {ep['context_summary']} "
                    f"-> Xử lý: {ep['action_taken']} | Bài học: {ep['lesson_learned']}"
                )
            sections.append("\n".join(lines))

    if not sections:
        return ""

    header = (
        "=== TRÍ NHỚ VẬN HÀNH & KINH NGHIỆM THỰC CHIẾN ===\n"
        "(Tháp Chân lý: nếu có mâu thuẫn với văn kiện chính thống trong kho RAG hoặc quy chuẩn HD 05-HD/VPTW, "
        "luôn ưu tiên văn kiện chính thống.)"
    )
    body = header + "\n\n" + "\n\n".join(sections)
    if len(body) > max_chars:
        body = body[:max_chars].rstrip() + "\n[...]"
    return body


def suggest_dhtn_routing(
    trich_yeu: str,
    co_quan_gui: str = "",
    luong: str = "",
    top_k: int = 3,
    use_vector: bool = True,
) -> Dict[str, Any]:
    """Gợi ý phân luồng ĐHTN dựa trên tiền lệ `agent_episodes (DHTN_ROUTING)` và ORG facts."""
    combined_query = " ".join(p for p in (co_quan_gui, luong, trich_yeu) if str(p or "").strip()).strip()
    similar_cases = search_episodes(
        query=combined_query,
        category="DHTN_ROUTING",
        top_k=top_k,
        use_vector=use_vector,
        increment_hit=False,
    )
    routing_facts = get_active_facts(scope="ORG", subject="Văn phòng Đảng uỷ", limit=5)
    return {
        "has_precedent": len(similar_cases) > 0,
        "similar_cases": similar_cases,
        "routing_facts": routing_facts,
    }
