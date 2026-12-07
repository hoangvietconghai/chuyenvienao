#!/usr/bin/env python
# -*- coding: utf-8 -*-
"""
scripts/test_doc_reader.py
==========================
Bộ Unit Test tổng hợp cho:
1. scripts/doc_reader.py (v2): DOCX xen kẽ đoạn/bảng, PDF trích xuất bảng Markdown,
   XLSX nhiều sheet, ảnh chụp PNG/JPG qua Gemini Vision (mock), OCR PDF song song Semaphore(4),
   và Secret Document Gatekeeper.
2. server/services/doc_linter.py: Auto-fix Tầng 1, Cảnh báo cấp huyện / Deadline Sanity /
   Văn bản BI_THAY_THE, Post-Generation Numeric Auditor, và đặt tên file chuẩn AGENTS.md.
3. server/plan_registry.py & server/workflows/wf4_appraisal.py & server/prompts/wf4_tham_dinh.py:
   Đối soát động 20 chỉ tiêu + CĐS, không còn hardcode cũ, xuất hồ sơ chọn lọc
   (mặc định include_bc_tham_dinh=False), bỏ V/v & Phiếu xin ý kiến, và Chế độ 2 Đối soát tiếp thu.
"""

import asyncio
import os
import sys
import tempfile
import unittest
from datetime import date
from pathlib import Path
from unittest.mock import AsyncMock, MagicMock, patch

if hasattr(sys.stdout, "reconfigure"):
    sys.stdout.reconfigure(encoding="utf-8")

BASE_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, BASE_DIR)

from scripts.doc_reader import (
    extract_document_text,
    extract_metadata_heuristics,
    ocr_scanned_pdf,
)
from server.plan_registry import (
    build_appraisal_grounding_context,
    verify_draft_against_indicators,
)
from server.services.doc_linter import (
    audit_numeric_claims,
    build_standard_docx_filename,
    lint_and_fix_payload,
)
from server.workflows.wf4_appraisal import (
    analyze_revision_compliance,
    ensure_cv_lay_y_kien_btv,
    generate_appraisal_documents,
    generate_compliance_table,
    sanitize_bc_appraisal_payload,
)


class TestDocReaderV2(unittest.TestCase):
    def test_read_real_docx(self):
        docx_path = os.path.join(
            BASE_DIR, "van_ban_du_thao", "2026", "Ke_hoach", "TC05_KH_Kiem_tra_chi_muc.docx"
        )
        if os.path.exists(docx_path):
            result = extract_document_text(docx_path)
            self.assertEqual(result["format"], "docx")
            self.assertGreater(len(result["text"]), 100)
        else:
            self.skipTest("Không tìm thấy tệp DOCX mẫu để kiểm tra.")

    def test_read_txt_and_heuristics(self):
        sample_text = """ĐẢNG BỘ TỈNH KHÁNH HOÀ
BAN THƯỜNG VỤ
*
Số 83-KH/TU

ĐẢNG CỘNG SẢN VIỆT NAM
Khánh Hoà, ngày 25 tháng 9 năm 2026

KẾ HOẠCH
về việc triển khai chiến dịch 90 ngày làm sạch dữ liệu đất đai

Thực hiện chỉ đạo của Ban Thường vụ Tỉnh uỷ...
Ban Thường vụ Tỉnh uỷ yêu cầu các địa phương thực hiện các nhiệm vụ sau:
1. Uỷ ban nhân dân cấp xã rà soát toàn bộ dữ liệu địa chính.
"""
        with tempfile.NamedTemporaryFile("w", encoding="utf-8", suffix=".txt", delete=False) as f:
            f.write(sample_text)
            temp_path = f.name

        try:
            result = extract_document_text(temp_path)
            self.assertEqual(result["format"], "txt")
            meta = result["metadata"]
            self.assertEqual(meta["so_hieu"], "83-KH/TU")
            self.assertEqual(meta["ngay_thang"], "25/09/2026")
            self.assertEqual(meta["co_quan_ban_hanh"], "Ban Thường vụ Tỉnh uỷ Khánh Hoà")
            self.assertEqual(meta["suggested_type"], "cap_tren")
            self.assertEqual(meta["suggested_wf"], "wf3_giao_viec")
        finally:
            if os.path.exists(temp_path):
                os.remove(temp_path)

    def test_read_docx_preserves_interleaved_order(self):
        import docx

        doc = docx.Document()
        doc.add_paragraph("ĐOẠN MỞ ĐẦU VĂN BẢN")
        t1 = doc.add_table(rows=2, cols=3)
        t1.rows[0].cells[0].text = "Chỉ tiêu"
        t1.rows[0].cells[1].text = "2025"
        t1.rows[0].cells[2].text = "2026"
        t1.rows[1].cells[0].text = "Chữ ký số"
        t1.rows[1].cells[1].text = "100%"
        t1.rows[1].cells[2].text = "100%"

        doc.add_paragraph("ĐOẠN Ở GIỮA HAI BẢNG")
        t2 = doc.add_table(rows=2, cols=2)
        t2.rows[0].cells[0].text = "Đơn vị"
        t2.rows[0].cells[1].text = "Trạng thái"
        t2.rows[1].cells[0].text = "Đảng ủy xã"
        t2.rows[1].cells[1].text = "Hoàn thành"

        doc.add_paragraph("ĐOẠN KẾT THÚC VĂN BẢN")

        with tempfile.NamedTemporaryFile(suffix=".docx", delete=False) as f:
            docx_path = f.name

        try:
            doc.save(docx_path)
            result = extract_document_text(docx_path)
            text = result["text"]
            self.assertEqual(result["format"], "docx")

            idx_p1 = text.index("ĐOẠN MỞ ĐẦU VĂN BẢN")
            idx_t1 = text.index("| Chữ ký số | 100% | 100% |")
            idx_p2 = text.index("ĐOẠN Ở GIỮA HAI BẢNG")
            idx_t2 = text.index("| Đảng uỷ xã | Hoàn thành |")
            idx_p3 = text.index("ĐOẠN KẾT THÚC VĂN BẢN")

            self.assertTrue(idx_p1 < idx_t1 < idx_p2 < idx_t2 < idx_p3)
        finally:
            if os.path.exists(docx_path):
                os.remove(docx_path)

    def test_read_pdf_generation_and_table(self):
        try:
            import fitz
        except ImportError:
            self.skipTest("PyMuPDF không được cài đặt")

        with tempfile.NamedTemporaryFile(suffix=".pdf", delete=False) as f:
            pdf_path = f.name

        try:
            doc = fitz.open()
            page = doc.new_page()
            sample_text = (
                "ĐẢNG UỶ XÃ CÔNG HẢI\n"
                "Số 12-BC/UBND\n"
                "Báo cáo tình hình tuần 40\n\n"
                "Kính gửi: Thường trực Đảng uỷ xã Công Hải.\n\n"
                "Thực hiện sự phân công và chỉ đạo của Ban Thường vụ Đảng uỷ xã, Uỷ ban nhân dân xã "
                "báo cáo tóm tắt tình hình kinh tế - xã hội, quốc phòng, an ninh và công tác chỉ đạo điều hành tuần 40. "
                "Trong tuần qua, tình hình an ninh chính trị và trật tự an toàn xã hội trên địa bàn 08 thôn được giữ vững ổn định. "
                "Tiến độ thu ngân sách nhà nước trên địa bàn đạt 85% kế hoạch đề ra. Công tác giải phóng mặt bằng các công trình "
                "trọng điểm nông thôn mới được nhân dân đồng thuận cao. Uỷ ban nhân dân xã tiếp tục rà soát các thủ tục cải cách hành chính."
            )
            font_path = "C:/Windows/Fonts/times.ttf"
            font_arg = {}
            if os.path.exists(font_path):
                page.insert_font(fontname="times", fontfile=font_path)
                font_arg["fontname"] = "times"

            page.insert_textbox(fitz.Rect(50, 50, 550, 300), sample_text, fontsize=11, **font_arg)

            # Vẽ 1 bảng lưới 3 hàng x 2 cột để kiểm tra page.find_tables()
            x_cols = [50, 260, 480]
            y_rows = [330, 360, 390, 420]
            shape = page.new_shape()
            for y in y_rows:
                shape.draw_line(fitz.Point(x_cols[0], y), fitz.Point(x_cols[-1], y))
            for x in x_cols:
                shape.draw_line(fitz.Point(x, y_rows[0]), fitz.Point(x, y_rows[-1]))
            shape.finish(color=(0, 0, 0), width=1)
            shape.commit()

            cells_data = [
                ("Linh vuc", "Ket qua"),
                ("Thu ngan sach", "85%"),
                ("Giai ngan", "100%"),
            ]
            for r_idx, (c1, c2) in enumerate(cells_data):
                page.insert_text((x_cols[0] + 6, y_rows[r_idx] + 20), c1, fontsize=10, **font_arg)
                page.insert_text((x_cols[1] + 6, y_rows[r_idx] + 20), c2, fontsize=10, **font_arg)

            doc.save(pdf_path)
            doc.close()

            result = extract_document_text(pdf_path)
            self.assertIn(result["format"], ["pdf", "pdf_scanned_ocr"])
            self.assertIn("Báo cáo tình hình tuần 40", result["text"])
            self.assertIn("Thu ngan sach", result["text"])
            self.assertIn("|", result["text"])
            self.assertEqual(result["metadata"]["suggested_type"], "bao_cao_co_so")
            self.assertEqual(result["metadata"]["suggested_wf"], "wf1_tong_hop_bao_cao")
        finally:
            if os.path.exists(pdf_path):
                os.remove(pdf_path)

    def test_read_xlsx_sheets_to_markdown_and_secret_gatekeeper(self):
        import openpyxl

        wb = openpyxl.Workbook()
        ws1 = wb.active
        ws1.title = "TongHop"
        ws1.append(["STT", "Đơn vị", "Tỷ lệ hoàn thành"])
        ws1.append([1, "Đảng ủy xã", "95%"])
        ws1.append([2, "UBND xã", "100%"])

        ws2 = wb.create_sheet("ChiTiet")
        ws2.append(["Thôn", "Số hộ nghèo"])
        ws2.append(["Bình Tiên", 0])

        with tempfile.NamedTemporaryFile(suffix=".xlsx", delete=False) as f:
            xlsx_path = f.name

        try:
            wb.save(xlsx_path)
            wb.close()

            result = extract_document_text(xlsx_path)
            self.assertEqual(result["format"], "xlsx")
            self.assertEqual(result["page_count"], 2)
            self.assertFalse(result["is_secret"])
            self.assertIn("### Sheet: TongHop", result["text"])
            self.assertIn("### Sheet: ChiTiet", result["text"])
            self.assertIn("| 1 | Đảng uỷ xã | 95% |", result["text"])
            self.assertIn("| Bình Tiên | 0 |", result["text"])
        finally:
            if os.path.exists(xlsx_path):
                os.remove(xlsx_path)

        # Kiểm tra chốt chặn MẬT trên Excel
        wb_secret = openpyxl.Workbook()
        ws_s = wb_secret.active
        ws_s.append(["ĐỘ MẬT: TỐI MẬT", "Nội dung nhạy cảm"])
        with tempfile.NamedTemporaryFile(suffix=".xlsx", delete=False) as f:
            secret_xlsx = f.name
        try:
            wb_secret.save(secret_xlsx)
            wb_secret.close()
            res_secret = extract_document_text(secret_xlsx)
            self.assertTrue(res_secret["is_secret"])
            self.assertIn("TỐI MẬT", res_secret["secret_warning"])
        finally:
            if os.path.exists(secret_xlsx):
                os.remove(secret_xlsx)

    def test_read_image_ocr_and_secret_gatekeeper(self):
        from PIL import Image

        with tempfile.NamedTemporaryFile(suffix=".png", delete=False) as f:
            img_path = f.name

        try:
            Image.new("RGB", (200, 120), color=(255, 255, 255)).save(img_path)

            mock_client = MagicMock()
            mock_client.ocr_image_with_vision = AsyncMock(
                return_value="ĐỘ MẬT: TUYỆT MẬT\nBáo cáo nhân sự đặc biệt của Tỉnh ủy Khánh Hòa."
            )

            with patch("scripts.doc_reader._get_gemini_vision_client", return_value=mock_client):
                res = extract_document_text(img_path)
                self.assertEqual(res["format"], "image_ocr")
                self.assertIn("Tỉnh uỷ Khánh Hoà", res["text"])
                self.assertTrue(res["is_secret"])
        finally:
            if os.path.exists(img_path):
                os.remove(img_path)

    def test_ocr_scanned_pdf_parallel_semaphore(self):
        active = 0
        max_active = 0

        async def fake_ocr(image_bytes, mime_type="image/jpeg", prompt=""):
            nonlocal active, max_active
            active += 1
            max_active = max(max_active, active)
            await asyncio.sleep(0.05)
            active -= 1
            page_idx = image_bytes.decode("utf-8")
            return f"Nội dung {page_idx}"

        mock_client = MagicMock()
        mock_client.ocr_image_with_vision = fake_ocr
        fake_pages = [(i, f"trang-{i + 1}".encode("utf-8")) for i in range(6)]

        with patch("scripts.doc_reader._extract_pdf_page_images", return_value=(6, fake_pages)), patch(
            "scripts.doc_reader._get_gemini_vision_client", return_value=mock_client
        ):
            res = ocr_scanned_pdf("dummy_scan.pdf", max_pages=10, max_concurrency=4)
            self.assertEqual(res["format"], "pdf_scanned_ocr")
            self.assertEqual(len(res["pages"]), 6)
            self.assertEqual(res["pages"][0], "Nội dung trang-1")
            self.assertEqual(res["pages"][5], "Nội dung trang-6")
            self.assertGreater(max_active, 1)
            self.assertLessEqual(max_active, 4)


class TestDocLinter(unittest.TestCase):
    def test_autofix_tier1_silent(self):
        payload = {
            "doc_type": "CV",
            "co_quan_cap_tren": "ĐẢNG UỶ XÃ CÔNG HẢI",
            "co_quan_ban_hanh": "VĂN PHÒNG ĐẢNG UỶ",
            "dia_danh_ngay": "Công Hải, ngày 15 tháng 10 năm 2026",
            "trich_yeu": "V/v triển khai công tác tại Tỉnh ủy Khánh Hòa",
            "kinh_gui": ["Ủy ban nhân dân xã Công Hải."],
            "noi_dung": [
                "Thực hiện kết luận ngày 5 tháng 3 năm 2026 của Đảng ủy xã.",
                "Giao các đơn vị báo cáo trước ngày 20/12/2026.",
            ],
            "tham_quyen": "VĂN PHÒNG ĐẢNG UỶ",
            "chuc_vu": "PHÓ CHÁNH VĂN PHÒNG",
            "nguoi_ky": "Ngô Hoàng Việt",
        }
        res = lint_and_fix_payload(payload, reference_today=date(2026, 10, 1))
        fixed = res["payload"]

        self.assertEqual(fixed["trich_yeu"], "triển khai công tác tại Tỉnh uỷ Khánh Hoà")
        self.assertEqual(fixed["co_quan_ban_hanh"], "VĂN PHÒNG")
        self.assertEqual(fixed["tham_quyen"], "K/T CHÁNH VĂN PHÒNG")
        self.assertEqual(fixed["kinh_gui"], ["Uỷ ban nhân dân xã Công Hải."])
        self.assertIn("ngày 05/03/2026", fixed["noi_dung"][0])
        self.assertEqual(fixed["dia_danh_ngay"], "Công Hải, ngày 15 tháng 10 năm 2026")
        self.assertGreaterEqual(len(res["auto_fixes"]), 4)

        # Kiểm tra tự xoá kinh_gui với BC
        bc_payload = {
            "doc_type": "BC",
            "trich_yeu": "báo cáo tuần 40",
            "kinh_gui": ["Ban Thường vụ Tỉnh uỷ."],
            "noi_dung": ["Nội dung báo cáo tuần 40."],
        }
        bc_res = lint_and_fix_payload(bc_payload)
        self.assertEqual(bc_res["payload"]["kinh_gui"], [])

    def test_deterministic_warnings_cap_huyen_deadline_citation(self):
        payload = {
            "doc_type": "CV",
            "trich_yeu": "triển khai nhiệm vụ năm 2026",
            "kinh_gui": ["UBND xã."],
            "noi_dung": [
                "Căn cứ Quy chế làm việc số 01-QC/ĐU ngày 02/07/2025 và Quyết định số 10-QĐ/ĐU ngày 10/01/2025.",
                "Đề nghị UBND huyện Thuận Bắc phối hợp thực hiện.",
                "Báo cáo kết quả trước ngày 01/01/2025.",
                "Gửi danh sách chậm nhất ngày 15/08/2026.",  # 15/08/2026 là Thứ 7
            ],
        }

        def fake_citation_checker(codes):
            out = []
            for c in codes:
                if "10-QĐ/ĐU" in c:
                    out.append(
                        {
                            "so_hieu": "10-QĐ/ĐU",
                            "trang_thai_hieu_luc": "BI_THAY_THE",
                            "replaced_by": "55-QĐ/ĐU",
                        }
                    )
            return out

        res = lint_and_fix_payload(
            payload,
            check_citations_fn=fake_citation_checker,
            reference_today=date(2026, 8, 1),
        )
        self.assertFalse(res["passed"])
        codes = {w["code"] for w in res["warnings"]}
        self.assertNotIn("CAP_HUYEN", codes)
        self.assertIn("DEADLINE_PAST", codes)
        self.assertIn("DEADLINE_WEEKEND", codes)
        self.assertIn("CITATION_REPLACED", codes)

        # Kiểm tra đã tự sửa im lặng cụm từ sót cấp huyện mà không tạo cảnh báo
        fixed_body = "\n".join(res["payload"]["noi_dung"])
        self.assertNotIn("huyện Thuận Bắc", fixed_body)
        self.assertIn("UBND xã Công Hải", fixed_body)

        cit_w = [w for w in res["warnings"] if w["code"] == "CITATION_REPLACED"][0]
        self.assertEqual(cit_w["replaced_by"], "55-QĐ/ĐU")

        # Đảm bảo ngày ban hành căn cứ (02/07/2025) không bị nhận nhầm là deadline quá khứ
        past_dates = [w["date"] for w in res["warnings"] if w["code"] == "DEADLINE_PAST"]
        self.assertEqual(past_dates, ["01/01/2025"])

    def test_numeric_auditor(self):
        source = (
            "Đảng bộ xã Công Hải có 382 đảng viên sinh hoạt tại 22 chi bộ và 1 đảng bộ. "
            "Tốc độ tăng trưởng đạt 11 - 12%, thu ngân sách tăng 12%, tổng vốn đầu tư 15 tỷ đồng."
        )
        noi_dung = [
            "Toàn Đảng bộ hiện có 382 đảng viên, mục tiêu tăng trưởng 11-12% và thu ngân sách tăng 12%.",
            "Dự kiến huy động thêm 50 tỷ đồng và đạt tỷ lệ 99% hồ sơ số hoá.",
        ]
        audit = audit_numeric_claims(noi_dung, source_text=source)
        self.assertTrue(audit["source_provided"])
        self.assertIn("382 đảng viên", audit["matched"])
        self.assertIn("12%", audit["matched"])
        self.assertTrue(any("50 tỷ đồng" in x for x in audit["unmatched"]))
        self.assertTrue(any("99%" in x for x in audit["unmatched"]))

    def test_build_standard_docx_filename(self):
        f1 = build_standard_docx_filename("BC", "kết quả thẩm định dự thảo Kế hoạch chuyển đổi số", "ĐU")
        self.assertEqual(f1, "BC thẩm định KH CĐS ĐU.docx")

        f2 = build_standard_docx_filename("CV", "V/v tham gia ý kiến vào dự thảo Kế hoạch công tác", "ĐU")
        self.assertTrue(f2.startswith("CV góp ý"))
        self.assertTrue(f2.endswith("ĐU.docx"))
        self.assertNotIn("V/v", f2)

        f3 = build_standard_docx_filename("KH", 'Kế hoạch: "Chuẩn hoá" dữ liệu Đảng viên/2026?', "ĐU")
        self.assertTrue(f3.endswith(".docx"))
        for bad_ch in '<>:"/\\|?*':
            self.assertNotIn(bad_ch, f3)


class TestPlanRegistryAndWF4(unittest.TestCase):
    def test_no_hardcoded_legacy_artifacts(self):
        files_to_check = [
            Path(BASE_DIR) / "server" / "plan_registry.py",
            Path(BASE_DIR) / "server" / "workflows" / "wf4_appraisal.py",
            Path(BASE_DIR) / "server" / "prompts" / "wf4_tham_dinh.py",
        ]
        forbidden = [
            "817-CV/ĐU",
            "30-CTr/TU",
            "V/v tham gia ý kiến",
            "gửi Phiếu xin ý kiến",
            "gửi phiếu xin ý kiến",
        ]
        for path in files_to_check:
            content = path.read_text(encoding="utf-8")
            for bad in forbidden:
                self.assertNotIn(bad, content, f"Phát hiện chuỗi cũ '{bad}' còn sót trong {path.name}")

    def test_dynamic_indicator_and_cds_verification(self):
        draft = """KẾ HOẠCH
về thực hiện chuyển đổi số và phát triển kinh tế - xã hội năm 2026

II. MỤC TIÊU, CHỈ TIÊU
- Tốc độ tăng tổng giá trị sản phẩm bình quân đạt 11 - 12%.
- Tỷ lệ sử dụng dịch vụ công trực tuyến của người dân và doanh nghiệp đạt 60%.
- Mức độ hài lòng của người dân và doanh nghiệp đối với chính quyền đạt 100%.

IV. TỔ CHỨC THỰC HIỆN
- Các chi bộ tổ chức thực hiện chương trình hành động này nghiêm túc.
- Giao Uỷ ban Kiểm tra Đảng uỷ theo dõi, đôn đốc, tổng hợp báo cáo chung định kỳ.
- Phối hợp với UBND huyện Thuận Bắc triển khai.
"""
        res = verify_draft_against_indicators(draft)
        self.assertTrue(res["cds_related"])
        self.assertGreater(len(res["cds_indicators"]), 10)

        verified_codes = {m["ma_chi_tieu"] for m in res["verified_matches"]}
        self.assertIn("KT_01", verified_codes)

        disc_codes = {d["ma_chi_tieu"] for d in res["discrepancies"]}
        self.assertIn("XH_03", disc_codes)
        self.assertIn("XH_04", disc_codes)
        self.assertIn("THE_THUC_THE_LOAI", disc_codes)
        self.assertIn("PHAN_CONG_NHIEM_VU", disc_codes)
        self.assertIn("CAP_HUYEN_CU", disc_codes)

        ctx = build_appraisal_grounding_context(
            draft, submitting_agency="UBND xã", rag_context="- [284-KH/TU] Kế hoạch Chuyển đổi số tỉnh Khánh Hoà."
        )
        self.assertIn("HỆ THỐNG 20 CHỈ TIÊU", ctx)
        self.assertIn("HỆ CHỈ TIÊU CHUYỂN ĐỔI SỐ 2026-2030", ctx)
        self.assertIn("284-KH/TU", ctx)

    def test_wf4_selective_export_and_cv_btv_rules(self):
        analysis_data = {
            "thong_tin_du_thao": {
                "ten_van_ban": "Kế hoạch chuyển đổi số năm 2026",
                "co_quan_soan_thao": "Uỷ ban nhân dân xã",
                "loai_van_ban": "KH",
                "trich_yeu": "triển khai chuyển đổi số năm 2026",
            },
            "_deterministic_verification": {
                "verified_matches": [
                    {"ma_chi_tieu": "KT_01", "ten_chi_tieu": "Tốc độ tăng trưởng", "gia_tri": "11 - 12%/năm"}
                ],
                "discrepancies": [
                    {
                        "muc_van_ban": "Mục II (Chỉ tiêu DVC trực tuyến)",
                        "van_de": "Chỉ tiêu dịch vụ công trực tuyến ghi 60% thấp hơn chuẩn > 85%.",
                        "de_xuat_sua": "Điều chỉnh lên trên 85% theo Nghị quyết số 01-NQ/ĐH.",
                    }
                ],
            },
            "bc_tham_dinh_payload": {"doc_type": "BC", "noi_dung": []},
            "cv_lay_y_kien_btv_payload": {
                "doc_type": "CV",
                "trich_yeu": "V/v tham gia ý kiến vào dự thảo Kế hoạch chuyển đổi số năm 2026",
                "kinh_gui": ["Các đồng chí Ủy viên Ban Thường vụ Đảng ủy xã."],
                "noi_dung": [
                    "Đề nghị các đồng chí gửi Phiếu xin ý kiến về Văn phòng Đảng ủy trước ngày 20/12/2026."
                ],
            },
        }

        with tempfile.TemporaryDirectory() as tmpdir:
            # 1. Mặc định: KHÔNG xuất BC thẩm định (include_bc_tham_dinh=False)
            files_default = generate_appraisal_documents(analysis_data, custom_dir=tmpdir)
            self.assertNotIn("bc_tham_dinh", files_default)
            self.assertIn("cv_lay_y_kien_btv", files_default)
            self.assertTrue(Path(files_default["cv_lay_y_kien_btv"]).exists())
            cv_name = Path(files_default["cv_lay_y_kien_btv"]).name
            self.assertTrue(cv_name.startswith("CV "))
            self.assertNotIn("CV_lay_y_kien_BTV_", cv_name)

            # Kiểm tra payload CV đã bỏ V/v và bỏ Phiếu xin ý kiến
            cv_payload = ensure_cv_lay_y_kien_btv(analysis_data)
            self.assertFalse(cv_payload["trich_yeu"].lower().startswith("v/v"))
            cv_body = " ".join(cv_payload["noi_dung"]).lower()
            self.assertNotIn("phiếu xin ý kiến", cv_body)
            self.assertIn("văn bản góp ý", cv_body)

            # 2. Khi cán bộ yêu cầu xuất kèm BC thẩm định
            files_with_bc = generate_appraisal_documents(
                analysis_data, custom_dir=tmpdir, include_bc_tham_dinh=True, include_cv_btv=False
            )
            self.assertIn("bc_tham_dinh", files_with_bc)
            self.assertTrue(Path(files_with_bc["bc_tham_dinh"]).exists())

            bc_payload = sanitize_bc_appraisal_payload(analysis_data["bc_tham_dinh_payload"], analysis_data)
            self.assertEqual(bc_payload["kinh_gui"], [])
            self.assertEqual(bc_payload["co_quan_ban_hanh"], "VĂN PHÒNG")
            bc_text = "\n".join(bc_payload["noi_dung"])
            self.assertIn("**1. Đối với thể thức:**", bc_text)
            self.assertIn("**2. Đối với nội dung và số liệu chuyên môn:**", bc_text)
            self.assertIn("**3. Về điều kiện trình:**", bc_text)
            self.assertIn("trên 85%", bc_text)
            self.assertNotIn("phiếu xin ý kiến", bc_text.lower())

    def test_wf4_mode2_revision_compliance(self):
        mock_ai_resp = {
            "data": {
                "tong_quan": {
                    "ten_van_ban": "Kế hoạch chuyển đổi số năm 2026",
                    "co_quan_trinh": "Uỷ ban nhân dân xã",
                },
                "bang_doi_soat": [
                    {
                        "stt": 1,
                        "noi_dung_ket_luan": "Điều chỉnh chỉ tiêu DVC trực tuyến lên trên 85%",
                        "noi_dung_v1": "Đạt 60%",
                        "noi_dung_v2": "Đạt trên 85%",
                        "danh_gia": "Đã tiếp thu",
                        "nhan_xet_de_xuat": "Đã sửa đúng Nghị quyết 01-NQ/ĐH.",
                    },
                    {
                        "stt": 2,
                        "noi_dung_ket_luan": "Bổ sung kinh phí thực hiện cụ thể cho 08 thôn",
                        "noi_dung_v1": "Chưa có kinh phí",
                        "noi_dung_v2": "Có nêu nguồn ngân sách nhưng chưa ghi số tiền",
                        "danh_gia": "Tiếp thu một phần",
                        "nhan_xet_de_xuat": "Đề nghị bổ sung dự toán kinh phí cụ thể.",
                    },
                    {
                        "stt": 3,
                        "noi_dung_ket_luan": "Điều chỉnh phân công UBKT về kiểm tra, giám sát chuyên đề",
                        "noi_dung_v1": "Giao UBKT theo dõi tổng hợp báo cáo chung",
                        "noi_dung_v2": "Vẫn giao UBKT theo dõi tổng hợp báo cáo chung",
                        "danh_gia": "Chưa tiếp thu",
                        "nhan_xet_de_xuat": "Đề nghị UBND xã sửa lại đúng chức năng UBKT.",
                    },
                ],
                "de_xuat_tham_muu": "Đề nghị UBND xã hoàn thiện 02 nội dung còn lại trước khi trình ký.",
            }
        }

        with patch(
            "server.workflows.wf4_appraisal.default_ai_client.call_chat_async",
            new=AsyncMock(return_value=mock_ai_resp),
        ):
            comp = asyncio.run(analyze_revision_compliance("V1 text", "Kết luận text", "V2 text"))

        self.assertEqual(comp["tong_quan"]["tong_so_chi_dao"], 3)
        self.assertEqual(comp["tong_quan"]["da_tiep_thu"], 1)
        self.assertEqual(comp["tong_quan"]["tiep_thu_mot_phan"], 1)
        self.assertEqual(comp["tong_quan"]["chua_tiep_thu"], 1)
        self.assertFalse(comp["tong_quan"]["du_dieu_kien_trinh"])

        with tempfile.TemporaryDirectory() as tmpdir:
            out_docx = str(Path(tmpdir) / "BC doi soat tiep thu VPDU.docx")
            tbl_res = generate_compliance_table(comp, output_path=out_docx, export_docx=True)
            self.assertIn("**Đã tiếp thu**", tbl_res["markdown_table"])
            self.assertIn("**Tiếp thu một phần**", tbl_res["markdown_table"])
            self.assertIn("**Chưa tiếp thu**", tbl_res["markdown_table"])
            self.assertTrue(Path(tbl_res["docx_path"]).exists())


if __name__ == "__main__":
    unittest.main()
