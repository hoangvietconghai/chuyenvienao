---
name: boc-tach-van-ban-rag
description: >-
  Kỹ năng bóc tách, sàng lọc, chuẩn hoá thành tệp Markdown (.md) và nạp vào kho
  Hybrid RAG theo kiến trúc Multi-Vector Parent Retrieval của Văn phòng Đảng uỷ xã
  Công Hải. Kích hoạt khi cán bộ yêu cầu: bóc tách kho văn bản PDF/Word/scan vào
  RAG, làm mới hoặc nạp lại kho tri thức RAG, chuẩn hoá văn bản Đảng vào cây thư
  mục "Văn bản Đảng uỷ Ban hành 25-30/", hoặc đồng bộ văn bản nạp từ Web UI và
  Batch. Quy định bất biến: kiến trúc 2 bề mặt tri thức; giữ nguyên 1 văn bản = 1
  chunk toàn văn đọc (<=20 trang; >20 trang = 2 chunk) trong van_ban_chunks; sinh
  multi-vector 3.072 chiều với taskType=RETRIEVAL_DOCUMENT phủ kín 100% độ dài văn
  bản vào bảng van_ban_vectors; FTS5 không dấu + có dấu; chốt chặn bảo mật.
---

# KỸ NĂNG: BÓC TÁCH, CHUẨN HOÁ MARKDOWN & NẠP KHO RAG (MULTI-VECTOR PARENT RETRIEVAL)

> **Skill Name:** `boc-tach-van-ban-rag`  
> **Kế thừa bắt buộc:** [quy-chuan-nen-tang](../quy-chuan-nen-tang/SKILL.md)  
> **Chi tiết đối chiếu Master & xử lý lô ĐHTN:** [references/batch_ingest_rules.md](references/batch_ingest_rules.md)  
> **Kho Markdown chuẩn:** `references/Văn bản Đảng uỷ Ban hành 25-30/` (15 thư mục thể loại)  
> **CSDL đích:** `data/chuyen_vien_ao.db` (`so_van_ban`, `van_ban_chunks`, `van_ban_vectors`, `van_ban_fts`, `van_ban_lien_ket`)

---

## PHẦN I. KIẾN TRÚC 2 BỀ MẶT & MULTI-VECTOR PARENT RETRIEVAL

Hệ thống RAG của Văn phòng Đảng uỷ xã Công Hải kết hợp **Kiến trúc 2 Bề mặt Tri thức** (chống ảo giác văn bản sự vụ) với **Multi-Vector Parent Retrieval** (đọc nguyên văn liền mạch nhưng tìm kiếm chính xác tới từng phụ lục và dòng cuối văn bản):

```mermaid
flowchart TD
    Raw["Văn bản nguồn (Batch PDF/ZIP/Scan hoặc Upload Web UI)"] --> Gate{"Chốt chặn Độ mật<br/>(MẬT / TỐI MẬT)"}
    Gate -->|"Phát hiện MẬT"| Stop["DỪNG NGAY - Báo cán bộ"]
    Gate -->|"Văn bản thường"| Classify{"Phân loại 6 Nhóm Vòng đời"}

    Classify -->|"100% văn bản"| S1["BỀ MẶT 1: KHO .MD & SỔ BỘ<br/>- Lưu file .md sạch (15 thư mục thể loại)<br/>- Ghi metadata + file_hash vào 'so_van_ban'"]

    Classify -->|"CHỈ CORE_DIRECTIVE<br/>& THEMATIC_CASE"| S2["BỀ MẶT 2: MULTI-VECTOR PARENT RETRIEVAL"]
    S2 --> Parent["1. Parent Chunk ('van_ban_chunks' + 'van_ban_fts')<br/>- <= 20 trang: 1 chunk toàn văn đọc<br/>- > 20 trang: đúng 2 chunk ranh giới tự nhiên<br/>- Đánh chỉ mục FTS5 không dấu + có dấu"]
    Parent --> Child["2. Child Vectors ('van_ban_vectors')<br/>- Cửa sổ trượt chồng lấn phủ kín 100% độ dài<br/>- Gemini Embedding 3.072 chiều (gemini-embedding-001)<br/>- taskType = 'RETRIEVAL_DOCUMENT'<br/>- Cache NumPy float32 tại RAM"]

    Classify -.->|"ROUTINE_ADMIN, TASK_ASSIGNMENT,<br/>EPHEMERAL_EVENT, BI_THAY_THE"| Block["KHÔNG NẠP RAG VECTOR<br/>(Cập nhật BI_THAY_THE vào van_ban_lien_ket)"]
```

### 4 Nguyên tắc bất biến
1. **Giữ nguyên Parent Chunk toàn văn đọc (`van_ban_chunks`):**
   - Văn bản $\le 20$ trang = **đúng 1 chunk toàn văn sạch**; văn bản $> 20$ trang = **đúng 2 chunk** tại ranh giới tự nhiên (không cắt ngang bảng biểu). Khi truy xuất trúng bất kỳ đoạn nào, LLM luôn nhận được **trọn vẹn Parent Chunk** để hiểu đầy đủ căn cứ, số liệu và tổ chức thực hiện.
2. **Phủ kín 100% độ dài bằng Multi-Vector 3.072 chiều (`van_ban_vectors`):**
   - **BỎ HOÀN TOÀN** cách cắt cụt `chunk_text[:5000]` cũ (vốn bỏ sót toàn bộ phần cuối và phụ lục).
   - Mỗi Parent Chunk được tách thành các **cửa sổ con chồng lấn (overlapping child windows)** phủ kín **100% độ dài văn bản**; từng cửa sổ được nhúng bằng `gemini-embedding-001` **3.072 chiều** với tham số bắt buộc **`taskType="RETRIEVAL_DOCUMENT"`** và lưu vào bảng `van_ban_vectors` (liên kết `chunk_id` $\rightarrow$ Parent Chunk).
   - Khi truy vấn, câu hỏi người dùng được nhúng **3.072 chiều** với **`taskType="RETRIEVAL_QUERY"`**, đối khớp cosine trên bộ nhớ đệm NumPy + BM25/FTS5 không dấu, rồi dung hợp RRF ($k=60$) để kéo đúng Parent Chunk lên cho AI đọc.
3. **Đồng nhất 100% giữa 02 đường nạp (Web UI & Batch CLI):**
   - Cả nạp trực tiếp qua giao diện Web (`/api/rag/...`, chỉ dành cho quyền Admin) lẫn nạp hàng loạt qua script Batch đều **bắt buộc dùng chung một bộ quy tắc**: cùng mã nhóm vòng đời `CORE_DIRECTIVE` / `THEMATIC_CASE` (thống nhất chữ hoa chuẩn, không dùng nhãn lệch), cùng quy chuẩn làm sạch văn bản, cùng tạo đồng thời `van_ban_chunks` + `van_ban_fts` + `van_ban_vectors` (3.072 chiều + `taskType=RETRIEVAL_DOCUMENT`).
4. **An toàn dữ liệu & Chính tả Khối Đảng:**
   - Luôn sao lưu `data/chuyen_vien_ao.db` vào `backups/` và xác nhận với cán bộ trước khi làm mới/xoá dữ liệu lớn.
   - Chuẩn hoá dấu Khối Đảng (`oà`, `uỷ`, `uý`), Unicode NFC, chuyển `Ð` (`U+00D0`) $\rightarrow$ `Đ` (`U+0110`), ngày `dd/mm/yyyy`.
   - Tự động xoá sạch mọi script nạp lô dùng 1 lần sau khi hoàn tất.

---

## PHẦN II. PHÂN LOẠI 6 NHÓM VÒNG ĐỜI & 9 CHUYÊN ĐỀ

### 1. Bảng quyết định 6 Nhóm Vòng đời (`nhom_vong_doi`)

| Nhóm Vòng đời | Tiêu chí nhận diện nghiệp vụ | Bề mặt 1 (`.md` & `so_van_ban`) | Bề mặt 2 (`chunks`, `fts`, `van_ban_vectors`) |
| :--- | :--- | :---: | :---: |
| **`CORE_DIRECTIVE`** *(Cốt lõi)* | Nghị quyết, Quy chế, Quy định, Đề án, Chỉ thị, Phương án; Chương trình toàn khoá/năm/hành động; QĐ thành lập BCĐ/bộ máy; Báo cáo sơ/tổng kết NQ/CT/KL cấp trên. | **BẮT BUỘC** | **BẮT BUỘC** (Parent Chunk + Multi-Vector 100% độ dài) |
| **`THEMATIC_CASE`** *(Chuyên đề)* | Kế hoạch chuyên đề còn hiệu lực; Kết luận hội nghị BCH/BTV; Tờ trình xin chủ trương lớn; Hướng dẫn nghiệp vụ; Báo cáo chuyên đề / kiểm tra giám sát. | **BẮT BUỘC** | **BẮT BUỘC** (Parent Chunk + Multi-Vector 100% độ dài) |
| **`TASK_ASSIGNMENT`** *(Giao việc)* | Công văn giao việc, đôn đốc thời vụ, triển khai hành chính ngắn hạn. | **BẮT BUỘC** | **KHÔNG NẠP RAG** |
| **`ROUTINE_ADMIN`** *(Định kỳ)* | Báo cáo tuần/tháng; QĐ nâng lương, phụ cấp, kết nạp/chuyển đảng cá nhân lẻ; lịch tuần, xếp loại chi bộ tháng. | **BẮT BUỘC** | **KHÔNG NẠP RAG** |
| **`EPHEMERAL_EVENT`** *(Sự vụ)* | Giấy mời (`GM`), bản sao (`BS`), giấy nghỉ phép, thăm chúc mừng. | **BẮT BUỘC** | **KHÔNG NẠP RAG** |
| **`BI_THAY_THE`** *(Hết hiệu lực)* | Văn bản đã bị văn bản mới tuyên bố *"thay thế"*, *"bãi bỏ"*, *"huỷ bỏ"*. | Giữ `.md`, đánh dấu `BI_THAY_THE` | **GỠ KHỎI RAG**, ghi quan hệ vào `van_ban_lien_ket` |

### 2. Chín mã chuyên đề chuẩn (`ma_chuyen_de`)
`CDS_DEAN06` (CĐS, NQ 57, Đề án 06, BCĐ 57) | `XD_DANG_CAN_BO` (Tổ chức, cán bộ, đảng viên, tuyên giáo, dân vận) | `KT_GIAM_SAT` (Kiểm tra, giám sát, PCTN) | `KINH_TE_NGAN_SACH` (Kinh tế, ngân sách, đầu tư công, NTM) | `DAT_DAI_MOI_TRUONG` (Đất đai, GPMB, khoáng sản, môi trường) | `VAN_HOA_XA_HOI` (Giáo dục, y tế, an sinh, giảm nghèo, đồng bào Raglai, tôn giáo) | `QUOC_PHONG_AN_NINH` (Quân sự, công an, ANTT, PCCC) | `VAN_PHONG_THI_DUA` (Quy chế, văn thư, thi đua, tổng hợp VP) | `CD_DE_AN_DOI_MOI_NANG_CAO_CH` (Đề án đổi mới nâng cao chất lượng hoạt động hệ thống chính trị xã).

---

## PHẦN III. QUY CHUẨN LÀM SẠCH NỘI DUNG & LƯU KHO `.MD`

1. **Phân hoá TEXT vs SCAN:**
   - `TEXT` (>100 ký tự có nghĩa): trích toàn văn, chạy `unwrap_vietnamese_text` nối dòng gãy PDF, lọc tiêu ngữ khoảng trắng kép, chuẩn hoá bảng Markdown.
   - `SCAN Sự vụ` (`ROUTINE_ADMIN`, `TASK_ASSIGNMENT`, `EPHEMERAL_EVENT`): không OCR toàn trang tốn token; lập file `.md` từ metadata + trích yếu pháp lý.
   - `SCAN Cốt lõi` (`CORE_DIRECTIVE`, `THEMATIC_CASE`): bắt buộc OCR thị giác toàn văn sạch trước khi nạp RAG.
2. **Rút gọn đầu/cuối thành ĐÚNG 1 DÒNG ĐỊNH DANH PHÁP LÝ:**
   - Xoá toàn bộ tiêu ngữ lặp lại (`ĐẢNG CỘNG SẢN VIỆT NAM`, quốc hiệu, đường kẻ, dấu `*`), phần `Nơi nhận:`, khối chữ ký và timestamp ký số VNPT.
   - **CHỐT BẢO VỆ PHỤ LỤC:** Giữ nguyên 100% Phụ lục số liệu, Quy chế đính kèm, Danh sách nằm phía sau chữ ký (cộng số trang Phụ lục vào `so_trang_goc`).
   - Dòng định danh chuẩn đầu bài:
     ```text
     [Thể loại] số [Số hiệu] ngày [dd/mm/yyyy] của [Thẩm quyền/Cơ quan] về "[Trích yếu]". Người ký: [Họ tên].
     ```
     *(Ánh xạ thẩm quyền: `T/M BAN THƯỜNG VỤ` $\rightarrow$ `Ban Thường vụ Đảng uỷ xã Công Hải`; `T/M ĐẢNG UỶ` $\rightarrow$ `Ban Chấp hành Đảng bộ xã Công Hải`; `CHÁNH/PHÓ CHÁNH VĂN PHÒNG` $\rightarrow$ `Văn phòng Đảng uỷ xã Công Hải`; chỉ gán `BCĐ` khi số hiệu có `/BCĐ`)*.
3. **Tên file `.md` & 15 Thư mục Thể loại:**
   - Lưu tại `references/Văn bản Đảng uỷ Ban hành 25-30/<Thư_mục_thể_loại>/` (`Báo cáo`, `Chỉ thị`, `Chương trình`, `Công văn`, `Đề án`, `Hướng dẫn`, `Kế hoạch`, `Kết luận`, `Nghị quyết`, `Phương án`, `Quy chế`, `Quy định`, `Quyết định`, `Thông báo`, `Tờ trình`).
   - Sanitize tên file Windows (xoá `\n\r`, thay `[\/\\:\*\?"<>\|]` bằng khoảng trắng, cắt $\le 60$ ký tự):
     `A32.65-[Cơ_quan]-[Thể_loại]-[Số_4_chữ_số]-[Năm] [Trích yếu rút gọn].md`.
   - Kèm YAML Frontmatter chuẩn (`doc_id`, `so_hieu`, `the_loai`, `co_quan_ban_hanh`, `ngay_ban_hanh`, `nguoi_ky`, `nhom_vong_doi`, `ma_chuyen_de`, `trang_thai_hieu_luc`, `so_trang_goc`, `so_chunks`, `nguon_file`).
   - *Quy tắc khớp nối 4 tầng với Excel Master và xử lý gói `.zip`/`.rar` từ ĐHTN xem [references/batch_ingest_rules.md](references/batch_ingest_rules.md).*

---

## PHẦN IV. QUALITY GATE 6 CHỐT CHẶN NGHIỆM THU

1. [ ] **Không lọt tài liệu MẬT:** 100% văn bản qua chốt lọc độ mật trước khi xuất `.md` hoặc gọi API embedding.
2. [ ] **Phủ kín 100% Bề mặt 1:** 100% tệp nguồn có `.md` sạch và bản ghi `so_van_ban` kèm `file_hash`.
3. [ ] **Độ thuần khiết Bề mặt 2:** `van_ban_chunks`, `van_ban_fts`, `van_ban_vectors` chỉ chứa `CORE_DIRECTIVE` và `THEMATIC_CASE` còn hiệu lực.
4. [ ] **Phủ kín 100% Multi-Vector 3.072 chiều:** Mọi Parent Chunk đều có bản ghi tương ứng trong `van_ban_vectors` (phủ toàn bộ độ dài văn bản + phụ lục, đúng 3.072 chiều, sinh với `taskType=RETRIEVAL_DOCUMENT`); không còn cắt cụt 5.000 ký tự.
5. [ ] **Chuẩn Parent Chunk & Sạch rác:** $\le 20$ trang = 1 chunk; $> 20$ trang = 2 chunk không gãy bảng; không còn rác tiêu ngữ/chữ ký/timestamp VNPT; chuẩn chính tả `oà, uỷ, uý`.
6. [ ] **Dọn dẹp & Đồng bộ Dual-Map:** Đã xoá toàn bộ script nạp lô tạm dùng 1 lần trong `scripts/` và đồng bộ `CODEBASE_MAP.md` + `PROJECT_CONTEXT.md`.
