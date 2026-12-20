# -*- coding: utf-8 -*-
"""
server/services/knowledge_loader.py
====================================
Bộ nạp Tri thức & Kỹ năng Chọn lọc (Dynamic Context & Skill Injection).
- Đọc động tri thức địa phương từ `references/tong_quan_xa_cong_hai.md` (cache theo mtime).
- Chuẩn hoá quy chuẩn nền tảng: 22 chi bộ + 01 Đảng bộ Quân sự, 382 đảng viên, 08 thôn, 72 cán bộ.
- Nạp kỹ năng chuyên sâu theo thể loại văn bản không cắt cụt mù quáng (ngưỡng an toàn 28.000 ký tự,
  ưu tiên giữ trọn các mục chính theo ranh giới section).
"""

import re
from pathlib import Path
from typing import Dict, Optional, Tuple

from server.config import BASE_DIR
from server.logger import get_logger

logger = get_logger("knowledge_loader")

# Thư mục chứa skills và references
SKILLS_DIR = BASE_DIR / ".agents" / "skills"
REFERENCES_DIR = BASE_DIR / "references"
LOCAL_KNOWLEDGE_FILE = REFERENCES_DIR / "tong_quan_xa_cong_hai.md"

MAX_SKILL_CHARS = 28000
MAX_LOCAL_KNOWLEDGE_CHARS = 26000

# Bộ nhớ đệm cache kèm mtime để tự động nạp lại khi tệp nguồn được cập nhật
_SKILL_CACHE: Dict[str, Tuple[float, str]] = {}
_LOCAL_KNOWLEDGE_CACHE: Optional[Tuple[float, str]] = None

# Ánh xạ thể loại / workflow sang thư mục skill tương ứng
SKILL_MAPPING: Dict[str, str] = {
    "CV": "cong-van",
    "KH": "ke-hoach",
    "BC": "bao-cao",
    "BC_THANG": "bao-cao-thang",
    "bao_cao_thang": "bao-cao-thang",
    "TB": "thong-bao",
    "KL": "ket-luan",
    "QD": "quyet-dinh",
    "QĐ": "quyet-dinh",
    "NQ": "nghi-quyet",
    "TTR": "to-trinh",
    "CTR": "chuong-trinh-cong-tac",
    "CHUONG_TRINH": "chuong-trinh-cong-tac",
    "QC": "quy-che-de-an",
    "QDI": "quy-che-de-an",
    "QĐI": "quy-che-de-an",
    "DA": "quy-che-de-an",
    "ĐA": "quy-che-de-an",
    "PA": "quy-che-de-an",
    "HOI_NGHI": "to-chuc-hoi-nghi-cap-uy",
    "TO_CHUC_HOI_NGHI": "to-chuc-hoi-nghi-cap-uy",
    "wf1_tong_hop_bao_cao": "bao-cao",
    "wf2_thong_bao_ket_luan": "thong-bao",
    "wf3_giao_viec": "cong-van",
    "wf4_tham_dinh": "tham-dinh-van-ban",
    "cds": "tham-muu-chuyen-doi-so",
    "CDS": "tham-muu-chuyen-doi-so",
}

_FALLBACK_LOCAL_KNOWLEDGE = """=== TRI THỨC & SỐ LIỆU ĐỊA PHƯƠNG CHÍNH THỐNG XÃ CÔNG HẢI ===
(Dự phòng khi chưa đọc được tệp references/tong_quan_xa_cong_hai.md)
- Diện tích tự nhiên: 124,19 km² (12.419,00 ha); tỷ lệ che phủ rừng đạt 69,17% (hơn 8.590 ha). Chiều dài bờ biển: 4,7 km (vịnh Bình Tiên, Bãi Thùng, Bãi Nước Ngọt, Bãi Chuối).
- Dân số & Dân tộc: Dân số thường trú 14.972 người (tổng quy mô kể cả tạm trú: 15.110 người); đồng bào dân tộc thiểu số chiếm 78,5% (chủ yếu dân tộc Raglai tại Phước Chiến, Động Thông, Ma Trai) và người Kinh chiếm 21,5%. Cơ sở tôn giáo: Chùa Long Cát (thôn Hiệp Kiết) và Nhà thờ Tin lành Báp Tít Hy Vọng (thôn Kà Rôm).
- Tổ chức Đảng & Bộ máy: Tổng 22 chi bộ + 01 Đảng bộ Quân sự (gọi chung là "các tổ chức Đảng" hoặc "các chi, đảng bộ trực thuộc Đảng uỷ"), tổng 382 đảng viên; 08 thôn chính thức (Bình Tiên, Ma Trai, Suối Vang, Phước Chiến, Động Thông, Hiệp Kiết, Kà Rôm, Suối Giếng); biên chế 72 cán bộ, công chức (Khối Đảng - MTTQ: 31, Chính quyền: 41).
- Thuỷ văn & Công trình trọng điểm: Hồ chứa nước Sông Trâu (800 ha mặt nước, tưới 3.000 ha, an ninh nguồn nước toàn xã); Hồ Ma Trai, Hồ Ba Chi.
- MỤC TIÊU ĐẠI HỘI ĐẢNG BỘ XÃ LẦN THỨ I (NHIỆM KỲ 2025 - 2030, Nghị quyết 01-NQ/ĐH):
  + Tốc độ tăng tổng giá trị sản phẩm bình quân: 11 - 12%/năm.
  + Thu ngân sách nhà nước trên địa bàn: tăng bình quân 12%/năm.
  + Xây dựng Nông thôn mới: Đạt chuẩn "Xã Nông thôn mới nâng cao".
  + Giảm nghèo: Đến năm 2030 KHÔNG CÒN HỘ NGHÈO (chỉ tiêu pháp lệnh, tuyệt đối không đặt nghi vấn).
  + Cơ cấu kinh tế đến 2030: Công nghiệp - xây dựng - dịch vụ chiếm 77 - 78%.
  + Mức độ hài lòng của người dân và doanh nghiệp đối với chính quyền: tăng 5% so với đầu nhiệm kỳ.
- TRỤ CỘT KINH TẾ:
  1. Du lịch sinh thái, nghỉ dưỡng cao cấp ven biển (Bình Tiên, Bãi Thùng - 439 ha) và du lịch văn hoá bản địa Raglai.
  2. Năng lượng tái tạo (tổ hợp quy hoạch 758 MW: 108 MW đang vận hành, 650 MW quy hoạch mới).
  3. Khai thác, chế biến khoáng sản đá xây dựng chất lượng cao (núi Giác Lan, Cô Lô, Tây Kà Rôm).
  4. Nông nghiệp ứng dụng công nghệ cao thích ứng biến đổi khí hậu (điều, xoài, mít, mãng cầu).
- MÔ HÌNH KHÔNG GIAN QUY HOẠCH CHUNG ĐẾN NĂM 2050 ("01 Trung tâm – 02 Hành lang – 03 Phân vùng"):
  + 01 Trung tâm: Hiệp Kiết – Kà Rôm (~50 ha, hành chính, dịch vụ, logistics).
  + 02 Hành lang: Bắc – Nam (QL1, Cao tốc, Đường sắt tốc độ cao) và Đông – Tây/Ven biển (ĐT.702 – ĐT.706).
  + 03 Phân vùng: Phía Tây (5.136,20 ha: Phước Chiến, Ma Trai, Động Thông — sinh thái rừng, hồ Sông Trâu 800 ha, NLTT 758 MW, văn hoá Raglai); Trung tâm (2.223,23 ha: Kà Rôm, Suối Vang, Suối Giếng, Hiệp Kiết — hành chính, KCN Công Hải 50 ha); Phía Đông (5.059,53 ha: Bình Tiên — kinh tế biển, du lịch 439 ha, VQG Núi Chúa 4.976,04 ha).
  + Cân bằng đất đai: Đất nông nghiệp 87,98% (2025) -> 78,23% (2035) -> 73,99% (2050); Đất phi nông nghiệp 11,76% -> 17,34% -> 20,59%.
- CHUYỂN ĐỔI SỐ & ĐỀ ÁN 06 (BAN CHỈ ĐẠO 57):
  + Trung tâm Phục vụ Hành chính công xã đặt tại Nhà Văn hoá thôn Ba Hồ (cũ) thuộc thôn Kà Rôm.
  + Dịch vụ công trực tuyến trên 85%; Sổ tay đảng viên điện tử 100% tổ chức Đảng.
"""


def get_core_rules() -> str:
    """Quy chuẩn cốt lõi bắt buộc của Đảng bộ xã Công Hải."""
    return """=== QUY CHUẨN NỀN TẢNG BẮT BUỘC (VĂN PHÒNG ĐẢNG UỶ XÃ CÔNG HẢI) ===
1. MÔ HÌNH CHÍNH QUYỀN & TỔ CHỨC ĐẢNG HIỆN HÀNH:
   - Mô hình chính quyền địa phương 02 cấp: Cấp tỉnh (Tỉnh uỷ Khánh Hoà, UBND tỉnh Khánh Hoà) -> Cấp xã (Đảng uỷ xã Công Hải, UBND xã Công Hải). Chính quyền 03 cấp: Trung ương -> Tỉnh Khánh Hoà -> Xã Công Hải.
   - HOÀN TOÀN KHÔNG CÒN CẤP HUYỆN. Khi thẩm định phát hiện còn sót cấp huyện chỉ ghi gọn: "không còn cấp huyện nữa" (lỗi đánh máy).
   - Tổ chức Đảng trực thuộc Đảng uỷ xã: Tổng 22 chi bộ + 01 Đảng bộ Quân sự (gọi tắt "các tổ chức Đảng" hoặc "các chi, đảng bộ trực thuộc Đảng uỷ"), tổng 382 đảng viên; 08 thôn chính thức; biên chế 72 cán bộ, công chức.
2. LÃNH ĐẠO CẤP UỶ & CHỮ KÝ MẶC ĐỊNH:
   - Bí thư Đảng uỷ: đồng chí Vũ Thị Thuỳ Trang (T/M BAN THƯỜNG VỤ hoặc T/M ĐẢNG UỶ / BÍ THƯ).
   - Phó Bí thư Đảng uỷ: đồng chí Nguyễn Xuân Hoàng.
   - Chữ ký Văn phòng Đảng uỷ mặc định: đồng chí Ngô Hoàng Việt (K/T CHÁNH VĂN PHÒNG / PHÓ CHÁNH VĂN PHÒNG hoặc T/L BAN THƯỜNG VỤ). Tuyệt đối không ghi "VĂN PHÒNG ĐẢNG UỶ" phía trên chức danh ký.
   - Cán bộ BTV Tỉnh uỷ phụ trách địa bàn: đồng chí Lương Đức Hải (Uỷ viên BTV Tỉnh uỷ Khánh Hoà).
3. 5 CƠ QUAN CHUYÊN MÔN CẤP XÃ & 08 THÔN:
   - 5 cơ quan: Uỷ ban nhân dân xã; Ban Xây dựng Đảng; Uỷ ban Kiểm tra Đảng uỷ; Cơ quan UBMTTQVN xã; Văn phòng Đảng uỷ.
   - 08 thôn chính thức: Bình Tiên, Ma Trai, Suối Vang, Phước Chiến, Động Thông, Hiệp Kiết, Kà Rôm, Suối Giếng.
4. CHÍNH TẢ KHỐI ĐẢNG & NGUYÊN TẮC THỰC HIỆN NGẦM:
   - Đặt dấu chuẩn: "oà", "uỷ", "uý" (Đảng uỷ, Khánh Hoà, Uỷ ban). Ngày tháng thân bài dạng số "dd/mm/yyyy".
   - Trích yếu Công văn Đảng (-CV/ĐU) KHÔNG ghi chữ "V/v". Khối Kính gửi chỉ áp dụng cho Công văn (-CV) và Tờ trình (-TTr); tuyệt đối không đưa Kính gửi vào Báo cáo, Kế hoạch, Thông báo, Quyết định, Nghị quyết, Kết luận.
   - Thực hiện ngầm các quy chuẩn trên một cách tự nhiên; TUYỆT ĐỐI KHÔNG giải trình sáo rỗng trong văn bản hay câu trả lời kiểu "đã bỏ V/v theo quy tắc", "xã Công Hải sáp nhập từ...", "đã bỏ cấp huyện theo mô hình 02 cấp...".
5. QUY TRÌNH SOẠN THẢO, TỔNG HỢP & THẨM ĐỊNH:
   - Nhịp độ soạn thảo Kiểu 3: Văn bản ngắn/nhanh (CV giao việc, TBKL, BC tuần) xuất dự thảo ngay; văn bản lớn/nhạy cảm (BC tháng, Kế hoạch, Chương trình công tác, Nghị quyết, Đề án) chốt khung và đối soát số liệu trước.
   - Tổng hợp Báo cáo tuần/tháng: BẮT BUỘC phải có báo cáo của UBND xã; nếu thiếu báo cáo UBND xã phải dừng lại yêu cầu bổ sung (các cơ quan khác có thể có hoặc không).
   - Thẩm định (WF4) & Xin ý kiến BTV: BỎ HOÀN TOÀN Phiếu xin ý kiến / Phiếu góp ý BTV (giữ Công văn góp ý BTV -CV/ĐU). KHÔNG tự xuất ồ ạt Báo cáo thẩm định (-BC/VPĐU) khi cán bộ chưa chọn.
6. THỂ THỨC WORD & AN TOÀN:
   - Lề A4: Trái 30mm, Phải 15mm, Trên 20mm, Dưới 20mm; Times New Roman 14; Spacing Before 6pt, After 6pt, Exactly 18pt; thụt đầu dòng 1cm; số/chữ chỉ mục và tiêu đề trước dấu hai chấm in đậm đồng bộ (dấu `-` và `+` không in đậm).
   - Không hỏi/lưu mật khẩu; không xử lý Bí mật Nhà nước; không tự ban hành/ký số/xoá văn bản (Human-in-the-Loop); không in lại toàn văn vào chat khi đã xuất file Word.
"""


def _normalize_local_knowledge_text(raw_text: str) -> str:
    """
    Chuẩn hoá nhẹ văn bản đọc từ references/tong_quan_xa_cong_hai.md:
    - Loại bỏ dòng kẻ ngang/chú thích HTML dư thừa và nén dòng trắng liên tiếp.
    - Đồng bộ mốc tổ chức Đảng hiện hành (22 chi bộ + 01 Đảng bộ Quân sự) nếu tệp cũ còn ghi 23 chi bộ.
    """
    lines = []
    blank_run = 0
    for line in raw_text.splitlines():
        stripped = line.strip()
        if stripped.startswith("<!--") and stripped.endswith("-->"):
            continue
        if stripped == "---":
            continue
        if not stripped:
            blank_run += 1
            if blank_run <= 1:
                lines.append("")
            continue
        blank_run = 0
        lines.append(line.rstrip())

    text = "\n".join(lines).strip()

    # Chuẩn hoá mô hình tổ chức Đảng hiện hành: 22 chi bộ + 01 Đảng bộ Quân sự
    text = re.sub(
        r"\*\*23\s+chi\s+bộ\s+trực\s+thuộc\*\*",
        "**22 chi bộ và 01 Đảng bộ Quân sự** (gọi tắt: các tổ chức Đảng / các chi, đảng bộ trực thuộc Đảng uỷ)",
        text,
        flags=re.IGNORECASE,
    )
    text = re.sub(
        r"23\s+chi\s+bộ\s+trực\s+thuộc\s+trực\s+tiếp",
        "22 chi bộ + 01 Đảng bộ Quân sự trực thuộc Đảng uỷ",
        text,
        flags=re.IGNORECASE,
    )
    text = re.sub(
        r"(?<!\d)23\s+chi\s+bộ(?!\s*\+)",
        "22 chi bộ + 01 Đảng bộ Quân sự",
        text,
        flags=re.IGNORECASE,
    )
    text = re.sub(
        r"Khối Lực lượng vũ trang\s*\(02 chi bộ\)",
        "Khối Lực lượng vũ trang (01 chi bộ Công an + 01 Đảng bộ Quân sự)",
        text,
        flags=re.IGNORECASE,
    )
    text = re.sub(
        r"Chi bộ Quân sự xã",
        "Đảng bộ Quân sự xã",
        text,
        flags=re.IGNORECASE,
    )
    return text


def _condense_sections(text: str, max_chars: int) -> str:
    """
    Cắt gọn thông minh theo ranh giới section (## / ###) nếu nội dung vượt quá ngân sách ký tự,
    ưu tiên giữ trọn phần mở đầu và tất cả các mục chính mà không cắt ngang giữa dòng/câu.
    """
    if len(text) <= max_chars:
        return text

    # Tách theo heading cấp 2 (## )
    sections = re.split(r"(?m)(?=^##\s+)", text)
    if len(sections) <= 1:
        # Không có heading cấp 2 -> cắt theo ranh giới đoạn
        return _trim_at_paragraph_boundary(text, max_chars)

    # Phân bổ ngân sách ưu tiên: giữ nguyên mở đầu + các mục chính, cắt bớt phần ví dụ dài hoặc mục thời vụ
    example_markers = (
        "ví dụ",
        "mẫu tham khảo",
        "mẫu hoàn chỉnh",
        "ví dụ minh hoạ",
        "ví dụ minh họa",
        "9 tháng đầu năm",
    )
    # Nếu một mục ## quá lớn (VD: mục III chứa cả số liệu 9 tháng lẫn Quy hoạch chung 2050)
    # thì tách thêm theo ### để ưu tiên giữ trọn phần Quy hoạch chung dài hạn trước mục thời vụ.
    expanded_sections = []
    for sec in sections:
        if len(sec) > 5500 and re.search(r"(?m)^###\s+", sec):
            sub_parts = re.split(r"(?m)(?=^###\s+)", sec)
            expanded_sections.extend(sub_parts)
        else:
            expanded_sections.append(sec)
    sections = expanded_sections
    core_sections = []
    example_sections = []
    for idx, sec in enumerate(sections):
        first_line = sec.splitlines()[0].lower() if sec.splitlines() else ""
        if idx > 0 and any(m in first_line for m in example_markers):
            example_sections.append((idx, sec))
        else:
            core_sections.append((idx, sec))

    total_core = sum(len(s) for _, s in core_sections)
    kept: Dict[int, str] = {}

    if total_core <= max_chars:
        for idx, sec in core_sections:
            kept[idx] = sec
        remaining = max_chars - total_core
        for idx, sec in example_sections:
            if remaining < 400:
                break
            if len(sec) <= remaining:
                kept[idx] = sec
                remaining -= len(sec)
            else:
                kept[idx] = _trim_at_paragraph_boundary(sec, remaining)
                remaining = 0
    else:
        # Ngân sách vẫn hẹp hơn tổng các mục chính -> giữ tiêu đề & tỷ lệ nội dung cho từng mục chính
        per_sec_min = min(900, max_chars // max(len(core_sections), 1))
        remaining = max_chars
        for i, (idx, sec) in enumerate(core_sections):
            secs_left = len(core_sections) - i
            budget = max(per_sec_min, remaining // secs_left)
            if len(sec) <= budget:
                kept[idx] = sec
                remaining -= len(sec)
            else:
                trimmed = _trim_at_paragraph_boundary(sec, budget)
                kept[idx] = trimmed
                remaining -= len(trimmed)

    ordered = [kept[i] for i in sorted(kept.keys()) if kept[i].strip()]
    return "\n\n".join(ordered)


def _trim_at_paragraph_boundary(text: str, max_chars: int) -> str:
    """Cắt chuỗi tại ranh giới đoạn/dòng gần nhất nhỏ hơn hoặc bằng max_chars."""
    if len(text) <= max_chars:
        return text
    cut = text[:max_chars]
    last_para = cut.rfind("\n\n")
    if last_para >= int(max_chars * 0.65):
        return cut[:last_para].rstrip() + "\n[...]"
    last_nl = cut.rfind("\n")
    if last_nl >= int(max_chars * 0.65):
        return cut[:last_nl].rstrip() + "\n[...]"
    return cut.rstrip() + " [...]"


def get_local_knowledge_summary() -> str:
    """
    Đọc động tri thức & số liệu địa phương chính thống từ `references/tong_quan_xa_cong_hai.md`.
    Tự động cache theo thời gian sửa đổi tệp (mtime) và có fallback an toàn nếu tệp không khả dụng.
    """
    global _LOCAL_KNOWLEDGE_CACHE

    try:
        if LOCAL_KNOWLEDGE_FILE.exists():
            mtime = LOCAL_KNOWLEDGE_FILE.stat().st_mtime
            if _LOCAL_KNOWLEDGE_CACHE is not None and _LOCAL_KNOWLEDGE_CACHE[0] == mtime:
                return _LOCAL_KNOWLEDGE_CACHE[1]

            raw = LOCAL_KNOWLEDGE_FILE.read_text(encoding="utf-8")
            normalized = _normalize_local_knowledge_text(raw)
            header = (
                "=== TRI THỨC & SỐ LIỆU ĐỊA PHƯƠNG CHÍNH THỐNG XÃ CÔNG HẢI ===\n"
                "(Nguồn đọc động: references/tong_quan_xa_cong_hai.md | "
                "Tổ chức Đảng hiện hành: 22 chi bộ + 01 Đảng bộ Quân sự = các chi, đảng bộ trực thuộc Đảng uỷ, "
                "382 đảng viên, 08 thôn, 72 cán bộ)\n\n"
            )
            body = _condense_sections(normalized, MAX_LOCAL_KNOWLEDGE_CHARS - len(header))
            result = header + body
            _LOCAL_KNOWLEDGE_CACHE = (mtime, result)
            return result
    except Exception as ex:
        logger.warning(f"Không đọc được tệp tri thức địa phương '{LOCAL_KNOWLEDGE_FILE}', dùng bản dự phòng: {ex}")

    return _FALLBACK_LOCAL_KNOWLEDGE


def get_skill_instruction(doc_type_or_wf: str) -> str:
    """
    Nạp nội dung kỹ năng chuẩn mực tương ứng với thể loại văn bản hoặc workflow cần xử lý.
    - Cache theo mtime để tự nhận cập nhật mới nhất của tệp SKILL.md.
    - Ngưỡng an toàn 28.000 ký tự, ưu tiên giữ trọn các mục chính thay vì cắt cụt mù quáng.
    """
    raw_key = (doc_type_or_wf or "").strip()
    if not raw_key:
        skill_folder = "cong-van"
    elif raw_key in SKILL_MAPPING:
        skill_folder = SKILL_MAPPING[raw_key]
    else:
        upper_key = raw_key.upper()
        lower_key = raw_key.lower()
        skill_folder = SKILL_MAPPING.get(upper_key, SKILL_MAPPING.get(lower_key, "cong-van"))

    skill_file = SKILLS_DIR / skill_folder / "SKILL.md"
    if not skill_file.exists():
        # Nếu skill không tồn tại, fallback về cong-van nếu khác cong-van
        fallback_file = SKILLS_DIR / "cong-van" / "SKILL.md"
        if skill_folder != "cong-van" and fallback_file.exists():
            logger.warning(f"Không tìm thấy skill '{skill_folder}', dùng dự phòng 'cong-van'.")
            skill_folder = "cong-van"
            skill_file = fallback_file
        else:
            return ""

    try:
        mtime = skill_file.stat().st_mtime
        cached = _SKILL_CACHE.get(skill_folder)
        if cached is not None and cached[0] == mtime:
            return cached[1]

        content = skill_file.read_text(encoding="utf-8")
        # Trích phần hướng dẫn nghiệp vụ chính (bỏ qua YAML frontmatter)
        parts = content.split("---", 2)
        main_content = parts[2].strip() if len(parts) >= 3 and content.lstrip().startswith("---") else content.strip()

        cleaned_lines = [
            line for line in main_content.splitlines()
            if not line.strip().startswith("<!--")
        ]
        cleaned_text = "\n".join(cleaned_lines).strip()
        bounded_text = _condense_sections(cleaned_text, MAX_SKILL_CHARS)

        formatted = f"=== HƯỚNG DẪN NGHIỆP VỤ CHUYÊN SÂU: {skill_folder.upper()} ===\n{bounded_text}"
        _SKILL_CACHE[skill_folder] = (mtime, formatted)
        return formatted
    except Exception as ex:
        logger.warning(f"Lỗi đọc skill '{skill_folder}': {ex}")
        return ""


def build_system_knowledge_prompt(doc_type_or_wf: str = "CV", include_local: bool = True) -> str:
    """
    Hàm tổng hợp tri thức cần thiết theo 3 lớp:
    - Lớp 1: Quy chuẩn cốt lõi bắt buộc (Core Rules)
    - Lớp 2: Tri thức số liệu địa phương xã Công Hải đọc động (Local Knowledge)
    - Lớp 3: Kỹ năng chuyên sâu của đúng thể loại văn bản (Target Skill)
    """
    sections = [get_core_rules()]

    if include_local:
        sections.append(get_local_knowledge_summary())

    skill_inst = get_skill_instruction(doc_type_or_wf)
    if skill_inst:
        sections.append(skill_inst)

    return "\n\n".join(sections)
