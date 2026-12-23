import re
from ..models import DocumentData, ExtractionResult
from ..forms import blocks_to_rows
from .common import (
    join_blocks_text, add_candidate, parse_containers_from_blocks, extract_totals_from_text,
)
from .boxes import extract_header_fields, add_shipment_date


def extract_pattern_5_akkon(doc: DocumentData) -> ExtractionResult:
    """
    مستخرج النمط 5: AKKON مع مرفق تفصيلي للحاويات (bill12, bill13).
    الخانات تُستخرج من حدود العناوين (Shipper / Consignee / Notify address / Ocean Vessel / Voyage / Port of ...).
    """
    res = ExtractionResult(
        file_name=doc.file_name,
        pattern_id="PATTERN_5_AKKON_ATTACHED_SPEC",
        pattern_name="النمط 5: نموذج AKKON مع مرفق تفصيلي للحاويات",
        pattern_confidence=0.95,
        shipping_line="AKKON LINES",
    )
    for page in doc.pages:
        for source in ("native", "ocr"):
            blocks = page.native_blocks if source == "native" else page.ocr_blocks
            if not blocks:
                continue
            full_text = join_blocks_text(blocks)

            bl_m = re.search(r"B/L\s*No\s*[:\-]?\s*([A-Z0-9]{8,})", full_text, re.I) or re.search(r"\b(AKK[A-Z]{2,4}\d{6,10})\b", full_text)
            if bl_m:
                add_candidate(res.raw_fields, "bl_number", bl_m.group(1).upper(), bl_m.group(0), source, page.page_num)

            if page.page_num == 1:
                extract_header_fields(res, page, sources=(source,))
                add_shipment_date(res, page, sources=(source,))
                rows = blocks_to_rows(blocks)
                for row in rows:
                    if re.search(r"SAID\s+TO\s+CONTAIN", row["text"], re.I):
                        add_candidate(res.raw_fields, "goods_description", row["text"], row["text"], source, 1)
                        break
                t_pk, t_wt = extract_totals_from_text(full_text)
                m_it = re.search(r"(\d+)\s+ITEMS", full_text, re.I)
                if m_it:
                    add_candidate(res.raw_fields, "total_packages", m_it.group(1), m_it.group(0), source, 1)
                m_w = re.search(r"(\d[\d.,]*)\s*KGS", full_text, re.I)
                if m_w:
                    from .common import _fmt_num
                    add_candidate(res.raw_fields, "total_gross_weight_kg", _fmt_num(m_w.group(1)), m_w.group(0), source, 1)

            for c in parse_containers_from_blocks(blocks, page.page_num):
                if not any(e.container_no == c.container_no for e in res.containers):
                    res.containers.append(c)

            for hs in re.findall(r"HS\s*CODE\s*[:\-]?\s*([0-9\.]+)", full_text, re.I):
                if hs not in res.hs_codes:
                    res.hs_codes.append(hs)
            dm = re.search(r"(CONSTRUCTION\s+MATERIALS?)", full_text, re.I)
            if dm:
                add_candidate(res.raw_fields, "goods_description", dm.group(1).strip(), dm.group(0), source, page.page_num)
    return res
