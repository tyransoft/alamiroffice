import re
from typing import Dict, List, Tuple
from .models import DocumentData, PatternClassification


PATTERN_DEFINITIONS: Dict[str, str] = {
    "PATTERN_1_SIDRA_GENERAL": "النمط 1: نموذج SIDRA القياسي (بضائع وحاويات دون سيارات)",
    "PATTERN_2_EVERGREEN_VEHICLES": "النمط 2: نموذج EVERGREEN المرقم (سيارات مضمّنة أو مرفقة)",
    "PATTERN_3_COSCO_2PAGE_OCR": "النمط 3: نموذج COSCO المرقم لصفحتين (قائمة سيارات أولية + ملاحق/شروط)",
    "PATTERN_4_COSCO_MULTI_VEHICLES": "النمط 4: بوليصة COSCO متعددة الصفحات مزدحمة بالسيارات (قائمة طويلة + شروط)",
    "PATTERN_5_AKKON_ATTACHED_SPEC": "النمط 5: نموذج AKKON مع مرفق تفصيلي للحاويات",
    "PATTERN_6_ARKAS_DENSE_TERMS": "النمط 6: نموذج ARKAS (صفحة بيانات كثيفة + صفحة شروط)",
    "PATTERN_8_AKKON_RELEASE": "النمط 8: AKKON RELEASE INSTRUCTION (أمر إفراج وليس بوليصة)",
    "PATTERN_7_MEDKON": "النمط 7: نموذج MEDKON LINES (جدول حاويات PIECES/TARE/CARGO GROSS)",
}


def classify_bill_pattern(doc: DocumentData) -> PatternClassification:
    """
    دالة تصنيف البوليصة تلقائياً (الخطوة 2) اعتماداً على:
    - خصائص التخطيط وعدد الصفحات وتوفر النص الأصلي مقابل OCR.
    - العلامات النصية والهيكلية وتوزيع الخانات المرقمة والملاحق.
    """
    if not doc.pages:
        return PatternClassification(
            file_name=doc.file_name,
            pattern_id="UNKNOWN",
            pattern_name="غير معروف (ملف فارغ)",
            confidence=0.0,
            matched_signals=["لا توجد صفحات في المستند"],
        )

    p1 = doc.pages[0]
    p1_combined = (p1.native_text + "\n" + p1.ocr_text).upper()
    all_combined = "\n".join(
        (p.native_text + "\n" + p.ocr_text).upper() for p in doc.pages
    )

    page_count = doc.page_count
    p1_native_alnum = len("".join(c for c in p1.native_text if c.isalnum()))
    has_p1_native = p1_native_alnum >= 60

    has_vehicles = bool(
        re.search(r"\b(USED\s+CARS?|870323|CHASSIS\s+NO|VIN)\b", all_combined)
        or re.search(r"\b[A-HJ-NPR-Z0-9]{17}\b", all_combined)
    )
    has_attachment_page = any(
        "ATTACHMENT" in (p.native_text + "\n" + p.ocr_text).upper()
        for p in doc.pages[1:]
    )

    scores: Dict[str, float] = {pid: 0.0 for pid in PATTERN_DEFINITIONS}
    signals: Dict[str, List[str]] = {pid: [] for pid in PATTERN_DEFINITIONS}

    # --- تقييم النمط 1: SIDRA القياسي ---
    if re.search(r"\bSIDRA\s+LINE", p1_combined) or "SDR26" in p1_combined:
        scores["PATTERN_1_SIDRA_GENERAL"] += 0.50
        signals["PATTERN_1_SIDRA_GENERAL"].append("وجود علامة SIDRA LINE / SDR26 في الصفحة 1")
    if "AALI ALMOTAWASET" in p1_combined or "BURHAN DIZMAN" in p1_combined:
        scores["PATTERN_1_SIDRA_GENERAL"] += 0.20
        signals["PATTERN_1_SIDRA_GENERAL"].append("تطابق تخطيط الوكيل/السفينة لـ SIDRA")
    if not has_vehicles and ("40HC" in all_combined or "SAID TO CONTAIN" in p1_combined):
        scores["PATTERN_1_SIDRA_GENERAL"] += 0.20
        signals["PATTERN_1_SIDRA_GENERAL"].append("بضائع عامة/مواد بناء بحاويات 40HC دون سيارات")
    if has_p1_native:
        scores["PATTERN_1_SIDRA_GENERAL"] += 0.08
        signals["PATTERN_1_SIDRA_GENERAL"].append("توفر نص أصلي Native في الصفحة 1")

    # --- تقييم النمط 2: EVERGREEN المرقم ---
    if re.search(r"\bEVERGREEN\b", p1_combined) or "EGLV" in p1_combined:
        scores["PATTERN_2_EVERGREEN_VEHICLES"] += 0.45
        signals["PATTERN_2_EVERGREEN_VEHICLES"].append("وجود علامة EVERGREEN / EGLV")
    if re.search(r"FORM\s+NO\.\s*DOC-I-00[56]", p1_combined):
        scores["PATTERN_2_EVERGREEN_VEHICLES"] += 0.25
        signals["PATTERN_2_EVERGREEN_VEHICLES"].append("وجود رقم نموذج EVERGREEN (DOC-I-005/006)")
    numbered_eg_boxes = sum(
        1
        for pat in [
            r"\(2\)\s*SHIPPER",
            r"\(3\)\s*CONSIGNEE",
            r"\(14\)\s*OCEAN\s+VESSEL",
            r"\(20\)\s*DESCRIPTION\s+OF\s+GOODS",
            r"\(25\)\s*B/L\s+NO",
        ]
        if re.search(pat, p1_combined)
    )
    if numbered_eg_boxes >= 3:
        scores["PATTERN_2_EVERGREEN_VEHICLES"] += 0.20
        signals["PATTERN_2_EVERGREEN_VEHICLES"].append(
            f"وجود {numbered_eg_boxes} خانات مرقمة بالأقواس (2)..(25)"
        )
    if has_vehicles or has_attachment_page:
        scores["PATTERN_2_EVERGREEN_VEHICLES"] += 0.08
        signals["PATTERN_2_EVERGREEN_VEHICLES"].append("بنية سيارات مستعملة أو مرفق ATTACHMENT")

    # --- تقييم النمط 3 والنمط 4: COSCO ---
    is_cosco = bool(
        re.search(r"\bCOSCO\s+SHIPPING", p1_combined)
        or re.search(r"\bCOSU\d{7,10}\b", all_combined)
    )
    numbered_cosco_boxes = sum(
        1
        for pat in [
            r"\b1\.\s*SHIPPER",
            r"\b2\.\s*CONSIGNEE",
            r"\b3\.\s*NOTIFY\s+PARTY",
            r"\b6\.\s*OCEAN\s+VESSEL",
            r"\b7\.\s*PORT\s+OF\s+LOADING",
            r"\b8\.\s*PORT\s+OF\s+DISCHARGE",
        ]
        if re.search(pat, p1_combined)
    )
    has_attached_list_pages = any(
        re.search(r"PAGE:\s*[2-9]\s*OF\s*[3-9]", (p.native_text + "\n" + p.ocr_text).upper())
        for p in doc.pages[1:]
    )

    if is_cosco or numbered_cosco_boxes >= 3:
        # النمط 3: COSCO صفحتان يعتمد على OCR
        if page_count <= 3 and not has_attached_list_pages:
            scores["PATTERN_3_COSCO_2PAGE_OCR"] += 0.50
            signals["PATTERN_3_COSCO_2PAGE_OCR"].append("نموذج COSCO المرقم (1. Shipper .. 8. Port)")
            if not has_p1_native:
                scores["PATTERN_3_COSCO_2PAGE_OCR"] += 0.25
                signals["PATTERN_3_COSCO_2PAGE_OCR"].append("غياب النص الأصلي في الصفحة 1 والاعتماد على OCR")
            if page_count == 2:
                scores["PATTERN_3_COSCO_2PAGE_OCR"] += 0.15
                signals["PATTERN_3_COSCO_2PAGE_OCR"].append("مكون من صفحتين (PAGE 2 OF 2)")
            if has_vehicles:
                scores["PATTERN_3_COSCO_2PAGE_OCR"] += 0.06
                signals["PATTERN_3_COSCO_2PAGE_OCR"].append("قائمة سيارات أولية في الصفحة الأولى")

        # النمط 4: COSCO متعدد الصفحات مزدحم بالسيارات
        if page_count >= 4 or has_attached_list_pages:
            scores["PATTERN_4_COSCO_MULTI_VEHICLES"] += 0.50
            signals["PATTERN_4_COSCO_MULTI_VEHICLES"].append(
                f"بوليصة COSCO متعددة الصفحات ({page_count} صفحات)"
            )
            if has_attached_list_pages:
                scores["PATTERN_4_COSCO_MULTI_VEHICLES"] += 0.25
                signals["PATTERN_4_COSCO_MULTI_VEHICLES"].append(
                    "ترويسة ملاحق متكررة (PAGE: X OF 7) لقوائم السيارات"
                )
            if "TERMS AND CONDITIONS" in all_combined:
                scores["PATTERN_4_COSCO_MULTI_VEHICLES"] += 0.12
                signals["PATTERN_4_COSCO_MULTI_VEHICLES"].append("وجود صفحة شروط وأحكام قانونية")
            if has_vehicles:
                scores["PATTERN_4_COSCO_MULTI_VEHICLES"] += 0.10
                signals["PATTERN_4_COSCO_MULTI_VEHICLES"].append("كثافة عالية من السيارات المستعملة")

    # --- تقييم النمط 5: AKKON مع مرفق حاويات ---
    if re.search(r"\bAKKON\s+LINES?\b", p1_combined):
        scores["PATTERN_5_AKKON_ATTACHED_SPEC"] += 0.55
        signals["PATTERN_5_AKKON_ATTACHED_SPEC"].append("وجود علامة AKKON LINES")
    if "SPECIFICATION ATTACHED" in p1_combined:
        scores["PATTERN_5_AKKON_ATTACHED_SPEC"] += 0.25
        signals["PATTERN_5_AKKON_ATTACHED_SPEC"].append("عبارة SPECIFICATION ATTACHED للإحالة للمرفق")
    if page_count >= 2 and not has_vehicles:
        scores["PATTERN_5_AKKON_ATTACHED_SPEC"] += 0.15
        signals["PATTERN_5_AKKON_ATTACHED_SPEC"].append("صفحة ثانية مخصصة لتفاصيل الحاويات دون سيارات")

    # --- تقييم النمط 6: ARKAS ---
    if re.search(r"\bARKAS\b", p1_combined) or "ARKU" in all_combined:
        scores["PATTERN_6_ARKAS_DENSE_TERMS"] += 0.55
        signals["PATTERN_6_ARKAS_DENSE_TERMS"].append("وجود علامة ARKAS / حاوية ARKU")
    if "NON-NEGOTIABLE SEA WAYBILL" in p1_combined and "DEMURRAGE" in p1_combined:
        scores["PATTERN_6_ARKAS_DENSE_TERMS"] += 0.20
        signals["PATTERN_6_ARKAS_DENSE_TERMS"].append("تخطيط NON-NEGOTIABLE SEA WAYBILL مع فقرات تأخير كثيفة")
    if not has_p1_native and page_count == 2:
        scores["PATTERN_6_ARKAS_DENSE_TERMS"] += 0.18
        signals["PATTERN_6_ARKAS_DENSE_TERMS"].append("صفحتان بـ OCR (بيانات كثيفة + صفحة شروط)")

    # --- تقييم النمط 7: MEDKON ---
    if re.search(r"\bMEDKON\b|MED[ «]?KON", p1_combined) or re.search(r"\bMEDALI?BEN\d", p1_combined):
        scores["PATTERN_7_MEDKON"] += 0.55
        signals["PATTERN_7_MEDKON"].append("وجود علامة MEDKON / MEDKON LINES")
    if "BILL OF LADING FOR COMBINED TRANSPORT OR PORT TO PORT SHIPMENT" in re.sub(r"\s+", " ", p1_combined):
        scores["PATTERN_7_MEDKON"] += 0.20
        signals["PATTERN_7_MEDKON"].append("عنوان BILL OF LADING FOR COMBINED TRANSPORT OR PORT TO PORT SHIPMENT")
    if re.search(r"CARGO\s+GROSS", p1_combined) and re.search(r"\bTARE\b", p1_combined):
        scores["PATTERN_7_MEDKON"] += 0.15
        signals["PATTERN_7_MEDKON"].append("أعمدة TARE / CARGO GROSS WEIGHT")
    if scores["PATTERN_7_MEDKON"] >= 0.55:
        # SIDRA تُعطي نقاط "بضائع عامة" لأي بوليصة 40HC؛ لا تنافس علامة Medkon الصريحة
        scores["PATTERN_1_SIDRA_GENERAL"] = min(scores["PATTERN_1_SIDRA_GENERAL"], 0.3)

    # --- تقييم النمط 8: AKKON RELEASE INSTRUCTION (وثيقة مختلفة عن بوليصة AKKON) ---
    if re.search(r"RELEASE\s+INSTRUCTION", p1_combined):
        scores["PATTERN_8_AKKON_RELEASE"] += 0.60
        signals["PATTERN_8_AKKON_RELEASE"].append("عنوان RELEASE INSTRUCTION")
        if re.search(r"\bAKKON\b|AKKIZT", p1_combined):
            scores["PATTERN_8_AKKON_RELEASE"] += 0.30
            signals["PATTERN_8_AKKON_RELEASE"].append("AKKON / AKKIZT")
        if re.search(r"QTTY\s+OF\s+CONTAINERS|RELEASE\s+REF\s+NO", p1_combined):
            scores["PATTERN_8_AKKON_RELEASE"] += 0.08

    best_pattern_id = max(scores, key=lambda k: scores[k])
    best_score = round(min(scores[best_pattern_id], 0.99), 4)

    return PatternClassification(
        file_name=doc.file_name,
        pattern_id=best_pattern_id,
        pattern_name=PATTERN_DEFINITIONS[best_pattern_id],
        confidence=best_score,
        matched_signals=signals[best_pattern_id],
        scores_breakdown={k: round(v, 4) for k, v in scores.items()},
    )
