# PLAYBOOK KỸ THUẬT ZK FRAMEWORK & DOM TRÊN HỆ THỐNG ĐHTN (`dhtn.dcs.vn`)

*(Tài liệu kỹ thuật dùng chung cho cả 2 skill `xu-ly-van-ban-den` và `xu-ly-van-ban-di` — Đúc kết từ vận hành thực tế qua `agent-browser --cdp 9229`)*

---

## 1. Kiến trúc Giao diện & Bảng Dữ liệu ĐHTN

### 1.1. Bảng "Văn bản chờ xử lý" (13 cột chuẩn)
- **URL chính:** `https://dhtn.dcs.vn/app-view/theme/admin-ex/pages/main.zul` (Dashboard: `/app-view/view/home.html`).
- **13 cột theo thứ tự:**
  1. Checkbox chọn hàng loạt
  2. STT
  3. Thao tác (8 icon 2 hàng: *Chuyển văn bản, Xem chi tiết, Trả lại, Chuyển tiếp* / *Tạo tờ trình, Nhập ý kiến chỉ đạo, Xem luân chuyển, Chia sẻ*)
  4. Đơn vị ban hành (có ô lọc text)
  5. Số, ký hiệu (hyperlink mở modal chi tiết)
  6. Trích yếu nội dung văn bản (kèm badge `[CT]` Chủ trì / `[PH]` Phối hợp)
  7. Thể loại văn bản
  8. Độ khẩn
  9. Độ mật (luôn là Thường trên Internet)
  10. Trạng thái văn bản
  11. Thời gian nhận (`dd/mm/yyyy`)
  12. Ý kiến chuyển *(dùng chung cả đợt chuyển — không dùng để đoán vai trò cá nhân)*
  13. File văn bản (`*_dadongdau.pdf`)

### 1.2. Modal "Thông tin chi tiết văn bản" (Split-View 50/50)
- **Nửa phải:** Trình xem `PDF.js` nhúng toàn văn file đã đóng dấu.
- **Nửa trái (9 Accordion Panels với VB đến / 12 Accordion Panels với VB đi):**
  + *VB đến:* Thông tin chi tiết; File đính kèm (3 lớp: chính `*_dadongdau.pdf`, biểu mẫu `*.docx`, tài liệu liên quan); Danh sách đã gửi đi (4 tab); Danh sách người gửi đến; **`Danh sách nhiệm vụ đơn vị (X)`**; Thuộc hồ sơ; Sao gửi; Lịch sử chỉnh sửa; `Dự thảo (X)`.
  + *VB đi:* Thông tin trình ký; Danh sách ký duyệt; Cho ý kiến; Trình duyệt; Yêu cầu bổ sung; Người nhận; Đơn vị nhận; Nhóm nhận; Nhóm đơn vị liên thông; Đơn vị liên thông; Sao gửi; Lịch sử chỉnh sửa.
- **Thanh tác vụ đáy VB đến (17 nút):** Hàng trên 12 nút phụ trợ (`Đóng`, `Gán tag`, `Tạo lịch họp`, `Tạo nhiệm vụ đơn vị`, `Xem luân chuyển`, `Biểu đồ xử lý`, `Trả lại`...); Hàng dưới 5 nút chính (`✔ Hoàn thành`, `⚙ Nhập ý kiến chỉ đạo`, `📋 Tạo phiếu trình`, `📝 Tạo dự thảo`, `➤ Chuyển văn bản` màu đỏ thẫm).

### 1.3. Dropdown 7 Đơn vị trong "Theo dõi văn bản đến/đi đơn vị"
1. **Đảng uỷ Xã Công Hải** *(đơn vị chính chứa toàn bộ `-CV/ĐU`, `-KH/ĐU`, `-BC/ĐU`, `-TB/ĐU`, `-NQ/ĐU`, `-QĐ/ĐU`, `-CTr/ĐU`, `-GM/ĐU`)*
2. Văn phòng Đảng uỷ xã Công Hải *(chứa `-CV/VPĐU`, `-BC/VPĐU`... — thường là giá trị mặc định của tài khoản VPĐU)*
3. Uỷ ban Mặt trận Tổ quốc xã Công Hải
4. Đảng uỷ các cơ quan Đảng *(lưu dữ liệu cũ trước 30/9/2026)*
5. Đảng uỷ UBND xã *(lưu dữ liệu cũ trước 30/9/2026)*
6. Ban Xây dựng Đảng xã Công Hải
7. Cơ quan Uỷ ban Kiểm tra xã Công Hải

> **Lưu ý kỹ thuật so khớp chuỗi trên DOM web ĐHTN:** Text hiển thị trong dropdown và menu của phần mềm ĐHTN có thể chứa khoảng trắng không ngắt `\u00a0` và đặt dấu kiểu cũ (`u\u1ef7` thay cho `u\u1ef7`/`u\u1ef7` mới, `o\u00e0` kiểu cũ `o\u00e0`). Khi so khớp bằng JS, luôn chuẩn hoá `.replace(/\u00a0/g, ' ').normalize('NFD').replace(/[\u0300-\u036f]/g, '').toLowerCase().trim()`.

---

## 2. Quy tắc Kỹ thuật Thực chiến trên ZK Framework (`agent-browser --cdp 9229`)

1. **Cấm hardcode ID động của ZK:**
   - Các ID dạng `c56P...` thay đổi mỗi lần đổi đơn vị hoặc re-render. Luôn định vị bằng class/thuộc tính/text ổn định (`input.z-datebox-inp`, `input[placeholder="Chọn cá nhân"]`, `button` theo text `"Tìm kiếm"`, `"Xuất báo cáo"`, `"Tìm kiếm nâng cao"`).
2. **Tiết kiệm Token (Cấm `snapshot -i` toàn trang `main.zul`):**
   - `snapshot -i -c` toàn trang `main.zul` trả về ~47 KB/lần. Chỉ truy vấn đúng bảng danh sách hoặc modal đang mở; giữ khoảng nghỉ **3–6 giây** giữa các thao tác.
3. **Truyền lệnh JS qua PowerShell an toàn:**
   - Tuyệt đối không đặt `$(...)` trong ngoặc kép PowerShell và không truyền `@e...` thiếu dấu nháy đơn.
   - Khi truyền JS có tiếng Việt hoặc ký tự đặc biệt: đặt trong PowerShell `here-string` (`@' ... '@`) với mã `\uXXXX`, mã hoá Base64 và chạy `eval(atob('...'))`.
4. **Mở modal chi tiết & đóng modal `Biểu đồ xử lý`:**
   - Nếu `scripts/dhtn_scan_new.py` gặp `MODAL_TIMEOUT`, tìm `a, span` có `textContent.trim() === '<Số ký hiệu>'` để click mở và chờ ~2 giây.
   - Đóng modal `Biểu đồ xử lý`: dùng `agent-browser --cdp 9229 press Escape` (vì `.z-window-close` không ổn định).
5. **Bấm nút `Hoàn thành` an toàn:**
   - Trong DOM có nút ẩn `Hoàn thành phát hành` đứng trước nút `Hoàn thành` thật $\rightarrow$ lọc `offsetParent !== null && textContent.trim() === 'Hoàn thành'`.
   - Khi mở modal `Hoàn thành xử lý văn bản`, nếu bảng bên trong có **từ 2 luồng trở lên**, **bắt buộc tích checkbox "Chọn tất cả" ở Cột 1, hàng tiêu đề đầu tiên** trước khi nhập `Nội dung hoàn thành` vào `textarea` và bấm `Hoàn thành`.
6. **Pop-up `Chuyển văn bản` (`z-bandbox` chọn cá nhân):**
   - Ô `Ý kiến chuyển` (`textarea`) luôn có câu mặc định $\rightarrow$ **bắt buộc xoá sạch** trước khi nhập mới.
   - Mở `z-bandbox` (`input[placeholder="Chọn cá nhân"]`, `.z-bandbox-btn`). Trong popup `.z-bandbox-pp`, mỗi dòng `tr.z-listitem` có 3 checkbox: `[0] = Chủ trì`, `[1] = Phối hợp`, `[2] = Nhận để biết`.
   - **Bắt buộc click thật qua CDP** (`agent-browser --cdp 9229 click "#<checkbox_id>"`) rồi bấm nút **`Ghi lại`** ở cuối `.z-bandbox-pp` để cập nhật `Danh sách cá nhân (X)` (không dùng JS `.click()`).
7. **Combobox Đơn vị & Datebox (Phân hệ Theo dõi VB đi/đến):**
   - Chọn đơn vị qua ZK Widget API trong cùng 1 lệnh `eval`:
     ```javascript
     const w = zk.Widget.$(inputOrComboboxEl);
     w.open();
     // Tìm child khớp label sau khi bỏ \u00a0 và dấu, rồi gọi child.$n().click();
     ```
   - Đặt `Ngày tạo từ`: tìm `input.z-datebox-inp`, gọi `zk.Widget.$(inp.closest('.z-datebox')).setValue(new Date(yyyy, mm - 1, dd))` + `fireOnChange()`, sau đó bấm `Tìm kiếm`.
8. **Dropdown `Hành động` & `z-bandbox` trên Form `Dự thảo của tôi` (VB đi):**
   - Mở danh sách 5 lãnh đạo: để trống ô `---- Chọn người xử lý ----` (`z-bandbox`), gọi `bb.fire('onOpen', {open: true, value: ''})` $\rightarrow$ chờ 1 giây $\rightarrow$ `bb.open()`, đọc text qua `textContent` (không dùng `innerText`).
   - Chọn `Phê duyệt` / `Ký duyệt`: chuẩn hoá `.replace(/\u00a0/g, ' ')` khi so khớp; sau `item.click()` bắt buộc gọi kèm `w.fire('onSelect', {items: [c], reference: c})` để ZK đồng bộ máy chủ.
   - Chỉ bấm **`Chọn người ký theo luồng`** (thêm Dòng 2) **SAU KHI** Dòng 1 đã hiển thị đúng `Phê duyệt` (vì Dòng 1 sẽ khoá chỉ đọc ngay sau khi bấm).
9. **Chuyển đổi tệp Excel xuất từ ĐHTN (`.xls` BIFF8 $\rightarrow$ `.xlsx`):**
   - Tệp `Bao cao danh sach van ban.xls` có dòng tiêu đề tại **Dòng 9** gồm **11 cột** (`STT`, `ID`, `Trích yếu nội dung văn bản`, `Số ký hiệu`, `Độ mật`, `Độ khẩn`, `Sổ văn bản`, `Thể loại văn bản`, `Người ký`, `Ngày tạo`, `File văn bản`).
   - Trên Windows, chuyển sang `.xlsx` bằng Excel COM (`$wb.SaveAs($xlsx, 51)`) trước khi đọc bằng `openpyxl`.
