"""
استخراج حقول رأس البوليصة (الأطراف، السفينة، الموانئ، التاريخ) بالاعتماد على حدود الخانات من العناوين.
مشترك بين الأنماط 1 و3 و4 و5 و6.
"""
import re
from typing import List, Optional, Tuple

from ..models import DocumentData, PageData, ExtractionResult
from ..forms import (
    collect_labels, find_label, cell_lines, party_text, port_value,
    vessel_voyage_from_lines, blocks_to_rows, label_key,
)
from ..lookups import split_vessel_voyage, find_date_in_text
from .common import add_candidate, date_after_label_text

PARTY_FIELDS = [("shipper", "shipper", 0.17), ("consignee", "consignee", 0.17), ("notify_party", "notify", 0.13)]
PORT_FIELDS = [("port_of_loading", "pol", 0.05), ("port_of_discharge", "pod", 0.05), ("final_destination", "place_delivery", 0.05)]


def extract_header_fields(
    res: ExtractionResult,
    page: PageData,
    sources=("native", "ocr"),
    y_limit: float = 0.62,
    fields=None,
) -> None:
    """يملأ res.raw_fields لكل مصدر (native/ocr) اعتماداً على خانات العناوين."""
    labels = collect_labels(page)
    wanted = set(fields) if fields else None

    for source in sources:
        blocks = page.native_blocks if source == "native" else page.ocr_blocks
        if not blocks:
            continue

        for fname, key, max_dy in PARTY_FIELDS:
            if wanted and fname not in wanted:
                continue
            lab = find_label(labels, key, y_range=(0.0, y_limit))
            if not lab:
                continue
            lines, bbox = cell_lines(page, source, lab[0], labels, max_dy=max_dy, max_dx=0.50)
            # نص خانة مجاورة التحم بسطر الطرف في OCR (مثل مرجع التصدير في COSCO)
            lines = [re.sub(r"\s*\bC[S5][O0]\s*/\s*A\w+\s+NUMBER\s*\d+", "", ln).strip() for ln in lines]
            lines = [ln for ln in lines if ln]
            value, raw = party_text(lines)
            add_candidate(res.raw_fields, fname, value, raw, source, page.page_num, bbox)

        for fname, key, max_dy in PORT_FIELDS:
            if wanted and fname not in wanted:
                continue
            lab = find_label(labels, key, y_range=(0.0, y_limit))
            if not lab:
                continue
            lines, bbox = cell_lines(page, source, lab[0], labels, max_dy=max_dy, max_dx=0.32)
            value, _match = port_value(lines)
            add_candidate(res.raw_fields, fname, value, "\n".join(lines), source, page.page_num, bbox)

        if not wanted or "vessel" in wanted:
            lab = find_label(labels, "vessel", y_range=(0.0, y_limit))
            if lab:
                lines, bbox = cell_lines(page, source, lab[0], labels, max_dy=0.05, max_dx=0.32)
                voy_lab = find_label(labels, "voyage", y_range=(0.0, y_limit))
                if voy_lab and abs(voy_lab[0].ny0 - lab[0].ny0) < 0.01:
                    # خانتان منفصلتان: السفينة والرحلة (مثل ARKAS)
                    vessel = next((ln for ln in lines if re.search(r"[A-Za-z]{3}", ln)), None)
                    v_lines, vb = cell_lines(page, source, voy_lab[0], labels, max_dy=0.05, max_dx=0.30)
                    voyage = next((ln for ln in v_lines if re.search(r"\d", ln)), None)
                    if vessel and not voyage:
                        # الخانتان متجاورتان لكن القيمة كتبت "سفينة / رحلة" في الأولى (SIDRA)
                        v2, r2 = split_vessel_voyage(vessel)
                        if r2:
                            vessel, voyage = v2, r2
                    add_candidate(res.raw_fields, "vessel", vessel, "\n".join(lines), source, page.page_num, bbox)
                    add_candidate(res.raw_fields, "voyage", voyage, "\n".join(v_lines), source, page.page_num, vb)
                else:
                    vessel, voyage = vessel_voyage_from_lines(lines)
                    add_candidate(res.raw_fields, "vessel", vessel, "\n".join(lines), source, page.page_num, bbox)
                    add_candidate(res.raw_fields, "voyage", voyage, "\n".join(lines), source, page.page_num, bbox)


def add_shipment_date(res: ExtractionResult, page: PageData, sources=("native", "ocr")) -> None:
    """
    تاريخ الشحن: أولاً "Date Laden on Board / Shipped on Board"، وإلا تاريخ الإصدار
    ("Date of Issue" أو الخانة "Place and date of issue"). تُسجَّل القيمة كما طُبعت؛ والتحويل لـ ISO في validator.
    """
    labels = collect_labels(page)
    for source in sources:
        blocks = page.native_blocks if source == "native" else page.ocr_blocks
        if not blocks:
            continue
        rows = blocks_to_rows(blocks)
        found = None
        # Evergreen: خانة "(33) Laden on Board" وقيمتها تحتها
        for lb, lk in labels:
            if lk == "date_hdr" and re.search(r"laden\s+on\s+board|shipped\s+on\s+board", lb.text, re.I):
                lines, _ = cell_lines(page, source, lb, labels, max_dy=0.05, max_dx=0.30)
                for ln in lines:
                    found = find_date_in_text(ln)
                    if found:
                        break
                if found:
                    break
        found = found or date_after_label_text(rows, r"(?:(?:date\s+)?laden\s+on\s+board|shipped\s+on\s+board)\s*[:\-]?", 1)
        if not found:
            found = date_after_label_text(rows, r"date\s+of\s+issue\s*[:\-]?", 1)
        if not found:
            lab = find_label(labels, "date_hdr", y_range=(0.55, 1.0))
            if lab and re.search(r"date\s+of\s+issue|place\s+and\s+date", lab[0].text, re.I):
                lines, _ = cell_lines(page, source, lab[0], labels, max_dy=0.06)
                for ln in lines:
                    found = find_date_in_text(ln)
                    if found:
                        break
        if found:
            add_candidate(res.raw_fields, "shipment_date", found[0], found[0], source, page.page_num)
