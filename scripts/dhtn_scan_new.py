# -*- coding: utf-8 -*-
"""
scripts/dhtn_scan_new.py
=========================
Công cụ quét 1 lệnh danh sách "Văn bản chờ xử lý" trên ĐHTN (dhtn.dcs.vn)
qua agent-browser --cdp <port> (mặc định 9229).

Tính năng:
- Giải mã UTF-8 chuẩn (TextDecoder + atob) để không bao giờ lỗi tiếng Việt trong JS.
- Quét tuần tự 1 luồng với nhịp độ tự nhiên 4-7 giây (Human-Paced Throttling — Quy chế 07-QC/TW).
- Polling động chờ cửa sổ chi tiết mở (tối đa 8s) và kiểm tra activePage khi chuyển trang.
- Trích xuất 24+ cột bảng + Table 0 (lịch sử chuyển) + nvCount (Danh sách nhiệm vụ đơn vị).
- Tùy chọn --anchor để dừng ngay khi gặp số hiệu văn bản đã xử lý trước đó.
- Tùy chọn --with-chart để mở thêm Biểu đồ xử lý (tab Danh sách) và đóng bằng Escape.
- Tùy chọn --read-pdf để chờ PDF.js render textLayer/PDFViewerApplication và trích xuất text sạch.
- Tự động tổng hợp chỉ số Scan Quality Gate (modal_timeouts, pdf_read_ok, pdf_empty).
"""

import argparse
import base64
import json
import random
import subprocess
import sys
import time
from pathlib import Path


class ABClient:
    def __init__(self, cdp_port: int = 9229):
        self.cdp_port = cdp_port
        self.stats = {"ab_calls": 0, "stdout_chars": 0, "stdin_chars": 0}

    def cmd(self, args: str):
        command = f"agent-browser --cdp {self.cdp_port} {args}"
        self.stats["ab_calls"] += 1
        self.stats["stdin_chars"] += len(command)
        r = subprocess.run(command, shell=True, capture_output=True, text=True, encoding="utf-8")
        out = (r.stdout or "").strip()
        if out.startswith("[agent-browser]"):
            out = "\n".join(
                line for line in out.splitlines() if not line.startswith("[agent-browser]")
            ).strip()
        self.stats["stdout_chars"] += len(out)
        return r.returncode, out, (r.stderr or "").strip()

    def eval(self, js_code: str):
        # Dùng TextDecoder để giải mã Base64 sang UTF-8 chuẩn (tránh lỗi Latin-1 của atob thuần)
        b64 = base64.b64encode(js_code.encode("utf-8")).decode("ascii")
        decoder_expr = (
            f"eval(new TextDecoder('utf-8').decode("
            f"Uint8Array.from(atob('{b64}'), c => c.charCodeAt(0))))"
        )
        return self.cmd(f'eval "{decoder_expr}"')

    @staticmethod
    def parse_out(out: str):
        if not out:
            return None
        try:
            val = json.loads(out)
            if isinstance(val, str):
                try:
                    return json.loads(val)
                except Exception:
                    return val
            return val
        except Exception:
            return out


def count_open_modals(ab: ABClient) -> int:
    """Đếm số modal ZK đang hiển thị (kèm kiểm tra .z-modal-mask)."""
    _, out, _ = ab.eval("""(() => {
        const wins = Array.from(document.querySelectorAll('.z-window-highlighted, .z-window-modal, .z-window-overlapped'))
            .filter(w => window.getComputedStyle(w).display !== 'none' && w.offsetHeight > 50);
        const masks = Array.from(document.querySelectorAll('.z-modal-mask'))
            .filter(m => window.getComputedStyle(m).display !== 'none' && m.offsetHeight > 0);
        return Math.max(wins.length, masks.length);
    })()""")
    val = ab.parse_out(out)
    return int(val) if isinstance(val, int) else 0


def close_all_modals(ab: ABClient, max_rounds: int = 6) -> bool:
    """
    Đóng sạch tất cả modal đang mở và xác nhận chắc chắn openModals == 0 & mask == 0.
    Nguyên nhân lỗi cũ: nút X góc trên (.z-window-highlighted-close) là thẻ DIV của ZK,
    gọi JS .click() KHÔNG kích hoạt đóng modal -> BẮT BUỘC dùng click thật qua CDP (#<id>).
    Riêng modal 'Biểu đồ xử lý' ưu tiên nhấn Escape.
    """
    for _ in range(max_rounds):
        before_cnt = count_open_modals(ab)
        if before_cnt == 0:
            return True

        # Lấy thông tin modal trên cùng (tiêu đề, id nút X, id nút Đóng)
        _, info_out, _ = ab.eval("""(() => {
            const wins = Array.from(document.querySelectorAll('.z-window-highlighted, .z-window-modal, .z-window-overlapped'))
                .filter(w => window.getComputedStyle(w).display !== 'none' && w.offsetHeight > 50);
            if (wins.length === 0) return JSON.stringify({cnt: 0});
            const wTop = wins[wins.length - 1];
            const header = (wTop.querySelector('[class*="header"]')?.textContent || '').replace(/\\u00a0/g, ' ').trim();
            const xBtn = wTop.querySelector('.z-window-highlighted-close, .z-window-modal-close, .z-window-close');
            const dongBtn = Array.from(wTop.querySelectorAll('button'))
                .find(b => b.offsetParent !== null && (b.textContent || '').replace(/\\u00a0/g, ' ').trim() === 'Đóng');
            return JSON.stringify({
                cnt: wins.length,
                header,
                xId: xBtn ? xBtn.id : '',
                dongId: dongBtn ? dongBtn.id : ''
            });
        })()""")
        info = ab.parse_out(info_out)
        if not isinstance(info, dict) or info.get("cnt", 0) == 0:
            # Nếu chỉ còn mask mồ côi, thử Escape
            ab.cmd("press Escape")
            time.sleep(0.6)
            if count_open_modals(ab) == 0:
                return True
            continue

        header_low = (info.get("header") or "").lower()
        x_id = info.get("xId") or ""
        dong_id = info.get("dongId") or ""

        # 1. Biểu đồ xử lý: ưu tiên Escape trước
        if "biểu đồ" in header_low or not x_id:
            ab.cmd("press Escape")
            time.sleep(0.7)
            if count_open_modals(ab) < before_cnt:
                continue

        # 2. Modal chi tiết & các modal ZK khác: CLICK THẬT QUA CDP vào nút X góc trên bên phải
        if x_id:
            ab.cmd(f'click "#{x_id}"')
            for _ in range(8):
                time.sleep(0.4)
                if count_open_modals(ab) < before_cnt:
                    break
            if count_open_modals(ab) < before_cnt:
                continue

        # 3. Fallback: click thật qua CDP vào nút "Đóng" hoặc nhấn Escape
        if dong_id:
            ab.cmd(f'click "#{dong_id}"')
            time.sleep(0.8)
            if count_open_modals(ab) < before_cnt:
                continue

        ab.cmd("press Escape")
        time.sleep(0.8)

    return count_open_modals(ab) == 0


def wait_for_detail_modal(ab: ABClient, timeout_sec: float = 8.0) -> bool:
    deadline = time.time() + timeout_sec
    while time.time() < deadline:
        _, out, _ = ab.eval("""(() => {
            const wins = Array.from(document.querySelectorAll('.z-window-highlighted, .z-window-modal'))
                .filter(w => window.getComputedStyle(w).display !== 'none' && w.offsetHeight > 0);
            if (wins.length === 0) return '0';
            const top = wins[wins.length - 1];
            const txt = (top.innerText || '').replace(/\\u00a0/g, ' ').toLowerCase();
            return (txt.includes('thông tin chi tiết văn bản') || txt.includes('thông tin chi tiết')) ? 'READY' : 'LOADING';
        })()""")
        if "READY" in str(out):
            return True
        time.sleep(0.5)
    return False


def get_active_page(ab: ABClient) -> int:
    _, out, _ = ab.eval("""(() => {
        const tp = Array.from(document.querySelectorAll('.z-tabpanel'))
            .find(t => window.getComputedStyle(t).display !== 'none' && t.offsetHeight > 0);
        const p = tp ? tp.querySelector('.z-paging') : document.querySelector('.z-paging');
        const pw = p ? zk.Widget.$(p) : null;
        return pw ? pw.getActivePage() : -1;
    })()""")
    val = ab.parse_out(out)
    return int(val) if isinstance(val, int) else -1


def get_page_rows(ab: ABClient):
    js_list = r"""
    (() => {
        const tp = Array.from(document.querySelectorAll('.z-tabpanel'))
            .find(t => window.getComputedStyle(t).display !== 'none' && t.offsetHeight > 0);
        if (!tp) return JSON.stringify([]);
        const rows = [];
        tp.querySelectorAll('tr.z-listitem, tr.z-row').forEach(tr => {
            const tds = Array.from(tr.children);
            if (tds.length >= 24 && /^\d+$/.test((tds[1].innerText || '').trim())) {
                rows.push({
                    stt: parseInt((tds[1].innerText || '').trim()),
                    doc_id: (tds[5].innerText || '').trim(),
                    don_vi: (tds[6].innerText || '').replace(/\s+/g, ' ').trim(),
                    so_ky_hieu: (tds[8].innerText || '').replace(/\s+/g, ' ').trim(),
                    trich_yeu: (tds[9].innerText || '').replace(/\s+/g, ' ').trim(),
                    the_loai: (tds[12].innerText || '').trim(),
                    nguoi_ky: (tds[16].innerText || '').trim(),
                    ngay_van_ban: (tds[19].innerText || '').trim(),
                    thoi_gian_nhan: (tds[20].innerText || '').trim(),
                    y_kien_chuyen: (tds[22].innerText || '').replace(/\s+/g, ' ').trim(),
                    file: (tds[24] ? (tds[24].innerText || '') : (tds[23].innerText || '')).replace(/\s+/g, ' ').trim()
                });
            }
        });
        return JSON.stringify(rows);
    })()
    """
    _, l_out, _ = ab.eval(js_list)
    parsed = ab.parse_out(l_out)
    return parsed if isinstance(parsed, list) else []


def _extract_pdf_text_from_modal(ab: ABClient, wait_sec: float = 6.0) -> dict:
    """Chờ PDF.js nạp xong (numPages > 0) và trích xuất text sạch qua PDFViewerApplication / .textLayer (loại bỏ toolbar)."""
    deadline = time.time() + wait_sec
    last_info = {"pdfText": "", "pdfSource": "none", "pdfPages": 0, "pdfAttachments": []}
    while time.time() < deadline:
        _, out, _ = ab.eval(r"""(async () => {
            const wins = Array.from(document.querySelectorAll('.z-window-highlighted, .z-window-modal'))
                .filter(w => window.getComputedStyle(w).display !== 'none' && w.offsetHeight > 0);
            const detailWin = wins[wins.length - 1];
            if (!detailWin) return JSON.stringify({pdfText: '', pdfSource: 'no_modal', pdfPages: 0, pdfAttachments: []});

            const attachments = Array.from(detailWin.querySelectorAll('a'))
                .map(a => ({text: (a.textContent || '').trim(), href: a.getAttribute('href') || ''}))
                .filter(a => /\.(pdf|docx?|xlsx?)$/i.test(a.text));

            let pdfText = '';
            let pdfSource = 'none';
            let pdfPages = 0;
            const iframes = Array.from(detailWin.querySelectorAll('iframe'));
            for (const ifr of iframes) {
                try {
                    const win = ifr.contentWindow;
                    const doc = ifr.contentDocument;
                    // Ưu tiên 1: PDFViewerApplication.pdfDocument (đọc toàn bộ các trang, không phụ thuộc cuộn trang)
                    const pdfDoc = win && win.PDFViewerApplication && win.PDFViewerApplication.pdfDocument;
                    if (pdfDoc && pdfDoc.numPages > 0) {
                        pdfPages = pdfDoc.numPages;
                        const maxP = Math.min(pdfDoc.numPages, 15);
                        const parts = [];
                        for (let p = 1; p <= maxP; p++) {
                            const page = await pdfDoc.getPage(p);
                            const tc = await page.getTextContent();
                            parts.push(tc.items.map(it => it.str).join(' '));
                        }
                        const fullText = parts.join('\n').replace(/\s+/g, ' ').trim();
                        if (fullText.length > 10) {
                            pdfText = fullText;
                            pdfSource = 'pdfjs_api';
                        } else {
                            pdfSource = 'pdfjs_scan_image_only';
                        }
                        break;
                    }
                    // Ưu tiên 2: .textLayer đã render trong DOM (tuyệt đối KHÔNG lấy body.innerText vì chứa toolbar PDF.js)
                    if (doc) {
                        const textLayers = Array.from(doc.querySelectorAll('.textLayer'));
                        if (textLayers.length > 0) {
                            const tlText = textLayers.map(tl => (tl.innerText || tl.textContent || '')).join('\n').replace(/\s+/g, ' ').trim();
                            if (tlText.length > 10) {
                                pdfText = tlText;
                                pdfSource = 'pdfjs_textLayer';
                                break;
                            }
                        }
                    }
                } catch (e) {
                    pdfSource = 'cross_origin_or_err';
                }
            }
            return JSON.stringify({
                pdfText: pdfText.slice(0, 8000),
                pdfSource,
                pdfPages,
                pdfAttachments: attachments.slice(0, 10)
            });
        })()""")
        info = ab.parse_out(out)
        if isinstance(info, dict):
            last_info = info
            if info.get("pdfSource") in ("pdfjs_api", "pdfjs_textLayer", "pdfjs_scan_image_only"):
                return last_info
        time.sleep(0.8)
    return last_info


def extract_detail(ab: ABClient, read_pdf: bool = False):
    _, d_out, _ = ab.eval(r"""(() => {
        const wins = Array.from(document.querySelectorAll('.z-window-highlighted, .z-window-modal'))
            .filter(w => window.getComputedStyle(w).display !== 'none' && w.offsetHeight > 0);
        const detailWin = wins[wins.length - 1];
        if (!detailWin) return JSON.stringify({err: 'NO_DETAIL'});

        const txt = (detailWin.innerText || '').replace(/\u00a0/g, ' ');
        const m = txt.match(/Danh sách nhiệm vụ đơn vị\s*\((\d+)\)/);
        const nvCount = m ? parseInt(m[1]) : 0;

        const tables = [];
        detailWin.querySelectorAll('table').forEach(tbl => {
            const tRows = [];
            tbl.querySelectorAll('tr').forEach(tr => {
                const tds = Array.from(tr.children).map(td => (td.innerText || '').replace(/\s+/g, ' ').trim());
                if (tds.length >= 5 && /^\d+$/.test(tds[0])) tRows.push(tds);
            });
            if (tRows.length > 0) tables.push(tRows);
        });

        document.querySelectorAll('.ab-chart-btn').forEach(e => e.classList.remove('ab-chart-btn'));
        const chartEl = Array.from(detailWin.querySelectorAll('button, a, div, span'))
            .find(e => e.offsetParent !== null && (e.innerText || '').replace(/\u00a0/g, ' ').trim() === 'Biểu đồ xử lý');
        if (chartEl) chartEl.classList.add('ab-chart-btn');

        return JSON.stringify({
            nvCount,
            tables,
            hasChartBtn: !!chartEl,
            detailTextSample: txt.slice(0, 1500)
        });
    })()""")
    data = ab.parse_out(d_out)
    if not isinstance(data, dict):
        return {"err": "PARSE_ERR"}
    if read_pdf:
        pdf_info = _extract_pdf_text_from_modal(ab, wait_sec=6.0)
        data["pdfText"] = pdf_info.get("pdfText", "")
        data["pdfSource"] = pdf_info.get("pdfSource", "none")
        data["pdfPages"] = pdf_info.get("pdfPages", 0)
        data["pdfAttachments"] = pdf_info.get("pdfAttachments", [])
    return data


def extract_chart(ab: ABClient):
    ab.eval("(() => { const el = document.querySelector('.ab-chart-btn'); if (el) el.click(); })()")
    time.sleep(2.2)
    _, t_out, _ = ab.eval("""(() => {
        const wins = Array.from(document.querySelectorAll('.z-window-highlighted, .z-window-modal'))
            .filter(w => window.getComputedStyle(w).display !== 'none' && w.offsetHeight > 0);
        const cw = wins[wins.length - 1];
        if (!cw) return '0';
        const tabs = Array.from(cw.querySelectorAll('.z-tab, .z-tab-text, a, span'))
            .filter(e => e.offsetParent !== null && (e.textContent || '').replace(/\\u00a0/g, ' ').trim() === 'Danh sách');
        if (tabs.length > 0) { tabs[tabs.length - 1].click(); return '1'; }
        return '0';
    })()""")
    if "1" not in str(t_out):
        ab.cmd("press Escape")
        return {}
    time.sleep(1.5)
    _, c_out, _ = ab.eval(r"""(() => {
        const wins = Array.from(document.querySelectorAll('.z-window-highlighted, .z-window-modal'))
            .filter(w => window.getComputedStyle(w).display !== 'none' && w.offsetHeight > 0);
        const cw = wins[wins.length - 1];
        if (!cw) return JSON.stringify({err: 'NO_CW'});
        const totalMatch = (cw.innerText || '').match(/\[\s*1\s*-\s*\d+\s*\/\s*(\d+)\s*\]/);
        const totalRows = totalMatch ? parseInt(totalMatch[1]) : 0;
        const rows = [];
        cw.querySelectorAll('tr').forEach(tr => {
            const tds = Array.from(tr.children).map(td => (td.innerText || '').replace(/\s+/g, ' ').trim());
            if (tds.length >= 8 && /^\d+$/.test(tds[0])) rows.push(tds);
        });
        return JSON.stringify({totalRows, rows});
    })()""")
    parsed = ab.parse_out(c_out)
    # Đóng modal Biểu đồ xử lý bằng Escape (ổn định theo zk_dom_playbook)
    ab.cmd("press Escape")
    time.sleep(0.5)
    return parsed if isinstance(parsed, dict) else {}


def scan_pending_docs(
    cdp_port: int = 9229,
    limit: int = 10,
    anchor: str = "",
    with_chart: bool = False,
    read_pdf: bool = False,
    min_delay: float = 4.0,
    max_delay: float = 6.5,
):
    ab = ABClient(cdp_port=cdp_port)
    t_start = time.time()
    close_all_modals(ab)

    # Quay về trang 1 và kiểm tra chắc chắn activePage == 0
    ab.eval("""(() => {
        const tp = Array.from(document.querySelectorAll('.z-tabpanel'))
            .find(t => window.getComputedStyle(t).display !== 'none' && t.offsetHeight > 0);
        const firstBtn = tp ? tp.querySelector('.z-paging-first') : null;
        if (firstBtn && !firstBtn.disabled && !firstBtn.classList.contains('z-paging-disabled')) {
            firstBtn.click();
        }
    })()""")
    for _ in range(10):
        time.sleep(0.6)
        if get_active_page(ab) == 0:
            break

    results = []
    seen_ids = set()
    anchor_norm = anchor.strip().upper()
    stop_scan = False
    modal_timeouts = 0
    pdf_read_ok = 0
    pdf_empty = 0
    chart_ok = 0

    while len(results) < limit and not stop_scan:
        cur_page = get_active_page(ab)
        page_rows = get_page_rows(ab)
        if not page_rows:
            break

        for idx, row_info in enumerate(page_rows):
            if len(results) >= limit:
                break
            if row_info["doc_id"] in seen_ids:
                continue
            if anchor_norm and row_info.get("so_ky_hieu", "").strip().upper() == anchor_norm:
                print(f"Reached anchor: {row_info['so_ky_hieu']}. Stopping.", flush=True)
                stop_scan = True
                break

            seen_ids.add(row_info["doc_id"])
            print(f"[{len(results) + 1}] Scanning STT {row_info['stt']}: {row_info['so_ky_hieu']}...", flush=True)
            ab.eval(f"""(() => {{
                const tp = Array.from(document.querySelectorAll('.z-tabpanel'))
                    .find(t => window.getComputedStyle(t).display !== 'none' && t.offsetHeight > 0);
                const trs = Array.from(tp.querySelectorAll('tr.z-listitem, tr.z-row'))
                    .filter(tr => tr.children.length >= 24 && /^\\d+$/.test((tr.children[1].innerText || '').trim()));
                const tr = trs[{idx}];
                if (tr) {{
                    const a = tr.children[8].querySelector('a.z-a') || tr.children[9].querySelector('a.z-a');
                    if (a) a.click();
                }}
            }})()""")

            if wait_for_detail_modal(ab, timeout_sec=8.0):
                row_info["detail"] = extract_detail(ab, read_pdf=read_pdf)
                if read_pdf:
                    if (row_info["detail"].get("pdfText") or "").strip():
                        pdf_read_ok += 1
                    else:
                        pdf_empty += 1
                if with_chart and row_info["detail"].get("hasChartBtn"):
                    row_info["chart"] = extract_chart(ab)
                    if row_info["chart"].get("rows"):
                        chart_ok += 1
                else:
                    row_info["chart"] = {}
            else:
                modal_timeouts += 1
                row_info["detail"] = {"err": "MODAL_TIMEOUT"}
                row_info["chart"] = {}

            closed_ok = close_all_modals(ab)
            results.append(row_info)
            if not closed_ok:
                print(
                    f"[ERROR] Modal chi tiết văn bản {row_info['so_ky_hieu']} chưa đóng hẳn! "
                    "Dừng quét ngay để tránh đọc nhầm dữ liệu văn bản cũ.",
                    file=sys.stderr,
                    flush=True,
                )
                stop_scan = True
                break
            time.sleep(random.uniform(min_delay, max_delay))

        if len(results) < limit and not stop_scan:
            _, has_next, _ = ab.eval("""(() => {
                const tp = Array.from(document.querySelectorAll('.z-tabpanel'))
                    .find(t => window.getComputedStyle(t).display !== 'none' && t.offsetHeight > 0);
                const nextBtn = tp ? tp.querySelector('.z-paging-next') : null;
                if (nextBtn && !nextBtn.disabled
                    && !nextBtn.classList.contains('z-paging-btn-disd')
                    && !nextBtn.classList.contains('z-paging-disabled')) {
                    nextBtn.click();
                    return '1';
                }
                return '0';
            })()""")
            if "1" not in str(has_next):
                break
            # Polling activePage để chống lặp trang hoặc sót trang
            expected_page = cur_page + 1
            advanced = False
            for _ in range(15):
                time.sleep(0.7)
                if get_active_page(ab) == expected_page:
                    advanced = True
                    break
            if not advanced:
                print(f"[WARN] Không thể chuyển sang trang {expected_page}, dừng quét.", flush=True)
                break

    elapsed = round(time.time() - t_start, 2)
    ab.stats["elapsed_sec"] = elapsed
    ab.stats["est_tokens_io"] = round((ab.stats["stdin_chars"] + ab.stats["stdout_chars"]) / 4)
    ab.stats["modal_timeouts"] = modal_timeouts
    ab.stats["pdf_read_ok"] = pdf_read_ok
    ab.stats["pdf_empty"] = pdf_empty
    ab.stats["chart_ok"] = chart_ok
    return {"stats": ab.stats, "docs": results}


def main():
    parser = argparse.ArgumentParser(description="Quét danh sách Văn bản chờ xử lý trên ĐHTN qua agent-browser CDP")
    parser.add_argument("--cdp", type=int, default=9229, help="Cổng Chrome CDP (mặc định 9229)")
    parser.add_argument("--limit", type=int, default=10, help="Số văn bản tối đa cần quét (mặc định 10)")
    parser.add_argument("--anchor", type=str, default="", help="Dừng khi gặp Số, ký hiệu văn bản này")
    parser.add_argument("--with-chart", action="store_true", help="Mở thêm Biểu đồ xử lý cho từng văn bản")
    parser.add_argument("--read-pdf", action="store_true", help="Đọc text từ khung PDF.js nhúng (chờ textLayer)")
    parser.add_argument("--min-delay", type=float, default=4.0, help="Độ trễ tối thiểu giữa các VB (giây, mặc định 4.0 theo 07-QC/TW)")
    parser.add_argument("--max-delay", type=float, default=6.5, help="Độ trễ tối đa giữa các VB (giây, mặc định 6.5 theo 07-QC/TW)")
    parser.add_argument("--with-memory", action="store_true", help="Gắn gợi ý phân luồng ĐHTN từ trí nhớ kinh nghiệm (agent_episodes)")
    parser.add_argument("--out", type=str, default="data/tmp/dhtn_latest_scan.json", help="Đường dẫn file JSON đầu ra")
    args = parser.parse_args()

    payload = scan_pending_docs(
        cdp_port=args.cdp,
        limit=args.limit,
        anchor=args.anchor,
        with_chart=args.with_chart,
        read_pdf=args.read_pdf,
        min_delay=args.min_delay,
        max_delay=args.max_delay,
    )

    if args.with_memory and payload.get("docs"):
        try:
            base_dir = str(Path(__file__).resolve().parent.parent)
            if base_dir not in sys.path:
                sys.path.insert(0, base_dir)
            from server.services import memory_service

            for doc in payload["docs"]:
                trich_yeu = str(doc.get("trich_yeu") or "")
                co_quan_gui = str(doc.get("co_quan_ban_hanh") or doc.get("noi_gui") or "")
                luong = str((doc.get("chart") or {}).get("summary") or "")
                doc["memory_suggestions"] = memory_service.suggest_dhtn_routing(
                    trich_yeu=trich_yeu,
                    co_quan_gui=co_quan_gui,
                    luong=luong,
                    top_k=3,
                    use_vector=False,
                )
        except Exception as mem_ex:
            print(f"[WARN] Không thể gắn memory_suggestions: {mem_ex}", file=sys.stderr, flush=True)

    out_path = Path(args.out)
    out_path.parent.mkdir(parents=True, exist_ok=True)
    out_path.write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")

    s = payload["stats"]
    print(
        f"Done: {len(payload['docs'])} docs | {s['elapsed_sec']}s | "
        f"timeouts={s['modal_timeouts']} | pdf_ok={s['pdf_read_ok']}/{s['pdf_read_ok'] + s['pdf_empty']} | "
        f"chart_ok={s['chart_ok']} -> {out_path}"
    )
    if s["modal_timeouts"] > 0:
        print(f"[WARNING] Phát hiện {s['modal_timeouts']} văn bản bị MODAL_TIMEOUT! Kiểm tra lại trước khi tổng hợp.", file=sys.stderr)
    return 0


if __name__ == "__main__":
    sys.exit(main())
