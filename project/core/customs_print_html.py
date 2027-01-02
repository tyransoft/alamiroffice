
import base64
from pathlib import Path

from django.conf import settings
from django.utils.html import escape
import threading
from . import customs_print_config as cfg
from .customs_print import (P1_T1_LABELS, P1_T2_LABELS, SUPP_LABELS,
                            build_header, build_table1, build_table2, fmt )


PT = 0.3528  
_ctx = threading.local()


def _geometry(preview):
    kx = cfg.PAPER_W_MM / cfg.PAGE_W_PX
    ky = cfg.PAPER_H_MM / cfg.PAGE_H_PX
    if preview:   
        return {'kx': kx, 'ky': ky, 'page_w': cfg.PAPER_W_MM, 'page_h': cfg.PAPER_H_MM, 'ox0': 0, 'oy0': 0}
    return {'kx': kx, 'ky': ky, 'page_w': cfg.PAGE_W_MM, 'page_h': cfg.PAGE_H_MM,
            'ox0': cfg.PAGE_ORIGIN_X_MM, 'oy0': cfg.PAGE_ORIGIN_Y_MM}

def _offset(page_no):
    off = getattr(settings, 'CUSTOMS_PRINT_OFFSET', {}).get(page_no, {})
    return off.get('x', 0), off.get('y', 0)


def _field(page_no, spec, text, label, calibrate):
    x_px, y_px, w_px, size = spec
    ox, oy = _offset(page_no)
    g = _ctx.geo
    width = w_px * g['kx']
    right = g['page_w'] - (x_px * g['kx'] - g['ox0']) - ox
    top = (y_px * g['ky'] - g['oy0']) - size * PT * 0.85 - oy
    text = '' if text in (None, '') else str(text)
    if not text and not calibrate:
        return ''
    cls = 'f cal' if calibrate else 'f'
    tag = f'<i>{escape(str(label))}</i>' if (calibrate and label) else ''
    return (f'<div class="{cls}" style="right:{right:.2f}mm;top:{top:.2f}mm;'
            f'width:{width:.2f}mm;font-size:{size}pt">{tag}<span>{escape(text)}</span></div>')


def _table(page_no, cols, first_base, pitch, rows, lines, calibrate, labels):
    out = []
    for r in range(rows):
        base = first_base + pitch * r
        line = lines[r] if r < len(lines) else {}
        for key, (xr, w, size) in cols.items():
            val = line.get(key, '')
            if key in ('value', 'costs', 'total', 'tax_amount'):
                val = fmt(val, 3)
            elif key in ('gross', 'net', 'weight', 'tax_cat'):
                val = fmt(val, 2)
            else:
                val = fmt(val)
            out.append(_field(page_no, (xr, base, w, size), val,
                              labels.get(key) if r == 0 else None, calibrate))
    return ''.join(out)


FORMS_DIR = Path(__file__).resolve().parent / 'customs_forms'
_bg_cache = {}


def _bg_src(page_no):
    """صورة النموذج: من settings.CUSTOMS_FORM_BACKGROUND_URLS إن وُجد، وإلا من مجلد customs_forms بجانب هذا الملف."""
    url = getattr(settings, 'CUSTOMS_FORM_BACKGROUND_URLS', {}).get(page_no)
    if url:
        return url
    if page_no not in _bg_cache:
        f = FORMS_DIR / f'p{page_no}.jpg'
        _bg_cache[page_no] = ('data:image/jpeg;base64,' + base64.b64encode(f.read_bytes()).decode()) if f.exists() else ''
    return _bg_cache[page_no]

def _bg_style(page_no):
    fr = getattr(cfg, 'FORM_FRAME_MM', {}).get(page_no)
    if not fr:
        return ''
    left, top, right, bottom = fr
    fx0, fy0, fx1, fy1 = cfg.FORM_FRAME_PX[page_no]
    iw, ih = cfg.FORM_IMG_SIZE
    sx = (cfg.PAPER_W_MM - left - right) / (fx1 - fx0)
    sy = (cfg.PAPER_H_MM - top - bottom) / (fy1 - fy0)
    return (f' style="inset:auto;left:{left - fx0 * sx:.2f}mm;top:{top - fy0 * sy:.2f}mm;'
            f'width:{iw * sx:.2f}mm;height:{ih * sy:.2f}mm"')

def _page(page_no, body, bg_mode):
    """bg_mode: None بدون خلفية، 'faded' للمعايرة، 'full' نموذج كامل مع البيانات."""
    bg = f'<img class="bg {bg_mode}" src="{escape(src)}"{_bg_style(page_no)}>'
    if bg_mode:
        src = _bg_src(page_no)
        if src:
            bg = f'<img class="bg {bg_mode}" src="{escape(src)}">'
    return f'<section class="page">{bg}{body}</section>'


CSS = """
@page { size: A4; margin: 0; }
* { box-sizing: border-box; }
html, body { margin: 0; padding: 0; background: #888; }
.page { position: relative; width: 210mm; height: 297mm; background: #fff;
        margin: 0 auto 8mm; overflow: hidden; page-break-after: always; }
.page:last-child { page-break-after: auto; }
.bg { position: absolute; inset: 0; width: 100%; height: 100%; }
.bg.faded { opacity: .45; }
.bg.full { opacity: 1; }
.f { position: absolute; direction: rtl; text-align: right; white-space: nowrap;
     line-height: 1.1; color: #000;
     font-family: "Cairo", "Tajawal", "Noto Kufi Arabic", "Segoe UI", Tahoma, sans-serif; font-weight: bold;}
.f.cal { outline: .2mm solid red; min-height: 4mm; }
.f.cal i { position: absolute; top: -2.6mm; right: 0; font: 5pt Arial; color: red; font-style: normal; }
.bar { position: fixed; top: 0; left: 0; right: 0; background: #222; color: #fff; padding: 8px 14px;
       font: 14px Tahoma, Arial; z-index: 9; direction: rtl; }
.bar button { font: inherit; padding: 4px 14px; margin-inline: 10px 24px; cursor: pointer; }
.bar a { color: #8cf; margin-inline-end: 8px; }
.bar + .wrap { padding-top: 48px; }
@media print {
  html, body { background: #fff; }
  .page { margin: 0; }
  .bar { display: none; }
  .bar + .wrap { padding-top: 0; }
}
"""

JS = """
document.querySelectorAll('.f span').forEach(function (s) {
  var box = s.parentElement, size = parseFloat(box.style.fontSize);
  while (s.getBoundingClientRect().width > box.clientWidth && size > 5) { size -= 0.5; box.style.fontSize = size + 'pt'; }
});
"""


def build_declaration_html(shipment, calibrate=False, form=False, boxes=False):
    """
    الوضع العادي: البيانات فقط (للطباعة على النموذج الجاهز).
    calibrate / form: النموذج كاملاً مع البيانات (للمعايرة وللطباعة على ورقة بيضاء).
    boxes=True      : يضيف مربعات حمراء بأرقام الخانات فوق النموذج (اختياري).
    """
    bg_mode = 'full' if (calibrate or form) else None
    if boxes:
        bg_mode = 'faded'

    _ctx.geo = _geometry(preview=bool(calibrate or form or boxes))    
    calibrate = boxes  
    missing = bool(bg_mode) and not _bg_src(1)
    h, bills, invs = build_header(shipment)
    t1_main, t1_supp = build_table1(bills, invs, cfg.PAGE1_ROWS, cfg.SUPP_T1_ROWS)
    t2 = build_table2(invs)
    t2_main, t2_rest = t2[:cfg.PAGE1_ROWS], t2[cfg.PAGE1_ROWS:]
    t2_supp = [t2_rest[i:i + cfg.SUPP_T2_ROWS] for i in range(0, len(t2_rest), cfg.SUPP_T2_ROWS)]
    n_supp = max(len(t1_supp), len(t2_supp))
    if calibrate and not n_supp:
        n_supp = 1                     
    h['4'] = 6
    pages = []
    body = ''.join(_field(1, spec, h.get(k, ''), k, calibrate) for k, spec in cfg.PAGE1_FIELDS.items())
    body += _table(1, cfg.PAGE1_T1, cfg.PAGE1_T1_FIRST_BASE, cfg.PAGE1_T1_PITCH, cfg.PAGE1_ROWS, t1_main, calibrate, P1_T1_LABELS)
    body += _table(1, cfg.PAGE1_T2, cfg.PAGE1_T2_FIRST_BASE, cfg.PAGE1_T2_PITCH, cfg.PAGE1_ROWS, t2_main, calibrate, P1_T2_LABELS)
    pages.append(_page(1, body, bg_mode))

    for j in range(n_supp):
        c1 = t1_supp[j] if j < len(t1_supp) else []
        c2 = t2_supp[j] if j < len(t2_supp) else []
        body = ''.join(_field(2, spec, h.get({'number': '1'}.get(k, k), ''), k, calibrate)
                       for k, spec in cfg.SUPP_FIELDS.items())
        body += _table(2, cfg.SUPP_T1, cfg.SUPP_T1_FIRST_BASE, cfg.SUPP_T1_PITCH, cfg.SUPP_T1_ROWS, c1, calibrate, SUPP_LABELS)
        body += _table(2, cfg.SUPP_T2, cfg.SUPP_T2_FIRST_BASE, cfg.SUPP_T2_PITCH, cfg.SUPP_T2_ROWS, c2, calibrate, SUPP_LABELS)
        pages.append(_page(2, body, bg_mode))
    g = _ctx.geo
    css = CSS.replace('__PW__', f"{g['page_w']:g}").replace('__PH__', f"{g['page_h']:g}")
    bar = ('<div class="bar">'
           
           '<button onclick="window.print()">طباعة</button> '
           
           + ('<br><b style="color:#f88">تنبيه: صور النموذج غير موجودة.ع   (p1.jpg و p2.jpg) '
              '</b>' if missing else '')
           + '</div>')
    return (f'<!doctype html><html lang="ar" dir="rtl"><head><meta charset="utf-8">'
            f'<title>إقرار {escape(str(shipment.file_number))}</title><style>{css}</style></head>'
            f'<body>{bar}<div class="wrap">{"".join(pages)}</div><script>{JS}</script></body></html>')
