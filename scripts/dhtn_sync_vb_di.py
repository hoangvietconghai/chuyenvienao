# -*- coding: utf-8 -*-
"""
scripts/dhtn_sync_vb_di.py
==========================
Công cụ đồng bộ tự động phân hệ "Theo dõi văn bản đi" (Đảng uỷ Xã Công Hải) trên ĐHTN
định kỳ 1 tiếng/lần (hoặc tự động chạy bù sau nhiều ngày/1 tuần gián đoạn) theo cơ chế
Mốc kép (Dual Watermark):
  - Bảng `dhtn_sync_state`: lưu `last_synced_date` (lùi đệm 1 ngày khi quét để chống sót).
  - Bảng `dhtn_vb_di_processed`: lưu từng `eoffice_id` đã xử lý (checkpoint từng văn bản).

Với mỗi văn bản đi mới ban hành (1 lần đọc PDF duy nhất qua PDFViewerApplication):
  1. Chốt chặn bảo mật [MẬT] (check_secret_document).
  2. Xuất tệp Markdown sạch vào `references/Văn bản Đảng uỷ Ban hành 25-30/[Thể loại]/`
     và nạp vào kho Hybrid RAG (`so_van_ban` + `van_ban_chunks` + Multi-Vector 3.072d).
  3. Tự động phát hiện Công văn/Thông báo/Kế hoạch giao việc cho các cơ quan -> ghi vào `so_nhiem_vu`.
  4. Đối soát các văn bản đầu ra (-BC/ĐU, -KH/ĐU) với nhiệm vụ đang mở -> gợi ý đóng qua Zalo.

Cách dùng:
    python scripts/dhtn_sync_vb_di.py
    python scripts/dhtn_sync_vb_di.py --since 01/12/2026 --dry-run
    python scripts/dhtn_sync_vb_di.py --limit 20
"""

import argparse
import calendar
import hashlib
import json
import random
import re
import socket
import sys
import time
import unicodedata
from datetime import datetime, timedelta
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

BASE_DIR = Path(__file__).resolve().parent.parent
if str(BASE_DIR) not in sys.path:
    sys.path.insert(0, str(BASE_DIR))
if str(BASE_DIR / "scripts") not in sys.path:
    sys.path.insert(0, str(BASE_DIR / "scripts"))

from dhtn_scan_new import (
    ABClient,
    _extract_pdf_text_from_modal,
    close_all_modals,
    get_active_page,
    wait_for_detail_modal,
)
from doc_reader import check_secret_document
from server.config import ADMIN_ZALO_IDS
from server.logger import get_logger
from server.services import db_service, zalo_api

logger = get_logger("dhtn_sync_vb_di")

SYNC_KEY = "vb_di_dang_uy"
MD_ROOT = BASE_DIR / "references" / "Văn bản Đảng uỷ Ban hành 25-30"

TYPE_TO_FOLDER = {
    "BC": "Báo cáo",
    "CT": "Chỉ thị",
    "CTr": "Chương trình",
    "CV": "Công văn",
    "ĐA": "Đề án",
    "HD": "Hướng dẫn",
    "KH": "Kế hoạch",
    "KL": "Kết luận",
    "NQ": "Nghị quyết",
    "PA": "Phương án",
    "QC": "Quy chế",
    "QĐi": "Quy định",
    "QĐ": "Quyết định",
    "TB": "Thông báo",
    "TTr": "Tờ trình",
}

AGENCY_RULES = [
    (
        r"(?:uỷ|ủy)\s*ban\s*nhân\s*dân\s*xã|\bubnd\s*xã",
        "Uỷ ban nhân dân xã Công Hải",
        "UBND",
        "Văn phòng Đảng uỷ (đ/c Mai Thị Thuỷ theo dõi)",
    ),
    (
        r"ban\s*xây\s*dựng\s*đảng",
        "Ban Xây dựng Đảng xã Công Hải",
        "BXDD",
        "Văn phòng Đảng uỷ (đ/c Katơr Vế theo dõi)",
    ),
    (
        r"(?:uỷ|ủy)\s*ban\s*mặt\s*trận\s*tổ\s*quốc|mttq",
        "Uỷ ban MTTQ Việt Nam xã Công Hải",
        "MTTQ",
        "Văn phòng Đảng uỷ (đ/c Katơr Vế theo dõi)",
    ),
    (
        r"(?:uỷ|ủy)\s*ban\s*kiểm\s*tra|\bubkt",
        "Cơ quan UBKT Đảng uỷ xã Công Hải",
        "UBKT",
        "Văn phòng Đảng uỷ (đ/c Katơr Vế theo dõi)",
    ),
    (
        r"công\s*an\s*xã",
        "Công an xã Công Hải",
        "CAX",
        "Văn phòng Đảng uỷ (đ/c Mai Thị Thuỷ theo dõi)",
    ),
    (
        r"ban\s*chỉ\s*huy\s*quân\s*sự|đảng\s*bộ\s*quân\s*sự",
        "Ban Chỉ huy Quân sự xã Công Hải",
        "QSX",
        "Văn phòng Đảng uỷ (đ/c Mai Thị Thuỷ theo dõi)",
    ),
]


def _norm(s: str) -> str:
    s = (s or "").replace("\u00a0", " ")
    s = unicodedata.normalize("NFD", s)
    s = "".join(c for c in s if unicodedata.category(c) != "Mn")
    return s.replace("đ", "d").replace("Đ", "D").lower().strip()


def _parse_dmy(s: str) -> Optional[datetime]:
    m = re.search(r"(\d{1,2})/(\d{1,2})/(\d{4})", s or "")
    if not m:
        return None
    try:
        return datetime(int(m.group(3)), int(m.group(2)), int(m.group(1)))
    except Exception:
        return None


def _is_port_open(port: int) -> bool:
    try:
        with socket.create_connection(("127.0.0.1", port), timeout=2):
            return True
    except OSError:
        return False


def compute_sync_date_range(since_override: Optional[str] = None) -> Tuple[datetime, datetime]:
    """
    Tính khoảng ngày quét an toàn (Dual Watermark):
    - Nếu có --since dd/mm/yyyy: dùng trực tiếp.
    - Nếu đã có `last_synced_date` trong `dhtn_sync_state`: lùi đệm 1 ngày để không sót VB đóng dấu muộn.
    - Nếu chạy lần đầu tiên: mặc định lùi 7 ngày gần nhất.
    """
    today = datetime.now().replace(hour=0, minute=0, second=0, microsecond=0)
    if since_override:
        dt = _parse_dmy(since_override)
        if dt:
            return dt, today
    state = db_service.get_dhtn_sync_state(SYNC_KEY)
    if state and state.get("last_synced_date"):
        dt = _parse_dmy(state["last_synced_date"])
        if dt:
            return dt - timedelta(days=1), today
    return today - timedelta(days=7), today


def infer_doc_type_code(so_ky_hieu: str, the_loai: str) -> str:
    skh = (so_ky_hieu or "").upper()
    for code in ["QĐi", "CTr", "TTr", "BC", "CT", "CV", "ĐA", "HD", "KH", "KL", "NQ", "PA", "QC", "QĐ", "TB"]:
        if f"-{code.upper()}/" in skh or f"/{code.upper()}-" in skh:
            return code
    tl = _norm(the_loai)
    mapping = {
        "bao cao": "BC", "chi thi": "CT", "chuong trinh": "CTr", "cong van": "CV",
        "de an": "ĐA", "huong dan": "HD", "ke hoach": "KH", "ket luan": "KL",
        "nghi quyet": "NQ", "phuong an": "PA", "quy che": "QC", "quy dinh": "QĐi",
        "quyet dinh": "QĐ", "thong bao": "TB", "to trinh": "TTr",
    }
    for k, v in mapping.items():
        if k in tl:
            return v
    return "CV"


def extract_deadline_from_clause(clause: str, fallback_year: int) -> Optional[str]:
    """Trích xuất hạn hoàn thành dạng YYYY-MM-DD từ câu giao việc (hỗ trợ cả 'trong tháng X/YYYY')."""
    # 1. Dạng ngày cụ thể: trước ngày 30/11/2026 hoặc ngày 15/12/2026
    m = re.search(
        r"(?:trước\s+ngày|chậm\s+nhất\s+ngày|hoàn\s+thành\s+trước|báo\s+cáo\s+trước|trình[^.,;\n]{0,35}trước\s+ngày)\s*(\d{1,2})/(\d{1,2})(?:/(\d{4}))?",
        clause,
        flags=re.IGNORECASE,
    )
    if m:
        d, mo, yr = int(m.group(1)), int(m.group(2)), int(m.group(3) or fallback_year)
        try:
            return datetime(yr, mo, d).strftime("%Y-%m-%d")
        except Exception:
            pass

    # 2. Dạng tháng: trong tháng 11 năm 2026 / trong tháng 11/2026 -> ngày cuối tháng
    m2 = re.search(r"trong\s+tháng\s+(\d{1,2})(?:\s*(?:/|năm\s*)\s*(\d{4}))?", clause, flags=re.IGNORECASE)
    if m2:
        mo = int(m2.group(1))
        yr = int(m2.group(2) or fallback_year)
        if 1 <= mo <= 12:
            last_day = calendar.monthrange(yr, mo)[1]
            return datetime(yr, mo, last_day).strftime("%Y-%m-%d")

    return None


def extract_assigned_tasks_from_text(
    so_ky_hieu: str,
    ngay_tao: str,
    nguoi_ky: str,
    trich_yeu: str,
    full_text: str,
    doc_id: str,
) -> List[Dict[str, Any]]:
    """
    Phân tích toàn văn Công văn / Thông báo / Kế hoạch của Đảng uỷ xã để bóc tách
    các điều khoản giao việc (bắt đầu bằng 'Giao ...') thành nhiệm vụ 5 Rõ cho `so_nhiem_vu`.
    """
    code = infer_doc_type_code(so_ky_hieu, "")
    if code not in ("CV", "TB", "KL", "KH"):
        return []

    dt_giao = _parse_dmy(ngay_tao) or datetime.now()
    ngay_giao_iso = dt_giao.strftime("%Y-%m-%d")

    # Tách theo đoạn / gạch đầu dòng có từ khoá "Giao <cơ quan>"
    segments = re.split(r"(?:\n+|(?=\s[-+•]\s*Giao\s))", full_text or "")
    tasks: List[Dict[str, Any]] = []
    seen_agencies = set()

    for seg in segments:
        seg_clean = re.sub(r"\s+", " ", seg).strip()
        if len(seg_clean) < 25:
            continue
        if not re.search(r"\bgiao\s+", seg_clean, flags=re.IGNORECASE):
            continue

        for pat, cq_name, cq_code, phoi_hop in AGENCY_RULES:
            if re.search(rf"\bgiao\s+(?:cho\s+)?{pat}", seg_clean, flags=re.IGNORECASE):
                if cq_code in seen_agencies:
                    continue
                seen_agencies.add(cq_code)
                deadline_iso = extract_deadline_from_clause(seg_clean, dt_giao.year)
                today_iso = datetime.now().strftime("%Y-%m-%d")
                trang_thai = "Quá hạn" if (deadline_iso and deadline_iso < today_iso) else "Đang thực hiện"

                tasks.append({
                    "so_hieu_vb": so_ky_hieu,
                    "doc_id": doc_id,
                    "co_quan_chu_tri": cq_name,
                    "co_quan_chu_tri_code": cq_code,
                    "co_quan_phoi_hop": phoi_hop,
                    "lanh_dao_chi_dao": nguoi_ky or "Thường trực Đảng uỷ",
                    "cap_trinh": "Ban Thường vụ Đảng uỷ" if "ban thường vụ" in seg_clean.lower() else "Thường trực Đảng uỷ",
                    "noi_dung_nhiem_vu": seg_clean[:500],
                    "ngay_giao": ngay_giao_iso,
                    "deadline_date": deadline_iso,
                    "deadline_time": "17:00",
                    "deadline_type": "EXACT" if deadline_iso else "UNSET",
                    "trang_thai": trang_thai,
                    "muc_do_uu_tien": "Cao" if deadline_iso else "Bình thường",
                    "linh_vuc": "Chỉ đạo điều hành",
                    "created_from_wf": "dhtn_sync_vb_di",
                })
                break

    return tasks


def detect_completed_task_candidates(so_ky_hieu: str, trich_yeu: str, full_text: str) -> List[str]:
    """Kiểm tra xem văn bản đầu ra (-BC/ĐU, -KH/ĐU) có khớp với nhiệm vụ đang mở trong `so_nhiem_vu` không."""
    code = infer_doc_type_code(so_ky_hieu, "")
    if code not in ("BC", "KH", "NQ", "CTr", "QĐ"):
        return []

    open_tasks = [
        t for t in db_service.get_tasks(limit=200)
        if str(t.get("trang_thai") or "").strip().lower() not in ("hoàn thành", "hoan_thanh", "done")
    ]
    if not open_tasks:
        return []

    blob = _norm(f"{trich_yeu} {(full_text or '')[:1500]}")
    hits = []
    for t in open_tasks:
        sh_src = (t.get("so_hieu_vb") or "").strip()
        nd = t.get("noi_dung_nhiem_vu") or ""
        # Khớp nếu nhắc lại số hiệu văn bản giao việc hoặc số hiệu văn bản Tỉnh uỷ nêu trong nhiệm vụ
        refs = re.findall(r"\b\d+[-/](?:KH|CTr|CV|CT|NQ|KL)/[A-ZĐU]+\b", nd, flags=re.IGNORECASE)
        if sh_src:
            refs.append(sh_src)
        for ref in refs:
            if len(ref) >= 5 and _norm(ref) in blob and _norm(ref) != _norm(so_ky_hieu):
                hits.append(f"{t['task_id']} ({t['co_quan_chu_tri']}, hạn {t.get('deadline_date')}) <-> {so_ky_hieu}")
                break
    return hits


def extract_full_pdf_from_vb_di_modal(ab: ABClient, wait_sec: float = 10.0) -> Tuple[str, int]:
    """
    Đọc TOÀN VĂN PDF (không cắt 8.000 ký tự, phủ kín 100% số trang) từ modal
    `Xem thông tin chi tiết` của phân hệ `Theo dõi văn bản đi`.
    Lưu ý thực tế trên ĐHTN: modal VB đi không nhúng sẵn iframe PDF.js mà hiển thị
    `<span class="hover-underline z-html">..._dadongdau.pdf</span>`; phải click thật
    qua CDP vào thẻ đó để mở modal xem trước PDF.js thứ 2.
    """
    # 1. Nếu modal hiện tại chưa có iframe -> click thật vào tên tệp .pdf
    _, check_out, _ = ab.eval("""(() => {
        const wins = Array.from(document.querySelectorAll('.z-window-highlighted, .z-window-modal'))
            .filter(w => window.getComputedStyle(w).display !== 'none' && w.offsetHeight > 0);
        const top = wins[wins.length - 1];
        if (!top) return JSON.stringify({hasIframe: false, pdfId: ''});
        if (top.querySelector('iframe')) return JSON.stringify({hasIframe: true, pdfId: ''});
        const spans = Array.from(top.querySelectorAll('span.hover-underline, span.z-html, a'))
            .filter(el => el.offsetParent !== null && /\\.pdf$/i.test((el.textContent || '').trim()));
        const target = spans.find(el => /dadongdau/i.test(el.textContent || '')) || spans[0];
        return JSON.stringify({hasIframe: false, pdfId: target ? (target.id || '') : ''});
    })()""")
    info = ab.parse_out(check_out) or {}
    if isinstance(info, dict) and not info.get("hasIframe") and info.get("pdfId"):
        ab.cmd(f'click "#{info["pdfId"]}"')
        time.sleep(2.5)

    # 2. Chờ PDF.js nạp xong (numPages > 0)
    num_pages = 0
    deadline = time.time() + wait_sec
    while time.time() < deadline:
        _, np_out, _ = ab.eval("""(() => {
            const wins = Array.from(document.querySelectorAll('.z-window-highlighted, .z-window-modal'))
                .filter(w => window.getComputedStyle(w).display !== 'none' && w.offsetHeight > 0);
            const top = wins[wins.length - 1];
            const ifr = top ? top.querySelector('iframe') : null;
            if (!ifr) return '0';
            try {
                const win = ifr.contentWindow;
                const pdfDoc = win && win.PDFViewerApplication && win.PDFViewerApplication.pdfDocument;
                return pdfDoc && pdfDoc.numPages > 0 ? String(pdfDoc.numPages) : '0';
            } catch (e) {
                return '-1';
            }
        })()""")
        np_val = str(ab.parse_out(np_out) or "0").strip()
        if np_val.isdigit() and int(np_val) > 0:
            num_pages = int(np_val)
            break
        time.sleep(0.7)

    if num_pages <= 0:
        # Fallback về _extract_pdf_text_from_modal nếu có textLayer trực tiếp
        fallback = _extract_pdf_text_from_modal(ab, wait_sec=3.0)
        return (fallback.get("pdfText") or "").strip(), int(fallback.get("pdfPages") or 0)

    # 3. Đọc từng batch 4 trang (không cắt 8.000 ký tự, phủ kín 100% độ dài văn bản)
    all_parts: List[str] = []
    batch_size = 4
    for start_p in range(1, num_pages + 1, batch_size):
        end_p = min(start_p + batch_size - 1, num_pages)
        _, p_out, _ = ab.eval(f"""(async () => {{
            const wins = Array.from(document.querySelectorAll('.z-window-highlighted, .z-window-modal'))
                .filter(w => window.getComputedStyle(w).display !== 'none' && w.offsetHeight > 0);
            const top = wins[wins.length - 1];
            const ifr = top ? top.querySelector('iframe') : null;
            const pdfDoc = ifr && ifr.contentWindow && ifr.contentWindow.PDFViewerApplication
                && ifr.contentWindow.PDFViewerApplication.pdfDocument;
            if (!pdfDoc) return '';
            const parts = [];
            for (let p = {start_p}; p <= {end_p}; p++) {{
                const page = await pdfDoc.getPage(p);
                const tc = await page.getTextContent();
                const pageText = tc.items.map(it => it.str).join(' ').replace(/[ \\t]+/g, ' ').trim();
                if (pageText) parts.push(pageText);
            }}
            return parts.join('\\n\\n');
        }})()""")
        chunk_txt = str(ab.parse_out(p_out) or "").strip()
        if chunk_txt:
            all_parts.append(chunk_txt)

    full_text = "\n\n".join(all_parts).strip()
    return full_text, num_pages


def save_markdown_and_rag(
    eoffice_id: str,
    so_ky_hieu: str,
    the_loai: str,
    ngay_tao: str,
    nguoi_ky: str,
    trich_yeu: str,
    full_text: str,
    dry_run: bool = False,
) -> Tuple[str, bool]:
    """Lưu tệp .md chuẩn hoá vào cây thư mục 15 thể loại và ghi bản ghi vào `so_van_ban`."""
    code = infer_doc_type_code(so_ky_hieu, the_loai)
    folder_name = TYPE_TO_FOLDER.get(code, "Công văn")
    dt = _parse_dmy(ngay_tao) or datetime.now()
    year = dt.year
    ngay_iso = dt.strftime("%Y-%m-%d")
    ngay_dmy = dt.strftime("%d/%m/%Y")

    num_m = re.match(r"(\d+)", (so_ky_hieu or "").strip())
    num_padded = f"{int(num_m.group(1)):04d}" if num_m else "0000"
    safe_ty = re.sub(r'[\\/:*?"<>|\r\n]+', " ", (trich_yeu or "")).strip()[:65]
    filename = f"A32.65-ĐU-{code}-{num_padded}-{year} {safe_ty}.md"
    target_path = MD_ROOT / folder_name / filename

    doc_id = db_service.make_canonical_doc_key(so_ky_hieu, ngay_iso, "DU")
    is_core = code in ("NQ", "CT", "CTr", "KH", "KL", "QC", "QĐi", "ĐA", "PA", "HD", "BC")
    vong_doi = "CORE_DIRECTIVE" if is_core else "TASK_ASSIGNMENT"

    header_line = (
        f'{the_loai or folder_name} số {so_ky_hieu} ngày {ngay_dmy} của Đảng uỷ xã Công Hải '
        f'về "{trich_yeu}". Người ký: {nguoi_ky or "Thường trực Đảng uỷ"}.'
    )
    md_content = (
        f"---\n"
        f'doc_id: "{doc_id}"\n'
        f'so_hieu: "{so_ky_hieu}"\n'
        f'the_loai: "{code}"\n'
        f'co_quan_ban_hanh: "Đảng uỷ xã Công Hải"\n'
        f'ngay_ban_hanh: "{ngay_dmy}"\n'
        f'nguoi_ky: "{nguoi_ky}"\n'
        f'nhom_vong_doi: "{vong_doi}"\n'
        f'trang_thai_hieu_luc: "CON_HIEU_LUC"\n'
        f'ma_ho_so_eoffice: "{eoffice_id}"\n'
        f"---\n\n"
        f"{header_line}\n\n"
        f"{full_text.strip()}\n"
    )

    if dry_run:
        return doc_id, False

    target_path.parent.mkdir(parents=True, exist_ok=True)
    target_path.write_text(md_content, encoding="utf-8")

    # Lưu metadata vào `so_van_ban` và (nếu là văn bản cốt lõi có toàn văn) nạp chunk + vector vào RAG
    doc_id = db_service.make_canonical_doc_key(so_ky_hieu, ngay_iso, "DU")
    rel_path = str(target_path.relative_to(BASE_DIR)).replace("\\", "/")
    file_hash = hashlib.sha256(md_content.encode("utf-8")).hexdigest()
    try:
        from server.services import rag_service

        doc_id = db_service.add_or_update_document({
            "doc_id": doc_id,
            "file_hash": file_hash,
            "ma_ho_so_eoffice": str(eoffice_id),
            "so_hieu_vb": so_ky_hieu,
            "loai_luong": "VAN_BAN_DI",
            "the_loai_vb": code,
            "cap_ban_hanh": "XA_CONG_HAI",
            "co_quan_ban_hanh": "Đảng uỷ xã Công Hải",
            "co_quan_ban_hanh_code": "DU",
            "ngay_ban_hanh": ngay_iso,
            "nam_ban_hanh": year,
            "trich_yeu": trich_yeu,
            "nhom_vong_doi": vong_doi,
            "nguoi_ky": nguoi_ky,
            "file_path": rel_path,
        })
        if is_core and len(full_text.strip()) > 100:
            ok_rag, msg_rag, _meta = rag_service.commit_reviewed_document({
                "file_path": str(target_path),
                "so_hieu_vb": so_ky_hieu,
                "ngay_ban_hanh": ngay_iso,
                "co_quan_ban_hanh_code": "DU",
                "co_quan_ban_hanh": "Đảng uỷ xã Công Hải",
                "the_loai_vb": code,
                "nhom_vong_doi": vong_doi,
                "trich_yeu": trich_yeu,
                "nguoi_ky": nguoi_ky,
                "full_text": full_text.strip(),
            })
            if not ok_rag:
                logger.warning(f"Nạp RAG cho {so_ky_hieu} chưa thành công: {msg_rag}")
                return doc_id, False
            # Bảo toàn ma_ho_so_eoffice sau commit_reviewed_document
            db_service.add_or_update_document({
                "doc_id": doc_id,
                "file_hash": file_hash,
                "ma_ho_so_eoffice": str(eoffice_id),
                "so_hieu_vb": so_ky_hieu,
                "loai_luong": "VAN_BAN_DI",
                "the_loai_vb": code,
                "cap_ban_hanh": "XA_CONG_HAI",
                "co_quan_ban_hanh": "Đảng uỷ xã Công Hải",
                "co_quan_ban_hanh_code": "DU",
                "ngay_ban_hanh": ngay_iso,
                "trich_yeu": trich_yeu,
                "nhom_vong_doi": vong_doi,
                "nguoi_ky": nguoi_ky,
                "file_path": rel_path,
            })
            return doc_id, True
        return doc_id, True
    except Exception as ex:
        logger.warning(f"Lưu metadata/RAG cho {so_ky_hieu} gặp lỗi: {ex}")
        return doc_id, False


def navigate_to_vb_di_dang_uy(ab: ABClient, tu_ngay: datetime, den_ngay: datetime) -> Tuple[bool, str]:
    """Kiểm tra phiên đăng nhập, mở 'Theo dõi văn bản đi', chọn 'Đảng uỷ Xã Công Hải' và lọc ngày."""
    _, url_out, _ = ab.eval("location.href")
    url_val = str(ab.parse_out(url_out) or "")
    if "dhtn.dcs.vn" not in url_val or "login" in url_val.lower():
        return False, f"Phiên ĐHTN chưa đăng nhập hoặc đã hết hạn ({url_val})"

    close_all_modals(ab)

    # 1. Mở menu Theo dõi văn bản đi (chỉ click .expand-sub-menu-name-text)
    _, m_out, _ = ab.eval("""(() => {
        const el = Array.from(document.querySelectorAll('.expand-sub-menu-name-text'))
            .find(e => (e.textContent || '').replace(/\\u00a0/g, ' ').trim() === 'Theo dõi văn bản đi');
        if (!el) return 'NO_MENU';
        el.click();
        return 'OK';
    })()""")
    if "OK" not in str(m_out):
        return False, "Không tìm thấy menu 'Theo dõi văn bản đi' (có thể phiên đã hết hạn)"
    time.sleep(2.5)

    # 2. Chuyển combobox đơn vị sang "Đảng uỷ Xã Công Hải"
    ab.eval("""(() => {
        const norm = s => (s || '').replace(/\\u00a0/g, ' ').normalize('NFD').replace(/[\\u0300-\\u036f]/g, '').replace(/[đĐ]/g, 'd').toLowerCase().trim();
        const tp = Array.from(document.querySelectorAll('.z-tabpanel')).find(t => window.getComputedStyle(t).display !== 'none' && t.offsetHeight > 0);
        const inp = Array.from((tp || document).querySelectorAll('.z-combobox-inp')).find(c => c.offsetParent !== null && norm(c.value).includes('van phong'));
        if (inp) zk.Widget.$(inp.closest('.z-combobox')).open();
    })()""")
    time.sleep(1.0)
    ab.eval("""(() => {
        const norm = s => (s || '').replace(/\\u00a0/g, ' ').normalize('NFD').replace(/[\\u0300-\\u036f]/g, '').replace(/[đĐ]/g, 'd').toLowerCase().trim();
        const items = Array.from(document.querySelectorAll('.z-comboitem')).filter(i => i.offsetParent !== null);
        const t = items.find(i => norm(i.textContent) === 'dang uy xa cong hai');
        if (t) t.click();
    })()""")
    time.sleep(2.5)

    # 3. Mở Tìm kiếm nâng cao, đặt Ngày tạo từ & Đến ngày, bấm Tìm kiếm
    ab.eval("""(() => {
        const tp = Array.from(document.querySelectorAll('.z-tabpanel')).find(t => window.getComputedStyle(t).display !== 'none' && t.offsetHeight > 0);
        const adv = Array.from((tp || document).querySelectorAll('button, a.z-button'))
            .find(b => b.offsetParent !== null && (b.textContent || '').replace(/\\u00a0/g, ' ').trim().includes('Tìm kiếm nâng cao'));
        if (adv) adv.click();
    })()""")
    time.sleep(1.5)

    ab.eval(f"""(() => {{
        const tp = Array.from(document.querySelectorAll('.z-tabpanel')).find(t => window.getComputedStyle(t).display !== 'none' && t.offsetHeight > 0);
        const dates = Array.from((tp || document).querySelectorAll('input.z-datebox-inp')).filter(d => d.offsetParent !== null);
        if (dates.length >= 2) {{
            const w0 = zk.Widget.$(dates[0].closest('.z-datebox'));
            const w1 = zk.Widget.$(dates[1].closest('.z-datebox'));
            if (w0) {{ w0.setValue(new Date({tu_ngay.year}, {tu_ngay.month - 1}, {tu_ngay.day})); w0.fireOnChange(); }}
            if (w1) {{ w1.setValue(new Date({den_ngay.year}, {den_ngay.month - 1}, {den_ngay.day})); w1.fireOnChange(); }}
        }}
        const searchBtn = Array.from((tp || document).querySelectorAll('button, a.z-button'))
            .find(b => b.offsetParent !== null && (b.textContent || '').replace(/\\u00a0/g, ' ').trim() === 'Tìm kiếm');
        if (searchBtn) searchBtn.click();
    }})()""")
    time.sleep(3.0)
    return True, "OK"


def collect_vb_di_rows(ab: ABClient, max_pages: int = 15) -> List[Dict[str, Any]]:
    """Thu thập toàn bộ dòng văn bản đi trong khoảng ngày đã lọc (có polling activePage)."""
    all_rows = []
    seen = set()
    for p in range(max_pages):
        cur_p = get_active_page(ab)
        _, out, _ = ab.eval(r"""(() => {
            const tp = Array.from(document.querySelectorAll('.z-tabpanel')).find(t => window.getComputedStyle(t).display !== 'none' && t.offsetHeight > 0);
            if (!tp) return JSON.stringify([]);
            const rows = [];
            tp.querySelectorAll('tr.z-listitem, tr.z-row').forEach((tr, idx) => {
                const tds = Array.from(tr.children).map(td => (td.textContent || '').replace(/\s+/g, ' ').trim());
                if (tds.length >= 12 && /^\d+$/.test(tds[0])) {
                    rows.push({
                        page_idx: idx,
                        stt: tds[0],
                        eoffice_id: tds[1],
                        trich_yeu: tds[2],
                        so_ky_hieu: tds[3],
                        the_loai: tds[7],
                        nguoi_ky: tds[9],
                        ngay_tao: tds[10],
                        trang_thai: tds[11],
                        file_vb: tds[13] || ''
                    });
                }
            });
            return JSON.stringify(rows);
        })()""")
        page_rows = ab.parse_out(out)
        if not isinstance(page_rows, list) or not page_rows:
            break
        for r in page_rows:
            r["page_num"] = p
            if r["eoffice_id"] not in seen:
                seen.add(r["eoffice_id"])
                all_rows.append(r)

        _, nxt_out, _ = ab.eval("""(() => {
            const tp = Array.from(document.querySelectorAll('.z-tabpanel')).find(t => window.getComputedStyle(t).display !== 'none' && t.offsetHeight > 0);
            const nxt = tp ? tp.querySelector('.z-paging-next') : null;
            if (nxt && !nxt.disabled && !nxt.classList.contains('z-paging-disabled') && !nxt.classList.contains('z-paging-btn-disd')) {
                nxt.click();
                return '1';
            }
            return '0';
        })()""")
        if "1" not in str(nxt_out):
            break
        expected = cur_p + 1
        advanced = False
        for _ in range(15):
            time.sleep(0.7)
            if get_active_page(ab) == expected:
                advanced = True
                break
        if not advanced:
            break
    return all_rows


def sync_vb_di(
    cdp_port: int = 9229,
    since_override: Optional[str] = None,
    limit: int = 30,
    dry_run: bool = False,
    enable_diff: bool = True,
    min_delay: float = 4.0,
    max_delay: float = 6.5,
) -> Dict[str, Any]:
    tu_ngay, den_ngay = compute_sync_date_range(since_override)
    summary = {
        "tu_ngay": tu_ngay.strftime("%d/%m/%Y"),
        "den_ngay": den_ngay.strftime("%d/%m/%Y"),
        "total_found": 0,
        "skipped_processed": 0,
        "processed_new": 0,
        "rag_ingested": 0,
        "tasks_created": [],
        "tasks_without_deadline": [],
        "close_suggestions": [],
        "diff_proposals_created": [],
        "errors": [],
    }

    if not _is_port_open(cdp_port):
        msg = f"⚠️ Không kết nối được Chrome ĐHTN trên cổng CDP {cdp_port}. Vui lòng mở `Mo_Chrome_DHTN_AI.bat` và đăng nhập ĐHTN."
        logger.warning(msg)
        summary["errors"].append(msg)
        if not dry_run:
            for cid in ADMIN_ZALO_IDS:
                zalo_api.send_message(cid, msg)
        return summary

    ab = ABClient(cdp_port=cdp_port)
    ok, err_msg = navigate_to_vb_di_dang_uy(ab, tu_ngay, den_ngay)
    if not ok:
        warn = f"⚠️ Đồng bộ Văn bản đi tạm dừng: {err_msg}. Đồng chí vui lòng đăng nhập lại ĐHTN trên máy trực."
        logger.warning(warn)
        summary["errors"].append(warn)
        if not dry_run:
            for cid in ADMIN_ZALO_IDS:
                zalo_api.send_message(cid, warn)
        return summary

    rows = collect_vb_di_rows(ab)
    summary["total_found"] = len(rows)

    # Lọc các văn bản chưa có trong `dhtn_vb_di_processed`, sắp xếp cũ -> mới
    pending = []
    for r in rows:
        if db_service.is_vb_di_processed(r["eoffice_id"]):
            summary["skipped_processed"] += 1
            continue
        pending.append(r)

    pending.reverse()
    pending = pending[:limit]
    logger.info(
        f"[Sync VB đi] Khoảng {summary['tu_ngay']} -> {summary['den_ngay']}: "
        f"Tổng {len(rows)} | Đã xử lý trước đó: {summary['skipped_processed']} | Mới cần xử lý: {len(pending)}"
    )

    for idx, r in enumerate(pending, 1):
        eid = r["eoffice_id"]
        so_kh = r["so_ky_hieu"]
        logger.info(f"[{idx}/{len(pending)}] Đang đọc VB đi: {so_kh} (ID={eid})...")

        # Mở modal chi tiết theo ID hoặc Số ký hiệu trên bảng hiện tại (click thật qua CDP)
        _, click_out, _ = ab.eval(f"""(() => {{
            const tp = Array.from(document.querySelectorAll('.z-tabpanel')).find(t => window.getComputedStyle(t).display !== 'none' && t.offsetHeight > 0);
            const tr = Array.from(tp.querySelectorAll('tr.z-listitem, tr.z-row')).find(row => (row.textContent || '').includes('{eid}'));
            if (!tr) return 'NOT_ON_PAGE';
            const a = tr.querySelector('a.z-a');
            if (!a) return 'NO_LINK';
            if (a.id) return 'ID:' + a.id;
            a.click();
            return 'CLICKED';
        }})()""")
        click_val = str(ab.parse_out(click_out) or "")
        if click_val.startswith("ID:"):
            aid = click_val[3:].strip()
            ab.cmd(f'click "#{aid}"')
            click_val = "CLICKED"
        if "CLICKED" not in click_val:
            summary["errors"].append(f"{so_kh}: không mở được dòng trên trang ({click_val})")
            continue

        if not wait_for_detail_modal(ab, timeout_sec=8.0):
            summary["errors"].append(f"{so_kh}: MODAL_TIMEOUT")
            close_all_modals(ab)
            continue

        full_text, num_pages = extract_full_pdf_from_vb_di_modal(ab, wait_sec=10.0)
        logger.info(f"  -> Đã đọc PDF {so_kh}: {num_pages} trang | {len(full_text)} ký tự")
        close_all_modals(ab)

        # 1. Chốt chặn MẬT
        is_secret, _ = check_secret_document(f"{r['trich_yeu']}\n{full_text}")
        if is_secret:
            logger.warning(f"🔒 Phát hiện dấu MẬT tại {so_kh} -> bỏ qua nạp RAG/Zalo.")
            if not dry_run:
                db_service.mark_vb_di_processed(eid, so_kh, r["ngay_tao"], r["the_loai"], status="SKIPPED_SECRET")
            continue

        # 2. Lưu Markdown & nạp RAG
        doc_id, rag_ok = save_markdown_and_rag(
            eid, so_kh, r["the_loai"], r["ngay_tao"], r["nguoi_ky"], r["trich_yeu"], full_text, dry_run=dry_run
        )
        if rag_ok:
            summary["rag_ingested"] += 1
        elif not dry_run:
            summary["errors"].append(f"{so_kh}: RAG_OR_METADATA_FAILED")

        # 3. Bóc tách Công văn giao việc -> ghi `so_nhiem_vu`
        extracted_tasks = extract_assigned_tasks_from_text(
            so_kh, r["ngay_tao"], r["nguoi_ky"], r["trich_yeu"], full_text, doc_id
        )
        created_here = 0
        for t in extracted_tasks:
            if not dry_run:
                ok_t, tid, act = db_service.add_or_update_task(t)
                if ok_t:
                    created_here += 1
                    summary["tasks_created"].append(f"{tid} [{t['co_quan_chu_tri_code']}] {so_kh} (hạn {t.get('deadline_date') or 'chưa rõ'})")
                    if not t.get("deadline_date"):
                        summary["tasks_without_deadline"].append(f"{tid} ({t['co_quan_chu_tri']} - {so_kh})")
            else:
                summary["tasks_created"].append(f"[DRY-RUN] [{t['co_quan_chu_tri_code']}] {so_kh} (hạn {t.get('deadline_date') or 'chưa rõ'})")

        # 4. Đối soát gợi ý đóng nhiệm vụ cũ
        close_hits = detect_completed_task_candidates(so_kh, r["trich_yeu"], full_text)
        summary["close_suggestions"].extend(close_hits)

        # 4.5 Đối chiếu Gold Diff với dự thảo AI cục bộ (`van_ban_du_thao/`) để tạo đề xuất tự học
        if enable_diff and len(full_text) >= 120:
            try:
                from server.services import memory_consolidator
                diff_res = memory_consolidator.compare_signed_doc_with_local_drafts(
                    so_ky_hieu=so_kh,
                    doc_type=infer_doc_type_code(so_kh, r["the_loai"]),
                    trich_yeu=r["trich_yeu"],
                    signed_text=full_text,
                    ngay_ban_hanh=r["ngay_tao"],
                    eoffice_id=eid,
                    dry_run=dry_run,
                )
                prop = diff_res.get("proposal") if isinstance(diff_res, dict) else None
                if prop and prop.get("created"):
                    chg_cnt = len(diff_res.get("changes") or [])
                    summary["diff_proposals_created"].append(
                        f"#{prop['proposal_id']} {so_kh} ({chg_cnt} điểm sửa)"
                    )
            except Exception as diff_ex:
                logger.debug(f"[Sync VB đi] Bỏ qua lỗi Gold Diff cho {so_kh}: {diff_ex}")

        # 5. Checkpoint ngay từng văn bản
        if not dry_run:
            db_service.mark_vb_di_processed(
                eid, so_kh, r["ngay_tao"], r["the_loai"],
                status="OK", rag_ingested=1 if rag_ok else 0, tasks_created=created_here
            )
        summary["processed_new"] += 1
        time.sleep(random.uniform(min_delay, max_delay))

    # Cập nhật Mốc ngày (last_synced_date) chỉ khi quét xong không lỗi nghiêm trọng
    if not dry_run and not summary["errors"]:
        db_service.update_dhtn_sync_state(
            SYNC_KEY,
            last_synced_date=den_ngay.strftime("%d/%m/%Y"),
            notes=f"new={summary['processed_new']}, rag={summary['rag_ingested']}, tasks={len(summary['tasks_created'])}",
        )

    # Gửi thông báo Zalo gọn cho đ/c Việt nếu có nhiệm vụ mới, gợi ý đóng nhiệm vụ hoặc đề xuất tự học
    if not dry_run and (summary["tasks_created"] or summary["close_suggestions"] or summary["diff_proposals_created"]):
        lines = [
            f"🔄 **ĐỒNG BỘ VĂN BẢN ĐI ĐHTN ({summary['tu_ngay']} → {summary['den_ngay']})**",
            f"• Văn bản mới xử lý: **{summary['processed_new']}** (Nạp RAG: **{summary['rag_ingested']}**)",
        ]
        if summary["tasks_created"]:
            lines.append("\n📌 **ĐÃ TỰ ĐỘNG GHI SỔ NHIỆM VỤ:**")
            for item in summary["tasks_created"][:10]:
                lines.append(f"- {item}")
        if summary["tasks_without_deadline"]:
            lines.append("\n⚠️ **NHIỆM VỤ CHƯA RÕ HẠN (CẦN Đ/C VIỆT ĐẶT HẠN):**")
            for item in summary["tasks_without_deadline"][:5]:
                lines.append(f"- {item}")
        if summary["close_suggestions"]:
            lines.append("\n✅ **GỢI Ý ĐÓNG NHIỆM VỤ ĐÃ CÓ VĂN BẢN ĐẦU RA:**")
            for item in summary["close_suggestions"][:8]:
                lines.append(f"- {item}")
        if summary["diff_proposals_created"]:
            lines.append("\n🧠 **ĐỀ XUẤT TỰ HỌC TỪ DIFF VĂN BẢN ĐÃ KÝ (gõ /duyet_hoc để duyệt):**")
            for item in summary["diff_proposals_created"][:8]:
                lines.append(f"- {item}")
        msg = "\n".join(lines)
        for cid in ADMIN_ZALO_IDS:
            zalo_api.send_message(cid, msg)

    return summary


def main():
    parser = argparse.ArgumentParser(description="Đồng bộ Văn bản đi ĐHTN (Mốc kép Dual Watermark + RAG + Sổ nhiệm vụ)")
    parser.add_argument("--cdp", type=int, default=9229, help="Cổng Chrome CDP (mặc định 9229)")
    parser.add_argument("--since", type=str, default=None, help="Ghi đè ngày bắt đầu (dd/mm/yyyy)")
    parser.add_argument("--limit", type=int, default=30, help="Số văn bản mới tối đa mỗi lượt")
    parser.add_argument("--dry-run", action="store_true", help="Chạy thử không ghi DB/RAG và không gửi Zalo")
    parser.add_argument("--skip-diff", action="store_true", help="Bỏ qua đối chiếu Gold Diff với dự thảo AI cục bộ")
    args = parser.parse_args()

    res = sync_vb_di(
        cdp_port=args.cdp,
        since_override=args.since,
        limit=args.limit,
        dry_run=args.dry_run,
        enable_diff=not args.skip_diff,
    )
    print(json.dumps(res, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    sys.exit(main())
