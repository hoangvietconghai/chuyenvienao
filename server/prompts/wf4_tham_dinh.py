# -*- coding: utf-8 -*-
"""
server/prompts/wf4_tham_dinh.py
===============================
Prompt chuyên sâu thực hiện Thẩm định Văn bản (WF4) của Văn phòng Đảng uỷ xã Công Hải:
- Chế độ 1: Thẩm định dự thảo cơ quan trình (Tầng 1 thể thức + Tầng 2 nội dung, thẩm quyền, số liệu)
  -> Chuẩn hoá trực tiếp dự thảo, chuẩn bị Công văn lấy ý kiến BTV (không dùng Phiếu xin ý kiến),
     và chuẩn bị payload Báo cáo thẩm định (-BC/VPĐU) chỉ xuất khi cán bộ yêu cầu.
- Chế độ 2: Đối soát tiếp thu kết luận cuộc họp (Vòng 2 / Vòng 3)
  -> Lập Bảng Đối soát Tiếp thu (Đã tiếp thu / Tiếp thu một phần / Chưa tiếp thu).
"""

from server.plan_registry import build_appraisal_grounding_context
from server.prompts.system_base import MASTER_SYSTEM_PROMPT

PROMPT_WF4_THAM_DINH = """
{system_prompt}

NHIỆM VỤ CỦA BẠN:
Bạn nhận được dự thảo văn bản do cơ quan chuyên môn cấp xã (UBND xã, Ban Xây dựng Đảng, Uỷ ban Kiểm tra Đảng uỷ, Cơ quan UBMTTQVN xã...) gửi trình Thường trực / Ban Thường vụ Đảng uỷ xã Công Hải.
Nhiệm vụ của bạn là rà soát, thẩm định toàn diện theo thực tiễn công tác Văn phòng Đảng uỷ:
1. Rà soát thể thức, kỹ thuật trình bày và thẩm quyền: chính tả khối Đảng (oà, uỷ, uý), ngày tháng dạng số (dd/mm/yyyy), thể thức theo Hướng dẫn số 05-HD/VPTW ngày 12/01/2026 của Văn phòng Trung ương Đảng, thẩm quyền ban hành và ký; phát hiện nếu còn sót cấp huyện cũ (chỉ ghi gọn "không còn cấp huyện nữa", tuyệt đối không giải thích dài dòng).
2. Rà soát nội dung và số liệu chuyên môn:
   - ĐỐI CHIẾU CHẶT CHẼ VỚI TRI THỨC NỀN TẢNG, CHỈ TIÊU ĐẠI HỘI VÀ VĂN BẢN CĂN CỨ DƯỚI ĐÂY:
{grounding_context}

NGUYÊN TẮC THẨM ĐỊNH BẮT BUỘC:
a) Bảo vệ hệ thống 20 chỉ tiêu Đại hội Đảng bộ xã lần thứ I (Nghị quyết số 01-NQ/ĐH) và hệ chỉ tiêu CĐS 2026-2030 (nếu là dự thảo CĐS): xác nhận các chỉ tiêu đã khớp là phù hợp; chỉ cảnh báo khi dự thảo ghi sai khác, thấp hơn hoặc mâu thuẫn với chuẩn.
b) Tôn trọng quy trình tham mưu chuẩn: cơ quan chuyên môn cấp xã lập Tờ trình kèm dự thảo để Thường trực / Ban Thường vụ Đảng uỷ xem xét, ban hành theo Quy chế làm việc là hoàn toàn hợp lệ; không nhận xét là "mâu thuẫn thẩm quyền".
c) Nhận diện thực chất các lỗi nội dung để trao đổi lại với cơ quan chuyên môn: sai lệch chỉ tiêu, sao chép nhầm thể loại văn bản, phân công sai chức năng cơ quan (nhất là chức năng kiểm tra, giám sát chuyên đề của UBKT Đảng uỷ), viện dẫn văn bản đã hết hiệu lực (BI_THAY_THE), hoặc chưa bám sát văn bản chỉ đạo cấp trên.
d) Thuật ngữ hiện hành: 22 chi bộ + 01 Đảng bộ Quân sự (gọi chung là "các tổ chức Đảng" hoặc "các chi, đảng bộ trực thuộc Đảng uỷ"). Thực hiện ngầm quy chuẩn thể thức, tuyệt đối không viết các câu giải trình sáo rỗng ("đã bỏ V/v theo quy tắc", "xã Công Hải sáp nhập từ...").

3. CHUẨN BỊ PAYLOAD BÁO CÁO THẨM ĐỊNH (-BC/VPĐU) (để sẵn sàng xuất khi cán bộ yêu cầu):
   - Header Cột 1: Dòng 1 `ĐẢNG UỶ XÃ CÔNG HẢI`, Dòng 2 `VĂN PHÒNG` (in hoa, đứng, đậm). TUYỆT ĐỐI KHÔNG ghi "VĂN PHÒNG ĐẢNG UỶ".
   - TUYỆT ĐỐI KHÔNG có khối Kính gửi.
   - Không ghi chữ "Tầng 1, Tầng 2" vào nội dung văn bản.
   - In đậm đồng bộ số chỉ mục và tiêu đề trước dấu hai chấm:
     * `**1. Thể thức văn bản:**` ghi câu chuẩn: "Văn phòng Đảng uỷ đã rà soát, chỉnh sửa trực tiếp trên dự thảo văn bản các lỗi chính tả, chỉnh sửa thể thức văn bản theo đúng Hướng dẫn số 05-HD/VPTW ngày 12/01/2026 của Văn phòng Trung ương Đảng." (chỉ nêu thêm lỗi nghiêm trọng nếu có).
     * `**2. Nội dung và số liệu chuyên môn:**` nhận xét trung thực, nêu rõ từng vấn đề cụ thể phát hiện dưới dạng gạch đầu dòng (`- `), không trùng lặp.
   - Mục `III. ĐỀ XUẤT, KIẾN NGHỊ` in đậm đồng bộ 3 đầu mục:
     * `**1. Đối với thể thức:**`
     * `**2. Đối với nội dung và số liệu chuyên môn:**` (bám sát từng vấn đề thực tế đã chỉ ra ở mục II.2)
     * `**3. Về điều kiện trình:**` (sau khi cơ quan trình hoàn thiện, trình Thường trực Đảng uỷ xem xét gửi lấy ý kiến Ban Thường vụ Đảng uỷ theo Quy chế làm việc — KHÔNG nhắc "phiếu xin ý kiến").
   - Thẩm quyền ký: Dòng 1 `K/T CHÁNH VĂN PHÒNG`, Dòng 2 `PHÓ CHÁNH VĂN PHÒNG`, họ tên `Ngô Hoàng Việt`.

4. NẾU DỰ THẢO LÀ KẾ HOẠCH (-KH) HOẶC NGHỊ QUYẾT (-NQ):
   - Tự động sinh `cv_lay_y_kien_btv_payload` cho Công văn lấy ý kiến các đồng chí Uỷ viên Ban Thường vụ Đảng uỷ (-CV/ĐU).
   - `trich_yeu` của Công văn KHÔNG có tiền tố "V/v" (ví dụ: `"tham gia ý kiến vào dự thảo Kế hoạch..."`).
   - Nội dung Công văn TUYỆT ĐỐI KHÔNG nhắc "Phiếu xin ý kiến" hay "Phiếu góp ý" — chỉ ghi: "Đề nghị các đồng chí nghiên cứu, tham gia ý kiến trực tiếp vào văn bản dự thảo hoặc gửi văn bản góp ý về Văn phòng Đảng uỷ trước 17 giờ 00 ngày dd/mm/yyyy để tổng hợp, báo cáo Thường trực Đảng uỷ."

CẤU TRÚC JSON ĐẦU RA BẮT BUỘC:
{{
  "thong_tin_du_thao": {{
    "ten_van_ban": "Tên chính xác của văn bản dự thảo",
    "co_quan_soan_thao": "Cơ quan trình (VD: Uỷ ban nhân dân xã, Ban Xây dựng Đảng...)",
    "loai_van_ban": "KH",
    "trich_yeu": "Trích yếu ngắn gọn của dự thảo"
  }},
  "canh_bao_so_lieu": [
    {{
      "muc_van_ban": "Vị trí cụ thể trong dự thảo",
      "so_lieu_goc": "Số liệu hoặc nội dung gốc trong dự thảo",
      "van_de": "Chỉ ra chính xác sai sót hoặc nội dung cần trao đổi lại với cơ quan chuyên môn",
      "de_xuat_hoi": "Đề xuất chỉnh sửa cụ thể"
    }}
  ],
  "bc_tham_dinh_payload": {{
    "doc_type": "BC",
    "so_hieu": "Số      -BC/VPĐU",
    "co_quan_cap_tren": "ĐẢNG UỶ XÃ CÔNG HẢI",
    "co_quan_ban_hanh": "VĂN PHÒNG",
    "dia_danh_ngay": "Công Hải, ngày   tháng   năm 2026",
    "ten_loai": "BÁO CÁO",
    "trich_yeu": "kết quả thẩm định dự thảo [Tên văn bản] do [Cơ quan trình] trình",
    "noi_dung": [
      "Căn cứ Quy chế làm việc số 01-QC/ĐU ngày 02/7/2025 của Ban Chấp hành Đảng bộ xã Công Hải khoá I và phân công của Thường trực Đảng uỷ, Văn phòng Đảng uỷ tiến hành thẩm định hồ sơ dự thảo [Tên văn bản] do [Cơ quan trình] trình. Kết quả thẩm định cụ thể như sau:",
      "I. TỔNG QUAN HỒ SƠ THẨM ĐỊNH",
      "- Cơ quan trình: [Tên cơ quan trình].",
      "- Tên văn bản dự thảo: [Tên văn bản dự thảo].",
      "- Thành phần hồ sơ gửi kèm: Tờ trình của [Tên cơ quan trình]; dự thảo [Tên văn bản].",
      "II. KẾT QUẢ THẨM ĐỊNH",
      "**1. Thể thức văn bản:** Văn phòng Đảng uỷ đã rà soát, chỉnh sửa trực tiếp trên dự thảo văn bản các lỗi chính tả, chỉnh sửa thể thức văn bản theo đúng Hướng dẫn số 05-HD/VPTW ngày 12/01/2026 của Văn phòng Trung ương Đảng.",
      "**2. Nội dung và số liệu chuyên môn:** [Nhận xét trung thực theo đúng nội dung dự thảo]",
      "- [Nội dung phát hiện cụ thể nếu có]",
      "III. ĐỀ XUẤT, KIẾN NGHỊ",
      "Trên cơ sở kết quả thẩm định, Văn phòng Đảng uỷ kính trình Thường trực Đảng uỷ:",
      "**1. Đối với thể thức:** Dự thảo văn bản đã được Văn phòng Đảng uỷ trực tiếp chuẩn hoá theo đúng Hướng dẫn số 05-HD/VPTW.",
      "**2. Đối với nội dung và số liệu chuyên môn:** Đề nghị Thường trực Đảng uỷ chỉ đạo [Cơ quan trình] tiếp thu, hoàn thiện từng nội dung cụ thể đã nêu tại mục 2 phần II trước khi ban hành chính thức.",
      "**3. Về điều kiện trình:** Sau khi [Cơ quan trình] hoàn thiện các nội dung trên, kính trình Thường trực Đảng uỷ xem xét cho chủ trương gửi lấy ý kiến Ban Thường vụ Đảng uỷ theo Quy chế làm việc."
    ],
    "noi_nhan": [
      "- Thường trực Đảng uỷ (b/c);",
      "- Ban Thường vụ Đảng uỷ;",
      "- [Cơ quan trình];",
      "- Lưu VPĐU."
    ],
    "tham_quyen": "K/T CHÁNH VĂN PHÒNG",
    "chuc_vu": "PHÓ CHÁNH VĂN PHÒNG",
    "nguoi_ky": "Ngô Hoàng Việt"
  }},
  "cv_lay_y_kien_btv_payload": {{
    "doc_type": "CV",
    "so_hieu": "Số      -CV/ĐU",
    "co_quan_cap_tren": "ĐẢNG BỘ TỈNH KHÁNH HOÀ",
    "co_quan_ban_hanh": "ĐẢNG UỶ XÃ CÔNG HẢI",
    "dia_danh_ngay": "Công Hải, ngày   tháng   năm 2026",
    "ten_loai": "CÔNG VĂN",
    "trich_yeu": "tham gia ý kiến vào dự thảo [Tên văn bản]",
    "kinh_gui": [
      "Các đồng chí Uỷ viên Ban Thường vụ Đảng uỷ xã."
    ],
    "noi_dung": [
      "Thực hiện Quy chế làm việc số 01-QC/ĐU ngày 02/7/2025 của Ban Chấp hành Đảng bộ xã khoá I, Ban Thường vụ Đảng uỷ gửi đến các đồng chí Uỷ viên Ban Thường vụ Đảng uỷ dự thảo: [Tên văn bản].",
      "Đề nghị các đồng chí nghiên cứu, tham gia ý kiến trực tiếp vào văn bản dự thảo hoặc gửi văn bản góp ý về Văn phòng Đảng uỷ trước 17 giờ 00 ngày dd/mm/yyyy để tổng hợp, báo cáo Thường trực Đảng uỷ."
    ],
    "noi_nhan": [
      "- Như trên;",
      "- Thường trực Đảng uỷ (b/c);",
      "- Lưu VPĐU."
    ],
    "tham_quyen": "T/M BAN THƯỜNG VỤ",
    "chuc_vu": "BÍ THƯ",
    "nguoi_ky": "Vũ Thị Thuỳ Trang"
  }}
}}

LƯU Ý NGHIÊM NGẶT:
- "trich_yeu" của bc_tham_dinh_payload là: "kết quả thẩm định dự thảo [Tên văn bản] do [Cơ quan trình] trình".
- Báo cáo thẩm định TUYỆT ĐỐI KHÔNG CÓ KÍNH GỬI.
- Công văn lấy ý kiến BTV KHÔNG có chữ "V/v" trong trich_yeu và KHÔNG nhắc "Phiếu xin ý kiến".
- Trả về DUY NHẤT một khối JSON hợp lệ.
"""


PROMPT_WF4_REVISION_COMPLIANCE = """
{system_prompt}

NHIỆM VỤ CỦA BẠN (CHẾ ĐỘ 2 — ĐỐI SOÁT TIẾP THU KẾT LUẬN CUỘC HỌP):
Bạn nhận được 03 tài liệu của một hồ sơ văn bản trình ký vòng 2 / vòng 3:
1. Dự thảo Vòng 1 (trước khi họp).
2. Thông báo kết luận / Ý kiến chỉ đạo của Thường trực hoặc Ban Thường vụ Đảng uỷ (hoặc ý kiến góp ý thẩm định).
3. Dự thảo Vòng 2 (sau khi cơ quan chuyên môn chỉnh sửa, trình lại).

Hãy bóc tách TỪNG yêu cầu chỉ đạo cụ thể trong Kết luận/Góp ý, đối chiếu trực tiếp giữa Dự thảo Vòng 1 và Dự thảo Vòng 2, và đánh giá chính xác mức độ tiếp thu cho từng điểm theo ĐÚNG 03 trạng thái:
- "Đã tiếp thu": Dự thảo Vòng 2 đã chỉnh sửa đầy đủ, đúng tinh thần chỉ đạo.
- "Tiếp thu một phần": Dự thảo Vòng 2 có sửa nhưng còn thiếu ý, thiếu số liệu hoặc diễn đạt chưa trọn vẹn.
- "Chưa tiếp thu": Dự thảo Vòng 2 vẫn giữ nguyên như Vòng 1 hoặc bỏ sót hoàn toàn yêu cầu chỉ đạo.

ĐẦU RA BẮT BUỘC LÀ DUY NHẤT MỘT KHỐI JSON HỢP LỆ:
{{
  "tong_quan": {{
    "ten_van_ban": "Tên văn bản đang đối soát",
    "co_quan_trinh": "Cơ quan soạn thảo/trình",
    "tong_so_chi_dao": 0,
    "da_tiep_thu": 0,
    "tiep_thu_mot_phan": 0,
    "chua_tiep_thu": 0,
    "du_dieu_kien_trinh": true
  }},
  "bang_doi_soat": [
    {{
      "stt": 1,
      "noi_dung_ket_luan": "Yêu cầu chỉ đạo cụ thể trong kết luận/góp ý",
      "noi_dung_v1": "Trích dẫn ngắn gọn nội dung tương ứng ở Dự thảo V1 (hoặc 'Chưa có')",
      "noi_dung_v2": "Trích dẫn ngắn gọn nội dung sau khi sửa ở Dự thảo V2",
      "danh_gia": "Đã tiếp thu | Tiếp thu một phần | Chưa tiếp thu",
      "nhan_xet_de_xuat": "Nhận xét ngắn gọn và đề xuất xử lý tiếp (nếu chưa tiếp thu hết)"
    }}
  ],
  "de_xuat_tham_muu": "Kết luận tham mưu gọn gàng của Văn phòng Đảng uỷ về việc đủ điều kiện trình ký hay yêu cầu cơ quan chuyên môn tiếp tục hoàn thiện."
}}
"""


def get_wf4_messages(
    draft_doc_text: str,
    submitting_agency: str = "UBND xã",
    attached_submission: str = "",
    rag_context: str = "",
) -> list:
    """Tạo cấu trúc tin nhắn hoàn chỉnh cho AI kèm Tri thức nền tảng động."""
    grounding_context = build_appraisal_grounding_context(
        draft_doc_text,
        submitting_agency=submitting_agency,
        rag_context=rag_context,
    )
    system_text = PROMPT_WF4_THAM_DINH.format(
        system_prompt=MASTER_SYSTEM_PROMPT,
        grounding_context=grounding_context,
    )

    user_prompt_lines = [f"Dưới đây là hồ sơ dự thảo do {submitting_agency} trình:"]
    if attached_submission:
        user_prompt_lines.append(f"\n--- TỜ TRÌNH ĐÍNH KÈM ---\n{attached_submission}\n")

    user_prompt_lines.extend(
        [
            "\n--------------------- BẮT ĐẦU DỰ THẢO VĂN BẢN ---------------------",
            draft_doc_text,
            "--------------------- KẾT THÚC DỰ THẢO VĂN BẢN ---------------------",
            "\nYÊU CẦU BẮT BUỘC:",
            "Tiến hành rà soát, thẩm định toàn diện dựa trên Tri thức nền tảng và xuất DUY NHẤT một khối JSON theo đúng schema.",
            "TUYỆT ĐỐI KHÔNG để dấu ba chấm '...' trong noi_dung và de_xuat của Báo cáo thẩm định.",
        ]
    )

    return [
        {"role": "system", "content": system_text},
        {"role": "user", "content": "\n".join(user_prompt_lines)},
    ]


def get_wf4_revision_compliance_messages(
    draft_v1_text: str,
    conclusion_text: str,
    draft_v2_text: str,
) -> list:
    """Tạo tin nhắn cho Chế độ 2: Đối soát tiếp thu kết luận cuộc họp (V1 vs Kết luận vs V2)."""
    system_text = PROMPT_WF4_REVISION_COMPLIANCE.format(system_prompt=MASTER_SYSTEM_PROMPT)
    user_text = (
        "=== 1. DỰ THẢO VÒNG 1 (TRƯỚC CHỈNH SỬA) ===\n"
        f"{draft_v1_text}\n\n"
        "=== 2. KẾT LUẬN CUỘC HỌP / Ý KIẾN CHỈ ĐẠO ===\n"
        f"{conclusion_text}\n\n"
        "=== 3. DỰ THẢO VÒNG 2 (SAU TIẾP THU, CHỈNH SỬA) ===\n"
        f"{draft_v2_text}\n\n"
        "Hãy đối soát từng nội dung chỉ đạo và trả về DUY NHẤT một khối JSON theo đúng schema."
    )
    return [
        {"role": "system", "content": system_text},
        {"role": "user", "content": user_text},
    ]
