# KẾ HOẠCH TRIỂN KHAI CHUYÊN VIÊN ẢO CẤP 3 TRÊN MÁY TÍNH RIÊNG
**(Antigravity + Zalo Bot + Tự động hoá ĐHTN `dhtn.dcs.vn`)**

> [!IMPORTANT]
> **Nguyên tắc bất biến (Human-in-the-Loop & Quy chế `07-QC/TW`):**
> - **AI chủ động 90% khâu hậu cần:** Tự quét, tự nhắc việc theo mẫu đã duyệt, tự tải & phân loại báo cáo, tự đối soát số liệu, tự soạn dự thảo `.docx` chuẩn `05-HD/VPTW` và tự chuyển văn bản ĐHTN thuộc quy tắc cố định (Chế độ B).
> - **Cán bộ nắm 100% quyền quyết định:** Tuyệt đối **KHÔNG** tự ý Ban hành, Ký số, Xoá, Trả lại văn bản; **KHÔNG** lưu mật khẩu; **KHÔNG** xử lý văn bản có dấu `MẬT` / `TỐI MẬT` / `TUYỆT MẬT`.

---

## I. KIẾN TRÚC TỔNG THỂ TRÊN MÁY TÍNH RIÊNG

```mermaid
flowchart LR
    subgraph PC["MÁY TÍNH RIÊNG (Bật sáng 07:15 - Tắt Sleep)"]
        direction TB
        AUTO["Antigravity /automation<br/>(Lịch chạy nền theo giờ)"]
        ZBOT["Zalo Bot Polling<br/>(scripts/run_zalo_bot.py)"]
        CHROME["Chrome CDP :9229<br/>(Mo_Chrome_DHTN_AI.bat)"]
        CORE["Core Engine & Skills<br/>(doc_reader, RAG, export_docx, doc_linter)"]
        STORE["Kho Cục bộ & SQLite<br/>(bao_cao_thu_thap/, so_nhiem_vu, dau_moi.json)"]
    end

    DM["Các đầu mối xã<br/>(UBND, MTTQ, BXDĐ, UBKT, 22 CB)"] <-->|"Nhắc BC tuần/tháng + Nhắc nhiệm vụ giao việc<br/>Nộp file báo cáo .docx/.pdf"| ZBOT
    DHTN["Hệ thống ĐHTN<br/>(dhtn.dcs.vn)"] <-->|"Quét & Chuyển Chế độ B<br/>(4-7s/VB, 1 luồng)"| CHROME
    ZBOT <--> STORE
    CHROME <--> CORE
    AUTO --> CORE
    CORE <--> STORE
    CORE -->|"15:00 gửi BC tổng hợp .docx chuẩn 05-HD/VPTW<br/>+ Bản tin ĐHTN & Nhiệm vụ quá hạn"| CB["Đồng chí Việt (Phó Chánh VP)<br/>Zalo & Máy làm việc chính"]
```

### Điểm mạnh của mô hình này
1. **Không phụ thuộc VPS hay mở port mạng:** `run_zalo_bot.py` chạy Long Polling trực tiếp trên máy riêng; Chrome CDP `:9229` mở sẵn phiên ĐHTN đã đăng nhập.
2. **Tận dụng 100% sức mạnh Antigravity + 18 Skills khối Đảng:** Khả năng suy luận sâu, đối soát đa nguồn, hậu kiểm 16 tiêu chí Quality Gate và xử lý ngoại lệ mạnh hơn hẳn chatbot thông thường.
3. **Sạch và ổn định:** Dùng **Zalo Bot API chính thức** cho toàn bộ khâu giao tiếp đầu mối (không sợ khóa nick hay lỗi giao diện Zalo Web); chỉ dùng trình duyệt cho duy nhất `dhtn.dcs.vn`.

---

## II. LỊCH VẬN HÀNH TỰ ĐỘNG HẰNG NGÀY & THEO KỲ

| Khung giờ | Chu kỳ | Tác vụ tự động | Đầu ra / Tương tác với đồng chí Việt |
| :--- | :--- | :--- | :--- |
| **07:15** | T2 – T6 | **Khởi động hệ thống** (Task Scheduler Windows tự mở `start_zalo_bot.bat` và `Mo_Chrome_DHTN_AI.bat`) | Gửi tin Zalo cho đồng chí Việt: *"Máy trực đã sẵn sàng (Zalo Bot: OK, ĐHTN: Đang đăng nhập / Cần đăng nhập lại)"*. |
| **07:30** | T2 – T6 | **Ca 1 — ĐHTN sáng:** Quét `Văn bản chờ xử lý` (`dhtn_scan_new.py --anchor --with-chart --read-pdf`) | Gửi **Bản tin sáng Zalo**: số VB mới, phân luồng đề xuất, các VB cần xin ý kiến/soạn `-CV/ĐU`. |
| **08:00** | T2 – T6 | **Rà soát & Nhắc nhiệm vụ giao việc (`so_nhiem_vu`):** Kiểm tra toàn bộ nhiệm vụ đã giao cho các cơ quan qua `-CV/ĐU`, `-TB/ĐU`, `-KH/ĐU`, `-KL/ĐU`; đối soát chéo xem đơn vị đã có văn bản trả lời chưa | Tự gửi tin nhắn Zalo Bot nhắc các cơ quan có nhiệm vụ **còn 48h / 24h đến hạn**; báo riêng đồng chí Việt danh sách nhiệm vụ **quá hạn** (kèm đề xuất soạn Công văn đôn đốc). |
| **10:00** | T2 – T6 *(riêng Thứ Sáu kèm nhắc BC tuần)* | **Ca 2 — ĐHTN giữa sáng** + **Nhắc Báo cáo tuần đợt 1 (10:00 Thứ Sáu)** / **Báo cáo tháng đợt 1 (10:00 ngày 18)** | Gửi tin Zalo Bot nhắc đợt 1 tới các đầu mối chưa nộp báo cáo tuần/tháng; báo gọn danh sách đã gửi nhắc và các VB ĐHTN phát sinh (nếu có). |
| **Mỗi 1 giờ** | T2 – T6 (08:00–17:00) | **Đồng bộ `Theo dõi văn bản đi` (`dhtn_sync_vb_di.py`):** Dùng **Mốc kép (Dual Watermark)** lùi đệm 1 ngày để lấy VB Đảng uỷ mới ban hành → nạp kho RAG + tự bóc tách Công văn giao việc vào `so_nhiem_vu` + đối soát đóng nhiệm vụ cũ | Tự chạy bù an toàn nếu gián đoạn nhiều ngày/1 tuần; gửi thông báo gọn qua Zalo cho đồng chí Việt khi ghi nhận nhiệm vụ mới hoặc phát hiện VB đầu ra đóng nhiệm vụ cũ. |
| **14:00** | Thứ Sáu (Tuần) / Ngày 20 (Tháng) | **Nhắc Báo cáo đợt 2 (14:00):** Kiểm tra lại thư mục `bao_cao_thu_thap/`, gửi nhắc lần 2 cho các đầu mối vẫn chưa nộp | Ghi log `lich_su_nhac_viec`; nếu **Báo cáo UBND xã** chưa nộp thì cảnh báo riêng đồng chí Việt để đôn đốc kịp trước 15:00. |
| **14:30** | T2 – T6 | **Ca 3 — ĐHTN đầu chiều & Đối soát nhiệm vụ:** Xử lý VB đến buổi chiều, đối soát chéo Văn bản đi (`xu-ly-van-ban-di`) và cập nhật trạng thái các nhiệm vụ giao việc đã có kết quả | Đề xuất `[✔ Hoàn thành]` VB đã có đầu ra; tự đóng trạng thái nhiệm vụ đã nộp đủ sản phẩm; gửi dự thảo `-CV/ĐU` mới nếu có. |
| **15:00** | Thứ Sáu (Tuần) / Ngày 20 (Tháng) | **Tự động tổng hợp Báo cáo (15:00):** Đọc toàn bộ file đã thu thập, chạy skill `bao-cao` / `bao-cao-thang`, hậu kiểm `doc_linter.py` | Xuất tệp `.docx` chuẩn `05-HD/VPTW` vào `van_ban_du_thao/` và **gửi trực tiếp qua Zalo cho đồng chí Việt** (kèm bảng đầu mối đã nộp/thiếu + điểm cần lưu ý). |
| **16:30** | T2 – T6 | **Tổng kết cuối ngày:** Rà soát đầu việc còn treo trên `so_nhiem_vu` và ĐHTN | Gửi **Bản tin cuối ngày Zalo** (gọn 5–10 dòng) trước khi hết giờ hành chính. |

---

## III. THIẾT KẾ CHI TIẾT 4 TRỤ CỘT NGHIỆP VỤ

### Trụ cột 1: Sổ danh bạ đầu mối, Nhắc Báo cáo định kỳ & Nhắc Nhiệm vụ giao việc qua Zalo Bot
1. **Đăng ký 1 lần duy nhất:**
   - Gửi mã QR Zalo Bot của Văn phòng Đảng uỷ cho các đầu mối (UBND xã, Uỷ ban MTTQVN xã, Ban Xây dựng Đảng, UBKT Đảng uỷ, Công an, Quân sự, các chi bộ...).
   - Đầu mối nhắn 1 câu: `/dangky UBND xã` → Bot gửi thông báo cho Admin (đồng chí Việt) xác nhận 1 lần → lưu cố định `chat_id` vào tệp `data/dau_moi_bao_cao.json`.
2. **Cấu trúc tệp `data/dau_moi_bao_cao.json`:**
   ```json
   {
     "ubnd_xa": {
       "ten_don_vi": "Uỷ ban nhân dân xã Công Hải",
       "nguoi_phu_trach": "Văn phòng HĐND và UBND xã",
       "chat_id": "ZALO_CHAT_ID",
       "bat_buoc": true,
       "ky_bao_cao": ["tuan", "thang"],
       "han_nop_tuan": "Thu 6 14:30",
       "han_nop_thang": "Ngay 20 14:30",
       "mau_nhac_bc_dot_1": "Kính gửi {ten_don_vi}, Văn phòng Đảng uỷ xã kính đề nghị đơn vị gửi Báo cáo {ky} trước {han} để kịp tổng hợp lúc 15:00 báo cáo Thường trực Đảng uỷ. Trân trọng!",
       "mau_nhac_bc_dot_2": "Kính nhắc {ten_don_vi}: Hiện đã 14:00, Văn phòng Đảng uỷ chưa nhận được Báo cáo {ky}. Đề nghị đơn vị gửi trực tiếp file (.docx/.pdf) tại khung chat này trước 15:00. Trân trọng!",
       "mau_nhac_nhiem_vu": "Kính gửi {ten_don_vi}, Văn phòng Đảng uỷ xã kính nhắc nhiệm vụ theo {so_hieu_vb} ({ngay_vb}): \"{noi_dung_ngan}\", hạn hoàn thành {han_hoan_thanh}. Đề nghị đơn vị quan tâm triển khai, gửi kết quả đúng hạn. Trân trọng!"
     }
   }
   ```
3. **Nhắc nhở nhiệm vụ theo Văn bản giao việc (`-CV/ĐU`, `-TB/ĐU`, `-KH/ĐU`, `-KL/ĐU`):**
   - **Nguồn dữ liệu:** Mọi nhiệm vụ giao cho các cơ quan khác (UBND xã, MTTQ, Ban Xây dựng Đảng, UBKT, Công an, Quân sự, các chi bộ...) được tự động trích xuất từ văn bản giao việc khi ban hành/quét ĐHTN (hoặc cán bộ thêm nhanh bằng lệnh Zalo `/giao_viec`) và lưu vào bảng `so_nhiem_vu` (gồm: `ma_don_vi`, `so_hieu_vb`, `noi_dung`, `han_hoan_thanh`, `trang_thai`, `lan_nhac`).
   - **Đối soát chéo trước khi nhắc (tránh nhắc nhầm):** Trước khi gửi tin lúc **08:00**, hệ thống kiểm tra xem cơ quan đã gửi văn bản báo cáo kết quả qua ĐHTN hoặc Zalo Bot chưa. Nếu đã có kết quả → không nhắc, chuyển sang báo đồng chí Việt xác nhận đóng nhiệm vụ.
   - **Ngưỡng nhắc chuẩn 3 cấp:**
     + **Trước hạn 48h / 24h (08:00 sáng):** Tự gửi tin Zalo Bot nhắc lịch sự đúng đầu mối theo `mau_nhac_nhiem_vu` (nêu rõ số hiệu văn bản giao việc + hạn).
     + **Đúng ngày đến hạn (08:00 sáng):** Gửi nhắc lần cuối cho đầu mối.
     + **Quá hạn:** Báo đỏ trực tiếp lên Zalo đồng chí **Việt**, kèm đề xuất soạn sẵn **Công văn đôn đốc (`-CV/ĐU`)** nếu quá hạn từ 2 ngày trở lên.
4. **Chống spam & an toàn giao tiếp:**
   - Bảng SQLite `bao_cao_ky_theo_doi` và `so_nhiem_vu` lưu chặt dấu vết đã nhắc; đơn vị đã nộp báo cáo/kết quả sẽ **tự động dừng nhắc ngay**. Mỗi kỳ báo cáo nhắc tối đa **2 đợt (10:00 và 14:00)** đúng mẫu đã duyệt.

---

### Trụ cột 2: Tự động Thu gom Báo cáo & Tổng hợp thành Báo cáo chuẩn
1. **Tự động thu gom & phân loại khi đầu mối gửi file cho Zalo Bot:**
   - Khi nhận tệp `.docx` / `.pdf` từ một `chat_id` đã đăng ký:
     1. Quét nhanh chốt chặn `[MẬT]` (`check_secret_document`) → nếu phát hiện dấu Mật, **xóa file ngay lập tức**, không lưu và cảnh báo đầu mối không gửi tài liệu Mật qua Zalo.
     2. Tự động lưu vào đúng thư mục kỳ: `data/bao_cao_thu_thap/2026/tuan_50/UBND_xa_BC_tuan50.docx`.
     3. Cập nhật trạng thái đầu mối → `DA_NOP` và tự động nhắn xác nhận: *"✅ Văn phòng Đảng uỷ đã tiếp nhận tệp `...` của Uỷ ban nhân dân xã cho kỳ Tuần 50."*
2. **Kích hoạt tự động tổng hợp lúc 15:00 & gửi Zalo cho đồng chí Việt:**
   - Đúng **15:00 Thứ Sáu** (Báo cáo tuần) hoặc **15:00 ngày 20** (Báo cáo tháng):
     1. Kiểm tra chốt chặn: **Có Báo cáo UBND xã chưa?** (Nếu vẫn thiếu lúc 15:00 → dừng tổng hợp và nhắn khẩn cho đồng chí Việt; không tự bịa số liệu UBND xã).
     2. Đọc toàn bộ tệp trong thư mục kỳ bằng `scripts/doc_reader.py`.
     3. Đối soát số liệu gốc, số liệu luỹ kế kỳ trước và chỉ tiêu chính thức tại [references/tong_quan_xa_cong_hai.md](references/tong_quan_xa_cong_hai.md) + kho Hybrid RAG.
     4. Áp dụng đúng skill [bao-cao](.agents/skills/bao-cao/SKILL.md) hoặc [bao-cao-thang](.agents/skills/bao-cao-thang/SKILL.md).
     5. Xuất tệp `.docx` chuẩn `05-HD/VPTW` vào `van_ban_du_thao/2026/Bao_cao/` (đặt tên rút gọn chuẩn `AGENTS.md`, không ghi đè tệp cũ).
     6. Chạy hậu kiểm 100% bằng `doc_linter.py` → **gửi trực tiếp qua Zalo cho đồng chí Việt** (tệp/link tải `.docx` + bảng thống kê đầu mối đã nộp/còn thiếu + các số liệu nổi bật cần lưu ý).

---

### Trụ cột 3: Định kỳ vào Hệ thống ĐHTN (`dhtn.dcs.vn`) Xử lý Văn bản
Tuân thủ tuyệt đối skill [xu-ly-van-ban-den](.agents/skills/xu-ly-van-ban-den/SKILL.md) và [xu-ly-van-ban-di](.agents/skills/xu-ly-van-ban-di/SKILL.md):

1. **Cơ chế kỹ thuật an toàn trên máy riêng:**
   - Sử dụng [scripts/Mo_Chrome_DHTN_AI.bat](scripts/Mo_Chrome_DHTN_AI.bat) (CDP cổng `9229`) + [scripts/dhtn_scan_new.py](scripts/dhtn_scan_new.py) với `--anchor` (lưu mốc văn bản đã quét để không quét lại từ đầu), `--with-chart`, `--read-pdf`.
   - **Nhịp độ tự nhiên (Human-Paced Throttling):** Chỉ chạy **01 luồng tuần tự**, nghỉ **4–7 giây** giữa mỗi văn bản.
   - **Kiểm tra phiên đăng nhập:** Trước mỗi ca quét, kiểm tra xem trang ĐHTN còn đang đăng nhập hay bị đẩy ra màn hình Login. Nếu hết phiên → **dừng ngay và nhắn Zalo báo cán bộ đăng nhập lại** (không tự động nhập mật khẩu).
2. **Phân cấp quyền tự động theo Chế độ B (Bán tự động có kiểm soát):**

| Phân loại văn bản đến | Hành động tự động của Agent | Cán bộ cần làm |
| :--- | :--- | :--- |
| **Văn bản phối hợp / Nhận để biết** (Biểu đồ luồng XANH LÁ / XÁM) | Chuyển chuyên viên mảng phụ trách theo dõi (Katơr Vế / Mai Thị Thuỷ / Lê Thị Bích Thuỷ) → bấm `[✔ Hoàn thành]` → báo trong bản tin Zalo | Chỉ xem qua bản tin |
| **Văn bản đã có Văn bản đi trả lời** (Đối soát 3 tầng khớp số hiệu & nội dung) | Ghi nhận số hiệu VB đi → báo bản tin & đề xuất/bấm `[✔ Hoàn thành]` | Xác nhận gọn |
| **Văn bản giao chuyên viên VPĐU rõ mảng & rõ hạn** | Điền Pop-up `Chuyển văn bản` (xóa sạch mẫu cũ, nhập bút phê chuẩn, đặt hạn sớm hơn cấp trên 2–3 ngày) → chuyển đúng chuyên viên mảng cố định | Nắm qua bản tin |
| **Văn bản giao UBND xã / MTTQ xã** | **KHÔNG** chỉ chuyển trên ĐHTN → Tự kích hoạt skill `cong-van`, soạn sẵn **01 Công văn giao việc (`-CV/ĐU`)** duy nhất (nguyên tắc 1-1), xuất `.docx` + ghi vào `so_nhiem_vu` | Duyệt tệp `.docx` & trình ký |
| **Văn bản CĐS / Đề án 06 / BCĐ 57** | Đọc toàn văn PDF, tóm tắt đầu việc & đối chiếu Báo cáo BCĐ 57 → **DỪNG CHỜ Ý KIẾN** Phó Chánh VP (không giao chuyên viên khác) | Cho định hướng xử lý |
| **Văn bản không ghi hạn / Trình Bí thư / Chưa rõ chủ trì** | Đọc toàn văn PDF, phân tích phương án → **DỪNG CHỜ XÁC NHẬN** qua Zalo | Trả lời phương án trên Zalo |
| **Văn bản có dấu `MẬT` / `TỐI MẬT`** | **DỪNG ĐỌC NGAY LẬP TỨC**, không lưu cache, không trích nội dung lên Zalo → chỉ báo số hiệu để cán bộ tự xử lý | Tự xử lý trực tiếp |

---

### Trụ cột 4: Đồng bộ Máy riêng ↔ Máy làm việc chính của Cán bộ
- **Thư mục dự thảo (`van_ban_du_thao/`):** Đồng bộ tự động qua **OneDrive / Google Drive Desktop** (hoặc thư mục chia sẻ mạng LAN cơ quan) để ngay khi máy riêng xuất xong `.docx`, máy chính của cán bộ mở lên xem/sửa được tức thì.
- **Điều khiển từ xa qua Zalo Bot:** Khi cán bộ không ngồi trước máy riêng, chỉ cần nhắn Zalo Bot các lệnh ngắn (chỉ chấp nhận từ `ADMIN_ZALO_IDS`):
  - `/quet_dhtn` → Quét ĐHTN ngay lập tức.
  - `/trang_thai_bc` → Xem bảng đầu mối đã nộp / chưa nộp báo cáo kỳ này.
  - `/nhac_bc` → Gửi nhắc bổ sung tới các đầu mối còn thiếu.
  - `/tong_hop_bc` → Kích hoạt tổng hợp báo cáo ngay và gửi Zalo cho đồng chí Việt.
  - `/nhiem_vu` → Xem danh sách nhiệm vụ giao việc đang theo dõi / sắp đến hạn / quá hạn.
  - `/giao_viec <Đơn vị> | <Số VB> | <Nội dung> | <Hạn dd/mm/yyyy>` → Ghi nhanh 01 nhiệm vụ giao việc vào sổ để hệ thống tự động theo dõi & nhắc hạn.

---

## IV. CÁC HẠNG MỤC KỸ THUẬT CẦN XÂY DỰNG / NÂNG CẤP

| STT | Tệp / Thành phần | Hành động | Mô tả cụ thể |
| :-: | :--- | :--- | :--- |
| 1 | `data/dau_moi_bao_cao.json` | Tạo mới | Sổ danh bạ đầu mối (`chat_id`, đơn vị, cờ `bat_buoc`, hạn nộp, mẫu tin nhắc chuẩn). |
| 2 | `server/services/report_collector.py` | Tạo mới | Quản lý kỳ báo cáo (`bao_cao_ky_theo_doi`) & **theo dõi nhiệm vụ giao việc (`so_nhiem_vu`)** trong SQLite; lưu & phân loại file `.docx`/`.pdf` nhận từ Zalo Bot; chống spam nhắc việc; gửi tin nhắc báo cáo (10:00, 14:00) & nhắc nhiệm vụ giao việc (08:00). |
| 3 | `server/routers/zalo_webhook.py` | Nâng cấp | Bổ sung luồng `/dangky`, tự động nhận diện file báo cáo/kết quả nhiệm vụ gửi vào Bot (gọi `report_collector.py`), và các lệnh điều khiển Admin (`/quet_dhtn`, `/trang_thai_bc`, `/nhac_bc`, `/tong_hop_bc`, `/nhiem_vu`, `/giao_viec`). |
| 4 | `scripts/dhtn_sync_vb_di.py` | Tạo mới | Script đồng bộ `Theo dõi văn bản đi` định kỳ 1 tiếng/lần với **Mốc kép (Dual Watermark)** (`dhtn_sync_state` + `dhtn_vb_di_processed`), tự động chạy bù khi gián đoạn nhiều ngày/1 tuần, nạp RAG + tự trích xuất Công văn giao việc vào `so_nhiem_vu` + gợi ý đóng nhiệm vụ cũ. |
| 5 | `scripts/start_may_truc.bat` | Tạo mới | Script khởi động 1 chạm khi mở máy buổi sáng (tự bật `Mo_Chrome_DHTN_AI.bat` + `run_zalo_bot.py` + nhắn Zalo báo máy trực sẵn sàng). |
| 6 | Lịch Antigravity (`/automation`) | Thiết lập | Tạo các lịch chạy nền cố định: `07:30` (ĐHTN ca 1), `08:00` (nhắc nhiệm vụ giao việc), `10:00` (ĐHTN ca 2 + nhắc BC đợt 1), `14:00` (nhắc BC đợt 2), `14:30` (ĐHTN ca 3), `15:00` (tổng hợp BC gửi Zalo đồng chí Việt), `16:30` (tổng kết ngày). |

---

## V. LỘ TRÌNH TRIỂN KHAI 4 GIAI ĐOẠN

- **Giai đoạn 1 — Chuẩn bị máy tính riêng (1–2 ngày):**
  - Cài đặt môi trường (`setup.ps1`), tắt chế độ Sleep/Hibernate, gắn `start_may_truc.bat` vào Windows Startup, đăng nhập sẵn ĐHTN trên Chrome CDP `:9229`, cấu hình đồng bộ thư mục `van_ban_du_thao/`.
- **Giai đoạn 2 — Thí điểm Zalo Bot thu gom báo cáo (Tuần 1):**
  - Cho 3–5 đầu mối nòng cốt (trước tiên là Văn phòng HĐND-UBND xã, Ban Xây dựng Đảng, UBKT, MTTQ) quét QR đăng ký với Zalo Bot.
  - Chạy chế độ **"Nhắc thử về riêng cán bộ duyệt trước"** trong 1 tuần để hiệu chỉnh câu chữ nhắc việc và kiểm tra tự động lưu file + tổng hợp báo cáo tuần.
- **Giai đoạn 3 — Kích hoạt ĐHTN định kỳ Chế độ B (Tuần 2):**
  - Chạy lịch quét ĐHTN tự động 3 ca/ngày (`07:30`, `10:00`, `14:30`).
  - Tuần đầu chỉ bật chế độ **Đọc + Phân tích + Soạn sẵn dự thảo `-CV/ĐU` + Gửi bản tin Zalo** (chưa tự bấm nút chuyển); sau 1 tuần kiểm chứng độ chính xác 100% mới mở quyền tự bấm chuyển các luồng cố định theo Chế độ B.
- **Giai đoạn 4 — Vận hành khép kín toàn xã (Tuần 3–4):**
  - Mở rộng danh bạ Zalo Bot ra toàn bộ 22 chi bộ & 01 Đảng bộ Quân sự xã.
  - Vận hành ổn định chu trình khép kín: *Sáng mở máy → Tự quét ĐHTN → Tự nhắc & gom báo cáo → Tự xuất dự thảo chuẩn `05-HD/VPTW` → Cán bộ kiểm duyệt*.

---

## VI. 03 ĐIỂM CẦN CÁN BỘ CHỐT TRƯỚC KHI BẮT ĐẦU CODE

1. **Phạm vi đầu mối gửi báo cáo qua Zalo Bot:** Cán bộ muốn triển khai trước cho **khối cơ quan cấp xã** (UBND, MTTQ, Ban XDĐ, UBKT, Công an, Quân sự) hay gồm luôn **22 chi bộ + Đảng bộ Quân sự xã** ngay từ đầu?
2. **Mức tự động nhắn nhắc việc giai đoạn đầu:** Cho Bot **tự gửi thẳng** theo mẫu duyệt sẵn đúng giờ hẹn, hay tuần đầu **gửi nháp về Zalo của cán bộ bấm xác nhận** rồi Bot mới phát đi?
3. **Mức tự động thao tác trên ĐHTN:** Giai đoạn đầu chỉ **quét + đọc PDF + soạn sẵn `-CV/ĐU` + báo Zalo** (an toàn 100%), hay bật luôn **tự bấm chuyển chuyên viên mảng cố định** theo Chế độ B?
