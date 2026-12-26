# PLAYBOOK KỸ THUẬT ZK FRAMEWORK & DOM TRÊN HỆ THỐNG ĐHTN (`dhtn.dcs.vn`)

*(Tài liệu kỹ thuật dùng chung cho cả 2 skill `xu-ly-van-ban-den` và `xu-ly-van-ban-di` — Đúc kết từ vận hành thực tế qua `agent-browser --cdp 9229`)*

---

## 1. Kiến trúc Giao diện & Bảng Dữ liệu ĐHTN

### 1.1. Bảng "Văn bản chờ xử lý" (Cấu trúc DOM thực tế 24+ cột `td`)
- **URL chính:** `https://dhtn.dcs.vn/app-view/theme/admin-ex/pages/main.zul` (Dashboard: `/app-view/view/home.html`).
- **Ánh xạ chỉ số `td` thực tế trên `tr.z-listitem` (bắt đầu từ 0, dùng trực tiếp trong JS/`dhtn_scan_new.py`):**
  + `td[0]`: Checkbox chọn hàng loạt
  + `td[1]`: STT (`^\d+$`)
  + `td[2]`: Thao tác (icon Chuyển văn bản, Xem chi tiết, Trả lại, Xem luân chuyển...)
  + `td[3]`: Sổ văn bản | `td[4]`: Số đến | `td[5]`: **ID văn bản**
  + `td[6]`: **Đơn vị ban hành** | `td[7]`: Đơn vị nhận
  + `td[8]`: **Số, ký hiệu** (chứa `a.z-a` bấm mở modal chi tiết)
  + `td[9]`: **Trích yếu nội dung văn bản** (chứa `a.z-a` dự phòng)
  + `td[10]`: Ý kiến chỉ đạo | `td[11]`: Tham mưu chuyển | `td[12]`: **Thể loại văn bản**
  + `td[13]`: Độ khẩn | `td[14]`: Độ mật | `td[15]`: Người gửi | `td[16]`: **Người ký**
  + `td[18]`: Trạng thái văn bản | `td[19]`: **Ngày văn bản** (`dd/mm/yyyy`) | `td[20]`: **Thời gian nhận** (`dd/mm/yyyy`)
  + `td[22]`: Ý kiến chuyển *(dùng chung cả đợt chuyển — không dùng để đoán vai trò cá nhân)*
  + `td[23]` / `td[24]`: **File văn bản** (`*_dadongdau.pdf`)

### 1.2. Modal "Thông tin chi tiết văn bản" / "Xem thông tin chi tiết" (Split-View 50/50)
- **Nửa phải:** Trình xem `PDF.js` nhúng trực tiếp trong DOM modal (không dùng `<iframe>`) hiển thị toàn văn file đã đóng dấu.
- **Nửa trái (9 Accordion Panels với VB đến / 7–12 Accordion Panels với VB đi):**
  + *VB đến:* Thông tin chi tiết; File đính kèm (3 lớp: chính `*_dadongdau.pdf`, biểu mẫu `*.docx`, tài liệu liên quan); Danh sách đã gửi đi (4 tab); Danh sách người gửi đến; **`Danh sách nhiệm vụ đơn vị (X)`**; Thuộc hồ sơ; Sao gửi; Lịch sử chỉnh sửa; `Dự thảo (X)`.
  + *VB đi (tiêu đề modal `Xem thông tin chi tiết`):* 7 panel luôn hiển thị (`Thông tin trình ký`, `Danh sách ký duyệt`, `Danh sách cho ý kiến`, `Danh sách trình duyệt`, `Yêu cầu bổ sung thông tin`, `Sao gửi văn bản`, `Lịch sử chỉnh sửa văn bản`); 5 panel bổ sung (`Người nhận`, `Đơn vị nhận`, `Nhóm nhận`, `Nhóm đơn vị liên thông`, `Đơn vị liên thông`) chỉ hiện khi văn bản có phát hành/liên thông.
- **Thanh tác vụ đáy VB đến (17 nút):** Hàng trên 12 nút phụ trợ (`Đóng`, `Gán tag`, `Tạo lịch họp`, `Tạo nhiệm vụ đơn vị`, `Xem luân chuyển`, `Biểu đồ xử lý`, `Trả lại`...); Hàng dưới 5 nút chính (`✔ Hoàn thành`, `⚙ Nhập ý kiến chỉ đạo`, `📋 Tạo phiếu trình`, `📝 Tạo dự thảo`, `➤ Chuyển văn bản` màu đỏ thẫm).

### 1.3. Dropdown 7 Đơn vị trong "Theo dõi văn bản đến/đi đơn vị"
1. **Đảng uỷ Xã Công Hải** *(đơn vị chính chứa toàn bộ `-CV/ĐU`, `-KH/ĐU`, `-BC/ĐU`, `-TB/ĐU`, `-NQ/ĐU`, `-QĐ/ĐU`, `-CTr/ĐU`, `-GM/ĐU`)*
2. Văn phòng Đảng uỷ xã Công Hải *(chứa `-CV/VPĐU`, `-BC/VPĐU`... — thường là giá trị mặc định của tài khoản VPĐU)*
3. Uỷ ban Mặt trận Tổ quốc xã Công Hải
4. Đảng uỷ các cơ quan Đảng *(lưu dữ liệu cũ trước 30/9/2026)*
5. Đảng uỷ UBND xã *(lưu dữ liệu cũ trước 30/9/2026)*
6. Ban Xây dựng Đảng xã Công Hải
7. Cơ quan Uỷ ban Kiểm tra xã Công Hải

> **Lưu ý kỹ thuật so khớp chuỗi trên DOM web ĐHTN:** Text hiển thị trong dropdown và menu của phần mềm ĐHTN có thể chứa khoảng trắng không ngắt `\u00a0` và đặt dấu kiểu cũ (`ủy`, `òa`). Ngoài ra trong Unicode NFD, chữ **`đ`/`Đ` không tách dấu** nên **BẮT BUỘC** thay thế riêng `.replace(/[đĐ]/g, 'd')`. Công thức chuẩn hoá duy nhất:
> `.replace(/\u00a0/g, ' ').normalize('NFD').replace(/[\u0300-\u036f]/g, '').replace(/[đĐ]/g, 'd').toLowerCase().trim()`.

---

## 2. Quy tắc Kỹ thuật Thực chiến trên ZK Framework (`agent-browser --cdp 9229`)

1. **Cấm hardcode ID động của ZK:**
   - Các ID dạng `c56P...` thay đổi mỗi lần đổi đơn vị hoặc re-render. Luôn định vị bằng class/thuộc tính/text ổn định (`input.z-datebox-inp`, `input[placeholder="Chọn cá nhân"]`, `button` theo text `"Tìm kiếm"`, `"Xuất báo cáo"`, `"Tìm kiếm nâng cao"`).
2. **Tiết kiệm Token (Cấm `snapshot -i` toàn trang `main.zul`):**
   - `snapshot -i -c` toàn trang `main.zul` trả về ~47 KB/lần. Chỉ truy vấn đúng bảng danh sách hoặc modal đang mở; giữ khoảng nghỉ **3–6 giây** giữa các thao tác.
3. **Truyền lệnh JS chứa tiếng Việt qua PowerShell/Python an toàn (CẤM dùng `eval(atob(...))` thuần):**
   - Tuyệt đối không đặt `$(...)` trong ngoặc kép PowerShell và không truyền `@e...` thiếu dấu nháy đơn.
   - **Bẫy UTF-8 quan trọng:** `atob()` trong JavaScript chỉ giải mã Latin-1, sẽ làm hỏng hoàn toàn mọi chuỗi tiếng Việt UTF-8 (dẫn tới `MODAL_TIMEOUT` 100%). Khi mã hoá Base64 UTF-8, **BẮT BUỘC** giải mã bằng `TextDecoder`:
     `eval(new TextDecoder('utf-8').decode(Uint8Array.from(atob('<b64>'), c => c.charCodeAt(0))))` (hoặc viết tiếng Việt dưới dạng ASCII `\uXXXX`).
4. **Mở modal chi tiết, phân trang & đóng modal `Biểu đồ xử lý`:**
   - Nếu `scripts/dhtn_scan_new.py` gặp `MODAL_TIMEOUT`, kiểm tra lại giải mã UTF-8 và click `tr.children[8].querySelector('a.z-a') || tr.children[9].querySelector('a.z-a')`.
   - Khi chuyển trang (`.z-paging-next`), **bắt buộc polling `zk.Widget.$(paging).getActivePage()`** đến khi số trang thực sự tăng lên (không ngủ cứng rồi đọc ngay vì dễ lặp trang hoặc sót trang).
   - **Đóng modal `Thông tin chi tiết văn bản` (CHỐT CHẶN CHỐNG LỖI CHỒNG MODAL):** Nút `✕` ở góc trên bên phải (`.z-window-highlighted-close`) là thẻ `DIV` của ZK — **gọi JS `.click()` hoặc nhấn `Escape` KHÔNG đóng được modal!** **BẮT BUỘC dùng click thật qua CDP** (`agent-browser --cdp 9229 click "#<close_id>"`), **KHÔNG** dùng nút `✕ Đóng` ở góc dưới bên trái. Sau khi click, **BẮT BUỘC kiểm tra xác nhận `openModals === 0` và `.z-modal-mask === 0`** trước khi bấm mở văn bản tiếp theo (nếu chưa đóng hẳn thì dừng lại, tuyệt đối không chạy tiếp để tránh đọc nhầm modal cũ).
   - Đóng modal `Biểu đồ xử lý`: dùng `agent-browser --cdp 9229 press Escape` (vì `.z-window-close` không ổn định), sau đó kiểm tra số lượng modal đã giảm xuống trước khi đóng modal chi tiết bên dưới.
5. **Bấm nút `Hoàn thành` an toàn:**
   - Trong DOM có nút ẩn `Hoàn thành phát hành` đứng trước nút `Hoàn thành` thật $\rightarrow$ lọc `offsetParent !== null && (textContent || '').replace(/\u00a0/g, ' ').trim() === 'Hoàn thành'` (dùng `TextDecoder` hoặc `\u00e0` để không lỗi UTF-8).
   - Khi mở modal `Hoàn thành xử lý văn bản`, nếu bảng bên trong có **từ 2 luồng trở lên**, **bắt buộc tích checkbox "Chọn tất cả" ở Cột 1, hàng tiêu đề đầu tiên**; **KHÔNG cần điền lý do vào `textarea`** (để trống), rồi bấm `Hoàn thành`.
   - Sau khi bấm gửi, chờ modal đóng hẳn (`openModals === 0`) và xác nhận `pw.getTotalSize()` giảm đúng `1`.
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
8. **Form `Dự thảo của tôi` — Nút `+`, `z-bandbox` & Dropdown `Hành động` (VB đi):**
   - **Ưu tiên chạy trọn gói 1 lệnh qua `scripts/dhtn_create_draft.py`** (~20–25 giây) thay vì gọi nhiều lượt rời.
   - Nút **`+` (`Thêm mới`)** trên `Dự thảo của tôi` là `div.faToolbarButton.fa-plus.z-toolbarbutton` $\rightarrow$ **bắt buộc click thật qua CDP** (`agent-browser --cdp 9229 click "#<id>"`), gọi JS `.click()` không mở được form.
   - **Quy tắc ANM (`07-QC/TW`) chờ AI nền của ĐHTN xử lý xong sau upload (TUYỆT ĐỐI KHÔNG tương tác khi màn hình đang khoá `Đang xử lý`):** Sau khi upload `.docx`, AI của ĐHTN chạy 5–10 giây và bật lớp phủ `Đang xử lý` (`.z-apply-mask`, `.z-apply-loading`, `.z-loading`) khoá toàn bộ giao diện — người dùng bình thường không thể thao tác lúc này. **Bắt buộc đứng chờ thụ động** (chỉ đọc DOM cục bộ `wait_for_dhtn_loading_clear`, 0 request tới máy chủ) đến khi lớp phủ `Đang xử lý` biến mất hoàn toàn và ổn định 1 giây $\rightarrow$ mới kiểm tra & điền/sửa 3 ô `Trích yếu`, `Thể loại`, `Nơi nhận` (nếu AI bỏ trống hoặc trích sai) $\rightarrow$ rồi mới chọn **Luồng ký** và bấm `Trình ký` theo đúng trình tự người dùng thật.
   - **Mở & chọn `z-bandbox` người xử lý:** Để trống ô `---- Chọn người xử lý ----`, gọi `bb.fire('onOpen', {open: true, value: ''})` $\rightarrow$ chờ 1.5–2 giây $\rightarrow$ `bb.open()`, đọc text qua `textContent`. Khi chọn dòng `tr.z-listitem` trong `.z-bandbox-pp`, gọi đồng bộ `row.click()` + `lb.selectItem(itemW)` + `lb.fire('onSelect', {items: [itemW], reference: itemW})`.
   - **Bẫy ZK đổi ID động sau khi chọn `Đơn vị`:** Ngay khi chọn `Đơn vị` ở luồng ký, ZK **re-render toàn bộ dòng với ID mới** và mặc định đặt `Hành động = Ký duyệt`. **Tuyệt đối không tái sử dụng ID cũ**; luôn truy vấn động theo `placeholder` (`---- Chọn người xử lý ----`, `---- Chọn đơn vị ----`, `---- Chọn hành động ----`).
   - **Bẫy ẩn Bí thư ở Dòng 2:** Với luồng 2 cấp (trình `Ngô Hoàng Việt` phê duyệt rồi lên Bí thư `Vũ Thị Thuỳ Trang` ký duyệt), **Dòng 1 bắt buộc chọn Đơn vị `Văn phòng Đảng uỷ xã Công Hải`** (nếu chọn `Đảng uỷ Xã Công Hải`, Dòng 2 sẽ ẩn mất `Vũ Thị Thuỳ Trang`).
   - Chọn `Phê duyệt` / `Ký duyệt`: chuẩn hoá `.replace(/\u00a0/g, ' ')` + bỏ dấu khi so khớp; sau `item.click()` bắt buộc gọi kèm `w.fire('onSelect', {items: [c], reference: c})`. Chỉ bấm **`Chọn người ký theo luồng`** (thêm Dòng 2) **SAU KHI** Dòng 1 đã hiển thị đúng `Phê duyệt`.
9. **Chuyển đổi tệp Excel xuất từ ĐHTN (`.xls` BIFF8 $\rightarrow$ `.xlsx`):**
   - Tệp `Bao cao danh sach van ban.xls` có dòng tiêu đề tại **Dòng 9** gồm **11 cột** (`STT`, `ID`, `Trích yếu nội dung văn bản`, `Số ký hiệu`, `Độ mật`, `Độ khẩn`, `Sổ văn bản`, `Thể loại văn bản`, `Người ký`, `Ngày tạo`, `File văn bản`).
   - Trên Windows, chuyển sang `.xlsx` bằng Excel COM (`$wb.SaveAs($xlsx, 51)`) trước khi đọc bằng `openpyxl`.
