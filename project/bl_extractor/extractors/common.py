import re
from typing import List, Optional, Tuple
from ..models import TextBlock, FieldCandidate, ContainerRecord
from ..lookups import parse_number, iso6346_valid, find_date_in_text
from ..forms import blocks_to_rows


def blocks_in_region(
    blocks: List[TextBlock],
    x_range: Tuple[float, float] = (0.0, 1.0),
    y_range: Tuple[float, float] = (0.0, 1.0),
) -> List[TextBlock]:
    """استرجاع الكتل التي يقع مركزها داخل المستطيل النسبي المحدد."""
    x0, x1 = x_range
    y0, y1 = y_range
    selected = [
        b
        for b in blocks
        if x0 <= b.center_x <= x1 and y0 <= b.center_y <= y1 and b.text.strip()
    ]
    selected.sort(key=lambda b: (round(b.ny0, 4), b.nx0))
    return selected


def join_blocks_text(blocks: List[TextBlock], sep: str = "\n") -> str:
    return sep.join(b.text.strip() for b in blocks if b.text.strip()).strip()


def find_anchor_block(
    blocks: List[TextBlock],
    pattern: str,
    x_range: Tuple[float, float] = (0.0, 1.0),
    y_range: Tuple[float, float] = (0.0, 1.0),
) -> Optional[TextBlock]:
    rx = re.compile(pattern, re.IGNORECASE)
    for b in blocks_in_region(blocks, x_range, y_range):
        if rx.search(b.text):
            return b
    return None


def extract_box_below_anchor(
    blocks: List[TextBlock],
    anchor: Optional[TextBlock],
    max_dy: float = 0.14,
    x_tolerance: Tuple[float, float] = (-0.05, 0.42),
    stop_patterns: Optional[List[str]] = None,
) -> Tuple[str, Optional[Tuple[float, float, float, float]]]:
    """استخراج محتوى خانة تقع أسفل عنوان مرجعي بناءً على إحداثيات العنوان."""
    if anchor is None:
        return "", None
    stop_res = [re.compile(p, re.IGNORECASE) for p in (stop_patterns or [])]
    x_min = max(0.0, anchor.nx0 + x_tolerance[0])
    x_max = min(1.0, anchor.nx0 + x_tolerance[1])
    y_min = anchor.ny0 + 0.002
    y_max = min(1.0, anchor.ny1 + max_dy)

    collected: List[TextBlock] = []
    for b in blocks_in_region(blocks, (x_min, x_max), (y_min, y_max)):
        if b is anchor:
            continue
        if any(sr.search(b.text) for sr in stop_res):
            break
        collected.append(b)

    if not collected:
        return "", None
    bbox = (
        min(b.nx0 for b in collected),
        min(b.ny0 for b in collected),
        max(b.nx1 for b in collected),
        max(b.ny1 for b in collected),
    )
    return join_blocks_text(collected), bbox


def add_candidate(
    raw_fields: dict,
    field_name: str,
    value: Optional[str],
    raw_value: Optional[str],
    source: str,
    page_num: int,
    norm_bbox: Optional[Tuple[float, float, float, float]] = None,
) -> None:
    if not value or not value.strip():
        return
    raw_fields.setdefault(field_name, []).append(
        FieldCandidate(
            value=value.strip(),
            raw_value=(raw_value or value).strip(),
            source=source,
            page_num=page_num,
            norm_bbox=norm_bbox,
        )
    )


def parse_containers_generic(text: str, page_num: int) -> List[ContainerRecord]:
    """استخلاص سجلات الحاويات وأختامها وأحجامها وأوزانها من كتلة نصية."""
    containers: List[ContainerRecord] = []
    seen = set()
    pattern = re.compile(
        r"\b([A-Z]{4}\s*\d{6,7}(?:-\d)?)\b"
        r"(?:\s*/?\s*(20GP|40GP|40HC|40HQ|40H|20DC|40DC))?"
        r"(?:[^\n]{0,45}?(?:SEAL[:\s/]*([A-Z0-9\-]+)))?",
        re.IGNORECASE,
    )
    for line in text.splitlines():
        m = pattern.search(line)
        if not m:
            continue
        cno = re.sub(r"\s+", "", m.group(1).upper())
        if cno in seen:
            continue
        seen.add(cno)
        size_type = m.group(2).upper() if m.group(2) else None
        seal = m.group(3).upper() if m.group(3) else None

        pkg_m = re.search(r"\b(\d+)\s*(?:PKGS?|PACKAGES?|UNITS?|ITEMS?|PCS)\b", line, re.I)
        wt_m = re.search(r"\b(\d+(?:[\.,]\d+)?)\s*KGS?\b", line, re.I)
        cbm_m = re.search(r"\b(\d+(?:[\.,]\d+)?)\s*CBM\b", line, re.I)

        containers.append(
            ContainerRecord(
                container_no=cno,
                raw_text=line.strip(),
                size_type=size_type,
                seal_no=seal,
                packages=pkg_m.group(1) if pkg_m else None,
                gross_weight_kg=wt_m.group(1) if wt_m else None,
                measurement_cbm=cbm_m.group(1) if cbm_m else None,
                page_num=page_num,
            )
        )
    return containers


def extract_printed_totals(text: str) -> Tuple[Optional[str], Optional[str]]:
    total_pkgs = None
    total_weight = None

    pkg_patterns = [
        r"TOTAL\s+(?:NUMBER\s+OF\s+)?(?:PACKAGES?|PKGS?|ITEMS?|UNITS?)\s*[:\-]?\s*(\d+)",
        r"\b(\d+)\s+(?:PACKAGES?|PKGS?|PALLETS?|ROLLS?|BALES?)\b(?=\s*(?:SAID\s+TO|CONTAINING|TOTAL|$))",
    ]
    for pat in pkg_patterns:
        m = re.search(pat, text, re.I)
        if m:
            total_pkgs = m.group(1)
            break

    wt_patterns = [
        r"TOTAL\s*(?:GROSS\s*WEIGHT)?\s*[:\-]?\s*(\d+(?:[\.,]\d+)?)\s*KGS?",
        r"GROSS\s*WEIGHT\s*[:\-]?\s*(\d+(?:[\.,]\d+)?)\s*KGS?",
    ]
    for pat in wt_patterns:
        m = re.search(pat, text, re.I)
        if m:
            total_weight = m.group(1)
            break

    return total_pkgs, total_weight


# ---------------------------------------------------------------------------
# إضافات: حاويات من صفوف الكتل (تدعم الختم بعد "/" وفي الأسطر التالية)، وإجماليات أدق
# ---------------------------------------------------------------------------
_CONT_RE = re.compile(r"(?<![A-Z0-9])([A-Z0-9]{4}\s*\d{6}\s?-?\s?\d)(?![0-9])")
_DIGIT_TO_LETTER = {"0": "O", "1": "I", "5": "S", "8": "B", "2": "Z", "6": "G", "4": "A"}


def _fix_container_prefix(raw: str):
    """تصحيح بادئة الحاوية التي قرأها OCR أرقاماً (O0CU -> OOCU). يعيد (الرقم المصحح، هل صُحح) أو None."""
    c = re.sub(r"[^A-Z0-9]", "", raw)
    if len(c) != 11:
        return None
    pre, rest = c[:4], c[4:]
    letters = sum(ch.isalpha() for ch in pre)
    if letters < 2:
        return None
    fixed = "".join(ch if ch.isalpha() else _DIGIT_TO_LETTER.get(ch, "?") for ch in pre)
    if "?" in fixed:
        return None
    return fixed + rest, fixed != pre
_CONT_SIZE_RE = re.compile(r"\b(20GP|40GP|40HC|40HQ|40H0|40H|20DC|40DC|20ST|40ST)\b", re.I)
_SEAL_RE = re.compile(r"SEAL\s*(?:NO\.?)?\s*[:#\-]?\s*([A-Z]?\d{4,}[A-Z0-9]*)", re.I)
_SLASH_SEAL_RE = re.compile(r"^\W*[A-Z]{4}\s*\d{6,7}\s?-?\d?\s*/\s*([A-Z0-9]{4,})\b")
_TARE_RE = re.compile(r"TARE\s*[:\-]?\s*([\d.,]+)", re.I)
_PKG_RE = re.compile(r"\b(\d+)\s*(?:PKGS?|PACKAGES?|UNITS?|ITEMS?|PCS|CTNS?)\b", re.I)
_WT_RE = re.compile(r"(\d[\d.,]*)\s*[- ]?\s*KGS?\b", re.I)
_CBM_RE = re.compile(r"(\d[\d.,]*)\s*(?:CBM|M3)\b", re.I)


def _fmt_num(text: Optional[str]) -> Optional[str]:
    v = parse_number(text or "")
    if v is None:
        return None
    return f"{v:.3f}".rstrip("0").rstrip(".")


def parse_containers_from_blocks(blocks: List[TextBlock], page_num: int) -> List[ContainerRecord]:
    """
    حاويات الصفحة من صفوف الكتل المدمجة. يلتقط الرقم، الحجم، الختم (بعد SEAL أو بعد "/" أو في
    الأسطر التالية)، الطرود، الوزن، التير، ويفحص ISO 6346.
    """
    rows = blocks_to_rows(blocks)
    out: List[ContainerRecord] = []
    seen = set()
    for i, row in enumerate(rows):
        txt = row["text"]
        up = txt.upper()
        m = _CONT_RE.search(up)
        if not m:
            continue
        fx = _fix_container_prefix(m.group(1))
        if not fx:
            continue
        cno, prefix_fixed = fx
        if cno in seen:
            continue
        # بادئة مصححة بلا خانة تحقق صحيحة غالباً ليست حاوية (مثل رقم عشوائي)
        if prefix_fixed and iso6346_valid(cno) is not True:
            continue
        before = up[: m.start()]
        if before and re.search(r"[A-Z0-9]$", before):
            continue
        seen.add(cno)
        size_m = _CONT_SIZE_RE.search(up)
        seal_m = (_SEAL_RE.search(up) or re.match(r"^\s*/\s*(?:20|40|45)[A-Z]{0,2}\s*/\s*([A-Z0-9]{5,})", up[m.end():])
                  or _SLASH_SEAL_RE.search(up) or re.match(r"^\s*/\s*([A-Z0-9]{5,})\b", up[m.end():]))
        pkg_m = _PKG_RE.search(up)
        wt_m = _WT_RE.search(up)
        if not wt_m:
            up_wo = up.replace(m.group(0), " ")
            wt_m = re.search(r"(?<![\d.,])(\d{1,3}(?:[.,]\d{3})+(?:[.,]\d{1,3})?)(?![\d])", up_wo)
        cbm_m = _CBM_RE.search(up)
        tare_m = _TARE_RE.search(up)
        for nxt in rows[i + 1 : i + 4]:
            nu = nxt["text"].upper()
            if _CONT_RE.search(nu):
                break
            if not seal_m:
                seal_m = _SEAL_RE.search(nu)
            if not tare_m:
                tare_m = _TARE_RE.search(nu)
        out.append(
            ContainerRecord(
                container_no=cno,
                raw_text=txt.strip(),
                size_type=(size_m.group(1).upper().replace("40H0", "40HC") if size_m else None),
                seal_no=(seal_m.group(1).upper() if seal_m else None),
                packages=pkg_m.group(1) if pkg_m else None,
                gross_weight_kg=_fmt_num(wt_m.group(1)) if wt_m else None,
                measurement_cbm=_fmt_num(cbm_m.group(1)) if cbm_m else None,
                page_num=page_num,
                tare_kg=_fmt_num(tare_m.group(1)) if tare_m else None,
                iso6346_valid=iso6346_valid(cno),
            )
        )
    return out


def extract_totals_from_text(text: str) -> Tuple[Optional[str], Optional[str]]:
    """إجمالي الطرود والوزن: يدعم "TOTAL : 23 PACKAGES" و "TOTAL NUMBER OF: 176 PACKAGES" و "TOTAL : 183.480,000 KGS"."""
    pk = re.search(r"TOTAL(?:\s+NUMBER\s+OF)?\s*[:\-]?\s*(\d+)\s*(?:PACKAGES?|PKGS?|PALLETS?|ITEMS?|UNITS?)", text, re.I)
    wt = re.search(r"(?:TOTAL|GW)\s*[:\-]?\s*(\d[\d.,]*)\s*[- ]?\s*KGS?\b", text, re.I)
    return (pk.group(1) if pk else None, _fmt_num(wt.group(1)) if wt else None)


def date_after_label_text(rows: List[dict], pattern: str, lookahead_rows: int = 1):
    """أول تاريخ يلي نصاً مثل 'SHIPPED ON BOARD' في نفس الصف أو الصف التالي. يعيد (نص، ISO)."""
    rx = re.compile(pattern, re.I)
    for i, row in enumerate(rows):
        m = rx.search(row["text"])
        if not m:
            continue
        found = find_date_in_text(row["text"][m.end():])
        if found:
            return found
        for nxt in rows[i + 1 : i + 1 + lookahead_rows]:
            found = find_date_in_text(nxt["text"])
            if found:
                return found
    return None
