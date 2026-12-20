# -*- coding: utf-8 -*-
"""
server/routers/admin.py
=======================
Router quản trị hệ thống:
1. Trạng thái kết nối AI & chuyển đổi mô hình (Ollama Local / DeepSeek Cloud).
2. Xử lý phân tích và xuất tài liệu cho 4 quy trình nghiệp vụ (WF1 - WF4).
3. Quản lý Sổ Nhiệm vụ (Tasks CRUD).
4. Quản lý Danh bạ cán bộ, lãnh đạo, 08 thôn và 21 chi bộ.
"""

import subprocess
from pathlib import Path
from typing import Any, Dict, List, Optional

import httpx
from fastapi import APIRouter, Depends, HTTPException, Request, status
from pydantic import BaseModel
from starlette.concurrency import run_in_threadpool

from server.ai_connector import default_ai_client
from server.config import (
    BASE_DIR,
    CO_QUAN_BAN_HANH,
    CO_QUAN_CAP_TREN,
    DEPLOY_WEBHOOK_SECRET,
    NAM_HIEN_TAI,
    SUPPORTED_MODELS,
    VAN_BAN_DEN_DIR,
    VAN_BAN_DU_THAO_DIR,
    VAN_PHONG_NAME,
)
from server.logger import get_logger
from server.services import db_service
from server.services.zalo_api import send_message
from server.workflows.wf1_synthesizer import (
    analyze_weekly_reports,
    generate_weekly_report_docx,
)
from server.workflows.wf2_conclusions import (
    analyze_meeting_notes,
    generate_meeting_conclusion_docx,
)
from server.workflows.wf3_dispatch import (
    analyze_provincial_directive,
    generate_dispatch_docx,
)
from server.workflows.wf4_appraisal import (
    analyze_agency_draft,
    generate_appraisal_documents,
)

logger = get_logger("router_admin")
router = APIRouter(tags=["Admin & Workflows"])


# --- PYDANTIC SCHEMAS ---

class ModelSwitchRequest(BaseModel):
    model_id: str
    provider: Optional[str] = None


class WorkflowAnalyzeRequest(BaseModel):
    text: str
    sub_title: Optional[str] = ""
    extra_param: Optional[str] = ""


class WorkflowGenerateRequest(BaseModel):
    analysis_data: Dict[str, Any]
    user_confirmations: Optional[Dict[str, Any]] = None


class TaskCreateRequest(BaseModel):
    noi_dung_nhiem_vu: str
    co_quan_chu_tri: str
    co_quan_chu_tri_code: str
    so_hieu_vb: Optional[str] = None
    lanh_dao_chi_dao: Optional[str] = None
    cap_trinh: Optional[str] = None
    ngay_giao: Optional[str] = None
    deadline_date: Optional[str] = None
    deadline_time: Optional[str] = "17:00"
    deadline_type: Optional[str] = "EXACT"
    muc_do_uu_tien: Optional[str] = "Bình thường"
    linh_vuc: Optional[str] = "Chung"
    co_quan_phoi_hop: Optional[List[str]] = None
    so_hieu_vb_ket_qua: Optional[str] = None


class TaskStatusUpdateRequest(BaseModel):
    trang_thai: str
    ket_qua_bao_cao: Optional[str] = ""


# --- MIDDLEWARE XÁC THỰC PHÂN QUYỀN (AUTHENTICATION & AUTHORIZATION) ---

async def get_current_cadre(request: Request) -> Optional[Dict[str, Any]]:
    """Xác thực token cán bộ từ Header Authorization (Bearer) hoặc query/header token."""
    token = None
    auth_header = request.headers.get("authorization", "")
    if auth_header.startswith("Bearer "):
        token = auth_header[7:].strip()
    elif not token:
        token = request.headers.get("x-auth-token") or request.query_params.get("token")

    if not token:
        return None

    # Hỗ trợ xác thực trực tiếp bằng Bridge Token nội bộ (Antigravity MCP ↔ VPS) với so sánh hằng thời gian
    import hmac
    from server.config import VPS_MEMORY_AUTH_TOKEN
    bridge_tok = (VPS_MEMORY_AUTH_TOKEN or "").strip()
    if len(bridge_tok) >= 16 and hmac.compare_digest(token, bridge_tok):
        admin_cb = db_service.get_can_bo_by_id("CB-ADMIN-01")
        if admin_cb:
            return admin_cb
        return {
            "can_bo_id": "CB-ADMIN-01",
            "ho_ten": "Ngô Hoàng Việt",
            "chuc_vu": "Phó Chánh Văn phòng Đảng uỷ",
            "co_quan": "Văn phòng Đảng uỷ",
            "co_quan_code": "VPDU",
            "vai_tro": "admin",
        }

    from server.routers.auth import ACTIVE_TOKENS
    if token in ACTIVE_TOKENS:
        return ACTIVE_TOKENS[token].get("can_bo")

    session_data = db_service.get_auth_session(token)
    if session_data:
        can_bo_info = {
            "can_bo_id": session_data["can_bo_id"],
            "ho_ten": session_data["ho_ten"],
            "chuc_vu": session_data["chuc_vu"],
            "co_quan": session_data["co_quan"],
            "co_quan_code": session_data["co_quan_code"],
            "so_dien_thoai": session_data.get("so_dien_thoai"),
            "vai_tro": session_data.get("vai_tro", "can_bo"),
        }
        ACTIVE_TOKENS[token] = {
            "can_bo": can_bo_info,
            "created_at": session_data.get("created_at", 0),
        }
        return can_bo_info
    return None


async def require_cadre(request: Request) -> Dict[str, Any]:
    """Dependency bắt buộc cán bộ đã đăng nhập xác thực."""
    cadre = await get_current_cadre(request)
    if not cadre:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Phiên làm việc đã hết hạn hoặc chưa đăng nhập. Vui lòng đăng nhập bằng số điện thoại để tiếp tục.",
        )
    return cadre


async def require_admin(request: Request) -> Dict[str, Any]:
    """Dependency bắt buộc quyền Quản trị viên (Admin)."""
    cadre = await require_cadre(request)
    if cadre.get("vai_tro") != "admin":
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Truy cập bị từ chối: Thao tác này chỉ dành riêng cho Quản trị viên (Admin) của Văn phòng Đảng uỷ.",
        )
    return cadre


# --- SYSTEM & MODEL STATUS ENDPOINTS ---

@router.get("/api/status")
async def get_system_status():
    """Kiểm tra tình trạng vận hành hệ thống và kết nối AI."""
    ai_configured = default_ai_client.is_configured()
    is_local = default_ai_client.is_local()
    is_gemini = getattr(default_ai_client, "is_gemini", lambda: False)()
    current_model = default_ai_client.model
    provider = getattr(default_ai_client, "provider", "cloud")

    ai_notice = (
        f"Sẵn sàng (Local {current_model})" if is_local
        else (
            f"Google Gemini ({current_model}) [Động cơ chính]" if is_gemini and ai_configured
            else (f"DeepSeek Cloud ({current_model}) [Động cơ dự phòng]" if ai_configured else "Chưa cấu hình API Key")
        )
    )

    den_count = len(list(VAN_BAN_DEN_DIR.glob("**/*.*"))) if VAN_BAN_DEN_DIR.exists() else 0
    du_thao_count = len(list(VAN_BAN_DU_THAO_DIR.glob("**/*.docx"))) if VAN_BAN_DU_THAO_DIR.exists() else 0

    return {
        "status": "online",
        "app_name": "Chuyên viên Ảo Văn phòng Đảng uỷ xã Công Hải",
        "model_in_use": current_model,
        "is_local": is_local,
        "is_gemini": is_gemini,
        "provider": provider,
        "ai_configured": ai_configured,
        "ai_notice": ai_notice,
        "organization": {
            "cap_tren": CO_QUAN_CAP_TREN,
            "ban_hanh": CO_QUAN_BAN_HANH,
            "van_phong": VAN_PHONG_NAME,
            "year": NAM_HIEN_TAI,
        },
        "stats": {
            "incoming_docs": den_count,
            "generated_drafts": du_thao_count,
        },
    }


@router.get("/api/models")
async def list_available_models():
    """Liệt kê các mô hình khả dụng và kiểm tra trạng thái Ollama Local."""
    installed_local_models = []
    ollama_online = False
    try:
        async with httpx.AsyncClient(timeout=2.0) as client:
            resp = await client.get("http://localhost:11434/api/tags")
            if resp.status_code == 200:
                ollama_online = True
                data = resp.json()
                for m in data.get("models", []):
                    installed_local_models.append(m.get("name"))
    except Exception:
        ollama_online = False

    models_info = []
    for m in SUPPORTED_MODELS:
        m_copy = dict(m)
        if m["provider"] == "local":
            m_copy["is_installed"] = any(m["id"] in ins or ins in m["id"] for ins in installed_local_models)
        else:
            m_copy["is_installed"] = True
        models_info.append(m_copy)

    return {
        "current_model": default_ai_client.model,
        "is_local": default_ai_client.is_local(),
        "is_gemini": getattr(default_ai_client, "is_gemini", lambda: False)(),
        "provider": getattr(default_ai_client, "provider", "cloud"),
        "ollama_online": ollama_online,
        "installed_local_models": installed_local_models,
        "models": models_info,
    }


@router.post("/api/models/switch")
async def switch_model(req: ModelSwitchRequest, admin: Dict[str, Any] = Depends(require_admin)):
    """Chuyển đổi mô hình AI đang sử dụng (Gemini, DeepSeek hoặc Local 3B/7B/14B). Yêu cầu quyền Admin."""
    res = default_ai_client.switch_model(req.model_id, req.provider)
    return {
        "success": True,
        "active_model": res["model"],
        "provider": res.get("provider", "cloud"),
        "is_local": res["is_local"],
        "is_gemini": res.get("is_gemini", False),
        "message": f"Đã chuyển sang mô hình: {res['model']}",
    }


# --- WORKFLOW ANALYSIS & GENERATION ---

@router.post("/api/workflow/{wf_name}/analyze")
async def handle_workflow_analysis(wf_name: str, payload: WorkflowAnalyzeRequest):
    """Kích hoạt phân tích văn bản theo từng quy trình nghiệp vụ (WF1 - WF4)."""
    if not default_ai_client.is_configured():
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Chưa cấu hình API Key (GEMINI_API_KEY hoặc DEEPSEEK_API_KEY) trong tệp .env. Vui lòng thêm key để kích hoạt AI.",
        )

    text = payload.text.strip()
    if not text:
        raise HTTPException(status_code=400, detail="Nội dung văn bản đầu vào trống.")

    try:
        if wf_name == "wf1_tong_hop_bao_cao":
            result = await analyze_weekly_reports(text, week_number=payload.sub_title or "...")
        elif wf_name == "wf2_thong_bao_ket_luan":
            result = await analyze_meeting_notes(text, meeting_title=payload.sub_title or "Họp Thường trực Đảng uỷ")
        elif wf_name == "wf3_giao_viec":
            result = await analyze_provincial_directive(text)
        elif wf_name == "wf4_tham_dinh":
            result = await analyze_agency_draft(text, submitting_agency=payload.extra_param or "UBND xã")
        else:
            raise HTTPException(status_code=404, detail=f"Không tìm thấy quy trình nghiệp vụ: {wf_name}")

        return {
            "success": True,
            "workflow": wf_name,
            "data": result,
            "has_warnings": bool(result.get("canh_bao_so_lieu")),
            "warning_count": len(result.get("canh_bao_so_lieu", [])),
        }
    except Exception as ex:
        raise HTTPException(status_code=500, detail=f"Lỗi phân tích: {str(ex)}")


@router.post("/api/workflow/{wf_name}/generate")
async def handle_workflow_generation(wf_name: str, payload: WorkflowGenerateRequest):
    """Xuất các file Word chuẩn HD 05-HD/VPTW bằng worker thread non-blocking."""
    data = payload.analysis_data
    generated_files = []

    try:
        if wf_name == "wf1_tong_hop_bao_cao":
            doc_payload = data.get("document_payload", data)
            file_path = await run_in_threadpool(generate_weekly_report_docx, doc_payload)
            generated_files.append({"type": "Báo cáo Tuần (-BC/VPĐU)", "path": file_path, "name": Path(file_path).name})

        elif wf_name == "wf2_thong_bao_ket_luan":
            doc_payload = data.get("document_payload", data)
            file_path = await run_in_threadpool(generate_meeting_conclusion_docx, doc_payload)
            generated_files.append({"type": "Thông báo Kết luận (-TB/ĐU)", "path": file_path, "name": Path(file_path).name})

        elif wf_name == "wf3_giao_viec":
            doc_payload = data.get("document_payload", data)
            file_path = await run_in_threadpool(generate_dispatch_docx, doc_payload)
            generated_files.append({"type": "Công văn Giao việc (-CV/ĐU)", "path": file_path, "name": Path(file_path).name})

        elif wf_name == "wf4_tham_dinh":
            docs = await run_in_threadpool(generate_appraisal_documents, data)
            for k, p in docs.items():
                label = "Báo cáo Thẩm định (-BC/VPĐU)" if k == "bc_tham_dinh" else (
                    "Dự thảo hoàn chỉnh" if k == "du_thao_chuan_hoa" else "Công văn xin ý kiến BTV (-CV/ĐU)"
                )
                generated_files.append({"type": label, "path": p, "name": Path(p).name})
        else:
            raise HTTPException(status_code=404, detail=f"Không tìm thấy quy trình: {wf_name}")

        return {
            "success": True,
            "generated_files": generated_files,
            "message": f"Đã xuất thành công {len(generated_files)} tệp Word chuẩn thể thức.",
        }
    except Exception as ex:
        raise HTTPException(status_code=500, detail=f"Lỗi khi xuất file Word: {str(ex)}")


# --- SỔ NHIỆM VỤ, CHỈ TIÊU & DANH BẠ ---

@router.get("/api/tasks")
async def list_tasks(
    trang_thai: Optional[str] = None,
    co_quan: Optional[str] = None,
    cap_trinh: Optional[str] = None,
    tu_ngay: Optional[str] = None,
    den_ngay: Optional[str] = None,
):
    """Truy vấn danh sách nhiệm vụ từ Sổ Nhiệm vụ (SQLite DB)."""
    tasks = await run_in_threadpool(
        db_service.get_tasks,
        trang_thai=trang_thai,
        co_quan_code=co_quan,
        cap_trinh=cap_trinh,
        tu_ngay=tu_ngay,
        den_ngay=den_ngay,
        limit=200,
    )
    return {"tasks": tasks, "total": len(tasks)}


@router.post("/api/tasks")
async def create_or_update_task_endpoint(req: TaskCreateRequest, cadre: Dict[str, Any] = Depends(require_cadre)):
    """Thêm mới hoặc cập nhật nhiệm vụ (tự động khử trùng lặp). Yêu cầu cán bộ đăng nhập."""
    task_dict = req.dict()
    ok, task_id, action = await run_in_threadpool(db_service.add_or_update_task, task_dict)
    return {
        "success": ok,
        "task_id": task_id,
        "action": action,
        "message": "Đã tạo nhiệm vụ mới thành công" if action == "created" else "Nhiệm vụ đã được cập nhật/lùi hạn",
    }


@router.put("/api/tasks/{task_id}/status")
async def update_task_status_endpoint(task_id: str, req: TaskStatusUpdateRequest, cadre: Dict[str, Any] = Depends(require_cadre)):
    """Cập nhật trạng thái thực hiện nhiệm vụ (Hoàn thành / Đang thực hiện...). Yêu cầu cán bộ đăng nhập."""
    ok = await run_in_threadpool(db_service.update_task_status, task_id, req.trang_thai, req.ket_qua_bao_cao or "")
    if not ok:
        raise HTTPException(status_code=404, detail="Không tìm thấy nhiệm vụ yêu cầu.")
    return {"success": True, "task_id": task_id, "status": req.trang_thai}


@router.delete("/api/tasks/{task_id}")
async def delete_task_endpoint(task_id: str, admin: Dict[str, Any] = Depends(require_admin)):
    """Xoá một nhiệm vụ theo ID. Yêu cầu quyền Admin."""
    ok = await run_in_threadpool(db_service.delete_task, task_id)
    if not ok:
        raise HTTPException(status_code=404, detail="Không tìm thấy nhiệm vụ.")
    return {"success": True, "message": f"Đã xoá nhiệm vụ {task_id}"}


@router.get("/api/directory")
async def list_directory():
    """Lấy danh bạ cán bộ, lãnh đạo, 08 thôn và 21 chi bộ xã Công Hải."""
    directory = await run_in_threadpool(db_service.get_all_can_bo, only_active=True)
    return {"directory": directory, "total": len(directory)}


# --- ADMIN DASHBOARD & SYSTEM MONITORING ---

class CadrePhoneUpdateRequest(BaseModel):
    so_dien_thoai: str
    zalo_user_id: Optional[str] = None
    zalo_chat_id: Optional[str] = None
    vai_tro: Optional[str] = "can_bo"


@router.get("/api/admin/conversations")
async def get_admin_conversations(
    channel: Optional[str] = None,
    can_bo_id: Optional[str] = None,
    search: Optional[str] = None,
    page: int = 1,
    page_size: int = 30,
    admin: Dict[str, Any] = Depends(require_admin),
):
    """Lấy danh sách nhật ký hội thoại đa kênh (Web Chat & Zalo Bot) phục vụ quản trị."""
    offset = max(0, (page - 1) * page_size)
    items = await run_in_threadpool(
        db_service.get_chat_logs,
        channel=channel,
        can_bo_id=can_bo_id,
        search=search,
        limit=page_size,
        offset=offset,
    )
    total = await run_in_threadpool(
        db_service.get_chat_logs_count,
        channel=channel,
        can_bo_id=can_bo_id,
        search=search,
    )
    return {
        "items": items,
        "total": total,
        "page": page,
        "page_size": page_size,
        "total_pages": (total + page_size - 1) // page_size if page_size > 0 else 1,
    }


@router.get("/api/admin/sessions")
async def get_admin_sessions(
    channel: Optional[str] = None,
    search: Optional[str] = None,
    page: int = 1,
    page_size: int = 20,
    cadre: Dict[str, Any] = Depends(require_cadre),
):
    """Lấy danh sách các phiên làm việc tổng hợp (Session-Centric View) phục vụ Giám sát hội thoại mới."""
    offset = max(0, (page - 1) * page_size)
    sessions = await run_in_threadpool(
        db_service.get_chat_sessions_summary,
        channel=channel,
        search=search,
        limit=page_size,
        offset=offset,
    )
    total = await run_in_threadpool(
        db_service.get_chat_sessions_count,
        channel=channel,
        search=search,
    )
    return {
        "sessions": sessions,
        "total": total,
        "page": page,
        "page_size": page_size,
        "total_pages": (total + page_size - 1) // page_size if page_size > 0 else 1,
    }


@router.get("/api/admin/sessions/{session_id}/messages")
async def get_admin_session_messages(session_id: str, cadre: Dict[str, Any] = Depends(require_cadre)):
    """Lấy toàn bộ dòng chảy tin nhắn của 1 phiên làm việc để mở Drawer/Modal chi tiết."""
    msgs = await run_in_threadpool(db_service.get_session_messages, session_id=session_id)
    return {
        "session_id": session_id,
        "messages": msgs,
        "total": len(msgs)
    }


@router.delete("/api/admin/sessions/{session_id}")
async def delete_admin_session(session_id: str, admin: Dict[str, Any] = Depends(require_admin)):
    """Xoá toàn bộ lịch sử và nhật ký của một phiên làm việc."""
    from server import chat_engine
    cleared = chat_engine.clear_session_history(session_id, delete_logs_in_db=True)
    return {"success": cleared, "session_id": session_id}


@router.get("/api/admin/system/metrics")
async def get_system_metrics_endpoint(admin: Dict[str, Any] = Depends(require_admin)):
    """Lấy số liệu tài nguyên VPS (RAM, CPU, Ổ đĩa) và tình trạng các dịch vụ."""
    metrics = await run_in_threadpool(db_service.get_system_metrics)
    metrics["ai"] = {
        "current_model": default_ai_client.model,
        "provider": getattr(default_ai_client, "provider", "cloud"),
        "is_local": default_ai_client.is_local(),
        "is_gemini": getattr(default_ai_client, "is_gemini", lambda: False)(),
        "configured": default_ai_client.is_configured(),
    }
    from server import chat_engine
    metrics["active_sessions"] = len(chat_engine.SESSIONS)
    return metrics


@router.get("/api/admin/system/logs")
async def get_system_logs_endpoint(limit: int = 80, admin: Dict[str, Any] = Depends(require_admin)):
    """Xem nhật ký hệ thống gần nhất trực tiếp trên trình duyệt."""
    logs = await run_in_threadpool(db_service.get_recent_system_logs, max_lines=limit)
    return {"logs": logs, "total_lines": len(logs)}


@router.put("/api/admin/cadres/{can_bo_id}/phone")
async def update_cadre_phone_endpoint(can_bo_id: str, req: CadrePhoneUpdateRequest, admin: Dict[str, Any] = Depends(require_admin)):
    """Cập nhật số điện thoại Zalo và phân quyền cho cán bộ trong danh bạ."""
    clean_p = db_service.normalize_phone_number(req.so_dien_thoai)
    with db_service.get_db_connection() as conn:
        cursor = conn.cursor()
        cursor.execute("""
        UPDATE danh_ba_can_bo
        SET so_dien_thoai = ?,
            zalo_user_id = COALESCE(?, zalo_user_id),
            zalo_chat_id = COALESCE(?, zalo_chat_id),
            vai_tro = COALESCE(?, vai_tro),
            updated_at = CURRENT_TIMESTAMP
        WHERE can_bo_id = ?;
        """, (clean_p, req.zalo_user_id, req.zalo_chat_id, req.vai_tro, can_bo_id))
        if cursor.rowcount == 0:
            raise HTTPException(status_code=404, detail="Không tìm thấy cán bộ.")
    return {"success": True, "can_bo_id": can_bo_id, "so_dien_thoai": clean_p}


class CadreUpsertRequest(BaseModel):
    can_bo_id: Optional[str] = None
    ho_ten: str
    chuc_vu: Optional[str] = "Chuyên viên"
    co_quan: Optional[str] = "Văn phòng Đảng uỷ"
    co_quan_code: Optional[str] = "VPDU"
    co_quan_loai: Optional[str] = "co_quan_dang"
    so_dien_thoai: Optional[str] = None
    vai_tro: Optional[str] = "can_bo"


@router.get("/api/admin/cadres")
async def get_admin_cadres(admin: Dict[str, Any] = Depends(require_admin)):
    """Lấy danh sách toàn bộ cán bộ phục vụ quản trị danh bạ (CRUD)."""
    cadres = await run_in_threadpool(db_service.get_all_can_bo, only_active=False)
    return {"cadres": cadres, "total": len(cadres)}


@router.post("/api/admin/cadres")
async def create_cadre_endpoint(req: CadreUpsertRequest, admin: Dict[str, Any] = Depends(require_admin)):
    """Thêm cán bộ mới vào danh bạ."""
    import uuid
    clean_phone = db_service.normalize_phone_number(req.so_dien_thoai) if req.so_dien_thoai else None
    cid = req.can_bo_id or f"CB-{req.co_quan_code or 'VP'}-{uuid.uuid4().hex[:6].upper()}"
    cadre_data = {
        "can_bo_id": cid,
        "ho_ten": req.ho_ten.strip(),
        "chuc_vu": req.chuc_vu or "",
        "co_quan": req.co_quan or "",
        "co_quan_code": req.co_quan_code or "VPDU",
        "co_quan_loai": req.co_quan_loai or "co_quan_dang",
        "so_dien_thoai": clean_phone,
        "vai_tro": req.vai_tro or "can_bo",
        "is_active": 1,
    }
    await run_in_threadpool(db_service.add_or_update_can_bo, cadre_data)
    return {"success": True, "message": f"Đã thêm cán bộ {req.ho_ten}", "cadre": cadre_data}


@router.put("/api/admin/cadres/{can_bo_id}")
async def update_cadre_endpoint(can_bo_id: str, req: CadreUpsertRequest, admin: Dict[str, Any] = Depends(require_admin)):
    """Cập nhật toàn diện thông tin cán bộ trong danh bạ."""
    clean_phone = db_service.normalize_phone_number(req.so_dien_thoai) if req.so_dien_thoai else None
    cadre_data = {
        "can_bo_id": can_bo_id,
        "ho_ten": req.ho_ten.strip(),
        "chuc_vu": req.chuc_vu or "",
        "co_quan": req.co_quan or "",
        "co_quan_code": req.co_quan_code or "VPDU",
        "co_quan_loai": req.co_quan_loai or "co_quan_dang",
        "so_dien_thoai": clean_phone,
        "vai_tro": req.vai_tro or "can_bo",
        "is_active": 1,
    }
    await run_in_threadpool(db_service.add_or_update_can_bo, cadre_data)
    return {"success": True, "message": f"Đã cập nhật cán bộ {req.ho_ten}", "cadre": cadre_data}


@router.delete("/api/admin/cadres/{can_bo_id}")
async def delete_cadre_endpoint(can_bo_id: str, admin: Dict[str, Any] = Depends(require_admin)):
    """Xoá cán bộ khỏi danh bạ."""
    try:
        ok = await run_in_threadpool(db_service.delete_can_bo, can_bo_id)
        if not ok:
            raise HTTPException(status_code=404, detail="Không tìm thấy cán bộ cần xoá.")
        return {"success": True, "message": f"Đã xoá cán bộ {can_bo_id}."}
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e))


class SendZaloMessageRequest(BaseModel):
    can_bo_ids: List[str]
    noi_dung: str
    tieu_de: Optional[str] = "Thông báo từ Văn phòng Đảng uỷ"


@router.post("/api/admin/cadres/send-zalo")
async def send_zalo_to_cadres_endpoint(req: SendZaloMessageRequest, admin: Dict[str, Any] = Depends(require_admin)):
    """Gửi tin nhắn thông báo qua Bot Zalo cho cán bộ (chọn 1 hoặc nhiều người)."""
    if not req.can_bo_ids:
        raise HTTPException(status_code=400, detail="Vui lòng chọn ít nhất một cán bộ để gửi tin nhắn.")

    clean_content = req.noi_dung.strip()
    if not clean_content:
        raise HTTPException(status_code=400, detail="Nội dung tin nhắn không được để trống.")

    title = req.tieu_de.strip() if req.tieu_de else "Thông báo từ Văn phòng Đảng uỷ"

    def _process_send():
        results = []
        success_count = 0
        failed_count = 0

        # Lấy thông tin các cán bộ được chọn từ CSDL
        with db_service.get_db_connection() as conn:
            cursor = conn.cursor()
            placeholders = ",".join(["?"] * len(req.can_bo_ids))
            cursor.execute(f"SELECT * FROM danh_ba_can_bo WHERE can_bo_id IN ({placeholders});", req.can_bo_ids)
            cadres = {row["can_bo_id"]: dict(row) for row in cursor.fetchall()}

        for cid in req.can_bo_ids:
            cadre = cadres.get(cid)
            if not cadre:
                failed_count += 1
                results.append({
                    "can_bo_id": cid,
                    "ho_ten": "Không xác định",
                    "status": "failed",
                    "reason": "Không tìm thấy cán bộ trong danh bạ"
                })
                continue

            ho_ten = cadre.get("ho_ten") or "Đồng chí"
            chuc_vu = cadre.get("chuc_vu") or ""
            co_quan = cadre.get("co_quan") or ""
            zalo_chat_id = cadre.get("zalo_chat_id") or cadre.get("zalo_user_id")

            if not zalo_chat_id:
                failed_count += 1
                results.append({
                    "can_bo_id": cid,
                    "ho_ten": ho_ten,
                    "chuc_vu": chuc_vu,
                    "co_quan": co_quan,
                    "status": "failed",
                    "reason": "Chưa liên kết Bot Zalo (chưa từng nhắn tin với Bot)"
                })
                continue

            # Soạn tin nhắn chính thức chuẩn phong cách Công Hải Số
            title_header = f"🔔 *{title.upper()}*"
            recipient_info = f"Kính gửi đồng chí: *{ho_ten}*"
            if chuc_vu or co_quan:
                info_detail = " - ".join([p for p in [chuc_vu, co_quan] if p])
                recipient_info += f" ({info_detail})"

            msg_body = f"{title_header}\n{recipient_info}\n\n{clean_content}\n\n---\n*Hệ thống Quản trị Công Hải Số*"

            send_res = send_message(str(zalo_chat_id), msg_body)
            # Kiểm tra kết quả phản hồi của Zalo Bot Platform
            if send_res and (send_res.get("ok") is True or send_res.get("error_code") == 0):
                success_count += 1
                results.append({
                    "can_bo_id": cid,
                    "ho_ten": ho_ten,
                    "chuc_vu": chuc_vu,
                    "co_quan": co_quan,
                    "status": "success",
                    "message": "Đã gửi thành công qua Bot Zalo"
                })
            else:
                failed_count += 1
                err_msg = send_res.get("description") if isinstance(send_res, dict) else "Lỗi kết nối Zalo Bot Platform"
                results.append({
                    "can_bo_id": cid,
                    "ho_ten": ho_ten,
                    "chuc_vu": chuc_vu,
                    "co_quan": co_quan,
                    "status": "failed",
                    "reason": err_msg or "Gửi tin qua Zalo thất bại"
                })

        return {
            "success": success_count > 0 or (success_count == 0 and failed_count == 0),
            "total_selected": len(req.can_bo_ids),
            "total_sent": success_count,
            "total_failed": failed_count,
            "details": results
        }

    return await run_in_threadpool(_process_send)


@router.post("/api/admin/system/deploy-webhook")
async def deploy_webhook(request: Request):
    """Webhook nhận tín hiệu push từ GitHub để tự động cập nhật hệ thống trên VPS (Có mã xác thực bảo mật)."""
    token = (
        request.headers.get("x-deploy-token")
        or request.query_params.get("token")
        or request.query_params.get("secret")
    )
    if not DEPLOY_WEBHOOK_SECRET or token != DEPLOY_WEBHOOK_SECRET:
        logger.warning("Cảnh báo bảo mật: Truy cập trái phép vào /api/admin/system/deploy-webhook (Sai hoặc thiếu token).")
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Truy cập bị từ chối: Mã xác thực deploy webhook không hợp lệ.",
        )

    try:
        update_script = BASE_DIR / "scripts" / "update_vps.sh"
        if update_script.exists():
            subprocess.Popen(
                ["bash", str(update_script)],
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
                start_new_session=True,
            )
            logger.info("Đã kích hoạt CI/CD Webhook Deploy qua update_vps.sh")
            return {"status": "success", "message": "Đã tiếp nhận tín hiệu CI/CD, hệ thống đang cập nhật..."}
        return {"status": "error", "message": f"Không tìm thấy kịch bản cập nhật: {update_script.as_posix()}"}
    except Exception as e:
        logger.error(f"Lỗi khi thực hiện webhook deploy: {e}")
        return {"status": "error", "message": str(e)}


@router.get("/api/admin/telemetry/summary")
async def get_telemetry_summary_endpoint(
    days: int = 30,
    trusted_only: bool = True,
    admin: Dict[str, Any] = Depends(require_admin),
):
    """Lấy thống kê cảm biến telemetry học hỏi (lỗi linter & chỉ đạo sửa dự thảo). Yêu cầu quyền Admin."""
    safe_days = max(1, min(int(days or 30), 365))
    summary = await run_in_threadpool(
        db_service.get_telemetry_summary,
        days=safe_days,
        trusted_only=trusted_only,
    )
    return {"success": True, **summary}


@router.post("/api/admin/backup/trigger")
async def trigger_manual_backup(current_user: Dict[str, Any] = Depends(require_admin)):
    """Kích hoạt thủ công tác vụ Sao lưu CSDL và đẩy lên Google Drive (Yêu cầu quyền Quản trị viên)."""
    try:
        from server.services.backup_service import perform_full_backup
        res = await run_in_threadpool(perform_full_backup, upload_gdrive=True, retention_days=30)
        return {
            "success": True,
            "message": f"Sao lưu thành công tệp {res['filename']} ({res['size_mb']} MB)",
            "details": res,
        }
    except Exception as ex:
        logger.error(f"Lỗi khi kích hoạt sao lưu thủ công: {ex}")
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail=f"Không thể thực hiện sao lưu: {ex}",
        )



