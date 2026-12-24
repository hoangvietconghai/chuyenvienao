#!/usr/bin/env python
# -*- coding: utf-8 -*-
"""
scripts/export_docx.py
======================
Hệ thống tự động sinh tệp Word (.docx) chuẩn thể thức văn bản khối Đảng 
theo Hướng dẫn số 05-HD/VPTW ngày 12/01/2026 của Văn phòng Trung ương Đảng.

Áp dụng cho: Đảng uỷ xã Công Hải, tỉnh Khánh Hoà
Hỗ trợ các thể loại:
  - CV  : Công văn giao việc, chỉ đạo, đôn đốc (-CV/ĐU)
  - KH  : Kế hoạch triển khai, hành động (-KH/ĐU)
  - NQ  : Nghị quyết chuyên đề, nghị quyết năm (-NQ/ĐU)
  - QD  : Quyết định cán bộ, kết nạp đảng, thành lập ban (-QĐ/ĐU)
  - TB  : Thông báo kết luận cuộc họp Thường vụ, Thường trực (-TB/ĐU)
  - KL  : Kết luận Hội nghị Ban Chấp hành (-KL/ĐU)
  - BC  : Báo cáo công tác tháng/quý/năm, chuyên đề (-BC/ĐU)
  - TTr : Tờ trình xin chủ trương, trình cấp trên/nội bộ (-TTr/ĐU)
  - CT  : Chỉ thị công tác (-CT/ĐU)
  - CTr : Chương trình hành động (-CTr/ĐU)
"""

import os
import sys
import json
import re
import argparse
from pathlib import Path
from datetime import datetime
from typing import List, Dict, Any, Optional

BASE_DIR = Path(__file__).resolve().parent.parent
if str(BASE_DIR) not in sys.path:
    sys.path.insert(0, str(BASE_DIR))

if hasattr(sys.stdout, 'reconfigure'):
    sys.stdout.reconfigure(encoding='utf-8')

import docx
from docx.shared import Mm, Pt, RGBColor
from docx.enum.text import WD_ALIGN_PARAGRAPH, WD_LINE_SPACING
from docx.enum.table import WD_TABLE_ALIGNMENT
from docx.oxml import parse_xml, OxmlElement
from docx.oxml.ns import qn


# ==============================================================================
# 1. HELPER XML VÀ ĐỊNH DẠNG CƠ BẢN
# ==============================================================================

def set_cell_margins(cell, top=0, bottom=0, left=0, right=0):
    """Thiết lập padding lề trong của ô bảng (đơn vị: dxa)."""
    tcPr = cell._tc.get_or_add_tcPr()
    tcMar = OxmlElement('w:tcMar')
    for margin_name, val in [('top', top), ('bottom', bottom), ('left', left), ('right', right)]:
        node = OxmlElement(f'w:{margin_name}')
        node.set(qn('w:w'), str(val))
        node.set(qn('w:type'), 'dxa')
        tcMar.append(node)
    tcPr.append(tcMar)


def remove_table_borders(table):
    """Xóa toàn bộ đường viền để tạo lưới bảng ẩn (Invisible Grid)."""
    tblBorders = parse_xml(r'''
        <w:tblBorders xmlns:w="http://schemas.openxmlformats.org/wordprocessingml/2006/main">
            <w:top w:val="none" w:sz="0" w:space="0" w:color="auto"/>
            <w:left w:val="none" w:sz="0" w:space="0" w:color="auto"/>
            <w:bottom w:val="none" w:sz="0" w:space="0" w:color="auto"/>
            <w:right w:val="none" w:sz="0" w:space="0" w:color="auto"/>
            <w:insideH w:val="none" w:sz="0" w:space="0" w:color="auto"/>
            <w:insideV w:val="none" w:sz="0" w:space="0" w:color="auto"/>
        </w:tblBorders>
    ''')
    table._tbl.tblPr.append(tblBorders)


def set_table_borders_grid(table):
    """Thiết lập đường viền lưới liền mảnh màu đen chuẩn văn bản cho bảng số liệu / phụ lục."""
    tblBorders = parse_xml(r'''
        <w:tblBorders xmlns:w="http://schemas.openxmlformats.org/wordprocessingml/2006/main">
            <w:top w:val="single" w:sz="4" w:space="0" w:color="000000"/>
            <w:left w:val="single" w:sz="4" w:space="0" w:color="000000"/>
            <w:bottom w:val="single" w:sz="4" w:space="0" w:color="000000"/>
            <w:right w:val="single" w:sz="4" w:space="0" w:color="000000"/>
            <w:insideH w:val="single" w:sz="4" w:space="0" w:color="000000"/>
            <w:insideV w:val="single" w:sz="4" w:space="0" w:color="000000"/>
        </w:tblBorders>
    ''')
    table._tbl.tblPr.append(tblBorders)


_LINE_SHAPE_COUNTER = 100


def add_horizontal_line(
    paragraph,
    width_pt=192,
    weight_pt=0.75,
    align: Optional[str] = None,
    offset_y_pt: float = 17.5,
    in_front_of_text: bool = True,
):
    """
    Thêm đường kẻ liền ngang màu đen dưới tiêu ngữ Đảng (kéo dài toàn bộ dòng chữ ĐCSVN - 192pt, độ dày 3/4pt).
    Mặc định đặt ở lớp trên cùng (In Front of Text) bằng chuẩn OOXML DrawingML (wp:anchor behindDoc="0" + wp:wrapNone)
    kèm VML Fallback (position:absolute; z-index > 0) để hiển thị đồng nhất trên Microsoft Word và LibreOffice.
    """
    global _LINE_SHAPE_COUNTER
    _LINE_SHAPE_COUNTER += 1
    shape_id = _LINE_SHAPE_COUNTER

    if not in_front_of_text:
        vml_xml = f'''<w:r xmlns:w="http://schemas.openxmlformats.org/wordprocessingml/2006/main" xmlns:v="urn:schemas-microsoft-com:vml">
        <w:pict>
            <v:line from="0,0" to="{width_pt}pt,0" strokecolor="#000000" strokeweight="{weight_pt}pt"/>
        </w:pict>
    </w:r>'''
        paragraph._p.append(parse_xml(vml_xml))
        return

    if align is None:
        if paragraph.alignment == WD_ALIGN_PARAGRAPH.CENTER:
            h_align = "center"
        elif paragraph.alignment == WD_ALIGN_PARAGRAPH.LEFT:
            h_align = "left"
        else:
            h_align = "right"
    else:
        h_align = align.strip().lower()
        if h_align not in ("left", "center", "right"):
            h_align = "right"

    # 1 pt = 12700 EMU
    width_emu = int(round(width_pt * 12700))
    weight_emu = int(round(weight_pt * 12700))
    offset_y_emu = int(round(offset_y_pt * 12700))

    line_xml = f'''<w:r
        xmlns:w="http://schemas.openxmlformats.org/wordprocessingml/2006/main"
        xmlns:mc="http://schemas.openxmlformats.org/markup-compatibility/2006"
        xmlns:wp="http://schemas.openxmlformats.org/drawingml/2006/wordprocessingDrawing"
        xmlns:a="http://schemas.openxmlformats.org/drawingml/2006/main"
        xmlns:wps="http://schemas.microsoft.com/office/word/2010/wordprocessingShape"
        xmlns:v="urn:schemas-microsoft-com:vml"
        xmlns:o="urn:schemas-microsoft-com:office:office">
        <mc:AlternateContent>
            <mc:Choice Requires="wps">
                <w:drawing>
                    <wp:anchor distT="0" distB="0" distL="0" distR="0" simplePos="0" relativeHeight="251659264" behindDoc="0" locked="0" layoutInCell="1" allowOverlap="1">
                        <wp:simplePos x="0" y="0"/>
                        <wp:positionH relativeFrom="column">
                            <wp:align>{h_align}</wp:align>
                        </wp:positionH>
                        <wp:positionV relativeFrom="paragraph">
                            <wp:posOffset>{offset_y_emu}</wp:posOffset>
                        </wp:positionV>
                        <wp:extent cx="{width_emu}" cy="0"/>
                        <wp:effectExtent l="0" t="0" r="0" b="0"/>
                        <wp:wrapNone/>
                        <wp:docPr id="{shape_id}" name="Horizontal Line {shape_id}"/>
                        <wp:cNvGraphicFramePr>
                            <a:graphicFrameLocks/>
                        </wp:cNvGraphicFramePr>
                        <a:graphic>
                            <a:graphicData uri="http://schemas.microsoft.com/office/word/2010/wordprocessingShape">
                                <wps:wsp>
                                    <wps:cNvCnPr>
                                        <a:cxnSpLocks noChangeShapeType="1"/>
                                    </wps:cNvCnPr>
                                    <wps:spPr>
                                        <a:xfrm>
                                            <a:off x="0" y="0"/>
                                            <a:ext cx="{width_emu}" cy="0"/>
                                        </a:xfrm>
                                        <a:prstGeom prst="line">
                                            <a:avLst/>
                                        </a:prstGeom>
                                        <a:noFill/>
                                        <a:ln w="{weight_emu}">
                                            <a:solidFill>
                                                <a:srgbClr val="000000"/>
                                            </a:solidFill>
                                        </a:ln>
                                    </wps:spPr>
                                    <wps:bodyPr/>
                                </wps:wsp>
                            </a:graphicData>
                        </a:graphic>
                    </wp:anchor>
                </w:drawing>
            </mc:Choice>
            <mc:Fallback>
                <w:pict>
                    <v:line id="_x0000_s{1025 + shape_id}" style="position:absolute;left:0;text-align:left;margin-top:{offset_y_pt}pt;z-index:251659264;mso-position-horizontal:{h_align};mso-position-horizontal-relative:column;mso-position-vertical:absolute;mso-position-vertical-relative:paragraph" from="0,0" to="{width_pt}pt,0" strokecolor="#000000" strokeweight="{weight_pt}pt"/>
                </w:pict>
            </mc:Fallback>
        </mc:AlternateContent>
    </w:r>'''
    paragraph._p.append(parse_xml(line_xml))


def parse_markdown_runs(paragraph, text, base_font_size=14, base_font_name="Times New Roman", default_bold=False, default_italic=False):
    """
    Phân tích chuỗi có định dạng markdown cơ bản (***vừa đậm vừa nghiêng***, **in đậm**, *in nghiêng*) 
    và thêm các run tương ứng vào paragraph.
    """
    pattern = r'(\*\*\*.*?\*\*\*|\*\*.*?\*\*|\*.*?\*)'
    tokens = re.split(pattern, text)
    
    for token in tokens:
        if not token:
            continue
        is_bold = default_bold
        is_italic = default_italic
        clean_text = token
        
        if token.startswith('***') and token.endswith('***') and len(token) >= 6:
            is_bold = True
            is_italic = True
            clean_text = token[3:-3]
        elif token.startswith('**') and token.endswith('**') and len(token) >= 4:
            is_bold = True
            clean_text = token[2:-2]
        elif token.startswith('*') and token.endswith('*') and len(token) >= 2:
            is_italic = True
            clean_text = token[1:-1]
            
        run = paragraph.add_run(clean_text)
        run.font.name = base_font_name
        run.font.size = Pt(base_font_size)
        run.font.bold = is_bold
        run.font.italic = is_italic
        run.font.color.rgb = RGBColor(0, 0, 0)


# ==============================================================================
# 2. CLASS PARTY DOCUMENT BUILDER (ENGINE TỔNG QUÁT)
# ==============================================================================

class PartyDocumentBuilder:
    """Bộ tạo lập văn bản Đảng chuẩn thể thức HD 05-HD/VPTW."""

    FOLDER_ROUTING = {
        "CV": "Cong_van",
        "KH": "Ke_hoach",
        "NQ": "Nghi_quyet",
        "QD": "Quyet_dinh",
        "TB": "Thong_bao",
        "KL": "Ket_luan",
        "BC": "Bao_cao",
        "TTr": "To_trinh",
        "CT": "Chi_thi",
        "CTR": "Chuong_trinh",
        "GM": "Giay_moi"
    }

    TYPE_LABELS = {
        "KH": "KẾ HOẠCH",
        "NQ": "NGHỊ QUYẾT",
        "QD": "QUYẾT ĐỊNH",
        "TB": "THÔNG BÁO",
        "KL": "KẾT LUẬN",
        "BC": "BÁO CÁO",
        "TTr": "TỜ TRÌNH",
        "CT": "CHỈ THỊ",
        "CTR": "CHƯƠNG TRÌNH",
        "GM": "GIẤY MỜI"
    }

    DOC_TYPE_ALIASES = {
        "CV": "CV",
        "KH": "KH",
        "NQ": "NQ",
        "QD": "QD",
        "QĐ": "QD",
        "TB": "TB",
        "KL": "KL",
        "BC": "BC",
        "TTR": "TTr",
        "CT": "CT",
        "CTR": "CTR",
        "GM": "GM",
    }

    def __init__(self, data: dict):
        if not isinstance(data, dict):
            raise ValueError("Dữ liệu đầu vào 'data' bắt buộc phải là dict.")
        self.data = data
        raw_type = str(data.get("doc_type") or "CV").strip()
        self.doc_type = self.DOC_TYPE_ALIASES.get(raw_type.upper(), raw_type.upper())
        if self.doc_type != "CV" and self.doc_type not in self.TYPE_LABELS:
            raise ValueError(
                f"Mã loại văn bản không hợp lệ: '{raw_type}'. "
                f"Chỉ hỗ trợ: CV, {', '.join(self.TYPE_LABELS.keys())}."
            )
        self.doc = docx.Document()
        self._setup_core_properties()
        self._setup_page()
        self.body_items: List[Any] = []
        self.appendix_items: List[Any] = []
        self._separate_body_and_appendix()

    def _setup_core_properties(self):
        """Khẳng định bản quyền số trong Document Core Properties (Metadata)."""
        props = self.doc.core_properties
        props.title = "Văn phòng Đảng uỷ xã Công Hải"
        props.author = "Ngô Hoàng Việt"

    def _separate_body_and_appendix(self):
        """Phân tách nội dung văn bản chính và các phụ lục độc lập chuẩn HD 05-HD/VPTW."""
        noi_dung = self.data.get("noi_dung") or []
        if isinstance(noi_dung, str):
            noi_dung = [noi_dung]
        elif not isinstance(noi_dung, list):
            noi_dung = [str(noi_dung)]

        flattened = []
        for item in noi_dung:
            if isinstance(item, str):
                if "|" in item and "\n" in item:
                    for l in item.split("\n"):
                        if l.strip():
                            flattened.append(l.strip())
                else:
                    flattened.append(item.strip())
            elif isinstance(item, dict):
                flattened.append(item)

        # Kiểm tra xem trong flattened có điểm bắt đầu của PHỤ LỤC không
        appendix_start_idx = -1
        for idx, it in enumerate(flattened):
            if isinstance(it, str):
                t = it.strip().upper()
                if re.match(r'^(PHỤ\s*LỤC\b|BẢNG\s*PHỤ\s*LỤC\b)', t):
                    appendix_start_idx = idx
                    break

        if appendix_start_idx != -1:
            self.body_items = flattened[:appendix_start_idx]
            self.appendix_items = flattened[appendix_start_idx:]
        else:
            self.body_items = flattened
            self.appendix_items = []

        # Nếu có trường phu_luc riêng trong data, gộp vào self.appendix_items
        phu_luc = self.data.get("phu_luc")
        if phu_luc:
            if isinstance(phu_luc, str):
                for l in phu_luc.split("\n"):
                    if l.strip():
                        self.appendix_items.append(l.strip())
            elif isinstance(phu_luc, list):
                for it in phu_luc:
                    if isinstance(it, str):
                        for l in it.split("\n"):
                            if l.strip():
                                self.appendix_items.append(l.strip())
                    elif isinstance(it, dict):
                        self.appendix_items.append(it)

    def _setup_page(self):
        """Khổ giấy A4, Lề trang chuẩn: Trái 30mm, Phải 15mm, Trên 20mm, Dưới 20mm."""
        for section in self.doc.sections:
            section.page_width = Mm(210)
            section.page_height = Mm(297)
            section.left_margin = Mm(30)
            section.right_margin = Mm(15)
            section.top_margin = Mm(20)
            section.bottom_margin = Mm(20)
            section.header.is_linked_to_previous = False
            section.footer.is_linked_to_previous = False

        # Cấu hình Style mặc định
        style = self.doc.styles['Normal']
        style.font.name = 'Times New Roman'
        style.font.size = Pt(14)
        style.font.color.rgb = RGBColor(0, 0, 0)
        style.paragraph_format.line_spacing_rule = WD_LINE_SPACING.EXACTLY
        style.paragraph_format.line_spacing = Pt(18)
        style.paragraph_format.space_before = Pt(6)
        style.paragraph_format.space_after = Pt(6)

    def build_header(self):
        """Dựng Bảng 1 hàng 2 cột ẩn viền phần Quốc hiệu / Tiêu đề và Số hiệu."""
        table = self.doc.add_table(rows=1, cols=2)
        table.alignment = WD_TABLE_ALIGNMENT.CENTER
        remove_table_borders(table)

        col1 = table.columns[0]
        col2 = table.columns[1]
        col1.width = Mm(75)
        col2.width = Mm(90)

        cell_left = table.cell(0, 0)
        cell_right = table.cell(0, 1)
        cell_left.width = Mm(75)
        cell_right.width = Mm(90)
        set_cell_margins(cell_left, top=0, bottom=0, left=0, right=70)
        set_cell_margins(cell_right, top=0, bottom=0, left=70, right=0)

        # --- CỘT 1 (TRÁI): Cơ quan ban hành & Số hiệu ---
        so_hieu = self.data.get("so_hieu", f"Số      -{self.doc_type}/ĐU")
        
        # Mặc định cho văn bản Cấp uỷ
        default_tren = "ĐẢNG BỘ TỈNH KHÁNH HOÀ"
        default_bh = "ĐẢNG UỶ XÃ CÔNG HẢI"
        
        # Nhận diện tự động nếu là văn bản của Văn phòng Đảng uỷ (/VPĐU, /VP)
        raw_cq_bh = str(self.data.get("co_quan_ban_hanh", "")).upper()
        if "/VPĐU" in so_hieu.upper() or "/VP" in so_hieu.upper() or "VĂN PHÒNG" in raw_cq_bh:
            default_tren = "ĐẢNG UỶ XÃ CÔNG HẢI"
            default_bh = "VĂN PHÒNG"
        elif "/UBKT" in so_hieu.upper() or "KIỂM TRA" in raw_cq_bh:
            default_tren = "ĐẢNG UỶ XÃ CÔNG HẢI"
            default_bh = "UỶ BAN KIỂM TRA"
        elif "/BXĐĐ" in so_hieu.upper() or "XÂY DỰNG ĐẢNG" in raw_cq_bh:
            default_tren = "ĐẢNG UỶ XÃ CÔNG HẢI"
            default_bh = "BAN XÂY DỰNG ĐẢNG"

        co_quan_tren = self.data.get("co_quan_cap_tren", default_tren)
        co_quan_bh = self.data.get("co_quan_ban_hanh", default_bh)

        # 1. Cơ quan cấp trên
        p_cq_tren = cell_left.paragraphs[0]
        p_cq_tren.alignment = WD_ALIGN_PARAGRAPH.CENTER
        p_cq_tren.paragraph_format.line_spacing_rule = WD_LINE_SPACING.MULTIPLE
        p_cq_tren.paragraph_format.line_spacing = 1.05
        p_cq_tren.paragraph_format.space_before = Pt(0)
        p_cq_tren.paragraph_format.space_after = Pt(1)
        r = p_cq_tren.add_run(co_quan_tren)
        r.font.name = "Times New Roman"
        r.font.size = Pt(14)

        # 2. Cơ quan ban hành
        p_cq_bh = cell_left.add_paragraph()
        p_cq_bh.alignment = WD_ALIGN_PARAGRAPH.CENTER
        p_cq_bh.paragraph_format.line_spacing_rule = WD_LINE_SPACING.MULTIPLE
        p_cq_bh.paragraph_format.line_spacing = 1.05
        p_cq_bh.paragraph_format.space_before = Pt(0)
        p_cq_bh.paragraph_format.space_after = Pt(1)
        r = p_cq_bh.add_run(co_quan_bh)
        r.font.name = "Times New Roman"
        r.font.size = Pt(14)
        r.font.bold = True

        # 3. Dấu sao (*)
        p_sao = cell_left.add_paragraph()
        p_sao.alignment = WD_ALIGN_PARAGRAPH.CENTER
        p_sao.paragraph_format.line_spacing_rule = WD_LINE_SPACING.MULTIPLE
        p_sao.paragraph_format.line_spacing = 1.0
        p_sao.paragraph_format.space_before = Pt(0)
        p_sao.paragraph_format.space_after = Pt(2)
        r = p_sao.add_run("*")
        r.font.name = "Times New Roman"
        r.font.size = Pt(14)
        r.font.bold = True

        # 4. Số hiệu
        p_so = cell_left.add_paragraph()
        p_so.alignment = WD_ALIGN_PARAGRAPH.CENTER
        p_so.paragraph_format.line_spacing_rule = WD_LINE_SPACING.MULTIPLE
        p_so.paragraph_format.line_spacing = 1.05
        p_so.paragraph_format.space_before = Pt(0)
        p_so.paragraph_format.space_after = Pt(3)
        r = p_so.add_run(so_hieu)
        r.font.name = "Times New Roman"
        r.font.size = Pt(14)

        # 5. Nếu là CÔNG VĂN: Trích yếu nằm dưới số hiệu tại cột 1
        if self.doc_type == "CV":
            trich_yeu = self.data.get("trich_yeu", "")
            if trich_yeu:
                p_trichyeu = cell_left.add_paragraph()
                p_trichyeu.alignment = WD_ALIGN_PARAGRAPH.CENTER
                p_trichyeu.paragraph_format.line_spacing_rule = WD_LINE_SPACING.MULTIPLE
                p_trichyeu.paragraph_format.line_spacing = 1.05
                p_trichyeu.paragraph_format.space_before = Pt(0)
                p_trichyeu.paragraph_format.space_after = Pt(0)
                r = p_trichyeu.add_run(trich_yeu)
                r.font.name = "Times New Roman"
                r.font.size = Pt(12)
                r.font.italic = True

        # --- CỘT 2 (PHẢI): Tiêu ngữ Đảng & Ngày tháng ---
        p_tieungu = cell_right.paragraphs[0]
        p_tieungu.alignment = WD_ALIGN_PARAGRAPH.RIGHT
        p_tieungu.paragraph_format.line_spacing_rule = WD_LINE_SPACING.MULTIPLE
        p_tieungu.paragraph_format.line_spacing = 1.05
        p_tieungu.paragraph_format.space_before = Pt(0)
        p_tieungu.paragraph_format.space_after = Pt(10)
        r = p_tieungu.add_run("ĐẢNG CỘNG SẢN VIỆT NAM")
        r.font.name = "Times New Roman"
        r.font.size = Pt(14)
        r.font.bold = True

        # Đường kẻ ngang dưới chân tiêu ngữ (đặt lớp trên cùng - In Front of Text)
        add_horizontal_line(p_tieungu, width_pt=192, weight_pt=0.75, align="right", offset_y_pt=17.5)

        # Ngày tháng năm (tách thoáng dưới đường kẻ tiêu ngữ tương đương 1 dòng trống)
        dia_danh_ngay = self.data.get("dia_danh_ngay", "Công Hải, ngày   tháng   năm 2026")
        p_ngay = cell_right.add_paragraph()
        p_ngay.alignment = WD_ALIGN_PARAGRAPH.RIGHT
        p_ngay.paragraph_format.line_spacing_rule = WD_LINE_SPACING.MULTIPLE
        p_ngay.paragraph_format.line_spacing = 1.05
        p_ngay.paragraph_format.space_before = Pt(14)
        p_ngay.paragraph_format.space_after = Pt(0)
        r = p_ngay.add_run(dia_danh_ngay)
        r.font.name = "Times New Roman"
        r.font.size = Pt(14)
        r.font.italic = True

    def build_title_section(self):
        """Dựng phần Tiêu đề và Trích yếu văn bản (cho các văn bản có tên loại)."""
        # Khoảng đệm sau Header
        p_space = self.doc.add_paragraph()
        p_space.paragraph_format.space_before = Pt(0)
        p_space.paragraph_format.space_after = Pt(6)
        p_space.paragraph_format.line_spacing_rule = WD_LINE_SPACING.MULTIPLE
        p_space.paragraph_format.line_spacing = 1.0

        if self.doc_type != "CV":
            ten_loai = self.data.get("ten_loai", self.TYPE_LABELS.get(self.doc_type, self.doc_type))
            chu_the = self.data.get("chu_the")
            if chu_the is None and self.doc_type == "KL":
                chu_the = "CỦA BAN CHẤP HÀNH ĐẢNG BỘ XÃ"
            trich_yeu = self.data.get("trich_yeu", "")
            title_separator = self.data.get("title_separator")
            if title_separator is None:
                title_separator = (self.doc_type == "KL")

            p_ten = self.doc.add_paragraph()
            p_ten.alignment = WD_ALIGN_PARAGRAPH.CENTER
            p_ten.paragraph_format.space_before = Pt(6)
            p_ten.paragraph_format.space_after = Pt(0 if chu_the else 4)
            p_ten.paragraph_format.line_spacing_rule = WD_LINE_SPACING.MULTIPLE
            p_ten.paragraph_format.line_spacing = 1.0 if chu_the else 1.15
            r = p_ten.add_run(ten_loai.upper())
            r.font.name = "Times New Roman"
            r.font.size = Pt(15)
            r.font.bold = True

            if chu_the:
                p_ct = self.doc.add_paragraph()
                p_ct.alignment = WD_ALIGN_PARAGRAPH.CENTER
                p_ct.paragraph_format.space_before = Pt(0)
                p_ct.paragraph_format.space_after = Pt(0)
                p_ct.paragraph_format.line_spacing_rule = WD_LINE_SPACING.MULTIPLE
                p_ct.paragraph_format.line_spacing = 1.0
                r_ct = p_ct.add_run(str(chu_the).upper())
                r_ct.font.name = "Times New Roman"
                r_ct.font.size = Pt(14)
                r_ct.font.bold = False

            if trich_yeu:
                p_ty = self.doc.add_paragraph()
                p_ty.alignment = WD_ALIGN_PARAGRAPH.CENTER
                p_ty.paragraph_format.space_before = Pt(0)
                p_ty.paragraph_format.space_after = Pt(0 if title_separator else 10)
                p_ty.paragraph_format.line_spacing_rule = WD_LINE_SPACING.MULTIPLE
                p_ty.paragraph_format.line_spacing = 1.0 if title_separator else 1.15
                r = p_ty.add_run(trich_yeu)
                r.font.name = "Times New Roman"
                r.font.size = Pt(14)
                r.font.bold = True

            if title_separator:
                p_sep = self.doc.add_paragraph()
                p_sep.alignment = WD_ALIGN_PARAGRAPH.CENTER
                p_sep.paragraph_format.space_before = Pt(0)
                p_sep.paragraph_format.space_after = Pt(6)
                p_sep.paragraph_format.line_spacing_rule = WD_LINE_SPACING.MULTIPLE
                p_sep.paragraph_format.line_spacing = 1.0
                r_sep = p_sep.add_run("-----")
                r_sep.font.name = "Times New Roman"
                r_sep.font.size = Pt(14)
                r_sep.font.bold = True

        # Khối Kính gửi: BẢNG 1 HÀNG 2 CỘT ẨN VIỀN (Chỉ áp dụng cho Công văn và Tờ trình)
        kinh_gui = self.data.get("kinh_gui", []) if self.doc_type in ("CV", "TTr", "GM") else []
        if kinh_gui:
            if isinstance(kinh_gui, str):
                if "\n" in kinh_gui:
                    kinh_gui = [x.strip() for x in kinh_gui.split("\n") if x.strip()]
                else:
                    kinh_gui = [kinh_gui.strip()]

            kg_table = self.doc.add_table(rows=1, cols=2)
            kg_table.alignment = WD_TABLE_ALIGNMENT.CENTER
            remove_table_borders(kg_table)

            # Tổng độ rộng: 165mm (A4 210mm - trái 30mm - phải 15mm)
            col1_kg = kg_table.columns[0]
            col2_kg = kg_table.columns[1]
            col1_kg.width = Mm(45)
            col2_kg.width = Mm(120)

            cell_kg_l = kg_table.cell(0, 0)
            cell_kg_r = kg_table.cell(0, 1)
            cell_kg_l.width = Mm(45)
            cell_kg_r.width = Mm(120)
            set_cell_margins(cell_kg_l, top=0, bottom=0, left=0, right=40)
            set_cell_margins(cell_kg_r, top=0, bottom=0, left=40, right=0)

            # Cột 1: Chữ "Kính gửi:" CANH SÁT LỀ PHẢI
            p_kg_l = cell_kg_l.paragraphs[0]
            p_kg_l.alignment = WD_ALIGN_PARAGRAPH.RIGHT
            p_kg_l.paragraph_format.line_spacing_rule = WD_LINE_SPACING.EXACTLY
            p_kg_l.paragraph_format.line_spacing = Pt(18)
            p_kg_l.paragraph_format.space_before = Pt(6)
            p_kg_l.paragraph_format.space_after = Pt(6)
            r_l = p_kg_l.add_run("Kính gửi: ")
            r_l.font.name = "Times New Roman"
            r_l.font.size = Pt(14)
            r_l.font.italic = True

            # Cột 2: Danh sách cơ quan nhận CANH SÁT LỀ TRÁI (không bị xuống dòng)
            for idx, target in enumerate(kinh_gui):
                p_t = cell_kg_r.paragraphs[0] if idx == 0 else cell_kg_r.add_paragraph()
                p_t.alignment = WD_ALIGN_PARAGRAPH.LEFT
                p_t.paragraph_format.line_spacing_rule = WD_LINE_SPACING.EXACTLY
                p_t.paragraph_format.line_spacing = Pt(18)
                p_t.paragraph_format.space_before = Pt(6)
                p_t.paragraph_format.space_after = Pt(6)

                target_text = target.strip()
                if len(kinh_gui) > 1 and not target_text.startswith("- "):
                    target_text = f"- {target_text}"

                r_t = p_t.add_run(target_text)
                r_t.font.name = "Times New Roman"
                r_t.font.size = Pt(14)
                r_t.font.bold = False

    def _format_body_paragraph(self, p, first_line_indent_mm=10, before_pt=6, after_pt=6, line_spacing_pt=18, align=WD_ALIGN_PARAGRAPH.JUSTIFY):
        p.alignment = align
        p.paragraph_format.left_indent = Mm(0)
        p.paragraph_format.right_indent = Mm(0)
        p.paragraph_format.first_line_indent = Mm(first_line_indent_mm)
        p.paragraph_format.space_before = Pt(before_pt)
        p.paragraph_format.space_after = Pt(after_pt)
        p.paragraph_format.line_spacing_rule = WD_LINE_SPACING.EXACTLY
        p.paragraph_format.line_spacing = Pt(line_spacing_pt)

    def _render_paragraph_content(self, p, text, default_bold=False, default_italic=False):
        """
        Quy chuẩn in đậm chỉ mục chuẩn HD 05-HD/VPTW và chỉ đạo của Thường trực Đảng uỷ:
        - Trong TẤT CẢ các loại văn bản (NQ, KH, QD, TB, KL, BC, TTr, CV...):
          Phần chỉ mục (1., 2., 3..., a), b)..., - ) VÀ TIÊU ĐỀ CHỈ MỤC (trước dấu hai chấm :) 
          BẮT BUỘC ĐƯỢC IN ĐẬM ĐỒNG BỘ.
        - Toàn bộ nội dung diễn giải sau dấu hai chấm (:) là chữ IN THƯỜNG (trừ các từ bọc markdown cụ thể).
        - Tuyệt đối KHÔNG in đậm cả đoạn nội dung.
        - Tự động chuẩn hóa dù dữ liệu đầu vào là 1. **Tiêu đề:**, **1. Tiêu đề:**, hay 1. Tiêu đề:.
        """
        text = text.strip()
        if not text:
            return

        if default_bold:
            # Nếu đoạn được chỉ định in đậm toàn bộ (ví dụ đề mục lớn)
            parse_markdown_runs(p, text, base_font_size=14, default_bold=True, default_italic=default_italic)
            return

        # Chuẩn hóa nếu dấu - hoặc + vô tình bị bọc trong markdown **: **- Tiêu đề** -> - **Tiêu đề**
        text = re.sub(r'^\*\*\s*([-+])\s*', r'\1 **', text)

        # 1. Nhận diện cấu trúc Chỉ mục kèm Tiêu đề (có dấu hai chấm :)
        colon_idx = text.find(':')
        if colon_idx != -1:
            prefix_part = text[:colon_idx].strip()
            body_part = text[colon_idx + 1:].strip()
            
            # Làm sạch các ký hiệu markdown trong phần tiền tố và tiêu đề để nhận diện
            clean_prefix = prefix_part.replace('***', '').replace('**', '').replace('*', '').strip()
            
            # Khớp tiền tố chỉ mục: Hỗ trợ cả chỉ mục nhiều cấp (1., 1.1., 2.1.) và chữ cái (a), b), đ), a., b., đ.)
            # Tuyệt đối KHÔNG in đậm chỉ mục dấu gạch ngang (-) và dấu cộng (+) (chuẩn Cấp 4, 5 HD 05-HD/VPTW)
            m_pref = re.match(r'^(\d+(?:\.\d+)*\.|[a-zđÀ-Ỹà-ỹ]\)|[a-zđÀ-Ỹà-ỹ]\.)\s*(.*)$', clean_prefix, flags=re.IGNORECASE)
            if m_pref:
                indicator_sym = m_pref.group(1).strip()
                indicator_name = m_pref.group(2).strip()
                # Nếu người dùng bọc tiêu đề bằng *...* (chỉ in nghiêng, không in đậm)
                is_pure_italic = text.startswith('*') and not text.startswith('**')
                # Tiêu đề chỉ mục hợp lệ thường có độ dài vừa phải (<= 180 ký tự)
                if indicator_name and len(indicator_name) <= 180:
                    bold_title = f"{indicator_sym} {indicator_name}:"
                    
                    # In đậm (hoặc in nghiêng nếu bọc *...*) CẢ CHỈ MỤC VÀ TIÊU ĐỀ CHỈ MỤC
                    r_title = p.add_run(bold_title + (" " if body_part else ""))
                    r_title.font.name = "Times New Roman"
                    r_title.font.size = Pt(14)
                    r_title.font.bold = False if is_pure_italic else True
                    r_title.font.italic = True if is_pure_italic else default_italic
                    r_title.font.color.rgb = RGBColor(0, 0, 0)
                    
                    # Dọn sạch các ký tự markdown thừa ở đầu body_part nếu có
                    clean_body = re.sub(r'^\*{1,3}\s*', '', body_part)
                    if clean_body:
                        # BẮT BUỘC: Nội dung sau dấu hai chấm là chữ in thường
                        parse_markdown_runs(p, clean_body, base_font_size=14, default_bold=False, default_italic=default_italic)
                    return

        # 2. Nhận diện Tiêu đề tiểu mục độc lập (ví dụ: "1. Mục tiêu tổng quát", "2. Nhiệm vụ và giải pháp")
        m_sub = re.match(r'^((?:\d+\.|[a-zđÀ-Ỹà-ỹ]\))\s+[A-ZÀ-Ỹ][^.\n]{2,80})$', text, flags=re.IGNORECASE)
        if m_sub:
            clean_sub = text.replace('***', '').replace('**', '').replace('*', '').strip()
            r_sub = p.add_run(clean_sub)
            r_sub.font.name = "Times New Roman"
            r_sub.font.size = Pt(14)
            r_sub.font.bold = True
            r_sub.font.italic = default_italic
            r_sub.font.color.rgb = RGBColor(0, 0, 0)
            return

        # 3. Các đoạn nội dung diễn giải thông thường: không in đậm mặc định
        parse_markdown_runs(p, text, base_font_size=14, default_bold=default_bold, default_italic=default_italic)

    def _render_table_block(self, table_lines: List[str]):
        """Dựng bảng biểu Word chuẩn từ các dòng Markdown table (| Col 1 | Col 2 |)."""
        table_rows = []
        for line in table_lines:
            raw_cells = [c.strip() for c in line.split('|')]
            if len(raw_cells) >= 3:
                cells = raw_cells[1:-1]
            else:
                cells = [c.strip() for c in raw_cells if c.strip()]
            
            # Bỏ qua dòng phân cách markdown |---|---|
            if all(re.match(r'^:?-+:?$', c.strip()) for c in cells if c.strip()):
                continue
            table_rows.append(cells)

        if not table_rows:
            return

        num_cols = max(len(r) for r in table_rows)
        if num_cols == 0:
            return

        # Chuẩn hoá số cột mỗi dòng
        for r in table_rows:
            while len(r) < num_cols:
                r.append("")

        table = self.doc.add_table(rows=len(table_rows), cols=num_cols)
        table.alignment = WD_TABLE_ALIGNMENT.CENTER
        set_table_borders_grid(table)

        # Cấu hình độ rộng cột tối ưu cho khổ A4 lề 30-15mm (chiều rộng in: 165mm)
        if num_cols == 4:
            col_widths = [Mm(15), Mm(75), Mm(45), Mm(30)]
        elif num_cols == 5:
            col_widths = [Mm(12), Mm(65), Mm(30), Mm(28), Mm(30)]
        elif num_cols == 6:
            col_widths = [Mm(10), Mm(55), Mm(25), Mm(25), Mm(25), Mm(25)]
        elif num_cols == 7:
            col_widths = [Mm(10), Mm(50), Mm(22), Mm(22), Mm(22), Mm(22), Mm(17)]
        else:
            w_each = Mm(165 / num_cols)
            col_widths = [w_each] * num_cols

        for c_idx, w in enumerate(col_widths):
            for row in table.rows:
                row.cells[c_idx].width = w

        for r_idx, row_data in enumerate(table_rows):
            is_header = (r_idx == 0)
            row = table.rows[r_idx]
            # Lặp dòng tiêu đề ở đầu mỗi trang
            if is_header:
                trPr = row._tr.get_or_add_trPr()
                trPr.append(OxmlElement('w:tblHeader'))

            for c_idx, cell_value in enumerate(row_data):
                cell = row.cells[c_idx]
                set_cell_margins(cell, top=60, bottom=60, left=80, right=80)
                p = cell.paragraphs[0]
                p.paragraph_format.line_spacing_rule = WD_LINE_SPACING.MULTIPLE
                p.paragraph_format.line_spacing = 1.05
                p.paragraph_format.space_before = Pt(2)
                p.paragraph_format.space_after = Pt(2)
                p.paragraph_format.first_line_indent = Mm(0)

                # Căn lề
                align = WD_ALIGN_PARAGRAPH.JUSTIFY
                if is_header or c_idx == 0:
                    align = WD_ALIGN_PARAGRAPH.CENTER
                elif re.match(r'^(quý\s+[ivx]+|hằng\s+năm|\d{4}|\d{1,2}/\d{1,2}/\d{4}|tháng\s+\d+|202[5-9]|2030)', cell_value.strip(), re.IGNORECASE):
                    align = WD_ALIGN_PARAGRAPH.CENTER

                p.alignment = align
                # Phông chữ bảng biểu: 12.5pt (chuẩn HD 05 quy định bảng 12-13pt)
                parse_markdown_runs(p, cell_value, base_font_size=12.5, default_bold=is_header)

        # Thêm paragraph trống nhỏ sau bảng
        p_sep = self.doc.add_paragraph()
        p_sep.paragraph_format.space_before = Pt(0)
        p_sep.paragraph_format.space_after = Pt(4)
        p_sep.paragraph_format.line_spacing = Pt(6)

    def build_body(self):
        """Dựng phần nội dung văn bản chính (chuẩn Justified, 1cm, Before 6pt, After 6pt, Exactly 18pt)."""
        # Căn cứ pháp lý (nếu có danh sách căn cứ riêng)
        can_cu_list = self.data.get("can_cu", [])
        for cc in can_cu_list:
            p = self.doc.add_paragraph()
            self._format_body_paragraph(p, first_line_indent_mm=10, before_pt=6, after_pt=6, line_spacing_pt=18)
            parse_markdown_runs(p, cc, base_font_size=14, default_italic=True)

        table_buffer = []

        def flush_table():
            if table_buffer:
                self._render_table_block(table_buffer)
                table_buffer.clear()

        for item in self.body_items:
            if isinstance(item, str):
                text = item.strip()
                if not text:
                    continue

                # Kiểm tra nếu là dòng bảng markdown
                if text.startswith("|") and text.endswith("|") and len(text) > 2:
                    table_buffer.append(text)
                    continue
                else:
                    flush_table()

                p = self.doc.add_paragraph()
                
                # 1. Nhận diện Tiêu đề mục lớn độc lập (PHẦN THỨ..., I., II., III. không có nội dung sau dấu :)
                is_major_heading = bool(re.match(r'^(PHẦN\s+[A-Z0-9À-Ỹ]+|[IVX]+\.\s+[^\n:]+$)', text, re.IGNORECASE))
                
                if is_major_heading:
                    self._format_body_paragraph(p, first_line_indent_mm=10, before_pt=6, after_pt=6, line_spacing_pt=18, align=WD_ALIGN_PARAGRAPH.JUSTIFY)
                    parse_markdown_runs(p, text, base_font_size=14, default_bold=True)
                else:
                    # 2. Đoạn nội dung thân bài: thụt đầu dòng đúng 10mm (1cm), Before 6pt, After 6pt, line spacing 18pt
                    self._format_body_paragraph(p, first_line_indent_mm=10, before_pt=6, after_pt=6, line_spacing_pt=18)
                    self._render_paragraph_content(p, text, default_bold=False)

            elif isinstance(item, dict):
                flush_table()
                # Object cấu trúc chi tiết
                text = item.get("text", "")
                indent = item.get("indent", 10)
                align = WD_ALIGN_PARAGRAPH.JUSTIFY
                if item.get("align") == "center":
                    align = WD_ALIGN_PARAGRAPH.CENTER
                elif item.get("align") == "left":
                    align = WD_ALIGN_PARAGRAPH.LEFT
                elif item.get("align") == "right":
                    align = WD_ALIGN_PARAGRAPH.RIGHT

                before = item.get("before", 6)
                after = item.get("after", 6)
                line_spacing = item.get("line_spacing", 18)
                bold = item.get("bold", False)
                italic = item.get("italic", False)

                p = self.doc.add_paragraph()
                self._format_body_paragraph(p, first_line_indent_mm=indent, before_pt=before, after_pt=after, line_spacing_pt=line_spacing, align=align)
                self._render_paragraph_content(p, text, default_bold=bold, default_italic=italic)

        flush_table()

    def build_appendix(self):
        """Dựng phần Phụ lục độc lập ở trang mới sau phần chữ ký (chuẩn thể thức HD 05-HD/VPTW)."""
        if not self.appendix_items:
            return

        # 1. Thêm dấu ngắt trang để tách biệt hoàn toàn Phụ lục sang trang mới
        self.doc.add_page_break()

        # 2. Tách phần tiêu đề phụ lục và các dòng bảng biểu
        table_buffer = []

        def flush_table():
            if table_buffer:
                self._render_table_block(table_buffer)
                table_buffer.clear()

        first_table_idx = -1
        for idx, it in enumerate(self.appendix_items):
            if isinstance(it, str) and it.strip().startswith("|") and it.strip().endswith("|"):
                first_table_idx = idx
                break

        header_lines = []
        remaining_items = []
        if first_table_idx != -1:
            header_lines = self.appendix_items[:first_table_idx]
            remaining_items = self.appendix_items[first_table_idx:]
        else:
            header_lines = self.appendix_items
            remaining_items = []

        # Phân tích khối tiêu đề phụ lục
        appendix_title_main = "PHỤ LỤC"
        appendix_subtitle = ""
        appendix_note = ""

        so_hieu = self.data.get("so_hieu", f"Số      -{self.doc_type}/ĐU")
        ten_loai = self.TYPE_LABELS.get(self.doc_type, "KẾ HOẠCH")
        if "BAN THƯỜNG VỤ" in self.data.get("tham_quyen", "") or "BAN THƯỜNG VỤ" in str(self.data.get("noi_nhan", "")):
            cq_ref = "Ban Thường vụ Đảng uỷ xã Công Hải"
        else:
            cq_ref = "Đảng uỷ xã Công Hải"

        raw_header_texts = []
        for hl in header_lines:
            if isinstance(hl, str):
                t = hl.strip()
                if t:
                    raw_header_texts.append(t)

        if raw_header_texts:
            first_line = raw_header_texts[0]
            if ":" in first_line and first_line.upper().startswith("PHỤ LỤC"):
                parts = first_line.split(":", 1)
                appendix_title_main = parts[0].strip().upper()
                appendix_subtitle = parts[1].strip()
            elif first_line.upper() == "PHỤ LỤC":
                appendix_title_main = "PHỤ LỤC"
                if len(raw_header_texts) > 1:
                    appendix_subtitle = raw_header_texts[1]
            else:
                appendix_title_main = "PHỤ LỤC"
                appendix_subtitle = first_line

            for t in raw_header_texts[1:]:
                if "kèm theo" in t.lower() or "ban hành kèm" in t.lower():
                    appendix_note = t
                    break
        else:
            trich_yeu = self.data.get("trich_yeu", "")
            appendix_subtitle = f"DANH MỤC NHIỆM VỤ TRỌNG TÂM THỰC HIỆN {ten_loai}\n{trich_yeu}".upper()

        if not appendix_note:
            appendix_note = f"(Kèm theo {ten_loai.title()} {so_hieu} ngày     tháng 11 năm 2026 của {cq_ref})"
        elif not appendix_note.startswith("(") and not appendix_note.endswith(")"):
            appendix_note = f"({appendix_note})"

        # 3. Render tiêu đề Phụ lục
        # Dòng 1: PHỤ LỤC
        p_phuluc = self.doc.add_paragraph()
        p_phuluc.alignment = WD_ALIGN_PARAGRAPH.CENTER
        p_phuluc.paragraph_format.line_spacing_rule = WD_LINE_SPACING.MULTIPLE
        p_phuluc.paragraph_format.line_spacing = 1.15
        p_phuluc.paragraph_format.space_before = Pt(12)
        p_phuluc.paragraph_format.space_after = Pt(3)
        r_pl = p_phuluc.add_run(appendix_title_main)
        r_pl.font.name = "Times New Roman"
        r_pl.font.size = Pt(14)
        r_pl.font.bold = True

        # Dòng 2: Tên phụ lục (in hoa đậm)
        if appendix_subtitle:
            p_sub = self.doc.add_paragraph()
            p_sub.alignment = WD_ALIGN_PARAGRAPH.CENTER
            p_sub.paragraph_format.line_spacing_rule = WD_LINE_SPACING.MULTIPLE
            p_sub.paragraph_format.line_spacing = 1.15
            p_sub.paragraph_format.space_before = Pt(0)
            p_sub.paragraph_format.space_after = Pt(3)
            r_sub = p_sub.add_run(appendix_subtitle.upper())
            r_sub.font.name = "Times New Roman"
            r_sub.font.size = Pt(13)
            r_sub.font.bold = True

        # Dòng 3: Dòng viện dẫn ban hành kèm theo (in nghiêng)
        p_note = self.doc.add_paragraph()
        p_note.alignment = WD_ALIGN_PARAGRAPH.CENTER
        p_note.paragraph_format.line_spacing_rule = WD_LINE_SPACING.MULTIPLE
        p_note.paragraph_format.line_spacing = 1.15
        p_note.paragraph_format.space_before = Pt(0)
        p_note.paragraph_format.space_after = Pt(12)
        r_note = p_note.add_run(appendix_note)
        r_note.font.name = "Times New Roman"
        r_note.font.size = Pt(13)
        r_note.font.italic = True

        # 4. Render bảng biểu và các nội dung còn lại của Phụ lục
        for item in remaining_items:
            if isinstance(item, str):
                text = item.strip()
                if not text:
                    continue
                if text.startswith("|") and text.endswith("|") and len(text) > 2:
                    table_buffer.append(text)
                    continue
                else:
                    flush_table()
                p = self.doc.add_paragraph()
                self._format_body_paragraph(p, first_line_indent_mm=10, before_pt=4, after_pt=4, line_spacing_pt=18)
                self._render_paragraph_content(p, text, default_bold=False)
            elif isinstance(item, dict):
                flush_table()
                p = self.doc.add_paragraph()
                self._format_body_paragraph(p, first_line_indent_mm=10, before_pt=4, after_pt=4, line_spacing_pt=18)
                self._render_paragraph_content(p, item.get("text", ""), default_bold=item.get("bold", False))

        flush_table()

    def build_footer(self):
        """Dựng Bảng 1 hàng 2 cột ẩn viền phần Nơi nhận và Thẩm quyền ký."""
        table = self.doc.add_table(rows=1, cols=2)
        table.alignment = WD_TABLE_ALIGNMENT.CENTER
        remove_table_borders(table)

        col1_f = table.columns[0]
        col2_f = table.columns[1]
        col1_f.width = Mm(75)
        col2_f.width = Mm(90)

        cell_f_left = table.cell(0, 0)
        cell_f_right = table.cell(0, 1)
        cell_f_left.width = Mm(75)
        cell_f_right.width = Mm(90)
        set_cell_margins(cell_f_left, top=0, bottom=0, left=0, right=70)
        set_cell_margins(cell_f_right, top=0, bottom=0, left=70, right=0)

        # --- CỘT TRÁI: NƠI NHẬN ---
        noi_nhan_list = self.data.get("noi_nhan", ["- Như trên;", "- Thường trực Đảng uỷ;", "- Lưu VPĐU."])
        p_nn_title = cell_f_left.paragraphs[0]
        p_nn_title.alignment = WD_ALIGN_PARAGRAPH.LEFT
        p_nn_title.paragraph_format.line_spacing_rule = WD_LINE_SPACING.MULTIPLE
        p_nn_title.paragraph_format.line_spacing = 1.05
        p_nn_title.paragraph_format.space_before = Pt(0)
        p_nn_title.paragraph_format.space_after = Pt(2)
        r_nn = p_nn_title.add_run("Nơi nhận:")
        r_nn.font.name = "Times New Roman"
        r_nn.font.size = Pt(14)
        r_nn.font.underline = True

        for item in noi_nhan_list:
            p_item = cell_f_left.add_paragraph()
            p_item.alignment = WD_ALIGN_PARAGRAPH.LEFT
            p_item.paragraph_format.line_spacing_rule = WD_LINE_SPACING.MULTIPLE
            p_item.paragraph_format.line_spacing = 1.05
            p_item.paragraph_format.space_before = Pt(0)
            p_item.paragraph_format.space_after = Pt(1)
            r_it = p_item.add_run(item)
            r_it.font.name = "Times New Roman"
            r_it.font.size = Pt(12)

        # --- CỘT PHẢI: THẨM QUYỀN ĐỀ KÝ & HỌ TÊN ---
        tm_text = self.data.get("tham_quyen", "").strip()
        chuc_vu_text = self.data.get("chuc_vu", "BÍ THƯ").strip()
        ho_ten_text = self.data.get("nguoi_ky", "Vũ Thị Thuỳ Trang").strip()

        # Chuẩn hóa thẩm quyền ký khối Văn phòng Đảng uỷ:
        # 1. Nếu ký Thừa lệnh (T/L BAN THƯỜNG VỤ / T/L ĐẢNG UỶ):
        if tm_text.upper().startswith("T/L"):
            # Giữ nguyên tm_text là T/L BAN THƯỜNG VỤ (in đậm)
            # Dòng 2 là chức vụ (CHÁNH VĂN PHÒNG hoặc PHÓ CHÁNH VĂN PHÒNG) viết hoa in thường không in đậm
            pass
        # 2. Nếu Phó Chánh Văn phòng ký thay: Dòng 1 là K/T CHÁNH VĂN PHÒNG, Dòng 2 là PHÓ CHÁNH VĂN PHÒNG
        elif "PHÓ CHÁNH VĂN PHÒNG" in chuc_vu_text.upper():
            tm_text = "K/T CHÁNH VĂN PHÒNG"
            chuc_vu_text = "PHÓ CHÁNH VĂN PHÒNG"
        # 3. Nếu Chánh Văn phòng ký trực tiếp theo thẩm quyền: Ghi trực tiếp CHÁNH VĂN PHÒNG (không có dòng VĂN PHÒNG ĐẢNG UỶ)
        elif chuc_vu_text.upper().strip() == "CHÁNH VĂN PHÒNG":
            tm_text = ""
            chuc_vu_text = "CHÁNH VĂN PHÒNG"
        # 4. Loại bỏ chuỗi 'VĂN PHÒNG ĐẢNG UỶ' nếu bị truyền nhầm vào tham_quyen
        elif "VĂN PHÒNG" in tm_text.upper() and not tm_text.upper().startswith("K/T"):
            tm_text = ""

        p_first = cell_f_right.paragraphs[0]
        p_first.alignment = WD_ALIGN_PARAGRAPH.CENTER
        p_first.paragraph_format.line_spacing_rule = WD_LINE_SPACING.MULTIPLE
        p_first.paragraph_format.line_spacing = 1.05
        p_first.paragraph_format.space_before = Pt(0)
        p_first.paragraph_format.space_after = Pt(2)

        if tm_text:
            r_tm = p_first.add_run(tm_text)
            r_tm.font.name = "Times New Roman"
            r_tm.font.size = Pt(14)
            r_tm.font.bold = True

            p_cv = cell_f_right.add_paragraph()
            p_cv.alignment = WD_ALIGN_PARAGRAPH.CENTER
            p_cv.paragraph_format.line_spacing_rule = WD_LINE_SPACING.MULTIPLE
            p_cv.paragraph_format.line_spacing = 1.05
            p_cv.paragraph_format.space_before = Pt(0)
            p_cv.paragraph_format.space_after = Pt(0)
            r_cv = p_cv.add_run(chuc_vu_text)
            r_cv.font.name = "Times New Roman"
            r_cv.font.size = Pt(14)
            # Dòng thứ 2 chức danh (BÍ THƯ, PHÓ BÍ THƯ, PHÓ CHÁNH VĂN PHÒNG...): Viết hoa, in thường, không in đậm
            r_cv.font.bold = False
        else:
            # Ghi trực tiếp chức danh (ví dụ: CHÁNH VĂN PHÒNG)
            r_cv = p_first.add_run(chuc_vu_text)
            r_cv.font.name = "Times New Roman"
            r_cv.font.size = Pt(14)
            r_cv.font.bold = True

        # Tên người ký nằm cách chức danh đúng 5 dòng (5 dòng cỡ 14pt)
        for _ in range(5):
            p_blank = cell_f_right.add_paragraph()
            p_blank.alignment = WD_ALIGN_PARAGRAPH.CENTER
            p_blank.paragraph_format.line_spacing_rule = WD_LINE_SPACING.EXACTLY
            p_blank.paragraph_format.line_spacing = Pt(14)
            p_blank.paragraph_format.space_before = Pt(0)
            p_blank.paragraph_format.space_after = Pt(0)
            r_b = p_blank.add_run()
            r_b.font.name = "Times New Roman"
            r_b.font.size = Pt(14)

        p_ten = cell_f_right.add_paragraph()
        p_ten.alignment = WD_ALIGN_PARAGRAPH.CENTER
        p_ten.paragraph_format.line_spacing_rule = WD_LINE_SPACING.MULTIPLE
        p_ten.paragraph_format.line_spacing = 1.05
        p_ten.paragraph_format.space_before = Pt(0)
        p_ten.paragraph_format.space_after = Pt(0)
        r_ten = p_ten.add_run(ho_ten_text)
        r_ten.font.name = "Times New Roman"
        r_ten.font.size = Pt(14)
        r_ten.font.bold = True

    def generate_standard_filename(self) -> str:
        """Tạo tên tệp chuẩn tiếng Việt rút gọn súc tích: [Mã loại] [Trích yếu rút gọn] [Cơ quan: TU/ĐU].docx"""
        prefix = self.doc_type
        raw_text = self.data.get("trich_yeu") or self.data.get("tieu_de") or self.data.get("doc_title") or ""
        clean_text = raw_text.replace("\n", " ").strip()
        if clean_text.lower().startswith("v/v "):
            clean_text = clean_text[4:].strip()

        # Chuẩn hoá các cụm từ viết tắt khối Đảng (TU: Tỉnh uỷ, ĐU: Đảng uỷ)
        clean_text = re.sub(r'kế hoạch', 'KH', clean_text, flags=re.IGNORECASE)
        clean_text = re.sub(r'nghị quyết', 'NQ', clean_text, flags=re.IGNORECASE)
        clean_text = re.sub(r'chỉ thị', 'CT', clean_text, flags=re.IGNORECASE)
        clean_text = re.sub(r'quyết định', 'QĐ', clean_text, flags=re.IGNORECASE)
        clean_text = re.sub(r'thông báo', 'TB', clean_text, flags=re.IGNORECASE)
        clean_text = re.sub(r'báo cáo', 'BC', clean_text, flags=re.IGNORECASE)
        clean_text = re.sub(r'tỉnh uỷ', 'TU', clean_text, flags=re.IGNORECASE)
        clean_text = re.sub(r'đảng uỷ', 'ĐU', clean_text, flags=re.IGNORECASE)
        clean_text = re.sub(r'đảng viên', 'ĐV', clean_text, flags=re.IGNORECASE)
        clean_text = re.sub(r'văn phòng đảng uỷ', 'VPĐU', clean_text, flags=re.IGNORECASE)
        clean_text = re.sub(r'chuyển đổi số', 'CĐS', clean_text, flags=re.IGNORECASE)

        # Cắt lọc các ký tự không hợp lệ trong tên file Windows
        clean_text = re.sub(r'[\\/*?:"<>|]', '', clean_text)
        words = clean_text.split()
        if len(words) > 8:
            clean_text = " ".join(words[:8])

        if clean_text:
            return f"{prefix} {clean_text}.docx"
        else:
            timestamp = datetime.now().strftime("%Y%m%d_%H%M%S")
            return f"{prefix} dự thảo {timestamp}.docx"

    def save(self, target_path: str = None) -> str:
        """Lưu tệp .docx vào đường dẫn chỉ định hoặc tự điều hướng theo thể loại."""
        self._setup_core_properties()
        if not target_path:
            base_dir = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
            folder_name = self.FOLDER_ROUTING.get(self.doc_type, "Khac")
            year_str = str(datetime.now().year)
            out_dir = os.path.join(base_dir, "van_ban_du_thao", year_str, folder_name)
            os.makedirs(out_dir, exist_ok=True)
            
            filename = self.generate_standard_filename()
            target_path = os.path.join(out_dir, filename)
        else:
            parent_dir = os.path.dirname(os.path.abspath(target_path))
            os.makedirs(parent_dir, exist_ok=True)

        try:
            self.doc.save(target_path)
            print(f"[THÀNH CÔNG] Đã xuất file Word: {target_path}")
            return target_path
        except PermissionError:
            alt_path = target_path.replace(".docx", "_v2.docx")
            self.doc.save(alt_path)
            print(f"[CẢNH BÁO] File gốc đang mở trong Word, đã lưu bản thay thế: {alt_path}")
            return alt_path


# ==============================================================================
# 3. INTERFACE FUNCTIONS & CLI
# ==============================================================================

def export_party_document(
    data: dict,
    output_path: str = None,
    run_linter: bool = True,
    emit_telemetry: bool = False,
    source_text: str = "",
    telemetry_session_id: str = "antigravity_export",
) -> str:
    """Hàm công khai nhận dict dữ liệu, tự hậu kiểm HD 05 (tùy chọn) và xuất ra file Word."""
    working_data = data
    if run_linter and isinstance(data, dict):
        try:
            from server.services import doc_linter

            lint_res = doc_linter.lint_and_fix_payload(data, source_text=source_text or "")
            if isinstance(lint_res.get("payload"), dict):
                working_data = lint_res["payload"]
            if emit_telemetry:
                doc_linter.record_lint_telemetry(
                    lint_res,
                    doc_type=str(working_data.get("doc_type") or ""),
                    session_id=telemetry_session_id,
                    vai_tro="admin_antigravity",
                    is_trusted=1,
                )
        except ImportError:
            pass
        except Exception as ex:
            print(f"[CẢNH BÁO] Không chạy được doc_linter trước khi xuất Word: {ex}", file=sys.stderr)

    builder = PartyDocumentBuilder(working_data)
    builder.build_header()
    builder.build_title_section()
    builder.build_body()
    builder.build_footer()
    builder.build_appendix()
    return builder.save(output_path)


def generate_phieu_xin_y_kien(out_file: Optional[str] = None) -> str:
    """
    Tạo tệp Phiếu xin ý kiến Ủy viên Ban Thường vụ Đảng uỷ chuẩn thể thức HD 05-HD/VPTW.
    """
    doc = docx.Document()

    # 1. Page setup A4
    for section in doc.sections:
        section.page_width = Mm(210)
        section.page_height = Mm(297)
        section.left_margin = Mm(30)
        section.right_margin = Mm(15)
        section.top_margin = Mm(20)
        section.bottom_margin = Mm(20)

    # 2. Style
    style = doc.styles['Normal']
    style.font.name = 'Times New Roman'
    style.font.size = Pt(14)
    style.font.color.rgb = RGBColor(0, 0, 0)
    style.paragraph_format.line_spacing_rule = WD_LINE_SPACING.EXACTLY
    style.paragraph_format.line_spacing = Pt(18)

    # 3. Bảng Header 2 cột ẩn viền
    table = doc.add_table(rows=1, cols=2)
    table.alignment = WD_TABLE_ALIGNMENT.CENTER
    table.autofit = False
    remove_table_borders(table)

    col_widths = (Mm(75), Mm(90))
    for i, col in enumerate(table.columns):
        col.width = col_widths[i]

    row_cells = table.rows[0].cells
    set_cell_margins(row_cells[0], top=0, bottom=0, left=0, right=5)
    set_cell_margins(row_cells[1], top=0, bottom=0, left=5, right=0)
    row_cells[0].width = Mm(75)
    row_cells[1].width = Mm(90)

    # Cột 1: Cơ quan ban hành
    p_c1_1 = row_cells[0].paragraphs[0]
    p_c1_1.alignment = WD_ALIGN_PARAGRAPH.CENTER
    p_c1_1.paragraph_format.space_before = Pt(0)
    p_c1_1.paragraph_format.space_after = Pt(2)
    p_c1_1.paragraph_format.line_spacing_rule = WD_LINE_SPACING.MULTIPLE
    p_c1_1.paragraph_format.line_spacing = 1.05
    r = p_c1_1.add_run("ĐẢNG BỘ TỈNH KHÁNH HOÀ\n")
    r.font.name = "Times New Roman"
    r.font.size = Pt(13)
    r = p_c1_1.add_run("ĐẢNG UỶ XÃ CÔNG HẢI")
    r.font.name = "Times New Roman"
    r.font.size = Pt(13)
    r.font.bold = True

    add_horizontal_line(p_c1_1, width_pt=100, weight_pt=0.75, align="center", offset_y_pt=33)

    # Cột 2: Tiêu ngữ
    p_c2_1 = row_cells[1].paragraphs[0]
    p_c2_1.alignment = WD_ALIGN_PARAGRAPH.CENTER
    p_c2_1.paragraph_format.space_before = Pt(0)
    p_c2_1.paragraph_format.space_after = Pt(6)
    p_c2_1.paragraph_format.line_spacing_rule = WD_LINE_SPACING.MULTIPLE
    p_c2_1.paragraph_format.line_spacing = 1.05
    r = p_c2_1.add_run("ĐẢNG CỘNG SẢN VIỆT NAM")
    r.font.name = "Times New Roman"
    r.font.size = Pt(14)
    r.font.bold = True

    add_horizontal_line(p_c2_1, width_pt=192, weight_pt=0.75, align="center", offset_y_pt=17.5)

    p_date = row_cells[1].add_paragraph()
    p_date.alignment = WD_ALIGN_PARAGRAPH.CENTER
    p_date.paragraph_format.space_before = Pt(4)
    p_date.paragraph_format.space_after = Pt(0)
    p_date.paragraph_format.line_spacing_rule = WD_LINE_SPACING.MULTIPLE
    p_date.paragraph_format.line_spacing = 1.05
    r = p_date.add_run("Công Hải, ngày   tháng   năm 2026")
    r.font.name = "Times New Roman"
    r.font.size = Pt(13)
    r.font.italic = True

    # 4. Tiêu đề Phiếu
    p_t1 = doc.add_paragraph()
    p_t1.alignment = WD_ALIGN_PARAGRAPH.CENTER
    p_t1.paragraph_format.space_before = Pt(16)
    p_t1.paragraph_format.space_after = Pt(2)
    p_t1.paragraph_format.line_spacing_rule = WD_LINE_SPACING.MULTIPLE
    p_t1.paragraph_format.line_spacing = 1.1
    r = p_t1.add_run("PHIẾU XIN Ý KIẾN\n")
    r.font.name = "Times New Roman"
    r.font.size = Pt(15)
    r.font.bold = True

    r2 = p_t1.add_run("ỦY VIÊN BAN THƯỜNG VỤ ĐẢNG UỶ")
    r2.font.name = "Times New Roman"
    r2.font.size = Pt(14)
    r2.font.bold = True

    p_sub = doc.add_paragraph()
    p_sub.alignment = WD_ALIGN_PARAGRAPH.CENTER
    p_sub.paragraph_format.space_before = Pt(2)
    p_sub.paragraph_format.space_after = Pt(12)
    p_sub.paragraph_format.line_spacing_rule = WD_LINE_SPACING.MULTIPLE
    p_sub.paragraph_format.line_spacing = 1.15
    r = p_sub.add_run("Về dự thảo Thông báo Kết luận kiểm tra việc lãnh đạo, chỉ đạo triển khai thực hiện\ncông tác phòng, chống tham nhũng, lãng phí, tiêu cực đối với Chi bộ thôn Suối Giếng")
    r.font.name = "Times New Roman"
    r.font.size = Pt(13)
    r.font.bold = True
    r.font.italic = True

    add_horizontal_line(p_sub, width_pt=140, weight_pt=0.75, align="center", offset_y_pt=35)

    # 5. Kính gửi
    p_kg = doc.add_paragraph()
    p_kg.alignment = WD_ALIGN_PARAGRAPH.JUSTIFY
    p_kg.paragraph_format.first_line_indent = Mm(10)
    p_kg.paragraph_format.space_before = Pt(8)
    p_kg.paragraph_format.space_after = Pt(6)
    p_kg.paragraph_format.line_spacing_rule = WD_LINE_SPACING.EXACTLY
    p_kg.paragraph_format.line_spacing = Pt(18)
    r = p_kg.add_run("Kính gửi: ")
    r.font.name = "Times New Roman"
    r.font.size = Pt(14)
    r.font.bold = True
    r.font.italic = True
    r2 = p_kg.add_run("Đồng chí ........................................................................................................,\n")
    r2.font.name = "Times New Roman"
    r2.font.size = Pt(14)
    r3 = p_kg.add_run("                 Ủy viên Ban Thường vụ Đảng uỷ xã Công Hải.")
    r3.font.name = "Times New Roman"
    r3.font.size = Pt(14)

    # 6. Nội dung lấy ý kiến
    p_m1 = doc.add_paragraph()
    p_m1.alignment = WD_ALIGN_PARAGRAPH.JUSTIFY
    p_m1.paragraph_format.first_line_indent = Mm(10)
    p_m1.paragraph_format.space_before = Pt(6)
    p_m1.paragraph_format.space_after = Pt(4)
    p_m1.paragraph_format.line_spacing_rule = WD_LINE_SPACING.EXACTLY
    p_m1.paragraph_format.line_spacing = Pt(18)
    parse_markdown_runs(p_m1, "**1. Về cơ bản nội dung dự thảo Thông báo Kết luận:**", base_font_size=14, default_bold=True)

    options = [
        "[   ] Thống nhất hoàn toàn với nội dung dự thảo.",
        "[   ] Cơ bản thống nhất nhưng có tham gia ý kiến sửa đổi, bổ sung (nêu tại mục 2).",
        "[   ] Không thống nhất (nêu rõ lý do tại mục 2)."
    ]
    for opt in options:
        p_opt = doc.add_paragraph()
        p_opt.alignment = WD_ALIGN_PARAGRAPH.LEFT
        p_opt.paragraph_format.left_indent = Mm(18)
        p_opt.paragraph_format.space_before = Pt(3)
        p_opt.paragraph_format.space_after = Pt(3)
        p_opt.paragraph_format.line_spacing_rule = WD_LINE_SPACING.EXACTLY
        p_opt.paragraph_format.line_spacing = Pt(18)
        r = p_opt.add_run(opt)
        r.font.name = "Times New Roman"
        r.font.size = Pt(14)

    p_m2 = doc.add_paragraph()
    p_m2.alignment = WD_ALIGN_PARAGRAPH.JUSTIFY
    p_m2.paragraph_format.first_line_indent = Mm(10)
    p_m2.paragraph_format.space_before = Pt(6)
    p_m2.paragraph_format.space_after = Pt(4)
    p_m2.paragraph_format.line_spacing_rule = WD_LINE_SPACING.EXACTLY
    p_m2.paragraph_format.line_spacing = Pt(18)
    parse_markdown_runs(p_m2, "**2. Ý kiến tham gia góp ý cụ thể:**", base_font_size=14, default_bold=True)

    dots = [
        "- Về đánh giá ưu điểm, hạn chế của Chi bộ: ..........................................................................................",
        ".........................................................................................................................................................................",
        "- Về nội dung yêu cầu khắc phục và phân công trách nhiệm tổ chức thực hiện: .............................",
        ".........................................................................................................................................................................",
        "- Về phân kỳ lộ trình, thời hạn thực hiện (trước 31/10/2026 và trước 30/11/2026): ...............................",
        ".........................................................................................................................................................................",
        "- Ý kiến khác (nếu có): ......................................................................................................................................",
        "........................................................................................................................................................................."
    ]
    for dot in dots:
        p_d = doc.add_paragraph()
        p_d.alignment = WD_ALIGN_PARAGRAPH.JUSTIFY
        p_d.paragraph_format.first_line_indent = Mm(10)
        p_d.paragraph_format.space_before = Pt(2)
        p_d.paragraph_format.space_after = Pt(2)
        p_d.paragraph_format.line_spacing_rule = WD_LINE_SPACING.EXACTLY
        p_d.paragraph_format.line_spacing = Pt(18)
        r = p_d.add_run(dot)
        r.font.name = "Times New Roman"
        r.font.size = Pt(13)

    # Lưu ý
    p_note = doc.add_paragraph()
    p_note.alignment = WD_ALIGN_PARAGRAPH.JUSTIFY
    p_note.paragraph_format.first_line_indent = Mm(10)
    p_note.paragraph_format.space_before = Pt(8)
    p_note.paragraph_format.space_after = Pt(12)
    p_note.paragraph_format.line_spacing_rule = WD_LINE_SPACING.EXACTLY
    p_note.paragraph_format.line_spacing = Pt(18)
    r = p_note.add_run("* Phiếu xin ý kiến đề nghị gửi về Thường trực Đảng uỷ (qua Văn phòng Đảng uỷ) trước ngày 08/10/2026 để tổng hợp báo cáo Thường trực Đảng uỷ xem xét, quyết định.*")
    r.font.name = "Times New Roman"
    r.font.size = Pt(13)
    r.font.italic = True

    # 7. Khối Ký tên
    p_sign_t = doc.add_paragraph()
    p_sign_t.alignment = WD_ALIGN_PARAGRAPH.RIGHT
    p_sign_t.paragraph_format.right_indent = Mm(10)
    p_sign_t.paragraph_format.space_before = Pt(6)
    p_sign_t.paragraph_format.space_after = Pt(2)
    p_sign_t.paragraph_format.line_spacing_rule = WD_LINE_SPACING.MULTIPLE
    p_sign_t.paragraph_format.line_spacing = 1.05
    r = p_sign_t.add_run("UỶ VIÊN BAN THƯỜNG VỤ ĐẢNG UỶ")
    r.font.name = "Times New Roman"
    r.font.size = Pt(14)
    r.font.bold = True

    p_sign_sub = doc.add_paragraph()
    p_sign_sub.alignment = WD_ALIGN_PARAGRAPH.RIGHT
    p_sign_sub.paragraph_format.right_indent = Mm(25)
    p_sign_sub.paragraph_format.space_before = Pt(0)
    p_sign_sub.paragraph_format.space_after = Pt(0)
    p_sign_sub.paragraph_format.line_spacing_rule = WD_LINE_SPACING.MULTIPLE
    p_sign_sub.paragraph_format.line_spacing = 1.05
    r = p_sign_sub.add_run("(Ký và ghi rõ họ tên)")
    r.font.name = "Times New Roman"
    r.font.size = Pt(12)
    r.font.italic = True

    for _ in range(5):
        p_b = doc.add_paragraph()
        p_b.paragraph_format.line_spacing_rule = WD_LINE_SPACING.EXACTLY
        p_b.paragraph_format.line_spacing = Pt(14)
        p_b.paragraph_format.space_before = Pt(0)
        p_b.paragraph_format.space_after = Pt(0)

    p_name = doc.add_paragraph()
    p_name.alignment = WD_ALIGN_PARAGRAPH.RIGHT
    p_name.paragraph_format.right_indent = Mm(20)
    p_name.paragraph_format.space_before = Pt(0)
    p_name.paragraph_format.space_after = Pt(0)
    r = p_name.add_run("......................................................")
    r.font.name = "Times New Roman"
    r.font.size = Pt(14)
    r.font.bold = True

    if not out_file:
        base_dir = Path(__file__).resolve().parent.parent
        out_file = str(base_dir / "van_ban_du_thao" / "2026" / "Phieu_xin_y_kien_BTV_ve_TBKL_kiem_tra_Chi_bo_Suoi_Gieng.docx")

    Path(out_file).parent.mkdir(parents=True, exist_ok=True)
    doc.save(out_file)
    print(f"Đã xuất Phiếu xin ý kiến: {out_file}")
    return out_file


def run_demo():
    """Tạo mẫu kiểm thử cho 3 thể loại văn bản Đảng điển hình (CV, KH, TB)."""
    base_dir = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
    print("--- Đang sinh mẫu thử nghiệm thể thức HD 05-HD/VPTW ---")

    # Mẫu 1: Công văn giao việc
    cv_data = {
        "doc_type": "CV",
        "so_hieu": "Số      -CV/ĐU",
        "dia_danh_ngay": "Công Hải, ngày   tháng   năm 2026",
        "trich_yeu": "V/v tham mưu Kế hoạch thực hiện\nKế hoạch số 101-KH/TU của\nBan Thường vụ Tỉnh uỷ",
        "kinh_gui": ["Uỷ ban nhân dân xã."],
        "noi_dung": [
            "Thực hiện Kế hoạch số 101-KH/TU ngày 15/6/2026 của Ban Thường vụ Tỉnh uỷ về hành động 100 ngày làm việc giải quyết điểm nghẽn về chuyển đổi số; nhằm tập trung tháo gỡ khó khăn, khơi thông các điểm nghẽn, tạo bước chuyển biến rõ nét trong công tác chuyển đổi số và nâng cao hiệu quả phục vụ người dân, doanh nghiệp trên địa bàn xã, Ban Thường vụ Đảng uỷ xã yêu cầu Uỷ ban nhân dân xã triển khai thực hiện các nội dung sau:",
            "1. **Chủ trì, phối hợp với các cơ quan, đơn vị liên quan** khẩn trương nghiên cứu, tham mưu Ban Thường vụ Đảng uỷ xã xây dựng dự thảo Kế hoạch thực hiện Kế hoạch số 101-KH/TU của Ban Thường vụ Tỉnh uỷ. Trong đó, bám sát các mục tiêu, nhiệm vụ và giải pháp trọng tâm; xác định rõ lộ trình thực hiện trong 100 ngày làm việc, phân công trách nhiệm cụ thể.",
            "2. Hoàn chỉnh hồ sơ dự thảo Kế hoạch, báo cáo Thường trực Đảng uỷ và trình Ban Thường vụ Đảng uỷ xã xem xét, cho ý kiến **trước ngày 10/10/2026**.",
            "Uỷ ban nhân dân xã nghiêm túc, khẩn trương tổ chức triển khai thực hiện./."
        ],
        "noi_nhan": [
            "- Như trên;",
            "- Thường trực Đảng uỷ;",
            "- Lưu VPĐU."
        ],
        "tham_quyen": "T/M BAN THƯỜNG VỤ",
        "chuc_vu": "BÍ THƯ",
        "nguoi_ky": "Vũ Thị Thuỳ Trang",
        "output_path": os.path.join(base_dir, "van_ban_du_thao", "2026", "Cong_van", "Demo_CV_giao_viec.docx")
    }
    export_party_document(cv_data, cv_data["output_path"])

    # Mẫu 2: Kế hoạch của Cấp uỷ
    kh_data = {
        "doc_type": "KH",
        "so_hieu": "Số      -KH/ĐU",
        "dia_danh_ngay": "Công Hải, ngày   tháng   năm 2026",
        "ten_loai": "KẾ HOẠCH",
        "trich_yeu": "thực hiện Kế hoạch số 101-KH/TU ngày 15/6/2026 của Ban Thường vụ Tỉnh uỷ\nvề hành động 100 ngày giải quyết điểm nghẽn chuyển đổi số",
        "can_cu": [
            "Căn cứ Điều lệ Đảng Cộng sản Việt Nam;",
            "Căn cứ Kế hoạch số 101-KH/TU ngày 15/6/2026 của Ban Thường vụ Tỉnh uỷ Khánh Hoà;",
            "Căn cứ Quy chế làm việc số 01-QC/ĐU của Ban Chấp hành Đảng bộ xã Công Hải nhiệm kỳ 2025 - 2030,"
        ],
        "noi_dung": [
            "I. MỤC ĐÍCH, YÊU CẦU",
            "1. **Mục đích:** Cụ thể hoá các mục tiêu, nhiệm vụ của Ban Thường vụ Tỉnh uỷ phù hợp với tình hình thực tiễn tại xã Công Hải; tạo sự chuyển biến căn bản, đột phá trong nhận thức và hành động của cả hệ thống chính trị về chuyển đổi số.",
            "2. **Yêu cầu:** Bám sát nguyên tắc \"5 Rõ\": rõ người, rõ việc, rõ tiến độ, rõ trách nhiệm và rõ hiệu quả. Tuyệt đối không hình thức, khẩu hiệu chung chung.",
            "II. NỘI DUNG VÀ NHIỆM VỤ TRỌNG TÂM",
            "1. Tập trung số hoá 100% hồ sơ, tài liệu nghiệp vụ Đảng bộ xã trước ngày 30/11/2026.",
            "2. Đẩy mạnh hướng dẫn cài đặt và sử dụng dịch vụ công trực tuyến, tài khoản định danh VNeID cho 100% cán bộ, đảng viên và tối thiểu 85% nhân dân trong độ tuổi.",
            "III. TỔ CHỨC THỰC HIỆN",
            "1. **Uỷ ban nhân dân xã:** Chủ trì triển khai các giải pháp hạ tầng kỹ thuật và dịch vụ công trực tuyến.",
            "2. **Văn phòng Đảng uỷ:** Theo dõi, đôn đốc tiến độ thực hiện Kế hoạch này; định kỳ thứ Sáu hằng tuần báo cáo Thường trực Đảng uỷ."
        ],
        "noi_nhan": [
            "- Ban Thường vụ Tỉnh uỷ (b/c);",
            "- Thường trực Đảng uỷ;",
            "- UBND xã, UBMTTQ xã;",
            "- Các chi bộ trực thuộc;",
            "- Lưu VPĐU."
        ],
        "tham_quyen": "T/M BAN THƯỜNG VỤ",
        "chuc_vu": "BÍ THƯ",
        "nguoi_ky": "Vũ Thị Thuỳ Trang",
        "output_path": os.path.join(base_dir, "van_ban_du_thao", "2026", "Ke_hoach", "Demo_KH_chuyen_doi_so.docx")
    }
    export_party_document(kh_data, kh_data["output_path"])

    print("--- Đã hoàn thành sinh toàn bộ mẫu thử nghiệm! ---")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description="Trình sinh file Word (.docx) văn bản Đảng chuẩn thể thức HD 05-HD/VPTW.")
    parser.add_argument("--input", "-i", type=str, help="Đường dẫn tệp JSON chứa cấu trúc dữ liệu văn bản.")
    parser.add_argument("--output", "-o", type=str, help="Đường dẫn tệp docx đầu ra mong muốn.")
    parser.add_argument("--demo", action="store_true", help="Chạy chế độ sinh thử nghiệm các mẫu văn bản chuẩn.")
    parser.add_argument("--no-lint", action="store_true", help="Bỏ qua bước hậu kiểm tự động doc_linter trước khi xuất.")
    parser.add_argument("--no-telemetry", action="store_true", help="Không ghi sự kiện telemetry vào SQLite khi xuất qua CLI.")
    parser.add_argument("--source-text", type=str, default="", help="Đường dẫn hoặc nội dung văn bản nguồn để hậu kiểm số liệu.")

    args = parser.parse_args()

    if args.demo:
        run_demo()
    elif args.input:
        if not os.path.exists(args.input):
            print(f"[LỖI] Không tìm thấy file dữ liệu: {args.input}")
            sys.exit(1)
        with open(args.input, "r", encoding="utf-8") as f:
            doc_data = json.load(f)

        source_txt = args.source_text or ""
        if source_txt and os.path.isfile(source_txt):
            try:
                source_txt = Path(source_txt).read_text(encoding="utf-8", errors="ignore")
            except Exception:
                pass

        working_data = doc_data
        if not args.no_lint and isinstance(doc_data, dict):
            try:
                from server.services import doc_linter

                lint_res = doc_linter.lint_and_fix_payload(doc_data, source_text=source_txt)
                if isinstance(lint_res.get("payload"), dict):
                    working_data = lint_res["payload"]
                if lint_res.get("auto_fixes"):
                    print("[DOC_LINTER] Tự động chuẩn hoá:")
                    for fix in lint_res["auto_fixes"]:
                        print(f"  - {fix}")
                if lint_res.get("warnings"):
                    print("[DOC_LINTER] Cảnh báo cần lưu ý:")
                    for w in lint_res["warnings"]:
                        msg = w.get("message", w) if isinstance(w, dict) else str(w)
                        print(f"  - {msg}")
                if not args.no_telemetry:
                    cnt = doc_linter.record_lint_telemetry(
                        lint_res,
                        doc_type=str(working_data.get("doc_type") or ""),
                        session_id="antigravity_cli",
                        vai_tro="admin_antigravity",
                        is_trusted=1,
                    )
                    if cnt > 0:
                        print(f"[TELEMETRY] Đã ghi {cnt} sự kiện học hỏi vào agent_telemetry_events.")
            except Exception as ex:
                print(f"[CẢNH BÁO] Lỗi doc_linter CLI: {ex}", file=sys.stderr)

        export_party_document(working_data, args.output, run_linter=False)
    else:
        run_demo()
