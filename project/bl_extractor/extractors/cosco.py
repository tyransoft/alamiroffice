"""
مستخرج COSCO المشترك. النمطان 3 (صفحتان) و4 (متعدد الصفحات) نفس النموذج المرقم (1..11):
الفرق الوحيد عدد صفحات ملاحق قائمة السيارات، وهذا يعالجه حساب حدود منطقة السيارات من
عناوين الجدول لا من أرقام ثابتة.
"""
import re
from ..models import DocumentData, ExtractionResult
from ..vehicle_parser import extract_vehicles_from_blocks, vehicle_area_bounds, trailing_vehicle_name
from ..forms import blocks_to_rows
from ..lookups import parse_number
from .common import (
    blocks_in_region, join_blocks_text, add_candidate, parse_containers_from_blocks,
)
from .boxes import extract_header_fields, add_shipment_date

BL_RE = re.compile(r"(?<![A-Z0-9])(COSU\s?\d{9,12})(?!\d)")


def extract_cosco(doc: DocumentData, pattern_id: str, pattern_name: str, confidence: float) -> ExtractionResult:
    res = ExtractionResult(
        file_name=doc.file_name,
        pattern_id=pattern_id,
        pattern_name=pattern_name,
        pattern_confidence=confidence,
        shipping_line="COSCO SHIPPING",
    )
    active_container = None
    carry_name = None

    for page in doc.pages:
        p_up = (page.native_text + "\n" + page.ocr_text).upper()
        # صفحة الشروط القانونية الأخيرة
        if "TERMS AND CONDITIONS" in p_up and "PAGE:" not in p_up and page.page_num > 1 and "USED CAR" not in p_up:
            if not re.search(r"\b[A-Z]{4}\s*\d{6,7}\b", p_up):
                continue

        for source in ("native", "ocr"):
            blocks = page.native_blocks if source == "native" else page.ocr_blocks
            if not blocks:
                continue
            full_text = join_blocks_text(blocks)

            # رقم البوليصة: الربع العلوي الأيمن أولاً ثم أي مكان
            top_right = join_blocks_text(blocks_in_region(blocks, (0.45, 1.0), (0.0, 0.2)))
            m = BL_RE.search(top_right.upper()) or BL_RE.search(full_text.upper())
            if m:
                add_candidate(res.raw_fields, "bl_number", re.sub(r"\s+", "", m.group(1)), m.group(0), source, page.page_num)

            rows = blocks_to_rows(blocks)

            if page.page_num == 1:
                for row in rows:
                    up = row["text"].upper()
                    gm = re.search(r"(\d+\s+(?:UNITS?\s+OF\s+)?USED\s+CARS?)", up)
                    if gm:
                        add_candidate(res.raw_fields, "goods_description", gm.group(1), row["text"], source, 1)
                        wm = re.search(r"(\d[\d.,]*)\s*KGS?\b", up)
                        if wm and parse_number(wm.group(1)):
                            add_candidate(res.raw_fields, "total_gross_weight_kg",
                                          f"{parse_number(wm.group(1)):.3f}".rstrip("0").rstrip("."), wm.group(0), source, 1)
                        break
                extract_header_fields(res, page, sources=(source,))
                add_shipment_date(res, page, sources=(source,))

            for hs in re.findall(r"HS\s*CODE\s*[:\-]?\s*([0-9\.]+)", full_text, re.I):
                if hs not in res.hs_codes:
                    res.hs_codes.append(hs)

            for c in parse_containers_from_blocks(blocks, page.page_num):
                if not any(e.container_no == c.container_no for e in res.containers):
                    res.containers.append(c)

        preferred = page.get_preferred_blocks()
        y_start, y_end = vehicle_area_bounds(
            preferred, page.page_num,
            default_start=0.45 if page.page_num == 1 else 0.12,
            default_end=0.85 if page.page_num == 1 else 0.94,
        )
        p_vehicles, active_container = extract_vehicles_from_blocks(
            preferred, page_num=page.page_num, initial_container=active_container,
            y_min=y_start, y_max=y_end, carry_name=carry_name,
        )
        carry_name = trailing_vehicle_name(preferred, p_vehicles, y_start, y_end)
        for v in p_vehicles:
            if not any(e.vin == v.vin for e in res.vehicles):
                res.vehicles.append(v)

    # حاوية وحيدة في كل البوليصة: كل المركبات بلا حاوية تتبعها (الحاوية تُذكر أحياناً في صفحة لاحقة)
    if len(res.containers) == 1:
        only = res.containers[0].container_no
        for v in res.vehicles:
            if not v.container_no:
                v.container_no = only
    return res
