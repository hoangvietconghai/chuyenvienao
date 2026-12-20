# -*- coding: utf-8 -*-
"""
server/routers/harness.py
=========================
API Quản trị Agent Harness 06 Cơ quan (`/api/harness/*`):
- Quản lý đầu mối 06 cơ quan (UBND, BXDD, UBKT, MTTQ, CAX, QSX) & trạng thái con người động.
- Khởi tạo chiến dịch thu thập thông tin và xem bảng tiến độ sống.
- Quản lý Hàng đợi Duyệt Tin nhắn Đi (Outbox HITL): xem danh sách chờ duyệt, duyệt gửi,
  sửa nội dung kèm học Gold Diff, hoặc huỷ bỏ.
- Tổng hợp dự thảo Báo cáo chuẩn HD 05 (.docx) và đẩy Google Drive khi đạt chốt chặn UBND xã.
"""

from typing import Any, Dict, List, Optional

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field
from starlette.concurrency import run_in_threadpool

from server.routers.admin import require_admin
from server.services import db_service, harness_service

router = APIRouter(prefix="/api/harness", tags=["Agent Harness 06 Agencies"])


class LiaisonContextUpdateRequest(BaseModel):
    ho_ten: Optional[str] = None
    chuc_vu: Optional[str] = None
    so_dien_thoai: Optional[str] = None
    vai_tro_dau_moi: Optional[str] = None
    xung_ho_uu_tien: Optional[str] = None
    giong_van: Optional[str] = None
    trang_thai_hien_dien: Optional[str] = None
    vang_mat_den: Optional[str] = None
    nguoi_thay_the_id: Optional[str] = None
    kenh_uu_tien: Optional[str] = None
    ghi_chu_con_nguoi: Optional[str] = None


class CampaignCreateRequest(BaseModel):
    ten_chien_dich: str = Field(..., min_length=3)
    loai: str = Field(default="BC_TUAN")
    han_chot: str = Field(default="")
    mo_ta_yeu_cau: str = Field(default="")
    agency_codes: Optional[List[str]] = None
    bat_buoc_co_quans: Optional[List[str]] = None
    approval_mode: Optional[str] = None
    custom_notes_by_agency: Optional[Dict[str, str]] = None


class OutboxApproveRequest(BaseModel):
    edited_text: Optional[str] = None
    send_now: bool = True
    allow_dnd_override: bool = True


class OutboxRejectRequest(BaseModel):
    reason: str = ""


class SynthesizeRequest(BaseModel):
    force: bool = False
    upload_to_drive_urgent: bool = True


@router.get("/liaisons")
async def api_list_liaisons(co_quan_code: Optional[str] = None, admin=Depends(require_admin)):
    rows = await run_in_threadpool(db_service.get_agency_liaisons, co_quan_code)
    return {"success": True, "count": len(rows), "liaisons": rows}


@router.patch("/liaisons/{can_bo_id}")
async def api_update_liaison_context(
    can_bo_id: str,
    body: LiaisonContextUpdateRequest,
    admin=Depends(require_admin),
):
    existing = await run_in_threadpool(db_service.get_can_bo_by_id, can_bo_id)
    if not existing:
        raise HTTPException(status_code=404, detail=f"Không tìm thấy cán bộ '{can_bo_id}'.")

    # Cập nhật thông tin danh bạ nếu có thay đổi SĐT / họ tên / chức vụ
    if any(v is not None for v in (body.ho_ten, body.chuc_vu, body.so_dien_thoai)):
        updated_cb = dict(existing)
        if body.ho_ten is not None:
            updated_cb["ho_ten"] = body.ho_ten
        if body.chuc_vu is not None:
            updated_cb["chuc_vu"] = body.chuc_vu
        if body.so_dien_thoai is not None:
            updated_cb["so_dien_thoai"] = body.so_dien_thoai
        await run_in_threadpool(db_service.add_or_update_can_bo, updated_cb)

    ctx = await run_in_threadpool(
        lambda: db_service.upsert_can_bo_context(
            can_bo_id,
            vai_tro_dau_moi=body.vai_tro_dau_moi,
            xung_ho_uu_tien=body.xung_ho_uu_tien,
            giong_van=body.giong_van,
            trang_thai_hien_dien=body.trang_thai_hien_dien,
            vang_mat_den=body.vang_mat_den,
            nguoi_thay_the_id=body.nguoi_thay_the_id,
            kenh_uu_tien=body.kenh_uu_tien,
            ghi_chu_con_nguoi=body.ghi_chu_con_nguoi,
        )
    )
    return {"success": True, "liaison": ctx}


@router.get("/campaigns")
async def api_list_campaigns(trang_thai: Optional[str] = None, limit: int = 20, admin=Depends(require_admin)):
    rows = await run_in_threadpool(db_service.list_collection_campaigns, trang_thai, limit)
    return {"success": True, "count": len(rows), "campaigns": rows}


@router.post("/campaigns")
async def api_create_campaign(body: CampaignCreateRequest, admin=Depends(require_admin)):
    creator = admin.get("ho_ten", "Ngô Hoàng Việt") if isinstance(admin, dict) else "Ngô Hoàng Việt"
    res = await run_in_threadpool(
        lambda: harness_service.create_campaign_and_draft_outbox(
            ten_chien_dich=body.ten_chien_dich,
            loai=body.loai,
            han_chot=body.han_chot,
            mo_ta_yeu_cau=body.mo_ta_yeu_cau,
            agency_codes=body.agency_codes,
            bat_buoc_co_quans=body.bat_buoc_co_quans,
            approval_mode=body.approval_mode,
            created_by=creator,
            custom_notes_by_agency=body.custom_notes_by_agency,
        )
    )
    return res


@router.get("/campaigns/{campaign_id}/progress")
async def api_campaign_progress(campaign_id: str, admin=Depends(require_admin)):
    res = await run_in_threadpool(harness_service.get_campaign_progress_board, campaign_id)
    if not res.get("success"):
        raise HTTPException(status_code=404, detail=res.get("error", "Không tìm thấy chiến dịch."))
    return res


@router.post("/campaigns/{campaign_id}/synthesize")
async def api_synthesize_campaign(campaign_id: str, body: SynthesizeRequest, admin=Depends(require_admin)):
    res = await run_in_threadpool(
        lambda: harness_service.synthesize_campaign_draft_docx(
            campaign_id=campaign_id,
            force=body.force,
            upload_to_drive_urgent=body.upload_to_drive_urgent,
        )
    )
    if not res.get("success"):
        code = 409 if res.get("blocked_by_mandatory_gate") else 404
        raise HTTPException(status_code=code, detail=res.get("error", "Không thể tổng hợp."))
    return res


@router.get("/outbox")
async def api_list_outbox(
    status: Optional[str] = "PENDING_APPROVAL",
    campaign_id: Optional[str] = None,
    limit: int = 50,
    admin=Depends(require_admin),
):
    st = None if (status and status.upper() == "ALL") else status
    rows = await run_in_threadpool(db_service.list_outbound_messages, st, campaign_id, limit)
    return {"success": True, "count": len(rows), "messages": rows}


@router.post("/outbox/{msg_id}/approve")
async def api_approve_outbox(msg_id: int, body: OutboxApproveRequest, admin=Depends(require_admin)):
    approver = admin.get("ho_ten", "Ngô Hoàng Việt") if isinstance(admin, dict) else "Ngô Hoàng Việt"
    res = await run_in_threadpool(
        lambda: harness_service.approve_and_send_outbound(
            msg_id=msg_id,
            approved_by=approver,
            edited_text=body.edited_text,
            send_now=body.send_now,
            allow_dnd_override=body.allow_dnd_override,
        )
    )
    if not res.get("success"):
        status_code = 400 if (res.get("blocked") or res.get("blocked_by_dnd")) else 404
        raise HTTPException(status_code=status_code, detail=res.get("error", "Duyệt gửi thất bại."))
    return res


@router.post("/outbox/{msg_id}/reject")
async def api_reject_outbox(msg_id: int, body: OutboxRejectRequest, admin=Depends(require_admin)):
    reviewer = admin.get("ho_ten", "Ngô Hoàng Việt") if isinstance(admin, dict) else "Ngô Hoàng Việt"
    res = await run_in_threadpool(harness_service.reject_outbound_message, msg_id, reviewer, body.reason)
    if not res.get("success"):
        raise HTTPException(status_code=400, detail=res.get("error", "Không thể huỷ tin nhắn."))
    return res
