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
3. **Tạo dự thảo & Thiết lập luồng trình ký chuẩn (1 cấp / 2 cấp):** Tải file `.docx` đã xuất từ `scripts/export_docx.py` lên `Dự thảo của tôi`, chọn đúng luồng lãnh đạo và dừng chờ xác nhận trước khi bấm `Trình ký`.
4. **Giám sát liên thông & phát hành:** Kiểm tra văn bản đã đóng dấu (`*_dadongdau.pdf`), đơn vị nhận và đơn vị liên thông (`UBND xã`, `Tỉnh uỷ`, `Ban XDĐ`...).

### 2. Nguyên tắc an toàn bất biến
- **Tuyệt đối KHÔNG** tự ý Ban hành, Ký số, Đóng dấu, Cấp số, Xoá hoặc `Trả lại` văn bản đi khi chưa có lệnh của cán bộ.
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

### 1. Pipeline End-to-End từ tệp `.docx` lên Form `Dự thảo của tôi`
1. **Xác định file `.docx` nguồn** vừa xuất từ `scripts/export_docx.py` tại `van_ban_du_thao/[Năm]/[Thư_mục]/` (`Cong_van/`, `Ke_hoach/`, `Bao_cao/`, `To_trinh/`, `Thong_bao/`, `Ket_luan/`, `Nghi_quyet/`, `Quyet_dinh/`, `Chuong_trinh/`, `Quy_che/`, `De_an/`...).
2. Vào **`VĂN BẢN ĐI >> Dự thảo của tôi`**, bấm nút **`+` (`Thêm mới`, `div.faToolbarButton.fa-plus.z-toolbarbutton[title*="Thêm"]`)** — **⚠️ BẮT BUỘC dùng click thật qua CDP** (`agent-browser --cdp 9229 click "#<id>"`, vì gọi JS `.click()` trên `z-toolbarbutton` không mở được form).
3. Tải tệp lên ô **`File dự thảo *`** (`agent-browser --cdp 9229 upload "<selector_input_file>" "<đường_dẫn_tuyệt_đối>"`, chờ 3–5 giây).
4. Điền đồng bộ từ JSON đã xuất:
   - `Trích yếu nội dung văn bản *`: lấy từ `data["trich_yeu"]` (công văn không có `"V/v"`).
   - `Nơi nhận`: tổng hợp từ `data["kinh_gui"]` (nếu là CV/TTr) và `data["noi_nhan"]`.
   - `Thể loại văn bản *`: khớp đúng `data["doc_type"]` (`CV` $\rightarrow$ `Công văn`, `KH` $\rightarrow$ `Kế hoạch`, `BC` $\rightarrow$ `Báo cáo`, `CTr` $\rightarrow$ `Chương trình`...).

### 2. Thiết lập luồng "Người xử lý tiếp theo" (Phân biệt 2 chức danh của đ/c Ngô Hoàng Việt)
*(Kỹ thuật thao tác `z-bandbox` và dropdown `Hành động` xem [zk_dom_playbook.md](../xu-ly-van-ban-den/references/zk_dom_playbook.md) mục 8 — **Lưu ý thực tế:** khi mở rỗng `z-bandbox` sẽ hiện 5 dòng tên ngắn của 5 lãnh đạo; combobox `Hành động` (`Phê duyệt` / `Ký duyệt`) **chỉ được render trên DOM sau khi đã chọn người xử lý** trong `z-bandbox`)*:

- **Luồng 1 cấp — Văn bản của Văn phòng Đảng uỷ (`-CV/VPĐU`, `-BC/VPĐU`, `-TTr/VPĐU`...):**
  + Chọn **`Ngô Hoàng Việt`** $\rightarrow$ Chức danh **`Phó Chánh văn phòng - Văn phòng Đảng uỷ xã Công Hải - Đảng uỷ Xã Công Hải - Tỉnh uỷ Khánh Hoà`** $\rightarrow$ Hành động = **`Ký duyệt`**.
- **Luồng 2 cấp — Văn bản của Đảng uỷ (`-CV/ĐU`, `-KH/ĐU`, `-BC/ĐU`... do Phó Bí thư / Bí thư ký):**
  1. **Dòng 1 (PHẢI hoàn tất 100% trước khi thêm Dòng 2):** Chọn **`Ngô Hoàng Việt`** $\rightarrow$ Chức danh **`Phó Chánh văn phòng - Đảng uỷ Xã Công Hải - Tỉnh uỷ Khánh Hoà`** $\rightarrow$ Hành động = **`Phê duyệt`**.
  2. Chỉ bấm nút **`Chọn người ký theo luồng`** sau khi Dòng 1 đã hiển thị đúng `Phê duyệt` (vì Dòng 1 sẽ chuyển sang chỉ đọc ngay khi bấm).
  3. **Dòng 2:** Mở `z-bandbox` Dòng 2, chọn **`Nguyễn Xuân Hoàng - Phó Bí thư Thường trực`** (hoặc **`Vũ Thị Thuỳ Trang - Bí thư Đảng uỷ`** theo thẩm quyền ký) $\rightarrow$ Hành động = **`Ký duyệt`**.
- **CHỐT CHẶN HUMAN-IN-THE-LOOP:** Trước khi bấm **`Trình ký`**, bắt buộc tóm tắt ngắn gọn (tên tệp `.docx`, trích yếu, nơi nhận, luồng ký 1 cấp hay 2 cấp) để cán bộ xác nhận rồi mới bấm.

### 3. Sửa luồng khi trình ký nhầm hành động (Chỉ làm khi có lệnh cán bộ)
1. Vào **`VĂN BẢN ĐI >> Văn bản ký duyệt >> Chờ xử lý`**, bấm icon **`Trả lại`** (`[title*=Trả]`) $\rightarrow$ tích người nhận trả lại, nhập lý do $\rightarrow$ bấm **`Trả lại`**.
2. Vào **`VĂN BẢN ĐI >> Dự thảo của tôi`**, bấm **`Sửa`** (`[title=Sửa]`) $\rightarrow$ xoá các dòng luồng cũ (`[title*=X]`) $\rightarrow$ thiết lập lại đúng thứ tự Mục 2 $\rightarrow$ chờ xác nhận rồi bấm **`Trình ký`**.
