# -*- coding: utf-8 -*-
"""
server/services/scheduler_service.py
====================================
Bộ lập lịch tự động (Autonomous Administrative Scheduler) cho Văn phòng Đảng uỷ xã Công Hải.
Hỗ trợ:
1. Cơ chế Khởi động bù (catch_up_missed_jobs): Chạy ngay khi máy tính bật lên lúc sáng, bù các lịch bị bỏ lỡ.
2. 07h30 Hàng ngày: Quét nhiệm vụ đến hạn hôm nay & ngày mai -> gửi thông báo đôn đốc (Digest Reminder).
3. 16h30 Hàng ngày: Cảnh báo nhiệm vụ quá hạn chưa hoàn thành cho Chánh Văn phòng & Thường trực.
4. 08h00 Sáng Thứ Sáu: Nhắc UBND xã và 08 thôn gửi Báo cáo tuần trước 11h00.
5. 08h00 Ngày 23 hàng tháng: Nhắc Bộ phận CĐS cập nhật số liệu NQ57 trước ngày 25.
6. Chống gửi lặp bằng khoá acquire_remind_lock trong CSDL SQLite WAL.
"""

import asyncio
from datetime import datetime, timedelta
from typing import Any, Dict, List, Optional

from server.config import ADMIN_ZALO_IDS, ENABLE_ZALO_REMINDERS
from server.logger import get_logger
from server.services import db_service
from server.services import zalo_api

logger = get_logger("scheduler_service")

# Biến cờ kiểm soát vòng lặp scheduler
_SCHEDULER_RUNNING = False
_SCHEDULER_TASK: Optional[asyncio.Task] = None


def _is_task_done(task: Dict[str, Any]) -> bool:
    """Chuẩn hoá kiểm tra nhiệm vụ đã hoàn thành (cả có dấu và không dấu)."""
    st = str(task.get("trang_thai") or "").strip().lower()
    return st in ("hoàn thành", "hoan_thanh", "done", "completed")


def _format_task_digest(agency_name: str, tasks: List[Dict[str, Any]], title: str) -> str:
    """Đóng gói danh sách nhiều việc thành một tin nhắn Digest duy nhất cho một cơ quan."""
    lines = [
        f"📋 **{title.upper()}**",
        f"🏛️ **Cơ quan:** {agency_name}",
        f"📅 **Thời gian:** {datetime.now().strftime('%d/%m/%Y %H:%M')}",
        "",
        f"Hiện có **{len(tasks)} đầu việc** cần lưu ý:",
    ]
    for idx, t in enumerate(tasks, 1):
        deadline = t.get("deadline_date", "Chưa rõ")
        nd = t.get("noi_dung_nhiem_vu", "")
        sh = t.get("so_hieu_vb", "")
        sh_str = f" (theo {sh})" if sh else ""
        lines.append(f"{idx}. **Hạn {deadline}:** {nd}{sh_str}")

    lines.append("")
    lines.append("👉 *Kính đề nghị đồng chí quan tâm chỉ đạo thực hiện đúng tiến độ.*")
    return "\n".join(lines)


async def check_morning_reminders() -> int:
    """Quét nhiệm vụ quá hạn & đến hạn trong ngày lúc 07h30 để gửi tổng hợp Zalo cho đ/c Việt và các cơ quan."""
    if not ENABLE_ZALO_REMINDERS:
        logger.debug("[Scheduler] ENABLE_ZALO_REMINDERS=False -> bỏ qua nhắc việc sáng.")
        return 0

    now = datetime.now()
    today_str = now.strftime("%Y-%m-%d")
    tomorrow_str = (now + timedelta(days=1)).strftime("%Y-%m-%d")

    active_tasks = [t for t in db_service.get_tasks(limit=300) if not _is_task_done(t)]
    overdue_tasks = [t for t in active_tasks if t.get("deadline_date") and t["deadline_date"] < today_str]
    due_today = [t for t in active_tasks if t.get("deadline_date") == today_str]
    due_tomorrow = [t for t in active_tasks if t.get("deadline_date") == tomorrow_str]
    due_tasks = due_today + due_tomorrow

    if not overdue_tasks and not due_tasks:
        logger.info("[Scheduler] Sáng nay không có nhiệm vụ nào quá hạn hoặc đến hạn cần nhắc.")
        return 0

    sent_count = 0

    # 1. Gửi Bản tin tổng hợp hằng ngày trực tiếp cho Admin (đ/c Việt)
    admin_key = f"MORNING_ADMIN_{today_str}"
    if ADMIN_ZALO_IDS and db_service.acquire_remind_lock(admin_key, None, None, "MORNING_ADMIN_DIGEST"):
        lines = [
            f"📋 **BẢN TIN SỔ NHIỆM VỤ SÁNG {now.strftime('%d/%m/%Y')}**",
            f"🚨 Quá hạn: **{len(overdue_tasks)}** | ⏰ Đến hạn hôm nay: **{len(due_today)}** | 📅 Ngày mai: **{len(due_tomorrow)}**",
            "",
        ]
        if overdue_tasks:
            lines.append("🚨 **NHIỆM VỤ QUÁ HẠN:**")
            for idx, t in enumerate(overdue_tasks[:10], 1):
                cq = t.get("co_quan_chu_tri", "")
                dl = t.get("deadline_date", "")
                sh = t.get("so_hieu_vb", "")
                nd = (t.get("noi_dung_nhiem_vu") or "")[:95]
                lines.append(f"{idx}. [{cq}] Hạn {dl} ({sh}): {nd}...")
            lines.append("")
        if due_today:
            lines.append("⏰ **ĐẾN HẠN TRONG NGÀY HÔM NAY:**")
            for idx, t in enumerate(due_today[:10], 1):
                cq = t.get("co_quan_chu_tri", "")
                sh = t.get("so_hieu_vb", "")
                nd = (t.get("noi_dung_nhiem_vu") or "")[:95]
                lines.append(f"{idx}. [{cq}] ({sh}): {nd}...")
            lines.append("")
        if due_tomorrow:
            lines.append("📅 **SẮP ĐẾN HẠN NGÀY MAI:**")
            for idx, t in enumerate(due_tomorrow[:5], 1):
                cq = t.get("co_quan_chu_tri", "")
                sh = t.get("so_hieu_vb", "")
                nd = (t.get("noi_dung_nhiem_vu") or "")[:85]
                lines.append(f"{idx}. [{cq}] ({sh}): {nd}...")

        admin_msg = "\n".join(lines).strip()
        for cid in ADMIN_ZALO_IDS:
            zalo_api.send_message(cid, admin_msg)
        logger.info(f"[Scheduler] Đã gửi Bản tin Sổ nhiệm vụ sáng cho Admin ({len(overdue_tasks)} quá hạn, {len(due_today)} hôm nay).")
        sent_count += 1

    # 2. Gom nhóm gửi nhắc cho các cơ quan có việc đến hạn hôm nay/ngày mai
    grouped: Dict[str, List[Dict[str, Any]]] = {}
    for t in due_tasks:
        cq_code = t.get("co_quan_chu_tri_code", "UBND")
        grouped.setdefault(cq_code, []).append(t)

    for cq_code, tasks in grouped.items():
        remind_key = f"MORNING_{today_str}_{cq_code}"
        if db_service.acquire_remind_lock(remind_key, None, None, "DUE_SOON"):
            cq_name = tasks[0].get("co_quan_chu_tri", cq_code)
            msg = _format_task_digest(cq_name, tasks, "Nhắc việc đến hạn trong ngày")

            cadres = db_service.get_cadres_by_agency(cq_code)
            for c in cadres:
                chat_id = c.get("zalo_chat_id")
                if chat_id and chat_id not in ADMIN_ZALO_IDS:
                    zalo_api.send_message(chat_id, msg)

            logger.info(f"[Scheduler] Đã gửi nhắc việc buổi sáng cho {cq_name} ({len(tasks)} việc).")
            sent_count += 1

    return sent_count


async def check_afternoon_overdue() -> int:
    """Quét các nhiệm vụ quá hạn & đến hạn hôm nay chưa hoàn thành lúc 16h30 chiều."""
    if not ENABLE_ZALO_REMINDERS:
        logger.debug("[Scheduler] ENABLE_ZALO_REMINDERS=False -> bỏ qua cảnh báo chiều.")
        return 0

    now = datetime.now()
    today_str = now.strftime("%Y-%m-%d")

    active_tasks = [t for t in db_service.get_tasks(limit=300) if not _is_task_done(t)]
    overdue_tasks = [
        t for t in active_tasks
        if t.get("deadline_date") and t["deadline_date"] <= today_str
    ]

    if not overdue_tasks:
        logger.info("[Scheduler] Chiều nay không có nhiệm vụ nào quá hạn hoặc tồn đọng trong ngày.")
        return 0

    remind_key = f"AFTERNOON_OVERDUE_{today_str}"
    if db_service.acquire_remind_lock(remind_key, None, None, "OVERDUE"):
        summary_lines = [
            "⚠️ **TỔNG HỢP NHIỆM VỤ QUÁ HẠN / ĐẾN HẠN CUỐI NGÀY**",
            f"📅 **Thời điểm:** {now.strftime('%d/%m/%Y %H:%M')}",
            f"Tổng số: **{len(overdue_tasks)} nhiệm vụ** chưa hoàn thành:",
            "",
        ]
        for idx, t in enumerate(overdue_tasks[:12], 1):
            cq = t.get("co_quan_chu_tri", "")
            dl = t.get("deadline_date", "")
            sh = t.get("so_hieu_vb", "")
            nd = (t.get("noi_dung_nhiem_vu") or "")[:95]
            tag = "🚨 Quá hạn" if dl < today_str else "⏰ Hạn hôm nay"
            summary_lines.append(f"{idx}. {tag} | [{cq}] Hạn {dl} ({sh}): {nd}...")

        summary_msg = "\n".join(summary_lines)

        # Gửi cho Admin (đ/c Việt) và Thường trực/Chánh VP (chống trùng chat_id)
        sent_ids = set()
        for cid in ADMIN_ZALO_IDS:
            if cid and cid not in sent_ids:
                zalo_api.send_message(cid, summary_msg)
                sent_ids.add(cid)

        leadership = db_service.get_leadership_cadres()
        for l in leadership:
            cid = l.get("zalo_chat_id")
            if cid and cid not in sent_ids:
                zalo_api.send_message(cid, summary_msg)
                sent_ids.add(cid)

        logger.info(f"[Scheduler] Đã cảnh báo {len(overdue_tasks)} nhiệm vụ quá hạn/đến hạn cuối ngày.")
        return 1

    return 0


async def check_friday_weekly_report(dot: int = 1) -> bool:
    """
    Nhắc nộp Báo cáo tuần vào Thứ Sáu hằng tuần:
    - dot=1 (10:00 sáng Thứ Sáu): Nhắc nộp báo cáo tuần đợt 1.
    - dot=2 (14:00 chiều Thứ Sáu): Nhắc nộp báo cáo tuần đợt 2.
    - dot=3 (15:00 chiều Thứ Sáu): Báo mốc tổng hợp Báo cáo tuần cho đ/c Việt.
    """
    if not ENABLE_ZALO_REMINDERS:
        return False

    now = datetime.now()
    if now.weekday() != 4:  # Thứ Sáu là 4 (Thứ Hai = 0)
        return False

    today_str = now.strftime("%Y-%m-%d")
    remind_key = f"FRIDAY_REPORT_DOT{dot}_{today_str}"

    if not db_service.acquire_remind_lock(remind_key, None, None, f"WEEKLY_REPORT_DOT{dot}"):
        return False

    if dot == 1:
        msg = (
            "📢 **NHẮC NỘP BÁO CÁO TUẦN (ĐỢT 1 — 10:00 THỨ SÁU)**\n\n"
            "Kính gửi các cơ quan chuyên môn và các Chi bộ trực thuộc:\n"
            "- Đề nghị UBND xã, Ban Xây dựng Đảng, UBKT, MTTQ và các Chi bộ trực thuộc "
            "hoàn thiện, gửi Báo cáo công tác tuần về Văn phòng Đảng uỷ **trước 14:30 chiều nay** "
            "để kịp tổng hợp lúc **15:00** báo cáo Thường trực Đảng uỷ.\n\n"
            "Trân trọng cảm ơn các đồng chí!"
        )
        cadres = db_service.get_all_can_bo(only_active=True)
        for c in cadres:
            cid = c.get("zalo_chat_id")
            if cid:
                zalo_api.send_message(cid, msg)
        logger.info("[Scheduler] Đã gửi nhắc Báo cáo tuần đợt 1 (10:00 Thứ Sáu).")
        return True

    if dot == 2:
        msg = (
            "⏰ **NHẮC NỘP BÁO CÁO TUẦN (ĐỢT 2 — 14:00 THỨ SÁU)**\n\n"
            "Kính nhắc các cơ quan, đơn vị chưa gửi Báo cáo công tác tuần: "
            "đề nghị gửi tệp báo cáo (.docx/.pdf) trước **15:00 chiều nay** để Văn phòng Đảng uỷ tổng hợp đúng hạn.\n"
            "Trân trọng!"
        )
        cadres = db_service.get_all_can_bo(only_active=True)
        for c in cadres:
            cid = c.get("zalo_chat_id")
            if cid:
                zalo_api.send_message(cid, msg)
        logger.info("[Scheduler] Đã gửi nhắc Báo cáo tuần đợt 2 (14:00 Thứ Sáu).")
        return True

    if dot == 3:
        msg = (
            "📊 **MỐC 15:00 THỨ SÁU — TỔNG HỢP BÁO CÁO TUẦN**\n\n"
            f"Kính báo đồng chí Ngô Hoàng Việt: Đã đến **15:00 ngày {now.strftime('%d/%m/%Y')}** — "
            "mốc tổng hợp Báo cáo công tác tuần của Đảng uỷ xã.\n"
            "👉 Đồng chí kiểm tra thư mục báo cáo thu thập và kích hoạt tổng hợp bản dự thảo `.docx` chuẩn 05-HD/VPTW."
        )
        for cid in ADMIN_ZALO_IDS:
            zalo_api.send_message(cid, msg)
        logger.info("[Scheduler] Đã gửi thông báo mốc 15:00 tổng hợp Báo cáo tuần cho đ/c Việt.")
        return True

    return False


async def check_monthly_cds_report() -> bool:
    """Nhắc nhở cập nhật số liệu Chuyển đổi số & NQ57 vào ngày 23 hàng tháng."""
    now = datetime.now()
    if now.day != 23:
        return False

    today_str = now.strftime("%Y-%m-%d")
    remind_key = f"MONTHLY_CDS_{today_str}"

    if db_service.acquire_remind_lock(remind_key, None, None, "MONTHLY_25"):
        msg = (
            "🚀 **NHẮC VIỆC: CẬP NHẬT SỐ LIỆU CHUYỂN ĐỔI SỐ (NQ 57-NQ/TW)**\n\n"
            "Kính gửi Tổ Chuyên trách Chuyển đổi số & Đề án 06 xã Công Hải:\n"
            "- Đề nghị các đồng chí rà soát, cập nhật số liệu tiến độ các chỉ tiêu lên hệ thống **theodoinq.dcs.vn**;\n"
            "- Xử lý dứt điểm các kiến nghị trên cổng **pakn.nq57.vn** trước hạn chót **ngày 25 hàng tháng**.\n\n"
            "Văn phòng Đảng uỷ trân trọng thông báo."
        )
        cadres = db_service.get_cadres_by_agency("VPDU") + db_service.get_cadres_by_agency("UBND")
        for c in cadres:
            cid = c.get("zalo_chat_id")
            if cid:
                zalo_api.send_message(cid, msg)

        logger.info("[Scheduler] Đã gửi thông báo nhắc số liệu CĐS ngày 23.")
        return True

    return False


async def check_nightly_backup() -> bool:
    """Sao lưu CSDL tự động lúc 01h00 đêm và đẩy lên Google Drive."""
    now = datetime.now()
    today_str = now.strftime("%Y-%m-%d")
    remind_key = f"NIGHTLY_BACKUP_{today_str}"

    if not db_service.acquire_remind_lock(remind_key, None, None, "BACKUP"):
        logger.debug(f"[Scheduler] Bản sao lưu đêm {today_str} đã được thực hiện trước đó.")
        return False

    logger.info(f"[Scheduler] Bắt đầu tác vụ Sao lưu CSDL Đêm ({today_str})...")
    try:
        from server.services.backup_service import perform_full_backup
        res = await asyncio.to_thread(perform_full_backup, upload_gdrive=True, retention_days=30)
        logger.info(f"[Scheduler] Sao lưu đêm hoàn tất thành công: {res['filename']} ({res['size_mb']} MB)")
        return True
    except Exception as ex:
        logger.error(f"[Scheduler] Thất bại khi thực hiện sao lưu đêm: {ex}")
        return False


async def catch_up_missed_jobs():
    """
    CƠ CHẾ KHỞI ĐỘNG BÙ (CATCH-UP):
    Khi bật máy lúc 08h30 sáng (hoặc sau khi khởi động server),
    hệ thống lập tức quét xem sáng nay đã gửi nhắc việc chưa; nếu chưa thì bù ngay!
    """
    logger.info("[Scheduler] Bắt đầu kiểm tra và thực hiện khởi động bù (catch-up)...")
    try:
        now = datetime.now()
        # 0. Nếu bật máy sau 01h00 sáng, bù sao lưu CSDL đêm nếu chưa chạy
        if now.hour >= 1:
            await check_nightly_backup()

        # 1. Nếu bật máy sau 07h30 sáng, bù nhắc việc sáng
        if now.hour >= 7:
            await check_morning_reminders()

        # 2. Nếu là Thứ Sáu: bù nhắc báo cáo tuần theo khung 10:00, 14:00, 15:00
        if now.weekday() == 4:
            if now.hour >= 10:
                await check_friday_weekly_report(dot=1)
            if now.hour >= 14:
                await check_friday_weekly_report(dot=2)
            if now.hour >= 15:
                await check_friday_weekly_report(dot=3)

        # 3. Nếu là ngày 23 và bật máy sau 08h00, bù nhắc CĐS
        if now.day == 23 and now.hour >= 8:
            await check_monthly_cds_report()

        # 4. Nếu bật máy sau 16h30 chiều, bù cảnh báo quá hạn
        if now.hour >= 16 and now.minute >= 30 or now.hour >= 17:
            await check_afternoon_overdue()

        logger.info("[Scheduler] Khởi động bù hoàn tất thành công.")
    except Exception as ex:
        logger.warning(f"[Scheduler] Lỗi trong quá trình khởi động bù: {ex}")


async def _scheduler_loop():
    """Vòng lặp chạy nền định kỳ mỗi 60 giây kiểm tra các mốc thời gian."""
    global _SCHEDULER_RUNNING
    _SCHEDULER_RUNNING = True

    # 1. Chạy khởi động bù ngay khi khởi động
    await catch_up_missed_jobs()

    logger.info("[Scheduler] Bộ hẹn giờ tự động đã kích hoạt và đang giám sát...")
    while _SCHEDULER_RUNNING:
        try:
            now = datetime.now()
            current_hm = now.strftime("%H:%M")

            # 01h00 đêm: Tự động sao lưu CSDL đêm lên Google Drive
            if current_hm == "01:00":
                await check_nightly_backup()

            # 07h30 sáng: Tổng hợp nhiệm vụ quá hạn & đến hạn trong ngày
            if current_hm == "07:30":
                await check_morning_reminders()

            # 08h00 ngày 23: Nhắc số liệu CĐS NQ57
            if current_hm == "08:00":
                await check_monthly_cds_report()

            # 10h00 sáng Thứ Sáu: Nhắc Báo cáo tuần đợt 1
            if current_hm == "10:00":
                await check_friday_weekly_report(dot=1)

            # 14h00 chiều Thứ Sáu: Nhắc Báo cáo tuần đợt 2
            if current_hm == "14:00":
                await check_friday_weekly_report(dot=2)

            # 15h00 chiều Thứ Sáu: Mốc tổng hợp Báo cáo tuần gửi Zalo đ/c Việt
            if current_hm == "15:00":
                await check_friday_weekly_report(dot=3)

            # 16h30 chiều: Tổng hợp nhiệm vụ quá hạn & tồn đọng cuối ngày
            if current_hm == "16:30":
                await check_afternoon_overdue()

        except Exception as ex:
            logger.error(f"[Scheduler] Lỗi trong vòng lặp scheduler: {ex}")

        # Ngủ 60 giây trước lần kiểm tra tiếp theo
        await asyncio.sleep(60)


def start_scheduler():
    """Khởi động bộ lập lịch nền (gắn vào FastAPI startup event)."""
    global _SCHEDULER_TASK
    if _SCHEDULER_TASK is None or _SCHEDULER_TASK.done():
        _SCHEDULER_TASK = asyncio.create_task(_scheduler_loop())
        logger.info("[Scheduler] Đã đăng ký tác vụ nền cho Bộ hẹn giờ tự động.")


def stop_scheduler():
    """Dừng bộ lập lịch khi server tắt."""
    global _SCHEDULER_RUNNING, _SCHEDULER_TASK
    _SCHEDULER_RUNNING = False
    if _SCHEDULER_TASK:
        _SCHEDULER_TASK.cancel()
        _SCHEDULER_TASK = None
        logger.info("[Scheduler] Đã dừng Bộ hẹn giờ tự động.")

