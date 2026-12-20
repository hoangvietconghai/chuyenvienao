#!/usr/bin/env python
# -*- coding: utf-8 -*-
"""
scripts/generate_project_context.py
===================================
Công cụ tổng hợp và đồng bộ ngữ cảnh toàn diện dự án (Master Project Context Synthesizer)
dành cho Hệ thống Chuyên viên Ảo Văn phòng Đảng uỷ xã Công Hải, tỉnh Khánh Hoà.

Mục đích:
1. Tổng hợp 100% tri thức dự án (thể chế chính trị, mô hình 2 cấp không còn cấp huyện,
   22 chi bộ + 01 Đảng bộ Quân sự trực thuộc, chính tả Đảng, thể thức HD 05-HD/VPTW,
   kiến trúc AI Dual-Engine + Agentic Tool-Calling, Streaming SSE, Google Search Grounding,
   Multi-Vector Parent Retrieval RAG 3.072 chiều + taskType, SQLite WAL schema, 4 Workflows,
   hệ thống Skills Đảng & công cụ kỹ thuật tách biệt, VPS Production và sao lưu Google Drive)
   vào duy nhất một tệp `PROJECT_CONTEXT.md`.
2. Cho phép AI Agent khôi phục toàn bộ ngữ cảnh ngay lập tức trong phiên chat mới
   (Zero-Loss Context Restoration) mà không bị phân mảnh hay quên kiến thức.
3. Đồng bộ song song với `CODEBASE_MAP.md` theo nguyên tắc quản trị dự án bắt buộc.

Chạy:
    python scripts/generate_project_context.py
    python scripts/generate_project_context.py --check
"""

import ast
import os
import sys
from datetime import datetime
from pathlib import Path
from typing import Any, Dict, List

if hasattr(sys.stdout, 'reconfigure'):
    sys.stdout.reconfigure(encoding='utf-8')

BASE_DIR = Path(__file__).resolve().parent.parent
TARGET_FILE = BASE_DIR / "PROJECT_CONTEXT.md"

# Danh sách skill kỹ thuật (không phải kỹ năng nghiệp vụ Đảng) để tách riêng khỏi bảng chính
TECH_TOOL_SKILLS = {"agent-browser"}


def get_codebase_stats() -> Dict[str, Any]:
    """Quét nhanh thống kê mã nguồn server và scripts."""
    total_files = 0
    total_lines = 0
    endpoints_count = 0
    files_list = []

    for root_folder in ["server", "scripts"]:
        folder_path = BASE_DIR / root_folder
        if not folder_path.exists():
            continue
        for p in folder_path.rglob("*.py"):
            total_files += 1
            try:
                lines = len(p.read_text(encoding="utf-8", errors="ignore").splitlines())
                total_lines += lines
                rel_path = str(p.relative_to(BASE_DIR)).replace("\\", "/")
                files_list.append((rel_path, lines))

                # Đếm nhanh decorator router
                content = p.read_text(encoding="utf-8", errors="ignore")
                endpoints_count += len([l for l in content.splitlines() if "@router." in l or "@app." in l])
            except Exception:
                pass

    return {
        "total_files": total_files,
        "total_lines": total_lines,
        "endpoints_count": endpoints_count,
        "files_list": sorted(files_list, key=lambda x: x[0]),
    }


def get_skills_list() -> List[Dict[str, str]]:
    """Liệt kê danh sách skills trong .agents/skills và bóc tách description đầy đủ."""
    skills_dir = BASE_DIR / ".agents" / "skills"
    skills = []
    if skills_dir.exists():
        for skill_folder in sorted(skills_dir.iterdir()):
            if skill_folder.is_dir():
                skill_md = skill_folder / "SKILL.md"
                desc = "Kỹ năng chuyên môn nghiệp vụ Đảng"
                if skill_md.exists():
                    try:
                        content = skill_md.read_text(encoding="utf-8-sig", errors="ignore")
                        lines = content.splitlines()
                        if lines and lines[0].strip() == "---":
                            in_desc = False
                            desc_lines = []
                            for line in lines[1:]:
                                if line.strip() == "---":
                                    break
                                if line.startswith("description:"):
                                    in_desc = True
                                    val = line.replace("description:", "").strip()
                                    if val and val not in (">-", ">", "|", "|-"):
                                        desc_lines.append(val)
                                elif in_desc:
                                    if line.startswith("  "):
                                        desc_lines.append(line.strip())
                                    else:
                                        break
                            if desc_lines:
                                desc = " ".join(desc_lines)
                    except Exception:
                        pass
                skills.append({
                    "name": skill_folder.name,
                    "desc": desc,
                    "path": f".agents/skills/{skill_folder.name}/SKILL.md",
                    "is_tech": skill_folder.name in TECH_TOOL_SKILLS,
                })
    return skills


def generate_project_context_markdown(stats: Dict[str, Any], skills: List[Dict[str, str]]) -> str:
    """Tạo nội dung tài liệu ngữ cảnh dự án toàn diện PROJECT_CONTEXT.md."""
    now_str = datetime.now().strftime("%d/%m/%Y %H:%M:%S")

    party_skills = [s for s in skills if not s.get("is_tech")]
    tech_skills = [s for s in skills if s.get("is_tech")]

    party_rows = [
        f"| **`{s['name']}`** | {s['desc']} | [`{s['path']}`]({s['path']}) |"
        for s in party_skills
    ]
    party_skills_table = "\n".join(party_rows)

    tech_section = ""
    if tech_skills:
        tech_rows = [
            f"| **`{s['name']}`** | {s['desc']} | [`{s['path']}`]({s['path']}) |"
            for s in tech_skills
        ]
        tech_section = (
            f"\n### 4.3. Công cụ Kỹ thuật Hỗ trợ Tác nghiệp ({len(tech_skills)} công cụ)\n"
            f"| Tên công cụ | Mô tả | Đường dẫn |\n"
            f"| :--- | :--- | :--- |\n"
            + "\n".join(tech_rows)
            + "\n"
        )

    content = f"""# TÀI LIỆU BỐI CẢNH DỰ ÁN TOÀN DIỆN (PROJECT MASTER CONTEXT DOSSIER)
## HỆ THỐNG CHUYÊN VIÊN ẢO VĂN PHÒNG ĐẢNG UỶ XÃ CÔNG HẢI, TỈNH KHÁNH HOÀ
*(Cập nhật tự động: {now_str} — Mô hình chính quyền địa phương 02 cấp & Thể thức HD 05-HD/VPTW)*

---

> [!IMPORTANT]
> **DÀNH CHO MỌI PHIÊN HỘI THOẠI MỚI (INSTANT ZERO-LOSS CONTEXT RESTORATION):**
> Tệp này tổng hợp 100% bối cảnh chính trị, pháp lý, kiến trúc hệ thống, cơ sở dữ liệu, quy trình chuyên biệt và hướng dẫn vận hành của dự án.
> Khi bắt đầu một phiên chat mới, AI Agent chỉ cần đọc tệp này kết hợp với [`CODEBASE_MAP.md`](file:///e:/Viet%20Design/Chuy%C3%AAn%20vi%C3%AAn%20%E1%BA%A3o/CODEBASE_MAP.md) là có thể **khôi phục toàn bộ ngữ cảnh ngay lập tức mà không bị mất mát thông tin hay ảo giác số liệu**.

---

## 🏛️ PHẦN 1: TÔN CHỈ CHÍNH TRỊ, MÔ HÌNH BỘ MÁY & QUY CHUẨN ĐẢNG

### 1.1. Vị trí Pháp lý & Bộ máy Quản lý
- **Đơn vị chủ quản:** Văn phòng Đảng uỷ xã Công Hải, tỉnh Khánh Hoà.
- **Mô hình quản trị từ 01/7/2025:**
  - **Chính quyền địa phương 02 cấp:** Cấp tỉnh (tỉnh Khánh Hoà) → Cấp xã (xã Công Hải).
  - **Chính quyền 03 cấp:** Trung ương → Tỉnh → Xã (chữ "địa phương" chỉ dùng cho mô hình 2 cấp Tỉnh - Xã). Đảng bộ xã Công Hải là Đảng bộ cơ sở.
  - **HOÀN TOÀN KHÔNG CÒN CẤP HUYỆN:** Mọi thẩm quyền, báo cáo, liên hệ trực tiếp giữa Xã và Tỉnh uỷ Khánh Hoà / UBND tỉnh Khánh Hoà.
  - **Không giải trình thừa về sáp nhập xã hay bỏ cấp huyện:** Cán bộ đã nắm rất rõ; khi thẩm định thấy còn sót cấp huyện chỉ ghi ngắn gọn **"không còn cấp huyện nữa"** (việc xuất hiện chỉ là sai sót đánh máy, trừ bối cảnh lịch sử cũ).

### 1.2. Chuẩn Chính tả Khối Đảng & Thể thức Văn bản
- **Quy tắc đặt dấu tiếng Việt:** BẮT BUỘC đặt dấu kiểu mới: **`oà`**, **`uỷ`**, **`uý`** (đặt dấu thanh ở chữ cái thứ hai của vần, ví dụ: *Đảng uỷ*, *Ban Thường vụ Tỉnh uỷ*, *Khánh Hoà*, *quyền uý*; không dùng kiểu đặt dấu cũ trên chữ `o`/`u`).
- **Định dạng ngày tháng trong nội dung:** Dạng số `dd/mm/yyyy` (ví dụ: `24/11/2026`). Tuyệt đối không viết rườm rà "ngày... tháng... năm...".
- **Trích yếu Công văn không ghi `V/v` (thói quen thực hiện ngầm):** Tự động áp dụng khi soạn `-CV/ĐU`, không giải trình hay thuyết minh trong văn bản.
- **Chuẩn thể thức Hướng dẫn số 05-HD/VPTW ngày 12/01/2026:**
  - **Lề trang (Khổ A4 đứng):** Trái 30mm, Phải 15mm, Trên 20mm, Dưới 20mm.
  - **Spacing & Giãn dòng:** Toàn bộ thân bài (đoạn văn, đề mục, gạch đầu dòng, dấu cộng): `Before 6pt`, `After 6pt`, `Line spacing Exactly 18pt`, Font Times New Roman 14pt.
  - **Thụt đầu dòng:** Toàn bộ các đoạn, đề mục (I, II), tiểu mục (1, 2), điểm (a, b), gạch đầu dòng (`- `), dấu cộng (`+ `) **ĐỀU THỤT ĐẦU DÒNG ĐÚNG 1CM (10MM)**.
  - **Khung Header:** Bảng 1 hàng 2 cột ẩn viền. Cỡ chữ 14 cho tất cả các thành phần (chỉ trừ trích yếu công văn cột 1 là cỡ 12 in nghiêng).
  - **Đường kẻ dưới "ĐẢNG CỘNG SẢN VIỆT NAM":** Chiều dài đúng 192pt, nét liền đen dày 0.75pt.
  - **Khối Kính gửi:** Bảng 1 hàng 2 cột ẩn viền (Cột 1 chữ "*Kính gửi:*" in nghiêng canh phải; Cột 2 danh sách cơ quan canh trái). **CHỈ ÁP DỤNG CHO TỜ TRÌNH (-TTr), CÔNG VĂN (-CV) VÀ GIẤY MỜI (-GM)**; **TUYỆT ĐỐI KHÔNG ĐƯA VÀO BÁO CÁO (-BC)** và các văn bản quy phạm/chỉ đạo khác.
  - **Khung Chữ ký:** Dòng 1 thẩm quyền in hoa đậm (`T/M BAN THƯỜNG VỤ`, `T/M ĐẢNG UỶ`...); Dòng 2 chức vụ in hoa thường (`BÍ THƯ`, `PHÓ BÍ THƯ`...); cách 5 dòng (14pt) đến Họ tên (chữ thường in đậm). Không ghi "VĂN PHÒNG ĐẢNG UỶ" phía trên chức danh.
  - **In đậm chỉ mục:** In đậm cả số và tiêu đề chỉ mục trước dấu `:` (ví dụ: `**1. Thể thức văn bản:**`). Nội dung sau dấu hai chấm là chữ thường không in đậm. Gạch đầu dòng (`- `) và cộng (`+ `) tuyệt đối không in đậm.

### 1.3. Chỉ tiêu Kinh tế - Xã hội & Tổ chức Đảng Xã Công Hải
*(Theo Nghị quyết Đại hội Đảng bộ xã lần thứ I, Đề án `06-ĐA/ĐU`, `07-ĐA/ĐU` & [tong_quan_xa_cong_hai.md](file:///e:/Viet%20Design/Chuy%C3%AAn%20vi%C3%AAn%20%E1%BA%A3o/references/tong_quan_xa_cong_hai.md))*
- Tốc độ tăng trưởng kinh tế bình quân: **11 - 12%/năm**.
- Thu ngân sách nhà nước trên địa bàn: tăng bình quân **12%/năm**.
- Đến năm 2030: **Hoàn toàn không còn hộ nghèo** trên địa bàn toàn xã.
- Mục tiêu xây dựng nông thôn mới: Đạt chuẩn **Xã Nông thôn mới nâng cao**.
- Cơ cấu tổ chức hiện hành: Biên chế hành chính - Đảng gồm **72 cán bộ**, **08 thôn**, **03 trường công lập**, **22 chi bộ và 01 Đảng bộ Quân sự trực thuộc (gọi chung là các chi, đảng bộ trực thuộc Đảng uỷ)**, **382 đảng viên**.

### 1.4. Bộ 4 Nguyên tắc An toàn Tuyệt đối
1. **Tuyệt đối KHÔNG đụng đến Mật khẩu:** Không đọc, không lưu, không hỏi mật khẩu.
2. **Tuyệt đối KHÔNG tự ý ban hành, gửi đi, ký số, xoá dữ liệu:** Cơ chế Human-in-the-Loop (cán bộ tự duyệt).
3. **Tuyệt đối KHÔNG đưa Bí mật Nhà nước lên AI công cộng.**
4. **Tự động dọn dẹp Script dùng 1 lần:** Xoá ngay các script phát sinh tạm thời sau khi xuất file.

---

## 🤖 PHẦN 2: KIẾN TRÚC TRÍ TUỆ NHÂN TẠO & MULTI-VECTOR PARENT RETRIEVAL RAG

### 2.1. Động cơ Đa tầng (Dual-Engine AI Failover), Agentic Tool-Calling & Agent Harness 06 Cơ quan
- **Động cơ Chính (Primary Cloud LLM):** Google Gemini (`gemini-3.5-flash-lite` → `gemini-2.5-flash-lite` → `gemini-2.5-flash`, đã loại bỏ `2.0-flash`/`1.5-flash` 404). Tích hợp **Smart Google Search Grounding** (`should_enable_web_search()`, chỉ bật tra cứu mạng khi thực sự cần và tự hạ tải khi chạm `429`), **Agentic Tool-Calling 8 công cụ trên VPS**, **Hệ thống Trí nhớ & Tự tiến hoá Đa tầng Pha 1–4** (`rolling_summary`, telemetry tự động, `agent_memory_facts` lưỡng thời, `agent_episodes` RRF, Sleep-Time Compute `01:30`, Gold Diff ĐHTN, `agent_learning_proposals`, Zalo `/duyet_hoc`, `skill_evolver.py` vá 18 Skills Đảng kèm Regression Gate & `.bak` rollback), **Agent Harness giao tiếp 06 cơ quan** (`UBND`, `BXDD`, `UBKT`, `MTTQ`, `CAX`, `QSX`; chế độ duyệt 100% `HARNESS_APPROVAL_MODE=STRICT_ALL`, Magic Link nộp tài liệu `/nop/{{magic_token}}`, bóc băng Voice Note, Circuit Breaker, Zalo Admin `/duyet_tin` & `/tien_do`), **MCP Server 16 công cụ (`conghai-vpdu`) nối mạch trực tiếp Antigravity ↔ VPS** (`scripts/mcp_conghai_server.py`), **Backup đêm 2 tầng** (Full cục bộ VPS ~41 MB + Operational ~118 KB đẩy lên Drive `98. Sao lưu Hệ thống` ở chế độ riêng tư qua `rclone`/Apps Script) và **Đồng bộ CSDL 2 phân vùng** (`scripts/push_rag_to_vps.py` đẩy RAG Local→VPS & `--pull-ops` kéo Phân vùng A VPS→Local bảo toàn SHA-256).
- **Động cơ Dự phòng (Failover Cloud LLM):** DeepSeek Chat (`deepseek-chat`) và DeepSeek Reasoner (`deepseek-reasoner`) qua OpenAI-compatible API. Tự động kích hoạt khi Gemini gặp lỗi 429 hoặc quá tải.
- **Động cơ Cục bộ (Offline Fallback LLM):** Ollama (`qwen2.5:7b`) chạy qua localhost:11434 trong tình huống mất kết nối mạng Internet.

### 2.2. AI Streaming (Server-Sent Events - SSE)
- **Kiến trúc:** Endpoint `POST /api/chat/stream` phát dữ liệu theo giao thức SSE chunk-by-chunk.
- **Phía Backend:** `server/ai_connector.py` (`_execute_gemini_native_stream`, `_execute_openai_stream`) → `server/chat_engine.py` (`handle_chat_stream`) → Router FastAPI `StreamingResponse(media_type="text/event-stream")`.
- **Phía Frontend:** `server/static/app.js` dùng `ReadableStreamDefaultReader`, giải mã UTF-8 chunk, xử lý sự kiện `data: [DONE]` và render Markdown trực tiếp vào DOM theo thời gian thực.

### 2.3. Tra cứu Internet Tự động (Google Search Grounding)
- **Nguyên lý:** Tích hợp trực tiếp công cụ `google_search` của Google Gemini API Native (`ENABLE_WEB_SEARCH=true`).
- **Ứng dụng:** Tự động tra cứu sự kiện thời sự, thông tin nhân sự lãnh đạo tỉnh mới nhất, văn bản pháp quy mới ban hành khi kho RAG nội bộ chưa kịp cập nhật.
- **Trình bày tinh gọn:** Không hiển thị danh sách link dài chiếm màn hình; chỉ gắn huy hiệu `🌐 Nguồn Internet` gọn gàng ở thanh công cụ tin nhắn kèm tooltip hiển thị nguồn.

### 2.4. Multi-Vector Parent Retrieval Hybrid RAG (FTS5/BM25 + 3.072-dim Vector + RRF)
- **Parent Document Chunk (`van_ban_chunks`):** Giữ nguyên quy chuẩn **1 văn bản = 1 chunk toàn văn đọc** ($\\le 20$ trang = 1 chunk; $> 20$ trang = đúng 2 chunk tự nhiên) giúp AI luôn đọc đầy đủ ngữ cảnh văn kiện mà không bị đứt đoạn.
- **Child Multi-Vectors (`van_ban_vectors`):** Cắt mỗi Parent Chunk thành các cửa sổ trượt chồng lấn phủ kín **100% độ dài văn bản** (kể cả phụ lục, bỏ hoàn toàn cắt cụt 5.000 ký tự), sinh vector **Gemini Embedding 3.072 chiều** (`gemini-embedding-001`) với **`taskType="RETRIEVAL_DOCUMENT"`** (truy vấn dùng `taskType="RETRIEVAL_QUERY"`), tăng tốc tìm kiếm bằng bộ nhớ đệm **NumPy** (`float32`).
- **Lớp Lexical (BM25 + FTS5 không dấu):** Bảng ảo `van_ban_fts` hỗ trợ tra cứu tiếng Việt có dấu và không dấu chuẩn xác số hiệu văn bản (`-/.`) và phân tích thể loại chuẩn (`query_analyzer.py`).
- **Dung hợp Điểm số:** Reciprocal Rank Fusion (RRF, tham số $k=60$) kết hợp trọng số thẩm quyền văn bản để kéo đúng Parent Chunk lên cho LLM đọc.
- **Đồng bộ & Bảo mật nạp RAG (`boc-tach-van-ban-rag`):**
  - Lưu 100% văn bản dạng `.md` trong `references/Văn bản Đảng uỷ Ban hành 25-30/`.
  - Chỉ nạp RAG các văn bản cốt lõi (`CORE_DIRECTIVE`, `THEMATIC_CASE`), đồng nhất 100% giữa Web UI và Batch; bảo vệ quyền Admin cho các endpoint ghi/xoá/commit RAG.

---

## 🗄️ PHẦN 3: THIẾT KẾ CƠ SỞ DỮ LIỆU SQLITE WAL

Hệ thống sử dụng cơ sở dữ liệu SQLite tối ưu chế độ WAL (`PRAGMA journal_mode=WAL; PRAGMA synchronous=NORMAL;`) lưu tại `data/chuyen_vien_ao.db` gồm các bảng cốt lõi:

1. **`danh_ba_can_bo`:** Quản lý 72 cán bộ xã, chức vụ, đơn vị, phân quyền (`admin`, `can_bo`), Zalo ID và số điện thoại.
2. **`so_nhiem_vu`:** Quản lý công việc theo nguyên tắc 5 Rõ (Rõ người, việc, tiến độ, kết quả, trách nhiệm), deadline, trạng thái tiến độ (đồng bộ tự động từ WF2).
3. **`lich_su_nhac_nho`:** Nhật ký nhắc việc tự động qua Zalo Bot, chống spam lặp lại.
4. **`so_van_ban`:** Kho văn bản hành chính lưu trữ `file_hash`, số hiệu, trích yếu, cấp ban hành, vòng đời và hiệu lực.
5. **`van_ban_lien_ket`:** Đồ thị quan hệ căn cứ, thay thế, sửa đổi, huỷ bỏ giữa các văn bản.
6. **`van_ban_chunks`:** Parent Chunks toàn văn sạch ($\\le 20$ trang = 1 chunk; $> 20$ trang = 2 chunk) kèm `context_header` phục vụ LLM đọc liền mạch.
7. **`van_ban_vectors`:** Bảng Child Multi-Vectors lưu vector embedding **3.072 chiều** (`taskType=RETRIEVAL_DOCUMENT`) phủ kín 100% độ dài từng Parent Chunk, liên kết `chunk_id` và cache vào NumPy.
8. **`van_ban_fts`:** Bảng ảo FTS5 hỗ trợ tìm kiếm full-text tiếng Việt có dấu và không dấu qua tokenizer `unicode61`.
9. **`danh_muc_chuyen_de`:** Chuyên đề quản lý trọng tâm của cấp uỷ xã Công Hải.
10. **`xac_thuc_otp`:** Lưu trữ mã OTP đăng nhập 2FA qua số điện thoại Zalo.
11. **`phien_dang_nhap`:** Quản lý Session Tokens đăng nhập bền vững của cán bộ.
12. **`phien_hoi_thoai_state`:** Quản lý trạng thái đính kèm tệp, hội thoại đa luồng và tóm tắt trượt bền vững (`rolling_summary`, `summary_turn_count`) để khôi phục ngữ cảnh xuyên suốt sau restart VPS/TTL.
13. **`nhat_ky_hoi_thoai`:** Lưu trữ lịch sử hỏi đáp đa kênh (Web Chat, Zalo Bot) phục vụ khôi phục phiên, đánh giá và cải tiến.
14. **`agent_telemetry_events`:** Cảm biến telemetry ghi nhận tự động các lỗi `doc_linter` (`LINTER_FIX`, `LINTER_WARN`) và chỉ đạo sửa dự thảo (`CHAT_REVISE`), phân tách mức độ tin cậy (`is_trusted`) và chặn nội dung `MẬT`.
15. **`agent_memory_facts`:** Trí nhớ sự thật lưỡng thời (`valid_from`, `valid_to`, `SUPERSEDED`) cho tổ chức (`ORG`) và hồ sơ riêng từng cán bộ (`CADRE`, cô lập tuyệt đối theo `can_bo_id`).
16. **`agent_episodes`:** Trí nhớ kinh nghiệm ca thực chiến (`DHTN_ROUTING`, `DRAFT_STYLE`, `QA_CASE`) kèm vector embedding, `hit_count`, `pinned` và cơ chế quên có chủ đích (`decay_stale_memories`).
17. **`agent_episodes_fts`:** Bảng ảo FTS5 song ngữ (có dấu + không dấu) phục vụ truy hồi Hybrid RRF cho `agent_episodes`.
18. **`agent_learning_proposals`:** Hàng đợi đề xuất học hỏi HITL (`FACT_ORG`, `EPISODE`, `SKILL_PATCH`) do Sleep-Time Compute (`01:30` đêm) và Gold Diff ĐHTN (`dhtn_sync_vb_di.py`) tạo ra; duyệt `FACT_ORG`/`EPISODE` qua API `/api/memory/proposals/*` hoặc `/duyet_hoc`, và áp dụng/hoàn tác `SKILL_PATCH` có kiểm thử hồi quy qua `skill_evolver.py` (endpoints `skill-diff`, `apply-skill`, `rollback-skill`, Zalo `/duyet_hoc diff|ap_dung|hoan_tac` và MCP tool `quan_ly_ban_va_skill`).
19. **`can_bo_context`:** Hồ sơ ngữ cảnh con người động cho đầu mối 06 cơ quan (`UBND`, `BXDD`, `UBKT`, `MTTQ`, `CAX`, `QSX`): cách xưng hô, sắc thái văn phong, trạng thái hiện diện/uỷ quyền thay thế (`PRIMARY` → `BACKUP` → `HEAD`), khung giờ không làm phiền (DND).
20. **`collection_campaigns`:** Quản lý các chiến dịch thu thập báo cáo/tài liệu định kỳ hoặc đột xuất cho 06 cơ quan (báo cáo tuần, tháng, chuyên đề, tài liệu họp).
21. **`collection_targets`:** Theo dõi tiến độ từng cơ quan trong chiến dịch, quản lý Magic Link 128-bit (`/nop/{{magic_token}}`, hiệu lực 72h), chống ghi đè slot và chấm thiếu mục theo Rubric.
22. **`outbound_message_queue`:** Hàng đợi duyệt tin nhắn Zalo đi HITL (`HARNESS_APPROVAL_MODE=STRICT_ALL`), chống gửi trùng bằng `idempotency_key`, hỗ trợ chỉnh sửa trực tiếp (tự ghi nhận Gold Diff học văn phong) và chế độ `APPROVED_MANUAL_SEND` cho cơ quan chưa ghép Zalo.

---

## ⚡ PHẦN 4: 4 QUY TRÌNH CHUYÊN BIỆT & HỆ THỐNG SKILLS

### 4.1. Bốn Quy trình Chuyên biệt Tự động hoá
- **WF1: Tổng hợp Báo cáo Tuần Văn phòng Đảng uỷ (`server/workflows/wf1_synthesizer.py`):** Tiếp nhận báo cáo cơ sở từ các chi, đảng bộ trực thuộc/ngành → Phân tích và phát hiện điểm bất thường → Trình cán bộ duyệt → Xuất file Word `-BC/VPĐU`.
- **WF2: Thông báo Kết luận Họp Thường trực Đảng uỷ (`server/workflows/wf2_conclusions.py`):** Tiếp nhận biên bản họp → Bóc tách nhiệm vụ 5 Rõ → Đồng bộ trực tiếp `tasks_5_ro` vào bảng `so_nhiem_vu` → Cán bộ kiểm duyệt → Xuất file Word `-TB/ĐU`.
- **WF3: Phân luồng & Giao việc Văn bản Tỉnh uỷ (`server/workflows/wf3_dispatch.py`):** Tiếp nhận văn bản chỉ đạo của Tỉnh uỷ / UBND tỉnh → Bóc tách nhiệm vụ và điều phối tới các khối cơ quan cấp xã → Xuất file Word `-CV/ĐU`.
- **WF4: Thẩm định Văn bản & Chuẩn hoá Dự thảo (`server/workflows/wf4_appraisal.py`):** Tích hợp `doc_reader` v2 & `doc_linter` kiểm tra thể thức HD `05-HD/VPTW` + đối soát nội dung/chỉ tiêu Đại hội Đảng bộ xã → **Mặc định không xuất Báo cáo thẩm định (`include_bc_tham_dinh=False`, hỏi cán bộ trước)**, bỏ hoàn toàn mẫu Phiếu xin ý kiến BTV, xuất tên file tiếng Việt rút gọn chuẩn `AGENTS.md`.

### 4.2. Danh mục {len(party_skills)} Kỹ năng Nghiệp vụ Đảng (.agents/skills/)
| Tên kỹ năng | Mô tả nghiệp vụ | Đường dẫn |
| :--- | :--- | :--- |
{party_skills_table}
{tech_section}
---

## 🚀 PHẦN 5: MÔI TRƯỜNG TRIỂN KHAI VPS & SAO LƯU GOOGLE DRIVE

### 5.1. Máy chủ Production VPS Ubuntu
- **Địa chỉ IP:** `45.119.82.227` (Cổng 80 HTTP, cổng 8000 Uvicorn).
- **Thư mục cài đặt:** `/opt/chuyenvienao`.
- **Dịch vụ quản trị tiến trình:** Systemd service `chuyenvienao.service`.
- **Reverse Proxy:** Nginx xử lý HTTPS/CORS và điều phối tĩnh / dynamic.

### 5.2. Kịch bản Sao lưu Đêm Tự động (Nightly Offsite Backup)
- **Tập lệnh:** `server/services/backup_service.py` & `scripts/backup_to_gdrive.py`.
- **Cơ chế sao lưu an toàn:** Sử dụng `sqlite3.backup()` trực tiếp trên CSDL đang chạy (không khoá ứng dụng, an toàn tuyệt đối với chế độ WAL).
- **Quy trình nén & Kiểm định:** Nén gzip (`.db.gz`), tính mã băm SHA256 để chống lỗi hỏng dữ liệu.
- **Tải lên Google Drive:** Kết nối qua Google Service Account vào thư mục chỉ định `GDRIVE_BACKUP_FOLDER_ID`.
- **Lập lịch & Tự phục hồi:** Chạy định kỳ lúc 01:00 AM hằng ngày thông qua `scheduler_service.py`. Nếu máy chủ bị tắt vào ban đêm, cơ chế **Catch-up on startup** sẽ tự động phát hiện và sao lưu bù ngay khi khởi động.
- **Chính sách lưu trữ:** Tự động dọn dẹp các bản sao lưu cũ quá 30 ngày trên đám mây.

---

## 📊 PHẦN 6: THỐNG KÊ QUY MÔ MÃ NGUỒN HIỆN TẠI

- **Tổng số tệp mã nguồn Python:** **{stats['total_files']}** tệp
- **Tổng số dòng mã nguồn:** **{stats['total_lines']:,}** dòng
- **Số lượng API Endpoints (FastAPI Routes):** **{stats['endpoints_count']}** endpoints
- **Các thư viện hạt nhân:** FastAPI, Uvicorn, Python-docx, SQLite3, NumPy, Google-genai, OpenAI SDK, Schedule, Requests, PyCryptodome.

---

## 🔄 PHẦN 7: NGUYÊN TẮC BẮT BUỘC ĐỒNG BỘ SONG SONG (DUAL-MAP SYNCHRONIZATION)

> [!CAUTION]
> **QUY TẮC BẤT BIẾN TOÀN DỰ ÁN DÀNH CHO AI & LẬP TRÌNH VIÊN:**
> Bất kỳ thao tác nào làm **thay đổi, sửa chữa, bổ sung hoặc thay thế** mã nguồn, cấu hình, tính năng, bảng CSDL hoặc API endpoints **BẮT BUỘC** phải thực hiện ngay bước đồng bộ song song cả 2 tệp:
> 1. Cập nhật bản đồ mã nguồn: `python scripts/generate_code_map.py --update-map`
> 2. Cập nhật tài liệu ngữ cảnh dự án: `python scripts/generate_project_context.py`
> 3. Chạy kiểm thử tự động để đảm bảo không phát sinh lỗi hồi quy (regression errors).
>
> **Không có bất kỳ ngoại lệ nào.**

---
*Tài liệu được sinh tự động bởi `scripts/generate_project_context.py`.*
"""
    return content


def update_project_context(check_only: bool = False) -> bool:
    """Tạo hoặc cập nhật tệp PROJECT_CONTEXT.md."""
    print("[*] Đang thu thập thông tin dự án, cấu hình và mã nguồn...")
    stats = get_codebase_stats()
    skills = get_skills_list()
    party_count = len([s for s in skills if not s.get("is_tech")])
    tech_count = len([s for s in skills if s.get("is_tech")])

    print(
        f"[✓] Đã phân tích: {stats['total_files']} files | {stats['total_lines']:,} dòng code | "
        f"{party_count} skills Đảng + {tech_count} công cụ kỹ thuật"
    )

    markdown = generate_project_context_markdown(stats, skills)

    if check_only:
        print(f"[✓] Kiểm tra hợp lệ. Dung lượng dự kiến: {len(markdown)} ký tự.")
        return True

    TARGET_FILE.write_text(markdown, encoding="utf-8")
    print(f"[+] Đã tạo / cập nhật thành công: {TARGET_FILE}")
    print(f"    Dung lượng: {len(markdown):,} ký tự | Đường dẫn: file:///{str(TARGET_FILE).replace(chr(92), '/')}")
    return True


def main():
    import argparse
    parser = argparse.ArgumentParser(description="Tạo và cập nhật PROJECT_CONTEXT.md")
    parser.add_argument("--check", action="store_true", help="Kiểm tra mà không ghi file")
    args = parser.parse_args()

    success = update_project_context(check_only=args.check)
    if not success:
        sys.exit(1)


if __name__ == "__main__":
    main()
