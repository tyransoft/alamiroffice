import re
from ..models import DocumentData, ExtractionResult
from ..forms import blocks_to_rows
from .common import (
    join_blocks_text, add_candidate, parse_containers_from_blocks, extract_totals_from_text, _fmt_num,
)
from .boxes import extract_header_fields, add_shipment_date


def _goods_after_said_to_contain(rows):
    """سطور وصف البضاعة بعد 'Said to Contain' وقبل TOTAL، بدون الطرود/HS/الوزن."""
    start = next((i for i, r in enumerate(rows) if re.search(r"SAID\s+TO\s+CONTAIN", r["text"], re.I)), None)
    if start is None:
        return None
    keep = []
    for r in rows[start + 1:start + 8]:
        t = r["text"].strip()
        if re.match(r"^TOTAL\b", t, re.I):
            break
        if re.match(r"^\d+\s+PACKAGES?\b", t, re.I) or re.match(r"^[\d\.\-\s=]+$", t) or re.search(r"^GW\b|^[-=]+", t, re.I):
            continue
        keep.append(re.sub(r"\s*GW\s*:.*$", "", t).strip())
    return " ".join(k for k in keep if k) or None


def extract_pattern_6_arkas(doc: DocumentData) -> ExtractionResult:
    """
    مستخرج النمط 6: ARKAS (bill5.pdf). عناوين الخانات صور (تظهر في OCR فقط) والقيم نص أصلي،
    لذلك تُبنى حدود الخانات من عناوين OCR وتؤخذ القيم من كل مصدر ضمن الحدود.
    """
    res = ExtractionResult(
        file_name=doc.file_name,
        pattern_id="PATTERN_6_ARKAS_DENSE_TERMS",
        pattern_name="النمط 6: نموذج ARKAS (صفحة بيانات كثيفة + صفحة شروط)",
        pattern_confidence=0.93,
        shipping_line="ARKAS LINE",
    )
    if not doc.pages:
        return res
    page1 = doc.pages[0]
    for source in ("native", "ocr"):
        blocks = page1.native_blocks if source == "native" else page1.ocr_blocks
        if not blocks:
            continue
        full_text = join_blocks_text(blocks)
        rows = blocks_to_rows(blocks)

        bl_m = re.search(r"\b(IST\d{7,12})\b", full_text)
        if bl_m:
            add_candidate(res.raw_fields, "bl_number", bl_m.group(1), bl_m.group(0), source, 1)

        extract_header_fields(res, page1, sources=(source,))
        add_shipment_date(res, page1, sources=(source,))

        for c in parse_containers_from_blocks(blocks, 1):
            if not any(e.container_no == c.container_no for e in res.containers):
                res.containers.append(c)

        for hs in re.findall(r"\b(\d{4}\.\d{2}\.\d{2}(?:\.\d{2}){0,2})\b", full_text):
            if hs not in res.hs_codes:
                res.hs_codes.append(hs)

        desc_blocks = [b for b in blocks if 0.28 <= b.nx0 <= 0.70 and b.ny0 >= 0.40]
        goods = _goods_after_said_to_contain(blocks_to_rows(desc_blocks))
        if goods:
            add_candidate(res.raw_fields, "goods_description", goods, goods, source, 1)
        t_pk, t_wt = extract_totals_from_text(full_text)
        if t_pk:
            add_candidate(res.raw_fields, "total_packages", t_pk, t_pk, source, 1)
        if t_wt:
            add_candidate(res.raw_fields, "total_gross_weight_kg", t_wt, t_wt, source, 1)
    return res
