import re
from ..models import DocumentData, ExtractionResult
from ..vehicle_parser import extract_vehicles_from_blocks, vehicle_area_bounds, trailing_vehicle_name
from ..forms import blocks_to_rows
from ..lookups import parse_number
from .common import (
    blocks_in_region, join_blocks_text, add_candidate, parse_containers_from_blocks, _fmt_num,
)
from .boxes import extract_header_fields, add_shipment_date


def _totals_from_page1(blocks):
    """
    إجماليات النموذج: الوزن والقياس تحت (21)/Gross Weight في العمود الأيمن (x>=0.70)،
    وعدد الطرود في سطر "38 UNITS" ضمن عمود الوصف بعد SHIPPER'S LOAD & COUNT.
    """
    right = blocks_in_region(blocks, (0.70, 1.0), (0.43, 0.50))
    rtxt = join_blocks_text(right)
    wt = re.search(r"(\d[\d.,]*)\s*KGS?\b", rtxt, re.I)
    cbm = re.search(r"(\d[\d.,]*)\s*CBM\b", rtxt, re.I)
    pk = None
    desc = [b for b in blocks if 0.30 <= b.nx0 <= 0.70 and 0.55 <= b.center_y <= 0.74]
    for row in blocks_to_rows(desc):
        m = re.match(r"^\s*(\d+)\s+(?:UNITS?|PACKAGES?|PKGS?)\s*$", row["text"], re.I)
        if m:
            pk = m.group(1)
    return (_fmt_num(wt.group(1)) if wt else None, wt.group(0) if wt else None,
            _fmt_num(cbm.group(1)) if cbm else None, pk)


def extract_pattern_2_evergreen(doc: DocumentData) -> ExtractionResult:
    """
    النمط 2: EVERGREEN المرقم (bill6, bill7, bill14..bill20).
    الخانات من عناوين (2)..(33) بحدودها، وتاريخ الشحن من (33) Laden on Board،
    والإجماليات من خانة الوصف/الوزن، والسيارات من صفحات ATTACHMENT مع ربطها بالحاويات.
    """
    res = ExtractionResult(
        file_name=doc.file_name,
        pattern_id="PATTERN_2_EVERGREEN_VEHICLES",
        pattern_name="النمط 2: نموذج EVERGREEN المرقم (سيارات مضمّنة أو مرفقة)",
        pattern_confidence=0.96,
        shipping_line="EVERGREEN",
    )

    active_container = None
    carry_name = None

    for page in doc.pages:
        for source_name, blocks in [("native", page.native_blocks), ("ocr", page.ocr_blocks)]:
            if not blocks:
                continue
            full_text = join_blocks_text(blocks)

            bl_m = re.search(r"\b(EGLV\s*\d{9,15}|0406\d{8,12})\b", full_text)
            if bl_m:
                val = re.sub(r"\s+", "", bl_m.group(1))
                if not val.startswith("EGLV"):
                    val = "EGLV" + val
                add_candidate(res.raw_fields, "bl_number", val, bl_m.group(0), source_name, page.page_num)

            if page.page_num == 1:
                extract_header_fields(res, page, sources=(source_name,), y_limit=0.45)
                add_shipment_date(res, page, sources=(source_name,))
                wt, wt_raw, cbm, pk = _totals_from_page1(blocks)
                if wt:
                    add_candidate(res.raw_fields, "total_gross_weight_kg", wt, wt_raw, source_name, 1)
                if pk:
                    add_candidate(res.raw_fields, "total_packages", pk, pk, source_name, 1)

            for hs in re.findall(r"HS\s*CODE\s*[:\-]?\s*([0-9\.]+)", full_text, re.I):
                if hs not in res.hs_codes:
                    res.hs_codes.append(hs)

            if "USED CAR" in full_text.upper():
                add_candidate(res.raw_fields, "goods_description", "USED CARS", "USED CARS", source_name, page.page_num)

            for c in parse_containers_from_blocks(blocks, page.page_num):
                if not any(e.container_no == c.container_no for e in res.containers):
                    res.containers.append(c)

        preferred_blocks = page.get_preferred_blocks()
        y_start, y_end = vehicle_area_bounds(
            preferred_blocks, page.page_num,
            default_start=0.45 if page.page_num == 1 else 0.12,
            default_end=0.85 if page.page_num == 1 else 0.95,
        )
        page_vehicles, active_container = extract_vehicles_from_blocks(
            preferred_blocks, page_num=page.page_num, initial_container=active_container,
            y_min=y_start, y_max=y_end, carry_name=carry_name,
        )
        carry_name = trailing_vehicle_name(preferred_blocks, page_vehicles, y_start, y_end)
        for v in page_vehicles:
            if not any(e.vin == v.vin for e in res.vehicles):
                res.vehicles.append(v)

    # لا إجمالي مطبوع: نجمع من الحاويات
    if "total_packages" not in res.raw_fields:
        pk_sum = sum(int(c.packages) for c in res.containers if c.packages and c.packages.isdigit())
        if pk_sum:
            add_candidate(res.raw_fields, "total_packages", str(pk_sum), "sum_of_containers", "native", 1)
    if "total_gross_weight_kg" not in res.raw_fields:
        wt_sum = sum(float(c.gross_weight_kg) for c in res.containers if c.gross_weight_kg)
        if wt_sum:
            add_candidate(res.raw_fields, "total_gross_weight_kg", _fmt_num(str(wt_sum)), "sum_of_containers", "native", 1)
    return res
