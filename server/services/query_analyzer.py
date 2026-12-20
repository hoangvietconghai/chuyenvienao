# -*- coding: utf-8 -*-
"""
server/services/query_analyzer.py
=================================
Bộ Phân tích Ý định, Thực thể Hành chính & Mở rộng Truy vấn Khối Đảng
cho Hệ thống Hybrid RAG Văn phòng Đảng uỷ xã Công Hải:
1. Trích xuất Thực thể Số hiệu Văn bản: NQ 11, 11-NQ/ĐU, Kế hoạch 69, QĐ 05, Quy định 06-QĐi/ĐU...
2. Giải quyết Tham chiếu Ngữ cảnh Hội thoại (Anaphora Resolution).
3. Chuẩn hoá Chính tả Dấu cũ/mới Khối Đảng (ủy->uỷ, hòa->hoà, hóa->hoá...) & bỏ dấu linh hoạt.
4. Query Expander: Mở rộng từ viết tắt & từ đồng nghĩa đặc thù xã Công Hải
   (CĐS <-> chuyển đổi số, ĐV <-> đảng viên, NTM <-> nông thôn mới, GPMB, BCĐ 57, NQ 57, ĐA 06,
    BXĐĐ, UBKT, MTTQ, TTHC, ĐBDTTS...).
5. Phân loại Định tuyến Truy vấn: DIRECT_HIT | AGGREGATE | THEMATIC.
"""

import re
import unicodedata
from typing import Any, Dict, List, Optional, Tuple

from server.logger import get_logger
from server.utils.text_processing import correct_party_spelling

logger = get_logger("query_analyzer")

# Bản đồ chuẩn hoá loại văn bản tiếng Việt sang mã ký hiệu
DOC_TYPE_MAP = {
    "nghị quyết": "NQ", "nghi quyet": "NQ", "nq": "NQ",
    "kế hoạch": "KH", "ke hoach": "KH", "kh": "KH",
    "báo cáo": "BC", "bao cao": "BC", "bc": "BC",
    "quyết định": "QĐ", "quyet dinh": "QĐ", "qđ": "QĐ", "qd": "QĐ",
    "công văn": "CV", "cong van": "CV", "cv": "CV",
    "thông báo": "TB", "thong bao": "TB", "tb": "TB",
    "kết luận": "KL", "ket luan": "KL", "kl": "KL",
    "chỉ thị": "CT", "chi thi": "CT", "ct": "CT",
    "tờ trình": "TTr", "to trinh": "TTr", "ttr": "TTr",
    "chương trình": "CTr", "chuong trinh": "CTr", "ctr": "CTr",
    "hướng dẫn": "HD", "huong dan": "HD", "hd": "HD",
    "quy định": "QĐi", "quy dinh": "QĐi", "qđi": "QĐi", "qdi": "QĐi",
    "quy chế": "QC", "quy che": "QC", "qc": "QC",
    "đề án": "ĐA", "de an": "ĐA", "đa": "ĐA",
    "phương án": "PA", "phuong an": "PA", "pa": "PA",
}

# Từ điển Mở rộng Viết tắt & Đồng nghĩa Chuyên ngành Khối Đảng xã Công Hải (hai chiều)
# Mỗi nhóm là (danh sách cụm từ viết tắt/khớp, danh sách cụm từ mở rộng chuẩn)
PARTY_SYNONYM_GROUPS: List[Tuple[List[str], List[str]]] = [
    (["cđs", "cds"], ["chuyển đổi số", "công nghệ thông tin"]),
    (["chuyển đổi số", "chuyen doi so"], ["cđs", "nghị quyết 57", "ban chỉ đạo 57"]),
    (["đv", "dv"], ["đảng viên"]),
    (["đảng viên", "dang vien"], ["đv", "tổ chức đảng"]),
    (["ntm"], ["nông thôn mới", "nông thôn mới nâng cao"]),
    (["nông thôn mới", "nong thon moi"], ["ntm", "nông thôn mới nâng cao"]),
    (["gpmb"], ["giải phóng mặt bằng", "bồi thường tái định cư"]),
    (["giải phóng mặt bằng", "giai phong mat bang"], ["gpmb", "bồi thường"]),
    (["bcđ 57", "bcd 57", "bcđ57", "bcd57"], ["ban chỉ đạo 57", "nghị quyết 57", "chuyển đổi số"]),
    (["ban chỉ đạo 57", "ban chi dao 57"], ["bcđ 57", "57-nq/tw", "chuyển đổi số"]),
    (["nq 57", "nq57", "57-nq/tw"], ["nghị quyết 57", "chuyển đổi số", "khoa học công nghệ", "đổi mới sáng tạo"]),
    (["đa 06", "da 06", "đa06", "da06", "đề án 06", "de an 06"], ["đề án 06", "dữ liệu dân cư", "định danh điện tử"]),
    (["bxđđ", "bxdd"], ["ban xây dựng đảng", "công tác tổ chức cán bộ"]),
    (["ban xây dựng đảng", "ban xay dung dang"], ["bxđđ"]),
    (["ubkt"], ["uỷ ban kiểm tra", "kiểm tra giám sát"]),
    (["uỷ ban kiểm tra", "ủy ban kiểm tra", "uy ban kiem tra"], ["ubkt", "kiểm tra giám sát"]),
    (["mttq"], ["mặt trận tổ quốc", "dân vận", "đoàn thể"]),
    (["mặt trận tổ quốc", "mat tran to quoc"], ["mttq"]),
    (["tthc"], ["thủ tục hành chính", "dịch vụ công", "cải cách hành chính"]),
    (["thủ tục hành chính", "thu tuc hanh chinh"], ["tthc", "cải cách hành chính"]),
    (["đbdtts", "dbdtts", "dtts"], ["đồng bào dân tộc thiểu số", "dân tộc thiểu số", "raglai"]),
    (["dân tộc thiểu số", "dan toc thieu so", "raglai"], ["đbdtts", "đồng bào dân tộc thiểu số"]),
    (["btv"], ["ban thường vụ"]),
    (["bch"], ["ban chấp hành"]),
    (["vpđu", "vpdu"], ["văn phòng đảng uỷ"]),
    (["kt-xh", "ktxh"], ["kinh tế xã hội"]),
    (["qp-an", "qpan"], ["quốc phòng an ninh", "an ninh trật tự"]),
    (["pctn", "pctnlptc"], ["phòng chống tham nhũng", "lãng phí tiêu cực"]),
    (["pccc"], ["phòng cháy chữa cháy", "cứu nạn cứu hộ"]),
    (["stđv", "stdv"], ["sổ tay đảng viên điện tử", "dữ liệu đảng viên"]),
    (["ktgs"], ["kiểm tra giám sát"]),
    (["cchc"], ["cải cách hành chính", "thủ tục hành chính"]),
    (["cntt"], ["công nghệ thông tin", "chuyển đổi số"]),
    (["antt"], ["an ninh trật tự"]),
    (["gd&đt", "gdđt", "gddt"], ["giáo dục đào tạo"]),
    (["hđnd", "hdnd"], ["hội đồng nhân dân"]),
    (["ubnd"], ["uỷ ban nhân dân"]),
    (["đhđb", "dhdb"], ["đại hội đại biểu", "01-nq/đh"]),
]

# Các dấu hiệu đại từ chỉ thị / tham chiếu ngữ cảnh tiếp nối
ANAPHORA_MARKERS = [
    "đó", "này", "ấy", "trên", "nói trên", "vừa nêu", "vừa rồi",
    "văn bản đó", "nghị quyết đó", "kế hoạch đó", "báo cáo đó",
    "nội dung đó", "văn bản này", "văn bản trên", "nghị quyết trên",
    "đồng chí vừa nói", "ở trên", "vừa trích dẫn", "văn bản ấy"
]

# Từ khoá nhận diện câu hỏi thống kê / đếm số lượng
STATS_PATTERNS = [
    r'(?:có|đã\s+ban\s+hành|ban\s+hành)\s+bao\s+nhiêu\s+(?:tệp\s+|file\s+)?(văn\s+bản|nghị\s+quyết|kế\s+hoạch|báo\s+cáo|quyết\s+định|công\s+văn|thông\s+báo|chương\s+trình|đề\s+án|tờ\s+trình|hướng\s+dẫn)',
    r'thống\s+kê\s+(?:các|toàn\s+bộ|tổng\s+số|số\s+lượng|tổng\s+số\s+lượng)?\s*(văn\s+bản|nghị\s+quyết|kế\s+hoạch|báo\s+cáo|quyết\s+định|công\s+văn)',
    r'đếm\s+số\s+lượng\s+(văn\s+bản|nghị\s+quyết|kế\s+hoạch|báo\s+cáo|quyết\s+định)',
    r'danh\s+sách\s+(tất\s+cả\s+|toàn\s+bộ\s+)?(nghị\s+quyết|kế\s+hoạch|văn\s+bản|quyết\s+định)',
    r'tổng\s+số\s+(?:lượng\s+)?(văn\s+bản|nghị\s+quyết|kế\s+hoạch|báo\s+cáo|quyết\s+định|công\s+văn|thông\s+báo|chương\s+trình|đề\s+án|tờ\s+trình|hướng\s+dẫn)'
]


# Các danh xưng văn bản đặc biệt / không ghi số hiệu cụ thể (Named Document Aliases)
NAMED_DOCUMENT_ALIASES = [
    {
        "patterns": [
            r'(?:nghị\s*quyết|nq)\s*đại\s*hội\s*(?:đại\s*biểu\s*)?đảng\s*bộ\s*xã',
            r'đại\s*hội\s*(?:đại\s*biểu\s*)?đảng\s*bộ\s*xã',
            r'đại\s*hội\s*lần\s*thứ\s*i\b',
            r'nq\s*[-/]?\s*đh\b',
            r'01\s*[-/]?\s*nq\s*[-/]?\s*đh\b',
            r'chỉ\s*tiêu\s*đại\s*hội',
        ],
        "the_loai": "NQ",
        "so": "01",
        "co_quan": "ĐH",
        "canonical": "01-NQ/ĐH",
        "search_patterns": ["01-NQ/ĐH%", "%01-NQ/ĐH%"]
    },
    {
        "patterns": [
            r'(?:nghị\s*quyết|nq)\b.{0,30}?(?:chuyển\s*đổi\s*số|chuyen\s*doi\s*so|cđs|cds)',
            r'nghị\s*quyết\s*57\s*(?:của\s*xã|xã|đảng\s*uỷ|đảng\s*ủy)',
        ],
        "the_loai": "NQ",
        "so": "02",
        "co_quan": "ĐU",
        "canonical": "02-NQ/ĐU",
        "search_patterns": ["02-NQ/ĐU%", "%02-NQ/ĐU%"]
    },
    {
        "patterns": [
            r'(?:nghị\s*quyết|nq)\b.{0,50}?(?:nhiệm\s*vụ|phương\s*hướng|kinh\s*tế\s*xã\s*hội|kinh\s*te\s*xa\s*hoi).{0,15}năm\s*2026',
            r'(?:nghị\s*quyết|nq)\s*(?:nhiệm\s*vụ|phương\s*hướng)?\s*năm\s*2026',
        ],
        "the_loai": "NQ",
        "so": "05",
        "co_quan": "ĐU",
        "canonical": "05-NQ/ĐU",
        "search_patterns": ["05-NQ/ĐU%", "%05-NQ/ĐU%"]
    },
    {
        "patterns": [
            r'(?:kế\s*hoạch|ke\s*hoach|kh)\b.{0,30}?(?:chuẩn\s*hoá|chuẩn\s*hóa|chuan\s*hoa|rà\s*soát|ra\s*soat|làm\s*sạch|lam\s*sach).{0,25}?dữ\s*liệu\s*(?:đảng\s*viên|dang\s*vien|đv|dv)',
        ],
        "the_loai": "KH",
        "so": "69",
        "co_quan": "ĐU",
        "canonical": "69-KH/ĐU",
        "search_patterns": ["69-KH/ĐU%", "%69-KH/ĐU%", "144-KH/ĐU%", "%144-KH/ĐU%"]
    },
]


def normalize_vn_spelling(text: str) -> str:
    """
    Chuẩn hoá Unicode NFC, mã Đ chuẩn (U+0110 thay cho U+00D0) và quy tắc đặt dấu Khối Đảng
    (ủy -> uỷ, hòa -> hoà, hóa -> hoá, úy -> uý...) để truy vấn FTS5 khớp chính xác.
    """
    if not text:
        return ""
    norm = unicodedata.normalize("NFC", text)
    norm = norm.replace("\u00d0", "Đ").replace("\u00f0", "đ")
    return correct_party_spelling(norm)


def strip_vn_accents(text: str) -> str:
    """Chuyển chuỗi tiếng Việt có dấu sang không dấu chuẩn (ASCII-friendly)."""
    if not text:
        return ""
    norm = unicodedata.normalize("NFC", text)
    norm = norm.replace("\u00d0", "Đ").replace("\u00f0", "đ")
    norm = norm.replace("đ", "d").replace("Đ", "D")
    nfkd = unicodedata.normalize("NFKD", norm)
    return "".join(c for c in nfkd if not unicodedata.combining(c))


def expand_party_query(query: str) -> Dict[str, Any]:
    """
    Lớp Query Expander mở rộng từ viết tắt & đồng nghĩa đặc thù Khối Đảng xã Công Hải
    (CĐS <-> chuyển đổi số, ĐV <-> đảng viên, NTM <-> nông thôn mới, GPMB, BCĐ 57,
     NQ 57, ĐA 06, BXĐĐ, UBKT, MTTQ, TTHC, ĐBDTTS...).

    Trả về:
    {
        "original_query": str,
        "normalized_query": str,
        "expanded_terms": List[str],
        "expanded_query": str,
        "nodiacritic_query": str,
        "nodiacritic_expanded_query": str,
    }
    """
    raw = (query or "").strip()
    if not raw:
        return {
            "original_query": "",
            "normalized_query": "",
            "expanded_terms": [],
            "expanded_query": "",
            "nodiacritic_query": "",
            "nodiacritic_expanded_query": "",
        }

    norm = normalize_vn_spelling(raw)
    norm_lower = norm.lower()
    nodiac_lower = strip_vn_accents(norm).lower()

    added_terms: List[str] = []
    seen_nodiac = set()

    for triggers, expansions in PARTY_SYNONYM_GROUPS:
        matched = False
        for trig in triggers:
            trig_norm = normalize_vn_spelling(trig).lower()
            trig_nodiac = strip_vn_accents(trig_norm)
            # Khớp theo ranh giới từ (Unicode/ASCII) để tránh khớp nhầm chuỗi con (như 'dv' trong 'covid')
            pat_acc = r'(?<![A-Za-zÀ-Ỹà-ỹ0-9])' + re.escape(trig_norm) + r'(?![A-Za-zÀ-Ỹà-ỹ0-9])'
            pat_nod = r'(?<![A-Za-z0-9])' + re.escape(trig_nodiac) + r'(?![A-Za-z0-9])'
            if re.search(pat_acc, norm_lower) or re.search(pat_nod, nodiac_lower):
                matched = True
                break

        if matched:
            for exp in expansions:
                exp_norm = normalize_vn_spelling(exp)
                exp_nod = strip_vn_accents(exp_norm).lower()
                if exp_nod not in nodiac_lower and exp_nod not in seen_nodiac:
                    seen_nodiac.add(exp_nod)
                    added_terms.append(exp_norm)

    expanded_query = f"{norm} {' '.join(added_terms)}".strip() if added_terms else norm
    nodiac_query = strip_vn_accents(norm)
    nodiac_expanded = strip_vn_accents(expanded_query)

    return {
        "original_query": raw,
        "normalized_query": norm,
        "expanded_terms": added_terms,
        "expanded_query": expanded_query,
        "nodiacritic_query": nodiac_query,
        "nodiacritic_expanded_query": nodiac_expanded,
    }


# Alias tiện lợi
expand_query_terms = expand_party_query


def _normalize_num(num_str: str) -> Tuple[str, str]:
    """Trả về cả dạng có số 0 đầu và dạng gốc: e.g. '1' -> ('01', '1'), '11' -> ('11', '11')"""
    num_str = num_str.strip()
    try:
        val = int(num_str)
        pad = f"{val:02d}"
        raw = str(val)
        return pad, raw
    except ValueError:
        return num_str, num_str


def _normalize_doc_type_code(loai_raw: str) -> str:
    """Chuẩn hoá mã viết tắt thể loại văn bản về dạng quy chuẩn HD 05."""
    up = loai_raw.strip().upper()
    mapping = {
        "QD": "QĐ",
        "QĐ": "QĐ",
        "QDI": "QĐi",
        "QĐI": "QĐi",
        "TTR": "TTr",
        "CTR": "CTr",
        "ĐA": "ĐA",
        "DA": "ĐA",
    }
    return mapping.get(up, up)


def extract_entities(query: str) -> List[Dict[str, Any]]:
    """
    Trích xuất các thực thể số hiệu văn bản trong câu hỏi.
    Ví dụ:
    - 'Nghị quyết số 11 của Đảng uỷ xã...' -> [{'the_loai': 'NQ', 'so': '11', ...}]
    - '01-NQ/ĐH' -> [{'the_loai': 'NQ', 'so': '01', 'co_quan': 'ĐH', ...}]
    - 'Quy định 06' -> [{'the_loai': 'QĐi', 'so': '06', ...}]
    - 'Quyết định 08' -> [{'the_loai': 'QĐ', 'so': '08', ...}]
    """
    if not query:
        return []

    query_norm = normalize_vn_spelling(query)
    results: List[Dict[str, Any]] = []
    seen_keys = set()

    # Mẫu 0: Nhận diện danh xưng văn bản đặc biệt / không ghi số hiệu cụ thể (Named Aliases)
    for alias in NAMED_DOCUMENT_ALIASES:
        for p in alias["patterns"]:
            if re.search(p, query_norm, re.IGNORECASE):
                canon = alias["canonical"]
                if canon not in seen_keys:
                    seen_keys.add(canon)
                    results.append({
                        "the_loai": alias["the_loai"],
                        "so": alias["so"],
                        "co_quan": alias.get("co_quan"),
                        "canonical": canon,
                        "search_patterns": list(alias["search_patterns"])
                    })
                break

    # Mẫu 1: Dạng chuẩn đầy đủ: e.g. "11-NQ/ĐU", "01-NQ/ĐH", "69-KH/ĐU", "05-ĐA/ĐU", "06-QĐi/ĐU"
    pat1 = re.compile(
        r'(\d+[a-zA-Z]?)\s*[-–]\s*(NQ|KH|BC|QĐI|QDI|QĐ|QD|CV|TB|KL|CT|TTr|CTr|HD|QC|ĐA|PA)\s*/\s*([a-zA-ZđĐ0-9]+)',
        re.IGNORECASE,
    )
    for m in pat1.finditer(query_norm):
        so_raw = m.group(1)
        loai = _normalize_doc_type_code(m.group(2))
        co_quan = m.group(3).upper()
        pad, raw = _normalize_num(so_raw)
        key = f"{loai}_{pad}_{co_quan}"
        if key not in seen_keys:
            seen_keys.add(key)
            patterns = [
                f"{pad}-{loai}/{co_quan}%",
                f"{raw}-{loai}/{co_quan}%",
                f"%{pad}-{loai}/{co_quan}%",
            ]
            # Hỗ trợ biến thể QĐi/ĐU <-> QĐ/ĐU (trong CSDL đôi khi ghi 06-QĐ/ĐU cho Quy định 06)
            if loai == "QĐi":
                patterns.extend([f"{pad}-QĐ/{co_quan}%", f"{raw}-QĐ/{co_quan}%"])
            results.append({
                "the_loai": loai,
                "so": pad,
                "co_quan": co_quan,
                "canonical": f"{pad}-{loai}/{co_quan}",
                "search_patterns": patterns
            })

    # Mẫu 2: Dạng rút gọn: e.g. "11-NQ", "69-KH", "05-ĐA"
    pat2 = re.compile(
        r'\b(\d+[a-zA-Z]?)\s*[-–]\s*(NQ|KH|BC|QĐI|QDI|QĐ|QD|CV|TB|KL|CT|TTr|CTr|HD|QC|ĐA|PA)\b',
        re.IGNORECASE,
    )
    for m in pat2.finditer(query_norm):
        so_raw = m.group(1)
        loai = _normalize_doc_type_code(m.group(2))
        pad, raw = _normalize_num(so_raw)
        has_full = any(r.get("the_loai") == loai and r.get("so") == pad for r in results)
        key = f"{loai}_{pad}"
        if key not in seen_keys and not has_full:
            seen_keys.add(key)
            patterns = [
                f"{pad}-{loai}%",
                f"{raw}-{loai}%",
                f"%{pad}-{loai}%",
            ]
            if loai == "QĐi":
                patterns.extend([f"{pad}-QĐ%", f"{raw}-QĐ%"])
            results.append({
                "the_loai": loai,
                "so": pad,
                "canonical": f"{pad}-{loai}",
                "search_patterns": patterns
            })

    # Mẫu 3: Dạng tên tiếng Việt (cả có dấu và không dấu): e.g. "Nghị quyết số 11", "quyet dinh 08", "quy dinh 06"
    pat3 = re.compile(
        r'(nghị\s*quyết|nghi\s*quyet|kế\s*hoạch|ke\s*hoach|báo\s*cáo|bao\s*cao|quyết\s*định|quyet\s*dinh|công\s*văn|cong\s*van|thông\s*báo|thong\s*bao|kết\s*luận|ket\s*luan|chỉ\s*thị|chi\s*thi|tờ\s*trình|to\s*trinh|chương\s*trình|chuong\s*trinh|hướng\s*dẫn|huong\s*dan|quy\s*định|quy\s*dinh|quy\s*chế|quy\s*che|đề\s*án|de\s*an|phương\s*án|phuong\s*an)\s*(?:số\s*|so\s*)?(\d+[a-zA-Z]?)\b',
        re.IGNORECASE,
    )
    for m in pat3.finditer(query_norm):
        ten_loai = re.sub(r'\s+', ' ', m.group(1).lower().strip())
        so_raw = m.group(2)
        loai = DOC_TYPE_MAP.get(ten_loai, "")
        # Tránh nhận nhầm "Đề án 06" (Chính phủ) thành Đề án số 06 của xã khi câu hỏi nói chung về Đề án 06
        if loai == "ĐA" and so_raw.lstrip("0") == "6":
            continue
        if loai:
            pad, raw = _normalize_num(so_raw)
            has_full = any(r.get("the_loai") == loai and r.get("so") == pad for r in results)
            key = f"{loai}_{pad}"
            if key not in seen_keys and not has_full:
                seen_keys.add(key)
                patterns = [
                    f"{pad}-{loai}%",
                    f"{raw}-{loai}%",
                    f"%{pad}-{loai}%",
                ]
                if loai == "QĐi":
                    patterns.extend([f"{pad}-QĐ%", f"{raw}-QĐ%"])
                results.append({
                    "the_loai": loai,
                    "so": pad,
                    "canonical": f"{pad}-{loai}",
                    "search_patterns": patterns
                })

    # Mẫu 4: Dạng viết tắt: e.g. "NQ 11", "NQ số 11", "KH69", "QĐ 05", "QĐi 06"
    pat4 = re.compile(
        r'\b(NQ|KH|BC|QĐI|QDI|QĐ|QD|CV|TB|KL|CT|TTr|CTr|HD|QC)\s*(?:số\s*|so\s*)?(\d+[a-zA-Z]?)\b',
        re.IGNORECASE,
    )
    for m in pat4.finditer(query_norm):
        loai = _normalize_doc_type_code(m.group(1))
        so_raw = m.group(2)
        pad, raw = _normalize_num(so_raw)
        has_full = any(r.get("the_loai") == loai and r.get("so") == pad for r in results)
        key = f"{loai}_{pad}"
        if key not in seen_keys and not has_full:
            seen_keys.add(key)
            patterns = [
                f"{pad}-{loai}%",
                f"{raw}-{loai}%",
                f"%{pad}-{loai}%",
            ]
            if loai == "QĐi":
                patterns.extend([f"{pad}-QĐ%", f"{raw}-QĐ%"])
            results.append({
                "the_loai": loai,
                "so": pad,
                "canonical": f"{pad}-{loai}",
                "search_patterns": patterns
            })

    return results


def resolve_anaphora(query: str, history: Optional[List[Dict[str, str]]]) -> List[Dict[str, Any]]:
    """
    Nếu câu hỏi chứa đại từ chỉ thị ('đó', 'này', 'trên'...),
    quét ngược lịch sử hội thoại gần nhất để tìm số hiệu văn bản đang bàn thảo.
    """
    if not history or not query:
        return []

    q_lower = query.lower()
    has_anaphora = any(m in q_lower for m in ANAPHORA_MARKERS)
    if not has_anaphora:
        return []

    recent_history = list(reversed(history[-4:]))
    for msg in recent_history:
        content = msg.get("content", "")
        found_entities = extract_entities(content)
        if found_entities:
            logger.info(
                f"Đã giải quyết tham chiếu đại từ trong '{query}' -> Khôi phục: {[e['canonical'] for e in found_entities]}"
            )
            return found_entities

    return []


def is_aggregate_query(query: str) -> bool:
    """Kiểm tra câu hỏi có phải dạng thống kê, đếm số lượng văn bản không."""
    if not query:
        return False
    q_lower = normalize_vn_spelling(query).lower()
    for pat in STATS_PATTERNS:
        if re.search(pat, q_lower):
            return True
    return False


def is_implementation_lookup_query(query: str, entities: List[Dict[str, Any]]) -> bool:
    """
    Nhận diện câu hỏi tìm kiếm văn bản cấp xã đã ban hành để triển khai văn bản cấp trên
    (TW, Tỉnh uỷ, UBND tỉnh...). Khi đó không chạy DIRECT_HIT đơn thuần theo số hiệu cấp trên
    mà phải chuyển sang THEMATIC Hybrid RAG để quét trích yếu và toàn văn văn bản của xã.
    """
    if not query:
        return False
    q_lower = normalize_vn_spelling(query).lower()
    lookup_markers = [
        "ban hành văn bản nào", "đã ban văn bản", "đã ban hành văn bản",
        "văn bản nào thực hiện", "văn bản nào triển khai", "văn bản lãnh đạo",
        "đã có văn bản nào", "cụ thể hoá", "cụ thể hóa",
        "triển khai thực hiện", "quán triệt, tuyên truyền",
        "chương trình của đảng uỷ", "chương trình hành động thực hiện",
        "hành động thực hiện nghị quyết", "toàn quốc lần thứ xiv",
        "ban hanh van ban nao", "da ban van ban", "van ban nao thuc hien",
        "trien khai thuc hien", "quan triet", "tuyen truyen",
    ]
    if any(m in q_lower for m in lookup_markers):
        return True
    higher_orgs = {"TW", "TU", "BCT", "BTCTW", "VPTW", "UBND", "CP", "QH", "TTCP"}
    if entities and all((e.get("co_quan") or "").upper() in higher_orgs for e in entities):
        return True
    return False


def analyze_query(query: str, history: Optional[List[Dict[str, str]]] = None) -> Dict[str, Any]:
    """
    Hàm phân tích toàn diện câu truy vấn:
    Trả về Dict:
    {
        "type": "DIRECT_HIT" | "AGGREGATE" | "THEMATIC",
        "entities": List[Dict],
        "resolved_from_anaphora": bool,
        "enriched_query": str,
        "normalized_query": str,
        "expanded_query": str,
        "expanded_terms": List[str],
        "primary_canonical": Optional[str]
    }
    """
    query_clean = (query or "").strip()
    expansion = expand_party_query(query_clean)
    normalized_q = expansion["normalized_query"]

    # 1. Trích xuất thực thể trực tiếp từ câu hỏi
    direct_entities = extract_entities(normalized_q)
    resolved_from_anaphora = False

    # 2. Nếu không có thực thể trực tiếp, thử giải quyết đại từ chỉ thị qua lịch sử
    entities = direct_entities
    if not entities and history:
        anaphora_entities = resolve_anaphora(normalized_q, history)
        if anaphora_entities:
            entities = anaphora_entities
            resolved_from_anaphora = True

    # 3. Phân loại định tuyến
    if entities and not is_implementation_lookup_query(normalized_q, entities):
        canonical_str = " ".join(e["canonical"] for e in entities)
        enriched = f"{canonical_str} {normalized_q}"
        return {
            "type": "DIRECT_HIT",
            "entities": entities,
            "resolved_from_anaphora": resolved_from_anaphora,
            "enriched_query": enriched,
            "normalized_query": normalized_q,
            "expanded_query": expansion["expanded_query"],
            "expanded_terms": expansion["expanded_terms"],
            "primary_canonical": entities[0]["canonical"],
        }

    if is_aggregate_query(normalized_q):
        return {
            "type": "AGGREGATE",
            "entities": [],
            "resolved_from_anaphora": False,
            "enriched_query": normalized_q,
            "normalized_query": normalized_q,
            "expanded_query": expansion["expanded_query"],
            "expanded_terms": expansion["expanded_terms"],
            "primary_canonical": None,
        }

    enriched = expansion["expanded_query"]
    if entities:
        canonical_str = " ".join(e["canonical"] for e in entities)
        enriched = f"{canonical_str} {enriched}"

    return {
        "type": "THEMATIC",
        "entities": entities,
        "resolved_from_anaphora": resolved_from_anaphora,
        "enriched_query": enriched,
        "normalized_query": normalized_q,
        "expanded_query": expansion["expanded_query"],
        "expanded_terms": expansion["expanded_terms"],
        "primary_canonical": entities[0]["canonical"] if entities else None,
    }
