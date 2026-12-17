#!/usr/bin/env python
# -*- coding: utf-8 -*-
"""
scripts/mcp_conghai_server.py
=============================
Local MCP Server (Model Context Protocol — chuẩn JSON-RPC 2.0 over stdio, protocol 2024-11-05)
cho Hệ thống Chuyên viên ảo Văn phòng Đảng uỷ xã Công Hải.

Cung cấp trực tiếp 06 công cụ an toàn cho Antigravity IDE / MCP Clients:
  1. tra_cuu_rag          : Tra cứu kho văn bản Hybrid RAG (Direct Hit + BM25 + Multi-Vector)
  2. tra_do_thi_van_ban   : Tra cứu văn bản theo số hiệu & đồ thị hiệu lực (BI_THAY_THE, căn cứ, triển khai)
  3. tra_so_nhiem_vu      : Tra cứu Sổ Nhiệm vụ 5 Rõ (lọc theo cơ quan, trạng thái, quá hạn)
  4. tra_danh_ba          : Tra cứu Danh bạ cán bộ, lãnh đạo xã Công Hải
  5. kiem_dinh_du_thao    : Kiểm định thể thức & hậu kiểm số liệu dự thảo văn bản Đảng
  6. xuat_word_hd05       : Kiểm định và xuất tệp Word (.docx) chuẩn HD 05-HD/VPTW (chỉ lưu bản dự thảo)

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
# KHAI BÁO 06 CÔNG CỤ MCP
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

    saved_path = export_party_document(final_payload, target_path)
    return {
        "ok": True,
        "file_path": saved_path,
        "file_name": Path(saved_path).name,
        "warnings": lint_res.get("warnings", []),
        "numeric_audit": lint_res.get("numeric_audit", {}),
        "note": "Đã xuất tệp dự thảo (.docx). Cán bộ kiểm tra lại trước khi trình ký/ban hành.",
    }


def _dispatch_mcp_tool(tool_name: str, arguments: Dict[str, Any]) -> Dict[str, Any]:
    """Điều phối lệnh MCP tools/call sang agent_tools hoặc trình xuất Word."""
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
        if tool_name == "xuat_word_hd05":
            return _export_word_hd05(
                doc_payload=arguments.get("doc_payload"),
                output_path=arguments.get("output_path", ""),
                source_text=arguments.get("source_text", ""),
            )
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
