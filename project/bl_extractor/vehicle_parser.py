import re
from typing import List, Optional, Tuple
from .models import TextBlock, VehicleRecord
from .lookups import assess_vin

# الحروف المسموحة في ISO 3779 VIN (تستبعد I, O, Q)
VIN_STRICT_RE = re.compile(r"\b([A-HJ-NPR-Z0-9]{17})\b")
# مرشح أولي بطول 17 حرفاً/رقماً قد يحتوي أخطاء OCR شائعة
VIN_CANDIDATE_RE = re.compile(r"\b([A-Z0-9]{17})\b")

CONTAINER_RE = re.compile(r"\b([A-Z]{4}\s*\d{6,7}(?:-\d)?)\b")
YEAR_RE = re.compile(r"\b(199\d|20[0-2]\d)\b")
WEIGHT_RE = re.compile(r"\b(\d{3,4}(?:\.\d+)?)\s*KGS?\b", re.IGNORECASE)

KNOWN_CAR_BRANDS_AND_MODELS = {
    "TOYOTA", "YARIS", "VIOS", "COROLLA", "CAMRY", "AVALON",
    "PRIUS", "AQUA", "CROWN", "CROWN MAJESTA", "MARK X",
    "LAND CRUISER", "LANDCRUISER", "PRADO", "HILUX",
    "FORTUNER", "RAV4", "HIGHLANDER", "VENZA", "CHR", "C-HR",
    "RAIZE", "RUSH", "AVANZA", "INNOVA", "SIENNA", "HIACE",
    "COASTER", "TUNDRA", "TACOMA", "4RUNNER", "FJ CRUISER",
    "PASSO", "VITZ", "IST", "AURIS", "WISH", "NOAH", "VOXY",
    "ALPHARD", "VELLFIRE", "ESTIMA", "ISIS", "PORTE", "SIENTA",

    "NISSAN", "SUNNY", "SENTRA", "ALTIMA", "MAXIMA", "TEANA",
    "TIIDA", "VERSA", "SYLPHY", "BLUEBIRD", "PATROL",
    "ARMADA", "PATHFINDER", "XTRAIL", "X-TRAIL", "QASHQAI",
    "JUKE", "KICKS", "MURANO", "ROGUE", "TERRANO",
    "NAVARA", "FRONTIER", "TITAN", "NOTE", "MARCH",
    "MICRA", "LIVINA", "SERENA", "CARAVAN", "NV200",
    "370Z", "350Z", "GT-R",

    "MITSUBISHI", "LANCER", "LANCER EX", "OUTLANDER",
    "ASX", "ECLIPSE CROSS", "PAJERO", "MONTERO",
    "PAJERO SPORT", "L200", "TRITON", "L300", "MIRAGE",
    "ATTRAGE", "COLT", "DELICA", "XPANDER",

    "HONDA", "CIVIC", "ACCORD", "CITY", "JAZZ", "FIT",
    "CRV", "CR-V", "HRV", "HR-V", "BRV", "BR-V",
    "PILOT", "ODYSSEY", "INSIGHT", "VEZEL", "FREED",
    "STEPWGN", "RIDGELINE",

    "MAZDA", "MAZDA2", "MAZDA3", "MAZDA6", "DEMIO",
    "AXELA", "ATENZA", "CX3", "CX-3", "CX30", "CX-30",
    "CX5", "CX-5", "CX8", "CX-8", "CX9", "CX-9",
    "CX50", "CX-50", "CX60", "CX-60", "CX90", "CX-90",
    "BT50", "BT-50",

    "SUZUKI", "SWIFT", "DZIRE", "CIAZ", "BALENO",
    "CELERIO", "ALTO", "WAGON R", "IGNIS", "S CROSS",
    "SX4", "VITARA", "GRAND VITARA", "JIMNY", "ERTIGA",
    "XL7", "APV", "CARRY",

    "SUBARU", "IMPREZA", "LEGACY", "FORESTER",
    "OUTBACK", "XV", "CROSSTREK", "WRX", "BRZ",

    "DAIHATSU", "TERIOS", "BEGO", "BE-GO", "SIRION",
    "MIRA", "MOVE", "TANTO", "CAST", "ROCKY",
    "GRAN MAX", "HIJET", "THOR",

    "ISUZU", "D-MAX", "DMAX", "MU-X", "MUX",
    "TROOPER", "RODEO", "ELF", "NPR", "NQR",

    "FORD", "FIESTA", "FOCUS", "FUSION", "MONDEO",
    "TAURUS", "MUSTANG", "ECOSPORT", "ESCAPE",
    "EDGE", "EXPLORER", "EXPEDITION", "EVEREST",
    "RANGER", "F150", "F-150", "F250", "F-250",
    "BRONCO", "TRANSIT", "TOURNEO",

    "CHEVROLET", "AVEO", "OPTRA", "EPICA", "IMPALA",
    "EQUINOX", "TRAVERSE", "TAHOE", "SUBURBAN",
    "BLAZER", "TRAILBLAZER", "COLORADO", "SILVERADO",
    "CAMARO", "CORVETTE", "ORLANDO", "GROOVE",
    "TRACKER", "ONIX", "MONZA",

    "GMC", "YUKON", "ACADIA", "TERRAIN", "CANYON",
    "SIERRA", "SAVANA",

    "JEEP", "WRANGLER", "CHEROKEE", "GRAND CHEROKEE",
    "COMPASS", "RENEGADE", "GLADIATOR", "PATRIOT",
    "DODGE", "CHARGER", "CHALLENGER", "DURANGO",
    "JOURNEY", "CARAVAN", "RAM", "RAM 1500",
    "CHRYSLER", "300C", "PACIFICA", "VOYAGER",

    "MERCEDES", "MERCEDES BENZ", "C CLASS", "E CLASS",
    "S CLASS", "A CLASS", "B CLASS", "CLA", "CLS",
    "GLA", "GLB", "GLC", "GLE", "GLS", "G CLASS",
    "G WAGON", "G63", "G55", "ML", "GLK", "SLK",
    "SPRINTER", "VITO", "VIANO",

    "BMW", "1 SERIES", "2 SERIES", "3 SERIES", "4 SERIES",
    "5 SERIES", "6 SERIES", "7 SERIES", "8 SERIES",
    "X1", "X2", "X3", "X4", "X5", "X6", "X7",
    "Z3", "Z4", "M3", "M4", "M5", "I3", "I4", "I7", "IX",

    "VOLKSWAGEN", "VW", "GOLF", "JETTA", "PASSAT",
    "POLO", "TIGUAN", "TOUAREG", "T-ROC", "TROC",
    "T-CROSS", "TCROSS", "TERAMONT", "ATLAS",
    "ARTEON", "BEETLE", "TOURAN", "CADDY",
    "TRANSPORTER", "AMAROK", "ID3", "ID4", "ID6",

    "AUDI", "A1", "A3", "A4", "A5", "A6", "A7", "A8",
    "Q2", "Q3", "Q5", "Q7", "Q8", "TT", "R8",
    "E-TRON", "ETRON",

    "OPEL", "ASTRA", "CORSA", "INSIGNIA", "VECTRA",
    "ZAFIRA", "MOKKA", "GRANDLAND", "CROSSLAND",
    "FRONTERA",

    "PEUGEOT", "208", "2008", "301", "308", "3008",
    "408", "508", "5008", "PARTNER", "EXPERT",
    "CITROEN", "C3", "C4", "C5", "CELYSEE",
    "BERLINGO", "JUMPER",
    "RENAULT", "CLIO", "MEGANE", "FLUENCE", "LAGUNA",
    "TALISMAN", "LOGAN", "SANDERO", "DUSTER",
    "CAPTUR", "KOLEOS", "ARKANA", "KADJAR",
    "KANGOO", "MASTER", "TRAFIC", "SYMBOL",

    "BYD", "F3", "F5", "F6", "QIN", "HAN", "TANG",
    "SONG", "YUAN", "DOLPHIN", "SEAGULL", "ATTO 3",
    "CHERY", "TIGGO", "TIGGO 2", "TIGGO 3", "TIGGO 4",
    "TIGGO 5", "TIGGO 7", "TIGGO 8", "ARRIZO",
    "GEELY", "EMGRAND", "COOLRAY", "ATLAS", "PREFACE",
    "MONJARO", "OKAVANGO", "GEOMETRY C",
    "HAVAL", "H2", "H6", "H9", "JOLION", "DARGO",
    "TANK 300", "TANK 500",
    "GREAT WALL", "WINGLE", "POER", "CANNON",
    "MG", "MG3", "MG5", "MG6", "MG7", "MG ZS",
    "MG HS", "MG RX5", "MG RX8", "MG GT",
    "CHANGAN", "CS35", "CS55", "CS75", "CS85",
    "CS95", "EADO", "UNI-T", "UNI-K", "UNI-V",
    "JETOUR", "X70", "X90", "DASHING", "T2",
    "EXEED", "TXL", "VX", "LX", "GAC", "GS3",
    "GS4", "GS5", "GS8", "EMKOO", "EMPOW",
    "JAC", "J7", "S3", "S4", "S5", "JS4", "JS6",
    "DFSK", "GLORY 500", "GLORY 580", "GLORY 560",
    "SERES", "BAIC", "X35", "X55", "X7", "BJ40",
    "FOTON", "TUNLAND", "AUMARK", "AUMAN",
    "MAXUS", "G10", "G50", "T60", "T70", "V80",
    "ZOTYE", "NOMI", "DONGFENG", "VENUCIA",
    "WULING", "JMC", "LIVAN", "LEAPMOTOR",
    "HYUNDAI", "KIA", "SAMSUNG", "RENAULT", "CHEVROLET", "GENESIS",
    "GRANDEUR", "AVANTE", "SONATA", "MORNING", "SPARK", "VERNA",
    "FORTE", "LOTZE", "CERATO", "SOUL", "K3", "K5", "K7", "K8", "K9",
    "SM3", "SM5", "SM6", "SM7", "QM3", "QM5", "QM6", "TUCSON",
    "SANTA", "FE", "SANTAFE", "SORENTO", "SPORTAGE", "ACCENT",
    "ELANTRA", "EQUUS", "OPIRUS", "PRIDE", "RAY", "IONIQ", "PALISADE",
    "TRAX", "MALIBU", "CRUZE", "MATIZ", "LACETTI", "TOSCA", "CAPTIVA",
    "ALPHEON", "KORANDO", "TIVOLI", "REXTON", "ACTYON", "CHAIRMAIN",
    "TOYOTA", "CAMRY", "COROLLA", "NISSAN", "ALTIMA", "MERCEDES", "BMW",
    "BENZ", "I10", "I20", "I30", "I40", "GRAND", "LF", "NF", "YF", "MD", "TG", "HG", "DH", "AZERA",
    "CARNIVAL", "MOHAVE", "VENGA", "NIRO", "STINGER", "CADENZA", "OPTIMA", "SEDONA", "BONGO",
    "PORTER", "STAREX", "H1", "STARIA", "CASPER", "VELOSTER", "VELOSTAR", "GRANDEUR", "MAXCRUZ",
}


NON_VEHICLE_KEYWORDS = {
    "USED CAR", "USED CARS", "HS CODE", "CONTAINER", "SEAL",
    "FREIGHT", "PREPAID", "TOTAL", "WEIGHT", "MEASUREMENT",
    "SHIPPER", "CONSIGNEE", "NOTIFY", "DEMURRAGE", "DETENTION",
    "TO BE CONTINUED", "ATTACHED LIST", "DESCRIPTION OF GOODS",
}


def validate_iso3779_vin(vin: str) -> bool:
    vin = vin.strip().upper()
    if len(vin) != 17:
        return False
    if any(ch in vin for ch in ("I", "O", "Q")):
        return False

    trans = {
        "A": 1, "B": 2, "C": 3, "D": 4, "E": 5, "F": 6, "G": 7, "H": 8,
        "J": 1, "K": 2, "L": 3, "M": 4, "N": 5, "P": 7, "R": 9,
        "S": 2, "T": 3, "U": 4, "V": 5, "W": 6, "X": 7, "Y": 8, "Z": 9,
    }
    weights = [8, 7, 6, 5, 4, 3, 2, 10, 0, 9, 8, 7, 6, 5, 4, 3, 2]

    total = 0
    for idx, ch in enumerate(vin):
        if ch.isdigit():
            val = int(ch)
        elif ch in trans:
            val = trans[ch]
        else:
            return False
        total += val * weights[idx]

    remainder = total % 11
    check_char = "X" if remainder == 10 else str(remainder)
    return vin[8] == check_char


def normalize_ocr_vin(raw_vin: str) -> str:
    """
    تصحيح أخطاء OCR الشائعة في VIN مع الاحتفاظ بالقيمة الأصلية في الحقل المنفصل raw_vin_text.
    """
    v = raw_vin.strip().upper()
    # استبدال I و O و Q المحظورة في مواصفات VIN
    v = v.replace("O", "0").replace("Q", "0").replace("I", "1")
    return v


def _looks_like_vehicle_name(text: str) -> bool:
    up = text.upper().strip()
    if not up or len(up) < 2:
        return False
    for bad in NON_VEHICLE_KEYWORDS:
        if bad in up:
            return False
    tokens = re.findall(r"[A-Z0-9]+", up)
    if not tokens:
        return False
    # إذا احتوى على ماركة/موديل معروف
    if any(tok in KNOWN_CAR_BRANDS_AND_MODELS for tok in tokens):
        return True
    # أو اسم طراز قصير متبوع بسنة صنع (مثل: GRANDEUR 2009 أو K5 2012)
    if YEAR_RE.search(up) and any(re.fullmatch(r"[A-Z][A-Z0-9\-]{1,14}", t) for t in tokens):
        return True
    return False


def _clean_vehicle_label(raw_text: str, vin_token: str) -> Tuple[str, Optional[str], Optional[str]]:
    """استخلاص اسم السيارة وسنة الصنع والوزن من السطر مع الحفاظ على النص الأصلي."""
    # ملاحظة: str.replace("", " ") كان يحشر مسافة بين كل حرفين عند غياب vin_token (سبب ظهور "G R A N D E U R")
    cleaned = raw_text.replace(vin_token, " ") if vin_token else raw_text
    # إزالة ترقيم البداية مثل 1) أو 1.
    cleaned = re.sub(r"^\s*\d+\s*[\)\.\-:]\s*", "", cleaned)
    weight_m = WEIGHT_RE.search(cleaned)
    weight_kg = weight_m.group(1) if weight_m else None
    if weight_m:
        cleaned = cleaned[: weight_m.start()] + " " + cleaned[weight_m.end() :]

    year_m = YEAR_RE.search(cleaned)
    year = year_m.group(1) if year_m else None
    if year_m:
        cleaned = cleaned[: year_m.start()] + " " + cleaned[year_m.end() :]

    # إزالة أي رموز زائدة أو كلمات غير متعلقة بالاسم
    cleaned = re.sub(r"\b(USED\s+CARS?|CHASSIS\s*NO\.?|VIN)\b", " ", cleaned, flags=re.IGNORECASE)
    cleaned = re.sub(r"[^A-Za-z0-9\s\-/]", " ", cleaned)
    cleaned = re.sub(r"\s+", " ", cleaned).strip()
    # OCR يفصل أحياناً حروف الاسم: "G R A N D E U R" -> "GRANDEUR"
    toks = cleaned.split()
    if len(toks) >= 4 and all(len(t) == 1 and t.isalpha() for t in toks):
        cleaned = "".join(toks)
    return cleaned, year, weight_kg


# صف حاوية: يبدأ برقم الحاوية (اختيارياً بعد * أو ترقيم 1) ) ثم / ختم
CONTAINER_ROW_START_RE = re.compile(r"^\W*(?:\d+\s*[\)\.]\s*)?([A-Z]{4}\s*\d{6}\s?-?\s?\d)(?![0-9A-Z])")


_NOT_NAME_WORDS = {"KGS", "KG", "UNITS", "UNIT", "CAR", "CARS", "USED", "CONTAINER", "SEAL", "TOTAL", "HS", "CODE", "PAGE", "BL", "NO", "VIN", "CBM"}


def _plausible_row_name(name: str, year: Optional[str]) -> bool:
    """اسم موديل قصير (E350, K7, MORING) مقبول فقط إن جاء في نفس صف فيه سنة صنع ورقم شاسيه."""
    if not name or not year:
        return False
    toks = name.upper().split()
    if not (1 <= len(toks) <= 4) or len(name) > 28:
        return False
    if any(t in _NOT_NAME_WORDS for t in toks):
        return False
    if not any(ch.isalpha() for ch in name):
        return False
    return all(re.fullmatch(r"[A-Z0-9][A-Z0-9\-\.&/]*", t) for t in toks)


def _find_vins(up: str) -> List[Tuple[int, int, str]]:
    """كل مرشحي VIN في الصف: (البداية، النهاية، النص). يشمل الإصلاح البسيط لـ VIN مفصول بمسافة بسبب OCR."""
    found = []
    taken = []
    for rx in (VIN_STRICT_RE, VIN_CANDIDATE_RE):
        for m in rx.finditer(up):
            if any(m.start() < e and m.end() > b for b, e in taken):
                continue
            if sum(ch.isdigit() for ch in m.group(1)) < 4:
                continue
            taken.append((m.start(), m.end()))
            found.append((m.start(), m.end(), m.group(1)))
    # VIN مقسوم إلى جزأين بمسافة: KMHFB41BBAA4 91966
    for m in re.finditer(r"(?<![A-Z0-9])([A-Z0-9]{8,16})\s([A-Z0-9]{1,9})(?![A-Z0-9])", up):
        if any(m.start() < e and m.end() > b for b, e in taken):
            continue
        joined = m.group(1) + m.group(2)
        if len(joined) == 17 and sum(ch.isdigit() for ch in joined) >= 4 and re.match(r"^[A-Z]{2}[A-Z0-9]", joined):
            taken.append((m.start(), m.end()))
            found.append((m.start(), m.end(), joined))
    found.sort()
    return found


def extract_vehicles_from_blocks(
    blocks: List[TextBlock],
    page_num: int,
    initial_container: Optional[str] = None,
    y_min: float = 0.0,
    y_max: float = 1.0,
    carry_name: Optional[str] = None,
) -> Tuple[List[VehicleRecord], Optional[str]]:
    """
    استخراج السيارات من كتل الصفحة ضمن نطاق رأسي (y_min..y_max).
    carry_name: اسم سيارة بقي في آخر الصفحة السابقة ورقم شاسيهه في أول هذه الصفحة.
    لا يربط اسم سيارة برقم VIN إلا بدليل مكاني/بنيوي: (1) نفس الصف، (2) الصف السابق المباشر،
    وإلا يُسجَّل VIN باسم UNLINKED_VEHICLE_NAME. يدعم أكثر من VIN في الصف الواحد، وVIN المفصول
    بمسافة OCR، وصفوف الحاويات (*XXXU1234567/SEAL) كمحدد للحاوية النشطة.
    """
    filtered = [b for b in blocks if y_min <= b.center_y <= y_max and b.text.strip()]
    filtered.sort(key=lambda b: (round(b.ny0, 4), b.nx0))

    rows: List[List[TextBlock]] = []
    for blk in filtered:
        if not rows:
            rows.append([blk])
            continue
        prev_y = sum(x.center_y for x in rows[-1]) / len(rows[-1])
        if abs(blk.center_y - prev_y) <= 0.0055:
            rows[-1].append(blk)
        else:
            rows.append([blk])

    structured_rows = []
    for row in rows:
        row.sort(key=lambda x: x.nx0)
        structured_rows.append(
            {
                "text": " ".join(x.text.strip() for x in row),
                "y": sum(x.center_y for x in row) / len(row),
                "source": row[0].source,
            }
        )

    vehicles: List[VehicleRecord] = []
    current_container = initial_container
    used_row_indices = set()

    def make_record(name, raw_text, year, raw_vin, weight, evidence, source):
        has_illegal = any(ch in raw_vin for ch in "IOQ")
        norm_vin = normalize_ocr_vin(raw_vin)
        a = assess_vin(norm_vin, year, name if name != "UNLINKED_VEHICLE_NAME" else None)
        return VehicleRecord(
            vehicle_name=name,
            raw_vehicle_text=raw_text,
            year=year,
            vin=norm_vin,
            raw_vin_text=raw_vin,
            vin_valid_checksum=a["checksum_valid"],
            weight_kg=weight,
            container_no=current_container,
            page_num=page_num,
            evidence=evidence,
            source=source,
            vin_structure_valid=a["structure_valid"],
            vin_brand=a["brand"],
            vin_year_code_year=a["year_code_year"],
            vin_year_matches=a["year_matches"],
            vin_brand_matches_name=a["brand_matches_name"],
            vin_ocr_corrected=has_illegal,
        )

    for idx, row in enumerate(structured_rows):
        txt = row["text"]
        up = txt.upper()
        vins = _find_vins(up)

        # تحديث الحاوية النشطة
        cont_start = CONTAINER_ROW_START_RE.match(up)
        cont_m = CONTAINER_RE.search(up)
        if cont_start and not vins:
            current_container = re.sub(r"[^A-Z0-9]", "", cont_start.group(1))
        elif cont_m and not vins and ("40H" in up or "SEAL" in up or "*" in up or re.match(r"^\s*\d+\.", up)):
            current_container = re.sub(r"\s+", "", cont_m.group(1))
        elif cont_m and vins and ("40H" in up or "SEAL" in up):
            current_container = re.sub(r"\s+", "", cont_m.group(1))

        if not vins:
            continue

        seg_start = 0
        for v_idx, (vb, ve, raw_vin) in enumerate(vins):
            raw_vin_nospace = raw_vin
            segment = txt[seg_start:vb] if len(vins) > 1 else txt
            seg_start = ve

            # الحالة 1: الاسم في نفس الصف
            if len(vins) > 1:
                name_same, year_same, weight_same = _clean_vehicle_label(segment, "")
            else:
                name_same, year_same, weight_same = _clean_vehicle_label(txt[:vb] + " " + txt[ve:], "")
            if _looks_like_vehicle_name(name_same) or _plausible_row_name(name_same, year_same):
                vehicles.append(make_record(name_same, txt, year_same, raw_vin_nospace, weight_same,
                                            "same_row_spatial_match", row["source"]))
                used_row_indices.add(idx)
                continue

            # الحالة 2: الاسم في الصف السابق المباشر
            matched_prev = False
            if v_idx == 0 and idx > 0 and (idx - 1) not in used_row_indices:
                prev_row = structured_rows[idx - 1]
                dy = row["y"] - prev_row["y"]
                if 0 < dy <= 0.035 and _looks_like_vehicle_name(prev_row["text"]):
                    v_name, v_year, v_weight = _clean_vehicle_label(prev_row["text"], "")
                    _, y_curr, w_curr = _clean_vehicle_label(txt[:vb] + " " + txt[ve:], "")
                    v_year = v_year or y_curr
                    v_weight = v_weight or w_curr
                    vehicles.append(make_record(v_name, prev_row["text"], v_year, raw_vin_nospace, v_weight,
                                                f"previous_adjacent_row_dy={round(dy, 4)}", row["source"]))
                    used_row_indices.add(idx - 1)
                    used_row_indices.add(idx)
                    matched_prev = True
            if matched_prev:
                continue

            # اسم منقول من نهاية الصفحة السابقة (أول VIN في الصفحة فقط)
            if carry_name and not vehicles and v_idx == 0:
                v_name, v_year, v_weight = _clean_vehicle_label(carry_name, "")
                _, y_curr, w_curr = _clean_vehicle_label(txt[:vb] + " " + txt[ve:], "")
                vehicles.append(make_record(v_name, carry_name, v_year or y_curr, raw_vin_nospace, v_weight or w_curr,
                                            "carried_name_from_previous_page", row["source"]))
                used_row_indices.add(idx)
                carry_name = None
                continue

            # الحالة 3: VIN بلا دليل قاطع لاسم السيارة
            _, year_curr, weight_curr = _clean_vehicle_label(txt[:vb] + " " + txt[ve:], "")
            vehicles.append(make_record("UNLINKED_VEHICLE_NAME", txt, year_curr, raw_vin_nospace, weight_curr,
                                        "vin_only_no_confident_spatial_name_match", row["source"]))
            used_row_indices.add(idx)

    return vehicles, current_container


def vehicle_area_bounds(
    blocks: List[TextBlock],
    page_num: int,
    header_pattern: str = r"(?:container\s*/\s*seal|container\s*no\.?\s*and\s*seal|or\s+packages|kind\s+of\s+packages|marks?\s*&\s*nos)",
    stop_pattern: str = r"(?:declared\s+cargo|total\s+number\s+of\s+containers|10\.\s*total|demurrage\s+and\s+detention|dnd\s+free|to\s+be\s+continued|terms\s+and\s+conditions)",
    default_start: float = 0.12,
    default_end: float = 0.95,
) -> Tuple[float, float]:
    """
    حدود المنطقة الرأسية لقائمة السيارات من عناوين الجدول نفسها بدل أرقام ثابتة.
    البداية: أسفل عناوين أعمدة الجدول (Marks & Nos / Container / Seal No). كان الرقم الثابت 0.14
    يقصّ أول سطر (رقم الحاوية) في صفحات الملاحق فتنتقل مركباتها للحاوية السابقة.
    النهاية: قبل أول نص مثل "Declared Cargo Value" أو "TO BE CONTINUED" أو جدول DND.
    """
    hdr = re.compile(header_pattern, re.I)
    stop = re.compile(stop_pattern, re.I)
    hdrs = [b for b in blocks if b.center_y < 0.6 and hdr.search(b.text) and len(b.text) < 60]
    y_start = default_start
    if hdrs:
        y_start = max(b.ny1 for b in hdrs) + 0.003
    else:
        # OCR قد يفقد عناوين الأعمدة: نستدل بسطر وصف البضاعة ("5 UNITS OF USED CAR" / "148 USED CARS")
        desc = [b for b in blocks if b.center_y < 0.6 and re.search(r"\d+\s+(?:UNITS?\s+OF\s+)?USED\s+CARS?", b.text, re.I)]
        if desc:
            y_start = min(b.ny1 for b in desc) + 0.003
    stops = [b.ny0 for b in blocks if b.ny0 > y_start + 0.02 and stop.search(b.text) and len(b.text) < 140]
    y_end = (min(stops) - 0.002) if stops else default_end
    return y_start, y_end


def trailing_vehicle_name(blocks: List[TextBlock], vehicles: List[VehicleRecord], y_min: float, y_max: float) -> Optional[str]:
    """آخر صف في منطقة السيارات إن كان اسم سيارة بلا VIN بعده (يُنقل إلى الصفحة التالية)."""
    area = [b for b in blocks if y_min <= b.center_y <= y_max and b.text.strip()]
    if not area:
        return None
    area.sort(key=lambda b: (round(b.ny0, 4), b.nx0))
    last_y = area[-1].center_y
    last_row = " ".join(b.text.strip() for b in sorted((b for b in area if abs(b.center_y - last_y) <= 0.0055), key=lambda b: b.nx0))
    if _find_vins(last_row.upper()) or not _looks_like_vehicle_name(last_row):
        return None
    if any(v.raw_vehicle_text == last_row for v in vehicles):
        return None
    return last_row
