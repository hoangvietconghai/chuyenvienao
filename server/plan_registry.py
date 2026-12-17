# -*- coding: utf-8 -*-
"""
server/plan_registry.py
=======================
Module quản lý Sổ Kế hoạch - Chỉ đạo nghiệp vụ và Hệ thống Chỉ tiêu Đại hội Đảng bộ xã Công Hải.
Cung cấp:
1. Truy xuất và tìm kiếm Sổ Kế hoạch (so_ke_hoach_chi_dao.json).
2. Tra cứu động toàn bộ 20 chỉ tiêu pháp lệnh Đại hội Đảng bộ xã lần thứ I (chi_tieu_nhiem_ky.json)
   và Hệ chỉ tiêu Chuyển đổi số 2026-2030 (he_chi_tieu_cds_2026_2030.md).
3. Bổ sung kế hoạch mới (từ Tỉnh uỷ, Đảng uỷ xã) một cách dễ dàng và an toàn.
4. Đối soát đa tầng động (Dynamic Deterministic Grounding & Verification) trước khi đưa vào AI.
"""

import json
import re
from pathlib import Path
from typing import Any, Callable, Dict, List, Optional, Tuple

from server.logger import get_logger
from server.services.doc_linter import check_cited_documents, extract_cited_so_hieu

logger = get_logger("plan_registry")

WORKSPACE_ROOT = Path(__file__).resolve().parent.parent
INDICATOR_FILE = WORKSPACE_ROOT / "references" / "chi_tieu_nhiem_ky.json"
PLAN_REGISTRY_FILE = WORKSPACE_ROOT / "references" / "so_ke_hoach_chi_dao.json"
CDS_INDICATOR_FILE = (
    WORKSPACE_ROOT
    / ".agents"
    / "skills"
    / "tham-muu-chuyen-doi-so"
    / "references"
    / "he_chi_tieu_cds_2026_2030.md"
)

_CDS_TRIGGER_KEYWORDS = (
    "chuyển đổi số",
    "đề án 06",
    "nghị quyết 57",
    "nq 57",
    "nq57",
    "bcđ 57",
    "ban chỉ đạo 57",
    "sổ tay đảng viên",
    "dịch vụ công trực tuyến",
    "chữ ký số",
    "chỉ số dti",
    "dti",
    "csdl đảng viên",
    "cơ sở dữ liệu đảng viên",
    "vneid",
    "phủ sóng 5g",
    "an toàn hệ thống thông tin",
    "văn phòng không giấy",
)

_CAP_HUYEN_RE = re.compile(
    r"\b(huyện\s+thuận\s+bắc|thuận\s+bắc|huyện\s+u[ỷy]|ubnd\s+huyện|u[ỷy]\s+ban\s+nhân\s+dân\s+huyện|hđnd\s+huyện)\b"
    r"(?!\s*\(?\s*(?:cũ|trước\s+sáp\s+nhập))",
    re.IGNORECASE,
)


def get_indicator_registry() -> Dict[str, Any]:
    """Tải toàn bộ cơ sở dữ liệu 20 chỉ tiêu nhiệm kỳ 2025 - 2030 từ file JSON chuẩn."""
    if not INDICATOR_FILE.exists():
        return {"danh_sach_chi_tieu": [], "cac_khau_dot_pha": []}
    try:
        with open(INDICATOR_FILE, "r", encoding="utf-8") as f:
            return json.load(f)
    except Exception as ex:
        logger.warning(f"Lỗi khi đọc file JSON chi_tieu_nhiem_ky: {ex}")
        return {"danh_sach_chi_tieu": [], "cac_khau_dot_pha": []}


def load_cds_indicators_text() -> str:
    """Đọc nội dung hệ chỉ tiêu Chuyển đổi số 2026-2030 từ skill tham-muu-chuyen-doi-so."""
    if not CDS_INDICATOR_FILE.exists():
        return ""
    try:
        return CDS_INDICATOR_FILE.read_text(encoding="utf-8").strip()
    except Exception as ex:
        logger.warning(f"Lỗi khi đọc file hệ chỉ tiêu CĐS: {ex}")
        return ""


def parse_cds_indicators() -> List[Dict[str, str]]:
    """Phân tích các bảng Markdown trong he_chi_tieu_cds_2026_2030.md thành danh sách chỉ tiêu có cấu trúc."""
    raw = load_cds_indicators_text()
    if not raw:
        return []

    items: List[Dict[str, str]] = []
    current_group = "Chuyển đổi số"
    for line in raw.splitlines():
        s = line.strip()
        if s.startswith("## "):
            current_group = s.lstrip("#").strip()
            continue
        if not s.startswith("|"):
            continue
        cells = [re.sub(r"\*+", "", c).strip() for c in s.strip("|").split("|")]
        if len(cells) < 5:
            continue
        if not re.fullmatch(r"\d+", cells[0]):
            continue
        items.append(
            {
                "nhom": current_group,
                "stt": cells[0],
                "ten_chi_tieu": cells[1],
                "hien_trang_2025": cells[2],
                "muc_tieu_2026": cells[3],
                "muc_tieu_2030": cells[5] if len(cells) >= 7 else cells[4],
                "nguon_hoac_chu_tri": cells[-1],
            }
        )
    return items


def is_cds_related_text(text: str) -> bool:
    """Kiểm tra nhanh xem dự thảo văn bản có liên quan đến Chuyển đổi số / Đề án 06 / BCĐ 57 không."""
    if not text:
        return False
    low = text.lower()
    return any(kw in low for kw in _CDS_TRIGGER_KEYWORDS)


def get_plan_registry() -> Dict[str, Any]:
    """Tải Sổ Kế hoạch - Chỉ đạo cấp Tỉnh và cấp Xã."""
    if not PLAN_REGISTRY_FILE.exists():
        return {"danh_sach_ke_hoach": []}
    with open(PLAN_REGISTRY_FILE, "r", encoding="utf-8") as f:
        return json.load(f)


def save_plan_registry(registry_data: Dict[str, Any]) -> None:
    """Lưu dữ liệu Sổ Kế hoạch vào file JSON."""
    PLAN_REGISTRY_FILE.parent.mkdir(parents=True, exist_ok=True)
    with open(PLAN_REGISTRY_FILE, "w", encoding="utf-8") as f:
        json.dump(registry_data, f, ensure_ascii=False, indent=2)


def search_plans(
    query: str,
    cap_van_ban: Optional[str] = None,
    linh_vuc: Optional[str] = None,
) -> List[Dict[str, Any]]:
    """Tìm kiếm kế hoạch/chỉ thị theo từ khoá, cấp văn bản (tinh/xa), hoặc lĩnh vực."""
    reg = get_plan_registry()
    plans = reg.get("danh_sach_ke_hoach", [])
    results = []
    q = query.lower().strip() if query else ""

    for p in plans:
        if cap_van_ban and p.get("cap_van_ban") != cap_van_ban:
            continue
        if linh_vuc and linh_vuc.lower() not in p.get("linh_vuc", "").lower():
            continue

        searchable_text = (
            f"{p.get('so_hieu', '')} {p.get('trich_yeu', '')} {p.get('co_quan_ban_hanh', '')} "
            f"{' '.join(p.get('van_ban_can_cu', []))} {' '.join(p.get('muc_tieu_nhiem_vu_chinh', []))}"
        ).lower()
        if not q or q in searchable_text:
            results.append(p)

    return results


def get_plan_by_so_hieu(so_hieu: str) -> Optional[Dict[str, Any]]:
    """Tìm kế hoạch chính xác theo số hiệu (chuẩn hoá dấu và ký tự)."""
    norm = re.sub(r"[\s\-_/]+", "", so_hieu).lower()
    reg = get_plan_registry()
    for p in reg.get("danh_sach_ke_hoach", []):
        p_norm = re.sub(r"[\s\-_/]+", "", p.get("so_hieu", "")).lower()
        if norm in p_norm or p_norm in norm:
            return p
    return None


def add_or_update_plan(plan_data: Dict[str, Any]) -> Tuple[bool, str]:
    """Thêm mới hoặc cập nhật một Kế hoạch phát sinh vào Sổ Kế hoạch."""
    so_hieu = plan_data.get("so_hieu", "").strip()
    if not so_hieu:
        return False, "Thiếu số hiệu văn bản (so_hieu)."

    reg = get_plan_registry()
    plans = reg.get("danh_sach_ke_hoach", [])

    existing_idx = -1
    norm_so_hieu = re.sub(r"[\s\-_/]+", "", so_hieu).lower()
    for idx, p in enumerate(plans):
        if re.sub(r"[\s\-_/]+", "", p.get("so_hieu", "")).lower() == norm_so_hieu:
            existing_idx = idx
            break

    cleaned_plan = {
        "id": plan_data.get("id") or f"KH-{plan_data.get('cap_van_ban', 'xa').upper()}-{norm_so_hieu}",
        "so_hieu": so_hieu,
        "the_loai": plan_data.get("the_loai", "KẾ HOẠCH"),
        "cap_van_ban": plan_data.get("cap_van_ban", "xa"),
        "co_quan_ban_hanh": plan_data.get("co_quan_ban_hanh", "Ban Thường vụ Đảng uỷ xã Công Hải"),
        "ngay_ban_hanh": plan_data.get("ngay_ban_hanh", ""),
        "trich_yeu": plan_data.get("trich_yeu", ""),
        "linh_vuc": plan_data.get("linh_vuc", ""),
        "van_ban_can_cu": plan_data.get("van_ban_can_cu", []),
        "muc_tieu_nhiem_vu_chinh": plan_data.get("muc_tieu_nhiem_vu_chinh", []),
        "chi_tieu_cu_the": plan_data.get("chi_tieu_cu_the", {}),
        "don_vi_chu_tri": plan_data.get("don_vi_chu_tri", ""),
        "thoi_gian_hoan_thanh": plan_data.get("thoi_gian_hoan_thanh", ""),
        "ghi_chu_tham_dinh": plan_data.get("ghi_chu_tham_dinh", ""),
        "trang_thai": plan_data.get("trang_thai", "dang_thuc_hien"),
    }

    if existing_idx >= 0:
        plans[existing_idx].update(cleaned_plan)
        msg = f"Đã cập nhật kế hoạch {so_hieu} trong Sổ Kế hoạch."
    else:
        plans.append(cleaned_plan)
        msg = f"Đã thêm mới kế hoạch {so_hieu} vào Sổ Kế hoạch."

    reg["danh_sach_ke_hoach"] = plans
    save_plan_registry(reg)
    return True, msg


def _split_sentences(text: str) -> List[str]:
    """Tách văn bản thành các câu/dòng ngắn để đối chiếu chính xác chỉ tiêu trong đúng ngữ cảnh câu."""
    raw_lines = re.split(r"[\n;]+", text or "")
    sentences: List[str] = []
    for line in raw_lines:
        s = line.strip()
        if not s:
            continue
        # Tách thêm theo dấu chấm kết thúc câu (tránh cắt số thập phân 12.5 hoặc mục 1.2)
        parts = re.split(r"(?<!\d)\.(?!\d)\s+", s)
        for p in parts:
            ps = p.strip()
            if ps:
                sentences.append(ps)
    return sentences


def _extract_percentages(sentence: str) -> List[float]:
    """Trích xuất tất cả giá trị phần trăm trong 1 câu (bao gồm cả 2 đầu của khoảng như 11 - 12%)."""
    vals: List[float] = []
    # Khoảng dạng "11 - 12%"
    for m in re.finditer(r"(\d+(?:[.,]\d+)?)\s*[-–]\s*(\d+(?:[.,]\d+)?)\s*%", sentence):
        try:
            vals.append(float(m.group(1).replace(",", ".")))
            vals.append(float(m.group(2).replace(",", ".")))
        except ValueError:
            pass
    # Số đơn lẻ dạng "85%" hoặc "3,5%"
    cleaned = re.sub(r"\d+(?:[.,]\d+)?\s*[-–]\s*\d+(?:[.,]\d+)?\s*%", " ", sentence)
    for m in re.finditer(r"(\d+(?:[.,]\d+)?)\s*%", cleaned):
        try:
            vals.append(float(m.group(1).replace(",", ".")))
        except ValueError:
            pass
    return vals


def _evaluate_indicator_sentence(ind: Dict[str, Any], sentence: str) -> Optional[Dict[str, str]]:
    """
    So sánh động một câu trong dự thảo với chuẩn của 1 chỉ tiêu trong chi_tieu_nhiem_ky.json.
    Trả về dict lỗi nếu phát hiện sai lệch định lượng, hoặc None nếu phù hợp.
    """
    kieu = ind.get("kieu_so_sanh")
    muc_tieu = ind.get("muc_tieu_so")
    don_vi = (ind.get("don_vi") or "").lower()
    if muc_tieu is None or "%" not in don_vi:
        return None

    pcts = _extract_percentages(sentence)
    if not pcts:
        return None

    sent_low = sentence.lower()
    ma = ind["ma_chi_tieu"]
    ten = ind["ten_chi_tieu"]
    gia_tri_chuan = ind["gia_tri_chuan"]
    nguyen_van = ind.get("trich_dan_nguyen_van", gia_tri_chuan)
    nguon = ind.get("nguon", "Nghị quyết số 01-NQ/ĐH")

    if kieu == "tang_them":
        target = float(muc_tieu)
        # Chỉ tiêu kiểu "tăng X%" nhưng dự thảo lại ghi tuyệt đối "100%" hoặc thấp hơn target
        has_target_increase = bool(re.search(rf"tăng[^\d]{{0,15}}{int(target) if target.is_integer() else target}\s*%", sent_low))
        if not has_target_increase:
            if any(p >= 95.0 for p in pcts) or max(pcts) < target:
                return {
                    "ma_chi_tieu": ma,
                    "muc_van_ban": f"Chỉ tiêu {ind.get('nhom', '')} ({ten})",
                    "noi_dung_du_thao": sentence[:220],
                    "chuan_nghi_quyet": f"{nguyen_van} ({nguon})",
                    "van_de": f"Chỉ tiêu '{ten}' trong dự thảo ({', '.join(f'{p:g}%' for p in pcts)}) chưa khớp với Nghị quyết Đại hội ({gia_tri_chuan}).",
                    "de_xuat_sua": f"Điều chỉnh theo đúng nguyên văn {nguon}: '{nguyen_van}'.",
                }
        return None

    if kieu == "khoang" and isinstance(muc_tieu, list) and len(muc_tieu) == 2:
        low_b, _high_b = float(muc_tieu[0]), float(muc_tieu[1])
        if max(pcts) < low_b:
            return {
                "ma_chi_tieu": ma,
                "muc_van_ban": f"Chỉ tiêu {ind.get('nhom', '')} ({ten})",
                "noi_dung_du_thao": sentence[:220],
                "chuan_nghi_quyet": f"{nguyen_van} ({nguon})",
                "van_de": f"Chỉ tiêu '{ten}' trong dự thảo ({max(pcts):g}%) thấp hơn mức Nghị quyết Đại hội ({gia_tri_chuan}).",
                "de_xuat_sua": f"Điều chỉnh bảo đảm đạt chuẩn {gia_tri_chuan} theo {nguon}.",
            }
        return None

    if kieu in ("toi_thieu", "tren"):
        target = float(muc_tieu)
        if max(pcts) < target:
            return {
                "ma_chi_tieu": ma,
                "muc_van_ban": f"Chỉ tiêu {ind.get('nhom', '')} ({ten})",
                "noi_dung_du_thao": sentence[:220],
                "chuan_nghi_quyet": f"{nguyen_van} ({nguon})",
                "van_de": f"Chỉ tiêu '{ten}' trong dự thảo ({max(pcts):g}%) thấp hơn mức Nghị quyết Đại hội ({gia_tri_chuan}).",
                "de_xuat_sua": f"Điều chỉnh bảo đảm đạt chuẩn {gia_tri_chuan} theo {nguon}.",
            }
        return None

    if kieu == "duoi":
        target = float(muc_tieu)
        if min(pcts) > target:
            return {
                "ma_chi_tieu": ma,
                "muc_van_ban": f"Chỉ tiêu {ind.get('nhom', '')} ({ten})",
                "noi_dung_du_thao": sentence[:220],
                "chuan_nghi_quyet": f"{nguyen_van} ({nguon})",
                "van_de": f"Chỉ tiêu '{ten}' trong dự thảo ({min(pcts):g}%) cao hơn ngưỡng khống chế của Nghị quyết Đại hội ({gia_tri_chuan}).",
                "de_xuat_sua": f"Điều chỉnh bảo đảm {gia_tri_chuan} theo {nguon}.",
            }
        return None

    if kieu == "tuyet_doi":
        target = float(muc_tieu)
        if target == 100.0 and max(pcts) < 100.0:
            return {
                "ma_chi_tieu": ma,
                "muc_van_ban": f"Chỉ tiêu {ind.get('nhom', '')} ({ten})",
                "noi_dung_du_thao": sentence[:220],
                "chuan_nghi_quyet": f"{nguyen_van} ({nguon})",
                "van_de": f"Chỉ tiêu '{ten}' trong dự thảo ({max(pcts):g}%) chưa đạt mức tuyệt đối của Nghị quyết Đại hội ({gia_tri_chuan}).",
                "de_xuat_sua": f"Điều chỉnh theo đúng nguyên văn {nguon}: '{nguyen_van}'.",
            }
        return None

    return None


def verify_draft_against_indicators(
    draft_text: str,
    check_citations_fn: Optional[Callable[[List[str]], List[Dict[str, Any]]]] = None,
) -> Dict[str, Any]:
    """
    Thực hiện đối soát xác định ĐỘNG (Dynamic Deterministic Verification) giữa dự thảo văn bản với:
    1. Toàn bộ 20 chỉ tiêu trong references/chi_tieu_nhiem_ky.json.
    2. Hệ chỉ tiêu Chuyển đổi số 2026-2030 trong he_chi_tieu_cds_2026_2030.md (nếu dự thảo liên quan CĐS).
    3. Các quy tắc nghiệp vụ chung: copy-paste sai thể loại, phân công sai chức năng UBKT,
       còn sót cấp huyện, viện dẫn văn bản đã BI_THAY_THE.
    """
    indicators_db = get_indicator_registry()
    all_indicators = indicators_db.get("danh_sach_chi_tieu", [])

    verified_matches: List[Dict[str, Any]] = []
    discrepancies: List[Dict[str, Any]] = []
    text_lower = (draft_text or "").lower()
    sentences = _split_sentences(draft_text)

    # 1. Đối chiếu ĐỘNG toàn bộ 20 chỉ tiêu Đại hội
    for ind in all_indicators:
        ma = ind["ma_chi_tieu"]
        ten = ind["ten_chi_tieu"]
        gia_tri = ind["gia_tri_chuan"]
        keywords = ind.get("tu_khoa", [])

        # Lọc bỏ các từ khoá chỉ gồm con số/% để tránh khớp nhầm chỉ tiêu khác
        domain_kws = [
            kw.lower().strip()
            for kw in keywords
            if kw and not re.fullmatch(r"[\d.,\-\s%<>≥≤]+", kw.strip())
        ]
        if not domain_kws:
            continue

        matched_sentences = [
            s for s in sentences if any(kw in s.lower() for kw in domain_kws)
        ]
        if not matched_sentences:
            continue

        indicator_issue = None
        for s in matched_sentences:
            indicator_issue = _evaluate_indicator_sentence(ind, s)
            if indicator_issue:
                break

        if indicator_issue:
            discrepancies.append(indicator_issue)
        else:
            verified_matches.append(
                {
                    "ma_chi_tieu": ma,
                    "nhom": ind.get("nhom", ""),
                    "ten_chi_tieu": ten,
                    "gia_tri": gia_tri,
                    "trang_thai": "Phù hợp Nghị quyết Đại hội I",
                }
            )

    # 2. Đọc bổ sung chỉ tiêu CĐS nếu dự thảo liên quan Chuyển đổi số / Đề án 06 / BCĐ 57
    cds_related = is_cds_related_text(draft_text)
    cds_indicators = parse_cds_indicators() if cds_related else []

    # 3. Kiểm tra lỗi sao chép sai thể loại (copy-paste artifact tổng quát)
    header_chunk = (draft_text or "")[:500].lower()
    if "kế hoạch" in header_chunk or "ke hoach" in header_chunk:
        wrong_refs = re.findall(
            r"(chương trình hành động này|nội dung chương trình hành động|thực hiện chương trình hành động này)",
            draft_text,
            re.IGNORECASE,
        )
        if wrong_refs:
            discrepancies.append(
                {
                    "ma_chi_tieu": "THE_THUC_THE_LOAI",
                    "muc_van_ban": "Phần Tổ chức thực hiện / thân văn bản",
                    "noi_dung_du_thao": f"Viện dẫn cụm từ '{wrong_refs[0]}'",
                    "chuan_nghi_quyet": "Văn bản ban hành là KẾ HOẠCH của cấp uỷ",
                    "van_de": f"Dự thảo là Kế hoạch nhưng trong nội dung còn sót cụm từ '{wrong_refs[0]}' do sao chép thể loại từ văn bản khác chưa biên tập lại.",
                    "de_xuat_sua": "Thay thế các cụm từ tự quy chiếu sai thể loại thành 'Kế hoạch này'.",
                }
            )
    elif "nghị quyết" in header_chunk or "nghi quyet" in header_chunk:
        wrong_refs = re.findall(
            r"(thực hiện kế hoạch này|tổ chức thực hiện kế hoạch này|triển khai chương trình hành động này)",
            draft_text,
            re.IGNORECASE,
        )
        if wrong_refs:
            discrepancies.append(
                {
                    "ma_chi_tieu": "THE_THUC_THE_LOAI",
                    "muc_van_ban": "Phần Tổ chức thực hiện / thân văn bản",
                    "noi_dung_du_thao": f"Viện dẫn cụm từ '{wrong_refs[0]}'",
                    "chuan_nghi_quyet": "Văn bản ban hành là NGHỊ QUYẾT của cấp uỷ",
                    "van_de": f"Dự thảo là Nghị quyết nhưng trong nội dung còn sót cụm từ '{wrong_refs[0]}' chưa đồng nhất thể loại.",
                    "de_xuat_sua": "Thay thế cụm từ tự quy chiếu thành 'Nghị quyết này'.",
                }
            )

    # 4. Kiểm tra phân công nhiệm vụ sai chức năng của Uỷ ban Kiểm tra Đảng uỷ
    if "ủy ban kiểm tra" in text_lower or "uỷ ban kiểm tra" in text_lower or "ubkt" in text_lower:
        if re.search(
            r"(?:giao\s+)?(?:cơ quan\s+)?(?:u[ỷy]\s+ban\s+kiểm\s+tra|ubkt)[^\n.;]{0,120}"
            r"(?:theo dõi,\s*đôn đốc|đôn đốc,\s*tổng hợp|triển khai giúp ban thường vụ|tổng hợp báo cáo chung)",
            text_lower,
        ):
            discrepancies.append(
                {
                    "ma_chi_tieu": "PHAN_CONG_NHIEM_VU",
                    "muc_van_ban": "Phần Tổ chức thực hiện (Phân công UBKT Đảng uỷ)",
                    "noi_dung_du_thao": "Giao Uỷ ban Kiểm tra Đảng uỷ làm nhiệm vụ theo dõi, đôn đốc, tổng hợp báo cáo chung.",
                    "chuan_nghi_quyet": "Chức năng UBKT Đảng uỷ chuyên trách kiểm tra, giám sát chuyên đề theo Điều lệ Đảng",
                    "van_de": "Giao UBKT Đảng uỷ làm nhiệm vụ theo dõi, đôn đốc, tổng hợp báo cáo chung là chưa đúng chức năng; nhiệm vụ theo dõi, đôn đốc và tổng hợp báo cáo thuộc UBND xã (về quản lý nhà nước) và Văn phòng Đảng uỷ (về tổng hợp cấp uỷ).",
                    "de_xuat_sua": "Điều chỉnh giao UBKT Đảng uỷ chủ trì kiểm tra, giám sát chuyên đề theo Điều lệ Đảng; giao nhiệm vụ theo dõi, đôn đốc, tổng hợp báo cáo cho UBND xã và Văn phòng Đảng uỷ.",
                }
            )

    # 5. Kiểm tra còn sót cấp huyện cũ
    cap_huyen_hits = _CAP_HUYEN_RE.findall(draft_text or "")
    if cap_huyen_hits:
        unique_hits = sorted(set(h.strip() for h in cap_huyen_hits))
        discrepancies.append(
            {
                "ma_chi_tieu": "CAP_HUYEN_CU",
                "muc_van_ban": "Toàn văn dự thảo",
                "noi_dung_du_thao": f"Còn sót cụm từ: {', '.join(unique_hits)}",
                "chuan_nghi_quyet": "Chính quyền địa phương 02 cấp (Tỉnh -> Xã)",
                "van_de": "không còn cấp huyện nữa.",
                "de_xuat_sua": "Loại bỏ các cụm từ cấp huyện cũ.",
            }
        )

    # 6. Kiểm tra viện dẫn văn bản đã BI_THAY_THE
    replaced_citations = check_cited_documents(draft_text, check_citations_fn=check_citations_fn)
    for rc in replaced_citations:
        old_code = rc.get("so_hieu", "")
        new_code = rc.get("replaced_by", "")
        discrepancies.append(
            {
                "ma_chi_tieu": "VAN_BAN_BI_THAY_THE",
                "muc_van_ban": "Phần Căn cứ pháp lý",
                "noi_dung_du_thao": f"Viện dẫn văn bản số {old_code}",
                "chuan_nghi_quyet": f"Văn bản thay thế hiện hành: {new_code}" if new_code else "Văn bản đang còn hiệu lực",
                "van_de": f"Văn bản viện dẫn '{old_code}' đã hết hiệu lực (BI_THAY_THE){f' bởi {new_code}' if new_code else ''}.",
                "de_xuat_sua": (
                    f"Cập nhật căn cứ sang văn bản thay thế mới nhất: {new_code}."
                    if new_code
                    else "Rà soát và thay thế bằng văn bản mới nhất đang còn hiệu lực."
                ),
            }
        )

    return {
        "verified_matches": verified_matches,
        "discrepancies": discrepancies,
        "cds_related": cds_related,
        "cds_indicators": cds_indicators,
        "replaced_citations": replaced_citations,
    }


def _auto_fetch_cited_rag_context(draft_text: str, max_docs: int = 3, max_chars: int = 3500) -> str:
    """
    Tự động kéo trích đoạn các văn bản căn cứ cấp trên được trích dẫn trong dự thảo
    từ CSDL văn bản (nếu có sẵn) để bổ sung grounding khi người gọi chưa truyền rag_context.
    """
    codes = extract_cited_so_hieu(draft_text)
    if not codes:
        return ""

    try:
        from server.services import db_service

        patterns = [f"%{c}%" for c in codes[:6]]
        rows = db_service.lookup_by_so_hieu_patterns(patterns, limit=max_docs)
        if not rows:
            return ""
        snippets: List[str] = []
        used_chars = 0
        for r in rows:
            so = r.get("so_hieu_vb", "")
            ty = r.get("trich_yeu", "")
            ngay = r.get("ngay_ban_hanh", "")
            body = (r.get("chunk_text") or "").strip()[:1000]
            block = f"- [{so}] ({ngay}) {ty}:\n  {body}"
            if used_chars + len(block) > max_chars:
                break
            snippets.append(block)
            used_chars += len(block)
        return "\n".join(snippets)
    except Exception:
        return ""


def build_appraisal_grounding_context(
    draft_text: str,
    submitting_agency: str = "UBND xã",
    rag_context: str = "",
    check_citations_fn: Optional[Callable[[List[str]], List[Dict[str, Any]]]] = None,
) -> str:
    """
    Xây dựng khối tri thức nền tảng ĐỘNG (Dynamic Grounding Context) phục vụ thẩm định WF4:
    - Tải toàn bộ 20 chỉ tiêu từ references/chi_tieu_nhiem_ky.json.
    - Bổ sung Hệ chỉ tiêu Chuyển đổi số 2026-2030 nếu dự thảo thuộc lĩnh vực CĐS.
    - Tích hợp rag_context (hoặc tự kéo văn bản căn cứ cấp trên trích dẫn trong dự thảo).
    - Nêu các phát hiện sai sót thực tế từ đối soát xác định (không ép nhận xét cố định).
    """
    verify_result = verify_draft_against_indicators(draft_text, check_citations_fn=check_citations_fn)
    indicators_db = get_indicator_registry()
    all_indicators = indicators_db.get("danh_sach_chi_tieu", [])
    discrepancies = verify_result["discrepancies"]
    verified = verify_result["verified_matches"]

    grounding_lines = [
        "### TRI THỨC VÀ CĂN CỨ THẨM ĐỊNH CHÍNH THỨC CỦA ĐẢNG BỘ XÃ CÔNG HẢI:",
        "1. QUY TRÌNH THAM MƯU & TỔ CHỨC BỘ MÁY HIỆN HÀNH:",
        f"   - Cơ quan chuyên môn cấp xã ({submitting_agency}) gửi Tờ trình kèm dự thảo văn bản để Thường trực / Ban Thường vụ Đảng uỷ xã xem xét, ban hành là đúng quy trình theo Quy chế làm việc số 01-QC/ĐU; không nhận xét là 'mâu thuẫn thẩm quyền'.",
        "   - Mô hình chính quyền địa phương 02 cấp (Tỉnh Khánh Hoà -> xã Công Hải). Nếu dự thảo còn sót cấp huyện chỉ ghi gọn 'không còn cấp huyện nữa', không giải thích dài dòng.",
        "   - Tổ chức Đảng trực thuộc hiện hành: 22 chi bộ + 01 Đảng bộ Quân sự (gọi chung là 'các tổ chức Đảng' hoặc 'các chi, đảng bộ trực thuộc Đảng uỷ').",
        "   - Thực hiện ngầm các quy chuẩn thể thức (không ghi 'V/v' trong trích yếu Công văn Đảng, chính tả oà/uỷ/uý, ngày tháng dd/mm/yyyy), tuyệt đối không viết câu giải trình sáo rỗng.",
        "",
        f"2. HỆ THỐNG {len(all_indicators)} CHỈ TIÊU ĐẠI HỘI ĐẢNG BỘ XÃ LẦN THỨ I (NGHỊ QUYẾT SỐ 01-NQ/ĐH):",
    ]

    for ind in all_indicators:
        grounding_lines.append(
            f"   - [{ind['ma_chi_tieu']}] ({ind.get('nhom', '')}) {ind['ten_chi_tieu']}: {ind['gia_tri_chuan']}"
        )

    if verified:
        grounding_lines.append("")
        grounding_lines.append("   -> Các chỉ tiêu đã đối chiếu phù hợp trong dự thảo:")
        for vm in verified:
            grounding_lines.append(f"      + [{vm['ma_chi_tieu']}] {vm['ten_chi_tieu']}: {vm['gia_tri']} (Phù hợp)")

    # Bổ sung bảng chỉ tiêu CĐS nếu dự thảo liên quan CĐS
    if verify_result.get("cds_related"):
        cds_items = verify_result.get("cds_indicators") or []
        if cds_items:
            grounding_lines.append("")
            grounding_lines.append("3. HỆ CHỈ TIÊU CHUYỂN ĐỔI SỐ 2026-2030 (BẮT BUỘC ĐỐI CHIẾU CHO DỰ THẢO CĐS):")
            for item in cds_items:
                grounding_lines.append(
                    f"   - {item['ten_chi_tieu']}: 2025={item['hien_trang_2025']} | 2026={item['muc_tieu_2026']} | 2030={item['muc_tieu_2030']} ({item['nguon_hoac_chu_tri']})"
                )

    # Tích hợp RAG context (hoặc tự kéo căn cứ cấp trên nếu có)
    effective_rag = (rag_context or "").strip() or _auto_fetch_cited_rag_context(draft_text)
    if effective_rag:
        grounding_lines.append("")
        grounding_lines.append("4. VĂN BẢN CĂN CỨ CẤP TRÊN & DỮ LIỆU THỰC CHỨNG RAG:")
        grounding_lines.append(effective_rag)

    grounding_lines.append("")
    grounding_lines.append("5. KẾT QUẢ ĐỐI SOÁT XÁC ĐỊNH BAN ĐẦU:")
    if discrepancies:
        for idx, d in enumerate(discrepancies, 1):
            grounding_lines.append(f"   [{idx}] Vị trí: {d['muc_van_ban']}")
            grounding_lines.append(f"       + Vấn đề phát hiện: {d['van_de']}")
            grounding_lines.append(f"       + Hướng đề xuất chỉnh sửa: {d['de_xuat_sua']}")
    else:
        grounding_lines.append("   - Chưa phát hiện mâu thuẫn định lượng rõ rệt qua bộ kiểm tra tự động; tiếp tục rà soát chiều sâu về thẩm quyền, tính khả thi và sự đồng bộ với văn bản cấp trên.")

    grounding_lines.extend(
        [
            "",
            "6. YÊU CẦU TRÌNH BÀY KẾT QUẢ THẨM ĐỊNH & HỒ SƠ KÈM THEO:",
            "   - Báo cáo thẩm định (-BC/VPĐU): Header Dòng 1 'ĐẢNG UỶ XÃ CÔNG HẢI', Dòng 2 'VĂN PHÒNG'. Không có Kính gửi.",
            "   - Chỉ mục in đậm đồng bộ: '**1. Thể thức văn bản:**', '**2. Nội dung và số liệu chuyên môn:**', và tại Mục III: '**1. Đối với thể thức:**', '**2. Đối với nội dung và số liệu chuyên môn:**', '**3. Về điều kiện trình:**'.",
            "   - Thẩm quyền ký VPĐU mặc định: K/T CHÁNH VĂN PHÒNG / PHÓ CHÁNH VĂN PHÒNG / Ngô Hoàng Việt.",
            "   - Công văn lấy ý kiến Uỷ viên BTV (-CV/ĐU): trích yếu không dùng tiền tố 'V/v'; chỉ mời tham gia ý kiến trực tiếp vào dự thảo hoặc gửi văn bản góp ý về Văn phòng Đảng uỷ.",
        ]
    )

    return "\n".join(grounding_lines)
