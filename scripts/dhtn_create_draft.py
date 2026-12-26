#!/usr/bin/env python3
"""
Trình dự thảo văn bản đi trọn gói lên Hệ thống ĐHTN (dhtn.dcs.vn) qua Chrome CDP 9229.

Mục tiêu:
- Gộp toàn bộ thao tác rời (mở Dự thảo của tôi -> Thêm mới -> Upload .docx -> Điền Trích yếu,
  Thể loại, Nơi nhận -> Thiết lập luồng ký 1 cấp hoặc 2 cấp -> Trình ký) vào 01 lệnh duy nhất
  (~20-25 giây), khắc phục hoàn toàn lỗi ZK re-render đổi ID động và bẫy ẩn Bí thư ở Dòng 2.
- An toàn tuyệt đối (Human-in-the-Loop): Script CHỈ tạo dự thảo và bấm "Trình ký" khi có cờ
  --submit. TUYỆT ĐỐI KHÔNG chứa bất kỳ thao tác Phê duyệt, Ký duyệt, Ký số, Ban hành hay Xoá.

Ví dụ sử dụng:
  # Luồng 2 cấp (Đảng uỷ: Ngô Hoàng Việt phê duyệt -> Bí thư Vũ Thị Thuỳ Trang ký duyệt)
  python scripts/dhtn_create_draft.py ^
      --file "van_ban_du_thao/2026/Cong_van/CV don doc.docx" ^
      --approver "Ngô Hoàng Việt" ^
      --signer "Vũ Thị Thuỳ Trang" ^
      --submit

  # Luồng 1 cấp (Văn phòng Đảng uỷ: Ngô Hoàng Việt ký duyệt)
  python scripts/dhtn_create_draft.py ^
      --file "van_ban_du_thao/2026/Cong_van/CV lay y kien.docx" ^
      --signer "Ngô Hoàng Việt" ^
      --submit
"""

from __future__ import annotations

import argparse
import json
import os
import re
import sys
import time
import unicodedata
from pathlib import Path

import docx

SCRIPT_DIR = Path(__file__).resolve().parent
if str(SCRIPT_DIR) not in sys.path:
    sys.path.insert(0, str(SCRIPT_DIR))

from dhtn_scan_new import ABClient  # noqa: E402


DOC_TYPE_MAP = {
    "CV": "Công văn",
    "KH": "Kế hoạch",
    "BC": "Báo cáo",
    "CTR": "Chương trình",
    "TB": "Thông báo",
    "KL": "Kết luận",
    "TTR": "Tờ trình",
    "NQ": "Nghị quyết",
    "QĐ": "Quyết định",
    "QD": "Quyết định",
    "GM": "Giấy mời",
    "QC": "Quy chế",
    "QĐI": "Quy định",
    "QDI": "Quy định",
    "ĐA": "Đề án",
    "DA": "Đề án",
    "HD": "Hướng dẫn",
    "PA": "Phương án",
}

JS_NORM = (
    "const norm = s => (s||'').replace(/\\u00a0/g, ' ')"
    ".normalize('NFD').replace(/[\\u0300-\\u036f]/g, '')"
    ".replace(/[đĐ]/g, 'd').toLowerCase().trim();"
)


def strip_accents(text: str) -> str:
    s = unicodedata.normalize("NFD", text or "")
    s = "".join(ch for ch in s if unicodedata.category(ch) != "Mn")
    return s.replace("đ", "d").replace("Đ", "D").lower().strip()


def extract_metadata_from_docx(file_path: str) -> dict:
    """Tự động trích xuất Thể loại, Trích yếu, Nơi nhận và Người ký từ tệp .docx chuẩn HD 05."""
    d = docx.Document(file_path)
    meta = {
        "the_loai": "Công văn",
        "trich_yeu": "",
        "noi_nhan": "",
        "nguoi_ky": "",
    }

    # 1. Header Table (Table 0): Số hiệu & Trích yếu (đối với CV)
    if d.tables:
        left_cell = d.tables[0].rows[0].cells[0].text
        lines = [ln.strip() for ln in left_cell.splitlines() if ln.strip()]
        for idx, ln in enumerate(lines):
            m = re.search(r"-([A-Za-zĐđ]+)/(?:ĐU|VPĐU|BXDĐ|UBKT|UBND|MTTQ|BCĐ)", ln)
            if m:
                code = m.group(1).upper()
                meta["the_loai"] = DOC_TYPE_MAP.get(code, meta["the_loai"])
                if code == "CV" and idx + 1 < len(lines):
                    ty = " ".join(lines[idx + 1 :]).strip()
                    ty = re.sub(r"^(?:V/v|v/v)\s+", "", ty)
                    meta["trich_yeu"] = ty
                break

    # Nếu không phải CV, tìm tên loại & trích yếu ở các đoạn đầu thân bài
    if not meta["trich_yeu"]:
        non_empty = [p.text.strip() for p in d.paragraphs if p.text.strip()]
        for idx, txt in enumerate(non_empty[:6]):
            upper = txt.upper()
            if upper in {
                "KẾ HOẠCH",
                "BÁO CÁO",
                "CHƯƠNG TRÌNH",
                "THÔNG BÁO",
                "KẾT LUẬN",
                "TỜ TRÌNH",
                "NGHỊ QUYẾT",
                "QUYẾT ĐỊNH",
                "GIẤY MỜI",
                "QUY CHẾ",
                "QUY ĐỊNH",
                "ĐỀ ÁN",
                "HƯỚNG DẪN",
                "PHƯƠNG ÁN",
            }:
                if idx + 1 < len(non_empty):
                    meta["trich_yeu"] = non_empty[idx + 1]
                break

    # 2. Kính gửi (Table 1 nếu có)
    kinh_gui_items: list[str] = []
    if len(d.tables) >= 2:
        t1_left = strip_accents(d.tables[1].rows[0].cells[0].text)
        if "kinh gui" in t1_left and len(d.tables[1].rows[0].cells) >= 2:
            raw_kg = d.tables[1].rows[0].cells[1].text
            for ln in raw_kg.splitlines():
                cleaned = re.sub(r"^[-–+•]\s*", "", ln.strip()).rstrip(";.").strip()
                if cleaned:
                    kinh_gui_items.append(cleaned)

    # 3. Footer Table (bảng cuối): Nơi nhận & Người ký
    if len(d.tables) >= 2:
        last_tbl = d.tables[-1]
        if len(last_tbl.rows[0].cells) >= 2:
            left_nn = last_tbl.rows[0].cells[0].text
            right_sig = last_tbl.rows[0].cells[1].text
            sig_lines = [ln.strip() for ln in right_sig.splitlines() if ln.strip()]
            if sig_lines:
                meta["nguoi_ky"] = sig_lines[-1]

            nn_items: list[str] = []
            for ln in left_nn.splitlines():
                s = ln.strip()
                if not s or strip_accents(s).startswith("noi nhan"):
                    continue
                cleaned = re.sub(r"^[-–+•]\s*", "", s).rstrip(";.").strip()
                if not cleaned:
                    continue
                if strip_accents(cleaned) in {"nhu tren", "nhu kinh gui"} and kinh_gui_items:
                    nn_items.extend(kinh_gui_items)
                else:
                    nn_items.append(cleaned)
            if nn_items:
                meta["noi_nhan"] = "; ".join(nn_items) + "."

    return meta


def eval_json(ab: ABClient, js: str):
    rc, out, err = ab.eval(js)
    if rc != 0:
        raise RuntimeError(f"eval failed (rc={rc}): {err or out}")
    text = (out or "").strip()
    if not text:
        return None
    try:
        return json.loads(text)
    except json.JSONDecodeError:
        return text


def poll_until(fn, timeout: float = 10.0, interval: float = 0.4, desc: str = "condition"):
    deadline = time.time() + timeout
    last = None
    while time.time() < deadline:
        last = fn()
        if last:
            return last
        time.sleep(interval)
    raise TimeoutError(f"Timeout waiting for {desc} (last={last!r})")


def open_draft_form(ab: ABClient) -> None:
    """Chuyển sang 'Dự thảo của tôi' và mở form 'Thêm mới' bằng click thật CDP."""
    # Kiểm tra xem form Thêm mới đã mở sẵn chưa
    already = eval_json(
        ab,
        f"""(() => {{
            {JS_NORM}
            const ta = [...document.querySelectorAll('textarea')].find(
                el => el.offsetParent !== null && norm(el.placeholder).includes('trich yeu')
            );
            return !!ta;
        }})()""",
    )
    if already:
        return

    # Bấm menu "Dự thảo của tôi"
    eval_json(
        ab,
        f"""(() => {{
            {JS_NORM}
            const items = [...document.querySelectorAll('.expand-sub-menu-name-text, a, span, li')]
                .filter(el => norm(el.textContent) === 'du thao cua toi');
            const target = items.find(el => el.offsetParent !== null) || items[0];
            if (target) target.click();
            return target ? target.id : null;
        }})()""",
    )

    # Chờ nút '+' Thêm mới xuất hiện và click thật qua CDP
    plus_id = poll_until(
        lambda: eval_json(
            ab,
            f"""(() => {{
                {JS_NORM}
                const btn = [...document.querySelectorAll('div.faToolbarButton, a.z-toolbarbutton, button')]
                    .find(el => el.offsetParent !== null && (
                        el.className.includes('fa-plus') || norm(el.title).includes('them')
                    ));
                return btn ? btn.id : null;
            }})()""",
        ),
        timeout=10.0,
        interval=0.5,
        desc="nút Thêm mới (+)",
    )
    ab.cmd(f'click "#{plus_id}"')

    # Chờ ô Trích yếu trên form xuất hiện
    poll_until(
        lambda: eval_json(
            ab,
            f"""(() => {{
                {JS_NORM}
                const ta = [...document.querySelectorAll('textarea')].find(
                    el => el.offsetParent !== null && norm(el.placeholder).includes('trich yeu')
                );
                return ta ? ta.id : null;
            }})()""",
        ),
        timeout=12.0,
        interval=0.5,
        desc="form Thêm mới dự thảo",
    )


def upload_draft_file(ab: ABClient, file_path: Path) -> None:
    """Tải tệp .docx lên đúng ô 'File dự thảo *' và chờ tên tệp hiển thị trên DOM."""
    eval_json(
        ab,
        f"""(() => {{
            {JS_NORM}
            const inputs = [...document.querySelectorAll('input[type=file]')];
            inputs.forEach(i => i.removeAttribute('data-draft-upload'));
            let targetIdx = inputs.findIndex(inp => {{
                const tr = inp.closest('tr, .z-row, .form-group, .row');
                return norm(tr?.textContent || '').includes('du thao');
            }});
            if (targetIdx < 0) targetIdx = 0;
            if (!inputs[targetIdx]) return null;
            inputs[targetIdx].setAttribute('data-draft-upload', '1');
            return targetIdx;
        }})()""",
    )
    rc, out, err = ab.cmd(f'upload "input[data-draft-upload=\'1\']" "{str(file_path)}"')
    if rc != 0:
        raise RuntimeError(f"Upload failed: {err or out}")

    fname = file_path.name
    poll_until(
        lambda: eval_json(
            ab,
            f"""(() => {{
                const fname = {json.dumps(fname)};
                return [...document.querySelectorAll('a, span')].some(
                    el => el.offsetParent !== null && (el.textContent || '').includes(fname)
                );
            }})()""",
        ),
        timeout=12.0,
        interval=0.5,
        desc=f"tệp dự thảo '{fname}' tải lên xong",
    )
    # Nghỉ nhẹ 1s để server ZK hoàn tất auto-parse nội dung file Word (tránh ghi đè Nơi nhận sau này)
    time.sleep(1.0)


def fill_text_field_by_placeholder(ab: ABClient, ph_keyword_ascii: str, value: str) -> None:
    ta_id = eval_json(
        ab,
        f"""(() => {{
            {JS_NORM}
            const ta = [...document.querySelectorAll('textarea, input.z-textbox')].find(
                el => el.offsetParent !== null && norm(el.placeholder).includes({json.dumps(ph_keyword_ascii)})
            );
            return ta ? ta.id : null;
        }})()""",
    )
    if not ta_id:
        raise RuntimeError(f"Không tìm thấy ô nhập có placeholder '{ph_keyword_ascii}'")
    safe_val = value.replace('"', '\\"')
    ab.cmd(f'fill "#{ta_id}" "{safe_val}"')


def select_the_loai(ab: ABClient, the_loai: str) -> str:
    target_norm = strip_accents(the_loai)
    res = eval_json(
        ab,
        f"""(() => {{
            {JS_NORM}
            const target = {json.dumps(target_norm)};
            // Combobox Thể loại là combobox có placeholder "---- Chọn ----" không readonly
            const inps = [...document.querySelectorAll('input.z-combobox-inp')].filter(el => el.offsetParent !== null);
            const inp = inps.find(el => !el.classList.contains('z-combobox-readonly') && norm(el.placeholder).includes('chon'))
                     || inps.find(el => norm(el.closest('tr, .z-row, .form-group')?.textContent || '').includes('the loai'));
            if (!inp) return {{err: 'NO_THE_LOAI_COMBO'}};
            const w = zk.Widget.$(inp);
            w.open();
            let picked = null;
            for (let c = w.firstChild; c; c = c.nextSibling) {{
                const raw = (c.getLabel ? c.getLabel() : (c.$n()?.textContent || '')).replace(/\\u00a0/g, ' ').trim();
                if (norm(raw) === target) {{
                    c.$n().click();
                    w.fire('onSelect', {{items: [c], reference: c}});
                    picked = raw;
                    break;
                }}
            }}
            return {{picked, val: inp.value}};
        }})()""",
    )
    if not isinstance(res, dict) or not res.get("picked"):
        raise RuntimeError(f"Không chọn được Thể loại '{the_loai}': {res}")
    return res["picked"]


def select_flow_row(
    ab: ABClient,
    person_name: str,
    unit_hint: str,
    action_label: str,
) -> dict:
    """
    Điền trọn vẹn 1 dòng luồng ký (Người xử lý -> Đơn vị -> Hành động),
    tự xử lý ZK re-render đổi ID bằng cách truy vấn động theo placeholder.
    """
    person_norm = strip_accents(person_name)
    unit_norm = strip_accents(unit_hint) if unit_hint else ""
    action_norm = strip_accents(action_label)

    # 1. Mở bandbox Người xử lý đang active (dòng cuối cùng)
    eval_json(
        ab,
        f"""(() => {{
            {JS_NORM}
            const bbs = [...document.querySelectorAll('input.z-bandbox-inp')].filter(
                el => el.offsetParent !== null && norm(el.placeholder).includes('nguoi xu ly')
            );
            const target = bbs[bbs.length - 1];
            if (!target) return null;
            const w = zk.Widget.$(target);
            w.setValue('');
            w.fire('onOpen', {{open: true, value: ''}});
            return target.id;
        }})()""",
    )

    # 2. Chờ danh sách lãnh đạo hiện trong .z-bandbox-pp và chọn đúng người
    picked_person = poll_until(
        lambda: eval_json(
            ab,
            f"""(() => {{
                {JS_NORM}
                const targetName = {json.dumps(person_norm)};
                const bbs = [...document.querySelectorAll('input.z-bandbox-inp')].filter(
                    el => el.offsetParent !== null && norm(el.placeholder).includes('nguoi xu ly')
                );
                const target = bbs[bbs.length - 1];
                if (!target) return null;
                zk.Widget.$(target).open();
                const pp = [...document.querySelectorAll('.z-bandbox-pp')].find(el => el.offsetParent !== null);
                if (!pp) return null;
                const row = [...pp.querySelectorAll('tr.z-listitem')].find(
                    r => norm(r.textContent).includes(targetName)
                );
                if (!row) return null;
                const itemW = zk.Widget.$(row);
                const lb = itemW.getListbox();
                row.click();
                if (lb) {{
                    lb.selectItem(itemW);
                    lb.fire('onSelect', {{items: [itemW], reference: itemW}});
                }}
                return row.textContent.replace(/\\s+/g, ' ').trim();
            }})()""",
        ),
        timeout=8.0,
        interval=0.5,
        desc=f"chọn người xử lý '{person_name}'",
    )

    # 3. Chờ combobox Đơn vị có items (hoặc đã tự điền sẵn) và chọn đúng đơn vị
    picked_unit = poll_until(
        lambda: eval_json(
            ab,
            f"""(() => {{
                {JS_NORM}
                const uHint = {json.dumps(unit_norm)};
                const dvs = [...document.querySelectorAll('input.z-combobox-inp')].filter(
                    el => el.offsetParent !== null && norm(el.placeholder).includes('don vi')
                );
                const dv = dvs[dvs.length - 1];
                if (!dv) return null;
                const w = zk.Widget.$(dv);
                const items = [];
                for (let c = w.firstChild; c; c = c.nextSibling) {{
                    const raw = (c.getLabel ? c.getLabel() : (c.$n()?.textContent || '')).replace(/\\u00a0/g, ' ').trim();
                    items.push({{c, raw, n: norm(raw)}});
                }}
                if (!items.length && dv.value) return dv.value;
                if (!items.length) return null;

                // Nếu đã chọn sẵn đúng đơn vị mong muốn -> bỏ qua click tránh re-render thừa
                if (dv.value && (!uHint || norm(dv.value).includes(uHint))) {{
                    return dv.value;
                }}

                w.open();
                let chosen = uHint ? items.find(it => it.n.includes(uHint)) : items[0];
                if (!chosen) chosen = items[0];
                chosen.c.$n().click();
                w.fire('onSelect', {{items: [chosen.c], reference: chosen.c}});
                return chosen.raw;
            }})()""",
        ),
        timeout=8.0,
        interval=0.5,
        desc=f"chọn đơn vị cho '{person_name}'",
    )

    # Chờ nhẹ ZK re-render lại combobox Hành động sau khi chọn Đơn vị
    time.sleep(1.2)

    # 4. Truy vấn động combobox Hành động (ID mới sau re-render) và chọn đúng Phê duyệt / Ký duyệt
    picked_action = poll_until(
        lambda: eval_json(
            ab,
            f"""(() => {{
                {JS_NORM}
                const aTarget = {json.dumps(action_norm)};
                const hds = [...document.querySelectorAll('input.z-combobox-inp')].filter(
                    el => el.offsetParent !== null && norm(el.placeholder).includes('hanh dong')
                );
                const hd = hds[hds.length - 1];
                if (!hd) return null;
                if (norm(hd.value) === aTarget) return hd.value;
                const w = zk.Widget.$(hd);
                const items = [];
                for (let c = w.firstChild; c; c = c.nextSibling) {{
                    const raw = (c.getLabel ? c.getLabel() : (c.$n()?.textContent || '')).replace(/\\u00a0/g, ' ').trim();
                    items.push({{c, raw, n: norm(raw)}});
                }}
                if (!items.length) return null;
                w.open();
                const chosen = items.find(it => it.n === aTarget);
                if (!chosen) return null;
                chosen.c.$n().click();
                w.fire('onSelect', {{items: [chosen.c], reference: chosen.c}});
                return chosen.raw;
            }})()""",
        ),
        timeout=8.0,
        interval=0.5,
        desc=f"chọn hành động '{action_label}' cho '{person_name}'",
    )

    # Xác minh lại lần cuối giá trị Hành động trên DOM
    time.sleep(0.6)
    return {
        "person": picked_person,
        "unit": picked_unit,
        "action": picked_action,
    }


def click_add_flow_row(ab: ABClient) -> None:
    btn_id = eval_json(
        ab,
        f"""(() => {{
            {JS_NORM}
            const b = [...document.querySelectorAll('button')].find(
                el => el.offsetParent !== null && norm(el.textContent).includes('chon nguoi ky theo luong')
            );
            return b ? b.id : null;
        }})()""",
    )
    if not btn_id:
        raise RuntimeError("Không tìm thấy nút 'Chọn người ký theo luồng'")
    ab.cmd(f'click "#{btn_id}"')

    # Chờ bandbox Dòng 2 trống xuất hiện
    poll_until(
        lambda: eval_json(
            ab,
            f"""(() => {{
                {JS_NORM}
                const bbs = [...document.querySelectorAll('input.z-bandbox-inp')].filter(
                    el => el.offsetParent !== null && norm(el.placeholder).includes('nguoi xu ly')
                );
                const last = bbs[bbs.length - 1];
                return (last && !last.value) ? last.id : null;
            }})()""",
        ),
        timeout=8.0,
        interval=0.4,
        desc="dòng luồng ký tiếp theo",
    )


def wait_for_dhtn_loading_clear(
    ab: ABClient,
    initial_grace: float = 1.5,
    max_wait: float = 20.0,
    stable_clear_sec: float = 1.0,
) -> dict:
    """
    Tuân thủ Quy chế 07-QC/TW (mô phỏng 100% hành vi người dùng thật):
    Sau khi upload .docx, AI nền của ĐHTN chạy và hiển thị lớp phủ 'Đang xử lý' khoá màn hình
    (khoảng 5-10 giây). Hàm này CHỈ đọc DOM cục bộ (0 request tới máy chủ) và chờ tuyệt đối
    cho tới khi mọi lớp phủ loading biến mất hoàn toàn rồi mới cho phép tương tác tiếp.
    Nếu AI không kích hoạt hoặc lỗi không điền được gì, hàm tự thoát sạch sau khi màn hình hết khoá.
    """
    t_start = time.time()
    # Chờ nhịp ngắn ban đầu để overlay 'Đang xử lý' kịp xuất hiện sau upload
    time.sleep(initial_grace)

    def is_loading_visible() -> bool:
        return bool(
            eval_json(
                ab,
                f"""(() => {{
                    {JS_NORM}
                    const masks = [...document.querySelectorAll(
                        '.z-apply-mask, .z-apply-loading, .z-loading, .z-loading-indicator, .z-modal-mask'
                    )];
                    if (masks.some(el => el.offsetParent !== null && getComputedStyle(el).visibility !== 'hidden' && getComputedStyle(el).display !== 'none')) {{
                        return true;
                    }}
                    const texts = [...document.querySelectorAll('div, span')].filter(el => {{
                        if (!el.offsetParent) return false;
                        const t = norm(el.textContent);
                        return t.length > 0 && t.length <= 40 && t.includes('dang xu ly');
                    }});
                    return texts.length > 0;
                }})()""",
            )
        )

    saw_loading = False
    clear_since: float | None = None

    while True:
        elapsed = time.time() - t_start
        busy = is_loading_visible()
        if busy:
            saw_loading = True
            clear_since = None
        else:
            if clear_since is None:
                clear_since = time.time()
            # Nếu đã thấy overlay biến mất và yên ổn >= stable_clear_sec -> thoát ngay
            if saw_loading and (time.time() - clear_since) >= stable_clear_sec:
                break
            # Nếu không thấy overlay xuất hiện (AI không chạy/lỗi hoặc đã xong trong initial_grace),
            # chờ thêm đủ 4.5s từ lúc upload để chắc chắn AI không bật muộn rồi đi tiếp
            if not saw_loading and elapsed >= 4.5 and (time.time() - clear_since) >= stable_clear_sec:
                break

        if elapsed >= max_wait:
            break
        time.sleep(0.5)

    # Nhịp nghỉ tự nhiên 1s như người dùng đọc kiểm tra kết quả AI vừa điền
    time.sleep(1.0)
    return {
        "saw_loading_overlay": saw_loading,
        "waited_sec": round(time.time() - t_start, 1),
    }


def verify_and_enforce_fields(ab: ABClient, trich_yeu: str, the_loai: str, noi_nhan: str) -> dict:
    """
    So sánh 3 trường (Trích yếu, Thể loại, Nơi nhận) với dữ liệu chuẩn từ .docx/tham số:
    chỉ điền hoặc ghi đè những ô còn trống hoặc sai lệch do AI ĐHTN trích xuất thiếu/lỗi dấu.
    """
    current = eval_json(
        ab,
        f"""(() => {{
            {JS_NORM}
            const ty = [...document.querySelectorAll('textarea')].find(
                el => el.offsetParent !== null && norm(el.placeholder).includes('trich yeu')
            )?.value || '';
            const nn = [...document.querySelectorAll('textarea')].find(
                el => el.offsetParent !== null && norm(el.placeholder).includes('noi nhan')
            )?.value || '';
            const inps = [...document.querySelectorAll('input.z-combobox-inp')].filter(el => el.offsetParent !== null);
            const tlInp = inps.find(el => !el.classList.contains('z-combobox-readonly') && norm(el.placeholder).includes('chon'))
                       || inps.find(el => norm(el.closest('tr, .z-row, .form-group')?.textContent || '').includes('the loai'));
            return {{trich_yeu: ty.trim(), noi_nhan: nn.trim(), the_loai: (tlInp?.value || '').trim()}};
        }})()""",
    ) or {}

    enforced = []
    if current.get("trich_yeu") != trich_yeu:
        fill_text_field_by_placeholder(ab, "trich yeu", trich_yeu)
        enforced.append("trich_yeu")

    if strip_accents(current.get("the_loai", "")) != strip_accents(the_loai):
        select_the_loai(ab, the_loai)
        enforced.append("the_loai")

    if noi_nhan and current.get("noi_nhan") != noi_nhan:
        fill_text_field_by_placeholder(ab, "noi nhan", noi_nhan)
        enforced.append("noi_nhan")

    return {"before_enforce": current, "enforced": enforced}


def submit_trinh_ky(ab: ABClient) -> dict:
    """Bấm nút 'Trình ký' (và xác nhận hộp thoại nếu có). TUYỆT ĐỐI không ký duyệt/ban hành."""
    btn_id = eval_json(
        ab,
        f"""(() => {{
            {JS_NORM}
            const b = [...document.querySelectorAll('button')].find(
                el => el.offsetParent !== null && norm(el.textContent) === 'trinh ky'
            );
            if (b) b.scrollIntoView({{block: 'center'}});
            return b ? b.id : null;
        }})()""",
    )
    if not btn_id:
        raise RuntimeError("Không tìm thấy nút 'Trình ký'")

    time.sleep(0.3)
    ab.cmd(f'click "#{btn_id}"')
    time.sleep(1.5)

    # Nếu có hộp thoại xác nhận "Đồng ý" / "Có" của riêng thao tác Trình ký -> xác nhận
    confirm_id = eval_json(
        ab,
        f"""(() => {{
            {JS_NORM}
            const box = [...document.querySelectorAll('.z-messagebox-window, .z-window-modal')].find(
                el => el.offsetParent !== null
            );
            if (!box) return null;
            const ok = [...box.querySelectorAll('button')].find(
                b => b.offsetParent !== null && ['dong y', 'co', 'ok', 'xac nhan'].includes(norm(b.textContent))
            );
            return ok ? ok.id : null;
        }})()""",
    )
    if confirm_id:
        ab.cmd(f'click "#{confirm_id}"')
        time.sleep(2.0)

    # Chờ máy chủ xử lý trình ký và đóng form (tối đa 8s, thoát ngay khi form đóng hoặc có lỗi)
    deadline = time.time() + 8.0
    status = {"submitted": False, "errors": []}
    while time.time() < deadline:
        status = eval_json(
            ab,
            f"""(() => {{
                {JS_NORM}
                const errs = [...document.querySelectorAll('.z-errorbox, .z-messagebox-window')].filter(
                    el => el.offsetParent !== null
                ).map(el => el.textContent.replace(/\\s+/g, ' ').trim());
                const stillOpen = [...document.querySelectorAll('button')].some(
                    el => el.offsetParent !== null && norm(el.textContent) === 'trinh ky'
                );
                return {{submitted: !stillOpen && errs.length === 0, errors: errs}};
            }})()""",
        ) or {"submitted": False, "errors": []}
        if status.get("submitted") or status.get("errors"):
            break
        time.sleep(0.5)
    return status


def main() -> int:
    parser = argparse.ArgumentParser(
        description="Tạo và trình ký dự thảo văn bản đi trọn gói trên ĐHTN (dhtn.dcs.vn)."
    )
    parser.add_argument("--file", required=True, help="Đường dẫn tệp .docx dự thảo")
    parser.add_argument("--trich-yeu", default="", help="Trích yếu (để trống để tự đọc từ .docx)")
    parser.add_argument("--the-loai", default="", help="Thể loại văn bản (để trống để tự đọc từ .docx)")
    parser.add_argument("--noi-nhan", default="", help="Nơi nhận (để trống để tự đọc từ .docx)")
    parser.add_argument(
        "--approver",
        default="",
        help="Người phê duyệt Dòng 1 cho luồng 2 cấp (VD: 'Ngô Hoàng Việt'). Để trống nếu luồng 1 cấp.",
    )
    parser.add_argument(
        "--approver-unit",
        default="Văn phòng Đảng ủy xã Công Hải",
        help="Từ khoá đơn vị Dòng 1 (mặc định: 'Văn phòng Đảng ủy xã Công Hải' để mở khoá Bí thư ở Dòng 2).",
    )
    parser.add_argument(
        "--signer",
        required=True,
        help="Người ký duyệt cuối (VD: 'Vũ Thị Thuỳ Trang', 'Nguyễn Xuân Hoàng', hoặc 'Ngô Hoàng Việt').",
    )
    parser.add_argument(
        "--signer-unit",
        default="",
        help="Từ khoá đơn vị Người ký duyệt (để trống tự chọn theo tên người ký).",
    )
    parser.add_argument(
        "--submit",
        action="store_true",
        help="Bấm nút 'Trình ký' sau khi điền xong (nếu không đặt sẽ dừng lại trên form để kiểm tra).",
    )
    parser.add_argument(
        "--inspect-only",
        action="store_true",
        help="Chỉ kiểm tra metadata trích xuất từ .docx (không thao tác trình duyệt).",
    )
    parser.add_argument("--cdp-port", type=int, default=9229, help="Cổng Chrome CDP (mặc định 9229)")
    args = parser.parse_args()

    file_path = Path(args.file).resolve()
    if not file_path.exists():
        print(json.dumps({"ok": False, "error": f"Không tìm thấy tệp: {file_path}"}, ensure_ascii=False))
        return 1

    meta = extract_metadata_from_docx(str(file_path))
    trich_yeu = args.trich_yeu.strip() or meta["trich_yeu"]
    the_loai = args.the_loai.strip() or meta["the_loai"]
    noi_nhan = args.noi_nhan.strip() or meta["noi_nhan"]

    if args.inspect_only:
        print(
            json.dumps(
                {
                    "ok": True,
                    "file": str(file_path),
                    "the_loai": the_loai,
                    "trich_yeu": trich_yeu,
                    "noi_nhan": noi_nhan,
                    "nguoi_ky_trong_file": meta["nguoi_ky"],
                },
                ensure_ascii=False,
                indent=2,
            )
        )
        return 0

    if not trich_yeu:
        print(json.dumps({"ok": False, "error": "Thiếu trích yếu (hãy truyền --trich-yeu)"}, ensure_ascii=False))
        return 1

    t0 = time.time()
    ab = ABClient(cdp_port=args.cdp_port)

    open_draft_form(ab)

    # 1. Upload .docx ĐẦU TIÊN
    upload_draft_file(ab, file_path)

    # 2. CHỜ TUYỆT ĐỐI AI nền của ĐHTN chạy xong (lớp phủ 'Đang xử lý' biến mất hẳn)
    #    Tuyệt đối KHÔNG tương tác chọn luồng ký hay điền form khi màn hình đang bị khoá!
    ai_wait = wait_for_dhtn_loading_clear(ab, initial_grace=1.5, max_wait=20.0)

    # 3. Kiểm tra & bổ sung/sửa 3 trường (Trích yếu, Thể loại, Nơi nhận) đúng thứ tự từ trên xuống
    enforce_res = verify_and_enforce_fields(ab, trich_yeu, the_loai, noi_nhan)

    # 4. Thiết lập Luồng ký (sau khi màn hình hoàn toàn tự do, đúng hành vi người dùng thật)
    flow_summary = []
    if args.approver.strip():
        # Luồng 2 cấp: Dòng 1 Phê duyệt -> Chọn người ký theo luồng -> Dòng 2 Ký duyệt
        r1 = select_flow_row(ab, args.approver.strip(), args.approver_unit.strip(), "Phê duyệt")
        flow_summary.append({"step": 1, **r1})
        click_add_flow_row(ab)
        signer_unit = args.signer_unit.strip() or "Đảng ủy Xã Công Hải"
        r2 = select_flow_row(ab, args.signer.strip(), signer_unit, "Ký duyệt")
        flow_summary.append({"step": 2, **r2})
    else:
        # Luồng 1 cấp (VPĐU): Ký duyệt trực tiếp
        default_unit = (
            "Văn phòng Đảng ủy xã Công Hải"
            if "ngo hoang viet" in strip_accents(args.signer)
            else "Đảng ủy Xã Công Hải"
        )
        signer_unit = args.signer_unit.strip() or default_unit
        r1 = select_flow_row(ab, args.signer.strip(), signer_unit, "Ký duyệt")
        flow_summary.append({"step": 1, **r1})

    submit_res = None
    if args.submit:
        time.sleep(0.8)
        submit_res = submit_trinh_ky(ab)

    elapsed = round(time.time() - t0, 1)
    result = {
        "ok": True,
        "elapsed_sec": elapsed,
        "file": file_path.name,
        "the_loai": the_loai,
        "trich_yeu": trich_yeu,
        "noi_nhan": noi_nhan,
        "ai_wait": ai_wait,
        "fields_enforced": enforce_res["enforced"],
        "flow": flow_summary,
        "submitted": bool(submit_res and submit_res.get("submitted")) if args.submit else False,
        "submit_detail": submit_res,
    }
    print(json.dumps(result, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
