import re
from ..models import DocumentData, ExtractionResult, ContainerRecord
from ..forms import blocks_to_rows
from ..lookups import parse_number, iso6346_valid, split_vessel_voyage
from .common import add_candidate, _fmt_num

LABELS = [
    ("release_ref", r"release\s+ref\s+no"),
    ("release_date", r"date\s*/\s*time"),
    ("to", r"to"),
    ("attention", r"attention"),
    ("vessel", r"vessel\s*/\s*voyage"),
    ("bl_number", r"bl\s+no"),
    ("port_of_loading", r"pol"),
    ("port_of_discharge", r"pod"),
    ("final_destination", r"final\s+destination"),
    ("shipper", r"shipper"),
    ("consignee", r"consignee"),
    ("notify_party", r"notify"),
    ("total_packages", r"qtty\s+of\s+items"),
    ("total_gross_weight_kg", r"total\s+weight"),
    ("declared_containers", r"qtty\s+of\s+containers"),
    ("freight", r"freight"),
    ("payable_at", r"payable\s+at"),
]
_LABEL_RE = [(k, re.compile(r"^\s*(?:%s)\s*:\s*(.*)$" % rx, re.I)) for k, rx in LABELS]
CONT_RE = re.compile(r"\b([A-Z]{4})\s?(\d{6})\s?[-–]?\s?(\d)\b\s*(?:/\s*(\d{2})\s*'?\s*([A-Z]{1,2})?)?")


def _parse_key_values(rows):
    """يمشي على الأسطر بالترتيب: سطر بعنوان 'X :' يبدأ حقلاً، وأي سطر بلا عنوان يلحق بالحقل الحالي."""
    fields, order, cur = {}, [], None
    for r in rows:
        txt = r["text"].strip()
        hit = next(((k, m.group(1)) for k, rx in _LABEL_RE for m in [rx.match(txt)] if m), None)
        if hit:
            cur = hit[0]
            fields.setdefault(cur, [])
            if hit[1].strip():
                fields[cur].append(hit[1].strip())
            order.append(cur)
        elif cur and not re.match(r"^(sayfa|page)\b", txt, re.I):
            fields[cur].append(txt)
    return fields


_BARE = [(k, re.compile(r"^\s*(?:%s)\s*:?\s*$" % rx, re.I)) for k, rx in LABELS]


def _parse_by_columns(blocks):
    """
    الأسلم: عمود العناوين (x يسار) وعمود القيم (x يمين). القيمة قد تبدأ أعلى من العنوان بقليل (محاذاة مختلفة)،
    لذا يُنسب كل سطر قيمة إلى آخر عنوان لا يزيد y عنوانه عن y السطر بأكثر من 0.008.
    """
    labs = []
    for b in blocks:
        t = b.text.strip().rstrip(":").strip()
        for k, rx in _BARE:
            if b.nx0 < 0.25 and rx.match(t):
                labs.append((b.center_y, k)); break
    if len(labs) < 4:
        return None
    labs.sort()
    vals = [b for b in blocks if b.nx0 >= 0.17 and b.text.strip() not in (":", "")]
    fields = {k: [] for _, k in labs}
    for r in blocks_to_rows(vals):
        owner = None
        for cy, k in labs:
            if cy <= r["y"] + 0.008:
                owner = k
        if owner:
            fields[owner].append(r["text"].strip())
    return {k: v for k, v in fields.items()}


def extract_pattern_8_akkon_release(doc: DocumentData) -> ExtractionResult:
    """
    النمط 8: AKKON "RELEASE INSTRUCTION" (أمر إفراج وليس بوليصة شحن).
    مفاتيح وقيم؛ الحاويات في صندوق أسفل الصفحة بالشكل SELU418260-3 / 40'HC (خانة التحقق بعد شرطة).
    """
    res = ExtractionResult(
        file_name=doc.file_name, pattern_id="PATTERN_8_AKKON_RELEASE",
        pattern_name="النمط 8: AKKON RELEASE INSTRUCTION (أمر إفراج، مفتاح : قيمة)",
        pattern_confidence=0.95, shipping_line="AKKON LINES", doc_type="release_instruction",
    )
    for page in doc.pages:
        for source, blocks in [("native", page.native_blocks), ("ocr", page.ocr_blocks)]:
            if not blocks:
                continue
            rows = blocks_to_rows(blocks)
            f = _parse_by_columns(blocks) or _parse_key_values(rows)
            flat = " ".join(r["text"] for r in rows)
            if page.page_num == 1:
                def put(name, val, raw=None):
                    if val:
                        add_candidate(res.raw_fields, name, val, raw or val, source, 1)
                g = lambda k: " | ".join(f.get(k, []))
                put("bl_number", (f.get("bl_number") or [None])[0])
                if f.get("vessel"):
                    raw_v = re.sub(r"^MV\s+|^M/V\s+", "", f["vessel"][0], flags=re.I)
                    mv = re.match(r"^(.+?)\s+([A-Z]{1,4}\d{2,5}[A-Z]?)$", raw_v)
                    v, voy = (mv.group(1), mv.group(2)) if mv else split_vessel_voyage(raw_v)
                    put("vessel", v, f["vessel"][0]); put("voyage", voy, f["vessel"][0])
                put("port_of_loading", (f.get("port_of_loading") or [None])[0])
                put("port_of_discharge", (f.get("port_of_discharge") or [None])[0])
                put("final_destination", (f.get("final_destination") or [None])[0])
                put("shipper", g("shipper")); put("consignee", g("consignee"))
                notify = g("notify_party")
                if re.search(r"same\s+as\s+consignee", notify, re.I):
                    notify = g("consignee")
                put("notify_party", notify)
                if f.get("total_packages"):
                    m = re.search(r"\d+", f["total_packages"][0]); put("total_packages", m.group(0) if m else None)
                if f.get("total_gross_weight_kg"):
                    n = parse_number(f["total_gross_weight_kg"][0])
                    put("total_gross_weight_kg", _fmt_num(str(n)) if n else None, f["total_gross_weight_kg"][0])
                if f.get("declared_containers"):
                    m = re.search(r"\d+", f["declared_containers"][0])
                    if m:
                        res.declared_containers = int(m.group(0))
                res.normalized["release_date"] = (f.get("release_date") or [None])[0]
                res.normalized["release_ref"] = (f.get("release_ref") or [None])[0]
                res.normalized["to"] = (f.get("to") or [None])[0]
                res.normalized["freight"] = (f.get("freight") or [None])[0]
                res.normalized["payable_at"] = (f.get("payable_at") or [None])[0]
            for m in CONT_RE.finditer(flat):
                no = m.group(1) + m.group(2) + m.group(3)
                if any(c.container_no == no for c in res.containers):
                    continue
                size = (m.group(4) + (m.group(5) or "")) if m.group(4) else None
                res.containers.append(ContainerRecord(
                    container_no=no, raw_text=m.group(0).strip(), size_type=size,
                    page_num=page.page_num, iso6346_valid=iso6346_valid(no)))
    return res
