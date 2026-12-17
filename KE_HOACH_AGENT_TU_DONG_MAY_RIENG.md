# KẾ HOẠCH TRIỂN KHAI CHUYÊN VIÊN ẢO CẤP 3 — KIẾN TRÚC HỢP NHẤT 2 TẦNG
**(VPS 24/7 làm Trung tâm Dữ liệu & Zalo Bot + Máy tính riêng làm Cánh tay ĐHTN `dhtn.dcs.vn` & AI Cấp 3)**

> [!IMPORTANT]
> **Nguyên tắc bất biến (Human-in-the-Loop & Quy chế `07-QC/TW`):**
> - **AI chủ động 90% khâu hậu cần:** Tự nhắc việc lọc người đã nộp, tự thu gom & phân loại báo cáo, tự quét ĐHTN & đối soát văn bản đi, tự soạn dự thảo `.docx` chuẩn `05-HD/VPTW` và hậu kiểm `doc_linter.py`.
> - **Cán bộ nắm 100% quyền quyết định:** Tuyệt đối **KHÔNG** tự ý Ban hành, Ký số, Xoá, Trả lại văn bản; **KHÔNG** lưu mật khẩu; **KHÔNG** xử lý văn bản có dấu `MẬT` / `TỐI MẬT` / `TUYỆT MẬT`.
> - **Không xung đột hạ tầng:** Giữ **01 Zalo Bot duy nhất** và **01 CSDL gốc duy nhất (`chuyen_vien_ao.db`)** trên VPS; không chạy song song 2 tiến trình Long Polling và không tách đôi cơ sở dữ liệu.

---

## I. KIẾN TRÚC TỔNG THỂ HỢP NHẤT 2 TẦNG (VPS + MÁY TÍNH RIÊNG)

```mermaid
flowchart LR
    subgraph VPS["TẦNG 1: VPS 45.119.82.227 (Chạy 24/7 — Nguồn dữ liệu & Giao tiếp duy nhất)"]
        direction TB
        WEB["Web Công Hải Số + Cổng nộp BC nhanh 1 chạm"]
        ZBOT["01 Zalo Bot duy nhất (OTP, Nhắc việc, Thu file, Lệnh Admin)"]
        SCHED["scheduler_service.py (Hợp nhất toàn bộ lịch nhắc việc)"]
        DB["chuyen_vien_ao.db (Single Source of Truth: danh_ba, so_nhiem_vu, bao_cao_ky, RAG)"]
    end

    subgraph PC["TẦNG 2: MÁY TÍNH RIÊNG (07:15 - 17:00 — Cánh tay ĐHTN & AI Cấp 3)"]
        direction TB
        CHROME["Chrome CDP :9229 (dhtn_scan_new + dhtn_sync_vb_di)"]
        AUTO["Antigravity /automation + 18 Skills + export_docx + doc_linter"]
        LOCAL["State cục bộ ĐHTN (dhtn_sync_state, dhtn_vb_di_processed)"]
    end

    DM["Các đầu mối xã (Đợt 1: 06 cơ quan xã; Đợt 2: 22 CB + 01 ĐB Quân sự)"] <-->|"Nhắc việc + Nộp file qua Zalo hoặc Link Web 1 chạm"| ZBOT
    DM <-->|"Dự phòng 1 chạm khi Zalo không trả file_url"| WEB
    ZBOT <--> DB
    WEB <--> DB
    SCHED <--> DB
    PC <-->|"REST API bảo mật: kéo BC đã nộp, đẩy nhiệm vụ mới, đẩy .docx & RAG"| VPS
    CHROME <-->|"Quét & Chuyển Chế độ B (4-7s/VB, 1 luồng)"| DHTN["Hệ thống ĐHTN (dhtn.dcs.vn)"]
    CHROME <--> AUTO
    AUTO <--> LOCAL
    VPS -->|"Gửi Bản tin ĐHTN, Nhắc hạn & Link tải .docx chuẩn 05-HD/VPTW"| CB["Đồng chí Việt (Phó Chánh VP) — Zalo & Máy chính"]
```

### Điểm mạnh của Kiến trúc Hợp nhất 2 tầng (khắc phục 5 rủi ro kỹ thuật)
1. **Không xung đột Zalo Bot Token:** Chỉ VPS chạy `zalo_bot_service.py` 24/7 — không xảy ra tranh chấp `getUpdates`, đảm bảo OTP đăng nhập Web Công Hải Số hoạt động liên tục cả buổi tối và cuối tuần.
2. **Không tách đôi CSDL (Single Source of Truth):** Mọi dữ liệu (`danh_ba_can_bo`, `so_nhiem_vu`, `dau_moi_bao_cao`, `bao_cao_ky_theo_doi`, kho RAG) quy về duy nhất `chuyen_vien_ao.db` trên VPS. Máy riêng chỉ giữ state checkpoint ĐHTN và đồng bộ 2 chiều với VPS qua REST API bảo mật + `scripts/push_rag_to_vps.py`.
3. **Không trùng lặp tin nhắn (chống spam):** Toàn bộ lịch nhắc việc định kỳ nằm tập trung tại `scheduler_service.py` trên VPS; Antigravity `/automation` trên máy riêng chỉ phụ trách **quét ĐHTN** và **tổng hợp AI lúc 15:00**.
4. **Thu gom file chắc chắn 100% (Kênh kép):** Kết hợp nhận file qua Zalo Bot và **Cổng nộp báo cáo nhanh 1 chạm trên Web VPS** (link token 48h gắn sẵn trong tin nhắn nhắc) để khắc phục triệt để hạn chế Zalo Bot API đôi lúc không trả `file_url`.
5. **Tận dụng 100% sức mạnh Antigravity + 18 Skills khối Đảng:** Máy riêng thực hiện các tác vụ suy luận sâu (đối soát đa nguồn, tổng hợp Báo cáo tuần/tháng, soạn `-CV/ĐU`, hậu kiểm `doc_linter.py`) rồi đẩy `.docx` lên VPS/Google Drive.

---

## II. LỊCH VẬN HÀNH TỰ ĐỘNG HỢP NHẤT (PHÂN VAI RÕ VPS ↔ MÁY RIÊNG)

| Khung giờ | Chu kỳ | Nơi chạy | Tác vụ tự động | Đầu ra / Tương tác với đồng chí Việt |
| :--- | :--- | :---: | :--- | :--- |
| **01:00** | Hằng ngày | **VPS** | **Sao lưu đêm tự động (`backup_service.py`)** | Sao lưu SQLite WAL nén `.db.gz` đẩy Google Drive, giữ 30 ngày. |
| **07:15** | T2 – T6 | **Máy riêng** | **Khởi động máy trực (`start_may_truc.bat`)** | Mở Chrome CDP `:9229`, kiểm tra phiên đăng nhập ĐHTN và kết nối API VPS → gửi tin Zalo báo đồng chí Việt tình trạng sẵn sàng. |
| **07:30** | T2 – T6 | **VPS + Máy riêng** | **VPS:** Bản tin `so_nhiem_vu` sáng (`scheduler_service.py`)<br/>**Máy riêng:** Ca 1 ĐHTN sáng (`dhtn_scan_new.py --anchor --with-chart --read-pdf`) | Gửi **Bản tin sáng Zalo**: tổng hợp nhiệm vụ đến hạn/quá hạn + số VB ĐHTN mới, phân luồng đề xuất, dự thảo `-CV/ĐU` (nếu có). |
| **08:00** | T2 – T6 *(riêng ngày 23 kèm nhắc NQ57)* | **VPS** | **Nhắc nhiệm vụ giao việc (`so_nhiem_vu`):** Đối soát chéo nhiệm vụ còn hạn 48h / 24h / đến hạn trong ngày (bỏ qua việc đã đóng); riêng **ngày 23 hằng tháng** gửi nhắc cập nhật số liệu CĐS NQ57 trước ngày 25 | Tự gửi tin Zalo Bot nhắc đúng đầu mối (kèm link nộp kết quả); báo riêng đồng chí Việt danh sách nhiệm vụ **quá hạn** (gợi ý soạn `-CV/ĐU` đôn đốc nếu quá hạn từ 2 ngày). |
| **10:00** | T2 – T6 *(T6 nhắc BC tuần; ngày 18 nhắc BC tháng)* | **VPS + Máy riêng** | **VPS:** Nhắc Báo cáo đợt 1 (chỉ gửi các đầu mối `trang_thai != DA_NOP`)<br/>**Máy riêng:** Ca 2 ĐHTN giữa sáng | Gửi tin Zalo nhắc đợt 1 (kèm link nộp nhanh 1 chạm); báo gọn danh sách đã nhắc và VB ĐHTN phát sinh. |
| **Mỗi 1 giờ** | T2 – T6 (08:00–17:00) | **Máy riêng** | **Đồng bộ `Theo dõi văn bản đi` (`dhtn_sync_vb_di.py`):** Mốc kép (Dual Watermark) lùi đệm 1 ngày → nạp RAG (`push_rag_to_vps.py`) + bóc tách giao việc đẩy vào `so_nhiem_vu` VPS + đối soát đóng nhiệm vụ cũ | Tự chạy bù an toàn nếu máy nghỉ nhiều ngày; báo gọn qua Zalo khi ghi nhận nhiệm vụ mới hoặc phát hiện VB đầu ra đóng nhiệm vụ cũ. |
| **14:00** | Thứ Sáu (Tuần) / Ngày 20 (Tháng) | **VPS** | **Nhắc Báo cáo đợt 2:** Chỉ nhắc các đầu mối vẫn chưa nộp (`!= DA_NOP`) | Ghi log `lich_su_nhac_nho`; nếu **Báo cáo UBND xã** vẫn chưa nộp thì cảnh báo riêng đồng chí Việt để đôn đốc kịp trước 15:00. |
| **14:30** | T2 – T6 | **Máy riêng** | **Ca 3 ĐHTN đầu chiều & Đối soát nhiệm vụ:** Xử lý VB đến buổi chiều, đối soát chéo Văn bản đi (`xu-ly-van-ban-di`) và đồng bộ trạng thái đóng nhiệm vụ về VPS | Báo VB đã có đầu ra (đề xuất/bấm `[✔ Hoàn thành]`); gửi dự thảo `-CV/ĐU` mới nếu có. |
| **15:00** | Thứ Sáu (Tuần) / Ngày 20 (Tháng) | **Máy riêng** | **Tự động tổng hợp Báo cáo:** Kéo toàn bộ tệp đã thu gom từ VPS → kiểm tra chốt chặn UBND xã → chạy skill `bao-cao` / `bao-cao-thang` → hậu kiểm `doc_linter.py` | Xuất `.docx` chuẩn `05-HD/VPTW` vào `van_ban_du_thao/` → đẩy lên VPS & Google Drive → **gửi Hyperlink tải trực tiếp qua Zalo cho đồng chí Việt** (kèm bảng đầu mối đã nộp/thiếu + lưu ý số liệu). |
| **16:30** | T2 – T6 | **VPS** | **Tổng kết cuối ngày (`check_afternoon_overdue`):** Rà soát đầu việc còn treo / quá hạn trong ngày trên `so_nhiem_vu` | Gửi **Bản tin cuối ngày Zalo** (gọn 5–10 dòng) trước khi hết giờ hành chính. |

---

## III. THIẾT KẾ CHI TIẾT 4 TRỤ CỘT NGHIỆP VỤ

### Trụ cột 1: Quản trị Đầu mối trong SQLite, Nhắc Báo cáo lọc `DA_NOP` & Nhắc Nhiệm vụ giao việc (Trên VPS)
1. **Hợp nhất danh bạ trong SQLite (không tạo file JSON rời):**
   - Tái sử dụng trực tiếp bảng `danh_ba_can_bo` (đã có `zalo_chat_id`, `co_quan`, `so_dien_thoai` và luồng liên kết tự động bằng SĐT trong `zalo_webhook.py`).
   - Bổ sung 02 bảng mới trong `chuyen_vien_ao.db`:
     - **`dau_moi_bao_cao`:** `ma_don_vi`, `ten_don_vi`, `can_bo_id` (khóa ngoại tới `danh_ba_can_bo`), `bat_buoc` (UBND xã = `1`), `ky_bao_cao` (`tuan,thang`), `mau_nhac_dot_1`, `mau_nhac_dot_2`, `active`.
     - **`bao_cao_ky_theo_doi`:** `ky_id` (VD: `2026-W50`, `2026-M12`), `ma_don_vi`, `trang_thai` (`CHUA_NOP` / `DA_NOP`), `file_path`, `ngay_nop`, `upload_token` (token 48h cho cổng nộp nhanh), `lan_nhac`.
2. **Phạm vi cuốn chiếu 2 đợt:**
   - **Đợt 1 (Tuần 1–2):** 06 đầu mối khối cơ quan cấp xã: **UBND xã** *(bắt buộc)*, **Uỷ ban MTTQVN xã**, **Ban Xây dựng Đảng**, **Cơ quan UBKT**, **Công an xã**, **Ban CHQS xã**.
   - **Đợt 2 (Tuần 3–4):** Mở rộng ra **22 chi bộ trực thuộc và 01 Đảng bộ Quân sự xã**.
3. **Nhắc nhiệm vụ theo Văn bản giao việc (`-CV/ĐU`, `-TB/ĐU`, `-KH/ĐU`, `-KL/ĐU`):**
   - Nguồn dữ liệu tự động từ WF2, `dhtn_sync_vb_di.py` (đẩy API lên VPS) hoặc lệnh nhanh `/giao_viec` của Admin.
   - **Đối soát chéo trước khi nhắc:** Bỏ qua các nhiệm vụ đã có trạng thái hoàn thành hoặc đã có VB báo cáo kết quả.
   - **Ngưỡng nhắc 3 cấp (08:00 sáng):** Trước hạn 48h/24h (nhắc đầu mối) → Đúng ngày đến hạn (nhắc lần cuối) → Quá hạn (báo đỏ đồng chí Việt, quá hạn $\ge 2$ ngày đề xuất soạn `-CV/ĐU` đôn đốc).
4. **Cơ chế chống spam & Chạy thử an toàn (`REMINDER_DRY_RUN`):**
   - Đơn vị đã có trạng thái `DA_NOP` **tự động dừng nhắc ngay**; mỗi kỳ nhắc tối đa 2 đợt (`10:00` và `14:00`).
   - Tuần đầu bật `REMINDER_DRY_RUN=true` để toàn bộ tin nhắc gửi về riêng Zalo đồng chí Việt duyệt câu chữ trước khi phát đi thật.

---

### Trụ cột 2: Thu gom Báo cáo Kênh kép & Tổng hợp Báo cáo chuẩn `05-HD/VPTW`
1. **Thu gom file Kênh kép trên VPS (khắc phục giới hạn Zalo Bot API):**
   - **Kênh 1 (Zalo Bot):** Khi đầu mối gửi `.docx`/`.pdf` vào Zalo Bot và có `file_url` → VPS tải về, quét chốt chặn `[MẬT]` (`check_secret_document`), lưu vào `data/bao_cao_thu_thap/<năm>/<kỳ>/<ma_don_vi>_<ten_file>`, cập nhật `DA_NOP` và nhắn xác nhận `✅ Đã tiếp nhận`. Nếu phát hiện dấu Mật → **xoá tệp ngay lập tức** và cảnh báo đầu mối.
   - **Kênh 2 (Cổng nộp nhanh 1 chạm — Dự phòng chắc chắn 100%):** Ngay trong tin nhắc Zalo có gắn link `http://45.119.82.227/nop-bao-cao?token=<upload_token>` (hết hạn sau 48h, không cần nhập OTP). Đầu mối bấm link chọn file trong 5 giây → đi qua đúng quy trình quét `[MẬT]`, lưu thư mục kỳ, đánh dấu `DA_NOP` và gửi tin nhắn Zalo xác nhận.
2. **Tổng hợp tự động lúc 15:00 trên Máy riêng (Antigravity + 18 Skills):**
   - Đúng **15:00 Thứ Sáu** (Báo cáo tuần) hoặc **15:00 ngày 20** (Báo cáo tháng):
     1. Máy riêng gọi API VPS lấy danh sách trạng thái và tải toàn bộ tệp báo cáo đã nộp trong kỳ.
     2. **Chốt chặn cứng:** Kiểm tra **đã có Báo cáo UBND xã chưa?** Nếu thiếu → dừng tổng hợp và nhắn khẩn cho đồng chí Việt (tuyệt đối không tự suy đoán số liệu UBND xã).
     3. Đọc toàn bộ tệp bằng `scripts/doc_reader.py`; đối soát số liệu gốc, luỹ kế kỳ trước và chỉ tiêu tại [references/tong_quan_xa_cong_hai.md](references/tong_quan_xa_cong_hai.md) + kho Hybrid RAG.
     4. Chạy skill [bao-cao](.agents/skills/bao-cao/SKILL.md) hoặc [bao-cao-thang](.agents/skills/bao-cao-thang/SKILL.md), xuất `.docx` chuẩn `05-HD/VPTW` vào `van_ban_du_thao/2026/Bao_cao/` (đặt tên rút gọn chuẩn `AGENTS.md`, không ghi đè file cũ).
     5. Chạy hậu kiểm `doc_linter.py` → tải lên VPS + Google Drive → gửi **Hyperlink tải `.docx`** qua Zalo cho đồng chí Việt kèm bảng đầu mối đã nộp/còn thiếu và các điểm cần lưu ý.

---

### Trụ cột 3: Tự động hoá Hệ thống ĐHTN (`dhtn.dcs.vn`) trên Máy riêng
Tuân thủ tuyệt đối skill [xu-ly-van-ban-den](.agents/skills/xu-ly-van-ban-den/SKILL.md) và [xu-ly-van-ban-di](.agents/skills/xu-ly-van-ban-di/SKILL.md):

1. **Kỹ thuật an toàn:**
   - Dùng [scripts/Mo_Chrome_DHTN_AI.bat](scripts/Mo_Chrome_DHTN_AI.bat) (CDP `:9229`) + [scripts/dhtn_scan_new.py](scripts/dhtn_scan_new.py) (`--anchor --with-chart --read-pdf`) + [scripts/dhtn_sync_vb_di.py](scripts/dhtn_sync_vb_di.py) *(đã có sẵn 693 dòng, bổ sung đẩy API lên VPS)*.
   - **Nhịp độ tự nhiên:** Chỉ **01 luồng tuần tự**, nghỉ **4–7 giây/văn bản**.
   - **Kiểm tra phiên đăng nhập:** Nếu bị đẩy ra màn hình Login → **dừng ngay và nhắn Zalo báo cán bộ tự đăng nhập lại** (không lưu/nhập mật khẩu).
2. **Phân cấp lộ trình từ Chế độ A+ (Tuần 1) → Chế độ B có kiểm soát (Từ Tuần 2):**

| Phân loại văn bản đến | Tuần 1 (Chế độ A+ — Chỉ đọc & tham mưu) | Từ Tuần 2 (Chế độ B — Bán tự động có kiểm soát) |
| :--- | :--- | :--- |
| **VB phối hợp / Nhận để biết** (luồng XANH LÁ / XÁM) | Quét, phân loại đúng chuyên viên, báo bản tin Zalo | Tự chuyển chuyên viên mảng phụ trách → bấm `[✔ Hoàn thành]` → báo bản tin |
| **VB đã có Văn bản đi trả lời** (khớp đối soát 3 tầng) | Ghi nhận số hiệu VB đi, đề xuất đóng trong bản tin | Tự ghi nhận số hiệu VB đi → bấm `[✔ Hoàn thành]` → báo bản tin |
| **VB giao chuyên viên VPĐU rõ mảng & rõ hạn** | Đề xuất bút phê, chuyên viên & hạn trong bản tin | Sau khi kiểm chứng 100% đúng mảng (Katơr Vế / Mai Thị Thuỷ / Lê Thị Bích Thuỷ), mở quyền chuyển có whitelist cứng + `--dry-run` |
| **VB giao UBND xã / MTTQ xã** | Tự kích hoạt skill `cong-van`, soạn sẵn **01 `-CV/ĐU`** (nguyên tắc 1-1), xuất `.docx` đẩy VPS/Zalo | Giữ nguyên: **luôn chờ đồng chí Việt duyệt `.docx` & trình ký** |
| **VB CĐS / Đề án 06 / BCĐ 57** | Đọc PDF, đối chiếu Báo cáo BCĐ 57 → **DỪNG CHỜ Ý KIẾN** đồng chí Việt | Giữ nguyên: **không giao chuyên viên khác, luôn dừng chờ ý kiến** |
| **VB không hạn / Trình Bí thư / Chưa rõ chủ trì** | Phân tích phương án → **DỪNG CHỜ XÁC NHẬN** qua Zalo | Giữ nguyên: **luôn dừng chờ xác nhận** |
| **VB có dấu `MẬT` / `TỐI MẬT`** | **DỪNG ĐỌC NGAY LẬP TỨC**, không lưu cache, chỉ báo số hiệu | Giữ nguyên: **tuyệt đối không xử lý** |

---

### Trụ cột 4: Điều khiển từ xa qua Zalo Bot & Đồng bộ Máy chính
- **Thư mục dự thảo (`van_ban_du_thao/`):** Đồng bộ song song qua **VPS Download Link** (bấm tải ngay trên Zalo/Web) + **Google Drive / OneDrive** để máy chính mở sửa tức thì.
- **Lệnh điều khiển Admin trên Zalo Bot VPS** *(chỉ chấp nhận `ADMIN_ZALO_IDS`)*:
  - `/trang_thai_bc` → Xem bảng đầu mối đã nộp / chưa nộp báo cáo kỳ hiện tại.
  - `/nhac_bc` → Gửi nhắc bổ sung ngay tới các đầu mối còn thiếu.
  - `/nhiem_vu` → Xem danh sách nhiệm vụ giao việc đang mở / sắp đến hạn / quá hạn.
  - `/giao_viec <Đơn vị> | <Số VB> | <Nội dung> | <Hạn dd/mm/yyyy>` → Ghi nhanh 01 nhiệm vụ vào `so_nhiem_vu` trên VPS.
  - `/quet_dhtn` & `/tong_hop_bc` → Đẩy lệnh vào hàng đợi trên VPS để Máy riêng nhận thực thi ngay khi đang trực (hoặc báo nếu máy riêng đang tắt).

---

## IV. 04 GÓI VIỆC KỸ THUẬT CẦN XÂY DỰNG / NÂNG CẤP

| Gói | Tệp / Thành phần | Hành động | Mô tả cụ thể |
| :-: | :--- | :---: | :--- |
| **1** | `server/services/db_service.py` | Nâng cấp | Thêm bảng `dau_moi_bao_cao` (liên kết `danh_ba_can_bo`), `bao_cao_ky_theo_doi` và bảng hàng đợi lệnh từ xa `may_truc_commands`. |
| **1** | `server/services/report_collector.py` | Tạo mới | Quản lý kỳ báo cáo, lưu & quét `[MẬT]` cho tệp thu gom, sinh `upload_token` 48h, lọc đơn vị chưa nộp (`!= DA_NOP`). |
| **1** | `server/routers/reports.py` *(hoặc mở rộng `chat.py`)* | Tạo mới | Trang **Cổng nộp báo cáo nhanh 1 chạm** (`/nop-bao-cao?token=...`) và API bảo mật cho Máy riêng kéo danh sách/tệp báo cáo & đẩy `.docx` tổng hợp lên VPS. |
| **1** | `server/services/scheduler_service.py` | Nâng cấp | Hợp nhất lịch nhắc báo cáo tuần/tháng (lọc `DA_NOP`), nhắc nhiệm vụ 48h/24h/quá hạn, giữ nguyên lịch ngày 23 NQ57 và bổ sung cờ `REMINDER_DRY_RUN`. |
| **2** | `server/routers/zalo_webhook.py` | Nâng cấp | Bổ sung nhận diện file báo cáo từ đầu mối (gọi `report_collector.py`) và bộ lệnh Admin (`/trang_thai_bc`, `/nhac_bc`, `/nhiem_vu`, `/giao_viec`, `/quet_dhtn`, `/tong_hop_bc`). |
| **3** | `scripts/dhtn_sync_vb_di.py` | **Nâng cấp** *(đã có sẵn 693 dòng)* | Giữ nguyên lõi Dual Watermark; bổ sung đẩy nhiệm vụ mới vào API `POST /api/tasks` của VPS và gọi `push_rag_to_vps.py` để đồng bộ RAG lên VPS. |
| **3** | `scripts/start_may_truc.bat` + cầu nối VPS | Tạo mới | Script khởi động 1 chạm buổi sáng (mở Chrome CDP `:9229`, kiểm tra phiên ĐHTN & ping VPS, gửi Zalo báo sẵn sàng) + script kéo file báo cáo từ VPS cho ca tổng hợp 15:00. |
| **4** | `scripts/dhtn_mode_b.py` + Lịch `/automation` | Tạo mới | Module thao tác Chế độ B có `--dry-run` & whitelist cứng (chỉ mở sau 5 ngày kiểm chứng Chế độ A+) + cấu hình lịch Antigravity `/automation` cho 3 ca ĐHTN, đồng bộ VB đi 1 giờ/lần và tổng hợp 15:00. |

---

## V. LỘ TRÌNH TRIỂN KHAI CUỐN CHIẾU 4 GIAI ĐOẠN

- **Giai đoạn 1 — Nền tảng thu gom & nhắc việc trên VPS (Tuần 1):**
  - Hoàn thiện Gói 1 & Gói 2 trên VPS, nạp danh bạ **06 đầu mối khối cơ quan cấp xã** vào `dau_moi_bao_cao`.
  - Bật `REMINDER_DRY_RUN=true` để đồng chí Việt kiểm chứng câu chữ nhắc việc, test thử cả 2 kênh nộp file (Zalo Bot + Cổng nộp nhanh 1 chạm) và kiểm tra chốt chặn `[MẬT]`.
- **Giai đoạn 2 — Chuẩn bị Máy riêng & Chạy Chế độ A+ ĐHTN (Tuần 2):**
  - Cài `start_may_truc.bat`, tắt Sleep/Hibernate, nối API Máy riêng ↔ VPS (Gói 3).
  - Chạy lịch quét ĐHTN 3 ca/ngày (`07:30`, `10:00`, `14:30`), đồng bộ VB đi 1 giờ/lần (`dhtn_sync_vb_di.py`) và tổng hợp Báo cáo tuần lúc `15:00` Thứ Sáu ở **Chế độ A+** (chỉ đọc, phân tích, soạn dự thảo `.docx`, chưa tự bấm chuyển trên ĐHTN).
  - Tắt `REMINDER_DRY_RUN` cho 06 đầu mối cơ quan xã.
- **Giai đoạn 3 — Mở khoá Chế độ B có kiểm soát trên ĐHTN (Tuần 3):**
  - Sau 5 ngày kiểm chứng phân luồng đúng 100%, mở quyền tự động bấm chuyển cho 2 luồng rủi ro thấp nhất (luồng XANH LÁ phối hợp và VB đã có VB đi trả lời khớp 3 tầng).
- **Giai đoạn 4 — Vận hành khép kín toàn xã (Tuần 4):**
  - Mở rộng `dau_moi_bao_cao` ra toàn bộ **22 chi bộ trực thuộc và 01 Đảng bộ Quân sự xã**.
  - Vận hành ổn định chu trình khép kín: *VPS trực 24/7 (Zalo + Thu file + Nhắc việc) ↔ Máy riêng trực giờ hành chính (ĐHTN + Tổng hợp AI Cấp 3) → Cán bộ duyệt `.docx` chuẩn `05-HD/VPTW`*.

---

## VI. ĐIỂM CẦN CHỐT KHI BẮT ĐẦU TRIỂN KHAI

Khi đồng chí sẵn sàng triển khai, chỉ cần xác nhận 2 điểm nhỏ:
1. **Thứ tự bắt đầu:** Triển khai tuần tự từ **Gói 1 trên VPS** (Thu gom báo cáo + Nhắc việc lọc `DA_NOP`) hay ưu tiên **Gói 3 trên Máy riêng** (Tự động hoá ĐHTN + đồng bộ VB đi) trước?
2. **Danh sách 06 đầu mối Đợt 1:** Xác nhận tên cán bộ/SĐT đại diện của 06 cơ quan (UBND xã, MTTQ, Ban Xây dựng Đảng, UBKT, Công an xã, Ban CHQS xã) trong `danh_ba_can_bo` để gắn làm đầu mối nhận nhắc báo cáo.
