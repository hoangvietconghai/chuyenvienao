---
name: xu-ly-van-ban-di
description: >-
  Kỹ năng chuyên sâu hướng dẫn Chuyên viên ảo thao tác trên phân hệ Văn bản đi
  của Hệ thống Thông tin Điều hành tác nghiệp các cơ quan Đảng (dhtn.dcs.vn)
  tại Đảng uỷ xã Công Hải. Bao gồm: tra cứu và xuất Sổ văn bản đi theo khoảng
  ngày (Xuất báo cáo .xls); đối soát chéo văn bản đi bằng chiến lược Từ khoá
  ngắn 3 tầng (số hiệu gốc + cụm từ khoá đặc thù + lọc ngày >= ngày nhận) để
  phát hiện văn bản đến đã có văn bản thực hiện/trả lời; đọc chi tiết trình ký,
  đơn vị nhận/liên thông và PDF đã đóng dấu; tuân thủ nghiêm ngặt Quy chế
  07-QC/TW và nguyên tắc Human-in-the-Loop.
---

# KỸ NĂNG: TRA CỨU, ĐỐI SOÁT & THEO DÕI VĂN BẢN ĐI TRÊN HỆ THỐNG ĐHTN (`dhtn.dcs.vn`)

> **Skill Name:** `xu-ly-van-ban-di`  
> **Kế thừa bắt buộc:** [quy-chuan-nen-tang](../quy-chuan-nen-tang/SKILL.md)  
> **Liên kết trực tiếp:** [xu-ly-van-ban-den](../xu-ly-van-ban-den/SKILL.md) (Bước 3.5 — Đối soát chéo trước khi giao việc)  
> **Hệ thống mục tiêu:** Hệ thống Thông tin Điều hành tác nghiệp các cơ quan Đảng (`https://dhtn.dcs.vn`)  
> **Đơn vị áp dụng:** Văn phòng Đảng uỷ xã Công Hải, tỉnh Khánh Hoà

---

## PHẦN I. MỤC TIÊU NGHIỆP VỤ & NGUYÊN TẮC AN TOÀN

### 1. Bốn bài toán nghiệp vụ cốt lõi
1. **Đối soát chéo khép hồ sơ Văn bản đến (Trọng tâm số 1):** Trên thực tế, nhiều văn bản đến dù `Danh sách nhiệm vụ đơn vị (0)` nhưng đã được các Ban/chuyên viên tham mưu **ban hành văn bản đi thực hiện hoặc trả lời** mà không gắn liên kết ngược. Đối soát `Theo dõi văn bản đi` giúp phát hiện ngay đầu ra đã có, tránh giao việc trùng hoặc soạn thảo lại.
2. **Xuất Sổ văn bản đi định kỳ / theo mốc ngày:** Kết xuất danh sách văn bản đi (`.xls`) theo khoảng ngày (ví dụ từ `01/10/2026` đến hiện tại để nối tiếp `danh_muc_van_ban_di_master.xlsx` đã có) phục vụ đối soát hàng loạt offline trong < 1 giây.
3. **Giám sát quy trình trình ký & phát hành:** Kiểm tra trạng thái văn bản đang trình ký, chờ duyệt, đã ban hành hoặc yêu cầu bổ sung thông tin.
4. **Kiểm tra phạm vi gửi nhận liên thông:** Xác minh văn bản đã gửi tới đúng các cơ quan chưa (`Đơn vị nhận văn bản`, `Đơn vị liên thông` như UBND xã, Tỉnh uỷ, Ban XDĐ...).

### 2. Nguyên tắc bất biến
- **Tuyệt đối KHÔNG** tự ý Ban hành, Ký số, Đóng dấu, Cấp số hoặc Xoá văn bản đi.
- **Ưu tiên `agent-browser --cdp 9229`** kết nối phiên Chrome đã đăng nhập sẵn (không bao giờ hỏi/lưu mật khẩu).
- **Chống quá tải & Giám sát ANM (Quy chế 07-QC/TW):**
  + Khi cần đối soát **từ 3 văn bản đến trở lên**, **BẮT BUỘC dùng Chế độ Lô (Batch)**: Vào `Theo dõi văn bản đi` bấm **`Xuất báo cáo`** 1 lần duy nhất theo khoảng ngày $\rightarrow$ đối soát cục bộ bằng Python.
  + Không bắn hàng chục lượt tìm kiếm liên tục lên web; nếu tìm trực tiếp đơn lẻ, giữ nhịp độ tự nhiên **4–7 giây/lượt**.
- **Lưu ý Selector ZK Framework:** Các ID dạng `c56P...` trong DOM của `dhtn.dcs.vn` được ZK sinh động và **thay đổi sau mỗi lần đổi đơn vị hoặc re-render**. Khi tự động hoá, **BẮT BUỘC định vị bằng nhãn/text/class ổn định** (ví dụ `input.z-datebox-inp`, `button` có text `"Tìm kiếm"`, `"Xuất báo cáo"`, `"Tìm kiếm nâng cao"`), tuyệt đối không hardcode ID động.

---

## PHẦN II. ĐẶC TẢ GIAO DIỆN PHÂN HỆ "THEO DÕI VĂN BẢN ĐI"

### 1. Đường dẫn & Bộ lọc Đơn vị (7 đơn vị)
Truy cập từ Sidebar: **`VĂN BẢN ĐI` >> `Theo dõi văn bản đi`**.
- **Combobox chọn Đơn vị** (mặc định là `Văn phòng Đảng ủy xã Công Hải` — **⚠️ CẦN LƯU Ý CHUYỂN ĐÚNG ĐƠN VỊ**):
  1. **`Đảng ủy Xã Công Hải`** *(Chứa toàn bộ văn bản Đảng uỷ ban hành: `-CV/ĐU`, `-KH/ĐU`, `-BC/ĐU`, `-TB/ĐU`, `-NQ/ĐU`, `-QĐ/ĐU`, `-CTr/ĐU`, `-GM/ĐU` — đây là đơn vị chính để đối soát văn bản đến).*
  2. `Văn phòng Đảng ủy xã Công Hải` *(Chứa văn bản riêng của Văn phòng: `-CV/VPĐU`, `-QĐ/VPĐU`, `-TTr/VPĐU`, `-BC/VPĐU`).*
  3. `Ủy ban Mặt trận tổ quốc xã Công Hải`
  4. `Đảng uỷ các cơ quan Đảng`
  5. `Đảng uỷ UBND xã`
  6. `Ban Xây dựng Đảng xã Công Hải`
  7. `Cơ quan Ủy ban Kiểm tra xã Công Hải`
  *(Lưu ý kỹ thuật: Text trong dropdown có chứa khoảng trắng không ngắt `\u00a0`, khi tìm bằng JS cần chuẩn hoá `.replace(/\u00a0/g, ' ').trim()`).*

- **Hai chế độ xem:**
  + `Văn bản đơn vị phát hành` (mặc định) & `Tình hình xử lý của cá nhân`.
  + `Hiển thị dạng cây` (lọc theo *Sổ văn bản đi*, VD: `SỔ VĂN BẢN ĐI ĐẢNG ỦY NHIỆM KỲ 2025-2030`) & `Hiển thị dạng danh sách`.

### 2. Thanh Tìm kiếm nâng cao & Xuất Excel (`Xuất báo cáo`)
Khi bấm nút **`Tìm kiếm nâng cao`**, hệ thống mở bảng lọc gồm:
- `Số, ký hiệu văn bản`
- `Sổ văn bản` (dropdown)
- `Trích yếu nội dung văn bản`
- `Thể loại văn bản` (dropdown)
- `Ngày tạo từ *` (bắt buộc, `input.z-datebox-inp`, định dạng `dd/mm/yyyy`) — `Đến ngày *` (bắt buộc)
- `Độ mật`, `Độ khẩn`
- **3 nút hành động:** `[Xuất báo cáo]`, `[Ẩn tìm kiếm nâng cao]`, `[Tìm kiếm]`.

**Cấu trúc tệp Excel xuất ra (`Bao cao danh sach van ban.xls`):**
- Định dạng: BIFF8 `.xls` (có thể chuyển sang `.xlsx` bằng Excel COM `SaveAs(..., 51)`).
- Dòng tiêu đề bảng tại **Dòng 9** gồm **11 cột**:
  `STT` | `ID` | `Trích yếu nội dung văn bản` | `Số ký hiệu` | `Độ mật` | `Độ khẩn` | `Sổ văn bản` | `Thể loại văn bản` | `Người ký` | `Ngày tạo` | `File văn bản`.

### 3. Cửa sổ Modal "Xem thông tin chi tiết" Văn bản đi
Khi click vào trích yếu văn bản đi, Modal Split-View 50/50 mở ra:
- **Nửa bên phải:** Trình xem `PDF.js` hiển thị toàn văn văn bản đã ký số, đóng dấu (`*_dadongdau.pdf`).
- **Nửa bên trái:** Hệ thống Accordion Panels gồm:
  1. `Thông tin trình ký` *(kèm lưu ý: Kiểm tra độ mật của văn bản)*
  2. `Danh sách ký duyệt (X)`
  3. `Danh sách cho ý kiến (X)`
  4. `Danh sách trình duyệt (X)`
  5. `Yêu cầu bổ sung thông tin (X)`
  6. `Danh sách người nhận văn bản (X)`
  7. `Đơn vị nhận văn bản (X)`
  8. `Nhóm nhận văn bản (X)`
  9. `Nhóm đơn vị liên thông (X)`
  10. `Đơn vị liên thông (X)`
  11. `Sao gửi văn bản (X)`
  12. `Lịch sử chỉnh sửa văn bản (X)`
- **Thanh tác vụ đáy:** `[Đóng]`, `[Chia sẻ]`, `[Biểu đồ xử lý]`.

---

## PHẦN III. QUY TRÌNH ĐỐI SOÁT VĂN BẢN ĐI BẰNG TỪ KHOÁ NGẮN (3 TẦNG)

### Bước 1: Kết xuất Sổ văn bản đi theo khoảng ngày
1. Mở `VĂN BẢN ĐI >> Theo dõi văn bản đi`.
2. Chọn đơn vị **`Đảng ủy Xã Công Hải`** (và có thể xuất thêm `Văn phòng Đảng ủy xã Công Hải` nếu cần kiểm tra các `-CV/VPĐU`, `-BC/VPĐU`).
3. Mở **`Tìm kiếm nâng cao`**, nhập `Ngày tạo từ` (ví dụ `01/10/2026`, hoặc lùi trước ngày nhận văn bản đến cũ nhất **0 ngày**) $\rightarrow$ bấm **`Tìm kiếm`**.
4. Bấm **`Xuất báo cáo`** để tải `Bao cao danh sach van ban.xls` về máy và chuyển sang `.xlsx` phục vụ đối soát cục bộ.

### Bước 2: Sinh "Từ khoá ngắn" & Đối soát 3 tầng
Vì trích yếu văn bản đi thường được người soạn viết tuỳ tiện, rút gọn hoặc đổi trật tự từ, **tuyệt đối không tìm bằng cả câu trích yếu dài**. Với mỗi văn bản đến cần kiểm tra, AI áp dụng lọc **3 tầng**:

1. **Tầng 1 — Lọc theo Thời gian hợp lệ (Chống nhiễu văn bản cũ):**
   - Chỉ đối chiếu với các văn bản đi có **`Ngày tạo >= Ngày nhận văn bản đến`** (hoặc `>= Ngày ban hành văn bản đến`).
   - *Lý do:* Loại bỏ hoàn toàn các văn bản cùng chuyên đề nhưng ban hành từ các tháng trước.
2. **Tầng 2 — Khớp theo Số hiệu văn bản gốc:**
   - Tách phần số lõi của văn bản đến (ví dụ `145-KH/TU`, `3696`, `125-KL/TW`, `41-CTr/TU`).
   - Tìm trong cột `Số ký hiệu` và `Trích yếu nội dung văn bản` của Sổ văn bản đi.
3. **Tầng 3 — Khớp theo Từ khoá ngắn đặc thù (Anchor Keywords, 2–4 từ):**
   - Loại bỏ toàn bộ từ khoá hành chính chung (*"V/v", "triển khai thực hiện", "kế hoạch", "công văn", "báo cáo", "tỉnh uỷ", "đảng uỷ", "năm 2026"*).
   - Chọn **2–3 cụm từ khoá ngắn, mang tính định danh cao** (ví dụ: `cống hiến`, `vị trí việc làm`, `học liệu số`, `nội chính`, `04 thủ tục`, `chiếu sáng Suối Giếng`, `80 năm`, `kiểm điểm`, `bí mật nhà nước`).

### Bước 3: Xác minh & Kết luận phân luồng
- Nếu phát hiện văn bản đi khớp Tầng 1 + (Tầng 2 hoặc Tầng 3):
  1. Kiểm tra cột `File văn bản` / mở PDF (nếu cần xác minh chắc chắn phần *Căn cứ* ở đầu văn bản đi có dẫn đúng văn bản đến hay không).
  2. Ghi nhận kết quả đối soát: **`Đã có VB đi [Số ký hiệu] ngày [dd/mm/yyyy]`**.
  3. Chuyển sang bước đề xuất: **Không giao việc lại**, đề xuất bấm **`[Hoàn thành]`** trên `Văn bản chờ xử lý` (hoặc giữ theo dõi kết quả nếu VB đi vừa ban hành là công văn giao UBND xã/Ban XDĐ thực hiện).

---

## PHẦN IV. KỸ THUẬT TỰ ĐỘNG HOÁ AN TOÀN TRÊN ZK (`agent-browser --cdp 9229`)

- **Nhịp thao tác người thật & Tiết kiệm Token:**
  + Giữ khoảng nghỉ tự nhiên **3–6 giây** giữa các bước thao tác (mở form, tải tệp, chọn người xử lý, chọn hành động), không bắn chuỗi lệnh dồn dập tốc độ mili-giây để tránh lộ dấu hiệu bot.
  + **Tránh chạy `snapshot -i` toàn trang `main.zul`** (~47 KB/lần rất tốn token); chỉ truy vấn đúng phần tử trong form/modal đang mở.
  + Khi chạy JS tiếng Việt hoặc có ký tự đặc biệt qua PowerShell, tránh đặt `$(...)` trong ngoặc kép hay `@e...` không ngoặc đơn; dùng `here-string` (`@' ... '@`) với `\uXXXX`, mã hoá Base64 và chạy `eval(atob('...'))`.
- **Chọn đơn vị `Đảng ủy Xã Công Hải`:** Do ZK render combobox dạng widget và popup đóng khi mất focus, ưu tiên dùng API widget ZK trong cùng 1 lệnh `eval`:
  ```javascript
  const w = zk.Widget.$(inputOrComboboxEl);
  w.open();
  w.firstChild.$n().click(); // Hoặc tìm child có getLabel() khớp sau khi replace \u00a0
  ```
- **Đặt ngày `Ngày tạo từ`:** Định vị bằng `input.z-datebox-inp` đang hiển thị ngày mặc định, gọi `zk.Widget.$(inp.closest('.z-datebox')).setValue(new Date(yyyy, mm - 1, dd))` và `fireOnChange()`, sau đó `.click()` nút `Tìm kiếm`.
- **Chuyển đổi `.xls` sang `.xlsx` trên Windows:** Dùng Excel COM (`$wb.SaveAs($xlsx, 51)`) trước khi đọc bằng `openpyxl` để tránh lỗi định dạng BIFF8.

---

## PHẦN V. QUY TRÌNH TẠO DỰ THẢO & TRÌNH KÝ TRÊN HỆ THỐNG ĐHTN

### 1. Mở biểu mẫu & Nhập liệu dự thảo
1. Truy cập **`VĂN BẢN ĐI >> Dự thảo của tôi`**, bấm nút **`+` (`Thêm mới`, `div[title*="Thêm"]`)**.
2. Tải tệp `.docx` đã xuất chuẩn HD 05-HD/VPTW lên ô **`File dự thảo *`** (`input[type="file"]` đầu tiên).
3. Nhập **`Trích yếu nội dung văn bản *`** (không có chữ `V/v` với văn bản Đảng), **`Nơi nhận`**, và chọn **`Thể loại văn bản *`** (`Công văn`, `Kế hoạch`, `Báo cáo`...).

### 2. Quy tắc chọn "Người xử lý tiếp theo" & Luồng ký 1 cấp / 2 cấp
- **Mở danh sách 5 lãnh đạo:** Bắt buộc để trống ô `---- Chọn người xử lý ----` (`z-bandbox`) và gọi `bb.fire('onOpen', {open: true, value: ''})` $\rightarrow$ chờ 1s $\rightarrow$ `bb.open()` (hoặc bấm nút kính lúp `🔍`), đọc danh sách qua `textContent` (không dùng `innerText` vì có thể trả về rỗng khi popup mới render).
- **Phân biệt 2 chức danh của đồng chí `Ngô Hoàng Việt - Phó Chánh văn phòng`:**
  + **Ký văn bản của Văn phòng Đảng uỷ (`-CV/VPĐU`, `-BC/VPĐU`...):** Chọn chức danh **`Phó Chánh văn phòng - Văn phòng Đảng ủy xã Công Hải - Đảng ủy Xã Công Hải - Tỉnh ủy Khánh Hòa`**, Hành động = **`Ký duyệt`** (luồng 1 cấp) $\rightarrow$ Bấm **`Trình ký`**.
  + **Trình duyệt văn bản của Đảng uỷ (`-CV/ĐU`, `-KH/ĐU`... do Phó Bí thư `Nguyễn Xuân Hoàng` ký):**
    1. **Dòng 1 (PHẢI hoàn tất trước khi thêm Dòng 2):** Chọn **`Ngô Hoàng Việt`** $\rightarrow$ Chức danh **`Phó Chánh văn phòng - Đảng ủy Xã Công Hải - Tỉnh ủy Khánh Hòa`** $\rightarrow$ Hành động = **`Phê duyệt`**.
       - *⚠️ Cạm bẫy kỹ thuật ZK:* Các mục trong dropdown `Hành động` chứa ký tự khoảng trắng không ngắt `\u00a0` (`"Ký\u00a0duyệt"`, `"Phê\u00a0duyệt"`), bắt buộc chuẩn hoá `.replace(/\u00a0/g, ' ')` khi so khớp; đồng thời sau khi `item.click()` phải gọi kèm `w.fire('onSelect', {items: [c], reference: c})` để ZK ghi nhận lên máy chủ.
    2. Bấm nút **`Chọn người ký theo luồng`** (chỉ bấm **sau khi** Dòng 1 đã hiển thị đúng `Phê duyệt`, vì sau khi bấm nút này Dòng 1 sẽ chuyển sang dạng chỉ đọc) để thêm **Dòng 2**.
    3. **Dòng 2:** Mở danh sách `z-bandbox` của Dòng 2, chọn **`Nguyễn Xuân Hoàng - Phó Bí thư Thường trực`** $\rightarrow$ Hành động = **`Ký duyệt`**.
    4. Bấm **`Trình ký`**.

### 3. Xử lý sửa luồng khi trình ký nhầm hành động (Chỉ thực hiện khi cán bộ cho phép)
- Nếu văn bản đã trình ký bị sai hành động (ví dụ Dòng 1 bị mặc định `Ký duyệt` thay vì `Phê duyệt`):
  1. Vào **`VĂN BẢN ĐI >> Văn bản ký duyệt >> Chờ xử lý`**, bấm icon **`Trả lại`** (`[title*=Trả]`) trên dòng văn bản $\rightarrow$ tích chọn người nhận trả lại, nhập lý do $\rightarrow$ bấm **`Trả lại`**.
  2. Chuyển sang **`VĂN BẢN ĐI >> Dự thảo của tôi`**, bấm icon **`Sửa`** (`[title=Sửa]`) trên dòng văn bản bị trả lại.
  3. Bấm icon **`Xóa`** (`[title*=X]`) để xoá các dòng luồng ký cũ và thiết lập lại từ Dòng 1 theo đúng thứ tự ở Mục 2, sau đó bấm **`Trình ký`**.
- **Lưu ý Human-in-the-Loop:**
  + Trước khi bấm **`Trình ký`**, phải tóm tắt ngắn gọn tệp dự thảo đã tải lên, trích yếu, nơi nhận và luồng ký (1 cấp hay 2 cấp) để cán bộ xác nhận rồi mới bấm.
  + Hệ thống chỉ đưa văn bản vào trạng thái `Đang xử lý` (chờ lãnh đạo tự tay bấm Phê duyệt / Ký số); AI tuyệt đối không tự ý ký số, ban hành hoặc tự ý `Trả lại` khi chưa có lệnh của cán bộ.

### 4. Pipeline End-to-End từ `export_docx.py` lên Form Dự thảo ĐHTN
Khi vừa soạn thảo xong dự thảo văn bản bằng `scripts/export_docx.py`, AI kết nối trực tiếp sang phân hệ Văn bản đi theo ánh xạ thư mục chuẩn:
1. **Xác định đường dẫn tệp `.docx` nguồn** tại `van_ban_du_thao/[Năm]/[Thư_mục]/` (`Cong_van/`, `Ke_hoach/`, `Bao_cao/`, `To_trinh/`, `Thong_bao/`, `Ket_luan/`, `Nghi_quyet/`, `Quyet_dinh/`, `Chi_thi/`, `Chuong_trinh/`).
2. **Tải tệp lên form `Dự thảo của tôi`:** Dùng `agent-browser --cdp 9229 upload "<selector_input_file>" "<đường_dẫn_tuyệt_đối_file_docx>"`, chờ 3–5 giây cho hệ thống ZK tải file hoàn tất.
3. **Điền đồng bộ các trường từ JSON đã xuất:**
   - `Trích yếu nội dung văn bản *`: lấy từ `data["trich_yeu"]` (đối với Công văn giữ nguyên trích yếu không có `"V/v"`).
   - `Nơi nhận`: tổng hợp từ `data["kinh_gui"]` (nếu là CV/TTr) và `data["noi_nhan"]`.
   - `Thể loại văn bản *`: khớp với `data["doc_type"]` (`CV` $\rightarrow$ `Công văn`, `KH` $\rightarrow$ `Kế hoạch`, `BC` $\rightarrow$ `Báo cáo`, `TTr` $\rightarrow$ `Tờ trình`, `TB` $\rightarrow$ `Thông báo`...).
4. **Thiết lập luồng ký theo `data["tham_quyen"]` & `data["chuc_vu"]`** (1 cấp nếu VPĐU ký, 2 cấp nếu trình Phó Bí thư/Bí thư) rồi **DỪNG CHỜ XÁC NHẬN** trước khi bấm `Trình ký`.

