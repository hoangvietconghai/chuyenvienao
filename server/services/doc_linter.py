# -*- coding: utf-8 -*-
"""
server/services/doc_linter.py
=============================
Bộ Hậu kiểm Tự động & Kiểm toán Số liệu (Deterministic Quality Gate & Post-Generation Numeric Auditor)
cho Văn phòng Đảng uỷ xã Công Hải, tỉnh Khánh Hoà.

Cung cấp:
1. lint_and_fix_payload(payload, source_text="", check_citations_fn=None) -> dict:
   - Auto-fix Tầng 1 (thực hiện im lặng, gọn gàng):
     * Chuẩn hoá chính tả Khối Đảng (oà, uỷ, uý)
     * Tự gỡ tiền tố "V/v " ở trich_yeu nếu doc_type == "CV"
     * Tự xoá kinh_gui nếu doc_type không thuộc {"CV", "TTr"}
     * Chuẩn hoá ngày tháng thân bài sang dd/mm/yyyy
     * Sửa lỗi ghi "VĂN PHÒNG ĐẢNG UỶ" trong thẩm quyền chữ ký / tên cơ quan ban hành VPĐU
     * Tự sửa im lặng các cụm từ sót cấp huyện ("Thuận Bắc", "Huyện uỷ", "UBND huyện"...) sang cấp xã/tỉnh tương ứng
   - Cảnh báo xác định:
     * Deadline Sanity (ngày giao việc rơi vào Thứ 7/CN hoặc nằm trong quá khứ)
     * Kiểm tra số hiệu căn cứ qua bảng so_van_ban / van_ban_lien_ket (cảnh báo BI_THAY_THE + gợi ý văn bản thay thế)
   - Post-Generation Numeric Auditor:
     * Đối chiếu số liệu định lượng kèm đơn vị trong noi_dung với source_text
2. audit_numeric_claims(noi_dung, source_text="") -> dict
3. check_cited_documents(text, check_citations_fn=None) -> List[dict]
4. build_standard_docx_filename(doc_type, trich_yeu, co_quan="ĐU", so_hieu="") -> str
"""

import copy
import re
from datetime import date, datetime
from typing import Any, Callable, Dict, List, Optional, Tuple, Union

from server.logger import get_logger
from server.utils.text_processing import correct_party_spelling, normalize_party_doc_type

logger = get_logger("doc_linter")

# Bổ sung thêm các cặp dấu Khối Đảng chưa có trong PARTY_SPELLING_MAP
_EXTRA_PARTY_SPELLING = [
    ("tủy", "tuỷ"), ("Tủy", "Tuỷ"), ("TỦY", "TUỶ"),
    ("nhụy", "nhuỵ"), ("Nhụy", "Nhuỵ"), ("NHỤY", "NHUỴ"),
    ("tụy", "tuỵ"), ("Tụy", "Tuỵ"),
    ("hòe", "hoè"), ("Hòe", "Hoè"), ("HÒE", "HOÈ"),
    ("lòe", "loè"), ("Lòe", "Loè"), ("LÒE", "LOÈ"),
    ("xòe", "xoè"), ("Xòe", "Xoè"), ("XÒE", "XOÈ"),
    ("nhòe", "nhoè"), ("Nhòe", "Nhoè"), ("NHÒE", "NHOÈ"),
    ("họa", "hoạ"), ("Họa", "Hoạ"), ("HỌA", "HOẠ"),
    ("đoàn", "đoàn"),
]

# Từ khoá nhận diện ngữ cảnh thời hạn (tránh nhầm ngày ban hành văn bản căn cứ)
_DEADLINE_CONTEXT_RE = re.compile(
    r"(?:trước|chậm nhất|hạn chót|thời hạn|hạn nộp|hoàn thành(?:\s+trước|\s+trong|\s+vào|\s+đến)?|"
    r"báo cáo(?:\s+trước|\s+về|\s+chậm nhất)?|gửi(?:\s+về|\s+lại)?[^\n.;]{0,40}?(?:trước|chậm nhất)|"
    r"triển khai xong(?:\s+trước)?|đến hết ngày|đến ngày|trước\s+\d{1,2}\s*(?:giờ|h)\d{0,2})"
    r"[^\n.;]{0,25}?\b(?:ngày\s+)?(\d{1,2})[\/\-](\d{1,2})(?:[\/\-](\d{4}))?\b",
    re.IGNORECASE,
)

# Regex trích xuất số hiệu văn bản hành chính Đảng / Nhà nước
_CITATION_CODE_RE = re.compile(
    r"\b(\d{1,4}(?:-[A-Za-zĐđ]{1,5}/[A-Za-zĐđ0-9\-]+|/[A-Za-zĐđ]{1,5}-[A-Za-zĐđ0-9\-]+))\b"
)

# Regex trích xuất số liệu định lượng kèm đơn vị
_QUANTITATIVE_RE = re.compile(
    r"(?<!\d)(\d+(?:[.,]\d+)?(?:\s*[-–]\s*\d+(?:[.,]\d+)?)?)\s*"
    r"(%|tỷ\s+đồng|triệu\s+đồng|nghìn\s+đồng|tỷ|triệu|ha|km2|km²|km|m2|m²|m3|m³|"
    r"đảng\s+viên|hộ\s+nghèo|hộ\s+cận\s+nghèo|hộ\s+dân|hồ\s+sơ|chi\s+bộ|đảng\s+bộ|"
    r"tổ\s+chức\s+đảng|thôn|cán\s+bộ|biên\s+chế|công\s+chức|mô\s+hình|công\s+trình|"
    r"dự\s+án|lớp|cuộc|văn\s+bản|nhiệm\s+vụ|chỉ\s+tiêu|lượt|người)(?![A-Za-zÀ-Ỹà-ỹ])",
    re.IGNORECASE,
)

# Tự sửa im lặng cụm từ sót cấp huyện (bỏ qua ngữ cảnh lịch sử rõ ràng: "cũ", "trước sáp nhập")
_CAP_HUYEN_REPLACEMENTS = [
    (re.compile(r"\b(?:UBND|U[ỷy]\s+ban\s+nhân\s+dân)\s+huyện\s+Thuận\s+Bắc\b(?!\s*\(?\s*(?:cũ|trước\s+sáp\s+nhập))", re.IGNORECASE), "UBND xã Công Hải"),
    (re.compile(r"\b(?:HĐND|Hội\s+đồng\s+nhân\s+dân)\s+huyện\s+Thuận\s+Bắc\b(?!\s*\(?\s*(?:cũ|trước\s+sáp\s+nhập))", re.IGNORECASE), "HĐND xã Công Hải"),
    (re.compile(r"\bHuyện\s+u[ỷy]\s+Thuận\s+Bắc\b(?!\s*\(?\s*(?:cũ|trước\s+sáp\s+nhập))", re.IGNORECASE), "Đảng uỷ xã Công Hải"),
    (re.compile(r"\bhuyện\s+Thuận\s+Bắc\b(?!\s*\(?\s*(?:cũ|trước\s+sáp\s+nhập))", re.IGNORECASE), "xã Công Hải"),
    (re.compile(r"\b(?:UBND|U[ỷy]\s+ban\s+nhân\s+dân)\s+huyện\b(?!\s*(?:Thuận\s+Bắc\s*)?\(?\s*(?:cũ|trước\s+sáp\s+nhập))", re.IGNORECASE), "UBND xã"),
    (re.compile(r"\b(?:HĐND|Hội\s+đồng\s+nhân\s+dân)\s+huyện\b(?!\s*(?:Thuận\s+Bắc\s*)?\(?\s*(?:cũ|trước\s+sáp\s+nhập))", re.IGNORECASE), "HĐND xã"),
    (re.compile(r"\bHuyện\s+u[ỷy]\b(?!\s*(?:Thuận\s+Bắc\s*)?\(?\s*(?:cũ|trước\s+sáp\s+nhập))", re.IGNORECASE), "Đảng uỷ xã"),
]


def fix_cap_huyen_silently(text: str) -> Tuple[str, int]:
    """Tự sửa im lặng các cụm từ sót cấp huyện sang cấp xã tương ứng (bỏ qua ngữ cảnh lịch sử 'cũ')."""
    if not text:
        return text, 0
    total = 0
    res = text
    for pat, repl in _CAP_HUYEN_REPLACEMENTS:
        res, n = pat.subn(repl, res)
        total += n
    return res, total

# Regex chuẩn hoá ngày tháng thân bài sang dd/mm/yyyy (chỉ khớp khi có số cụ thể, không phá placeholder trống)
_BODY_DATE_WORDS_RE = re.compile(
    r"\b(ngày)\s+(\d{1,2})\s+tháng\s+(\d{1,2})\s+năm\s+(\d{4})\b",
    re.IGNORECASE,
)


def fix_party_spelling(text: str) -> str:
    """Chuẩn hoá toàn diện chính tả Khối Đảng (oà, uỷ, uý)."""
    if not text:
        return text
    res = correct_party_spelling(text)
    for old, new in _EXTRA_PARTY_SPELLING:
        res = res.replace(old, new)
    return res


def normalize_body_dates(text: str) -> Tuple[str, int]:
    """
    Chuyển ngày tháng dạng chữ ('ngày 5 tháng 3 năm 2026') trong thân văn bản
    sang chuẩn số 'ngày 05/03/2026' theo quy định Khối Đảng.
    """
    if not text:
        return text, 0
    count = 0

    def _repl(match: re.Match) -> str:
        nonlocal count
        word = match.group(1)
        d, m, y = int(match.group(2)), int(match.group(3)), int(match.group(4))
        if 1 <= d <= 31 and 1 <= m <= 12:
            count += 1
            return f"{word} {d:02d}/{m:02d}/{y}"
        return match.group(0)

    return _BODY_DATE_WORDS_RE.sub(_repl, text), count


def _flatten_content_lines(noi_dung: Union[List[Any], str, None]) -> List[str]:
    """Chuyển noi_dung / phu_luc thành danh sách các chuỗi để kiểm định."""
    if not noi_dung:
        return []
    if isinstance(noi_dung, str):
        return [noi_dung]
    lines: List[str] = []
    if isinstance(noi_dung, list):
        for item in noi_dung:
            if isinstance(item, str):
                lines.append(item)
            elif isinstance(item, dict):
                for v in item.values():
                    if isinstance(v, str):
                        lines.append(v)
                    elif isinstance(v, list):
                        lines.extend(str(x) for x in v)
    return lines


def _extract_quantitative_tokens(text: str) -> List[Dict[str, str]]:
    """Trích xuất danh sách số liệu định lượng kèm đơn vị từ văn bản."""
    if not text:
        return []
    tokens: List[Dict[str, str]] = []
    seen = set()
    for m in _QUANTITATIVE_RE.finditer(text):
        raw_num = re.sub(r"\s+", "", m.group(1)).replace("–", "-")
        raw_unit = re.sub(r"\s+", " ", m.group(2).strip().lower())
        canonical_num = raw_num.replace(",", ".")
        canonical = f"{canonical_num} {raw_unit}"
        raw_display = f"{m.group(1).strip()}{'' if raw_unit == '%' else ' '}{m.group(2).strip()}"
        if canonical not in seen:
            seen.add(canonical)
            tokens.append(
                {
                    "raw": raw_display,
                    "number": canonical_num,
                    "unit": raw_unit,
                    "canonical": canonical,
                }
            )
    return tokens


def audit_numeric_claims(
    noi_dung: Union[List[Any], str, None],
    source_text: str = "",
) -> Dict[str, Any]:
    """
    Post-Generation Numeric Auditor:
    Trích xuất các con số định lượng kèm đơn vị từ nội dung dự thảo và đối chiếu
    với văn bản nguồn (source_text) để phát hiện số liệu khớp và số liệu mới xuất hiện.
    """
    draft_text = "\n".join(_flatten_content_lines(noi_dung))
    draft_tokens = _extract_quantitative_tokens(draft_text)

    if not source_text or not source_text.strip():
        return {
            "source_provided": False,
            "total_draft_numbers": len(draft_tokens),
            "matched": [],
            "unmatched": [],
            "draft_numbers": [t["raw"] for t in draft_tokens],
        }

    source_tokens = _extract_quantitative_tokens(source_text)
    source_canonicals = {t["canonical"] for t in source_tokens}
    # Chuẩn hoá text nguồn để kiểm tra biến thể dấu phẩy / dấu chấm / khoảng trắng quanh gạch nối
    source_norm = re.sub(r"\s*[-–]\s*", "-", source_text.lower()).replace(",", ".")

    matched: List[str] = []
    unmatched: List[str] = []

    for tok in draft_tokens:
        num = tok["number"]
        unit = tok["unit"]
        is_match = tok["canonical"] in source_canonicals

        if not is_match:
            # Kiểm tra trực tiếp trong source_norm (hỗ trợ trường hợp nguồn ghi số với đơn vị viết tắt/khác nhỏ)
            if unit == "%":
                if re.search(rf"(?<!\d){re.escape(num)}\s*%", source_norm):
                    is_match = True
            else:
                # Khớp chính xác số + đơn vị hoặc số nằm trong chuỗi nguồn sát đơn vị
                if re.search(rf"(?<!\d){re.escape(num)}\s*{re.escape(unit)}", source_norm):
                    is_match = True
                elif "-" in num:
                    parts = num.split("-")
                    if all(re.search(rf"(?<!\d){re.escape(p)}(?!\d)", source_norm) for p in parts):
                        is_match = True

        if is_match:
            matched.append(tok["raw"])
        else:
            unmatched.append(tok["raw"])

    return {
        "source_provided": True,
        "total_draft_numbers": len(draft_tokens),
        "matched": matched,
        "unmatched": unmatched,
    }


def extract_cited_so_hieu(text: str) -> List[str]:
    """Trích xuất danh sách duy nhất các số hiệu văn bản được viện dẫn trong text."""
    if not text:
        return []
    found: List[str] = []
    seen = set()
    for m in _CITATION_CODE_RE.finditer(text):
        code = m.group(1).strip()
        key = code.upper()
        if key not in seen:
            seen.add(key)
            found.append(code)
    return found


def _default_check_citations_db(codes: List[str]) -> List[Dict[str, Any]]:
    """
    Mặc định tra cứu bảng so_van_ban và van_ban_lien_ket trong SQLite để kiểm tra
    xem số hiệu văn bản viện dẫn có bị BI_THAY_THE hay không.
    """
    if not codes:
        return []

    findings: List[Dict[str, Any]] = []
    try:
        from server.services import db_service

        # Ưu tiên gọi lookup_citation_graph nếu có sẵn từ @rag-architect
        has_graph_fn = hasattr(db_service, "lookup_citation_graph")

        with db_service.get_db_connection() as conn:
            cursor = conn.cursor()
            for code in codes:
                norm_like = f"%{code}%"
                replaced_by = ""
                status = ""
                matched_so_hieu = code

                if has_graph_fn:
                    try:
                        graph = db_service.lookup_citation_graph(code)
                        if isinstance(graph, dict):
                            doc_info = graph.get("document") or {}
                            if graph.get("is_replaced") or str(graph.get("trang_thai_hieu_luc", "")).upper() == "BI_THAY_THE":
                                status = "BI_THAY_THE"
                                matched_so_hieu = (
                                    (doc_info.get("so_hieu_vb") if isinstance(doc_info, dict) else None)
                                    or graph.get("so_hieu")
                                    or code
                                )
                                if isinstance(doc_info, dict):
                                    replaced_by = doc_info.get("bi_thay_the_boi_so_hieu") or ""
                            if not replaced_by:
                                for rel in graph.get("replaced_by") or []:
                                    if isinstance(rel, dict):
                                        cand = rel.get("so_hieu") or rel.get("so_hieu_vb") or rel.get("vb_nguon_so_hieu") or ""
                                        if cand:
                                            status = "BI_THAY_THE"
                                            replaced_by = cand
                                            break
                    except Exception:
                        pass

                # Truy vấn trực tiếp so_van_ban + van_ban_lien_ket (luôn tương thích mọi phiên bản DB)
                if status != "BI_THAY_THE":
                    cursor.execute(
                        """
                        SELECT so_hieu_vb, trang_thai_hieu_luc, bi_thay_the_boi_so_hieu
                        FROM so_van_ban
                        WHERE UPPER(so_hieu_vb) = UPPER(?) OR so_hieu_vb LIKE ?
                        LIMIT 1;
                        """,
                        (code, norm_like),
                    )
                    row = cursor.fetchone()
                    if row:
                        matched_so_hieu = row["so_hieu_vb"] or code
                        status = (row["trang_thai_hieu_luc"] or "").upper()
                        replaced_by = row["bi_thay_the_boi_so_hieu"] or ""

                if status != "BI_THAY_THE" or not replaced_by:
                    cursor.execute(
                        """
                        SELECT vb_nguon_so_hieu, vb_dich_so_hieu, loai_quan_he
                        FROM van_ban_lien_ket
                        WHERE (UPPER(vb_dich_so_hieu) = UPPER(?) OR vb_dich_so_hieu LIKE ?)
                          AND UPPER(loai_quan_he) IN ('THAY_THE', 'BI_THAY_THE')
                        LIMIT 1;
                        """,
                        (code, norm_like),
                    )
                    link_row = cursor.fetchone()
                    if link_row:
                        status = "BI_THAY_THE"
                        if not replaced_by:
                            replaced_by = link_row["vb_nguon_so_hieu"] or ""

                if status == "BI_THAY_THE":
                    findings.append(
                        {
                            "so_hieu": matched_so_hieu,
                            "trang_thai_hieu_luc": "BI_THAY_THE",
                            "replaced_by": replaced_by,
                        }
                    )
    except Exception as ex:
        logger.debug(f"Bỏ qua kiểm tra citation DB (DB chưa sẵn sàng hoặc đang test offline): {ex}")

    return findings


def check_cited_documents(
    text: str,
    check_citations_fn: Optional[Callable[[List[str]], List[Dict[str, Any]]]] = None,
) -> List[Dict[str, Any]]:
    """
    Kiểm tra tất cả số hiệu văn bản được viện dẫn trong text xem có văn bản nào đã BI_THAY_THE không.
    Hỗ trợ inject check_citations_fn(codes) để unit test hoặc dùng nguồn tra cứu tuỳ chỉnh.
    """
    codes = extract_cited_so_hieu(text)
    if not codes:
        return []

    checker = check_citations_fn or _default_check_citations_db
    try:
        raw_results = checker(codes) or []
    except Exception as ex:
        logger.warning(f"Lỗi khi kiểm tra hiệu lực văn bản căn cứ: {ex}")
        return []

    replaced_list: List[Dict[str, Any]] = []
    for item in raw_results:
        if not isinstance(item, dict):
            continue
        status = str(item.get("trang_thai_hieu_luc", "")).upper()
        if status == "BI_THAY_THE" or item.get("replaced_by") or item.get("bi_thay_the_boi_so_hieu"):
            replaced_by = item.get("replaced_by") or item.get("bi_thay_the_boi_so_hieu") or ""
            replaced_list.append(
                {
                    "so_hieu": item.get("so_hieu") or item.get("so_hieu_vb") or "",
                    "trang_thai_hieu_luc": "BI_THAY_THE",
                    "replaced_by": replaced_by,
                }
            )
    return replaced_list


def _check_deadlines(text: str, today: Optional[date] = None) -> List[Dict[str, Any]]:
    """Kiểm tra tính hợp lý của các mốc thời hạn giao việc (cuối tuần T7/CN hoặc trong quá khứ)."""
    warnings: List[Dict[str, Any]] = []
    if not text:
        return warnings

    ref_today = today or datetime.now().date()
    seen_dates = set()

    for m in _DEADLINE_CONTEXT_RE.finditer(text):
        try:
            d = int(m.group(1))
            mo = int(m.group(2))
            y = int(m.group(3)) if m.group(3) else ref_today.year
            dl_date = date(y, mo, d)
        except ValueError:
            continue

        key = dl_date.isoformat()
        if key in seen_dates:
            continue
        seen_dates.add(key)

        date_str = dl_date.strftime("%d/%m/%Y")
        if dl_date < ref_today:
            warnings.append(
                {
                    "code": "DEADLINE_PAST",
                    "severity": "error",
                    "field": "noi_dung",
                    "date": date_str,
                    "message": f"Mốc thời hạn {date_str} nằm trong quá khứ (so với ngày hiện tại {ref_today.strftime('%d/%m/%Y')}).",
                    "suggestion": "Điều chỉnh mốc thời hạn phù hợp với thời điểm ban hành văn bản.",
                }
            )
        if dl_date.weekday() in (5, 6):
            day_name = "Thứ 7" if dl_date.weekday() == 5 else "Chủ nhật"
            warnings.append(
                {
                    "code": "DEADLINE_WEEKEND",
                    "severity": "warning",
                    "field": "noi_dung",
                    "date": date_str,
                    "message": f"Mốc thời hạn {date_str} rơi vào ngày nghỉ cuối tuần ({day_name}).",
                    "suggestion": "Cân nhắc điều chỉnh sang ngày làm việc gần nhất (Thứ 6 hoặc Thứ 2).",
                }
            )

    return warnings


def lint_and_fix_payload(
    payload: Dict[str, Any],
    source_text: str = "",
    check_citations_fn: Optional[Callable[[List[str]], List[Dict[str, Any]]]] = None,
    reference_today: Optional[date] = None,
) -> Dict[str, Any]:
    """
    Hậu kiểm xác định & tự sửa Tầng 1 cho payload văn bản Đảng trước khi xuất Word (.docx).

    Args:
        payload: Dict payload chuẩn của export_docx.py.
        source_text: Văn bản nguồn để chạy Post-Generation Numeric Auditor (nếu có).
        check_citations_fn: Hàm tuỳ chọn nhận List[str] số hiệu và trả về danh sách văn bản BI_THAY_THE.
        reference_today: Ngày tham chiếu kiểm tra Deadline Sanity (mặc định là ngày hiện tại).

    Returns:
        {
            "payload": fixed_payload,
            "auto_fixes": List[str],
            "warnings": List[Dict[str, Any]],
            "numeric_audit": Dict[str, Any],
            "passed": bool,
        }
    """
    fixed = copy.deepcopy(payload) if isinstance(payload, dict) else {}
    auto_fixes: List[str] = []
    fix_events: List[Dict[str, Any]] = []
    warnings: List[Dict[str, Any]] = []

    raw_type = str(fixed.get("doc_type") or "CV").strip()
    doc_type = normalize_party_doc_type(raw_type)
    fixed["doc_type"] = doc_type

    # ------------------------------------------------------------------
    # AUTO-FIX TẦNG 1 (Thực hiện im lặng, gọn gàng)
    # ------------------------------------------------------------------

    # 1.1 Chuẩn hoá chính tả Khối Đảng (oà, uỷ, uý) trên các trường văn bản
    spelling_changed = False
    text_fields = [
        "co_quan_cap_tren",
        "co_quan_ban_hanh",
        "dia_danh_ngay",
        "ten_loai",
        "trich_yeu",
        "tieu_de",
        "tham_quyen",
        "chuc_vu",
        "nguoi_ky",
    ]
    for field in text_fields:
        val = fixed.get(field)
        if isinstance(val, str):
            new_val = fix_party_spelling(val)
            if new_val != val:
                fixed[field] = new_val
                spelling_changed = True

    for list_field in ("kinh_gui", "noi_dung", "noi_nhan", "phu_luc"):
        val = fixed.get(list_field)
        if isinstance(val, str):
            new_val = fix_party_spelling(val)
            if new_val != val:
                fixed[list_field] = new_val
                spelling_changed = True
        elif isinstance(val, list):
            new_list = []
            for item in val:
                if isinstance(item, str):
                    new_item = fix_party_spelling(item)
                    if new_item != item:
                        spelling_changed = True
                    new_list.append(new_item)
                else:
                    new_list.append(item)
            fixed[list_field] = new_list

    if spelling_changed:
        msg = "Chuẩn hoá chính tả Khối Đảng (oà, uỷ, uý)."
        auto_fixes.append(msg)
        fix_events.append({"code": "PARTY_SPELLING", "count": 1, "message": msg})

    # 1.2 Tự gỡ tiền tố "V/v " ở trich_yeu nếu doc_type == "CV"
    if doc_type == "CV" and isinstance(fixed.get("trich_yeu"), str):
        old_ty = fixed["trich_yeu"]
        new_ty = re.sub(r"^\s*v\s*/\s*v\s*[:\-]?\s*", "", old_ty, flags=re.IGNORECASE).strip()
        if new_ty != old_ty:
            fixed["trich_yeu"] = new_ty
            msg = "Gỡ tiền tố 'V/v' trong trích yếu Công văn."
            auto_fixes.append(msg)
            fix_events.append({"code": "CV_REMOVE_VV", "count": 1, "message": msg})

    # 1.3 Tự xoá kinh_gui nếu doc_type không thuộc {"CV", "TTr", "GM"}
    if doc_type not in {"CV", "TTr", "TTR", "GM"}:
        kg = fixed.get("kinh_gui")
        if kg:
            fixed["kinh_gui"] = []
            msg = f"Xoá khối Kính gửi không phù hợp với thể loại {doc_type}."
            auto_fixes.append(msg)
            fix_events.append({"code": "INVALID_KINH_GUI", "count": 1, "message": msg})

    # 1.4 Chuẩn hoá ngày tháng trong thân bài (noi_dung & phu_luc) sang dd/mm/yyyy
    date_fix_count = 0
    for body_field in ("noi_dung", "phu_luc"):
        val = fixed.get(body_field)
        if isinstance(val, str):
            new_val, cnt = normalize_body_dates(val)
            if cnt > 0:
                fixed[body_field] = new_val
                date_fix_count += cnt
        elif isinstance(val, list):
            new_list = []
            for item in val:
                if isinstance(item, str):
                    new_item, cnt = normalize_body_dates(item)
                    date_fix_count += cnt
                    new_list.append(new_item)
                else:
                    new_list.append(item)
            fixed[body_field] = new_list
    if date_fix_count > 0:
        msg = f"Chuẩn hoá {date_fix_count} mốc ngày tháng thân bài sang dạng số dd/mm/yyyy."
        auto_fixes.append(msg)
        fix_events.append({"code": "BODY_DATE_FORMAT", "count": date_fix_count, "message": msg})

    # 1.5 Kiểm tra không còn 'VĂN PHÒNG ĐẢNG UỶ' trong dòng thẩm quyền chữ ký / cơ quan ban hành VPĐU
    tq = str(fixed.get("tham_quyen") or "").strip()
    cv = str(fixed.get("chuc_vu") or "").strip()
    if re.search(r"VĂN\s+PHÒNG\s+ĐẢNG\s+U[ỶY]", tq, re.IGNORECASE):
        if "PHÓ CHÁNH VĂN PHÒNG" in cv.upper():
            fixed["tham_quyen"] = "K/T CHÁNH VĂN PHÒNG"
        elif "CHÁNH VĂN PHÒNG" in cv.upper():
            fixed["tham_quyen"] = "CHÁNH VĂN PHÒNG"
            fixed["chuc_vu"] = ""
        else:
            fixed["tham_quyen"] = "K/T CHÁNH VĂN PHÒNG"
        msg = "Sửa thẩm quyền ký Văn phòng (loại bỏ 'VĂN PHÒNG ĐẢNG UỶ' trên chức danh ký)."
        auto_fixes.append(msg)
        fix_events.append({"code": "VPDU_SIGNATURE_AUTH", "count": 1, "message": msg})

    cq_ct = str(fixed.get("co_quan_cap_tren") or "").strip()
    cq_bh = str(fixed.get("co_quan_ban_hanh") or "").strip()
    if re.search(r"ĐẢNG\s+U[ỶY]\s+XÃ\s+CÔNG\s+HẢI", cq_ct, re.IGNORECASE) and re.search(
        r"^VĂN\s+PHÒNG\s+ĐẢNG\s+U[ỶY]$", cq_bh, re.IGNORECASE
    ):
        fixed["co_quan_ban_hanh"] = "VĂN PHÒNG"
        msg = "Sửa tên cơ quan ban hành Văn phòng thành 'VĂN PHÒNG'."
        auto_fixes.append(msg)
        fix_events.append({"code": "VPDU_AGENCY_HEADER", "count": 1, "message": msg})

    # 1.6 Tự sửa im lặng cụm từ sót cấp huyện (không xuất cảnh báo/giải trình thừa)
    cap_huyen_fix_count = 0
    for field in ("trich_yeu", "tieu_de"):
        val = fixed.get(field)
        if isinstance(val, str):
            new_val, cnt = fix_cap_huyen_silently(val)
            if cnt > 0:
                fixed[field] = new_val
                cap_huyen_fix_count += cnt
    for list_field in ("kinh_gui", "noi_dung", "phu_luc", "noi_nhan"):
        val = fixed.get(list_field)
        if isinstance(val, str):
            new_val, cnt = fix_cap_huyen_silently(val)
            if cnt > 0:
                fixed[list_field] = new_val
                cap_huyen_fix_count += cnt
        elif isinstance(val, list):
            new_list = []
            for item in val:
                if isinstance(item, str):
                    new_item, cnt = fix_cap_huyen_silently(item)
                    cap_huyen_fix_count += cnt
                    new_list.append(new_item)
                else:
                    new_list.append(item)
            fixed[list_field] = new_list
    if cap_huyen_fix_count > 0:
        msg = f"Tự sửa {cap_huyen_fix_count} chỗ còn sót cụm từ cấp huyện."
        auto_fixes.append(msg)
        fix_events.append({"code": "CAP_HUYEN_RESIDUAL", "count": cap_huyen_fix_count, "message": msg})

    # ------------------------------------------------------------------
    # CẢNH BÁO XÁC ĐỊNH (DETERMINISTIC WARNINGS)
    # ------------------------------------------------------------------
    full_body_parts: List[str] = []
    for k in ("trich_yeu", "tieu_de"):
        if isinstance(fixed.get(k), str):
            full_body_parts.append(fixed[k])
    full_body_parts.extend(_flatten_content_lines(fixed.get("kinh_gui")))
    full_body_parts.extend(_flatten_content_lines(fixed.get("noi_dung")))
    full_body_parts.extend(_flatten_content_lines(fixed.get("phu_luc")))
    full_body_parts.extend(_flatten_content_lines(fixed.get("noi_nhan")))
    full_text = "\n".join(full_body_parts)

    # 2.1 Kiểm tra Deadline Sanity
    deadline_warnings = _check_deadlines(full_text, today=reference_today)
    warnings.extend(deadline_warnings)

    # 2.3 Kiểm tra hiệu lực văn bản căn cứ (BI_THAY_THE)
    replaced_citations = check_cited_documents(full_text, check_citations_fn=check_citations_fn)
    for rc in replaced_citations:
        old_code = rc.get("so_hieu", "")
        new_code = rc.get("replaced_by", "")
        suggestion = (
            f"Cập nhật căn cứ sang văn bản thay thế mới nhất: {new_code}."
            if new_code
            else "Kiểm tra và thay thế bằng văn bản mới nhất đang còn hiệu lực."
        )
        warnings.append(
            {
                "code": "CITATION_REPLACED",
                "severity": "error",
                "field": "noi_dung",
                "so_hieu": old_code,
                "replaced_by": new_code,
                "message": f"Văn bản viện dẫn '{old_code}' đã hết hiệu lực (BI_THAY_THE){f' bởi {new_code}' if new_code else ''}.",
                "suggestion": suggestion,
            }
        )

    # ------------------------------------------------------------------
    # POST-GENERATION NUMERIC AUDITOR
    # ------------------------------------------------------------------
    numeric_audit = audit_numeric_claims(
        _flatten_content_lines(fixed.get("noi_dung")) + _flatten_content_lines(fixed.get("phu_luc")),
        source_text=source_text,
    )
    if numeric_audit.get("source_provided") and numeric_audit.get("unmatched"):
        warnings.append(
            {
                "code": "NUMERIC_AUDIT_UNMATCHED",
                "severity": "warning",
                "field": "noi_dung",
                "unmatched": numeric_audit["unmatched"],
                "message": (
                    f"Phát hiện {len(numeric_audit['unmatched'])} số liệu mới chưa thấy trong văn bản nguồn: "
                    + ", ".join(numeric_audit["unmatched"][:10])
                ),
                "suggestion": "Cán bộ đối soát lại các con số này trước khi duyệt ban hành.",
            }
        )

    has_blocking_error = any(w.get("severity") == "error" for w in warnings)
    return {
        "payload": fixed,
        "auto_fixes": auto_fixes,
        "fix_events": fix_events,
        "warnings": warnings,
        "numeric_audit": numeric_audit,
        "passed": not has_blocking_error,
    }


# ==============================================================================
# HELPER ĐẶT TÊN FILE WORD CHUẨN AGENTS.MD
# ==============================================================================

_DOC_TYPE_FILE_PREFIX = {
    "CV": "CV",
    "KH": "KH",
    "BC": "BC",
    "TB": "TB",
    "QD": "QĐ",
    "QĐ": "QĐ",
    "NQ": "NQ",
    "TTR": "TTr",
    "TTr": "TTr",
    "CT": "CT",
    "CTR": "CTr",
    "CTr": "CTr",
    "KL": "KL",
    "QC": "QC",
    "QDI": "QĐi",
    "DA": "ĐA",
    "PA": "PA",
    "GM": "GM",
}

_ABBREV_RULES: List[Tuple[str, str]] = [
    (r"\bBan Thường vụ Tỉnh u[ỷy]\b", "BTV TU"),
    (r"\bBan Chấp hành Đảng bộ tỉnh\b", "BCH TU"),
    (r"\bTỉnh u[ỷy]\s+Khánh Ho[àa]\b", "TU"),
    (r"\bTỉnh u[ỷy]\b", "TU"),
    (r"\bVăn phòng Đảng u[ỷy]\b", "VPĐU"),
    (r"\bBan Thường vụ Đảng u[ỷy](?:\s+xã(?:\s+Công Hải)?)?\b", "BTV ĐU"),
    (r"\bBan Thường vụ\b", "BTV"),
    (r"\bBan Chấp hành Đảng bộ(?:\s+xã(?:\s+Công Hải)?)?\b", "BCH ĐU"),
    (r"\bBan Chấp hành\b", "BCH"),
    (r"\bĐảng u[ỷy]\s+xã\s+Công Hải\b", "ĐU"),
    (r"\bĐảng u[ỷy]\b", "ĐU"),
    (r"\bU[ỷy] ban nhân dân(?:\s+xã(?:\s+Công Hải)?)?\b", "UBND"),
    (r"\bU[ỷy] ban Kiểm tra(?:\s+Đảng u[ỷy])?\b", "UBKT"),
    (r"\bU[ỷy] ban Mặt trận Tổ quốc(?:\s+Việt Nam)?(?:\s+xã)?\b", "MTTQ"),
    (r"\bBan Xây dựng Đảng\b", "BXĐĐ"),
    (r"\bChuyển đổi số\b", "CĐS"),
    (r"\bCông nghệ thông tin\b", "CNTT"),
    (r"\bĐảng viên\b", "ĐV"),
    (r"\bChi bộ\b", "CB"),
    (r"\bKế hoạch\b", "KH"),
    (r"\bNghị quyết\b", "NQ"),
    (r"\bThông báo\b", "TB"),
    (r"\bQuyết định\b", "QĐ"),
    (r"\bChương trình\b", "CTr"),
    (r"\bCông văn\b", "CV"),
    (r"\bTờ trình\b", "TTr"),
    (r"\bBáo cáo\b", "BC"),
    (r"\bKết luận\b", "KL"),
]


def build_standard_docx_filename(
    doc_type: str,
    trich_yeu: str,
    co_quan: str = "ĐU",
    so_hieu: str = "",
) -> str:
    """
    Tạo tên tệp Word (.docx) tiếng Việt rút gọn đúng chuẩn AGENTS.md:
      [Mã loại] [Hành động/Trích yếu rút gọn] [Cơ quan].docx
    Ví dụ:
      - build_standard_docx_filename("BC", "kết quả thẩm định dự thảo Kế hoạch chuyển đổi số", "ĐU")
        -> "BC thẩm định KH CĐS ĐU.docx"
      - build_standard_docx_filename("CV", "tham gia ý kiến vào dự thảo Kế hoạch công tác", "ĐU")
        -> "CV góp ý dự thảo KH công tác ĐU.docx"
    """
    raw_type = (doc_type or "CV").strip()
    prefix = _DOC_TYPE_FILE_PREFIX.get(raw_type, _DOC_TYPE_FILE_PREFIX.get(raw_type.upper(), raw_type.upper()))

    cq_clean = fix_party_spelling((co_quan or "ĐU").strip())
    if re.search(r"văn phòng", cq_clean, re.IGNORECASE):
        cq_tag = "VPĐU"
    elif re.search(r"tỉnh u[ỷy]|^TU$", cq_clean, re.IGNORECASE):
        cq_tag = "TU"
    elif re.search(r"ubnd|nhân dân", cq_clean, re.IGNORECASE):
        cq_tag = "UBND"
    elif cq_clean.upper() in ("VPĐU", "VPDU"):
        cq_tag = "VPĐU"
    elif cq_clean.upper() in ("ĐU", "DU"):
        cq_tag = "ĐU"
    else:
        cq_tag = cq_clean

    ty = fix_party_spelling((trich_yeu or "").strip())
    # Gỡ tiền tố rườm rà mở đầu
    ty = re.sub(r"^\s*v\s*/\s*v\s*[:\-]?\s*", "", ty, flags=re.IGNORECASE)
    ty = re.sub(r"^\s*(?:về việc|về)\s+", "", ty, flags=re.IGNORECASE)
    ty = re.sub(r"^\s*kết quả\s+thẩm định\s+dự thảo\s+", "thẩm định ", ty, flags=re.IGNORECASE)
    ty = re.sub(r"^\s*kết quả\s+thẩm định\s+", "thẩm định ", ty, flags=re.IGNORECASE)
    ty = re.sub(r"^\s*tham gia ý kiến\s+(?:vào\s+)?", "góp ý ", ty, flags=re.IGNORECASE)
    ty = re.sub(r"\s+do\s+.+?\s+trình\s*$", "", ty, flags=re.IGNORECASE)

    # Nếu trích yếu lặp lại chính mã loại ở đầu (VD: doc_type='KH', trich_yeu='Kế hoạch triển khai...')
    full_type_words = {
        "BC": r"báo cáo",
        "KH": r"kế hoạch",
        "CV": r"công văn",
        "TB": r"thông báo",
        "QĐ": r"quyết định",
        "NQ": r"nghị quyết",
        "TTr": r"tờ trình",
        "CTr": r"chương trình",
        "KL": r"kết luận",
    }
    if prefix in full_type_words:
        ty = re.sub(rf"^\s*{full_type_words[prefix]}\s+", "", ty, flags=re.IGNORECASE)

    # Áp dụng bảng viết tắt chuẩn AGENTS.md
    for pat, repl in _ABBREV_RULES:
        ty = re.sub(pat, repl, ty, flags=re.IGNORECASE)

    # Loại bỏ ký tự cấm trên Windows và thu gọn khoảng trắng
    ty = re.sub(r'[<>:"/\\|?*\r\n\t]+', " ", ty)
    ty = re.sub(r"[.,;()]+", " ", ty)
    ty = re.sub(r"\s+", " ", ty).strip()

    # Rút gọn độ dài hợp lý (tối đa ~55 ký tự cho phần trích yếu)
    if len(ty) > 55:
        words = ty.split(" ")
        short_words: List[str] = []
        total_len = 0
        for w in words:
            if total_len + len(w) + (1 if short_words else 0) > 55:
                break
            short_words.append(w)
            total_len += len(w) + (1 if len(short_words) > 1 else 0)
        ty = " ".join(short_words) if short_words else ty[:55].strip()

    # Ghép phần số hiệu nếu được truyền vào (VD: '144')
    so_clean = re.sub(r"[^0-9A-Za-z]", "", (so_hieu or "").split("-")[0]) if so_hieu else ""

    parts = [prefix]
    if so_clean and so_clean not in ty:
        parts.append(so_clean)
    if ty:
        parts.append(ty)

    # Tránh lặp mã cơ quan ở cuối nếu đã kết thúc bằng cq_tag
    joined_body = " ".join(parts).strip()
    if cq_tag and not re.search(rf"\b{re.escape(cq_tag)}$", joined_body, re.IGNORECASE):
        joined_body = f"{joined_body} {cq_tag}"

    joined_body = re.sub(r"\s+", " ", joined_body).strip()
    if not joined_body:
        joined_body = f"{prefix} du thao {cq_tag}"

    return f"{joined_body}.docx"


def record_lint_telemetry(
    lint_result: Dict[str, Any],
    doc_type: str = "",
    session_id: str = "antigravity_local",
    vai_tro: str = "admin_antigravity",
    is_trusted: int = 1,
) -> int:
    """
    Ghi nhận kết quả hậu kiểm (`fix_events` và `warnings`) từ `lint_and_fix_payload()`
    vào bảng `agent_telemetry_events` để phục vụ vòng lặp tự học Sleep-Time Compute.
    Hoàn toàn an toàn (nuốt ngoại lệ để không bao giờ làm hỏng luồng xuất Word).
    """
    if not isinstance(lint_result, dict):
        return 0
    fix_events = lint_result.get("fix_events") or []
    warnings = lint_result.get("warnings") or []
    if not fix_events and not warnings:
        return 0

    try:
        from server.services import db_service
    except Exception as ex:
        logger.debug(f"[doc_linter] Không thể nạp db_service để ghi telemetry: {ex}")
        return 0

    clean_dt = str(doc_type or (lint_result.get("payload") or {}).get("doc_type") or "").strip().upper()
    logged = 0

    for ev in fix_events:
        if not isinstance(ev, dict):
            continue
        try:
            db_service.log_telemetry_event(
                event_type="LINTER_FIX",
                rule_code=str(ev.get("code") or "LINTER_AUTO_FIX"),
                doc_type=clean_dt,
                severity="info",
                session_id=session_id,
                vai_tro=vai_tro,
                is_trusted=is_trusted,
                detail={
                    "count": int(ev.get("count") or 1),
                    "message": str(ev.get("message") or "")[:300],
                },
            )
            logged += 1
        except Exception as ex:
            logger.debug(f"[doc_linter] Lỗi ghi telemetry LINTER_FIX: {ex}")

    for warn in warnings:
        if not isinstance(warn, dict):
            continue
        try:
            db_service.log_telemetry_event(
                event_type="LINTER_WARN",
                rule_code=str(warn.get("code") or "LINTER_WARNING"),
                doc_type=clean_dt,
                severity=str(warn.get("severity") or "warning"),
                session_id=session_id,
                vai_tro=vai_tro,
                is_trusted=is_trusted,
                detail={
                    "field": str(warn.get("field") or ""),
                    "message": str(warn.get("message") or "")[:300],
                },
            )
            logged += 1
        except Exception as ex:
            logger.debug(f"[doc_linter] Lỗi ghi telemetry LINTER_WARN: {ex}")

    return logged
