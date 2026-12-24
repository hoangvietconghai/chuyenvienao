# JSON SCHEMA `export_docx.py` & QUY TẮC QUẢN LÝ SCRIPT

> Tài liệu tham chiếu tách từ `quy-chuan-nen-tang/SKILL.md`. Đọc khi gọi engine `scripts/export_docx.py` để xuất tệp Word (`.docx`) chuẩn Hướng dẫn số 05-HD/VPTW.

---

## I. BẢNG ÁNH XẠ `doc_type` ↔ SKILL ↔ THƯ MỤC ĐẦU RA

| `doc_type` | Tên loại hiển thị | Skill tương ứng | Thư mục lưu trữ (`van_ban_du_thao/[Năm]/...`) | Có `Kính gửi`? |
| :---: | :--- | :--- | :--- | :---: |
| `"CV"` | *(Không có tên loại giữa trang)* | `cong-van` | `Cong_van/` | **Có** |
| `"TTr"` | `TỜ TRÌNH` | `to-trinh` | `To_trinh/` | **Có** |
| `"GM"` | `GIẤY MỜI` | `to-chuc-hoi-nghi-cap-uy` | `Giay_moi/` | **Có** |
| `"KH"` | `KẾ HOẠCH` | `ke-hoach` | `Ke_hoach/` | Không |
| `"CTr"` | `CHƯƠNG TRÌNH` | `chuong-trinh-cong-tac` | `Chuong_trinh/` | Không |
| `"BC"` | `BÁO CÁO` | `bao-cao` / `bao-cao-thang` | `Bao_cao/` | Không |
| `"NQ"` | `NGHỊ QUYẾT` | `nghi-quyet` | `Nghi_quyet/` | Không |
| `"QD"` | `QUYẾT ĐỊNH` | `quyet-dinh` | `Quyet_dinh/` | Không |
| `"QC"` | `QUY CHẾ` *(dùng `ten_loai`)* | `quy-che-de-an` | `Quy_che/` | Không |
| `"QĐi"` | `QUY ĐỊNH` *(dùng `ten_loai`)* | `quy-che-de-an` | `Quy_dinh/` | Không |
| `"DA"` | `ĐỀ ÁN` *(dùng `ten_loai`)* | `quy-che-de-an` | `De_an/` | Không |
| `"TB"` | `THÔNG BÁO` | `thong-bao` | `Thong_bao/` | Không |
| `"KL"` | `KẾT LUẬN` | `ket-luan` | `Ket_luan/` | Không |

*(Ghi chú: Với các thể loại chưa có nhánh riêng trong `export_docx.py`, truyền `doc_type` phù hợp như `"KH"` hoặc `"CV"` kèm `ten_loai` rõ ràng và chỉ định `output_path` tường minh vào đúng thư mục lưu trữ).*

---

## II. CẤU TRÚC JSON INPUT CHUẨN (`data: dict`)

```json
{
  "doc_type": "CV | TTr | KH | CTr | BC | NQ | QD | TB | KL",
  "co_quan_cap_tren": "ĐẢNG BỘ TỈNH KHÁNH HOÀ",
  "co_quan_ban_hanh": "ĐẢNG UỶ XÃ CÔNG HẢI",
  "so_hieu": "Số        -CV/ĐU",
  "dia_danh_ngay": "Công Hải, ngày   tháng   năm 2026",
  "ten_loai": "Tuỳ chọn — ghi đè tên loại nếu cần (vd: QUY CHẾ, ĐỀ ÁN, GIẤY MỜI)",
  "chu_the": "Tuỳ chọn — dòng chủ thể in hoa KHÔNG đậm đặt dưới tên loại (vd: 'CỦA BAN CHẤP HÀNH ĐẢNG BỘ XÃ', mặc định bật cho KL)",
  "trich_yeu": "Trích yếu nội dung (CV đặt dưới Số hiệu cỡ 12 nghiêng, không có 'V/v'; các loại khác đặt dưới Tên loại cỡ 14 đậm)",
  "title_separator": true,
  "kinh_gui": ["CHỈ DÙNG CHO CV, TTr, GM — các loại khác để rỗng hoặc bỏ qua"],
  "can_cu": [
    "Căn cứ Điều lệ Đảng Cộng sản Việt Nam; (tuỳ chọn, chủ yếu dùng cho QD/NQ)"
  ],
  "noi_dung": [
    "Đoạn văn bản mở đầu...",
    "**I. ĐỀ MỤC LỚN**",
    "**1. Tiêu đề chỉ mục:** Nội dung diễn giải in thường sau dấu hai chấm.",
    "- Gạch đầu dòng in thường (tuyệt đối không in đậm).",
    "| Cột 1 | Cột 2 |\n|---|---|\n| Giá trị 1 | Giá trị 2 |"
  ],
  "phu_luc": [
    "PHỤ LỤC (tuỳ chọn — engine tự ngắt sang trang mới)"
  ],
  "noi_nhan": [
    "- Như kính gửi;",
    "- Thường trực Đảng uỷ (để b/c);",
    "- Các chi, đảng bộ trực thuộc Đảng uỷ;",
    "- Lưu VPĐU."
  ],
  "tham_quyen": "T/M BAN THƯỜNG VỤ",
  "chuc_vu": "BÍ THƯ",
  "nguoi_ky": "Vũ Thị Thuỳ Trang"
}
```

### Mẫu trường ký cho Văn phòng Đảng uỷ (Mặc định đồng chí Ngô Hoàng Việt)
- **Ký thay Chánh Văn phòng (Báo cáo thẩm định, Công văn VPĐU):**
  - `"co_quan_cap_tren": "ĐẢNG UỶ XÃ CÔNG HẢI"`
  - `"co_quan_ban_hanh": "VĂN PHÒNG"` *(tuyệt đối không ghi `VĂN PHÒNG ĐẢNG UỶ`)*
  - `"so_hieu": "Số        -BC/VPĐU"`
  - `"tham_quyen": "K/T CHÁNH VĂN PHÒNG"`
  - `"chuc_vu": "PHÓ CHÁNH VĂN PHÒNG"`
  - `"nguoi_ky": "Ngô Hoàng Việt"`
- **Ký thừa lệnh Ban Thường vụ (Công văn lấy ý kiến UV BTV, Giấy mời):**
  - `"co_quan_cap_tren": "ĐẢNG BỘ TỈNH KHÁNH HOÀ"`
  - `"co_quan_ban_hanh": "ĐẢNG UỶ XÃ CÔNG HẢI"`
  - `"tham_quyen": "T/L BAN THƯỜNG VỤ"`
  - `"chuc_vu": "PHÓ CHÁNH VĂN PHÒNG"`
  - `"nguoi_ky": "Ngô Hoàng Việt"`

---

## III. CÁCH GỌI ENGINE & QUY CHUẨN ĐẶT TÊN TỆP ĐẦU RA

```python
import sys
sys.path.insert(0, "scripts")
from export_docx import export_party_document

out_path = export_party_document(data, output_path="van_ban_du_thao/2026/Cong_van/CV triển khai KH 30 TU.docx")
```

### Ví dụ đặt tên tệp chuẩn tiếng Việt rút gọn
- Công văn: `CV triển khai KH 144 ĐU chuẩn hoá dữ liệu ĐV.docx`, `CV triển khai NQ 19 TU về CĐS.docx`
- Kế hoạch: `KH thực hiện NQ 19 TU về CĐS.docx`
- Chương trình: `CTr công tác quý IV 2026 ĐU.docx`, `CTr hành động thực hiện NQ Đại hội XIV ĐU.docx`
- Báo cáo: `BC tuần 42 VPĐU.docx`, `BC tình hình thực hiện nhiệm vụ tháng 10 ĐU.docx`, `BC thẩm định KH CĐS ĐU.docx`
- Thông báo / Kết luận: `TB kết luận giao ban tuần 42 ĐU.docx`, `KL Hội nghị BCH lần 9 ĐU.docx`
- Nghị quyết / Quyết định / Tờ trình: `NQ nhiệm vụ năm 2026 ĐU.docx`, `QĐ kiện toàn Tổ CĐS ĐU.docx`, `TTr xin chủ trương kinh phí ĐU.docx`

---

## IV. QUY TẮC QUẢN LÝ & TỰ ĐỘNG DỌN DẸP SCRIPT DÙNG 1 LẦN

1. **Bảo vệ Công cụ Cốt lõi (Core Engine):** Duy trì, không xoá `scripts/export_docx.py`, `scripts/doc_reader.py`, `scripts/generate_code_map.py`, `scripts/generate_project_context.py` và các công cụ quản trị RAG.
2. **Tự động xoá Script dùng 1 lần:** Mọi script tạm sinh ra để xuất một tệp cụ thể (`generate_*.py`, `append_*.py`...) **bắt buộc phải tự động xoá ngay** sau khi sinh tệp kết quả thành công và đối soát xong; không để tồn đọng trong `scripts/`.
