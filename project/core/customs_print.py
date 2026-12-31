"""
توليد PDF للإقرار الجمركي (البيانات فقط) للطباعة على النموذج الورقي المطبوع مسبقاً.

المتطلبات:
    pip install reportlab arabic-reshaper python-bidi

الإعدادات الاختيارية في settings.py:
    CUSTOMS_PRINT_FONT = BASE_DIR / 'static/fonts/Cairo-Regular.ttf'   # أي خط عربي TTF
    CUSTOMS_PRINT_OFFSET = {1: {'x': 0, 'y': 0}, 2: {'x': 0, 'y': 0}}  # بالملم لضبط الطابعة
    CUSTOMS_FORM_BACKGROUNDS = {1: '.../declaration_p1.png', 2: '.../declaration_p2.png'}  # لوضع المعايرة
"""
import io
import re
from datetime import date, datetime
from decimal import Decimal
from pathlib import Path

import arabic_reshaper
from bidi.algorithm import get_display
from django.conf import settings
from django.utils import timezone
from reportlab.lib.units import mm
from reportlab.pdfbase import pdfmetrics
from reportlab.pdfbase.ttfonts import TTFont
from reportlab.pdfgen import canvas

from . import customs_print_config as cfg

FONT_NAME = 'CustomsFont'
_font_ready = False
_ARABIC_RE = re.compile(r'[\u0600-\u06FF]')


# ------------------------------------------------------------------ أدوات
def _ensure_font():
    global _font_ready
    if _font_ready:
        return
    path = getattr(settings, 'CUSTOMS_PRINT_FONT', None) or (
        Path(settings.BASE_DIR) / 'static' / 'fonts' / 'Cairo-Regular.ttf'
    )
    pdfmetrics.registerFont(TTFont(FONT_NAME, str(path)))
    _font_ready = True


def pick(obj, *names, default=''):
    """يرجع أول قيمة موجودة وغير فارغة من أسماء الحقول (تدعم a.b.c). لا يفشل إذا الحقل غير موجود."""
    for name in names:
        cur = obj
        for part in name.split('.'):
            if cur is None:
                break
            cur = getattr(cur, part, None)
            if callable(cur):
                try:
                    cur = cur()
                except TypeError:
                    cur = None
        if cur not in (None, ''):
            return cur
    return default


def fmt(v, places=3):
    if v in (None, ''):
        return ''
    if isinstance(v, (datetime, date)):
        return v.strftime('%d/%m/%Y')
    if isinstance(v, (Decimal, float)):
        return f'{v:,.{places}f}'
    return str(v)


def _num(v):
    try:
        return Decimal(str(v))
    except Exception:
        return Decimal('0')


def _shape(text):
    text = str(text)
    if _ARABIC_RE.search(text):
        return get_display(arabic_reshaper.reshape(text))
    return text


def _offset(page_no):
    off = getattr(settings, 'CUSTOMS_PRINT_OFFSET', {}).get(page_no, {})
    return off.get('x', 0), off.get('y', 0)


def _put(c, page_no, spec, text, label=None, calibrate=False):
    x_px, y_px, w_px, size = spec
    ox, oy = _offset(page_no)
    kx = cfg.A4_W_MM / cfg.PAGE_W_PX
    ky = cfg.A4_H_MM / cfg.PAGE_H_PX
    x = (x_px * kx + ox) * mm
    y = (cfg.A4_H_MM - y_px * ky + oy) * mm
    w = w_px * kx * mm

    if calibrate:
        c.saveState()
        c.setStrokeColorRGB(1, 0, 0)
        c.setLineWidth(0.4)
        c.rect(x - w, y - 1 * mm, w, 4 * mm)
        if label:
            c.setFillColorRGB(1, 0, 0)
            c.setFont(FONT_NAME, 5)
            c.drawString(x - w + 0.3 * mm, y + 3.2 * mm, str(label))
        c.restoreState()

    if text in (None, ''):
        return
    txt = _shape(text)
    while size > 5 and pdfmetrics.stringWidth(txt, FONT_NAME, size) > w:
        size -= 0.5
    c.setFont(FONT_NAME, size)
    c.drawRightString(x, y, txt)


def _background(c, page_no, calibrate):
    if not calibrate:
        return
    path = getattr(settings, 'CUSTOMS_FORM_BACKGROUNDS', {}).get(page_no)
    if path and Path(path).exists():
        c.drawImage(str(path), 0, 0, width=cfg.A4_W_MM * mm, height=cfg.A4_H_MM * mm)


# ------------------------------------------------------------------ تجميع البيانات
ITEM_SOURCES = {
    'packages': ('packages_marks', 'packages', 'package_marks'),
    'description': ('item_name',),
    'gross': ('gross_weight',),
    'net': ('net_weight',),
    'stat': ('stat_number', 'statistical_number', 'hs_code'),
    'density': ('apparent_density', 'density'),
    'pref_tariff': ('preferential_tariff',),
    'value': ('value_lyd', 'lyd_value', 'total_value', 'value'),
    'costs': ('costs', 'coasts'),
    'total': ('total_value_with_costs', 'total_with_costs'),
    'tariff': ('tariff_clause',),
    'tax_cat': ('tax_category',),
    'tax_amount': ('tax_amount',),
}


def build_header(s):
    bills = list(s.bills_of_lading.all())
    invs = list(s.commercial_invoices.all())
    b = bills[0] if bills else None
    i = invs[0] if invs else None
    items_count = sum(inv.items.count() for inv in invs)

    usd_total = sum((_num(x.usd_total_value) for x in invs), Decimal('0'))
    lyd_total = sum((_num(x.lyd_total_value) for x in invs), Decimal('0'))
    tax_total = sum((_num(x.tax_amount) for x in invs), Decimal('0'))
    packages_total = sum((_num(x.total_packages) for x in bills), Decimal('0'))

    h = {
        '1': pick(s, 'declaration_number'),
        'date': fmt(pick(s, 'declaration_date')),
        'office': pick(s, 'customs_office_code', 'office_code'),
        '2': 'توريد نهائي',
        '3': 1,
        '4': s.copeis_count,
        '5': s.customs_computer_number,
       '6': len(bills),
        '7': pick(s, 'customer.full_name'),
        '8': pick(i, 'supplier_name') or pick(b, 'shipper'),
        '9': pick(s, 'customer.address' ,default='بنغازي') ,
        '10': pick(i, 'origin_country') or pick(b, 'created_country'),
        '11': pick(s, 'goods_source', 'source_country') or pick(i, 'origin_country'),
        '12': pick(i, 'origin_country') or pick(b, 'created_country'),
        '13': 'مكتب الأمير للتخليص الجمركي/نفسه',
        '14': pick(s, 'assigned_to'),
        '15': pick(b, 'vessel_name'),
        '16': pick(s, 'vessel_nationality'),
        '17': pick(b, 'port_of_loading'),
        '18': pick(b, 'port_of_discharge'),
        '19': pick(b, 'goods_kind'),
        '20': fmt(pick(s, 'expected_delivery_date')),
        '21': pick(i, 'storage_location'),
        '22': pick(b, 'bill_number'),
        '23': pick(s, 'credit_bank', default='         '),
        '23b': pick(s, 'credit_number', default='        '),
        '24': pick(s, 'purchase_method'),
        '25': fmt(usd_total if usd_total else 0, 2),
        '26':  'دولار',
        '27': fmt(pick(i, 'exchange_rate'), 3),
        '28': fmt(lyd_total if lyd_total else '', 3),
        '29': pick(s, 'exemption_number'),
        '30': pick(s, 'transit_type'),
        '31': pick(s, 'transit_vehicle_number'),
        '32': 'بنغازي',
        '33': 'بنغازي',
        '34': pick(s, 'seals_count'),
        '35': 'بنغازي',
        '36': pick(s, 'attached_docs_count'),
        '37': pick(s, 'attached_docs_codes'),
        '38': pick(s, 'product_type_code'),
        '39': pick(s, 'contracting_party'),
        '40': pick(s, 'contract_number'),
        '41': ' ',
        '44b': 'كجم',
 
        '46': pick(s, 'customer.census_number', default='78512'),
        '54': 'نفسه',
        '54b': pick(s, 'declared_at'),
        
        '64': pick(s, 'statement_number'),
        '65': fmt(packages_total, 0) if packages_total else '',
        '66': pick(s, 'items_serial', default=''),
        '67': pick(s, 'guarantee_value'),
        '68': pick(s, 'guarantee_type'),
        '69': pick(s, 'guarantee_duration'),
        '70': pick(s, 'guarantee_reason'),
        '71': pick(s, 'guarantee_receipt_number'),
        '72': pick(s, 'tax_receipt_number'),
        '73': fmt(pick(s, 'fine_amount')),
        '74': pick(s, 'fine_receipt_number'),
    }

    # الضرائب والرسوم 55 - 63
    #tax_sources = {
    
    #    '55': ('import_tax',), '56': ('municipal_fees',), '57': ('charity_fees',),
     #   '58': ('supply_service_fees',), '59': ('consumption_tax',), '60': ('storage_fees',),
      #  '61': ('other_fees',), '62': ('stamp_tax',),
    #}
    #total = Decimal('0')
    #for k, names in tax_sources.items():
    #    v = pick(s, *names)
    #    if k == '55' and v == '' and tax_total:
    #        v = tax_total
    #    h[k] = fmt(v) if v != '' else ''
     #   total += _num(v)
    return h, bills, invs

ITEMS_PER_LINE_MAX = 6
CHARS_P1 = {'packages': 26, 'description': 72}     # ميزانية الحروف في السطر (الصفحة الأولى)
CHARS_SUPP = {'packages': 30, 'description': 58}   # الإقرار المكمل
SUPP_NOTE = ' حسب الاقرار المكمل'


def _take_lines(names, budget, n_lines, sep=' - '):
    names = [str(n).strip() for n in names if str(n).strip()]
    lines, i = [], 0
    while i < len(names) and len(lines) < n_lines:
        cur = [names[i]]; i += 1
        while (i < len(names) and len(cur) < ITEMS_PER_LINE_MAX
               and len(sep.join(cur + [names[i]])) <= budget):
            cur.append(names[i]); i += 1
        lines.append(sep.join(cur))
    return lines, names[i:]

def _fmt_container_type(t):
    t = (t or '').strip()
    m = re.search(r'\d+', t)
    return f'{m.group()} قدم' if m else t


def _container_summary(containers):
    counts = {}
    for c in containers:
        t = _fmt_container_type(getattr(c, 'container_type', ''))
        counts[t] = counts.get(t, 0) + 1
    parts = [f"{n} {'حاوية' if n == 1 else 'حاويات'} {t}".strip() for t, n in counts.items()]
    return ' و '.join(parts)


def _goods_count(bills):
    total = int(sum((_num(x.total_packages) for x in bills), Decimal('0')))
    kind = (pick(bills[0], 'goods_kind') if bills else '') or ''
    if 'سيار' in kind:
        unit = 'سيارة' if total == 1 else 'سيارات'
    else:
        unit = 'طرد' if total == 1 else 'طرود'
    return f'{total} {unit}' if total else ''



def _content_lines(containers, items, is_cars, chars):
    conts = [str(c.container_number).strip() for c in containers if str(c.container_number).strip()]
    if not is_cars:                       # بضاعة: أرقام الحاويات فقط
        lines, _ = _take_lines(conts, chars['packages'], 10 ** 6)
        return [{'packages': ln, 'description': ''} for ln in lines]

    groups = {c: [] for c in conts}       # سيارات: رقم الحاوية وأمامه سياراتها
    for it in items:
        key = (getattr(it, 'container_number', '') or '').strip()
        groups.setdefault(key, []).append(it.item_name)
    out = []
    for cnum, names in groups.items():
        lines, _ = _take_lines(names, chars['description'], 10 ** 6)
        if not lines:
            lines = ['']
        for k, ln in enumerate(lines):
            out.append({'packages': cnum if k == 0 else '', 'description': ln})
    return out

def build_table1(bills, invs, p1_rows, supp_rows):
    containers = [c for bl in bills for c in bl.containers.all()]
    items = [it for inv in invs for it in inv.items.all()]
    kind = (pick(bills[0], 'goods_kind') if bills else '') or ''
    is_cars = 'سيار' in kind

    desc = pick(bills[0], 'goods_description') if bills else ''
    total_w = sum((_num(x.total_weigth) for x in bills), Decimal('0'))
    count_num, _, count_unit = _goods_count(bills).partition(' ')
    main = [{'packages': _container_summary(containers), 'description': desc,
             'gross': total_w if total_w else '', 'net': count_num}]

    supp_pages = []
    lines = _content_lines(containers, items, is_cars, CHARS_P1)
    if len(lines) <= p1_rows - 1:
        main.extend(lines)                 # يتسع في الصفحة الأولى
    else:
        main.append({'packages': SUPP_NOTE})   # لا يُكتب شيء في الأولى، والكل في المكمل
        lines = _content_lines(containers, items, is_cars, CHARS_SUPP)
        supp_pages = [lines[i:i + supp_rows] for i in range(0, len(lines), supp_rows)]

    if len(main) == 1:
        main.append({})
    main[1]['net'] = count_unit
    return main, supp_pages


def build_table2(invs):
    return [{'value': inv.lyd_total_value, 'costs': inv.coasts, 'total': inv.total_value_with_costs,
             'tariff': inv.tariff_clause, 'tax_cat': inv.tax_category, 'tax_amount': inv.tax_amount}
            for inv in invs]

def build_lines(bills, invs):
    """سطر لكل صنف. القيم غير الموجودة على الصنف تؤخذ من الفاتورة (على أول صنف فقط حتى لا تتكرر)."""
    b = bills[0] if bills else None
    lines = []
    for inv in invs:
        first_in_inv = True
        for item in inv.items.all():
            line = {k: pick(item, *names) for k, names in ITEM_SOURCES.items()}
            if first_in_inv:
                line['value'] = line['value'] or pick(inv, 'lyd_total_value')
                line['costs'] = line['costs'] or pick(inv, 'coasts')
                line['total'] = line['total'] or pick(inv, 'total_value_with_costs')
                line['tariff'] = line['tariff'] or pick(inv, 'tariff_clause')
                line['tax_cat'] = line['tax_cat'] or pick(inv, 'tax_category')
                line['tax_amount'] = line['tax_amount'] or pick(inv, 'tax_amount')
            first_in_inv = False
            lines.append(line)
    if lines and b:
        if not lines[0]['packages']:
            lines[0]['packages'] = pick(b, 'total_packages')
        if not lines[0]['gross']:
            lines[0]['gross'] = pick(b, 'total_weigth')
    return lines


# ------------------------------------------------------------------ الرسم
def _draw_table(c, page_no, cols, first_base, pitch, rows, lines, calibrate, label_map):
    for r in range(cfg_rows := rows):
        base = first_base + pitch * r
        line = lines[r] if r < len(lines) else {}
        for key, (xr, w, size) in cols.items():
            val = line.get(key, '')
            if key in ('value', 'costs', 'total', 'tax_amount'):
                val = fmt(val, 3)
            elif key in ('gross', 'net', 'weight'):
                val = fmt(val, 2)
            else:
                val = fmt(val)
            _put(c, page_no, (xr, base, w, size), val,
                 label=label_map.get(key) if r == 0 else None, calibrate=calibrate)


P1_T1_LABELS = {'packages': '42', 'description': '43', 'gross': '44', 'net': '45',  'density': '47'}
P1_T2_LABELS = {'value': '48', 'costs': '49', 'total': '50', 'tariff': '51', 'tax_cat': '52', 'tax_amount': '53'}
SUPP_LABELS = {'packages': '42', 'description': '43', 'weight': 'وزن', 'stat': 'إحصاء', 'pref_tariff': 'تفض.',
               'value': '48', 'costs': '49', 'total': '50', 'tariff': '51', 'tax_cat': '52', 'tax_amount': '53'}


def build_declaration_pdf(shipment, calibrate=False):
    _ensure_font()
    h, bills, invs = build_header(shipment)
    lines = build_lines(bills, invs)

    buf = io.BytesIO()
    c = canvas.Canvas(buf, pagesize=(cfg.A4_W_MM * mm, cfg.A4_H_MM * mm))
    c.setTitle(f'declaration-{shipment.file_number}')

    # ---- الصفحة 1
    _background(c, 1, calibrate)
    for key, spec in cfg.PAGE1_FIELDS.items():
        _put(c, 1, spec, h.get(key, ''), label=key, calibrate=calibrate)
    if not h['date']:
        pass  # التاريخ يُترك فارغاً ليُكتب يدوياً إن لم يوجد
    page1_lines = lines[:cfg.PAGE1_ROWS]
    _draw_table(c, 1, cfg.PAGE1_T1, cfg.PAGE1_T1_FIRST_BASE, cfg.PAGE1_T1_PITCH,
                cfg.PAGE1_ROWS, page1_lines, calibrate, P1_T1_LABELS)
    _draw_table(c, 1, cfg.PAGE1_T2, cfg.PAGE1_T2_FIRST_BASE, cfg.PAGE1_T2_PITCH,
                cfg.PAGE1_ROWS, page1_lines, calibrate, P1_T2_LABELS)
    c.showPage()

    # ---- الإقرارات المكملة للأصناف الزائدة
    rest = lines[cfg.PAGE1_ROWS:]
    chunks = [rest[i:i + cfg.SUPP_ROWS] for i in range(0, len(rest), cfg.SUPP_ROWS)]
    if calibrate and not chunks:
        chunks = [[]]  # اعرض الصفحة المكملة في المعايرة دائماً
    for chunk in chunks:
        _background(c, 2, calibrate)
        for key, spec in cfg.SUPP_FIELDS.items():
            src = {'number': '1'}.get(key, key)
            _put(c, 2, spec, h.get(src, ''), label=key, calibrate=calibrate)
        # الوزن في المكمل: القائم إن وجد
        for ln in chunk:
            ln['weight'] = ln.get('gross') or ln.get('net')
        _draw_table(c, 2, cfg.SUPP_T1, cfg.SUPP_T1_FIRST_BASE, cfg.SUPP_T1_PITCH,
                    cfg.SUPP_ROWS, chunk, calibrate, SUPP_LABELS)
        _draw_table(c, 2, cfg.SUPP_T2, cfg.SUPP_T2_FIRST_BASE, cfg.SUPP_T2_PITCH,
                    cfg.SUPP_ROWS, chunk, calibrate, SUPP_LABELS)
        c.showPage()

    c.save()
    return buf.getvalue()
