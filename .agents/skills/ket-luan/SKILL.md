---
name: ket-luan
description: >-
  Kỹ năng soạn thảo Kết luận Hội nghị Ban Chấp hành Đảng bộ xã (-KL/ĐU). Kích hoạt khi
  cán bộ yêu cầu soạn Kết luận Hội nghị BCH Đảng bộ xã định kỳ, chuyên đề hoặc đột xuất.
  Bất biến: Tên loại là KẾT LUẬN (không ghi Thông báo), ký hiệu -KL/ĐU, ký T/M ĐẢNG UỶ,
  không có khối Kính gửi, và BẮT BUỘC có Lời kêu gọi chính trị của BCH ở đoạn kết.
---

# KỸ NĂNG SOẠN THẢO KẾT LUẬN HỘI NGHỊ BAN CHẤP HÀNH (`-KL/ĐU`)

> **Skill Name:** `ket-luan` | **Kế thừa:** [quy-chuan-nen-tang](../quy-chuan-nen-tang/SKILL.md)  
> **Tri thức địa phương:** [tong_quan_xa_cong_hai.md](../../../references/tong_quan_xa_cong_hai.md)  
> **Thư mục lưu trữ đầu ra:** `van_ban_du_thao/[Năm]/Ket_luan/`  
> **Nhịp độ Kiểu 3:** Văn kiện cấp Đảng uỷ do Văn phòng trực tiếp soạn $\rightarrow$ đối soát đầy đủ nội dung biểu quyết/thảo luận tại Hội nghị và chốt ý chính với cán bộ trước khi xuất `.docx`.

---

## I. BẢN CHẤT, THẨM QUYỀN & 3 QUY TẮC BẤT BIẾN

- **Tên loại văn bản:** **`KẾT LUẬN`** (cỡ 15, in hoa, đứng, đậm, căn giữa) — **tuyệt đối không ghi "THÔNG BÁO KẾT LUẬN"**.
- **Số ký hiệu:** `Số        -KL/ĐU`.
- **Cụm tiêu đề 3 dòng + gạch phân cách (bắt buộc theo chuẩn Đảng uỷ xã Công Hải):**
  1. Dòng 1 (`ten_loai`): **`KẾT LUẬN`** (cỡ 15, in hoa, đứng, **đậm**, căn giữa).
  2. Dòng 2 (`chu_the`): `CỦA BAN CHẤP HÀNH ĐẢNG BỘ XÃ` (cỡ 14, in hoa, đứng, **KHÔNG đậm**, căn giữa).
  3. Dòng 3 (`trich_yeu`): **`tại Hội nghị lần thứ [SỐ] nhiệm kỳ 2025 - 2030`** (cỡ 14, chữ thường, đứng, **đậm**, căn giữa — **không ghi "khoá I"**, **không lặp ngày họp** ở tiêu đề).
  4. Dòng 4 (`title_separator`): **`-----`** (cỡ 14, đậm, căn giữa, ngăn cách tiêu đề với thân bài).
- **Đoạn mở đầu chuẩn:**
  - **Không ghi "khoá I"**, **không ghi câu nêu người chủ trì** (*"Đồng chí... chủ trì Hội nghị"*).
  - Mẫu chuẩn: `Ngày dd/mm/yyyy, Ban Chấp hành Đảng bộ xã Công Hải, nhiệm kỳ 2025 - 2030 tổ chức Hội nghị lần thứ [SỐ] để xem xét, cho ý kiến và thông qua [các nội dung]... Sau khi nghe Tờ trình của Ban Thường vụ Đảng uỷ và ý kiến thảo luận của các đại biểu dự Hội nghị, Ban Chấp hành Đảng bộ xã thống nhất kết luận như sau:`
- **Thẩm quyền ký:** **`T/M ĐẢNG UỶ`** (in hoa đậm) $\rightarrow$ `BÍ THƯ` (viết hoa không đậm) $\rightarrow$ cách 5 dòng 14 pt $\rightarrow$ **`Vũ Thị Thuỳ Trang`** (đậm).
- **3 quy tắc bất biến:**
  1. **Tuyệt đối không có khối `Kính gửi`:** Cơ quan nhận ghi ở `Nơi nhận:` cuối trang (dùng `Các chi, đảng bộ trực thuộc Đảng uỷ;`).
  2. **Bắt buộc có Lời kêu gọi chính trị ở đoạn kết:** Kêu gọi cán bộ, đảng viên, lực lượng vũ trang và Nhân dân xã Công Hải đoàn kết, quyết tâm hoàn thành thắng lợi mục tiêu, nhiệm vụ chính trị.
  3. **Kết cấu linh hoạt theo tính chất Hội nghị:** Mở đầu (ngày họp, nội dung) $\rightarrow$ Thân bài (chia theo các mục `1.`, `2.`, `3.`... ngắn gọn thống nhất dự thảo & giao cơ quan tiếp thu hoàn thiện trình BCH ban hành; hoặc chia `I. ĐÁNH GIÁ CHUNG` / `II. NHIỆM VỤ TRỌNG TÂM` khi là kết luận tổng hợp nhiệm vụ) $\rightarrow$ **Lời kêu gọi chính trị**. *(Tham khảo Kết luận kỳ trước trong kho `.md`/RAG; không viết câu giải trình thừa về sáp nhập hay bỏ cấp huyện.)*

---

## II. MẪU DỰ THẢO KẾT LUẬN BAN CHẤP HÀNH (`-KL/ĐU`)

```markdown
ĐẢNG BỘ TỈNH KHÁNH HOÀ                  | ĐẢNG CỘNG SẢN VIỆT NAM
ĐẢNG UỶ XÃ CÔNG HẢI (*)                 |
Số      -KL/ĐU                          | Công Hải, ngày   tháng 12 năm 2026

                                 KẾT LUẬN
                      CỦA BAN CHẤP HÀNH ĐẢNG BỘ XÃ
               tại Hội nghị lần thứ 10 nhiệm kỳ 2025 - 2030
                                  -----

    Ngày 14/12/2026, Ban Chấp hành Đảng bộ xã Công Hải, nhiệm kỳ 2025 - 2030 tổ chức Hội nghị lần thứ 10 để xem xét, cho ý kiến và thông qua các văn kiện tổng kết công tác năm 2026, phương hướng, nhiệm vụ trọng tâm năm 2027. Sau khi nghe Tờ trình của Ban Thường vụ Đảng uỷ và ý kiến thảo luận của các đại biểu dự Hội nghị, Ban Chấp hành Đảng bộ xã thống nhất kết luận như sau:

    **1. Dự thảo Báo cáo tình hình thực hiện nhiệm vụ năm 2026:** Ban Chấp hành Đảng bộ xã cơ bản thống nhất với nội dung dự thảo Báo cáo do Ban Thường vụ Đảng uỷ trình. Giao Ban Thường vụ Đảng uỷ chỉ đạo Văn phòng Đảng uỷ chủ trì, phối hợp với Uỷ ban nhân dân xã, các cơ quan tham mưu, giúp việc Đảng uỷ, Cơ quan Uỷ ban Mặt trận Tổ quốc Việt Nam xã và các tổ chức chính trị - xã hội xã tiếp thu đầy đủ các ý kiến góp ý tại Hội nghị; rà soát, cập nhật số liệu, chỉnh sửa, hoàn thiện Báo cáo, trình Ban Chấp hành Đảng bộ xã xem xét ban hành.

    **2. Dự thảo Nghị quyết về phương hướng, nhiệm vụ năm 2027:** Ban Chấp hành Đảng bộ xã thống nhất với mục tiêu, chỉ tiêu, nhiệm vụ và giải pháp nêu trong dự thảo. Giao Văn phòng Đảng uỷ chủ trì, phối hợp các cơ quan, đơn vị liên quan tiếp thu ý kiến góp ý, hoàn thiện, trình Ban Chấp hành Đảng bộ xã xem xét ban hành.

    Ban Chấp hành Đảng bộ xã kêu gọi các cấp uỷ, tổ chức đảng trực thuộc, chính quyền, Mặt trận Tổ quốc, các tổ chức chính trị - xã hội cùng toàn thể cán bộ, đảng viên, lực lượng vũ trang và Nhân dân xã Công Hải tiếp tục phát huy truyền thống đoàn kết, thống nhất ý chí và hành động, quyết tâm thực hiện thắng lợi các mục tiêu, nhiệm vụ năm 2027 và Nghị quyết Đại hội Đảng bộ xã lần thứ I, nhiệm kỳ 2025 - 2030./.

Nơi nhận:                               | T/M ĐẢNG UỶ
- Thường trực Tỉnh uỷ (để b/c);         | BÍ THƯ
- Các Ban Đảng, Văn phòng Tỉnh uỷ;      |
- Các đồng chí Đảng uỷ viên;            | (cách 5 dòng 14pt)
- HĐND, UBND, Cơ quan UBMTTQVN xã;      |
- Các cơ quan tham mưu, giúp việc ĐU;   | Vũ Thị Thuỳ Trang
- Các chi, đảng bộ trực thuộc Đảng uỷ;  |
- Lưu VPĐU.                             |
```

---

## III. MẪU JSON INPUT CHO `export_docx.py`

```json
{
  "doc_type": "KL",
  "so_hieu": "Số        -KL/ĐU",
  "dia_danh_ngay": "Công Hải, ngày   tháng 12 năm 2026",
  "ten_loai": "KẾT LUẬN",
  "chu_the": "CỦA BAN CHẤP HÀNH ĐẢNG BỘ XÃ",
  "trich_yeu": "tại Hội nghị lần thứ 10 nhiệm kỳ 2025 - 2030",
  "title_separator": true,
  "noi_dung": [
    "Ngày 14/12/2026, Ban Chấp hành Đảng bộ xã Công Hải, nhiệm kỳ 2025 - 2030 tổ chức Hội nghị lần thứ 10 để xem xét, cho ý kiến và thông qua... Sau khi nghe Tờ trình của Ban Thường vụ Đảng uỷ và ý kiến thảo luận của các đại biểu dự Hội nghị, Ban Chấp hành Đảng bộ xã thống nhất kết luận như sau:",
    "**1. Dự thảo ...:** Ban Chấp hành Đảng bộ xã thống nhất với nội dung dự thảo. Giao ... chủ trì, phối hợp ... tiếp thu các ý kiến góp ý tại Hội nghị, chỉnh sửa, hoàn thiện, trình Ban Chấp hành Đảng bộ xã xem xét ban hành.",
    "Ban Chấp hành Đảng bộ xã kêu gọi các cấp uỷ, tổ chức đảng trực thuộc, chính quyền, Mặt trận Tổ quốc, các tổ chức chính trị - xã hội cùng toàn thể cán bộ, đảng viên, lực lượng vũ trang và Nhân dân xã Công Hải tiếp tục phát huy truyền thống đoàn kết, quyết tâm thực hiện thắng lợi các mục tiêu, nhiệm vụ đề ra./."
  ],
  "noi_nhan": [
    "- Thường trực Tỉnh uỷ (để b/c);",
    "- Các Ban Đảng, Văn phòng Tỉnh uỷ;",
    "- Các đồng chí Đảng uỷ viên;",
    "- HĐND, UBND, Cơ quan UBMTTQVN xã;",
    "- Các cơ quan tham mưu, giúp việc Đảng uỷ;",
    "- Các chi, đảng bộ trực thuộc Đảng uỷ;",
    "- Lưu VPĐU."
  ],
  "tham_quyen": "T/M ĐẢNG UỶ",
  "chuc_vu": "BÍ THƯ",
  "nguoi_ky": "Vũ Thị Thuỳ Trang"
}
```

---

## IV. CHECKLIST QUALITY GATE KẾT LUẬN BCH

- [ ] Cụm tiêu đề đủ 3 dòng + gạch phân cách: **`KẾT LUẬN`** (15 hoa đậm) / `CỦA BAN CHẤP HÀNH ĐẢNG BỘ XÃ` (14 hoa không đậm) / **`tại Hội nghị lần thứ [SỐ] nhiệm kỳ 2025 - 2030`** (14 thường đậm) / **`-----`** (14 đậm); ký hiệu `-KL/ĐU`; **không có khối `Kính gửi`**.
- [ ] Đoạn mở đầu **không ghi "khoá I"**, **không ghi câu nêu người chủ trì**; khoảng cách dưới đường kẻ tiêu ngữ tách thoáng trước dòng ngày tháng.
- [ ] **Bắt buộc có Lời kêu gọi chính trị** ở đoạn kết trước `Nơi nhận:`.
- [ ] Ký `T/M ĐẢNG UỶ` / `BÍ THƯ` / `Vũ Thị Thuỳ Trang`; đúng **08 thôn** và **22 chi bộ + 01 Đảng bộ Quân sự** (`Các chi, đảng bộ trực thuộc Đảng uỷ`).
- [ ] Chuẩn HD 05 (6 pt / Exactly 18 pt / thụt 1 cm / chính tả `oà/uỷ/uý` / ngày `dd/mm/yyyy`); đặt tên file rút gọn (`KL Hội nghị BCH lần 10 ĐU.docx`) và phản hồi chat 3 phần.
