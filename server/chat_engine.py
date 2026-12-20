#!/usr/bin/env python
# -*- coding: utf-8 -*-
"""
server/chat_engine.py
=====================
BỘ ĐIỀU PHỐI HỘI THOẠI — trái tim của giao diện chat (Web SSE & Zalo).

Luồng xử lý 1 tin nhắn:
  1. Nếu đang có dự thảo chờ duyệt và cán bộ bấm/gõ "Duyệt" / "Xuất kèm BC thẩm định" -> hậu kiểm & xuất Word.
  2. Nếu cán bộ bấm/gõ "Huỷ" -> bỏ dự thảo.
  3. Ngược lại: phân loại câu lệnh (AI, dự phòng bằng từ khoá)
       - wf1/wf2/wf3/wf4 -> chạy nghiệp vụ, hậu kiểm doc_linter, tóm tắt kết quả,
                            giữ dự thảo ở trạng thái CHỜ DUYỆT (Human-in-the-Loop).
       - soan_thao       -> soạn thảo văn bản Đảng theo Nhịp độ Kiểu 3 + doc_linter.
       - chinh_sua       -> sửa dự thảo đang chờ duyệt theo lệnh + doc_linter.
       - tro_chuyen      -> trả lời tự do có Hybrid RAG + Agentic Multi-Step Tool-Calling (tối đa 3 vòng).
"""

import json
import re
import time
import unicodedata
import uuid
from datetime import datetime
from pathlib import Path
from typing import Any, AsyncGenerator, Dict, List, Optional, Tuple
from urllib.parse import quote

from scripts.export_docx import export_party_document
from server.ai_connector import default_ai_client
from server.config import BASE_DIR
from server.logger import get_logger
from server.prompts.chat_mode import CHAT_SYSTEM_PROMPT
from server.prompts.intent_router import get_intent_messages, get_revise_messages
from server.services.knowledge_loader import (
    build_system_knowledge_prompt,
    get_core_rules,
    get_local_knowledge_summary,
)
from server.utils.text_processing import normalize_party_doc_type as _normalize_doc_type
from server.workflows.wf1_synthesizer import analyze_weekly_reports, generate_weekly_report_docx
from server.workflows.wf2_conclusions import analyze_meeting_notes, generate_meeting_conclusion_docx
from server.workflows.wf3_dispatch import analyze_provincial_directive, generate_dispatch_docx
from server.workflows.wf4_appraisal import analyze_agency_draft, generate_appraisal_documents

logger = get_logger("chat_engine")

MAX_INPUT_CHARS = 35000      # Giới hạn độ dài văn bản an toàn cho context window
MAX_CHAT_ATTACH_CHARS = 20000
MAX_AGENTIC_TOOL_ROUNDS = 3  # Số vòng gọi công cụ tối đa trong Agentic Loop

WORKFLOWS = {
    "wf3_giao_viec": "Tham mưu Công văn giao việc (-CV/ĐU)",
    "wf1_tong_hop_bao_cao": "Tổng hợp Báo cáo tuần (-BC/VPĐU)",
    "wf2_thong_bao_ket_luan": "Thông báo kết luận cuộc họp (-TB/ĐU)",
    "wf4_tham_dinh": "Thẩm định dự thảo & hồ sơ xin ý kiến BTV",
}

CATEGORY_LABELS = {
    "cap_tren": "Văn bản cấp trên",
    "du_thao_co_quan": "Dự thảo của cơ quan chuyên môn",
    "bao_cao_co_so": "Báo cáo của cơ quan, đơn vị",
    "bien_ban_hop": "Biên bản / ghi chép cuộc họp",
}

NEED_INPUT_HINT = {
    "wf3_giao_viec": "văn bản chỉ đạo của Tỉnh uỷ / UBND tỉnh",
    "wf1_tong_hop_bao_cao": "các báo cáo của UBND xã (bắt buộc) và Ban Xây dựng Đảng, UBKT, MTTQ...",
    "wf2_thong_bao_ket_luan": "ghi chép / biên bản cuộc họp (hoặc dán trực tiếp nội dung kết luận vào khung chat)",
    "wf4_tham_dinh": "dự thảo văn bản do cơ quan chuyên môn gửi",
}

# Quan trọng: kiểm tra CONFIRM_WITH_BC_RE TRƯỚC CONFIRM_RE vì đều có thể bắt đầu bằng "xuất"
CONFIRM_WITH_BC_RE = re.compile(
    r"(?:xuất\s*kèm|kèm|xuất\s*cả|có\s*xuất|xuất\s*thêm|thêm)\s*(?:báo\s*cáo|bc)\s*thẩm\s*định",
    re.IGNORECASE,
)
CONFIRM_RE = re.compile(
    r"^(ok|oke|được|đồng ý|duyệt|xuất|xuất word|xuất file|giữ nguyên|tiếp tục|chốt)\b",
    re.IGNORECASE,
)
CANCEL_RE = re.compile(r"^(huỷ|hủy|thôi|bỏ qua|không cần)\b", re.IGNORECASE)

# Các thể loại lớn/nhạy cảm áp dụng Nhịp độ Kiểu 3 (chốt khung & đối soát số liệu trước khi xuất nếu thiếu nguồn)
HEAVY_DOC_TYPES = {"KH", "CTR", "NQ", "DA", "ĐA", "QC", "QDI", "PA", "BC_THANG"}

SESSION_TTL_SECONDS = 4 * 3600  # 4 giờ
MAX_SESSIONS = 50
RESTORE_HISTORY_TURNS = 8
RECENT_HISTORY_WINDOW = 10
MAX_RESTORED_MSG_CHARS = 1200
MAX_ROLLING_SUMMARY_CHARS = 2400

SESSIONS: Dict[str, Dict[str, Any]] = {}


# ==============================================================================
# TRÍ NHỚ PHIÊN BỀN VỮNG, NHẬN DIỆN CÁN BỘ & TELEMETRY
# ==============================================================================

_DISCLAIMER_LINE_RE = re.compile(
    r"\*?\s*Lưu ý:\s*Cán bộ tham mưu chịu trách nhiệm toàn diện về tính chính xác.*?AI\.\s*\*?",
    re.IGNORECASE | re.DOTALL,
)
_ZALO_FOOTER_RE = re.compile(
    r"🤖\s*\*?\s*Trợ lý Chuyên viên ảo\s*[—\-]\s*VP Đảng uỷ xã Công Hải\s*\*?",
    re.IGNORECASE,
)


def _is_secret_text(text: str) -> bool:
    """Chốt chặn kiểm tra dấu hiệu văn bản MẬT trước khi khôi phục/tóm tắt/ghi telemetry."""
    if not text:
        return False
    try:
        from scripts.doc_reader import check_secret_document
        is_sec, _ = check_secret_document(text)
        return bool(is_sec)
    except Exception:
        return False


def _clean_restored_reply(text: str) -> str:
    """Loại bỏ disclaimer lặp lại và chân trang Zalo khi khôi phục hoặc tóm tắt lịch sử."""
    cleaned = str(text or "")
    cleaned = _DISCLAIMER_LINE_RE.sub("", cleaned)
    cleaned = _ZALO_FOOTER_RE.sub("", cleaned)
    cleaned = re.sub(r"\n{3,}", "\n\n", cleaned).strip()
    if len(cleaned) > MAX_RESTORED_MSG_CHARS:
        cleaned = cleaned[:MAX_RESTORED_MSG_CHARS].rstrip() + "..."
    return cleaned


def _restore_history_from_db(session_id: str) -> List[Dict[str, str]]:
    """Khôi phục các lượt hội thoại gần nhất từ nhat_ky_hoi_thoai khi phiên mất khỏi RAM."""
    if not session_id:
        return []
    try:
        from server.services import db_service
        rows = db_service.get_recent_session_history(session_id, limit=RESTORE_HISTORY_TURNS)
    except Exception as ex:
        logger.warning(f"Lỗi khôi phục lịch sử hội thoại cho phiên '{session_id}': {ex}")
        return []

    restored: List[Dict[str, str]] = []
    for r in rows:
        user_msg = str(r.get("message_text") or "").strip()
        bot_reply = str(r.get("bot_reply") or "").strip()
        att_names = str(r.get("attachment_names") or "").strip()

        # Bỏ qua các lượt xoá lịch sử hoặc bị chặn độ MẬT
        if bot_reply.startswith("🧹") or bot_reply.startswith("🔒"):
            continue
        if _is_secret_text(user_msg):
            continue

        if user_msg:
            if att_names and "[Đính kèm:" not in user_msg:
                user_msg = f"{user_msg}\n[Đính kèm: {att_names}]"
            restored.append({"role": "user", "content": user_msg[:MAX_RESTORED_MSG_CHARS]})
        if bot_reply:
            clean_bot = _clean_restored_reply(bot_reply)
            if clean_bot and not _is_secret_text(clean_bot):
                restored.append({"role": "assistant", "content": clean_bot})

    return restored


def _update_rolling_summary(s: Dict[str, Any]) -> None:
    """
    Nén trượt các lượt hội thoại cũ hơn RECENT_HISTORY_WINDOW vào rolling_summary
    để giữ ngữ cảnh xuyên suốt mà không làm phình token.
    """
    hist = s.get("history")
    if not isinstance(hist, list) or len(hist) <= RECENT_HISTORY_WINDOW:
        return

    overflow = hist[:-RECENT_HISTORY_WINDOW]
    s["history"] = hist[-RECENT_HISTORY_WINDOW:]

    new_lines: List[str] = []
    for item in overflow:
        if not isinstance(item, dict):
            continue
        role = item.get("role", "user")
        raw_content = str(item.get("content") or "")
        if _is_secret_text(raw_content):
            continue
        content = _clean_restored_reply(raw_content) if role == "assistant" else raw_content.strip()
        one_line = re.sub(r"\s+", " ", content).strip()
        if not one_line:
            continue
        if len(one_line) > 220:
            one_line = one_line[:220].rstrip() + "..."
        label = "Cán bộ" if role == "user" else "Trợ lý"
        new_lines.append(f"- {label}: {one_line}")

    if new_lines:
        existing_lines = [ln for ln in str(s.get("rolling_summary") or "").splitlines() if ln.strip()]
        merged_lines = existing_lines + new_lines
        while merged_lines and len("\n".join(merged_lines)) > MAX_ROLLING_SUMMARY_CHARS:
            merged_lines.pop(0)
        s["rolling_summary"] = "\n".join(merged_lines)

    s["summary_turn_count"] = int(s.get("summary_turn_count") or 0) + len(overflow)


def _build_cadre_identity_prompt(can_bo: Optional[Dict[str, Any]]) -> str:
    """Tạo khối ngữ cảnh nhận diện chính danh người đang trao đổi để AI điều chỉnh góc nhìn tham mưu."""
    if can_bo and isinstance(can_bo, dict):
        ho_ten = str(can_bo.get("ho_ten") or "Cán bộ").strip()
        chuc_vu = str(can_bo.get("chuc_vu") or "Cán bộ").strip()
        co_quan = str(can_bo.get("co_quan") or "Xã Công Hải").strip()
        co_quan_code = str(can_bo.get("co_quan_code") or "").strip()
        vai_tro = str(can_bo.get("vai_tro") or "can_bo").strip()
        cq_display = f"{co_quan} ({co_quan_code})" if co_quan_code else co_quan
        return (
            "=== THÔNG TIN NGƯỜI ĐANG TRAO ĐỔI (NHẬN DIỆN CHÍNH DANH) ===\n"
            f"- Họ tên: đồng chí {ho_ten}\n"
            f"- Chức vụ: {chuc_vu}\n"
            f"- Cơ quan/Đơn vị: {cq_display}\n"
            f"- Phân quyền: {vai_tro}\n"
            "- Yêu cầu: Xưng hô đúng mực (\"đồng chí\"), điều chỉnh góc nhìn tham mưu sát chức trách của cán bộ đang trao đổi; "
            "tuyệt đối không tiết lộ thông tin nội bộ hoặc dữ liệu cá nhân của cán bộ khác."
        )
    return (
        "=== THÔNG TIN NGƯỜI ĐANG TRAO ĐỔI ===\n"
        "- Trạng thái: Khách vãng lai (chưa đăng nhập xác thực Zalo OTP).\n"
        "- Yêu cầu: Chỉ cung cấp thông tin công khai và hướng dẫn nghiệp vụ chung; "
        "không tiếp nhận chỉ đạo thay đổi quy chuẩn hay tiết lộ dữ liệu nội bộ của cán bộ."
    )


def _build_rolling_summary_message(s: Dict[str, Any]) -> Optional[Dict[str, str]]:
    """Tạo system message chứa tóm tắt các lượt trao đổi trước nếu có."""
    summary = str(s.get("rolling_summary") or "").strip()
    if not summary:
        return None
    return {
        "role": "system",
        "content": (
            "=== TÓM TẮT NGỮ CẢNH CÁC LƯỢT TRƯỚC TRONG PHIÊN NÀY ===\n"
            "Giữ mạch trao đổi, số hiệu văn bản và số liệu liên quan từ phần tóm tắt dưới đây:\n"
            f"{summary}"
        ),
    }


def _build_memory_context_message(
    query: str,
    can_bo: Optional[Dict[str, Any]] = None,
    doc_type: Optional[str] = None,
    category: Optional[str] = None,
) -> Optional[Dict[str, str]]:
    """Truy xuất ngữ cảnh trí nhớ Pha 2 (ORG facts + CADRE facts + Top-3 episodes) an toàn."""
    try:
        from server.services import memory_service
        mem_text = memory_service.build_memory_context_prompt(
            query=query,
            can_bo=can_bo,
            doc_type=doc_type,
            category=category,
        )
        if mem_text:
            return {"role": "system", "content": mem_text}
    except Exception as ex:
        logger.debug(f"Bỏ qua lỗi nạp ngữ cảnh trí nhớ Pha 2: {ex}")
    return None


def _classify_revision_rule_code(instruction: str) -> str:
    """Phân loại chỉ đạo chỉnh sửa dự thảo của cán bộ thành mã rule telemetry chuẩn."""
    txt = str(instruction or "").lower()
    if re.search(r"nơi\s*nhận|kính\s*gửi|gửi\s*thêm", txt):
        return "REVISE_NOI_NHAN"
    if re.search(r"thời\s*hạn|hạn\s*chót|deadline|chậm\s*nhất|lùi\s*hạn|gia\s*hạn|ngày\s*hoàn\s*thành", txt):
        return "REVISE_DEADLINE"
    if re.search(r"phân\s*công|chủ\s*trì|phối\s*hợp|giao\s*cho|chuyển\s*cho|đổi\s*đơn\s*vị", txt):
        return "REVISE_PHAN_CONG"
    if re.search(r"thẩm\s*quyền|người\s*ký|chức\s*vụ|t/m|k/t|t/l|ký\s*thay|thừa\s*lệnh", txt):
        return "REVISE_THAM_QUYEN"
    if re.search(r"số\s*liệu|chỉ\s*tiêu|phần\s*trăm|%|ngân\s*sách|kinh\s*phí|tỷ\s*đồng|triệu\s*đồng|đảng\s*viên", txt):
        return "REVISE_SO_LIEU"
    if re.search(r"văn\s*phong|ngắn\s*gọn|dài\s*hơn|câu\s*chữ|diễn\s*đạt|giọng\s*văn|súc\s*tích", txt):
        return "REVISE_VAN_PHONG"
    return "REVISE_GENERAL"


def _record_linter_telemetry(
    res: Dict[str, Any],
    doc_type: str,
    session: Optional[Dict[str, Any]] = None,
) -> None:
    """Ghi nhận telemetry từ doc_linter (an toàn, không bao giờ chặn luồng người dùng)."""
    if not isinstance(res, dict):
        return
    try:
        from server.services import db_service

        can_bo = (session or {}).get("can_bo")
        is_trusted = 1 if can_bo else 0
        vai_tro = str(can_bo.get("vai_tro") or "can_bo") if can_bo else "khach"
        can_bo_id = can_bo.get("can_bo_id") if can_bo else None
        sid = str((session or {}).get("_session_id") or "")

        for fe in res.get("fix_events") or []:
            if not isinstance(fe, dict) or not fe.get("code"):
                continue
            db_service.log_telemetry_event(
                event_type="LINTER_FIX",
                rule_code=str(fe["code"]),
                doc_type=doc_type,
                severity="info",
                session_id=sid,
                can_bo_id=can_bo_id,
                vai_tro=vai_tro,
                is_trusted=is_trusted,
                detail={
                    "count": int(fe.get("count") or 1),
                    "message": str(fe.get("message") or "")[:300],
                },
            )

        for w in res.get("warnings") or []:
            if not isinstance(w, dict) or not w.get("code"):
                continue
            db_service.log_telemetry_event(
                event_type="LINTER_WARN",
                rule_code=str(w["code"]),
                doc_type=doc_type,
                severity=str(w.get("severity") or "warning"),
                session_id=sid,
                can_bo_id=can_bo_id,
                vai_tro=vai_tro,
                is_trusted=is_trusted,
                detail={
                    "field": str(w.get("field") or ""),
                    "message": str(w.get("message") or "")[:300],
                },
            )
    except Exception as ex:
        logger.debug(f"Bỏ qua lỗi ghi telemetry doc_linter: {ex}")


def _record_revise_telemetry(
    session: Dict[str, Any],
    wf: str,
    doc_type: str,
    instruction: str,
    change_note: str,
) -> None:
    """Ghi nhận chỉ đạo sửa dự thảo của cán bộ phục vụ phân tích & tự cải tiến ở Pha 3."""
    try:
        from server.services import db_service

        can_bo = session.get("can_bo")
        is_trusted = 1 if can_bo else 0
        vai_tro = str(can_bo.get("vai_tro") or "can_bo") if can_bo else "khach"
        can_bo_id = can_bo.get("can_bo_id") if can_bo else None
        sid = str(session.get("_session_id") or "")
        rule_code = _classify_revision_rule_code(instruction)

        db_service.log_telemetry_event(
            event_type="CHAT_REVISE",
            rule_code=rule_code,
            doc_type=doc_type,
            severity="info",
            session_id=sid,
            can_bo_id=can_bo_id,
            vai_tro=vai_tro,
            is_trusted=is_trusted,
            detail={
                "workflow": wf,
                "instruction": str(instruction or "")[:500],
                "change_note": str(change_note or "")[:500],
            },
        )
    except Exception as ex:
        logger.debug(f"Bỏ qua lỗi ghi telemetry _revise: {ex}")


# ==============================================================================
# QUẢN LÝ PHIÊN
# ==============================================================================

def _cleanup_old_sessions() -> None:
    """Tự động dọn dẹp các session quá hạn để chống rò rỉ RAM."""
    now = datetime.now().timestamp()
    expired = [
        sid for sid, s in SESSIONS.items()
        if now - s.get("last_active", now) > SESSION_TTL_SECONDS
    ]
    for sid in expired:
        del SESSIONS[sid]

    if len(SESSIONS) > MAX_SESSIONS:
        sorted_sids = sorted(SESSIONS.keys(), key=lambda k: SESSIONS[k].get("last_active", 0))
        for sid in sorted_sids[:(len(SESSIONS) - MAX_SESSIONS)]:
            del SESSIONS[sid]


def _sync_session_to_db(session_id: str, s: Dict[str, Any]) -> None:
    try:
        from server.services import db_service
        db_service.save_chat_session_state(
            session_id=session_id,
            attachments=s.get("attachments", []),
            pending=s.get("pending"),
            awaiting=s.get("awaiting"),
            rolling_summary=s.get("rolling_summary", ""),
            summary_turn_count=int(s.get("summary_turn_count") or 0),
        )
    except Exception as ex:
        logger.warning(f"Lỗi đồng bộ session state vào SQLite: {ex}")


def get_session(session_id: Optional[str]) -> Tuple[str, Dict[str, Any]]:
    _cleanup_old_sessions()
    now_ts = datetime.now().timestamp()
    provided_sid = bool(session_id)
    if not session_id or session_id not in SESSIONS:
        session_id = session_id or uuid.uuid4().hex
        persisted = None
        restored_history: List[Dict[str, str]] = []
        if provided_sid:
            try:
                from server.services import db_service
                persisted = db_service.get_chat_session_state(session_id)
            except Exception:
                persisted = None
            restored_history = _restore_history_from_db(session_id)

        if persisted:
            SESSIONS[session_id] = {
                "history": restored_history,
                "rolling_summary": persisted.get("rolling_summary", "") or "",
                "summary_turn_count": int(persisted.get("summary_turn_count") or 0),
                "attachments": persisted.get("attachments", []),
                "pending": persisted.get("pending"),
                "awaiting": persisted.get("awaiting"),
                "last_active": now_ts,
                "_session_id": session_id,
            }
        else:
            SESSIONS[session_id] = {
                "history": restored_history,
                "rolling_summary": "",
                "summary_turn_count": 0,
                "attachments": [],
                "pending": None,
                "awaiting": None,
                "last_active": now_ts,
                "_session_id": session_id,
            }
    else:
        SESSIONS[session_id]["last_active"] = now_ts
        SESSIONS[session_id]["_session_id"] = session_id
        SESSIONS[session_id].setdefault("rolling_summary", "")
        SESSIONS[session_id].setdefault("summary_turn_count", 0)
        if not SESSIONS[session_id].get("attachments"):
            try:
                from server.services import db_service
                persisted = db_service.get_chat_session_state(session_id)
                if persisted and persisted.get("attachments"):
                    SESSIONS[session_id]["attachments"] = persisted["attachments"]
                    if not SESSIONS[session_id].get("awaiting") and persisted.get("awaiting"):
                        SESSIONS[session_id]["awaiting"] = persisted["awaiting"]
            except Exception:
                pass
    return session_id, SESSIONS[session_id]


def reset_session(session_id: Optional[str], token: Optional[str] = None) -> str:
    saved_auth = None
    if session_id and session_id in SESSIONS:
        old_s = SESSIONS[session_id]
        if old_s.get("authenticated") and old_s.get("can_bo"):
            saved_auth = (True, old_s["can_bo"])
        del SESSIONS[session_id]
        try:
            from server.services import db_service
            db_service.delete_chat_session_state(session_id)
        except Exception:
            pass
    new_id, new_s = get_session(None)
    if saved_auth:
        new_s["authenticated"], new_s["can_bo"] = saved_auth
    elif token:
        try:
            from server.services import db_service
            db_s = db_service.get_auth_session(token)
            if db_s:
                new_s["authenticated"] = True
                new_s["can_bo"] = db_s
        except Exception:
            pass
    return new_id


def clear_session_history(session_id: str, delete_logs_in_db: bool = True) -> bool:
    """Xoá sạch lịch sử tin nhắn, tệp đính kèm và trạng thái đang chờ của phiên."""
    if not session_id:
        return False
    if session_id in SESSIONS:
        s = SESSIONS[session_id]
    else:
        _, s = get_session(session_id)
    s["history"] = []
    s["rolling_summary"] = ""
    s["summary_turn_count"] = 0
    s["attachments"] = []
    s["pending"] = None
    s["awaiting"] = None
    _sync_session_to_db(session_id, s)

    if delete_logs_in_db:
        try:
            from server.services import db_service
            db_service.delete_chat_session(session_id)
        except Exception as ex:
            logger.warning(f"Lỗi khi xoá nhật ký phiên {session_id} trong DB: {ex}")

    logger.info(f"Đã xoá sạch lịch sử hội thoại cho phiên: {session_id}")
    return True


def add_attachment(session_id: Optional[str], routing_result: Dict[str, Any]) -> Tuple[str, Dict[str, Any]]:
    session_id, s = get_session(session_id)
    att = {
        "id": uuid.uuid4().hex[:10],
        "name": routing_result["file_name"],
        "text": routing_result.get("full_text", ""),
        "category": routing_result.get("category", ""),
        "category_label": CATEGORY_LABELS.get(routing_result.get("category", ""), "Văn bản"),
        "suggested_workflow": routing_result.get("suggested_workflow", ""),
        "saved_path": routing_result.get("saved_path", ""),
        "used": False,
    }
    s["attachments"] = [a for a in s["attachments"] if a["name"] != att["name"]]
    s["attachments"].append(att)
    _sync_session_to_db(session_id, s)
    return session_id, att


def remove_attachment(session_id: str, attachment_id: str) -> bool:
    _, s = get_session(session_id)
    before = len(s["attachments"])
    s["attachments"] = [a for a in s["attachments"] if a["id"] != attachment_id]
    _sync_session_to_db(session_id, s)
    return len(s["attachments"]) < before


# ==============================================================================
# TIỆN ÍCH & PROMPT ĐỘNG
# ==============================================================================

def _cell(value: Any) -> str:
    return str(value or "").replace("|", "/").replace("\n", " ").strip()


def _strip_accents(text: str) -> str:
    if not text:
        return ""
    s = str(text).replace("đ", "d").replace("Đ", "D")
    nfkd = unicodedata.normalize("NFKD", s)
    return "".join(ch for ch in nfkd if not unicodedata.combining(ch)).lower()


def _download_url(abs_path: str) -> str:
    try:
        rel = Path(abs_path).resolve().relative_to(BASE_DIR.resolve()).as_posix()
    except ValueError:
        rel = abs_path
    return f"/api/download?file_path={quote(rel)}"


def _reply(session: Dict[str, Any], text: str, **extra) -> Dict[str, Any]:
    session["history"].append({"role": "assistant", "content": text[:2000]})
    _update_rolling_summary(session)
    out = {"reply": text, "actions": [], "files": [], "preview": []}
    out.update(extra)
    return out


def _build_draft_system_prompt(now: Optional[datetime] = None) -> str:
    """
    Sinh System Prompt soạn thảo văn bản Đảng với ngày/tháng/năm ĐỘNG theo thời điểm hiện hành
    (không hardcode tháng/năm cố định).
    """
    cur = now or datetime.now()
    month_str = f"{cur.month:02d}" if cur.month <= 2 else str(cur.month)
    year_int = cur.year
    dia_danh_mau = f"Công Hải, ngày   tháng {month_str} năm {year_int}"
    phu_luc_ngay_mau = f"ngày     tháng {month_str} năm {year_int}"

    return f"""Bạn là Chuyên viên ảo — Trợ lý AI Tham mưu Tổng hợp, Văn thư và Soạn thảo văn bản chuyên nghiệp của Văn phòng Đảng uỷ xã Công Hải, tỉnh Khánh Hoà (trực thuộc trực tiếp Tỉnh uỷ Khánh Hoà theo mô hình chính quyền địa phương 02 cấp).

Nhiệm vụ: Căn cứ vào yêu cầu chỉ đạo của cán bộ, tài liệu đính kèm và dữ liệu thực chứng RAG (nếu có), hãy soạn thảo văn bản Đảng hoàn chỉnh, sâu sắc, chuẩn mực cao nhất theo Hướng dẫn số 05-HD/VPTW ngày 12/01/2026 của Văn phòng Trung ương Đảng.

================================================================================
NGUYÊN TẮC BẮT BUỘC SỐ 1: BÁM SÁT TOÀN VĂN VĂN BẢN CẤP TRÊN (GROUND TRUTH FIDELITY)
================================================================================
1. **BẢO ĐẢM ĐẦY ĐỦ CÁC NHÓM NHIỆM VỤ TRỌNG TÂM:**
   - Khi tham mưu văn bản triển khai văn bản cấp trên (Nghị quyết, Kế hoạch, Chương trình của Tỉnh uỷ/UBND tỉnh): Nếu văn bản cấp trên có N nhóm nhiệm vụ trọng tâm, bản dự thảo của xã BẮT BUỘC PHẢI CHUYỂN HOÁ ĐỦ N NHÓM NHIỆM VỤ TƯƠNG ỨNG.
2. **BẮT BUỘC CÓ PHỤ LỤC DANH MỤC NHIỆM VỤ (BẢNG 6 RÕ) KHI TRIỂN KHAI KẾ HOẠCH/CHƯƠNG TRÌNH:**
   - Đưa vào trường riêng "phu_luc" dưới dạng bảng Markdown chuẩn (| STT | Nhiệm vụ | Bộ phận chủ trì | Bộ phận phối hợp | Sản phẩm / Chỉ tiêu chính | Thời hạn | Nguồn lực |) để tự động ngắt trang sau phần ký.
   - Đồng thời, nếu văn bản có giao nhiệm vụ cụ thể cho cơ quan/đơn vị, điền danh sách cấu trúc vào trường `"tasks_5_ro"` để đồng bộ tự động vào Sổ Nhiệm vụ 5 Rõ.
3. **TÔN TRỌNG 100% CHỈ TIÊU ĐỊNH LƯỢNG:**
   - Kế thừa chính xác các chỉ tiêu %, mốc thời gian, số lượng từ văn bản gốc. Tuyệt đối KHÔNG tự bịa đặt số liệu ngoài văn bản.
4. **QUY TẮC 'HỎI LẠI KHI CHƯA RÕ — NẮM VỮNG RỒI MỚI VIẾT':**
   - Nếu thiếu văn bản nguồn cấp trên hoặc thiếu số liệu trọng yếu, không suy đoán bịa đặt.

================================================================================
NGUYÊN TẮC BẮT BUỘC SỐ 2: BỘ MÁY CHÍNH QUYỀN 02 CẤP, TỔ CHỨC ĐẢNG & THẨM QUYỀN
================================================================================
1. **Mô hình chính quyền địa phương 02 cấp:** Cấp tỉnh (Khánh Hoà) -> Cấp xã (Công Hải). HOÀN TOÀN KHÔNG CÒN CẤP HUYỆN.
2. **Chuẩn thẩm quyền khối cơ quan cấp tỉnh:** Ban Tổ chức Tỉnh uỷ, Uỷ ban Kiểm tra Tỉnh uỷ, Ban Tuyên giáo và Dân vận Tỉnh uỷ, Ban Nội chính Tỉnh uỷ, Văn phòng Tỉnh uỷ, UBND tỉnh. Tuyệt đối không có "Ban Xây dựng Đảng Tỉnh uỷ".
3. **Tổ chức Đảng trực thuộc Đảng uỷ xã:** Tổng **22 chi bộ + 01 Đảng bộ Quân sự** (gọi chung là **"các tổ chức Đảng"** hoặc **"các chi, đảng bộ trực thuộc Đảng uỷ"**), tổng 382 đảng viên, 08 thôn chính thức (Bình Tiên, Ma Trai, Suối Vang, Phước Chiến, Động Thông, Hiệp Kiết, Kà Rôm, Suối Giếng), biên chế 72 cán bộ.
4. **Chuẩn phân vai 5 cơ quan chuyên môn cấp xã:**
   - **Văn phòng Đảng uỷ (VPĐU):** Tham mưu tổng hợp, nội chính, CCHC/CĐS cấp uỷ, văn thư lưu trữ, theo dõi đôn đốc.
   - **Ban Xây dựng Đảng:** Tổ chức cán bộ, phát triển đảng viên, bảo vệ chính trị nội bộ, tuyên giáo, học tập nghị quyết.
   - **Cơ quan Uỷ ban Kiểm tra Đảng uỷ (UBKT):** Kiểm tra, giám sát, thi hành kỷ luật Đảng, phòng chống tham nhũng, lãng phí, tiêu cực.
   - **Uỷ ban nhân dân xã (UBND):** Kinh tế - xã hội, ngân sách, đất đai, hạ tầng, an ninh quốc phòng, dịch vụ công, CĐS chính quyền.
   - **Cơ quan UBMTTQVN xã:** Đại đoàn kết, dân vận, dân tộc, tôn giáo, giám sát phản biện xã hội, các đoàn thể.
5. **Không báo cáo vượt cấp:** Các cơ quan cấp xã chỉ báo cáo Ban Thường vụ / Thường trực Đảng uỷ xã.
6. **Thẩm quyền ký chuẩn:**
   - Ban Thường vụ Đảng uỷ: `T/M BAN THƯỜNG VỤ` / `BÍ THƯ` — `Vũ Thị Thuỳ Trang` (hoặc `PHÓ BÍ THƯ` — `Nguyễn Xuân Hoàng`).
   - Ban Chấp hành Đảng bộ: `T/M ĐẢNG UỶ` / `BÍ THƯ` — `Vũ Thị Thuỳ Trang`.
   - Văn phòng Đảng uỷ (mặc định): `K/T CHÁNH VĂN PHÒNG` / `PHÓ CHÁNH VĂN PHÒNG` — `Ngô Hoàng Việt` (hoặc `T/L BAN THƯỜNG VỤ`). Tuyệt đối không ghi "VĂN PHÒNG ĐẢNG UỶ" phía trên chức danh ký.

================================================================================
NGUYÊN TẮC BẮT BUỘC SỐ 3: THỂ THỨC HD 05-HD/VPTW, CHÍNH TẢ & THỰC HIỆN NGẦM
================================================================================
1. **Chính tả khối Đảng:** Đặt dấu chuẩn `oà`, `uỷ`, `uý`. Ngày tháng thân bài dạng số `dd/mm/yyyy`.
2. **Trích yếu & Kính gửi:**
   - Công văn (`CV`): Trích yếu KHÔNG ghi chữ "V/v"; BẮT BUỘC có `"kinh_gui"`.
   - Tờ trình (`TTr`): BẮT BUỘC có `"kinh_gui"`.
   - Kế hoạch (`KH`), Báo cáo (`BC`), Thông báo (`TB`), Quyết định (`QD`), Nghị quyết (`NQ`), Kết luận (`KL`), Chương trình (`CTR`), Quy chế (`QC`), Đề án (`DA`): TUYỆT ĐỐI KHÔNG CÓ KÍNH GỬI (`"kinh_gui": []`).
   - Bỏ hoàn toàn Phiếu xin ý kiến / Phiếu góp ý BTV.
3. **Thực hiện ngầm — KHÔNG giải trình sáo rỗng:** Áp dụng tự nhiên các quy chuẩn, tuyệt đối không viết câu giải trình kiểu "đã bỏ V/v theo quy tắc", "xã Công Hải sáp nhập từ...", hay "đã bỏ cấp huyện theo mô hình 02 cấp...".
4. **Quy chuẩn in đậm chỉ mục:** Số/chữ chỉ mục và tiêu đề trước dấu hai chấm in đậm đồng bộ (`1. **Nội dung:** ...`, `a) **Về cán bộ:** ...`). Nội dung sau dấu hai chấm in thường; dấu `-` và `+` không in đậm.

================================================================================
ĐẦU RA BẮT BUỘC DẠNG JSON VỚI CÁC TRƯỜNG SAU:
================================================================================
{{
  "summary": "Tóm tắt ngắn gọn tham mưu (Thể loại, Trích yếu, Cơ quan chủ trì, Nhiệm vụ trọng tâm, Thời hạn, Phụ lục nếu có)",
  "tasks_5_ro": [
    {{
      "co_quan_chu_tri": "Uỷ ban nhân dân xã",
      "co_quan_phoi_hop": ["Văn phòng Đảng uỷ"],
      "noi_dung_cong_viec": "Mô tả nhiệm vụ cụ thể...",
      "thoi_han": "dd/mm/{year_int}",
      "che_do_bao_cao": "Báo cáo Thường trực Đảng uỷ"
    }}
  ],
  "doc_payload": {{
    "doc_type": "KH",
    "so_hieu": "Số      -KH/ĐU",
    "dia_danh_ngay": "{dia_danh_mau}",
    "trich_yeu": "thực hiện ...",
    "tieu_de": "thực hiện ...",
    "kinh_gui": [],
    "noi_dung": [
      "Thực hiện ..., Ban Thường vụ Đảng uỷ xã Công Hải ban hành Kế hoạch như sau:",
      "I- MỤC ĐÍCH, YÊU CẦU",
      "1. **Mục đích:** ...",
      "II- MỤC TIÊU, CHỈ TIÊU CHỦ YẾU",
      "...",
      "III- NHIỆM VỤ, GIẢI PHÁP TRỌNG TÂM",
      "...",
      "IV- TỔ CHỨC THỰC HIỆN",
      "1. **Văn phòng Đảng uỷ:** ...",
      "2. **Ban Xây dựng Đảng:** ...",
      "3. **Uỷ ban Kiểm tra Đảng uỷ:** ...",
      "4. **Uỷ ban nhân dân xã:** ...",
      "5. **Cơ quan UBMTTQVN xã:** ...",
      "6. **Các chi, đảng bộ trực thuộc Đảng uỷ:** ..."
    ],
    "noi_nhan": [
      "- Ban Thường vụ Tỉnh uỷ (báo cáo);",
      "- Văn phòng Tỉnh uỷ (báo cáo);",
      "- Các đồng chí Uỷ viên BCH Đảng bộ xã;",
      "- Thường trực HĐND, UBND xã;",
      "- Cơ quan UBMTTQVN xã;",
      "- Các chi, đảng bộ trực thuộc Đảng uỷ;",
      "- Lưu VPĐU."
    ],
    "tham_quyen": "T/M BAN THƯỜNG VỤ",
    "chuc_vu": "BÍ THƯ",
    "nguoi_ky": "Vũ Thị Thuỳ Trang",
    "phu_luc": [
      "PHỤ LỤC",
      "DANH MỤC NHIỆM VỤ TRỌNG TÂM",
      "(Kèm theo Kế hoạch số       -KH/ĐU {phu_luc_ngay_mau} của Ban Thường vụ Đảng uỷ xã Công Hải)",
      "| STT | Nhiệm vụ | Bộ phận chủ trì | Bộ phận phối hợp | Sản phẩm / Chỉ tiêu chính | Thời hạn | Nguồn lực |",
      "|---|---|---|---|---|---|---|",
      "| 1 | ... | ... | ... | ... | ... | ... |"
    ]
  }}
}}
"""


# Giữ tên biến tương thích ngược (khởi tạo động theo thời điểm tải module; runtime luôn gọi _build_draft_system_prompt())
DRAFT_SYSTEM_PROMPT = _build_draft_system_prompt()


# ==============================================================================
# HẬU KIỂM TỰ ĐỘNG (DOC LINTER & NUMERIC AUDIT)
# ==============================================================================

def _apply_doc_linter(
    payload: Optional[Dict[str, Any]],
    source_text: str = "",
    session: Optional[Dict[str, Any]] = None,
    emit_telemetry: bool = True,
) -> Tuple[Optional[Dict[str, Any]], List[str], Dict[str, Any]]:
    """
    Gọi `server.services.doc_linter.lint_and_fix_payload()` để:
      - Âm thầm auto-fix lỗi thể thức/chính tả Tầng 1 (oà/uỷ/uý, bỏ 'V/v', xoá kinh_gui thừa...).
      - Trả về các cảnh báo nghiệp vụ thực sự cần cán bộ lưu tâm (BI_THAY_THE, sót cấp huyện,
        Deadline rơi cuối tuần/quá khứ, Numeric Audit).
      - Ghi nhận telemetry khi `emit_telemetry=True`.
    """
    if not isinstance(payload, dict):
        return payload, [], {}
    try:
        from server.services import doc_linter

        res = doc_linter.lint_and_fix_payload(payload, source_text=source_text or "")
        fixed = res.get("payload") if isinstance(res.get("payload"), dict) else payload
        warnings = list(res.get("warnings") or [])
        numeric_audit = res.get("numeric_audit") if isinstance(res.get("numeric_audit"), dict) else {}
        if emit_telemetry:
            _record_linter_telemetry(res, str(fixed.get("doc_type") or ""), session=session)
        return fixed, warnings, numeric_audit
    except ImportError:
        logger.debug("server.services.doc_linter chưa khả dụng, bỏ qua bước lint nâng cao.")
        return payload, [], {}
    except Exception as ex:
        logger.warning(f"Lỗi khi chạy doc_linter.lint_and_fix_payload: {ex}")
        return payload, [], {}


def _format_linter_notices(warnings: List[Any], numeric_audit: Dict[str, Any]) -> str:
    """
    Định dạng ngắn gọn các cảnh báo kiểm định (BI_THAY_THE, Deadline, cấp huyện, Numeric Audit)
    để hiển thị cho cán bộ trước khi duyệt. Tuyệt đối không liệt kê dài dòng các lỗi đã tự sửa im lặng.
    Hỗ trợ chuẩn cảnh báo dạng dict của doc_linter (`code`, `severity`, `field`, `message`, `suggestion`).
    """
    bullet_items: List[str] = []
    seen = set()

    has_numeric_warning = False
    for w in warnings or []:
        if isinstance(w, dict):
            if w.get("code") == "NUMERIC_AUDIT_UNMATCHED":
                has_numeric_warning = True
            msg = str(w.get("message") or "").strip()
            sugg = str(w.get("suggestion") or "").strip()
            if not msg:
                continue
            text = f"{msg} *(Gợi ý: {sugg})*" if sugg else msg
        else:
            text = str(w).strip()
        if text and text not in seen:
            seen.add(text)
            bullet_items.append(f"- {text}")

    # Bóc tách số liệu mới xuất hiện chưa có trong văn bản nguồn (nếu chưa có cảnh báo tương ứng từ warnings)
    if not has_numeric_warning and isinstance(numeric_audit, dict) and numeric_audit.get("source_provided", True):
        unmatched = (
            numeric_audit.get("unmatched")
            or numeric_audit.get("unmatched_in_source")
            or numeric_audit.get("new_numbers")
            or []
        )
        if isinstance(unmatched, list) and unmatched:
            sample = ", ".join(str(x) for x in unmatched[:8])
            extra = f" (+{len(unmatched) - 8} số khác)" if len(unmatched) > 8 else ""
            bullet_items.append(
                f"- **Đối soát số liệu (Numeric Audit):** Phát hiện số liệu chưa thấy trong văn bản nguồn, đề nghị đồng chí kiểm tra: `{sample}`{extra}."
            )

    if not bullet_items:
        return ""

    return "\n\n### 🔍 Cảnh báo Kiểm định & Đối soát\n" + "\n".join(bullet_items)


# ==============================================================================
# KIỂM TRA BÁO CÁO UBND XÃ (BẮT BUỘC KHI TỔNG HỢP BÁO CÁO TUẦN / THÁNG)
# ==============================================================================

_UBND_FILENAME_RE = re.compile(r"(ubnd|uy[\s_\-]*ban|uỷ[\s_\-]*ban|chinh[\s_\-]*quyen)", re.IGNORECASE)
_UBND_CONTENT_RE = re.compile(
    r"(uỷ\s*ban\s*nhân\s*dân\s*xã|ủy\s*ban\s*nhân\s*dân\s*xã|ubnd\s*xã\s*công\s*hải|"
    r"báo\s*cáo.*ubnd|chủ\s*tịch\s*ubnd|phó\s*chủ\s*tịch\s*ubnd|bc[-/]ubnd)",
    re.IGNORECASE,
)
_UBND_OVERRIDE_RE = re.compile(
    r"(vẫn\s*tổng\s*hợp|bỏ\s*qua\s*ubnd|không\s*cần\s*ubnd|chưa\s*có\s*ubnd\s*cứ\s*làm)",
    re.IGNORECASE,
)


def _has_ubnd_report(new_atts: List[Dict[str, Any]], message: str) -> bool:
    """Kiểm tra trong tập tài liệu đầu vào đã có báo cáo của UBND xã hay chưa."""
    for a in new_atts:
        name = a.get("name") or ""
        text = a.get("text") or ""
        if _UBND_FILENAME_RE.search(name):
            return True
        if _UBND_CONTENT_RE.search(text[:3000]):
            return True
    if message and len(message) > 120 and _UBND_CONTENT_RE.search(message):
        return True
    return False


# ==============================================================================
# PHÂN LOẠI Ý ĐỊNH & CHUẨN BỊ ĐẦU VÀO
# ==============================================================================

def _keyword_intent(message: str, new_atts: List[Dict], has_pending: bool) -> str:
    """Phân loại dự phòng bằng từ khoá khi AI lỗi."""
    m = message.lower()
    if has_pending and re.search(r"\b(sửa|đổi|thêm|bớt|bỏ|thay)\b", m):
        return "chinh_sua"
    if re.search(r"\b(soạn|soan|viết|viet|tạo|tao|dự thảo|chủ động giao|giao việc cho|tham mưu văn bản)\b", m):
        return "soan_thao"
    if re.search(r"giao việc|công văn giao|triển khai văn bản", m):
        return "wf3_giao_viec"
    if re.search(r"báo cáo tuần|báo cáo tháng|tổng hợp báo cáo", m):
        return "wf1_tong_hop_bao_cao"
    if re.search(r"kết luận|biên bản|cuộc họp|giao ban", m):
        return "wf2_thong_bao_ket_luan"
    if re.search(r"thẩm định|rà soát dự thảo|góp ý dự thảo", m):
        return "wf4_tham_dinh"
    if new_atts and len(m) < 40 and new_atts[0]["suggested_workflow"] in WORKFLOWS:
        return new_atts[0]["suggested_workflow"]
    return "tro_chuyen"


async def _classify(message: str, new_atts: List[Dict], has_pending: bool) -> Dict[str, str]:
    hint = [
        {"ten_tep": a["name"], "loai": a["category_label"], "goi_y": a["suggested_workflow"]}
        for a in new_atts
    ]
    try:
        res = await default_ai_client.call_chat_async(
            get_intent_messages(message, hint, has_pending), temperature=0.0, max_tokens=200, json_mode=True
        )
        data = res["data"] if isinstance(res["data"], dict) else {}
        intent = data.get("intent", "")
        valid = set(WORKFLOWS) | {"chinh_sua", "soan_thao", "tro_chuyen"}
        if intent not in valid:
            intent = _keyword_intent(message, new_atts, has_pending)
        # Tránh ép soan_thao khi người dùng chỉ hỏi tra cứu hoặc viết bài phát biểu/bản tin/tờ rơi tự do
        if intent == "soan_thao":
            m_low = message.lower()
            is_freeform_comms = bool(re.search(r"\b(bài\s*phát\s*biểu|phát\s*biểu\s*khai\s*mạc|bản\s*tin|tờ\s*rơi|tin\s*nhắn\s*zalo)\b", m_low))
            has_draft_verb = bool(re.search(r"\b(soạn|soan|viết|viet|tạo|tao|dự\s*thảo|lập\s*khung|tham\s*mưu\s*văn\s*bản)\b", m_low))
            looks_like_question = ("?" in m_low or bool(re.search(r"\b(là\s*gì|ra\s*sao|như\s*thế\s*nào|bao\s*nhiêu|ở\s*đâu|khi\s*nào|có\s+.{1,30}\s+không)\b", m_low)))
            if is_freeform_comms or (looks_like_question and not has_draft_verb):
                intent = "tro_chuyen"
        if intent == "chinh_sua" and not has_pending:
            intent = "tro_chuyen"
        data["intent"] = intent
        return data
    except Exception as ex:
        logger.warning(f"Phân loại bằng AI thất bại, dùng từ khoá: {ex}")
        return {"intent": _keyword_intent(message, new_atts, has_pending)}


def _build_input_text(message: str, new_atts: List[Dict]) -> str:
    seen_names = set()
    unique_atts = []
    for a in new_atts:
        if a["name"] not in seen_names:
            seen_names.add(a["name"])
            unique_atts.append(a)

    parts = []
    for a in unique_atts:
        parts.append(f"=============== TỆP: {a['name']} ({a['category_label']}) ===============\n{a['text']}")
    if message and message.strip():
        parts.append(f"=============== NỘI DUNG / CHỈ ĐẠO CỦA CÁN BỘ ===============\n{message.strip()}")
    text = "\n\n".join(parts).strip()
    if len(text) > MAX_INPUT_CHARS:
        text = text[:MAX_INPUT_CHARS] + "\n\n[... Văn bản quá dài, hệ thống đã cắt bớt phần cuối để đảm bảo an toàn ...]"
    return text


# ==============================================================================
# TÓM TẮT KẾT QUẢ NGHIỆP VỤ & NÚT DUYỆT
# ==============================================================================

def _summarize(wf: str, data: Dict[str, Any]) -> str:
    lines = [f"Tôi đã xử lý xong nghiệp vụ **{WORKFLOWS[wf]}**.", ""]

    if wf == "wf3_giao_viec":
        g = data.get("van_ban_goc") or {}
        if g:
            lines.append(
                f"**Văn bản cấp trên:** {g.get('so_hieu', '')} ngày {g.get('ngay_ban_hanh', '')} "
                f"của {g.get('co_quan_ban_hanh', '')}"
            )
            if g.get("trich_yeu"):
                lines.append(f"**Trích yếu:** {g['trich_yeu']}")
            lines.append("")
        tasks = data.get("phan_cong_nhiem_vu") or []
        if tasks:
            lines.append("**Đề xuất phân công:**")
            lines.append("")
            lines.append("| STT | Cơ quan chủ trì | Nhiệm vụ | Thời hạn |")
            lines.append("|---|---|---|---|")
            for i, t in enumerate(tasks, 1):
                lines.append(f"| {t.get('stt', i)} | {_cell(t.get('co_quan_chu_tri'))} | {_cell(t.get('nhiem_vu'))} | {_cell(t.get('thoi_han'))} |")

    elif wf == "wf2_thong_bao_ket_luan":
        tasks = data.get("danh_sach_5_ro") or []
        if tasks:
            lines.append("**Bóc tách nhiệm vụ theo nguyên tắc 5 Rõ:**")
            lines.append("")
            lines.append("| STT | Chủ trì | Phối hợp | Nội dung | Thời hạn | Báo cáo |")
            lines.append("|---|---|---|---|---|---|")
            for i, t in enumerate(tasks, 1):
                lines.append(
                    f"| {t.get('stt', i)} | {_cell(t.get('co_quan_chu_tri'))} | {_cell(t.get('co_quan_phoi_hop'))} | "
                    f"{_cell(t.get('noi_dung_cong_viec'))} | {_cell(t.get('thoi_han'))} | {_cell(t.get('che_do_bao_cao'))} |"
                )

    elif wf == "wf1_tong_hop_bao_cao":
        so_lieu = data.get("tong_hop_so_lieu_chinh") or {}
        labels = {"thu_ngan_sach": "Thu ngân sách", "ket_nap_dang": "Kết nạp đảng viên", "an_ninh_trat_tu": "An ninh trật tự"}
        rows = [(labels[k], so_lieu.get(k)) for k in labels if so_lieu.get(k)]
        if rows:
            lines.append("**Số liệu chính (giữ nguyên theo báo cáo của các cơ quan):**")
            for lbl, val in rows:
                lines.append(f"- {lbl}: {val}")
        noi_bat = so_lieu.get("hoat_dong_noi_bat") or []
        if noi_bat:
            lines.append("")
            lines.append("**Hoạt động nổi bật:**")
            for x in noi_bat:
                lines.append(f"- {x}")

    elif wf == "wf4_tham_dinh":
        info = data.get("thong_tin_du_thao") or {}
        if info:
            lines.append(f"**Dự thảo:** {info.get('ten_van_ban', '')}")
            lines.append(f"**Cơ quan soạn thảo:** {info.get('co_quan_soan_thao', '')}")
            lines.append("")

        lines.append("**1. Thể thức văn bản:** Đã rà soát và chuẩn hoá trực tiếp trên dự thảo.")

        # Tập hợp các nội dung chuyên môn cần trao đổi cơ quan soạn thảo
        det_discrepancies = (data.get("_deterministic_verification") or {}).get("discrepancies") or []
        exchange_items: List[str] = []
        seen_ex = set()
        for d in det_discrepancies:
            issue = (d.get("van_de") or "").strip()
            if issue and issue not in seen_ex:
                seen_ex.add(issue)
                muc = d.get("muc_van_ban") or "Nội dung"
                fix_hint = d.get("de_xuat_sua") or ""
                line_txt = f"- **{_cell(muc)}:** {issue}"
                if fix_hint:
                    line_txt += f" *(Đề nghị: {fix_hint})*"
                exchange_items.append(line_txt)

        if exchange_items:
            lines.append("")
            lines.append("**2. Nội dung cần trao đổi cơ quan chuyên môn:**")
            lines.extend(exchange_items)
        else:
            lines.append("**2. Nội dung chuyên môn:** Cơ bản thống nhất với chỉ tiêu Nghị quyết Đại hội và phân công nhiệm vụ.")

        lines.append("")
        lines.append("**Tuỳ chọn xuất hồ sơ:**")
        if data.get("cv_lay_y_kien_btv_payload") or info.get("loai_van_ban") in ("KH", "NQ"):
            lines.append("- Mặc định: **Dự thảo đã chuẩn hoá (.docx) + Công văn góp ý Uỷ viên BTV (-CV/ĐU)**.")
        else:
            lines.append("- Mặc định: **Dự thảo đã chuẩn hoá (.docx)**.")
        lines.append("- Tuỳ chọn thêm: **Xuất kèm Báo cáo thẩm định (-BC/VPĐU)** nếu đồng chí cần báo cáo bằng văn bản lên Thường trực Đảng uỷ.")

    warnings = data.get("canh_bao_so_lieu") or []
    if warnings:
        lines.append("")
        lines.append(f"### ⚠️ Có {len(warnings)} điểm cần đồng chí xác nhận")
        lines.append("Theo nguyên tắc, tôi **không tự sửa** nội dung, số liệu của cơ quan. Đồng chí xem xét:")
        lines.append("")
        for i, w in enumerate(warnings, 1):
            where = w.get("co_quan") or w.get("muc_van_ban") or w.get("noi_dung_hop") or "Lưu ý"
            issue = w.get("van_de") or ""
            if w.get("so_lieu_goc"):
                issue = f"{issue} (số liệu gốc: {w['so_lieu_goc']})"
            lines.append(f"{i}. **{_cell(where)}:** {issue}")
            if w.get("de_xuat_hoi"):
                lines.append(f"   - *Đề nghị xác nhận:* {w['de_xuat_hoi']}")
    elif wf != "wf4_tham_dinh":
        lines.append("")
        lines.append("✅ Không phát hiện mâu thuẫn số liệu.")

    # Cảnh báo từ doc_linter (nếu có)
    linter_notice = _format_linter_notices(
        data.get("_linter_warnings") or [],
        data.get("_numeric_audit") or {},
    )
    if linter_notice:
        lines.append(linter_notice.strip())

    lines.append("")
    if wf == "wf4_tham_dinh":
        lines.append(
            "👉 Đồng chí chọn **Xuất Dự thảo + CV góp ý BTV** hoặc **Xuất kèm Báo cáo thẩm định (-BC/VPĐU)** "
            "(hoặc gõ *\"xuất kèm báo cáo thẩm định\"*), hay gõ yêu cầu chỉnh sửa trực tiếp."
        )
    else:
        lines.append(
            "Đồng chí xem trước dự thảo bên dưới. Nếu cần sửa, cứ gõ yêu cầu "
            "(ví dụ: *\"đổi thời hạn của UBND xã thành 20/10/2026\"*). "
            "Nếu đồng ý, bấm **Duyệt & xuất Word**."
        )
    return "\n".join(lines)


def _preview_docs(wf: str, data: Dict[str, Any]) -> List[Dict[str, Any]]:
    if wf == "wf4_tham_dinh":
        pairs = []
        if data.get("du_thao_hoan_chinh_payload"):
            pairs.append(("Dự thảo đã chuẩn hoá", data.get("du_thao_hoan_chinh_payload")))
        if data.get("cv_lay_y_kien_btv_payload"):
            pairs.append(("Công văn góp ý BTV (-CV/ĐU)", data.get("cv_lay_y_kien_btv_payload")))
        if data.get("bc_tham_dinh_payload"):
            pairs.append(("Báo cáo thẩm định (-BC/VPĐU — tuỳ chọn)", data.get("bc_tham_dinh_payload")))
    else:
        pairs = [(WORKFLOWS[wf], data.get("document_payload"))]

    docs = []
    for label, p in pairs:
        if not isinstance(p, dict):
            continue
        docs.append({
            "label": label,
            "doc_type": p.get("doc_type", ""),
            "co_quan_cap_tren": p.get("co_quan_cap_tren", ""),
            "co_quan_ban_hanh": p.get("co_quan_ban_hanh", ""),
            "so_hieu": p.get("so_hieu", ""),
            "ten_loai": p.get("ten_loai", ""),
            "trich_yeu": p.get("trich_yeu", ""),
            "kinh_gui": p.get("kinh_gui", []),
            "can_cu": p.get("can_cu", []),
            "noi_dung": p.get("noi_dung", []),
            "noi_nhan": p.get("noi_nhan", []),
            "tham_quyen": p.get("tham_quyen", ""),
            "chuc_vu": p.get("chuc_vu", ""),
            "nguoi_ky": p.get("nguoi_ky", ""),
        })
    return docs


def _approval_actions(has_warnings: bool, wf: str = "") -> List[Dict[str, str]]:
    if wf == "wf4_tham_dinh":
        return [
            {"id": "confirm", "label": "✓ Xuất Dự thảo + CV góp ý BTV", "style": "primary"},
            {"id": "confirm_with_bc", "label": "✓ Xuất kèm Báo cáo thẩm định (-BC/VPĐU)", "style": "secondary"},
            {"id": "cancel", "label": "Huỷ", "style": "ghost"},
        ]
    return [
        {"id": "confirm", "label": "✓ Giữ nguyên số liệu & xuất Word" if has_warnings else "✓ Duyệt & xuất Word", "style": "primary"},
        {"id": "cancel", "label": "Huỷ dự thảo", "style": "ghost"},
    ]


# ==============================================================================
# CÁC BƯỚC XỬ LÝ SOẠN THẢO & WORKFLOW
# ==============================================================================

async def _draft_party_document(s: Dict[str, Any], message: str, new_atts: List[Dict]) -> Dict[str, Any]:
    """Soạn thảo chủ động mọi thể loại văn bản Đảng theo Nhịp độ Kiểu 3 với tri thức, RAG và doc_linter."""
    # 1. Nếu là tổng hợp báo cáo tuần/tháng từ tệp đính kèm nhưng thiếu báo cáo của UBND xã -> dừng yêu cầu bổ sung
    is_report_synthesis = bool(re.search(r"(tổng\s*hợp\s*báo\s*cáo|báo\s*cáo\s*(?:tuần|tháng))", message, re.IGNORECASE))
    if is_report_synthesis and new_atts and not _has_ubnd_report(new_atts, message) and not _UBND_OVERRIDE_RE.search(message):
        s["awaiting"] = "wf1_tong_hop_bao_cao"
        return _reply(
            s,
            "⚠️ **THIẾU BÁO CÁO CỦA UBND XÃ**\n\n"
            "Khi tổng hợp Báo cáo tuần/tháng của Đảng uỷ, **báo cáo của UBND xã là tài liệu bắt buộc và quan trọng nhất** "
            "(các cơ quan khác có thể có hoặc bổ sung sau).\n\n"
            "👉 Đồng chí vui lòng đính kèm bổ sung **Báo cáo của UBND xã** để tôi tổng hợp đầy đủ, chính xác."
        )

    # 2. Chống ảo giác (Anti-Hallucination Guard) khi triển khai văn bản cấp trên chưa rõ nguồn
    is_implement_directive = bool(re.search(r"(?:triển\s*khai|giao\s*việc|thực\s*hiện\s*văn\s*bản|soạn\s*công\s*văn\s*triển\s*khai)", message, re.IGNORECASE))
    has_specific_source = bool(re.search(r"(?:số\s*\d+|nghị\s*quyết|kế\s*hoạch\s*số|chương\s*trình\s*số|kết\s*luận|thông\s*báo\s*số|\d+[-/][A-ZĐ]+)", message, re.IGNORECASE))

    if not new_atts and is_implement_directive and not has_specific_source and len(message.strip()) < 80:
        s["awaiting"] = "wf3_giao_viec"
        ho_ten_xung_ho = f"đồng chí {s['can_bo'].get('ho_ten', '')}" if s.get("can_bo") else "đồng chí"
        return _reply(
            s,
            f"⚠️ **CHƯA CÓ VĂN BẢN NGUỒN CẦN TRIỂN KHAI**\n\n"
            f"Kính thưa {ho_ten_xung_ho}, tôi đã tiếp nhận yêu cầu: *\"{message.strip()}\"*.\n\n"
            "Hiện trong phiên làm việc chưa có tệp văn bản đính kèm hoặc số hiệu cụ thể của văn bản cấp trên cần triển khai.\n\n"
            "👉 Đồng chí vui lòng:\n"
            "1️⃣ **Đính kèm tệp văn bản cấp trên** (Word, PDF, Excel hoặc ảnh chụp); hoặc\n"
            "2️⃣ Gõ bổ sung **số hiệu, ngày ban hành và đơn vị chủ trì** để tôi tham mưu chính xác."
        )

    context_text = _build_input_text(message, new_atts)
    detected_type = _normalize_doc_type(message)
    if re.search(r"báo\s*cáo\s*tháng", message, re.IGNORECASE):
        detected_type = "BC_THANG"
    elif re.search(r"chương\s*trình\s*(?:công\s*tác|hành\s*động)", message, re.IGNORECASE):
        detected_type = "CTR"
    elif re.search(r"đề\s*án", message, re.IGNORECASE):
        detected_type = "DA"
    elif re.search(r"quy\s*chế", message, re.IGNORECASE):
        detected_type = "QC"

    knowledge_context = build_system_knowledge_prompt(detected_type, include_local=True)

    # 3. Tự động kích hoạt RAG nếu không có tệp đính kèm nhưng có nhắc tới văn bản trong kho
    rag_citations = []
    rag_context = ""
    if not new_atts:
        try:
            from server.services.query_analyzer import analyze_query
            from server.services.rag_service import retrieve_direct_hit, retrieve_hybrid_context
            analysis = analyze_query(message, history=s.get("history", []))
            if analysis.get("entities"):
                rag_res = retrieve_direct_hit(analysis["entities"])
                if rag_res.get("not_found"):
                    nf_list = ", ".join(rag_res["not_found"])
                    ho_ten_xung_ho = f"đồng chí {s['can_bo'].get('ho_ten', '')}" if s.get("can_bo") else "đồng chí"
                    return _reply(
                        s,
                        f"⚠️ **CHƯA CÓ VĂN BẢN NGUỒN TRONG KHO TRI THỨC**\n\n"
                        f"Kính thưa {ho_ten_xung_ho}, hệ thống đã tra cứu nhưng **chưa lưu trữ toàn văn văn bản: {nf_list}**.\n\n"
                        f"👉 Xin đồng chí vui lòng đính kèm tệp văn bản gốc hoặc nạp vào kho RAG để tôi tham mưu đầy đủ, không suy đoán số liệu."
                    )
                elif rag_res.get("context_text"):
                    rag_context = rag_res["context_text"]
                    rag_citations = rag_res.get("citations", [])
            if not rag_context and analysis.get("enriched_query"):
                rag_res = retrieve_hybrid_context(analysis["enriched_query"], max_slots=2)
                if rag_res.get("context_text"):
                    rag_context = rag_res["context_text"]
                    rag_citations = rag_res.get("citations", [])
            if rag_context:
                context_text += f"\n\n=============== DỮ LIỆU THỰC CHỨNG TỪ KHO RAG (VĂN BẢN NGUỒN) ===============\n{rag_context}"
                logger.info(f"Đã tự động nạp văn bản nguồn từ RAG vào ngữ cảnh soạn thảo cho '{detected_type}'")
        except Exception as ex:
            logger.warning(f"Lỗi khi tra cứu RAG trong luồng soạn thảo: {ex}")

    # 4. Nhịp độ soạn thảo Kiểu 3: Văn bản lớn/nhạy cảm (BC tháng, KH, CTr, NQ, ĐA...) nếu yêu cầu quá ngắn
    #    và chưa có tệp đính kèm / chưa chốt khung -> chốt khung & yêu cầu xác nhận số liệu trước khi xuất toàn văn
    force_draft_now = bool(re.search(
        r"(xuất\s*(?:dự\s*thảo\s*)?ngay|soạn\s*luôn|đồng\s*ý\s*khung|chốt\s*khung|cứ\s*soạn|viết\s*luôn)",
        message,
        re.IGNORECASE,
    ))
    if (
        detected_type in HEAVY_DOC_TYPES
        and not new_atts
        and not rag_context
        and len(message.strip()) < 140
        and not force_draft_now
    ):
        return _reply(
            s,
            f"📋 **CHỐT KHUNG & ĐỐI SOÁT SỐ LIỆU TRƯỚC KHI SOẠN ({detected_type})**\n\n"
            f"Đây là văn bản có dung lượng lớn/quan trọng. Để dự thảo bám sát chỉ đạo và không bịa đặt số liệu, "
            f"đề nghị đồng chí xác nhận giúp 03 thông tin ngắn trước khi tôi xuất bản đầy đủ:\n"
            f"1. **Căn cứ & mốc thời gian:** Văn bản cấp trên cần viện dẫn (nếu có) và thời hạn hoàn thành/kỳ báo cáo.\n"
            f"2. **Số liệu/chỉ tiêu thực tế:** Tệp báo cáo hoặc số liệu cốt lõi (với Báo cáo tháng bắt buộc có báo cáo của UBND xã).\n"
            f"3. **Thẩm quyền ký & trọng tâm chỉ đạo:** Ban Thường vụ (`T/M BAN THƯỜNG VỤ`) hay Ban Chấp hành (`T/M ĐẢNG UỶ`), cơ quan nào chủ trì.\n\n"
            f"👉 Đồng chí có thể gửi tệp đính kèm/bổ sung thông tin, hoặc gõ **\"soạn luôn\"** nếu muốn tôi lập khung dự thảo trước."
        )

    draft_sys_prompt = _build_draft_system_prompt()
    identity_prompt = _build_cadre_identity_prompt(s.get("can_bo"))
    messages = [
        {"role": "system", "content": f"{draft_sys_prompt}\n\n{knowledge_context}\n\n{identity_prompt}"},
    ]
    mem_msg = _build_memory_context_message(
        message,
        can_bo=s.get("can_bo"),
        doc_type=detected_type,
        category="DRAFT_STYLE",
    )
    if mem_msg:
        messages.append(mem_msg)
    summary_msg = _build_rolling_summary_message(s)
    if summary_msg:
        messages.append(summary_msg)
    messages.append({"role": "user", "content": f"Yêu cầu của cán bộ:\n{context_text}"})
    res = await default_ai_client.call_chat_async(messages, temperature=0.2, max_tokens=8192, json_mode=True)
    out = res.get("data") if isinstance(res.get("data"), dict) else {}
    doc_payload = out.get("doc_payload")
    summary = out.get("summary") or "Đã dự thảo xong văn bản theo yêu cầu của đồng chí."

    if not isinstance(doc_payload, dict):
        return _reply(s, "Tôi chưa tổng hợp được dự thảo theo cấu trúc chuẩn. Đồng chí vui lòng mô tả rõ hơn hoặc gửi lại yêu cầu.")

    doc_type = _normalize_doc_type(doc_payload.get("doc_type", "CV"))
    doc_payload["doc_type"] = doc_type

    # Chạy hậu kiểm doc_linter trước khi preview
    doc_payload, lint_warnings, numeric_audit = _apply_doc_linter(doc_payload, source_text=context_text, session=s)
    if out.get("tasks_5_ro") and isinstance(out["tasks_5_ro"], list):
        doc_payload["_tasks_5_ro"] = out["tasks_5_ro"]

    for a in new_atts:
        a["used"] = True

    s["pending"] = {
        "workflow": "party_doc",
        "data": doc_payload,
        "summary": summary,
        "source_text": context_text[:MAX_INPUT_CHARS],
    }

    linter_notice = _format_linter_notices(lint_warnings, numeric_audit)
    reply_text = (
        f"📝 **DỰ THẢO THAM MƯU: {doc_type}**\n\n"
        f"{summary}\n\n"
        f"📌 **Trích yếu:** {doc_payload.get('trich_yeu', '')}\n"
        f"👤 **Thẩm quyền ký:** {doc_payload.get('tham_quyen', 'T/M BAN THƯỜNG VỤ')} - {doc_payload.get('chuc_vu', 'BÍ THƯ')} ({doc_payload.get('nguoi_ky', 'Vũ Thị Thuỳ Trang')})"
        f"{linter_notice}\n\n"
        f"👉 *Đồng chí xem lại nội dung trên. Nếu đồng ý, bấm **Duyệt & xuất Word** hoặc gõ **'Duyệt'**, hay gõ chỉ đạo chỉnh sửa trực tiếp.*"
    )
    return _reply(
        s,
        reply_text,
        actions=_approval_actions(bool(lint_warnings), wf="party_doc"),
        preview=[doc_payload],
        rag_sources=rag_citations,
    )


async def _run_workflow(s: Dict[str, Any], wf: str, message: str, params: Dict[str, str]) -> Dict[str, Any]:
    new_atts = [a for a in s["attachments"] if not a["used"]]
    input_text = _build_input_text(message, new_atts)

    if wf == "wf3_giao_viec" and not new_atts and message.strip():
        return await _draft_party_document(s, message, new_atts)

    if not input_text:
        s["awaiting"] = wf
        return _reply(
            s,
            f"Để thực hiện **{WORKFLOWS[wf]}**, đồng chí vui lòng bấm 📎 đính kèm {NEED_INPUT_HINT[wf]}, "
            f"rồi bấm gửi (không cần gõ lại lệnh).",
        )

    # QUY TẮC BẮT BUỘC WF1: Thiếu báo cáo UBND xã thì DỪNG và yêu cầu bổ sung (giữ nguyên tệp đã gửi để gộp lượt sau)
    if wf == "wf1_tong_hop_bao_cao" and not _has_ubnd_report(new_atts, message) and not _UBND_OVERRIDE_RE.search(message):
        s["awaiting"] = "wf1_tong_hop_bao_cao"
        return _reply(
            s,
            "⚠️ **CHƯA CÓ BÁO CÁO CỦA UBND XÃ — TẠM DỪNG TỔNG HỢP**\n\n"
            "Báo cáo của **UBND xã** là nguồn dữ liệu cốt lõi và bắt buộc khi tổng hợp Báo cáo tuần/tháng "
            "(báo cáo của các cơ quan khác có thể có hoặc bổ sung sau).\n\n"
            "👉 Các tệp đồng chí vừa gửi vẫn được giữ sẵn trong phiên. Xin đồng chí đính kèm bổ sung **Báo cáo của UBND xã** "
            "rồi gửi để tôi tổng hợp hoàn chỉnh."
        )

    s["awaiting"] = None
    for a in new_atts:
        a["used"] = True

    if wf == "wf1_tong_hop_bao_cao":
        data = await analyze_weekly_reports(input_text, params.get("tuan_so") or "...")
    elif wf == "wf2_thong_bao_ket_luan":
        data = await analyze_meeting_notes(input_text, params.get("ten_cuoc_hop") or "Họp Thường trực Đảng uỷ")
    elif wf == "wf3_giao_viec":
        data = await analyze_provincial_directive(input_text)
    else:
        source_docx = None
        for a in new_atts:
            sp = a.get("saved_path")
            if sp and str(sp).lower().endswith(".docx") and Path(sp).exists():
                source_docx = str(sp)
                break
        data = await analyze_agency_draft(input_text, params.get("co_quan_trinh") or "cơ quan chuyên môn")
        if isinstance(data, dict) and source_docx:
            data["_source_docx_path"] = source_docx

    if not isinstance(data, dict):
        return _reply(s, "Hệ thống AI trả kết quả không đúng cấu trúc. Đồng chí vui lòng gửi lại lệnh để tôi thử lại.")
    if wf != "wf4_tham_dinh" and not isinstance(data.get("document_payload"), dict):
        return _reply(s, "Kết quả phân tích thiếu phần dự thảo văn bản. Đồng chí vui lòng gửi lại lệnh để tôi thử lại.")
    if wf == "wf4_tham_dinh" and not any(
        isinstance(data.get(k), dict) for k in ("bc_tham_dinh_payload", "du_thao_hoan_chinh_payload", "cv_lay_y_kien_btv_payload")
    ) and not data.get("_source_docx_path"):
        return _reply(s, "Kết quả thẩm định chưa đầy đủ hồ sơ dự thảo. Đồng chí vui lòng gửi lại lệnh để tôi thử lại.")

    # Chạy doc_linter tự động trên các payload đầu ra trước khi preview
    collected_warnings: List[str] = []
    merged_numeric_audit: Dict[str, Any] = {}
    if wf == "wf4_tham_dinh":
        for key in ("du_thao_hoan_chinh_payload", "cv_lay_y_kien_btv_payload", "bc_tham_dinh_payload"):
            if isinstance(data.get(key), dict):
                fixed, warns, num_aud = _apply_doc_linter(data[key], source_text=input_text, session=s)
                data[key] = fixed
                collected_warnings.extend(warns)
                if num_aud and not merged_numeric_audit:
                    merged_numeric_audit = num_aud
    else:
        fixed, warns, num_aud = _apply_doc_linter(data["document_payload"], source_text=input_text, session=s)
        data["document_payload"] = fixed
        collected_warnings.extend(warns)
        merged_numeric_audit = num_aud

    if collected_warnings:
        data["_linter_warnings"] = collected_warnings
    if merged_numeric_audit:
        data["_numeric_audit"] = merged_numeric_audit

    s["pending"] = {"workflow": wf, "data": data, "source_text": input_text[:MAX_INPUT_CHARS]}

    has_warnings = bool(data.get("canh_bao_so_lieu")) or bool(collected_warnings)
    return _reply(
        s,
        _summarize(wf, data),
        actions=_approval_actions(has_warnings, wf=wf),
        preview=_preview_docs(wf, data),
    )


async def _revise(s: Dict[str, Any], instruction: str) -> Dict[str, Any]:
    pending = s["pending"]
    wf = pending["workflow"]
    source_text = pending.get("source_text", "")

    if wf == "party_doc":
        current_data = pending["data"]
        messages = [
            {
                "role": "system",
                "content": (
                    "Bạn là Chuyên viên ảo Văn phòng Đảng uỷ xã Công Hải. "
                    "Hãy chỉnh sửa cấu trúc dữ liệu doc_payload theo đúng chỉ đạo của cán bộ. "
                    "Đầu ra BẮT BUỘC dạng JSON: {'summary': 'tóm tắt điểm đã sửa ngắn gọn', 'doc_payload': {toàn bộ payload mới}}"
                ),
            },
            {
                "role": "user",
                "content": f"Dự thảo hiện tại:\n{json.dumps(current_data, ensure_ascii=False)}\n\nChỉ đạo chỉnh sửa của cán bộ:\n{instruction}",
            },
        ]
        res = await default_ai_client.call_chat_async(messages, temperature=0.1, max_tokens=4000, json_mode=True)
        out = res.get("data") if isinstance(res.get("data"), dict) else {}
        new_payload = out.get("doc_payload")
        if isinstance(new_payload, dict):
            new_payload["doc_type"] = _normalize_doc_type(new_payload.get("doc_type", current_data.get("doc_type", "CV")))
            new_payload, warns, num_aud = _apply_doc_linter(new_payload, source_text=source_text, session=s)
            pending["data"] = new_payload
            note = out.get("summary") or "Đã cập nhật dự thảo theo chỉ đạo của đồng chí."
            _record_revise_telemetry(s, wf, str(new_payload.get("doc_type") or ""), instruction, note)
            linter_notice = _format_linter_notices(warns, num_aud)
            return _reply(
                s,
                f"✏️ **Đã chỉnh sửa:** {note}\n\n"
                f"📌 **Trích yếu:** {new_payload.get('trich_yeu', '')}"
                f"{linter_notice}\n\n"
                f"Đồng chí kiểm tra lại, nếu đồng ý thì bấm **Duyệt & xuất Word** hoặc gõ **'Duyệt'**.",
                actions=_approval_actions(bool(warns), wf=wf),
                preview=[new_payload],
            )
        return _reply(s, "Tôi chưa sửa được theo yêu cầu. Đồng chí vui lòng diễn đạt cụ thể hơn.", actions=_approval_actions(False, wf=wf))

    res = await default_ai_client.call_chat_async(
        get_revise_messages(pending["data"], instruction), temperature=0.1, max_tokens=8000, json_mode=True
    )
    out = res["data"] if isinstance(res["data"], dict) else {}
    new_data = out.get("du_lieu")
    if not isinstance(new_data, dict):
        return _reply(
            s,
            "Tôi chưa sửa được theo yêu cầu. Đồng chí vui lòng diễn đạt cụ thể hơn (sửa mục nào, thành nội dung gì).",
            actions=_approval_actions(bool(pending["data"].get("canh_bao_so_lieu")), wf=wf),
        )
    # Bảo toàn đường dẫn nguồn nếu WF4
    if pending["data"].get("_source_docx_path") and not new_data.get("_source_docx_path"):
        new_data["_source_docx_path"] = pending["data"]["_source_docx_path"]
    if wf != "wf4_tham_dinh" and isinstance(new_data.get("document_payload"), dict):
        fixed, warns, num_aud = _apply_doc_linter(new_data["document_payload"], source_text=source_text, session=s)
        new_data["document_payload"] = fixed
        if warns:
            new_data["_linter_warnings"] = warns
        if num_aud:
            new_data["_numeric_audit"] = num_aud

    pending["data"] = new_data
    note = out.get("ghi_chu_thay_doi") or "Đã cập nhật dự thảo."
    rev_doc_type = ""
    if isinstance(new_data.get("document_payload"), dict):
        rev_doc_type = str(new_data["document_payload"].get("doc_type") or "")
    elif wf == "wf4_tham_dinh" and isinstance(new_data.get("thong_tin_du_thao"), dict):
        rev_doc_type = str(new_data["thong_tin_du_thao"].get("loai_van_ban") or "")
    _record_revise_telemetry(s, wf, rev_doc_type, instruction, note)
    return _reply(
        s,
        f"✏️ **Đã chỉnh sửa:** {note}\n\nĐồng chí xem lại dự thảo bên dưới, nếu đồng ý thì chọn thao tác xuất Word.",
        actions=_approval_actions(bool(new_data.get("_linter_warnings")), wf=wf),
        preview=_preview_docs(wf, new_data),
    )


# ==============================================================================
# ĐỒNG BỘ SỔ NHIỆM VỤ 5 RÕ (ƯU TIÊN CẤU TRÚC -> BẢNG PHỤ LỤC 6 RÕ -> REGEX)
# ==============================================================================

def _map_agency_to_code(co_quan: str) -> str:
    norm = _strip_accents(co_quan)
    if "ubnd" in norm or "uy ban nhan dan" in norm or "chinh quyen" in norm:
        return "UBND"
    if "xay dung dang" in norm or "bxdd" in norm or "to chuc" in norm or "tuyen giao" in norm:
        return "BXDD"
    if "kiem tra" in norm or "ubkt" in norm:
        return "UBKT"
    if "mttq" in norm or "mat tran" in norm or "doan the" in norm:
        return "MTTQ"
    if "van phong" in norm or "vpdu" in norm:
        return "VPDU"
    if "quan su" in norm:
        return "QUANSU"
    if "cong an" in norm:
        return "CONGAN"
    if "chi bo" in norm or "to chuc dang" in norm or "chi, dang bo" in norm:
        return "CHIBO"
    return "VPDU"


def _parse_vietnamese_deadline(text: str) -> Optional[str]:
    """Chuyển đổi các mốc thời hạn tiếng Việt phổ biến sang YYYY-MM-DD (hoặc None nếu là thường xuyên/chưa ấn định)."""
    if not text or not isinstance(text, str):
        return None
    s = text.strip()
    if not s:
        return None

    # Định dạng ISO sẵn có: YYYY-MM-DD
    m_iso = re.search(r"\b(20\d{2})-(\d{1,2})-(\d{1,2})\b", s)
    if m_iso:
        y, mo, d = int(m_iso.group(1)), int(m_iso.group(2)), int(m_iso.group(3))
        if 1 <= mo <= 12 and 1 <= d <= 31:
            return f"{y:04d}-{mo:02d}-{d:02d}"

    # Định dạng dd/mm/yyyy hoặc dd-mm-yyyy hoặc dd/mm
    m_dmy = re.search(r"\b(\d{1,2})[/\-](\d{1,2})(?:[/\-](20\d{2}))?\b", s)
    if m_dmy:
        d, mo = int(m_dmy.group(1)), int(m_dmy.group(2))
        y = int(m_dmy.group(3)) if m_dmy.group(3) else datetime.now().year
        if 1 <= mo <= 12 and 1 <= d <= 31:
            return f"{y:04d}-{mo:02d}-{d:02d}"

    # Quý I/II/III/IV năm YYYY
    m_q = re.search(r"quý\s*(IV|III|II|I|[1-4])(?:\s*(?:năm|/)\s*(20\d{2}))?", s, re.IGNORECASE)
    if m_q:
        q_map = {"I": (3, 31), "1": (3, 31), "II": (6, 30), "2": (6, 30), "III": (9, 30), "3": (9, 30), "IV": (12, 31), "4": (12, 31)}
        mo, d = q_map.get(m_q.group(1).upper(), (12, 31))
        y = int(m_q.group(2)) if m_q.group(2) else datetime.now().year
        return f"{y:04d}-{mo:02d}-{d:02d}"

    # Tháng M/YYYY hoặc Tháng M năm YYYY
    m_my = re.search(r"tháng\s*(\d{1,2})(?:\s*(?:năm|/)\s*(20\d{2}))?", s, re.IGNORECASE)
    if m_my:
        mo = int(m_my.group(1))
        y = int(m_my.group(2)) if m_my.group(2) else datetime.now().year
        if 1 <= mo <= 12:
            last_day = {2: 28, 4: 30, 6: 30, 9: 30, 11: 30}.get(mo, 31)
            return f"{y:04d}-{mo:02d}-{last_day:02d}"

    return None


def _extract_tasks_from_markdown_table(lines: List[str]) -> List[Dict[str, Any]]:
    """Trích xuất danh sách nhiệm vụ 5 Rõ / 6 Rõ từ bảng Markdown trong trường `phu_luc` hoặc phần cuối `noi_dung`."""
    tasks: List[Dict[str, Any]] = []
    if not isinstance(lines, list):
        return tasks

    table_rows: List[List[str]] = []
    for raw in lines:
        if not isinstance(raw, str):
            continue
        for sub_line in raw.splitlines():
            st = sub_line.strip()
            if st.startswith("|") and st.endswith("|") and st.count("|") >= 3:
                cells = [c.strip() for c in st.strip("|").split("|")]
                # Bỏ dòng phân cách |---|---|
                if all(re.match(r"^:?-{2,}:?$", c) or c == "" for c in cells):
                    continue
                table_rows.append(cells)

    if len(table_rows) < 2:
        return tasks

    header = [_strip_accents(h) for h in table_rows[0]]

    def _find_col(keywords: Tuple[str, ...]) -> int:
        for idx, h in enumerate(header):
            if any(k in h for k in keywords):
                return idx
        return -1

    col_task = _find_col(("nhiem vu", "noi dung", "cong viec"))
    col_lead = _find_col(("chu tri", "phu trach", "thuc hien"))
    col_coop = _find_col(("phoi hop",))
    col_deadline = _find_col(("thoi han", "thoi gian", "tien do", "hoan thanh"))
    col_product = _find_col(("san pham", "chi tieu", "ket qua", "bao cao"))

    if col_task == -1 or col_lead == -1:
        return tasks

    for row in table_rows[1:]:
        if len(row) <= max(col_task, col_lead):
            continue
        nd = re.sub(r"\*+", "", row[col_task]).strip()
        lead = re.sub(r"\*+", "", row[col_lead]).strip()
        if not nd or not lead or nd in ("...", "-") or lead in ("...", "-"):
            continue

        coop = re.sub(r"\*+", "", row[col_coop]).strip() if (0 <= col_coop < len(row)) else ""
        deadline_raw = re.sub(r"\*+", "", row[col_deadline]).strip() if (0 <= col_deadline < len(row)) else ""
        product = re.sub(r"\*+", "", row[col_product]).strip() if (0 <= col_product < len(row)) else ""

        tasks.append({
            "co_quan_chu_tri": lead,
            "co_quan_phoi_hop": [c.strip() for c in re.split(r"[,;]", coop) if c.strip()] if coop else [],
            "noi_dung_nhiem_vu": nd,
            "deadline_raw": deadline_raw,
            "che_do_bao_cao": product,
        })
    return tasks


def _sync_tasks_from_draft(wf: str, data: Dict[str, Any]) -> int:
    """
    Tự động đồng bộ các nhiệm vụ 5 Rõ / 6 Rõ từ dự thảo vừa duyệt vào Sổ Nhiệm vụ (SQLite WAL).
    Thứ tự ưu tiên:
      1. Danh sách cấu trúc (`tasks_5_ro`, `_tasks_5_ro`, `danh_sach_5_ro`, `phan_cong_nhiem_vu`).
      2. Bảng Markdown trong `phu_luc` (hoặc mục PHỤ LỤC trong `noi_dung`).
      3. Fallback regex trên các đoạn `noi_dung`.
    """
    try:
        from server.services import db_service

        doc_payload = data.get("document_payload") if isinstance(data.get("document_payload"), dict) else (
            data if isinstance(data, dict) else {}
        )
        so_hieu = (doc_payload.get("so_hieu") or "").strip()
        extracted: List[Dict[str, Any]] = []

        # Ưu tiên 1: Các danh sách cấu trúc có sẵn
        structured_sources = []
        for container in (data, doc_payload):
            if not isinstance(container, dict):
                continue
            for key in ("tasks_5_ro", "_tasks_5_ro", "danh_sach_5_ro", "phan_cong_nhiem_vu"):
                val = container.get(key)
                if isinstance(val, list) and val:
                    structured_sources.extend(val)

        for item in structured_sources:
            if not isinstance(item, dict):
                continue
            cq = (item.get("co_quan_chu_tri") or item.get("don_vi_chu_tri") or "").strip()
            nd = (
                item.get("noi_dung_cong_viec")
                or item.get("noi_dung_nhiem_vu")
                or item.get("nhiem_vu")
                or ""
            ).strip()
            if not cq or not nd:
                continue
            phoi_hop = item.get("co_quan_phoi_hop") or []
            if isinstance(phoi_hop, str):
                phoi_hop = [x.strip() for x in re.split(r"[,;]", phoi_hop) if x.strip()]
            extracted.append({
                "co_quan_chu_tri": cq,
                "co_quan_phoi_hop": phoi_hop,
                "noi_dung_nhiem_vu": nd,
                "deadline_raw": str(item.get("thoi_han") or item.get("deadline_date") or ""),
                "che_do_bao_cao": str(item.get("che_do_bao_cao") or item.get("san_pham") or ""),
            })

        # Ưu tiên 2: Bảng Markdown trong phu_luc (hoặc phần PHỤ LỤC trong noi_dung)
        if not extracted:
            phu_luc_lines = doc_payload.get("phu_luc")
            if isinstance(phu_luc_lines, str):
                phu_luc_lines = phu_luc_lines.splitlines()
            if isinstance(phu_luc_lines, list) and phu_luc_lines:
                extracted.extend(_extract_tasks_from_markdown_table(phu_luc_lines))

        if not extracted and isinstance(doc_payload.get("noi_dung"), list):
            extracted.extend(_extract_tasks_from_markdown_table(doc_payload["noi_dung"]))

        # Ưu tiên 3: Fallback regex nâng cao trên noi_dung
        if not extracted and isinstance(doc_payload.get("noi_dung"), list):
            agency_pattern = (
                r"(?:Giao\s+|[0-9]+\.\s*|\*{2})"
                r"\*{0,2}(Uỷ ban nhân dân xã|Ủy ban nhân dân xã|UBND xã|"
                r"Ban Xây dựng Đảng(?:\s*xã)?|"
                r"(?:Cơ quan\s+)?Uỷ ban Kiểm tra(?:\s*Đảng uỷ)?|UBKT(?:\s*Đảng uỷ)?|"
                r"(?:Cơ quan\s+)?(?:Uỷ ban\s+)?MTTQ(?:VN)?(?:\s*và các (?:đoàn thể|tổ chức chính trị - xã hội))?(?:\s*xã)?|"
                r"Văn phòng Đảng uỷ(?:\s*xã)?|"
                r"Đảng bộ Quân sự(?:\s*xã)?|Công an xã|"
                r"Các chi(?:,\s*đảng)? bộ trực thuộc(?:\s*Đảng uỷ)?)\*{0,2}\s*[:\-]\s*(.+)"
            )
            for line in doc_payload["noi_dung"]:
                if not isinstance(line, str):
                    continue
                m = re.search(agency_pattern, line, re.IGNORECASE)
                if m:
                    cq = re.sub(r"\*+", "", m.group(1)).strip()
                    nd = re.sub(r"\*+", "", m.group(2)).strip()
                    if cq and nd:
                        extracted.append({
                            "co_quan_chu_tri": cq,
                            "co_quan_phoi_hop": [],
                            "noi_dung_nhiem_vu": nd,
                            "deadline_raw": nd,
                            "che_do_bao_cao": "",
                        })

        count = 0
        seen_keys = set()
        for t in extracted:
            cq = t["co_quan_chu_tri"]
            nd = t["noi_dung_nhiem_vu"]
            cq_code = _map_agency_to_code(cq)
            dedup_key = f"{cq_code}::{_strip_accents(nd[:80])}"
            if dedup_key in seen_keys:
                continue
            seen_keys.add(dedup_key)

            deadline_iso = _parse_vietnamese_deadline(t.get("deadline_raw", "")) or _parse_vietnamese_deadline(nd)
            db_service.add_or_update_task({
                "so_hieu_vb": so_hieu,
                "co_quan_chu_tri": cq,
                "co_quan_chu_tri_code": cq_code,
                "co_quan_phoi_hop": t.get("co_quan_phoi_hop", []),
                "noi_dung_nhiem_vu": nd[:300],
                "deadline_date": deadline_iso,
                "deadline_type": "EXACT" if deadline_iso else "FLEXIBLE",
                "che_do_bao_cao": t.get("che_do_bao_cao", ""),
                "created_from_wf": wf,
            })
            count += 1
        return count
    except Exception as ex:
        logger.warning(f"Lỗi khi đồng bộ nhiệm vụ vào CSDL: {ex}")
        return 0


def _confirm(s: Dict[str, Any], include_bc_tham_dinh: bool = False) -> Dict[str, Any]:
    pending = s["pending"]
    if not pending:
        return _reply(s, "Hiện không có dự thảo nào đang chờ duyệt.")
    wf, data = pending["workflow"], pending["data"]
    source_text = pending.get("source_text", "")

    files = []
    if wf == "party_doc":
        fixed_data, _, _ = _apply_doc_linter(data, source_text=source_text, session=s, emit_telemetry=False)
        data = fixed_data or data
        path = export_party_document(data)
        doc_type_label = data.get("doc_type", "CV")
        files.append({
            "label": f"Văn bản dự thảo ({doc_type_label})",
            "name": Path(path).name,
            "url": _download_url(path),
        })
    elif wf == "wf4_tham_dinh":
        labels = {
            "bc_tham_dinh": "Báo cáo thẩm định (-BC/VPĐU)",
            "du_thao_chuan_hoa": "Dự thảo đã chuẩn hoá",
            "cv_lay_y_kien_btv": "Công văn góp ý BTV (-CV/ĐU)",
        }
        # Hậu kiểm lần cuối trước khi xuất Word
        for key in ("du_thao_hoan_chinh_payload", "cv_lay_y_kien_btv_payload", "bc_tham_dinh_payload"):
            if isinstance(data.get(key), dict):
                fixed, _, _ = _apply_doc_linter(data[key], source_text=source_text, session=s, emit_telemetry=False)
                data[key] = fixed

        source_docx = data.get("_source_docx_path")
        try:
            generated = generate_appraisal_documents(
                data,
                source_docx_path=source_docx,
                include_bc_tham_dinh=include_bc_tham_dinh,
            )
        except TypeError:
            generated = generate_appraisal_documents(data, source_docx_path=source_docx)
        for key, path in generated.items():
            if key == "bc_tham_dinh" and not include_bc_tham_dinh:
                continue
            files.append({"label": labels.get(key, key), "name": Path(path).name, "url": _download_url(path)})
    else:
        fixed_payload, _, _ = _apply_doc_linter(data["document_payload"], source_text=source_text, session=s, emit_telemetry=False)
        data["document_payload"] = fixed_payload or data["document_payload"]
        gen = {
            "wf1_tong_hop_bao_cao": generate_weekly_report_docx,
            "wf2_thong_bao_ket_luan": generate_meeting_conclusion_docx,
            "wf3_giao_viec": generate_dispatch_docx,
        }[wf]
        path = gen(data["document_payload"])
        files.append({"label": WORKFLOWS[wf], "name": Path(path).name, "url": _download_url(path)})

    synced_tasks = _sync_tasks_from_draft(wf, data)

    s["pending"] = None
    task_notice = f"\n\n📋 *Đã tự động cập nhật **{synced_tasks}** đầu việc vào Sổ Nhiệm vụ của Đảng uỷ.*" if synced_tasks > 0 else ""
    return _reply(
        s,
        f"📄 Đã xuất **{len(files)}** tệp văn bản dự thảo (.docx). "
        "Đồng chí tải về, rà soát lại trước khi trình ký."
        f"{task_notice}\n\n"
        "*Lưu ý: Đây là dự thảo tham mưu — việc ban hành, ký số do cán bộ trực tiếp thực hiện.*",
        files=files,
    )


# ==============================================================================
# RAG CONTEXT & AGENTIC MULTI-STEP TOOL-CALLING LOOP
# ==============================================================================

def _build_rag_context_messages(message: str, history: List[Dict[str, str]]) -> Tuple[List[Dict[str, str]], List[Dict[str, Any]], Optional[Dict[str, Any]]]:
    """
    Helper dùng chung cho cả luồng chat đồng bộ và luồng chat Stream:
    Định tuyến truy vấn (DIRECT_HIT / AGGREGATE / THEMATIC) kèm tự động fallback
    sang Hybrid RAG nếu DIRECT_HIT không tìm thấy đích danh.
    """
    from server.services.query_analyzer import analyze_query
    from server.services.rag_service import retrieve_direct_hit, retrieve_hybrid_context, check_and_get_aggregate_stats

    analysis = analyze_query(message, history=history)
    rag_msgs: List[Dict[str, str]] = []
    citations: List[Dict[str, Any]] = []
    stats_info: Optional[Dict[str, Any]] = None

    if analysis["type"] == "DIRECT_HIT":
        logger.info(f"RAG: Kích hoạt nhánh DIRECT_HIT cho thực thể: {analysis.get('primary_canonical')}")
        rag_res = retrieve_direct_hit(analysis["entities"])
        if rag_res.get("context_text"):
            rag_msgs.append({
                "role": "system",
                "content": f"Dữ liệu tra cứu thực chứng đích danh từ Kho văn bản Đảng uỷ & UBND xã:\n{rag_res['context_text']}"
            })
            citations = rag_res.get("citations", [])
        elif rag_res.get("not_found"):
            try:
                hyb_res = retrieve_hybrid_context(analysis["enriched_query"], max_slots=6)
                if hyb_res.get("context_text"):
                    rag_msgs.append({
                        "role": "system",
                        "content": f"Dữ liệu tra cứu thực chứng từ Kho văn bản Đảng uỷ & UBND xã:\n{hyb_res['context_text']}"
                    })
                    citations = hyb_res.get("citations", [])
                else:
                    nf_list = ", ".join(rag_res["not_found"])
                    rag_msgs.append({
                        "role": "system",
                        "content": f"[THÔNG BÁO TRA CỨU]: Cán bộ hỏi thông tin về văn bản '{nf_list}', nhưng Kho CSDL hiện CHƯA LƯU TRỮ văn bản này. Đồng chí hãy trả lời trung thực rằng hệ thống chưa có văn bản này trong kho và sẵn sàng nạp bổ sung nếu cán bộ cung cấp."
                    })
            except Exception as ex:
                logger.warning(f"Lỗi fallback Hybrid RAG sau DIRECT_HIT: {ex}")

    elif analysis["type"] == "AGGREGATE":
        logger.info("RAG: Kích hoạt nhánh AGGREGATE thống kê số lượng văn bản")
        try:
            stats_info = check_and_get_aggregate_stats(message)
            if stats_info and stats_info.get("stats_text"):
                rag_msgs.append({"role": "system", "content": stats_info["stats_text"]})
        except Exception as ex:
            logger.warning(f"Lỗi khi kiểm tra thống kê văn bản: {ex}")

    else:
        logger.info(f"RAG: Kích hoạt nhánh THEMATIC Hybrid RAG với query: '{analysis['enriched_query']}'")
        try:
            rag_res = retrieve_hybrid_context(analysis["enriched_query"], max_slots=6)
            if rag_res.get("context_text"):
                rag_msgs.append({
                    "role": "system",
                    "content": f"Dữ liệu tra cứu thực chứng từ Kho văn bản Đảng uỷ & UBND xã:\n{rag_res['context_text']}"
                })
                citations = rag_res.get("citations", [])
        except Exception as ex:
            logger.warning(f"Lỗi khi tra cứu Hybrid RAG: {ex}")

    return rag_msgs, citations, stats_info


_AGENTIC_TRIGGERS = {
    "tasks": re.compile(
        r"(sổ\s*nhiệm\s*vụ|nhiệm\s*vụ\s*(?:đã\s*giao|đang|chưa|quá\s*hạn|nào)|quá\s*hạn|trễ\s*hạn|đến\s*hạn|đầu\s*việc|việc\s*giao|tiến\s*độ\s*thực\s*hiện)",
        re.IGNORECASE,
    ),
    "cadres": re.compile(
        r"(danh\s*bạ|số\s*điện\s*thoại|sđt|ai\s*phụ\s*trách|cán\s*bộ\s*nào|chức\s*vụ\s*của|lãnh\s*đạo\s*(?:ubnd|ban|ubkt|mttq|văn\s*phòng)|trưởng\s*ban|chủ\s*nhiệm\s*ubkt|chánh\s*văn\s*phòng)",
        re.IGNORECASE,
    ),
    "indicators": re.compile(
        r"(chỉ\s*tiêu\s*(?:đại\s*hội|nhiệm\s*kỳ|kinh\s*tế|xây\s*dựng\s*đảng|xã\s*hội|quốc\s*phòng|chuyển\s*đổi\s*số|pháp\s*lệnh)|khâu\s*đột\s*phá|nghị\s*quyết\s*đại\s*hội)",
        re.IGNORECASE,
    ),
    "graph": re.compile(
        r"(thay\s*thế|hết\s*hiệu\s*lực|còn\s*hiệu\s*lực|đồ\s*thị|liên\s*kết\s*văn\s*bản|căn\s*cứ\s*văn\s*bản\s*nào|văn\s*bản\s*nào\s*triển\s*khai)",
        re.IGNORECASE,
    ),
    "multi": re.compile(
        r"(đối\s*chiếu|kiểm\s*tra\s*chéo|tổng\s*hợp\s*tình\s*hình|so\s*sánh.*với|thống\s*kê\s*kho)",
        re.IGNORECASE,
    ),
}


def _should_use_agentic_tools(message: str) -> bool:
    """
    Nhận diện câu hỏi tra cứu đa nguồn / CSDL nghiệp vụ (nhiệm vụ 5 Rõ, danh bạ, chỉ tiêu Đại hội,
    đồ thị hiệu lực văn bản, đối chiếu chéo) để kích hoạt Agentic Multi-Step Tool-Calling Loop.
    """
    if not message or len(message.strip()) < 6:
        return False
    hits = sum(1 for pat in _AGENTIC_TRIGGERS.values() if pat.search(message))
    return hits >= 1


def _deterministic_fallback_tools(message: str) -> List[Tuple[str, Dict[str, Any]]]:
    """Lựa chọn công cụ dự phòng xác định nếu bước lập kế hoạch AI gặp lỗi mạng/JSON."""
    calls: List[Tuple[str, Dict[str, Any]]] = []
    if _AGENTIC_TRIGGERS["tasks"].search(message):
        qua_han = bool(re.search(r"quá\s*hạn|trễ\s*hạn", message, re.IGNORECASE))
        cq = ""
        for kw, code in (("ubnd", "UBND"), ("xây dựng đảng", "BXDD"), ("ubkt", "UBKT"), ("kiểm tra", "UBKT"), ("mttq", "MTTQ"), ("văn phòng", "VPDU")):
            if kw in message.lower():
                cq = code
                break
        calls.append(("query_tasks_db", {"co_quan": cq, "qua_han_only": qua_han}))
    if _AGENTIC_TRIGGERS["cadres"].search(message):
        calls.append(("query_cadre_directory", {"keyword": ""}))
    if _AGENTIC_TRIGGERS["indicators"].search(message):
        linh_vuc = "chuyển đổi số" if re.search(r"chuyển\s*đổi\s*số|cđs|57", message, re.IGNORECASE) else ""
        calls.append(("query_indicators_db", {"linh_vuc": linh_vuc}))
    if _AGENTIC_TRIGGERS["graph"].search(message):
        m_sh = re.search(r"\b(\d+[-/][A-Za-zĐđ]+(?:/[A-Za-zĐđ]+)?)\b", message)
        if m_sh:
            calls.append(("lookup_document_and_graph", {"so_hieu": m_sh.group(1)}))
    if _AGENTIC_TRIGGERS["multi"].search(message) and not calls:
        calls.append(("get_rag_statistics", {}))
    return calls[:3]


async def _run_agentic_tool_loop(
    message: str,
    history: List[Dict[str, str]],
) -> Tuple[List[Dict[str, str]], List[Dict[str, Any]], List[str]]:
    """
    Vòng lặp Agentic Multi-Step Tool-Calling nhẹ (tối đa 3 vòng):
    - Hoạt động đồng nhất trên Gemini, DeepSeek Cloud và Local Ollama (qua JSON planner + agent_tools).
    - Thu thập dữ liệu thực chứng từ Sổ Nhiệm vụ, Danh bạ, Hệ chỉ tiêu, Đồ thị văn bản & Hybrid RAG.
    - Luôn có fallback an toàn để không bao giờ làm gián đoạn luồng Chat hoặc SSE Streaming.
    """
    from server.services import agent_tools

    if not _should_use_agentic_tools(message):
        return [], [], []

    tool_catalog = [
        {
            "name": item["function"]["name"],
            "description": item["function"]["description"],
            "parameters": item["function"]["parameters"]["properties"],
        }
        for item in agent_tools.TOOL_SCHEMAS
        if item["function"]["name"] != "lint_and_audit_draft"  # chỉ dùng nhóm tra cứu trong chế độ hỏi đáp
    ]

    planner_system = (
        "Bạn là Bộ điều phối công cụ tra cứu thực chứng (Agentic Tool Planner) cho Văn phòng Đảng uỷ xã Công Hải.\n"
        "Dựa trên câu hỏi của cán bộ và kết quả các công cụ đã chạy (nếu có), hãy quyết định cần gọi thêm công cụ nào để trả lời chính xác 100%.\n"
        f"DANH SÁCH CÔNG CỤ KHẢ DỤNG:\n{json.dumps(tool_catalog, ensure_ascii=False)}\n\n"
        "QUY TẮC:\n"
        "- Chỉ gọi những công cụ thực sự cần thiết (tối đa 2 công cụ mỗi vòng, tối đa 3 vòng).\n"
        "- Khi đã có đủ dữ liệu thực chứng để trả lời câu hỏi, trả về `{\"done\": true, \"tool_calls\": []}`.\n"
        "- Trả về ĐÚNG cú pháp JSON: {\"done\": false, \"tool_calls\": [{\"name\": \"...\", \"arguments\": {...}}]}"
    )

    executed_keys = set()
    observations: List[str] = []
    collected_citations: List[Dict[str, Any]] = []
    tools_used: List[str] = []

    recent_hist = "\n".join(
        f"- {h.get('role')}: {str(h.get('content', ''))[:200]}"
        for h in (history or [])[-4:]
    )

    for round_idx in range(1, MAX_AGENTIC_TOOL_ROUNDS + 1):
        obs_text = "\n\n".join(observations) if observations else "(Chưa gọi công cụ nào)"
        planner_msgs = [
            {"role": "system", "content": planner_system},
            {
                "role": "user",
                "content": (
                    f"Ngữ cảnh gần đây:\n{recent_hist or '(Mới)'}\n\n"
                    f"Câu hỏi hiện tại của cán bộ: {message}\n\n"
                    f"Vòng {round_idx}/{MAX_AGENTIC_TOOL_ROUNDS} — Dữ liệu đã thu thập:\n{obs_text}"
                ),
            },
        ]

        planned_calls: List[Tuple[str, Dict[str, Any]]] = []
        done_flag = False
        try:
            plan_res = await default_ai_client.call_chat_async(
                planner_msgs, temperature=0.0, max_tokens=450, json_mode=True
            )
            plan_data = plan_res.get("data") if isinstance(plan_res.get("data"), dict) else {}
            done_flag = bool(plan_data.get("done"))
            raw_calls = plan_data.get("tool_calls") or []
            if isinstance(raw_calls, list):
                for tc in raw_calls[:2]:
                    if isinstance(tc, dict) and tc.get("name"):
                        planned_calls.append((str(tc["name"]), tc.get("arguments") if isinstance(tc.get("arguments"), dict) else {}))
        except Exception as ex:
            logger.warning(f"Agentic planner lỗi ở vòng {round_idx}, dùng fallback xác định: {ex}")
            if round_idx == 1:
                planned_calls = _deterministic_fallback_tools(message)
            else:
                break

        if done_flag or not planned_calls:
            break

        ran_any = False
        for t_name, t_args in planned_calls:
            call_key = f"{t_name}::{json.dumps(t_args, sort_keys=True, ensure_ascii=False)}"
            if call_key in executed_keys:
                continue
            executed_keys.add(call_key)
            ran_any = True

            result = agent_tools.execute_tool(t_name, t_args)
            tools_used.append(t_name)
            formatted = agent_tools.format_tool_result_for_llm(result, max_chars=5500)
            observations.append(f"[KẾT QUẢ CÔNG CỤ `{t_name}` (vòng {round_idx})]:\n{formatted}")

            # Gom trích dẫn RAG nếu tool trả về
            if isinstance(result.get("citations"), list):
                collected_citations.extend(result["citations"])
            elif isinstance(result.get("documents"), list):
                for doc in result["documents"]:
                    if doc.get("so_hieu_vb"):
                        collected_citations.append({
                            "so_hieu": doc.get("so_hieu_vb", ""),
                            "trich_yeu": doc.get("trich_yeu", ""),
                            "tier": "ĐỒ THỊ VĂN BẢN",
                        })

        if not ran_any:
            break

    if not observations:
        return [], [], []

    tool_system_msg = {
        "role": "system",
        "content": (
            "=== DỮ LIỆU THỰC CHỨNG TỪ HỆ THỐNG CÔNG CỤ TRA CỨU ĐA NGUỒN (AGENTIC TOOLS) ===\n"
            "Hãy tổng hợp chính xác các dữ liệu dưới đây để trả lời đồng chí. "
            "Nếu có cảnh báo `BI_THAY_THE` hoặc nhiệm vụ `is_overdue: true`, cần nêu rõ.\n\n"
            + "\n\n".join(observations)
        ),
    }
    logger.info(f"Agentic Tool Loop hoàn tất: đã gọi {tools_used}")
    return [tool_system_msg], collected_citations, tools_used


async def _chat(s: Dict[str, Any], message: str) -> Dict[str, Any]:
    core_rules = get_core_rules()
    local_facts = get_local_knowledge_summary()
    identity_prompt = _build_cadre_identity_prompt(s.get("can_bo"))
    msgs = [{"role": "system", "content": f"{CHAT_SYSTEM_PROMPT}\n\n{core_rules}\n\n{local_facts}\n\n{identity_prompt}"}]

    # 1. Truy xuất RAG nền tảng
    rag_msgs, citations, _ = _build_rag_context_messages(message, s.get("history", []))
    msgs.extend(rag_msgs)

    mem_msg = _build_memory_context_message(message, can_bo=s.get("can_bo"))
    if mem_msg:
        msgs.append(mem_msg)

    # 2. Agentic Multi-Step Tool-Calling (tối đa 3 vòng) cho câu hỏi đa nguồn / CSDL nghiệp vụ
    tool_msgs, tool_citations, tools_used = await _run_agentic_tool_loop(message, s.get("history", []))
    if tool_msgs:
        msgs.extend(tool_msgs)
    if tool_citations:
        citations = list(citations or []) + tool_citations

    new_atts = [a for a in s["attachments"] if not a["used"]]
    if new_atts:
        att_text = "\n\n".join(f"=== TỆP: {a['name']} ===\n{a['text']}" for a in new_atts)[:MAX_CHAT_ATTACH_CHARS]
        msgs.append({"role": "system", "content": f"Cán bộ đã đính kèm các tệp sau, dùng để trả lời nếu liên quan:\n\n{att_text}"})
    summary_msg = _build_rolling_summary_message(s)
    if summary_msg:
        msgs.append(summary_msg)
    msgs.extend(s["history"][-10:])
    res = await default_ai_client.call_chat_async(msgs, temperature=0.3, max_tokens=2000, json_mode=False)

    reply_content = res.get("content", "").strip() or "Xin lỗi, tôi chưa có câu trả lời."
    web_sources = res.get("web_sources", []) or default_ai_client.get_last_web_sources()

    unique_citations = []
    if citations:
        seen_so_hieu = set()
        for c in citations:
            so = (c.get("so_hieu") or "").strip()
            if so and so not in seen_so_hieu:
                seen_so_hieu.add(so)
                unique_citations.append(c)

    disclaimer = "\n\n*Lưu ý: Cán bộ tham mưu chịu trách nhiệm toàn diện về tính chính xác và tính pháp lý của thông tin khi sử dụng thông tin từ AI.*"
    if disclaimer.strip() not in reply_content:
        reply_content += disclaimer

    return _reply(
        s,
        reply_content,
        rag_sources=unique_citations if unique_citations else [],
        web_sources=web_sources if web_sources else [],
        tools_used=tools_used,
    )


# ==============================================================================
# HÀM CÔNG KHAI (WEB SYNC / ZALO & WEB SSE STREAM)
# ==============================================================================

def _parse_approval_command(
    action: str,
    message: str,
    has_pending: bool,
) -> Tuple[bool, bool, bool]:
    """
    Nhận diện lệnh duyệt / duyệt kèm BC thẩm định / huỷ.
    Trả về tuple: (is_confirm, include_bc_tham_dinh, is_cancel)
    """
    clean_msg = re.sub(r"^\s*\[@[^\]]+\]\s*", "", message)
    clean_msg = re.sub(r"^\s*@Bot(?:\s+VPĐU(?:\s+Công\s+Hải)?)?\s*[:,\-]?\s*", "", clean_msg, flags=re.IGNORECASE)
    clean_msg = re.sub(r"^\s*@[^\s]+\s*", "", clean_msg).strip()
    core_msg = clean_msg.rstrip(".!?,;: ")

    if action == "confirm_with_bc":
        return True, True, False
    if has_pending and len(core_msg) < 60 and (CONFIRM_WITH_BC_RE.search(core_msg) or CONFIRM_WITH_BC_RE.search(message)):
        return True, True, False

    if action == "confirm" or (has_pending and len(core_msg) < 40 and (CONFIRM_RE.search(core_msg) or CONFIRM_RE.search(message))):
        return True, False, False

    if action == "cancel" or (has_pending and len(core_msg) < 40 and (CANCEL_RE.search(core_msg) or CANCEL_RE.search(message))):
        return False, False, True

    return False, False, False


async def handle_chat(
    session_id: Optional[str],
    message: str = "",
    action: str = "",
    token: Optional[str] = None,
    attachment_ids: Optional[List[str]] = None,
    can_bo: Optional[Dict[str, Any]] = None,
) -> Dict[str, Any]:
    session_id, s = get_session(session_id)
    message = (message or "").strip()
    action = (action or "").strip()

    if can_bo and isinstance(can_bo, dict):
        s["authenticated"] = True
        s["can_bo"] = can_bo

    if attachment_ids:
        att_id_set = set(attachment_ids)
        for a in s.get("attachments", []):
            if a.get("id") in att_id_set:
                a["used"] = False

    new_atts = [a for a in s["attachments"] if not a["used"]]
    start_time = time.time()

    if token and not s.get("can_bo"):
        try:
            from server.routers.auth import ACTIVE_TOKENS
            from server.services import db_service
            can_bo_info = None
            if token in ACTIVE_TOKENS:
                can_bo_info = ACTIVE_TOKENS[token]["can_bo"]
            else:
                db_s = db_service.get_auth_session(token)
                if db_s:
                    can_bo_info = {
                        "can_bo_id": db_s["can_bo_id"],
                        "ho_ten": db_s["ho_ten"],
                        "chuc_vu": db_s["chuc_vu"],
                        "co_quan": db_s["co_quan"],
                        "co_quan_code": db_s["co_quan_code"],
                        "so_dien_thoai": db_s.get("so_dien_thoai"),
                        "vai_tro": db_s.get("vai_tro", "can_bo"),
                    }
                    ACTIVE_TOKENS[token] = {"can_bo": can_bo_info, "created_at": time.time()}
            if can_bo_info:
                s["authenticated"] = True
                s["can_bo"] = can_bo_info
        except Exception as auth_ex:
            logger.warning(f"Lỗi nạp danh tính từ token: {auth_ex}")

    def done(result: Dict[str, Any]) -> Dict[str, Any]:
        result["session_id"] = session_id

        can_bo = s.get("can_bo")
        latency_ms = int((time.time() - start_time) * 1000)
        names = ", ".join(a["name"] for a in s["attachments"])
        reply_text = result.get("reply", "")

        if can_bo:
            ho_ten = can_bo.get("ho_ten", "Cán bộ")
            so_dien_thoai = can_bo.get("so_dien_thoai", "")
            co_quan = can_bo.get("co_quan", "Văn phòng Đảng uỷ")
            vai_tro = can_bo.get("vai_tro", "can_bo")
            can_bo_id = can_bo.get("can_bo_id")
        else:
            ho_ten = "Khách (Chưa đăng nhập)"
            so_dien_thoai = ""
            co_quan = "Truy cập Web"
            vai_tro = "khach"
            can_bo_id = None

        is_zalo_session = bool(session_id and str(session_id).startswith("zalo_"))
        if (message or reply_text or action) and not is_zalo_session:
            try:
                from server.services import db_service
                db_service.save_chat_log({
                    "session_id": session_id,
                    "channel": "web",
                    "can_bo_id": can_bo_id,
                    "so_dien_thoai": so_dien_thoai,
                    "ho_ten": ho_ten,
                    "co_quan": co_quan,
                    "vai_tro": vai_tro,
                    "message_text": message or (f"Thao tác: {action}" if action else "(Gửi tệp đính kèm)"),
                    "attachment_names": names,
                    "bot_reply": reply_text,
                    "model_used": getattr(default_ai_client, "model", "gemini-3.5-flash-lite"),
                    "latency_ms": latency_ms,
                    "rag_sources": json.dumps(result.get("rag_sources", []), ensure_ascii=False) if result.get("rag_sources") else "",
                })
                rag_list = result.get("rag_sources", [])
                rag_summary = ", ".join(f"{c.get('so_hieu')} ({c.get('tier')})" for c in rag_list) if rag_list else "Không dùng RAG"
                logger.info(
                    f"[CHAT_AUDIT] Session: {session_id} | Cán bộ: {ho_ten} ({vai_tro}) | Kênh: web | {latency_ms}ms\n"
                    f"  • CÂU HỎI: {message[:120]}\n"
                    f"  • RAG NẠP: {rag_summary}\n"
                    f"  • TRẢ LỜI: {reply_text[:150]}..."
                )
            except Exception as log_ex:
                logger.warning(f"Lỗi lưu nhật ký chat: {log_ex}")

        _sync_session_to_db(session_id, s)
        return result

    # 0. Xử lý lệnh xoá lịch sử / làm mới phiên làm việc
    is_clear_action = action in ("clear_history", "reset", "clear")
    is_clear_cmd = bool(re.search(
        r"^\s*(?:/clear|/reset|xoá\s*lịch\s*sử|xóa\s*lịch\s*sử|xoá\s*tin\s*nhắn|xóa\s*tin\s*nhắn|xoá\s*cuộc\s*trò\s*chuyện|xóa\s*cuộc\s*trò\s*chuyện|xoá\s*hội\s*thoại|xóa\s*hội\s*thoại|làm\s*mới|bắt\s*đầu\s*lại)\s*$",
        message,
        re.IGNORECASE,
    ))

    if is_clear_action or is_clear_cmd:
        clear_session_history(session_id, delete_logs_in_db=True)
        reply = (
            "🧹 **ĐÃ XOÁ TOÀN BỘ LỊCH SỬ HỘI THOẠI & LÀM MỚI PHIÊN**\n\n"
            "Toàn bộ ngữ cảnh trao đổi và các tệp đính kèm trước đó đã được dọn sạch hoàn toàn.\n\n"
            "👉 Đồng chí có thể bắt đầu phiên làm việc mới hoặc nhập yêu cầu tham mưu tiếp theo."
        )
        return {"session_id": session_id, "reply": reply, "actions": [], "files": [], "preview": []}

    if message or new_atts:
        names = ", ".join(a["name"] for a in new_atts)
        s["history"].append({"role": "user", "content": (message or "(gửi tệp)") + (f"\n[Đính kèm: {names}]" if names else "")})

    # Chốt chặn độ MẬT cho tin nhắn chat trực tiếp (Secret Gatekeeper)
    if message:
        try:
            from scripts.doc_reader import check_secret_document
            is_sec, sec_warn = check_secret_document(message)
            if is_sec:
                return done(_reply(s, f"🔒 {sec_warn}"))
        except Exception:
            pass

    try:
        # 1. Nút bấm / lệnh duyệt - duyệt kèm BC thẩm định - huỷ
        is_confirm, include_bc, is_cancel = _parse_approval_command(action, message, bool(s.get("pending")))
        if is_confirm:
            return done(_confirm(s, include_bc_tham_dinh=include_bc))
        if is_cancel:
            s["pending"] = None
            return done(_reply(s, "Đã huỷ dự thảo. Đồng chí cần tôi làm việc gì tiếp theo?"))

        if not default_ai_client.is_configured():
            return done(_reply(s, "⚠️ Chưa cấu hình API Key (**GEMINI_API_KEY** hoặc **DEEPSEEK_API_KEY**) trong tệp `.env`. Đồng chí điền key rồi khởi động lại hệ thống."))

        # 2. Nút chạy nghiệp vụ trực tiếp (run:wfX)
        if action.startswith("run:") and action[4:] in WORKFLOWS:
            return done(await _run_workflow(s, action[4:], message, {}))

        # 3. Chỉ gửi tệp, không gõ lệnh
        if not message:
            if not new_atts:
                return done(_reply(s, "Đồng chí cần tôi giúp việc gì?"))
            if s.get("awaiting"):
                return done(await _run_workflow(s, s["awaiting"], "", {}))
            files_desc = "\n".join(f"- **{a['name']}** — nhận diện: {a['category_label']}" for a in new_atts)
            suggested = new_atts[0]["suggested_workflow"]
            actions = [{"id": f"run:{suggested}", "label": f"▶ {WORKFLOWS[suggested]}", "style": "primary"}] if suggested in WORKFLOWS else []
            actions += [{"id": f"run:{k}", "label": v, "style": "ghost"} for k, v in WORKFLOWS.items() if k != suggested]
            return done(_reply(s, f"Tôi đã nhận tệp:\n{files_desc}\n\nĐồng chí muốn tôi thực hiện nghiệp vụ nào?", actions=actions))

        # 4. Phân loại câu lệnh
        cls = await _classify(message, new_atts, bool(s["pending"]))
        intent = cls["intent"]
        if intent == "tro_chuyen" and s.get("awaiting") and new_atts:
            intent = s["awaiting"]
        logger.info(f"[chat] intent={intent} | message={message[:80]}")

        if intent == "chinh_sua":
            return done(await _revise(s, message))
        if intent == "soan_thao":
            return done(await _draft_party_document(s, message, new_atts))
        if intent in WORKFLOWS:
            return done(await _run_workflow(s, intent, message, cls))
        return done(await _chat(s, message))

    except Exception as ex:
        logger.exception("Lỗi xử lý tin nhắn")
        advice = (
            "Đồng chí thử gửi lại lệnh hoặc chuyển sang mô hình Qwen 2.5 (3B) / DeepSeek-R1 để thử lại."
            if default_ai_client.is_local()
            else "Đồng chí thử gửi lại lệnh. Nếu lỗi lặp lại, kiểm tra kết nối mạng hoặc khoá API."
        )
        result = _reply(s, f"❌ Có lỗi khi xử lý: {ex}\n\n{advice}")
        if s["pending"]:
            result["actions"] = _approval_actions(False, wf=s["pending"].get("workflow", ""))
        return done(result)


async def handle_chat_stream(
    session_id: Optional[str],
    message: str,
    action: str = "",
    token: Optional[str] = None,
    attachment_ids: Optional[List[str]] = None,
) -> AsyncGenerator[str, None]:
    """
    Xử lý hội thoại dạng Streaming SSE (Server-Sent Events) dành cho Web Frontend.
    Hỗ trợ đầy đủ Agentic Multi-Step Tool-Calling, kiểm định doc_linter và luồng duyệt WF4 (`confirm_with_bc`).
    """
    session_id, s = get_session(session_id)
    message = (message or "").strip()
    action = (action or "").strip()

    if attachment_ids:
        att_id_set = set(attachment_ids)
        for a in s.get("attachments", []):
            if a.get("id") in att_id_set:
                a["used"] = False

    new_atts = [a for a in s["attachments"] if not a["used"]]
    start_time = time.time()

    if token and not s.get("can_bo"):
        try:
            from server.routers.auth import ACTIVE_TOKENS
            from server.services import db_service
            can_bo_info = None
            if token in ACTIVE_TOKENS:
                can_bo_info = ACTIVE_TOKENS[token]["can_bo"]
            else:
                db_s = db_service.get_auth_session(token)
                if db_s:
                    can_bo_info = {
                        "can_bo_id": db_s["can_bo_id"],
                        "ho_ten": db_s["ho_ten"],
                        "chuc_vu": db_s["chuc_vu"],
                        "co_quan": db_s["co_quan"],
                        "co_quan_code": db_s["co_quan_code"],
                        "so_dien_thoai": db_s.get("so_dien_thoai"),
                        "vai_tro": db_s.get("vai_tro", "can_bo"),
                    }
                    ACTIVE_TOKENS[token] = {"can_bo": can_bo_info, "created_at": time.time()}
            if can_bo_info:
                s["authenticated"] = True
                s["can_bo"] = can_bo_info
        except Exception as auth_ex:
            logger.warning(f"Lỗi nạp danh tính từ token (stream): {auth_ex}")

    yield f"event: meta\ndata: {json.dumps({'session_id': session_id, 'status': 'start'}, ensure_ascii=False)}\n\n"

    def _finalize_and_log(result: Dict[str, Any]) -> Dict[str, Any]:
        result["session_id"] = session_id
        can_bo = s.get("can_bo")
        latency_ms = int((time.time() - start_time) * 1000)
        names = ", ".join(a["name"] for a in s["attachments"])
        reply_text = result.get("reply", "")

        if can_bo:
            ho_ten = can_bo.get("ho_ten", "Cán bộ")
            so_dien_thoai = can_bo.get("so_dien_thoai", "")
            co_quan = can_bo.get("co_quan", "Văn phòng Đảng uỷ")
            vai_tro = can_bo.get("vai_tro", "can_bo")
            can_bo_id = can_bo.get("can_bo_id")
        else:
            ho_ten = "Khách (Chưa đăng nhập)"
            so_dien_thoai = ""
            co_quan = "Truy cập Web"
            vai_tro = "khach"
            can_bo_id = None

        is_zalo_session = bool(session_id and str(session_id).startswith("zalo_"))
        if (message or reply_text or action) and not is_zalo_session:
            try:
                from server.services import db_service
                db_service.save_chat_log({
                    "session_id": session_id,
                    "channel": "web",
                    "can_bo_id": can_bo_id,
                    "so_dien_thoai": so_dien_thoai,
                    "ho_ten": ho_ten,
                    "co_quan": co_quan,
                    "vai_tro": vai_tro,
                    "message_text": message or (f"Thao tác: {action}" if action else "(Gửi tệp đính kèm)"),
                    "attachment_names": names,
                    "bot_reply": reply_text,
                    "model_used": getattr(default_ai_client, "model", "gemini-3.5-flash-lite"),
                    "latency_ms": latency_ms,
                    "rag_sources": json.dumps(result.get("rag_sources", []), ensure_ascii=False) if result.get("rag_sources") else "",
                })
            except Exception as log_ex:
                logger.warning(f"Lỗi lưu nhật ký chat stream: {log_ex}")

        _sync_session_to_db(session_id, s)
        return result

    # 0. Lệnh xoá lịch sử
    is_clear_action = action in ("clear_history", "reset", "clear")
    is_clear_cmd = bool(re.search(
        r"^\s*(?:/clear|/reset|xoá\s*lịch\s*sử|xóa\s*lịch\s*sử|xoá\s*tin\s*nhắn|xóa\s*tin\s*nhắn|xoá\s*cuộc\s*trò\s*chuyện|xóa\s*cuộc\s*trò\s*chuyện|xoá\s*hội\s*thoại|xóa\s*hội\s*thoại|làm\s*mới|bắt\s*đầu\s*lại)\s*$",
        message,
        re.IGNORECASE,
    ))
    if is_clear_action or is_clear_cmd:
        clear_session_history(session_id, delete_logs_in_db=True)
        reply = (
            "🧹 **ĐÃ XOÁ TOÀN BỘ LỊCH SỬ HỘI THOẠI & LÀM MỚI PHIÊN**\n\n"
            "Toàn bộ ngữ cảnh trao đổi và các tệp đính kèm trước đó đã được dọn sạch hoàn toàn.\n\n"
            "👉 Đồng chí có thể bắt đầu phiên làm việc mới hoặc nhập yêu cầu tham mưu tiếp theo."
        )
        yield f"event: token\ndata: {json.dumps({'chunk': reply}, ensure_ascii=False)}\n\n"
        res = {"session_id": session_id, "reply": reply, "actions": [], "files": [], "preview": []}
        _finalize_and_log(res)
        yield f"event: done\ndata: {json.dumps(res, ensure_ascii=False)}\n\n"
        return

    if message or new_atts:
        names = ", ".join(a["name"] for a in new_atts)
        s["history"].append({"role": "user", "content": (message or "(gửi tệp)") + (f"\n[Đính kèm: {names}]" if names else "")})

    # Chốt chặn độ MẬT cho tin nhắn chat stream (Secret Gatekeeper)
    if message:
        try:
            from scripts.doc_reader import check_secret_document
            is_sec, sec_warn = check_secret_document(message)
            if is_sec:
                sec_msg = f"🔒 {sec_warn}"
                res = _finalize_and_log(_reply(s, sec_msg))
                yield f"event: token\ndata: {json.dumps({'chunk': sec_msg}, ensure_ascii=False)}\n\n"
                yield f"event: done\ndata: {json.dumps(res, ensure_ascii=False)}\n\n"
                return
        except Exception:
            pass

    try:
        is_confirm, include_bc, is_cancel = _parse_approval_command(action, message, bool(s.get("pending")))
        if is_confirm:
            res = _finalize_and_log(_confirm(s, include_bc_tham_dinh=include_bc))
            yield f"event: token\ndata: {json.dumps({'chunk': res.get('reply', '')}, ensure_ascii=False)}\n\n"
            yield f"event: done\ndata: {json.dumps(res, ensure_ascii=False)}\n\n"
            return

        if is_cancel:
            s["pending"] = None
            res = _finalize_and_log(_reply(s, "Đã huỷ dự thảo. Đồng chí cần tôi làm việc gì tiếp theo?"))
            yield f"event: token\ndata: {json.dumps({'chunk': res.get('reply', '')}, ensure_ascii=False)}\n\n"
            yield f"event: done\ndata: {json.dumps(res, ensure_ascii=False)}\n\n"
            return

        if not default_ai_client.is_configured():
            msg_warn = "⚠️ Chưa cấu hình API Key (**GEMINI_API_KEY** hoặc **DEEPSEEK_API_KEY**) trong tệp `.env`. Đồng chí điền key rồi khởi động lại hệ thống."
            res = _finalize_and_log(_reply(s, msg_warn))
            yield f"event: token\ndata: {json.dumps({'chunk': msg_warn}, ensure_ascii=False)}\n\n"
            yield f"event: done\ndata: {json.dumps(res, ensure_ascii=False)}\n\n"
            return

        if action.startswith("run:") and action[4:] in WORKFLOWS:
            res = _finalize_and_log(await _run_workflow(s, action[4:], message, {}))
            yield f"event: token\ndata: {json.dumps({'chunk': res.get('reply', '')}, ensure_ascii=False)}\n\n"
            yield f"event: done\ndata: {json.dumps(res, ensure_ascii=False)}\n\n"
            return

        if not message:
            if not new_atts:
                res = _finalize_and_log(_reply(s, "Đồng chí cần tôi giúp việc gì?"))
                yield f"event: token\ndata: {json.dumps({'chunk': res.get('reply', '')}, ensure_ascii=False)}\n\n"
                yield f"event: done\ndata: {json.dumps(res, ensure_ascii=False)}\n\n"
                return
            if s.get("awaiting"):
                res = _finalize_and_log(await _run_workflow(s, s["awaiting"], "", {}))
                yield f"event: token\ndata: {json.dumps({'chunk': res.get('reply', '')}, ensure_ascii=False)}\n\n"
                yield f"event: done\ndata: {json.dumps(res, ensure_ascii=False)}\n\n"
                return
            files_desc = "\n".join(f"- **{a['name']}** — nhận diện: {a['category_label']}" for a in new_atts)
            suggested = new_atts[0]["suggested_workflow"]
            actions = [{"id": f"run:{suggested}", "label": f"▶ {WORKFLOWS[suggested]}", "style": "primary"}] if suggested in WORKFLOWS else []
            actions += [{"id": f"run:{k}", "label": v, "style": "ghost"} for k, v in WORKFLOWS.items() if k != suggested]
            res = _finalize_and_log(_reply(s, f"Tôi đã nhận tệp:\n{files_desc}\n\nĐồng chí muốn tôi thực hiện nghiệp vụ nào?", actions=actions))
            yield f"event: token\ndata: {json.dumps({'chunk': res.get('reply', '')}, ensure_ascii=False)}\n\n"
            yield f"event: done\ndata: {json.dumps(res, ensure_ascii=False)}\n\n"
            return

        # Phân loại ý định
        cls = await _classify(message, new_atts, bool(s["pending"]))
        intent = cls["intent"]
        if intent == "tro_chuyen" and s.get("awaiting") and new_atts:
            intent = s["awaiting"]
        logger.info(f"[chat-stream] intent={intent} | message={message[:80]}")

        # LUỒNG STREAMING TRỰC TIẾP CHO Ý ĐỊNH TRÒ CHUYỆN & TRA CỨU ĐA NGUỒN
        if intent == "tro_chuyen":
            core_rules = get_core_rules()
            local_facts = get_local_knowledge_summary()
            identity_prompt = _build_cadre_identity_prompt(s.get("can_bo"))
            msgs = [{"role": "system", "content": f"{CHAT_SYSTEM_PROMPT}\n\n{core_rules}\n\n{local_facts}\n\n{identity_prompt}"}]

            rag_msgs, citations, _ = _build_rag_context_messages(message, s.get("history", []))
            msgs.extend(rag_msgs)

            mem_msg = _build_memory_context_message(message, can_bo=s.get("can_bo"))
            if mem_msg:
                msgs.append(mem_msg)

            # Kích hoạt Agentic Multi-Step Tool-Calling (tối đa 3 vòng) nếu câu hỏi cần dữ liệu đa nguồn
            tool_msgs, tool_citations, tools_used = await _run_agentic_tool_loop(message, s.get("history", []))
            if tool_msgs:
                msgs.extend(tool_msgs)
            if tool_citations:
                citations = list(citations or []) + tool_citations

            if new_atts:
                att_text = "\n\n".join(f"=== TỆP: {a['name']} ===\n{a['text']}" for a in new_atts)[:MAX_CHAT_ATTACH_CHARS]
                msgs.append({"role": "system", "content": f"Cán bộ đã đính kèm các tệp sau, dùng để trả lời nếu liên quan:\n\n{att_text}"})
            summary_msg = _build_rolling_summary_message(s)
            if summary_msg:
                msgs.append(summary_msg)
            msgs.extend(s["history"][-10:])

            unique_citations = []
            if citations:
                seen_so_hieu = set()
                for c in citations:
                    so = (c.get("so_hieu") or "").strip()
                    if so and so not in seen_so_hieu:
                        seen_so_hieu.add(so)
                        unique_citations.append(c)

            if unique_citations or tools_used:
                meta_payload: Dict[str, Any] = {"session_id": session_id}
                if unique_citations:
                    meta_payload["rag_sources"] = unique_citations
                if tools_used:
                    meta_payload["tools_used"] = tools_used
                yield f"event: meta\ndata: {json.dumps(meta_payload, ensure_ascii=False)}\n\n"

            chunks = []
            async for chunk in default_ai_client.stream_chat_async(msgs, temperature=0.3, max_tokens=2000):
                chunks.append(chunk)
                yield f"event: token\ndata: {json.dumps({'chunk': chunk}, ensure_ascii=False)}\n\n"

            web_sources = default_ai_client.get_last_web_sources()

            full_reply = "".join(chunks).strip() or "Xin lỗi, tôi chưa có câu trả lời."
            disclaimer = "\n\n*Lưu ý: Cán bộ tham mưu chịu trách nhiệm toàn diện về tính chính xác và tính pháp lý của thông tin khi sử dụng thông tin từ AI.*"
            if disclaimer.strip() not in full_reply:
                full_reply += disclaimer
                yield f"event: token\ndata: {json.dumps({'chunk': disclaimer}, ensure_ascii=False)}\n\n"

            res = _reply(
                s,
                full_reply,
                rag_sources=unique_citations if unique_citations else [],
                web_sources=web_sources if web_sources else [],
                tools_used=tools_used,
            )
            _finalize_and_log(res)
            yield f"event: done\ndata: {json.dumps(res, ensure_ascii=False)}\n\n"
            return

        # VỚI CÁC Ý ĐỊNH SOẠN THẢO / CHỈNH SỬA / WORKFLOWS
        if intent == "chinh_sua":
            res = _finalize_and_log(await _revise(s, message))
        elif intent == "soan_thao":
            res = _finalize_and_log(await _draft_party_document(s, message, new_atts))
        elif intent in WORKFLOWS:
            res = _finalize_and_log(await _run_workflow(s, intent, message, cls))
        else:
            res = _finalize_and_log(await _chat(s, message))

        yield f"event: token\ndata: {json.dumps({'chunk': res.get('reply', '')}, ensure_ascii=False)}\n\n"
        yield f"event: done\ndata: {json.dumps(res, ensure_ascii=False)}\n\n"

    except Exception as ex:
        logger.exception("Lỗi xử lý tin nhắn stream")
        advice = (
            "Đồng chí thử gửi lại lệnh hoặc chuyển sang mô hình Qwen 2.5 (3B) / DeepSeek-R1 để thử lại."
            if default_ai_client.is_local()
            else "Đồng chí thử gửi lại lệnh. Nếu lỗi lặp lại, kiểm tra kết nối mạng hoặc khoá API."
        )
        err_msg = f"❌ Có lỗi khi xử lý: {ex}\n\n{advice}"
        res = _finalize_and_log(_reply(s, err_msg))
        if s["pending"]:
            res["actions"] = _approval_actions(False, wf=s["pending"].get("workflow", ""))
        yield f"event: token\ndata: {json.dumps({'chunk': err_msg}, ensure_ascii=False)}\n\n"
        yield f"event: done\ndata: {json.dumps(res, ensure_ascii=False)}\n\n"
