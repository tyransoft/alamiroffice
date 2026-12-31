"""
أدوات مساعدة مشتركة: قاموس الموانئ، تحليل التواريخ، السفينة/الرحلة، الأوزان، ISO 6346، تقييم VIN.
لا تعتمد على أي نمط بعينه.
"""
import re
import difflib
from typing import Optional, Tuple, Dict, Any

# ---------------------------------------------------------------------------
# الموانئ: الاسم المعتمد -> (UN/LOCODE، صيغ الكتابة المعروفة)
# يُضاف هنا أي ميناء جديد تظهر به بوليصات. المطابقة تقريبية لتحمل أخطاء OCR.
# ---------------------------------------------------------------------------
PORTS: Dict[str, Tuple[str, Tuple[str, ...]]] = {
    "BENGHAZI": ("LYBEN", ("BENGHAZI", "BENGAZI", "BENGAZHI", "BINGAZI", "BENGHASI")),
    "MISRATA": ("LYMRA", ("MISRATA", "MISURATA", "MISRATAH")),
    "TRIPOLI": ("LYTIP", ("TRIPOLI",)),
    "KHOMS": ("LYKHO", ("KHOMS", "AL KHOMS", "ALKHOMS")),
    "TOBRUK": ("LYTOB", ("TOBRUK",)),
    "DERNA": ("LYDRX", ("DERNA", "DARNAH")),
    "INCHEON": ("KRINC", ("INCHEON", "INCHON", "INCHEON KOREA")),
    "BUSAN": ("KRPUS", ("BUSAN", "PUSAN")),
    "AMBARLI": ("TRAMB", ("AMBARLI", "AMBARLI MARPORT", "AMBARLI PORT")),
    "ISTANBUL": ("TRIST", ("ISTANBUL",)),
    "MERSIN": ("TRMER", ("MERSIN",)),
    "IZMIR": ("TRIZM", ("IZMIR",)),
    "DERINCE": ("TRDRC", ("DERINCE",)),
    "ALIAGA": ("TRALI", ("ALIAGA",)),
    "GEMLIK": ("TRGEM", ("GEMLIK",)),
    "KOCAELI": ("TRKOC", ("KOCAELI", "EVYAP", "EVYAP KOCAELI", "EVYAP PORT")),
    "SAFI": ("MASFI", ("SAFI", "SAFI INTERNATIONAL PORT")),
    "CASABLANCA": ("MACAS", ("CASABLANCA",)),
    "ALEXANDRIA": ("EGALY", ("ALEXANDRIA",)),
    "DAMIETTA": ("EGDAM", ("DAMIETTA",)),
    "PORT SAID": ("EGPSD", ("PORT SAID",)),
    "SHANGHAI": ("CNSHA", ("SHANGHAI",)),
    "NINGBO": ("CNNGB", ("NINGBO",)),
    "TIANJIN": ("CNTSN", ("TIANJIN", "XINGANG")),
    "QINGDAO": ("CNTAO", ("QINGDAO",)),
    "VALENCIA": ("ESVLC", ("VALENCIA",)),
    "BARCELONA": ("ESBCN", ("BARCELONA",)),
    "GENOA": ("ITGOA", ("GENOA",)),
    "MALTA": ("MTMAR", ("MARSAXLOKK", "MALTA FREEPORT")),
}

_PORT_ALIAS_INDEX = []
for _canon, (_code, _aliases) in PORTS.items():
    for _a in _aliases:
        _PORT_ALIAS_INDEX.append((_a, _canon, _code))
# الأطول أولاً حتى تغلب "SAFI INTERNATIONAL PORT" على "SAFI"
_PORT_ALIAS_INDEX.sort(key=lambda t: -len(t[0]))


def _norm_words(text: str):
    return re.sub(r"[^A-Z0-9 ]", " ", text.upper()).split()


def match_port(text: str) -> Optional[Dict[str, str]]:
    """مطابقة نص (سطر أو أكثر) مع قاموس الموانئ. تعيد الاسم المعتمد وUN/LOCODE والنص المطابق."""
    words = _norm_words(text or "")
    if not words:
        return None
    best = None  # (ratio, -pos, canon, code, matched)
    for alias, canon, code in _PORT_ALIAS_INDEX:
        a_words = alias.split()
        n = len(a_words)
        if len(words) < n:
            continue
        for i in range(len(words) - n + 1):
            window = " ".join(words[i:i + n])
            ratio = 1.0 if window == alias else difflib.SequenceMatcher(None, window, alias).ratio()
            # الأسماء القصيرة (<=5) نشترط التطابق التام كي لا نلتقط كلمات عشوائية
            if len(alias) <= 5 and ratio < 1.0:
                continue
            if ratio >= 0.84:
                cand = (ratio, -i, canon, code, window)
                if best is None or cand[:2] > best[:2]:
                    best = cand
        if best and best[0] == 1.0:
            break
    if not best:
        return None
    return {"canonical": best[2], "unlocode": best[3], "matched_text": best[4], "exact": best[0] == 1.0}


# ---------------------------------------------------------------------------
# التواريخ
# ---------------------------------------------------------------------------
_MONTHS = {m: i for i, m in enumerate(
    ["JAN", "FEB", "MAR", "APR", "MAY", "JUN", "JUL", "AUG", "SEP", "OCT", "NOV", "DEC"], start=1)}

DATE_FINDERS = [
    re.compile(r"\b(\d{1,2})\s*[\.\-/]\s*(\d{1,2})\s*[\.\-/]\s*(\d{4})\b"),                 # 03.11.2026 / 31/10/2026
    re.compile(r"\b(\d{1,2})[\s\-\.]*([A-Za-z]{3})[A-Za-z]*\.?[\s\-,]*(\d{4})\b"),          # 30 SEP 2026 / 1-Oct-2026
    re.compile(r"\b([A-Za-z]{3})[A-Za-z]*\.?\s*(\d{1,2})\s*,?\s*(\d{4})\b"),                # AUG.21,2026
    re.compile(r"\b(\d{4})[\-/](\d{2})[\-/](\d{2})\b"),                                      # 2026-10-31
]


def parse_date(text: str) -> Optional[str]:
    """تحويل أي صيغة تاريخ شائعة في البوالص إلى ISO (YYYY-MM-DD). تعيد None عند الفشل."""
    if not text:
        return None
    t = text.strip()
    m = DATE_FINDERS[0].search(t)
    if m:
        a, b, y = int(m.group(1)), int(m.group(2)), int(m.group(3))
        d, mo = (a, b) if b <= 12 else (b, a)  # الافتراض: اليوم أولاً
        return _iso(y, mo, d)
    m = DATE_FINDERS[1].search(t)
    if m and m.group(2).upper() in _MONTHS:
        return _iso(int(m.group(3)), _MONTHS[m.group(2).upper()], int(m.group(1)))
    m = DATE_FINDERS[2].search(t)
    if m and m.group(1).upper() in _MONTHS:
        return _iso(int(m.group(3)), _MONTHS[m.group(1).upper()], int(m.group(2)))
    m = DATE_FINDERS[3].search(t)
    if m:
        return _iso(int(m.group(1)), int(m.group(2)), int(m.group(3)))
    return None


def _iso(y: int, mo: int, d: int) -> Optional[str]:
    if not (1990 <= y <= 2100 and 1 <= mo <= 12 and 1 <= d <= 31):
        return None
    return f"{y:04d}-{mo:02d}-{d:02d}"


def find_date_in_text(text: str) -> Optional[Tuple[str, str]]:
    """أول تاريخ في النص: يعيد (النص الأصلي للتاريخ، ISO)."""
    best = None
    for rx in DATE_FINDERS:
        for m in rx.finditer(text or ""):
            iso = parse_date(m.group(0))
            if iso and (best is None or m.start() < best[2]):
                best = (m.group(0), iso, m.start())
    return (best[0], best[1]) if best else None


# ---------------------------------------------------------------------------
# السفينة والرحلة
# ---------------------------------------------------------------------------
def split_vessel_voyage(text: str) -> Tuple[Optional[str], Optional[str]]:
    """فصل "GUO REN HAI 003" أو "MV PARPALI / PAR1526S" أو "QUEEN NM 039" إلى (سفينة، رحلة)."""
    t = re.sub(r"\s+", " ", (text or "")).strip(" |*:-")
    if not t:
        return None, None
    m = re.match(r"^(?P<v>.+?)\s*/\s*(?P<r>[A-Z0-9][A-Z0-9\-]*(?:\s[A-Z0-9\-]+)?)$", t, re.I)
    if m:
        return m.group("v").strip(), m.group("r").strip()
    m = re.match(r"^(?P<v>[A-Z][A-Z .'\-]*?[A-Z])\s+(?P<r>(?:[A-Z]{1,2}\s?)?\d{2,4}[A-Z]?)$", t, re.I)
    if m:
        return m.group("v").strip(), m.group("r").strip()
    return t, None


# ---------------------------------------------------------------------------
# الأرقام والأوزان
# ---------------------------------------------------------------------------
def parse_number(text: str) -> Optional[float]:
    """يقرأ 23.130,000 و 10,010.000 و 7895.000 بصيغ أوروبية/أمريكية ويعيد رقماً."""
    t = re.sub(r"[^\d.,]", "", text or "")
    if not t:
        return None
    if "." in t and "," in t:
        if t.rfind(",") > t.rfind("."):
            t = t.replace(".", "").replace(",", ".")
        else:
            t = t.replace(",", "")
    elif "," in t:
        tail = t.split(",")[-1]
        t = t.replace(",", "") if len(tail) == 3 else t.replace(",", ".")
    elif t.count(".") > 1:
        t = t.replace(".", "")
    try:
        return float(t)
    except ValueError:
        return None


# ---------------------------------------------------------------------------
# حاويات ISO 6346
# ---------------------------------------------------------------------------
def iso6346_valid(container_no: str) -> Optional[bool]:
    """التحقق من خانة التحقق في رقم الحاوية (4 أحرف + 6 أرقام + خانة). None إن كان الشكل غير مكتمل."""
    c = re.sub(r"[^A-Z0-9]", "", (container_no or "").upper())
    if not re.fullmatch(r"[A-Z]{4}\d{7}", c):
        return None
    letters = "0123456789A?BCDEFGHIJK?LMNOPQRSTU?VWXYZ"  # 11، 22، 33 محذوفة
    total = 0
    for i, ch in enumerate(c[:10]):
        val = letters.index(ch) if ch.isalpha() else int(ch)
        total += val * (2 ** i)
    check = total % 11 % 10
    return check == int(c[10])


# ---------------------------------------------------------------------------
# VIN: الفحص حسب البنية والمصنّع وسنة الصنع بدل خانة التحقق الأمريكية
# ---------------------------------------------------------------------------
WMI_BRANDS = {
    "KMH": "HYUNDAI", "KMF": "HYUNDAI", "KMC": "HYUNDAI", "KMJ": "HYUNDAI", "KM8": "HYUNDAI",
    "KNA": "KIA", "KNB": "KIA", "KNC": "KIA", "KND": "KIA", "KNE": "KIA", "KNF": "KIA",
    "KNG": "KIA", "KNH": "KIA", "KNJ": "KIA", "KN1": "KIA", "KN3": "KIA", "KN4": "KIA",
    "KNM": "RENAULT SAMSUNG", "KPT": "SSANGYONG", "KPA": "SSANGYONG",
    "KLA": "DAEWOO", "KLY": "DAEWOO / CHEVROLET", "KL1": "CHEVROLET", "KL4": "CHEVROLET",
    "WDB": "MERCEDES-BENZ", "WDC": "MERCEDES-BENZ", "WDD": "MERCEDES-BENZ", "WDF": "MERCEDES-BENZ",
    "WBA": "BMW", "WBS": "BMW", "WVW": "VOLKSWAGEN", "WAU": "AUDI",
    "JTD": "TOYOTA", "JTN": "TOYOTA", "JN1": "NISSAN", "JHM": "HONDA",
}

# سنة الصنع من الخانة العاشرة (دورة 30 سنة). نفترض نطاق 1995-2029 لبوالص السيارات المستعملة.
_YEAR_CODE = {c: 2010 + i for i, c in enumerate("ABCDEFGHJKLMNPRSTVWXY")}
_YEAR_CODE.update({str(d): 2000 + d for d in range(1, 10)})
_YEAR_CODE_OLD = {c: 1980 + i for i, c in enumerate("ABCDEFGHJKLMNPRSTVWXY")}


def _checksum_ok(vin: str) -> bool:
    trans = {"A": 1, "B": 2, "C": 3, "D": 4, "E": 5, "F": 6, "G": 7, "H": 8, "J": 1, "K": 2, "L": 3,
             "M": 4, "N": 5, "P": 7, "R": 9, "S": 2, "T": 3, "U": 4, "V": 5, "W": 6, "X": 7, "Y": 8, "Z": 9}
    weights = [8, 7, 6, 5, 4, 3, 2, 10, 0, 9, 8, 7, 6, 5, 4, 3, 2]
    total = 0
    for i, ch in enumerate(vin):
        v = int(ch) if ch.isdigit() else trans.get(ch)
        if v is None:
            return False
        total += v * weights[i]
    r = total % 11
    return vin[8] == ("X" if r == 10 else str(r))


def assess_vin(vin: str, model_year: Optional[str] = None, vehicle_name: Optional[str] = None) -> Dict[str, Any]:
    """
    تقييم VIN بفحوص مناسبة للسيارات الكورية/الأوروبية:
    - structure_valid: 17 خانة بلا I/O/Q.
    - brand: المصنّع من WMI (None إن لم يكن معروفاً).
    - year_code_year / year_matches: تطابق رمز السنة (الخانة 10) مع سنة الصنع المكتوبة.
    - checksum_valid: خانة التحقق ISO 3779 (معلوماتية فقط: إلزامية في أمريكا الشمالية والصين وحدهما).
    """
    v = (vin or "").upper()
    structure = bool(re.fullmatch(r"[A-HJ-NPR-Z0-9]{17}", v))
    out: Dict[str, Any] = {
        "structure_valid": structure,
        "brand": WMI_BRANDS.get(v[:3]) if len(v) >= 3 else None,
        "checksum_valid": _checksum_ok(v) if structure else False,
        "year_code_year": None,
        "year_matches": None,
        "brand_matches_name": None,
    }
    if structure:
        yc = _YEAR_CODE.get(v[9])
        if v[9].isalpha() and yc and yc > 2027:
            yc = None
        out["year_code_year"] = yc
        if yc and model_year and str(model_year).isdigit():
            my = int(model_year)
            # سنة الصنع المكتوبة قد تكون سنة الطراز؛ نسمح بفارق سنة
            out["year_matches"] = abs(yc - my) <= 1
    if vehicle_name and out["brand"]:
        up = vehicle_name.upper()
        known = {"HYUNDAI": ("HYUNDAI", "GENESIS", "GRANDEUR", "SONATA", "AVANTE", "ACCENT", "ELANTRA", "SANTA", "TUCSON", "I30", "I40", "EQUUS", "VERNA", "PALISADE", "IONIQ"),
                 "KIA": ("KIA", "K3", "K5", "K7", "K8", "K9", "MORNING", "LOTZE", "SOUL", "SPORTAGE", "SORENTO", "FORTE", "CERATO", "OPIRUS", "RAY", "PRIDE")}
        keys = known.get(out["brand"])
        if keys:
            hit = any(k in up for k in keys)
            other = any(k in up for b, ks in known.items() if b != out["brand"] for k in ks)
            out["brand_matches_name"] = True if hit else (False if other else None)
    return out
