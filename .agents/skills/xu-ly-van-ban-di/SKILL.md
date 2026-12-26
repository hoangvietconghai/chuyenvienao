---
name: xu-ly-van-ban-di
description: >-
  Kỹ năng thao tác trên phân hệ Văn bản đi của Hệ thống Thông tin Điều hành tác
  nghiệp các cơ quan Đảng (dhtn.dcs.vn) tại Đảng uỷ xã Công Hải. Bao gồm: xuất Sổ
  văn bản đi (.xls) theo khoảng ngày; đối soát chéo văn bản đi bằng chiến lược Từ
  khoá ngắn 3 tầng (lọc ngày >= ngày nhận + số hiệu gốc + từ khoá đặc thù) để phát
  hiện văn bản đến đã có đầu ra; tạo dự thảo và thiết lập luồng trình ký 1 cấp / 2
  cấp từ file Word xuất bởi export_docx.py; tuân thủ Quy chế 07-QC/TW và nguyên
  tắc Human-in-the-Loop.
---

# KỸ NĂNG: TRA CỨU, ĐỐI SOÁT & TRÌNH KÝ VĂN BẢN ĐI TRÊN ĐHTN (`dhtn.dcs.vn`)

> **Skill Name:** `xu-ly-van-ban-di`  
> **Kế thừa bắt buộc:** [quy-chuan-nen-tang](../quy-chuan-nen-tang/SKILL.md)  
> **Playbook kỹ thuật ZK & DOM dùng chung:** [../xu-ly-van-ban-den/references/zk_dom_playbook.md](../xu-ly-van-ban-den/references/zk_dom_playbook.md)  
> **Liên kết trực tiếp:** [xu-ly-van-ban-den](../xu-ly-van-ban-den/SKILL.md) (Bước 3.5 — Đối soát chéo trước khi giao việc)

---

## PHẦN I. MỤC TIÊU NGHIỆP VỤ & NGUYÊN TẮC AN TOÀN

### 1. Bốn bài toán nghiệp vụ cốt lõi
1. **Đối soát chéo khép hồ sơ Văn bản đến (Ưu tiên số 1):** Nhiều văn bản đến dù `Danh sách nhiệm vụ đơn vị (0)` nhưng đã được tham mưu ban hành văn bản đi thực hiện/trả lời mà không gắn liên kết ngược. Đối soát `Theo dõi văn bản đi` giúp phát hiện ngay đầu ra đã có, tránh giao việc hoặc soạn thảo trùng.
2. **Xuất Sổ văn bản đi theo khoảng ngày (Batch `.xls`):** Kết xuất danh sách văn bản đi (ví dụ nối tiếp từ mốc `danh_muc_van_ban_di_master.xlsx` đến hiện tại) để đối soát hàng loạt offline trong < 1 giây.
3. **Tạo dự thảo & Thiết lập luồng trình ký chuẩn (1 cấp / 2 cấp):** Tải file `.docx` đã xuất từ `scripts/export_docx.py` lên `Dự thảo của tôi` bằng script trọn gói `scripts/dhtn_create_draft.py` (~20–25 giây), chọn đúng luồng lãnh đạo và bấm `Trình ký` khi cán bộ yêu cầu trình dự thảo.
4. **Giám sát liên thông & phát hành:** Kiểm tra văn bản đã đóng dấu (`*_dadongdau.pdf`), đơn vị nhận và đơn vị liên thông (`UBND xã`, `Tỉnh uỷ`, `Ban XDĐ`...).

### 2. Nguyên tắc an toàn bất biến
- **Phân định ranh giới Human-in-the-Loop cho Văn bản đi:** **AI được phép tạo dự thảo và bấm `Trình ký`** (đẩy vào hàng chờ lãnh đạo phê duyệt/ký duyệt) khi cán bộ yêu cầu trình dự thảo; **tuyệt đối KHÔNG** tự ý **`Phê duyệt`, `Ký duyệt`, `Ký số`, `Đóng dấu`, `Cấp số`, `Ban hành`, `Xoá`** hoặc `Trả lại` văn bản đi khi chưa có lệnh trực tiếp của cán bộ.
- **Antigravity-First cho Sổ nhiệm vụ (`so_nhiem_vu`):** `scripts/dhtn_sync_vb_di.py` **chỉ kéo toàn văn PDF, lưu `.md`, ghi `so_van_ban` và nạp RAG** (tuyệt đối không tự ghi `so_nhiem_vu` bằng Regex). Sau khi script chạy xong và trả về `new_docs_for_review`, **chính Antigravity đọc trực tiếp các văn bản mới (`CV`, `TB`, `KL`, `KH`) để bóc tách nhiệm vụ 5 Rõ, trình cán bộ duyệt rồi mới ghi vào `so_nhiem_vu`**.
- **Kết nối phiên có sẵn:** Ưu tiên `agent-browser --cdp 9229`; không hỏi/lưu mật khẩu.
- **Chống quá tải & Giám sát ANM (`07-QC/TW`):** Khi đối soát **từ 3 văn bản đến trở lên**, **BẮT BUỘC dùng Chế độ Lô**: bấm **`Xuất báo cáo`** 1 lần duy nhất rồi lọc cục bộ bằng Python. Tìm đơn lẻ giữ nhịp **4–7 giây/lượt**.
- **Lưu ý ZK Framework:** Không hardcode ID động (`c56P...`); mọi kỹ thuật chọn combobox, datebox, bandbox, chuẩn hoá `\u00a0` và chuyển `.xls` $\rightarrow$ `.xlsx` thực hiện theo [zk_dom_playbook.md](../xu-ly-van-ban-den/references/zk_dom_playbook.md).

---

## PHẦN II. QUY TRÌNH ĐỐI SOÁT VĂN BẢN ĐI BẰNG TỪ KHOÁ NGẮN (3 TẦNG)

### Bước 1: Xuất Sổ văn bản đi theo khoảng ngày
1. Mở Sidebar: **`VĂN BẢN ĐI` >> `Theo dõi văn bản đi`**.
   - **⚠️ Lưu ý DOM menu trùng lặp & trạng thái Trang chủ:** Trong DOM có 2 bản sao (`expand-sub-menu-name-text` và `collapse-sub-menu-name-text`, mỗi loại 49 mục); ưu tiên chọn phần tử `.expand-sub-menu-name-text` đang hiển thị (`offsetParent !== null`), **nhưng bắt buộc có fallback sang phần tử `.expand-sub-menu-name-text` đầu tiên khớp tên** vì khi đang ở `Trang chủ` (`home.html?v=1`) toàn bộ sidebar đang ẩn (`offsetParent === null`).
2. **⚠️ Đổi Combobox Đơn vị:** Hệ thống mặc định mở `Văn phòng Đảng uỷ xã Công Hải`; phải chuyển sang **`Đảng uỷ Xã Công Hải`** để thấy toàn bộ `-CV/ĐU`, `-KH/ĐU`, `-BC/ĐU`, `-TB/ĐU`, `-NQ/ĐU`, `-QĐ/ĐU`, `-CTr/ĐU` (xuất thêm đơn vị Văn phòng nếu cần kiểm tra `-CV/VPĐU`, `-BC/VPĐU`). Khi so khớp chuỗi combobox/nút/trạng thái bằng JS, bắt buộc dùng công thức chuẩn hoá có `.normalize('NFD')` và `.replace(/[đĐ]/g, 'd')` theo [zk_dom_playbook.md](../xu-ly-van-ban-den/references/zk_dom_playbook.md) (vì nhiều nhãn trên ĐHTN dùng Unicode tổ hợp NFD như `Đã ban hành`).
3. Bấm **`Tìm kiếm nâng cao`**, đặt ô **`Từ ngày`** (placeholder `Từ ngày`, mặc định lùi 1 năm — chỉnh về tối thiểu ngày nhận văn bản đến cũ nhất cần đối soát) và **`Đến ngày`** $\rightarrow$ bấm **`Tìm kiếm`** $\rightarrow$ bấm **`Xuất báo cáo`** (ưu tiên click thật qua CDP `#<btnId>`) tải `Bao cao danh sach van ban.xls` (header tại Dòng 9, 11 cột).
4. **Kiểm tra tệp vừa tải (chống dùng nhầm file cũ):** Sau khi bấm `Xuất báo cáo`, bắt buộc kiểm tra `LastWriteTime` của tệp `.xls` trong `Downloads` (hoặc thư mục tải của profile Chrome CDP) để chắc chắn là tệp mới nhất. Nếu trình duyệt CDP không tải được vào `Downloads`, bổ sung đối soát với kho `data/chuyen_vien_ao.db` (`so_van_ban`) hoặc đọc trực tiếp các trang mới nhất của bảng `Theo dõi văn bản đi`.

### Bước 2: Lọc 3 tầng chống nhiễu & chống lệch trích yếu
Vì trích yếu văn bản đi thường rút gọn hoặc đổi trật tự từ, **tuyệt đối không tìm bằng cả câu trích yếu dài**. Áp dụng lần lượt 3 tầng:
1. **Tầng 1 — Lọc Thời gian hợp lệ (chuẩn hoá 2 định dạng ngày):** Chỉ xét các văn bản đi có **`Ngày tạo >= Ngày nhận văn bản đến`**. Bắt buộc parse được cả **`dd/mm/yyyy`** (trên ĐHTN) lẫn **`YYYY-MM-DD`** (trong `data/chuyen_vien_ao.db`); nếu không parse được ngày thì **bỏ qua**, tuyệt đối không bỏ sót bước lọc thời gian.
2. **Tầng 2 — Khớp Số hiệu văn bản gốc:** Tách số hiệu đầy đủ của văn bản đến (VD: `145-KH/TU`, `296-CV/BTGTU`, `125-KL/TW`, `41-CTr/TU`) đối chiếu vào cột `Số ký hiệu` và `Trích yếu nội dung văn bản` (hoặc phần đầu căn cứ của văn bản đi).
3. **Tầng 3 — Khớp Từ khoá ngắn đặc thù trên `Trích yếu`:** Loại bỏ toàn bộ từ hành chính chung (`STOPWORDS`: *"triển khai", "thực hiện", "kế hoạch", "công văn", "báo cáo", "tỉnh uỷ", "đảng uỷ", "khắc phục", "tồn tại", "hạn chế", "xây dựng", "kiểm tra", "giám sát", "năm 2026"*...); chỉ đối chiếu các cụm định danh cao (VD: `cống hiến`, `vị trí việc làm`, `học liệu số`, `04 thủ tục`, `chiếu sáng Suối Giếng`, `bí mật nhà nước`) **trên cột `Trích yếu`** (yêu cầu khớp từ 4 từ khoá đặc thù trở lên nếu không khớp số hiệu ở Tầng 2; không khớp tự do trên toàn văn dài để tránh dương tính giả).

### Bước 3: Xác minh & Kết luận
- Khi khớp Tầng 1 + (Tầng 2 hoặc Tầng 3): kiểm tra cột `File văn bản` / mở PDF trong Modal Split-View 50/50 (nếu cần xác minh dòng *Căn cứ*).
- Ghi nhận **`Đã có VB đi [Số ký hiệu] ngày [dd/mm/yyyy]`** $\rightarrow$ không giao việc trùng, đề xuất bấm `[✔ Hoàn thành]` trên `Văn bản chờ xử lý` (hoặc giữ theo dõi kết quả nếu VB đi là công văn giao UBND xã/Ban XDĐ).

---

## PHẦN III. QUY TRÌNH TẠO DỰ THẢO, LUỒNG TRÌNH KÝ & PIPELINE TỪ `export_docx.py`

### 1. Pipeline End-to-End 1 lệnh từ tệp `.docx` lên Form `Dự thảo của tôi` (~20–25 giây)
**Ưu tiên số 1 — Chạy script trọn gói `scripts/dhtn_create_draft.py`** (không thao tác mò DOM rời nhiều lượt):
```bash
# Luồng 2 cấp (Văn bản Đảng uỷ -CV/ĐU, -KH/ĐU... do Bí thư hoặc Phó Bí thư ký)
python scripts/dhtn_create_draft.py --file "van_ban_du_thao/2026/Cong_van/<ten_file>.docx" --approver "Ngô Hoàng Việt" --signer "Vũ Thị Thuỳ Trang" --submit

# Luồng 1 cấp (Văn bản Văn phòng Đảng uỷ -CV/VPĐU, -BC/VPĐU...)
python scripts/dhtn_create_draft.py --file "van_ban_du_thao/2026/Cong_van/<ten_file>.docx" --signer "Ngô Hoàng Việt" --submit
```
*(Script tự động đọc `Trích yếu`, `Thể loại` và `Nơi nhận` từ file `.docx` nếu không truyền `--trich-yeu` / `--the-loai` / `--noi-nhan`; bỏ cờ `--submit` nếu chỉ muốn điền sẵn và dừng trước nút `Trình ký`.)*

Các bước nội tại script thực hiện (hoặc dùng khi cần thao tác thủ công):
1. **Xác định file `.docx` nguồn** mới nhất tại `van_ban_du_thao/[Năm]/[Thư_mục]/`.
2. Vào **`VĂN BẢN ĐI >> Dự thảo của tôi`**, bấm nút **`+` (`Thêm mới`, `div.faToolbarButton.fa-plus.z-toolbarbutton[title*="Thêm"]`)** bằng **click thật qua CDP** (`agent-browser --cdp 9229 click "#<id>"`).
3. Tải tệp lên đúng ô **`File dự thảo *`** (`input[type=file]` đầu tiên của form), sau đó **BẮT BUỘC đứng chờ thụ động cho tới khi lớp phủ `Đang xử lý` của AI nền ĐHTN biến mất hoàn toàn** (thường 5–10 giây; tuyệt đối không điền form hay chọn luồng ký trong khi màn hình đang khoá `Đang xử lý` để tuân thủ Quy chế `07-QC/TW`).
4. Sau khi hết `Đang xử lý`, đối soát & điền/sửa lại 3 trường còn thiếu hoặc bị AI ĐHTN trích sai (`Trích yếu`, `Thể loại`, `Nơi nhận`), rồi mới chọn Luồng ký từ trên xuống dưới đúng hành vi người dùng thật:
   - `Trích yếu nội dung văn bản *`: không có `"V/v"` với Công văn.
   - `Nơi nhận`: tổng hợp đầy đủ từ `Kính gửi` và `Nơi nhận` của văn bản.
   - `Thể loại văn bản *`: `CV` $\rightarrow$ `Công văn`, `KH` $\rightarrow$ `Kế hoạch`, `BC` $\rightarrow$ `Báo cáo`, `CTr` $\rightarrow$ `Chương trình`...

### 2. Thiết lập luồng "Người xử lý tiếp theo" (Phân biệt đúng chức danh để không bị ẩn Bí thư)
*(Kỹ thuật thao tác `z-bandbox`, chống re-render đổi ID và dropdown `Hành động` xem [zk_dom_playbook.md](../xu-ly-van-ban-den/references/zk_dom_playbook.md) mục 8)*:

- **Luồng 1 cấp — Văn bản của Văn phòng Đảng uỷ (`-CV/VPĐU`, `-BC/VPĐU`, `-TTr/VPĐU`...):**
  + Chọn **`Ngô Hoàng Việt`** $\rightarrow$ Chức danh **`Phó Chánh văn phòng - Văn phòng Đảng uỷ xã Công Hải - Đảng uỷ Xã Công Hải - Tỉnh uỷ Khánh Hoà`** $\rightarrow$ Hành động = **`Ký duyệt`**.
- **Luồng 2 cấp — Văn bản của Đảng uỷ (`-CV/ĐU`, `-KH/ĐU`, `-BC/ĐU`... do Bí thư hoặc Phó Bí thư ký):**
  1. **Dòng 1 (PHẢI hoàn tất 100% trước khi thêm Dòng 2):** Chọn **`Ngô Hoàng Việt`** $\rightarrow$ Chức danh **`Phó Chánh văn phòng - Văn phòng Đảng uỷ xã Công Hải - Đảng uỷ Xã Công Hải - Tỉnh uỷ Khánh Hoà`** *(⚠️ KHÔNG chọn đơn vị `Đảng uỷ Xã Công Hải` ở Dòng 1 vì ĐHTN sẽ ẩn đồng chí Bí thư `Vũ Thị Thuỳ Trang` ở Dòng 2!)* $\rightarrow$ Đổi Hành động từ mặc định `Ký duyệt` sang **`Phê duyệt`** *(truy vấn lại ô `---- Chọn hành động ----` theo `placeholder` vì ZK đổi ID sau khi chọn Đơn vị)*.
  2. Chỉ bấm nút **`Chọn người ký theo luồng`** bằng click thật CDP sau khi xác nhận Dòng 1 đã hiển thị đúng `Phê duyệt`.
  3. **Dòng 2:** Mở `z-bandbox` Dòng 2, chọn **`Vũ Thị Thuỳ Trang - Bí thư Đảng uỷ`** (hoặc **`Nguyễn Xuân Hoàng - Phó Bí thư Thường trực`** theo thẩm quyền ký) $\rightarrow$ xác nhận Đơn vị `Đảng uỷ Xã Công Hải` và Hành động = **`Ký duyệt`**.
- **Ranh giới thực thi khi trình ký:** Sau khi xác minh 100% file, trích yếu, thể loại, nơi nhận và đủ các dòng luồng ký, bấm **`Trình ký`** (xác nhận hộp thoại nếu có) rồi **DỪNG TUYỆT ĐỐI** — không vào `Văn bản ký duyệt`, không `Phê duyệt`, không `Ký duyệt` hay `Ban hành`.

### 3. Sửa luồng khi trình ký nhầm hành động (Chỉ làm khi có lệnh cán bộ)
1. Vào **`VĂN BẢN ĐI >> Văn bản ký duyệt >> Chờ xử lý`**, bấm icon **`Trả lại`** (`[title*=Trả]`) $\rightarrow$ tích người nhận trả lại, nhập lý do $\rightarrow$ bấm **`Trả lại`**.
2. Vào **`VĂN BẢN ĐI >> Dự thảo của tôi`**, bấm **`Sửa`** (`[title=Sửa]`) $\rightarrow$ xoá các dòng luồng cũ (`[title*=X]`) $\rightarrow$ thiết lập lại đúng thứ tự Mục 2 $\rightarrow$ chờ xác nhận rồi bấm **`Trình ký`**.
