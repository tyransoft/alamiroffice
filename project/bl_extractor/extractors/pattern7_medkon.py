import re
from ..models import DocumentData, ExtractionResult, ContainerRecord
from ..vehicle_parser import extract_vehicles_from_blocks, vehicle_area_bounds, trailing_vehicle_name
from ..forms import blocks_to_rows, collect_labels, find_label, cell_lines, party_text, label_key
from ..lookups import parse_number, iso6346_valid
from .common import add_candidate, join_blocks_text, _fmt_num
from .boxes import extract_header_fields, add_shipment_date

CONT_RE = re.compile(r"\b([A-Z]{4}\d{7})\b")
SIZE_RE = re.compile(r"\b(20|40|45)\s*'?\s*(HC|H|GP|DC|RF|OT|FR)?\b")
BIG_NUM_RE = re.compile(r"\d{1,3}(?:[.,]\d{3})+(?:[.,]\d+)?|\d+[.,]\d{3}")


def _clean_vals(rows_text):
    return [parse_number(x) for x in rows_text]


def parse_medkon_containers(blocks, page_num):
    """
    جدول Medkon: PIECES | CONTAINER NO SIZE/TYPE | SEAL NO | TARE | IMDG | UN | Dem. Free time | CARGO GROSS WEIGHT.
    الوزن الإجمالي هو آخر رقم في الصف (عمود CARGO GROSS) وليس التير، والتير أول رقم بعد الختم.
    """
    out = []
    for row in blocks_to_rows(blocks):
        txt = row["text"]
        m = CONT_RE.search(txt)
        if not m:
            continue
        no = m.group(1)
        if not iso6346_valid(no) and no[3] not in "UJZ":
            continue  # ليس رقم حاوية (مثل رقم الحجز MBKG2621355)
        before, after = txt[:m.start()], txt[m.end():]
        pk = re.search(r"(\d+)\s*(?:PACKAGES?|PKGS?|PCS|PIECES|UNITS?)\b", before, re.I)
        sz = SIZE_RE.search(after)
        size = (sz.group(1) + (sz.group(2) or "")) if sz else None
        rest = after[sz.end():] if sz else after
        nums = BIG_NUM_RE.findall(rest)
        gross = tare = None
        if nums:
            gross = parse_number(nums[-1])
            if len(nums) >= 2:
                tare = parse_number(nums[0])
        # الختم: الرمز الأبجدي-رقمي بين المقاس والتير
        head = rest.split(nums[0])[0] if nums else rest
        seal = next((t for t in re.findall(r"[A-Z0-9][A-Z0-9\-/]{3,}", head.upper())
                     if re.search(r"\d", t) and t != no), None)
        out.append(ContainerRecord(
            container_no=no, raw_text=txt, size_type=size, seal_no=seal,
            packages=pk.group(1) if pk else None,
            gross_weight_kg=_fmt_num(str(gross)) if gross else None,
            tare_kg=_fmt_num(str(tare)) if tare else None,
            page_num=page_num, iso6346_valid=iso6346_valid(no),
        ))
    return out


def _side_party_boxes(page, source):
    """
    عناوين SHIPPER/CONSIGNEE/NOTIFY مكتوبة عمودياً على يسار الصفحة في منتصف كل خانة.
    حدود الخانات = منتصف المسافة بين مراكز العناوين المتجاورة؛ والقيمة كل أسطر x∈[0.08,0.60] داخل الحدود.
    """
    blocks = page.native_blocks if source == "native" else page.ocr_blocks
    side = []
    for b in blocks:
        k = label_key(b.text)
        if k in ("shipper", "consignee", "notify") and b.nx1 < 0.08 and (b.ny1 - b.ny0) > 2 * (b.nx1 - b.nx0):
            side.append((b.center_y, k, b))
    side.sort(key=lambda t: t[0])
    if len(side) < 2:
        return {}
    # أسفل آخر خانة: أول عنوان أفقي تحتها (LOCAL VESSEL / OCEAN VESSEL ...)
    below = [b.ny0 for b in blocks if label_key(b.text) in ("local_vessel", "vessel", "pre_carriage", "place_receipt")
             and b.ny0 > side[-1][0]]
    bottom = min(below) if below else side[-1][0] + 0.06
    top = min(b.ny0 for _, _, b in side) - 0.04
    # الحد بين خانتين = أكبر فجوة رأسية بين أسطر النص الواقعة بين مركزي عنوانيهما (وإلا المنتصف)
    cuts = []
    for i in range(len(side) - 1):
        a, b2 = side[i][0], side[i + 1][0]
        ys = sorted(x.center_y for x in blocks if a <= x.center_y <= b2 and 0.08 <= x.nx0 <= 0.60
                    and not label_key(x.text))
        ys = sorted(set(round(y, 3) for y in ys))
        best, cut = 0.0, (a + b2) / 2
        for y_a, y_b in zip(ys, ys[1:]):
            if y_b - y_a > best:
                best, cut = y_b - y_a, (y_a + y_b) / 2
        cuts.append(cut)
    out = {}
    for i, (cy, k, b) in enumerate(side):
        y0 = top if i == 0 else cuts[i - 1]
        y1 = bottom if i == len(side) - 1 else cuts[i]
        out[k] = (y0, y1)
    return out


def _side_parties(res, page, source):
    boxes = _side_party_boxes(page, source)
    blocks = page.native_blocks if source == "native" else page.ocr_blocks
    names = {"shipper": "shipper", "consignee": "consignee", "notify": "notify_party"}
    for k, (y0, y1) in boxes.items():
        sel = [b for b in blocks if y0 <= b.center_y < y1 and 0.08 <= b.nx0 <= 0.60 and not label_key(b.text)]
        lines = [r["text"].strip() for r in blocks_to_rows(sel) if r["text"].strip()]
        if lines:
            value, raw = party_text(lines)
            add_candidate(res.raw_fields, names[k], value, raw, source, page.page_num)
    return bool(boxes)


def _strip_brand(res):
    """شعار الشركة في وسط الصفحة قد يقع داخل حدود خانة المرسل؛ نحذفه من الأطراف."""
    for name in ("shipper", "consignee", "notify_party"):
        for c in res.raw_fields.get(name, []):
            c.value = re.sub(r"\s*\|?\s*MED\s?KON(?:\s+LINES)?\s*\|?", " | ", c.value or "", flags=re.I).strip(" |")


def extract_pattern_7_medkon(doc: DocumentData) -> ExtractionResult:
    """
    النمط 7: MEDKON LINES. الخانات من عناوينها، الإجماليات من سطر
    'Full,Total:1140 Packages 791,240.000 KGS/GROSS' و'30 * 40'' و'Total No.of Container/Packages:30'.
    السيارات (إن وُجدت) بالمحلل المشترك وتُربط بالحاوية السابقة لها.
    """
    res = ExtractionResult(
        file_name=doc.file_name,
        pattern_id="PATTERN_7_MEDKON",
        pattern_name="النمط 7: نموذج MEDKON LINES (جدول حاويات بأعمدة PIECES/TARE/CARGO GROSS)",
        pattern_confidence=0.9,
        shipping_line="MEDKON LINES",
    )
    active_container = None
    carry_name = None
    declared_pages = None
    declared_containers = None

    for page in doc.pages:
        for source_name, blocks in [("native", page.native_blocks), ("ocr", page.ocr_blocks)]:
            if not blocks:
                continue
            full_text = join_blocks_text(blocks)
            flat = re.sub(r"\s+", " ", full_text)

            m = re.search(r"\bPage\s*(\d+)\s*of\s*(\d+)\b", flat, re.I)
            if m:
                declared_pages = max(declared_pages or 0, int(m.group(2)))

            if page.page_num == 1:
                bl = re.search(r"B/?L\s*No\.?\s*[:\-]?\s*([A-Z]{3,}[A-Z0-9]*\d{4,})", flat, re.I) \
                    or re.search(r"\b(MED[A-Z]*\d{5,})\b", flat)
                if bl:
                    add_candidate(res.raw_fields, "bl_number", bl.group(1).upper(), bl.group(0), source_name, 1)
                side_ok = _side_parties(res, page, source_name)
                extract_header_fields(
                    res, page, sources=(source_name,), y_limit=0.52,
                    fields=["vessel", "voyage", "port_of_loading", "port_of_discharge"]
                    + ([] if side_ok else ["shipper", "consignee", "notify_party"]),
                )
                add_shipment_date(res, page, sources=(source_name,))

                t = re.search(r"Total\s*:?\s*(\d+)\s*(?:Packages?|Pkgs|Units?)\s+([\d.,]+)\s*KGS", flat, re.I)
                if t:
                    add_candidate(res.raw_fields, "total_packages", t.group(1), t.group(0), source_name, 1)
                    add_candidate(res.raw_fields, "total_gross_weight_kg", _fmt_num(str(parse_number(t.group(2)))),
                                  t.group(0), source_name, 1)
                tc = re.search(r"Total\s*No\.?\s*of\s*Container\w*\s*/?\s*Packages?\s*:?\s*(\d+)", flat, re.I) \
                    or re.search(r"\b(\d+)\s*\*\s*(?:20|40|45)\b", flat)
                if tc:
                    declared_containers = int(tc.group(1))

            for hs in re.findall(r"HS\s*CODE\s*[:\-]?\s*([0-9\.]+)", full_text, re.I):
                if hs not in res.hs_codes:
                    res.hs_codes.append(hs)

            gm = re.search(r"\b(CONSTRUCTION\s+MATERIALS?|USED\s+CARS?|[A-Z ]{6,40}MATERIALS?)\b", full_text.upper())
            if gm:
                add_candidate(res.raw_fields, "goods_description", gm.group(1).title(), gm.group(0), source_name, page.page_num)

            for c in parse_medkon_containers(blocks, page.page_num):
                if not any(e.container_no == c.container_no for e in res.containers):
                    res.containers.append(c)

        preferred = page.get_preferred_blocks()
        y_start, y_end = vehicle_area_bounds(
            preferred, page.page_num,
            default_start=0.55 if page.page_num == 1 else 0.12,
            default_end=0.78 if page.page_num == 1 else 0.95,
        )
        veh, active_container = extract_vehicles_from_blocks(
            preferred, page_num=page.page_num, initial_container=active_container,
            y_min=y_start, y_max=y_end, carry_name=carry_name,
        )
        carry_name = trailing_vehicle_name(preferred, veh, y_start, y_end)
        for v in veh:
            if not any(e.vin == v.vin for e in res.vehicles):
                res.vehicles.append(v)

    # الصفحات المستلمة أقل من المكتوبة (Page 1 of 2): الإجماليات تخص كل الصفحات
    _strip_brand(res)
    res.declared_pages = declared_pages
    res.received_pages = len(doc.pages)
    res.declared_containers = declared_containers
    return res
