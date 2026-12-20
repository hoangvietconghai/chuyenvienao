# -*- coding: utf-8 -*-
"""
server/routers/zalo_webhook.py
==============================
Webhook tiếp nhận và xử lý tin nhắn, tệp đính kèm từ Zalo Bot Platform.
Điều phối trực tiếp vào server.chat_engine và tự động nạp/tải tệp lên Google Drive.
"""

import json
import os
import re
import shutil
import tempfile
import time
from pathlib import Path
from typing import Any, Dict, Optional
from urllib.parse import parse_qs, unquote, urlparse

from fastapi import APIRouter, BackgroundTasks, Header, HTTPException, Request, status
from fastapi.responses import JSONResponse

from server import chat_engine
from server.config import (
    ADMIN_ZALO_IDS,
    BASE_DIR,
    GDRIVE_FOLDER_URL,
    SERVER_DOMAIN,
    ZALO_WEBHOOK_SECRET,
)
from server.logger import get_logger
from server.router import route_incoming_file
from server.services.gdrive_service import upload_to_gdrive
from server.services.zalo_api import (
    download_file_from_url,
    send_message,
    send_typing_action,
)

logger = get_logger("zalo_webhook")

router = APIRouter(prefix="/webhook", tags=["zalo"])


def _extract_local_file_path(download_url: str) -> Optional[Path]:
    """Phục hồi đường dẫn file cục bộ từ URL download của hệ thống."""
    try:
        parsed = urlparse(download_url)
        qs = parse_qs(parsed.query)
        rel_path = qs.get("file_path", [""])[0]
        if rel_path:
            clean_rel = unquote(rel_path).lstrip("/\\")
            full_path = (BASE_DIR / clean_rel).resolve()
            if full_path.exists():
                return full_path
    except Exception as ex:
        logger.warning(f"Lỗi phân giải đường dẫn từ URL '{download_url}': {ex}")
    return None


async def process_zalo_event(payload: Dict[str, Any]) -> None:
    """Xử lý sự kiện Zalo trong BackgroundTasks để không nghẽn phản hồi HTTP webhook."""
    try:
        event_name = payload.get("event_name", "")
        message_data = payload.get("message", payload)

        # 1. Trích xuất chat_id (ID hội thoại)
        chat_id = None
        if message_data.get("chat", {}).get("id"):
            chat_id = message_data["chat"]["id"]
        elif payload.get("sender", {}).get("id"):
            chat_id = payload["sender"]["id"]
        elif message_data.get("from", {}).get("id"):
            chat_id = message_data["from"]["id"]
        elif payload.get("sender_id"):
            chat_id = payload["sender_id"]
        elif payload.get("user_id"):
            chat_id = payload["user_id"]

        # 2. Trích xuất sender_id (người gửi cụ thể)
        sender_id = None
        if payload.get("sender", {}).get("id"):
            sender_id = payload["sender"]["id"]
        elif message_data.get("from", {}).get("id"):
            sender_id = message_data["from"]["id"]
        elif payload.get("sender_id"):
            sender_id = payload["sender_id"]
        elif payload.get("user_id"):
            sender_id = payload["user_id"]
        if not sender_id:
            sender_id = chat_id

        if not chat_id:
            logger.warning("Không tìm thấy chat_id trong payload Zalo.")
            return

        from_info = message_data.get("from", {})
        if from_info.get("is_bot", False):
            return

        display_name = from_info.get("display_name", "Đồng chí")
        session_id = f"zalo_{chat_id}"

        # 3. Xử lý khi người dùng gửi TỆP (user_send_file, document, photo, file, attachments)
        file_url = None
        file_name = None

        # A. Cấu trúc document (Zalo Bot API / Telegram schema)
        doc_obj = message_data.get("document") or payload.get("document")
        if isinstance(doc_obj, dict):
            file_name = doc_obj.get("file_name") or doc_obj.get("name")
            file_url = doc_obj.get("url") or doc_obj.get("file_url") or doc_obj.get("download_url")

        # B. Cấu trúc attachments (Zalo OA / Webhook schema)
        attachments = message_data.get("attachments") or payload.get("attachments") or []
        if not file_url and attachments and isinstance(attachments, list):
            att_0 = attachments[0] if isinstance(attachments[0], dict) else {}
            payload_0 = att_0.get("payload", {}) if isinstance(att_0.get("payload"), dict) else {}
            file_url = payload_0.get("url") or payload_0.get("download_url") or att_0.get("url") or att_0.get("link")
            file_name = file_name or payload_0.get("name") or att_0.get("name")

        # C. Cấu trúc photo (ảnh chụp văn bản)
        photo_obj = message_data.get("photo") or payload.get("photo")
        if not file_url and photo_obj:
            if isinstance(photo_obj, list) and photo_obj:
                best_photo = photo_obj[-1] if isinstance(photo_obj[-1], dict) else {}
                file_url = best_photo.get("url") or best_photo.get("file_url")
                file_name = file_name or f"anh_van_ban_{int(time.time())}.jpg"
            elif isinstance(photo_obj, dict):
                file_url = photo_obj.get("url") or photo_obj.get("file_url")
                file_name = file_name or f"anh_van_ban_{int(time.time())}.jpg"

        # D. Cấu trúc file trực tiếp & voice/audio (tin nhắn thoại Zalo)
        file_obj = message_data.get("file") or payload.get("file")
        if not file_url and isinstance(file_obj, dict):
            file_url = file_obj.get("url") or file_obj.get("download_url")
            file_name = file_name or file_obj.get("name")

        voice_obj = message_data.get("voice") or payload.get("voice") or message_data.get("audio") or payload.get("audio")
        is_voice_event = bool(voice_obj or event_name in ["user_send_audio", "user_send_voice", "message.voice.received"])
        if not file_url and isinstance(voice_obj, dict):
            file_url = voice_obj.get("url") or voice_obj.get("file_url") or voice_obj.get("download_url")
            file_name = file_name or voice_obj.get("file_name") or f"ghi_am_{int(time.time())}.m4a"

        is_file_event = bool(
            file_url
            or doc_obj
            or attachments
            or photo_obj
            or file_obj
            or is_voice_event
            or event_name in ["user_send_file", "message.file.received", "user_send_image", "user_send_audio", "user_send_voice"]
        )

        if is_file_event:
            logger.info(f"📎 [Zalo File Event] user={display_name} ({chat_id}) | file_name={file_name} | url_found={bool(file_url)} | payload={payload}")
            if not file_name:
                file_name = f"van_ban_{int(time.time())}.docx"

            if file_url:
                send_message(chat_id, f"📥 Đang tiếp nhận và phân tích tệp: **{file_name}**...")
                send_typing_action(chat_id)

                tmp_dir = Path(tempfile.mkdtemp())
                tmp_file = tmp_dir / Path(file_name).name

                try:
                    if download_file_from_url(file_url, str(tmp_file)):
                        # Nếu là tin nhắn thoại (Voice Note) -> chuyển âm thanh sang chữ bằng Gemini Audio
                        if is_voice_event or tmp_file.suffix.lower() in (".m4a", ".mp3", ".ogg", ".wav", ".aac"):
                            from server.services import db_service, intake_analyzer
                            ok_v, voice_text = intake_analyzer.transcribe_audio_with_gemini(str(tmp_file))
                            if not ok_v:
                                send_message(chat_id, "⚠️ Em chưa nghe rõ nội dung đoạn ghi âm vừa gửi. Đồng chí vui lòng nói lại chậm hơn hoặc nhắn chữ giúp em nhé.")
                                return
                            cb_v = db_service.get_can_bo_by_zalo(str(chat_id), str(sender_id))
                            if cb_v:
                                open_tgt = db_service.get_open_target_for_cadre(cb_v.get("can_bo_id"))
                                if open_tgt:
                                    res_v = intake_analyzer.analyze_inbound_reply(
                                        target=open_tgt,
                                        raw_text=voice_text,
                                        attachment_name=file_name,
                                        source_channel="zalo_voice",
                                    )
                                    if res_v.get("intercepted"):
                                        send_message(
                                            chat_id,
                                            f"🎙️ **Nội dung ghi âm em nghe được:**\n\"{voice_text[:450]}\"\n\n{res_v.get('reply_to_sender', '')}"
                                        )
                                        return
                            send_message(chat_id, f"🎙️ Em đã nghe đoạn ghi âm: *\"{voice_text[:500]}\"*\nĐang xử lý yêu cầu của đồng chí...")
                            chat_res_v = await chat_engine.handle_chat(session_id=session_id, message=voice_text, can_bo=cb_v)
                            send_message(chat_id, chat_res_v.get("reply", ""))
                            return

                        # Phân luồng văn bản và bóc tách nội dung
                        routing = route_incoming_file(str(tmp_file))
                        if not routing.get("full_text", "").strip():
                            send_message(
                                chat_id,
                                f"⚠️ Đã nhận tệp **{file_name}** nhưng không trích xuất được chữ (có thể là bản quét PDF không có lớp chữ OCR).\n\n"
                                "👉 Đồng chí vui lòng gửi file Word (.docx) hoặc nộp qua đường link Cổng Nộp Nhanh nhé.",
                            )
                            return

                        # Nếu cán bộ thuộc 06 cơ quan và đang có chiến dịch thu thập mở -> nạp thẳng vào Agent Harness!
                        try:
                            from server.services import db_service, intake_analyzer
                            cb_f = db_service.get_can_bo_by_zalo(str(chat_id), str(sender_id))
                            if cb_f:
                                open_tgt = db_service.get_open_target_for_cadre(cb_f.get("can_bo_id"))
                                if open_tgt:
                                    res_f = intake_analyzer.analyze_inbound_reply(
                                        target=open_tgt,
                                        attachment_path=routing.get("saved_path", str(tmp_file)),
                                        attachment_name=file_name,
                                        extracted_file_text=routing.get("full_text", ""),
                                        source_channel="zalo_file",
                                    )
                                    if res_f.get("intercepted"):
                                        send_message(chat_id, res_f.get("reply_to_sender", "✅ Đã tiếp nhận tệp báo cáo."))
                                        return
                        except Exception as hf_ex:
                            logger.debug(f"Bỏ qua nhánh Harness file interceptor: {hf_ex}")

                        # Gắn tệp vào phiên chat hiện tại của người dùng Zalo
                        sid, att = chat_engine.add_attachment(session_id, routing)

                        # Tải tệp lên Google Drive để lưu trữ đồng bộ
                        gdrive_upload = upload_to_gdrive(routing.get("saved_path", str(tmp_file)), filename=file_name)

                        category_label = att.get("category_label", "Văn bản")
                        suggested_wf = att.get("suggested_workflow", "")
                        wf_title = chat_engine.WORKFLOWS.get(suggested_wf, suggested_wf)

                        msg_lines = [
                            f"✅ Đã tiếp nhận và phân tích thành công tệp: **{file_name}**",
                            f"📌 Thể loại nhận diện: **{category_label}**",
                            f"⚙️ Gợi ý nghiệp vụ: **{wf_title}**",
                        ]

                        if gdrive_upload.get("success"):
                            msg_lines.append(f"🔗 Đã lưu trên Google Drive: {gdrive_upload.get('file_url')}")
                        elif GDRIVE_FOLDER_URL:
                            msg_lines.append(f"📁 Thư mục Google Drive cơ quan: {GDRIVE_FOLDER_URL}")

                        msg_lines.extend([
                            "",
                            "Đồng chí hãy nhập lệnh chỉ đạo (ví dụ: *'Soạn thảo công văn triển khai'*, *'Thẩm định dự thảo'*, *'Giao việc'*) để tôi tham mưu dự thảo bám sát nội dung tệp này ngay.",
                        ])

                        send_message(chat_id, "\n".join(msg_lines))
                        return
                    else:
                        send_message(
                            chat_id, 
                            f"❌ Không thể tải tệp **{file_name}** từ máy chủ Zalo.\n\n"
                            "👉 Đồng chí vui lòng copy/paste trực tiếp nội dung văn bản vào khung chat này hoặc tải lên Cổng thông tin Web Công Hải Số nhé."
                        )
                        return
                finally:
                    shutil.rmtree(tmp_dir, ignore_errors=True)
            else:
                # Phát hiện có sự kiện gửi tệp nhưng Zalo Bot Platform chưa trả về đường dẫn tải trực tiếp
                send_message(
                    chat_id,
                    f"⚠️ **ĐÃ NHẬN TÍN HIỆU GỬI TỆP: {file_name}**\n\n"
                    "Tuy nhiên, giao thức Zalo Bot hiện tại chưa trả về đường dẫn tải trực tiếp tệp tin này sang máy chủ.\n\n"
                    "👉 **Để tôi nắm trọn vẹn nội dung và tham mưu văn bản chính xác nhất, đồng chí vui lòng:**\n"
                    "1️⃣ Copy trực tiếp nội dung văn bản dán vào khung chat Zalo này; HOẶC\n"
                    "2️⃣ Mở Cổng thông tin Web Công Hải Số (đăng nhập bằng SĐT nhận OTP Zalo) và đính kèm tệp trực tiếp vào khung Chat Web."
                )
                return

        # 4. Xử lý tin nhắn CHỮ (văn bản hỏi đáp hoặc điều khiển nghiệp vụ)
        raw_text = message_data.get("text", "").strip()
        if not raw_text:
            return

        chat_type = str(message_data.get("chat", {}).get("chat_type", "") or payload.get("chat_type", "")).upper()
        is_group = (chat_type == "GROUP") or str(chat_id).startswith("zgr-")

        # Bóc tách thẻ @mention tên Bot ở đầu câu (đặc biệt trong Nhóm chat Zalo)
        text = raw_text
        text = re.sub(r'^\s*\[@[^\]]+\]\s*', '', text)
        text = re.sub(r'^\s*@Bot(?:\s+VPĐU(?:\s+Công\s+Hải)?)?\s*[:,\-]?\s*', '', text, flags=re.IGNORECASE)
        text = re.sub(r'^\s*@[^\s]+\s*', '', text).strip()
        if not text:
            text = raw_text.strip()

        logger.info(f"[Zalo] Tin nhắn từ {display_name} ({chat_id}) [Group={is_group}]: raw='{raw_text[:50]}' -> clean='{text[:50]}'")
        send_typing_action(chat_id)

        # 4.1. Tự động liên kết tài khoản Zalo với số điện thoại trong danh bạ (Zalo 2FA Linking)
        clean_text_digits = re.sub(r'[\s\.\-\(\)\+]', '', text)
        is_pure_phone = bool(re.match(r'^(?:84|0)[35789]\d{8}$', clean_text_digits))
        is_link_intent = bool(re.search(r'(?:liên\s*kết|lien\s*ket|đăng\s*ký|dang\s*ky|kích\s*hoạt|kich\s*hoat|sđt|sdt|số\s*điện\s*thoại|so\s*dien\s*thoai|link|phone)', text, re.IGNORECASE))

        candidate_phone = None
        if is_pure_phone:
            m = re.search(r'(?:84|0)([35789]\d{8})', clean_text_digits)
            if m:
                candidate_phone = '0' + m.group(1)
        elif is_link_intent or len(text.strip()) <= 45:
            m = re.search(r'(?:(?:\+84|84|0))([35789][\s\.\-]?\d(?:[\s\.\-]?\d){7})', text)
            if m:
                raw_p = re.sub(r'[\s\.\-]', '', m.group(1))
                if len(raw_p) == 9:
                    candidate_phone = '0' + raw_p

        if candidate_phone:
            from server.services import db_service
            can_bo_found = db_service.get_can_bo_by_phone(candidate_phone)
            if can_bo_found:
                ok, updated_cb = db_service.link_can_bo_zalo(candidate_phone, str(chat_id), str(sender_id))
                if ok and updated_cb:
                    welcome_msg = (
                        f"🎉 **XÁC NHẬN LIÊN KẾT ZALO THÀNH CÔNG!**\n\n"
                        f"Kính chào đồng chí **{updated_cb.get('ho_ten')}** ({updated_cb.get('chuc_vu')} — {updated_cb.get('co_quan')})!\n\n"
                        f"Hồ sơ cán bộ số điện thoại **{candidate_phone}** đã được liên kết chính thức với tài khoản Zalo này.\n"
                        f"Từ bây giờ, đồng chí có thể:\n"
                        f"1️⃣ Nhận mã xác thực OTP bảo mật khi đăng nhập Web Công Hải Số.\n"
                        f"2️⃣ Nhận thông báo nhắc việc, đôn đốc nhiệm vụ tự động từ Văn phòng Đảng uỷ.\n"
                        f"3️⃣ Gửi văn bản hoặc chỉ đạo công việc trực tiếp cho Chuyên viên ảo qua Zalo 24/7."
                    )
                    send_message(chat_id, welcome_msg)
                    return
            else:
                send_message(chat_id, f"⚠️ Số điện thoại **{candidate_phone}** chưa có trong danh bạ cán bộ xã Công Hải. Đồng chí vui lòng liên hệ Văn phòng Đảng uỷ để được cập nhật vào danh bạ.")
                return

        # Tra cứu danh tính cán bộ liên kết Zalo để truyền trực tiếp vào chat_engine & dùng lại khi ghi log
        cb = None
        try:
            from server.services import db_service
            cb = db_service.get_can_bo_by_zalo(str(chat_id), str(sender_id))
        except Exception as cb_ex:
            logger.debug(f"Lỗi tra cứu cán bộ Zalo ({chat_id}/{sender_id}): {cb_ex}")

        # 4.2. Lệnh quản trị duyệt đề xuất tự học (/duyet_hoc) — CHỈ DÀNH CHO ADMIN
        if re.match(r"^/duyet_hoc(?:\s|$)", text, re.IGNORECASE):
            is_admin = (
                (str(chat_id) in ADMIN_ZALO_IDS)
                or (str(sender_id) in ADMIN_ZALO_IDS)
                or (isinstance(cb, dict) and cb.get("vai_tro") == "admin")
            )
            if not is_admin:
                send_message(chat_id, "🔒 Lệnh `/duyet_hoc` chỉ dành cho Quản trị viên (Admin) Văn phòng Đảng uỷ.")
                return
            from server.services import memory_consolidator
            reviewer_name = cb.get("ho_ten") if (isinstance(cb, dict) and cb.get("ho_ten")) else display_name
            reply_duyet = memory_consolidator.handle_admin_zalo_duyet_hoc(text, reviewer_name=reviewer_name)
            send_message(chat_id, reply_duyet)
            return

        # 4.3. Lệnh quản trị Hàng đợi Duyệt Tin nhắn & Tiến độ 06 cơ quan (/duyet_tin, /tien_do) — CHỈ ADMIN
        if re.match(r"^/(?:duyet_tin|tien_do)(?:\s|$)", text, re.IGNORECASE):
            is_admin = (
                (str(chat_id) in ADMIN_ZALO_IDS)
                or (str(sender_id) in ADMIN_ZALO_IDS)
                or (isinstance(cb, dict) and cb.get("vai_tro") == "admin")
            )
            if not is_admin:
                send_message(chat_id, "🔒 Lệnh `/duyet_tin` và `/tien_do` chỉ dành cho Quản trị viên Văn phòng Đảng uỷ.")
                return
            reviewer_name = cb.get("ho_ten") if (isinstance(cb, dict) and cb.get("ho_ten")) else display_name
            reply_harness = _handle_admin_zalo_harness_command(text, reviewer_name=reviewer_name)
            send_message(chat_id, reply_harness)
            return

        # 4.4. Harness Inbound Interceptor cho 06 cơ quan đang có chiến dịch thu thập mở (không làm bẩn SIDE_QUESTION)
        if not is_group and isinstance(cb, dict) and cb.get("can_bo_id") and cb.get("vai_tro") != "admin":
            try:
                from server.services import db_service, intake_analyzer
                open_tgt = db_service.get_open_target_for_cadre(cb["can_bo_id"])
                if open_tgt:
                    res_in = intake_analyzer.analyze_inbound_reply(
                        target=open_tgt,
                        raw_text=text,
                        source_channel="zalo_text",
                    )
                    if res_in.get("intercepted") and res_in.get("reply_to_sender"):
                        send_message(chat_id, res_in["reply_to_sender"])
                        return
            except Exception as hi_ex:
                logger.debug(f"Bỏ qua lỗi Harness Inbound Interceptor: {hi_ex}")

        # Chuyển vào chat_engine chính của Chuyên viên ảo
        start_time = time.time()
        chat_res = await chat_engine.handle_chat(session_id=session_id, message=text, can_bo=cb)
        latency_ms = int((time.time() - start_time) * 1000)
        reply_text = chat_res.get("reply", "")
        files_created = chat_res.get("files", [])
        actions = chat_res.get("actions", [])
        rag_sources = chat_res.get("rag_sources", [])

        # 5. Nếu hệ thống đã sinh file Word (Duyệt xong văn bản): Chỉ dùng liên kết tải từ VPS dạng Hyperlink [TẢI VỀ]
        full_reply_parts = [reply_text]

        if files_created:
            full_reply_parts.append("\n📁 **TỆP DỰ THẢO THAM MƯU:**")
            domain = SERVER_DOMAIN.rstrip('/') if SERVER_DOMAIN else "http://45.119.82.227"
            for f in files_created:
                f_name = f.get("name", "van_ban_du_thao.docx")
                f_url = f.get("url", "")
                download_url = f"{domain}{f_url}" if f_url.startswith("/") else f"{domain}/{f_url}"
                full_reply_parts.append(f"• **{f_name}**\n  👉 [TẢI VỀ]({download_url})")

                # Lưu bản sao lưu ngầm lên Google Drive (nếu có cấu hình, không in link ra khung chat)
                local_path = _extract_local_file_path(f_url)
                if local_path and local_path.exists():
                    try:
                        upload_to_gdrive(str(local_path), filename=f_name)
                    except Exception as g_err:
                        logger.warning(f"Lỗi sao lưu ngầm GDrive: {g_err}")

        # Nếu có hành động chờ duyệt (Human-in-the-Loop)
        if actions and not files_created:
            if is_group:
                full_reply_parts.extend([
                    "",
                    "👉 *Trong nhóm chat, đồng chí có 2 cách xác nhận để tôi xuất file Word:*",
                    "• **Cách 1 (Nhanh nhất):** Nhấn giữ / chuột phải vào tin nhắn này chọn **'Trả lời' (Reply)** kèm chữ **'Duyệt'** *(hoặc 'Huỷ')*.",
                    "• **Cách 2:** Gõ có tag tên Bot: **'@Bot VPĐU Công Hải Duyệt'** *(hoặc '@Bot Huỷ')*.",
                ])
            else:
                full_reply_parts.extend([
                    "",
                    "👉 *Đồng chí có thể gõ:* **'Duyệt'** *(xuất Word)*, **'Huỷ'** *(bỏ dự thảo)*, hoặc gõ chỉ đạo chỉnh sửa trực tiếp.",
                ])

        full_reply_parts.append("\n🤖 *Trợ lý Chuyên viên ảo — VP Đảng uỷ xã Công Hải*")

        full_reply_content = "\n".join(full_reply_parts)
        send_message(chat_id, full_reply_content)

        # Lưu nhật ký hội thoại kênh Zalo Bot vào CSDL SQLite WAL
        try:
            from server.services import db_service
            db_service.save_chat_log({
                "session_id": session_id,
                "channel": "zalo",
                "can_bo_id": cb.get("can_bo_id") if cb else None,
                "so_dien_thoai": cb.get("so_dien_thoai") if cb else "",
                "ho_ten": cb.get("ho_ten") if cb else display_name,
                "co_quan": cb.get("co_quan") if cb else "Người dùng Zalo",
                "vai_tro": cb.get("vai_tro") if cb else "can_bo",
                "message_text": text,
                "attachment_names": "",
                "bot_reply": full_reply_content,
                "model_used": "Gemini/DeepSeek",
                "latency_ms": latency_ms,
                "rag_sources": json.dumps(rag_sources, ensure_ascii=False) if rag_sources else "",
            })
        except Exception as zlog_ex:
            logger.warning(f"Lỗi lưu nhật ký Zalo: {zlog_ex}")

    except Exception as ex:
        logger.exception(f"Lỗi xử lý sự kiện Zalo: {ex}")
        try:
            if chat_id:
                send_message(
                    chat_id,
                    f"⚠️ **HỆ THỐNG GẶP LỖI XỬ LÝ:** {str(ex)}\n\n"
                    "👉 Đồng chí vui lòng thử lại hoặc truy cập giao diện Web Công Hải Số để tải văn bản."
                )
        except Exception:
            pass



def _handle_admin_zalo_harness_command(text: str, reviewer_name: str = "Ngô Hoàng Việt") -> str:
    """Xử lý lệnh Zalo Admin `/duyet_tin` và `/tien_do` cho Hàng đợi Duyệt Tin nhắn 06 cơ quan."""
    from server.services import db_service, harness_service

    cmd = (text or "").strip()
    if cmd.lower().startswith("/tien_do"):
        camps = db_service.list_collection_campaigns(limit=3)
        if not camps:
            return "📋 Chưa có chiến dịch thu thập thông tin nào."
        cp = camps[0]
        board = harness_service.get_campaign_progress_board(cp["campaign_id"])
        s = board["summary"]
        lines = [
            f"📊 **TIẾN ĐỘ THU THẬP: {cp['ten_chien_dich']}**",
            f"• Hoàn thành: **{s['completed']}/{s['total']}** | Thiếu số liệu: **{s['partial_missing_info']}** | Chờ duyệt tin: **{s['pending_outbox_approvals']}**",
            f"• Chốt chặn UBND: {'✅ ĐÃ ĐỦ' if s['ready_to_synthesize'] else '⏳ CHƯA ĐỦ (' + ', '.join(s['missing_mandatory']) + ')'}",
            "",
        ]
        for t in board["targets"]:
            z_tag = "🟢Zalo" if t["zalo_linked"] else "⚪Chưa link"
            extra = f" (hẹn {t['hen_nhac_lai_luc']})" if t["hen_nhac_lai_luc"] else ""
            lines.append(f"- **[{t['co_quan_code']}]** {t['can_bo_ten']} ({z_tag}): **{t['trang_thai']}**{extra}")
        return "\n".join(lines)

    # /duyet_tin [ok <id|all> | sua <id> <nội dung> | huy <id> [lý do]]
    parts = cmd.split(maxsplit=3)
    if len(parts) == 1:
        pending = db_service.list_outbound_messages(status="PENDING_APPROVAL", limit=20)
        if not pending:
            return "✅ Hàng đợi duyệt tin nhắn Outbox hiện đang trống."
        lines = [f"📬 **HÀNG ĐỢI DUYỆT TIN NHẮN ({len(pending)} tin chờ duyệt):**", ""]
        for m in pending[:10]:
            preview = (m["draft_text"] or "").replace("\n", " ")[:120]
            lines.append(f"• **#{m['msg_id']}** [{m['co_quan_code']}] → {m['recipient_name']} ({m['msg_type']})\n  _{preview}..._")
        lines.extend([
            "",
            "👉 Lệnh nhanh:",
            "• `/duyet_tin ok <id>` hoặc `/duyet_tin ok all`",
            "• `/duyet_tin sua <id> <nội dung mới>`",
            "• `/duyet_tin huy <id> <lý do>`",
        ])
        return "\n".join(lines)

    sub = parts[1].lower()
    if sub == "ok" and len(parts) >= 3:
        target_arg = parts[2].lower()
        if target_arg == "all":
            pending = db_service.list_outbound_messages(status="PENDING_APPROVAL", limit=30)
            sent_n = manual_n = fail_n = 0
            for m in pending:
                r = harness_service.approve_and_send_outbound(m["msg_id"], approved_by=reviewer_name)
                if r.get("sent"):
                    sent_n += 1
                elif r.get("manual_send_required"):
                    manual_n += 1
                else:
                    fail_n += 1
            return f"✅ Đã duyệt hàng loạt: gửi Zalo **{sent_n}**, sẵn sàng copy gửi tay **{manual_n}**, lỗi/chặn **{fail_n}**."
        if target_arg.isdigit():
            r = harness_service.approve_and_send_outbound(int(target_arg), approved_by=reviewer_name)
            if r.get("sent"):
                return f"✅ Đã duyệt và gửi Zalo thành công tin **#{target_arg}**."
            if r.get("manual_send_required"):
                return f"✅ Đã duyệt tin **#{target_arg}** (người nhận chưa link Zalo — đồng chí copy gửi tay):\n\n{r.get('copy_text', '')}"
            return f"⚠️ Không gửi được tin #{target_arg}: {r.get('error', '')}"

    if sub == "sua" and len(parts) >= 4 and parts[2].isdigit():
        mid = int(parts[2])
        new_text = parts[3].strip()
        r = harness_service.approve_and_send_outbound(mid, approved_by=reviewer_name, edited_text=new_text)
        if r.get("success"):
            status_str = "đã gửi Zalo" if r.get("sent") else "đã duyệt (gửi tay vì chưa link Zalo)"
            return f"✅ Đã sửa, lưu học phong cách (Gold Diff) và {status_str} tin **#{mid}**."
        return f"⚠️ Lỗi duyệt sửa tin #{mid}: {r.get('error', '')}"

    if sub == "huy" and len(parts) >= 3 and parts[2].isdigit():
        mid = int(parts[2])
        reason = parts[3] if len(parts) >= 4 else "Admin huỷ qua Zalo"
        r = harness_service.reject_outbound_message(mid, reviewed_by=reviewer_name, reason=reason)
        return f"🗑️ Đã huỷ tin **#{mid}**." if r.get("success") else f"⚠️ {r.get('error', '')}"

    return "ℹ️ Cú pháp: `/duyet_tin`, `/duyet_tin ok <id|all>`, `/duyet_tin sua <id> <nội dung>`, `/duyet_tin huy <id>`, hoặc `/tien_do`."


@router.get("/zalo")
async def zalo_webhook_get():
    """Endpoint xác thực webhook (Health check)."""
    return {"status": "ok", "service": "Zalo Bot Webhook", "timestamp": int(time.time())}


@router.post("/zalo")
async def zalo_webhook_post(
    request: Request,
    background_tasks: BackgroundTasks,
    x_bot_api_secret_token: Optional[str] = Header(None, alias="X-Bot-Api-Secret-Token"),
):
    """
    Tiếp nhận Webhook từ Zalo Bot Platform.
    Kiểm tra Secret Token và đẩy việc xử lý vào BackgroundTasks.
    """
    try:
        # Kiểm tra token bảo mật nếu có cấu hình
        if ZALO_WEBHOOK_SECRET and x_bot_api_secret_token:
            if x_bot_api_secret_token != ZALO_WEBHOOK_SECRET:
                logger.warning("Secret token Zalo Webhook không khớp.")
                return JSONResponse(status_code=403, content={"status": "forbidden", "message": "Invalid secret token"})

        payload = await request.json()
        background_tasks.add_task(process_zalo_event, payload)
        return {"status": "received"}
    except Exception as ex:
        logger.error(f"Lỗi tiếp nhận payload webhook: {ex}")
        return JSONResponse(status_code=400, content={"status": "error", "message": str(ex)})
