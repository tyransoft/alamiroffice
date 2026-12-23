import re
from ..models import DocumentData, ExtractionResult
from ..forms import blocks_to_rows, collect_labels, find_label
from .common import (
    blocks_in_region, join_blocks_text, add_candidate, parse_containers_from_blocks,
    extract_totals_from_text,
)
from .boxes import extract_header_fields, add_shipment_date

_SKIP_LEFT = re.compile(r"^(DRAFT|SHIPPER|CONSIGNEE|NOTIFY\s+PARTY|SEAWAYBILL|SIDRA\s+LINE|\d+\s*/\s*\d+|/|BILL\s+OF\s+LADING.*)$", re.I)


def _split_parties(blocks, y_end):
    """
    نموذج SIDRA بلا عناوين للأطراف: الصناديق الثلاثة (Shipper / Consignee / Notify) في العمود الأيسر
    تُفصل بفجوات رأسية أكبر من فجوة أسطر الصندوق الواحد. نقسم بالفجوات لا بالكلمات المفتاحية.
    """
    left = [b for b in blocks if b.nx0 < 0.45 and b.center_x < 0.45 and 0.03 <= b.center_y <= y_end and b.text.strip()
            and not _SKIP_LEFT.match(b.text.strip())]
    rows = blocks_to_rows(left, tol=0.0045)
    boxes, cur, prev_bottom = [], [], None
    for row in rows:
        top = min(b.ny0 for b in row["blocks"])
        bottom = max(b.ny1 for b in row["blocks"])
        if prev_bottom is not None and top - prev_bottom > 0.011:
            boxes.append(cur)
            cur = []
        cur.append(row["text"])
        prev_bottom = bottom
    if cur:
        boxes.append(cur)
    # صناديق من سطر "/" أو رمز مفرد تُهمل
    boxes = [b for b in boxes if sum(len(re.sub(r"[^A-Za-z0-9]", "", t)) for t in b) >= 4]
    return boxes


def _sidra_goods(cargo_blocks):
    """وصف البضاعة في SIDRA: الأسطر التي تلي سطر TOTAL NUMBER OF حتى HS CODE/FCL/SHIPPED."""
    col = [b for b in cargo_blocks if 0.26 <= b.nx0 <= 0.74]
    rows = blocks_to_rows(col)
    start = next((i for i, r in enumerate(rows) if re.search(r"^TOTAL\s+NUMBER\s+OF", r["text"], re.I)), None)
    if start is None:
        return None
    out = []
    for r in rows[start + 1:start + 6]:
        t = r["text"].strip()
        if re.search(r"HS\s*CODE|^FCL|SHIPPED\s+ON|FREIGHT|SHIPPERS?\s+LOAD|^TOTAL", t, re.I):
            break
        out.append(t)
    return " ".join(out) or None


def extract_pattern_1_sidra(doc: DocumentData) -> ExtractionResult:
    """
    النمط 1: SIDRA (bill1, bill9, bill10, bill11, bill21).
    - الأطراف: تقسيم العمود الأيسر بالفجوات الرأسية.
    - السفينة/الرحلة/الموانئ: حدود الخانات من عناوين OCR (عناوين النموذج صور) مع قيم النص الأصلي.
    """
    res = ExtractionResult(
        file_name=doc.file_name,
        pattern_id="PATTERN_1_SIDRA_GENERAL",
        pattern_name="النمط 1: نموذج SIDRA القياسي (بضائع وحاويات دون سيارات)",
        pattern_confidence=0.95,
        shipping_line="SIDRA LINES",
    )

    for page in doc.pages:
        p_up = (page.native_text + "\n" + page.ocr_text).upper()
        if "TERMS AND CONDITIONS" in p_up and "SDR26" not in p_up:
            continue
        labels = collect_labels(page)

        for source in ("native", "ocr"):
            blocks = page.native_blocks if source == "native" else page.ocr_blocks
            if not blocks:
                continue
            full_text = join_blocks_text(blocks)

            top_right = join_blocks_text(blocks_in_region(blocks, (0.45, 1.0), (0.0, 0.25)))
            bl_m = re.search(r"\b(SDR\d+[A-Z0-9]+)\b", top_right or full_text)
            if bl_m:
                add_candidate(res.raw_fields, "bl_number", bl_m.group(1), bl_m.group(0), source, page.page_num)

            if page.page_num == 1:
                # حد نهاية صندوق الأطراف: أول عنوان من صف السفينة (LOCAL VESSEL / OCEAN VESSEL / PLACE OF ACCEPTANCE)
                stop = find_label(labels, ("local_vessel", "place_accept", "vessel"), y_range=(0.2, 0.6))
                y_end = (stop[0].ny0 - 0.004) if stop else 0.33
                boxes = _split_parties(blocks, y_end)
                if len(boxes) >= 2:
                    for fname, box in (("shipper", boxes[0]), ("consignee", boxes[1]),
                                       ("notify_party", [ln for b in boxes[2:] for ln in b])):
                        if box:
                            add_candidate(res.raw_fields, fname, " | ".join(box), "\n".join(box), source, 1)

                extract_header_fields(res, page, sources=(source,), fields=("vessel", "voyage", "port_of_loading", "port_of_discharge"))
                add_shipment_date(res, page, sources=(source,))

                # "FINAL PORT : BINGAZI(BENGHAZI)" -> الوجهة النهائية
                fm = re.search(r"FINAL\s+PORT\s*:\s*([A-Z ()\-]+)", full_text, re.I)
                if fm:
                    add_candidate(res.raw_fields, "final_destination", fm.group(1).strip(), fm.group(0), source, 1)

            cargo = [b for b in blocks if b.center_y >= 0.40]
            for c in parse_containers_from_blocks(cargo, page.page_num):
                if not any(e.container_no == c.container_no for e in res.containers):
                    res.containers.append(c)

            cargo_text = join_blocks_text(cargo)
            for hs in re.findall(r"HS\s*CODE\s*[:\-]?\s*([0-9\.]+)", cargo_text or full_text, re.I):
                if hs not in res.hs_codes:
                    res.hs_codes.append(hs)

            goods = _sidra_goods(cargo)
            if goods:
                add_candidate(res.raw_fields, "goods_description", goods, goods, source, page.page_num)
            desc_m = None if goods else re.search(
                r"(?:SAID\s+TO\s+CONTAIN|PACKAGES?\s+CONTAINING)\s*:?\s*\n+([^\n]+(?:\n[^\n]+){0,3})",
                cargo_text or full_text, re.I,
            )
            if desc_m:
                add_candidate(res.raw_fields, "goods_description", desc_m.group(1).replace("\n", " "), desc_m.group(0), source, page.page_num)
            t_pk, t_wt = extract_totals_from_text(cargo_text or full_text)
            if t_pk:
                add_candidate(res.raw_fields, "total_packages", t_pk, t_pk, source, page.page_num)
            if t_wt:
                add_candidate(res.raw_fields, "total_gross_weight_kg", t_wt, t_wt, source, page.page_num)
    return res
