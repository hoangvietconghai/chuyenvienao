# -*- coding: utf-8 -*-
"""
server/services/intake_analyzer.py
==================================
Bộ não Phân tích Phản hồi Đa phương tiện & Cảm biến Con người cho 06 Cơ quan:
- Phân loại 7 tình huống thực tế của cán bộ:
  1. SECRET_BLOCKED: Phát hiện dấu hiệu tài liệu MẬT -> chặn ngay tại cửa ngõ.
  2. HUMAN_HANDOFF: Phát hiện tâm lý căng thẳng/bức xúc/nhạy cảm -> Circuit Breaker chuyển người thật.
  3. SIDE_QUESTION: Hỏi ngang chuyện khác -> không làm bẩn slot chiến dịch, chuyển sang chat_engine/RAG.
  4. NO_INCIDENT: Báo "không phát sinh" -> đánh dấu hoàn thành gọn, ngừng nhắc.
  5. DELEGATION_UPDATE: Báo đi công tác/uỷ quyền người khác -> báo Admin duyệt & tạo nháp chào người thay.
  6. PROMISE_TIME: Xin lùi giờ / hẹn giờ gửi -> tự tách mốc thời gian hẹn nhắc lại.
  7. SUBMISSION: Nộp văn bản/file/ghi âm/ảnh -> đối chiếu Bảng kiểm (Rubric) riêng từng cơ quan,
     giữ nguyên dữ liệu cũ (chống Slot Overwriting), tạo nháp hỏi bổ sung vào Outbox nếu thiếu số liệu.
"""

from __future__ import annotations

import json
import os
import re
from datetime import datetime, timedelta
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

from server.logger import get_logger
from server.services import db_service, harness_service

logger = get_logger("intake_analyzer")

# Cảm biến tâm lý căng thẳng / nhạy cảm -> kích hoạt Circuit Breaker chuyển người thật ngay
_FRUSTRATION_PATTERNS = [
    re.compile(r"\b(?:giục\s+mãi|nhắc\s+mãi|phiền\s+quá|làm\s+phiền|bực\s+mình|khó\s+chịu|quá\s+đáng)\b", re.IGNORECASE),
    re.compile(r"\b(?:không\s+làm\s+nữa|không\s+gửi\s+nữa|tự\s+đi\s+mà\s+làm|đừng\s+nhắn\s+nữa|ngừng\s+nhắn)\b", re.IGNORECASE),
    re.compile(r"\b(?:gọi\s+trực\s+tiếp\s+cho\s+lãnh\s+đạo|nói\s+chuyện\s+với\s+anh\s+việt|gặp\s+trực\s+tiếp\s+chánh\s+văn\s+phòng)\b", re.IGNORECASE),
]

# Phát hiện câu hỏi ngang không liên quan nộp báo cáo (tránh Slot Pollution)
_SIDE_QUESTION_PATTERNS = [
    re.compile(r"\b(?:mấy\s+giờ\s+họp|lịch\s+họp|khi\s+nào\s+họp|số\s+hiệu\s+(?:văn\s+bản|kế\s+hoạch|nghị\s+quyết|công\s+văn))\b", re.IGNORECASE),
    re.compile(r"\b(?:tra\s+cứu|tìm\s+giúp|cho\s+(?:anh|chị|em|mình)\s+xin\s+(?:file|mẫu|văn\s+bản|số\s+hiệu))\b", re.IGNORECASE),
    re.compile(r"^(?:soạn|thẩm\s+định|tóm\s+tắt|kiểm\s+tra\s+thể\s+thức)\b", re.IGNORECASE),
]

# Báo không phát sinh
_NO_INCIDENT_PATTERNS = [
    re.compile(r"\b(?:không\s+(?:có\s+gì\s+|có\s+vụ\s+việc\s+|có\s+)?phát\s+sinh|chưa\s+có\s+phát\s+sinh|ko\s+phát\s+sinh|k\s+phát\s+sinh)\b", re.IGNORECASE),
    re.compile(r"^\s*(?:ổn\s+định|bình\s+thường)[,\.\s]*(?:không\s+phát\s+sinh|không\s+có\s+gì\s+mới)?\s*$", re.IGNORECASE),
]

# Báo đổi người phụ trách / đi công tác / uỷ quyền
_DELEGATION_PATTERNS = [
    re.compile(r"\b(?:đi\s+công\s+tác|đi\s+học|nghỉ\s+phép|bị\s+ốm|bận\s+đi\s+tỉnh)\b.*\b(?:hỏi|liên\s+hệ|giao\s+cho|nhờ|làm\s+thay)\b", re.IGNORECASE),
    re.compile(r"\b(?:việc\s+này|tuần\s+này|đợt\s+này).{0,40}\b(?:giao\s+cho|chuyển\s+cho|làm\s+thay|phụ\s+trách\s+thay)\b", re.IGNORECASE),
]

# Hẹn giờ / xin lùi hạn
_PROMISE_TIME_PATTERNS = [
    re.compile(r"\b(?:(\d{1,2})\s*(?:h|g|giờ)(?:\s*(\d{1,2}))?)\b", re.IGNORECASE),
    re.compile(r"\b(?:đang\s+họp|chút\s+nữa|lát\s+nữa|chiều\s+nay|tối\s+nay|sáng\s+mai|chiều\s+mai|lùi\s+(?:hạn|giờ))\b", re.IGNORECASE),
]


def _contains_secret(text: str) -> bool:
    if not text:
        return False
    try:
        from scripts.doc_reader import check_secret_document
        is_sec, _ = check_secret_document(text)
        if is_sec:
            return True
    except Exception:
        pass
    for pat in harness_service._SECRET_PATTERNS:
        if pat.search(text):
            return True
    return False


def parse_promised_datetime(text: str, now_dt: Optional[datetime] = None) -> str:
    """Trích xuất mốc thời gian hẹn gửi từ câu nói tự nhiên tiếng Việt (VD: '16h anh gửi', 'sáng mai 9h')."""
    dt = now_dt or datetime.now()
    low = (text or "").lower()
    target_date = dt.date()
    if "ngày mai" in low or "sáng mai" in low or "chiều mai" in low or "mai " in low:
        target_date = target_date + timedelta(days=1)

    m = re.search(r"\b(\d{1,2})\s*(?:h|g|giờ)(?:\s*(\d{1,2}))?\b", low)
    if m:
        hour = int(m.group(1))
        minute = int(m.group(2)) if m.group(2) else 0
        if ("chiều" in low or "tối" in low) and 1 <= hour <= 7:
            hour += 12
        hour = max(0, min(23, hour))
        minute = max(0, min(59, minute))
        return datetime(target_date.year, target_date.month, target_date.day, hour, minute).strftime("%Y-%m-%d %H:%M")

    if "sáng mai" in low:
        return datetime(target_date.year, target_date.month, target_date.day, 8, 30).strftime("%Y-%m-%d %H:%M")
    if "chiều nay" in low or "chiều mai" in low:
        return datetime(target_date.year, target_date.month, target_date.day, 15, 0).strftime("%Y-%m-%d %H:%M")
    if "chút nữa" in low or "lát nữa" in low:
        return (dt + timedelta(hours=1)).strftime("%Y-%m-%d %H:%M")
    return (dt + timedelta(hours=2)).strftime("%Y-%m-%d %H:%M")


def check_rubric_completeness(co_quan_code: str, combined_text: str) -> Tuple[List[str], List[str]]:
    """
    Đối chiếu nội dung đã thu thập với Bảng kiểm đầu vào (Rubric) riêng của từng cơ quan.
    Trả về `(covered_labels, missing_labels)`.
    """
    code = (co_quan_code or "").strip().upper()
    agency = harness_service.AGENCY_CATALOG.get(code)
    if not agency:
        return [], []

    low = (combined_text or "").lower()
    covered: List[str] = []
    missing: List[str] = []
    for item in agency.get("rubric", []):
        kws = item.get("keywords", [])
        if any(kw in low for kw in kws):
            covered.append(item["label"])
        else:
            missing.append(item["label"])
    return covered, missing


def transcribe_audio_with_gemini(audio_path: str) -> Tuple[bool, str]:
    """
    Chuyển tin nhắn thoại (Voice Note Zalo .m4a/.mp3/.ogg/.wav) sang văn bản tiếng Việt
    bằng Gemini Multimodal API (hỗ trợ tốt tiếng địa phương và thuật ngữ hành chính).
    """
    if not audio_path or not os.path.exists(audio_path):
        return False, ""
    try:
        from google import genai
        from google.genai import types
        from server.config import GEMINI_API_KEY

        if not GEMINI_API_KEY:
            return False, ""

        ext = Path(audio_path).suffix.lower()
        mime_map = {
            ".m4a": "audio/mp4",
            ".mp3": "audio/mpeg",
            ".ogg": "audio/ogg",
            ".wav": "audio/wav",
            ".aac": "audio/aac",
            ".webm": "audio/webm",
        }
        mime = mime_map.get(ext, "audio/mpeg")
        audio_bytes = Path(audio_path).read_bytes()
        client = genai.Client(api_key=GEMINI_API_KEY)
        resp = client.models.generate_content(
            model="gemini-2.5-flash",
            contents=[
                types.Part.from_bytes(data=audio_bytes, mime_type=mime),
                (
                    "Hãy nghe đoạn ghi âm tiếng Việt của cán bộ xã Công Hải và chép lại trung thực "
                    "thành văn bản sạch (giữ nguyên mọi số liệu, tên riêng, ngày giờ; không tự bịa thêm)."
                ),
            ],
        )
        txt = (getattr(resp, "text", "") or "").strip()
        return bool(txt), txt
    except Exception as ex:
        logger.warning(f"Lỗi chuyển đổi ghi âm Voice-to-Text: {ex}")
        return False, ""


def extract_delegate_hint(text: str, co_quan_code: str) -> Tuple[str, Optional[Dict[str, Any]]]:
    """Trích xuất tên người được uỷ quyền từ câu nói tự nhiên và dò tìm trong danh bạ cơ quan."""
    m = re.search(
        r"(?:hỏi|liên\s+hệ|giao\s+cho|nhờ|chuyển\s+cho)\s+(?:đồng\s+chí|đ/c|anh|chị|em|cô|chú)?\s*([A-ZĐÀ-Ỹ][a-zà-ỹđ]+(?:\s+[A-ZĐÀ-Ỹ][a-zà-ỹđ]+){0,3})",
        text or "",
    )
    hint_name = m.group(1).strip() if m else ""
    matched_cb = None
    if hint_name:
        for cb in db_service.get_all_can_bo(only_active=True):
            if hint_name.lower() in (cb.get("ho_ten") or "").lower():
                matched_cb = cb
                break
    return hint_name, matched_cb


def analyze_inbound_reply(
    target: Dict[str, Any],
    raw_text: str = "",
    attachment_path: Optional[str] = None,
    attachment_name: Optional[str] = None,
    extracted_file_text: Optional[str] = None,
    source_channel: str = "zalo",
    now_dt: Optional[datetime] = None,
) -> Dict[str, Any]:
    """
    Xử lý phản hồi đến từ đầu mối 1 trong 06 cơ quan đang có chiến dịch mở.
    Luôn bảo toàn nguyên vẹn dữ liệu đã thu trước đó (chống Slot Overwriting) và
    đẩy mọi tin hỏi bổ sung/nhắc lại vào Hàng đợi Duyệt Outbox (`PENDING_APPROVAL`).
    """
    dt = now_dt or datetime.now()
    now_iso = dt.strftime("%Y-%m-%d %H:%M:%S")
    campaign_id = target["campaign_id"]
    target_id = target["target_id"]
    co_quan_code = target["co_quan_code"]
    can_bo_id = target["can_bo_id"]
    campaign = db_service.get_collection_campaign(campaign_id) or {}
    cadre_ctx = db_service.get_can_bo_with_context(can_bo_id) or {"can_bo_id": can_bo_id, "ho_ten": "Đồng chí"}
    salutation = cadre_ctx.get("xung_ho_uu_tien") or f"đồng chí {cadre_ctx.get('ho_ten', '')}".strip()

    text = (raw_text or "").strip()
    file_text = (extracted_file_text or "").strip()
    combined_input = "\n".join(x for x in (text, file_text) if x).strip()

    # 1. CHỐT CHẶN BẢO MẬT (SECRET GATEKEEPER) — ưu tiên tuyệt đối số 1
    if _contains_secret(combined_input):
        db_service.update_collection_target(
            target_id,
            trang_thai="HUMAN_HANDOFF",
            ly_do_ghi_nhan="Phát hiện dấu hiệu nội dung MẬT — đã chặn tự động và chuyển đồng chí Phó Chánh Văn phòng.",
            last_inbound_at=now_iso,
        )
        harness_service.notify_admin_zalo(
            f"🔒 **[CẢNH BÁO ĐỘ MẬT — {co_quan_code}]**\n"
            f"Đầu mối **{cadre_ctx.get('ho_ten')}** vừa gửi nội dung có dấu hiệu MẬT qua {source_channel} "
            f"(chiến dịch: {campaign.get('ten_chien_dich', campaign_id)}).\n"
            f"Hệ thống đã **từ chối lưu trữ** và khoá luồng tự động. Kính báo đồng chí trực tiếp trao đổi."
        )
        return {
            "intercepted": True,
            "intent": "SECRET_BLOCKED",
            "reply_to_sender": (
                f"🔒 {salutation} ơi, nội dung vừa gửi có dấu hiệu thuộc phạm vi **tài liệu Mật**. "
                "Theo quy định bảo mật, hệ thống tự động không lưu trữ hay xử lý trên kênh trực tuyến này. "
                "Kính đề nghị đồng chí trao đổi trực tiếp với Văn phòng Đảng uỷ ạ."
            ),
        }

    # 2. CẢM BIẾN TÂM LÝ & NHẠY CẢM (CIRCUIT BREAKER — HUMAN HANDOFF)
    if text and not file_text and any(p.search(text) for p in _FRUSTRATION_PATTERNS):
        db_service.update_collection_target(
            target_id,
            trang_thai="HUMAN_HANDOFF",
            ly_do_ghi_nhan=f"Circuit Breaker kích hoạt do phản hồi nhạy cảm ({now_iso}): {text[:200]}",
            last_inbound_at=now_iso,
        )
        harness_service.notify_admin_zalo(
            f"🚨 **[CẦN NGƯỜI THẬT XỬ LÝ — {co_quan_code}]**\n"
            f"Đầu mối **{cadre_ctx.get('ho_ten')}** vừa nhắn phản hồi có dấu hiệu căng thẳng/nhạy cảm:\n"
            f"\"{text[:300]}\"\n\n"
            f"Hệ thống đã **dừng toàn bộ nhắc việc tự động** cho đầu mối này để đồng chí trực tiếp trao đổi khéo léo."
        )
        return {
            "intercepted": True,
            "intent": "HUMAN_HANDOFF",
            "reply_to_sender": (
                f"Dạ em xin lỗi đã làm phiền {salutation} ạ. Em xin phép dừng nhắn tự động và "
                "chuyển ngay nội dung này để đồng chí Phó Chánh Văn phòng trực tiếp trao đổi với đồng chí nhé."
            ),
        }

    # 3. CÂU HỎI CHEN NGANG (SIDE_QUESTION) — không đụng vào slot chiến dịch!
    if text and not attachment_path and not file_text and len(text) < 180:
        if any(p.search(text) for p in _SIDE_QUESTION_PATTERNS) and not any(
            k in text.lower() for k in ("báo cáo", "nộp", "phát sinh", "gửi lại", "lùi giờ")
        ):
            return {
                "intercepted": False,
                "intent": "SIDE_QUESTION",
                "reply_to_sender": "",
            }

    # 4. BÁO KHÔNG PHÁT SINH (NO_INCIDENT)
    if text and not attachment_path and not file_text and any(p.search(text) for p in _NO_INCIDENT_PATTERNS):
        db_service.update_collection_target(
            target_id,
            trang_thai="KHONG_PHAT_SINH",
            ly_do_ghi_nhan=f"Xác nhận không phát sinh qua {source_channel}: {text[:180]}",
            missing_items_json="[]",
            last_inbound_at=now_iso,
        )
        return {
            "intercepted": True,
            "intent": "NO_INCIDENT",
            "reply_to_sender": (
                f"Dạ em đã ghi nhận **{target.get('co_quan_name', co_quan_code)}** không có nội dung phát sinh "
                f"cho đợt **{campaign.get('ten_chien_dich', '')}** ạ. Cảm ơn {salutation} rất nhiều!"
            ),
        }

    # 5. BÁO ĐỔI NGƯỜI PHỤ TRÁCH / UỶ QUYỀN ĐỘT XUẤT (DELEGATION_UPDATE)
    if text and not attachment_path and not file_text and any(p.search(text) for p in _DELEGATION_PATTERNS):
        hint_name, matched_cb = extract_delegate_hint(text, co_quan_code)
        note = f"Báo vắng/uỷ quyền ({now_iso}): {text[:220]}"
        if hint_name:
            note += f" | Gợi ý người thay: {hint_name}"
        db_service.update_collection_target(
            target_id,
            ly_do_ghi_nhan=note,
            last_inbound_at=now_iso,
        )
        # Nếu tìm thấy người thay trong danh bạ -> tạo sẵn tin nháp chào & hỏi vào Outbox (CHỜ DUYỆT)
        outbox_msg = None
        if matched_cb:
            draft = harness_service.draft_agency_request_message(
                campaign=campaign,
                co_quan_code=co_quan_code,
                cadre_ctx=db_service.get_can_bo_with_context(matched_cb["can_bo_id"]) or matched_cb,
                magic_token=target.get("magic_token") or "",
                msg_type="INITIAL_ASK",
                custom_note=f"(Được {salutation} giới thiệu phối hợp thay trong đợt này)",
            )
            idem = harness_service._make_idempotency_key(campaign_id, co_quan_code, "DELEGATE_ASK", matched_cb["can_bo_id"])
            _, outbox_msg = db_service.enqueue_outbound_message({
                "idempotency_key": idem,
                "campaign_id": campaign_id,
                "target_id": target_id,
                "co_quan_code": co_quan_code,
                "can_bo_id": matched_cb["can_bo_id"],
                "recipient_name": matched_cb["ho_ten"],
                "zalo_chat_id": matched_cb.get("zalo_chat_id") or "",
                "msg_type": "INITIAL_ASK",
                "draft_text": draft,
                "status": "PENDING_APPROVAL",
                "expires_at": (dt + timedelta(hours=36)).strftime("%Y-%m-%d %H:%M:%S"),
            })
        harness_service.notify_admin_zalo(
            f"🔄 **[ĐỔI ĐẦU MỐI PHỤ TRÁCH — {co_quan_code}]**\n"
            f"**{cadre_ctx.get('ho_ten')}** báo: \"{text[:220]}\"\n"
            + (
                f"Đã tìm thấy **{matched_cb['ho_ten']}** trong danh bạ và xếp 1 tin nháp vào Hàng đợi Duyệt (#{outbox_msg['msg_id']})."
                if outbox_msg
                else "Chưa có thông tin người thay thế trong danh bạ — đồng chí cập nhật đầu mối giúp hệ thống nhé."
            )
        )
        return {
            "intercepted": True,
            "intent": "DELEGATION_UPDATE",
            "delegate_hint": hint_name,
            "outbox_msg": outbox_msg,
            "reply_to_sender": (
                f"Dạ em đã ghi nhận thông tin chuyển đầu mối của {salutation} và báo cáo Văn phòng Đảng uỷ cập nhật rồi ạ. "
                f"Chúc {salutation} công tác/nghỉ ngơi thuận lợi!"
            ),
        }

    # 6. XIN LÙI GIỜ / HẸN GIỜ GỬI (PROMISE_TIME)
    if text and not attachment_path and not file_text and len(text) < 220 and any(p.search(text) for p in _PROMISE_TIME_PATTERNS):
        promised = parse_promised_datetime(text, now_dt=dt)
        db_service.update_collection_target(
            target_id,
            trang_thai="DA_HEN_GIO",
            hen_nhac_lai_luc=promised,
            ly_do_ghi_nhan=f"Hẹn gửi lúc {promised}: {text[:180]}",
            last_inbound_at=now_iso,
        )
        return {
            "intercepted": True,
            "intent": "PROMISE_TIME",
            "promised_time": promised,
            "reply_to_sender": (
                f"Dạ em đã ghi nhận {salutation} hẹn gửi vào lúc **{promised}** ạ. "
                "Tới giờ nếu chưa thấy tệp, Văn phòng sẽ nhắn nhắc nhẹ lại sau ạ!"
            ),
        }

    # 7. NỘP THÔNG TIN / BÁO CÁO (SUBMISSION — chữ, tệp Word/PDF/Excel, ảnh OCR hoặc ghi âm)
    if combined_input or attachment_path:
        prev_text = (target.get("collected_text") or "").strip()
        stamp = f"[{source_channel.upper()} {dt.strftime('%d/%m %H:%M')}]"
        addition = combined_input if combined_input else f"(Đính kèm tệp: {attachment_name or Path(attachment_path).name})"
        merged_text = (prev_text + "\n\n" + f"{stamp}\n{addition}").strip() if prev_text else f"{stamp}\n{addition}"

        try:
            files_list = json.loads(target.get("collected_files_json") or "[]")
        except Exception:
            files_list = []
        if attachment_path:
            files_list.append({
                "name": attachment_name or Path(attachment_path).name,
                "path": str(attachment_path),
                "received_at": now_iso,
                "channel": source_channel,
            })

        covered, missing = check_rubric_completeness(co_quan_code, merged_text)
        # Chốt định lượng: UBND cần phủ ít nhất 50% rubric (hoặc 0 mục thiếu); các CQ khác phủ >= 1 mục hoặc gửi tệp đầy đủ
        is_ubnd = co_quan_code.upper() == "UBND"
        needs_followup = bool(missing) and (
            (is_ubnd and len(missing) >= 2)
            or (not is_ubnd and len(covered) == 0 and len(merged_text) < 160 and not attachment_path)
        )

        new_status = "DA_NOP_THIEU" if needs_followup else "HOAN_THANH"
        db_service.update_collection_target(
            target_id,
            trang_thai=new_status,
            collected_text=merged_text,
            collected_files_json=json.dumps(files_list, ensure_ascii=False),
            missing_items_json=json.dumps(missing if needs_followup else [], ensure_ascii=False),
            hen_nhac_lai_luc="",
            last_inbound_at=now_iso,
        )

        outbox_followup = None
        if needs_followup:
            followup_draft = harness_service.draft_agency_request_message(
                campaign=campaign,
                co_quan_code=co_quan_code,
                cadre_ctx=cadre_ctx,
                magic_token=target.get("magic_token") or "",
                msg_type="MISSING_INFO",
                missing_items=missing,
            )
            ev = harness_service.evaluate_outbound_message(followup_draft, co_quan_code=co_quan_code, cadre_ctx=cadre_ctx, now_dt=dt)
            idem = harness_service._make_idempotency_key(campaign_id, co_quan_code, "MISSING_INFO", str(len(merged_text)))
            _, outbox_followup = db_service.enqueue_outbound_message({
                "idempotency_key": idem,
                "campaign_id": campaign_id,
                "target_id": target_id,
                "co_quan_code": co_quan_code,
                "can_bo_id": can_bo_id,
                "recipient_name": cadre_ctx.get("ho_ten", ""),
                "zalo_chat_id": cadre_ctx.get("zalo_chat_id") or "",
                "msg_type": "MISSING_INFO",
                "draft_text": followup_draft,
                "evaluator_flags": ev["flags"],
                "status": "PENDING_APPROVAL",
                "expires_at": (dt + timedelta(hours=24)).strftime("%Y-%m-%d %H:%M:%S"),
            })
            harness_service.notify_admin_zalo(
                f"📥 **[{co_quan_code} ĐÃ NỘP — CÒN THIẾU {len(missing)} MỤC]**\n"
                f"• Đầu mối: **{cadre_ctx.get('ho_ten')}** ({source_channel})\n"
                f"• Mục còn thiếu: {', '.join(missing[:3])}\n"
                f"👉 Đã tạo sẵn bản nháp hỏi bổ sung **#{outbox_followup['msg_id']}** trong Hàng đợi Duyệt (`/duyet_tin`)."
            )
        else:
            # Cập nhật lại trạng thái chiến dịch xem đã đủ chốt chặn chưa
            board = harness_service.get_campaign_progress_board(campaign_id)
            ready_note = (
                "\n✅ **Chiến dịch đã đạt đủ chốt chặn bắt buộc — sẵn sàng tổng hợp dự thảo!**"
                if board.get("summary", {}).get("ready_to_synthesize")
                else ""
            )
            harness_service.notify_admin_zalo(
                f"✅ **[{co_quan_code} ĐÃ HOÀN THÀNH NỘP BÁO CÁO]**\n"
                f"• Đầu mối: **{cadre_ctx.get('ho_ten')}** ({source_channel})\n"
                f"• Tiến độ chung: {board.get('summary', {}).get('completed', 0)}/{board.get('summary', {}).get('total', 6)} cơ quan."
                + ready_note
            )

        receipt = (
            f"✅ Dạ Văn phòng Đảng uỷ đã tiếp nhận đầy đủ thông tin từ **{target.get('co_quan_name', co_quan_code)}** "
            f"cho đợt **{campaign.get('ten_chien_dich', '')}**. Cảm ơn {salutation} rất nhiều!"
            if not needs_followup
            else (
                f"📥 Dạ Văn phòng Đảng uỷ đã tiếp nhận thông tin từ **{target.get('co_quan_name', co_quan_code)}**. "
                f"Văn phòng sẽ kiểm tra nhanh số liệu và phản hồi lại nếu cần bổ sung thêm ý nhỏ ạ. Cảm ơn {salutation}!"
            )
        )
        return {
            "intercepted": True,
            "intent": "SUBMISSION",
            "status": new_status,
            "covered_items": covered,
            "missing_items": missing if needs_followup else [],
            "outbox_followup": outbox_followup,
            "reply_to_sender": receipt,
        }

    return {"intercepted": False, "intent": "UNKNOWN", "reply_to_sender": ""}
