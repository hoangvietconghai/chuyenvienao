# -*- coding: utf-8 -*-
"""
server/routers/intake.py
========================
Cổng Nộp Nhanh 1 Chạm (Magic Link `/nop/{magic_token}`) cho 06 cơ quan chuyên môn cấp xã:
- Giải quyết triệt để hạn chế không hỗ trợ `getFile` của Zalo Bot Platform (gói BASIC).
- Giao diện di động siêu nhẹ, KHÔNG cần đăng nhập / KHÔNG cần OTP; bảo vệ bằng token 128-bit có hạn 72h.
- Hỗ trợ: (1) Tải tệp .docx/.pdf/.xlsx/ảnh chụp; (2) Gõ tóm tắt nhanh; (3) Bấm 1 nút "Không phát sinh".
- Tự động chạy `doc_reader` + `Secret Gatekeeper` + `Rubric Validator` + lưu Google Drive.
"""

from __future__ import annotations

import html
import json
import shutil
import tempfile
from datetime import datetime
from pathlib import Path
from typing import Optional

from fastapi import APIRouter, File, Form, HTTPException, UploadFile
from fastapi.responses import HTMLResponse
from starlette.concurrency import run_in_threadpool

from server.config import FOLDER_BAO_CAO_CO_SO, GDRIVE_URGENT_FOLDER_ID
from server.logger import get_logger
from server.services import db_service, intake_analyzer

logger = get_logger("router_intake")
router = APIRouter(tags=["Magic Link Intake"])

_ALLOWED_EXTS = {".docx", ".doc", ".pdf", ".xlsx", ".xls", ".txt", ".jpg", ".jpeg", ".png", ".webp", ".m4a", ".mp3", ".ogg", ".wav"}


def _validate_token_and_load(magic_token: str):
    target = db_service.get_collection_target_by_token(magic_token)
    if not target:
        raise HTTPException(status_code=404, detail="Đường dẫn nộp thông tin không tồn tại hoặc đã bị thu hồi.")

    exp = (target.get("magic_token_expires_at") or "").strip()
    if exp and datetime.now().strftime("%Y-%m-%d %H:%M:%S") > exp:
        raise HTTPException(status_code=410, detail="Đường dẫn nộp thông tin đã hết hạn. Vui lòng liên hệ Văn phòng Đảng uỷ.")

    campaign = db_service.get_collection_campaign(target["campaign_id"])
    if not campaign or campaign.get("trang_thai") == "DA_DONG":
        raise HTTPException(status_code=410, detail="Chiến dịch thu thập đã kết thúc.")

    cadre = db_service.get_can_bo_with_context(target["can_bo_id"]) or {"ho_ten": "Đồng chí"}
    return target, campaign, cadre


def _render_page(title: str, body_html: str) -> HTMLResponse:
    page = f"""<!DOCTYPE html>
<html lang="vi">
<head>
<meta charset="utf-8" />
<meta name="viewport" content="width=device-width, initial-scale=1" />
<title>{html.escape(title)}</title>
<style>
  body {{ font-family: -apple-system, BlinkMacSystemFont, 'Segoe UI', Roboto, sans-serif; background:#f4f6f9; color:#1f2937; margin:0; padding:16px; }}
  .card {{ max-width:620px; margin:12px auto; background:#fff; border-radius:14px; padding:22px; box-shadow:0 4px 18px rgba(0,0,0,0.08); }}
  h1 {{ font-size:19px; color:#b91c1c; margin:0 0 6px; }}
  .sub {{ font-size:13px; color:#4b5563; margin-bottom:16px; }}
  .box {{ background:#fef2f2; border-left:4px solid #b91c1c; padding:10px 12px; border-radius:8px; font-size:13px; margin:12px 0; }}
  .rubric {{ background:#f8fafc; border:1px solid #e2e8f0; border-radius:10px; padding:12px; margin:12px 0; font-size:13px; }}
  .rubric ul {{ margin:6px 0 0 18px; padding:0; }}
  label {{ display:block; font-weight:600; font-size:14px; margin:14px 0 6px; }}
  input[type=file], textarea {{ width:100%; box-sizing:border-box; border:1px solid #cbd5e1; border-radius:8px; padding:10px; font-size:14px; }}
  textarea {{ min-height:110px; resize:vertical; }}
  .btn-row {{ display:flex; gap:10px; margin-top:16px; flex-wrap:wrap; }}
  button {{ flex:1; min-width:160px; padding:12px 16px; border:none; border-radius:9px; font-size:15px; font-weight:600; cursor:pointer; }}
  .btn-primary {{ background:#b91c1c; color:#fff; }}
  .btn-secondary {{ background:#e2e8f0; color:#1e293b; }}
  .ok {{ background:#ecfdf5; border-left:4px solid #059669; padding:14px; border-radius:8px; color:#065f46; }}
  .warn {{ background:#fffbeb; border-left:4px solid #d97706; padding:14px; border-radius:8px; color:#92400e; }}
</style>
</head>
<body>
  <div class="card">{body_html}</div>
</body>
</html>"""
    return HTMLResponse(content=page)


@router.get("/nop/{magic_token}", response_class=HTMLResponse)
async def get_magic_intake_form(magic_token: str):
    target, campaign, cadre = await run_in_threadpool(_validate_token_and_load, magic_token)
    try:
        rubric = json.loads(target.get("rubric_json") or "[]")
    except Exception:
        rubric = []
    rubric_html = "".join(f"<li>{html.escape(r.get('label', ''))}</li>" for r in rubric)
    status_badge = html.escape(target.get("trang_thai", ""))

    body = f"""
      <h1>VĂN PHÒNG ĐẢNG UỶ XÃ CÔNG HẢI</h1>
      <div class="sub">Cổng tiếp nhận nhanh thông tin — <b>{html.escape(target.get('co_quan_name', ''))}</b> ({html.escape(cadre.get('ho_ten', ''))})</div>
      <div class="box">
        <b>Nội dung:</b> {html.escape(campaign.get('ten_chien_dich', ''))}<br/>
        <b>Hạn gửi:</b> {html.escape(campaign.get('han_chot') or 'Theo thông báo')}<br/>
        <b>Trạng thái hiện tại:</b> {status_badge}
      </div>
      {"<div class='rubric'><b>Nội dung trọng tâm gợi ý:</b><ul>" + rubric_html + "</ul></div>" if rubric_html else ""}
      <form method="post" action="/nop/{html.escape(magic_token)}" enctype="multipart/form-data">
        <label for="file">1. Tải tệp báo cáo (.docx, .pdf, .xlsx, ảnh chụp hoặc ghi âm):</label>
        <input type="file" id="file" name="file" />
        <label for="summary_text">2. Hoặc gõ nhanh nội dung tóm tắt / số liệu:</label>
        <textarea id="summary_text" name="summary_text" placeholder="Nhập ngắn gọn kết quả nổi bật, số liệu chính hoặc kiến nghị của cơ quan..."></textarea>
        <div class="box" style="background:#fffbeb;border-left-color:#d97706;font-size:12px;">
          ⚠️ <b>Lưu ý bảo mật:</b> Tuyệt đối không tải lên hoặc nhập văn bản/thông tin có độ <b>MẬT</b>.
        </div>
        <div class="btn-row">
          <button type="submit" name="action" value="submit" class="btn-primary">Gửi báo cáo ngay</button>
          <button type="submit" name="action" value="no_incident" class="btn-secondary">Kỳ này không phát sinh</button>
        </div>
      </form>
    """
    return _render_page(f"Nộp nhanh — {target.get('co_quan_name', '')}", body)


@router.post("/nop/{magic_token}", response_class=HTMLResponse)
async def post_magic_intake_form(
    magic_token: str,
    summary_text: str = Form(default=""),
    action: str = Form(default="submit"),
    file: Optional[UploadFile] = File(default=None),
):
    target, campaign, cadre = await run_in_threadpool(_validate_token_and_load, magic_token)

    if action == "no_incident":
        res = await run_in_threadpool(
            lambda: intake_analyzer.analyze_inbound_reply(
                target=target,
                raw_text="Không phát sinh vụ việc mới trong kỳ báo cáo.",
                source_channel="magic_link",
            )
        )
        return _render_page(
            "Đã ghi nhận",
            f"<h1>Đã tiếp nhận thành công</h1><div class='ok'>{html.escape(res.get('reply_to_sender', ''))}</div>",
        )

    saved_path: Optional[Path] = None
    extracted_text = ""
    orig_name = ""

    if file and file.filename:
        orig_name = Path(file.filename).name
        ext = Path(orig_name).suffix.lower()
        if ext not in _ALLOWED_EXTS:
            raise HTTPException(status_code=400, detail=f"Định dạng tệp '{ext}' chưa được hỗ trợ.")

        tmp_dir = Path(tempfile.mkdtemp())
        try:
            tmp_file = tmp_dir / orig_name
            content = await file.read()
            if len(content) > 25 * 1024 * 1024:
                raise HTTPException(status_code=413, detail="Tệp vượt quá giới hạn 25 MB.")
            tmp_file.write_bytes(content)

            # Kiểm tra MẬT trước khi lưu lâu dài
            if ext in (".m4a", ".mp3", ".ogg", ".wav"):
                _, extracted_text = await run_in_threadpool(intake_analyzer.transcribe_audio_with_gemini, str(tmp_file))
            else:
                from scripts.doc_reader import extract_document_text
                read_res = await run_in_threadpool(extract_document_text, str(tmp_file))
                extracted_text = (read_res.get("text") or "") if isinstance(read_res, dict) else str(read_res or "")

            if intake_analyzer._contains_secret(extracted_text + "\n" + summary_text):
                res = await run_in_threadpool(
                    lambda: intake_analyzer.analyze_inbound_reply(
                        target=target,
                        raw_text=summary_text,
                        extracted_file_text=extracted_text,
                        source_channel="magic_link",
                    )
                )
                return _render_page(
                    "Chặn bảo mật",
                    f"<h1>Từ chối tiếp nhận (Bảo mật)</h1><div class='warn'>{html.escape(res.get('reply_to_sender', ''))}</div>",
                )

            # Lưu tệp sạch vào kho bao_cao_co_so/harness/<campaign_id>/
            dest_dir = FOLDER_BAO_CAO_CO_SO / "harness" / target["campaign_id"]
            dest_dir.mkdir(parents=True, exist_ok=True)
            safe_fname = f"{target['co_quan_code']}_{datetime.now().strftime('%Y%m%d_%H%M%S')}_{orig_name}"
            saved_path = dest_dir / safe_fname
            shutil.copy2(tmp_file, saved_path)

            # Sao lưu ngầm lên Google Drive (nếu có cấu hình)
            try:
                from server.services.gdrive_service import upload_to_gdrive
                await run_in_threadpool(
                    upload_to_gdrive, str(saved_path), safe_fname, GDRIVE_URGENT_FOLDER_ID
                )
            except Exception as gex:
                logger.debug(f"Bỏ qua sao lưu Drive từ Magic Link: {gex}")
        finally:
            shutil.rmtree(tmp_dir, ignore_errors=True)

    if not saved_path and not summary_text.strip():
        return _render_page(
            "Thiếu nội dung",
            "<h1>Chưa có nội dung</h1><div class='warn'>Đồng chí vui lòng chọn tệp báo cáo, gõ tóm tắt hoặc bấm nút <b>Kỳ này không phát sinh</b>.</div>"
            f"<p><a href='/nop/{html.escape(magic_token)}'>← Quay lại biểu mẫu</a></p>",
        )

    res = await run_in_threadpool(
        lambda: intake_analyzer.analyze_inbound_reply(
            target=target,
            raw_text=summary_text,
            attachment_path=str(saved_path) if saved_path else None,
            attachment_name=orig_name or None,
            extracted_file_text=extracted_text,
            source_channel="magic_link",
        )
    )
    is_sec_block = res.get("intent") == "SECRET_BLOCKED"
    box_cls = "warn" if res.get("intent") in ("SECRET_BLOCKED", "HUMAN_HANDOFF") else "ok"
    heading = "Từ chối tiếp nhận (Bảo mật)" if is_sec_block else "Văn phòng Đảng uỷ xã Công Hải"
    return _render_page(
        "Chặn bảo mật" if is_sec_block else "Kết quả tiếp nhận",
        f"<h1>{heading}</h1><div class='{box_cls}'>{html.escape(res.get('reply_to_sender', 'Đã tiếp nhận thành công.'))}</div>"
        f"<p style='font-size:13px;color:#64748b;'>Cơ quan: <b>{html.escape(target.get('co_quan_name', ''))}</b> | Tệp: {html.escape(orig_name or 'Không đính kèm')}</p>",
    )
