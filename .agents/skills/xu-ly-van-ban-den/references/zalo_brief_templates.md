# MẪU BẢN TIN ZALO, THƯ VIỆN BÚT PHÊ & XỬ LÝ NGOẠI LỆ (VĂN BẢN ĐẾN)

*(Tài liệu tham chiếu của skill `xu-ly-van-ban-den`)*

---

## 1. Mẫu Bản tin Morning Brief qua Zalo (Gửi Phó Chánh Văn phòng mỗi sáng)

```markdown
🇻🇳 VĂN PHÒNG ĐẢNG UỶ XÃ CÔNG HẢI - BẢN TIN ĐIỀU HÀNH TÁC NGHIỆP SÁNG [dd/mm/yyyy]
Kính gửi: Đồng chí Ngô Hoàng Việt - Phó Chánh Văn phòng Đảng uỷ

Hệ thống ĐHTN hiện ghi nhận: [X] văn bản đến chờ xử lý ([Y] quá hạn, [Z] sắp đến hạn).

🚨 1. VĂN BẢN QUÁ HẠN / SẮP ĐẾN HẠN (CẦN XỬ LÝ GẤP):
- [Số hiệu] ([Cơ quan gửi]): [Trích yếu ngắn gọn].
  + Vai trò: [Chủ trì (Luồng đỏ) / Giám sát chuyên viên [Tên] (Luồng xanh)].
  + Hạn chót: [dd/mm/yyyy] (Đã quá hạn / Còn 1 ngày).
  + Đề xuất của AI: [Đôn đốc chuyên viên / Soạn CV giao việc].

📋 2. VĂN BẢN MỚI TIẾP NHẬN CHƯA GIAO NHIỆM VỤ:
- [Số hiệu]: [Trích yếu].
  + Gợi ý phân công: Giao đ/c [Katơr Vế / Mai Thị Thuỷ / Lê Thị Bích Thuỷ], hạn [dd/mm/yyyy].
- [Số hiệu]: [Trích yếu cần UBND xã thực hiện].
  + Gợi ý hành động: AI đã soạn sẵn dự thảo CV giao việc UBND xã tại thư mục dự thảo.

Kính báo đồng chí xem xét, chỉ đạo!
```

---

## 2. Thư viện Mẫu Bút phê Chỉ đạo Thực chiến (Pop-up `Chuyển văn bản`)

*(Nhắc lại: Luôn **xoá sạch** câu mặc định "Trình đồng chí Bí thư xem xét; Văn phòng lưu, theo dõi." trước khi dán bút phê mới)*:

- **Mẫu 1 — Giao chuyên viên tham mưu CV giao Ban Xây dựng Đảng chủ trì:**
  `Tham mưu Công văn giao Ban Xây dựng Đảng tham mưu Kế hoạch quán triệt, tuyên truyền, đồng thời tham mưu văn bản triển khai thực hiện; trình lãnh đạo Văn phòng trước ngày [dd/mm/yyyy].`
- **Mẫu 2 — Giao phối hợp 2 cơ quan (Ban XDĐ quán triệt + UBND xã triển khai):**
  `Tham mưu Công văn giao Ban Xây dựng Đảng tham mưu Kế hoạch quán triệt, tuyên truyền; giao UBND xã tham mưu văn bản triển khai thực hiện; trình lãnh đạo Văn phòng trước ngày [dd/mm/yyyy].`
- **Mẫu 3 — Giao chuyên viên tham mưu trực tiếp thuộc chức năng Văn phòng Đảng uỷ:**
  `Tham mưu Văn bản triển khai thực hiện; trình lãnh đạo Văn phòng trước ngày [dd/mm/yyyy].`
- **Mẫu 4 — Văn bản thông thường từ cơ quan thuộc xã gửi đến (báo cáo, quyết định, kế hoạch, công văn của UBND, MTTQ, các Ban, chi/đảng bộ trực thuộc):**
  `Theo dõi, cập nhật.`
  *(⚠️ Ngoại lệ quan trọng: **TRỪ CÁC TỜ TRÌNH (`-TTr`) XIN Ý KIẾN/CHỦ TRƯƠNG** — với Tờ trình phải tham mưu rà soát/thẩm định, bố trí lịch họp BTV/Thường trực hoặc tham mưu văn bản trả lời).*

---

## 3. Ma trận Xử lý Tình huống Ngoại lệ

| Tình huống ngoại lệ | Nguy cơ | Biện pháp xử lý bắt buộc của Chuyên viên ảo |
| :--- | :--- | :--- |
| **Phát hiện độ Mật** (`MẬT`/`TỐI MẬT` trên trích yếu hoặc file scan) | Vi phạm Luật Bảo vệ BMNN | **Dừng đọc ngay lập tức**, không cache, không gửi Zalo, báo đồng chí xử lý thủ công trên mạng chuyên dùng. |
| **Phiên đăng nhập (Session) hết hạn** | Bị đẩy về màn hình login | Tuyệt đối không gõ mật khẩu; thông báo đồng chí đăng nhập lại trên trình duyệt rồi AI tiếp tục. |
| **File PDF scan mờ, không có lớp text** | Bỏ sót hạn/chỉ tiêu | Chuyển qua `doc_reader.py` / OCR thị giác; đối soát kỹ các mốc số liệu và ngày tháng. |
| **Văn bản kèm nhiều phụ lục/biểu mẫu** | Sót nhiệm vụ ẩn | Mở toàn bộ tệp trong Accordion `File đính kèm (X)` (cả 3 lớp: file chính, biểu mẫu `.docx`, tài liệu liên quan). |
| **Chuyên viên nộp dự thảo chậm hạn** | Trễ hạn báo cáo cấp trên | Đối chiếu `Danh sách nhiệm vụ đơn vị` / `so_nhiem_vu`, tự động đưa vào mục cảnh báo đôn đốc trước 01 ngày. |

---

## 4. Chuẩn gửi tệp đính kèm (`.xlsx` / `.docx`) qua Zalo Bot API

Khi cần gửi trực tiếp bảng Excel tổng hợp hoặc tệp dự thảo Word cho Phó Chánh Văn phòng qua Zalo Bot Platform (`bot-api.zaloplatforms.com`):
- **Endpoint bắt buộc:** `POST https://bot-api.zaloplatforms.com/bot{ZALO_API_TOKEN}/sendFile` (dạng `multipart/form-data`, **KHÔNG** dùng `sendDocument` vì Zalo Bot chỉ hỗ trợ `sendPhoto`, `sendVoice`, `sendFile`).
- **Trường form:** `data={"chat_id": ADMIN_ZALO_IDS[0], "caption": "<mô tả ngắn>"}` và `files={"file": ("<tên_file>", open(path, "rb"), "<mime_type>")}`.
- Gửi kèm 01 tin nhắn tóm tắt qua `server.services.zalo_api.send_message()` nêu rõ tổng số liệu và nhóm cần phê duyệt.
