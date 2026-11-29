---
name: xu-ly-van-ban-den
description: >-
  Kỹ năng toàn diện hướng dẫn Chuyên viên ảo thao tác trực tiếp trên Hệ thống
  Thông tin Điều hành tác nghiệp của các cơ quan Đảng (dhtn.dcs.vn) để xử lý văn
  bản đến tại Đảng uỷ xã Công Hải. Hướng dẫn chi tiết: nhận diện URL, cấu trúc DOM
  bảng danh mục; quét 13 cột dữ liệu văn bản chờ xử lý; bóc tách tệp PDF toàn văn;
  giải mã Biểu đồ xử lý (phân định luồng ĐỎ xử lý chính vs luồng XANH LÁ phối
  hợp); kiểm tra mục "Danh sách nhiệm vụ đơn vị" trong chi tiết văn bản để xác
  định văn bản đã giao việc chưa; thao tác tự động hoá form pop-up "Chuyển văn bản"
  giao việc cho chuyên viên (Katơr Vế, Mai Thị Thuỷ, Lê Thị Bích Thuỷ, Hồ Thị
  Thuý Nhi); tự động kích hoạt soạn thảo Công văn giao việc (-CV/ĐU) gửi khối UBND/MTTQ
  xã; định dạng bản tin Zalo cảnh báo hạn xử lý hằng ngày gửi Phó Chánh Văn phòng;
  tuân thủ nghiêm ngặt nguyên tắc Human-in-the-Loop và bảo vệ an toàn dữ liệu Đảng.
---

# KỸ NĂNG: XỬ LÝ VĂN BẢN ĐẾN TRÊN HỆ THỐNG ĐIỀU HÀNH TÁC NGHIỆP CÁC CƠ QUAN ĐẢNG

> **Skill Name:** `xu-ly-van-ban-den`  
> **Kế thừa bắt buộc:** [quy-chuan-nen-tang](../quy-chuan-nen-tang/SKILL.md)  
> **Hệ thống mục tiêu:** Hệ thống Thông tin Điều hành tác nghiệp các cơ quan Đảng (`https://dhtn.dcs.vn`)  
> **Đơn vị áp dụng:** Văn phòng Đảng uỷ xã Công Hải, tỉnh Khánh Hoà  
> **Chủ tài khoản thụ hưởng:** Đồng chí Ngô Hoàng Việt - Phó Chánh Văn phòng Đảng uỷ (kiêm Quản trị viên hệ thống cấp xã)

---

## PHẦN I. CĂN CỨ PHÁP LÝ, NGUYÊN TẮC BẢO MẬT & MÔ HÌNH VẬN HÀNH

### 1. Căn cứ pháp lý nền tảng
1. **Quy chế số 07-QC/TW** ngày 31/10/2025 của Ban Bí thư về tổ chức, quản lý, sử dụng và bảo vệ hệ thống mạng máy tính của Đảng.
2. **Quy chế số 06-QC/VPTW** ngày 26/4/2025 của Văn phòng Trung ương Đảng về quản lý, sử dụng phần mềm Hệ thống thông tin điều hành tác nghiệp trong các cơ quan đảng.
3. **Hướng dẫn số 09-HD/VPTW** ngày 03/6/2026 của Văn phòng Trung ương Đảng về xử lý văn bản điện tử trên hệ thống thông tin điều hành tác nghiệp trong các cơ quan đảng.
4. **Công văn số 1980-CV/VPTW** ngày 26/11/2025 của Văn phòng Trung ương Đảng kèm Hướng dẫn khai thác sử dụng trí tuệ nhân tạo (AI) cho cán bộ, đảng viên trong các cơ quan đảng.
5. **Quy chuẩn thể thức văn bản Đảng:** Hướng dẫn số 05-HD/VPTW ngày 12/01/2026 của Văn phòng Trung ương Đảng.

### 2. Ba nguyên tắc bất biến khi AI tương tác với Hệ thống thật
- **Nguyên tắc môi trường mạng (Internet vs Intranet):** Trên môi trường Internet (`dhtn.dcs.vn`), hệ thống chỉ xử lý văn bản thông thường, hoàn toàn **KHÔNG CÓ VĂN BẢN MẬT**. Văn bản có độ mật ("Mật", "Tối mật") chỉ được hiển thị và xử lý khi người dùng truy cập từ mạng thông tin diện rộng chuyên dùng của Đảng có gắn thiết bị mã hoá của Ban Cơ yếu Chính phủ.
- **Nguyên tắc phân quyền thao tác trên ĐHTN (Chế độ B — Bán tự động có kiểm soát):**
  + **Được phép tự động bấm `[➤ Chuyển văn bản]`** khi **chắc chắn 100%** theo đúng bộ quy tắc đã duyệt (ví dụ: chuyển nội bộ cho đúng chuyên viên phụ trách mảng cố định kèm bút phê chuẩn, hoặc bấm `[Hoàn thành]` sau khi đã chuyển chuyên viên theo dõi với văn bản phối hợp/nhận để biết).
  + **Bắt buộc DỪNG LẠI (Human-in-the-Loop)** — chỉ điền sẵn form hoặc hỏi lại đồng chí khi: văn bản **không ghi hạn cụ thể**, văn bản quan trọng cần trình Bí thư/Thường trực, văn bản có độ Mật, hoặc chưa chắc chắn người/cơ quan chủ trì.
  + **Tuyệt đối không** tự ý Ban hành, Ký số, Xoá hoặc Trả lại văn bản.
- **Tuyệt đối không lưu mật khẩu:** AI hoạt động trên phiên làm việc (session) đã được cán bộ đăng nhập sẵn trên trình duyệt. Tuyệt đối không yêu cầu, không lưu trữ mã PIN, mật khẩu tài khoản hoặc thiết bị lưu khoá bí mật.
- **Ưu tiên công cụ `agent-browser --cdp 9229` (Tiết kiệm 80–90% Token):** Khi cần thao tác nhiều bước trên ĐHTN hoặc quét danh sách văn bản số lượng lớn, ưu tiên kết nối CLI `agent-browser --cdp 9229` (qua cửa sổ Chrome khởi động từ `scripts/Mo_Chrome_DHTN_AI.bat`) để đọc cấu trúc tương tác (`snapshot -i`) và chạy vòng lặp Python tuần tự siêu nhẹ thay cho Browser Subagent nặng nề.
- **Nguyên tắc Nhịp độ Thao tác Tự nhiên (Human-Paced Throttling — Chống quá tải & Giám sát ANM):** Theo Quy chế 07-QC/TW, hệ thống mạng của Đảng có giám sát lưu lượng truy cập tập trung. AI **TUYỆT ĐỐI KHÔNG** dùng công cụ bắn request hàng loạt, không chạy đa luồng song song, không thao tác quét quá nhanh. Khi cần đọc nhiều văn bản, bắt buộc chạy tuần tự **1 luồng duy nhất** với khoảng nghỉ tự nhiên từ **4–7 giây giữa mỗi văn bản** (tương đương nhịp đọc của con người), hoặc ưu tiên dùng tính năng `Xuất Excel` tích hợp sẵn của phần mềm.

### 3. Sơ đồ nhân sự & Luồng phân phối tại Văn phòng Đảng uỷ xã Công Hải
- **Đầu mối tiếp nhận ban đầu:** Đồng chí Hồ Thị Thuý Nhi (Văn thư) tiếp nhận văn bản đến điện tử, vào sổ, gắn dấu đến điện tử $\rightarrow$ Chuyển cho Chánh Văn phòng (đồng chí Nguyễn Đăng Quang) hoặc chuyển trực tiếp cho Phó Chánh Văn phòng (đồng chí Ngô Hoàng Việt).
- **Đầu mối phân phối & lãnh đạo:**
  - Đồng chí Nguyễn Đăng Quang (Chánh Văn phòng) và đồng chí Ngô Hoàng Việt (Phó Chánh Văn phòng — **trực tiếp phụ trách toàn bộ mảng Chuyển đổi số, Đề án 06, Ban Chỉ đạo 57, CNTT**, không giao cho chuyên viên khác).
  - Phân công giao việc cho các chuyên viên Văn phòng Đảng uỷ:
    + **Katơr Vế:** Theo dõi, tham mưu mảng **Xây dựng Đảng, Mặt trận đoàn thể, kiểm tra giám sát, công tác chi bộ** (đầu mối theo dõi/tham mưu giao việc cho *Ban Xây dựng Đảng, Uỷ ban MTTQ Việt Nam xã, Uỷ ban Kiểm tra Đảng uỷ xã*).
    + **Mai Thị Thuỷ:** Theo dõi, tham mưu mảng **Kinh tế - Xã hội, nội chính, phòng chống tham nhũng, lãng phí, tiêu cực** (đầu mối theo dõi/tham mưu giao việc cho *UBND xã, Uỷ ban Kiểm tra Đảng uỷ xã*).
    + **Lê Thị Bích Thuỷ:** Theo dõi, tham mưu mảng **Tài chính Đảng, kế toán**.
    + **Hồ Thị Thuý Nhi:** Văn thư cơ quan (tiếp nhận văn bản đến, vào sổ, cấp số phát hành văn bản đi, lưu trữ).
  - Phân công giao việc cho các cơ quan chuyên trách tham mưu: **Ban Xây dựng Đảng xã** (Trưởng ban: **Phạm Cao Thuận**), **Cơ quan Uỷ ban Kiểm tra Đảng uỷ xã**.
- **Đặc thù khối Chính quyền (UBND xã) và Mặt trận (MTTQ xã):** Hệ thống phần mềm ĐHTN của Đảng **không tạo nhiệm vụ trực tiếp** sang khối chính quyền và mặt trận. Do đó, đối với các chỉ đạo của cấp trên cần UBND xã hoặc Mặt trận tổ chức thực hiện, Văn phòng Đảng uỷ bắt buộc phải **ban hành Công văn giao việc (-CV/ĐU)** của Đảng uỷ xã gửi sang.

---

## PHẦN II. ĐẶC TẢ GIAO DIỆN HỆ THỐNG ĐIỀU HÀNH TÁC NGHIỆP (`dhtn.dcs.vn`)

```mermaid
flowchart TD
    Dashboard["Trang chủ (Dashboard)<br/>URL: /app-view/view/home.html"] --> ListDoc["Danh sách Văn bản chờ xử lý<br/>(Tab con: 'Văn bản chờ xử lý')"]
    ListDoc --> DetailModal["Cửa sổ Thông tin chi tiết văn bản<br/>(Modal chia làm 2 nửa)"]
    DetailModal --> FlowchartModal["Modal Biểu đồ xử lý<br/>(Luồng ĐỎ: Xử lý chính | Luồng XANH LÁ: Phối hợp)"]
    DetailModal --> TaskList["Panel 'Danh sách nhiệm vụ đơn vị (X)'<br/>((0) = Chưa giao | (>0) = Đã giao nhiệm vụ)"]
    DetailModal --> TransferPopup["Pop-up 'Chuyển văn bản'<br/>(Giao việc cho Chuyên viên / Đơn vị)"]
    DetailModal --> DirectivePopup["Pop-up 'Nhập ý kiến chỉ đạo'<br/>(Ghi bút phê Lãnh đạo)"]
```

### 1. Bảng danh sách "Văn bản chờ xử lý" (13 Cột thông tin chuẩn)
Truy cập qua URL chính: `https://dhtn.dcs.vn/app-view/theme/admin-ex/pages/main.zul` (hoặc click widget `Chờ xử lý` trên Dashboard):
- **Cột 1 (Checkbox):** Chọn một hoặc nhiều văn bản phục vụ xử lý hàng loạt.
- **Cột 2 (STT):** Số thứ tự hiển thị (phân trang 10, 20... bản ghi/trang).
- **Cột 3 (Thao tác):** Cụm 8 icon hành động nhanh monochrome phẳng xếp thành 2 hàng:
  + Hàng trên: *[Chuyển văn bản]*, *[Xem chi tiết/xử lý]*, *[Trả lại văn bản]*, *[Chuyển tiếp]*.
  + Hàng dưới: *[Tạo tờ trình]*, *[Nhập ý kiến chỉ đạo/góp ý]*, *[Xem lịch sử luân chuyển]*, *[Chia sẻ/Gán tag]*.
- **Cột 4 (Đơn vị ban hành):** Tên cơ quan gửi (Ví dụ: *UBND xã Công Hải*, *Văn phòng Tỉnh uỷ Khánh Hoà*, *Ban Tuyên giáo Tỉnh uỷ*...). Có ô lọc text trực tiếp trên đầu cột.
- **Cột 5 (Số, ký hiệu):** Số hiệu văn bản gốc (Hyperlink mở chi tiết, kèm ô lọc mã văn bản).
- **Cột 6 (Trích yếu nội dung văn bản):** Nội dung trích yếu, kèm Badge huy hiệu nổi bật: `[CT]` (Chủ trì xử lý chính) hoặc `[PH]` (Phối hợp xử lý). Có ô lọc text trực tiếp.
- **Cột 7 (Thể loại văn bản):** Quyết định, Kế hoạch, Báo cáo, Thông báo, Công văn, Tờ trình... (Kèm dropdown lọc).
- **Cột 8 (Độ khẩn):** Thường, Khẩn, Thượng khẩn, Hoả tốc (Kèm dropdown lọc).
- **Cột 9 (Độ mật):** Thường (trên môi trường Internet luôn là Thường, kèm dropdown lọc).
- **Cột 10 (Trạng thái văn bản):** Chờ xử lý (Kèm dropdown lọc).
- **Cột 11 (Thời gian nhận):** Ngày giờ nhận văn bản (dd/mm/yyyy), kèm Datepicker 📅 chọn khoảng ngày.
- **Cột 12 (Ý kiến chuyển):** Bút phê chỉ đạo luân chuyển dùng chung cho cả một đợt chuyển nhiều người nhận (Ví dụ: *"Trình TTĐU biết; VP cập nhật, lưu hồ sơ"*, *"Cập nhật, tham mưu thực hiện' Lưu HS"*). **⚠️ CẢNH BÁO NGHIỆP VỤ QUAN TRỌNG:** Khi người chuyển chọn nhiều người nhận cùng lúc (ví dụ: Bí thư nhận để biết, Chuyên viên xử lý chính, Phó CVP phối hợp) thì Cột 12 đều hiển thị giống hệt nhau ở tài khoản tất cả mọi người. Vì vậy, **TUYỆT ĐỐI KHÔNG đọc Cột 12 rồi tự suy đoán vai trò của đồng chí Ngô Hoàng Việt**, mà bắt buộc phải kiểm tra đối chiếu trong `Biểu đồ xử lý` (Bước 2).
- **Cột 13 (File văn bản):** Tên file PDF đã đóng dấu điện tử (`*_dadongdau.pdf`), kèm icon tải xuống  và link xem thêm.

### 2. Cửa sổ Modal "Thông tin chi tiết văn bản" (Kiến trúc Split-View 50/50 nâng cấp)
Hệ thống nâng cấp thiết kế chia thành 2 nửa màn hình song song:
- **Nửa bên phải (PDF.js Viewer nhúng toàn diện):**
  - Hiển thị trực tiếp toàn văn văn bản PDF có chữ ký số và con dấu đỏ. Cho phép AI/cán bộ đọc ngay văn bản mà không cần mở tab mới, hỗ trợ đầy đủ công cụ zoom, in, tải về.
- **Nửa bên trái (Thông tin & Hệ thống Accordion Panels gập/mở):**
  1. *Accordion Thông tin chi tiết:* Trích yếu, Số ký hiệu, Người ký, Ngày ban hành, Thời gian nhận, Hạn xử lý, Độ khẩn, Độ mật, Loại bản (Bản gốc/Bản sao), Mã định danh (`A32.65-...`), Thể loại, Đơn vị ban hành.
  2. *Accordion File đính kèm (Phân hoá 3 lớp dữ liệu):*
     - File đính kèm chính: File PDF scan gốc đã đóng dấu (`*_dadongdau.pdf`).
     - File biểu mẫu: File Word đính kèm sẵn mẫu dự thảo (`*.docx`).
     - Tài liệu liên quan: File Word/PDF chứa các nghị quyết, kế hoạch căn cứ (`*.docx`).
  3. *Accordion Danh sách đã gửi đi:* Gồm 4 tab con: `[Đơn vị]`, `[Cá nhân]`, `[Nhóm]`, `[Đơn vị liên thông]`.
  4. *Accordion Danh sách người gửi đến:* Thể hiện rõ ai chuyển đến vào ngày giờ nào kèm bút phê.
  5. **`Accordion Danh sách nhiệm vụ đơn vị (X)`:** **Mục cốt lõi xác định văn bản đã giao việc chưa**.
  6. *Accordion Thuộc hồ sơ:* Danh mục hồ sơ công việc lưu trữ văn bản.
  7. *Accordion Sao gửi văn bản (X).*
  8. *Accordion Lịch sử chỉnh sửa văn bản (X).*
  9. *Accordion Dự thảo (X):* **Điểm mới nâng cấp** cho phép quản lý trực tiếp các văn bản đi dự thảo được tạo ra để phản hồi văn bản đến này.
- **Thanh tác vụ cố định dưới đáy (Action Toolbar 17 nút):**
  - Hàng trên (12 nút phụ trợ & lưu trữ): `[✕ Đóng]`, `[🏷 Gán tag văn bản]`, `[⬆ Công khai văn bản]`, `[📅 Tạo lịch họp]`, `[👤+ Lưu tài liệu cá nhân]`, `[📁 Lưu/Tạo hồ sơ]`, `[📝 Ghi chú]`, `[💼 Tạo nhiệm vụ đơn vị]`, `[✉ Chia sẻ]`, `[👁 Xem luân chuyển]`, `[☊ Biểu đồ xử lý]`, `[↩ Trả lại]`.
  - Hàng dưới (5 nút nghiệp vụ trọng tâm):
    1. `[✔ Hoàn thành]` (Nút trắng viền xám).
    2. `[⚙ Nhập ý kiến chỉ đạo]` (Nút trắng viền xám).
    3. `[📋 Tạo phiếu trình]` (Nút trắng viền xám).
    4. `[📝 Tạo dự thảo]` (Nút trắng viền xám - **Nút mới nâng cấp** giúp nhảy nhanh sang soạn thảo văn bản đi trả lời).
    5. `[➤ Chuyển văn bản]` (**NÚT MÀU ĐỎ THẮM NỔI BẬT NHẤT** - Nút hành động chính).

### 3. Phân hệ "Theo dõi văn bản đến đơn vị" & Giám sát "Văn bản đến Đảng uỷ" (Tầng Quản trị Toàn diện)
Menu `VĂN BẢN ĐẾN` trên Sidebar gồm **6 mục con**: `Văn bản chờ xử lý`, `Văn bản đã xử lý`, `Văn bản bị trả lại`, `Văn bản nhận để biết`, `Tra cứu văn bản đến tôi`, và **`Theo dõi văn bản đến đơn vị`**.
- **Ý nghĩa kiến trúc (Phân biệt 2 tầng dữ liệu):**
  - *Tầng 1 (`Văn bản chờ xử lý`):* Chỉ hiển thị hộp thư cá nhân đã được chuyển tới tài khoản `Ngô Hoàng Việt`.
  - *Tầng 2 (`Theo dõi văn bản đến đơn vị`):* Là trung tâm giám sát toàn cục, cho phép đồng chí Phó Chánh Văn phòng (quyền lãnh đạo/quản trị) xem **toàn bộ văn bản đến của cả Đảng uỷ xã và các cơ quan trực thuộc**, kể cả các văn bản chưa chuyển cho cá nhân đồng chí hoặc đang xử lý ở các Ban/chuyên viên khác.
- **Dropdown Chọn Đơn vị (7 đơn vị):**
  1. **`Đảng ủy Xã Công Hải`** *(Chế độ xem **Văn bản đến Đảng uỷ** — quản lý toàn bộ Sổ văn bản đến cấp Đảng uỷ xã, VD: Sổ VB đến Đảng uỷ năm 2026, Sổ 2025, Sổ Mật 2025)*.
  2. `Văn phòng Đảng ủy xã Công Hải` *(mặc định theo đơn vị tài khoản)*.
  3. `Ủy ban Mặt trận tổ quốc xã Công Hải`.
  4. `Đảng uỷ các cơ quan Đảng`.
  5. `Đảng uỷ UBND xã`.
  6. `Ban Xây dựng Đảng xã Công Hải`.
  7. `Cơ quan Ủy ban Kiểm tra xã Công Hải`.
- **Hai chế độ Radio thống kê & điều hành:**
  1. **Radio `Thống kê văn bản đơn vị`:**
     - Hỗ trợ 2 kiểu xem: `Hiển thị dạng cây` (lọc theo từng *Sổ văn bản đến* ở cột trái) và `Hiển thị dạng danh sách` (bảng **11 cột**: *STT, Thao tác [Biểu đồ xử lý, Chuyển văn bản], Đơn vị ban hành, Số ký hiệu, Trích yếu [CT], Độ mật, Trạng thái, Ngày văn bản, Thời gian nhận, Hạn xử lý, File văn bản*).
     - Tích hợp `Tìm kiếm nâng cao` (17 tiêu chí lọc: Số ký hiệu, Ngày văn bản, Ngày đến bắt buộc, Sổ văn bản, Hạn xử lý, Thể loại, Độ khẩn, Người ký, Người chuyển, Độ mật, Loại xử lý, Trích yếu, Trạng thái công khai, Đơn vị ban hành...) kèm nút **`Xuất báo cáo`** (tải Excel).
  2. **Radio `Thống kê văn bản theo cá nhân`:**
     - Liệt kê bảng tiến độ của toàn bộ cán bộ thuộc đơn vị đang chọn (**29 cá nhân** khi chọn *Đảng ủy Xã Công Hải*; **7 cá nhân** khi chọn *Văn phòng Đảng ủy*), gồm các cột: *Tổng số văn bản, Chưa hoàn thành quá hạn, Đang xử lý, Hoàn thành quá hạn, Hoàn thành đúng hạn*.
     - Click vào dấu `+` hoặc tên từng cán bộ (ví dụ *Katơr Vế, Mai Thị Thuỷ, Lê Thị Bích Thuỷ, Hồ Thị Thuý Nhi* hoặc các lãnh đạo) sẽ mở rộng bảng con (inline sub-table) hiển thị chi tiết toàn bộ các văn bản cá nhân đó đang thụ lý kèm nút xem `Biểu đồ xử lý` và `Chuyển văn bản`.

---

## PHẦN III. QUY TRÌNH 5 BƯỚC THAO TÁC CỦA CHUYÊN VIÊN ẢO (ACTIONABLE PLAYBOOK)

Khi được kích hoạt để xử lý văn bản đến, AI Agent thực hiện tuần tự và chính xác theo 5 bước sau:

```mermaid
flowchart TD
    Step1["BƯỚC 1: Quét danh sách Văn bản chờ xử lý<br/>(Thu thập 13 cột dữ liệu, lọc quá hạn & tải PDF)"] --> Step2["BƯỚC 2: Giải mã Biểu đồ xử lý<br/>(Đường ĐỎ: Chủ trì | Đường XANH: Phối hợp)"]
    Step2 --> Step3["BƯỚC 3: Kiểm tra 'Danh sách nhiệm vụ đơn vị'<br/>((0) -> Chưa giao việc | (>0) -> Đã giao việc)"]
    Step3 --> Step4{"BƯỚC 4: Ra quyết định Phân luồng"}
    
    Step4 -->|"Giao việc Chuyên viên VP"| Step4A["Điền Pop-up 'Chuyển văn bản'<br/>(Bút phê + Deadline + Tích chọn cán bộ) -> DỪNG CHỜ DUYỆT"]
    Step4 -->|"Giao việc khối UBND / MTTQ"| Step4B["Kích hoạt Skill cong-van<br/>Soạn thảo CV giao việc (-CV/ĐU) gửi UBND"]
    Step4 -->|"Phối hợp / Theo dõi"| Step4C["Lập lịch theo dõi tiến độ chuyên viên chủ trì"]
    
    Step4A --> Step5["BƯỚC 5: Tổng hợp Morning Brief qua Zalo<br/>Gửi báo cáo ngắn gọn cho Phó Chánh Văn phòng"]
    Step4B --> Step5
    Step4C --> Step5
```

### Bước 1: Quét danh sách "Văn bản chờ xử lý" & Đọc PDF toàn văn
> **Lệnh nhanh 1 bước (Ưu tiên dùng hằng ngày):** Chạy `python scripts/dhtn_scan_new.py` (kết nối `--cdp 9229`, quét bảng `Văn bản chờ xử lý`, mở modal bằng polling động, trích `Table 0` & `nvCount`, và đọc toàn văn PDF đính kèm).

1. **Phạm vi & Tần suất:** Chỉ cần quét mục **`Văn bản chờ xử lý`** của cá nhân Phó Chánh Văn phòng (kiểm tra thường xuyên hàng giờ). Không cần quét mặc định `Theo dõi văn bản đến đơn vị` trừ khi có lệnh tra cứu đột xuất.
2. **Thu thập dữ liệu từng dòng:**
   - Đọc Số ký hiệu (Cột 5), Đơn vị ban hành (Cột 4), Trích yếu (Cột 6), Thời gian nhận (Cột 11), Ý kiến chuyển (Cột 12).
   - Kiểm tra trạng thái màu sắc: Nếu dòng chữ đỏ là `Văn bản quá hạn` (Ưu tiên P0); nếu chữ đen in đậm là `Văn bản chưa đọc`; nếu chữ xám là `Văn bản đã đọc`.
3. **Đọc PDF toàn văn (Bắt buộc với TẤT CẢ văn bản đến mới):** Tự động tải/đọc file PDF đính kèm tại Cột 13 (`File văn bản`) hoặc khung PDF.js bên phải cửa sổ chi tiết để không bỏ sót bất kỳ chỉ tiêu hay mốc hạn ẩn nào bên trong.

### Bước 2: Giải mã "Biểu đồ xử lý" (Xác định chính xác vai trò từng người nhận)
> **Nguyên tắc đối soát chéo:** Vì Cột 12 (`Ý kiến chuyển`) là chuỗi text dùng chung cho tất cả người nhận trong cùng một đợt chuyển (ví dụ cùng ghi *"Trình TTĐU biết; VP cập nhật, lưu hồ sơ"* cho cả Bí thư, Phó Bí thư và Phó CVP), AI **BẮT BUỘC** phải mở `Biểu đồ xử lý` để biết đích xác người chuyển muốn đồng chí Ngô Hoàng Việt làm gì.

1. **Thao tác:** Click icon `Biểu đồ xử lý` tại Cột 3 (hoặc click nút `Biểu đồ xử lý` tại thanh công cụ dưới đáy cửa sổ chi tiết).
2. **Kiểm tra 2 chế độ hiển thị trong Biểu đồ xử lý:**
   - **Tab `Danh sách` (Ưu tiên cao nhất để đọc chính xác):** Bấm tab `Danh sách` ở góc trên bên trái modal để xem bảng *Danh sách quá trình xử lý*. Lọc theo dòng có `Người nhận = Ngô Hoàng Việt` và đọc cột **`Loại xử lý`**:
     + Nếu là **`Xử lý chính`** (nền đỏ): Đồng chí là người chủ trì trực tiếp thực hiện phần việc giao cho Văn phòng/cá nhân.
     + Nếu là **`Phối hợp`** (nền xanh lá): Đồng chí là người phối hợp hoặc Lãnh đạo theo dõi, giám sát chuyên viên chủ trì (xem ai ở dòng `Xử lý chính` cùng đợt chuyển).
     + Nếu là **`Nhận để biết`** (nền xám tím): Chỉ đọc nắm thông tin, không phải tham mưu giải quyết.
   - **Tab `Biểu đồ` (Xem trực quan đường nối):**
     + **🔴 Đường nối MÀU ĐỎ = XỬ LÝ CHÍNH**
     + **🟢 Đường nối MÀU XANH LÁ = PHỐI HỢP**
     + **⚫ Đường nối MÀU ĐEN = NHẬN ĐỂ BIẾT**
     + Node có **biểu tượng ngôi sao vàng** là vị trí của tài khoản đang đăng nhập (`Ngô Hoàng Việt`).
3. **Đóng modal:** Bấm nút `[✕]` để quay lại màn hình chi tiết/danh sách an toàn.

### Bước 3: Kiểm tra panel "Danh sách nhiệm vụ đơn vị" trong văn bản đến
1. **Thao tác:** Trong cửa sổ *Thông tin chi tiết văn bản*, cuộn chuột ở khung bên trái xuống dưới mục *Danh sách trình duyệt* để tìm tiêu đề **`Danh sách nhiệm vụ đơn vị (X)`**.
2. **Đánh giá trạng thái:**
   - **Trường hợp (X) = 0 (`Danh sách nhiệm vụ đơn vị (0)`):**
     - Văn bản này **CHƯA ĐƯỢC GIAO NHIỆM VỤ TRÊN HỆ THỐNG**.
     - **BẮT BUỘC thực hiện tiếp Bước 3.5 (Đối soát chéo Văn bản đi)** trước khi kết luận chưa xử lý.
   - **Trường hợp (X) > 0 (`Danh sách nhiệm vụ đơn vị (>0)`):**
     - Văn bản này **ĐÃ ĐƯỢC GIAO NHIỆM VỤ THÀNH CÔNG**.
     - AI đọc 7 cột trong bảng: `Tên nhiệm vụ`, `Đơn vị chủ trì`, `Ngày bắt đầu`, `Ngày hoàn thành`, `Kết quả thực hiện`, `Trạng thái`.
     - Tự động trích xuất deadline hoàn thành để đưa vào danh mục theo dõi tiến độ.

### Bước 3.5: Đối soát chéo phân hệ "Văn bản đi" (Tránh giao việc / soạn thảo trùng)
> **Kích hoạt Skill liên kết:** [xu-ly-van-ban-di](../xu-ly-van-ban-di/SKILL.md) khi `Danh sách nhiệm vụ đơn vị (0)`.

1. **Nguyên lý:** Nhiều văn bản đến dù chưa tạo nhiệm vụ trên ĐHTN nhưng thực tế đã được tham mưu ban hành văn bản đi thực hiện hoặc trả lời (`-CV/ĐU`, `-KH/ĐU`, `-BC/ĐU`...).
2. **Phương pháp đối soát nhanh (Batch Export + Từ khoá ngắn 3 tầng):**
   - Vào `VĂN BẢN ĐI >> Theo dõi văn bản đi` $\rightarrow$ chọn đơn vị **`Đảng ủy Xã Công Hải`** $\rightarrow$ mở `Tìm kiếm nâng cao`, đặt `Ngày tạo từ` (ví dụ `01/10/2026` đến hiện tại) $\rightarrow$ bấm **`Xuất báo cáo`** (`.xls`) để đối soát hàng loạt offline.
   - Lọc theo 3 tầng: **(1)** `Ngày tạo VB đi >= Ngày nhận VB đến`; **(2)** Khớp số hiệu văn bản gốc; **(3)** Khớp **2–3 từ khoá ngắn đặc thù** (2–4 từ, bỏ từ chung chung vì trích yếu VB đi thường viết tuỳ tiện).
3. **Ra quyết định:**
   - **Nếu đã có văn bản đi ban hành đúng căn cứ:** Không giao việc lại, không soạn dự thảo trùng; ghi nhận `[Số hiệu VB đi] ngày [dd/mm/yyyy]` và đề xuất bấm **`[Hoàn thành]`** (hoặc chuyển chuyên viên theo dõi nếu VB đi vừa ban hành là công văn giao UBND xã/Ban XDĐ).
   - **Nếu chưa có văn bản đi:** Chuyển sang **Bước 4** để phân luồng giao việc.

### Bước 4: Quy tắc Phân loại, Giao việc & Thao tác Pop-up "Chuyển văn bản"
Áp dụng thống nhất **Bộ Quy tắc Nghiệp vụ Chuẩn** của Văn phòng Đảng uỷ xã Công Hải:

1. **Phân loại theo luồng gửi & loại văn bản:**
   - **Văn thư `Hồ Thị Thuý Nhi` chuyển thẳng (khi đ/c `Nguyễn Đăng Quang` đi vắng):** Trình **Bí thư Đảng uỷ xem để biết** và **giao việc thẳng cho chuyên viên VPĐU** phụ trách mảng tương ứng.
   - **Văn bản đã có ý kiến chuyển của Chánh VP `Nguyễn Đăng Quang`:** Chuyển tiếp cho chuyên viên VPĐU tham mưu/theo dõi; với việc khó/quan trọng thì Phó Chánh VP **trực tiếp soạn thảo văn bản tham mưu** (`-CV/ĐU`, `-KH/ĐU`, `-BC/ĐU`).
   - **Văn bản của Đảng uỷ ban hành (`-CV/ĐU`, `-KH/ĐU`, `-TB/ĐU`, `-BC/ĐU`...) chuyển vào hàng chờ:** **KHÔNG cần đối soát lại `Theo dõi văn bản đi`**. Đọc kỹ nội dung xem có chỉ đạo xây dựng văn bản mới hoặc có thời hạn báo cáo/thực hiện không: nếu có $\rightarrow$ **bắt buộc ghi vào `so_nhiem_vu`** để theo dõi và nhắc nhở đến hạn (kể cả khi Chánh VP đã giao chuyên viên như Katơr Vế, Phó CVP vẫn phải theo dõi qua sổ nhiệm vụ); nếu không có hạn/chỉ đạo mới $\rightarrow$ bấm **`[Hoàn thành]`**.
   - **Văn bản mảng Chuyển đổi số (CĐS, Đề án 06, BCĐ 57):** Do chính đồng chí Ngô Hoàng Việt trực tiếp phụ trách (không giao chuyên viên khác). Khi gặp văn bản CĐS cần xử lý, AI tự động đọc PDF toàn văn, phân tích chi tiết nhiệm vụ và **hỏi lại đồng chí cần làm gì**.
   - **Văn bản Phối hợp / Nhận để biết (luồng xanh lá):** Nếu có liên quan thì chuyển chuyên viên theo dõi và bấm **Hoàn thành**.
   - **Chuyển đích danh lãnh đạo Ban XDĐ:** Với văn bản cần Ban XDĐ chủ trì/phối hợp (như công văn Tỉnh uỷ giao mảng tuyên giáo/tổ chức), có thể bấm `Chuyển văn bản` $\rightarrow$ `Danh sách cá nhân` $\rightarrow$ chọn **Chủ trì: `Phạm Cao Thuận`** (Trưởng Ban Xây dựng Đảng).
   - **Phân định cấp độ xử lý:**
     + *Công văn chỉ đạo chung chung, không chuyên môn sâu* (ứng phó mưa bão, tăng cường giải ngân vốn đầu tư công, cải cách hành chính...) $\rightarrow$ **giao chuyên viên xử lý luôn**.
     + *Kế hoạch, Nghị quyết, Chỉ thị... quy mô lớn, chuyên môn sâu* $\rightarrow$ **tham mưu văn bản giao phòng/cơ quan chuyên môn**; nếu có nhiều đầu việc liên quan cả khối Đảng & Chính quyền thì **tách thành từng nhiệm vụ riêng cho từng cơ quan chủ trì** (`UBND xã` chủ trì mảng chính quyền; `Ban XDĐ` / `UBKT` / `MTTQ` chủ trì mảng Đảng/đoàn thể).

2. **Quy tắc Thời hạn (Deadline) & Sổ nhiệm vụ (`so_nhiem_vu`):**
   - **Hạn nội bộ:** Đặt sớm hơn hạn cấp trên **2 đến 3 ngày** để kịp tổng hợp, trình ký.
   - **Văn bản không ghi hạn cụ thể:** **Hỏi lại đồng chí Phó CVP** theo từng công việc cụ thể, tuyệt đối không tự suy đoán hạn.
   - **Chức năng "Giao nhiệm vụ" trên ĐHTN:** Chỉ dùng để tạo mục trong *Danh sách nhiệm vụ đơn vị* đối với những việc **có hạn báo cáo cụ thể hoặc cần đôn đốc tiến độ** (dùng để theo dõi các cá nhân/đơn vị khối Đảng).
   - **Sổ nhiệm vụ (`so_nhiem_vu`):** Độc lập với ĐHTN, chỉ dùng để theo dõi tiến độ **các công việc lớn của UBND xã**; chỉ đánh dấu `Hoàn thành` khi UBND xã nộp xong báo cáo/sản phẩm cuối cùng. Lịch nhắc việc tự động qua Zalo (sáng `07h30–08h00`, chiều `16h30`) gửi cho đồng chí Phó CVP + chuyên viên VPĐU; tự động sinh lịch nhắc định kỳ (Báo cáo tuần thứ Sáu, BCĐ 57 ngày 23–25).

3. **Thao tác điền Pop-up "Chuyển văn bản":**
   - **Mở Pop-up:** Click nút đỏ `[➤ Chuyển văn bản]` ở góc dưới cùng bên phải cửa sổ chi tiết.
   - **⚠️ QUY TẮC BẮT BUỘC — Xoá mẫu ý kiến có sẵn trước khi nhập:** Khi mở Pop-up `Chuyển văn bản`, ô `Ý kiến chuyển` luôn được tài khoản của đồng chí Phó CVP điền sẵn câu mẫu: *"Trình đồng chí Bí thư xem xét; Văn phòng lưu, theo dõi."* Khi AI xử lý văn bản, **BẮT BUỘC phải xoá sạch hoàn toàn câu mẫu này (`Ctrl+A` $\rightarrow$ `Delete` hoặc `clear()`) trước khi nhập bút phê mới**, tuyệt đối không để sót lại hoặc nối tiếp vào câu mẫu cũ.
   - **Ô `Ý kiến chuyển (2000)` (Mẫu chuẩn):**
     `"Giao đ/c [Tên] tham mưu văn bản giao UBND/cơ quan liên quan triển khai thực hiện, hoàn thành trước ngày [dd/mm/yyyy]."` (hoặc điều chỉnh ngắn gọn theo tính chất từng việc).
   - **Ô `Hạn xử lý`:** Chọn ngày hạn nội bộ (sớm hơn hạn cấp trên 2–3 ngày).
   - **Mục `Danh sách cá nhân`:** Chọn đúng chuyên viên theo mảng cố định (`Katơr Vế`, `Mai Thị Thuỷ`, `Lê Thị Bích Thuỷ`, `Hồ Thị Thuý Nhi`).
   - **Tùy chọn `☑️ Gửi tin nhắn thông báo`:** Luôn giữ tích chọn.
   - **Xác nhận:** Nếu thuộc trường hợp chắc chắn 100% theo quy tắc trên thì có thể bấm `[Chuyển văn bản]`; nếu chưa chắc chắn hoặc thiếu hạn cụ thể thì **DỪNG LẠI** để đồng chí kiểm tra và bấm tay.

### Bước 5: Kích hoạt chuyển giao sang Skill Soạn thảo Công văn giao việc (`-CV/ĐU`)
> **Nguyên tắc bất biến (1 Văn bản đến $\rightarrow$ 1 Công văn giao việc duy nhất):** Một văn bản chỉ đạo của cấp trên (Tỉnh uỷ, các Ban Đảng tỉnh...) khi cần cụ thể hoá bằng văn bản giao việc thì chỉ sinh ra **DUY NHẤT 01 Công văn giao việc (`-CV/ĐU`)** của Thường trực/Ban Thường vụ Đảng uỷ, tuyệt đối không tách lẻ thành nhiều công văn riêng rẽ cho từng cơ quan.

1. **Nhận diện nhu cầu ban hành văn bản giao việc:**
   - Khi văn bản cấp trên có yêu cầu địa phương tổ chức quán triệt, tuyên truyền hoặc triển khai thực hiện (đặc biệt là khi giao cho khối chính quyền UBND xã/MTTQ xã vì hệ thống ĐHTN không tạo nhiệm vụ trực tiếp sang được).
2. **Đóng gói ngữ cảnh bàn giao sang Skill `cong-van`:**
   - Trích xuất căn cứ pháp lý (Số hiệu, ngày ban hành, cơ quan ban hành, trích yếu).
   - Chia các gạch đầu dòng giao rõ nhiệm vụ và hạn trình cho từng cơ quan ngay trong cùng một công văn (học theo mẫu thực tế đã ban hành của Đảng uỷ xã: `786-CV/ĐU`, `791-CV/ĐU`, `794-CV/ĐU`).
3. **Sinh tệp dự thảo:**
   - Gọi skill **`cong-van`** để xuất tệp Word lưu tại `van_ban_du_thao/2026/Cong_van/CV giao viec [Trich yeu rut gon].docx` đúng chuẩn thể thức Hướng dẫn số 05-HD/VPTW.

### Bước 6: Giám sát & Điều phối Toàn Đảng uỷ qua "Theo dõi văn bản đến đơn vị"
Khi đồng chí Phó Chánh Văn phòng cần **tra cứu văn bản toàn Đảng uỷ** (những văn bản không chuyển trực tiếp cho cá nhân đồng chí) hoặc **kiểm tra, đôn đốc tiến độ của chuyên viên/các Ban**:
1. **Truy cập Tầng 2:** Mở Menu Sidebar `Văn bản đến >> Theo dõi văn bản đến đơn vị`.
2. **Chọn phạm vi đơn vị:**
   - Chọn **`Đảng ủy Xã Công Hải`** tại dropdown để xem toàn bộ **Văn bản đến Đảng uỷ** (hoặc chọn `Văn phòng Đảng ủy xã Công Hải` / `Ban Xây dựng Đảng` / `Cơ quan UBKT`...).
3. **Hai tác vụ giám sát cốt lõi:**
   - *Kiểm tra theo Sổ văn bản & Tra cứu toàn cục:* Bật `Thống kê văn bản đơn vị` + `Hiển thị dạng cây` để lọc theo `SỔ VĂN BẢN ĐẾN ĐẢNG ỦY NĂM 2026`, dùng `Tìm kiếm nâng cao` tìm theo số hiệu/trích yếu/trạng thái hoặc bấm `Xuất báo cáo` ra Excel.
   - *Giám sát quá hạn theo từng cán bộ/chuyên viên:* Chuyển sang radio `Thống kê văn bản theo cá nhân`, lọc các dòng có cột `Chưa hoàn thành quá hạn > 0` hoặc bấm `+` vào tên chuyên viên (*Katơr Vế, Mai Thị Thuỷ, Lê Thị Bích Thuỷ, Hồ Thị Thuý Nhi*) để kiểm tra văn bản đang kẹt. Nếu cần điều phối lại, sử dụng icon `Biểu đồ xử lý` / `Chuyển văn bản` trên dòng (vẫn tuân thủ Human-in-the-Loop, dừng chờ đồng chí xác nhận).

---

## PHẦN IV. MẪU BẢN TIN ZALO NHẮC VIỆC & MẪU BÚT PHÊ CHỈ ĐẠO CHUẨN

### 1. Template Bản tin Morning Brief qua Zalo (Gửi Phó CVP mỗi sáng)
```markdown
🇻🇳 VĂN PHÒNG ĐẢNG UỶ XÃ CÔNG HẢI - BẢN TIN ĐIỀU HÀNH TÁC NGHIỆP SÁNG [dd/mm/yyyy]
Kính gửi: Đồng chí Ngô Hoàng Việt - Phó Chánh Văn phòng Đảng uỷ

Hệ thống ĐHTN hiện ghi nhận: [X] văn bản đến chờ xử lý ([Y] quá hạn, [Z] sắp đến hạn).

🚨 1. VĂN BẢN QUÁ HẠN / SẮP ĐẾN HẠN (CẦN XỬ LÝ GẤP):
- [Số hiệu] ([Cơ quan gửi]): [Trích yếu ngắn gọn].
  + Vai trò: [Chủ trì (Luồng đỏ) / Giám sát chuyên viên [Tên] (Luồng xanh)].
  + Hạn chót: [dd/mm/yyyy] (Đã quá hạn / Còn 1 ngày).
  + Đề xuất của AI: [Gợi ý hành động: Đôn đốc chuyên viên / Soạn CV giao việc].

📋 2. VĂN BẢN MỚI TIẾP NHẬN CHƯA GIAO NHIỆM VỤ:
- [Số hiệu]: [Trích yếu].
  + Gợi ý phân công: Giao đ/c [Katơr Vế / Mai Thuỷ / Bích Thuỷ], hạn [dd/mm/yyyy].
- [Số hiệu]: [Trích yếu cần UBND xã thực hiện].
  + Gợi ý hành động: AI đã soạn sẵn dự thảo CV giao việc UBND xã tại thư mục dự thảo.

Kính báo đồng chí xem xét, chỉ đạo!
```

### 2. Thư viện Mẫu Bút phê Chỉ đạo thực chiến trong Pop-up "Chuyển văn bản"
*(Các mẫu tham khảo sát với thực tế điều hành tại Văn phòng Đảng uỷ xã Công Hải, AI vận dụng linh hoạt theo nội dung từng văn bản đến)*:

- **Mẫu 1 (Giao Ban Xây dựng Đảng chủ trì toàn bộ khi thuộc chức năng Ban XDĐ):**
  `Tham mưu Công văn giao Ban Xây dựng Đảng tham mưu Kế hoạch quán triệt, tuyên truyền, đồng thời tham mưu văn bản triển khai thực hiện; trình lãnh đạo Văn phòng trước ngày [dd/mm/yyyy].`
- **Mẫu 2 (Giao phối hợp 2 cơ quan: Ban Xây dựng Đảng quán triệt + UBND xã triển khai):**
  `Tham mưu Công văn giao Ban Xây dựng Đảng tham mưu Kế hoạch quán triệt, tuyên truyền; giao UBND xã tham mưu văn bản triển khai thực hiện; trình lãnh đạo Văn phòng trước ngày [dd/mm/yyyy].`
- **Mẫu 3 (Khi thuộc chức năng trực tiếp của Văn phòng Đảng uỷ):**
  `Tham mưu Văn bản triển khai thực hiện; trình lãnh đạo Văn phòng trước ngày [dd/mm/yyyy].`
- **Mẫu 4 (Đối với văn bản từ các cơ quan thuộc xã gửi đến - UBND xã, MTTQ, các Ban, Chi bộ...):**
  `Theo dõi, cập nhật.`
  *(⚠️ Lưu ý quan trọng: Quy tắc này áp dụng cho báo cáo, quyết định, kế hoạch, công văn thông thường từ các cơ quan thuộc xã; **TRỪ CÁC TỜ TRÌNH (-TTr) CỦA CÁC CƠ QUAN TRÌNH XIN Ý KIẾN/CHỦ TRƯƠNG** — đối với Tờ trình thì phải tham mưu thẩm định, bố trí lịch họp BTV/Thường trực cho ý kiến hoặc tham mưu văn bản trả lời).*

---

## PHẦN V. MA TRẬN XỬ LÝ NGOẠI LỆ & BẢO ĐẢM AN TOÀN HỆ THỐNG

| Tình huống ngoại lệ | Nguy cơ | Biện pháp xử lý của Chuyên viên ảo |
| :--- | :--- | :--- |
| **Văn bản đến có độ Mật** (dù chạy trên mạng Internet) | Vi phạm Luật Bảo vệ BMNN | Nếu phát hiện từ khoá MẬT/TỐI MẬT trên trích yếu hoặc ảnh scan, **dừng đọc ngay lập tức**, không cache, không gửi Zalo, báo đồng chí xử lý thủ công. |
| **Phiên làm việc (Session) hết hạn** | Bị đẩy về màn hình đăng nhập | Không tự ý gõ mật khẩu; thông báo đồng chí đăng nhập lại trên tab ẩn danh rồi AI tiếp tục. |
| **Tệp PDF là bản scan chất lượng thấp** | Không bóc tách được text | Sử dụng module OCR nội bộ (`doc_reader.py`) để nhận dạng ký tự quang học; đối soát kỹ các con số và ngày tháng. |
| **Văn bản có nhiều phụ lục phức tạp** | Bỏ sót bảng số liệu | Mở từng tệp đính kèm trong danh sách `File đính kèm (X)` để phân tích đầy đủ các biểu dự toán/danh sách đi kèm. |
| **Chuyên viên nộp dự thảo tham mưu chậm** | Trễ hạn giao việc của Đảng uỷ | Căn cứ ngày hoàn thành trong `Danh sách nhiệm vụ đơn vị`, AI tự động đưa vào danh sách cảnh báo đôn đốc trước 01 ngày. |

---

## PHẦN VI. VAI TRÒ CHUYÊN VIÊN THAM MƯU ĐỘC LẬP SONG SONG

Nhằm phục vụ đồng chí Phó Chánh Văn phòng trong việc **rèn luyện, nâng cao năng lực cho đội ngũ chuyên viên Văn phòng Đảng uỷ (Katơr Vế, Mai Thị Thuỷ, Lê Thị Bích Thuỷ)**:
- Đối với mỗi văn bản đến quan trọng được giao cho chuyên viên nghiên cứu, Chuyên viên ảo sẽ **chủ động lập 01 Bản tham mưu độc lập song song** (Đề cương tóm tắt + Các vấn đề trọng tâm cần lưu ý + Dự thảo văn bản mẫu).
- Bản tham mưu này gửi riêng cho đồng chí Phó Chánh Văn phòng để đồng chí dùng làm **thước đo đối chiếu, phản biện và chỉnh sửa** khi các chuyên viên nộp sản phẩm dự thảo lên, bảo đảm chất lượng tham mưu của Văn phòng Đảng uỷ xã Công Hải luôn đạt chuẩn mực chính trị cao nhất.

---

## PHẦN VII. QUY TẮC KỸ THUẬT THỰC CHIẾN TRÊN ZK FRAMEWORK (`dhtn.dcs.vn`) & TIẾT KIỆM TOKEN

*(Đúc kết từ vận hành thực tế trên `agent-browser --cdp 9229` để các phiên hội thoại sau không phải dò lại DOM và không phát sinh hành vi giống bot):*

1. **Giữ nhịp thao tác người thật, chống dấu hiệu bot:**
   - Chỉ thao tác **đúng 1 văn bản mỗi lần** theo chỉ đạo của cán bộ; giữ khoảng nghỉ tự nhiên (3–6 giây) giữa các bước mở chi tiết, xem PDF, kiểm tra `Biểu đồ xử lý`, đóng modal.
   - Không chạy script quét hoặc bấm dây chuyền hàng loạt với tốc độ mili-giây; ưu tiên tương tác click/nhập thực tế qua CDP thay vì bắn event JS giả lập liên tiếp.
2. **Tránh `snapshot -i` toàn trang `main.zul` để tiết kiệm token:**
   - Lệnh `snapshot -i -c` trên `main.zul` trả về khoảng ~47 KB mỗi lần, rất tốn context. Chỉ truy vấn đúng vùng bảng danh sách hoặc modal đang mở.
3. **Mở modal chi tiết văn bản ổn định:**
   - Lưu ý `scripts/dhtn_scan_new.py` có thể gặp `MODAL_TIMEOUT`. Khi xử lý từng văn bản trên tab `Văn bản chờ xử lý`, tìm phần tử `a, span` có `textContent.trim() === '<Số ký hiệu>'` để click mở và chờ ~2 giây cho modal tải đầy đủ.
4. **Đóng modal `Biểu đồ xử lý`:**
   - Nút `.z-window-close` trên modal `Biểu đồ xử lý` không đóng ổn định; dùng phím `Escape` (`agent-browser --cdp 9229 press Escape`).
5. **Thao tác nút `Hoàn thành`:**
   - Trong DOM của modal chi tiết có nút `Hoàn thành phát hành` (bị ẩn) đứng trước nút `Hoàn thành` thật. Luôn kiểm tra nút đang hiển thị (`offsetParent !== null`) và khớp chính xác `textContent.trim() === 'Hoàn thành'`.
   - Sau khi bấm sẽ mở modal xác nhận `Hoàn thành xử lý văn bản` $\rightarrow$ **kiểm tra nếu trong modal có bảng danh sách nhiều luồng (từ 2 dòng trở lên)** (ví dụ 1 luồng *Đã hoàn thành*, 1 luồng *Chờ xử lý*), **bắt buộc tích checkbox "Chọn tất cả" ở Cột 1, hàng đầu tiên (hàng tiêu đề của bảng)** trước khi điền lý do vào `textarea` (`Nội dung hoàn thành`) và bấm `Hoàn thành`.
6. **Thao tác pop-up `Chuyển văn bản`:**
   - Ô `Ý kiến chuyển` (`textarea`) luôn có sẵn nội dung mặc định `"Trình đồng chí Bí thư xem xét; Văn phòng lưu, theo dõi"` $\rightarrow$ **bắt buộc xoá sạch** trước khi nhập chỉ đạo mới và hạn xử lý.
   - Danh sách chọn cá nhân sử dụng `z-bandbox` (`input[placeholder="Chọn cá nhân"]`, `.z-bandbox-btn`). Trong popup `.z-bandbox-pp`, mỗi dòng `tr.z-listitem` có 3 checkbox theo thứ tự cột: `[0] = Chủ trì`, `[1] = Phối hợp`, `[2] = Nhận để biết`.
   - **Bắt buộc click thật qua CDP** (`agent-browser --cdp 9229 click "#<checkbox_id>"`) vào từng checkbox rồi bấm nút **`Ghi lại`** ở cuối `.z-bandbox-pp` để cập nhật đúng `Danh sách cá nhân (X)` (tránh dùng JS `.click()` hoặc `zk.Widget.$()`).
7. **Quy tắc truyền lệnh PowerShell với `agent-browser`:**
   - Không đặt `$(...)` trong chuỗi ngoặc kép (PowerShell sẽ hiểu là subexpression) và không truyền `@e...` thiếu ngoặc đơn (PowerShell hiểu là splat operator).
   - Khi cần truyền đoạn JS có ký tự đặc biệt hoặc tiếng Việt qua PowerShell, dùng `here-string` (`@' ... '@`) với `\uXXXX`, mã hoá Base64 và chạy qua `eval(atob('...'))`.

---

## PHẦN VIII. QUY TRÌNH KẾT NỐI NGƯỢC SANG SOẠN THẢO CÔNG VĂN GIAO VIỆC (`-CV/ĐU`)

Khi xử lý văn bản đến của Tỉnh uỷ hoặc UBND tỉnh có nhiệm vụ giao cho UBND xã / Uỷ ban MTTQ / các tổ chức chính trị - xã hội (không nằm trên hệ thống ĐHTN Đảng), ngay sau khi cán bộ chốt phương án giao việc, AI thực hiện pipeline khép kín sau:
1. **Trích xuất dữ liệu đầu vào từ VB đến:** Số hiệu, ngày ban hành, cơ quan ban hành, trích yếu, các đầu việc và hạn xử lý (`dd/mm/yyyy`) đã bóc tách từ PDF ở Bước 1.
2. **Kích hoạt skill [cong-van](../cong-van/SKILL.md) + [quy-chuan-nen-tang](../quy-chuan-nen-tang/SKILL.md):**
   - Lập JSON với `"doc_type": "CV"`, `"kinh_gui": [...]` (chỉ định đúng cơ quan chủ trì/phối hợp), `"trich_yeu"` không có `"V/v"`, `"tham_quyen": "T/M BAN THƯỜNG VỤ"` (hoặc `"T/L BAN THƯỜNG VỤ"` nếu VPĐU thừa lệnh truyền đạt).
   - Tính toán thời hạn trả kết quả theo kịch bản $\Delta D$ trong skill `cong-van`.
3. **Xuất file `.docx` tự động:** Gọi `export_party_document(data)` từ `scripts/export_docx.py` $\rightarrow$ tự động lưu tại `van_ban_du_thao/[Năm]/Cong_van/CV ... .docx`.
4. **Chuyển tiếp sang `xu-ly-van-ban-di` (nếu cán bộ yêu cầu trình ký):** Sử dụng đường dẫn file `.docx` vừa xuất để thực hiện quy trình upload dự thảo lên ĐHTN.

