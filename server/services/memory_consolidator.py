# -*- coding: utf-8 -*-
"""
server/services/memory_consolidator.py
======================================
Động cơ Sleep-Time Compute, Đối chiếu Gold Diff ĐHTN & Hàng đợi Đề xuất Tự học HITL (Pha 3)
cho Văn phòng Đảng uỷ xã Công Hải, tỉnh Khánh Hoà.

Thành phần chính:
1. Hàng đợi `agent_learning_proposals` (Human-in-the-Loop):
   - Lưu đề xuất `FACT_ORG`, `EPISODE`, `SKILL_PATCH` ở trạng thái `PENDING_REVIEW`.
   - Chống nhắc lại các đề xuất đã duyệt/từ chối/áp dụng qua `proposal_key`.
   - Tuyệt đối không tự ý ghi đè `AGENTS.md` hoặc `.agents/skills/*/SKILL.md`.
2. Bộ phân tích Gold Diff (`Dự thảo AI .docx` <-> `Văn bản chính thức đã ký trên ĐHTN`):
   - Tự tìm dự thảo AI tương ứng trong `van_ban_du_thao/` theo `doc_type`, cửa sổ thời gian và từ khoá mở rộng.
   - Bóc tách khác biệt cấu trúc: `Nơi nhận`, cơ quan được giao việc, thời hạn, thẩm quyền ký, căn cứ trích dẫn, văn phong.
   - Ghi telemetry `DHTN_DIFF` tin cậy và tạo đề xuất `EPISODE` (`DRAFT_STYLE`) chờ Admin duyệt 1 chạm.
3. Động cơ Sleep-Time Consolidation (chạy nền lúc 01:30 đêm sau backup 01:00):
   - Chỉ quét telemetry tin cậy (`is_trusted = 1` — phòng chống đầu độc trí nhớ OWASP ASI06).
   - Gom cụm `LINTER_FIX` / `LINTER_WARN`, `CHAT_REVISE`, `DHTN_DIFF` đạt ngưỡng `min_evidence`.
   - Kích hoạt cơ chế quên có chủ đích (`decay_stale_memories`).
4. Trình xử lý lệnh Zalo Admin `/duyet_hoc` và định dạng bản tin Digest.
"""

import difflib
import json
import re
from datetime import datetime, timedelta
from pathlib import Path
from typing import Any, Dict, List, Optional, Set, Tuple

from server.config import VAN_BAN_DU_THAO_DIR
from server.logger import get_logger
from server.services import db_service, memory_service

logger = get_logger("memory_consolidator")

VALID_TARGET_LAYERS = {"FACT_ORG", "EPISODE", "SKILL_PATCH"}
VALID_PROPOSAL_STATUSES = {"PENDING_REVIEW", "APPROVED", "REJECTED", "APPLIED"}
DEFAULT_MIN_EVIDENCE = 2

DOC_TYPE_TO_SKILL_MAP: Dict[str, str] = {
    "CV": ".agents/skills/cong-van/SKILL.md",
    "KH": ".agents/skills/ke-hoach/SKILL.md",
    "BC": ".agents/skills/bao-cao/SKILL.md",
    "BC_THANG": ".agents/skills/bao-cao-thang/SKILL.md",
    "TB": ".agents/skills/thong-bao/SKILL.md",
    "KL": ".agents/skills/ket-luan/SKILL.md",
    "NQ": ".agents/skills/nghi-quyet/SKILL.md",
    "QD": ".agents/skills/quyet-dinh/SKILL.md",
    "QĐ": ".agents/skills/quyet-dinh/SKILL.md",
    "TTR": ".agents/skills/to-trinh/SKILL.md",
    "TTr": ".agents/skills/to-trinh/SKILL.md",
    "CTR": ".agents/skills/chuong-trinh-cong-tac/SKILL.md",
    "CTr": ".agents/skills/chuong-trinh-cong-tac/SKILL.md",
    "QC": ".agents/skills/quy-che-de-an/SKILL.md",
    "QDI": ".agents/skills/quy-che-de-an/SKILL.md",
    "QĐi": ".agents/skills/quy-che-de-an/SKILL.md",
    "DA": ".agents/skills/quy-che-de-an/SKILL.md",
    "ĐA": ".agents/skills/quy-che-de-an/SKILL.md",
    "PA": ".agents/skills/quy-che-de-an/SKILL.md",
}
DEFAULT_SKILL_PATH = ".agents/skills/quy-chuan-nen-tang/SKILL.md"

DOC_TYPE_DRAFT_SUBDIRS: Dict[str, str] = {
    "CV": "Cong_van",
    "KH": "Ke_hoach",
    "BC": "Bao_cao",
    "BC_THANG": "Bao_cao",
    "TB": "Thong_bao",
    "KL": "Ket_luan",
    "QD": "Quyet_dinh",
    "QĐ": "Quyet_dinh",
    "NQ": "Nghi_quyet",
    "TTR": "To_trinh",
    "TTr": "To_trinh",
    "CTR": "Chuong_trinh",
    "CTr": "Chuong_trinh",
    "CT": "Chi_thi",
}

_ABBR_EXPANSIONS: List[Tuple[str, str]] = [
    ("vpdu", "van phong dang uy"),
    ("mttq", "mat tran to quoc"),
    ("ubnd", "uy ban nhan dan"),
    ("ubkt", "uy ban kiem tra"),
    ("gpmb", "giai phong mat bang"),
    ("cds", "chuyen doi so"),
    ("ntm", "nong thon moi"),
    ("dv", "dang vien"),
    ("cb", "chi bo"),
    ("bc", "bao cao"),
    ("kh", "ke hoach"),
    ("cv", "cong van"),
    ("nq", "nghi quyet"),
    ("tb", "thong bao"),
    ("kl", "ket luan"),
    ("qd", "quyet dinh"),
    ("tu", "tinh uy"),
    ("du", "dang uy"),
]

_STOPWORDS_NODIACRITIC: Set[str] = {
    "ve", "viec", "cua", "va", "cac", "trong", "cho", "tai", "nam", "thang",
    "ngay", "xa", "cong", "hai", "tinh", "khanh", "hoa", "so", "theo", "tu",
    "den", "final", "docx", "du", "thao", "v1", "v2", "v3", "v4", "ban",
    "cong", "van", "ke", "hoach", "bao", "cao", "thong", "bao", "quyet", "dinh",
    "trien", "khai", "thuc", "hien",
}

_AGENCY_PATTERNS: List[Tuple[str, str]] = [
    ("UBND", r"(?:u[ỷy]\s*ban\s*nhân\s*dân\s*xã|\bubnd\s*xã)"),
    ("BXDD", r"ban\s*xây\s*dựng\s*đảng"),
    ("MTTQ", r"(?:u[ỷy]\s*ban\s*mặt\s*trận\s*tổ\s*quốc|\bmttq(?:vn)?\b|mặt\s*trận\s*tổ\s*quốc)"),
    ("UBKT", r"(?:u[ỷy]\s*ban\s*kiểm\s*tra|\bubkt\b)"),
    ("CAX", r"công\s*an\s*xã"),
    ("QSX", r"(?:ban\s*chỉ\s*huy\s*quân\s*sự|đảng\s*bộ\s*quân\s*sự)"),
    ("VPDU", r"văn\s*phòng\s*đảng\s*u[ỷy]"),
    ("CHI_BO", r"(?:các\s+chi\s+bộ|chi[,\s]+đảng\s+bộ\s+trực\s+thuộc|tổ\s+chức\s+đảng\s+trực\s+thuộc)"),
]

_AGENCY_LABELS: Dict[str, str] = {
    "UBND": "UBND xã",
    "BXDD": "Ban Xây dựng Đảng",
    "MTTQ": "Uỷ ban MTTQVN xã",
    "UBKT": "Cơ quan UBKT Đảng uỷ",
    "CAX": "Công an xã",
    "QSX": "Ban CHQS / Đảng bộ Quân sự xã",
    "VPDU": "Văn phòng Đảng uỷ",
    "CHI_BO": "Các chi, đảng bộ trực thuộc",
}

_CITATION_RE = re.compile(
    r"\b(\d{1,4}(?:-[A-Za-zĐđ]{1,5}/[A-Za-zĐđ0-9\-]+|/[A-Za-zĐđ]{1,5}-[A-Za-zĐđ0-9\-]+))\b"
)

_DEADLINE_RE = re.compile(
    r"(?:trước\s+(?:ngày\s+)?|chậm\s+nhất\s+(?:ngày\s+)?|hạn\s+chót\s+(?:ngày\s+)?|"
    r"hoàn\s+thành(?:\s+trước|\s+vào|\s+đến)?\s+(?:ngày\s+)?|"
    r"báo\s+cáo(?:\s+về|\s+lại)?\s+trước\s+(?:ngày\s+)?|"
    r"gửi(?:\s+về|\s+lại)?[^\n.;]{0,30}?trước\s+(?:ngày\s+)?)"
    r"(\d{1,2})[\/\-](\d{1,2})(?:[\/\-](\d{4}))?",
    re.IGNORECASE,
)

_SIGNATORY_AUTHORITY_PATTERNS: List[Tuple[str, re.Pattern]] = [
    ("T/M BAN THƯỜNG VỤ", re.compile(r"T\s*/\s*M\s+BAN\s+THƯỜNG\s+VỤ", re.IGNORECASE)),
    ("T/M ĐẢNG UỶ", re.compile(r"T\s*/\s*M\s+ĐẢNG\s+U[ỶY]", re.IGNORECASE)),
    ("T/L BAN THƯỜNG VỤ", re.compile(r"T\s*/\s*L\s+BAN\s+THƯỜNG\s+VỤ", re.IGNORECASE)),
    ("K/T CHÁNH VĂN PHÒNG", re.compile(r"K\s*/\s*T\s+CHÁNH\s+VĂN\s+PHÒNG", re.IGNORECASE)),
    ("CHÁNH VĂN PHÒNG", re.compile(r"(?<!K/T\s)CHÁNH\s+VĂN\s+PHÒNG", re.IGNORECASE)),
]


def _resolve_skill_path(doc_type: str) -> str:
    dt = str(doc_type or "").strip()
    return DOC_TYPE_TO_SKILL_MAP.get(dt) or DOC_TYPE_TO_SKILL_MAP.get(dt.upper()) or DEFAULT_SKILL_PATH


def _parse_date_flex(value: Optional[str]) -> Optional[datetime]:
    raw = str(value or "").strip()
    if not raw:
        return None
    m_iso = re.match(r"^(\d{4})-(\d{2})-(\d{2})", raw)
    if m_iso:
        try:
            return datetime(int(m_iso.group(1)), int(m_iso.group(2)), int(m_iso.group(3)))
        except ValueError:
            return None
    m_dmy = re.search(r"(\d{1,2})/(\d{1,2})/(\d{4})", raw)
    if m_dmy:
        try:
            return datetime(int(m_dmy.group(3)), int(m_dmy.group(2)), int(m_dmy.group(1)))
        except ValueError:
            return None
    return None


def _parse_proposal_row(row: Any) -> Dict[str, Any]:
    d = dict(row)
    raw_json = d.pop("proposed_payload_json", "{}")
    try:
        d["proposed_payload"] = json.loads(raw_json or "{}")
    except Exception:
        d["proposed_payload"] = {}
    return d


# ==============================================================================
# 1. HÀNG ĐỢI ĐỀ XUẤT HỌC HỎI (`agent_learning_proposals` — HITL)
# ==============================================================================

def create_or_update_proposal(
    proposal_key: str,
    target_layer: str,
    title: str,
    rationale: str,
    proposed_payload: Dict[str, Any],
    target_ref: str = "",
    evidence_count: int = 1,
    source_type: str = "SLEEP_CONSOLIDATION",
) -> Dict[str, Any]:
    """Tạo mới hoặc cập nhật đề xuất chờ duyệt (`PENDING_REVIEW`). Chống tạo lại mục đã duyệt/từ chối."""
    key = str(proposal_key or "").strip()
    layer = str(target_layer or "EPISODE").strip().upper()
    clean_title = str(title or "").strip()
    clean_rationale = str(rationale or "").strip()
    clean_ref = str(target_ref or "").strip()

    if not key:
        raise ValueError("proposal_key không được để trống.")
    if layer not in VALID_TARGET_LAYERS:
        raise ValueError(f"target_layer không hợp lệ: '{target_layer}'. Chỉ chấp nhận {sorted(VALID_TARGET_LAYERS)}.")
    if not clean_title or not clean_rationale:
        raise ValueError("title và rationale không được để trống.")
    if not isinstance(proposed_payload, dict):
        raise ValueError("proposed_payload phải là dict.")

    payload_json = json.dumps(proposed_payload, ensure_ascii=False)
    memory_service._validate_no_secret(clean_title, clean_rationale, clean_ref, payload_json)

    ev_cnt = max(1, int(evidence_count or 1))
    src = str(source_type or "SLEEP_CONSOLIDATION").strip()

    with db_service.get_db_connection() as conn:
        cur = conn.cursor()
        cur.execute(
            "SELECT proposal_id, status, evidence_count FROM agent_learning_proposals WHERE proposal_key = ?;",
            (key,),
        )
        existing = cur.fetchone()
        if existing:
            pid = int(existing["proposal_id"])
            cur_status = str(existing["status"])
            if cur_status == "PENDING_REVIEW":
                new_ev = max(int(existing["evidence_count"] or 1), ev_cnt)
                cur.execute(
                    """
                    UPDATE agent_learning_proposals
                    SET title = ?,
                        rationale = ?,
                        target_ref = ?,
                        proposed_payload_json = ?,
                        evidence_count = ?,
                        source_type = ?,
                        updated_at = CURRENT_TIMESTAMP
                    WHERE proposal_id = ?;
                    """,
                    (clean_title, clean_rationale, clean_ref, payload_json, new_ev, src, pid),
                )
                return {
                    "ok": True,
                    "proposal_id": pid,
                    "created": False,
                    "updated": True,
                    "skipped": False,
                    "status": "PENDING_REVIEW",
                }
            # Đã APPROVED / REJECTED / APPLIED -> tuyệt đối không mở lại hoặc làm phiền Admin
            return {
                "ok": True,
                "proposal_id": pid,
                "created": False,
                "updated": False,
                "skipped": True,
                "status": cur_status,
            }

        cur.execute(
            """
            INSERT INTO agent_learning_proposals (
                proposal_key, target_layer, target_ref, title, rationale,
                proposed_payload_json, evidence_count, source_type, status,
                created_at, updated_at
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, 'PENDING_REVIEW', CURRENT_TIMESTAMP, CURRENT_TIMESTAMP);
            """,
            (key, layer, clean_ref, clean_title, clean_rationale, payload_json, ev_cnt, src),
        )
        new_id = int(cur.lastrowid or 0)
        return {
            "ok": True,
            "proposal_id": new_id,
            "created": True,
            "updated": False,
            "skipped": False,
            "status": "PENDING_REVIEW",
        }


def list_proposals(
    status: Optional[str] = "PENDING_REVIEW",
    target_layer: Optional[str] = None,
    limit: int = 20,
) -> List[Dict[str, Any]]:
    """Liệt kê các đề xuất học hỏi theo trạng thái và tầng trí nhớ."""
    safe_limit = max(1, min(int(limit or 20), 100))
    clauses: List[str] = []
    params: List[Any] = []

    norm_status = str(status or "").strip().upper()
    if norm_status and norm_status != "ALL":
        if norm_status not in VALID_PROPOSAL_STATUSES:
            raise ValueError(f"status không hợp lệ: '{status}'.")
        clauses.append("status = ?")
        params.append(norm_status)

    norm_layer = str(target_layer or "").strip().upper()
    if norm_layer:
        if norm_layer not in VALID_TARGET_LAYERS:
            raise ValueError(f"target_layer không hợp lệ: '{target_layer}'.")
        clauses.append("target_layer = ?")
        params.append(norm_layer)

    where_sql = f"WHERE {' AND '.join(clauses)}" if clauses else ""
    with db_service.get_db_connection() as conn:
        cur = conn.cursor()
        cur.execute(
            f"""
            SELECT proposal_id, proposal_key, target_layer, target_ref, title, rationale,
                   proposed_payload_json, evidence_count, source_type, status,
                   reviewed_by, review_note, reviewed_at, applied_ref, created_at, updated_at
            FROM agent_learning_proposals
            {where_sql}
            ORDER BY evidence_count DESC, proposal_id DESC
            LIMIT ?;
            """,
            (*params, safe_limit),
        )
        return [_parse_proposal_row(r) for r in cur.fetchall()]


def get_proposal(proposal_id: int) -> Optional[Dict[str, Any]]:
    """Lấy chi tiết một đề xuất học hỏi theo ID."""
    with db_service.get_db_connection() as conn:
        cur = conn.cursor()
        cur.execute(
            """
            SELECT proposal_id, proposal_key, target_layer, target_ref, title, rationale,
                   proposed_payload_json, evidence_count, source_type, status,
                   reviewed_by, review_note, reviewed_at, applied_ref, created_at, updated_at
            FROM agent_learning_proposals
            WHERE proposal_id = ?;
            """,
            (int(proposal_id),),
        )
        row = cur.fetchone()
        return _parse_proposal_row(row) if row else None


def approve_proposal(
    proposal_id: int,
    reviewer: str,
    review_note: str = "",
    compute_embedding: bool = False,
) -> Dict[str, Any]:
    """
    Phê duyệt đề xuất (HITL):
    - `FACT_ORG`: ghi vào `agent_memory_facts` (scope='ORG') -> trạng thái `APPLIED`.
    - `EPISODE`: ghi vào `agent_episodes` -> trạng thái `APPLIED`.
    - `SKILL_PATCH`: KHÔNG tự ghi tệp SKILL.md trên đĩa -> chỉ chuyển `APPROVED` để Pha 4 áp dụng qua Antigravity IDE.
    """
    pid = int(proposal_id)
    prop = get_proposal(pid)
    if not prop:
        raise ValueError(f"Không tìm thấy đề xuất proposal_id={pid}.")
    if prop["status"] != "PENDING_REVIEW":
        raise ValueError(f"Đề xuất #{pid} đang ở trạng thái '{prop['status']}', không thể duyệt lại.")

    payload = prop.get("proposed_payload") or {}
    payload_str = json.dumps(payload, ensure_ascii=False)
    memory_service._validate_no_secret(prop["title"], prop["rationale"], prop.get("target_ref", ""), payload_str)

    layer = prop["target_layer"]
    clean_reviewer = str(reviewer or "Admin").strip()
    clean_note = str(review_note or "").strip()
    commit_result: Dict[str, Any] = {}
    final_status = "APPROVED"
    applied_ref = ""

    if layer == "FACT_ORG":
        res = memory_service.upsert_memory_fact(
            scope="ORG",
            subject=str(payload.get("subject") or "Đảng uỷ xã Công Hải"),
            predicate=str(payload.get("predicate") or "quy_tac_van_hanh"),
            object_value=str(payload.get("object_value") or prop["title"]),
            valid_from=payload.get("valid_from"),
            valid_to=payload.get("valid_to"),
            source_type=str(prop.get("source_type") or "SLEEP_CONSOLIDATION"),
            source_ref=str(payload.get("source_ref") or prop.get("target_ref") or f"proposal:{pid}"),
            pinned=int(payload.get("pinned") or 0),
            confidence=float(payload.get("confidence") or 0.9),
            approved_by=clean_reviewer,
            supersede_existing=bool(payload.get("supersede_existing", True)),
        )
        commit_result = res
        final_status = "APPLIED"
        applied_ref = f"fact_id={res.get('fact_id')}"
    elif layer == "EPISODE":
        res = memory_service.add_episode(
            category=str(payload.get("category") or "DRAFT_STYLE"),
            context_summary=str(payload.get("context_summary") or prop["title"]),
            action_taken=str(payload.get("action_taken") or "Rà soát và áp dụng theo kinh nghiệm đã duyệt."),
            lesson_learned=str(payload.get("lesson_learned") or prop["rationale"]),
            doc_type=str(payload.get("doc_type") or "ALL"),
            tags=str(payload.get("tags") or ""),
            source_ref=str(payload.get("source_ref") or prop.get("target_ref") or f"proposal:{pid}"),
            pinned=int(payload.get("pinned") or 0),
            approved_by=clean_reviewer,
            compute_embedding=compute_embedding,
        )
        commit_result = res
        final_status = "APPLIED"
        applied_ref = f"episode_id={res.get('episode_id')}"
    elif layer == "SKILL_PATCH":
        # Chốt an toàn HITL: tuyệt đối không tự động sửa SKILL.md hay AGENTS.md
        final_status = "APPROVED"
        applied_ref = f"ready_for_skill_patch:{prop.get('target_ref') or DEFAULT_SKILL_PATH}"
        commit_result = {"note": "Đã đánh dấu APPROVED. Bản vá SKILL.md sẽ được áp dụng có kiểm thử ở Pha 4."}

    with db_service.get_db_connection() as conn:
        conn.execute(
            """
            UPDATE agent_learning_proposals
            SET status = ?,
                reviewed_by = ?,
                review_note = ?,
                reviewed_at = CURRENT_TIMESTAMP,
                applied_ref = ?,
                updated_at = CURRENT_TIMESTAMP
            WHERE proposal_id = ?;
            """,
            (final_status, clean_reviewer, clean_note, applied_ref, pid),
        )

    return {
        "ok": True,
        "proposal_id": pid,
        "target_layer": layer,
        "status": final_status,
        "applied_ref": applied_ref,
        "commit_result": commit_result,
    }


def reject_proposal(
    proposal_id: int,
    reviewer: str,
    review_note: str = "",
) -> Dict[str, Any]:
    """Từ chối một đề xuất đang chờ duyệt (`PENDING_REVIEW` -> `REJECTED`)."""
    pid = int(proposal_id)
    prop = get_proposal(pid)
    if not prop:
        raise ValueError(f"Không tìm thấy đề xuất proposal_id={pid}.")
    if prop["status"] != "PENDING_REVIEW":
        raise ValueError(f"Đề xuất #{pid} đang ở trạng thái '{prop['status']}', không thể từ chối.")

    with db_service.get_db_connection() as conn:
        conn.execute(
            """
            UPDATE agent_learning_proposals
            SET status = 'REJECTED',
                reviewed_by = ?,
                review_note = ?,
                reviewed_at = CURRENT_TIMESTAMP,
                updated_at = CURRENT_TIMESTAMP
            WHERE proposal_id = ?;
            """,
            (str(reviewer or "Admin").strip(), str(review_note or "").strip(), pid),
        )
    return {"ok": True, "proposal_id": pid, "status": "REJECTED"}


# ==============================================================================
# 2. GOLD DIFF ENGINE (`Dự thảo AI .docx` <-> `VB đã ký chính thức ĐHTN`)
# ==============================================================================

def _expand_abbreviations_for_match(text: str) -> str:
    """Chuẩn hoá không dấu và bung các từ viết tắt phổ biến trong tên tệp dự thảo."""
    norm = memory_service._strip_accents(text or "")
    norm = re.sub(r"[^a-z0-9]+", " ", norm).strip()
    if not norm:
        return ""
    tokens = norm.split()
    expanded: List[str] = []
    abbr_map = dict(_ABBR_EXPANSIONS)
    for tok in tokens:
        if tok in abbr_map:
            expanded.extend(abbr_map[tok].split())
        else:
            expanded.append(tok)
    return " ".join(expanded)


def _meaningful_tokens(text: str) -> Tuple[Set[str], Set[str]]:
    """Trả về (tập từ khoá có nghĩa, tập mã số quan trọng) đã chuẩn hoá."""
    expanded = _expand_abbreviations_for_match(text)
    words: Set[str] = set()
    nums: Set[str] = set()
    for tok in expanded.split():
        if any(ch.isdigit() for ch in tok):
            if len(tok) >= 2:
                nums.add(tok)
                words.add(tok)
        elif len(tok) >= 2 and tok not in _STOPWORDS_NODIACRITIC:
            words.add(tok)
    return words, nums


def _extract_docx_plain_text(path: Path) -> str:
    """Đọc nội dung .docx an toàn bằng `scripts.doc_reader.read_docx` (fallback python-docx)."""
    try:
        from scripts.doc_reader import read_docx
        res = read_docx(str(path))
        txt = str((res or {}).get("text") or "").strip()
        if txt:
            return txt
    except Exception as ex:
        logger.debug(f"[GoldDiff] read_docx fallback cho '{path.name}': {ex}")

    try:
        from docx import Document
        doc = Document(str(path))
        parts: List[str] = []
        for p in doc.paragraphs:
            if p.text.strip():
                parts.append(p.text.strip())
        for tbl in doc.tables:
            for row in tbl.rows:
                row_txt = " | ".join(c.text.strip().replace("\n", " ") for c in row.cells if c.text.strip())
                if row_txt:
                    parts.append(row_txt)
        return "\n".join(parts)
    except Exception as ex:
        logger.warning(f"[GoldDiff] Không đọc được tệp dự thảo '{path}': {ex}")
        return ""


def _extract_noi_nhan(text: str) -> Set[str]:
    """Bóc tách danh sách cơ quan/đơn vị ở mục `Nơi nhận:`."""
    m = re.search(r"Nơi\s+nhận\s*:\s*([\s\S]{0,1200})", text or "", re.IGNORECASE)
    if not m:
        return set()
    block = m.group(1)
    # Cắt khi chạm dòng ký tên hoặc tiêu đề lưu trữ kết thúc
    block = re.split(
        r"\n\s*(?:T/M|T/L|K/T|BÍ\s+THƯ|PHÓ\s+BÍ\s+THƯ|CHÁNH\s+VĂN\s+PHÒNG|PHÓ\s+CHÁNH)\b",
        block,
        maxsplit=1,
        flags=re.IGNORECASE,
    )[0]
    items: Set[str] = set()
    for part in re.split(r"[\n;]+", block):
        line = re.sub(r"^[\-\+•\*]\s*", "", part).strip(" .;,:")
        if not line or len(line) < 3:
            continue
        low = memory_service._strip_accents(line)
        if re.match(r"^(?:luu|van phong|vt)\b", low) or "luu:" in low:
            continue
        if len(line) > 85:
            # Có thể đã tràn sang chữ ký/phụ lục
            break
        items.add(re.sub(r"\s+", " ", line).strip())
    return items


def _extract_assigned_agencies(text: str) -> Set[str]:
    """Nhận diện các cơ quan được giao việc trong câu/đoạn chứa 'Giao ...', 'Đề nghị ...' hoặc 'Yêu cầu ...'."""
    agencies: Set[str] = set()
    segments = re.split(r"(?:\n+|(?=\s[-+•]\s*(?:Giao|Đề\s+nghị|Yêu\s+cầu)\s))", text or "")
    for seg in segments:
        s = re.sub(r"\s+", " ", seg).strip()
        if not s:
            continue
        m_kw = re.search(r"\b(?:giao(?:\s+cho)?|đề\s+nghị|yêu\s+cầu)\s+", s, re.IGNORECASE)
        if not m_kw:
            continue
        # Quét toàn bộ mệnh đề chỉ đạo sau từ khoá giao việc (tối đa 220 ký tự để tránh tràn sang phần sau)
        clause = s[m_kw.start():m_kw.start() + 220]
        # Cắt bỏ phần sau 'Nơi nhận:' nếu nằm cùng đoạn
        clause = re.split(r"nơi\s+nhận\s*:", clause, maxsplit=1, flags=re.IGNORECASE)[0]
        for code, pat in _AGENCY_PATTERNS:
            if re.search(pat, clause, re.IGNORECASE):
                agencies.add(code)
    return agencies


def _extract_deadlines(text: str) -> List[str]:
    """Trích xuất các mốc thời hạn dd/mm/yyyy gắn ngữ cảnh giao việc."""
    found: Set[str] = set()
    for m in _DEADLINE_RE.finditer(text or ""):
        d_s, mo_s, y_s = m.group(1), m.group(2), m.group(3)
        try:
            d, mo = int(d_s), int(mo_s)
            if 1 <= d <= 31 and 1 <= mo <= 12:
                found.add(f"{d:02d}/{mo:02d}/{y_s}" if y_s else f"{d:02d}/{mo:02d}")
        except Exception:
            continue
    return sorted(found)


def _extract_signatory_authority(text: str) -> str:
    """Phát hiện dòng thẩm quyền ký chính trong văn bản."""
    tail = (text or "")[-1800:]
    for label, pat in _SIGNATORY_AUTHORITY_PATTERNS:
        if pat.search(tail):
            return label
    for label, pat in _SIGNATORY_AUTHORITY_PATTERNS:
        if pat.search(text or ""):
            return label
    return ""


def _extract_structural_features(text: str) -> Dict[str, Any]:
    return {
        "noi_nhan": _extract_noi_nhan(text),
        "assigned_agencies": _extract_assigned_agencies(text),
        "deadlines": _extract_deadlines(text),
        "signatory_authority": _extract_signatory_authority(text),
        "citations": set(_CITATION_RE.findall(text or "")),
        "word_count": len(re.findall(r"\S+", text or "")),
    }


def _score_token_overlap(
    draft_tokens: Set[str],
    draft_nums: Set[str],
    target_tokens: Set[str],
    target_nums: Set[str],
) -> float:
    if not draft_tokens or not target_tokens:
        return 0.0
    inter = draft_tokens & target_tokens
    union = draft_tokens | target_tokens
    recall = len(inter) / max(1, len(draft_tokens))
    jaccard = len(inter) / max(1, len(union))
    score = 0.65 * recall + 0.35 * jaccard
    if draft_nums and target_nums and (draft_nums & target_nums):
        score += 0.25
    return min(1.0, score)


def find_matching_ai_draft(
    doc_type: str,
    trich_yeu: str,
    ngay_ban_hanh: Optional[str] = None,
    drafts_root: Optional[Path] = None,
    window_days: int = 21,
    min_similarity: float = 0.45,
) -> Optional[Dict[str, Any]]:
    """
    Tìm bản dự thảo AI (.docx) tương ứng nhất trong `van_ban_du_thao/` cho một văn bản đã ký trên ĐHTN.
    Chấm điểm tên tệp trước rồi chỉ đọc nội dung tối đa 3 ứng viên tốt nhất để đảm bảo tốc độ.
    """
    root = Path(drafts_root) if drafts_root else VAN_BAN_DU_THAO_DIR
    if not root.exists():
        return None

    subdir_name = DOC_TYPE_DRAFT_SUBDIRS.get(str(doc_type or "").strip()) or DOC_TYPE_DRAFT_SUBDIRS.get(str(doc_type or "").upper())
    search_dirs: List[Path] = []
    if subdir_name and (root / subdir_name).exists():
        search_dirs.append(root / subdir_name)
    elif root.exists():
        search_dirs.append(root)

    ref_dt = _parse_date_flex(ngay_ban_hanh)
    candidates: List[Tuple[float, float, Path]] = []
    ty_tokens, ty_nums = _meaningful_tokens(trich_yeu)
    if not ty_tokens:
        return None

    for sdir in search_dirs:
        for p in sdir.glob("*.docx"):
            if p.name.startswith("~$") or re.match(r"^TC\d+_", p.name, re.IGNORECASE):
                continue
            if "cac co quan bao cao" in memory_service._strip_accents(str(p.parent)):
                continue

            mtime = p.stat().st_mtime
            if window_days > 0:
                file_dt = datetime.fromtimestamp(mtime)
                if ref_dt:
                    low_dt = ref_dt - timedelta(days=window_days)
                    high_dt = ref_dt + timedelta(days=3)
                    if not (low_dt <= file_dt <= high_dt):
                        continue
                else:
                    if file_dt < datetime.now() - timedelta(days=window_days):
                        continue

            fn_tokens, fn_nums = _meaningful_tokens(p.stem)
            fn_score = _score_token_overlap(fn_tokens, fn_nums, ty_tokens, ty_nums)
            if fn_score >= 0.25:
                candidates.append((fn_score, mtime, p))

    if not candidates:
        return None

    candidates.sort(key=lambda item: (item[0], item[1]), reverse=True)
    best: Optional[Dict[str, Any]] = None

    for fn_score, _, path in candidates[:3]:
        draft_text = _extract_docx_plain_text(path)
        if not draft_text:
            continue
        is_sec, _ = memory_service._contains_secret_or_credential(draft_text)
        if is_sec:
            logger.warning(f"[GoldDiff] Bỏ qua tệp dự thảo có dấu hiệu MẬT: {path.name}")
            continue

        head_tokens, head_nums = _meaningful_tokens(draft_text[:1200])
        # Kết hợp điểm tên file và nội dung mở đầu (lấy trọng số cao cho tên file súc tích)
        content_inter = ty_tokens & head_tokens
        content_recall = len(content_inter) / max(1, len(ty_tokens))
        content_bonus = 0.20 if (ty_nums and head_nums and (ty_nums & head_nums)) else 0.0
        content_score = min(1.0, content_recall + content_bonus)
        final_score = max(fn_score, 0.55 * fn_score + 0.45 * content_score)

        if best is None or final_score > best["similarity"]:
            best = {
                "draft_path": str(path),
                "draft_name": path.name,
                "similarity": round(final_score, 3),
                "draft_text": draft_text,
            }

    if best and best["similarity"] >= min_similarity:
        return best
    return None


def analyze_draft_vs_signed_diff(
    so_ky_hieu: str,
    doc_type: str,
    trich_yeu: str,
    signed_text: str,
    draft_text: str,
    draft_path: str = "",
    eoffice_id: str = "",
    create_proposal: bool = True,
    force: bool = False,
) -> Dict[str, Any]:
    """
    So sánh tất định (deterministic structural diff) giữa Dự thảo AI và Văn bản chính thức đã ký.
    Luôn chạy Secret Gatekeeper trước tiên; chống phân tích lặp qua bảng `agent_telemetry_events`.
    """
    is_sec, reason = memory_service._contains_secret_or_credential(f"{trich_yeu}\n{signed_text}\n{draft_text}")
    if is_sec:
        return {"ok": False, "skipped_reason": "SECRET_BLOCKED", "detail": reason, "changes": []}

    clean_so = str(so_ky_hieu or "").strip()
    clean_dt = str(doc_type or "CV").strip().upper()
    diff_session_key = f"dhtn_diff:{(str(eoffice_id or '').strip() or clean_so)}"

    if not force:
        with db_service.get_db_connection() as conn:
            dup = conn.execute(
                "SELECT 1 FROM agent_telemetry_events WHERE event_type = 'DHTN_DIFF' AND session_id = ? LIMIT 1;",
                (diff_session_key,),
            ).fetchone()
            if dup:
                return {"ok": True, "already_analyzed": True, "so_ky_hieu": clean_so, "changes": []}

    d_feat = _extract_structural_features(draft_text)
    s_feat = _extract_structural_features(signed_text)

    norm_d = re.sub(r"\s+", " ", (draft_text or "").strip())[:6000]
    norm_s = re.sub(r"\s+", " ", (signed_text or "").strip())[:6000]
    text_similarity = round(difflib.SequenceMatcher(None, norm_d, norm_s).ratio(), 3) if (norm_d or norm_s) else 1.0

    changes: List[Dict[str, Any]] = []

    # 1. Khác biệt Nơi nhận
    d_nn_map = {memory_service._strip_accents(x): x for x in d_feat["noi_nhan"]}
    s_nn_map = {memory_service._strip_accents(x): x for x in s_feat["noi_nhan"]}
    added_nn = [v for k, v in s_nn_map.items() if k not in d_nn_map]
    removed_nn = [v for k, v in d_nn_map.items() if k not in s_nn_map]
    if added_nn or removed_nn:
        parts = []
        if added_nn:
            parts.append(f"bổ sung {', '.join(added_nn[:4])}")
        if removed_nn:
            parts.append(f"bỏ {', '.join(removed_nn[:4])}")
        changes.append({
            "rule_code": "DIFF_NOI_NHAN",
            "summary": f"Nơi nhận thay đổi: {'; '.join(parts)}.",
            "added": added_nn[:6],
            "removed": removed_nn[:6],
        })

    # 2. Khác biệt cơ quan được giao việc
    added_ag = sorted(s_feat["assigned_agencies"] - d_feat["assigned_agencies"])
    removed_ag = sorted(d_feat["assigned_agencies"] - s_feat["assigned_agencies"])
    if added_ag or removed_ag:
        parts = []
        if added_ag:
            parts.append("thêm giao " + ", ".join(_AGENCY_LABELS.get(c, c) for c in added_ag))
        if removed_ag:
            parts.append("bỏ giao " + ", ".join(_AGENCY_LABELS.get(c, c) for c in removed_ag))
        changes.append({
            "rule_code": "DIFF_PHAN_CONG",
            "summary": f"Phân công thực hiện thay đổi: {'; '.join(parts)}.",
            "added": added_ag,
            "removed": removed_ag,
        })

    # 3. Khác biệt thời hạn hoàn thành
    if d_feat["deadlines"] != s_feat["deadlines"] and (d_feat["deadlines"] or s_feat["deadlines"]):
        changes.append({
            "rule_code": "DIFF_DEADLINE",
            "summary": (
                f"Thời hạn điều chỉnh từ [{', '.join(d_feat['deadlines']) or 'chưa ghi'}] "
                f"sang [{', '.join(s_feat['deadlines']) or 'không nêu cụ thể'}]."
            ),
            "before": d_feat["deadlines"],
            "after": s_feat["deadlines"],
        })

    # 4. Khác biệt thẩm quyền ký
    d_auth = d_feat["signatory_authority"]
    s_auth = s_feat["signatory_authority"]
    if d_auth and s_auth and d_auth != s_auth:
        changes.append({
            "rule_code": "DIFF_THAM_QUYEN",
            "summary": f"Thẩm quyền ký đổi từ '{d_auth}' sang '{s_auth}'.",
            "before": d_auth,
            "after": s_auth,
        })

    # 5. Bổ sung số hiệu căn cứ mới (không tính chính số hiệu văn bản đang ký)
    clean_so_norm = memory_service._strip_accents(clean_so)
    new_citations = sorted(
        c for c in (s_feat["citations"] - d_feat["citations"])
        if memory_service._strip_accents(c) != clean_so_norm
    )
    if new_citations:
        changes.append({
            "rule_code": "DIFF_CAN_CU",
            "summary": f"Lãnh đạo bổ sung căn cứ/trích dẫn: {', '.join(new_citations[:5])}.",
            "added": new_citations[:8],
        })

    # 6. Khác biệt độ dài & văn phong diễn đạt
    d_wc = max(1, d_feat["word_count"])
    s_wc = s_feat["word_count"]
    wc_delta = (s_wc - d_wc) / d_wc
    if wc_delta <= -0.25 or wc_delta >= 0.35 or text_similarity < 0.78:
        direction = "rút gọn" if wc_delta < -0.05 else ("bổ sung chi tiết" if wc_delta > 0.05 else "biên tập lại câu chữ")
        changes.append({
            "rule_code": "DIFF_VAN_PHONG",
            "summary": (
                f"Văn phong được {direction} ({d_wc} từ → {s_wc} từ, "
                f"độ tương đồng văn bản {int(text_similarity * 100)}%)."
            ),
            "draft_words": d_wc,
            "signed_words": s_wc,
            "similarity": text_similarity,
        })

    # Ghi telemetry DHTN_DIFF (1 bản ghi tổng hợp + theo mã thay đổi chính)
    primary_rule = changes[0]["rule_code"] if changes else "DIFF_MINOR"
    db_service.log_telemetry_event(
        event_type="DHTN_DIFF",
        rule_code=primary_rule,
        doc_type=clean_dt,
        severity="info",
        session_id=diff_session_key,
        vai_tro="system_dhtn",
        is_trusted=1,
        detail={
            "so_ky_hieu": clean_so,
            "draft_path": str(draft_path or ""),
            "text_similarity": text_similarity,
            "change_codes": [c["rule_code"] for c in changes],
            "change_summaries": [c["summary"] for c in changes][:6],
        },
    )
    # Ghi thêm từng mã thay đổi phụ để Sleep-Time Compute gom cụm chuẩn theo mẫu lặp
    for extra_ch in changes[1:]:
        db_service.log_telemetry_event(
            event_type="DHTN_DIFF",
            rule_code=extra_ch["rule_code"],
            doc_type=clean_dt,
            severity="info",
            session_id=diff_session_key,
            vai_tro="system_dhtn",
            is_trusted=1,
            detail={
                "so_ky_hieu": clean_so,
                "summary": extra_ch["summary"][:300],
            },
        )

    proposal_res: Optional[Dict[str, Any]] = None
    if create_proposal and changes:
        norm_key = re.sub(r"[^a-z0-9]+", "_", memory_service._strip_accents(str(eoffice_id or clean_so))).strip("_")
        lesson_lines = " ".join(c["summary"] for c in changes[:4])
        draft_name = Path(draft_path).name if draft_path else "dự thảo AI"
        title = f"Học từ VB đã ký {clean_so}: {len(changes)} điểm lãnh đạo chỉnh sửa"
        rationale = f"Đối chiếu dự thảo '{draft_name}' với bản chính thức {clean_so} ({trich_yeu[:120]}): {lesson_lines}"
        proposed_payload = {
            "category": "DRAFT_STYLE",
            "doc_type": clean_dt,
            "context_summary": f"Soạn thảo {clean_dt} về: {trich_yeu[:180]}",
            "action_taken": f"Văn bản chính thức {clean_so} đã hiệu chỉnh theo chỉ đạo của Thường trực Đảng uỷ.",
            "lesson_learned": lesson_lines[:500],
            "tags": f"dhtn_diff, {clean_dt.lower()}, " + ", ".join(c["rule_code"].lower() for c in changes[:4]),
            "source_ref": clean_so,
            "pinned": 0,
        }
        proposal_res = create_or_update_proposal(
            proposal_key=f"DHTN_DIFF:{norm_key or 'doc'}",
            target_layer="EPISODE",
            target_ref=clean_so,
            title=title[:180],
            rationale=rationale[:800],
            proposed_payload=proposed_payload,
            evidence_count=1,
            source_type="DHTN_DIFF",
        )

    return {
        "ok": True,
        "already_analyzed": False,
        "so_ky_hieu": clean_so,
        "doc_type": clean_dt,
        "draft_path": str(draft_path or ""),
        "text_similarity": text_similarity,
        "changes": changes,
        "proposal": proposal_res,
    }


def compare_signed_doc_with_local_drafts(
    so_ky_hieu: str,
    doc_type: str,
    trich_yeu: str,
    signed_text: str,
    ngay_ban_hanh: Optional[str] = None,
    eoffice_id: str = "",
    drafts_root: Optional[Path] = None,
    dry_run: bool = False,
) -> Dict[str, Any]:
    """Điều phối tìm dự thảo AI cục bộ và so sánh Diff với văn bản chính thức đã ký từ ĐHTN."""
    match = find_matching_ai_draft(
        doc_type=doc_type,
        trich_yeu=trich_yeu,
        ngay_ban_hanh=ngay_ban_hanh,
        drafts_root=drafts_root,
    )
    if not match:
        return {"ok": True, "matched": False, "so_ky_hieu": so_ky_hieu, "changes": []}

    diff_res = analyze_draft_vs_signed_diff(
        so_ky_hieu=so_ky_hieu,
        doc_type=doc_type,
        trich_yeu=trich_yeu,
        signed_text=signed_text,
        draft_text=match["draft_text"],
        draft_path=match["draft_path"],
        eoffice_id=eoffice_id,
        create_proposal=not dry_run,
    )
    diff_res["matched"] = True
    diff_res["draft_similarity"] = match["similarity"]
    diff_res["draft_name"] = match["draft_name"]
    return diff_res


# ==============================================================================
# 3. ĐỘNG CƠ SLEEP-TIME COMPUTE CONSOLIDATION (01:30 ĐÊM)
# ==============================================================================

def run_sleep_consolidation(
    days: int = 30,
    min_evidence: int = DEFAULT_MIN_EVIDENCE,
    run_decay: bool = True,
    decay_inactive_days: int = 180,
) -> Dict[str, Any]:
    """
    Tổng hợp nền (Sleep-Time Compute) từ `agent_telemetry_events` **CHỈ `is_trusted = 1`**:
    - Gom cụm `LINTER_FIX` / `LINTER_WARN` -> đề xuất `SKILL_PATCH` (Pha 4).
    - Gom cụm `CHAT_REVISE` -> đề xuất `EPISODE` (`DRAFT_STYLE`).
    - Gom cụm `DHTN_DIFF` lặp lại qua nhiều văn bản -> đề xuất nâng cấp `SKILL_PATCH`.
    - Chạy `decay_stale_memories()` để giữ trí nhớ luôn tinh gọn.
    """
    safe_days = max(1, min(int(days or 30), 365))
    safe_min = max(1, int(min_evidence or DEFAULT_MIN_EVIDENCE))
    window_expr = f"-{safe_days} days"

    created = 0
    updated = 0
    skipped = 0
    created_ids: List[int] = []
    trusted_scanned = 0

    def _tally(res: Dict[str, Any]) -> None:
        nonlocal created, updated, skipped
        if res.get("created"):
            created += 1
            created_ids.append(int(res["proposal_id"]))
        elif res.get("updated"):
            updated += 1
        elif res.get("skipped"):
            skipped += 1

    with db_service.get_db_connection() as conn:
        cur = conn.cursor()
        trusted_scanned = int(
            cur.execute(
                "SELECT COUNT(*) AS cnt FROM agent_telemetry_events WHERE is_trusted = 1 AND created_at >= datetime('now', ?);",
                (window_expr,),
            ).fetchone()["cnt"]
            or 0
        )

        # Cụm A: LINTER_FIX / LINTER_WARN -> SKILL_PATCH
        cur.execute(
            """
            SELECT event_type, rule_code, COALESCE(NULLIF(doc_type, ''), 'ALL') AS dt,
                   COUNT(*) AS cnt, MAX(created_at) AS last_seen
            FROM agent_telemetry_events
            WHERE is_trusted = 1
              AND event_type IN ('LINTER_FIX', 'LINTER_WARN')
              AND created_at >= datetime('now', ?)
            GROUP BY event_type, rule_code, dt
            HAVING COUNT(*) >= ?
            ORDER BY cnt DESC;
            """,
            (window_expr, safe_min),
        )
        linter_clusters = [dict(r) for r in cur.fetchall()]

        # Cụm B: CHAT_REVISE -> EPISODE (DRAFT_STYLE)
        cur.execute(
            """
            SELECT rule_code, COALESCE(NULLIF(doc_type, ''), 'ALL') AS dt,
                   COUNT(*) AS cnt, MAX(created_at) AS last_seen
            FROM agent_telemetry_events
            WHERE is_trusted = 1
              AND event_type = 'CHAT_REVISE'
              AND created_at >= datetime('now', ?)
            GROUP BY rule_code, dt
            HAVING COUNT(*) >= ?
            ORDER BY cnt DESC;
            """,
            (window_expr, safe_min),
        )
        revise_clusters = [dict(r) for r in cur.fetchall()]

        # Cụm C: DHTN_DIFF lặp lại qua nhiều văn bản -> SKILL_PATCH
        cur.execute(
            """
            SELECT rule_code, COALESCE(NULLIF(doc_type, ''), 'ALL') AS dt,
                   COUNT(*) AS cnt, COUNT(DISTINCT session_id) AS doc_cnt, MAX(created_at) AS last_seen
            FROM agent_telemetry_events
            WHERE is_trusted = 1
              AND event_type = 'DHTN_DIFF'
              AND rule_code != 'DIFF_MINOR'
              AND created_at >= datetime('now', ?)
            GROUP BY rule_code, dt
            HAVING COUNT(DISTINCT session_id) >= ?
            ORDER BY doc_cnt DESC, cnt DESC;
            """,
            (window_expr, safe_min),
        )
        dhtn_clusters = [dict(r) for r in cur.fetchall()]

        # Lấy mẫu an toàn cho từng cụm CHAT_REVISE
        revise_samples: Dict[Tuple[str, str], List[str]] = {}
        for row in revise_clusters:
            rc, dt = row["rule_code"], row["dt"]
            dt_filter = "" if dt == "ALL" else "AND doc_type = ?"
            params = [window_expr, rc] + ([] if dt == "ALL" else [dt])
            cur.execute(
                f"""
                SELECT detail_json FROM agent_telemetry_events
                WHERE is_trusted = 1
                  AND event_type = 'CHAT_REVISE'
                  AND created_at >= datetime('now', ?)
                  AND rule_code = ?
                  {dt_filter}
                ORDER BY event_id DESC
                LIMIT 5;
                """,
                tuple(params),
            )
            samples: List[str] = []
            for srow in cur.fetchall():
                try:
                    detail = json.loads(srow["detail_json"] or "{}")
                    instr = str(detail.get("instruction") or "").strip()
                    if instr:
                        is_sec, _ = memory_service._contains_secret_or_credential(instr)
                        if not is_sec:
                            samples.append(instr[:160])
                except Exception:
                    continue
            revise_samples[(rc, dt)] = samples

    # Tạo đề xuất ngoài transaction đọc ở trên
    for row in linter_clusters:
        et, rc, dt, cnt = row["event_type"], row["rule_code"], row["dt"], int(row["cnt"])
        skill_path = _resolve_skill_path(dt)
        action_verb = "tự sửa lỗi lặp lại" if et == "LINTER_FIX" else "cảnh báo lặp lại"
        title = f"Siết hướng dẫn {rc} cho thể loại {dt} ({cnt} ca)"
        rationale = (
            f"Trong {safe_days} ngày qua, doc_linter phải {action_verb} mã `{rc}` "
            f"{cnt} lần với thể loại `{dt}`. Đề xuất bổ sung nhắc nhở rõ hơn trong `{skill_path}`."
        )
        try:
            res = create_or_update_proposal(
                proposal_key=f"TELEMETRY:{et}:{rc}:{dt}",
                target_layer="SKILL_PATCH",
                target_ref=skill_path,
                title=title,
                rationale=rationale,
                proposed_payload={
                    "skill_path": skill_path,
                    "doc_type": dt,
                    "rule_code": rc,
                    "event_type": et,
                    "suggestion": f"Bổ sung ví dụ kiểm soát và checklist phòng tránh lỗi `{rc}` trước khi xuất bản dự thảo `{dt}`.",
                },
                evidence_count=cnt,
                source_type="LINTER_TELEMETRY",
            )
            _tally(res)
        except ValueError as ex:
            logger.warning(f"[SleepCompute] Bỏ qua cụm {et}:{rc}:{dt} do chốt bảo mật: {ex}")

    for row in revise_clusters:
        rc, dt, cnt = row["rule_code"], row["dt"], int(row["cnt"])
        samples = revise_samples.get((rc, dt), [])
        sample_txt = "; ".join(f'"{s}"' for s in samples[:3]) if samples else "cán bộ nhiều lần yêu cầu chỉnh sửa cùng nhóm quy tắc."
        title = f"Kinh nghiệm biên tập {rc} cho {dt} ({cnt} chỉ đạo sửa)"
        rationale = f"Trong {safe_days} ngày qua có {cnt} chỉ đạo sửa nhóm `{rc}` (thể loại `{dt}`). Ví dụ: {sample_txt}"
        try:
            res = create_or_update_proposal(
                proposal_key=f"REVISE:{rc}:{dt}",
                target_layer="EPISODE",
                target_ref=f"{dt}:{rc}",
                title=title,
                rationale=rationale[:900],
                proposed_payload={
                    "category": "DRAFT_STYLE",
                    "doc_type": dt,
                    "context_summary": f"Biên tập dự thảo thể loại {dt} thường gặp yêu cầu nhóm {rc}.",
                    "action_taken": f"Rà soát kỹ mục liên quan tới {rc} ngay từ bản dự thảo đầu tiên.",
                    "lesson_learned": f"Các chỉ đạo sửa lặp lại từ cán bộ ({cnt} lần): {sample_txt}"[:500],
                    "tags": f"chat_revise, {rc.lower()}, {dt.lower()}",
                    "source_ref": f"sleep_consolidation:{safe_days}d",
                },
                evidence_count=cnt,
                source_type="CHAT_REVISE",
            )
            _tally(res)
        except ValueError as ex:
            logger.warning(f"[SleepCompute] Bỏ qua cụm CHAT_REVISE {rc}:{dt} do chốt bảo mật: {ex}")

    for row in dhtn_clusters:
        rc, dt, doc_cnt = row["rule_code"], row["dt"], int(row["doc_cnt"])
        skill_path = _resolve_skill_path(dt)
        title = f"Nâng cấp Skill từ Diff ĐHTN: {rc} ({doc_cnt} VB {dt})"
        rationale = (
            f"Qua đối chiếu dự thảo AI và văn bản chính thức đã ký trên ĐHTN, lãnh đạo đã sửa nhóm `{rc}` "
            f"trên {doc_cnt} văn bản `{dt}` khác nhau. Đề xuất cập nhật `{skill_path}` ở Pha 4."
        )
        try:
            res = create_or_update_proposal(
                proposal_key=f"DHTN_PATTERN:{rc}:{dt}",
                target_layer="SKILL_PATCH",
                target_ref=skill_path,
                title=title,
                rationale=rationale,
                proposed_payload={
                    "skill_path": skill_path,
                    "doc_type": dt,
                    "rule_code": rc,
                    "suggestion": f"Cập nhật quy chuẩn biên tập `{dt}` nhằm giảm chỉnh sửa thủ công nhóm `{rc}` của Thường trực Đảng uỷ.",
                },
                evidence_count=doc_cnt,
                source_type="DHTN_DIFF",
            )
            _tally(res)
        except ValueError as ex:
            logger.warning(f"[SleepCompute] Bỏ qua cụm DHTN_DIFF {rc}:{dt} do chốt bảo mật: {ex}")

    decay_res = {"archived_episodes": 0, "archived_facts": 0}
    if run_decay:
        try:
            decay_res = memory_service.decay_stale_memories(inactive_days=decay_inactive_days)
        except Exception as ex:
            logger.warning(f"[SleepCompute] Lỗi decay_stale_memories: {ex}")

    pending_total = len(list_proposals(status="PENDING_REVIEW", limit=100))
    return {
        "ok": True,
        "ran_at": datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
        "window_days": safe_days,
        "min_evidence": safe_min,
        "trusted_events_scanned": trusted_scanned,
        "proposals_created": created,
        "proposals_updated": updated,
        "proposals_skipped": skipped,
        "pending_total": pending_total,
        "created_ids": created_ids,
        "decay": decay_res,
    }


# ==============================================================================
# 4. ĐỊNH DẠNG BẢN TIN ZALO ADMIN & LỆNH `/duyet_hoc`
# ==============================================================================

def format_proposals_zalo_message(
    proposals: List[Dict[str, Any]],
    header: str = "🧠 **ĐỀ XUẤT TỰ HỌC CHỜ DUYỆT**",
) -> str:
    """Định dạng ngắn gọn danh sách đề xuất học hỏi gửi Admin qua Zalo."""
    if not proposals:
        return (
            f"{header}\n\n"
            "Hiện không có đề xuất học hỏi nào đang chờ duyệt."
        )

    lines = [header, f"Có **{len(proposals)} đề xuất** đang chờ đồng chí kiểm duyệt:", ""]
    for p in proposals[:8]:
        pid = p["proposal_id"]
        layer = p["target_layer"]
        ev = p.get("evidence_count", 1)
        title = str(p.get("title") or "").strip()
        lines.append(f"• **#{pid}** [{layer} | {ev} ca]: {title}")

    lines.extend([
        "",
        "👉 **Lệnh duyệt nhanh (chỉ Admin):**",
        "- `/duyet_hoc xem <id>` — xem chi tiết",
        "- `/duyet_hoc dong_y <id>` — duyệt & áp dụng",
        "- `/duyet_hoc tu_choi <id> [lý do]` — từ chối",
        "- `/duyet_hoc diff <id>` — xem trước bản vá SKILL.md",
        "- `/duyet_hoc ap_dung <id>` — kiểm thử & áp dụng bản vá SKILL.md",
        "- `/duyet_hoc hoan_tac <id> [lý do]` — hoàn tác bản vá SKILL.md",
        "- `/duyet_hoc chay` — chạy tổng hợp Sleep-Time ngay",
    ])
    return "\n".join(lines)


def handle_admin_zalo_duyet_hoc(text: str, reviewer_name: str = "Admin") -> str:
    """Xử lý lệnh `/duyet_hoc` dành riêng Quản trị viên (Admin) qua Zalo Bot."""
    raw = str(text or "").strip()
    rest = re.sub(r"^/duyet_hoc\s*", "", raw, flags=re.IGNORECASE).strip()

    if not rest or rest.lower() in ("list", "ds", "danh_sach"):
        pending = list_proposals(status="PENDING_REVIEW", limit=8)
        return format_proposals_zalo_message(pending)

    parts = rest.split(None, 2)
    cmd = parts[0].lower()

    if cmd in ("chay", "run"):
        res = run_sleep_consolidation()
        return (
            "🔄 **ĐÃ CHẠY TỔNG HỢP SLEEP-TIME COMPUTE**\n"
            f"- Sự kiện tin cậy đã quét: **{res['trusted_events_scanned']}**\n"
            f"- Đề xuất mới: **{res['proposals_created']}** | Cập nhật: **{res['proposals_updated']}**\n"
            f"- Tổng đề xuất chờ duyệt: **{res['pending_total']}**\n"
            f"- Lưu trữ trí nhớ cũ (decay): **{res['decay']['archived_episodes']}** episode, "
            f"**{res['decay']['archived_facts']}** fact.\n\n"
            "👉 Gõ `/duyet_hoc` để xem danh sách chờ duyệt."
        )

    if len(parts) < 2 or not re.match(r"^\d+$", parts[1]):
        return (
            "⚠️ Cú pháp chưa đúng. Đồng chí vui lòng dùng:\n"
            "- `/duyet_hoc` — xem danh sách chờ duyệt\n"
            "- `/duyet_hoc xem <id>`\n"
            "- `/duyet_hoc dong_y <id> [ghi chú]`\n"
            "- `/duyet_hoc tu_choi <id> [lý do]`\n"
            "- `/duyet_hoc diff <id>`\n"
            "- `/duyet_hoc ap_dung <id>`\n"
            "- `/duyet_hoc hoan_tac <id> [lý do]`\n"
            "- `/duyet_hoc chay`"
        )

    pid = int(parts[1])
    note = parts[2].strip() if len(parts) >= 3 else ""

    if cmd in ("xem", "view", "detail"):
        prop = get_proposal(pid)
        if not prop:
            return f"⚠️ Không tìm thấy đề xuất **#{pid}**."
        return (
            f"📌 **CHI TIẾT ĐỀ XUẤT #{pid}**\n"
            f"- Tầng áp dụng: **{prop['target_layer']}**\n"
            f"- Trạng thái: **{prop['status']}**\n"
            f"- Nguồn / Bằng chứng: `{prop['source_type']}` (**{prop['evidence_count']} ca**)\n"
            f"- Mục tiêu: `{prop.get('target_ref') or 'N/A'}`\n"
            f"- Tiêu đề: **{prop['title']}**\n"
            f"- Căn cứ: {prop['rationale']}\n\n"
            f"👉 Gõ `/duyet_hoc dong_y {pid}` hoặc `/duyet_hoc tu_choi {pid} [lý do]`."
        )

    if cmd in ("dong_y", "duyet", "ok", "approve", "y"):
        try:
            res = approve_proposal(pid, reviewer=reviewer_name, review_note=note, compute_embedding=False)
            extra = (
                f" *(Đã đánh dấu APPROVED — gõ `/duyet_hoc diff {pid}` để xem bản vá hoặc `/duyet_hoc ap_dung {pid}` để kiểm thử & cập nhật SKILL.md.)*"
                if res["target_layer"] == "SKILL_PATCH"
                else f" *(Đã ghi vào trí nhớ: `{res['applied_ref']}`.)*"
            )
            return f"✅ Đã duyệt đề xuất **#{pid}** → trạng thái **{res['status']}**.{extra}"
        except ValueError as ex:
            return f"⚠️ {ex}"

    if cmd in ("tu_choi", "bo", "reject", "huy", "huỷ", "n"):
        try:
            reject_proposal(pid, reviewer=reviewer_name, review_note=note)
            return f"🗑️ Đã từ chối đề xuất **#{pid}** (trạng thái **REJECTED**; hệ thống sẽ không nhắc lại mục này)."
        except ValueError as ex:
            return f"⚠️ {ex}"

    if cmd in ("diff", "preview", "xem_va"):
        from server.services import skill_evolver
        try:
            prev = skill_evolver.generate_skill_patch_preview(pid)
            gate = prev["regression_gate"]
            gate_label = "PASS" if gate["passed"] else f"FAIL ({'; '.join(gate['failed_reasons'])})"
            return (
                f"🔍 **XEM TRƯỚC BẢN VÁ SKILL #{pid}**\n"
                f"- Tệp đích: `{prev['skill_rel_path']}` ({prev['patch_action']})\n"
                f"- Trạng thái đề xuất: **{prev['status']}**\n"
                f"- Kiểm thử hồi quy: **{gate_label}**\n"
                f"- Dòng quy tắc sẽ chèn:\n{prev['bullet_line']}\n\n"
                f"👉 Nếu đã duyệt `APPROVED`, gõ `/duyet_hoc ap_dung {pid}` để áp dụng an toàn."
            )
        except ValueError as ex:
            return f"⚠️ {ex}"

    if cmd in ("ap_dung", "apply", "patch"):
        from server.services import skill_evolver
        try:
            res = skill_evolver.apply_approved_skill_patch(pid, actor=reviewer_name)
            bak_name = Path(res["backup_path"]).name
            return (
                f"✅ **ĐÃ ÁP DỤNG BẢN VÁ SKILL #{pid}**\n"
                f"- Tệp cập nhật: `{res['skill_rel_path']}` ({res['patch_action']})\n"
                f"- Regression Gate: **PASS** (6/6 chốt)\n"
                f"- Bản sao lưu: `{bak_name}`\n"
                f"- Hoàn tác bất cứ lúc nào bằng: `/duyet_hoc hoan_tac {pid}`"
            )
        except (ValueError, RuntimeError) as ex:
            return f"⚠️ {ex}"

    if cmd in ("hoan_tac", "rollback", "undo"):
        from server.services import skill_evolver
        try:
            res = skill_evolver.rollback_skill_patch(pid, actor=reviewer_name, reason=note)
            return (
                f"↩️ **ĐÃ HOÀN TÁC BẢN VÁ SKILL #{pid}**\n"
                f"- Tệp: `{res['skill_rel_path']}` (chế độ `{res['rollback_mode']}`)\n"
                f"- Trạng thái đề xuất: **{res['status']}**\n"
                f"- Quy tắc thực chiến còn lại: **{res['remaining_learned_rules']}**"
            )
        except ValueError as ex:
            return f"⚠️ {ex}"

    return (
        f"⚠️ Không nhận diện được lệnh con `{cmd}`. "
        "Các lệnh hợp lệ: `list`, `xem <id>`, `dong_y <id>`, `tu_choi <id>`, `diff <id>`, `ap_dung <id>`, `hoan_tac <id>`, `chay`."
    )
