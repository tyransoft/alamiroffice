import re
import unicodedata
import difflib
import json
import os
from decimal import Decimal, InvalidOperation
from django.core.exceptions import ValidationError
from django.conf import settings
from bl_extractor.engine import SharedExtractionEngine
from bl_extractor.pipeline import process_document
from .models import *
from django.utils.dateparse import parse_date
from datetime import datetime, time, timedelta
from project.settings import DEBUG

if DEBUG:
  TESSERACT_CMD = getattr(
    settings,
    "TESSERACT_CMD",
    r"C:\Program Files\Tesseract-OCR\tesseract.exe",
  )
else:
  TESSERACT_CMD = "/home/alameerl/micromamba/envs/ocr/bin/tesseract"

SHIPMENT_EXPENSE_CATEGORY_NAME = "مصاريف الشحنات"


def filter_by_date(qs, field, date_from=None, date_to=None):
    for value, lookup, extra_days in ((date_from, "gte", 0), (date_to, "lt", 1)):
        try:
            day = parse_date(value or "")
        except ValueError:
            day = None
        if day:
            start = datetime.combine(day + timedelta(days=extra_days), time.min)
            qs = qs.filter(**{f"{field}__{lookup}": timezone.make_aware(start)})
    return qs

def _create_financial_tx(wallet, tx_type, amount, description, user):

    if not wallet or not amount or amount <= 0:
        return None
    return FinancialTransaction.objects.create(
        wallet=wallet,
        transaction_type=tx_type,
        amount=Decimal(amount),
        description=description,
        created_by=user,
    )

def _adjust_supplier_debt(supplier, delta):
    
    if not supplier:
        return

    supplier = Supplier.objects.select_for_update().get(pk=supplier.pk)
    new_debt = (supplier.debt or Decimal('0')) + Decimal(delta)
    if new_debt < 0:
        new_debt = Decimal('0')
    supplier.debt = new_debt
    supplier.save(update_fields=['debt'])

def _reverse_payment_from_shipment_expenses(supplier, amount):

    amount_to_reverse = Decimal(amount or 0)

    if amount_to_reverse <= 0:
        return Decimal('0')

    expenses = (
        ShipmentExpense.objects
        .filter(supplier=supplier, paid_from_due_amount__gt=0)
        .order_by('-expense_date', '-created_at', '-id')
    )

    for exp in expenses:
        if amount_to_reverse <= 0:
            break

        exp_paid = exp.paid_from_due_amount or Decimal('0')
        if exp_paid <= 0:
            continue

        reverse_here = min(amount_to_reverse, exp_paid)

        exp.paid_from_due_amount = exp_paid - reverse_here
        exp.remaining_amount = (exp.remaining_amount or Decimal('0')) + reverse_here

        if exp.remaining_amount > exp.due_amount:
            exp.remaining_amount = exp.due_amount

        exp.save(update_fields=['paid_from_due_amount', 'remaining_amount', 'updated_at'])

        amount_to_reverse -= reverse_here

    return amount_to_reverse

def _apply_payment_to_shipment_expenses(supplier, amount):

    remaining_payment = Decimal(amount or 0)

    if remaining_payment <= 0:
        return Decimal('0')

    expenses = (
        ShipmentExpense.objects
        .filter(supplier=supplier, remaining_amount__gt=0)
        .order_by('expense_date', 'created_at', 'id')
    )

    for exp in expenses:
        if remaining_payment <= 0:
            break

        exp_remaining = exp.remaining_amount or Decimal('0')
        if exp_remaining <= 0:
            continue

        pay_here = min(remaining_payment, exp_remaining)

        exp.paid_from_due_amount = (exp.paid_from_due_amount or Decimal('0')) + pay_here
        exp.remaining_amount = exp_remaining - pay_here

        if exp.paid_from_due_amount > exp.due_amount:
            exp.paid_from_due_amount = exp.due_amount
            exp.remaining_amount = Decimal('0')

        exp.save(update_fields=['paid_from_due_amount', 'remaining_amount', 'updated_at'])

        remaining_payment -= pay_here

    return remaining_payment

def get_or_create_shipment_expense_category():
 
    from .models import ExpenseCategory
    category, _ = ExpenseCategory.objects.get_or_create(
        name=SHIPMENT_EXPENSE_CATEGORY_NAME,
        defaults={},  
    )
    return category


def _validate_wallet_for_payment(wallet, paid_amount):

    if wallet is None:
        raise ValidationError("يجب اختيار المحفظة.")

    if wallet.currency != "LYD":
        raise ValidationError("المحفظة المختارة يجب أن تكون بعملة الدينار الليبي (LYD).")

    paid_amount = Decimal(paid_amount or 0)
    if paid_amount <= 0:
        return  

    if wallet.balance < paid_amount:
        raise ValidationError(
            f"رصيد المحفظة ({wallet.balance}) غير كافٍ لدفع ({paid_amount})."
        )

    


def _sync_shipment_expense_to_expense(shipment_expense, old_paid=Decimal('0'), old_wallet=None ,user=None):

    from .models import Expense

    paid = Decimal(shipment_expense.paid_from_due_amount or 0)
    old_paid = Decimal(old_paid or 0)
    wallet = shipment_expense.wallet
    if old_wallet and wallet.pk != old_wallet.pk:
      if old_paid > 0:
        old_wallet.balance += old_paid
        old_wallet.save(update_fields=['balance', 'updated_at'])

      if paid > 0:
        _validate_wallet_for_payment(wallet, paid)
        wallet.balance -= paid
        wallet.save(update_fields=['balance', 'updated_at'])

    else:
       difference = paid - old_paid
 
       if difference > 0:
         _validate_wallet_for_payment(wallet, difference)
         wallet.balance -= difference
         wallet.save(update_fields=['balance', 'updated_at'])

       elif difference < 0:
         wallet.balance += abs(difference)
         wallet.save(update_fields=['balance', 'updated_at'])

    existing = Expense.objects.filter(shipment_expense=shipment_expense).first()

    if paid <= 0:
        if existing:
            
            existing.delete()
        return

    _validate_wallet_for_payment(wallet, paid)


    category = get_or_create_shipment_expense_category()

    defaults = {
        'title': f"مصروف شحنة {shipment_expense.shipment.file_number} - {shipment_expense.category.name}",
        'amount': paid,
        'wallet': wallet,
        'expense_date': shipment_expense.expense_date,
        'category': category,
        'created_by':user,
        'is_shipment_expense': True,
        'description': (
            f"دفعة لمورد: {shipment_expense.supplier.name}. "
            f"المستحق: {shipment_expense.due_amount}، المدفوع: {paid}، "
            f"المتبقي: {shipment_expense.remaining_amount}، العمولة: {shipment_expense.commission}."
        ),
    }

    if existing:
        for k, v in defaults.items():
            setattr(existing, k, v)
        existing.save()
    else:
        Expense.objects.create(shipment_expense=shipment_expense, **defaults)

def sync_shipment_supplier_payment(expense, user=None):
   

    paid = Decimal(expense.paid_from_due_amount or 0)

    payment = expense.supplier_payment

    if paid <= 0 or not expense.supplier:
        if payment:
            payment.delete()

        expense.supplier_payment = None
        expense.save(update_fields=['supplier_payment'])
        return

    payment_date = timezone.make_aware(
        datetime.combine(expense.expense_date, datetime.min.time())
    )

    if payment:
        payment.supplier = expense.supplier
        payment.amount = paid
        payment.wallet = expense.wallet
        payment.payment_date = payment_date
        payment.notes = f"دفعة مرتبطة بمصروف شحنة {expense.shipment.file_number}"
        payment.created_by = user
        payment.save()

    else:
        payment = SupplierPayment.objects.create(
            supplier=expense.supplier,
            amount=paid,
            wallet=expense.wallet,
            payment_date=payment_date,
            notes=f"دفعة مرتبطة بمصروف شحنة {expense.shipment.file_number}",
            created_by=user,
        )

        expense.supplier_payment = payment
        expense.save(update_fields=['supplier_payment'])

from decimal import Decimal


def _dec(value):
    """تحويل آمن إلى Decimal."""
    if value is None:
        return Decimal("0.00")
    if isinstance(value, Decimal):
        return value
    try:
        return Decimal(str(value))
    except Exception:
        return Decimal("0.00")


def _adjust_customer_debt(customer, currency, delta):
    
    ZERO = Decimal("0.00")
    delta = _dec(delta)
    if delta == ZERO:
        return

    if currency == "USD":
        current = _dec(customer.usd_debt_balance)
        customer.usd_debt_balance =  current + delta
    elif currency == "EUR":
        current = _dec(customer.eur_debt_balance)
        customer.eur_debt_balance =  current + delta
    else:
        current = _dec(customer.lyd_debt_balance)
        customer.lyd_debt_balance =  current + delta

    customer.save(update_fields=[
        "lyd_debt_balance", "usd_debt_balance", "eur_debt_balance"
    ])


LIBYAN_PORTS_MAP = {
    "tripoli": "طرابلس",
    "tarabulus": "طرابلس",
    "tripoli port": "طرابلس",
    "mirsat tripoli": "طرابلس",

    "benghazi": "جليانة",
    "bingazi": "جليانة",
    "binghazi": "جليانة",
    "benghasi": "جليانة",
    "banghazi": "جليانة",
    "benghazi port": "جليانة",

    "misrata": "مصراتة",
    "misurata": "مصراتة",
    "misratah": "مصراتة",
    "misrata port": "مصراتة",

    "khoms": "الخمس",
    "al khums": "الخمس",
    "alkhums": "الخمس",
    "khums": "الخمس",
    "homs": "الخمس",         
    "al khoms port": "الخمس",


}


def _normalize_text(text):
   
    if not text:
        return ""
    text = str(text).strip().lower()
    text = "".join(
        ch for ch in unicodedata.normalize("NFKD", text)
        if not unicodedata.combining(ch)
    )
    text = re.sub(r"[,\-/\\|()\[\]]+", " ", text)
    text = re.sub(r"\s+", " ", text).strip()
    return text


def _normalize_port_name(port_name):

    if not port_name:
        return ""

    original = str(port_name).strip()
    normalized = _normalize_text(original)

    if not normalized:
        return original[:255]

    if normalized in LIBYAN_PORTS_MAP:
        return LIBYAN_PORTS_MAP[normalized]

   
    for key in sorted(LIBYAN_PORTS_MAP.keys(), key=len, reverse=True):
        pattern = r"(?<!\w)" + re.escape(key) + r"(?!\w)"
        if re.search(pattern, normalized):
            return LIBYAN_PORTS_MAP[key]

    return original[:255]

CAR_NAMES_AR = {
    "hyundai": "هيونداي",
    "grandeur": "قراند",
    "azera": "أزيرا",
    "avante": "أفانتي",
    "sonata": "سوناتا",
    "accent": "أكسنت",
    "elantra": "إلنترا",
    "tucson": "توسان",
    "santa fe": "سانتافي",
    "santafe": "سانتافي",
    "santafe sport": "سانتافي سبورت",
    "santa cruz": "سانتا كروز",
    "ioniq": "أيونيك",
    "ioniq 5": "أيونيك 5",
    "ioniq 6": "أيونيك 6",
    "palisade": "باليسيد",
    "equus": "إيكوس",
    "opirus": "أوبيروس",
    "i10": "آي10",
    "i20": "آي20",
    "i30": "آي30",
    "i40": "آي40",
    "verna": "فيرنا",
    "venue": "فينيو",
    "creta": "كريتا",
    "ix35": "آي اكس35",
    "ix20": "آي اكس20",
    "ix55": "آي اكس55",
    "kona": "كونا",
    "bayon": "بايون",
    "staria": "ستاريا",
    "starex": "ستاريكس",
    "h1": "اتش1",
    "h100": "اتش100",
    "porter": "بورتر",
    "mighty": "مايتي",
    "county": "كاونتي",
    "aero city": "إيرو سيتي",
    "maxcruz": "ماكس كروز",
    "grand santa fe": "جراند سانتافي",
    "veracruz": "فيراكروز",
    "terracan": "تيراكان",
    "matrix": "ماتريكس",
    "atos": "أتوس",
    "getz": "جيتز",
    "coupe": "كوبيه",
    "tiburon": "تيبورون",
    "veloster": "فيلوستر",
    "velostar": "فيلوستر",
    "genesis": "جينيسيس",
    "genesis coupe": "جينيسيس كوبيه",
    "g70": "جي70",
    "g80": "جي80",
    "g90": "جي90",
    "gv60": "جي في60",
    "gv70": "جي في70",
    "gv80": "جي في80",

    "kia": "كيا",
    "morning": "مورنينج",
    "picanto": "بيكانتو",
    "pride": "برايد",
    "rio": "ريو",
    "cerato": "سيراتو",
    "forte": "فورتي",
    "k3": "كاي3",
    "k4": "كاي4",
    "k5": "كاي5",
    "k7": "كاي7",
    "k8": "كاي8",
    "k9": "كاي9",
    "optima": "أوبتيما",
    "cadenza": "كادينزا",
    "quoris": "كواريس",
    "stinger": "ستينجر",
    "soul": "سول",
    "seltos": "سيلتوس",
    "sportage": "سبورتاج",
    "sorento": "سورينتو",
    "telluride": "تيلورايد",
    "mohave": "موهافي",
    "borrego": "بوريجو",
    "carnival": "كارنيفال",
    "sedona": "سيدونا",
    "carens": "كارينز",
    "rondo": "روندو",
    "venga": "فينجا",
    "niro": "نيرو",
    "ev6": "اي في6",
    "ev9": "اي في9",
    "ray": "راي",
    "stonic": "ستونيك",
    "sonet": "سونيت",
    "bongo": "بونجو",
    "k2700": "كاي2700",
    "k2500": "كاي2500",
    "k3000": "كاي3000",
    "pregio": "بريجيو",
    "spectra": "سبيكترا",
    "shuma": "شوما",
    "magentis": "ماجينتيس",
    "lotze": "لوتزي",
    "enterprise": "إنتربرايز",

    "renault": "رينو",
    "samsung": "سامسونج",
    "renault samsung": "رينو سامسونج",
    "sm3": "اس ام3",
    "sm5": "اس ام5",
    "sm6": "اس ام6",
    "sm7": "اس ام7",
    "qm3": "كيو ام3",
    "qm5": "كيو ام5",
    "qm6": "كيو ام6",
    "clio": "كليو",
    "symbol": "سيمبول",
    "logan": "لوجان",
    "sandero": "سانديرو",
    "megane": "ميجان",
    "fluence": "فلوانس",
    "laguna": "لاجونا",
    "latitude": "لاتيتيود",
    "talisman": "تاليسمان",
    "captur": "كابتشر",
    "kadjar": "كادجار",
    "koleos": "كوليوس",
    "duster": "داستر",
    "arkana": "أركانا",
    "austral": "أوسترال",
    "scenic": "سينيك",
    "espace": "إسباس",
    "trafic": "ترافيك",
    "master": "ماستر",
    "kangoo": "كانجو",
    "express": "إكسبريس",
    "fluence": "فلوانس",

    "chevrolet": "شيفروليت",
    "chevy": "شيفروليت",
    "spark": "سبارك",
    "matiz": "ماتيز",
    "aveo": "أفيو",
    "optra": "أوبترا",
    "cruze": "كروز",
    "malibu": "ماليبو",
    "impala": "إمبالا",
    "caprice": "كابرس",
    "lumina": "لومينا",
    "epica": "إبيكا",
    "lacetti": "لاسيتي",
    "captiva": "كابتيفا",
    "equinox": "إكوينوكس",
    "trax": "تراكس",
    "tracker": "تراكر",
    "trailblazer": "تريل بليزر",
    "blazer": "بليزر",
    "traverse": "ترافيرس",
    "tahoe": "تاهو",
    "suburban": "سوبربان",
    "silverado": "سيلفرادو",
    "colorado": "كولورادو",
    "express van": "إكسبريس فان",
    "camaro": "كامارو",
    "corvette": "كورفيت",
    "orlando": "أورلاندو",
    "monte carlo": "مونتي كارلو",
    "avalon": "أفالون",

    "toyota": "تويوتا",
    "camry": "كامري",
    "corolla": "كورولا",
    "corolla cross": "كورولا كروس",
    "yaris": "ياريس",
    "echo": "إيكو",
    "vios": "فيوس",
    "avalon": "أفالون",
    "prius": "بريوس",
    "crown": "كراون",
    "crown majesta": "كراون ماجيستا",
    "crown athlete": "كراون أثلتي",
    "supra": "سوبرا",
    "86": "86",
    "gt86": "جي تي86",
    "gr86": "جي آر 86",
    "land cruiser": "لاند كروزر",
    "landcruiser": "لاند كروزر",
    "land-cruiser": "لاند كروزر",
    "prado": "برادو",
    "fj cruiser": "إف جي كروزر",
    "4runner": "4 رانر",
    "fortuner": "فورتشنر",
    "rav4": "راف فور",
    "highlander": "هايلاندر",
    "venza": "فينزا",
    "harrier": "هارير",
    "chr": "سي اتش آر",
    "rush": "راش",
    "raize": "رايز",
    "urban cruiser": "أوربان كروزر",
    "hilux": "هايلوكس",
    "tacoma": "تاكوما",
    "tundra": "تندرا",
    "sequoia": "سيكويا",
    "sienna": "سيينا",
    "alphard": "ألفارد",
    "vellfire": "فيلفاير",
    "avanza": "أفانزا",
    "innova": "إنوفا",
    "hiace": "هايس",
    "coaster": "كوستر",
    "dyna": "داينا",
    "tuv": "تي يو في",
    "liteace": "لايت إيس",
    "townace": "تاون إيس",
    "probox": "بروبوكس",
    "succeed": "سكسيد",
    "ist": "إست",
    "bB": "بي بي",
    "passo": "باسو",
    "vitz": "فيتز",
    "ist": "إست",
    "wish": "ويش",
    "isis": "إسيس",
    "premio": "بريميو",
    "allion": "أليون",
    "mark x": "مارك إكس",
    "mark ii": "مارك 2",
    "celica": "سيليكا",
    "celica": "سيليكا",

    "lexus": "لكزس",
    "ls": "LS",
    "es": "ES",
    "is": "IS",
    "gs": "GS",
    "lx": "LX",
    "gx": "GX",
    "rx": "RX",
    "nx": "NX",
    "ux": "UX",
    "tx": "TX",
    "rc": "RC",
    "lc": "LC",
    "lfa": "LFA",

    "nissan": "نيسان",
    "sunny": "صني",
    "sentra": "سنترا",
    "altima": "ألتيما",
    "maxima": "ماكسيما",
    "teana": "تيانا",
    "tiida": "تيدا",
    "versa": "فيرسا",
    "almera": "ألميرا",
    "micra": "ميكرا",
    "march": "مارش",
    "juke": "جوك",
    "kicks": "كيكس",
    "qashqai": "قشقاي",
    "x-trail": "إكس تريل",
    "xtrail": "إكس تريل",
    "pathfinder": "باثفايندر",
    "murano": "مورانو",
    "patrol": "باترول",
    "armada": "أرمادا",
    "terra": "تيرا",
    "rogue": "روج",
    "kicks e-power": "كيكس إي باور",
    "leaf": "ليف",
    "ariya": "أريا",
    "370z": "370Z",
    "350z": "350Z",
    "gtr": "جي تي آر",
    "frontier": "فرونتير",
    "navara": "نافارا",
    "titan": "تايتان",
    "hardbody": "هارد بودي",
    "urvan": "أورفان",
    "civilian": "سيفيليان",
    "caravan": "كارافان",
    "silvia": "سيلفيا",
    "skyline": "سكاي لاين",
    "presage": "بريسيج",
    "serena": "سيرينا",
    "elgrand": "إلجراند",

    "mitsubishi": "ميتسوبيشي",
    "lancer": "لانسر",
    "lanser": "لانسر",
    "lancer ex": "لانسر EX",
    "galant": "جالانت",
    "attrage": "أتراج",
    "mirage": "ميراج",
    "colt": "كولت",
    "asx": "ASX",
    "outlander": "أوتلاندر",
    "eclipse cross": "إكليبس كروس",
    "eclipse": "إكليبس",
    "pajero": "باجيرو",
    "montero": "مونتيرو",
    "sport": "سبورت",
    "pajero sport": "باجيرو سبورت",
    "l200": "L200",
    "triton": "تريتون",
    "strada": "سترادا",
    "canter": "كانتر",
    "fuso": "فوسو",
    "delica": "ديليكا",
    "grandis": "جرانديس",
    "space wagon": "سبيس واجن",
    "space star": "سبيس ستار",
    "xpander": "إكسباندر",
    "xpander cross": "إكسباندر كروس",

    "honda": "هوندا",
    "civic": "سيفيك",
    "accord": "أكورد",
    "city": "سيتي",
    "jazz": "جاز",
    "fit": "فيت",
    "cr-v": "CR-V",
    "crv": "CR-V",
    "hr-v": "HR-V",
    "hrv": "HR-V",
    "wr-v": "WR-V",
    "pilot": "بايلوت",
    "passport": "باسبورت",
    "odyssey": "أوديسي",
    "ridgeline": "ريدجلاين",
    "insight": "إنسايت",
    "vezel": "فيزيل",
    "freed": "فريد",
    "stream": "ستريم",
    "crosstour": "كروستور",
    "legend": "ليجند",
    "elysion": "إليسيون",

    "mazda": "مازدا",
    "mazda 2": "مازدا 2",
    "mazda 3": "مازدا 3",
    "mazda 6": "مازدا 6",
    "mazda2": "مازدا 2",
    "mazda3": "مازدا 3",
    "mazda6": "مازدا 6",
    "demio": "ديميو",
    "axela": "أكسيلا",
    "atenza": "أتينزا",
    "cx-3": "CX-3",
    "cx3": "CX-3",
    "cx-30": "CX-30",
    "cx30": "CX-30",
    "cx-5": "CX-5",
    "cx5": "CX-5",
    "cx-7": "CX-7",
    "cx7": "CX-7",
    "cx-9": "CX-9",
    "cx9": "CX-9",
    "cx-50": "CX-50",
    "cx-60": "CX-60",
    "cx-90": "CX-90",
    "bt-50": "BT-50",
    "bt50": "BT-50",
    "tribute": "تريبيوت",
    "premacy": "بريماسي",
    "mpv": "MPV",
    "rx-8": "RX-8",
    "mx-5": "MX-5",

    "suzuki": "سوزوكي",
    "swift": "سويفت",
    "dzire": "ديزاير",
    "ciaz": "سياز",
    "baleno": "بالينو",
    "alto": "ألتو",
    "celerio": "سيليريو",
    "cultus": "كولتوس",
    "wagon r": "واجون آر",
    "ignis": "إجنيس",
    "splash": "سبلاش",
    "s-cross": "إس كروس",
    "sx4": "SX4",
    "vitara": "فيتارا",
    "grand vitara": "جراند فيتارا",
    "jimny": "جمني",
    "fronx": "فرونكس",
    "ertiga": "إرتيجا",
    "xl7": "XL7",
    "apv": "APV",
    "carry": "كاري",
    "every": "إيفري",
    "escudo": "إسكودو",

    "isuzu": "إيسوزو",
    "d-max": "دي ماكس",
    "dmax": "دي ماكس",
    "mu-x": "MU-X",
    "mux": "MU-X",
    "trooper": "تروبر",
    "rodeo": "روديو",
    "npr": "NPR",
    "nqr": "NQR",
    "elf": "إلف",
    "forward": "فوروارد",
    "giga": "جيجا",
    "vehicross": "فيهيكروس",

    "subaru": "سوبارو",
    "impreza": "إمبريزا",
    "legacy": "ليجاسي",
    "forester": "فورستر",
    "outback": "أوتباك",
    "xv": "XV",
    "crosstrek": "كروس تريك",
    "wrx": "WRX",
    "brz": "BRZ",
    "tribeca": "تريبيكا",

    "daihatsu": "دايهاتسو",
    "terios": "تيريوس",
    "sirion": "سيريون",
    "charade": "شاريد",
    "mira": "ميرا",
    "cuore": "كيور",
    "move": "موف",
    "tanto": "تانتو",
    "hijet": "هايجت",
    "rocky": "روكي",
    "taft": "تافت",
    "be-go": "بيجو",
    "boon": "بون",

    "mercedes": "مرسيدس",
    "benz": "مرسيدس",
    "mercedes benz": "مرسيدس بنز",
    "mercedes-benz": "مرسيدس بنز",
    "a class": "الفئة A",
    "a-class": "الفئة A",
    "b class": "الفئة B",
    "b-class": "الفئة B",
    "c class": "الفئة C",
    "c-class": "الفئة C",
    "e class": "الفئة E",
    "e-class": "الفئة E",
    "s class": "الفئة S",
    "s-class": "الفئة S",
    "cla": "CLA",
    "cls": "CLS",
    "clk": "CLK",
    "slk": "SLK",
    "sl": "SL",
    "sls": "SLS",
    "amg gt": "AMG GT",
    "gl": "GL",
    "glc": "GLC",
    "gle": "GLE",
    "gls": "GLS",
    "gla": "GLA",
    "glb": "GLB",
    "g class": "جي كلاس",
    "g wagon": "جي واجن",
    "g63": "G63",
    "g55": "G55",
    "ml": "ام ال",
    "ml class": "ام ال",
    "glk": "GLK",
    "v class": "V Class",
    "viano": "فيانو",
    "vito": "فيتو",
    "sprinter": "سبرينتر",
    "actros": "أكتروس",
    "atego": "أتيجو",
    "unimog": "يونيموج",

    "bmw": "بي إم دبليو",
    "1 series": "الفئة الأولى",
    "2 series": "الفئة الثانية",
    "3 series": "الفئة الثالثة",
    "4 series": "الفئة الرابعة",
    "5 series": "الفئة الخامسة",
    "6 series": "الفئة السادسة",
    "7 series": "الفئة السابعة",
    "8 series": "الفئة الثامنة",
    "116i": "116i",
    "118i": "118i",
    "120i": "120i",
    "218i": "218i",
    "318i": "318i",
    "320i": "320i",
    "325i": "325i",
    "328i": "328i",
    "330i": "330i",
    "335i": "335i",
    "520i": "520i",
    "523i": "523i",
    "525i": "525i",
    "528i": "528i",
    "530i": "530i",
    "535i": "535i",
    "540i": "540i",
    "550i": "550i",
    "730i": "730i",
    "735i": "735i",
    "740i": "740i",
    "750i": "750i",
    "760i": "760i",
    "x1": "X1",
    "x2": "X2",
    "x3": "X3",
    "x4": "X4",
    "x5": "X5",
    "x6": "X6",
    "x7": "X7",
    "xm": "XM",
    "z3": "Z3",
    "z4": "Z4",
    "i3": "i3",
    "i4": "i4",
    "i5": "i5",
    "i7": "i7",
    "ix": "iX",
    "m3": "M3",
    "m4": "M4",
    "m5": "M5",
    "m8": "M8",

    "audi": "أودي",
    "a1": "A1",
    "a2": "A2",
    "a3": "A3",
    "a4": "A4",
    "a5": "A5",
    "a6": "A6",
    "a7": "A7",
    "a8": "A8",
    "q2": "Q2",
    "q3": "Q3",
    "q5": "Q5",
    "q7": "Q7",
    "q8": "Q8",
    "q4 e-tron": "Q4 إي ترون",
    "e-tron": "إي ترون",
    "tt": "TT",
    "r8": "R8",
    "rs3": "RS3",
    "rs4": "RS4",
    "rs5": "RS5",
    "rs6": "RS6",
    "rs7": "RS7",

    "volkswagen": "فولكس فاجن",
    "vw": "فولكس فاجن",
    "golf": "جولف",
    "polo": "بولو",
    "passat": "باسات",
    "jetta": "جيتا",
    "beetle": "بيتل",
    "tiguan": "تيجوان",
    "touareg": "طوارق",
    "teramont": "تيرامونت",
    "atlas": "أطلس",
    "t-roc": "T-Roc",
    "t-cross": "T-Cross",
    "taos": "تاوس",
    "arteon": "أرتيون",
    "phaeton": "فايتون",
    "cc": "CC",
    "scirocco": "شيروكو",
    "amarok": "أماروك",
    "caddy": "كادي",
    "transporter": "ترانسبورتر",
    "multivan": "مالتيفان",
    "sharan": "شاران",
    "touran": "توران",
    "up": "أب",
    "eos": "إيوس",

    "opel": "أوبل",
    "astra": "أسترا",
    "corsa": "كورسا",
    "vectra": "فيكترا",
    "insignia": "إنسيجنيا",
    "zafira": "زافيرا",
    "meriva": "ميريفا",
    "mokka": "موكا",
    "crossland": "كروسلاند",
    "grandland": "جراندلاند",
    "antara": "أنتارا",
    "frontera": "فرونتيرا",
    "omega": "أوميجا",
    "signum": "سيجنوم",
    "combo": "كومبو",
    "vivaro": "فيفارو",
    "movano": "موفانو",
    "adam": "آدم",
    "tigra": "تيجرا",

    "ford": "فورد",
    "fiesta": "فييستا",
    "focus": "فوكس",
    "fusion": "فيوجن",
    "mondeo": "مونديو",
    "taurus": "توروس",
    "mustang": "موستانج",
    "shelby": "شيلبي",
    "escort": "إسكورت",
    "crown victoria": "كراون فكتوريا",
    "crown vic": "كراون فكتوريا",
    "five hundred": "فايف هندرد",
    "edge": "إيدج",
    "escape": "إسكيب",
    "explorer": "إكسبلورر",
    "expedition": "إكسبديشن",
    "bronco": "برونكو",
    "bronco sport": "برونكو سبورت",
    "ecosport": "إيكوسبورت",
    "territory": "تيريتوري",
    "everest": "إيفرست",
    "kuga": "كوغا",
    "ranger": "رينجر",
    "f150": "F150",
    "f-150": "F150",
    "f250": "F250",
    "f-250": "F250",
    "f350": "F350",
    "f-350": "F350",
    "f450": "F450",
    "f550": "F550",
    "raptor": "رابتور",
    "maverick": "مافريك",
    "transit": "ترانزيت",
    "transit connect": "ترانزيت كونكت",
    "tourneo": "تورneo",
    "econoline": "إيكونولاين",
    "excursion": "إكسيكيرجن",
    "flex": "فليكس",
    "freestyle": "فريستايل",
    "c-max": "C-MAX",

    "jeep": "جيب",
    "wrangler": "رانجلر",
    "grand cherokee": "جراند شيروكي",
    "cherokee": "شيروكي",
    "grand wagoneer": "جراند واجونير",
    "wagoneer": "واجونير",
    "compass": "كومباس",
    "patriot": "باتريوت",
    "renegade": "رينيجيد",
    "commander": "كوماندَر",
    "liberty": "ليبرتي",
    "gladiator": "جلاديتور",
    "chrysler": "كرايسلر",
    "300c": "300C",
    "300": "300",
    "200": "200",
    "pt cruiser": "PT كروزر",
    "sebring": "سيبرينج",
    "pacifica": "باسيفيكا",
    "voyager": "فويجر",
    "town and country": "تاون آند كانتري",
    "dodge": "دودج",
    "charger": "تشارجر",
    "challenger": "تشالنجر",
    "durango": "دورانجو",
    "journey": "جورني",
    "dart": "دارت",
    "avenger": "أفانجر",
    "caliber": "كاليبر",
    "nitro": "نايترو",
    "ram": "رام",
    "ram 1500": "رام 1500",
    "ram 2500": "رام 2500",
    "ram 3500": "رام 3500",
    "caravan": "كارافان",
    "grand caravan": "جراند كارافان",

    "land rover": "لاند روفر",
    "landrover": "لاند روفر",
    "range rover": "رينج روفر",
    "rangerover": "رينج روفر",
    "range rover sport": "رينج روفر سبورت",
    "range rover vogue": "رينج روفر فوج",
    "range rover velar": "رينج روفر فيلار",
    "range rover evoque": "رينج روفر إيفوك",
    "discovery": "ديسكفري",
    "discovery sport": "ديسكفري سبورت",
    "defender": "ديفندر",
    "freelander": "فريلاندر",
    "lr2": "LR2",
    "lr3": "LR3",
    "lr4": "LR4",

    "jaguar": "جاجوار",
    "xf": "XF",
    "xj": "XJ",
    "xe": "XE",
    "xk": "XK",
    "f-pace": "F-Pace",
    "f-pace": "F-Pace",
    "e-pace": "E-Pace",
    "i-pace": "I-Pace",
    "f-type": "F-Type",
    "s-type": "S-Type",
    "x-type": "X-Type",

    "volvo": "فولفو",
    "s40": "S40",
    "s60": "S60",
    "s70": "S70",
    "s80": "S80",
    "s90": "S90",
    "v40": "V40",
    "v50": "V50",
    "v60": "V60",
    "v70": "V70",
    "v90": "V90",
    "xc40": "XC40",
    "xc60": "XC60",
    "xc70": "XC70",
    "xc90": "XC90",
    "c30": "C30",
    "c70": "C70",
    "ex30": "EX30",
    "ex90": "EX90",

    "peugeot": "بيجو",
    "106": "106",
    "107": "107",
    "108": "108",
    "206": "206",
    "207": "207",
    "208": "208",
    "301": "301",
    "306": "306",
    "307": "307",
    "308": "308",
    "405": "405",
    "406": "406",
    "407": "407",
    "408": "408",
    "508": "508",
    "2008": "2008",
    "3008": "3008",
    "4007": "4007",
    "4008": "4008",
    "5008": "5008",
    "partner": "بارتنر",
    "expert": "إكسبيرت",
    "boxer": "بوكسر",
    "rifter": "ريفتير",
    "traveller": "ترافلر",
    "landtrek": "لاندتريك",

    "citroen": "سيتروين",
    "c1": "C1",
    "c2": "C2",
    "c3": "C3",
    "c4": "C4",
    "c5": "C5",
    "c6": "C6",
    "c-elysee": "C إليزيه",
    "elysee": "إليزيه",
    "ds3": "DS3",
    "ds4": "DS4",
    "ds5": "DS5",
    "berlingo": "بيرلينجو",
    "saxo": "ساكسو",
    "xsara": "إكسارا",
    "picasso": "بيكاسو",
    "c3 aircross": "C3 إيركروس",
    "c5 aircross": "C5 إيركروس",
    "jumper": "جامبر",
    "jumpy": "جامبي",

    "fiat": "فيات",
    "uno": "أونو",
    "punto": "بونتو",
    "grand punto": "جراند بونتو",
    "panda": "باندا",
    "tipo": "تيبو",
    "500": "500",
    "500x": "500X",
    "500l": "500L",
    "500e": "500E",
    "bravo": "برافو",
    "linea": "لينيا",
    "doblo": "دوبلو",
    "fiorino": "فيورينو",
    "ducato": "دوكاتو",
    "talento": "تالينتو",
    "freemont": "فريمونت",
    "multipla": "مولتيبلا",
    "qubo": "كوبو",
    "fullback": "فولباك",

    "skoda": "سكودا",
    "fabia": "فابيا",
    "octavia": "أوكتافيا",
    "superb": "سوبيرب",
    "rapid": "رابيد",
    "scala": "سكالا",
    "karoq": "كاروك",
    "kodiaq": "كودياك",
    "kamiq": "كاميك",
    "yeti": "يتي",
    "roomster": "رومستر",

    "seat": "سيات",
    "ibiza": "إبيزا",
    "leon": "ليون",
    "toledo": "توليدو",
    "cordoba": "كوردوبا",
    "arona": "أرونا",
    "ateca": "أتيكا",
    "tarraco": "تاراكو",
    "alhambra": "ألهامبرا",

    "mini": "ميني كوبر",
    "mini cooper": "ميني كوبر",
    "cooper": "كوبر",
    "clubman": "كلوبمان",
    "countryman": "كانتريمان",
    "paceman": "بيس مان",
    "convertible": "كونفرتيبل",

    "porsche": "بورش",
    "911": "911",
    "cayenne": "كايين",
    "macan": "ماكان",
    "panamera": "باناميرا",
    "taycan": "تايكان",
    "boxster": "بوكستر",
    "cayman": "كايمن",

    "rolls royce": "رولز رويس",
    "rolls-royce": "رولز رويس",
    "phantom": "فانتوم",
    "ghost": "جوست",
    "wraith": "رايث",
    "dawn": "داون",
    "cullinan": "كولينان",
    "bentley": "بنتلي",
    "continental": "كونتيننتال",
    "continental gt": "كونتيننتال GT",
    "flying spur": "فلاينج سبير",
    "bentayga": "بنتايجا",
    "mulsanne": "مولسان",

    "tesla": "تسلا",
    "model s": "موديل S",
    "model 3": "موديل 3",
    "model x": "موديل X",
    "model y": "موديل Y",
    "cybertruck": "سايبرتراك",

    "byd": "بي واي دي",
    "build your dreams": "بي واي دي",
    "chery": "شيري",
    "geely": "جيلي",
    "haval": "هافال",
    "great wall": "جريت وول",
    "greatwall": "جريت وول",
    "mg": "إم جي",
    "saic": "سايك",
    "changan": "شانجان",
    "jetour": "جيتور",
    "exeed": "إكسيد",
    "gac": "جي إيه سي",
    "jac": "جاك",
    "dongfeng": "دونغ فينغ",
    "dfsk": "DFSK",
    "foton": "فوتون",
    "baic": "بايك",
    "bestune": "بيستون",
    "hongqi": "هونشي",
    "lynk & co": "لينك آند كو",
    "lynkco": "لينك آند كو",
    "tank": "تانك",
    "zeekr": "زيكر",
    "li auto": "لي أوتو",
    "nio": "نيو",
    "xpeng": "إكس بينج",
    "leapmotor": "ليب موتور",
    "neta": "نيتا",
    "seres": "سيريس",
    "soueast": "ساوايست",
    "kaiyi": "كايي",
    "jac motors": "جاك",
    "maxus": "ماكسوس",
    "wuling": "ولينغ",
    "lifan": "ليفان",
    "changan deepal": "شانجان ديبال",
    "deepal": "ديبال",
    "dayun": "دايون",
    "zotye": "زوتي",
    "hafei": "هافي",
    "brilliance": "بريليانس",
    "faw": "فاو",
    "chery exeed": "شيري إكسيد",
    "soueast": "ساوايست",
    "baojun": "باوجون",
    "roewe": "رووي",
    "ora": "أورا",
    "denza": "دينزا",
    "fangchengbao": "فانغ تشنغ باو",

    "f3": "F3",
    "f5": "F5",
    "f6": "F6",
    "f7": "F7",
    "f0": "F0",
    "s6": "S6",
    "s7": "S7",
    "song": "سونج",
    "song plus": "سونج بلس",
    "song pro": "سونج برو",
    "tang": "تانج",
    "qin": "كين",
    "q in": "كين",
    "han": "هان",
    "yuan": "يوان",
    "yuan plus": "يوان بلس",
    "dolphin": "دولفين",
    "seal": "سيل",
    "seagull": "سيجول",
    "atto 3": "أتو 3",
    "atto3": "أتو 3",
    "destroyer 05": "ديستروير 05",
    "king": "كينج",
    "shark": "شارك",

    "qq": "QQ",
    "qq6": "QQ6",
    "a1": "A1",
    "a3": "A3",
    "a5": "A5",
    "arrizo 3": "أريزو 3",
    "arrizo 5": "أريزو 5",
    "arrizo 6": "أريزو 6",
    "arrizo 7": "أريزو 7",
    "arrizo 8": "أريزو 8",
    "tiggo": "تيجو",
    "tiggo 2": "تيجو 2",
    "tiggo 3": "تيجو 3",
    "tiggo 4": "تيجو 4",
    "tiggo 5": "تيجو 5",
    "tiggo 7": "تيجو 7",
    "tiggo 8": "تيجو 8",
    "tiggo 9": "تيجو 9",
    "e5": "E5",
    "fulwin": "فولوين",
    "karry": "كاري",

    "emgrand": "إمجراند",
    "emgrand 7": "إمجراند 7",
    "emgrand x7": "إمجراند X7",
    "coolray": "كولراي",
    "atlas": "أطلس",
    "boyue": "بويي",
    "monjaro": "مونجارو",
    "tugella": "توجيلا",
    "geometry": "جيومتري",
    "geometry c": "جيومتري C",
    "okavango": "أوكافانجو",
    "starray": "ستارراي",
    "preface": "بريفيس",
    "panda mini": "باندا ميني",

    "h6": "H6",
    "h2": "H2",
    "h4": "H4",
    "h5": "H5",
    "h7": "H7",
    "h9": "H9",
    "jolion": "جوليون",
    "big dog": "بيج دوج",
    "dagou": "داجو",
    "m6": "M6",
    "f7": "F7",
    "f7x": "F7X",
    "dargo": "دارجو",
    "cool dog": "كول دوج",
    "ora good cat": "أورا جود كات",
    "poer": "بوير",
    "wingle": "وينجل",
    "cannon": "كانون",
    "steed": "ستيد",

    "mg3": "MG3",
    "mg5": "MG5",
    "mg6": "MG6",
    "mg7": "MG7",
    "mg zs": "MG ZS",
    "mg hs": "MG HS",
    "zs": "ZS",
    "hs": "HS",
    "rx5": "RX5",
    "rx8": "RX8",
    "one": "ONE",
    "gt": "GT",
    "cyberster": "سايبرستر",

    "alsvin": "ألسفين",
    "eado": "إيدو",
    "uni-t": "UNI-T",
    "uni-k": "UNI-K",
    "uni-v": "UNI-V",
    "cs15": "CS15",
    "cs35": "CS35",
    "cs55": "CS55",
    "cs75": "CS75",
    "cs85": "CS85",
    "cs95": "CS95",
    "hunter": "هنتر",
    "kaicene": "كايسين",
    "benni": "بيني",

    "x70": "X70",
    "x70 plus": "X70 بلس",
    "x90": "X90",
    "x90 plus": "X90 بلس",
    "dashing": "داشينج",
    "t1": "T1",
    "t2": "T2",
    "traveller": "ترافيلر",
    "shanhai": "شانهاي",

    "txl": "TXL",
    "lx": "LX",
    "vx": "VX",
    "rx": "RX",
    "exlantix": "إكسلانتيكس",

    "gs3": "GS3",
    "gs4": "GS4",
    "gs5": "GS5",
    "gs8": "GS8",
    "empow": "إمباو",
    "emkoo": "إمكو",
    "gn6": "GN6",
    "gn8": "GN8",
    "aion": "آيون",
    "aion y": "آيون Y",
    "aion s": "آيون S",
    "aion v": "آيون V",

    "j2": "J2",
    "j3": "J3",
    "j4": "J4",
    "j5": "J5",
    "j6": "J6",
    "j7": "J7",
    "s2": "S2",
    "s3": "S3",
    "s4": "S4",
    "s5": "S5",
    "s7": "S7",
    "t6": "T6",
    "t8": "T8",
    "t9": "T9",
    "sunray": "صن راي",
    "refine": "ريفين",

    "aeolus": "إيولوس",
    "fengon": "فينجون",
    "glory 330": "جلوري 330",
    "glory 500": "جلوري 500",
    "glory 580": "جلوري 580",
    "glory  ix5": "جلوري IX5",
    "ix5": "IX5",
    "ix7": "IX7",
    "rich": "ريتش",
    "sokon": "سوكون",
    "df 6": "DF6",
    "captain": "كابتن",

    "x25": "X25",
    "x35": "X35",
    "x55": "X55",
    "x7": "X7",
    "bj40": "BJ40",
    "bj60": "BJ60",
    "bj80": "BJ80",
    "eu5": "EU5",
    "foton tunland": "فوتون تونلاند",
    "tunland": "تونلاند",
    "view": "فيو",
    "savana": "سافانا",
    "t5": "T5",
    "v80": "V80",
    "v90": "V90",
    "g10": "G10",
    "g50": "G50",
    "d90": "D90",
    "t60": "T60",
    "t70": "T70",
    "t90": "T90",
    "deliver 9": "دليفَر 9",

    "ssangyong": "سانج يونج",
    "kg mobility": "كي جي موبيليتي",
    "korando": "كوراندو",
    "tivoli": "تيفولي",
    "rexton": "ريكستون",
    "actyon": "أكتيون",
    "chairman": "تشيرمان",
    "chairmain": "تشيرمان",
    "musso": "موسو",
    "kyron": "كايرون",
    "rodius": "روديوس",
    "torres": "توريس",

    "alfa romeo": "ألفا روميو",
    "alfa": "ألفا روميو",
    "giulietta": "جوليتا",
    "giulia": "جوليا",
    "stelvio": "ستيلفيو",
    "tonale": "تونالي",
    "maserati": "مازيراتي",
    "ghibli": "جيبلي",
    "levante": "ليفانتي",
    "quattroporte": "كواتروبورتي",
    "ferrari": "فيراري",
    "lamborghini": "لامبورجيني",
    "aventador": "أفينتادور",
    "huracan": "هوراكان",
    "urus": "أوروس",
    "mclaren": "ماكلارين",
    "aston martin": "أستون مارتن",
    "infiniti": "إنفينيتي",
    "q30": "Q30",
    "q50": "Q50",
    "q60": "Q60",
    "q70": "Q70",
    "qx30": "QX30",
    "qx50": "QX50",
    "qx60": "QX60",
    "qx70": "QX70",
    "qx80": "QX80",
    "acura": "أكيورا",
    "mdx": "MDX",
    "rdx": "RDX",
    "tlx": "TLX",
    "rlx": "RLX",
    "buick": "بويك",
    "encore": "إنكور",
    "envision": "إنفيجن",
    "enclave": "إنكليف",
    "regal": "ريجال",
    "lacrosse": "لاكروس",
    "cadillac": "كاديلاك",
    "escalade": "إسكاليد",
    "xt4": "XT4",
    "xt5": "XT5",
    "xt6": "XT6",
    "cts": "CTS",
    "ats": "ATS",
    "ct5": "CT5",
    "dts": "DTS",
    "lincoln": "لينكولن",
    "navigator": "نافيجيتور",
    "aviator": "أفياتور",
    "corsair": "كورساير",
    "nautilus": "نوتيلوس",
    "mkz": "MKZ",
    "mkt": "MKT",
    "mkx": "MKX",
    "infiniti": "إنفينيتي",

    "hino": "هينو",
    "hino 300": "هينو 300",
    "hino 500": "هينو 500",
    "hino 700": "هينو 700",
    "man": "مان",
    "scania": " سكانيا",
    "iveco": "إيفيكو",
    "daf": "داف",
    "renault trucks": "شاحنات رينو",
    "volvo trucks": "شاحنات فولفو",
    "mercedes trucks": "شاحنات مرسيدس",
    "fuso canter": "فوسو كانتر",
    "fuso fighter": "فوسو فايتر",
    "fuso super great": "فوسو سوبر جريت",
    "ud trucks": "يو دي",
    "nissan diesel": "نيسان ديزل",
    "isuzu truck": "شاحنة إيسوزو",

    "lf": "LF",
    "nf": "NF",
    "yf": "YF",
    "md": "MD",
    "tg": "TG",
    "hg": "HG",
    "dh": "DH",
    "cn7": "CN7",
    "ad": "AD",
    "rb": "RB",
    "hd": "HD",
    "j2": "J2",
    "j3": "J3",
    "j4": "J4",
    "j5": "J5",
    "j6": "J6",
    "j7": "J7",
    "grand": "جراند",
    "Pickup": "بيك أب",

}
FUZZY_MATCH_THRESHOLD = 0.75


def _translate_car_name(name):
 
    if not name:
        return ""

    text = str(name).strip()
    if not text:
        return ""

    original_words = [w for w in re.split(r"\s+", text) if w]
    if not original_words:
        return ""

    filtered_words = [w for w in original_words if not w.isdigit()]
    if filtered_words:
        original_words = filtered_words

    keys_list = list(CAR_NAMES_AR.keys())

    for word_orig in reversed(original_words):
        word = word_orig.lower()

        if word in CAR_NAMES_AR:
            return CAR_NAMES_AR[word]

        if len(word) <= 3:
            continue

        best_match = difflib.get_close_matches(
            word, keys_list, n=1, cutoff=FUZZY_MATCH_THRESHOLD
        )
        if best_match:
            return CAR_NAMES_AR[best_match[0]]

    return original_words[-1]




def _load_tariffs():
    global _TARIFFS_CACHE
    if "_TARIFFS_CACHE" in globals() and _TARIFFS_CACHE is not None:
        return _TARIFFS_CACHE

    candidates = [
        os.path.join(settings.BASE_DIR, "static", "data","tariffs.json"),
        os.path.join(settings.BASE_DIR, "staticfiles", "data", "tariffs.json"),
        os.path.join(settings.STATIC_ROOT or "", "tariffs.json"),
    ]
    for path in candidates:
        if path and os.path.exists(path):
            try:
                with open(path, "r", encoding="utf-8") as fh:
                    data = json.load(fh)
                if isinstance(data, list):
                    _TARIFFS_CACHE = [
                        {"code": str(item.get("code", "")).strip(),
                         "tax": float(item.get("tax", 0) or 0)}
                        for item in data
                        if item.get("code")
                    ]
                    return _TARIFFS_CACHE
            except Exception:
                import logging
                logging.getLogger(__name__).exception("Failed to load tariffs.json")
    _TARIFFS_CACHE = []
    return _TARIFFS_CACHE


def _is_arabic_car_description(text: str) -> bool:
    if not text:
        return False
    has_arabic = any("\u0600" <= ch <= "\u06FF" for ch in text)
    has_latin = any("a" <= ch.lower() <= "z" for ch in text)
    return has_arabic and not has_latin


def _build_reverse_car_map() -> dict:


    reverse = {}
    for en_name, ar_name in (CAR_NAMES_AR or {}).items():
        ar = (ar_name or "").strip()
        en = (en_name or "").strip()
        if ar and en:
            reverse[ar] = en

    return reverse

_REVERSE_CAR_MAP_CACHE = None


def _get_reverse_car_map() -> dict:
    global _REVERSE_CAR_MAP_CACHE
    if _REVERSE_CAR_MAP_CACHE is None:
        _REVERSE_CAR_MAP_CACHE = _build_reverse_car_map()
    return _REVERSE_CAR_MAP_CACHE


def _translate_car_description(description: str) -> str:

    if not description:
        return description

    text = description.strip()

    if not _is_arabic_car_description(text):
        return text

    reverse_map = _get_reverse_car_map()

    result = text
    for ar, en in sorted(reverse_map.items(), key=lambda x: -len(x[0])):
        result = result.replace(ar, en)

    result = "".join(ch for ch in result if not ("\u0600" <= ch <= "\u06FF"))
    result = " ".join(result.split()).strip()

    return result or text    



def log(user, message):
    from .models import Activelog
    try:
        Activelog.objects.create(
            notes=message,
            created_by=user if user and user.is_authenticated else None,
        )
    except Exception:
        pass 

def _first_n_words(text, n=3):
    
    if not text:
        return ""
    words = str(text).split()
    return " ".join(words[:n])



def _detect_goods_kind(description):

    if not description:
        return "بضاعة"

    text = str(description).lower()

    car_keywords = [
        "car", "cars",                 
        "vehicle", "vehicles",       
        "automobile", "automobiles",   
        "truck", "trucks",             
        "bus", "buses",                
    ]

    for kw in car_keywords:
        if kw in text:
            return "سيارات"

    return "بضاعة"

def _to_decimal(val, default=Decimal("0.00")):
    if val is None:
        return default
    s = str(val).replace(",", "").strip()
    if not s:
        return default
    try:
        return Decimal(s)
    except InvalidOperation:
        return default


def _to_int(val, default=None):
    if val is None:
        return default
    s = str(val).strip()
    if not s:
        return default
    try:
        return int(float(s))
    except ValueError:
        return default


def _parse_date_or_none(date_str):
    if not date_str:
        return None
    s = str(date_str).strip()
    for fmt in ("%Y-%m-%d", "%d/%m/%Y", "%d-%m-%Y", "%m/%d/%Y", "%b. %d, %Y", "%d %b %Y"):
        try:
            return datetime.strptime(s, fmt).date()
        except ValueError:
            continue
    return None


def _set_ocr_status(bill: ShipmentBillOfLading, status_value: str, save: bool = False):
    if hasattr(bill, "ocr_status"):
        bill.ocr_status = status_value
        if save:
            bill.save(update_fields=["ocr_status", "updated_at"])


def _extract_doc_and_pattern(file_path: str):
    engine = SharedExtractionEngine(
        tesseract_cmd=TESSERACT_CMD if os.path.exists(TESSERACT_CMD) else None,
        always_run_ocr=True,
    )
    doc_data = engine.extract_pdf(file_path)
    classification, res = process_document(doc_data)
    return classification, res


def _build_items_from_result(bill: ShipmentBillOfLading, res, final_pkgs=None):

    items = []

    if res and getattr(res, "vehicles", None):
        for idx, v in enumerate(res.vehicles, start=1):
            v_name_raw = (getattr(v, "vehicle_name", "") or "").strip()
            v_vin_raw = (getattr(v, "vin", "") or "").strip()
            v_container_raw = (getattr(v, "container_no", "") or "").strip()
            

                
            v_name = _translate_car_name(v_name_raw)

            v_vin_tail = v_vin_raw[-6:] if v_vin_raw else ""

            if v_name and v_vin_tail:
                combined_desc = f"{v_name}, {v_vin_tail}"
            else:
                combined_desc = v_name or v_vin_tail

            items.append({
                "key": f"veh-{idx}-{v_vin_tail or 'row'}",
                "description": combined_desc,
                "container_number":v_container_raw
            })
        return items

    goods_desc = (getattr(res, "goods_description", "") or "").strip() if res else ""
    if not goods_desc:
        goods_desc = (bill.goods_kind or "").strip()

    if goods_desc:
        items.append({
            "key": f"bill-{bill.pk}-main",
            "description": goods_desc,
            "container_number": "", 
        })

    return items


def _save_containers_from_extraction(bill, extraction_result):

    if extraction_result is None:
        return 0

    if isinstance(extraction_result, list):
        raw_containers = extraction_result
    elif isinstance(extraction_result, dict):
        raw_containers = extraction_result.get("containers") or []
    else:
        raw_containers = getattr(extraction_result, "containers", None) or []

    if not isinstance(raw_containers, list):
        return 0

    bill.containers.all().delete()
    seen = set()
    saved = 0

    for c in raw_containers:
        if c is None:
            continue

        if isinstance(c, dict):
            container_no = c.get("container_no") or c.get("container_number") or ""
            raw_type = c.get("size_type") or c.get("container_type") or ""
        else:
            container_no = (
                getattr(c, "container_no", None)
                or getattr(c, "container_number", None)
                or ""
            )
            raw_type = (
                getattr(c, "size_type", None)
                or getattr(c, "container_type", None)
                or ""
            )

        container_no = str(container_no).strip().upper()
        if not container_no or container_no in seen:
            continue
        seen.add(container_no)

        container_type = str(raw_type).strip() if raw_type else ""

        ShipmentContainer.objects.create(
            bill_of_lading=bill,
            container_number=container_no,
            container_type=container_type,
        )
        saved += 1

    return saved

def _run_bl_extraction_and_populate(bill: ShipmentBillOfLading):
    if not bill.original_file:
        return None, {}

    file_path = bill.original_file.path
    if not os.path.exists(file_path):
        _set_ocr_status(
            bill,
            getattr(ShipmentBillOfLading.OCRStatus, "FAILED", "failed"),
            save=True,
        )
        return None, {"error": "ملف البوليصة غير موجود على القرص"}

    _set_ocr_status(
        bill,
        getattr(ShipmentBillOfLading.OCRStatus, "PROCESSING", "processing"),
        save=True,
    )

    try:
        classification, res = _extract_doc_and_pattern(file_path)

        calc_pkgs = sum(
            _to_int(c.packages, 0) for c in res.containers if c.packages
        )
        calc_weight = sum(
            _to_decimal(c.gross_weight_kg, Decimal("0.00"))
            for c in res.containers
            if c.gross_weight_kg
        )

        printed_pkgs = _to_int(getattr(res, "total_packages", None))
        printed_weight = _to_decimal(
            getattr(res, "total_gross_weight_kg", None), Decimal("0.00")
        )

        final_pkgs = (
            printed_pkgs if (printed_pkgs is not None and printed_pkgs > 0)
            else calc_pkgs
        )

        vehicles_count = len(getattr(res, "vehicles", None) or [])
        if (final_pkgs is None or final_pkgs <= 0) and vehicles_count > 0:
            final_pkgs = vehicles_count

        final_weight = printed_weight if printed_weight > 0 else calc_weight
        if res.bl_number:
            bill.bill_number = res.bl_number
        if res.shipper:
            bill.shipper = _first_n_words(res.shipper, 3)[:255]
        if res.consignee:
            bill.consignee = _first_n_words(res.consignee, 3)[:255]
        if res.vessel:
            bill.vessel_name = res.vessel[:255]
        if res.voyage:
            bill.voyage_number = res.voyage[:100]
        if res.goods_description:
            bill.goods_kind = _detect_goods_kind(res.goods_description)
        if res.port_of_loading:
            bill.port_of_loading = res.port_of_loading[:255]
        if res.port_of_discharge:
            bill.port_of_discharge = _normalize_port_name(res.port_of_discharge)

        parsed_dt = _parse_date_or_none(res.shipment_date)
        if parsed_dt:
            bill.shipment_date = parsed_dt

        if final_weight > 0:
            bill.total_weigth = final_weight
        if final_pkgs is not None and final_pkgs > 0:
            bill.total_packages = final_pkgs

        extracted_items = _build_items_from_result(
            bill, res, final_pkgs=final_pkgs
        )

        _set_ocr_status(
            bill,
            getattr(ShipmentBillOfLading.OCRStatus, "PROCESSED", "processed"),
            save=False,
        )
        bill.save()

        try:
            _save_containers_from_extraction(bill, res)
        except Exception as exc:
            import logging
            logging.getLogger(__name__).exception(
                "Save containers failed for bill %s: %s", bill.pk, exc
            )

        meta = {
            "pattern": classification.pattern_id,
            "confidence": classification.confidence,
            "items": extracted_items,
            "validation": res.validation,
        }
        return res, meta

    except Exception as exc:
        _set_ocr_status(
            bill,
            getattr(ShipmentBillOfLading.OCRStatus, "FAILED", "failed"),
            save=False,
        )
        bill.notes = f"{bill.notes}\n[خطأ استخراج]: {exc}".strip()
        bill.save()
        return None, {"error": str(exc)}



def _to_decimal_or_none(value):
    if value in (None, "", "-"):
        return None
    try:
        return Decimal(str(value))
    except (InvalidOperation, ValueError, TypeError):
        return None

def _create_or_update_commercial_invoice(bill, items_payload, post_data=None,percentage=None, coasts=None, total_value_with_costs=None, tariff_clause="", tax_category=None, tax_amount=None):

    if not bill.shipment_id:
        return

    post_data = post_data or {}
    invoice_number = bill.bill_number or f"BL-{bill.pk}"

    usd_total_value = _to_decimal_or_none(post_data.get("usd_total_value"))
    exchange_rate = _to_decimal_or_none(post_data.get("exchange_rate"))

    lyd_total_value = None
    if usd_total_value is not None and exchange_rate is not None:
        lyd_total_value = (usd_total_value * exchange_rate).quantize(Decimal("0.001"))

    storage_location = (post_data.get("storage_location") or "").strip()
    if not storage_location:
        storage_location = (bill.port_of_discharge or "").strip()

    invoice, _ = CommercialInvoice.objects.get_or_create(
        bill_of_lading=bill,
        defaults={
            "shipment_id": bill.shipment_id,
            "invoice_number": invoice_number,
            "supplier_name": bill.shipper or "",
            "customer_name":bill.consignee or "",
            "invoice_date": bill.shipment_date,
            "origin_country": bill.created_country or "",
            "notes": f"تم إنشاؤها تلقائياً من بوليصة الشحن رقم {bill.bill_number}",
        },
    )

    update_fields = []
    if usd_total_value is not None:
        invoice.usd_total_value = usd_total_value
        update_fields.append("usd_total_value")
    if exchange_rate is not None:
        invoice.exchange_rate = exchange_rate
        update_fields.append("exchange_rate")
    if lyd_total_value is not None:
        invoice.lyd_total_value = lyd_total_value
        update_fields.append("lyd_total_value")
    if storage_location:
        invoice.storage_location = storage_location
        update_fields.append("storage_location")
    
    if update_fields:
        invoice.save(update_fields=update_fields)
    invoice.percentage = percentage if percentage is not None else invoice.percentage
    invoice.coasts = coasts
    invoice.total_value_with_costs = total_value_with_costs
    invoice.tariff_clause = tariff_clause
    invoice.tax_category = tax_category if tax_category is not None else invoice.tax_category
    invoice.tax_amount = tax_amount
    invoice.save(update_fields=[
    "percentage", "coasts", "total_value_with_costs",
    "tariff_clause", "tax_category", "tax_amount", "updated_at",
])
    invoice.items.all().delete()
    for it in items_payload:
        description = (it.get("description") or "").strip()
        if not description:
            continue
        CommercialInvoiceItem.objects.create(
            invoice=invoice,
            item_name=description,
            container_number=(it.get("container_number") or "").strip(), 
        )




from decimal import Decimal, ROUND_HALF_UP


from django.utils import timezone
from django.utils.dateparse import parse_date


ZERO = Decimal('0')

CURRENCIES = [
    ('LYD', 'دينار', 'total_invoice_amount', 'lyd_debt_balance'),
    ('USD', 'دولار', 'usd_total_invoice_amount', 'usd_debt_balance'),
    ('EUR', 'يورو', 'eur_total_invoice_amount', 'eur_debt_balance'),
]
NAMES = {code: name for code, name, _, _ in CURRENCIES}


def money(value):
    value = Decimal(value).quantize(Decimal('0.01'), ROUND_HALF_UP)
    text = f'{value:,.2f}'
    return text[:-3] if text.endswith('.00') else text


def payment_currency(payment):
    return payment.wallet.currency


def shipment_description(shipment):
    return f'تخليص ملف رقم ({shipment.file_number})'


def payment_description(payment):
    parts = [f'دفعة - إيصال {payment.receipt_number}']
    if payment.notes.strip():
        parts.append(payment.notes.strip())
    return ' - '.join(parts)


def _label(balance):
    if balance > 0:
        return 'عليه'
    if balance < 0:
        return 'له'
    return 'خالص'


def build_statement(customer, date_from=None, date_to=None):
    
    entries = {code: [] for code, *_ in CURRENCIES}
    received = {} 
    for shipment in customer.shipment_files.all():
        day = timezone.localtime(shipment.created_at).date()
        for code, _, invoice_field, _ in CURRENCIES:
            amount = getattr(shipment, invoice_field) or ZERO
            if amount:
                entries[code].append({
                    'date': day,
                    'sort': (day, 0, shipment.created_at),
                    'description': shipment_description(shipment),
                    'debit': amount,
                    'credit': ZERO,
                })

    for payment in customer.payments.select_related('wallet'):
        day = timezone.localtime(payment.payment_date).date()
        currency = payment_currency(payment)
        entries[currency].append({
            'date': day,
            'sort': (day, 1, payment.payment_date),
            'description': payment_description(payment),
            'debit': ZERO,
            'credit': payment.amount,
        })
        if (not date_from or day >= date_from) and (not date_to or day <= date_to):
            received[currency] = received.get(currency, ZERO) + payment.amount

    sections = []
    for code, name, _, balance_field in CURRENCIES:
        opening = total_debit = total_credit = ZERO
        rows = []
        balance = ZERO
        everything = ZERO  
        for entry in sorted(entries[code], key=lambda e: e['sort']):
            delta = entry['debit'] - entry['credit']
            everything += delta
            if date_to and entry['date'] > date_to:
                continue
            balance += delta
            if date_from and entry['date'] < date_from:
                opening = balance
                continue
            total_debit += entry['debit']
            total_credit += entry['credit']
            rows.append({
                'date': entry['date'],
                'description': entry['description'],
                'debit': money(entry['debit']) if entry['debit'] else '',
                'credit': money(entry['credit']) if entry['credit'] else '',
                'balance': money(balance),
            })

        current = getattr(customer, balance_field) or ZERO
        sections.append({
            'code': code,
            'name': name,
            'rows': rows,
            'opening': money(opening),
            'has_opening': bool(opening),
            'total_debit': money(total_debit),
            'total_credit': money(total_credit),
            'closing': money(abs(balance)),
            'closing_label': _label(balance),
            'current': money(abs(current)),
            'current_label': _label(current),
            'computed': money(everything),
            'stored': money(current),
            'mismatch': everything != current,
            'show_table': bool(rows or opening),
        })

    return {
        'sections': sections,
        'received': [
            {'name': NAMES.get(code, code), 'amount': money(total)}
            for code, total in received.items()
        ],
    }




def _date_param(request, name):
    try:
        return parse_date(request.GET.get(name, ''))
    except ValueError: 
        return None


