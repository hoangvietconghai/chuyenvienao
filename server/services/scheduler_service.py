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

from server.config import ADMIN_ZALO_IDS, ENABLE_ZALO_REMINDERS, HARNESS_APPROVAL_MODE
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
                    if HARNESS_APPROVAL_MODE == "STRICT_ALL":
                        db_service.enqueue_outbound_message({
                            "idempotency_key": f"SCHED_{remind_key}_{c.get('can_bo_id', '')}",
                            "co_quan_code": cq_code,
                            "can_bo_id": c.get("can_bo_id", ""),
                            "recipient_name": c.get("ho_ten", ""),
                            "zalo_chat_id": chat_id,
                            "msg_type": "REMINDER",
                            "draft_text": msg,
                            "status": "PENDING_APPROVAL",
                            "expires_at": (now + timedelta(hours=12)).strftime("%Y-%m-%d %H:%M:%S"),
                        })
                    else:
                        zalo_api.send_message(chat_id, msg)

            logger.info(f"[Scheduler] Đã xử lý nhắc việc buổi sáng cho {cq_name} ({len(tasks)} việc, mode={HARNESS_APPROVAL_MODE}).")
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
        if HARNESS_APPROVAL_MODE == "STRICT_ALL":
            from server.services import harness_service
            week_num = now.isocalendar()[1]
            res = harness_service.create_campaign_and_draft_outbox(
                ten_chien_dich=f"Báo cáo công tác tuần {week_num} năm {now.year}",
                loai="BC_TUAN",
                han_chot=f"14:30 ngày {now.strftime('%d/%m/%Y')}",
                mo_ta_yeu_cau="Tổng hợp kết quả công tác trong tuần và nhiệm vụ trọng tâm tuần tới của 06 cơ quan.",
                approval_mode="STRICT_ALL",
                created_by="Scheduler VPĐU",
            )
            harness_service.notify_admin_zalo(
                f"📋 **[ĐỢT THU BÁO CÁO TUẦN {week_num} — CHỜ DUYỆT TIN NHẮN]**\n"
                f"Đã soạn sẵn **{res.get('outbox_count', 0)} bản nháp tin nhắn** cho 06 cơ quan "
                f"(UBND, BXDĐ, UBKT, MTTQ, CAX, QSX) vào Hàng đợi Duyệt.\n"
                f"👉 Đồng chí duyệt ngay trên **Antigravity** hoặc gõ **`/duyet_tin`** tại đây."
            )
            logger.info(f"[Scheduler] Đã tạo chiến dịch BC tuần {week_num} và xếp Outbox chờ duyệt (STRICT_ALL).")
            return True

        msg = (
            "📢 **NHẮC NỘP BÁO CÁO TUẦN (ĐỢT 1 — 10:00 THỨ SÁU)**\n\n"
            "Kính gửi 06 cơ quan chuyên môn và lực lượng vũ trang xã:\n"
            "- Đề nghị UBND xã, Ban Xây dựng Đảng, UBKT, MTTQ, Công an xã và Ban CHQS xã "
            "hoàn thiện, gửi Báo cáo công tác tuần về Văn phòng Đảng uỷ **trước 14:30 chiều nay** "
            "để kịp tổng hợp lúc **15:00** báo cáo Thường trực Đảng uỷ.\n\n"
            "Trân trọng cảm ơn các đồng chí!"
        )
        for c in db_service.get_agency_liaisons():
            cid = c.get("zalo_chat_id")
            if cid:
                zalo_api.send_message(cid, msg)
        logger.info("[Scheduler] Đã gửi nhắc Báo cáo tuần đợt 1 cho 06 cơ quan (10:00 Thứ Sáu).")
        return True

    if dot == 2:
        if HARNESS_APPROVAL_MODE == "STRICT_ALL":
            from server.services import harness_service
            active_camps = db_service.list_collection_campaigns(trang_thai="DANG_THU", limit=5)
            queued = 0
            for cp in active_camps:
                if cp.get("loai") == "BC_TUAN":
                    for t in db_service.list_collection_targets(cp["campaign_id"]):
                        if t["trang_thai"] in ("DA_HOI", "CHO_DUYET_GUI", "CHUA_HOI"):
                            cadre = db_service.get_can_bo_with_context(t["can_bo_id"]) or {"ho_ten": t.get("can_bo_ten", "")}
                            draft = harness_service.draft_agency_request_message(
                                campaign=cp,
                                co_quan_code=t["co_quan_code"],
                                cadre_ctx=cadre,
                                magic_token=t.get("magic_token") or "",
                                msg_type="REMINDER",
                            )
                            idem = harness_service._make_idempotency_key(cp["campaign_id"], t["co_quan_code"], "FRI_DOT2", today_str)
                            created, _ = db_service.enqueue_outbound_message({
                                "idempotency_key": idem,
                                "campaign_id": cp["campaign_id"],
                                "target_id": t["target_id"],
                                "co_quan_code": t["co_quan_code"],
                                "can_bo_id": t["can_bo_id"],
                                "recipient_name": cadre.get("ho_ten", ""),
                                "zalo_chat_id": cadre.get("zalo_chat_id") or "",
                                "msg_type": "REMINDER",
                                "draft_text": draft,
                                "status": "PENDING_APPROVAL",
                                "expires_at": (now + timedelta(hours=6)).strftime("%Y-%m-%d %H:%M:%S"),
                            })
                            if created:
                                queued += 1
                    break
            if queued:
                harness_service.notify_admin_zalo(
                    f"⏰ **NHẮC BÁO CÁO TUẦN ĐỢT 2 (14:00):** Đã xếp **{queued} tin nhắc** cho các cơ quan chưa nộp vào Hàng đợi Duyệt (`/duyet_tin`)."
                )
            return True

        msg = (
            "⏰ **NHẮC NỘP BÁO CÁO TUẦN (ĐỢT 2 — 14:00 THỨ SÁU)**\n\n"
            "Kính nhắc các cơ quan chưa gửi Báo cáo công tác tuần: "
            "đề nghị gửi tệp báo cáo (.docx/.pdf) trước **15:00 chiều nay** để Văn phòng Đảng uỷ tổng hợp đúng hạn.\n"
            "Trân trọng!"
        )
        for c in db_service.get_agency_liaisons():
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
        seen_ids = set()
        for c in cadres:
            cid = c.get("zalo_chat_id")
            if not cid or cid in seen_ids:
                continue
            seen_ids.add(cid)
            if HARNESS_APPROVAL_MODE == "STRICT_ALL" and cid not in ADMIN_ZALO_IDS:
                db_service.enqueue_outbound_message({
                    "idempotency_key": f"SCHED_{remind_key}_{c.get('can_bo_id', '')}",
                    "co_quan_code": c.get("co_quan_code") or "UBND",
                    "can_bo_id": c.get("can_bo_id", ""),
                    "recipient_name": c.get("ho_ten", ""),
                    "zalo_chat_id": cid,
                    "msg_type": "REMINDER",
                    "draft_text": msg,
                    "status": "PENDING_APPROVAL",
                    "expires_at": (now + timedelta(hours=24)).strftime("%Y-%m-%d %H:%M:%S"),
                })
            else:
                zalo_api.send_message(cid, msg)

        logger.info(f"[Scheduler] Đã xử lý thông báo nhắc số liệu CĐS ngày 23 (mode={HARNESS_APPROVAL_MODE}).")
        return True

    return False


async def check_nightly_backup() -> bool:
    """Sao lưu CSDL tự động 2 tầng lúc 01h00 đêm (Full cục bộ + Operational siêu nhẹ lên Google Drive)."""
    now = datetime.now()
    today_str = now.strftime("%Y-%m-%d")
    remind_key = f"NIGHTLY_BACKUP_{today_str}"

    if not db_service.acquire_remind_lock(remind_key, None, None, "BACKUP"):
        logger.debug(f"[Scheduler] Bản sao lưu đêm {today_str} đã được thực hiện trước đó.")
        return False

    logger.info(f"[Scheduler] Bắt đầu tác vụ Sao lưu CSDL Đêm ({today_str})...")
    try:
        from server.services.backup_service import perform_full_backup
        res = await asyncio.to_thread(
            perform_full_backup,
            upload_gdrive=True,
            retention_days=14,
            offsite_mode="operational",
        )
        logger.info(
            f"[Scheduler] Sao lưu đêm hoàn tất: Full={res['filename']} ({res['size_mb']} MB), "
            f"Ops={res.get('ops_filename')} ({res.get('ops_size_kb')} KB)"
        )
        return True
    except Exception as ex:
        logger.error(f"[Scheduler] Thất bại khi thực hiện sao lưu đêm: {ex}")
        return False


async def check_nightly_memory_consolidation() -> Dict[str, Any]:
    """Chạy tổng hợp Sleep-Time Compute lúc 01h30 đêm (sau backup 01h00), không ping Zalo ban đêm."""
    now = datetime.now()
    today_str = now.strftime("%Y-%m-%d")
    remind_key = f"NIGHTLY_SLEEP_CONSOLIDATION_{today_str}"

    if not db_service.acquire_remind_lock(remind_key, None, None, "SLEEP_CONSOLIDATION"):
        logger.debug(f"[Scheduler] Tác vụ Sleep-Time Compute đêm {today_str} đã chạy trước đó.")
        return {"ok": True, "skipped": True, "reason": "already_ran"}

    logger.info(f"[Scheduler] Bắt đầu Sleep-Time Compute ({today_str})...")
    try:
        from server.services import memory_consolidator
        res = await asyncio.to_thread(
            memory_consolidator.run_sleep_consolidation,
            days=30,
            min_evidence=2,
            run_decay=True,
            decay_inactive_days=180,
        )
        logger.info(
            f"[Scheduler] Sleep-Time Compute hoàn tất: "
            f"tạo={res['proposals_created']}, cập nhật={res['proposals_updated']}, chờ duyệt={res['pending_total']}"
        )
        return res
    except Exception as ex:
        logger.error(f"[Scheduler] Lỗi khi chạy Sleep-Time Compute: {ex}")
        return {"ok": False, "error": str(ex)}


async def check_learning_proposals_digest() -> bool:
    """Gửi tóm tắt đề xuất tự học chờ duyệt cho Admin lúc 08h15 sáng (chỉ khi có mục mới trong 24h hoặc sáng Thứ Bảy)."""
    if not ENABLE_ZALO_REMINDERS or not ADMIN_ZALO_IDS:
        return False

    now = datetime.now()
    today_str = now.strftime("%Y-%m-%d")
    try:
        from server.services import memory_consolidator
        pending = await asyncio.to_thread(
            memory_consolidator.list_proposals,
            status="PENDING_REVIEW",
            limit=8,
        )
    except Exception as ex:
        logger.error(f"[Scheduler] Lỗi đọc đề xuất tự học: {ex}")
        return False

    if not pending:
        return False

    is_saturday = now.weekday() == 5
    cutoff = now - timedelta(hours=24)
    has_recent = False
    for p in pending:
        ts_raw = str(p.get("updated_at") or p.get("created_at") or "").strip()
        try:
            ts_dt = datetime.strptime(ts_raw[:19], "%Y-%m-%d %H:%M:%S")
            if ts_dt >= cutoff:
                has_recent = True
                break
        except Exception:
            has_recent = True
            break

    if not (is_saturday or has_recent):
        return False

    remind_key = f"LEARNING_DIGEST_{today_str}"
    if not db_service.acquire_remind_lock(remind_key, None, None, "LEARNING_DIGEST"):
        return False

    msg = memory_consolidator.format_proposals_zalo_message(pending)
    for cid in ADMIN_ZALO_IDS:
        if cid:
            zalo_api.send_message(cid, msg)
    logger.info(f"[Scheduler] Đã gửi Digest đề xuất tự học ({len(pending)} mục) cho Admin.")
    return True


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

        # 0.5 Nếu bật máy sau 01h30 sáng, bù tổng hợp Sleep-Time Compute nếu chưa chạy
        if (now.hour == 1 and now.minute >= 30) or now.hour >= 2:
            await check_nightly_memory_consolidation()

        # 1. Nếu bật máy sau 07h30 sáng, bù nhắc việc sáng
        if now.hour >= 7:
            await check_morning_reminders()

        # 1.5 Nếu bật máy sau 08h15 sáng, bù gửi Digest đề xuất tự học cho Admin
        if (now.hour == 8 and now.minute >= 15) or now.hour >= 9:
            await check_learning_proposals_digest()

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


async def check_harness_promised_reminders() -> int:
    """
    Chạy định kỳ mỗi 15 phút:
    1. Hết hạn các tin chờ duyệt đã quá `expires_at` để tránh gửi tin lỗi thời.
    2. Quét các cơ quan đã hẹn giờ (`DA_HEN_GIO`) tới mốc `hen_nhac_lai_luc` -> tạo nháp nhắc lại vào Outbox.
    """
    now = datetime.now()
    now_iso = now.strftime("%Y-%m-%d %H:%M:%S")
    now_hm = now.strftime("%Y-%m-%d %H:%M")

    expired = db_service.expire_stale_outbound_messages(now_iso)
    if expired:
        logger.info(f"[Scheduler] Đã chuyển EXPIRED cho {expired} tin nhắn Outbox quá hạn.")

    from server.services import harness_service

    queued = 0
    for cp in db_service.list_collection_campaigns(trang_thai="DANG_THU", limit=10):
        for t in db_service.list_collection_targets(cp["campaign_id"]):
            promised = (t.get("hen_nhac_lai_luc") or "").strip()
            if t["trang_thai"] == "DA_HEN_GIO" and promised and promised <= now_hm:
                cadre = db_service.get_can_bo_with_context(t["can_bo_id"]) or {"ho_ten": t.get("can_bo_ten", "")}
                draft = harness_service.draft_agency_request_message(
                    campaign=cp,
                    co_quan_code=t["co_quan_code"],
                    cadre_ctx=cadre,
                    magic_token=t.get("magic_token") or "",
                    msg_type="REMINDER",
                )
                idem = harness_service._make_idempotency_key(cp["campaign_id"], t["co_quan_code"], "PROMISED_DUE", promised)
                created, qrow = db_service.enqueue_outbound_message({
                    "idempotency_key": idem,
                    "campaign_id": cp["campaign_id"],
                    "target_id": t["target_id"],
                    "co_quan_code": t["co_quan_code"],
                    "can_bo_id": t["can_bo_id"],
                    "recipient_name": cadre.get("ho_ten", ""),
                    "zalo_chat_id": cadre.get("zalo_chat_id") or "",
                    "msg_type": "REMINDER",
                    "draft_text": draft,
                    "status": "PENDING_APPROVAL",
                    "expires_at": (now + timedelta(hours=12)).strftime("%Y-%m-%d %H:%M:%S"),
                })
                if created:
                    queued += 1
                    harness_service.notify_admin_zalo(
                        f"⏰ **[ĐẾN GIỜ HẸN CỦA {t['co_quan_code']}]**\n"
                        f"Đầu mối **{cadre.get('ho_ten')}** hẹn gửi lúc {promised} (chiến dịch: {cp['ten_chien_dich']}).\n"
                        f"👉 Đã xếp tin nhắc **#{qrow['msg_id']}** vào Hàng đợi Duyệt (`/duyet_tin`)."
                    )
    return queued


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

            # 01h30 đêm: Tổng hợp Sleep-Time Compute & dọn trí nhớ cũ (không ping ban đêm)
            if current_hm == "01:30":
                await check_nightly_memory_consolidation()

            # 07h30 sáng: Tổng hợp nhiệm vụ quá hạn & đến hạn trong ngày
            if current_hm == "07:30":
                await check_morning_reminders()

            # 08h15 sáng: Gửi Digest đề xuất tự học chờ duyệt cho Admin (khi có mục mới hoặc Thứ Bảy)
            if current_hm == "08:15":
                await check_learning_proposals_digest()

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

            # Mỗi 15 phút: kiểm tra hẹn giờ nhắc lại của Agent Harness & hết hạn Outbox
            if now.minute in (0, 15, 30, 45):
                await check_harness_promised_reminders()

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

