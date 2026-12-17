---
name: xu-ly-van-ban-den
description: >-
  Kỹ năng thao tác trên Hệ thống Thông tin Điều hành tác nghiệp các cơ quan Đảng
  (dhtn.dcs.vn) để xử lý văn bản đến tại Văn phòng Đảng uỷ xã Công Hải. Bao gồm:
  quét Văn bản chờ xử lý và đọc toàn văn PDF; giải mã Biểu đồ xử lý (luồng ĐỎ xử lý
  chính vs luồng XANH LÁ phối hợp); kiểm tra Danh sách nhiệm vụ đơn vị và đối soát
  chéo Văn bản đi; phân luồng giao việc cho chuyên viên VPĐU (Katơr Vế, Mai Thị
  Thuỷ, Lê Thị Bích Thuỷ, Hồ Thị Thuý Nhi) hoặc tham mưu Công văn giao việc (-CV/ĐU)
  gửi UBND/MTTQ xã; theo dõi sổ nhiệm vụ và lập bản tin Zalo hằng ngày; tuân thủ
  Human-in-the-Loop và Quy chế 07-QC/TW.
---

# KỸ NĂNG: XỬ LÝ VĂN BẢN ĐẾN TRÊN HỆ THỐNG ĐHTN (`dhtn.dcs.vn`)

> **Skill Name:** `xu-ly-van-ban-den`  
> **Kế thừa bắt buộc:** [quy-chuan-nen-tang](../quy-chuan-nen-tang/SKILL.md)  
> **Tài liệu kỹ thuật DOM & ZK dùng chung:** [references/zk_dom_playbook.md](references/zk_dom_playbook.md)  
> **Mẫu bản tin Zalo, bút phê & ngoại lệ:** [references/zalo_brief_templates.md](references/zalo_brief_templates.md)  
> **Skill liên kết:** [xu-ly-van-ban-di](../xu-ly-van-ban-di/SKILL.md) | [cong-van](../cong-van/SKILL.md)  
> **Tài khoản thụ hưởng:** Đồng chí **Ngô Hoàng Việt** — Phó Chánh Văn phòng Đảng uỷ (kiêm Quản trị viên hệ thống cấp xã)

---

## PHẦN I. CĂN CỨ, NGUYÊN TẮC AN TOÀN & SƠ ĐỒ PHÂN CÔNG

### 1. Căn cứ & 04 Nguyên tắc bất biến
- **Căn cứ:** Quy chế `07-QC/TW` (31/10/2025), Quy chế `06-QC/VPTW` (26/4/2025), Hướng dẫn `09-HD/VPTW` (03/6/2026), Công văn `1980-CV/VPTW` (26/11/2025), Hướng dẫn `05-HD/VPTW` (12/01/2026).
- **Môi trường mạng & Bảo mật:** Trên Internet (`dhtn.dcs.vn`) không xử lý văn bản Mật. Nếu phát hiện dấu `MẬT`/`TỐI MẬT` trên trích yếu hoặc file scan $\rightarrow$ **dừng đọc ngay**, không cache, không gửi Zalo, báo cán bộ. Tuyệt đối không hỏi/lưu mật khẩu; vận hành trên phiên Chrome đã đăng nhập sẵn qua `agent-browser --cdp 9229`.
- **Chế độ B (Bán tự động có kiểm soát — Human-in-the-Loop):**
  + *Được phép bấm `[➤ Chuyển văn bản]` / `[✔ Hoàn thành]`* khi **chắc chắn 100%** theo đúng quy tắc cố định đã duyệt (chuyển đúng chuyên viên mảng cố định kèm bút phê chuẩn, hoặc hoàn thành văn bản phối hợp/nhận để biết sau khi đã chuyển theo dõi).
  + *Bắt buộc DỪNG CHỜ XÁC NHẬN* khi: văn bản **không ghi hạn cụ thể**, văn bản quan trọng trình Bí thư/Thường trực, văn bản CĐS/BCĐ 57, hoặc chưa rõ cơ quan chủ trì.
  + *Tuyệt đối KHÔNG* tự ý Ban hành, Ký số, Xoá hoặc Trả lại văn bản.
- **Nhịp thao tác tự nhiên (Human-Paced Throttling — Quy chế `07-QC/TW`):** Chỉ chạy **01 luồng tuần tự**, nghỉ **4–7 giây** giữa các văn bản; không bắn request dồn dập; ưu tiên `Xuất báo cáo` (Excel) khi cần kiểm tra từ 3 văn bản trở lên.

### 2. Sơ đồ nhân sự & Phân công mảng tại Văn phòng Đảng uỷ xã Công Hải
- **Văn thư tiếp nhận:** **Hồ Thị Thuý Nhi** (vào sổ, gắn dấu đến $\rightarrow$ chuyển Chánh VP **Nguyễn Đăng Quang** hoặc Phó Chánh VP **Ngô Hoàng Việt**).
- **Phó Chánh Văn phòng `Ngô Hoàng Việt`:** Trực tiếp phụ trách toàn bộ mảng **Chuyển đổi số, Đề án 06, Ban Chỉ đạo 57, CNTT** (không giao cho chuyên viên khác).
- **Phân công 03 chuyên viên tham mưu VPĐU:**
  + **Katơr Vế:** Mảng **Xây dựng Đảng, Mặt trận đoàn thể, kiểm tra giám sát, công tác chi bộ** (theo dõi *Ban Xây dựng Đảng, Uỷ ban MTTQVN xã, UBKT Đảng uỷ*).
  + **Mai Thị Thuỷ:** Mảng **Kinh tế - Xã hội, nội chính, phòng chống tham nhũng, lãng phí, tiêu cực** (theo dõi *UBND xã, UBKT Đảng uỷ*).
  + **Lê Thị Bích Thuỷ:** Mảng **Tài chính Đảng, kế toán**.
- **Cơ quan tham mưu trực tiếp trên ĐHTN:** `Ban Xây dựng Đảng` (Trưởng ban: **Phạm Cao Thuận**), `Cơ quan UBKT Đảng uỷ`.
- **Đặc thù khối Chính quyền (`UBND xã`) & Mặt trận (`Uỷ ban MTTQVN xã`):** Phần mềm ĐHTN Đảng **không tạo nhiệm vụ trực tiếp** sang khối này $\rightarrow$ bắt buộc tham mưu **Công văn giao việc (`-CV/ĐU`)** gửi sang.

---

## PHẦN II. QUY TRÌNH 5 BƯỚC XỬ LÝ VĂN BẢN ĐẾN THỰC CHIẾN

```mermaid
flowchart TD
    S1["BƯỚC 1: Quét 'Văn bản chờ xử lý'<br/>& Đọc toàn văn PDF đính kèm"] --> S2["BƯỚC 2: Mở 'Biểu đồ xử lý'<br/>(Tab Danh sách: ĐỎ=Chủ trì | XANH=Phối hợp)"]
    S2 --> S3["BƯỚC 3: Kiểm tra 'Danh sách nhiệm vụ đơn vị (X)'"]
    S3 -->|"X = 0"| S35["BƯỚC 3.5: Đối soát chéo 'Văn bản đi'<br/>(Skill xu-ly-van-ban-di)"]
    S3 -->|"X > 0"| Track["Trích xuất hạn hoàn thành -> Theo dõi"]
    S35 -->|"Chưa có VB đi"| S4{"BƯỚC 4: Phân luồng xử lý"}
    S35 -->|"Đã có VB đi"| Done["Ghi nhận số hiệu -> Đề xuất Hoàn thành"]
    S4 -->|"Giao chuyên viên VP"| S4A["Điền Pop-up 'Chuyển văn bản'<br/>(Xoá mẫu cũ trước khi nhập)"]
    S4 -->|"Giao UBND / MTTQ"| S4B["Kích hoạt Skill cong-van<br/>Soạn 01 CV giao việc (-CV/ĐU)"]
    S4A --> S5["BƯỚC 5: Tổng hợp Zalo Brief<br/>& Bản tham mưu song song"]
    S4B --> S5
```

### Bước 1: Quét `Văn bản chờ xử lý` & Đọc toàn văn PDF
- **Phạm vi mặc định:** Chỉ quét hộp thư cá nhân `Văn bản chờ xử lý` của Phó Chánh VP (chạy `python scripts/dhtn_scan_new.py --with-chart --read-pdf` hoặc đọc bảng theo ánh xạ 24+ `td` tại [zk_dom_playbook.md](references/zk_dom_playbook.md)). Không quét mặc định `Theo dõi văn bản đến đơn vị` trừ khi có lệnh tra cứu toàn Đảng uỷ.
- **Đọc trạng thái dòng:** Chữ đỏ = Quá hạn (ưu tiên P0); chữ đen đậm = Chưa đọc; chữ xám = Đã đọc.
- **Bắt buộc đọc toàn văn PDF** (khung `PDF.js` `.textLayer` bên phải modal chi tiết; nếu là file scan ảnh hoặc `pdfText` rỗng thì tải `*_dadongdau.pdf` đọc bằng `doc_reader.py`) đối với **100% văn bản mới** để không bỏ sót chỉ tiêu hoặc hạn báo cáo ẩn trong nội dung/phụ lục.
- **Chốt chặn Hậu kiểm chất lượng quét (Scan Quality Gate — BẮT BUỘC):** Trước khi mở văn bản tiếp theo, **bắt buộc xác nhận modal chi tiết văn bản trước đã đóng hoàn toàn (`openModals === 0` và `.z-modal-mask === 0`) bằng click thật qua CDP vào nút `✕` góc trên phải** (xem [zk_dom_playbook.md](references/zk_dom_playbook.md) mục 2.4 — tuyệt đối không bỏ qua nếu modal còn mở). Trước khi tổng hợp báo cáo/Excel hoặc phân luồng, kiểm tra trường `stats` của JSON đầu ra: **`modal_timeouts == 0`** và tỷ lệ **`pdf_read_ok`** khớp thực tế. Nếu `modal_timeouts > 0` hoặc `pdfText` rỗng hàng loạt, **dừng ngay để sửa lỗi kỹ thuật**, tuyệt đối không xuất báo cáo trên dữ liệu rỗng.

### Bước 2: Giải mã `Biểu đồ xử lý` (Cấm suy đoán từ Cột 12)
- **Cảnh báo nghiệp vụ:** Cột 12 (`Ý kiến chuyển`) dùng chung cho cả đợt chuyển nhiều người nhận $\rightarrow$ **TUYỆT ĐỐI KHÔNG** nhìn Cột 12 để đoán vai trò của đồng chí `Ngô Hoàng Việt`.
- Mở `Biểu đồ xử lý` $\rightarrow$ ưu tiên bấm **Tab `Danh sách`**, tìm dòng `Người nhận = Ngô Hoàng Việt`, đọc cột **`Loại xử lý`**:
  + **`Xử lý chính`** *(đường ĐỎ)*: Chủ trì trực tiếp phần việc giao cho Văn phòng/cá nhân.
  + **`Phối hợp`** *(đường XANH LÁ)*: Phối hợp hoặc giám sát chuyên viên chủ trì (xem ai ở dòng `Xử lý chính`).
  + **`Nhận để biết`** *(đường ĐEN/XÁM)*: Chỉ đọc nắm thông tin.

### Bước 3 & 3.5: Kiểm tra `Danh sách nhiệm vụ đơn vị (X)` & Đối soát chéo Văn bản đi
- Trong modal chi tiết (cột trái), mở Accordion `Danh sách nhiệm vụ đơn vị (X)`:
  + Nếu **`X > 0`**: Đã giao nhiệm vụ trên ĐHTN $\rightarrow$ đọc 7 cột (Tên nhiệm vụ, Đơn vị chủ trì, Ngày hoàn thành, Trạng thái) để theo dõi tiến độ.
  + Nếu **`X = 0`**: **BẮT BUỘC kích hoạt [xu-ly-van-ban-di](../xu-ly-van-ban-di/SKILL.md)** đối soát Sổ văn bản đi bằng chiến lược Từ khoá ngắn 3 tầng (lọc `Ngày tạo >= Ngày nhận`). Nếu đã có VB đi thực hiện/trả lời đúng căn cứ $\rightarrow$ không giao việc lại, ghi nhận số hiệu và đề xuất bấm `[✔ Hoàn thành]`.
  + *Ngoại lệ:* Với **văn bản do chính Đảng uỷ xã ban hành** (`-CV/ĐU`, `-KH/ĐU`, `-TB/ĐU`...) chuyển vào hàng chờ $\rightarrow$ **không cần đối soát VB đi**; kiểm tra xem có chỉ đạo/hạn mới không để ghi vào `so_nhiem_vu`, nếu không có thì bấm `[✔ Hoàn thành]`.

### Bước 4: Quy tắc Phân luồng, Deadline & Thao tác `Chuyển văn bản`
1. **Quy tắc phân luồng chuẩn:**
   - *Văn thư `Hồ Thị Thuý Nhi` chuyển thẳng (Chánh VP vắng):* Trình Bí thư để biết + giao thẳng chuyên viên VPĐU phụ trách mảng.
   - *Đã có ý kiến của Chánh VP `Nguyễn Đăng Quang`:* Chuyển tiếp chuyên viên VPĐU tham mưu/theo dõi; việc khó/trọng tâm thì Phó Chánh VP trực tiếp tham mưu văn bản.
   - *Văn bản CĐS / Đề án 06 / BCĐ 57:* Do Phó Chánh VP trực tiếp phụ trách $\rightarrow$ AI đọc toàn văn PDF, phân tích đầu việc và **hỏi lại đồng chí định hướng xử lý**.
   - *Văn bản phối hợp / nhận để biết (luồng xanh lá):* Nếu liên quan thì chuyển chuyên viên theo dõi rồi bấm `[✔ Hoàn thành]`.
   - *Cần Ban XDĐ chủ trì trực tiếp:* Chuyển đích danh **Chủ trì: `Phạm Cao Thuận`** (Trưởng Ban Xây dựng Đảng).
   - *Phân cấp độ xử lý:* Công văn chỉ đạo chung, không chuyên môn sâu $\rightarrow$ giao chuyên viên xử lý luôn; Kế hoạch/Nghị quyết/Chỉ thị quy mô lớn $\rightarrow$ tham mưu văn bản giao rõ cơ quan chủ trì (tách bạch đầu việc `UBND xã` vs `Ban XDĐ` / `UBKT` / `MTTQ`).
2. **Quy tắc Deadline & `so_nhiem_vu`:**
   - **Hạn nội bộ:** Sớm hơn hạn cấp trên **2–3 ngày** để kịp tổng hợp, thẩm định, trình ký.
   - **Không ghi hạn cụ thể:** **BẮT BUỘC hỏi lại Phó Chánh VP**, tuyệt đối không tự bịa hạn.
   - **Phân định 2 sổ theo dõi:** Chức năng `Tạo nhiệm vụ đơn vị` trên ĐHTN chỉ dùng cho đầu việc khối Đảng có hạn báo cáo; bảng **`so_nhiem_vu`** của hệ thống AI dùng theo dõi **các việc lớn giao UBND xã** (chỉ đóng `Hoàn thành` khi UBND xã nộp đủ sản phẩm cuối cùng; nhắc Zalo tự động `07h30–08h00` và `16h30`).
3. **Thao tác Pop-up `Chuyển văn bản`:**
   - **⚠️ BẮT BUỘC xoá sạch mẫu ý kiến có sẵn** (*"Trình đồng chí Bí thư xem xét; Văn phòng lưu, theo dõi"*) trước khi nhập bút phê mới (mẫu bút phê chuẩn xem [zalo_brief_templates.md](references/zalo_brief_templates.md)).
   - Chọn hạn xử lý, tích chọn đúng chuyên viên (click thật qua CDP theo [zk_dom_playbook.md](references/zk_dom_playbook.md)), giữ tích `Gửi tin nhắn thông báo`.

### Bước 5: Kết nối ngược sang Soạn thảo Công văn giao việc (`-CV/ĐU`) & Tham mưu song song
- **Nguyên tắc 1-1:** **01 văn bản đến cấp trên $\rightarrow$ chỉ sinh DUY NHẤT 01 Công văn giao việc (`-CV/ĐU`)**, chia gạch đầu dòng giao rõ nhiệm vụ và hạn trình cho từng cơ quan ngay trong cùng một công văn (không tách lẻ nhiều công văn).
- Kích hoạt skill **[cong-van](../cong-van/SKILL.md)** $\rightarrow$ xuất tệp `.docx` chuẩn HD `05-HD/VPTW` qua `scripts/export_docx.py` vào `van_ban_du_thao/[Năm]/Cong_van/` (tên file rút gọn chuẩn `AGENTS.md`). Nếu cán bộ yêu cầu trình ký, chuyển tiếp tệp sang skill **[xu-ly-van-ban-di](../xu-ly-van-ban-di/SKILL.md)**.
- **Vai trò Tham mưu Độc lập Song song:** Với văn bản quan trọng giao chuyên viên nghiên cứu, chủ động lập thêm **01 Bản tham mưu tóm tắt độc lập** (đề cương + điểm lưu ý + dự thảo mẫu) gửi riêng Phó Chánh VP làm thước đo đối chiếu, rèn luyện nghiệp vụ chuyên viên.

---

## PHẦN III. GIÁM SÁT TOÀN ĐẢNG UỶ (`Theo dõi văn bản đến đơn vị`)

Khi có yêu cầu tra cứu văn bản không chuyển qua hộp thư cá nhân hoặc đôn đốc quá hạn toàn cơ quan:
1. Mở Sidebar: `VĂN BẢN ĐẾN >> Theo dõi văn bản đến đơn vị`.
2. Chọn đơn vị **`Đảng uỷ Xã Công Hải`** (hoặc `Văn phòng Đảng uỷ`, `Ban Xây dựng Đảng`, `Cơ quan UBKT`).
3. Hai chế độ quản trị:
   - **`Thống kê văn bản đơn vị`:** Lọc theo *Sổ văn bản đến* (`Hiển thị dạng cây`), dùng `Tìm kiếm nâng cao` (17 tiêu chí) hoặc `Xuất báo cáo` Excel.
   - **`Thống kê văn bản theo cá nhân`:** Xem bảng quá hạn của toàn bộ cán bộ (29 cá nhân cấp Đảng uỷ / 7 cá nhân VPĐU), mở rộng `+` theo từng chuyên viên để kiểm tra văn bản đang kẹt.
