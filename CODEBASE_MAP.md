# BẢN ĐỒ KIẾN TRÚC MÃ NGUỒN & HƯỚNG DẪN ĐỊNH HƯỚNG CHO AI
## HỆ THỐNG CHUYÊN VIÊN ẢO VĂN PHÒNG ĐẢNG UỶ XÃ CÔNG HẢI
*(Phiên bản 2.2.0 — Cập nhật phục vụ mô hình chính quyền địa phương 02 cấp & HD 05-HD/VPTW)*

---

## 🧭 1. HƯỚNG DẪN ĐỊNH HƯỚNG NHANH CHO AI (AI ONBOARDING QUICKSTART)

> [!IMPORTANT]
> **Dành cho mọi AI Agent (Antigravity, Cursor, Claude Code, Copilot, DeepSeek, v.v.):**
> Khi bắt đầu một phiên làm việc mới về **lập trình, sửa lỗi hoặc phát triển tính năng**, bạn chỉ cần đọc tài liệu này kết hợp cùng `AGENTS.md` là có thể nắm trọn 100% bối cảnh kỹ thuật, luồng xử lý và các quy tắc ngầm của toàn bộ dự án mà không cần quét lại thủ công từng file.

### Bộ 4 Tài liệu Cốt lõi của Dự án:
1. [PROJECT_CONTEXT.md](file:///e:/Viet%20Design/Chuy%C3%AAn%20vi%C3%AAn%20%E1%BA%A3o/PROJECT_CONTEXT.md): **Tài liệu Ngữ cảnh Dự án Toàn diện (Project Master Context Dossier)** — Tổng hợp 100% bối cảnh dự án để khôi phục toàn diện ngay khi mở phiên chat mới.
2. [AGENTS.md](file:///e:/Viet%20Design/Chuy%C3%AAn%20vi%C3%AAn%20%E1%BA%A3o/AGENTS.md): **Kim chỉ nam Nghiệp vụ Đảng & Thể thức** — Quy định bất biến về chính quyền địa phương 02 cấp (không còn cấp huyện), chính tả Khối Đảng (`oà`, `uỷ`, `uý`), định dạng xuất Word HD 05-HD/VPTW, 18 Kỹ năng Đảng, 16 công cụ MCP (`conghai-vpdu`) và nguyên tắc an toàn thông tin (Human-in-the-Loop, tuyệt đối không đụng mật khẩu, không đưa tài liệu MẬT lên AI).
3. [CODEBASE_MAP.md](file:///e:/Viet%20Design/Chuy%C3%AAn%20vi%C3%AAn%20%E1%BA%A3o/CODEBASE_MAP.md) *(Tài liệu này)*: **Bản đồ Kỹ thuật & Luồng Dữ liệu** — Sơ đồ kiến trúc phân tầng, luồng thực thi (Mermaid), thiết kế CSDL SQLite WAL, bảng ánh xạ các file/hàm và các cạm bẫy kỹ thuật (Gotchas).
4. [README.md](file:///e:/Viet%20Design/Chuy%C3%AAn%20vi%C3%AAn%20%E1%BA%A3o/README.md): **Tổng quan Dự án & Vận hành** — 4 trụ cột năng lực, 3 kênh tương tác và hướng dẫn triển khai máy chủ VPS Ubuntu (45.119.82.227).

---

## 🏗️ 2. KIẾN TRÚC PHÂN TẦNG TỔNG THỂ (SYSTEM ARCHITECTURE)

Hệ thống được thiết kế theo mô hình **Modular Layered Architecture** chặt chẽ, chia làm 5 tầng rõ rệt:

```text
┌────────────────────────────────────────────────────────────────────────────────────────┐
│                        TẦNG 1: GIAO DIỆN & KÊNH TƯƠNG TÁC (PRESENTATION)                │
│   ┌────────────────────────┐  ┌───────────────────────────┐  ┌───────────────────────┐  │
│   │ 1. Antigravity IDE     │  │ 2. Web Công Hải Số &      │  │ 3. Zalo Bot Di Động   │  │
│   │ (18 Skills + 16 MCP)   │  │    Magic Link /nop/{tok}  │  │    (Long Polling 24/7)│  │
│   └───────────┬────────────┘  └─────────────┬─────────────┘  └───────────┬───────────┘  │
└───────────────┼─────────────────────────────┼────────────────────────────┼──────────────┘
                │                             ▼                            │
┌───────────────┼──────────────────────────────────────────────────────────┼──────────────┐
│               │        TẦNG 2: ĐỊNH TUYẾN & ĐIỀU PHỐI (API ROUTING)      │              │
│               │   server/app.py (FastAPI Lifespan, CORS, Static Mounting)│              │
│               │   ├── routers/auth.py (Xác thực cán bộ & Zalo OTP bảo mật 2FA)          │
│               │   ├── routers/chat.py (Endpoint Chat, SSE Stream, Upload, Xuất Word)    │
│               │   ├── routers/knowledge.py (Quản trị RAG, Multi-Vector, Đồ thị)         │
│               │   ├── routers/memory.py (Trí nhớ ORG/CADRE, Episodes, Proposals, Skill) │
│               │   ├── routers/harness.py (Agent Harness 06 cơ quan, Outbox HITL)        │
│               │   ├── routers/intake.py (Cổng nộp 1 chạm Magic Link /nop/{magic_token}) │
│               │   ├── routers/admin.py (Model AI, Danh bạ, Tasks, Bridge Token, CI/CD)  │
│               │   └── routers/zalo_webhook.py (Zalo Bot, Voice Note, /duyet_tin, /duyet_hoc)
└───────────────┼─────────────────────────────┬────────────────────────────┼──────────────┘
                ▼                             ▼                            ▼
┌─────────────────────────────────────────────────────────────────────────────────────────┐
│                    TẦNG 3: ĐỘNG CƠ HỘI THOẠI & WORKFLOWS CHUYÊN TRÁCH                   │
│   server/chat_engine.py (Bộ điều phối trung tâm: Intent Router, Tool-Calling, HITL)     │
│   ├── workflows/wf1_synthesizer.py  --> Tổng hợp Báo cáo tuần (-BC/VPĐU)                │
│   ├── workflows/wf2_conclusions.py  --> Thông báo Kết luận họp Thường trực (-TB/ĐU)     │
│   ├── workflows/wf3_dispatch.py     --> Công văn Giao việc từ VB Tỉnh (-CV/ĐU)          │
│   └── workflows/wf4_appraisal.py    --> Thẩm định dự thảo & chuẩn hoá HD 05 (-BC/VPĐU)  │
└─────────────────────────────────────────────┬───────────────────────────────────────────┘
                                              ▼
┌─────────────────────────────────────────────────────────────────────────────────────────┐
│                    TẦNG 4: CÁC DỊCH VỤ HẠT NHÂN (CORE SERVICES & ENGINES)               │
│   ├── server/ai_connector.py        --> Dual-Engine Failover (Gemini 3.5/2.5 <-> DeepSeek) + Smart Grounding
│   ├── services/rag_service.py       --> Multi-Vector Parent Retrieval (FTS5 + 3.072-dim Vector + RRF)
│   ├── services/embedding_service.py --> Gemini Embedding 3.072d (gemini-embedding-001) & NumPy Cache
│   ├── services/db_service.py        --> SQLite WAL Unified Database Driver (25 Bảng)    │
│   ├── services/memory_service.py    --> Trí nhớ lưỡng thời (ORG/CADRE) & Episodes RRF   │
│   ├── services/memory_consolidator.py -> Sleep-Time Compute (01:30), Gold Diff & Proposals
│   ├── services/skill_evolver.py     --> Tự tiến hoá 18 Skills Đảng (Regression Gate + .bak + Rollback)
│   ├── services/harness_service.py   --> Điều phối 06 cơ quan (UBND, BXDD, UBKT, MTTQ, CAX, QSX) & STRICT_ALL
│   ├── services/intake_analyzer.py   --> Phân tích 7 ý định thực tế, Circuit Breaker, Rubric & Voice Note
│   ├── services/knowledge_loader.py  --> Tri thức xã Công Hải (gồm Quy hoạch chung 2050) │
│   ├── services/scheduler_service.py --> Hẹn giờ 01:00 Backup 2 tầng, 01:30 Sleep, nhắc việc, 15p Harness
│   ├── services/backup_service.py    --> Backup 2 tầng (Full cục bộ VPS + Operational ~118KB lên Drive)
│   ├── services/gdrive_service.py    --> Upload Drive (rclone -> Service Account -> Apps Script -> VPS link)
│   ├── services/zalo_bot_service.py  --> Long Polling Runner & Command Parser            │
│   ├── services/zalo_api.py          --> sendMessage, sendFile (50MB), 2000-char Splitter│
│   └── utils/text_processing.py      --> Chuẩn hoá chính tả Khối Đảng (oà, uỷ, uý)       │
└─────────────────────────────────────────────┬───────────────────────────────────────────┘
                                              ▼
┌─────────────────────────────────────────────────────────────────────────────────────────┐
│                    TẦNG 5: CÔNG CỤ XUẤT BẢN, CẦU NỐI MCP & LƯU TRỮ DỮ LIỆU              │
│   ├── scripts/mcp_conghai_server.py --> MCP Server 16 công cụ nối thẳng Antigravity <-> VPS
│   ├── scripts/push_rag_to_vps.py    --> Đồng bộ 2 phân vùng (RAG Local->VPS & --pull-ops VPS->Local)
│   ├── scripts/export_docx.py        --> Engine sinh Word (.docx) chuẩn Hướng dẫn 05     │
│   ├── scripts/doc_reader.py         --> Bóc tách PDF/DOCX & Chốt chặn Độ mật (Gatekeeper)│
│   ├── data/chuyen_vien_ao.db        --> SQLite WAL Database (Phân vùng A VPS / B RAG)   │
│   ├── references/                   --> Tri thức địa phương & Kho .md sạch 25-30        │
│   └── Google Drive (Dự thảo & Sao lưu) -> 00. Đang xử lý gấp | 2026 | 2027 | 98. Sao lưu Hệ thống
└─────────────────────────────────────────────────────────────────────────────────────────┘
```

---

## 🔄 3. SƠ ĐỒ CÁC LUỒNG THỰC THI CỐT LÕI (MERMAID PIPELINES)

### 3.1. Luồng 1: Xử lý Hội thoại & Hybrid RAG (Web Chat Flow)
```mermaid
sequenceDiagram
    autonumber
    actor CB as Cán bộ Văn phòng
    participant Web as Web ChatCHS
    participant Router as routers/chat.py
    participant Engine as chat_engine.py
    participant RAG as services/rag_service.py
    participant DB as services/db_service.py
    participant AI as services/ai_connector.py

    CB->>Web: Nhập yêu cầu hoặc câu hỏi nghiệp vụ
    Web->>Router: POST /api/chat (message, session_id, attachments)
    Router->>Engine: process_chat_message()
    
    alt Có tệp đính kèm
        Engine->>Engine: doc_reader.py kiểm tra MẬT (Gatekeeper)
    end
    
    Engine->>Engine: intent_router.py phân loại (TroChuyen / Workflow / Duyet)
    
    alt Ý định Tra cứu Tri thức
        Engine->>RAG: query_hybrid_rag(query, top_k=8)
        RAG->>DB: SQLite FTS5 (BM25 Match)
        RAG->>DB: nomic-embed Vector (Cosine Sim trên RAM)
        RAG->>RAG: Dung hợp điểm RRF & xếp vào Giỏ 2-4-2
        RAG-->>Engine: 8 đoạn trích tinh hoa kèm nguồn văn bản
    end
    
    Engine->>AI: generate_response(prompt + context)
    Note over AI: Thử Gemini Flash -> Nếu lỗi Failover sang DeepSeek Cloud
    AI-->>Engine: Phản hồi kết quả
    Engine->>DB: Lưu nhật ký chat vào bảng chat_logs
    Engine-->>Router: Trả về JSON (nội dung, dự thảo nếu có)
    Router-->>Web: Hiển thị phản hồi lên khung chat
```

### 3.2. Luồng 2: Bốn Quy trình Tham mưu Tự động (Workflows WF1 - WF4)
```mermaid
flowchart TD
    In[Tiếp nhận Văn bản / Ghi chép Cuộc họp] --> Classify{Phân loại Luồng Nghiệp vụ}
    
    Classify -->|Báo cáo cơ sở từ các ban ngành| WF1[WF1: wf1_synthesizer.py]
    Classify -->|Ghi chép / Tờ trình cuộc họp BTV| WF2[WF2: wf2_conclusions.py]
    Classify -->|Văn bản chỉ đạo cấp Tỉnh| WF3[WF3: wf3_dispatch.py]
    Classify -->|Dự thảo của UBND / Khối đoàn thể| WF4[WF4: wf4_appraisal.py]

    WF1 --> Out1["Xuất Báo cáo tuần Văn phòng Đảng uỷ (-BC/VPĐU)"]
    WF2 --> Out2["Xuất Thông báo Kết luận họp Thường trực (-TB/ĐU)"]
    WF3 --> Out3["Xuất Công văn Giao việc 5 RÕ (-CV/ĐU)"]
    WF4 --> Out4["Xuất Báo cáo Thẩm định 2 Tầng & Hồ sơ BTV"]

    Out1 & Out2 & Out3 & Out4 --> ExportDocx["Động cơ scripts/export_docx.py"]
    ExportDocx --> CheckHITL{Human-in-the-Loop: Cán bộ Duyệt?}
    CheckHITL -->|Duyệt| Save["Lưu vào van_ban_du_thao/2026/ & Gửi link tải"]
    CheckHITL -->|Sửa lệnh| Revise["chat_engine chỉnh sửa theo yêu cầu"]
    CheckHITL -->|Huỷ| Cancel["Huỷ dự thảo trong phiên"]
```

### 3.3. Luồng 3: Động cơ Sinh tệp Word Chuẩn Thể thức HD 05 (`scripts/export_docx.py`)
```mermaid
flowchart LR
    Data[Dữ liệu cấu trúc JSON / Dict] --> Builder[PartyDocumentBuilder]
    
    subgraph HD05_Specs [Quy chuẩn Bắt biến HD 05-HD/VPTW]
        direction TB
        M[Lề trang: Trái 30mm, Phải 15mm, Trên 20mm, Dưới 20mm]
        S[Spacing: Before 6pt, After 6pt, Line spacing: Exactly 18pt]
        I[Thụt đầu dòng: Đúng 1cm cho MỌI đoạn văn, chỉ mục, gạch đầu dòng]
        H[Khung Header: Bảng 1x2 ẩn viền, Tiêu ngữ ĐCSVN có gạch 192pt 3/4pt]
        Sig[Ô Chữ ký: Dòng 1 T/M in hoa đậm, Dòng 2 Chức vụ thường, cách 5 dòng]
        KG[Khối Kính gửi: Bảng 1x2 ẩn viền, CHỈ dành cho CV và TTr]
    end

    Builder --> HD05_Specs
    HD05_Specs --> Output[File .docx Hoàn chỉnh]
```

### 3.4. Luồng 4: Zalo Bot Di Động 24/7 & Tự động Đẩy Drive
```mermaid
sequenceDiagram
    autonumber
    actor TT as Thường trực Đảng uỷ (Điện thoại)
    participant Zalo as Ứng dụng Zalo
    participant Bot as services/zalo_bot_service.py (Long Polling)
    participant Engine as server/chat_engine.py
    participant Docx as scripts/export_docx.py
    participant Drive as services/gdrive_service.py

    Bot->>Zalo: Long Polling getUpdates() liên tục
    TT->>Zalo: Gửi chỉ đạo hoặc file văn bản
    Zalo-->>Bot: Nhận message / attachment
    Bot->>Bot: DocReader kiểm tra MẬT (Gatekeeper)
    Bot->>Engine: Chuyển lệnh xử lý vào Chat Engine
    Engine->>Docx: Sinh tệp Word (.docx) chuẩn HD 05
    Docx-->>Bot: Tệp dự thảo cục bộ
    Bot->>Drive: Upload qua Google Apps Script Web App
    Drive-->>Bot: Trả về link tải Google Drive trực tiếp
    Bot->>Zalo: Gửi tin tóm tắt kết quả + Link tải Drive cho Thường trực
    Zalo-->>TT: Nhận tin nhắn thông báo trên điện thoại
```

---

## 📊 4. THIẾT KẾ CƠ SỞ DỮ LIỆU SQLITE WAL (`data/chuyen_vien_ao.db`)

Được quản trị tập trung tại [server/services/db_service.py](file:///e:/Viet%20Design/Chuy%C3%AAn%20vi%C3%AAn%20%E1%BA%A3o/server/services/db_service.py).
Mọi kết nối bắt buộc qua context manager `get_db_connection()` với chế độ **WAL (Write-Ahead Logging)** và timeout 30 giây để đảm bảo đọc/ghi đồng thời an toàn.

| Tên bảng | Phân vùng (Master) | Mục đích & Nghiệp vụ cốt lõi | Các trường mấu chốt |
| :--- | :---: | :--- | :--- |
| **`danh_ba_can_bo`** | A (VPS) | Danh bạ cán bộ xã & đầu mối 06 cơ quan (`UBND`, `BXDD`, `UBKT`, `MTTQ`, `CAX`, `QSX`) | `can_bo_id, ho_ten, chuc_vu, co_quan_code, so_dien_thoai, zalo_chat_id, vai_tro` |
| **`can_bo_context`** | A (VPS) | Ngữ cảnh con người động (xưng hô, giọng điệu, vắng mặt/uỷ quyền, giờ DND) | `can_bo_id, liaison_role, xung_ho_uu_tien, trang_thai_hien_dien, nguoi_thay_the_id` |
| **`collection_campaigns`** / **`collection_targets`** | A (VPS) | Chiến dịch thu thập thông tin 06 cơ quan, Magic Link 128-bit & theo dõi Rubric | `campaign_id, loai, han_chot, co_quan_code, magic_token, trang_thai, rubric_missing_json` |
| **`outbound_message_queue`** | A (VPS) | Hàng đợi duyệt tin Zalo HITL (`STRICT_ALL`), chống gửi trùng bằng `idempotency_key` | `msg_id, idempotency_key, campaign_id, co_quan_code, draft_text, final_text, status` |
| **`so_nhiem_vu`** | A (VPS) | Quản lý nhiệm vụ "5 Rõ", chống trùng khi trượt tháng, đồng bộ nhất quán `completed_at` | `task_id, task_fingerprint, co_quan_chu_tri_code, deadline_date, trang_thai, completed_at` |
| **`lich_su_nhac_nho`** | A (VPS) | Khoá chống nhắc trùng & nhật ký tác vụ Scheduler (nhắc việc, backup, sleep-time) | `log_id, remind_key, loai_nhac, thoi_gian_nhac, ket_qua` |
| **`nhat_ky_hoi_thoai`** / **`phien_hoi_thoai_state`** | A (VPS) | Lịch sử hội thoại đa kênh (Web/Zalo), đính kèm & tóm tắt trượt `rolling_summary` | `session_id, channel, can_bo_id, message_text, bot_reply, model_used, rolling_summary` |
| **`agent_memory_facts`** / **`agent_episodes`** (+ `_fts`) | A (VPS) | Trí nhớ lưỡng thời `ORG`/`CADRE` & kinh nghiệm thực chiến Hybrid RRF | `fact_id, scope, subject, predicate, valid_from, status` / `episode_id, category, lesson_learned` |
| **`agent_telemetry_events`** / **`agent_learning_proposals`** | A (VPS) | Cảm biến telemetry (`doc_linter`, Gold Diff) & hàng đợi duyệt tự học / vá `SKILL.md` | `event_id, event_type, is_trusted` / `proposal_id, target_layer, status, proposed_payload` |
| **`so_van_ban`** / **`van_ban_lien_ket`** | B (Local) | Kho văn bản (2.243 VB), vòng đời hiệu lực & đồ thị 1-hop (`CAN_CU`, `BI_THAY_THE`) | `doc_id, file_hash, so_hieu_vb, trich_yeu, trang_thai_hieu_luc, bi_thay_the_boi_so_hieu` |
| **`van_ban_chunks`** / **`van_ban_vectors`** (+ FTS5) | B (Local) | Multi-Vector Parent Retrieval: 1 VB = 1 chunk đọc + vector 3.072 chiều phủ 100% | `chunk_id, doc_id, chunk_text` / `vec_id, chunk_id, embedding (12.288B), embedding_dim` |
| **`dhtn_sync_state`** / **`dhtn_vb_di_processed`** | Local | Trạng thái quét & đối soát ĐHTN chạy bằng trình duyệt cục bộ | `eoffice_id, so_ky_hieu, ngay_tao, status, rag_ingested, tasks_created` |

---

## ⚠️ 5. CÁC QUY TẮC BẤT BIẾN & CẠM BẪY KỸ THUẬT (ENGINEERING GOTCHAS)

Khi bất kỳ AI hoặc lập trình viên nào chỉnh sửa mã nguồn, **BẮT BUỘC PHẢI TUÂN THỦ** các nguyên tắc sau:

1. **Tuyệt đối KHÔNG đụng đến Mật khẩu & Không lưu Credentials:** Mọi cơ chế kết nối VPS đều sử dụng SSH Key hoặc Webhook Token; Zalo Bot dùng Token độc lập; Tuyệt đối không hardcode mật khẩu vào file code.
2. **Chốt chặn Văn bản MẬT (Secret Document Gatekeeper):** Trong [scripts/doc_reader.py](file:///e:/Viet%20Design/Chuy%C3%AAn%20vi%C3%AAn%20%E1%BA%A3o/scripts/doc_reader.py), hàm `check_secret_document()` quét từ khoá `MẬT`, `TỐI MẬT`, `TUYỆT MẬT`. Nếu phát hiện, hệ thống **bắt buộc từ chối xử lý và không được gửi payload lên AI**.
3. **Mô hình Chính quyền Địa phương 02 Cấp (KHÔNG CÒN CẤP HUYỆN):** Cấp trên trực tiếp của Đảng uỷ xã Công Hải là **Tỉnh uỷ Khánh Hoà** và **UBND tỉnh Khánh Hoà**. Nếu thấy văn bản ghi "huyện Thuận Bắc", chỉ cần ghi nhận là lỗi đánh máy cũ và sửa thành cấp xã/tỉnh tương ứng.
4. **Chính tả Bắt buộc Khối Đảng:**
   - Dấu tiếng Việt: Đặt dấu chuẩn `oà`, `uỷ`, `uý` (ví dụ: *Đảng uỷ*, *Khánh Hoà*, *Uỷ ban*). Không dùng `òa`, `ủy`, `úy`.
   - Ngày tháng trong nội dung: Dạng số `dd/mm/yyyy`, **tuyệt đối không** ghi chữ "ngày... tháng... năm...".
5. **Quy tắc Xuất Word Chuẩn Tuyệt đối HD 05:**
   - Lề trang: Trái 30mm, Phải 15mm, Trên 20mm, Dưới 20mm.
   - Spacing: Before 6pt, After 6pt, Line spacing Exactly 18pt.
   - Thụt đầu dòng: Đúng 1cm (10mm) cho toàn bộ đoạn văn, đề mục, gạch đầu dòng.
   - Đường kẻ dưới tiêu ngữ ĐCSVN: Đúng 192pt, dày 3/4pt (0.75pt).
   - Khối Kính gửi: Bảng 1x2 ẩn viền, **chỉ áp dụng cho Tờ trình (-TTr) và Công văn (-CV)**; tuyệt đối **không** đưa vào Báo cáo (-BC).
6. **Tiết kiệm Token & Không In Lại Toàn Văn:** Khi đã xuất file Word (.docx), trong khung chat **tuyệt đối không in lại toàn văn nội dung**, chỉ tóm tắt 3 phần (Bảng phân công, Lưu ý số liệu, Link tải file).
7. **SQLite Concurrency & WAL Locking:** Luôn sử dụng `get_db_connection()` context manager từ `db_service.py`. Không mở kết nối thô mà quên đóng, không thực hiện các giao dịch kéo dài gây nghẽn `database.db`.
8. **Bảo vệ Endpoint CI/CD Webhook:** Endpoint `POST /api/admin/system/deploy-webhook` tại [server/routers/admin.py](file:///e:/Viet%20Design/Chuy%C3%AAn%20vi%C3%AAn%20%E1%BA%A3o/server/routers/admin.py) là đường dây nóng giúp đồng chí cập nhật VPS chỉ trong 3–5 giây. Tuyệt đối không chỉnh sửa gây lỗi cú pháp hoặc chặn quyền endpoint này.
9. **Lá chắn CSDL Sản xuất & Kiến trúc Nguồn chân lý 2 phân vùng (Split-Partition Single Source of Truth):**
   - **Phân vùng A — Dữ liệu vận hành & Trí nhớ sống (VPS là Master):** `danh_ba_can_bo`, `can_bo_context`, `so_nhiem_vu`, `lich_su_nhac_nho`, `nhat_ky_hoi_thoai`, `phien_hoi_thoai_state`, `agent_memory_facts`, `agent_episodes`, `agent_learning_proposals`, `collection_*`, `outbound_message_queue`. Antigravity MCP gọi trực tiếp qua Bearer API (`VPS_MEMORY_API_URL`); khi cần kéo bản sao dự phòng về Local chạy `python scripts/push_rag_to_vps.py --pull-ops` (chụp nóng không dừng VPS, kiểm chứng SHA-256 bảo toàn 100% RAG & ĐHTN cục bộ).
   - **Phân vùng B — Kho RAG & Văn bản tĩnh (Local là Master):** `so_van_ban`, `van_ban_chunks`, `van_ban_vectors`, `van_ban_lien_ket`. Khi bóc tách thêm văn bản mới ở Local, đẩy 1 chiều lên VPS qua `python scripts/push_rag_to_vps.py` (kiểm chứng SHA-256 bảo toàn 100% Phân vùng A).
   - **Backup đêm 2 tầng (`01:00`, `backup_service.py`):** Lưu bản Full `.db.gz` (~41 MB, 14 ngày) cục bộ trên VPS và tách bản Operational `.db.gz` (~118 KB) đẩy lên Google Drive thư mục `98. Sao lưu Hệ thống` (chế độ riêng tư, qua `rclone` hoặc Apps Script bản mới, dưới 2 giây không timeout).
   - **Tuyệt đối KHÔNG đưa `data/*.db` hay `.env` vào Git**; unit test MCP phải cô lập (`CONGHAI_MCP_FORCE_LOCAL=1` hoặc mock `_call_vps_memory_api`) để không bao giờ ghi nhầm lên VPS thật.
10. **Quy chuẩn Bóc tách Kho Văn bản RAG & Lưu trữ Markdown (`.md`) ([`.agents/skills/boc-tach-van-ban-rag/SKILL.md`](file:///e:/Viet%20Design/Chuy%C3%AAn%20vi%C3%AAn%20%E1%BA%A3o/.agents/skills/boc-tach-van-ban-rag/SKILL.md)):**
   - **Ngưỡng chia Chunk cố định:** Văn bản $\le 20$ trang giữ **1 file = 1 chunk**; văn bản $> 20$ trang chia đúng **2 chunk** tại ranh giới tự nhiên (tuyệt đối không cắt ngang bảng biểu hoặc phụ lục).
   - **Đơn giản hoá Header/Footer:** Bỏ Quốc hiệu, Tiêu ngữ, tên đơn vị lặp lại, `Nơi nhận:` và khối `Chữ ký` (giữ nguyên Phụ lục/Quy chế/Báo cáo cá nhân nằm sau chữ ký); thay đầu văn bản bằng 1 dòng định danh: `[Thể loại] số [Số hiệu] ngày [dd/mm/yyyy] của [Cơ quan/Thẩm quyền] về "[Trích yếu]". Người ký: [Họ tên].`
   - **Sàng lọc & Khớp nối 4 tầng:** Đối chiếu với `data/danh_muc_van_ban_di_master.xlsx` bằng `(Số hiệu chuẩn hoá + Thể loại + Năm)` (không khớp bằng cột tên file); giữ văn bản nền tảng/cốt lõi/còn giá trị sử dụng (`CORE_DIRECTIVE`, `THEMATIC_CASE`), loại bỏ giao việc cũ và sự vụ ngắn hạn; cập nhật `BI_THAY_THE` vào `van_ban_lien_ket`.
   - **Cây lưu trữ Markdown:** Lưu song song các tệp `.md` sạch theo 15 thư mục thể loại tại `references/Văn bản Đảng uỷ Ban hành 25-30/` với tên chuẩn `A32.65-[Cơ_quan]-[Thể_loại]-[Số_4_chữ_số]-[Năm] [Trích yếu rút gọn].md` (VD: `A32.65-ĐU-KH-0069-2026 ...md`).

---

## 🗺️ 6. BẢNG DANH MỤC API & ÁNH XẠ MÃ NGUỒN TỰ ĐỘNG

<!-- AUTO_GENERATED_SYMBOLS_START -->

> *Tự động cập nhật bởi `scripts/generate_code_map.py` lúc: 28/12/2026 14:09:14*
> *Quy mô: **68** tệp Python | **33,514** dòng mã | **82** API Endpoints*

### Danh mục API Endpoints (FastAPI Routes)

| Method | Endpoint | Hàm phụ trách | Module Router | Ghi chú nghiệp vụ |
| :---: | :--- | :--- | :--- | :--- |
| **`GET`** | `/health` | `health_check` | [`server/app.py`](server/app.py) | Kiểm tra tình trạng hoạt động của hệ thống và API. |
| **`GET`** | `/api/health` | `health_check` | [`server/app.py`](server/app.py) | Kiểm tra tình trạng hoạt động của hệ thống và API. |
| **`GET`** | `/` | `serve_index` | [`server/app.py`](server/app.py) | Phục vụ giao diện người dùng chính. |
| **`GET`** | `/api/status` | `get_system_status` | [`server/routers/admin.py`](server/routers/admin.py) | Kiểm tra tình trạng vận hành hệ thống và kết nối AI. |
| **`GET`** | `/api/models` | `list_available_models` | [`server/routers/admin.py`](server/routers/admin.py) | Liệt kê các mô hình khả dụng và kiểm tra trạng thái Ollama Local. |
| **`POST`** | `/api/models/switch` | `switch_model` | [`server/routers/admin.py`](server/routers/admin.py) | Chuyển đổi mô hình AI đang sử dụng (Gemini, DeepSeek hoặc Local 3B/7B/14B). Yêu cầu quyền Admin. |
| **`POST`** | `/api/workflow/{wf_name}/analyze` | `handle_workflow_analysis` | [`server/routers/admin.py`](server/routers/admin.py) | Kích hoạt phân tích văn bản theo từng quy trình nghiệp vụ (WF1 - WF4). |
| **`POST`** | `/api/workflow/{wf_name}/generate` | `handle_workflow_generation` | [`server/routers/admin.py`](server/routers/admin.py) | Xuất các file Word chuẩn HD 05-HD/VPTW bằng worker thread non-blocking. |
| **`GET`** | `/api/tasks` | `list_tasks` | [`server/routers/admin.py`](server/routers/admin.py) | Truy vấn danh sách nhiệm vụ từ Sổ Nhiệm vụ (SQLite DB). |
| **`POST`** | `/api/tasks` | `create_or_update_task_endpoint` | [`server/routers/admin.py`](server/routers/admin.py) | Thêm mới hoặc cập nhật nhiệm vụ (tự động khử trùng lặp). Yêu cầu cán bộ đăng nhập. |
| **`PUT`** | `/api/tasks/{task_id}/status` | `update_task_status_endpoint` | [`server/routers/admin.py`](server/routers/admin.py) | Cập nhật trạng thái thực hiện nhiệm vụ (Hoàn thành / Đang thực hiện...). Yêu cầu cán bộ đăng nhập. |
| **`DELETE`** | `/api/tasks/{task_id}` | `delete_task_endpoint` | [`server/routers/admin.py`](server/routers/admin.py) | Xoá một nhiệm vụ theo ID. Yêu cầu quyền Admin. |
| **`GET`** | `/api/directory` | `list_directory` | [`server/routers/admin.py`](server/routers/admin.py) | Lấy danh bạ cán bộ, lãnh đạo, 08 thôn và 21 chi bộ xã Công Hải. |
| **`GET`** | `/api/admin/conversations` | `get_admin_conversations` | [`server/routers/admin.py`](server/routers/admin.py) | Lấy danh sách nhật ký hội thoại đa kênh (Web Chat & Zalo Bot) phục vụ quản trị. |
| **`GET`** | `/api/admin/sessions` | `get_admin_sessions` | [`server/routers/admin.py`](server/routers/admin.py) | Lấy danh sách các phiên làm việc tổng hợp (Session-Centric View) phục vụ Giám sát hội thoại mới. |
| **`GET`** | `/api/admin/sessions/{session_id}/messages` | `get_admin_session_messages` | [`server/routers/admin.py`](server/routers/admin.py) | Lấy toàn bộ dòng chảy tin nhắn của 1 phiên làm việc để mở Drawer/Modal chi tiết. |
| **`DELETE`** | `/api/admin/sessions/{session_id}` | `delete_admin_session` | [`server/routers/admin.py`](server/routers/admin.py) | Xoá toàn bộ lịch sử và nhật ký của một phiên làm việc. |
| **`GET`** | `/api/admin/system/metrics` | `get_system_metrics_endpoint` | [`server/routers/admin.py`](server/routers/admin.py) | Lấy số liệu tài nguyên VPS (RAM, CPU, Ổ đĩa) và tình trạng các dịch vụ. |
| **`GET`** | `/api/admin/system/logs` | `get_system_logs_endpoint` | [`server/routers/admin.py`](server/routers/admin.py) | Xem nhật ký hệ thống gần nhất trực tiếp trên trình duyệt. |
| **`PUT`** | `/api/admin/cadres/{can_bo_id}/phone` | `update_cadre_phone_endpoint` | [`server/routers/admin.py`](server/routers/admin.py) | Cập nhật số điện thoại Zalo và phân quyền cho cán bộ trong danh bạ. |
| **`GET`** | `/api/admin/cadres` | `get_admin_cadres` | [`server/routers/admin.py`](server/routers/admin.py) | Lấy danh sách toàn bộ cán bộ phục vụ quản trị danh bạ (CRUD). |
| **`POST`** | `/api/admin/cadres` | `create_cadre_endpoint` | [`server/routers/admin.py`](server/routers/admin.py) | Thêm cán bộ mới vào danh bạ. |
| **`PUT`** | `/api/admin/cadres/{can_bo_id}` | `update_cadre_endpoint` | [`server/routers/admin.py`](server/routers/admin.py) | Cập nhật toàn diện thông tin cán bộ trong danh bạ. |
| **`DELETE`** | `/api/admin/cadres/{can_bo_id}` | `delete_cadre_endpoint` | [`server/routers/admin.py`](server/routers/admin.py) | Xoá cán bộ khỏi danh bạ. |
| **`POST`** | `/api/admin/cadres/send-zalo` | `send_zalo_to_cadres_endpoint` | [`server/routers/admin.py`](server/routers/admin.py) | Gửi tin nhắn thông báo qua Bot Zalo cho cán bộ (chọn 1 hoặc nhiều người). |
| **`POST`** | `/api/admin/system/deploy-webhook` | `deploy_webhook` | [`server/routers/admin.py`](server/routers/admin.py) | Webhook nhận tín hiệu push từ GitHub để tự động cập nhật hệ thống trên VPS (Có mã xác thực bảo mật). |
| **`GET`** | `/api/admin/telemetry/summary` | `get_telemetry_summary_endpoint` | [`server/routers/admin.py`](server/routers/admin.py) | Lấy thống kê cảm biến telemetry học hỏi (lỗi linter & chỉ đạo sửa dự thảo). Yêu cầu quyền Admin. |
| **`POST`** | `/api/admin/backup/trigger` | `trigger_manual_backup` | [`server/routers/admin.py`](server/routers/admin.py) | Kích hoạt thủ công tác vụ Sao lưu CSDL và đẩy lên Google Drive (Yêu cầu quyền Quản trị viên). |
| **`POST`** | `/send-otp` | `send_otp` | [`server/routers/auth.py`](server/routers/auth.py) | Gửi mã xác thực OTP 6 số bảo mật trực tiếp tới ứng dụng Zalo của cán bộ. |
| **`POST`** | `/verify-otp` | `verify_otp` | [`server/routers/auth.py`](server/routers/auth.py) | Xác thực mã OTP 6 số và đăng nhập chính danh cán bộ. |
| **`POST`** | `/check` | `check_auth_session` | [`server/routers/auth.py`](server/routers/auth.py) | Kiểm tra trạng thái đăng nhập của phiên hiện tại và tái gắn danh tính. |
| **`POST`** | `/logout` | `logout` | [`server/routers/auth.py`](server/routers/auth.py) | Đăng xuất cán bộ và chuyển về Chế độ Khách (Ẩn danh). |
| **`POST`** | `/api/chat` | `chat_endpoint` | [`server/routers/chat.py`](server/routers/chat.py) | Nhận lệnh của cán bộ, tự chọn nghiệp vụ và phản hồi. |
| **`POST`** | `/api/chat/stream` | `chat_stream_endpoint` | [`server/routers/chat.py`](server/routers/chat.py) | Nhận lệnh của cán bộ và phản hồi dạng Server-Sent Events (SSE) Stream thời gian thực. |
| **`POST`** | `/api/chat/upload` | `chat_upload` | [`server/routers/chat.py`](server/routers/chat.py) | Đính kèm tệp vào phiên hội thoại (tự lưu đúng thư mục văn bản đến). |
| **`POST`** | `/api/chat/attachment/remove` | `chat_remove_attachment` | [`server/routers/chat.py`](server/routers/chat.py) | Xoá tệp đính kèm khỏi phiên làm việc. |
| **`POST`** | `/api/chat/reset` | `chat_reset` | [`server/routers/chat.py`](server/routers/chat.py) | Làm mới phiên làm việc. |
| **`POST`** | `/api/chat/clear` | `chat_clear` | [`server/routers/chat.py`](server/routers/chat.py) | Xoá toàn bộ lịch sử trò chuyện và nhật ký của phiên hiện tại. |
| **`POST`** | `/api/upload` | `handle_document_upload` | [`server/routers/chat.py`](server/routers/chat.py) | Tiếp nhận tệp tài liệu tải lên từ cán bộ, tự động đọc nội dung và phân luồng. |
| **`GET`** | `/api/documents` | `list_recent_documents` | [`server/routers/chat.py`](server/routers/chat.py) | Liệt kê các văn bản dự thảo gần đây (non-blocking). |
| **`GET`** | `/api/download` | `download_file` | [`server/routers/chat.py`](server/routers/chat.py) | Tải tệp văn bản dự thảo đã tạo, có chốt chặn bảo mật chống Path Traversal. |
| **`GET`** | `/liaisons` | `api_list_liaisons` | [`server/routers/harness.py`](server/routers/harness.py) |  |
| **`PATCH`** | `/liaisons/{can_bo_id}` | `api_update_liaison_context` | [`server/routers/harness.py`](server/routers/harness.py) |  |
| **`GET`** | `/campaigns` | `api_list_campaigns` | [`server/routers/harness.py`](server/routers/harness.py) |  |
| **`POST`** | `/campaigns` | `api_create_campaign` | [`server/routers/harness.py`](server/routers/harness.py) |  |
| **`GET`** | `/campaigns/{campaign_id}/progress` | `api_campaign_progress` | [`server/routers/harness.py`](server/routers/harness.py) |  |
| **`POST`** | `/campaigns/{campaign_id}/synthesize` | `api_synthesize_campaign` | [`server/routers/harness.py`](server/routers/harness.py) |  |
| **`GET`** | `/outbox` | `api_list_outbox` | [`server/routers/harness.py`](server/routers/harness.py) |  |
| **`POST`** | `/outbox/{msg_id}/approve` | `api_approve_outbox` | [`server/routers/harness.py`](server/routers/harness.py) |  |
| **`POST`** | `/outbox/{msg_id}/reject` | `api_reject_outbox` | [`server/routers/harness.py`](server/routers/harness.py) |  |
| **`GET`** | `/nop/{magic_token}` | `get_magic_intake_form` | [`server/routers/intake.py`](server/routers/intake.py) |  |
| **`POST`** | `/nop/{magic_token}` | `post_magic_intake_form` | [`server/routers/intake.py`](server/routers/intake.py) |  |
| **`GET`** | `/thematics` | `list_thematics_endpoint` | [`server/routers/knowledge.py`](server/routers/knowledge.py) | Lấy danh mục các chuyên đề công tác. |
| **`POST`** | `/thematics` | `create_thematic_endpoint` | [`server/routers/knowledge.py`](server/routers/knowledge.py) | Thêm chuyên đề mới vào CSDL. Yêu cầu quyền Quản trị viên (Admin). |
| **`POST`** | `/clear` | `clear_rag_endpoint` | [`server/routers/knowledge.py`](server/routers/knowledge.py) | Xoá sạch toàn bộ dữ liệu RAG trong CSDL để nạp lại từ đầu. Yêu cầu quyền Admin. |
| **`POST`** | `/sync-outgoing-catalog` | `sync_outgoing_catalog_endpoint` | [`server/routers/knowledge.py`](server/routers/knowledge.py) | Đồng bộ toàn bộ danh mục văn bản đi từ tệp Excel Master vào kho CSDL SQLite RAG. Yêu cầu quyền Admin. |
| **`GET`** | `/stats` | `get_rag_stats_endpoint` | [`server/routers/knowledge.py`](server/routers/knowledge.py) | Lấy số liệu thống kê tổng thể kho RAG (bao gồm Multi-Vector và FTS5 song ngữ). |
| **`GET`** | `/citation-graph/{so_hieu:path}` | `get_citation_graph_endpoint` | [`server/routers/knowledge.py`](server/routers/knowledge.py) | Tra cứu Đồ thị Liên kết 1-hop 2 chiều (Căn cứ, Triển khai, BI_THAY_THE) theo số hiệu văn bản. |
| **`GET`** | `/documents` | `list_rag_documents_endpoint` | [`server/routers/knowledge.py`](server/routers/knowledge.py) | Liệt kê các văn bản đã được kiểm duyệt và nạp vào kho RAG với bộ lọc đa tiêu chí. |
| **`GET`** | `/documents/{doc_id:path}` | `get_rag_document_endpoint` | [`server/routers/knowledge.py`](server/routers/knowledge.py) | Lấy chi tiết 1 văn bản trong kho RAG kèm các đoạn trích chunks và liên kết. |
| **`PUT`** | `/documents/{doc_id:path}` | `update_rag_document_endpoint` | [`server/routers/knowledge.py`](server/routers/knowledge.py) | Cập nhật siêu dữ liệu văn bản đã nạp trong kho RAG. Yêu cầu quyền Admin. |
| **`DELETE`** | `/documents/{doc_id:path}` | `delete_rag_document_endpoint` | [`server/routers/knowledge.py`](server/routers/knowledge.py) | Xoá 1 văn bản khỏi kho RAG. Yêu cầu quyền Admin. |
| **`POST`** | `/preview` | `preview_rag_upload_endpoint` | [`server/routers/knowledge.py`](server/routers/knowledge.py) | Bước 1: Tiếp nhận tệp tải lên, phân tích bóc tách và trả về bản xem trước |
| **`POST`** | `/commit` | `commit_rag_endpoint` | [`server/routers/knowledge.py`](server/routers/knowledge.py) | Bước 2: Sau khi cán bộ đã kiểm tra và chỉnh sửa xong thông tin, |
| **`GET`** | `/api/search` | `search_documents_endpoint` | [`server/routers/knowledge.py`](server/routers/knowledge.py) | Tìm kiếm nhanh toàn văn FTS5 Song ngữ (Có dấu + Không dấu + Đồng nghĩa) trong kho văn bản. |
| **`GET`** | `/facts` | `list_memory_facts` | [`server/routers/memory.py`](server/routers/memory.py) | Truy vấn sự thật lưỡng thời (ORG hoặc CADRE cá nhân). Cán bộ thường chỉ xem được ký ức của chính mình. |
| **`POST`** | `/facts` | `upsert_memory_fact_endpoint` | [`server/routers/memory.py`](server/routers/memory.py) | Thêm hoặc cập nhật sự thật lưỡng thời (ORG chỉ dành cho Admin; CADRE cho chính cán bộ). |
| **`DELETE`** | `/facts/{fact_id}` | `archive_memory_fact_endpoint` | [`server/routers/memory.py`](server/routers/memory.py) | Lưu trữ (ARCHIVE) một bản ghi sự thật mà không xoá cứng lịch sử. Yêu cầu quyền Admin. |
| **`GET`** | `/episodes/search` | `search_episodes_endpoint` | [`server/routers/memory.py`](server/routers/memory.py) | Tìm kiếm các ca kinh nghiệm tương tự theo Hybrid RRF (FTS5 + Vector nếu có). |
| **`POST`** | `/episodes` | `create_episode_endpoint` | [`server/routers/memory.py`](server/routers/memory.py) | Ghi nhận một ca kinh nghiệm thực chiến mới vào kho trí nhớ. Yêu cầu quyền Admin. |
| **`DELETE`** | `/episodes/{episode_id}` | `archive_episode_endpoint` | [`server/routers/memory.py`](server/routers/memory.py) | Lưu trữ (ARCHIVE) một ca kinh nghiệm và gỡ khỏi FTS5. Yêu cầu quyền Admin. |
| **`POST`** | `/dhtn/suggest` | `suggest_dhtn_routing_endpoint` | [`server/routers/memory.py`](server/routers/memory.py) | Gợi ý phân luồng văn bản đến ĐHTN dựa trên tiền lệ đã duyệt trong agent_episodes. |
| **`POST`** | `/decay` | `decay_stale_memories_endpoint` | [`server/routers/memory.py`](server/routers/memory.py) | Chạy cơ chế quên có chủ đích cho các bản ghi không ghim (pinned=0) lâu ngày không dùng. |
| **`GET`** | `/proposals` | `list_learning_proposals_endpoint` | [`server/routers/memory.py`](server/routers/memory.py) | Liệt kê đề xuất tự học trong hàng đợi HITL (mặc định PENDING_REVIEW). Yêu cầu quyền Admin. |
| **`POST`** | `/proposals/{proposal_id}/approve` | `approve_learning_proposal_endpoint` | [`server/routers/memory.py`](server/routers/memory.py) | Phê duyệt một đề xuất học hỏi (FACT_ORG -> ORG facts, EPISODE -> episodes, SKILL_PATCH -> APPROVED). |
| **`POST`** | `/proposals/{proposal_id}/reject` | `reject_learning_proposal_endpoint` | [`server/routers/memory.py`](server/routers/memory.py) | Từ chối một đề xuất học hỏi (sẽ không nhắc lại). Yêu cầu quyền Admin. |
| **`POST`** | `/consolidate/run` | `run_sleep_consolidation_endpoint` | [`server/routers/memory.py`](server/routers/memory.py) | Kích hoạt thủ công tác vụ Sleep-Time Compute để gom cụm telemetry tin cậy và chạy decay. |
| **`GET`** | `/proposals/{proposal_id}/skill-diff` | `preview_skill_patch_diff_endpoint` | [`server/routers/memory.py`](server/routers/memory.py) | Xem trước Unified Diff và kết quả Regression Gate cho đề xuất SKILL_PATCH (không ghi đĩa). |
| **`POST`** | `/proposals/{proposal_id}/apply-skill` | `apply_skill_patch_endpoint` | [`server/routers/memory.py`](server/routers/memory.py) | Áp dụng bản vá SKILL.md cho đề xuất SKILL_PATCH đã APPROVED (qua Regression Gate & sao lưu .bak). |
| **`POST`** | `/proposals/{proposal_id}/rollback-skill` | `rollback_skill_patch_endpoint` | [`server/routers/memory.py`](server/routers/memory.py) | Hoàn tác 1 chạm một bản vá SKILL_PATCH đã APPLIED (gỡ phẫu thuật hoặc khôi phục từ .bak). |
| **`GET`** | `/zalo` | `zalo_webhook_get` | [`server/routers/zalo_webhook.py`](server/routers/zalo_webhook.py) | Endpoint xác thực webhook (Health check). |
| **`POST`** | `/zalo` | `zalo_webhook_post` | [`server/routers/zalo_webhook.py`](server/routers/zalo_webhook.py) | Tiếp nhận Webhook từ Zalo Bot Platform. |

### Ma trận Phân vai Tệp tin & Hàm Trọng yếu

| Tệp tin | Dòng mã | Lớp / Endpoint | Chức năng & Hàm trọng yếu |
| :--- | :---: | :---: | :--- |
| [`server/__init__.py`](server/__init__.py) | 2 | 0 Funcs | Package server cho Hệ thống Chuyên viên ảo Văn phòng Đảng uỷ xã Công Hải. |
| [`server/ai_connector.py`](server/ai_connector.py) | 1,201 | 1 Classes | server/ai_connector.py |
| [`server/app.py`](server/app.py) | 127 | 3 Endpoints | server/app.py |
| [`server/chat_engine.py`](server/chat_engine.py) | 2,552 | 47 Funcs | server/chat_engine.py |
| [`server/config.py`](server/config.py) | 232 | 0 Funcs | server/config.py |
| [`server/logger.py`](server/logger.py) | 92 | 2 Funcs | server/logger.py |
| [`server/plan_registry.py`](server/plan_registry.py) | 634 | 15 Funcs | server/plan_registry.py |
| [`server/prompts/__init__.py`](server/prompts/__init__.py) | 2 | 0 Funcs | Package chứa các bộ Prompt chuyên sâu tối ưu riêng cho DeepSeek API. |
| [`server/prompts/chat_mode.py`](server/prompts/chat_mode.py) | 48 | 0 Funcs | server/prompts/chat_mode.py |
| [`server/prompts/intent_router.py`](server/prompts/intent_router.py) | 129 | 2 Funcs | server/prompts/intent_router.py |
| [`server/prompts/system_base.py`](server/prompts/system_base.py) | 63 | 0 Funcs | server/prompts/system_base.py |
| [`server/prompts/wf1_tong_hop_bao_cao.py`](server/prompts/wf1_tong_hop_bao_cao.py) | 130 | 1 Funcs | server/prompts/wf1_tong_hop_bao_cao.py |
| [`server/prompts/wf2_thong_bao_ket_luan.py`](server/prompts/wf2_thong_bao_ket_luan.py) | 94 | 1 Funcs | server/prompts/wf2_thong_bao_ket_luan.py |
| [`server/prompts/wf3_giao_viec.py`](server/prompts/wf3_giao_viec.py) | 102 | 1 Funcs | server/prompts/wf3_giao_viec.py |
| [`server/prompts/wf4_tham_dinh.py`](server/prompts/wf4_tham_dinh.py) | 232 | 2 Funcs | server/prompts/wf4_tham_dinh.py |
| [`server/router.py`](server/router.py) | 118 | 1 Funcs | server/router.py |
| [`server/routers/__init__.py`](server/routers/__init__.py) | 6 | 0 Funcs | server/routers |
| [`server/routers/admin.py`](server/routers/admin.py) | 783 | 25 Endpoints, 8 Classes | server/routers/admin.py |
| [`server/routers/auth.py`](server/routers/auth.py) | 250 | 4 Endpoints, 3 Classes | server/routers/auth.py |
| [`server/routers/chat.py`](server/routers/chat.py) | 234 | 9 Endpoints, 2 Classes | server/routers/chat.py |
| [`server/routers/harness.py`](server/routers/harness.py) | 192 | 9 Endpoints, 5 Classes | server/routers/harness.py |
| [`server/routers/intake.py`](server/routers/intake.py) | 226 | 2 Endpoints | server/routers/intake.py |
| [`server/routers/knowledge.py`](server/routers/knowledge.py) | 250 | 13 Endpoints, 3 Classes | server/routers/knowledge.py |
| [`server/routers/memory.py`](server/routers/memory.py) | 423 | 15 Endpoints, 8 Classes | server/routers/memory.py |
| [`server/routers/zalo_webhook.py`](server/routers/zalo_webhook.py) | 584 | 2 Endpoints | server/routers/zalo_webhook.py |
| [`server/services/__init__.py`](server/services/__init__.py) | 6 | 0 Funcs | server/services |
| [`server/services/agent_tools.py`](server/services/agent_tools.py) | 737 | 13 Funcs | server/services/agent_tools.py |
| [`server/services/backup_service.py`](server/services/backup_service.py) | 258 | 6 Funcs | server/services/backup_service.py |
| [`server/services/db_service.py`](server/services/db_service.py) | 3,712 | 86 Funcs | server/services/db_service.py |
| [`server/services/doc_linter.py`](server/services/doc_linter.py) | 917 | 13 Funcs | server/services/doc_linter.py |
| [`server/services/embedding_service.py`](server/services/embedding_service.py) | 363 | 14 Funcs | server/services/embedding_service.py |
| [`server/services/gdrive_service.py`](server/services/gdrive_service.py) | 301 | 6 Funcs | server/services/gdrive_service.py |
| [`server/services/harness_service.py`](server/services/harness_service.py) | 800 | 13 Funcs | server/services/harness_service.py |
| [`server/services/intake_analyzer.py`](server/services/intake_analyzer.py) | 473 | 6 Funcs | server/services/intake_analyzer.py |
| [`server/services/knowledge_loader.py`](server/services/knowledge_loader.py) | 371 | 7 Funcs | server/services/knowledge_loader.py |
| [`server/services/memory_consolidator.py`](server/services/memory_consolidator.py) | 1,370 | 23 Funcs | server/services/memory_consolidator.py |
| [`server/services/memory_service.py`](server/services/memory_service.py) | 861 | 17 Funcs | server/services/memory_service.py |
| [`server/services/query_analyzer.py`](server/services/query_analyzer.py) | 566 | 10 Funcs | server/services/query_analyzer.py |
| [`server/services/rag_service.py`](server/services/rag_service.py) | 2,089 | 27 Funcs | server/services/rag_service.py |
| [`server/services/scheduler_service.py`](server/services/scheduler_service.py) | 668 | 14 Funcs | server/services/scheduler_service.py |
| [`server/services/skill_evolver.py`](server/services/skill_evolver.py) | 913 | 21 Funcs | server/services/skill_evolver.py |
| [`server/services/zalo_api.py`](server/services/zalo_api.py) | 210 | 7 Funcs | server/services/zalo_api.py |
| [`server/services/zalo_bot_service.py`](server/services/zalo_bot_service.py) | 213 | 7 Funcs | server/services/zalo_bot_service.py |
| [`server/utils/__init__.py`](server/utils/__init__.py) | 6 | 0 Funcs | server/utils |
| [`server/utils/text_processing.py`](server/utils/text_processing.py) | 120 | 3 Funcs | server/utils/text_processing.py |
| [`server/workflows/__init__.py`](server/workflows/__init__.py) | 2 | 0 Funcs | Package chứa logic thực thi 4 workflow nghiệp vụ cốt lõi. |
| [`server/workflows/wf1_synthesizer.py`](server/workflows/wf1_synthesizer.py) | 54 | 2 Funcs | server/workflows/wf1_synthesizer.py |
| [`server/workflows/wf2_conclusions.py`](server/workflows/wf2_conclusions.py) | 53 | 2 Funcs | server/workflows/wf2_conclusions.py |
| [`server/workflows/wf3_dispatch.py`](server/workflows/wf3_dispatch.py) | 52 | 2 Funcs | server/workflows/wf3_dispatch.py |
| [`server/workflows/wf4_appraisal.py`](server/workflows/wf4_appraisal.py) | 781 | 14 Funcs | server/workflows/wf4_appraisal.py |
| [`scripts/__init__.py`](scripts/__init__.py) | 23 | 0 Funcs | Package scripts: Bộ công cụ tự động hóa văn thư và thẩm định văn bản Đảng |
| [`scripts/backup_to_gdrive.py`](scripts/backup_to_gdrive.py) | 103 | 1 Funcs | scripts/backup_to_gdrive.py |
| [`scripts/build_indicator_registry.py`](scripts/build_indicator_registry.py) | 325 | 1 Funcs | Tạo cơ sở dữ liệu các chỉ tiêu Nghị quyết Đại hội Đảng bộ xã Công Hải lần thứ I, nhiệm kỳ 2025 - 2030 |
| [`scripts/build_plan_registry.py`](scripts/build_plan_registry.py) | 188 | 1 Funcs | Khởi tạo và biên soạn Sổ Kế hoạch - Chỉ đạo nghiệp vụ của Đảng uỷ xã Công Hải |
| [`scripts/deploy_remote.py`](scripts/deploy_remote.py) | 184 | 3 Funcs | scripts/deploy_remote.py |
| [`scripts/dhtn_create_draft.py`](scripts/dhtn_create_draft.py) | 836 | 14 Funcs | Trình dự thảo văn bản đi trọn gói lên Hệ thống ĐHTN (dhtn.dcs.vn) qua Chrome CDP 9229. |
| [`scripts/dhtn_scan_new.py`](scripts/dhtn_scan_new.py) | 571 | 1 Classes | scripts/dhtn_scan_new.py |
| [`scripts/dhtn_sync_vb_di.py`](scripts/dhtn_sync_vb_di.py) | 717 | 12 Funcs | scripts/dhtn_sync_vb_di.py |
| [`scripts/doc_reader.py`](scripts/doc_reader.py) | 986 | 18 Funcs | scripts/doc_reader.py (v2) |
| [`scripts/export_docx.py`](scripts/export_docx.py) | 1,611 | 1 Classes | scripts/export_docx.py |
| [`scripts/generate_code_map.py`](scripts/generate_code_map.py) | 308 | 1 Classes | scripts/generate_code_map.py |
| [`scripts/generate_project_context.py`](scripts/generate_project_context.py) | 350 | 5 Funcs | scripts/generate_project_context.py |
| [`scripts/mcp_conghai_server.py`](scripts/mcp_conghai_server.py) | 883 | 6 Funcs | scripts/mcp_conghai_server.py |
| [`scripts/pull_db_from_vps.py`](scripts/pull_db_from_vps.py) | 117 | 1 Funcs | scripts/pull_db_from_vps.py |
| [`scripts/push_rag_to_vps.py`](scripts/push_rag_to_vps.py) | 1,102 | 15 Funcs | scripts/push_rag_to_vps.py |
| [`scripts/reindex_multivector.py`](scripts/reindex_multivector.py) | 340 | 4 Funcs | scripts/reindex_multivector.py |
| [`scripts/run_zalo_bot.py`](scripts/run_zalo_bot.py) | 93 | 1 Funcs | scripts/run_zalo_bot.py |
| [`scripts/seed_database.py`](scripts/seed_database.py) | 175 | 3 Funcs | scripts/seed_database.py |

<!-- AUTO_GENERATED_SYMBOLS_END -->

---

## 🛠️ 7. HƯỚNG DẪN CẬP NHẬT BẢN ĐỒ MÃ NGUỒN

Mỗi khi đồng chí hoặc AI hoàn thành một đợt phát triển tính năng, thêm endpoint mới hoặc mở rộng các service, hãy chạy lệnh sau để tự động cập nhật phân đoạn danh mục mã nguồn bên trên:

```powershell
python scripts/generate_code_map.py --update-map
```

Lệnh này sẽ quét toàn bộ AST của các file Python, trích xuất tất cả hàm, lớp và endpoint mới nhất và đồng bộ vào tài liệu này trong vòng **chưa đầy 1 giây**!
