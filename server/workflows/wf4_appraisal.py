#!/usr/bin/env python
# -*- coding: utf-8 -*-
"""
server/workflows/wf4_appraisal.py
=================================
Quy trình WF4: Thẩm định Văn bản & Đối soát Tiếp thu Kết luận của Văn phòng Đảng uỷ xã Công Hải.

Chế độ 1 (Thẩm định dự thảo cơ quan trình):
  1. Đối soát động với 20 chỉ tiêu Đại hội, hệ chỉ tiêu CĐS 2026-2030, và hiệu lực văn bản căn cứ.
  2. Rà soát trực tiếp thể thức (HD 05-HD/VPTW), thẩm quyền và nội dung chuyên môn qua AI + Document Linter.
  3. Xuất hồ sơ chọn lọc theo yêu cầu cán bộ (generate_appraisal_documents):
     - Mặc định include_bc_tham_dinh=False (KHÔNG tự xuất Báo cáo thẩm định khi cán bộ chưa chọn).
     - Xuất Dự thảo đã chuẩn hoá (include_du_thao=True) và Công văn lấy ý kiến BTV (include_cv_btv=True,
       không dùng tiền tố "V/v", chỉ mời góp ý trực tiếp hoặc gửi văn bản góp ý).
     - Tên tệp tiếng Việt rút gọn đúng chuẩn AGENTS.md (build_standard_docx_filename).

Chế độ 2 (Đối soát Tiếp thu Kết luận cuộc họp - Vòng 2 / Vòng 3):
  - analyze_revision_compliance(draft_v1_text, conclusion_text, draft_v2_text)
  - generate_compliance_table(compliance_data, output_path=None, export_docx=False)
"""

from datetime import datetime
from pathlib import Path
import re
from typing import Any, Dict, List, Optional, Set
import docx
from docx.enum.text import WD_ALIGN_PARAGRAPH, WD_LINE_SPACING
from docx.shared import Mm, Pt

from scripts.export_docx import export_party_document
from server.ai_connector import default_ai_client
from server.config import VAN_BAN_DU_THAO_DIR
from server.plan_registry import verify_draft_against_indicators
from server.prompts.wf4_tham_dinh import (
    get_wf4_messages,
    get_wf4_revision_compliance_messages,
)
from server.services.doc_linter import (
    build_standard_docx_filename,
    fix_party_spelling,
    lint_and_fix_payload,
)

_FOLDER_MAP = {
    "KH": "Ke_hoach",
    "NQ": "Nghi_quyet",
    "QD": "Quyet_dinh",
    "QĐ": "Quyet_dinh",
    "TB": "Thong_bao",
    "BC": "Bao_cao",
    "CV": "Cong_van",
    "KL": "Ket_luan",
    "TTr": "To_trinh",
    "CTR": "Chuong_trinh",
    "CTr": "Chuong_trinh",
}


def _correct_party_spelling(text: str) -> str:
    """Chuẩn hoá các lỗi chính tả khối Đảng (oà, uỷ, uý)."""
    return fix_party_spelling(text or "")


def _unique_non_overwrite_path(directory: Path, filename: str) -> str:
    """
    Trả về đường dẫn an toàn không ghi đè tệp đã tồn tại trên đĩa
    (nếu trùng tên thì thêm hậu tố phiên bản v2, v3... theo quy tắc bảo toàn chỉnh sửa).
    """
    directory.mkdir(parents=True, exist_ok=True)
    candidate = directory / filename
    if not candidate.exists():
        return str(candidate)

    stem = candidate.stem
    suffix = candidate.suffix or ".docx"
    ver = 2
    while True:
        alt = directory / f"{stem} v{ver}{suffix}"
        if not alt.exists():
            return str(alt)
        ver += 1


def standardize_draft_docx(source_docx_path: str, output_path: str) -> str:
    """
    Chuẩn hoá trực tiếp tệp Word dự thảo của cơ quan chuyên môn theo Hướng dẫn 05-HD/VPTW:
    - Lề trang: Trái 30mm, Phải 15mm, Trên 20mm, Dưới 20mm (Khổ A4)
    - Toàn bộ đoạn thân bài: Spacing Before 6pt, After 6pt, Line spacing Exactly 18pt
    - Thụt đầu dòng 1cm (10mm)
    - Font Times New Roman 14
    - Chuẩn hoá chính tả khối Đảng (oà, uỷ, uý)
    """
    doc = docx.Document(source_docx_path)

    # 1. Chuẩn hoá lề trang A4
    for section in doc.sections:
        section.top_margin = Mm(20)
        section.bottom_margin = Mm(20)
        section.left_margin = Mm(30)
        section.right_margin = Mm(15)
        section.page_width = Mm(210)
        section.page_height = Mm(297)

    # 2. Chuẩn hoá các đoạn văn bản (paragraphs)
    for p in doc.paragraphs:
        txt = p.text.strip()
        if not txt:
            continue

        for r in p.runs:
            if r.text:
                r.text = _correct_party_spelling(r.text)
                r.font.name = "Times New Roman"
                if not r.font.size:
                    r.font.size = Pt(14)

        if p.alignment != WD_ALIGN_PARAGRAPH.CENTER and not txt.startswith("---"):
            p.paragraph_format.line_spacing_rule = WD_LINE_SPACING.EXACTLY
            p.paragraph_format.line_spacing = Pt(18)
            p.paragraph_format.space_before = Pt(6)
            p.paragraph_format.space_after = Pt(6)
            p.paragraph_format.first_line_indent = Mm(10)
            if p.alignment != WD_ALIGN_PARAGRAPH.RIGHT:
                p.alignment = WD_ALIGN_PARAGRAPH.JUSTIFY

    # 3. Chuẩn hoá các bảng (Header, Footer, bảng số liệu)
    for table in doc.tables:
        for row in table.rows:
            for cell in row.cells:
                for cp in cell.paragraphs:
                    for cr in cp.runs:
                        if cr.text:
                            cr.text = _correct_party_spelling(cr.text)
                            cr.font.name = "Times New Roman"

    parent_dir = Path(output_path).parent
    parent_dir.mkdir(parents=True, exist_ok=True)
    doc.save(output_path)
    return output_path


def _tokenize_issue(text: str) -> Set[str]:
    """Tách tập từ khoá có nghĩa phục vụ khử trùng lặp tổng quát giữa các phát hiện thẩm định."""
    stopwords = {
        "của", "và", "các", "những", "trong", "cho", "về", "đối", "với", "tại",
        "theo", "được", "cần", "phải", "chưa", "còn", "là", "có", "đề", "nghị",
        "dự", "thảo", "văn", "bản", "nội", "dung", "mục", "phần", "xã", "đảng",
    }
    tokens = re.findall(r"[a-zA-Z0-9À-Ỹà-ỹ]+", (text or "").lower())
    return {t for t in tokens if len(t) >= 2 and t not in stopwords}


def _is_duplicate_issue(candidate: str, existing_token_sets: List[Set[str]]) -> bool:
    """Kiểm tra trùng lặp ngữ nghĩa bằng độ tương đồng Jaccard trên tập từ khoá."""
    cand_tokens = _tokenize_issue(candidate)
    if not cand_tokens:
        return True
    for existing in existing_token_sets:
        if not existing:
            continue
        inter = len(cand_tokens & existing)
        union = len(cand_tokens | existing)
        if union > 0 and (inter / union) >= 0.55:
            return True
    return False


def _contradicts_verified_indicator(issue_text: str, verified_matches: List[Dict[str, Any]]) -> bool:
    """
    Chặn cảnh báo sai của LLM nếu LLM nghi vấn/phủ định một chỉ tiêu Đại hội
    đã được hệ thống đối soát xác nhận là PHÙ HỢP với Nghị quyết số 01-NQ/ĐH.
    """
    low = (issue_text or "").lower()
    if not any(kw in low for kw in ("quá cao", "khó khả thi", "không khả thi", "nghi vấn", "cần giải trình tính khả thi")):
        return False
    for vm in verified_matches:
        ten = (vm.get("ten_chi_tieu") or "").lower()
        gia_tri = (vm.get("gia_tri") or "").lower()
        if (gia_tri and gia_tri in low) or (ten and len(ten) >= 8 and ten[:15] in low):
            return True
    return False


async def analyze_agency_draft(
    draft_text: str,
    submitting_agency: str = "UBND xã",
    attached_submission: str = "",
    rag_context: str = "",
) -> Dict[str, Any]:
    """Thẩm định dự thảo cơ quan chuyên môn qua AI có Grounding Context động & Document Linter."""
    det_res = verify_draft_against_indicators(draft_text)
    messages = get_wf4_messages(
        draft_text,
        submitting_agency=submitting_agency,
        attached_submission=attached_submission,
        rag_context=rag_context,
    )
    result = await default_ai_client.call_chat_async(
        messages,
        temperature=0.1,
        max_tokens=8192,
        json_mode=True,
    )
    analysis_data = result["data"] if isinstance(result.get("data"), dict) else {}
    analysis_data["_deterministic_verification"] = det_res
    analysis_data["_source_draft_text"] = draft_text

    # Hậu kiểm tự động trên các payload vừa sinh (im lặng sửa lỗi Tầng 1)
    if isinstance(analysis_data.get("bc_tham_dinh_payload"), dict):
        analysis_data["bc_tham_dinh_payload"] = sanitize_bc_appraisal_payload(
            analysis_data["bc_tham_dinh_payload"], analysis_data
        )
    if isinstance(analysis_data.get("cv_lay_y_kien_btv_payload"), dict):
        analysis_data["cv_lay_y_kien_btv_payload"] = ensure_cv_lay_y_kien_btv(analysis_data)
    if isinstance(analysis_data.get("du_thao_hoan_chinh_payload"), dict):
        lint_res = lint_and_fix_payload(
            analysis_data["du_thao_hoan_chinh_payload"], source_text=draft_text
        )
        analysis_data["du_thao_hoan_chinh_payload"] = lint_res["payload"]
        analysis_data["_linter_report"] = {
            "auto_fixes": lint_res["auto_fixes"],
            "warnings": lint_res["warnings"],
            "numeric_audit": lint_res["numeric_audit"],
        }

    return analysis_data


def sanitize_bc_appraisal_payload(
    bc_payload: Dict[str, Any],
    analysis_data: Dict[str, Any],
) -> Dict[str, Any]:
    """
    Hậu xử lý và chuẩn hoá dữ liệu Báo cáo Thẩm định (-BC/VPĐU):
    1. Chuẩn hoá Header: ĐẢNG UỶ XÃ CÔNG HẢI / VĂN PHÒNG; tuyệt đối không có Kính gửi.
    2. Hợp nhất phát hiện xác định và phát hiện AI bằng khử trùng lặp tổng quát (không hardcode).
    3. Đồng bộ in đậm chỉ mục Mục II & Mục III; Mục III.2 bám sát từng vấn đề thực tế ở Mục II.2.
    4. Chạy lint_and_fix_payload() bảo đảm sạch chính tả, ngày tháng và thể thức HD 05.
    """
    bc_out = dict(bc_payload or {})
    thong_tin = analysis_data.get("thong_tin_du_thao") or {}
    raw_title = (thong_tin.get("ten_van_ban") or "").strip() or "dự thảo văn bản"
    agency = (thong_tin.get("co_quan_soan_thao") or "").strip() or "Uỷ ban nhân dân xã"

    clean_title = raw_title
    if clean_title.lower().startswith("dự thảo "):
        clean_title = clean_title[8:].strip()

    # 1. Chuẩn hoá Header & Trích yếu
    bc_out["co_quan_cap_tren"] = "ĐẢNG UỶ XÃ CÔNG HẢI"
    bc_out["co_quan_ban_hanh"] = "VĂN PHÒNG"
    bc_out["doc_type"] = "BC"
    bc_out["ten_loai"] = "BÁO CÁO"
    bc_out["kinh_gui"] = []
    bc_out["trich_yeu"] = f"kết quả thẩm định dự thảo {clean_title} do {agency} trình"
    if not bc_out.get("so_hieu"):
        bc_out["so_hieu"] = "Số      -BC/VPĐU"
    if not bc_out.get("dia_danh_ngay"):
        bc_out["dia_danh_ngay"] = f"Công Hải, ngày   tháng   năm {datetime.now().year}"

    # 2. Hợp nhất danh sách phát hiện chuyên môn (khử trùng lặp tổng quát, không hardcode)
    det_res = analysis_data.get("_deterministic_verification") or {}
    discrepancies = det_res.get("discrepancies", [])
    verified_matches = det_res.get("verified_matches", [])

    valid_bullets: List[str] = []
    actionable_recommendations: List[str] = []
    seen_token_sets: List[Set[str]] = []

    def _register_issue(muc: str, van_de: str, de_xuat: str) -> None:
        vd = (van_de or "").strip()
        if not vd:
            return
        if _is_duplicate_issue(vd, seen_token_sets):
            return
        seen_token_sets.append(_tokenize_issue(vd))

        dx = (de_xuat or "").strip()
        muc_clean = (muc or "Nội dung chuyên môn").strip()
        bullet = f"- Về {muc_clean}: {vd}"
        if dx:
            bullet += f" (Đề nghị hoàn thiện: {dx})"
        if not bullet.endswith("."):
            bullet += "."
        valid_bullets.append(bullet)

        rec_text = dx if dx else vd
        rec_line = f"- Đối với {muc_clean}: {rec_text}"
        if not rec_line.endswith("."):
            rec_line += "."
        actionable_recommendations.append(rec_line)

    for d in discrepancies:
        _register_issue(
            d.get("muc_van_ban", "Nội dung chuyên môn"),
            d.get("van_de", ""),
            d.get("de_xuat_sua", ""),
        )

    for cb in (analysis_data.get("canh_bao_so_lieu") or []):
        van_de = (cb.get("van_de") or "").strip()
        if not van_de or _contradicts_verified_indicator(van_de, verified_matches):
            continue
        _register_issue(
            cb.get("muc_van_ban", "Nội dung chuyên môn"),
            van_de,
            cb.get("de_xuat_hoi", ""),
        )

    # 3. Xây dựng thân Báo cáo thẩm định chuẩn HD 05
    if verified_matches:
        matched_names = ", ".join(
            f"{m.get('ten_chi_tieu', '')} ({m.get('gia_tri', '')})"
            for m in verified_matches[:4]
        )
        content_intro = (
            f"**2. Nội dung và số liệu chuyên môn:** Các mục tiêu, chỉ tiêu chính trong dự thảo "
            f"({matched_names}) thống nhất và bám sát Nghị quyết Đại hội đại biểu Đảng bộ xã Công Hải lần thứ I, nhiệm kỳ 2025 - 2030."
        )
    else:
        content_intro = (
            "**2. Nội dung và số liệu chuyên môn:** Dự thảo văn bản cơ bản bám sát chức năng, nhiệm vụ "
            "và chủ trương, định hướng công tác của Đảng uỷ xã Công Hải."
        )

    new_noi_dung: List[str] = [
        (
            f"Căn cứ Quy chế làm việc số 01-QC/ĐU ngày 02/7/2025 của Ban Chấp hành Đảng bộ xã Công Hải khoá I "
            f"và phân công của Thường trực Đảng uỷ, Văn phòng Đảng uỷ tiến hành thẩm định hồ sơ dự thảo {clean_title} "
            f"do {agency} trình. Kết quả thẩm định cụ thể như sau:"
        ),
        "I. TỔNG QUAN HỒ SƠ THẨM ĐỊNH",
        f"- Cơ quan trình: {agency}.",
        f"- Tên văn bản dự thảo: {clean_title}.",
        f"- Thành phần hồ sơ gửi kèm: Tờ trình của {agency}; dự thảo {clean_title}.",
        "II. KẾT QUẢ THẨM ĐỊNH",
        (
            "**1. Thể thức văn bản:** Văn phòng Đảng uỷ đã rà soát, chỉnh sửa trực tiếp trên dự thảo văn bản "
            "các lỗi chính tả, chỉnh sửa thể thức văn bản theo đúng Hướng dẫn số 05-HD/VPTW ngày 12/01/2026 "
            "của Văn phòng Trung ương Đảng."
        ),
        content_intro,
    ]

    if valid_bullets:
        new_noi_dung[-1] += " Tuy nhiên, qua đối soát còn một số nội dung cần trao đổi, hoàn thiện như sau:"
        new_noi_dung.extend(valid_bullets)
    else:
        new_noi_dung[-1] += " Các nhiệm vụ, giải pháp bảo đảm tính đồng bộ, khả thi và đúng thẩm quyền phân công."

    # Mục III: In đậm đồng bộ chỉ mục & bám sát từng vấn đề thực tế ở mục II.2
    new_noi_dung.extend(
        [
            "III. ĐỀ XUẤT, KIẾN NGHỊ",
            "Trên cơ sở kết quả thẩm định, Văn phòng Đảng uỷ kính trình Thường trực Đảng uỷ:",
            "**1. Đối với thể thức:** Dự thảo văn bản đã được Văn phòng Đảng uỷ trực tiếp chuẩn hoá theo đúng Hướng dẫn số 05-HD/VPTW ngày 12/01/2026 của Văn phòng Trung ương Đảng.",
        ]
    )

    if actionable_recommendations:
        new_noi_dung.append(
            f"**2. Đối với nội dung và số liệu chuyên môn:** Đề nghị Thường trực Đảng uỷ chỉ đạo {agency} "
            f"tiếp thu, hoàn thiện cụ thể từng nội dung đã nêu tại mục 2 phần II, gồm:"
        )
        new_noi_dung.extend(actionable_recommendations)
        new_noi_dung.append(
            f"**3. Về điều kiện trình:** Sau khi {agency} hoàn thiện đầy đủ các nội dung nêu trên, "
            "kính trình Thường trực Đảng uỷ xem xét cho chủ trương gửi lấy ý kiến Ban Thường vụ Đảng uỷ theo Quy chế làm việc."
        )
    else:
        new_noi_dung.append(
            "**2. Đối với nội dung và số liệu chuyên môn:** Dự thảo cơ bản bảo đảm yêu cầu về nội dung, căn cứ và số liệu chuyên môn."
        )
        new_noi_dung.append(
            "**3. Về điều kiện trình:** Dự thảo đủ điều kiện trình Thường trực Đảng uỷ xem xét cho chủ trương "
            "gửi lấy ý kiến Ban Thường vụ Đảng uỷ theo Quy chế làm việc."
        )

    bc_out["noi_dung"] = new_noi_dung

    # 4. Chuẩn hoá Nơi nhận và Ô chữ ký mặc định VPĐU
    bc_out["noi_nhan"] = [
        "- Thường trực Đảng uỷ (b/c);",
        "- Ban Thường vụ Đảng uỷ;",
        f"- {agency};",
        "- Lưu VPĐU.",
    ]
    bc_out["tham_quyen"] = "K/T CHÁNH VĂN PHÒNG"
    bc_out["chuc_vu"] = "PHÓ CHÁNH VĂN PHÒNG"
    bc_out["nguoi_ky"] = "Ngô Hoàng Việt"

    lint_res = lint_and_fix_payload(bc_out)
    return lint_res["payload"]


def _clean_cv_btv_text(text: str) -> str:
    """Chuẩn hoá văn phong Công văn lấy ý kiến BTV sang hình thức gửi văn bản góp ý trực tiếp."""
    if not text:
        return text
    cleaned = re.sub(
        r"gửi\s+(?:lại\s+)?phiếu\s+(?:xin\s+ý\s+kiến|góp\s+ý)(?:\s+btv)?",
        "gửi văn bản góp ý",
        text,
        flags=re.IGNORECASE,
    )
    cleaned = re.sub(
        r"(?:kèm\s+theo\s+)?phiếu\s+(?:xin\s+ý\s+kiến|góp\s+ý)(?:\s+của\s+btv|\s+btv)?",
        "văn bản góp ý",
        cleaned,
        flags=re.IGNORECASE,
    )
    return cleaned


def ensure_cv_lay_y_kien_btv(analysis_data: Dict[str, Any]) -> Optional[Dict[str, Any]]:
    """
    Chuẩn hoá hoặc tạo mới Công văn lấy ý kiến các đồng chí Uỷ viên Ban Thường vụ (-CV/ĐU)
    khi dự thảo là Kế hoạch (-KH) hoặc Nghị quyết (-NQ).
    - Không dùng tiền tố 'V/v' ở trich_yeu.
    - Mời tham gia ý kiến trực tiếp vào dự thảo hoặc gửi văn bản góp ý về Văn phòng Đảng uỷ.
    """
    cv_payload = analysis_data.get("cv_lay_y_kien_btv_payload")
    thong_tin = analysis_data.get("thong_tin_du_thao") or {}
    doc_type = (thong_tin.get("loai_van_ban") or "").strip().upper()
    raw_title = (thong_tin.get("ten_van_ban") or "").strip() or "dự thảo văn bản"

    clean_title = raw_title
    if clean_title.lower().startswith("dự thảo "):
        clean_title = clean_title[8:].strip()

    if not cv_payload:
        if doc_type not in ("KH", "NQ"):
            return None
        cv_payload = {
            "doc_type": "CV",
            "so_hieu": "Số      -CV/ĐU",
            "co_quan_cap_tren": "ĐẢNG BỘ TỈNH KHÁNH HOÀ",
            "co_quan_ban_hanh": "ĐẢNG UỶ XÃ CÔNG HẢI",
            "dia_danh_ngay": f"Công Hải, ngày   tháng   năm {datetime.now().year}",
            "ten_loai": "CÔNG VĂN",
            "trich_yeu": f"tham gia ý kiến vào dự thảo {clean_title}",
            "kinh_gui": ["Các đồng chí Uỷ viên Ban Thường vụ Đảng uỷ xã."],
            "noi_dung": [
                (
                    f"Thực hiện Quy chế làm việc số 01-QC/ĐU ngày 02/7/2025 của Ban Chấp hành Đảng bộ xã khoá I, "
                    f"Ban Thường vụ Đảng uỷ gửi đến các đồng chí Uỷ viên Ban Thường vụ Đảng uỷ dự thảo: {clean_title}."
                ),
                (
                    "Đề nghị các đồng chí nghiên cứu, tham gia ý kiến trực tiếp vào văn bản dự thảo "
                    f"hoặc gửi văn bản góp ý về Văn phòng Đảng uỷ trước 17 giờ 00 ngày   /   /{datetime.now().year} "
                    "để tổng hợp, báo cáo Thường trực Đảng uỷ."
                ),
            ],
            "noi_nhan": [
                "- Như trên;",
                "- Thường trực Đảng uỷ (b/c);",
                "- Lưu VPĐU.",
            ],
            "tham_quyen": "T/M BAN THƯỜNG VỤ",
            "chuc_vu": "BÍ THƯ",
            "nguoi_ky": "Vũ Thị Thuỳ Trang",
        }
    else:
        cv_payload = dict(cv_payload)
        cv_payload["doc_type"] = "CV"
        if isinstance(cv_payload.get("noi_dung"), list):
            cv_payload["noi_dung"] = [
                _clean_cv_btv_text(line) if isinstance(line, str) else line
                for line in cv_payload["noi_dung"]
            ]
        elif isinstance(cv_payload.get("noi_dung"), str):
            cv_payload["noi_dung"] = _clean_cv_btv_text(cv_payload["noi_dung"])

    lint_res = lint_and_fix_payload(cv_payload)
    fixed_cv = lint_res["payload"]
    analysis_data["cv_lay_y_kien_btv_payload"] = fixed_cv
    return fixed_cv


def generate_appraisal_documents(
    analysis_data: Dict[str, Any],
    source_docx_path: Optional[str] = None,
    custom_dir: Optional[str] = None,
    include_bc_tham_dinh: bool = False,
    include_du_thao: bool = True,
    include_cv_btv: bool = True,
) -> Dict[str, str]:
    """
    Xuất hồ sơ thẩm định ra các tệp Word (.docx) theo lựa chọn của cán bộ.

    Mặc định:
      - include_bc_tham_dinh = False (KHÔNG tự xuất Báo cáo thẩm định khi cán bộ chưa chọn/yêu cầu).
      - include_du_thao = True (Xuất dự thảo đã chuẩn hoá thể thức HD 05).
      - include_cv_btv = True (Xuất Công văn lấy ý kiến BTV nếu là KH/NQ).
    """
    base_out = Path(custom_dir) if custom_dir else VAN_BAN_DU_THAO_DIR
    output_files: Dict[str, str] = {}
    thong_tin = analysis_data.get("thong_tin_du_thao") or {}
    raw_title = (thong_tin.get("ten_van_ban") or thong_tin.get("trich_yeu") or "du thao").strip()

    # 1. Báo cáo Thẩm định (-BC/VPĐU) — CHỈ xuất khi cán bộ chọn include_bc_tham_dinh=True
    if include_bc_tham_dinh:
        bc_payload = analysis_data.get("bc_tham_dinh_payload") or {}
        bc_payload = sanitize_bc_appraisal_payload(bc_payload, analysis_data)
        bc_filename = build_standard_docx_filename(
            "BC",
            bc_payload.get("trich_yeu") or f"thẩm định {raw_title}",
            co_quan="VPĐU",
        )
        bc_path = _unique_non_overwrite_path(base_out / "Bao_cao", bc_filename)
        saved_bc = export_party_document(bc_payload, bc_path)
        output_files["bc_tham_dinh"] = saved_bc

    # 2. Dự thảo hoàn chỉnh đã chuẩn hoá thể thức HD 05
    if include_du_thao:
        src_path = source_docx_path or analysis_data.get("_source_docx_path")
        if src_path and Path(src_path).exists() and str(src_path).lower().endswith(".docx"):
            doc_type = (thong_tin.get("loai_van_ban") or "KH").strip().upper()
            folder_name = _FOLDER_MAP.get(doc_type, "Ke_hoach")
            dt_filename = build_standard_docx_filename(doc_type, raw_title, co_quan="ĐU")
            dt_path = _unique_non_overwrite_path(base_out / folder_name, dt_filename)
            saved_dt = standardize_draft_docx(str(src_path), dt_path)
            output_files["du_thao_chuan_hoa"] = saved_dt
        elif isinstance(analysis_data.get("du_thao_hoan_chinh_payload"), dict):
            lint_dt = lint_and_fix_payload(analysis_data["du_thao_hoan_chinh_payload"])
            du_thao_payload = lint_dt["payload"]
            doc_type = du_thao_payload.get("doc_type", "KH")
            folder_name = _FOLDER_MAP.get(doc_type, "Ke_hoach")
            dt_filename = build_standard_docx_filename(
                doc_type,
                du_thao_payload.get("trich_yeu") or raw_title,
                co_quan="ĐU",
            )
            dt_path = _unique_non_overwrite_path(base_out / folder_name, dt_filename)
            saved_dt = export_party_document(du_thao_payload, dt_path)
            output_files["du_thao_chuan_hoa"] = saved_dt

    # 3. Công văn lấy ý kiến BTV (-CV/ĐU)
    if include_cv_btv:
        cv_payload = ensure_cv_lay_y_kien_btv(analysis_data)
        if cv_payload:
            cv_filename = build_standard_docx_filename(
                "CV",
                cv_payload.get("trich_yeu") or f"góp ý dự thảo {raw_title}",
                co_quan="ĐU",
            )
            cv_path = _unique_non_overwrite_path(base_out / "Cong_van", cv_filename)
            saved_cv = export_party_document(cv_payload, cv_path)
            output_files["cv_lay_y_kien_btv"] = saved_cv

    return output_files


# ==============================================================================
# CHẾ ĐỘ 2: ĐỐI SOÁT TIẾP THU KẾT LUẬN CUỘC HỌP (VÒNG 2 / VÒNG 3)
# ==============================================================================

_VALID_COMPLIANCE_STATUSES = {
    "đã tiếp thu": "Đã tiếp thu",
    "tiep thu day du": "Đã tiếp thu",
    "tiếp thu đầy đủ": "Đã tiếp thu",
    "tiếp thu một phần": "Tiếp thu một phần",
    "tiep thu mot phan": "Tiếp thu một phần",
    "tiếp thu 1 phần": "Tiếp thu một phần",
    "chưa tiếp thu": "Chưa tiếp thu",
    "chua tiep thu": "Chưa tiếp thu",
    "không tiếp thu": "Chưa tiếp thu",
}


def _normalize_compliance_status(raw_status: str) -> str:
    low = (raw_status or "").strip().lower()
    if low in _VALID_COMPLIANCE_STATUSES:
        return _VALID_COMPLIANCE_STATUSES[low]
    if "một phần" in low or "mot phan" in low:
        return "Tiếp thu một phần"
    if "chưa" in low or "chua" in low or "không" in low:
        return "Chưa tiếp thu"
    return "Đã tiếp thu"


async def analyze_revision_compliance(
    draft_v1_text: str,
    conclusion_text: str,
    draft_v2_text: str,
) -> Dict[str, Any]:
    """
    Chế độ 2 WF4: Đối soát tiếp thu kết luận cuộc họp / ý kiến chỉ đạo giữa Dự thảo V1 và Dự thảo V2.
    Trả về cấu trúc chuẩn gồm `tong_quan`, `bang_doi_soat` và `de_xuat_tham_muu`.
    """
    messages = get_wf4_revision_compliance_messages(draft_v1_text, conclusion_text, draft_v2_text)
    result = await default_ai_client.call_chat_async(
        messages,
        temperature=0.1,
        max_tokens=8192,
        json_mode=True,
    )
    raw_data = result.get("data") if isinstance(result.get("data"), dict) else {}

    rows = raw_data.get("bang_doi_soat") or []
    normalized_rows: List[Dict[str, Any]] = []
    da_tt = 0
    mot_phan = 0
    chua_tt = 0

    for idx, row in enumerate(rows, 1):
        if not isinstance(row, dict):
            continue
        status = _normalize_compliance_status(str(row.get("danh_gia", "")))
        if status == "Đã tiếp thu":
            da_tt += 1
        elif status == "Tiếp thu một phần":
            mot_phan += 1
        else:
            chua_tt += 1

        normalized_rows.append(
            {
                "stt": row.get("stt") or idx,
                "noi_dung_ket_luan": fix_party_spelling(str(row.get("noi_dung_ket_luan", "")).strip()),
                "noi_dung_v1": fix_party_spelling(str(row.get("noi_dung_v1", "")).strip()),
                "noi_dung_v2": fix_party_spelling(str(row.get("noi_dung_v2", "")).strip()),
                "danh_gia": status,
                "nhan_xet_de_xuat": fix_party_spelling(str(row.get("nhan_xet_de_xuat", "")).strip()),
            }
        )

    tong_quan = dict(raw_data.get("tong_quan") or {})
    tong_quan.update(
        {
            "ten_van_ban": fix_party_spelling(str(tong_quan.get("ten_van_ban") or "Dự thảo văn bản").strip()),
            "co_quan_trinh": fix_party_spelling(str(tong_quan.get("co_quan_trinh") or "Cơ quan chuyên môn").strip()),
            "tong_so_chi_dao": len(normalized_rows),
            "da_tiep_thu": da_tt,
            "tiep_thu_mot_phan": mot_phan,
            "chua_tiep_thu": chua_tt,
            "du_dieu_kien_trinh": (len(normalized_rows) > 0 and mot_phan == 0 and chua_tt == 0),
        }
    )

    de_xuat = fix_party_spelling(str(raw_data.get("de_xuat_tham_muu") or "").strip())
    if not de_xuat:
        if tong_quan["du_dieu_kien_trinh"]:
            de_xuat = "Cơ quan soạn thảo đã tiếp thu đầy đủ các nội dung kết luận; đủ điều kiện trình ký ban hành."
        else:
            de_xuat = (
                f"Còn {mot_phan} nội dung tiếp thu một phần và {chua_tt} nội dung chưa tiếp thu; "
                "đề nghị trao đổi lại với cơ quan soạn thảo để hoàn thiện trước khi trình ký."
            )

    return {
        "tong_quan": tong_quan,
        "bang_doi_soat": normalized_rows,
        "de_xuat_tham_muu": de_xuat,
    }


def generate_compliance_table(
    compliance_data: Dict[str, Any],
    output_path: Optional[str] = None,
    export_docx: bool = False,
) -> Dict[str, Any]:
    """
    Tạo Bảng Đối soát Tiếp thu Kết luận cuộc họp ở dạng Markdown chuẩn (và tuỳ chọn xuất .docx).
    Trả về: {"markdown_table": str, "summary": str, "rows": list, "tong_quan": dict, "docx_path": Optional[str]}.
    """
    tong_quan = compliance_data.get("tong_quan") or {}
    raw_rows = compliance_data.get("bang_doi_soat") or []

    rows: List[Dict[str, Any]] = []
    da_tt = 0
    mot_phan = 0
    chua_tt = 0
    for idx, r in enumerate(raw_rows, 1):
        status = _normalize_compliance_status(str(r.get("danh_gia", "")))
        if status == "Đã tiếp thu":
            da_tt += 1
        elif status == "Tiếp thu một phần":
            mot_phan += 1
        else:
            chua_tt += 1
        rows.append(
            {
                "stt": r.get("stt") or idx,
                "noi_dung_ket_luan": fix_party_spelling(str(r.get("noi_dung_ket_luan", "")).strip()),
                "noi_dung_v1": fix_party_spelling(str(r.get("noi_dung_v1", "")).strip()),
                "noi_dung_v2": fix_party_spelling(str(r.get("noi_dung_v2", "")).strip()),
                "danh_gia": status,
                "nhan_xet_de_xuat": fix_party_spelling(str(r.get("nhan_xet_de_xuat", "")).strip()),
            }
        )

    def _md_cell(val: Any) -> str:
        return re.sub(r"\s+", " ", str(val or "")).replace("|", "\\|").strip()

    md_lines = [
        "| STT | Nội dung kết luận / chỉ đạo | Dự thảo V1 | Dự thảo V2 (sau sửa) | Đánh giá tiếp thu | Nhận xét, đề xuất |",
        "| :---: | :--- | :--- | :--- | :---: | :--- |",
    ]
    for r in rows:
        md_lines.append(
            f"| {r['stt']} | {_md_cell(r['noi_dung_ket_luan'])} | {_md_cell(r['noi_dung_v1'])} "
            f"| {_md_cell(r['noi_dung_v2'])} | **{_md_cell(r['danh_gia'])}** | {_md_cell(r['nhan_xet_de_xuat'])} |"
        )
    markdown_table = "\n".join(md_lines)

    ten_vb = fix_party_spelling(str(tong_quan.get("ten_van_ban") or "dự thảo văn bản").strip())
    co_quan = fix_party_spelling(str(tong_quan.get("co_quan_trinh") or "Cơ quan chuyên môn").strip())
    de_xuat = fix_party_spelling(str(compliance_data.get("de_xuat_tham_muu") or "").strip())

    summary = (
        f"Đối soát tiếp thu dự thảo {ten_vb} ({co_quan}): "
        f"Tổng {len(rows)} nội dung chỉ đạo — Đã tiếp thu: {da_tt}, "
        f"Tiếp thu một phần: {mot_phan}, Chưa tiếp thu: {chua_tt}."
    )
    if de_xuat:
        summary += f" {de_xuat}"

    updated_tq = dict(tong_quan)
    updated_tq.update(
        {
            "ten_van_ban": ten_vb,
            "co_quan_trinh": co_quan,
            "tong_so_chi_dao": len(rows),
            "da_tiep_thu": da_tt,
            "tiep_thu_mot_phan": mot_phan,
            "chua_tiep_thu": chua_tt,
            "du_dieu_kien_trinh": (len(rows) > 0 and mot_phan == 0 and chua_tt == 0),
        }
    )

    docx_path: Optional[str] = None
    if export_docx or output_path:
        bc_payload = {
            "doc_type": "BC",
            "so_hieu": "Số      -BC/VPĐU",
            "co_quan_cap_tren": "ĐẢNG UỶ XÃ CÔNG HẢI",
            "co_quan_ban_hanh": "VĂN PHÒNG",
            "dia_danh_ngay": f"Công Hải, ngày   tháng   năm {datetime.now().year}",
            "ten_loai": "BÁO CÁO",
            "trich_yeu": f"kết quả đối soát tiếp thu dự thảo {ten_vb}",
            "noi_dung": [
                f"Thực hiện chỉ đạo của Thường trực Đảng uỷ, Văn phòng Đảng uỷ đã rà soát, đối soát việc tiếp thu, hoàn thiện dự thảo {ten_vb} do {co_quan} trình lại. Kết quả cụ thể như sau:",
                "**1. Tổng hợp kết quả tiếp thu:**",
                f"- Tổng số nội dung chỉ đạo đối soát: {len(rows)} nội dung.",
                f"- Đã tiếp thu đầy đủ: {da_tt} nội dung.",
                f"- Tiếp thu một phần: {mot_phan} nội dung.",
                f"- Chưa tiếp thu: {chua_tt} nội dung.",
                "**2. Đề xuất của Văn phòng Đảng uỷ:**",
                de_xuat or summary,
            ],
            "phu_luc": [
                "PHỤ LỤC",
                f"BẢNG ĐỐI SOÁT TIẾP THU KẾT LUẬN ĐỐI VỚI DỰ THẢO {ten_vb.upper()}",
                markdown_table,
            ],
            "noi_nhan": [
                "- Thường trực Đảng uỷ (b/c);",
                f"- {co_quan};",
                "- Lưu VPĐU.",
            ],
            "tham_quyen": "K/T CHÁNH VĂN PHÒNG",
            "chuc_vu": "PHÓ CHÁNH VĂN PHÒNG",
            "nguoi_ky": "Ngô Hoàng Việt",
        }
        lint_res = lint_and_fix_payload(bc_payload)
        if output_path:
            target_path = str(output_path)
            Path(target_path).parent.mkdir(parents=True, exist_ok=True)
        else:
            fname = build_standard_docx_filename("BC", f"đối soát tiếp thu {ten_vb}", co_quan="VPĐU")
            target_path = _unique_non_overwrite_path(VAN_BAN_DU_THAO_DIR / "Bao_cao", fname)
        docx_path = export_party_document(lint_res["payload"], target_path)

    return {
        "markdown_table": markdown_table,
        "summary": summary,
        "rows": rows,
        "tong_quan": updated_tq,
        "docx_path": docx_path,
    }
