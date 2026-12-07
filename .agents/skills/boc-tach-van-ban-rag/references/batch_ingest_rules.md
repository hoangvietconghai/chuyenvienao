# QUY TẮC KHỚP NỐI 4 TẦNG EXCEL MASTER & XỬ LÝ LÔ TỪ ĐHTN

*(Tài liệu kỹ thuật bổ trợ cho skill `boc-tach-van-ban-rag`)*

---

## 1. Giải nén Cô lập Tệp `.zip` / `.rar` từ ĐHTN
- Mỗi gói `voffice_zip_*.zip` tải về từ `dhtn.dcs.vn` chứa tệp chính (`*_dadongdau.pdf`) kèm phụ lục hoặc tài liệu tham khảo.
- **Tuyệt đối không** giải nén chung tất cả `.zip` vào cùng một thư mục phẳng; bắt buộc giải nén từng gói vào thư mục con cô lập theo từng văn bản.
- Với tệp `.rar` (như Tờ trình có phụ lục đóng gói), dùng `rarfile`/`patool` bung ra thư mục tạm, tách riêng văn bản chính và phụ lục đính kèm.

## 2. Khớp nối 4 Tầng với `data/danh_muc_van_ban_di_master.xlsx`
Vì tên tệp trên đĩa không trùng cột `File văn bản` trong Excel Master, áp dụng tuần tự 4 tầng:
1. **Tầng 1 — Chuẩn hoá `(Số hiệu + Thể loại + Năm)`:** Rút `(Cơ quan, Thể loại, Số + hậu tố chữ cái, Năm)`; đổi `Ð` (`U+00D0`) $\rightarrow$ `Đ` (`U+0110`), bỏ số `0` thừa ở đầu (VD: `A32.65-ĐU-QÐ-0008-2026` $\rightarrow$ `8-QĐ/ĐU`, năm `2026`). Nếu thiếu mã loại, suy luận từ tên thư mục cha. Bắt buộc khớp kèm `Năm`.
2. **Tầng 2 — Khớp theo Trích yếu trang 1:** Dành cho file đặt tên tự do không có mã số.
3. **Tầng 3 — Tự lập hồ sơ từ PDF gốc:** Đọc trực tiếp trang đầu và trang cuối PDF với các văn bản không có dòng trong Excel Master (VD: văn bản 2025 hoặc nội bộ).
4. **Tầng 4 — Xử lý Số phụ & Trùng số:**
   - **Hậu tố chữ cái `a` (`137a-BC`, `160a-BC`, `129a-TB`...):** Định danh độc lập, không ghi đè văn bản số chính.
   - **Trùng số cùng năm** (do chuyển giao bộ máy): Bổ sung `(dd-mm)` vào tên file `.md`.
   - **Lệch pha thời gian:** Không tạo file `.md` ảo cho các số hiệu trong Excel chưa có tệp PDF trên đĩa.

## 3. Phòng ngừa 5 Lỗi Kỹ thuật Khi Bóc tách Lô
1. **Cấm tìm kiếm chuỗi con (`num in filename`):** Tuyệt đối không dùng `"19" in filename` (khớp nhầm `1981`); phải chuẩn hoá Unicode NFC và khớp chính xác tên file dòng 1 trong đúng thư mục zip của văn bản.
2. **Ghép nối đầy đủ Phụ lục cùng gói:** Mọi `Phụ lục I`, `Phụ lục II`, `Danh mục công việc` dạng `.pdf` cùng gói zip của Kế hoạch/Quyết định/Chương trình phải được nối liền sau thân bài `.md` (cộng trang vào `so_trang_goc`). Không ghép văn bản tham khảo của cơ quan khác.
3. **Phân định `ĐU` vs `BCĐ`:** Chỉ gán mã cơ quan `BCĐ` khi số hiệu thật có `/BCĐ` (như `06-KH/BCĐ`), không suy diễn từ nội dung nhắc đến "Ban Chỉ đạo".
4. **Nối dòng gãy (`unwrap_vietnamese_text`) & Chuẩn hoá khoảng trắng kép:** Chạy `re.sub(r'[ \t]{2,}', ' ', line)` trước khi lọc tiêu ngữ và loại số trang lẻ; chỉ giữ ngắt đoạn tại dấu kết câu (`.`, `:`, `?`, `!`, `;`, `./.`) hoặc đầu đề mục (`I.`, `1.`, `a)`, `- `, `Điều ...`, `Căn cứ...`).
5. **Sanitize tên file Windows:**
   ```python
   safe_title = re.sub(r'[\/\\:\*\?"<>\|\n\r]', ' ', clean_ty)
   safe_title = re.sub(r'\s+', ' ', safe_title).strip()[:60]
   ```

## 4. Mẫu YAML Frontmatter Chuẩn Tệp `.md`
```markdown
---
doc_id: "144-KH/ĐU_2026-10-13_ĐU"
so_hieu: "144-KH/ĐU"
the_loai: "KH"
co_quan_ban_hanh: "Ban Thường vụ Đảng uỷ xã Công Hải"
ngay_ban_hanh: "13/10/2026"
nguoi_ky: "Nguyễn Xuân Hoàng"
nhom_vong_doi: "THEMATIC_CASE"
ma_chuyen_de: "XD_DANG_CAN_BO"
trang_thai_hieu_luc: "CON_HIEU_LUC"
so_trang_goc: 5
so_chunks: 1
nguon_file: "A32.65-ĐU-KH-0144-2026 Rà soát dữ liệu ĐV.pdf"
---

Kế hoạch số 144-KH/ĐU ngày 13/10/2026 của Ban Thường vụ Đảng uỷ xã Công Hải về "Triển khai rà soát, làm sạch, chuẩn hoá, đối soát dữ liệu tổ chức đảng, đảng viên trong Đảng bộ xã Công Hải". Người ký: Nguyễn Xuân Hoàng.

[Nội dung toàn văn sạch + Phụ lục đính kèm]
```
