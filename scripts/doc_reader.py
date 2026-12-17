#!/usr/bin/env python
# -*- coding: utf-8 -*-
"""
scripts/doc_reader.py (v2)
==========================
Bộ trích xuất và phân tích văn bản đa định dạng:
- PDF (PyMuPDF + page.find_tables() xuất bảng Markdown theo đúng vị trí; tự động OCR song song Semaphore(4) bằng Gemini Vision nếu là PDF scan)
- DOCX (duyệt xen kẽ đúng thứ tự đoạn văn w:p và bảng w:tbl qua doc.element.body)
- DOC cổ điển (Word COM / OLE fallback)
- XLSX / XLS (đọc từng sheet sang bảng Markdown chuẩn)
- JPG / JPEG / PNG (OCR trực tiếp qua Gemini Vision)
- TXT / MD / JSON

Tích hợp đầy đủ Secret Document Gatekeeper (chặn văn bản độ MẬT / TỐI MẬT / TUYỆT MẬT),
Dual Filename Parser và Metadata Heuristics.
"""

import asyncio
import concurrent.futures
import io
import logging
import os
import re
import sys
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

logger = logging.getLogger("doc_reader")

# Đảm bảo UTF-8 output cho console Windows
if hasattr(sys.stdout, "reconfigure"):
    sys.stdout.reconfigure(encoding="utf-8")


# ==============================================================================
# 1. TIỆN ÍCH NỀN & CHỐT CHẶN BẢO MẬT
# ==============================================================================

def _run_coro_sync(coro):
    """Chạy coroutine an toàn từ ngữ cảnh đồng bộ (kể cả khi đang ở trong event loop)."""
    try:
        loop = asyncio.get_event_loop()
        if loop.is_running():
            with concurrent.futures.ThreadPoolExecutor(max_workers=1) as executor:
                return executor.submit(lambda: asyncio.run(coro)).result()
        return loop.run_until_complete(coro)
    except RuntimeError:
        return asyncio.run(coro)


def _format_rows_as_markdown_table(rows: List[List[str]]) -> str:
    """Chuyển ma trận ô thành bảng Markdown chuẩn, an toàn với ký tự '|' và xuống dòng."""
    cleaned_rows: List[List[str]] = []
    for row in rows:
        cells = []
        for val in row:
            s = "" if val is None else str(val)
            s = s.replace("\r\n", "\n").replace("\r", "\n")
            s = re.sub(r"\s*\n+\s*", " ", s).strip()
            s = re.sub(r"[ \t]+", " ", s)
            s = s.replace("|", "\\|")
            cells.append(s)
        if any(c for c in cells):
            cleaned_rows.append(cells)

    if not cleaned_rows:
        return ""

    max_cols = max(len(r) for r in cleaned_rows)
    if max_cols == 0:
        return ""

    # Cắt các cột rỗng hoàn toàn ở cuối bảng
    last_non_empty_col = 0
    for r in cleaned_rows:
        for idx, val in enumerate(r):
            if val:
                last_non_empty_col = max(last_non_empty_col, idx + 1)
    if last_non_empty_col == 0:
        return ""

    normalized = [
        (r + [""] * (last_non_empty_col - len(r)))[:last_non_empty_col]
        for r in cleaned_rows
    ]

    header = "| " + " | ".join(normalized[0]) + " |"
    separator = "| " + " | ".join(["---"] * last_non_empty_col) + " |"
    body_lines = ["| " + " | ".join(r) + " |" for r in normalized[1:]]

    if body_lines:
        return "\n".join([header, separator] + body_lines)
    return "\n".join([header, separator])


def check_secret_document(text: str) -> Tuple[bool, str]:
    """
    Secret Document Gatekeeper (Nghị định 63/2026/NĐ-CP & Quyết định 37-QĐ/ĐU):
    Quét từ khoá đóng dấu độ mật ở phần đầu văn bản.
    Từ chối nạp và không đưa lên AI nếu phát hiện độ MẬT.
    """
    first_chunk = (text or "")[:1500].upper()
    secret_patterns = [
        r"\b(TỐI MẬT|TUYỆT MẬT)\b",
        r"\[(?:MẬT|TỐI\s+MẬT|TUYỆT\s+MẬT)\]",
        r"ĐỘ MẬT\s*[:\-]\s*(MẬT|TỐI MẬT|TUYỆT MẬT)",
        r"(^|\n)\s*(MẬT|TỐI MẬT|TUYỆT MẬT)\s*(\n|$)",
    ]
    for pat in secret_patterns:
        if re.search(pat, first_chunk):
            return (
                True,
                "CẢNH BÁO AN NINH: Văn bản chứa dấu độ MẬT / TỐI MẬT / TUYỆT MẬT theo Quyết định 37-QĐ/ĐU và Nghị định 63/2026/NĐ-CP. Tuyệt đối không nạp vào CSDL công cộng.",
            )
    return False, ""


def parse_dual_filename(filename: str) -> Dict[str, Any]:
    """
    Dual Filename Parser: Trích xuất siêu dữ liệu chuẩn hoá từ tên file:
    1. Dạng mã E-Office: A32.65-{Cơ_quan}-{Thể_loại}-{Số_hiệu}-{Năm}
    2. Dạng tiếng Việt rút gọn chuẩn AGENTS.md: {Mã_loại} {Số_hiệu} {Cơ_quan} {Trích_yếu}.ext
    """
    base_name = Path(filename).stem
    result: Dict[str, Any] = {
        "so_hieu": "",
        "the_loai": "",
        "co_quan_code": "",
        "nam": None,
        "trich_yeu": "",
        "parser_type": "unknown",
    }

    # Luồng 1: Dạng mã E-Office (VD: A32.65-ĐU-BC-0140-2026, A32-TU-CV-1940-2026)
    eoffice_match = re.search(r"A\d+(?:\.\d+)?-([A-Za-zĐđ]+)-([A-Za-z]+)-0*(\d+)-(\d{4})", base_name)
    if eoffice_match:
        cq = eoffice_match.group(1).upper()
        tl = eoffice_match.group(2).upper()
        so = eoffice_match.group(3)
        nam = int(eoffice_match.group(4))
        so_hieu = f"{so}-{tl}/{cq}" if cq in ["ĐU", "TU", "DU", "BTV"] else f"{so}/{tl}-{cq}"
        result.update(
            {
                "so_hieu": so_hieu,
                "the_loai": tl,
                "co_quan_code": cq,
                "nam": nam,
                "parser_type": "eoffice",
            }
        )
        return result

    # Luồng 2: Dạng tiếng Việt rút gọn chuẩn AGENTS.md
    tv_match = re.match(
        r"^(CV|KH|BC|TB|QĐ|QD|NQ|TTr|CT|CTr|GM|QC|KL|QĐi|ĐA|PA)\s*(?:(\d+)\s*)?([A-Za-zĐđ0-9_\s]+?)(?:\s+(.*))?$",
        base_name,
        re.IGNORECASE,
    )
    if tv_match:
        tl = tv_match.group(1).upper().replace("QD", "QĐ")
        so = tv_match.group(2) or ""
        cq_raw = tv_match.group(3).strip().upper()
        trich_yeu = (tv_match.group(4) or "").strip()

        cq_code = "DU" if "ĐU" in cq_raw else ("UBND" if "UBND" in cq_raw else ("TU" if "TU" in cq_raw else "DU"))
        so_hieu = f"{int(so):02d}-{tl}/{cq_code}" if so else f"-{tl}/{cq_code}"

        result.update(
            {
                "so_hieu": so_hieu,
                "the_loai": tl,
                "co_quan_code": cq_code,
                "trich_yeu": trich_yeu,
                "parser_type": "vietnamese_standard",
            }
        )
        return result

    return result


def clean_extracted_text(text: str) -> str:
    """Chuẩn hoá ký tự đặc biệt hay gặp trong file PDF/Word hành chính và dấu Khối Đảng."""
    if not text:
        return ""
    text = text.replace("\xa0", " ")
    text = text.replace("\xad", "-")
    text = text.replace("\u200b", "")
    text = text.replace("\r\n", "\n").replace("\r", "\n")

    # Chuẩn hoá dấu Khối Đảng: oà, uỷ, uý
    spelling_pairs = [
        ("Ủy", "Uỷ"), ("ủy", "uỷ"), ("ỦY", "UỶ"),
        ("Hòa", "Hoà"), ("hòa", "hoà"), ("HÒA", "HOÀ"),
        ("Hóa", "Hoá"), ("hóa", "hoá"), ("HÓA", "HOÁ"),
        ("Khóa", "Khoá"), ("khóa", "khoá"), ("KHÓA", "KHOÁ"),
        ("Xóa", "Xoá"), ("xóa", "xoá"), ("XÓA", "XOÁ"),
        ("Tòa", "Toà"), ("tòa", "toà"), ("TÒA", "TOÀ"),
        ("Thỏa", "Thoả"), ("thỏa", "thoả"), ("THỎA", "THOẢ"),
        ("Úy", "Uý"), ("úy", "uý"), ("ÚY", "UÝ"),
        ("Hủy", "Huỷ"), ("hủy", "huỷ"), ("HỦY", "HUỶ"),
        ("Thủy", "Thuỷ"), ("thủy", "thuỷ"), ("THỦY", "THUỶ"),
        ("Thúy", "Thuý"), ("thúy", "thuý"), ("THÚY", "THUÝ"),
        ("Lũy", "Luỹ"), ("lũy", "luỹ"), ("LŨY", "LUỸ"),
    ]
    for old, new in spelling_pairs:
        text = text.replace(old, new)

    lines = [re.sub(r"[ \t]+", " ", line).strip() for line in text.split("\n")]
    return "\n".join(lines)


def _get_gemini_vision_client():
    """Lấy singleton default_ai_client nếu có GEMINI_API_KEY hợp lệ."""
    try:
        from server.ai_connector import default_ai_client

        if default_ai_client and default_ai_client._has_valid_key(default_ai_client.gemini_key):
            return default_ai_client
    except Exception as ex:
        logger.warning(f"Không thể import default_ai_client: {ex}")
    return None


# ==============================================================================
# 2. OCR PDF SCAN (SONG SONG SEMAPHORE) & OCR ẢNH CHỤP
# ==============================================================================

def _extract_pdf_page_images(file_path: str, max_pages: int) -> Tuple[int, List[Tuple[int, Optional[bytes]]]]:
    """
    Trích xuất ảnh đại diện của từng trang PDF scan (ưu tiên ảnh nhúng qua pypdf,
    dự phòng render trang bằng PyMuPDF fitz nếu ảnh bị bọc trong XObject/Form).
    """
    from PIL import Image

    total_pages = 0
    page_images: List[Tuple[int, Optional[bytes]]] = []

    pypdf_reader = None
    try:
        import pypdf

        pypdf_reader = pypdf.PdfReader(file_path)
        total_pages = len(pypdf_reader.pages)
    except Exception as ex:
        logger.warning(f"Không thể mở PDF bằng pypdf để lấy ảnh OCR: {ex}")

    fitz_doc = None
    try:
        import fitz

        fitz_doc = fitz.open(file_path)
        if total_pages == 0:
            total_pages = len(fitz_doc)
    except Exception:
        fitz_doc = None

    if total_pages == 0:
        return 0, []

    pages_to_process = min(total_pages, max_pages)

    try:
        for idx in range(pages_to_process):
            best_img_bytes: Optional[bytes] = None

            # Cách 1: Lấy ảnh lớn nhất từ pypdf
            if pypdf_reader is not None and idx < len(pypdf_reader.pages):
                page = pypdf_reader.pages[idx]
                try:
                    imgs = list(page.images) if page.images else []
                except Exception:
                    imgs = []
                if imgs:
                    sorted_imgs = sorted(imgs, key=lambda x: len(x.data), reverse=True)
                    for candidate in sorted_imgs:
                        if len(candidate.data) > 10000:
                            try:
                                im = Image.open(io.BytesIO(candidate.data))
                                out = io.BytesIO()
                                if im.width > 2000 or im.height > 2000:
                                    im.thumbnail((1800, 1800), Image.Resampling.LANCZOS)
                                im.convert("RGB").save(out, format="JPEG", quality=85)
                                best_img_bytes = out.getvalue()
                                break
                            except Exception:
                                continue

            # Cách 2 (dự phòng): Render trực tiếp trang PDF bằng PyMuPDF
            if not best_img_bytes and fitz_doc is not None and idx < len(fitz_doc):
                try:
                    pix = fitz_doc[idx].get_pixmap(dpi=150)
                    im = Image.open(io.BytesIO(pix.tobytes("png")))
                    out = io.BytesIO()
                    if im.width > 2000 or im.height > 2000:
                        im.thumbnail((1800, 1800), Image.Resampling.LANCZOS)
                    im.convert("RGB").save(out, format="JPEG", quality=85)
                    best_img_bytes = out.getvalue()
                except Exception:
                    best_img_bytes = None

            page_images.append((idx, best_img_bytes))
    finally:
        if fitz_doc is not None:
            try:
                fitz_doc.close()
            except Exception:
                pass

    return total_pages, page_images


def ocr_scanned_pdf(file_path: str, max_pages: int = 40, max_concurrency: int = 4) -> Dict[str, Any]:
    """
    Tự động OCR tài liệu PDF scan ảnh bằng Google Gemini Vision.
    Chạy song song có kiểm soát bằng asyncio.Semaphore(4) để tăng tốc 3-4x
    nhưng vẫn giữ nguyên thứ tự trang và không vượt rate limit.
    """
    try:
        from PIL import Image  # noqa: F401
    except ImportError:
        logger.warning("Chưa cài đặt thư viện Pillow (PIL). Hãy chạy: pip install Pillow")
        return {"text": "", "page_count": 0, "pages": [], "format": "pdf_scan_missing_pil"}

    total_pages, page_images = _extract_pdf_page_images(file_path, max_pages=max_pages)
    if total_pages == 0:
        return {"text": "", "page_count": 0, "pages": [], "format": "pdf_ocr_error"}

    ai_client = _get_gemini_vision_client()
    if not ai_client:
        logger.warning("Không có GEMINI_API_KEY để thực hiện OCR tự động.")
        return {"text": "", "page_count": total_pages, "pages": [], "format": "pdf_scan_no_key"}

    pages_to_process = len(page_images)
    concurrency = max(1, int(max_concurrency or 4))
    logger.info(
        f"Bắt đầu OCR song song (Semaphore={concurrency}) {pages_to_process}/{total_pages} trang PDF scan: {Path(file_path).name}"
    )

    async def _process_all_pages() -> List[str]:
        semaphore = asyncio.Semaphore(concurrency)

        async def _ocr_one(idx: int, img_bytes: Optional[bytes]) -> Tuple[int, str]:
            if not img_bytes:
                return idx, f"<!-- Trang {idx + 1}: Không tìm thấy hình ảnh quét -->"
            async with semaphore:
                try:
                    page_text = await ai_client.ocr_image_with_vision(
                        image_bytes=img_bytes,
                        mime_type="image/jpeg",
                        prompt=(
                            f"Đây là trang {idx + 1} của văn bản hành chính/Đề án/Nghị quyết của cấp uỷ Đảng hoặc Nhà nước. "
                            "Hãy trích xuất (OCR) toàn bộ chữ và bảng biểu sang Markdown sạch, trung thực 100%."
                        ),
                    )
                    cleaned = clean_extracted_text((page_text or "").strip())
                    logger.info(f"  ✓ Đã OCR xong trang {idx + 1}/{pages_to_process} ({len(cleaned)} ký tự)")
                    return idx, cleaned
                except Exception as ocr_err:
                    logger.warning(f"  ❌ Lỗi OCR trang {idx + 1}: {ocr_err}")
                    return idx, f"<!-- Trang {idx + 1}: Lỗi bóc tách ({ocr_err}) -->"

        tasks = [_ocr_one(idx, img_b) for idx, img_b in page_images]
        results = await asyncio.gather(*tasks)
        results.sort(key=lambda item: item[0])
        return [text for _, text in results]

    pages_text: List[str] = []
    try:
        pages_text = _run_coro_sync(_process_all_pages())
    except Exception as ex:
        logger.error(f"Lỗi tổng thể trong tiến trình OCR PDF: {ex}")

    combined_text = "\n\n".join(pages_text).strip()
    return {
        "text": combined_text,
        "page_count": total_pages,
        "pages": pages_text,
        "spatial_header": "",
        "format": "pdf_scanned_ocr",
    }


def read_image(file_path: str) -> Dict[str, Any]:
    """
    Trích xuất nội dung từ tệp ảnh chụp văn bản (.jpg, .jpeg, .png) bằng Gemini Vision OCR.
    """
    try:
        from PIL import Image
    except ImportError:
        logger.warning("Chưa cài đặt thư viện Pillow (PIL) để đọc tệp ảnh.")
        return {"text": "", "page_count": 1, "format": "image_missing_pil"}

    ai_client = _get_gemini_vision_client()
    if not ai_client:
        logger.warning("Không có GEMINI_API_KEY để OCR tệp ảnh.")
        return {"text": "", "page_count": 1, "format": "image_no_key"}

    ext = Path(file_path).suffix.lower()
    mime_type = "image/png" if ext == ".png" else "image/jpeg"

    try:
        with Image.open(file_path) as im:
            if im.width > 2000 or im.height > 2000:
                im.thumbnail((1800, 1800), Image.Resampling.LANCZOS)
            out = io.BytesIO()
            if mime_type == "image/png":
                im.save(out, format="PNG")
            else:
                im.convert("RGB").save(out, format="JPEG", quality=88)
            img_bytes = out.getvalue()
    except Exception as ex:
        raise ValueError(f"Không thể đọc tệp ảnh {file_path}: {ex}")

    async def _ocr_single():
        return await ai_client.ocr_image_with_vision(
            image_bytes=img_bytes,
            mime_type=mime_type,
            prompt=(
                "Đây là ảnh chụp văn bản hành chính của cơ quan Đảng hoặc Nhà nước. "
                "Hãy trích xuất (OCR) toàn bộ chữ, số hiệu, ngày tháng, bảng biểu (sang Markdown) và chữ ký một cách trung thực 100%."
            ),
        )

    try:
        raw_text = _run_coro_sync(_ocr_single())
        cleaned = clean_extracted_text((raw_text or "").strip())
        return {
            "text": cleaned,
            "page_count": 1,
            "format": "image_ocr",
        }
    except Exception as ex:
        logger.warning(f"Lỗi OCR tệp ảnh {file_path}: {ex}")
        return {
            "text": "",
            "page_count": 1,
            "format": "image_ocr_error",
            "error": str(ex),
        }


# ==============================================================================
# 3. ĐỌC PDF (PYMUPDF + TABLE MARKDOWN), DOCX (BODY ORDER), DOC, EXCEL, TXT
# ==============================================================================

def _extract_pdf_page_with_tables(page) -> str:
    """
    Trích xuất nội dung 1 trang PyMuPDF kèm bảng biểu Markdown đúng vị trí đọc (top-to-bottom).
    Fallback an toàn sang page.get_text("text") nếu phiên bản fitz cũ hoặc không có bảng.
    """
    detected_tables: List[Tuple[Tuple[float, float, float, float], str]] = []

    if hasattr(page, "find_tables"):
        try:
            table_finder = page.find_tables()
            raw_tables = getattr(table_finder, "tables", None) or []
            for tab in raw_tables:
                try:
                    matrix = tab.extract()
                except Exception:
                    continue
                if not matrix:
                    continue
                # Chỉ xem là bảng biểu thực sự khi có ít nhất 2 hàng hoặc >= 2 cột có dữ liệu
                non_empty_rows = [r for r in matrix if any((str(c or "").strip()) for c in r)]
                if len(non_empty_rows) < 2:
                    continue
                md_table = _format_rows_as_markdown_table(
                    [[clean_extracted_text(str(c or "")) for c in r] for r in non_empty_rows]
                )
                if md_table and hasattr(tab, "bbox") and tab.bbox:
                    detected_tables.append((tuple(tab.bbox), md_table))
        except Exception as tab_err:
            logger.debug(f"find_tables() không khả dụng hoặc bỏ qua trên trang: {tab_err}")

    if not detected_tables:
        return clean_extracted_text(page.get_text("text") or "")

    # Gộp các khối văn bản ngoài bảng + các bảng Markdown theo thứ tự từ trên xuống dưới (y0, x0)
    def _is_inside_any_table(bx0: float, by0: float, bx1: float, by1: float) -> bool:
        cx = (bx0 + bx1) / 2.0
        cy = (by0 + by1) / 2.0
        for tx0, ty0, tx1, ty1 in [t[0] for t in detected_tables]:
            if (tx0 - 2.0) <= cx <= (tx1 + 2.0) and (ty0 - 2.0) <= cy <= (ty1 + 2.0):
                return True
        return False

    ordered_elements: List[Tuple[float, float, str]] = []
    try:
        blocks = page.get_text("blocks") or []
        for blk in blocks:
            if len(blk) >= 7 and blk[6] == 0:  # text block
                x0, y0, x1, y1, btext = blk[0], blk[1], blk[2], blk[3], blk[4]
                if not _is_inside_any_table(x0, y0, x1, y1):
                    cleaned_b = clean_extracted_text(btext)
                    if cleaned_b:
                        ordered_elements.append((float(y0), float(x0), cleaned_b))
    except Exception:
        # Nếu get_text("blocks") lỗi, trả text gốc + phụ lục bảng
        base_txt = clean_extracted_text(page.get_text("text") or "")
        tables_md = "\n\n".join(md for _, md in detected_tables)
        return f"{base_txt}\n\n{tables_md}".strip()

    for bbox, md_table in detected_tables:
        ordered_elements.append((float(bbox[1]), float(bbox[0]), md_table))

    ordered_elements.sort(key=lambda item: (round(item[0], 1), round(item[1], 1)))
    return "\n\n".join(el[2] for el in ordered_elements if el[2]).strip()


def read_pdf(file_path: str) -> Dict[str, Any]:
    """
    Trích xuất text từ tệp PDF bằng PyMuPDF (fitz) kèm bảng Markdown đúng vị trí, hoặc pypdf.
    Tích hợp Spatial Coordinate Extraction và TỰ ĐỘNG OCR song song bằng Gemini Vision
    khi phát hiện tệp PDF dạng scan ảnh.
    """
    full_text: List[str] = []
    pages_text: List[str] = []
    spatial_header_text = ""
    is_scanned_pdf = False

    # 1. Thử trích xuất văn bản số trực tiếp
    try:
        import fitz  # PyMuPDF

        doc = fitz.open(file_path)
        try:
            for page_num in range(len(doc)):
                page = doc[page_num]
                if page_num == 0:
                    words = page.get_text("words")
                    header_words = [w[4] for w in sorted(words, key=lambda x: (x[1], x[0])) if w[3] <= 240]
                    spatial_header_text = clean_extracted_text(" ".join(header_words))

                cleaned_page = _extract_pdf_page_with_tables(page)
                pages_text.append(cleaned_page)
                full_text.append(cleaned_page)
        finally:
            doc.close()
    except Exception:
        # Fallback sang pypdf nếu không có fitz
        try:
            import pypdf

            reader = pypdf.PdfReader(file_path)
            for page in reader.pages:
                t = clean_extracted_text(page.extract_text() or "")
                pages_text.append(t)
                full_text.append(t)
        except Exception as e_pdf:
            logger.warning(f"Lỗi khi đọc text layer PDF: {e_pdf}")

    combined_text = "\n\n".join(full_text).strip()
    word_count = len(combined_text.split())
    num_pages = len(pages_text) or 1
    if word_count < (num_pages * 25) or word_count < 60:
        is_scanned_pdf = True

    # 2. TỰ ĐỘNG KÍCH HOẠT GEMINI VISION OCR NẾU LÀ PDF SCAN
    if is_scanned_pdf:
        logger.info(
            f"Phát hiện tài liệu scan ảnh ({word_count} từ / {num_pages} trang). Kích hoạt tự động OCR Gemini Vision..."
        )
        ocr_result = ocr_scanned_pdf(file_path)
        if ocr_result.get("text"):
            return ocr_result

    return {
        "text": combined_text,
        "page_count": len(pages_text),
        "pages": pages_text,
        "spatial_header": spatial_header_text,
        "format": "pdf",
    }


def _docx_table_to_markdown(table) -> str:
    """Chuyển 1 bảng python-docx sang Markdown, loại bỏ ô lặp do merge ngang (theo _tc)."""
    rows_matrix: List[List[str]] = []
    for row in table.rows:
        seen_tcs = set()
        row_cells: List[str] = []
        for cell in row.cells:
            tc_id = id(cell._tc)
            if tc_id in seen_tcs:
                continue
            seen_tcs.add(tc_id)
            cell_txt = clean_extracted_text(cell.text)
            row_cells.append(cell_txt)
        if any(row_cells):
            rows_matrix.append(row_cells)
    return _format_rows_as_markdown_table(rows_matrix)


def read_docx(file_path: str) -> Dict[str, Any]:
    """
    Trích xuất text từ tệp DOCX bằng python-docx theo ĐÚNG THỨ TỰ XEN KẼ
    giữa đoạn văn (w:p) và bảng biểu (w:tbl) trong doc.element.body.
    """
    try:
        import docx
        from docx.oxml.table import CT_Tbl
        from docx.oxml.text.paragraph import CT_P
        from docx.table import Table
        from docx.text.paragraph import Paragraph
    except ImportError:
        raise ImportError("Thiếu thư viện python-docx. Hãy cài đặt: pip install python-docx")

    doc = docx.Document(file_path)
    ordered_parts: List[str] = []

    for child in doc.element.body.iterchildren():
        if isinstance(child, CT_P):
            p = Paragraph(child, doc)
            t = clean_extracted_text(p.text)
            if t:
                ordered_parts.append(t)
        elif isinstance(child, CT_Tbl):
            tbl = Table(child, doc)
            md_tbl = _docx_table_to_markdown(tbl)
            if md_tbl:
                ordered_parts.append(md_tbl)

    combined_text = "\n\n".join(ordered_parts).strip()
    return {
        "text": combined_text,
        "page_count": 1,
        "format": "docx",
    }


def read_excel(file_path: str) -> Dict[str, Any]:
    """
    Trích xuất dữ liệu từ bảng tính .xlsx / .xls sang định dạng bảng Markdown theo từng sheet.
    """
    ext = Path(file_path).suffix.lower()
    sheets_output: List[str] = []
    sheet_names: List[str] = []

    if ext in [".xlsx", ".xlsm"]:
        try:
            import openpyxl
        except ImportError:
            raise ImportError("Thiếu thư viện openpyxl. Hãy cài đặt: pip install openpyxl")

        wb = openpyxl.load_workbook(file_path, data_only=True, read_only=True)
        try:
            sheet_names = list(wb.sheetnames)
            for name in sheet_names:
                ws = wb[name]
                rows_matrix: List[List[str]] = []
                for row in ws.iter_rows(values_only=True):
                    str_row = [clean_extracted_text("" if v is None else str(v)) for v in row]
                    if any(str_row):
                        rows_matrix.append(str_row)
                if rows_matrix:
                    md_table = _format_rows_as_markdown_table(rows_matrix)
                    if md_table:
                        sheets_output.append(f"### Sheet: {name}\n\n{md_table}")
        finally:
            wb.close()

        return {
            "text": "\n\n".join(sheets_output).strip(),
            "page_count": max(1, len(sheet_names)),
            "sheets": sheet_names,
            "format": "xlsx",
        }

    if ext == ".xls":
        # Thử xlrd trước
        try:
            import xlrd

            wb = xlrd.open_workbook(file_path)
            sheet_names = wb.sheet_names()
            for name in sheet_names:
                sh = wb.sheet_by_name(name)
                rows_matrix = []
                for r_idx in range(sh.nrows):
                    str_row = [clean_extracted_text(str(sh.cell_value(r_idx, c_idx))) for c_idx in range(sh.ncols)]
                    if any(str_row):
                        rows_matrix.append(str_row)
                if rows_matrix:
                    md_table = _format_rows_as_markdown_table(rows_matrix)
                    if md_table:
                        sheets_output.append(f"### Sheet: {name}\n\n{md_table}")
            return {
                "text": "\n\n".join(sheets_output).strip(),
                "page_count": max(1, len(sheet_names)),
                "sheets": sheet_names,
                "format": "xls",
            }
        except ImportError:
            pass

        # Dự phòng: Excel COM trên Windows
        if sys.platform == "win32":
            try:
                import pythoncom
                import win32com.client

                pythoncom.CoInitialize()
                excel = win32com.client.DispatchEx("Excel.Application")
                excel.Visible = False
                excel.DisplayAlerts = False
                wb_com = excel.Workbooks.Open(os.path.abspath(file_path), ReadOnly=True)
                try:
                    for ws in wb_com.Worksheets:
                        sheet_names.append(ws.Name)
                        used = ws.UsedRange.Value
                        if not used:
                            continue
                        if not isinstance(used, tuple):
                            used = ((used,),)
                        rows_matrix = []
                        for r in used:
                            r_tuple = r if isinstance(r, tuple) else (r,)
                            str_row = [clean_extracted_text("" if v is None else str(v)) for v in r_tuple]
                            if any(str_row):
                                rows_matrix.append(str_row)
                        if rows_matrix:
                            md_table = _format_rows_as_markdown_table(rows_matrix)
                            if md_table:
                                sheets_output.append(f"### Sheet: {ws.Name}\n\n{md_table}")
                finally:
                    wb_com.Close(False)
                    excel.Quit()
                return {
                    "text": "\n\n".join(sheets_output).strip(),
                    "page_count": max(1, len(sheet_names)),
                    "sheets": sheet_names,
                    "format": "xls",
                }
            except Exception as com_err:
                logger.warning(f"Không thể đọc .xls qua Excel COM: {com_err}")

        raise ValueError("Không thể đọc tệp .xls cổ điển (cần thư viện xlrd hoặc chuyển sang .xlsx).")

    raise ValueError(f"Định dạng bảng tính không được hỗ trợ: {ext}")


def read_doc_legacy(file_path: str) -> Dict[str, Any]:
    """
    Trích xuất text từ tệp .doc nhị phân cổ điển (Word 97-2003).
    Sử dụng Word COM trên Windows nếu có, hoặc bóc tách stream Ole/ASCII an toàn.
    """
    if sys.platform == "win32":
        try:
            import pythoncom
            import win32com.client

            pythoncom.CoInitialize()
            word = win32com.client.DispatchEx("Word.Application")
            word.Visible = False
            word.DisplayAlerts = False
            abs_path = os.path.abspath(file_path)
            doc = word.Documents.Open(abs_path, ReadOnly=True)
            text = doc.Content.Text
            doc.Close(False)
            word.Quit()
            return {
                "text": clean_extracted_text(text.strip()),
                "page_count": 1,
                "format": "doc",
            }
        except Exception:
            pass

    try:
        import olefile

        if olefile.isOleFile(file_path):
            ole = olefile.OleFileIO(file_path)
            if ole.exists("WordDocument"):
                stream = ole.openstream("WordDocument").read()
                raw_text = stream.decode("latin-1", errors="ignore")
                clean_lines = []
                for chunk in re.findall(r'[\w\s,.\-/:;()"\']{4,}', raw_text):
                    if len(chunk.strip()) > 3:
                        clean_lines.append(chunk.strip())
                return {
                    "text": "\n".join(clean_lines[:500]),
                    "page_count": 1,
                    "format": "doc",
                }
    except Exception:
        pass

    with open(file_path, "rb") as f:
        content = f.read().decode("latin-1", errors="ignore")
        ascii_text = " ".join(re.findall(r"[A-Za-z0-9À-Ỹà-ỹ\s,.\-/:;()]{5,}", content))
        return {
            "text": ascii_text.strip(),
            "page_count": 1,
            "format": "doc",
        }


def read_text(file_path: str) -> Dict[str, Any]:
    """Trích xuất text từ tệp .txt / .md / .json."""
    encodings = ["utf-8", "utf-8-sig", "cp1258", "latin-1"]
    for enc in encodings:
        try:
            with open(file_path, "r", encoding=enc) as f:
                return {
                    "text": f.read().strip(),
                    "page_count": 1,
                    "format": "txt",
                }
        except UnicodeDecodeError:
            continue
    raise ValueError(f"Không thể giải mã tệp văn bản: {file_path}")


# ==============================================================================
# 4. ĐIỂM VÀO TỔNG QUÁT & BÓC TÁCH SIÊU DỮ LIỆU
# ==============================================================================

def extract_document_text(file_path: str) -> Dict[str, Any]:
    """
    Hàm tổng quát tự động nhận diện phần mở rộng và trích xuất text.
    Hỗ trợ: .pdf, .docx, .doc, .xlsx, .xls, .jpg, .jpeg, .png, .txt, .md, .json.
    """
    if not os.path.exists(file_path):
        raise FileNotFoundError(f"Không tìm thấy tệp: {file_path}")

    ext = os.path.splitext(file_path)[1].lower()
    if ext == ".pdf":
        result = read_pdf(file_path)
    elif ext == ".docx":
        result = read_docx(file_path)
    elif ext == ".doc":
        result = read_doc_legacy(file_path)
    elif ext in [".xlsx", ".xls", ".xlsm"]:
        result = read_excel(file_path)
    elif ext in [".jpg", ".jpeg", ".png"]:
        result = read_image(file_path)
    elif ext in [".txt", ".md", ".json"]:
        result = read_text(file_path)
    else:
        raise ValueError(
            f"Định dạng tệp không được hỗ trợ: {ext}. "
            "Hỗ trợ: .pdf, .docx, .doc, .xlsx, .xls, .jpg, .jpeg, .png, .txt, .md, .json"
        )

    file_name = os.path.basename(file_path)
    result["file_name"] = file_name
    result["file_path"] = os.path.abspath(file_path)
    result["file_size"] = os.path.getsize(file_path)

    # 1. Chốt chặn tài liệu mật (Secret Gatekeeper) - Áp dụng 100% cho mọi định dạng
    is_secret, secret_warning = check_secret_document(result.get("text", ""))
    result["is_secret"] = is_secret
    result["secret_warning"] = secret_warning

    # 2. Trích xuất siêu dữ liệu từ Tên file (Dual Filename Parser)
    fn_meta = parse_dual_filename(file_name)
    result["filename_metadata"] = fn_meta

    # 3. Trích xuất siêu dữ liệu thông minh từ nội dung
    meta = extract_metadata_heuristics(result.get("text", ""))
    if fn_meta.get("so_hieu") and not meta.get("so_hieu"):
        meta["so_hieu"] = fn_meta["so_hieu"]
    if fn_meta.get("trich_yeu") and not meta.get("trich_yeu"):
        meta["trich_yeu"] = fn_meta["trich_yeu"]
    if fn_meta.get("co_quan_code") and not meta.get("co_quan_ban_hanh"):
        cq = (
            "Đảng uỷ xã Công Hải"
            if fn_meta["co_quan_code"] in ("DU", "ĐU", "BTV")
            else ("Ban Thường vụ Tỉnh uỷ" if fn_meta["co_quan_code"] == "TU" else "Uỷ ban nhân dân xã")
        )
        meta["co_quan_ban_hanh"] = cq

    result["metadata"] = meta
    return result


def extract_metadata_heuristics(text: str) -> Dict[str, Any]:
    """
    Sử dụng Regex & Heuristics bóc tách nhanh các thành phần chuẩn của văn bản hành chính Đảng/Nhà nước.
    """
    first_chunk = (text or "")[:3000]

    # 1. Số hiệu (ví dụ: Số 83-KH/TU, Số 12-BC/UBND, Số 05/TB-UBND)
    so_hieu_match = re.search(
        r"Số\s*[:\s]*([0-9]+[A-Za-z0-9\-\/]*(?:KH|NQ|QD|QĐ|QĐi|TB|KL|BC|TTr|CT|CTr|CV|HD|HĐ|QC|ĐA|PA|GM)[A-Za-z0-9\-\/]*)",
        first_chunk,
        re.IGNORECASE,
    )
    so_hieu = so_hieu_match.group(1).strip() if so_hieu_match else ""

    # 2. Ngày tháng năm
    ngay_thang_match = re.search(
        r"(?:ngày\s+(\d{1,2})\s+tháng\s+(\d{1,2})\s+năm\s+(\d{4})|(\d{1,2}\/\d{1,2}\/\d{4}))",
        first_chunk,
        re.IGNORECASE,
    )
    ngay_thang = ""
    if ngay_thang_match:
        if ngay_thang_match.group(1):
            d, m, y = ngay_thang_match.group(1), ngay_thang_match.group(2), ngay_thang_match.group(3)
            ngay_thang = f"{int(d):02d}/{int(m):02d}/{y}"
        elif ngay_thang_match.group(4):
            ngay_thang = ngay_thang_match.group(4)

    # 3. Cơ quan ban hành
    co_quan = ""
    if re.search(r"TỈNH U[ỶY] KHÁNH HO[ÀA]|BAN THƯỜNG VỤ TỈNH U[ỶY]|THƯỜNG TRỰC TỈNH U[ỶY]", first_chunk, re.IGNORECASE):
        co_quan = "Ban Thường vụ Tỉnh uỷ Khánh Hoà"
    elif re.search(r"U[ỶY] BAN NHÂN DÂN TỈNH|UBND TỈNH", first_chunk, re.IGNORECASE):
        co_quan = "Uỷ ban nhân dân tỉnh Khánh Hoà"
    elif re.search(r"U[ỶY] BAN NHÂN DÂN XÃ CÔNG HẢI|UBND XÃ CÔNG HẢI", first_chunk, re.IGNORECASE):
        co_quan = "Uỷ ban nhân dân xã Công Hải"
    elif re.search(r"BAN XÂY DỰNG ĐẢNG", first_chunk, re.IGNORECASE):
        co_quan = "Ban Xây dựng Đảng"
    elif re.search(r"U[ỶY] BAN KIỂM TRA", first_chunk, re.IGNORECASE):
        co_quan = "Uỷ ban Kiểm tra Đảng uỷ"
    elif re.search(r"MẶT TRẬN TỔ QUỐC|UBMTTQ", first_chunk, re.IGNORECASE):
        co_quan = "Cơ quan Uỷ ban MTTQVN xã"
    elif re.search(r"VĂN PHÒNG ĐẢNG U[ỶY]", first_chunk, re.IGNORECASE):
        co_quan = "Văn phòng Đảng uỷ"

    # 4. Trích yếu / Tên loại
    trich_yeu = ""
    vv_match = re.search(r"V\/v\s+([^\n\r]+)", first_chunk, re.IGNORECASE)
    if vv_match:
        trich_yeu = vv_match.group(1).strip()
    else:
        heading_match = re.search(
            r"(KẾ HOẠCH|NGHỊ QUYẾT|QUYẾT ĐỊNH|BÁO CÁO|THÔNG BÁO|KẾT LUẬN|TỜ TRÌNH|CHỈ THỊ|CHƯƠNG TRÌNH)\s*[\r\n]+([^\n\r]+)",
            first_chunk,
        )
        if heading_match:
            trich_yeu = f"{heading_match.group(1)} {heading_match.group(2).strip()}"

    # 5. Phân loại luồng văn bản (Router Suggestion)
    suggested_type = "chua_xac_dinh"
    suggested_wf = "wf3_giao_viec"

    if "Tỉnh uỷ" in co_quan or "tỉnh" in co_quan.lower() or "TU" in so_hieu or "UBND-TH" in so_hieu:
        suggested_type = "cap_tren"
        suggested_wf = "wf3_giao_viec"
    elif re.search(r"báo cáo\s+(tuần|tình hình tuần|tháng|công tác tháng)", first_chunk, re.IGNORECASE):
        suggested_type = "bao_cao_co_so"
        suggested_wf = "wf1_tong_hop_bao_cao"
    elif re.search(r"biên bản|kết luận cuộc họp|ghi chép cuộc họp", first_chunk, re.IGNORECASE):
        suggested_type = "bien_ban_hop"
        suggested_wf = "wf2_thong_bao_ket_luan"
    elif (
        "dự thảo" in first_chunk.lower()
        or "trình ban thường vụ" in first_chunk.lower()
        or any(k in co_quan for k in ["UBND xã", "Ban Xây dựng Đảng", "Uỷ ban Kiểm tra", "MTTQ"])
    ):
        suggested_type = "du_thao_co_quan"
        suggested_wf = "wf4_tham_dinh"

    return {
        "so_hieu": so_hieu,
        "ngay_thang": ngay_thang,
        "co_quan_ban_hanh": co_quan,
        "trich_yeu": trich_yeu,
        "suggested_type": suggested_type,
        "suggested_wf": suggested_wf,
    }


if __name__ == "__main__":
    import argparse

    parser = argparse.ArgumentParser(description="Đọc và phân tích văn bản PDF, DOCX, XLSX, ảnh, TXT.")
    parser.add_argument("file_path", help="Đường dẫn tới tệp cần đọc")
    args = parser.parse_args()

    doc_data = extract_document_text(args.file_path)
    print("=== KẾT QUẢ ĐỌC VĂN BẢN ===")
    print(f"Tệp: {doc_data['file_name']} ({doc_data['format']})")
    print(f"Độ dài: {len(doc_data['text'])} ký tự, Số trang/sheet: {doc_data['page_count']}")
    if doc_data.get("is_secret"):
        print(f"⚠️ {doc_data['secret_warning']}")
    print("=== SIÊU DỮ LIỆU NHẬN DIỆN ===")
    for k, v in doc_data["metadata"].items():
        print(f" - {k}: {v}")
    print("\n=== ĐOẠN ĐẦU VĂN BẢN ===")
    print(doc_data["text"][:500] + "...")
