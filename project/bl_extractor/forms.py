"""
استخراج الخانات الواعي بالعناوين (label-aware cell extraction).

الفكرة: كل نماذج الشحن عبارة عن شبكة خانات؛ كل خانة لها عنوان صغير (Label) ثم قيمتها تحته.
بدل أخذ مستطيل ثابت تحت العنوان ثم "أول سطر"، نبني حدود الخانة من العناوين المجاورة:
  - الحد الأيمن = أقرب عنوان على يمين العنوان في نفس الصف.
  - الحد السفلي = أقرب عنوان تحته ضمن نفس العمود.
وتُستبعد من القيمة كل كتلة تبدو عنواناً. هكذا لا تتسرب عناوين مثل "Service Contract No." أو
"Place of Delivery" إلى قيم الموانئ، ولا تندمج خلايا متجاورة.

مجموعة العناوين تُجمع من النص الأصلي وOCR معاً (في بعض النماذج مثل ARKAS العناوين صور
فلا تظهر إلا في OCR بينما القيم نص أصلي).
"""
import re
from typing import List, Optional, Tuple, Dict

from .models import TextBlock, PageData
from .lookups import match_port, split_vessel_voyage

# (المفتاح، نمط العنوان). يسمح بحشو ترقيم/شوائب OCR (حتى 5 رموز) قبل نص العنوان.
LABEL_SPECS: List[Tuple[str, str]] = [
    ("shipper", r"sh[il1]pp\w{0,4}\s*[/ ]?\s*exporter|sh[il1]pper\b(?!\s*'?s)"),
    ("consignee", r"cons[il1]gnee\b"),
    ("notify", r"n[o0]t\w{1,2}y\s+(?:part|addr)"),
    ("also_notify", r"also\s+not[il1]fy"),
    ("agreed", r"\(?\s*[il1]t\s+[il1]s\s+agreed|to\s+the\s+carr[il1]er\s+or\s+h[il1]s\s+agents"),
    ("insert", r"[il1]nsert\s+name"),
    ("pre_carriage", r"(?:combined\s+transport\s*\*?\s*)?pre-?\s*carr?[il1]age"),
    ("place_receipt", r"(?:combined\s+transport\s*\*?\s*)?place\s+of\s+rece[il1]pt"),
    ("vessel", r"ocean\s+vessel"),
    ("voyage", r"voy(?:age)?\.?\s*no"),
    ("local_vessel", r"local\s+vessel"),
    ("place_accept", r"place\s+of\s+acceptance"),
    ("pol", r"p[ao]rt\s+of\s+load"),
    ("pod", r"p[ao]rt\s+of\s+d[il1]sch"),
    ("place_delivery", r"(?:combined\s+transport\s*\*?\s*)?place\s+of\s+del[il1]very"),
    ("final_dest", r"f[il1]nal\s+dest[il1]nat[il1]on"),
    ("comb_transport", r"combined\s+transport"),
    ("service_contract", r"serv[il1]ce\s+contract"),
    ("doc_form", r"doc\.?\s*form"),
    ("movement", r"type\s+of\s+movement|movement\b"),
    ("booking", r"book[il1]ng\s+no|bkg\.?\s+no"),
    ("bl_no", r"(?:b[il1]ll\s+of\s+lad[il1]ng|sea\s*waybill|swb|b/l)\s*(?:no|number)"),
    ("export_ref", r"export\s+ref"),
    ("forwarding", r"forward[il1]ng\s+agent|fmc"),
    ("origin", r"po[il1]nt\s+and\s+countr|paint\s+and\s+count"),
    ("cargo_hdr", r"marks\s*(?:&|and)\s*nos|container\s*/\s*seal|container\s+no|no\.\s*of\s+container|or\s+packages|description\s+of\s+goods|quant[il1]ty\s+and\s+(?:kind|description)|gross\s+we[il1]ght|measurement|particulars\s+furnished|seals\s*:"),
    ("freight_hdr", r"fre[il1]ght\s*(?:&|and)\s*charges|fre[il1]ght\s+payable|revenue\s+tons|prepa[il1]d\s+at|payable\s+at|declared\s+cargo|total\s+number|number\s+of\s+original|no\.\s+of\s+swb|description\s+of\s+contents|ex\.?\s*rate"),
    ("date_hdr", r"date\s+(?:of|laden)|laden\s+on\s+board|place\s+and\s+date|shipped\s+on\s+board|signed\s+(?:for|by|as)|received\s+by|term\s*$"),
]

_NUMBERED_LABEL = re.compile(r"^\(\d{1,2}\)(?:\s*[A-Za-z]|\s*$)")
_LABEL_RES = [(k, re.compile(r"^.{0,5}?\b(?:" + rx + ")", re.I)) for k, rx in LABEL_SPECS]


def label_key(text: str) -> Optional[str]:
    """مفتاح العنوان إن كان النص عنوان خانة، وإلا None."""
    t = (text or "").strip()
    if not t or len(t) > 130:
        return None
    for key, rx in _LABEL_RES:
        if rx.match(t):
            return key
    # عنوان مرقم بين قوسين (Evergreen): (10) Onward Inland Routing / (26) Service Type ... أي رقم وكلمة
    if _NUMBERED_LABEL.match(t):
        return "numbered"
    return None


def is_label_like(text: str) -> bool:
    return label_key(text) is not None


def collect_labels(page: PageData) -> List[Tuple[TextBlock, str]]:
    """كل عناوين الصفحة من المصدرين، مع تفضيل النص الأصلي عند وجود نسخة مكررة من OCR."""
    native = [(b, label_key(b.text)) for b in page.native_blocks]
    native = [(b, k) for b, k in native if k]
    ocr = [(b, label_key(b.text)) for b in page.ocr_blocks]
    ocr = [(b, k) for b, k in ocr if k]
    kept_ocr = []
    for b, k in ocr:
        twin = any(
            k == nk and abs(b.ny0 - nb.ny0) < 0.012 and abs(b.nx0 - nb.nx0) < 0.03
            for nb, nk in native
        )
        if not twin:
            kept_ocr.append((b, k))
    return native + kept_ocr


def find_label(
    labels: List[Tuple[TextBlock, str]],
    keys,
    y_range: Tuple[float, float] = (0.0, 1.0),
    x_range: Tuple[float, float] = (0.0, 1.0),
) -> Optional[Tuple[TextBlock, str]]:
    keys = {keys} if isinstance(keys, str) else set(keys)
    cands = [
        (b, k) for b, k in labels
        if k in keys and y_range[0] <= b.center_y <= y_range[1] and x_range[0] <= b.center_x <= x_range[1]
    ]
    if not cands:
        return None
    return min(cands, key=lambda t: (round(t[0].ny0, 3), t[0].nx0))


def cell_box(
    label: TextBlock,
    labels: List[Tuple[TextBlock, str]],
    max_dy: float = 0.14,
    max_dx: float = 0.62,
) -> Tuple[float, float, float, float]:
    """(x_left, y_top, x_right, y_bottom) لخانة العنوان المعطى."""
    x_left = max(0.0, label.nx0 - 0.012)
    rights = [
        b.nx0 for b, k in labels
        if b is not label
        and k not in ("insert",)
        and b.nx0 >= label.nx0 + 0.08
        and b.ny0 < label.ny1 + 0.004
        and b.ny1 > label.ny0 - 0.004
    ]
    x_right = (min(rights) - 0.004) if rights else min(1.0, label.nx0 + max_dx)
    belows = [
        b.ny0 for b, _ in labels
        if b is not label
        and b.ny0 > label.ny1 + 0.008
        and b.nx0 < x_right - 0.005
        and b.nx1 > x_left + 0.01
    ]
    # عناوين OCR قد تلتحم بعلامة مائية فتصبح كتلة طويلة؛ نحدّ ارتفاعها المعتمد لئلا نفقد أول سطر من القيمة
    y_top = min(label.ny1, label.ny0 + 0.012) - 0.002
    y_bottom = label.ny1 + max_dy
    if belows:
        y_bottom = min(y_bottom, min(belows) - 0.001)
    return x_left, y_top, x_right, y_bottom


def blocks_to_rows(blocks: List[TextBlock], tol: float = 0.0045) -> List[Dict]:
    """دمج الكتل التي على نفس السطر البصري: [{'y','text','blocks'}] مرتبة من الأعلى."""
    items = sorted(blocks, key=lambda b: (b.center_y, b.nx0))
    rows: List[List[TextBlock]] = []
    for b in items:
        if rows and abs(b.center_y - sum(x.center_y for x in rows[-1]) / len(rows[-1])) <= tol:
            rows[-1].append(b)
        else:
            rows.append([b])
    out = []
    for r in rows:
        r.sort(key=lambda x: x.nx0)
        out.append({
            "y": sum(x.center_y for x in r) / len(r),
            "text": " ".join(x.text.strip() for x in r if x.text.strip()),
            "blocks": r,
        })
    return out


_JUNK_LINE = re.compile(r"^[\s\*\-_=\.,;:|/\\#~]*$")


def strip_noise_tail(line: str) -> str:
    """قص شوائب العلامة المائية (سلاسل حروف مفردة مثل: P Y N O iM N E G) من نهاية السطر."""
    toks = line.split()
    for i in range(len(toks)):
        run = toks[i:i + 3]
        if len(run) == 3 and all(len(re.sub(r"[^A-Za-z0-9]", "", t)) <= 2 for t in run):
            toks = toks[:i]
            break
    return " ".join(toks).strip(" |“\"‘~")


def cell_lines(
    page: PageData,
    source: str,
    label: TextBlock,
    labels: List[Tuple[TextBlock, str]],
    max_dy: float = 0.14,
    max_dx: float = 0.62,
) -> Tuple[List[str], Optional[Tuple[float, float, float, float]]]:
    """أسطر قيمة الخانة من المصدر المحدد (native أو ocr)، بدون أي عناوين."""
    blocks = page.native_blocks if source == "native" else page.ocr_blocks
    if not blocks:
        return [], None
    x0, y0, x1, y1 = cell_box(label, labels, max_dy=max_dy, max_dx=max_dx)
    vals = [
        b for b in blocks
        if b is not label
        and x0 <= b.center_x <= x1
        and y0 <= b.center_y <= y1
        and b.text.strip()
        and not is_label_like(b.text)
        and not (abs(b.ny0 - label.ny0) < 0.003 and abs(b.nx0 - label.nx0) < 0.01)
    ]
    # قيمة تحمل عنوانها في نفس الكتلة (يحدث في OCR) مثل "Notify address AKK..." نتجاهلها كلها
    lines = []
    bbox_blocks = []
    for row in blocks_to_rows(vals):
        txt = strip_noise_tail(row["text"])
        if not txt or _JUNK_LINE.match(txt):
            continue
        lines.append(txt)
        bbox_blocks.extend(row["blocks"])
    bbox = None
    if bbox_blocks:
        bbox = (
            min(b.nx0 for b in bbox_blocks), min(b.ny0 for b in bbox_blocks),
            max(b.nx1 for b in bbox_blocks), max(b.ny1 for b in bbox_blocks),
        )
    return lines, bbox


# ---------------------------------------------------------------------------
# مُحلّلات قيم الحقول
# ---------------------------------------------------------------------------
_PARTY_SKIP = re.compile(
    r"^\W*(insert\s+name|\(?it\s+is\s+agreed|to\s+the\s+carrier|for\s+failure|"
    r"complete\s+name|\(complete|not\s+negotiable|copy\b|non\s*-?negotiable)", re.I)


def party_text(lines: List[str]) -> Tuple[str, str]:
    """(القيمة المبسّطة بفواصل | ، النص الخام بأسطر)"""
    keep = [ln for ln in lines if not _PARTY_SKIP.search(ln)]
    return " | ".join(keep), "\n".join(lines)


def port_value(lines: List[str]) -> Tuple[Optional[str], Optional[Dict[str, str]]]:
    """
    قيمة ميناء من أسطر الخانة: نفضّل ما يطابق قاموس الموانئ (يتحمل أخطاء OCR)،
    وإلا نأخذ أول سطر حرفي طويل بما يكفي ولا يشبه عنواناً.
    """
    for ln in lines:
        m = match_port(ln)
        if m:
            # القيمة كما طُبعت في البوليصة (بعد تنظيف ما بعد الفاصلة/الأقواس)
            printed = re.sub(r"\s+(?:FCL|LCL)\b.*$", "", ln, flags=re.I).strip(" ,;")
            # مطابقة تقريبية (خطأ OCR مثل BENGHAZTI) -> الاسم المعتمد؛ وإلا كما طُبع
            if not m.get("exact") and len(printed.split()) <= 2:
                printed = m["canonical"]
            return (printed or m["matched_text"]), m
    for ln in lines:
        letters = re.sub(r"[^A-Za-z]", "", ln)
        if len(letters) >= 4 and not is_label_like(ln) and not re.search(r"\b(tel|fax|e-?mail|no\.?)\b", ln, re.I):
            return ln, None
    return None, None


def vessel_voyage_from_lines(lines: List[str]) -> Tuple[Optional[str], Optional[str]]:
    for ln in lines:
        if re.search(r"[A-Za-z]{3}", ln):
            return split_vessel_voyage(ln)
    return None, None
