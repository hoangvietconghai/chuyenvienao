# -*- coding: utf-8 -*-
"""
server/services/harness_service.py
==================================
Lõi Agent Harness Tất định cho Chuyên viên ảo Văn phòng Đảng uỷ xã Công Hải.
Tập trung bám sát đúng 06 đầu mối cơ quan chuyên môn / lực lượng cấp xã:
  UBND, BXDD, UBKT, MTTQ, CAX, QSX.

Nguyên lý thiết kế (Harness Engineering 2025-2026):
1. Deterministic Gating over LLM Autonomy: SQLite + Python kiểm soát trạng thái,
   chốt chặn bắt buộc (UBND xã), hạn chót, giờ không làm phiền (DND) và idempotency.
2. Persistent Outbox Approval Gate (HITL): Mặc định `STRICT_ALL` — 100% tin nhắn đi
   đều phải được Quản trị viên duyệt/sửa/huỷ trước khi gửi qua Zalo Bot.
3. Dynamic Human-Factor Resolution: Tự động rẽ sang người dự phòng / uỷ quyền nếu đầu mối
   chính đang đi công tác / nghỉ phép; tuyệt đối tôn trọng vai vế & cảm xúc công vụ.
4. Message Evaluator 5 chốt: Chặn tài liệu MẬT, chặn rò rỉ chéo cơ quan, chặn giọng văn
   gay gắt/ra lệnh, kiểm tra khung giờ DND và minh bạch danh tính Trợ lý AI VPĐU.
5. Trace-Driven Gold Diff: Mọi lần Admin sửa dự thảo tin nhắn trước khi duyệt đều được
   lưu làm mẫu học phong cách giao tiếp công vụ cho từng cơ quan.
"""

from __future__ import annotations

import hashlib
import json
import os
import re
import secrets
from datetime import datetime, timedelta
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

from server.config import (
    ADMIN_ZALO_IDS,
    BASE_DIR,
    GDRIVE_URGENT_FOLDER_ID,
    HARNESS_APPROVAL_MODE,
    HARNESS_DND_END_HOUR,
    HARNESS_DND_START_HOUR,
    HARNESS_LUNCH_END_MIN,
    HARNESS_LUNCH_START_MIN,
    SERVER_DOMAIN,
    SIX_AGENCY_CODES,
)
from server.logger import get_logger
from server.services import db_service, zalo_api

logger = get_logger("harness_service")

# Danh mục chuẩn 06 đầu mối cơ quan & Bảng kiểm đầu vào (Intake Rubric)
AGENCY_CATALOG: Dict[str, Dict[str, Any]] = {
    "UBND": {
        "name": "Uỷ ban nhân dân xã",
        "mandatory_for_reports": True,
        "rubric": [
            {"key": "ktxh", "label": "Tình hình phát triển KT-XH, sản xuất nông - lâm - ngư nghiệp", "keywords": ["kinh tế", "sản xuất", "nông nghiệp", "thương mại", "du lịch", "chăn nuôi"]},
            {"key": "ngan_sach", "label": "Thu - chi ngân sách, giải ngân vốn đầu tư công", "keywords": ["ngân sách", "thu ngân sách", "giải ngân", "đầu tư công", "tỷ đồng", "triệu đồng"]},
            {"key": "dat_dai", "label": "Quản lý đất đai, GPMB, xây dựng, môi trường", "keywords": ["đất đai", "gpmb", "giải phóng mặt bằng", "xây dựng", "quy hoạch", "môi trường"]},
            {"key": "an_sinh_hcc", "label": "An sinh xã hội, cải cách hành chính, chuyển đổi số", "keywords": ["an sinh", "hộ nghèo", "hành chính công", "chuyển đổi số", "dịch vụ công", "hồ sơ"]},
        ],
    },
    "BXDD": {
        "name": "Ban Xây dựng Đảng",
        "mandatory_for_reports": False,
        "rubric": [
            {"key": "to_chuc_dv", "label": "Công tác tổ chức, phát triển đảng viên, sinh hoạt chi bộ", "keywords": ["đảng viên", "chi bộ", "kết nạp", "tổ chức", "cán bộ", "quy hoạch"]},
            {"key": "tuyen_giao", "label": "Công tác tuyên giáo, học tập nghị quyết, bảo vệ chính trị nội bộ", "keywords": ["tuyên truyền", "tuyên giáo", "nghị quyết", "dư luận", "chính trị nội bộ"]},
        ],
    },
    "UBKT": {
        "name": "Uỷ ban Kiểm tra Đảng uỷ",
        "mandatory_for_reports": False,
        "rubric": [
            {"key": "kiem_tra_gs", "label": "Tiến độ kiểm tra, giám sát theo chương trình", "keywords": ["kiểm tra", "giám sát", "đoàn kiểm tra", "chương trình"]},
            {"key": "don_thu_kl", "label": "Giải quyết đơn thư, thi hành kỷ luật Đảng", "keywords": ["đơn thư", "tố cáo", "khiếu nại", "kỷ luật", "không phát sinh"]},
        ],
    },
    "MTTQ": {
        "name": "Cơ quan UBMTTQVN xã",
        "mandatory_for_reports": False,
        "rubric": [
            {"key": "dan_van_mt", "label": "Công tác Mặt trận, đoàn thể, dân vận (theo KH 117-KH/ĐU)", "keywords": ["mặt trận", "đoàn thể", "dân vận", "hội", "tuyên truyền", "vận động"]},
            {"key": "an_sinh_gs", "label": "An sinh xã hội, nhà Đại đoàn kết, giám sát phản biện", "keywords": ["đại đoàn kết", "an sinh", "giám sát", "phản biện", "dư luận nhân dân"]},
        ],
    },
    "CAX": {
        "name": "Công an xã",
        "mandatory_for_reports": False,
        "rubric": [
            {"key": "antt", "label": "Tình hình ANTT, tin báo tội phạm, ma tuý, ATGT, PCCC", "keywords": ["an ninh", "trật tự", "tội phạm", "tin báo", "ma tuý", "pccc", "giao thông", "ổn định"]},
            {"key": "de_an_06", "label": "Thực hiện Đề án 06, định danh điện tử, cư trú", "keywords": ["đề án 06", "vneid", "cư trú", "định danh", "dân cư"]},
        ],
    },
    "QSX": {
        "name": "Ban Chỉ huy Quân sự xã",
        "mandatory_for_reports": False,
        "rubric": [
            {"key": "sscd", "label": "Công tác trực SSCĐ, quốc phòng địa phương, dân quân tự vệ", "keywords": ["trực", "sscđ", "sẵn sàng chiến đấu", "dân quân", "quốc phòng", "huấn luyện", "ổn định"]},
            {"key": "tuyen_quan", "label": "Công tác tuyển quân, nghĩa vụ quân sự, chính sách hậu phương", "keywords": ["tuyển quân", "nghĩa vụ quân sự", "khám tuyển", "thanh niên", "hậu phương"]},
        ],
    },
}

# Các mẫu giọng điệu bị cấm trong tin nhắn giao tiếp công vụ (Message Evaluator)
_HARSH_TONE_PATTERNS = [
    re.compile(r"\b(?:bị\s+phê\s+bình|sẽ\s+phê\s+bình|phê\s+bình\s+đồng\s+chí|khiển\s+trách|sẽ\s+kỷ\s+luật|yêu\s+cầu\s+nghiêm\s+khắc|chịu\s+trách\s+nhiệm\s+trước\s+bí\s+thư)\b", re.IGNORECASE),
    re.compile(r"\b(?:sao\s+chưa\s+nộp|trễ\s+hẹn\s+mãi|báo\s+cáo\s+lên\s+bí\s+thư\s+phê\s+bình|tại\s+sao\s+không)\b", re.IGNORECASE),
]

_SECRET_PATTERNS = [
    re.compile(r"(?:^|\n|\s)(?:TUYỆT\s+MẬT|TỐI\s+MẬT)(?:\s|:|$)", re.IGNORECASE),
    re.compile(r"(?:^|\n)\s*(?:ĐỘ\s+MẬT\s*[:\-]\s*\S+|MẬT)\s*(?:$|\n)", re.IGNORECASE),
    re.compile(r"(?:password|mật\s*khẩu|otp|api[_\s]?key)\s*[:=]\s*\S+", re.IGNORECASE),
    re.compile(r"AIza[0-9A-Za-z\-_]{25,}|sk-[A-Za-z0-9]{25,}"),
]


def _make_idempotency_key(*parts: str) -> str:
    raw = "::".join(str(p or "").strip() for p in parts)
    return hashlib.sha256(raw.encode("utf-8")).hexdigest()[:32]


def is_within_dnd_window(now_dt: Optional[datetime] = None, dnd_json: str = "") -> Tuple[bool, str]:
    """Kiểm tra khung giờ tránh làm phiền (nghỉ trưa 11:30–13:30, tối 18:00–07:00, Chủ nhật)."""
    dt = now_dt or datetime.now()
    cfg = {}
    if dnd_json:
        try:
            cfg = json.loads(dnd_json) if isinstance(dnd_json, str) else dict(dnd_json)
        except Exception:
            cfg = {}

    if cfg.get("sunday", True) and dt.weekday() == 6:
        return True, "Chủ nhật (ngoài giờ làm việc)"

    mins = dt.hour * 60 + dt.minute
    if HARNESS_LUNCH_START_MIN <= mins < HARNESS_LUNCH_END_MIN:
        return True, "Giờ nghỉ trưa (11:30–13:30)"
    if dt.hour >= HARNESS_DND_START_HOUR or dt.hour < HARNESS_DND_END_HOUR:
        return True, f"Ngoài giờ hành chính ({HARNESS_DND_START_HOUR}:00–{HARNESS_DND_END_HOUR:02d}:00)"
    return False, ""


def resolve_active_contact(co_quan_code: str, now_dt: Optional[datetime] = None) -> Tuple[Optional[Dict[str, Any]], List[str]]:
    """
    Giải quyết đầu mối đang trực tiếp phụ trách cho 1 trong 06 cơ quan (chuỗi PRIMARY -> BACKUP -> HEAD).
    Nếu đầu mối chính đang đi công tác / nghỉ phép (còn hạn `vang_mat_den`), tự chuyển sang người uỷ quyền
    hoặc người dự phòng cùng cơ quan và gắn cờ cảnh báo minh bạch để Admin duyệt.
    """
    code = (co_quan_code or "").strip().upper()
    notes: List[str] = []
    liaisons = db_service.get_agency_liaisons(code)
    if not liaisons:
        return None, [f"Chưa có đầu mối nào trong danh bạ cho cơ quan {code}."]

    today_str = (now_dt or datetime.now()).strftime("%Y-%m-%d")
    primary = liaisons[0]
    status = (primary.get("trang_thai_hien_dien") or "BINH_THUONG").upper()
    away_until = (primary.get("vang_mat_den") or "").strip()
    is_away = status in ("CONG_TAC", "NGHI_PHEP", "OM") and (not away_until or away_until >= today_str)

    if not is_away:
        return primary, notes

    notes.append(
        f"Đầu mối chính {primary['ho_ten']} đang {status}"
        + (f" đến {away_until}" if away_until else "")
    )
    delegate_id = (primary.get("nguoi_thay_the_id") or "").strip()
    if delegate_id:
        delegate = db_service.get_can_bo_with_context(delegate_id)
        if delegate and delegate.get("is_active"):
            notes.append(f"Đã tự động chuyển sang người được uỷ quyền: {delegate['ho_ten']}.")
            return delegate, notes

    # Dự phòng: tìm BACKUP hoặc thành viên khác trong cùng cơ quan không vắng mặt
    for candidate in liaisons[1:]:
        c_st = (candidate.get("trang_thai_hien_dien") or "BINH_THUONG").upper()
        c_until = (candidate.get("vang_mat_den") or "").strip()
        c_away = c_st in ("CONG_TAC", "NGHI_PHEP", "OM") and (not c_until or c_until >= today_str)
        if not c_away:
            notes.append(f"Đã tự động chuyển sang đầu mối dự phòng: {candidate['ho_ten']} ({candidate['vai_tro_dau_moi']}).")
            return candidate, notes

    notes.append("Chưa có người dự phòng khả dụng — vẫn giữ đầu mối chính và chờ đồng chí Việt quyết định.")
    return primary, notes


def evaluate_outbound_message(
    text: str,
    co_quan_code: str = "",
    cadre_ctx: Optional[Dict[str, Any]] = None,
    now_dt: Optional[datetime] = None,
) -> Dict[str, Any]:
    """
    Message Evaluator Middleware (5 chốt kiểm định trước khi trình duyệt / gửi tin):
    1. Chặn tuyệt đối dấu hiệu tài liệu MẬT / mật khẩu / API key (BLOCK).
    2. Chặn giọng điệu gay gắt / khiển trách / vượt cấp (BLOCK).
    3. Kiểm tra khung giờ DND (WARN — vẫn cho duyệt nếu Admin xác nhận việc khẩn).
    4. Kiểm tra minh bạch danh tính Trợ lý VPĐU (WARN).
    5. Kiểm tra trạng thái liên kết Zalo của người nhận (WARN — nhắc chuyển gửi thủ công nếu chưa link).
    """
    flags: List[Dict[str, str]] = []
    blocked = False
    clean_text = text or ""

    # Chốt 1: Bảo mật & Bí mật Nhà nước
    for pat in _SECRET_PATTERNS:
        if pat.search(clean_text):
            blocked = True
            flags.append({"level": "BLOCK", "code": "SECRET_OR_CREDENTIAL", "msg": "Phát hiện dấu hiệu MẬT hoặc thông tin nhạy cảm/mật khẩu!"})
            break

    # Chốt 2: Giọng văn ngoại giao công vụ
    for pat in _HARSH_TONE_PATTERNS:
        if pat.search(clean_text):
            blocked = True
            flags.append({"level": "BLOCK", "code": "HARSH_TONE", "msg": "Giọng văn có dấu hiệu gay gắt/khiển trách — cần viết mềm mỏng, tôn trọng."})
            break

    # Chốt 3: Khung giờ tránh làm phiền
    dnd_json = (cadre_ctx or {}).get("gio_tranh_lam_phien_json", "")
    in_dnd, dnd_reason = is_within_dnd_window(now_dt=now_dt, dnd_json=dnd_json)
    if in_dnd:
        flags.append({"level": "WARN", "code": "DND_WINDOW", "msg": f"Đang trong khung giờ hạn chế làm phiền: {dnd_reason}."})

    # Chốt 4: Minh bạch danh tính
    low = clean_text.lower()
    if not any(m in low for m in ("văn phòng đảng uỷ", "vpđu", "trợ lý", "chuyên viên ảo")):
        flags.append({"level": "WARN", "code": "MISSING_IDENTITY", "msg": "Nên ghi rõ danh tính Trợ lý Văn phòng Đảng uỷ xã Công Hải."})

    # Chốt 5: Khả năng gửi Zalo trực tiếp
    if cadre_ctx is not None:
        if not (cadre_ctx.get("zalo_chat_id") or "").strip():
            flags.append({
                "level": "WARN",
                "code": "NO_ZALO_LINK",
                "msg": f"Đầu mối {cadre_ctx.get('ho_ten', '')} chưa liên kết Zalo Bot — sau khi duyệt có thể copy gửi tay kèm Magic Link.",
            })

    return {"ok": not blocked, "blocked": blocked, "flags": flags}


def build_magic_link_url(magic_token: str) -> str:
    domain = (SERVER_DOMAIN or "http://45.119.82.227").rstrip("/")
    return f"{domain}/nop/{magic_token}"


def draft_agency_request_message(
    campaign: Dict[str, Any],
    co_quan_code: str,
    cadre_ctx: Dict[str, Any],
    magic_token: str,
    msg_type: str = "INITIAL_ASK",
    missing_items: Optional[List[str]] = None,
    custom_note: str = "",
) -> str:
    """Soạn lời nhắn Zalo chuẩn ngoại giao công vụ, cá nhân hoá theo xưng hô & bảng kiểm cơ quan."""
    code = co_quan_code.upper()
    agency_info = AGENCY_CATALOG.get(code, {"name": cadre_ctx.get("co_quan", code), "rubric": []})
    salutation = (cadre_ctx.get("xung_ho_uu_tien") or "").strip() or f"đồng chí {cadre_ctx.get('ho_ten', '')}".strip()
    giong_van = (cadre_ctx.get("giong_van") or "THAN_THIEN").upper()
    ten_cd = campaign.get("ten_chien_dich", "tổng hợp thông tin")
    han_chot = campaign.get("han_chot") or "theo tiến độ"
    magic_url = build_magic_link_url(magic_token)

    greet = f"Kính gửi {salutation}," if giong_van == "TRANG_TRONG" else f"Chào {salutation},"

    if msg_type == "MISSING_INFO" and missing_items:
        bullets = "\n".join(f"- {item}" for item in missing_items[:4])
        return (
            f"{greet}\n\n"
            f"Trợ lý Văn phòng Đảng uỷ xã Công Hải đã nhận được thông tin/báo cáo của **{agency_info['name']}** "
            f"cho nội dung **{ten_cd}**. Cảm ơn {salutation} rất nhiều!\n\n"
            f"Để báo cáo tổng hợp được đầy đủ số liệu hơn, nhờ {salutation} bổ sung giúp 1–2 ý ngắn sau:\n"
            f"{bullets}\n\n"
            f"👉 {salutation} có thể nhắn trực tiếp tại đây (chữ/ghi âm) hoặc tải bổ sung tại: {magic_url}\n"
            f"*(Lưu ý: Không gửi nội dung thuộc phạm vi Mật qua kênh này.)*"
        )

    if msg_type == "REMINDER":
        return (
            f"{greet}\n\n"
            f"Trợ lý Văn phòng Đảng uỷ xã xin phép nhắc nhẹ nội dung **{ten_cd}** "
            f"(hạn tổng hợp: **{han_chot}**).\n"
            f"Nếu {salutation} đang bận họp hoặc cần lùi giờ gửi, cứ nhắn lại giúp em 1 câu để Văn phòng chủ động bố trí; "
            f"nếu tuần/kỳ này cơ quan không có việc phát sinh cũng chỉ cần nhắn *\"Không phát sinh\"* ạ.\n\n"
            f"📎 Link nộp nhanh tệp Word/PDF/ảnh (không cần đăng nhập): {magic_url}\n"
            f"Trân trọng cảm ơn {salutation}!"
        )

    # INITIAL_ASK mặc định
    rubric_lines = "\n".join(f"- {r['label']}" for r in agency_info.get("rubric", []))
    extra = f"\n📌 Lưu ý bổ sung: {custom_note}\n" if custom_note else ""
    req_desc = (campaign.get("mo_ta_yeu_cau") or "").strip()
    desc_block = f"Nội dung cần phối hợp: {req_desc}\n" if req_desc else ""
    secret_note = (
        "\n⚠️ *Lưu ý an toàn: Tuyệt đối không gửi nội dung/văn bản thuộc phạm vi bí mật nhà nước qua Zalo hoặc link nộp trực tuyến.*"
        if code in ("CAX", "QSX", "UBKT")
        else "\n*(Lưu ý: Không gửi nội dung thuộc phạm vi bí mật nhà nước qua kênh này.)*"
    )

    return (
        f"{greet}\n\n"
        f"Em là Trợ lý Chuyên viên ảo Văn phòng Đảng uỷ xã Công Hải (thực hiện theo phân công của Văn phòng Đảng uỷ). "
        f"Kính đề nghị **{agency_info['name']}** phối hợp cung cấp thông tin phục vụ **{ten_cd}** "
        f"(thời hạn gửi: **{han_chot}**).\n"
        f"{desc_block}{extra}"
        f"Các nội dung trọng tâm dự kiến:\n{rubric_lines}\n\n"
        f"👉 {salutation} có thể chọn 1 trong 2 cách thuận tiện nhất:\n"
        f"1. Nộp nhanh tệp Word/PDF/Excel hoặc gõ tóm tắt (không cần đăng nhập/OTP): {magic_url}\n"
        f"2. Nhắn trực tiếp tin chữ / ghi âm tại khung Zalo này (nếu không phát sinh chỉ cần nhắn *\"Không phát sinh\"*)."
        f"{secret_note}"
    )


def create_campaign_and_draft_outbox(
    ten_chien_dich: str,
    loai: str = "BC_TUAN",
    han_chot: str = "",
    mo_ta_yeu_cau: str = "",
    agency_codes: Optional[List[str]] = None,
    bat_buoc_co_quans: Optional[List[str]] = None,
    approval_mode: Optional[str] = None,
    created_by: str = "Ngô Hoàng Việt",
    custom_notes_by_agency: Optional[Dict[str, str]] = None,
) -> Dict[str, Any]:
    """
    Khởi tạo chiến dịch thu thập cho 06 cơ quan (hoặc danh sách chỉ định) và sinh sẵn
    các bản nháp tin nhắn cá nhân hoá vào `outbound_message_queue` ở trạng thái `PENDING_APPROVAL`.
    TUYỆT ĐỐI KHÔNG tự gửi ra Zalo khi chưa được Admin duyệt.
    """
    now = datetime.now()
    codes = [c.strip().upper() for c in (agency_codes or list(SIX_AGENCY_CODES)) if c.strip().upper() in AGENCY_CATALOG]
    if not codes:
        codes = list(SIX_AGENCY_CODES)

    mandatory = bat_buoc_co_quans if bat_buoc_co_quans is not None else (["UBND"] if "UBND" in codes else [])
    mode = (approval_mode or HARNESS_APPROVAL_MODE or "STRICT_ALL").upper()
    campaign_id = f"CD-{now.strftime('%Y%m%d-%H%M%S')}-{secrets.token_hex(2).upper()}"

    campaign = db_service.create_collection_campaign({
        "campaign_id": campaign_id,
        "ten_chien_dich": ten_chien_dich.strip(),
        "loai": loai.strip().upper(),
        "mo_ta_yeu_cau": mo_ta_yeu_cau.strip(),
        "han_chot": han_chot.strip(),
        "bat_buoc_co_quans": mandatory,
        "approval_mode": mode,
        "trang_thai": "DANG_THU",
        "created_by": created_by,
    })

    token_exp = (now + timedelta(hours=72)).strftime("%Y-%m-%d %H:%M:%S")
    msg_exp = (now + timedelta(hours=48)).strftime("%Y-%m-%d %H:%M:%S")
    custom_notes = custom_notes_by_agency or {}

    targets_created = []
    outbox_created = []

    for code in codes:
        contact, resolve_notes = resolve_active_contact(code, now_dt=now)
        if not contact:
            continue
        target_id = f"TG-{campaign_id}-{code}"
        magic_token = secrets.token_urlsafe(18)
        rubric = AGENCY_CATALOG[code]["rubric"]

        target = db_service.upsert_collection_target({
            "target_id": target_id,
            "campaign_id": campaign_id,
            "co_quan_code": code,
            "co_quan_name": AGENCY_CATALOG[code]["name"],
            "can_bo_id": contact["can_bo_id"],
            "trang_thai": "CHO_DUYET_GUI",
            "magic_token": magic_token,
            "magic_token_expires_at": token_exp,
            "rubric_json": json.dumps(rubric, ensure_ascii=False),
            "ly_do_ghi_nhan": "; ".join(resolve_notes),
        })
        targets_created.append(target)

        draft_text = draft_agency_request_message(
            campaign=campaign,
            co_quan_code=code,
            cadre_ctx=contact,
            magic_token=magic_token,
            msg_type="INITIAL_ASK",
            custom_note=custom_notes.get(code, ""),
        )
        ev = evaluate_outbound_message(draft_text, co_quan_code=code, cadre_ctx=contact, now_dt=now)
        flags = list(ev["flags"])
        for note in resolve_notes:
            flags.append({"level": "INFO", "code": "DELEGATION_NOTE", "msg": note})

        idem_key = _make_idempotency_key(campaign_id, code, "INITIAL_ASK", contact["can_bo_id"])
        _, qrow = db_service.enqueue_outbound_message({
            "idempotency_key": idem_key,
            "campaign_id": campaign_id,
            "target_id": target_id,
            "co_quan_code": code,
            "can_bo_id": contact["can_bo_id"],
            "recipient_name": contact["ho_ten"],
            "zalo_chat_id": contact.get("zalo_chat_id") or "",
            "msg_type": "INITIAL_ASK",
            "draft_text": draft_text,
            "evaluator_flags": flags,
            "status": "PENDING_APPROVAL",
            "expires_at": msg_exp,
        })
        outbox_created.append(qrow)

    return {
        "success": True,
        "campaign": campaign,
        "targets_count": len(targets_created),
        "outbox_count": len(outbox_created),
        "outbox_messages": outbox_created,
    }


def _record_message_gold_diff(
    original_draft: str,
    edited_text: str,
    co_quan_code: str,
    recipient_name: str,
    approved_by: str,
) -> None:
    """
    Khi đồng chí Việt chỉnh sửa bản nháp tin nhắn trước khi duyệt, tự động lưu vào
    Telemetry + Trí nhớ Kinh nghiệm (Gold Diff) để AI học đúng phong cách giao tiếp với cơ quan đó.
    """
    orig = (original_draft or "").strip()
    edit = (edited_text or "").strip()
    if not orig or not edit or orig == edit:
        return
    try:
        db_service.log_telemetry_event(
            event_type="OUTBOX_GOLD_DIFF",
            rule_code=f"ZALO_STYLE_{co_quan_code or 'GENERAL'}",
            doc_type="ZALO",
            vai_tro="admin",
            is_trusted=1,
            detail={
                "co_quan_code": co_quan_code,
                "recipient_name": recipient_name,
                "approved_by": approved_by,
                "draft_preview": orig[:500],
                "edited_preview": edit[:500],
            },
        )
        # Lưu thành 1 Episode phong cách giao tiếp công vụ (an toàn, không chứa MẬT)
        if not any(p.search(edit) for p in _SECRET_PATTERNS):
            from server.services import memory_service
            memory_service.add_episode(
                category="DRAFT_STYLE",
                doc_type="ZALO",
                context_summary=f"Soạn tin nhắn Zalo phối hợp công việc với đầu mối {co_quan_code} ({recipient_name})",
                action_taken=f"Đồng chí {approved_by} hiệu chỉnh bản nháp tin nhắn Zalo trong hàng đợi duyệt Outbox",
                lesson_learned=f"Giọng văn và cách diễn đạt chuẩn cho {co_quan_code} ({recipient_name}): {edit[:600]}",
                tags=f"zalo,outbox,gold_diff,{co_quan_code.lower()}",
                source_ref=f"outbox_gold_diff:{co_quan_code}",
                approved_by=approved_by,
                compute_embedding=False,
            )
    except Exception as ex:
        logger.debug(f"Bỏ qua lỗi ghi Gold Diff Outbox: {ex}")


def approve_and_send_outbound(
    msg_id: int,
    approved_by: str = "Ngô Hoàng Việt",
    edited_text: Optional[str] = None,
    send_now: bool = True,
    allow_dnd_override: bool = True,
) -> Dict[str, Any]:
    """
    Cổng duyệt & gửi tin nhắn Idempotent (HITL Interrupt Resume):
    - Chống gửi lặp nếu tin đã `SENT` hoặc `SENDING`.
    - Kiểm tra lại Message Evaluator (chặn tuyệt đối MẬT/lời gay gắt).
    - Nếu người nhận đã liên kết `zalo_chat_id` và `send_now=True`: gọi `zalo_api.send_message`
      (và `zalo_api.send_file` nếu có tệp đính kèm).
    - Nếu người nhận CHƯA liên kết Zalo Bot: đánh dấu `APPROVED_MANUAL_SEND` và trả nguyên văn
      tin nhắn + Magic Link để Admin copy gửi tay tức thì, không gây lỗi.
    """
    row = db_service.get_outbound_message(msg_id)
    if not row:
        return {"success": False, "error": f"Không tìm thấy tin nhắn Outbox #{msg_id}."}

    if row["status"] == "SENT":
        return {"success": True, "already_sent": True, "message": row, "note": "Tin nhắn đã được gửi trước đó (idempotent)."}
    if row["status"] in ("REJECTED", "EXPIRED"):
        return {"success": False, "error": f"Tin nhắn #{msg_id} đang ở trạng thái {row['status']}, không thể gửi."}

    final_text = (edited_text if edited_text is not None and edited_text.strip() else row["draft_text"]).strip()
    cadre_ctx = db_service.get_can_bo_with_context(row["can_bo_id"]) if row.get("can_bo_id") else None

    ev = evaluate_outbound_message(final_text, co_quan_code=row.get("co_quan_code", ""), cadre_ctx=cadre_ctx)
    if ev["blocked"]:
        return {
            "success": False,
            "blocked": True,
            "error": "Tin nhắn bị chặn bởi chốt an toàn Evaluator.",
            "flags": ev["flags"],
        }
    if not allow_dnd_override and any(f["code"] == "DND_WINDOW" for f in ev["flags"]):
        return {
            "success": False,
            "blocked_by_dnd": True,
            "error": "Đang trong khung giờ tránh làm phiền (DND). Đặt allow_dnd_override=True nếu việc khẩn.",
            "flags": ev["flags"],
        }

    now_iso = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
    # Lưu Gold Diff nếu đồng chí Việt đã sửa lời nhắn
    if edited_text is not None and edited_text.strip() != row["draft_text"].strip():
        _record_message_gold_diff(
            original_draft=row["draft_text"],
            edited_text=final_text,
            co_quan_code=row.get("co_quan_code", ""),
            recipient_name=row.get("recipient_name", ""),
            approved_by=approved_by,
        )

    # Luôn làm mới zalo_chat_id từ danh bạ hiện tại (trường hợp cán bộ vừa liên kết xong)
    chat_id = (cadre_ctx.get("zalo_chat_id") if cadre_ctx else "") or row.get("zalo_chat_id") or ""
    chat_id = chat_id.strip()

    db_service.update_outbound_message(
        msg_id,
        final_text=final_text,
        zalo_chat_id=chat_id,
        status="APPROVED",
        approved_by=approved_by,
        approved_at=now_iso,
    )

    if not send_now:
        return {"success": True, "sent": False, "status": "APPROVED", "message": db_service.get_outbound_message(msg_id)}

    if not chat_id:
        updated = db_service.update_outbound_message(
            msg_id,
            status="APPROVED_MANUAL_SEND",
            error_detail="Người nhận chưa liên kết Zalo Bot — sẵn sàng copy gửi thủ công.",
        )
        if row.get("target_id") and row.get("msg_type") == "INITIAL_ASK":
            db_service.update_collection_target(row["target_id"], trang_thai="DA_HOI")
        return {
            "success": True,
            "sent": False,
            "manual_send_required": True,
            "status": "APPROVED_MANUAL_SEND",
            "copy_text": final_text,
            "message": updated,
        }

    # Chuyển SENDING để bảo vệ chống race-condition
    db_service.update_outbound_message(msg_id, status="SENDING")
    res = zalo_api.send_message(chat_id, final_text)
    file_res = None
    if res and res.get("ok") and row.get("attachment_path") and os.path.exists(row["attachment_path"]):
        file_res = zalo_api.send_file(chat_id, file_path=row["attachment_path"])

    if res and res.get("ok"):
        zalo_mid = str((res.get("result") or {}).get("message_id", ""))
        updated = db_service.update_outbound_message(
            msg_id,
            status="SENT",
            sent_at=datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
            zalo_msg_id=zalo_mid,
            error_detail="",
        )
        if row.get("target_id"):
            tgt = db_service.get_collection_target(row["target_id"])
            if tgt:
                new_status = tgt["trang_thai"]
                if row.get("msg_type") == "INITIAL_ASK" and new_status in ("CHUA_HOI", "CHO_DUYET_GUI"):
                    new_status = "DA_HOI"
                rem_inc = 1 if row.get("msg_type") in ("REMINDER", "MISSING_INFO") else 0
                db_service.update_collection_target(
                    row["target_id"],
                    trang_thai=new_status,
                    so_lan_nhac=int(tgt.get("so_lan_nhac") or 0) + rem_inc,
                )
        return {"success": True, "sent": True, "status": "SENT", "zalo_msg_id": zalo_mid, "file_sent": bool(file_res and file_res.get("ok")), "message": updated}

    err_str = str(res or "Không nhận được phản hồi OK từ Zalo Bot API")
    updated = db_service.update_outbound_message(msg_id, status="FAILED", error_detail=err_str[:400])
    return {"success": False, "sent": False, "status": "FAILED", "error": err_str, "message": updated}


def reject_outbound_message(msg_id: int, reviewed_by: str = "Ngô Hoàng Việt", reason: str = "") -> Dict[str, Any]:
    row = db_service.get_outbound_message(msg_id)
    if not row:
        return {"success": False, "error": f"Không tìm thấy tin nhắn Outbox #{msg_id}."}
    if row["status"] == "SENT":
        return {"success": False, "error": "Tin nhắn đã gửi đi, không thể huỷ."}
    updated = db_service.update_outbound_message(
        msg_id,
        status="REJECTED",
        approved_by=reviewed_by,
        approved_at=datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
        error_detail=reason[:300],
    )
    return {"success": True, "message": updated}


def get_campaign_progress_board(campaign_id: str) -> Dict[str, Any]:
    """
    Bảng tiến độ tất định của chiến dịch 06 cơ quan (Deterministic Completeness Gate):
    Code Python tự quyết định `ready_to_synthesize` (bắt buộc có UBND nếu nằm trong `bat_buoc_co_quans`).
    """
    campaign = db_service.get_collection_campaign(campaign_id)
    if not campaign:
        return {"success": False, "error": f"Không tìm thấy chiến dịch '{campaign_id}'."}

    targets = db_service.list_collection_targets(campaign_id)
    pending_outbox = db_service.list_outbound_messages(status="PENDING_APPROVAL", campaign_id=campaign_id)

    try:
        mandatory_codes = json.loads(campaign.get("bat_buoc_co_quans_json") or '["UBND"]')
    except Exception:
        mandatory_codes = ["UBND"]

    done_states = {"HOAN_THANH", "KHONG_PHAT_SINH"}
    done_codes = {t["co_quan_code"] for t in targets if t["trang_thai"] in done_states}
    partial_codes = {t["co_quan_code"] for t in targets if t["trang_thai"] == "DA_NOP_THIEU"}
    handoff_codes = {t["co_quan_code"] for t in targets if t["trang_thai"] == "HUMAN_HANDOFF"}

    missing_mandatory = [c for c in mandatory_codes if c not in done_codes and c not in partial_codes]
    ready_to_synthesize = len(missing_mandatory) == 0 and (len(done_codes) + len(partial_codes) > 0)

    if ready_to_synthesize and campaign["trang_thai"] == "DANG_THU":
        db_service.update_collection_campaign(campaign_id, trang_thai="DU_DIEU_KIEN")
        campaign["trang_thai"] = "DU_DIEU_KIEN"

    rows = []
    for t in targets:
        try:
            missing_list = json.loads(t.get("missing_items_json") or "[]")
        except Exception:
            missing_list = []
        try:
            files_list = json.loads(t.get("collected_files_json") or "[]")
        except Exception:
            files_list = []
        rows.append({
            "target_id": t["target_id"],
            "co_quan_code": t["co_quan_code"],
            "co_quan_name": t["co_quan_name"],
            "can_bo_ten": t.get("can_bo_ten", ""),
            "zalo_linked": bool((t.get("zalo_chat_id") or "").strip()),
            "trang_thai": t["trang_thai"],
            "hen_nhac_lai_luc": t.get("hen_nhac_lai_luc", ""),
            "so_lan_nhac": t.get("so_lan_nhac", 0),
            "files_count": len(files_list),
            "has_text": bool((t.get("collected_text") or "").strip()),
            "missing_items": missing_list,
            "ly_do_ghi_nhan": t.get("ly_do_ghi_nhan", ""),
            "magic_link": build_magic_link_url(t["magic_token"]) if t.get("magic_token") else "",
        })

    return {
        "success": True,
        "campaign": campaign,
        "summary": {
            "total": len(targets),
            "completed": len(done_codes),
            "partial_missing_info": len(partial_codes),
            "human_handoff_alerts": len(handoff_codes),
            "pending_outbox_approvals": len(pending_outbox),
            "mandatory_agencies": mandatory_codes,
            "missing_mandatory": missing_mandatory,
            "ready_to_synthesize": ready_to_synthesize,
        },
        "targets": rows,
        "pending_outbox": pending_outbox,
    }


def synthesize_campaign_draft_docx(
    campaign_id: str,
    force: bool = False,
    upload_to_drive_urgent: bool = True,
) -> Dict[str, Any]:
    """
    Tổng hợp dữ liệu đã thu từ 06 cơ quan thành dự thảo Báo cáo chuẩn HD 05-HD/VPTW (.docx)
    và tuỳ chọn đẩy lên thư mục `00. Đang xử lý gấp` trên Google Drive.
    Áp dụng chốt chặn cứng bắt buộc có Báo cáo UBND xã (trừ khi force=True).
    """
    board = get_campaign_progress_board(campaign_id)
    if not board.get("success"):
        return board

    summary = board["summary"]
    if not summary["ready_to_synthesize"] and not force:
        return {
            "success": False,
            "blocked_by_mandatory_gate": True,
            "error": f"Chưa đạt chốt chặn bắt buộc: thiếu báo cáo của {', '.join(summary['missing_mandatory'])}.",
            "summary": summary,
        }

    campaign = board["campaign"]
    targets = db_service.list_collection_targets(campaign_id)
    now = datetime.now()

    body_lines: List[str] = [
        f"Thực hiện chế độ thông tin, báo cáo định kỳ của Ban Thường vụ Đảng uỷ xã Công Hải; "
        f"trên cơ sở tổng hợp tình hình thực hiện nhiệm vụ từ các cơ quan chuyên môn, lực lượng vũ trang "
        f"(tính đến {now.strftime('%d/%m/%Y')}), Đảng uỷ xã Công Hải báo cáo như sau:",
        "I. TÌNH HÌNH THỰC HIỆN NHIỆM VỤ THEO TỪNG KHỐI CƠ QUAN",
    ]

    sec_idx = 1
    for t in targets:
        cq_name = t.get("co_quan_name") or t["co_quan_code"]
        st = t["trang_thai"]
        raw_text = (t.get("collected_text") or "").strip()
        if st == "KHONG_PHAT_SINH":
            body_lines.append(f"{sec_idx}. {cq_name}:")
            body_lines.append("- Trong kỳ báo cáo, tình hình ổn định, không có vụ việc đột xuất phát sinh.")
        elif raw_text:
            body_lines.append(f"{sec_idx}. {cq_name}:")
            for ln in raw_text.splitlines():
                cln = ln.strip()
                if cln:
                    body_lines.append(cln if cln.startswith(("-", "+", "a)", "b)")) else f"- {cln}")
        else:
            body_lines.append(f"{sec_idx}. {cq_name}:")
            body_lines.append(f"- Chưa gửi báo cáo tại thời điểm tổng hợp (trạng thái: {st}).")
        sec_idx += 1

    body_lines.append("II. ĐÁNH GIÁ CHUNG VÀ KIẾN NGHỊ, ĐỀ XUẤT")
    body_lines.append(
        f"- Tổng hợp được {summary['completed'] + summary['partial_missing_info']}/{summary['total']} cơ quan đầu mối; "
        "Văn phòng Đảng uỷ tiếp tục theo dõi, đôn đốc hoàn thiện số liệu còn thiếu (nếu có) trước khi trình Thường trực ký ban hành."
    )

    from scripts.export_docx import export_party_document

    safe_title = re.sub(r'[\\/:*?"<>|]+', "", campaign["ten_chien_dich"]).strip()[:70]
    out_dir = BASE_DIR / "van_ban_du_thao" / str(now.year) / "Bao_cao"
    out_dir.mkdir(parents=True, exist_ok=True)
    out_path = out_dir / f"BC tổng hợp {safe_title} ĐU.docx"

    doc_data = {
        "doc_type": "BC",
        "trich_yeu": f"tổng hợp {campaign['ten_chien_dich']}",
        "so_hieu": "",
        "ngay_thang": f"ngày {now.day:02d} tháng {now.month:02d} năm {now.year}",
        "paragraphs": body_lines,
        "signer_authority": "T/M BAN THƯỜNG VỤ",
        "signer_title": "BÍ THƯ",
        "signer_name": "Vũ Thị Thuỳ Trang",
        "noi_nhan": [
            "- Thường trực Đảng uỷ (b/c),",
            "- Các đồng chí Uỷ viên Ban Thường vụ Đảng uỷ,",
            "- Lưu Văn phòng Đảng uỷ.",
        ],
    }

    export_res = export_party_document(doc_data, str(out_path), run_linter=True, emit_telemetry=True)
    drive_url = ""
    if upload_to_drive_urgent and out_path.exists():
        try:
            from server.services.gdrive_service import upload_to_gdrive
            up = upload_to_gdrive(str(out_path), filename=out_path.name, folder_id=GDRIVE_URGENT_FOLDER_ID)
            if up and up.get("success"):
                drive_url = up.get("file_url", "")
        except Exception as ex:
            logger.warning(f"Không tải được dự thảo tổng hợp lên Google Drive: {ex}")

    db_service.update_collection_campaign(
        campaign_id,
        trang_thai="DA_TONG_HOP",
        output_file_path=str(out_path),
        drive_output_url=drive_url,
    )

    return {
        "success": True,
        "campaign_id": campaign_id,
        "output_file_path": str(out_path),
        "drive_output_url": drive_url,
        "export_result": export_res,
        "summary": summary,
    }


def notify_admin_zalo(text: str) -> int:
    """Gửi thông báo nội bộ ngắn tới Admin (đ/c Việt) qua Zalo."""
    sent = 0
    for cid in ADMIN_ZALO_IDS:
        if cid:
            res = zalo_api.send_message(cid, text)
            if res and res.get("ok"):
                sent += 1
    return sent
