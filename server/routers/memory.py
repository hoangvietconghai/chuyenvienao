# -*- coding: utf-8 -*-
"""
server/routers/memory.py
========================
Router quản trị Trí nhớ AI Agent Pha 2–4 (`/api/memory/*`):
- Quản lý sự thật lưỡng thời (ORG & CADRE có phân quyền RBAC chặt chẽ).
- Tìm kiếm, bổ sung và lưu trữ ca kinh nghiệm (`agent_episodes`).
- Gợi ý phân luồng ĐHTN dựa trên tiền lệ (`suggest_dhtn_routing`).
- Chạy cơ chế quên có chủ đích (`decay_stale_memories`) dành riêng Admin.
- Quản lý hàng đợi đề xuất học hỏi (`agent_learning_proposals`) & Sleep-Time Compute.
- Tự tiến hoá có kiểm soát 18 Skills Đảng (`skill-diff`, `apply-skill`, `rollback-skill`).
"""

from typing import Any, Dict, Optional

from fastapi import APIRouter, Depends, HTTPException, status
from pydantic import BaseModel, Field
from starlette.concurrency import run_in_threadpool

from server.logger import get_logger
from server.routers.admin import require_admin, require_cadre
from server.services import memory_service

logger = get_logger("router_memory")
router = APIRouter(prefix="/api/memory", tags=["Agent Memory"])


# --- PYDANTIC SCHEMAS ---

class MemoryFactUpsertRequest(BaseModel):
    scope: str = Field(default="ORG", description="ORG hoặc CADRE")
    owner_can_bo_id: Optional[str] = None
    subject: str
    predicate: str
    object_value: str
    valid_from: Optional[str] = None
    valid_to: Optional[str] = None
    source_type: str = "ADMIN_MANUAL"
    source_ref: str = ""
    pinned: int = 0
    confidence: float = 1.0
    supersede_existing: bool = True


class EpisodeCreateRequest(BaseModel):
    category: str = Field(default="DHTN_ROUTING", description="DHTN_ROUTING, DRAFT_STYLE hoặc QA_CASE")
    doc_type: str = "ALL"
    context_summary: str
    action_taken: str
    lesson_learned: str
    tags: str = ""
    source_ref: str = ""
    pinned: int = 0
    compute_embedding: bool = True


class DhtnSuggestRequest(BaseModel):
    trich_yeu: str
    co_quan_gui: str = ""
    luong: str = ""
    top_k: int = 3


class DecayRequest(BaseModel):
    inactive_days: int = 180


class ProposalReviewRequest(BaseModel):
    review_note: str = ""
    compute_embedding: bool = False


class ConsolidateRunRequest(BaseModel):
    days: int = 30
    min_evidence: int = 2
    run_decay: bool = True
    decay_inactive_days: int = 180


class SkillPatchApplyRequest(BaseModel):
    sync_dual_map: bool = False


class SkillPatchRollbackRequest(BaseModel):
    reason: str = ""
    restore_full_backup: bool = False
    mark_rejected: bool = False


# --- ENDPOINTS ---

@router.get("/facts")
async def list_memory_facts(
    scope: str = "ORG",
    owner_can_bo_id: Optional[str] = None,
    as_of_date: Optional[str] = None,
    subject: Optional[str] = None,
    limit: int = 30,
    cadre: Dict[str, Any] = Depends(require_cadre),
):
    """Truy vấn sự thật lưỡng thời (ORG hoặc CADRE cá nhân). Cán bộ thường chỉ xem được ký ức của chính mình."""
    norm_scope = (scope or "ORG").strip().upper()
    if norm_scope not in memory_service.VALID_SCOPES:
        raise HTTPException(status_code=400, detail=f"scope không hợp lệ: {scope}")

    is_admin = cadre.get("vai_tro") == "admin"
    target_owner: Optional[str] = owner_can_bo_id
    if norm_scope == "CADRE":
        own_id = str(cadre.get("can_bo_id") or "")
        if not is_admin:
            if owner_can_bo_id and owner_can_bo_id != own_id:
                raise HTTPException(
                    status_code=status.HTTP_403_FORBIDDEN,
                    detail="Không có quyền xem trí nhớ cá nhân của cán bộ khác.",
                )
            target_owner = own_id
        elif not target_owner:
            target_owner = own_id
    else:
        target_owner = None

    try:
        facts = await run_in_threadpool(
            memory_service.get_active_facts,
            scope=norm_scope,
            owner_can_bo_id=target_owner,
            as_of_date=as_of_date,
            subject=subject,
            limit=limit,
        )
        return {"success": True, "scope": norm_scope, "count": len(facts), "facts": facts}
    except ValueError as ex:
        raise HTTPException(status_code=400, detail=str(ex))


@router.post("/facts")
async def upsert_memory_fact_endpoint(
    req: MemoryFactUpsertRequest,
    cadre: Dict[str, Any] = Depends(require_cadre),
):
    """Thêm hoặc cập nhật sự thật lưỡng thời (ORG chỉ dành cho Admin; CADRE cho chính cán bộ)."""
    norm_scope = (req.scope or "ORG").strip().upper()
    is_admin = cadre.get("vai_tro") == "admin"

    if norm_scope == "ORG" and not is_admin:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Chỉ Quản trị viên (Admin) mới có quyền cập nhật sự thật tổ chức (ORG).",
        )

    owner_id = req.owner_can_bo_id
    if norm_scope == "CADRE":
        own_id = str(cadre.get("can_bo_id") or "")
        owner_id = req.owner_can_bo_id if (is_admin and req.owner_can_bo_id) else own_id
    else:
        owner_id = None

    try:
        res = await run_in_threadpool(
            memory_service.upsert_memory_fact,
            scope=norm_scope,
            subject=req.subject,
            predicate=req.predicate,
            object_value=req.object_value,
            valid_from=req.valid_from,
            valid_to=req.valid_to,
            owner_can_bo_id=owner_id,
            source_type=req.source_type,
            source_ref=req.source_ref,
            pinned=req.pinned,
            confidence=req.confidence,
            approved_by=cadre.get("ho_ten"),
            supersede_existing=req.supersede_existing,
        )
        return {"success": True, **res}
    except ValueError as ex:
        raise HTTPException(status_code=400, detail=str(ex))


@router.delete("/facts/{fact_id}")
async def archive_memory_fact_endpoint(
    fact_id: int,
    admin: Dict[str, Any] = Depends(require_admin),
):
    """Lưu trữ (ARCHIVE) một bản ghi sự thật mà không xoá cứng lịch sử. Yêu cầu quyền Admin."""
    ok = await run_in_threadpool(memory_service.archive_memory_fact, fact_id)
    if not ok:
        raise HTTPException(status_code=404, detail=f"Không tìm thấy fact_id={fact_id} đang hoạt động.")
    return {"success": True, "fact_id": fact_id, "status": "ARCHIVED"}


@router.get("/episodes/search")
async def search_episodes_endpoint(
    query: str = "",
    category: Optional[str] = None,
    doc_type: Optional[str] = None,
    top_k: int = 3,
    cadre: Dict[str, Any] = Depends(require_cadre),
):
    """Tìm kiếm các ca kinh nghiệm tương tự theo Hybrid RRF (FTS5 + Vector nếu có)."""
    results = await run_in_threadpool(
        memory_service.search_episodes,
        query=query,
        category=category,
        doc_type=doc_type,
        top_k=top_k,
        use_vector=True,
        increment_hit=False,
    )
    return {"success": True, "count": len(results), "episodes": results}


@router.post("/episodes")
async def create_episode_endpoint(
    req: EpisodeCreateRequest,
    admin: Dict[str, Any] = Depends(require_admin),
):
    """Ghi nhận một ca kinh nghiệm thực chiến mới vào kho trí nhớ. Yêu cầu quyền Admin."""
    try:
        res = await run_in_threadpool(
            memory_service.add_episode,
            category=req.category,
            context_summary=req.context_summary,
            action_taken=req.action_taken,
            lesson_learned=req.lesson_learned,
            doc_type=req.doc_type,
            tags=req.tags,
            source_ref=req.source_ref,
            pinned=req.pinned,
            approved_by=admin.get("ho_ten"),
            compute_embedding=req.compute_embedding,
        )
        return {"success": True, **res}
    except ValueError as ex:
        raise HTTPException(status_code=400, detail=str(ex))


@router.delete("/episodes/{episode_id}")
async def archive_episode_endpoint(
    episode_id: int,
    admin: Dict[str, Any] = Depends(require_admin),
):
    """Lưu trữ (ARCHIVE) một ca kinh nghiệm và gỡ khỏi FTS5. Yêu cầu quyền Admin."""
    ok = await run_in_threadpool(memory_service.archive_episode, episode_id)
    if not ok:
        raise HTTPException(status_code=404, detail=f"Không tìm thấy episode_id={episode_id} đang hoạt động.")
    return {"success": True, "episode_id": episode_id, "status": "ARCHIVED"}


@router.post("/dhtn/suggest")
async def suggest_dhtn_routing_endpoint(
    req: DhtnSuggestRequest,
    cadre: Dict[str, Any] = Depends(require_cadre),
):
    """Gợi ý phân luồng văn bản đến ĐHTN dựa trên tiền lệ đã duyệt trong agent_episodes."""
    res = await run_in_threadpool(
        memory_service.suggest_dhtn_routing,
        trich_yeu=req.trich_yeu,
        co_quan_gui=req.co_quan_gui,
        luong=req.luong,
        top_k=req.top_k,
        use_vector=True,
    )
    return {"success": True, **res}


@router.post("/decay")
async def decay_stale_memories_endpoint(
    req: DecayRequest,
    admin: Dict[str, Any] = Depends(require_admin),
):
    """Chạy cơ chế quên có chủ đích cho các bản ghi không ghim (pinned=0) lâu ngày không dùng."""
    res = await run_in_threadpool(memory_service.decay_stale_memories, req.inactive_days)
    return {"success": True, **res}


# --- PHA 3: HÀNG ĐỢI ĐỀ XUẤT HỌC HỎI & SLEEP-TIME COMPUTE (CHỈ ADMIN) ---

@router.get("/proposals")
async def list_learning_proposals_endpoint(
    status_filter: str = "PENDING_REVIEW",
    target_layer: Optional[str] = None,
    limit: int = 20,
    admin: Dict[str, Any] = Depends(require_admin),
):
    """Liệt kê đề xuất tự học trong hàng đợi HITL (mặc định PENDING_REVIEW). Yêu cầu quyền Admin."""
    from server.services import memory_consolidator
    try:
        proposals = await run_in_threadpool(
            memory_consolidator.list_proposals,
            status=status_filter,
            target_layer=target_layer,
            limit=limit,
        )
        return {"success": True, "count": len(proposals), "proposals": proposals}
    except ValueError as ex:
        raise HTTPException(status_code=400, detail=str(ex))


@router.post("/proposals/{proposal_id}/approve")
async def approve_learning_proposal_endpoint(
    proposal_id: int,
    req: ProposalReviewRequest = ProposalReviewRequest(),
    admin: Dict[str, Any] = Depends(require_admin),
):
    """Phê duyệt một đề xuất học hỏi (FACT_ORG -> ORG facts, EPISODE -> episodes, SKILL_PATCH -> APPROVED)."""
    from server.services import memory_consolidator
    try:
        res = await run_in_threadpool(
            memory_consolidator.approve_proposal,
            proposal_id=proposal_id,
            reviewer=str(admin.get("ho_ten") or "Admin"),
            review_note=req.review_note,
            compute_embedding=req.compute_embedding,
        )
        return {"success": True, **res}
    except ValueError as ex:
        msg = str(ex)
        code = 404 if "Không tìm thấy" in msg else 400
        raise HTTPException(status_code=code, detail=msg)


@router.post("/proposals/{proposal_id}/reject")
async def reject_learning_proposal_endpoint(
    proposal_id: int,
    req: ProposalReviewRequest = ProposalReviewRequest(),
    admin: Dict[str, Any] = Depends(require_admin),
):
    """Từ chối một đề xuất học hỏi (sẽ không nhắc lại). Yêu cầu quyền Admin."""
    from server.services import memory_consolidator
    try:
        res = await run_in_threadpool(
            memory_consolidator.reject_proposal,
            proposal_id=proposal_id,
            reviewer=str(admin.get("ho_ten") or "Admin"),
            review_note=req.review_note,
        )
        return {"success": True, **res}
    except ValueError as ex:
        msg = str(ex)
        code = 404 if "Không tìm thấy" in msg else 400
        raise HTTPException(status_code=code, detail=msg)


@router.post("/consolidate/run")
async def run_sleep_consolidation_endpoint(
    req: ConsolidateRunRequest = ConsolidateRunRequest(),
    admin: Dict[str, Any] = Depends(require_admin),
):
    """Kích hoạt thủ công tác vụ Sleep-Time Compute để gom cụm telemetry tin cậy và chạy decay."""
    from server.services import memory_consolidator
    res = await run_in_threadpool(
        memory_consolidator.run_sleep_consolidation,
        days=req.days,
        min_evidence=req.min_evidence,
        run_decay=req.run_decay,
        decay_inactive_days=req.decay_inactive_days,
    )
    return {"success": True, **res}


# --- PHA 4: TỰ TIẾN HOÁ CÓ KIỂM SOÁT 18 SKILLS ĐẢNG (CHỈ ADMIN) ---

@router.get("/proposals/{proposal_id}/skill-diff")
async def preview_skill_patch_diff_endpoint(
    proposal_id: int,
    admin: Dict[str, Any] = Depends(require_admin),
):
    """Xem trước Unified Diff và kết quả Regression Gate cho đề xuất SKILL_PATCH (không ghi đĩa)."""
    from server.services import skill_evolver
    try:
        res = await run_in_threadpool(skill_evolver.generate_skill_patch_preview, proposal_id)
        return {"success": True, **res}
    except ValueError as ex:
        msg = str(ex)
        code = 404 if "Không tìm thấy" in msg else 400
        raise HTTPException(status_code=code, detail=msg)


@router.post("/proposals/{proposal_id}/apply-skill")
async def apply_skill_patch_endpoint(
    proposal_id: int,
    req: SkillPatchApplyRequest = SkillPatchApplyRequest(),
    admin: Dict[str, Any] = Depends(require_admin),
):
    """Áp dụng bản vá SKILL.md cho đề xuất SKILL_PATCH đã APPROVED (qua Regression Gate & sao lưu .bak)."""
    from server.services import skill_evolver
    try:
        res = await run_in_threadpool(
            skill_evolver.apply_approved_skill_patch,
            proposal_id=proposal_id,
            actor=str(admin.get("ho_ten") or "Admin"),
            sync_dual_map=req.sync_dual_map,
        )
        return {"success": True, **res}
    except ValueError as ex:
        msg = str(ex)
        code = 404 if "Không tìm thấy" in msg else 400
        raise HTTPException(status_code=code, detail=msg)


@router.post("/proposals/{proposal_id}/rollback-skill")
async def rollback_skill_patch_endpoint(
    proposal_id: int,
    req: SkillPatchRollbackRequest = SkillPatchRollbackRequest(),
    admin: Dict[str, Any] = Depends(require_admin),
):
    """Hoàn tác 1 chạm một bản vá SKILL_PATCH đã APPLIED (gỡ phẫu thuật hoặc khôi phục từ .bak)."""
    from server.services import skill_evolver
    try:
        res = await run_in_threadpool(
            skill_evolver.rollback_skill_patch,
            proposal_id=proposal_id,
            actor=str(admin.get("ho_ten") or "Admin"),
            reason=req.reason,
            restore_full_backup=req.restore_full_backup,
            mark_rejected=req.mark_rejected,
        )
        return {"success": True, **res}
    except ValueError as ex:
        msg = str(ex)
        code = 404 if "Không tìm thấy" in msg else 400
        raise HTTPException(status_code=code, detail=msg)
