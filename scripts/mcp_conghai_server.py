#!/usr/bin/env python
# -*- coding: utf-8 -*-
"""
scripts/mcp_conghai_server.py
=============================
Local MCP Server (Model Context Protocol — chuẩn JSON-RPC 2.0 over stdio, protocol 2024-11-05)
cho Hệ thống Chuyên viên ảo Văn phòng Đảng uỷ xã Công Hải.

Cung cấp trực tiếp 16 công cụ an toàn cho Antigravity IDE / MCP Clients:
  1. tra_cuu_rag                   : Tra cứu kho văn bản Hybrid RAG (Direct Hit + BM25 + Multi-Vector)
  2. tra_do_thi_van_ban            : Tra cứu văn bản theo số hiệu & đồ thị hiệu lực (BI_THAY_THE, căn cứ, triển khai)
  3. tra_so_nhiem_vu               : Tra cứu Sổ Nhiệm vụ 5 Rõ (lọc theo cơ quan, trạng thái, quá hạn)
  4. tra_danh_ba                   : Tra cứu Danh bạ cán bộ, lãnh đạo xã Công Hải
  5. kiem_dinh_du_thao             : Kiểm định thể thức & hậu kiểm số liệu dự thảo văn bản Đảng
  6. xuat_word_hd05                : Kiểm định, ghi telemetry & xuất tệp Word (.docx) chuẩn HD 05-HD/VPTW (chỉ lưu bản dự thảo)
  7. tra_tri_nho                   : Tra cứu sự thật tổ chức lưỡng thời (ORG) & kinh nghiệm ca tương tự (VPS API / local fallback)
  8. ghi_nhan_kinh_nghiem          : Ghi nhận bài học/ca xử lý thực tế (ĐHTN, biên tập, QA) vào kho trí nhớ chung
  9. xem_de_xuat_hoc               : Xem hàng đợi đề xuất tự học (agent_learning_proposals) chờ duyệt / đã duyệt Pha 4
 10. quan_ly_ban_va_skill          : Xem diff, duyệt/áp dụng có kiểm thử hồi quy, hoàn tác & liệt kê quy tắc đã học trên 18 Skills Đảng
 11. tra_chi_tieu_dai_hoi          : Tra cứu 20 chỉ tiêu Nghị quyết Đại hội Đảng bộ xã lần thứ I (01-NQ/ĐH), khâu đột phá & chỉ tiêu CĐS
 12. quan_ly_dau_moi_co_quan       : Xem/cập nhật đầu mối 06 cơ quan (UBND, BXDD, UBKT, MTTQ, CAX, QSX) & trạng thái vắng mặt/uỷ quyền
 13. khoi_tao_chien_dich_thu_thap  : Tạo chiến dịch thu thập 06 cơ quan & sinh bản nháp tin nhắn vào Hàng đợi Duyệt Outbox (STRICT_ALL)
 14. xem_hang_doi_duyet_tin        : Xem danh sách tin nhắn Zalo đang chờ đồng chí duyệt (`PENDING_APPROVAL`)
 15. duyet_va_gui_tin_zalo         : Duyệt gửi, sửa nội dung (tự học Gold Diff) hoặc huỷ tin nhắn Zalo trong Outbox
 16. xem_tien_do_thu_thap          : Xem bảng tiến độ 06 cơ quan, chốt chặn UBND xã & tổng hợp dự thảo Word đẩy Google Drive

HƯỚNG DẪN CẤU HÌNH NHANH TRONG ANTIGRAVITY IDE (mcp_config.json):
```json
{
  "mcpServers": {
    "conghai-vpdu": {
      "command": "python",
      "args": ["e:/Viet Design/Chuyên viên ảo/scripts/mcp_conghai_server.py"],
      "cwd": "e:/Viet Design/Chuyên viên ảo"
    }
  }
}
```
"""

import contextlib
import json
import sys
from datetime import datetime
from pathlib import Path
from typing import Any, Dict, List, Optional

# Đảm bảo project root nằm trong sys.path
BASE_DIR = Path(__file__).resolve().parent.parent
if str(BASE_DIR) not in sys.path:
    sys.path.insert(0, str(BASE_DIR))

if hasattr(sys.stdin, "reconfigure"):
    sys.stdin.reconfigure(encoding="utf-8")
if hasattr(sys.stdout, "reconfigure"):
    sys.stdout.reconfigure(encoding="utf-8")
if hasattr(sys.stderr, "reconfigure"):
    sys.stderr.reconfigure(encoding="utf-8")

MCP_PROTOCOL_VERSION = "2024-11-05"
SERVER_INFO = {
    "name": "conghai-vpdu-mcp",
    "version": "1.0.0",
}

# ==============================================================================
# KHAI BÁO 11 CÔNG CỤ MCP
# ==============================================================================

MCP_TOOLS: List[Dict[str, Any]] = [
    {
        "name": "tra_cuu_rag",
        "description": "Tra cứu kho văn bản Đảng uỷ & UBND xã Công Hải bằng Hybrid RAG (Direct Hit + BM25 + Multi-Vector).",
        "inputSchema": {
            "type": "object",
            "properties": {
                "query": {"type": "string", "description": "Từ khoá, câu hỏi hoặc số hiệu văn bản cần tra cứu."},
                "max_slots": {"type": "integer", "description": "Số lượng văn bản tối đa (mặc định 5).", "default": 5},
            },
            "required": ["query"],
        },
    },
    {
        "name": "tra_do_thi_van_ban",
        "description": "Tra cứu đích danh văn bản theo số hiệu và đồ thị liên kết 1-hop 2 chiều (căn cứ, triển khai, cảnh báo BI_THAY_THE).",
        "inputSchema": {
            "type": "object",
            "properties": {
                "so_hieu": {"type": "string", "description": "Số hiệu văn bản (ví dụ: '01-NQ/ĐH', '23-CTr/ĐU', '69-KH/ĐU')."},
            },
            "required": ["so_hieu"],
        },
    },
    {
        "name": "tra_so_nhiem_vu",
        "description": "Tra cứu Sổ Nhiệm vụ 5 Rõ trong CSDL (lọc theo cơ quan chủ trì, trạng thái, hoặc chỉ việc quá hạn).",
        "inputSchema": {
            "type": "object",
            "properties": {
                "co_quan": {"type": "string", "description": "Tên/mã cơ quan (UBND, BXDD, UBKT, MTTQ, VPDU hoặc để trống).", "default": ""},
                "trang_thai": {"type": "string", "description": "Trạng thái nhiệm vụ (Chưa thực hiện, Đang thực hiện, Hoàn thành).", "default": ""},
                "qua_han_only": {"type": "boolean", "description": "True nếu chỉ lấy nhiệm vụ quá hạn.", "default": False},
            },
            "required": [],
        },
    },
    {
        "name": "tra_danh_ba",
        "description": "Tra cứu Danh bạ cán bộ, lãnh đạo cấp uỷ và cơ quan xã Công Hải.",
        "inputSchema": {
            "type": "object",
            "properties": {
                "keyword": {"type": "string", "description": "Từ khoá họ tên, chức vụ hoặc cơ quan (để trống để lấy tất cả).", "default": ""},
            },
            "required": [],
        },
    },
    {
        "name": "kiem_dinh_du_thao",
        "description": "Kiểm định thể thức văn bản Đảng (HD 05-HD/VPTW), cảnh báo sót cấp huyện/BI_THAY_THE/Deadline và hậu kiểm số liệu (Numeric Audit).",
        "inputSchema": {
            "type": "object",
            "properties": {
                "doc_payload": {"type": "object", "description": "JSON dự thảo văn bản Đảng cần kiểm định."},
                "source_text": {"type": "string", "description": "Nội dung văn bản nguồn để đối soát số liệu (tuỳ chọn).", "default": ""},
            },
            "required": ["doc_payload"],
        },
    },
    {
        "name": "xuat_word_hd05",
        "description": "Tự động kiểm định thể thức rồi xuất tệp Word (.docx) dự thảo chuẩn Hướng dẫn 05-HD/VPTW vào thư mục van_ban_du_thao/. Chỉ tạo bản dự thảo, không tự ký/gửi.",
        "inputSchema": {
            "type": "object",
            "properties": {
                "doc_payload": {"type": "object", "description": "JSON cấu trúc văn bản Đảng (doc_type, so_hieu, trich_yeu, noi_dung, noi_nhan, tham_quyen, chuc_vu, nguoi_ky...)."},
                "output_path": {"type": "string", "description": "Đường dẫn tệp .docx đầu ra (tuỳ chọn; để trống hệ thống tự đặt tên rút gọn chuẩn AGENTS.md).", "default": ""},
                "source_text": {"type": "string", "description": "Văn bản nguồn để chạy Numeric Audit trước khi xuất (tuỳ chọn).", "default": ""},
            },
            "required": ["doc_payload"],
        },
    },
    {
        "name": "tra_tri_nho",
        "description": "Tra cứu sự thật vận hành tổ chức (lưỡng thời ORG) và các ca kinh nghiệm thực chiến tương tự (phân luồng ĐHTN, văn phong biên tập, QA).",
        "inputSchema": {
            "type": "object",
            "properties": {
                "query": {"type": "string", "description": "Từ khoá bối cảnh cần tìm kinh nghiệm tương tự.", "default": ""},
                "category": {"type": "string", "description": "Nhóm kinh nghiệm: DHTN_ROUTING, DRAFT_STYLE, QA_CASE hoặc để trống.", "default": ""},
                "doc_type": {"type": "string", "description": "Mã thể loại văn bản (CV, KH, BC, TB, ALL...).", "default": ""},
                "as_of_date": {"type": "string", "description": "Mốc ngày tra cứu lịch sử sự thật ORG (YYYY-MM-DD hoặc dd/mm/yyyy).", "default": ""},
                "top_k": {"type": "integer", "description": "Số ca kinh nghiệm tối đa (mặc định 3).", "default": 3},
            },
            "required": [],
        },
    },
    {
        "name": "ghi_nhan_kinh_nghiem",
        "description": "Lưu bài học/quyết định xử lý ca thực tế (phân luồng ĐHTN, sửa văn bản, QA) vào kho trí nhớ chung agent_episodes (có chốt chặn bảo mật MẬT).",
        "inputSchema": {
            "type": "object",
            "properties": {
                "category": {"type": "string", "description": "DHTN_ROUTING, DRAFT_STYLE hoặc QA_CASE."},
                "context_summary": {"type": "string", "description": "Tóm tắt bối cảnh đầu vào."},
                "action_taken": {"type": "string", "description": "Phương án xử lý / phân luồng đã được cán bộ chốt."},
                "lesson_learned": {"type": "string", "description": "Bài học cụ thể để áp dụng cho các ca tương tự lần sau."},
                "doc_type": {"type": "string", "description": "Mã thể loại (CV, KH, BC, TB, ALL).", "default": "ALL"},
                "tags": {"type": "string", "description": "Các từ khoá tìm kiếm, cách nhau bằng dấu phẩy.", "default": ""},
                "source_ref": {"type": "string", "description": "Số hiệu văn bản hoặc mã tham chiếu nguồn.", "default": ""},
                "pinned": {"type": "integer", "description": "1 để ghim không tự quên, 0 mặc định.", "default": 0},
            },
            "required": ["category", "context_summary", "action_taken", "lesson_learned"],
        },
    },
    {
        "name": "xem_de_xuat_hoc",
        "description": "Xem danh sách đề xuất học hỏi từ Sleep-Time Compute và Gold Diff ĐHTN trong hàng đợi HITL (agent_learning_proposals) phục vụ rà soát và áp dụng bản vá SKILL.md ở Pha 4.",
        "inputSchema": {
            "type": "object",
            "properties": {
                "status": {"type": "string", "description": "PENDING_REVIEW, APPROVED, REJECTED, APPLIED hoặc ALL (mặc định PENDING_REVIEW).", "default": "PENDING_REVIEW"},
                "target_layer": {"type": "string", "description": "Lọc theo tầng: FACT_ORG, EPISODE, SKILL_PATCH hoặc để trống.", "default": ""},
                "limit": {"type": "integer", "description": "Số lượng đề xuất tối đa (mặc định 15).", "default": 15},
            },
            "required": [],
        },
    },
    {
        "name": "quan_ly_ban_va_skill",
        "description": "Quản lý vòng đời tự tiến hoá có kiểm soát cho 18 kỹ năng Đảng (.agents/skills/*/SKILL.md): xem Unified Diff, duyệt + xem trước, áp dụng kèm Regression Gate & sao lưu .bak, hoàn tác 1 chạm hoặc liệt kê các quy tắc thực chiến đang áp dụng.",
        "inputSchema": {
            "type": "object",
            "properties": {
                "action": {
                    "type": "string",
                    "description": "preview (mặc định), approve_and_preview, apply, rollback, hoặc list_learned.",
                    "default": "preview",
                },
                "proposal_id": {"type": "integer", "description": "ID đề xuất SKILL_PATCH (bắt buộc cho các action khác list_learned)."},
                "reason": {"type": "string", "description": "Ghi chú duyệt hoặc lý do hoàn tác (tuỳ chọn).", "default": ""},
                "sync_dual_map": {"type": "boolean", "description": "Tự chạy đồng bộ CODEBASE_MAP.md và PROJECT_CONTEXT.md sau khi apply (mặc định False).", "default": False},
            },
            "required": [],
        },
    },
    {
        "name": "tra_chi_tieu_dai_hoi",
        "description": "Tra cứu 20 chỉ tiêu pháp lệnh Nghị quyết Đại hội Đảng bộ xã Công Hải lần thứ I (01-NQ/ĐH, nhiệm kỳ 2025 - 2030), 03 khâu đột phá và chỉ tiêu Chuyển đổi số (BCĐ 57).",
        "inputSchema": {
            "type": "object",
            "properties": {
                "linh_vuc": {
                    "type": "string",
                    "description": "Lĩnh vực hoặc từ khoá chỉ tiêu (VD: 'Kinh tế', 'Xây dựng Đảng', 'hộ nghèo', 'chuyển đổi số', hoặc để trống lấy tất cả).",
                    "default": "",
                },
            },
            "required": [],
        },
    },
    {
        "name": "quan_ly_dau_moi_co_quan",
        "description": "Xem hoặc cập nhật đầu mối 06 cơ quan (UBND, BXDD, UBKT, MTTQ, CAX, QSX), số điện thoại, xưng hô và trạng thái vắng mặt/uỷ quyền động.",
        "inputSchema": {
            "type": "object",
            "properties": {
                "action": {"type": "string", "description": "'list' để xem danh sách, 'update' để cập nhật trạng thái/SĐT/uỷ quyền.", "default": "list"},
                "co_quan_code": {"type": "string", "description": "Mã cơ quan (UBND, BXDD, UBKT, MTTQ, CAX, QSX hoặc để trống lấy cả 6).", "default": ""},
                "can_bo_id": {"type": "string", "description": "ID cán bộ cần cập nhật khi action='update'.", "default": ""},
                "so_dien_thoai": {"type": "string", "description": "Số điện thoại mới (nếu cập nhật)."},
                "xung_ho_uu_tien": {"type": "string", "description": "Cách xưng hô ưu tiên (VD: 'Anh Lĩnh', 'Anh Thuận')."},
                "trang_thai_hien_dien": {"type": "string", "description": "BINH_THUONG | CONG_TAC | NGHI_PHEP | OM | BAN_HOP."},
                "vang_mat_den": {"type": "string", "description": "Ngày hết vắng mặt (YYYY-MM-DD)."},
                "nguoi_thay_the_id": {"type": "string", "description": "can_bo_id của người được uỷ quyền thay thế."},
                "ghi_chu_con_nguoi": {"type": "string", "description": "Ghi chú ngữ cảnh phối hợp thực tế."},
            },
            "required": [],
        },
    },
    {
        "name": "khoi_tao_chien_dich_thu_thap",
        "description": "Khởi tạo chiến dịch thu thập thông tin cho 06 cơ quan (UBND, BXDD, UBKT, MTTQ, CAX, QSX) và tự động soạn tin nhắn nháp vào Hàng đợi Duyệt Outbox (STRICT_ALL — tuyệt đối không tự gửi khi chưa duyệt).",
        "inputSchema": {
            "type": "object",
            "properties": {
                "ten_chien_dich": {"type": "string", "description": "Tên chiến dịch (VD: 'Báo cáo tuần 52 năm 2026')."},
                "loai": {"type": "string", "description": "BC_TUAN | BC_THANG | CHUYEN_DE | TAI_LIEU_HOP | NHIEM_VU_DHTN.", "default": "BC_TUAN"},
                "han_chot": {"type": "string", "description": "Thời hạn gửi (VD: '14:30 ngày 25/12/2026').", "default": ""},
                "mo_ta_yeu_cau": {"type": "string", "description": "Yêu cầu trọng tâm bổ sung cho đợt thu thập.", "default": ""},
                "agency_codes": {"type": "array", "items": {"type": "string"}, "description": "Danh sách mã cơ quan (mặc định đủ 6 cơ quan)."},
                "custom_notes_by_agency": {"type": "object", "description": "Ghi chú riêng cho từng mã cơ quan (VD: {'CAX': 'Bổ sung tình hình ANTT dịp lễ'})."},
            },
            "required": ["ten_chien_dich"],
        },
    },
    {
        "name": "xem_hang_doi_duyet_tin",
        "description": "Xem danh sách tin nhắn Zalo đang chờ duyệt (PENDING_APPROVAL) hoặc đã xử lý trong Hàng đợi Outbox HITL.",
        "inputSchema": {
            "type": "object",
            "properties": {
                "status": {"type": "string", "description": "PENDING_APPROVAL | SENT | APPROVED_MANUAL_SEND | REJECTED | ALL.", "default": "PENDING_APPROVAL"},
                "campaign_id": {"type": "string", "description": "Lọc theo mã chiến dịch (tùy chọn).", "default": ""},
                "limit": {"type": "integer", "description": "Số lượng tối đa.", "default": 30},
            },
            "required": [],
        },
    },
    {
        "name": "duyet_va_gui_tin_zalo",
        "description": "Duyệt gửi, chỉnh sửa trước khi gửi (tự ghi Gold Diff học phong cách giao tiếp) hoặc huỷ tin nhắn Zalo trong Hàng đợi Outbox.",
        "inputSchema": {
            "type": "object",
            "properties": {
                "action": {"type": "string", "description": "'approve' (duyệt & gửi) hoặc 'reject' (huỷ).", "default": "approve"},
                "msg_id": {"type": "integer", "description": "Mã tin nhắn Outbox cần xử lý."},
                "edited_text": {"type": "string", "description": "Nội dung đã hiệu chỉnh (nếu đồng chí muốn sửa lời nhắn trước khi gửi)."},
                "send_now": {"type": "boolean", "description": "True để gửi Zalo ngay sau khi duyệt (mặc định True).", "default": True},
                "reason": {"type": "string", "description": "Lý do huỷ (khi action='reject').", "default": ""},
            },
            "required": ["msg_id"],
        },
    },
    {
        "name": "xem_tien_do_thu_thap",
        "description": "Xem bảng tiến độ thu thập sống của 06 cơ quan (chốt chặn UBND xã, số liệu thiếu, lịch hẹn giờ, cảnh báo HUMAN_HANDOFF) hoặc kích hoạt tổng hợp dự thảo Word đẩy lên Google Drive.",
        "inputSchema": {
            "type": "object",
            "properties": {
                "campaign_id": {"type": "string", "description": "Mã chiến dịch (để trống sẽ tự lấy chiến dịch mới nhất).", "default": ""},
                "action": {"type": "string", "description": "'progress' (xem bảng tiến độ) | 'list' (liệt kê chiến dịch) | 'synthesize' (tổng hợp dự thảo Word).", "default": "progress"},
                "force": {"type": "boolean", "description": "Chỉ dùng khi action='synthesize' và muốn bỏ qua chốt chặn UBND.", "default": False},
                "upload_to_drive_urgent": {"type": "boolean", "description": "Tự đẩy dự thảo tổng hợp lên '00. Đang xử lý gấp' trên Google Drive.", "default": True},
            },
            "required": [],
        },
    },
]

_DOC_TYPE_FOLDERS: Dict[str, str] = {
    "CV": "Cong_van",
    "KH": "Ke_hoach",
    "BC": "Bao_cao",
    "TB": "Thong_bao",
    "KL": "Ket_luan",
    "QD": "Quyet_dinh",
    "QĐ": "Quyet_dinh",
    "NQ": "Nghi_quyet",
    "TTR": "To_trinh",
    "TTr": "To_trinh",
    "CTR": "Chuong_trinh",
    "CTr": "Chuong_trinh",
    "QC": "Quy_che",
    "QDI": "Quy_dinh",
    "DA": "De_an",
    "PA": "Phuong_an",
}


def _export_word_hd05(
    doc_payload: Dict[str, Any],
    output_path: str = "",
    source_text: str = "",
) -> Dict[str, Any]:
    """Kiểm định (nếu có doc_linter) và xuất tệp Word (.docx) dự thảo chuẩn HD 05-HD/VPTW."""
    if not isinstance(doc_payload, dict):
        return {"ok": False, "error": "doc_payload phải là đối tượng JSON (dict)."}

    from scripts.export_docx import export_party_document
    from server.config import VAN_BAN_DU_THAO_DIR
    from server.services.agent_tools import lint_and_audit_draft

    lint_res = lint_and_audit_draft(doc_payload, source_text=source_text or "")
    final_payload = lint_res.get("payload") if isinstance(lint_res.get("payload"), dict) else doc_payload

    target_path = (output_path or "").strip()
    if not target_path:
        doc_type = str(final_payload.get("doc_type") or "CV").upper()
        folder_name = _DOC_TYPE_FOLDERS.get(doc_type, "Du_thao")
        out_dir = VAN_BAN_DU_THAO_DIR / folder_name
        out_dir.mkdir(parents=True, exist_ok=True)
        filename = ""
        try:
            from server.services import doc_linter

            if hasattr(doc_linter, "build_standard_docx_filename"):
                co_quan = "VPĐU" if "VPĐU" in str(final_payload.get("so_hieu", "")).upper() else "ĐU"
                filename = doc_linter.build_standard_docx_filename(
                    doc_type,
                    final_payload.get("trich_yeu", ""),
                    co_quan=co_quan,
                    so_hieu=final_payload.get("so_hieu", ""),
                )
        except Exception:
            filename = ""
        if not filename:
            ts = datetime.now().strftime("%Y%m%d_%H%M%S")
            filename = f"{doc_type} du thao DU {ts}.docx"
        target_path = str(out_dir / filename)

    telemetry_logged = 0
    try:
        from server.services import doc_linter

        telemetry_logged = doc_linter.record_lint_telemetry(
            lint_res,
            doc_type=str(final_payload.get("doc_type") or "CV"),
            session_id="antigravity_mcp",
            vai_tro="admin_antigravity",
            is_trusted=1,
        )
    except Exception:
        telemetry_logged = 0

    saved_path = export_party_document(final_payload, target_path, run_linter=False)
    return {
        "ok": True,
        "file_path": saved_path,
        "file_name": Path(saved_path).name,
        "auto_fixes": lint_res.get("auto_fixes", []),
        "warnings": lint_res.get("warnings", []),
        "numeric_audit": lint_res.get("numeric_audit", {}),
        "telemetry_logged": telemetry_logged,
        "note": "Đã xuất tệp dự thảo (.docx). Cán bộ kiểm tra lại trước khi trình ký/ban hành.",
    }


def _call_vps_memory_api(
    method: str,
    path: str,
    params: Optional[Dict[str, Any]] = None,
    json_body: Optional[Dict[str, Any]] = None,
) -> Dict[str, Any]:
    """
    Gọi cầu nối HTTP bảo mật tới VPS (`VPS_MEMORY_API_URL` + `VPS_MEMORY_AUTH_TOKEN`).
    Trả về `{"used": False, "fallback_reason": ...}` khi chưa cấu hình hoặc lỗi mạng để fallback mượt về SQLite cục bộ.
    """
    if os.getenv("CONGHAI_MCP_FORCE_LOCAL", "").strip().lower() in ("1", "true", "yes"):
        return {"used": False, "fallback_reason": "forced_local"}

    from server import config as srv_config

    base_url = str(getattr(srv_config, "VPS_MEMORY_API_URL", "") or "").strip().rstrip("/")
    token = str(getattr(srv_config, "VPS_MEMORY_AUTH_TOKEN", "") or "").strip()
    if not base_url or not token:
        return {"used": False, "fallback_reason": ""}

    try:
        import httpx

        url = f"{base_url}{path}"
        headers = {"Authorization": f"Bearer {token}"}
        with httpx.Client(timeout=8.0) as client:
            resp = client.request(
                method.upper(),
                url,
                headers=headers,
                params=params,
                json=json_body,
            )
            resp.raise_for_status()
            return {"used": True, "data": resp.json(), "fallback_reason": ""}
    except Exception as ex:
        return {"used": False, "fallback_reason": f"VPS API không khả dụng ({ex}); đã fallback sang local_db."}


def _dispatch_mcp_tool(tool_name: str, arguments: Dict[str, Any]) -> Dict[str, Any]:
    """Điều phối lệnh MCP tools/call sang agent_tools, cầu nối VPS memory API hoặc trình xuất Word."""
    # Chuyển hướng mọi lệnh print() bên trong các module import sang stderr để giữ sạch kênh stdout JSON-RPC
    with contextlib.redirect_stdout(sys.stderr):
        from server.services import agent_tools

        if tool_name == "tra_cuu_rag":
            return agent_tools.execute_tool("search_documents_rag", arguments)
        if tool_name == "tra_do_thi_van_ban":
            return agent_tools.execute_tool("lookup_document_and_graph", arguments)
        if tool_name == "tra_so_nhiem_vu":
            return agent_tools.execute_tool("query_tasks_db", arguments)
        if tool_name == "tra_danh_ba":
            return agent_tools.execute_tool("query_cadre_directory", arguments)
        if tool_name == "kiem_dinh_du_thao":
            return agent_tools.execute_tool("lint_and_audit_draft", arguments)
        if tool_name == "tra_chi_tieu_dai_hoi":
            return agent_tools.execute_tool("query_indicators_db", arguments)
        if tool_name == "xuat_word_hd05":
            return _export_word_hd05(
                doc_payload=arguments.get("doc_payload"),
                output_path=arguments.get("output_path", ""),
                source_text=arguments.get("source_text", ""),
            )
        if tool_name == "tra_tri_nho":
            fallback_reason = ""
            if not arguments.get("local_only", False):
                facts_params: Dict[str, Any] = {"scope": "ORG", "limit": 15}
                if arguments.get("as_of_date"):
                    facts_params["as_of_date"] = arguments.get("as_of_date")
                ep_params: Dict[str, Any] = {
                    "query": arguments.get("query", ""),
                    "top_k": int(arguments.get("top_k") or 3),
                }
                if arguments.get("category"):
                    ep_params["category"] = arguments.get("category")
                if arguments.get("doc_type"):
                    ep_params["doc_type"] = arguments.get("doc_type")

                f_res = _call_vps_memory_api("GET", "/api/memory/facts", params=facts_params)
                if f_res["used"]:
                    e_res = _call_vps_memory_api("GET", "/api/memory/episodes/search", params=ep_params)
                    if e_res["used"]:
                        return {
                            "ok": True,
                            "memory_source": "vps_api",
                            "org_facts": f_res["data"].get("facts", []),
                            "similar_episodes": e_res["data"].get("episodes", []),
                        }
                    fallback_reason = e_res["fallback_reason"]
                else:
                    fallback_reason = f_res["fallback_reason"]

            from server.services import memory_service
            facts = memory_service.get_active_facts(
                scope="ORG",
                as_of_date=arguments.get("as_of_date") or None,
                limit=15,
            )
            episodes = memory_service.search_episodes(
                query=arguments.get("query", ""),
                category=arguments.get("category") or None,
                doc_type=arguments.get("doc_type") or None,
                top_k=int(arguments.get("top_k") or 3),
                use_vector=True,
                increment_hit=True,
            )
            out: Dict[str, Any] = {
                "ok": True,
                "memory_source": "local_db",
                "org_facts": facts,
                "similar_episodes": episodes,
            }
            if fallback_reason:
                out["vps_fallback_reason"] = fallback_reason
            return out
        if tool_name == "ghi_nhan_kinh_nghiem":
            fallback_reason = ""
            if not arguments.get("local_only", False):
                payload = {
                    "category": arguments.get("category", "DHTN_ROUTING"),
                    "context_summary": arguments.get("context_summary", ""),
                    "action_taken": arguments.get("action_taken", ""),
                    "lesson_learned": arguments.get("lesson_learned", ""),
                    "doc_type": arguments.get("doc_type", "ALL"),
                    "tags": arguments.get("tags", ""),
                    "source_ref": arguments.get("source_ref", ""),
                    "pinned": int(arguments.get("pinned") or 0),
                    "compute_embedding": True,
                }
                v_res = _call_vps_memory_api("POST", "/api/memory/episodes", json_body=payload)
                if v_res["used"]:
                    data = dict(v_res["data"]) if isinstance(v_res["data"], dict) else {"result": v_res["data"]}
                    data.setdefault("ok", bool(data.get("success", True)))
                    data["memory_source"] = "vps_api"
                    return data
                fallback_reason = v_res["fallback_reason"]

            from server.services import memory_service
            try:
                res = memory_service.add_episode(
                    category=arguments.get("category", "DHTN_ROUTING"),
                    context_summary=arguments.get("context_summary", ""),
                    action_taken=arguments.get("action_taken", ""),
                    lesson_learned=arguments.get("lesson_learned", ""),
                    doc_type=arguments.get("doc_type", "ALL"),
                    tags=arguments.get("tags", ""),
                    source_ref=arguments.get("source_ref", ""),
                    pinned=int(arguments.get("pinned") or 0),
                    approved_by="Antigravity_MCP",
                    compute_embedding=True,
                )
                res["memory_source"] = "local_db"
                if fallback_reason:
                    res["vps_fallback_reason"] = fallback_reason
                return res
            except ValueError as ex:
                return {"ok": False, "error": str(ex)}
        if tool_name == "xem_de_xuat_hoc":
            fallback_reason = ""
            if not arguments.get("local_only", False):
                p_params: Dict[str, Any] = {
                    "status_filter": arguments.get("status", "PENDING_REVIEW"),
                    "limit": int(arguments.get("limit") or 15),
                }
                if arguments.get("target_layer"):
                    p_params["target_layer"] = arguments.get("target_layer")
                v_res = _call_vps_memory_api("GET", "/api/memory/proposals", params=p_params)
                if v_res["used"]:
                    proposals = v_res["data"].get("proposals", []) if isinstance(v_res["data"], dict) else []
                    return {
                        "ok": True,
                        "memory_source": "vps_api",
                        "count": len(proposals),
                        "proposals": proposals,
                    }
                fallback_reason = v_res["fallback_reason"]

            from server.services import memory_consolidator
            try:
                proposals = memory_consolidator.list_proposals(
                    status=arguments.get("status", "PENDING_REVIEW"),
                    target_layer=arguments.get("target_layer") or None,
                    limit=int(arguments.get("limit") or 15),
                )
                out = {"ok": True, "memory_source": "local_db", "count": len(proposals), "proposals": proposals}
                if fallback_reason:
                    out["vps_fallback_reason"] = fallback_reason
                return out
            except ValueError as ex:
                return {"ok": False, "error": str(ex)}
        if tool_name == "quan_ly_ban_va_skill":
            from server.services import memory_consolidator, skill_evolver

            action = str(arguments.get("action") or "preview").strip().lower()
            reason = str(arguments.get("reason") or "").strip()
            sync_dual_map = bool(arguments.get("sync_dual_map", False))
            try:
                if action == "list_learned":
                    items = skill_evolver.list_applied_skill_rules()
                    return {"ok": True, "action": action, "count": len(items), "skills": items}

                pid = arguments.get("proposal_id")
                if pid is None:
                    return {"ok": False, "error": f"Thiếu tham số bắt buộc 'proposal_id' cho action='{action}'."}
                pid_int = int(pid)

                if action == "preview":
                    return skill_evolver.generate_skill_patch_preview(pid_int)
                if action == "approve_and_preview":
                    prop = memory_consolidator.get_proposal(pid_int)
                    if not prop:
                        return {"ok": False, "error": f"Không tìm thấy đề xuất proposal_id={pid_int}."}
                    if prop.get("status") == "PENDING_REVIEW":
                        memory_consolidator.approve_proposal(
                            pid_int,
                            reviewer="Antigravity_MCP",
                            review_note=reason,
                            compute_embedding=False,
                        )
                    return skill_evolver.generate_skill_patch_preview(pid_int)
                if action == "apply":
                    return skill_evolver.apply_approved_skill_patch(
                        pid_int,
                        actor="Antigravity_MCP",
                        sync_dual_map=sync_dual_map,
                    )
                if action == "rollback":
                    return skill_evolver.rollback_skill_patch(
                        pid_int,
                        actor="Antigravity_MCP",
                        reason=reason,
                    )
                return {
                    "ok": False,
                    "error": f"action không hợp lệ: '{action}'. Chỉ chấp nhận preview, approve_and_preview, apply, rollback, list_learned.",
                }
            except (ValueError, RuntimeError) as ex:
                return {"ok": False, "error": str(ex)}

        if tool_name == "quan_ly_dau_moi_co_quan":
            from server.services import db_service
            action = str(arguments.get("action") or "list").strip().lower()
            cq = str(arguments.get("co_quan_code") or "").strip().upper() or None
            if action == "update":
                cb_id = str(arguments.get("can_bo_id") or "").strip()
                if not cb_id:
                    return {"ok": False, "error": "Cần truyền can_bo_id khi action='update'."}
                payload = {
                    k: arguments.get(k)
                    for k in (
                        "so_dien_thoai", "xung_ho_uu_tien", "trang_thai_hien_dien",
                        "vang_mat_den", "nguoi_thay_the_id", "ghi_chu_con_nguoi",
                    )
                    if arguments.get(k) is not None
                }
                vps = _call_vps_memory_api("PATCH", f"/api/harness/liaisons/{cb_id}", json_body=payload)
                if vps["used"]:
                    return {"ok": True, "source": "vps_api", **vps["data"]}
                existing = db_service.get_can_bo_by_id(cb_id)
                if not existing:
                    return {"ok": False, "error": f"Không tìm thấy cán bộ '{cb_id}'."}
                if "so_dien_thoai" in payload:
                    updated_cb = dict(existing)
                    updated_cb["so_dien_thoai"] = payload["so_dien_thoai"]
                    db_service.add_or_update_can_bo(updated_cb)
                ctx = db_service.upsert_can_bo_context(
                    cb_id,
                    xung_ho_uu_tien=payload.get("xung_ho_uu_tien"),
                    trang_thai_hien_dien=payload.get("trang_thai_hien_dien"),
                    vang_mat_den=payload.get("vang_mat_den"),
                    nguoi_thay_the_id=payload.get("nguoi_thay_the_id"),
                    ghi_chu_con_nguoi=payload.get("ghi_chu_con_nguoi"),
                )
                return {"ok": True, "source": "local_db", "liaison": ctx}

            vps = _call_vps_memory_api("GET", "/api/harness/liaisons", params={"co_quan_code": cq} if cq else None)
            if vps["used"]:
                return {"ok": True, "source": "vps_api", **vps["data"]}
            rows = db_service.get_agency_liaisons(cq)
            return {"ok": True, "source": "local_db", "count": len(rows), "liaisons": rows}

        if tool_name == "khoi_tao_chien_dich_thu_thap":
            from server.services import harness_service
            body = {
                "ten_chien_dich": str(arguments.get("ten_chien_dich") or "").strip(),
                "loai": str(arguments.get("loai") or "BC_TUAN").strip().upper(),
                "han_chot": str(arguments.get("han_chot") or "").strip(),
                "mo_ta_yeu_cau": str(arguments.get("mo_ta_yeu_cau") or "").strip(),
                "agency_codes": arguments.get("agency_codes"),
                "custom_notes_by_agency": arguments.get("custom_notes_by_agency"),
            }
            if not body["ten_chien_dich"]:
                return {"ok": False, "error": "Cần cung cấp ten_chien_dich."}
            vps = _call_vps_memory_api("POST", "/api/harness/campaigns", json_body=body)
            if vps["used"]:
                return {"ok": True, "source": "vps_api", **vps["data"]}
            res = harness_service.create_campaign_and_draft_outbox(**body)
            return {"ok": bool(res.get("success")), "source": "local_db", **res}

        if tool_name == "xem_hang_doi_duyet_tin":
            from server.services import db_service
            st = str(arguments.get("status") or "PENDING_APPROVAL").strip().upper()
            cid = str(arguments.get("campaign_id") or "").strip() or None
            lim = int(arguments.get("limit") or 30)
            params = {"status": st, "limit": lim}
            if cid:
                params["campaign_id"] = cid
            vps = _call_vps_memory_api("GET", "/api/harness/outbox", params=params)
            if vps["used"]:
                return {"ok": True, "source": "vps_api", **vps["data"]}
            rows = db_service.list_outbound_messages(None if st == "ALL" else st, cid, lim)
            return {"ok": True, "source": "local_db", "count": len(rows), "messages": rows}

        if tool_name == "duyet_va_gui_tin_zalo":
            from server.services import harness_service
            action = str(arguments.get("action") or "approve").strip().lower()
            msg_id = int(arguments.get("msg_id"))
            if action == "reject":
                reason = str(arguments.get("reason") or "Huỷ qua Antigravity MCP")
                vps = _call_vps_memory_api("POST", f"/api/harness/outbox/{msg_id}/reject", json_body={"reason": reason})
                if vps["used"]:
                    return {"ok": True, "source": "vps_api", **vps["data"]}
                res = harness_service.reject_outbound_message(msg_id, reviewed_by="Antigravity_MCP", reason=reason)
                return {"ok": bool(res.get("success")), "source": "local_db", **res}
            payload = {
                "edited_text": arguments.get("edited_text"),
                "send_now": bool(arguments.get("send_now", True)),
                "allow_dnd_override": True,
            }
            vps = _call_vps_memory_api("POST", f"/api/harness/outbox/{msg_id}/approve", json_body=payload)
            if vps["used"]:
                return {"ok": True, "source": "vps_api", **vps["data"]}
            res = harness_service.approve_and_send_outbound(
                msg_id=msg_id,
                approved_by="Antigravity_MCP",
                edited_text=payload["edited_text"],
                send_now=payload["send_now"],
                allow_dnd_override=True,
            )
            return {"ok": bool(res.get("success")), "source": "local_db", **res}

        if tool_name == "xem_tien_do_thu_thap":
            from server.services import db_service, harness_service
            action = str(arguments.get("action") or "progress").strip().lower()
            cid = str(arguments.get("campaign_id") or "").strip()
            if action == "list":
                vps = _call_vps_memory_api("GET", "/api/harness/campaigns")
                if vps["used"]:
                    return {"ok": True, "source": "vps_api", **vps["data"]}
                rows = db_service.list_collection_campaigns(limit=20)
                return {"ok": True, "source": "local_db", "count": len(rows), "campaigns": rows}
            if not cid:
                vps_list = _call_vps_memory_api("GET", "/api/harness/campaigns", params={"limit": 1})
                if vps_list["used"] and vps_list["data"].get("campaigns"):
                    cid = vps_list["data"]["campaigns"][0]["campaign_id"]
                else:
                    camps = db_service.list_collection_campaigns(limit=1)
                    if not camps:
                        return {"ok": True, "source": "local_db", "message": "Chưa có chiến dịch thu thập nào."}
                    cid = camps[0]["campaign_id"]
            if action == "synthesize":
                body = {
                    "force": bool(arguments.get("force", False)),
                    "upload_to_drive_urgent": bool(arguments.get("upload_to_drive_urgent", True)),
                }
                vps = _call_vps_memory_api("POST", f"/api/harness/campaigns/{cid}/synthesize", json_body=body)
                if vps["used"]:
                    return {"ok": True, "source": "vps_api", **vps["data"]}
                res = harness_service.synthesize_campaign_draft_docx(cid, **body)
                return {"ok": bool(res.get("success")), "source": "local_db", **res}
            vps = _call_vps_memory_api("GET", f"/api/harness/campaigns/{cid}/progress")
            if vps["used"]:
                return {"ok": True, "source": "vps_api", **vps["data"]}
            res = harness_service.get_campaign_progress_board(cid)
            return {"ok": bool(res.get("success")), "source": "local_db", **res}

        return {"ok": False, "error": f"Không tìm thấy công cụ MCP '{tool_name}'."}


# ==============================================================================
# BỘ XỬ LÝ JSON-RPC 2.0 OVER STDIO
# ==============================================================================

def handle_jsonrpc_request(request: Dict[str, Any]) -> Optional[Dict[str, Any]]:
    """
    Xử lý một thông điệp JSON-RPC 2.0 theo chuẩn MCP 2024-11-05.
    Trả về dict phản hồi, hoặc None nếu là notification (không có id).
    """
    req_id = request.get("id")
    method = request.get("method", "")
    params = request.get("params") or {}

    # Notification không cần trả response
    if req_id is None and method.startswith("notifications/"):
        return None

    if method == "initialize":
        return {
            "jsonrpc": "2.0",
            "id": req_id,
            "result": {
                "protocolVersion": MCP_PROTOCOL_VERSION,
                "capabilities": {"tools": {}},
                "serverInfo": SERVER_INFO,
            },
        }

    if method == "ping":
        return {"jsonrpc": "2.0", "id": req_id, "result": {}}

    if method == "tools/list":
        return {
            "jsonrpc": "2.0",
            "id": req_id,
            "result": {"tools": MCP_TOOLS},
        }

    if method == "tools/call":
        tool_name = params.get("name", "")
        arguments = params.get("arguments") or {}
        if not isinstance(arguments, dict):
            return {
                "jsonrpc": "2.0",
                "id": req_id,
                "error": {"code": -32602, "message": "Tham số 'arguments' phải là đối tượng JSON."},
            }
        try:
            res = _dispatch_mcp_tool(tool_name, arguments)
            is_err = not bool(res.get("ok", True))
            return {
                "jsonrpc": "2.0",
                "id": req_id,
                "result": {
                    "content": [
                        {
                            "type": "text",
                            "text": json.dumps(res, ensure_ascii=False, indent=2, default=str),
                        }
                    ],
                    "isError": is_err,
                },
            }
        except Exception as ex:
            return {
                "jsonrpc": "2.0",
                "id": req_id,
                "result": {
                    "content": [{"type": "text", "text": json.dumps({"ok": False, "error": str(ex)}, ensure_ascii=False)}],
                    "isError": True,
                },
            }

    return {
        "jsonrpc": "2.0",
        "id": req_id,
        "error": {"code": -32601, "message": f"Method not found: {method}"},
    }


def _write_jsonrpc(payload: Dict[str, Any]) -> None:
    sys.stdout.write(json.dumps(payload, ensure_ascii=False) + "\n")
    sys.stdout.flush()


def main() -> None:
    """Vòng lặp đọc JSON-RPC 2.0 theo dòng từ stdin và ghi phản hồi ra stdout."""
    for raw_line in sys.stdin:
        line = raw_line.strip()
        if not line:
            continue
        try:
            req = json.loads(line)
        except json.JSONDecodeError as ex:
            _write_jsonrpc({
                "jsonrpc": "2.0",
                "id": None,
                "error": {"code": -32700, "message": f"Parse error: {ex}"},
            })
            continue

        if not isinstance(req, dict):
            _write_jsonrpc({
                "jsonrpc": "2.0",
                "id": None,
                "error": {"code": -32600, "message": "Invalid Request"},
            })
            continue

        resp = handle_jsonrpc_request(req)
        if resp is not None:
            _write_jsonrpc(resp)


if __name__ == "__main__":
    main()
