import re
import difflib
from typing import Dict, List, Any

from .models import ExtractionResult, FieldCandidate
from .forms import is_label_like
from .lookups import match_port, parse_date

MANDATORY_FIELDS = [
    "bl_number", "shipment_date", "shipper", "consignee",
    "vessel", "voyage", "port_of_loading", "port_of_discharge",
]
PORT_FIELDS = {"port_of_loading", "port_of_discharge", "final_destination"}
PARTY_FIELDS = {"shipper", "consignee", "notify_party"}
TEXT_DIFF_FIELDS = PARTY_FIELDS | {"goods_description"}
IDENTIFIER_FIELDS = {"bl_number", "shipment_date", "vessel", "voyage"} | PORT_FIELDS


def _alnum(val: str) -> str:
    return re.sub(r"[^A-Z0-9]", "", (val or "").upper())


def _tokens(val: str) -> set:
    return {t for t in re.findall(r"[A-Z0-9]{3,}", (val or "").upper())}


def _noise_ratio(val: str) -> float:
    toks = re.findall(r"\S+", val or "")
    if not toks:
        return 1.0
    short = sum(1 for t in toks if len(re.sub(r"[^A-Za-z0-9]", "", t)) <= 1)
    return short / len(toks)


def _score(field: str, c: FieldCandidate) -> float:
    """جودة المرشح: لا نفضّل native آلياً؛ القيمة الصالحة من OCR تغلب قيمة native التي هي عنوان/قمامة."""
    v = c.value
    score = 1.0 if c.source == "native" else 0.8
    if is_label_like(v):
        score -= 3.0
    if len(_alnum(v)) < 3:
        score -= 1.5
    if field in PORT_FIELDS:
        score += 0.8 if match_port(v) else 0.0
        if re.search(r"\b(tel\d?|fax|contract|e-?mail|place\s+of)\b", v, re.I):
            score -= 1.5
    elif field == "shipment_date":
        score += 1.0 if parse_date(v) else -2.0
    elif field == "voyage":
        score += 0.4 if re.search(r"\d", v) else -0.6
    elif field == "vessel":
        score -= 0.5 if re.search(r"\d{4,}", v) else 0.0
    elif field == "goods_description":
        score -= 1.5 * _noise_ratio(v)
        score -= max(0.0, (len(v) - 100) / 150.0)
    elif field in PARTY_FIELDS:
        score -= 1.5 * _noise_ratio(v)
        score += min(len(v) / 400.0, 0.3)
    return score


def _differs(field: str, a: str, b: str) -> str:
    """'same' | 'minor' | 'conflict' | 'info' (الأطراف: فرق نصي لا يوقف المراجعة)."""
    if field == "shipment_date":
        da, db = parse_date(a), parse_date(b)
        if da and db:
            return "same" if da == db else "conflict"
        return "minor"
    if field in PORT_FIELDS:
        ma, mb = match_port(a), match_port(b)
        if ma and mb:
            return "same" if ma["canonical"] == mb["canonical"] else "conflict"
        if ma or mb:
            return "minor"  # طرف واحد فقط ميناء معروف: الآخر شوائب OCR وليس قيمة منافسة
    na, nb = _alnum(a), _alnum(b)
    if not na or not nb or na == nb:
        return "same"
    if field in TEXT_DIFF_FIELDS:
        ta, tb = _tokens(a), _tokens(b)
        if len(ta) < 3 or len(tb) < 3:
            return "same"
        sim = len(ta & tb) / max(1, min(len(ta), len(tb)))
        return "same" if sim >= 0.6 else "info"
    ratio = difflib.SequenceMatcher(None, na, nb).ratio()
    if field == "bl_number":
        return "conflict"
    return "minor" if ratio >= 0.9 else "conflict"


def finalize_and_validate(result: ExtractionResult) -> ExtractionResult:
    conflicts: Dict[str, List[Dict[str, str]]] = {}
    minor_diffs: Dict[str, Dict[str, str]] = {}
    party_diffs: Dict[str, Dict[str, str]] = {}
    missing_fields: List[str] = []

    for field_name, candidates in result.raw_fields.items():
        if not candidates:
            continue
        ranked = sorted(candidates, key=lambda c: -_score(field_name, c))
        chosen = ranked[0]
        setattr(result, field_name, chosen.value)

        native = [c for c in candidates if c.source == "native"]
        ocr = [c for c in candidates if c.source == "ocr"]
        if native and ocr:
            kind = _differs(field_name, native[0].value, ocr[0].value)
            entry = [
                {"source": "native", "value": native[0].value, "raw_value": native[0].raw_value},
                {"source": "ocr", "value": ocr[0].value, "raw_value": ocr[0].raw_value},
            ]
            if kind == "conflict":
                conflicts[field_name] = entry
            elif kind == "minor":
                minor_diffs[field_name] = {"native": native[0].value, "ocr": ocr[0].value}
            elif kind == "info":
                party_diffs[field_name] = {"native": native[0].value, "ocr": ocr[0].value}

    for mf in MANDATORY_FIELDS:
        if getattr(result, "doc_type", "") == "release_instruction" and mf == "shipment_date":
            continue  # أمر الإفراج لا يحمل تاريخ شحن
        val = getattr(result, mf, None)
        if not val or not str(val).strip():
            missing_fields.append(mf)

    # قيم موحدة: تاريخ ISO وأسماء الموانئ المعتمدة
    normalized: Dict[str, Any] = {}
    iso = parse_date(result.shipment_date or "")
    if iso:
        normalized["shipment_date_iso"] = iso
    for pf in PORT_FIELDS:
        pv = getattr(result, pf, None)
        m = match_port(pv) if pv else None
        if m:
            normalized[pf] = {"port": m["canonical"], "unlocode": m["unlocode"]}
    result.normalized = {**(result.normalized or {}), **normalized}  # يحفظ بيانات أمر الإفراج (release_date…)

    # الحاويات
    seen_c, duplicate_containers, bad_check_containers = set(), [], []
    for c in result.containers:
        if c.container_no in seen_c:
            duplicate_containers.append(c.container_no)
        seen_c.add(c.container_no)
        if c.iso6346_valid is False:
            bad_check_containers.append(c.container_no)

    # المركبات وفحص VIN
    seen_vins, duplicate_vins, unlinked_vins = set(), [], []
    structure_invalid, year_mismatch, brand_mismatch = [], [], []
    checksum_valid_count = year_ok = unknown_wmi = 0
    for v in result.vehicles:
        if v.vin in seen_vins:
            duplicate_vins.append(v.vin)
        seen_vins.add(v.vin)
        if v.vehicle_name == "UNLINKED_VEHICLE_NAME":
            unlinked_vins.append(v.vin)
        if not v.vin_structure_valid:
            structure_invalid.append({"vin": v.vin, "raw_vin": v.raw_vin_text, "page": v.page_num})
        if v.vin_year_matches is False:
            year_mismatch.append({"vin": v.vin, "stated_year": v.year, "vin_year": v.vin_year_code_year, "page": v.page_num})
        elif v.vin_year_matches:
            year_ok += 1
        if v.vin_brand_matches_name is False:
            brand_mismatch.append({"vin": v.vin, "vehicle_name": v.vehicle_name, "vin_brand": v.vin_brand, "page": v.page_num})
        if v.vin_valid_checksum:
            checksum_valid_count += 1
        if v.vin_brand is None:
            unknown_wmi += 1
    vin_checks = {
        "total": len(result.vehicles),
        "structure_invalid": structure_invalid,
        "year_code_mismatch": year_mismatch,
        "brand_mismatch": brand_mismatch,
        "year_code_confirmed_count": year_ok,
        "unknown_manufacturer_count": unknown_wmi,
        "iso3779_checksum_valid_count": checksum_valid_count,
        "note": "خانة التحقق ISO 3779 إلزامية في أمريكا الشمالية والصين فقط؛ السيارات الكورية/الأوروبية لا تلتزم بها، لذا فشلها لا يعني خطأ OCR ولا يدخل في قرار المراجعة.",
    }

    # العدد المعلن في الوصف
    declared_count = None
    if result.goods_description:
        m_cnt = re.search(r"\b(\d+)\s+(?:UNITS?\s+OF\s+)?USED\s+CARS?", result.goods_description, re.I)
        if m_cnt:
            declared_count = int(m_cnt.group(1))
    vehicle_count_mismatch = None
    if declared_count is not None and declared_count != len(result.vehicles):
        vehicle_count_mismatch = {"declared_in_description": declared_count, "extracted_count": len(result.vehicles)}

    # مطابقة المركبات بالحاويات حاوية بحاوية
    per_container: Dict[str, int] = {}
    for v in result.vehicles:
        per_container[v.container_no or "NONE"] = per_container.get(v.container_no or "NONE", 0) + 1
    container_issues: Dict[str, Any] = {}
    if result.vehicles and result.containers:
        empty = [c.container_no for c in result.containers if per_container.get(c.container_no, 0) == 0]
        if empty:
            container_issues["containers_without_vehicles"] = empty
        if per_container.get("NONE"):
            container_issues["vehicles_without_container"] = per_container["NONE"]
        mism = []
        for c in result.containers:
            if c.packages and c.packages.isdigit() and per_container.get(c.container_no, 0) != int(c.packages):
                mism.append({"container": c.container_no, "declared_units": int(c.packages), "extracted_vehicles": per_container.get(c.container_no, 0)})
        if mism:
            container_issues["declared_vs_extracted"] = mism

    # مطابقة الإجماليات المطبوعة مع مجموع الحاويات
    totals_check: Dict[str, Any] = {}
    try:
        pk_sum = sum(int(c.packages) for c in result.containers if c.packages and str(c.packages).isdigit())
        if result.total_packages and pk_sum and str(result.total_packages).isdigit() and int(result.total_packages) != pk_sum:
            totals_check["packages"] = {"printed_total": int(result.total_packages), "sum_of_containers": pk_sum}
        w_sum = sum(float(c.gross_weight_kg) for c in result.containers if c.gross_weight_kg)
        w_tot = float(str(result.total_gross_weight_kg).replace(",", "")) if result.total_gross_weight_kg else None
        if w_tot and w_sum and abs(w_tot - w_sum) / w_tot > 0.005:
            totals_check["gross_weight_kg"] = {"printed_total": w_tot, "sum_of_containers": round(w_sum, 3)}
    except (ValueError, TypeError):
        pass

    # بوليصة ناقصة الصفحات (Page 1 of 2 والمستلم صفحة): الإجماليات تخص الكل، فلا تُعتبر عدم مطابقة
    incomplete_document = bool(
        getattr(result, "declared_pages", None) and getattr(result, "received_pages", None)
        and result.received_pages < result.declared_pages
    )
    if incomplete_document:
        totals_check = {}
    if getattr(result, "declared_containers", None) and not incomplete_document \
            and len(result.containers) != result.declared_containers:
        totals_check["containers"] = {"declared": result.declared_containers, "extracted": len(result.containers)}

    needs_review = bool(
        incomplete_document or totals_check or
        missing_fields or conflicts or duplicate_containers or duplicate_vins or unlinked_vins
        or vehicle_count_mismatch or structure_invalid or year_mismatch or brand_mismatch
        or bad_check_containers or container_issues
    )
    calc_weight = round(sum(float(c.gross_weight_kg) for c in result.containers if c.gross_weight_kg), 3)
    result.validation = {
        "needs_human_review": needs_review,
        "missing_fields": missing_fields,
        "native_vs_ocr_conflicts": conflicts,
        "native_vs_ocr_minor_differences": minor_diffs,
        "party_text_differences": party_diffs,
        "duplicate_containers": duplicate_containers,
        "invalid_container_check_digit": bad_check_containers,
        "duplicate_vins": duplicate_vins,
        "unlinked_vins": unlinked_vins,
        "vin_checks": vin_checks,
        "vehicle_count_mismatch": vehicle_count_mismatch,
        "totals_check": totals_check,
        "incomplete_document": (
            {"declared_pages": result.declared_pages, "received_pages": result.received_pages,
             "declared_containers": result.declared_containers, "extracted_containers": len(result.containers)}
            if incomplete_document else None),
        "vehicles_per_container": per_container,
        "container_vehicle_issues": container_issues,
        "extracted_containers_count": len(result.containers),
        "extracted_vehicles_count": len(result.vehicles),
        "containers_gross_weight_sum_kg": calc_weight,
    }
    return result
