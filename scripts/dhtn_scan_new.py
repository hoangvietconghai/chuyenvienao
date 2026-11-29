# -*- coding: utf-8 -*-
"""
scripts/dhtn_scan_new.py
=========================
Công cụ quét 1 lệnh danh sách "Văn bản chờ xử lý" trên ĐHTN (dhtn.dcs.vn)
qua agent-browser --cdp <port> (mặc định 9229).

Tính năng:
- Quét tuần tự 1 luồng với nhịp độ tự nhiên (Human-Paced Throttling).
- Polling động chờ cửa sổ chi tiết mở (tối đa 6s), khắc phục lỗi mạng chậm.
- Trích xuất 13 cột bảng + Table 0 (lịch sử chuyển) + nvCount (Danh sách nhiệm vụ đơn vị).
- Tùy chọn --anchor để dừng ngay khi gặp số hiệu văn bản đã xử lý trước đó.
- Tùy chọn --with-chart để mở thêm Biểu đồ xử lý (tab Danh sách).
- Tùy chọn --read-pdf để bóc tách text từ khung PDF.js nhúng (hoặc file PDF tải về).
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
        self.stats["stdout_chars"] += len(out)
        return r.returncode, out, (r.stderr or "").strip()

    def eval(self, js_code: str):
        b64 = base64.b64encode(js_code.encode("utf-8")).decode("ascii")
        return self.cmd(f"eval \"eval(atob('{b64}'))\"")

    @staticmethod
    def parse_out(out: str):
        if not out:
            return None
        val = json.loads(out)
        if isinstance(val, str):
            return json.loads(val)
        return val


def close_all_modals(ab: ABClient) -> None:
    for _ in range(4):
        _, res_out, _ = ab.eval("""(() => {
            const wins = Array.from(document.querySelectorAll('.z-window-highlighted, .z-window-modal'))
                .filter(w => window.getComputedStyle(w).display !== 'none' && w.offsetHeight > 0);
            if (wins.length === 0) return '0';
            const wTop = wins[wins.length - 1];
            const btnClose = Array.from(wTop.querySelectorAll('button')).find(b => (b.innerText || '').trim() === 'Đóng')
                || wTop.querySelector('.z-window-highlighted-close, .z-window-close');
            if (btnClose) { btnClose.click(); return 'CLOSED_BTN'; }
            return 'NO_BTN';
        })()""")
        if '"0"' in res_out or res_out == "0":
            break
        time.sleep(0.6)


def wait_for_detail_modal(ab: ABClient, timeout_sec: float = 6.0) -> bool:
    deadline = time.time() + timeout_sec
    while time.time() < deadline:
        _, out, _ = ab.eval("""(() => {
            const wins = Array.from(document.querySelectorAll('.z-window-highlighted, .z-window-modal'))
                .filter(w => window.getComputedStyle(w).display !== 'none' && w.offsetHeight > 0);
            if (wins.length === 0) return '0';
            const top = wins[wins.length - 1];
            const txt = top.innerText || '';
            return txt.includes('Thông tin chi tiết văn bản') ? 'READY' : 'LOADING';
        })()""")
        if "READY" in out:
            return True
        time.sleep(0.4)
    return False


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
                    thoi_gian_nhan: (tds[20].innerText || '').trim(),
                    y_kien_chuyen: (tds[22].innerText || '').replace(/\s+/g, ' ').trim(),
                    file: (tds[23].innerText || '').replace(/\s+/g, ' ').trim()
                });
            }
        });
        return JSON.stringify(rows);
    })()
    """
    _, l_out, _ = ab.eval(js_list)
    return ab.parse_out(l_out) or []


def extract_detail(ab: ABClient, read_pdf: bool = False):
    _, d_out, _ = ab.eval(r"""(() => {
        const wins = Array.from(document.querySelectorAll('.z-window-highlighted, .z-window-modal'))
            .filter(w => window.getComputedStyle(w).display !== 'none' && w.offsetHeight > 0);
        const detailWin = wins[wins.length - 1];
        if (!detailWin) return JSON.stringify({err: 'NO_DETAIL'});

        const txt = detailWin.innerText || '';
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
            .find(e => (e.innerText || '').trim() === 'Biểu đồ xử lý');
        if (chartEl) chartEl.classList.add('ab-chart-btn');

        let pdfText = '';
        try {
            const ifr = detailWin.querySelector('iframe');
            if (ifr && ifr.contentDocument && ifr.contentDocument.body) {
                pdfText = (ifr.contentDocument.body.innerText || '').replace(/\s+/g, ' ').trim();
            }
        } catch (e) {}

        return JSON.stringify({
            nvCount,
            tables,
            hasChartBtn: !!chartEl,
            pdfText: pdfText.slice(0, 6000),
            detailTextSample: txt.slice(0, 1500)
        });
    })()""")
    data = ab.parse_out(d_out) or {}
    if not read_pdf:
        data.pop("pdfText", None)
    return data


def extract_chart(ab: ABClient):
    ab.cmd("click .ab-chart-btn")
    time.sleep(1.8)
    _, t_out, _ = ab.eval("""(() => {
        document.querySelectorAll('.ab-listtab-btn').forEach(e => e.classList.remove('ab-listtab-btn'));
        const wins = Array.from(document.querySelectorAll('.z-window-highlighted, .z-window-modal'))
            .filter(w => window.getComputedStyle(w).display !== 'none' && w.offsetHeight > 0);
        const cw = wins[wins.length - 1];
        if (!cw) return '0';
        const tabs = Array.from(cw.querySelectorAll('.z-tab, a, span, div'))
            .filter(e => (e.innerText || '').trim() === 'Danh sách');
        if (tabs.length > 0) { tabs[tabs.length - 1].classList.add('ab-listtab-btn'); return '1'; }
        return '0';
    })()""")
    if "1" not in t_out:
        return {}
    ab.cmd("click .ab-listtab-btn")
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
    return ab.parse_out(c_out) or {}


def scan_pending_docs(
    cdp_port: int = 9229,
    limit: int = 10,
    anchor: str = "",
    with_chart: bool = False,
    read_pdf: bool = False,
    min_delay: float = 1.0,
    max_delay: float = 1.8,
):
    ab = ABClient(cdp_port=cdp_port)
    t_start = time.time()
    close_all_modals(ab)

    # Quay về trang 1
    ab.eval("""(() => {
        const tp = Array.from(document.querySelectorAll('.z-tabpanel'))
            .find(t => window.getComputedStyle(t).display !== 'none' && t.offsetHeight > 0);
        const firstBtn = tp ? tp.querySelector('.z-paging-first') : null;
        if (firstBtn) firstBtn.click();
    })()""")
    time.sleep(2.0)

    results = []
    anchor_norm = anchor.strip().upper()
    stop_scan = False

    while len(results) < limit and not stop_scan:
        page_rows = get_page_rows(ab)
        if not page_rows:
            break

        for idx, row_info in enumerate(page_rows):
            if len(results) >= limit:
                break
            if anchor_norm and row_info.get("so_ky_hieu", "").strip().upper() == anchor_norm:
                print(f"Reached anchor: {row_info['so_ky_hieu']}. Stopping.", flush=True)
                stop_scan = True
                break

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

            if wait_for_detail_modal(ab, timeout_sec=6.0):
                if read_pdf:
                    time.sleep(1.0)
                row_info["detail"] = extract_detail(ab, read_pdf=read_pdf)
                if with_chart and row_info["detail"].get("hasChartBtn"):
                    row_info["chart"] = extract_chart(ab)
                else:
                    row_info["chart"] = {}
            else:
                row_info["detail"] = {"err": "MODAL_TIMEOUT"}
                row_info["chart"] = {}

            close_all_modals(ab)
            results.append(row_info)
            time.sleep(random.uniform(min_delay, max_delay))

        if len(results) < limit and not stop_scan:
            _, has_next, _ = ab.eval("""(() => {
                const tp = Array.from(document.querySelectorAll('.z-tabpanel'))
                    .find(t => window.getComputedStyle(t).display !== 'none' && t.offsetHeight > 0);
                const nextBtn = tp ? tp.querySelector('.z-paging-next') : null;
                if (nextBtn && !nextBtn.disabled && !nextBtn.classList.contains('z-paging-btn-disd')) {
                    nextBtn.click();
                    return '1';
                }
                return '0';
            })()""")
            if "1" not in has_next:
                break
            time.sleep(2.2)

    elapsed = round(time.time() - t_start, 2)
    ab.stats["elapsed_sec"] = elapsed
    ab.stats["est_tokens_io"] = round((ab.stats["stdin_chars"] + ab.stats["stdout_chars"]) / 4)
    return {"stats": ab.stats, "docs": results}


def main():
    parser = argparse.ArgumentParser(description="Quét danh sách Văn bản chờ xử lý trên ĐHTN qua agent-browser CDP")
    parser.add_argument("--cdp", type=int, default=9229, help="Cổng Chrome CDP (mặc định 9229)")
    parser.add_argument("--limit", type=int, default=10, help="Số văn bản tối đa cần quét (mặc định 10)")
    parser.add_argument("--anchor", type=str, default="", help="Dừng khi gặp Số, ký hiệu văn bản này")
    parser.add_argument("--with-chart", action="store_true", help="Mở thêm Biểu đồ xử lý cho từng văn bản")
    parser.add_argument("--read-pdf", action="store_true", help="Đọc text từ khung PDF.js nhúng (nếu cùng origin)")
    parser.add_argument("--out", type=str, default="scratch/dhtn_latest_scan.json", help="Đường dẫn file JSON đầu ra")
    args = parser.parse_args()

    payload = scan_pending_docs(
        cdp_port=args.cdp,
        limit=args.limit,
        anchor=args.anchor,
        with_chart=args.with_chart,
        read_pdf=args.read_pdf,
    )

    out_path = Path(args.out)
    out_path.parent.mkdir(parents=True, exist_ok=True)
    out_path.write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")

    s = payload["stats"]
    print(f"Done: {len(payload['docs'])} docs | {s['elapsed_sec']}s | {s['ab_calls']} calls | ~{s['est_tokens_io']} I/O tokens -> {out_path}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
