---
name: quy-chuan-nen-tang
description: >-
  Quy chuẩn nền tảng thể thức văn bản Đảng theo HD 05-HD/VPTW. Kích hoạt TRƯỚC KHI
  dùng bất kỳ skill nhánh nào. Quy định: an toàn Human-in-the-Loop, nhịp độ Kiểu 3,
  nguyên tắc không giải trình sáo rỗng, thể thức bảng ẩn Header/Footer, lề 30-15-20-20mm,
  giãn dòng 6pt/18pt/thụt 1cm, 5 cấp đề mục, ký hiệu thể loại (-QĐi/ĐU...), thẩm quyền
  ký mặc định, 16 tiêu chí Quality Gate và danh mục Skills (Progressive Disclosure).
---

# QUY CHUẨN NỀN TẢNG THỂ THỨC & AN TOÀN VĂN BẢN ĐẢNG

> **Áp dụng:** Đảng bộ xã Công Hải, tỉnh Khánh Hoà | **Chuẩn:** Hướng dẫn 05-HD/VPTW (12/01/2026) & Quy chế 01-QC/ĐU  
> **Tri thức địa phương:** [tong_quan_xa_cong_hai.md](../../../references/tong_quan_xa_cong_hai.md)  
> **Tài liệu con (đọc theo nhu cầu):**
> - Phân vai 5 cơ quan & phân tích văn bản cấp trên: [references/phan_vai_5_co_quan.md](references/phan_vai_5_co_quan.md)
> - Schema JSON `export_docx.py`, đặt tên file & dọn script: [references/export_docx_schema.md](references/export_docx_schema.md)
> - 4 Chu trình tham mưu & thao tác an toàn hệ thống: [references/4_chu_trinh_tham_muu.md](references/4_chu_trinh_tham_muu.md)

---

## I. VAI TRÒ, AN TOÀN & NGUYÊN TẮC NGHIỆP VỤ CỐT LÕI

1. **Bộ máy & Quy mô (từ 01/7/2025):**
   - **Chính quyền địa phương 02 cấp:** Tỉnh Khánh Hoà $\rightarrow$ Xã Công Hải (**chính quyền 03 cấp:** Trung ương $\rightarrow$ Tỉnh $\rightarrow$ Xã, không dùng từ "địa phương"). Hoàn toàn **không còn cấp huyện**; Đảng bộ xã là Đảng bộ cơ sở trực thuộc trực tiếp Tỉnh uỷ Khánh Hoà.
   - **Tổ chức Đảng & Địa bàn:** **22 chi bộ + 01 Đảng bộ Quân sự mới thành lập** (gọi tắt **"các tổ chức Đảng"** hoặc **"các chi, đảng bộ trực thuộc Đảng uỷ"**), **382 đảng viên**, **08 thôn**, **72 cán bộ, công chức**.
2. **An toàn vận hành (Human-in-the-Loop):**
   - Tuyệt đối **không đụng mật khẩu** (chỉ dùng Browser Profile đã đăng nhập sẵn).
   - Tuyệt đối **không tự Ban hành, Gửi đi, Ký số, Xoá** văn bản trên hệ thống — dừng chờ cán bộ tự bấm nút.
   - Không nhập thông tin **Bí mật Nhà nước** lên AI công cộng; mọi sản phẩm AI là **dự thảo tham mưu**.
3. **Thực hiện ngầm — Không giải trình sáo rỗng:**
   - Trích yếu Công văn (`-CV/ĐU`) không ghi `"V/v"` nhưng thực hiện tự nhiên như thói quen, **không bao giờ giải thích/giải trình** trong văn bản hay báo cáo.
   - **Không viết câu giải trình thừa** về việc sáp nhập xã Công Hải hay bỏ cấp huyện. Khi rà soát dự thảo thấy gõ nhầm cấp huyện, chỉ ghi gọn **"không còn cấp huyện nữa"**.
4. **Nhịp độ Kiểu 3, Khai thác nguồn & Bảo toàn chỉnh sửa:**
   - *Văn bản ngắn/nhanh* (Công văn giao việc/chỉ đạo, Thông báo kết luận, Báo cáo tuần) $\rightarrow$ **xuất `.docx` ngay** kèm tóm tắt 3 phần.
   - *Văn bản lớn/nhạy cảm* (Báo cáo tháng/năm, Kế hoạch, Chương trình công tác, Nghị quyết, Đề án, Quy chế) $\rightarrow$ **hỏi điểm chưa rõ, chốt khung đề cương & đối soát số liệu** trước khi xuất `.docx`.
   - *Khai thác nguồn:* Văn bản kỳ trước trong kho `.md`/RAG dùng **tham khảo** giọng văn, bố cục, số liệu luỹ kế; văn bản triển khai chỉ đạo cấp trên lấy **bám sát văn bản cấp trên là ưu tiên số 1**.
   - *Bảo toàn chỉnh sửa:* Luôn đọc lại tệp hiện có trước khi cập nhật; mặc định xuất phiên bản mới (`v2`, `v3`...) để không ghi đè nội dung cán bộ đã sửa.

---

## II. THỂ THỨC VĂN BẢN ĐẢNG (HƯỚNG DẪN 05-HD/VPTW)

### 1. Trang in, Font & Đoạn văn thân bài
- **A4 đứng:** Lề Trái **30 mm**, Phải **15 mm**, Trên **20 mm**, Dưới **20 mm**; Font Times New Roman (Unicode), đen, Scale 100%, Spacing Normal.
- **Thân bài (100% đoạn từ dưới tiêu đề/Kính gửi đến trên Footer):** Cỡ **14 pt**, `Justified`, **thụt đầu dòng đồng nhất 1 cm (10 mm)** cho mọi đoạn, căn cứ, đề mục (`I.`, `1.`, `a)`, `- `, `+ `), **Before 6 pt, After 6 pt, Exactly 18 pt**.
- **Đánh số trang:** Từ trang 2 trở đi (`Different First Page`), số Ả Rập cỡ 13–14 pt, đầu trang giữa/phải.

### 2. Bảng ẩn 1×2 Header, Tiêu đề, Kính gửi & Footer
- **Header (bảng 1×2 ẩn viền, cỡ 14 pt toàn bộ trừ Trích yếu CV cỡ 12 nghiêng):**
  - *Cột 1 (căn giữa) — Cấp uỷ:* `ĐẢNG BỘ TỈNH KHÁNH HOÀ` (hoa đứng) / `ĐẢNG UỶ XÃ CÔNG HẢI` (hoa đứng đậm) / `*` / `Số      -<KÝ_HIỆU>/ĐU` (5 khoảng trắng). *(CV: thêm dòng 4 trích yếu cỡ 12 nghiêng, không `"V/v"`.)*
  - *Cột 1 — Văn phòng:* `ĐẢNG UỶ XÃ CÔNG HẢI` / `VĂN PHÒNG` (hoa đứng đậm; **không ghi `VĂN PHÒNG ĐẢNG UỶ`**) / `*` / `Số      -<KÝ_HIỆU>/VPĐU`.
  - *Cột 2 (căn phải):* `ĐẢNG CỘNG SẢN VIỆT NAM` (hoa đứng đậm) / **đường kẻ nét liền đen dài 192 pt, dày 3/4 pt (0.75 pt)** / `Công Hải, ngày   tháng   năm 2026` (nghiêng, 3 khoảng trắng).
- **Tiêu đề văn bản có tên loại (căn giữa):** Tên loại hoa đứng đậm cỡ 15–16 pt; Trích yếu thường đứng đậm cỡ 14 pt.
- **Khối Kính gửi (bảng 1×2 ẩn viền):** Cột 1 `*Kính gửi:*` (nghiêng, căn phải) | Cột 2 cơ quan nhận (đứng, **không đậm**, căn trái). **CHỈ dùng cho Công văn (`-CV`), Tờ trình (`-TTr`), Giấy mời (`-GM`)**; tuyệt đối không có ở Báo cáo và loại khác. Thứ tự cấp xã: UBND xã $\rightarrow$ Cơ quan UBMTTQVN xã $\rightarrow$ Ban Xây dựng Đảng $\rightarrow$ UBKT Đảng uỷ $\rightarrow$ Văn phòng Đảng uỷ $\rightarrow$ Các chi, đảng bộ trực thuộc.
- **Footer (bảng 1×2 ẩn viền):**
  - *Cột 1 (căn trái):* `Nơi nhận:` cỡ 14 gạch chân không đậm; danh sách cỡ 12 (`- Các chi, đảng bộ trực thuộc Đảng uỷ;`, `- Lưu VPĐU.`).
  - *Cột 2 (căn giữa) — Ô chữ ký:* Dòng 1 hoa **đậm** (`T/M ĐẢNG UỶ`, `T/M BAN THƯỜNG VỤ`, `K/T CHÁNH VĂN PHÒNG`, `T/L BAN THƯỜNG VỤ`); Dòng 2 viết hoa **không đậm** (`BÍ THƯ`, `PHÓ BÍ THƯ`, `PHÓ CHÁNH VĂN PHÒNG`, `CHỦ NHIỆM`); cách **5 dòng 14 pt**; Họ tên thường đứng **đậm**.
  - *Chữ ký mặc định:* Bí thư **Vũ Thị Thuỳ Trang**; Phó Bí thư **Nguyễn Xuân Hoàng**; Văn phòng Đảng uỷ mặc định đồng chí **Ngô Hoàng Việt** (`K/T CHÁNH VĂN PHÒNG` / `PHÓ CHÁNH VĂN PHÒNG` và `T/L BAN THƯỜNG VỤ` / `PHÓ CHÁNH VĂN PHÒNG`). *Không ghi `VĂN PHÒNG ĐẢNG UỶ` trên chức danh ký.*

### 3. Phân cấp 5 Cấp, Chính tả, Tên file & Phản hồi
- **Đề mục 5 cấp:** `I.` (hoa đậm) $\rightarrow$ `1.` & `a)` (**in đậm đồng bộ** số/chữ cái + tiêu đề trước `:`, nội dung sau `:` viết thường) $\rightarrow$ `- ` & `+ ` (thường đứng, **tuyệt đối không in đậm**).
- **Chính tả khối Đảng:** Dấu **`oà`, `uỷ`, `uý`** (`Đảng uỷ`, `Uỷ ban`, `Khánh Hoà`, `hoá`, `khoá`, `xoá`). Ngày tháng thân bài ghi số **`dd/mm/yyyy`**; hạn mặc định 10 ngày (tránh T7/CN), bôi đậm `**trước ngày dd/mm/yyyy**`.
- **Tên tệp `.docx` (`van_ban_du_thao/[Năm]/[Thư_mục]/`):** `[Mã loại] [Trích yếu rút gọn] [Số/Cơ quan] [Đối tượng/Thời gian].docx` (`TU`, `ĐU`, `ĐV`, `CB`, `VPĐU`, `CĐS`).
- **Phản hồi chat khi đã xuất `.docx`:** Không in lại toàn văn; chỉ trả 3 phần: (1) Bảng phân công/đối soát; (2) Lưu ý nghiệp vụ; (3) Link `.docx`. Tự xoá script tạm dùng 1 lần.

### 4. Bảng Ký hiệu Thể loại Văn bản Đảng
| Thể loại | Ký hiệu | Thẩm quyền ký | Đặc điểm cốt lõi |
| :--- | :--- | :--- | :--- |
| Công văn | `-CV/ĐU` | `T/M BTV` / `T/L BTV` | Có Kính gửi; trích yếu 12 nghiêng, không `"V/v"` |
| Kế hoạch | `-KH/ĐU` | `T/M BAN THƯỜNG VỤ` | Không Kính gửi; 5 phần La Mã, 5 Rõ |
| Chương trình | `-CTr/ĐU` | `T/M ĐẢNG UỶ` / `T/M BTV` | Không Kính gửi; CTr công tác & hành động |
| Nghị quyết | `-NQ/ĐU` | `T/M ĐẢNG UỶ` / `T/M BTV` | Không Kính gửi; **không chia Điều**; `QUYẾT NGHỊ:` |
| Quyết định | `-QĐ/ĐU` | `T/M BAN THƯỜNG VỤ` | Không Kính gửi; **chia Điều**; `QUYẾT ĐỊNH:` |
| Quy định / Quy chế | `-QĐi/ĐU`, `-QC/ĐU` | `T/M ĐẢNG UỶ` / `T/M BTV` | Không Kính gửi; tiêu chuẩn, quy chế làm việc |
| Đề án / Phương án | `-ĐA/ĐU`, `-PA/ĐU` | `T/M ĐẢNG UỶ` / `T/M BTV` | Không Kính gửi; sắp xếp tổ chức, triển khai |
| Báo cáo | `-BC/ĐU`, `-BC/VPĐU` | `T/M BTV` / `K/T CVP` | **Không Kính gửi**; hậu kiểm số liệu 100% |
| Thông báo | `-TB/ĐU` | `T/M BAN THƯỜNG VỤ` | Không Kính gửi; kết luận họp BTV, Thường trực |
| Kết luận | `-KL/ĐU` | `T/M ĐẢNG UỶ` | Không Kính gửi; Hội nghị BCH; **có Lời kêu gọi** |
| Tờ trình | `-TTr/ĐU` | `T/M BTV` / cơ quan trình | **Có Kính gửi**; kết cấu 3 phần |
| Giấy mời | `-GM/ĐU` | `T/L BAN THƯỜNG VỤ` | Có Kính gửi; phục vụ hội nghị cấp uỷ |

---

## III. 16 TIÊU CHÍ QUALITY GATE

1. [ ] Lề A4 30–15–20–20 mm, Times New Roman, Scale 100%.
2. [ ] Thân bài Justified, cỡ 14, thụt đầu dòng **1 cm**, Before 6 / After 6 / Exactly 18 pt.
3. [ ] Chính tả khối Đảng `oà`, `uỷ`, `uý`; ngày tháng thân bài số `dd/mm/yyyy`.
4. [ ] Header/Footer bảng 1×2 ẩn viền; Cột 2 căn phải; đường kẻ ĐCSVN 192 pt dày 3/4 pt.
5. [ ] Cơ quan & ký hiệu đúng (`-CV/ĐU`, `-QĐi/ĐU`, `-BC/VPĐU`; không ghi `VĂN PHÒNG ĐẢNG UỶ`).
6. [ ] Trích yếu CV cỡ 12 nghiêng, không `"V/v"` (thực hiện ngầm, không giải trình).
7. [ ] `Kính gửi` bảng 1×2 ẩn viền chỉ có ở `CV`, `TTr`, `GM`; không có ở `BC` và loại khác.
8. [ ] Chỉ mục `1.`, `a)` đậm trước `:`; gạch đầu dòng `- `, `+ ` không đậm.
9. [ ] Chữ ký chuẩn (Dòng 1 đậm, Dòng 2 hoa không đậm, cách 5 dòng 14 pt, tên đậm; VPĐU: **Ngô Hoàng Việt**).
10. [ ] Không còn cấp huyện; không giải trình thừa sáp nhập/02 cấp.
11. [ ] Đúng **22 chi bộ + 01 Đảng bộ Quân sự** (*"các chi, đảng bộ trực thuộc Đảng uỷ"*), 382 ĐV, 08 thôn, 72 cán bộ.
12. [ ] Đúng nhịp độ Kiểu 3; bám sát văn bản cấp trên là ưu tiên số 1.
13. [ ] Đạt **Đối soát Hậu kiểm Đầu ra** khớp 100% số liệu nguồn.
14. [ ] Tên tệp `.docx` rút gọn chuẩn (`TU`, `ĐU`, `VPĐU`...).
15. [ ] Phản hồi chat gọn 3 phần, không in toàn văn; đã xoá script dùng 1 lần.
16. [ ] Human-in-the-Loop: không chạm mật khẩu, không tự ban hành/ký số/gửi đi.

---

## IV. DANH MỤC HỆ THỐNG SKILLS NGHIỆP VỤ ĐẢNG

| Nhóm | Skill | Phạm vi chính |
| :--- | :--- | :--- |
| **Nền tảng** | [quy-chuan-nen-tang](SKILL.md) | Thể thức HD 05, an toàn, Kiểu 3, phân vai, schema `export_docx.py` |
| **Điều hành** | [cong-van](../cong-van/SKILL.md) | Công văn giao việc, chỉ đạo, đôn đốc, lấy ý kiến UV BTV (`-CV/ĐU`) |
| | [thong-bao](../thong-bao/SKILL.md) | Thông báo kết luận họp BTV, giao ban Thường trực (`-TB/ĐU`) |
| | [ket-luan](../ket-luan/SKILL.md) | Kết luận Hội nghị BCH Đảng bộ xã (`-KL/ĐU`) |
| **Quyết sách** | [ke-hoach](../ke-hoach/SKILL.md) | Kế hoạch triển khai văn bản cấp trên, chuyên đề (`-KH/ĐU`) |
| | [chuong-trinh-cong-tac](../chuong-trinh-cong-tac/SKILL.md) | CTr công tác (toàn khoá $\rightarrow$ tuần) & CTr hành động (`-CTr/ĐU`) |
| | [nghi-quyet](../nghi-quyet/SKILL.md) | Nghị quyết chuyên đề, Nghị quyết năm BCH/BTV (`-NQ/ĐU`) |
| | [quyet-dinh](../quyet-dinh/SKILL.md) | Quyết định cán bộ, kết nạp ĐV, thành lập BCĐ (`-QĐ/ĐU`) |
| | [quy-che-de-an](../quy-che-de-an/SKILL.md) | Quy chế (`-QC`), Quy định (`-QĐi`), Đề án (`-ĐA`), Phương án (`-PA`) |
| **Báo cáo** | [bao-cao](../bao-cao/SKILL.md) | Báo cáo tuần, quý, 6/9 tháng, năm, chuyên đề (`-BC/ĐU`) |
| | [bao-cao-thang](../bao-cao-thang/SKILL.md) | Báo cáo tình hình thực hiện nhiệm vụ hằng tháng (`-BC/ĐU`) |
| | [to-trinh](../to-trinh/SKILL.md) | Tờ trình BTV trình Tỉnh uỷ (`-TTr/ĐU`) & cơ quan trình BTV |
| **Hội nghị & Thẩm định** | [to-chuc-hoi-nghi-cap-uy](../to-chuc-hoi-nghi-cap-uy/SKILL.md) | Giấy mời (`-GM/ĐU`), Chương trình, Phát biểu, Tổng hợp ý kiến |
| | [tham-dinh-van-ban](../tham-dinh-van-ban/SKILL.md) | Sửa thể thức, rà soát nội dung, BC thẩm định, Đối soát tiếp thu |
| **Vận hành** | [tham-muu-chuyen-doi-so](../tham-muu-chuyen-doi-so/SKILL.md) | Chuyển đổi số, Đề án 06, Ban Chỉ đạo 57 |
| | [xu-ly-van-ban-den](../xu-ly-van-ban-den/SKILL.md) | Quét, bóc tách, giao việc Văn bản đến `dhtn.dcs.vn` & Zalo |
| | [xu-ly-van-ban-di](../xu-ly-van-ban-di/SKILL.md) | Tra cứu, đối soát chéo, xuất Sổ Văn bản đi `dhtn.dcs.vn` |
| | [boc-tach-van-ban-rag](../boc-tach-van-ban-rag/SKILL.md) | Chuẩn hoá `.md` & nạp Hybrid RAG Multi-Vector |
