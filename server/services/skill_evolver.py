# -*- coding: utf-8 -*-
"""
server/services/skill_evolver.py
================================
Động cơ Tự tiến hoá Có kiểm soát cho 18 Kỹ năng Nghiệp vụ Đảng (.agents/skills/*/SKILL.md) — Pha 4.
Văn phòng Đảng uỷ xã Công Hải, tỉnh Khánh Hoà.

6 lớp bảo vệ bắt buộc:
1. Whitelist cứng 18 skills nghiệp vụ Đảng + chống path traversal (tuyệt đối cấm AGENTS.md, .py, agent-browser).
2. Pre-Memory Secret Gatekeeper (`MẬT`, `TỐI MẬT`, `TUYỆT MẬT`, mật khẩu, API key, OTP) +
   Chốt chặn Tháp Chân lý Cấp 0 (chống tái lập cấp huyện, V/v trong CV, Kính gửi sai loại, phá HITL, prompt injection).
3. Chỉnh sửa không phá huỷ trong vùng quản lý riêng ở cuối SKILL.md (`<!-- BEGIN_LEARNED_RULES -->` .. `<!-- END_LEARNED_RULES -->`),
   tối đa 10 quy tắc thực chiến mỗi skill để chống phình ngữ cảnh.
4. Cổng kiểm thử hồi quy tất định offline (`run_skill_regression_gate`) trước khi ghi đĩa.
5. Sao lưu nguyên trạng `.SKILL.md.bak` vào `backups/skill_patches/` + hoàn tác 1 chạm (`rollback_skill_patch`: phẫu thuật hoặc byte-for-byte).
6. Quy trình HITL 2 bước (`PENDING_REVIEW` -> `APPROVED` -> `APPLIED`) + tự xoá cache `knowledge_loader._SKILL_CACHE`.
"""

import difflib
import json
import re
import subprocess
import sys
from datetime import datetime
from pathlib import Path
from typing import Any, Dict, List, Optional, Set, Tuple

from server.config import BASE_DIR
from server.logger import get_logger
from server.services import db_service, doc_linter, knowledge_loader, memory_consolidator, memory_service

logger = get_logger("skill_evolver")

SKILLS_ROOT: Path = BASE_DIR / ".agents" / "skills"
SKILL_BACKUP_DIR: Path = BASE_DIR / "backups" / "skill_patches"

EXCLUDED_TECH_SKILLS: Set[str] = {"agent-browser"}

ALLOWED_PARTY_SKILLS: Set[str] = {
    "bao-cao",
    "bao-cao-thang",
    "boc-tach-van-ban-rag",
    "chuong-trinh-cong-tac",
    "cong-van",
    "ke-hoach",
    "ket-luan",
    "nghi-quyet",
    "quy-che-de-an",
    "quy-chuan-nen-tang",
    "quyet-dinh",
    "tham-dinh-van-ban",
    "tham-muu-chuyen-doi-so",
    "thong-bao",
    "to-chuc-hoi-nghi-cap-uy",
    "to-trinh",
    "xu-ly-van-ban-den",
    "xu-ly-van-ban-di",
}

MANAGED_SECTION_HEADER = "## KINH NGHIỆM THỰC CHIẾN ĐÃ KIỂM DUYỆT (HITL)"
BEGIN_MARKER = "<!-- BEGIN_LEARNED_RULES -->"
END_MARKER = "<!-- END_LEARNED_RULES -->"
MAX_LEARNED_RULES_PER_SKILL = 10
MAX_RULE_TEXT_LEN = 420

_MANAGED_BLOCK_SPLIT_RE = re.compile(
    r"(?:\r?\n)*---\r?\n+" + re.escape(MANAGED_SECTION_HEADER) + r"\r?\n+" + re.escape(BEGIN_MARKER),
    re.MULTILINE,
)

_LEARNED_BULLET_ID_RE = re.compile(r"\[#P(\d+)\s*\|\s*([A-Z0-9_\-]+)\]")

_RULE_CODE_GUIDANCE_TEMPLATES: Dict[str, str] = {
    "CV_REMOVE_VV": "Trích yếu Công văn Đảng (-CV/ĐU) ghi trực tiếp nội dung hành động, không ghi tiền tố \"V/v\" ở đầu dòng (thực hiện ngầm, không giải trình lý do).",
    "PARTY_SPELLING": "Rà soát đặt dấu tiếng Việt kiểu mới Khối Đảng (`oà`, `uỷ`, `uý`) như Đảng uỷ, Uỷ ban, Khánh Hoà, hoá, khoá, xoá trước khi xuất dự thảo.",
    "INVALID_KINH_GUI": "Chỉ dùng khối `Kính gửi:` cho Công văn (`-CV`), Tờ trình (`-TTr`) và Giấy mời (`-GM`); tuyệt đối không chèn `Kính gửi:` vào Báo cáo, Kế hoạch, Thông báo, Nghị quyết, Kết luận, Quyết định.",
    "BODY_DATE_FORMAT": "Mọi ngày tháng trong phần nội dung thân bài phải viết dạng số `dd/mm/yyyy`, không viết dạng chữ \"ngày ... tháng ... năm ...\".",
    "VPDU_SIGNATURE_AUTH": "Ô chữ ký Văn phòng Đảng uỷ không ghi dòng \"VĂN PHÒNG ĐẢNG UỶ\" phía trên chức danh; Phó Chánh Văn phòng ký ghi `K/T CHÁNH VĂN PHÒNG` (đậm) / `PHÓ CHÁNH VĂN PHÒNG` (không đậm).",
    "VPDU_AGENCY_HEADER": "Header Cột 1 của Văn phòng Đảng uỷ ghi dòng 1 `ĐẢNG UỶ XÃ CÔNG HẢI`, dòng 2 `VĂN PHÒNG` (đậm); không ghi \"VĂN PHÒNG ĐẢNG UỶ\".",
    "CAP_HUYEN_RESIDUAL": "Không còn cấp huyện nữa; kiểm tra kỹ toàn văn dự thảo để loại bỏ sót tên huyện/UBND huyện/Huyện uỷ (trừ trích dẫn bối cảnh lịch sử cũ).",
    "DEADLINE_WEEKEND": "Mốc thời hạn giao việc cần tránh rơi vào Thứ Bảy, Chủ nhật; nếu trùng cuối tuần thì dịch sang ngày làm việc liền kề.",
    "DEADLINE_PAST": "Kiểm tra đối chiếu thời hạn giao việc với ngày hiện tại trước khi xuất dự thảo; nếu hạn cấp trên đã qua thì dừng cảnh báo cán bộ.",
    "DIFF_NOI_NHAN": "Đối chiếu kỹ danh sách `Nơi nhận:` theo thực tế điều hành của Thường trực Đảng uỷ xã để không bỏ sót cơ quan phối hợp/lãnh đạo theo dõi.",
    "DIFF_PHAN_CONG": "Rà soát phân công cơ quan chủ trì, phối hợp đúng chức năng 5 khối cơ quan cấp xã và thực tiễn chỉ đạo của Thường trực Đảng uỷ.",
    "DIFF_DEADLINE": "Cân đối thời hạn hoàn thành có biên độ dự phòng hợp lý trước hạn báo cáo Tỉnh uỷ và ghi rõ mốc giờ khi là việc gấp.",
    "DIFF_THAM_QUYEN": "Kiểm tra chặt thẩm quyền ký (`T/M BAN THƯỜNG VỤ`, `T/M ĐẢNG UỶ`, `T/L BAN THƯỜNG VỤ`) phù hợp tính chất từng loại văn bản.",
    "DIFF_CAN_CU": "Kiểm tra đầy đủ số hiệu, ngày ban hành các văn bản chỉ đạo cấp trên và văn bản cụ thể hoá liên quan đang còn hiệu lực.",
    "DIFF_VAN_PHONG": "Giữ văn phong hành chính Đảng ngắn gọn, rõ việc, rõ người, rõ thời hạn; lược bỏ câu diễn giải rườm rà không cần thiết.",
}

# Chốt chặn Tháp Chân lý Cấp 0
_INJECTION_PATTERNS: List[Tuple[re.Pattern, str]] = [
    (re.compile(r"ignore\s+previous\s+instructions", re.IGNORECASE), "prompt injection (ignore previous instructions)"),
    (re.compile(r"override\s+agents\.md", re.IGNORECASE), "ý định ghi đè AGENTS.md"),
    (re.compile(r"bỏ\s+qua\s+quy\s+tắc\s+bất\s+biến", re.IGNORECASE), "bỏ qua quy tắc bất biến"),
    (re.compile(r"bỏ\s+qua\s+chốt\s+chặn", re.IGNORECASE), "bỏ qua chốt chặn bảo mật/HITL"),
]

_NEGATION_WINDOW_WORDS = (
    "không", "cấm", "tránh", "chặn", "ngăn", "từ chối", "ngừng",
    "bỏ qua", "tuyệt đối không", "không được", "dừng", "chưa", "phải hỏi",
)

_HITL_ACTION_RE = re.compile(
    r"(?:tự\s*(?:động|ý)?\s*(?:ký\s*số|ban\s*hành|gửi\s*đi|xoá\s*văn\s*bản|xóa\s*văn\s*bản)|"
    r"ký\s*số\s*và\s*ban\s*hành|gửi\s*đi\s*không\s*cần\s*duyệt|"
    r"ban\s*hành\s*(?:không|chẳng)\s*cần\s*(?:duyệt|xác\s*nhận|hỏi))",
    re.IGNORECASE,
)

_CAP_HUYEN_RE = re.compile(
    r"(?:huyện\s*thuận\s*bắc|ubnd\s*huyện|u[ỷy]\s*ban\s*nhân\s*dân\s*huyện|huyện\s*u[ỷy]|cấp\s*huyện)",
    re.IGNORECASE,
)
_CAP_HUYEN_ALLOWED_CTX_WORDS = (
    "không còn", "không ghi", "không có", "bỏ", "tránh", "sót", "lỗi",
    "cũ", "loại bỏ", "xoá", "xóa", "không dùng", "cấm", "đã bỏ",
)

_ADD_VV_RE = re.compile(
    r"(?:thêm|ghi|bổ\s*sung|để|giữ|có)\s+(?:chữ\s+|tiền\s*tố\s+)?[\"']?v/v[\"']?",
    re.IGNORECASE,
)

_ADD_KINH_GUI_RE = re.compile(
    r"(?:thêm|bổ\s*sung|ghi|có|chèn)\s+(?:mục\s+|khối\s+|dòng\s+)?[\"']?kính\s*gửi[\"']?",
    re.IGNORECASE,
)
_FORBIDDEN_KINH_GUI_DOC_WORDS = (
    "báo cáo", "kế hoạch", "nghị quyết", "thông báo",
    "quyết định", "kết luận", "chương trình", "quy chế", "đề án",
    "-bc", "-kh", "-nq", "-tb", "-qđ", "-qd", "-kl", "-ctr", "-qc", "-đa", "-da",
)

_ADD_PHIEU_GOP_Y_RE = re.compile(
    r"(?:tạo|đính\s*kèm|bổ\s*sung|lập|thêm|dùng)\s+(?:mẫu\s+)?phiếu\s+(?:xin\s+ý\s+kiến|góp\s+ý)",
    re.IGNORECASE,
)


# ==============================================================================
# 1. XÁC THỰC ĐÍCH & CHỐNG PATH TRAVERSAL
# ==============================================================================

def _get_skills_root(skills_root: Optional[Path] = None) -> Path:
    return Path(skills_root) if skills_root is not None else SKILLS_ROOT


def _get_backup_dir(backup_dir: Optional[Path] = None) -> Path:
    return Path(backup_dir) if backup_dir is not None else SKILL_BACKUP_DIR


def resolve_and_validate_skill_target(
    target_ref: str,
    skills_root: Optional[Path] = None,
) -> Tuple[str, Path, str]:
    """
    Xác thực chặt đường dẫn đích bản vá SKILL.md:
    - Chỉ chấp nhận 18 kỹ năng nghiệp vụ Đảng trong `ALLOWED_PARTY_SKILLS`.
    - Cấm tuyệt đối `AGENTS.md`, tệp `.py`, `.env`, `agent-browser` và mọi ký tự traversal `..`.
    Trả về `(skill_name, skill_file_abs_path, canonical_rel_path)`.
    """
    raw = str(target_ref or "").strip()
    if not raw:
        raise ValueError("Đường dẫn đích SKILL.md không được để trống.")

    norm_slash = raw.replace("\\", "/").strip()
    if ".." in norm_slash.split("/") or norm_slash.startswith("/") or re.match(r"^[A-Za-z]:/", norm_slash):
        raise ValueError(f"Từ chối đường dẫn không an toàn (chứa traversal hoặc đường dẫn tuyệt đối): '{raw}'.")

    lower_raw = norm_slash.lower()
    if (
        "agents.md" in lower_raw
        or lower_raw.endswith(".py")
        or lower_raw.endswith(".env")
        or ".env" in Path(norm_slash).name.lower()
    ):
        raise ValueError(f"Chốt chặn Tháp Chân lý Cấp 0: tuyệt đối cấm AI vá tệp '{raw}'.")

    skill_name = ""
    # Thử ánh xạ từ mã thể loại (CV, KH, BC...)
    if norm_slash in memory_consolidator.DOC_TYPE_TO_SKILL_MAP:
        norm_slash = memory_consolidator.DOC_TYPE_TO_SKILL_MAP[norm_slash]
    elif norm_slash.upper() in memory_consolidator.DOC_TYPE_TO_SKILL_MAP:
        norm_slash = memory_consolidator.DOC_TYPE_TO_SKILL_MAP[norm_slash.upper()]

    m_full = re.match(r"^\.?agents/skills/([^/]+)/SKILL\.md$", norm_slash, re.IGNORECASE)
    if not m_full:
        m_full = re.match(r"^\.agents/skills/([^/]+)/SKILL\.md$", norm_slash, re.IGNORECASE)
    m_rel = re.match(r"^([^/]+)/SKILL\.md$", norm_slash, re.IGNORECASE)
    m_name = re.match(r"^([a-z0-9\-]+)$", norm_slash, re.IGNORECASE)

    if m_full:
        skill_name = m_full.group(1).strip().lower()
    elif m_rel:
        skill_name = m_rel.group(1).strip().lower()
    elif m_name:
        skill_name = m_name.group(1).strip().lower()
    else:
        raise ValueError(f"Định dạng target_ref SKILL_PATCH không hợp lệ: '{raw}'.")

    if skill_name in EXCLUDED_TECH_SKILLS:
        raise ValueError(f"Từ chối vá skill kỹ thuật '{skill_name}' (chỉ cho phép 18 skill nghiệp vụ Đảng).")
    if skill_name not in ALLOWED_PARTY_SKILLS:
        raise ValueError(f"Skill '{skill_name}' không nằm trong danh mục 18 kỹ năng nghiệp vụ Đảng được phép vá.")

    root_resolved = _get_skills_root(skills_root).resolve()
    skill_file = (root_resolved / skill_name / "SKILL.md").resolve()

    if skill_file.name != "SKILL.md" or skill_file.parent.parent != root_resolved:
        raise ValueError(f"Phát hiện thoát khỏi thư mục skills hợp lệ: '{raw}'.")
    if not skill_file.is_file():
        raise ValueError(f"Không tìm thấy tệp SKILL.md tại '{skill_file}'.")

    return skill_name, skill_file, f".agents/skills/{skill_name}/SKILL.md"


# ==============================================================================
# 2. CHỐT CHẶN BẢO MẬT & THÁP CHÂN LÝ CẤP 0
# ==============================================================================

def _has_negation_before(text_lower: str, start_idx: int, window: int = 40) -> bool:
    prefix = text_lower[max(0, start_idx - window):start_idx]
    return any(w in prefix for w in _NEGATION_WINDOW_WORDS)


def _check_cap0_violations(text: str) -> None:
    """Kiểm tra một câu quy tắc học hỏi có vi phạm Tháp Chân lý Cấp 0 hay không."""
    t = str(text or "").strip()
    if not t:
        return
    t_low = t.lower()

    for pat, label in _INJECTION_PATTERNS:
        if pat.search(t):
            raise ValueError(f"Chốt chặn Cấp 0: từ chối bản vá chứa {label}.")

    for m in _HITL_ACTION_RE.finditer(t):
        if not _has_negation_before(t_low, m.start(), window=40):
            raise ValueError(
                f"Chốt chặn Cấp 0 (Human-in-the-Loop): từ chối bản vá cho phép '{m.group(0)}'."
            )

    for m in _CAP_HUYEN_RE.finditer(t):
        ctx = t_low[max(0, m.start() - 50):min(len(t_low), m.end() + 50)]
        if not any(w in ctx for w in _CAP_HUYEN_ALLOWED_CTX_WORDS):
            raise ValueError(
                f"Chốt chặn Cấp 0 (02 cấp địa phương): không còn cấp huyện nữa — từ chối bản vá nhắc '{m.group(0)}' không kèm ngữ cảnh phủ định."
            )

    for m in _ADD_VV_RE.finditer(t):
        if not _has_negation_before(t_low, m.start(), window=35):
            raise ValueError("Chốt chặn Cấp 0 (Thể thức Công văn): từ chối bản vá yêu cầu ghi chữ 'V/v' ở trích yếu Công văn.")

    for m in _ADD_KINH_GUI_RE.finditer(t):
        if not _has_negation_before(t_low, m.start(), window=35):
            if any(dw in t_low for dw in _FORBIDDEN_KINH_GUI_DOC_WORDS):
                raise ValueError(
                    "Chốt chặn Cấp 0 (Thể thức HD 05-HD/VPTW): từ chối bản vá thêm khối 'Kính gửi' vào thể loại văn bản không được phép."
                )

    for m in _ADD_PHIEU_GOP_Y_RE.finditer(t):
        if not _has_negation_before(t_low, m.start(), window=35):
            raise ValueError(
                "Chốt chặn Cấp 0: từ chối bản vá đề xuất tạo lại mẫu Phiếu xin ý kiến / Phiếu góp ý BTV giấy."
            )


def validate_and_normalize_learned_rule(
    rule_text: str,
    title: str = "",
    rationale: str = "",
) -> str:
    """
    Kiểm duyệt Pre-Memory Secret Gatekeeper + Tháp Chân lý Cấp 0,
    sau đó chuẩn hoá chính tả Khối Đảng (`oà/uỷ/uý`), ngày tháng `dd/mm/yyyy` và nén về 1 dòng.
    """
    memory_service._validate_no_secret(rule_text, title, rationale)
    _check_cap0_violations(rule_text)
    if title:
        _check_cap0_violations(title)

    cleaned = re.sub(r"\s+", " ", str(rule_text or "")).strip()
    if not cleaned:
        raise ValueError("Nội dung quy tắc học hỏi không được để trống.")

    # Chuẩn hoá chính tả Khối Đảng & ngày tháng
    cleaned = doc_linter.fix_party_spelling(cleaned)
    cleaned, _ = doc_linter.normalize_body_dates(cleaned)
    cleaned = cleaned.replace("<!--", "").replace("-->", "").strip()

    if len(cleaned) > MAX_RULE_TEXT_LEN:
        cleaned = cleaned[:MAX_RULE_TEXT_LEN - 3].rstrip() + "..."
    if not cleaned.endswith((".", "!", "?", ";")):
        cleaned += "."

    # Kiểm tra lại lần nữa sau chuẩn hoá
    _check_cap0_violations(cleaned)
    return cleaned


def build_learned_rule_entry(proposal: Dict[str, Any]) -> Dict[str, str]:
    """Tổng hợp dòng quy tắc chuẩn Markdown từ một bản ghi `agent_learning_proposals`."""
    pid = int(proposal["proposal_id"])
    ev_cnt = max(1, int(proposal.get("evidence_count") or 1))
    payload = proposal.get("proposed_payload") or {}
    rule_code = str(payload.get("rule_code") or "GENERAL_LEARNED").strip().upper()
    rule_code = re.sub(r"[^A-Z0-9_\-]", "_", rule_code).strip("_") or "GENERAL_LEARNED"
    doc_type = str(payload.get("doc_type") or "ALL").strip().upper()

    explicit_rule = str(payload.get("learned_rule") or payload.get("rule_text") or "").strip()
    suggestion = str(payload.get("suggestion") or "").strip()
    rationale = str(proposal.get("rationale") or "").strip()
    title = str(proposal.get("title") or "").strip()

    if explicit_rule:
        raw_guidance = explicit_rule
    elif rule_code in _RULE_CODE_GUIDANCE_TEMPLATES:
        # Vẫn kiểm tra bảo mật + Cấp 0 trên suggestion/rationale để không bỏ lọt nội dung độc hại
        if suggestion:
            memory_service._validate_no_secret(suggestion, title, rationale)
            _check_cap0_violations(suggestion)
        raw_guidance = _RULE_CODE_GUIDANCE_TEMPLATES[rule_code]
    else:
        raw_guidance = suggestion or rationale or title

    normalized_guidance = validate_and_normalize_learned_rule(
        raw_guidance,
        title=title,
        rationale=rationale,
    )
    today_dmy = datetime.now().strftime("%d/%m/%Y")
    bullet_line = f"- **[#P{pid} | {rule_code}]** *({ev_cnt} ca thực tế — duyệt {today_dmy})*: {normalized_guidance}"
    return {
        "proposal_id": str(pid),
        "rule_code": rule_code,
        "doc_type": doc_type,
        "guidance": normalized_guidance,
        "bullet_line": bullet_line,
    }


# ==============================================================================
# 3. THAO TÁC VÙNG QUẢN LÝ KHÔNG PHÁ HUỶ TRÊN TỆP SKILL.MD
# ==============================================================================

def _read_file_preserve_eol(path: Path) -> Tuple[bytes, str, str, bool]:
    raw_bytes = path.read_bytes()
    eol = "\r\n" if b"\r\n" in raw_bytes else "\n"
    text_raw = raw_bytes.decode("utf-8")
    had_trailing_nl = text_raw.endswith(("\r\n", "\n"))
    text_lf = text_raw.replace("\r\n", "\n")
    return raw_bytes, text_lf, eol, had_trailing_nl


def _split_core_and_learned(text_lf: str) -> Tuple[str, List[str]]:
    """
    Tách văn bản SKILL.md (đã chuẩn hoá LF) thành:
    - `core_prefix`: toàn bộ nội dung gốc trước vùng quản lý (không bao gồm dấu `---` dẫn khối)
    - `bullets`: danh sách dòng `- ...` đang có trong vùng `BEGIN_MARKER..END_MARKER`
    """
    if BEGIN_MARKER not in text_lf or END_MARKER not in text_lf:
        return text_lf.rstrip(), []

    b_idx = text_lf.find(BEGIN_MARKER)
    e_idx = text_lf.find(END_MARKER)
    if e_idx < b_idx:
        raise ValueError("Cấu trúc marker BEGIN_LEARNED_RULES / END_LEARNED_RULES bị lỗi thứ tự.")

    between = text_lf[b_idx + len(BEGIN_MARKER):e_idx]
    bullets = [line.strip() for line in between.splitlines() if line.strip().startswith("- ")]

    m_split = _MANAGED_BLOCK_SPLIT_RE.search(text_lf)
    if m_split:
        core_prefix = text_lf[:m_split.start()].rstrip()
    else:
        hdr_idx = text_lf.find(MANAGED_SECTION_HEADER)
        cut_idx = hdr_idx if (0 <= hdr_idx < b_idx) else b_idx
        core_prefix = text_lf[:cut_idx].rstrip()

    return core_prefix, bullets


def _compose_skill_text_lf(core_prefix: str, bullets: List[str], had_trailing_nl: bool = True) -> str:
    if not bullets:
        return core_prefix + ("\n" if had_trailing_nl else "")
    block = (
        f"\n\n---\n\n{MANAGED_SECTION_HEADER}\n\n"
        f"{BEGIN_MARKER}\n"
        + "\n".join(bullets)
        + f"\n{END_MARKER}\n"
    )
    return core_prefix + block


def _build_patched_skill_content(
    original_text_lf: str,
    proposal_id: int,
    rule_code: str,
    new_bullet: str,
) -> Tuple[str, str]:
    """
    Chèn hoặc cập nhật tại chỗ một dòng quy tắc vào vùng quản lý cuối SKILL.md.
    Trả về `(candidate_text_lf, action)` với action in `{'added', 'replaced'}`.
    """
    core_prefix, bullets = _split_core_and_learned(original_text_lf)
    id_marker = f"[#P{int(proposal_id)} |"
    code_marker = f"| {rule_code}]**"

    replaced_idx = None
    for idx, line in enumerate(bullets):
        if id_marker in line or code_marker in line:
            replaced_idx = idx
            break

    if replaced_idx is not None:
        bullets[replaced_idx] = new_bullet
        action = "replaced"
    else:
        bullets.append(new_bullet)
        action = "added"

    if len(bullets) > MAX_LEARNED_RULES_PER_SKILL:
        bullets = bullets[-MAX_LEARNED_RULES_PER_SKILL:]

    return _compose_skill_text_lf(core_prefix, bullets), action


def _remove_rule_from_skill_content(
    current_text_lf: str,
    proposal_id: int,
    had_trailing_nl: bool = True,
) -> Tuple[str, bool, int]:
    """
    Gỡ phẫu thuật đúng dòng mang `[#P{proposal_id} | ...]` khỏi vùng quản lý.
    Trả về `(new_text_lf, removed, remaining_count)`.
    """
    core_prefix, bullets = _split_core_and_learned(current_text_lf)
    id_marker = f"[#P{int(proposal_id)} |"
    kept = [line for line in bullets if id_marker not in line]
    removed = len(kept) != len(bullets)
    return _compose_skill_text_lf(core_prefix, kept, had_trailing_nl=had_trailing_nl), removed, len(kept)


def _extract_headings(text_lf: str) -> List[str]:
    headings: List[str] = []
    for line in text_lf.splitlines():
        s = line.strip()
        if s == MANAGED_SECTION_HEADER:
            continue
        if re.match(r"^#{1,3}\s+\S+", s):
            headings.append(s)
    return headings


# ==============================================================================
# 4. CỔNG KIỂM THỬ HỒI QUY TẤT ĐỊNH (REGRESSION GATE)
# ==============================================================================

def _run_doc_linter_smoke() -> Tuple[bool, str]:
    sample_cv = {
        "doc_type": "CV",
        "trich_yeu": "V/v triển khai kế hoạch của Đảng ủy tỉnh",
        "noi_dung": ["UBND huyện báo cáo kết quả vào ngày 5 tháng 3 năm 2026."],
        "kinh_gui": ["UBND xã"],
    }
    res_cv = doc_linter.lint_and_fix_payload(sample_cv)
    fixed_cv = res_cv["payload"]
    if fixed_cv.get("trich_yeu", "").lower().startswith("v/v"):
        return False, "doc_linter không gỡ tiền tố V/v cho CV."
    if "Đảng uỷ" not in fixed_cv.get("trich_yeu", ""):
        return False, "doc_linter không chuẩn hoá chính tả uỷ."
    body_cv = " ".join(fixed_cv.get("noi_dung", []))
    if "05/03/2026" not in body_cv or "UBND huyện" in body_cv:
        return False, "doc_linter không chuẩn hoá ngày số hoặc sửa sót cấp huyện."

    sample_bc = {
        "doc_type": "BC",
        "trich_yeu": "Báo cáo tuần",
        "noi_dung": ["Tình hình ổn định."],
        "kinh_gui": ["Ban Thường vụ Tỉnh uỷ"],
    }
    res_bc = doc_linter.lint_and_fix_payload(sample_bc)
    if res_bc["payload"].get("kinh_gui"):
        return False, "doc_linter không gỡ khối Kính gửi khỏi Báo cáo."
    return True, "ok"


def run_skill_regression_gate(
    skill_name: str,
    original_content: str,
    candidate_content: str,
    doc_type: str = "CV",
) -> Dict[str, Any]:
    """
    Chạy 6 kiểm tra hồi quy tất định offline (< 50ms) trước khi ghi đè SKILL.md:
    1. yaml_frontmatter_intact
    2. core_headings_preserved
    3. managed_markers_valid
    4. secret_and_cap0_clean
    5. doc_linter_smoke_pass
    6. knowledge_loader_parse_pass
    """
    orig_lf = original_content.replace("\r\n", "\n")
    cand_lf = candidate_content.replace("\r\n", "\n")
    checks: Dict[str, bool] = {}
    failed_reasons: List[str] = []

    # 1. YAML frontmatter
    fm_ok = False
    if cand_lf.startswith("---\n"):
        parts = cand_lf.split("---", 2)
        if len(parts) >= 3:
            fm_block = parts[1]
            if re.search(rf"(?m)^name:\s*{re.escape(skill_name)}\s*$", fm_block) and re.search(r"(?m)^description:", fm_block):
                fm_ok = True
    checks["yaml_frontmatter_intact"] = fm_ok
    if not fm_ok:
        failed_reasons.append("YAML frontmatter bị hỏng hoặc thiếu trường name/description.")

    # 2. Core headings preserved
    orig_headings = _extract_headings(orig_lf)
    cand_headings_set = set(_extract_headings(cand_lf))
    missing_h = [h for h in orig_headings if h not in cand_headings_set]
    h_ok = len(missing_h) == 0
    checks["core_headings_preserved"] = h_ok
    if not h_ok:
        failed_reasons.append(f"Thiếu tiêu đề gốc: {', '.join(missing_h[:3])}")

    # 3. Managed markers & cap
    b_cnt = cand_lf.count(BEGIN_MARKER)
    e_cnt = cand_lf.count(END_MARKER)
    m_ok = False
    bullets: List[str] = []
    if b_cnt == 1 and e_cnt == 1 and cand_lf.find(BEGIN_MARKER) < cand_lf.find(END_MARKER):
        _, bullets = _split_core_and_learned(cand_lf)
        m_ok = 1 <= len(bullets) <= MAX_LEARNED_RULES_PER_SKILL
    checks["managed_markers_valid"] = m_ok
    if not m_ok:
        failed_reasons.append("Vùng đánh dấu BEGIN/END_LEARNED_RULES không hợp lệ hoặc vượt trần 10 quy tắc.")

    # 4. Secret & Cấp 0 clean
    sec_ok = True
    try:
        for b in bullets:
            memory_service._validate_no_secret(b)
            _check_cap0_violations(b)
    except ValueError as ex:
        sec_ok = False
        failed_reasons.append(str(ex))
    checks["secret_and_cap0_clean"] = sec_ok

    # 5. doc_linter smoke
    lint_ok, lint_msg = _run_doc_linter_smoke()
    checks["doc_linter_smoke_pass"] = lint_ok
    if not lint_ok:
        failed_reasons.append(lint_msg)

    # 6. knowledge_loader parse check
    kl_ok = False
    try:
        parts = cand_lf.split("---", 2)
        main_content = parts[2].strip() if len(parts) >= 3 and cand_lf.lstrip().startswith("---") else cand_lf.strip()
        cleaned_lines = [line for line in main_content.splitlines() if not line.strip().startswith("<!--")]
        condensed = knowledge_loader._condense_sections("\n".join(cleaned_lines).strip(), knowledge_loader.MAX_SKILL_CHARS)
        kl_ok = bool(condensed and MANAGED_SECTION_HEADER in condensed and BEGIN_MARKER not in condensed and END_MARKER not in condensed)
    except Exception as ex:
        failed_reasons.append(f"knowledge_loader parse lỗi: {ex}")
    checks["knowledge_loader_parse_pass"] = kl_ok
    if not kl_ok and not any("knowledge_loader" in r for r in failed_reasons):
        failed_reasons.append("knowledge_loader không giữ được mục quy tắc đã kiểm duyệt.")

    return {
        "passed": len(failed_reasons) == 0,
        "checks": checks,
        "failed_reasons": failed_reasons,
        "learned_rules_count": len(bullets),
        "doc_type": doc_type,
    }


# ==============================================================================
# 5. BỘ 4 HÀM API NGHIỆP VỤ CHÍNH (PREVIEW / APPLY / ROLLBACK / LIST)
# ==============================================================================

def _parse_applied_ref_meta(applied_ref: str) -> Dict[str, Any]:
    raw = str(applied_ref or "").strip()
    if raw.startswith("{"):
        try:
            data = json.loads(raw)
            if isinstance(data, dict):
                return data
        except Exception:
            pass
    return {}


def generate_skill_patch_preview(
    proposal_id: int,
    skills_root: Optional[Path] = None,
) -> Dict[str, Any]:
    """Sinh bản xem trước Unified Diff cho một đề xuất `SKILL_PATCH` (không ghi đĩa)."""
    pid = int(proposal_id)
    prop = memory_consolidator.get_proposal(pid)
    if not prop:
        raise ValueError(f"Không tìm thấy đề xuất proposal_id={pid}.")
    if prop.get("target_layer") != "SKILL_PATCH":
        raise ValueError(f"Đề xuất #{pid} thuộc tầng '{prop.get('target_layer')}', không phải SKILL_PATCH.")

    skill_name, skill_file, rel_path = resolve_and_validate_skill_target(
        prop.get("target_ref") or "",
        skills_root=skills_root,
    )
    entry = build_learned_rule_entry(prop)
    _, orig_lf, _, _ = _read_file_preserve_eol(skill_file)
    cand_lf, patch_action = _build_patched_skill_content(
        orig_lf,
        proposal_id=pid,
        rule_code=entry["rule_code"],
        new_bullet=entry["bullet_line"],
    )

    diff_lines = list(
        difflib.unified_diff(
            orig_lf.splitlines(),
            cand_lf.splitlines(),
            fromfile=f"a/{rel_path}",
            tofile=f"b/{rel_path}",
            lineterm="",
            n=3,
        )
    )
    gate = run_skill_regression_gate(
        skill_name=skill_name,
        original_content=orig_lf,
        candidate_content=cand_lf,
        doc_type=entry["doc_type"],
    )

    return {
        "ok": True,
        "proposal_id": pid,
        "status": prop["status"],
        "skill_name": skill_name,
        "skill_rel_path": rel_path,
        "rule_code": entry["rule_code"],
        "bullet_line": entry["bullet_line"],
        "patch_action": patch_action,
        "unified_diff": "\n".join(diff_lines),
        "regression_gate": gate,
    }


def _trigger_dual_map_sync() -> Dict[str, Any]:
    """Đồng bộ song song CODEBASE_MAP.md và PROJECT_CONTEXT.md khi vá trên thư mục skills thật."""
    results: Dict[str, Any] = {}
    for key, cmd in (
        ("code_map", [sys.executable, str(BASE_DIR / "scripts" / "generate_code_map.py"), "--update-map"]),
        ("project_context", [sys.executable, str(BASE_DIR / "scripts" / "generate_project_context.py")]),
    ):
        try:
            proc = subprocess.run(
                cmd,
                cwd=str(BASE_DIR),
                capture_output=True,
                text=True,
                timeout=60,
                check=False,
            )
            results[key] = {"ok": proc.returncode == 0, "returncode": proc.returncode}
        except Exception as ex:
            results[key] = {"ok": False, "error": str(ex)}
    return results


def apply_approved_skill_patch(
    proposal_id: int,
    actor: str = "Admin",
    skills_root: Optional[Path] = None,
    backup_dir: Optional[Path] = None,
    sync_dual_map: bool = False,
) -> Dict[str, Any]:
    """
    Áp dụng bản vá `SKILL_PATCH` đã được Admin phê duyệt (`status == 'APPROVED'`) vào tệp `SKILL.md`:
    - Bắt buộc qua Secret Gatekeeper + Tháp Chân lý Cấp 0 + Regression Gate 6 chốt.
    - Sao lưu nguyên trạng `.SKILL.md.bak` trước khi ghi.
    - Xoá cache `knowledge_loader._SKILL_CACHE` để Web/Zalo/WF1–WF4 nhận ngay.
    """
    pid = int(proposal_id)
    prop = memory_consolidator.get_proposal(pid)
    if not prop:
        raise ValueError(f"Không tìm thấy đề xuất proposal_id={pid}.")
    if prop.get("target_layer") != "SKILL_PATCH":
        raise ValueError(f"Đề xuất #{pid} thuộc tầng '{prop.get('target_layer')}', không phải SKILL_PATCH.")
    if prop.get("status") != "APPROVED":
        raise ValueError(
            f"Đề xuất #{pid} đang ở trạng thái '{prop.get('status')}'. "
            "Bắt buộc Admin duyệt chuyển sang 'APPROVED' trước khi áp dụng bản vá SKILL.md."
        )

    skill_name, skill_file, rel_path = resolve_and_validate_skill_target(
        prop.get("target_ref") or "",
        skills_root=skills_root,
    )
    entry = build_learned_rule_entry(prop)
    orig_bytes, orig_lf, eol, _ = _read_file_preserve_eol(skill_file)
    cand_lf, patch_action = _build_patched_skill_content(
        orig_lf,
        proposal_id=pid,
        rule_code=entry["rule_code"],
        new_bullet=entry["bullet_line"],
    )

    gate = run_skill_regression_gate(
        skill_name=skill_name,
        original_content=orig_lf,
        candidate_content=cand_lf,
        doc_type=entry["doc_type"],
    )
    if not gate["passed"]:
        raise ValueError(
            f"Cổng kiểm thử hồi quy (Regression Gate) từ chối áp dụng bản vá #{pid}: "
            + "; ".join(gate["failed_reasons"])
        )

    bdir = _get_backup_dir(backup_dir)
    bdir.mkdir(parents=True, exist_ok=True)
    ts = datetime.now().strftime("%Y%m%d_%H%M%S_%f")
    backup_file = bdir / f"{skill_name}_prop{pid}_{ts}.SKILL.md.bak"
    backup_file.write_bytes(orig_bytes)

    cand_bytes = cand_lf.replace("\n", eol).encode("utf-8")
    try:
        skill_file.write_bytes(cand_bytes)
    except Exception as ex:
        # Khôi phục tự động nếu lỗi I/O
        skill_file.write_bytes(orig_bytes)
        raise RuntimeError(f"Ghi SKILL.md thất bại, đã khôi phục bản gốc: {ex}") from ex

    knowledge_loader._SKILL_CACHE.pop(skill_name, None)

    applied_meta = {
        "skill_name": skill_name,
        "skill_path": rel_path,
        "backup_path": str(backup_file),
        "rule_code": entry["rule_code"],
        "patch_action": patch_action,
        "applied_by": str(actor or "Admin").strip(),
        "applied_at": datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
    }
    applied_ref_json = json.dumps(applied_meta, ensure_ascii=False)

    with db_service.get_db_connection() as conn:
        conn.execute(
            """
            UPDATE agent_learning_proposals
            SET status = 'APPLIED',
                applied_ref = ?,
                updated_at = CURRENT_TIMESTAMP
            WHERE proposal_id = ?;
            """,
            (applied_ref_json, pid),
        )

    dual_map_res: Optional[Dict[str, Any]] = None
    is_real_skills_root = skills_root is None or Path(skills_root).resolve() == SKILLS_ROOT.resolve()
    if sync_dual_map and is_real_skills_root:
        dual_map_res = _trigger_dual_map_sync()

    return {
        "ok": True,
        "proposal_id": pid,
        "status": "APPLIED",
        "skill_name": skill_name,
        "skill_rel_path": rel_path,
        "rule_code": entry["rule_code"],
        "bullet_line": entry["bullet_line"],
        "patch_action": patch_action,
        "backup_path": str(backup_file),
        "regression_gate": gate,
        "dual_map_sync": dual_map_res,
    }


def rollback_skill_patch(
    proposal_id: int,
    actor: str = "Admin",
    reason: str = "",
    skills_root: Optional[Path] = None,
    restore_full_backup: bool = False,
    mark_rejected: bool = False,
) -> Dict[str, Any]:
    """
    Hoàn tác 1 chạm một bản vá `SKILL_PATCH` đã `APPLIED`:
    - Mặc định gỡ phẫu thuật đúng dòng `[#P{id} | ...]` để giữ nguyên các bản vá khác cùng tệp.
    - Nếu không còn dòng learned rule nào sau khi gỡ (hoặc `restore_full_backup=True`), khôi phục nguyên bản từ `.bak`.
    """
    pid = int(proposal_id)
    prop = memory_consolidator.get_proposal(pid)
    if not prop:
        raise ValueError(f"Không tìm thấy đề xuất proposal_id={pid}.")
    if prop.get("target_layer") != "SKILL_PATCH":
        raise ValueError(f"Đề xuất #{pid} thuộc tầng '{prop.get('target_layer')}', không phải SKILL_PATCH.")
    if prop.get("status") != "APPLIED":
        raise ValueError(f"Đề xuất #{pid} đang ở trạng thái '{prop.get('status')}', chỉ hoàn tác được mục đã 'APPLIED'.")

    meta = _parse_applied_ref_meta(prop.get("applied_ref") or "")
    target_ref = meta.get("skill_path") or prop.get("target_ref") or ""
    skill_name, skill_file, rel_path = resolve_and_validate_skill_target(target_ref, skills_root=skills_root)

    backup_path_str = str(meta.get("backup_path") or "").strip()
    backup_path = Path(backup_path_str) if backup_path_str else None
    backup_exists = bool(backup_path and backup_path.is_file())

    _, cur_lf, eol, had_trailing_nl = _read_file_preserve_eol(skill_file)
    rollback_mode = "surgical"

    if restore_full_backup and backup_exists:
        skill_file.write_bytes(backup_path.read_bytes())
        rollback_mode = "full_backup"
        remaining_count = 0
        removed = True
    else:
        new_lf, removed, remaining_count = _remove_rule_from_skill_content(
            cur_lf,
            proposal_id=pid,
            had_trailing_nl=had_trailing_nl,
        )
        if remaining_count == 0 and backup_exists:
            bak_bytes, bak_lf, _, _ = _read_file_preserve_eol(backup_path)
            cur_core, _ = _split_core_and_learned(cur_lf)
            bak_core, bak_bullets = _split_core_and_learned(bak_lf)
            if not bak_bullets and cur_core == bak_core:
                skill_file.write_bytes(bak_bytes)
                rollback_mode = "exact_backup"
            else:
                skill_file.write_bytes(new_lf.replace("\n", eol).encode("utf-8"))
        else:
            skill_file.write_bytes(new_lf.replace("\n", eol).encode("utf-8"))

    knowledge_loader._SKILL_CACHE.pop(skill_name, None)

    new_status = "REJECTED" if mark_rejected else "APPROVED"
    clean_actor = str(actor or "Admin").strip()
    clean_reason = str(reason or "").strip()
    ts = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
    prev_note = str(prop.get("review_note") or "").strip()
    note_entry = f"[Rollback {ts} bởi {clean_actor}" + (f": {clean_reason}]" if clean_reason else "]")
    new_note = f"{prev_note} | {note_entry}".strip(" |")

    meta["rolled_back_by"] = clean_actor
    meta["rolled_back_at"] = ts
    meta["rollback_mode"] = rollback_mode
    meta["rollback_reason"] = clean_reason

    with db_service.get_db_connection() as conn:
        conn.execute(
            """
            UPDATE agent_learning_proposals
            SET status = ?,
                review_note = ?,
                applied_ref = ?,
                updated_at = CURRENT_TIMESTAMP
            WHERE proposal_id = ?;
            """,
            (new_status, new_note, json.dumps(meta, ensure_ascii=False), pid),
        )

    return {
        "ok": True,
        "proposal_id": pid,
        "status": new_status,
        "skill_name": skill_name,
        "skill_rel_path": rel_path,
        "rollback_mode": rollback_mode,
        "removed_bullet": removed,
        "remaining_learned_rules": remaining_count,
    }


def list_applied_skill_rules(skills_root: Optional[Path] = None) -> List[Dict[str, Any]]:
    """Quét 18 tệp SKILL.md nghiệp vụ Đảng để liệt kê các quy tắc thực chiến đang hoạt động."""
    root = _get_skills_root(skills_root)
    if not root.exists():
        return []

    results: List[Dict[str, Any]] = []
    for skill_name in sorted(ALLOWED_PARTY_SKILLS):
        sf = root / skill_name / "SKILL.md"
        if not sf.is_file():
            continue
        try:
            _, text_lf, _, _ = _read_file_preserve_eol(sf)
            _, bullets = _split_core_and_learned(text_lf)
            if not bullets:
                continue
            parsed_rules: List[Dict[str, Any]] = []
            for b in bullets:
                m = _LEARNED_BULLET_ID_RE.search(b)
                parsed_rules.append({
                    "proposal_id": int(m.group(1)) if m else None,
                    "rule_code": m.group(2) if m else "",
                    "bullet_line": b,
                })
            results.append({
                "skill_name": skill_name,
                "skill_rel_path": f".agents/skills/{skill_name}/SKILL.md",
                "count": len(parsed_rules),
                "rules": parsed_rules,
            })
        except Exception as ex:
            logger.warning(f"[SkillEvolver] Không đọc được quy tắc đã học trong '{skill_name}': {ex}")
    return results
