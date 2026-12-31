from django.http import JsonResponse,HttpResponse,Http404
from django.shortcuts import render, redirect, get_object_or_404
from django.contrib.auth import login, logout, authenticate
from django.contrib.auth.decorators import login_required
from django.contrib import messages
import json

from django.urls import reverse
from .forms import *
from django.core.paginator import Paginator
from decimal import Decimal, InvalidOperation
from django.db.models import Q ,Sum, Count,ProtectedError
from django.views.decorators.csrf import csrf_exempt
from datetime import datetime, timedelta,time
from django.utils import timezone


from .utils import (_adjust_customer_debt, _build_items_from_result, _create_financial_tx, _create_or_update_commercial_invoice, _date_param, _extract_doc_and_pattern, _normalize_port_name, _reverse_payment_from_shipment_expenses, _run_bl_extraction_and_populate, _set_ocr_status, _to_decimal, _to_decimal,_translate_car_name, build_statement, filter_by_date, get_or_create_shipment_expense_category, 
                    log,_load_tariffs, _translate_car_description
                     ,_sync_shipment_expense_to_expense,_first_n_words,
                    TESSERACT_CMD,_apply_payment_to_shipment_expenses,_adjust_supplier_debt, sync_shipment_supplier_payment
                    
                    )

from django.views.decorators.cache import never_cache
from django.views.decorators.csrf import ensure_csrf_cookie
from django.shortcuts import render
from django.db import transaction
from django.views.decorators.http import require_GET, require_POST

import os
from django.conf import settings
from PIL import Image, ImageDraw, ImageFont
import io
from arabic_reshaper import reshape
from bidi.algorithm import get_display
import os, re
from PIL import ImageFont, features
from arabic_reshaper import reshape
from bidi.algorithm import get_display

ARABIC = re.compile(r"[\u0600-\u06FF]")

def draw_text(draw, xy, text, size=16):
    text = str(text).replace("\r", "")
    is_arabic = bool(ARABIC.search(text))
    has_raqm = features.check("raqm")
    font_name = "Cairo-Regular.ttf"
    options = {}

    if is_arabic:
        if has_raqm:
            options = {"direction": "rtl", "language": "ar", "align": "right"}
        else:
            font_name = "Amiri-Regular.ttf"
            text = "\n".join(get_display(reshape(line)) for line in text.split("\n"))

    path = os.path.join(settings.BASE_DIR, "static", "fonts", font_name)
    font = ImageFont.truetype(path, size)
    draw.text(xy, text, font=font, fill="black", **options)

def print_country_document(request,pk):
    invoice=CommercialInvoice.objects.get(shipment__pk=pk)
    items_text = "\n".join(
    invoice.items.values_list('item_name', flat=True))
    country = request.GET.get("country", "").lower().strip()
    ar =['saudi']
    description = invoice.bill_of_lading.goods_description or ""


    data = {
        "our_company": invoice.customer_name,#مستورد
        "recipient_company": invoice.supplier_name,#مصدر
        "description":description if country in ar else   items_text ,
        "total": f'{invoice.bill_of_lading.total_weigth} KG',
    }

    templates = {
        "uae": {
            "our_company": (100, 125),
            "recipient_company": (100, 35),
            "description": (100, 400),
            "total": (620, 400),
        },

        "turkey": {
            "our_company": (100, 320),
            "recipient_company": (100, 180),
            "description": (100, 600),
            "total": (600, 600),
        },

        "saudi": {
            "our_company": (450, 360),
            "recipient_company": (450, 250),
            "description": (600, 600),
            "total": (180, 600),
        },

        "usa": {
            "our_company": (100, 230),
            "recipient_company": (100, 330),
            "description": (230, 600),
            "total": (500, 600),
        },

        "india": {
            "our_company": (100, 250),
            "recipient_company": (100, 100),
            "description": (230, 500),
            "total": (570, 500),
        },

        "eur": {
            "our_company": (100, 160),
            "recipient_company": (100, 80),
            "description": (100, 430),
            "total": (580, 430),
        },

        "china": {
            "our_company": (100, 180),
            "recipient_company": (100, 80),
            "description": (210, 450),
            "total": (570, 450),
        },
    }


    if country not in templates:
        raise Http404("Document template not found")

    image_path = os.path.join(
        settings.BASE_DIR,
        "static",
        "documents",
        f"{country}.png"
    )

    if not os.path.exists(image_path):
        raise Http404("Template image not found")

    image = Image.open(image_path).convert("RGB")
    draw = ImageDraw.Draw(image)

     
    font_path = os.path.join(
        settings.BASE_DIR,
        "static",
        "fonts",
        "Cairo-Regular.ttf"
    )

    font = ImageFont.truetype(font_path, 16)


    positions = templates[country]

    for field_name, value in data.items():
        draw_text(draw, positions[field_name], value)
    pdf_buffer = io.BytesIO()

    image.save(
        pdf_buffer,
        format="PDF",
        resolution=300
    )

    pdf_buffer.seek(0)

    response = HttpResponse(
        pdf_buffer.getvalue(),
        content_type="application/pdf"
    )

    response["Content-Disposition"] = (
        f'inline; filename="{country}.pdf"'
    )

    return response



def _dec(v):
    return v if v is not None else Decimal('0')


def _parse_date(value):
    if not value:
        return None
    try:
        return datetime.strptime(value, '%Y-%m-%d').date()
    except (ValueError, TypeError):
        return None



def _day_start(d):
    value = datetime.combine(d, time.min)
    return timezone.make_aware(value) if settings.USE_TZ else value

@login_required
def dashboard(request):
    today = timezone.localdate()

    start_date = _parse_date(request.GET.get('start_date')) or today.replace(month=1, day=1)
    end_date = _parse_date(request.GET.get('end_date')) or today

    start_dt = _day_start(start_date)
    end_dt = _day_start(end_date + timedelta(days=1))

    shipments_qs = ShipmentFile.objects.filter(
        created_at__gte=start_dt,
        created_at__lt=end_dt,
    )

    shipments = list(shipments_qs.select_related('customer'))

    total_revenue = sum((_dec(s.total_invoice_amount) for s in shipments), Decimal('0'))

    general_expenses_qs = Expense.objects.filter(
        expense_date__gte=start_date,
        expense_date__lte=end_date,
    )

    total_expenses = _dec(general_expenses_qs.aggregate(s=Sum('amount'))['s'])

    total_profit = total_revenue - total_expenses
    profit_margin = Decimal('0')
    if total_revenue > 0:
        profit_margin = total_profit / total_revenue * 100

    cat_map = {}
    for row in general_expenses_qs.values('category__name').annotate(total=Sum('amount')).order_by():
        name = row['category__name'] or 'غير مصنف'
        cat_map[name] = cat_map.get(name, Decimal('0')) + _dec(row['total'])

    top_categories = sorted(
        [{'name': k, 'total': v} for k, v in cat_map.items()],
        key=lambda x: x['total'],
        reverse=True,
    )[:10]

    expense_rows = (
        ShipmentExpense.objects
        .filter(shipment__in=shipments_qs)
        .values('shipment_id')
        .annotate(total=Sum('total_amount'), comm=Sum('commission'))
        .order_by()
    )
    expense_by_shipment = {
        r['shipment_id']: _dec(r['total']) - _dec(r['comm'])
        for r in expense_rows
    }

    shipment_stats = []
    customer_map = {}

    for s in shipments:
        revenue = _dec(s.total_invoice_amount)
        expenses = expense_by_shipment.get(s.pk, Decimal('0'))
        profit = revenue - expenses

        shipment_stats.append({
            'shipment': s,
            'revenue': revenue,
            'expenses': expenses,
            'profit': profit,
            'margin': profit / revenue * 100 if revenue > 0 else Decimal('0'),
        })

        if s.customer_id is None:
            continue
        row = customer_map.setdefault(s.customer_id, {
            'customer': s.customer,
            'revenue': Decimal('0'),
            'expenses': Decimal('0'),
            'profit': Decimal('0'),
            'shipments_count': 0,
        })
        row['revenue'] += revenue
        row['expenses'] += expenses
        row['profit'] += profit
        row['shipments_count'] += 1

    customer_stats = list(customer_map.values())
    for row in customer_stats:
        row['margin'] = row['profit'] / row['revenue'] * 100 if row['revenue'] > 0 else Decimal('0')
    customer_stats.sort(key=lambda x: x['margin'], reverse=True)

    top_shipments = sorted(
        shipment_stats,
        key=lambda x: x['shipment'].created_at,
        reverse=True,
    )[:10]

    wallets = Wallets.objects.filter(is_active=True)
    total_treasury = _dec(wallets.aggregate(s=Sum('balance'))['s'])

    treasury_by_currency = {}
    treasury_cash = Decimal('0')
    treasury_bank = Decimal('0')
    treasury_by_kind_currency = {}

    for w in wallets:
        bal = _dec(w.balance)
        treasury_by_currency[w.currency] = treasury_by_currency.get(w.currency, Decimal('0')) + bal

        if w.kind == 'cash':
            treasury_cash += bal
        elif w.kind == 'bank':
            treasury_bank += bal

        if w.currency not in treasury_by_kind_currency:
            treasury_by_kind_currency[w.currency] = {
                'cash': Decimal('0'),
                'bank': Decimal('0'),
                'total': Decimal('0'),
            }
        treasury_by_kind_currency[w.currency][w.kind] += bal
        treasury_by_kind_currency[w.currency]['total'] += bal

    customer_payments_qs = CustomerPayment.objects.filter(
        payment_date__gte=start_dt,
        payment_date__lt=end_dt,
    ).select_related('wallet')

    total_paid_customers = _dec(
        customer_payments_qs.aggregate(s=Sum('amount'))['s']
    )

    customer_payments_by_currency = {}
    for p in customer_payments_qs:
        cur = p.wallet.currency if p.wallet else 'LYD'
        customer_payments_by_currency[cur] = (
            customer_payments_by_currency.get(cur, Decimal('0')) + _dec(p.amount)
        )


    context = {
        'start_date': start_date,
        'end_date': end_date,

        'total_invoices_revenue': total_revenue,
        'total_revenue': total_revenue,
        'total_general_expenses': total_expenses,
        'total_expenses': total_expenses,
        'total_profit': total_profit,
        'profit_margin': profit_margin,

        'top_categories': top_categories,
        'customer_stats': customer_stats,
        'top_shipments': top_shipments,

        'total_treasury': total_treasury,
        'treasury_by_currency': treasury_by_currency,
        'treasury_cash': treasury_cash,
        'treasury_bank': treasury_bank,
        'treasury_by_kind_currency': treasury_by_kind_currency,

        'total_shipments_count': len(shipments),
        'total_customers_count': Customer.objects.count(),
        'total_paid_customers': total_paid_customers,
        'customer_payments_by_currency': customer_payments_by_currency,

        'monthly_chart': _build_monthly_chart(shipments, general_expenses_qs),
    }
    return render(request, 'dashboard.html', context)

def _build_monthly_chart(shipments, general_expenses_qs):
    month_map = {}

    def bucket(d):
        return month_map.setdefault(
            d.strftime('%Y-%m'), {'revenue': Decimal('0'), 'expenses': Decimal('0')}
        )

    for s in shipments:
        created = s.created_at
        if timezone.is_aware(created):
            created = timezone.localtime(created)
        bucket(created)['revenue'] += _dec(s.total_invoice_amount)

    for expense_date, amount in general_expenses_qs.values_list('expense_date', 'amount'):
        bucket(expense_date)['expenses'] += _dec(amount)

    months = sorted(month_map)
    return {
        'labels': months,
        'revenues': [float(month_map[m]['revenue']) for m in months],
        'expenses': [float(month_map[m]['expenses']) for m in months],
    }


@login_required
def home(request):
    user = request.user
    if not request.user.is_authenticated:
        return redirect('user_login')
    else:  
        if user.is_accountant() or user.can_see_all_data():
            return redirect('dashboard')

@never_cache
@ensure_csrf_cookie
def login_view(request):
    if request.user.is_authenticated:
        return redirect('dashboard')
    if request.method == 'POST':
        form = LoginForm(request.POST)
        if form.is_valid():
            username = form.cleaned_data['username']
            password = form.cleaned_data['password']
            user = authenticate(request, username=username, password=password)
            if user and user.is_active:
                log(user,"قام المستخدم بتسجيل دخوله للنظام")

                login(request, user)
                if user.is_accountant() or user.can_see_all_data():
                  return redirect('dashboard')
           
            else:
                messages.error(request, 'اسم المستخدم أو كلمة المرور غير صحيحة')
    else:
        form = LoginForm()
    return render(request, 'accounts/login.html', {'form': form})

@login_required
def logout_view(request):
    log(request.user,"قام المستخدم بتسجيل خروجه من النظام")
    logout(request)
    return redirect('user_login')


@login_required
def users_list(request):
    if not request.user.can_see_all_data():
        messages.error(request, 'ليس لديك صلاحية للوصول لهذه الصفحة')
        return redirect('dashboard')
    users = CustomUser.objects.all().order_by('username')
    return render(request, 'accounts/users_list.html', {'users': users})


@login_required
def user_create(request):
    if not request.user.can_see_all_data():
        messages.error(request, 'ليس لديك صلاحية للوصول لهذه الصفحة')
        return redirect('dashboard')
    if request.method == 'POST':
        form = UserCreateForm(request.POST)
        if form.is_valid():
            user = form.save()
            log(request.user,f'{user.username}  انشاء مستخدم جديد باسم :')
    
            messages.success(request, f'تم إنشاء المستخدم {user.username} بنجاح')
            return redirect('users_list')
    else:
        form = UserCreateForm()
    return render(request, 'accounts/user_form.html', {'form': form, 'title': 'إضافة مستخدم جديد'})


@login_required
def user_edit(request, pk):
    if not request.user.can_see_all_data():
        messages.error(request, 'ليس لديك صلاحية للوصول لهذه الصفحة')
        return redirect('dashboard')
    user = get_object_or_404(CustomUser, pk=pk)
    if request.method == 'POST':
        form = UserEditForm(request.POST, instance=user)
        if form.is_valid():
            form.save()
            log(request.user,f'{user.username}  تعديل بيانات المستخدم :')

            messages.success(request, 'تم تحديث بيانات المستخدم بنجاح')
            return redirect('users_list')
    else:
        form = UserEditForm(instance=user)
    return render(request, 'accounts/user_form.html', {'form': form, 'title': 'تعديل المستخدم', 'user_obj': user})


@login_required
def user_delete(request, pk):
    if not request.user.is_main_admin():
        messages.error(request, 'غير مصرح لك بهذه العملية')
        return redirect('users_list')
    
    user = get_object_or_404(CustomUser, pk=pk)
    
    if user == request.user:
        messages.error(request, 'لا يمكنك حذف حسابك الخاص')
        return redirect('users_list')
    log(request.user,f'{user.username}حذف المستخدم :')

    user.delete()
    messages.success(request, f'تم حذف المستخدم {user.get_full_name() or user.username} بنجاح')
    return redirect('users_list')


@login_required
def treasury_overview(request):
    wallets = Wallets.objects.all().order_by('-created_at')

    totals_by_currency = (
        wallets.values('currency')
        .annotate(total=Sum('balance'))
        .order_by('currency')
    )
    cash_by_currency = (
        wallets.filter(kind='cash')
        .values('currency')
        .annotate(total=Sum('balance'))
        .order_by('currency')
    )
    bank_by_currency = (
        wallets.filter(kind='bank')
        .values('currency')
        .annotate(total=Sum('balance'))
        .order_by('currency')
    )

    def to_dict(qs):
        return {row['currency']: row['total'] for row in qs}

    totals_map = to_dict(totals_by_currency)
    cash_map   = to_dict(cash_by_currency)
    bank_map   = to_dict(bank_by_currency)

    currency_summary = [
        {
            'code': code,
            'label': label,
            'total': totals_map.get(code, 0),
            'cash': cash_map.get(code, 0),
            'bank': bank_map.get(code, 0),
        }
        for code, label in Wallets.Currency_CHOICES
    ]

    recent_transactions = (
        FinancialTransaction.objects
        .select_related('wallet', 'created_by')
        .order_by('-created_at')[:10]
    )

    context = {
        'wallets': wallets,
        'currency_summary': currency_summary,   
        'recent_transactions': recent_transactions,
    }
    return render(request, 'treasury/overview.html', context)


@login_required
def wallet_create(request):
    if request.method == 'POST':
        form = WalletForm(request.POST)
        if form.is_valid():
            wallet = form.save(user=request.user)
            log(request.user,f'  انشاء محفظة جديدة باسم {wallet.name}')

            messages.success(request, f'تم إنشاء المحفظة "{wallet.name}" بنجاح.')
            return redirect('treasury_overview')
        else:
            messages.error(request, 'يرجى تصحيح الأخطاء أدناه.')
    else:
        form = WalletForm()

    return render(request, 'treasury/wallet_form.html', {'form': form, 'title': 'إضافة محفظة جديدة'})

@login_required
def wallet_add_balance(request, pk):
    wallet = get_object_or_404(Wallets, pk=pk)

    if request.method == 'POST':
        amount_raw = request.POST.get('amount', '').strip()
        description = request.POST.get('description', '').strip()

        try:
            amount = Decimal(amount_raw)
        except (InvalidOperation, ValueError):
            messages.error(request, 'المبلغ غير صالح')
            return redirect('wallet_add_balance', pk=wallet.pk)

        if amount <= 0:
            messages.error(request, 'المبلغ يجب أن يكون أكبر من صفر')
            return redirect('wallet_add_balance', pk=wallet.pk)

        with transaction.atomic():
            wallet.balance = (wallet.balance or Decimal('0')) + amount
            wallet.save(update_fields=['balance', 'updated_at'])

            FinancialTransaction.objects.create(
                wallet=wallet,
                transaction_type='income',
                amount=amount,
                description=description or 'إضافة رصيد',
                created_by=request.user,
            )

        messages.success(
            request,
            f'تم إضافة {amount} إلى محفظة «{wallet.name}». الرصيد الجديد: {wallet.balance}'
        )
        log(request.user,  f' إضافة {amount} إلى محفظة «{wallet.name}». الرصيد الجديد: {wallet.balance}'
                 '  مع انشاء حركة مالية للعملية'
            )
        return redirect('treasury_overview')

    return render(request, 'treasury/wallet_add_balance.html', {
        'wallet': wallet,
        'title': 'إضافة رصيد للمحفظة',
    })

@login_required
def wallet_transaction(request, wallet_id):
    wallet = get_object_or_404(Wallets, pk=wallet_id)

    if request.method == 'POST':
        form = WalletTransactionForm(request.POST)
        if form.is_valid():
            t_type = form.cleaned_data['transaction_type']
            amount = form.cleaned_data['amount']
            description = form.cleaned_data.get('description', '')

            if t_type == 'expense' and wallet.balance < amount:
                form.add_error('amount', f'الرصيد غير كافٍ. المتاح: {wallet.balance}')
            else:
                with transaction.atomic():
                    if t_type == 'income':
                        wallet.balance += amount
                    else:
                        wallet.balance -= amount
                    wallet.save(update_fields=['balance'])

                    FinancialTransaction.objects.create(
                        wallet=wallet,
                        transaction_type=t_type,
                        amount=amount,
                        description=description,
                        created_by=request.user,
                    )
                action_label = 'إضافة رصيد إلى' if t_type == 'income' else 'خصم رصيد من'
                messages.success(request, f'تم {action_label} محفظة "{wallet.name}" بمبلغ {amount}.')
                log(request.user,f'تم {action_label} محفظة "{wallet.name}" بمبلغ {amount}.')

                return redirect('treasury_overview')
    else:
        form = WalletTransactionForm()

    return render(request, 'treasury/wallet_transaction.html', {
        'form': form,
        'wallet': wallet,
        'title': f'حركة مالية - {wallet.name}'
    })

@login_required
def wallet_activate(request, pk):
    wallet = get_object_or_404(Wallets, pk=pk)

    
    if wallet.is_active:
        wallet.is_active = False
        wallet.save()
        messages.success(request, f'تم تعطيل المحفظة "{wallet.name}" بنجاح.')
        log(request.user, f' تعطيل المحفظة "{wallet.name}" .')
        
    else:
        wallet.is_active = True
        wallet.save()
        messages.success(request, f'تم تفعيل المحفظة "{wallet.name}" بنجاح.')
        log(request.user,f' تفعيل المحفظة "{wallet.name}" .')

    return redirect('treasury_overview')
 

@login_required
def wallet_transfer(request):
    if request.method == 'POST':
        form = WalletTransferForm(request.POST)
        if form.is_valid():
            from_wallet = form.cleaned_data['from_wallet']
            to_wallet = form.cleaned_data['to_wallet']
            amount = form.cleaned_data['amount']
            notes = form.cleaned_data.get('notes', '').strip()

            if from_wallet.currency != to_wallet.currency:
                form.add_error(
                    None,
                    f'لا يمكن التحويل بين محافظ بعملات مختلفة: '
                    f'"{from_wallet.name}" ({from_wallet.get_currency_display()}) '
                    f'و "{to_wallet.name}" ({to_wallet.get_currency_display()}).'
                )
            else:
                with transaction.atomic():
                    from_wallet.balance -= amount
                    from_wallet.save(update_fields=['balance'])

                    to_wallet.balance += amount
                    to_wallet.save(update_fields=['balance'])

                    FinancialTransaction.objects.create(
                        wallet=from_wallet,
                        transaction_type='expense',
                        amount=amount,
                        description=f'{notes} - تحويل إلى محفظة: {to_wallet.name}',
                        created_by=request.user,
                    )
                    FinancialTransaction.objects.create(
                        wallet=to_wallet,
                        transaction_type='income',
                        amount=amount,
                        description=f'{notes} - تحويل من محفظة: {from_wallet.name}',
                        created_by=request.user,
                    )

                messages.success(
                    request,
                    f'تم نقل مبلغ {amount} {from_wallet.get_currency_display()} '
                    f'من "{from_wallet.name}" إلى "{to_wallet.name}".'
                )
                log(request.user,
                    
                    f'تم نقل مبلغ {amount} {from_wallet.get_currency_display()} '
                    f'من "{from_wallet.name}" إلى "{to_wallet.name}".'
                    
                    )

                return redirect('treasury_overview')
    else:
        form = WalletTransferForm()

    return render(request, 'treasury/wallet_transfer.html', {
        'form': form,
        'title': 'نقل رصيد بين المحافظ',
    })


@login_required
def wallet_edit(request, pk):
    wallet = get_object_or_404(Wallets, pk=pk)

    if request.method == 'POST':
        form = WalletEditForm(request.POST, instance=wallet)
        if form.is_valid():
            form.save()
            messages.success(request, 'تم تعديل المحفظة بنجاح')
            log(request.user,f'تعديل بيانات المحفظة {form.cleaned_data["name"]}')
            return redirect('treasury_overview')
    else:
        form = WalletEditForm(instance=wallet)

    return render(request, 'treasury/wallet_form.html', {
        'form': form,
        'title': 'تعديل محفظة',
        'wallet': wallet,         
        'is_edit': True,
    })

@login_required
def transactions_list(request):
    qs = (
        FinancialTransaction.objects
        .select_related('wallet', 'created_by')
        .order_by('-created_at')
    )

    form = TransactionFilterForm(request.GET or None)

    if form.is_valid():
        wallet = form.cleaned_data.get('wallet')
        currency = form.cleaned_data.get('currency')      
        t_type = form.cleaned_data.get('transaction_type')
        user = form.cleaned_data.get('user')
        date_from = form.cleaned_data.get('date_from')
        date_to = form.cleaned_data.get('date_to')

        if wallet:
            qs = qs.filter(wallet=wallet)
        if currency:                                       
            qs = qs.filter(wallet__currency=currency)
        if t_type:
            qs = qs.filter(transaction_type=t_type)
        if user:
            qs = qs.filter(created_by=user)
        qs = filter_by_date(qs, "created_at", date_from, date_to)

    summary_qs = (
        qs.values('wallet__currency')
        .annotate(
            income=Sum('amount', filter=Q(transaction_type='income')),
            expense=Sum('amount', filter=Q(transaction_type='expense')),
        )
        .order_by('wallet__currency')
    )

    labels = dict(Wallets.Currency_CHOICES)
    summary_by_currency = []
    for row in summary_qs:
        code = row['wallet__currency']
        income = row['income'] or 0
        expense = row['expense'] or 0
        summary_by_currency.append({
            'code': code,
            'label': labels.get(code, code),
            'income': income,
            'expense': expense,
            'net': income - expense,
        })

    paginator = Paginator(qs, 20)
    page_number = request.GET.get('page', 1)
    page_obj = paginator.get_page(page_number)

    context = {
        'form': form,
        'page_obj': page_obj,
        'transactions': page_obj.object_list,
        'total_count': qs.count(),
        'summary_by_currency': summary_by_currency,   
        'has_filters': any([
            request.GET.get('wallet'),
            request.GET.get('currency'),              
            request.GET.get('transaction_type'),
            request.GET.get('user'),
            request.GET.get('date_from'),
            request.GET.get('date_to'),
        ]),
    }
    return render(request, 'treasury/transactions_list.html', context)

@login_required
def customers_list(request):
    qs = Customer.objects.select_related('created_by').all()

    q = request.GET.get('q', '').strip()
    status = request.GET.get('status', '')
    has_debt = request.GET.get('has_debt', '')

    if q:
        qs = qs.filter(Q(full_name__icontains=q) | Q(phone__icontains=q))
    if status == 'active':
        qs = qs.filter(is_active=True)
    elif status == 'inactive':
        qs = qs.filter(is_active=False)
    if has_debt == 'yes':
        qs = qs.filter(Q(lyd_debt_balance__gt=0) | Q(usd_debt_balance__gt=0))
    elif has_debt == 'no':
        qs = qs.filter(lyd_debt_balance=0, usd_debt_balance=0)

    totals = qs.aggregate(
        lyd=Sum('lyd_debt_balance'),
        usd=Sum('usd_debt_balance'),
        eur=Sum('eur_debt_balance')
    )

    context = {
        'customers': qs,
        'total_lyd_debt': totals['lyd'] or Decimal('0'),
        'total_usd_debt': totals['usd'] or Decimal('0'),
        'total_eur_debt': totals['eur'] or Decimal('0'),

        'q': q, 'status': status, 'has_debt': has_debt,
    }
    return render(request, 'customers/customers_list.html', context)


def _dec(value):
    return value if value is not None else Decimal('0')


@login_required
def customer_payment_list(request):
    qs = CustomerPayment.objects.select_related(
        'customer', 'wallet', 'created_by'
    ).order_by('-payment_date', '-created_at')

    customer_id = request.GET.get('customer') or ''
    wallet_id   = request.GET.get('wallet') or ''
    date_from   = request.GET.get('date_from') or ''
    date_to     = request.GET.get('date_to') or ''
    q           = (request.GET.get('q') or '').strip()

    if customer_id:
        qs = qs.filter(customer_id=customer_id)

    if wallet_id:
        qs = qs.filter(wallet_id=wallet_id)

    qs = filter_by_date(qs, "created_at", date_from, date_to)

    if q:
        qs = qs.filter(
            Q(receipt_number__icontains=q) |
            Q(notes__icontains=q) |
            Q(customer__full_name__icontains=q)
        )

    totals = qs.aggregate(total_amount=Sum('amount'))
    total_amount = _dec(totals.get('total_amount'))
    payments_count = qs.count()

    paginator = Paginator(qs, 25)
    page_obj = paginator.get_page(request.GET.get('page'))

    customers = Customer.objects.all().only('id', 'full_name').order_by('full_name')
    wallets = Wallets.objects.all().only('id', 'name', 'currency')

    params = request.GET.copy()
    params.pop('page', None)
    querystring = params.urlencode()

    context = {
        'page_obj': page_obj,
        'total_amount': total_amount,
        'payments_count': payments_count,
        'customers': customers,
        'wallets': wallets,
        'filters': {
            'customer': customer_id,
            'wallet': wallet_id,
            'date_from': date_from,
            'date_to': date_to,
            'q': q,
        },
        'querystring': querystring,
    }
    return render(request, 'customers/payment_list.html', context)


@login_required
def customer_detail(request, pk):
    customer = get_object_or_404(Customer, pk=pk)

    shipments = ShipmentFile.objects.filter(customer=customer)
    shipments_count = shipments.count()

    payments_qs = CustomerPayment.objects.filter(customer=customer)
    total_paid = _dec(payments_qs.aggregate(s=Sum('amount'))['s'])
    payments_count = payments_qs.count()

    total_invoices_revenue = _dec(
        shipments.aggregate(s=Sum('total_invoice_amount'))['s']
    )

    expenses_qs = ShipmentExpense.objects.filter(shipment__customer=customer)

    total_commission = _dec(
        expenses_qs.aggregate(s=Sum('commission'))['s']
    )

    total_expenses_no_commission = _dec(
        expenses_qs.aggregate(s=Sum('due_amount'))['s']
    )
    expenses_count = expenses_qs.count()

    total_revenue = total_invoices_revenue 

    total_expenses = total_expenses_no_commission

    total_profit = total_revenue - total_expenses

    profit_margin = Decimal('0')
    if total_revenue > 0:
        profit_margin = (total_profit / total_revenue) * Decimal('100')

    lyd_debt = _dec(customer.lyd_debt_balance)
    usd_debt = _dec(customer.usd_debt_balance)
    eur_debt = _dec(customer.eur_debt_balance)

    recent_shipments = shipments.order_by('-created_at')[:10]
    recent_payments = payments_qs.select_related('wallet').order_by('-payment_date')[:10]

    context = {
        'customer': customer,

        'shipments_count': shipments_count,
        'recent_shipments': recent_shipments,

        'total_paid': total_paid,
        'payments_count': payments_count,
        'recent_payments': recent_payments,

        'total_invoices_revenue': total_invoices_revenue,
        'total_commission': total_commission,
        'total_revenue': total_revenue,

        'total_expenses_no_commission': total_expenses_no_commission,
        'total_expenses': total_expenses,
        'expenses_count': expenses_count,

        'total_profit': total_profit,
        'profit_margin': profit_margin,

        'lyd_debt': lyd_debt,
        'usd_debt': usd_debt,
        'eur_debt': eur_debt,
    }

    return render(request, 'customers/customer_detail.html', context)

@login_required
def customer_create(request):
    if request.method == 'POST':
        form = CustomerForm(request.POST)
        if form.is_valid():
            customer = form.save(commit=False)
            customer.created_by = request.user
            customer.save()
            messages.success(request, f'تم إضافة العميل "{customer.full_name}" بنجاح.')
            log(request.user,f' إضافة العميل "{customer.full_name}" ')

            return redirect('customers_list')
    else:
        form = CustomerForm()

    return render(request, 'customers/customer_form.html', {
        'form': form, 'title': 'إضافة عميل جديد',
    })


@login_required
def customer_update(request, pk):
    customer = get_object_or_404(Customer, pk=pk)
    if request.method == 'POST':
        form = CustomerForm(request.POST, instance=customer)
        if form.is_valid():
            form.save()
            messages.success(request, 'تم تحديث بيانات العميل بنجاح.')
            log(request.user,f'  تعديل بيانات العميل : "{customer.full_name}" ')

            return redirect('customers_list')
    else:
        form = CustomerForm(instance=customer)

    return render(request, 'customers/customer_form.html', {
        'form': form, 'title': 'تعديل بيانات العميل', 'customer': customer,
    })


@login_required
def customer_delete(request, pk):
    customer = get_object_or_404(Customer, pk=pk)

    if (customer.lyd_debt_balance + customer.eur_debt_balance + customer.usd_debt_balance) > 0:
        messages.error(
            request,
            f'لا يمكن حذف العميل "{customer.full_name}" لوجود رصيد دين مستحق ({customer.debt_balance}).'
        )
        return redirect('customers_list')

    if customer.payments.exists():
        messages.error(
            request,
            f'لا يمكن حذف العميل "{customer.full_name}" لوجود دفعات مسجلة. .'
        )
        return redirect('customers_list')

    name = customer.full_name
    customer.delete()
    log(request.user,f' حذف العميل "{name}" ')

    messages.success(request, f'تم حذف العميل "{name}" بنجاح.')
    return redirect('customers_list')

@login_required
def customer_statement(request, pk):
    customer = get_object_or_404(Customer, pk=pk)
    date_from = _date_param(request, 'from')
    date_to = _date_param(request, 'to')
    if date_from and date_to and date_from > date_to:
        date_from, date_to = date_to, date_from

    lang = request.GET.get('lang', 'ar')
    if lang not in ('ar', 'en', 'tr'):
        lang = 'ar'

    context = build_statement(customer, date_from, date_to)
    context.update(
        customer=customer,
        date_from=date_from,
        date_to=date_to,
        today=timezone.localdate(),
        lang=lang,
        is_rtl=(lang == 'ar'),
    )
    return render(request, 'customers/statement.html', context)


@login_required
def customer_payments(request, pk):
    customer = get_object_or_404(Customer, pk=pk)
    payments = customer.payments.select_related('wallet', 'created_by').order_by('-payment_date')

    summary_qs = (
        payments.values('wallet__currency')
        .annotate(total=Sum('amount'))
        .order_by('wallet__currency')
    )
    labels = dict(Wallets.Currency_CHOICES)
    totals_by_currency = [
        {
            'code': row['wallet__currency'],
            'label': labels.get(row['wallet__currency'], row['wallet__currency']),
            'total': row['total'] or 0,
        }
        for row in summary_qs
    ]

    return render(request, 'customers/customer_payments.html', {
        'customer': customer,
        'payments': payments,
        'totals_by_currency': totals_by_currency,
    })

@login_required
def payment_create(request, customer_id):
    customer = get_object_or_404(Customer, pk=customer_id)

    if request.method == 'POST':
        form = CustomerPaymentForm(request.POST, customer=customer)
        if form.is_valid():
            with transaction.atomic():
                payment = form.save(commit=False)
                payment.customer = customer
                payment.created_by = request.user
                payment.save()

                if payment.wallet.currency == 'USD':
                    customer.usd_debt_balance -= payment.amount
                elif payment.wallet.currency == 'EUR':
                    customer.eur_debt_balance -= payment.amount

                else:
                    customer.lyd_debt_balance -= payment.amount
                customer.save()

                wallet = payment.wallet
                wallet.balance += payment.amount
                wallet.save(update_fields=['balance'])

                FinancialTransaction.objects.create(
                    wallet=wallet,
                    transaction_type='income',
                    amount=payment.amount,
                    description=f'تسديد دين العميل: {customer.full_name} - إيصال #{payment.receipt_number}',
                    created_by=request.user,
                )

            messages.success(
                request,
                f'تم تسجيل دفعة بمبلغ {payment.amount} {wallet.currency} '
                f'للعميل "{customer.full_name}" وإضافتها لمحفظة "{wallet.name}".'
            )
            log(request.user,
                f' تسجيل دفعة بمبلغ {payment.amount} {wallet.currency} '
                f'للعميل "{customer.full_name}" وإضافتها لمحفظة "{wallet.name}".'
    
                )

            return redirect('payment_receipt_print', pk=payment.pk)
    else:
        form = CustomerPaymentForm(customer=customer)

    return render(request, 'customers/payment_form.html', {
        'form': form, 'customer': customer,
        'title': f'إضافة دفعة - {customer.full_name}',
    })


def _debt_field(currency):
    if currency == 'USD':
        return 'usd_debt_balance'
    if currency == 'EUR':
        return 'eur_debt_balance'
    return 'lyd_debt_balance'


@login_required
def payment_update(request, pk):
    payment = get_object_or_404(
        CustomerPayment.objects.select_related('customer', 'wallet'), pk=pk
    )
    customer = payment.customer
    old_amount = payment.amount
    old_wallet = payment.wallet
    old_currency = old_wallet.currency
    old_field = _debt_field(old_currency)

    if request.method == 'POST':
        form = CustomerPaymentForm(request.POST, instance=payment, customer=customer)
        if form.is_valid():
            with transaction.atomic():
                new_payment = form.save(commit=False)
                new_payment.save()

                new_amount = new_payment.amount
                new_wallet = new_payment.wallet
                new_currency = new_wallet.currency
                new_field = _debt_field(new_currency)

                setattr(
                    customer,
                    old_field,
                    (getattr(customer, old_field) or Decimal('0')) + old_amount
                )

                setattr(
                    customer,
                    new_field,
                    (getattr(customer, new_field) or Decimal('0')) - new_amount
                )
                customer.save()

                if old_wallet.id == new_wallet.id:
                    diff = new_amount - old_amount
                    new_wallet.balance = (new_wallet.balance or Decimal('0')) + diff
                    new_wallet.save(update_fields=['balance'])
                else:
                    old_wallet.balance = (old_wallet.balance or Decimal('0')) - old_amount
                    old_wallet.save(update_fields=['balance'])
                    new_wallet.balance = (new_wallet.balance or Decimal('0')) + new_amount
                    new_wallet.save(update_fields=['balance'])

                linked_tx = FinancialTransaction.objects.filter(
                    description__icontains=f'إيصال #{new_payment.receipt_number}'
                ).first()

                if linked_tx:
                    linked_tx.wallet = new_wallet
                    linked_tx.amount = new_amount
                    linked_tx.description = (
                        f'تسديد دين العميل: {customer.full_name} - إيصال #{new_payment.receipt_number}'
                    )
                    linked_tx.save(update_fields=['wallet', 'amount', 'description'])
                else:
                    FinancialTransaction.objects.create(
                        wallet=new_wallet,
                        transaction_type='income',
                        amount=new_amount,
                        description=f'تسديد دين العميل: {customer.full_name} - إيصال #{new_payment.receipt_number}',
                        created_by=request.user,
                    )

            messages.success(request, 'تم تحديث الدفعة بنجاح.')
            log(request.user, f' تعديل الدفعة ذات رقم الايصال :{payment.receipt_number} ')
            return redirect('payment_receipt_print', pk=payment.pk)
    else:
        form = CustomerPaymentForm(instance=payment, customer=customer)

    return render(request, 'customers/payment_form.html', {
        'form': form, 'customer': customer, 'payment': payment,
        'title': 'تعديل دفعة',
    })


@login_required
def payment_delete(request, pk):
    payment = get_object_or_404(
        CustomerPayment.objects.select_related('customer', 'wallet'), pk=pk
    )
    customer = payment.customer
    wallet = payment.wallet

    with transaction.atomic():
        wallet.balance = (wallet.balance or Decimal('0')) - payment.amount
        wallet.save(update_fields=['balance'])

        field = _debt_field(wallet.currency)
        setattr(
            customer,
            field,
            (getattr(customer, field) or Decimal('0')) + payment.amount
        )
        customer.save()

        FinancialTransaction.objects.filter(
            description__icontains=f'إيصال #{payment.receipt_number}'
        ).delete()

        log(
            request.user,
            f' حذف الدفعة للعميل :{payment.customer} بقيمة {payment.amount} {payment.wallet.currency}'
        )
        payment.delete()

    messages.success(request, 'تم حذف الدفعة، وإرجاع المبلغ إلى دين العميل وخصمه من المحفظة.')
    return redirect('customer_payments', pk=customer.pk)

@login_required
def payment_receipt_print(request, pk):
    payment = get_object_or_404(
        CustomerPayment.objects.select_related('customer', 'wallet', 'created_by'),
        pk=pk
    )
    return render(request, 'customers/payment_receipt_print.html', {
        'payment': payment,
        'customer': payment.customer,
    })



@login_required
def currency_exchange(request):
    if request.method == 'POST':
        form = CurrencyExchangeForm(request.POST)
        if form.is_valid():
            from_wallet = form.cleaned_data['from_wallet']
            to_wallet = form.cleaned_data['to_wallet']
            amount = form.cleaned_data['amount']
            rate = form.cleaned_data['exchange_rate']
            notes = form.cleaned_data.get('notes', '').strip()

            received = form.converted_amount()

            with transaction.atomic():
                from_wallet.balance -= amount
                from_wallet.save(update_fields=['balance'])

                to_wallet.balance += received
                to_wallet.save(update_fields=['balance'])

                desc_out = (
                    f'صرف عملة: {amount} {from_wallet.currency} '
                    f'→ {received} {to_wallet.currency} '
                    f'(سعر الصرف: {rate}) '
                    f'إلى محفظة: {to_wallet.name}'
                )
                if notes:
                    desc_out += f' - {notes}'

                FinancialTransaction.objects.create(
                    wallet=from_wallet,
                    transaction_type='expense',
                    amount=amount,
                    description=desc_out,
                    created_by=request.user,
                )

                desc_in = (
                    f'صرف عملة: استلام {received} {to_wallet.currency} '
                    f'مقابل {amount} {from_wallet.currency} '
                    f'(سعر الصرف: {rate}) '
                    f'من محفظة: {from_wallet.name}'
                )
                if notes:
                    desc_in += f' - {notes}'

                FinancialTransaction.objects.create(
                    wallet=to_wallet,
                    transaction_type='income',
                    amount=received,
                    description=desc_in,
                    created_by=request.user,
                )

            messages.success(
                request,
                f'تم صرف {amount} {from_wallet.currency} من "{from_wallet.name}" '
                f'وإضافة {received} {to_wallet.currency} إلى "{to_wallet.name}" '
                f'بسعر صرف {rate}.'
            )
            log(request.user,
                f'تم صرف {amount} {from_wallet.currency} من "{from_wallet.name}" '
                f'وإضافة {received} {to_wallet.currency} إلى "{to_wallet.name}" '
                f'بسعر صرف {rate}.'         
                
                )
            return redirect('treasury_overview')
    else:
        form = CurrencyExchangeForm()

    return render(request, 'treasury/currency_exchange.html', {
        'form': form,
        'title': 'صرف عملة بين محفظتين',
    })






@login_required
def shipment_file_create_view(request):
    if request.method == "POST":
        form = ShipmentFileCreateForm(request.POST, request.FILES)
        if form.is_valid():
            bl_file = form.cleaned_data.get("bl_file")

            with transaction.atomic():
                shipment_file = form.save(commit=False)
                shipment_file.created_by = request.user

                if not bl_file:
                    shipment_file.current_stage = ShipmentFile.Stage.WAITING_BL
                    shipment_file.save()
                    log(request.user,f'انشاء شحنة برقم {shipment_file.file_number} بدون ارفاق بوليصة')
                     
                    return redirect("shipment_list")

                shipment_file.current_stage = ShipmentFile.Stage.WAITING_DELIVERY
                shipment_file.save()
                log(request.user,f'انشاء شحنة برقم {shipment_file.file_number} مع ارفاق بوليصة')


                bill = ShipmentBillOfLading.objects.create(
                    shipment=shipment_file,
                    bill_number=f"TEMP-{shipment_file.file_number}",
                    original_file=bl_file,
                )

                _set_ocr_status(
                    bill,
                    getattr(ShipmentBillOfLading.OCRStatus, "PENDING", "pending"),
                    save=True,
                )

            _run_bl_extraction_and_populate(bill)
            return redirect("bill_of_lading_review", bill_pk=bill.pk)
        else:
            print("FORM ERRORS:", form.errors)
    else:
        form = ShipmentFileCreateForm()

    return render(
        request,
        "shipments/shipment_file_create.html",
        {"form": form, "mode": "create", "title": "إضافة شحنة",
                     "shipping_agent_suggestions": get_shipping_agent_suggestions(),
            "customers_for_search": [
                {"id": c.pk, "name": c.full_name, "phone": c.phone or ""}
                for c in Customer.objects.filter(is_active=True).only('id', 'full_name', 'phone')
            ],
         
         },
    )

@login_required
@transaction.atomic
def shipment_file_update_view(request, pk):
    shipment = get_object_or_404(ShipmentFile, pk=pk)

    old_customer_id = shipment.customer_id
    old_currency = shipment.currency or "LYD"
    old_total_invoice = _dec(shipment.total_invoice_amount)
    old_usd_total = _dec(shipment.usd_total_invoice_amount)
    old_eur_total = _dec(shipment.eur_total_invoice_amount)
    old_status = shipment.status

    if request.method == "POST":
        form = ShipmentFileUpdateForm(request.POST, request.FILES, instance=shipment)
        if form.is_valid():
            shipment = form.save(commit=False)

            shipment.total_expenses = (
                ShipmentFile.objects.only("total_expenses").get(pk=pk).total_expenses
            )

            new_status = shipment.status
            if new_status == ShipmentFile.FileStatus.CLOSED and old_status != ShipmentFile.FileStatus.CLOSED:
                if not shipment.closed_at:
                    shipment.closed_at = timezone.now()
            elif new_status == ShipmentFile.FileStatus.OPEN and old_status != ShipmentFile.FileStatus.OPEN:
                shipment.closed_at = None

            if shipment.current_stage == ShipmentFile.Stage.COMPLETED:
                shipment.status = ShipmentFile.FileStatus.CLOSED
                if not shipment.closed_at:
                    shipment.closed_at = timezone.now()

            new_customer_id = shipment.customer_id
            new_currency = shipment.currency or "LYD"
            new_total_invoice = _dec(shipment.total_invoice_amount)
            new_usd_total = _dec(shipment.usd_total_invoice_amount)
            new_eur_total = _dec(shipment.eur_total_invoice_amount)

            fees_changed = (
                new_total_invoice != old_total_invoice
                or new_usd_total != old_usd_total
                or new_eur_total != old_eur_total
                or new_currency != old_currency
            )
            customer_changed = new_customer_id != old_customer_id

            if fees_changed or customer_changed:
                ZERO = Decimal("0.00")

                old_customer = Customer.objects.select_for_update().get(pk=old_customer_id)
                if old_currency == "USD":
                    old_amount = old_usd_total
                elif old_currency == "EUR":
                    old_amount = old_eur_total
                else:
                    old_amount = old_total_invoice

                if old_amount > ZERO:
                    _adjust_customer_debt(old_customer, old_currency, -old_amount)

                new_customer = Customer.objects.select_for_update().get(pk=new_customer_id)
                if new_currency == "USD":
                    new_amount = new_usd_total
                elif new_currency == "EUR":
                    new_amount = new_eur_total
                else:
                    new_amount = new_total_invoice

                if new_amount > ZERO:
                    _adjust_customer_debt(new_customer, new_currency, new_amount)

            shipment.save()
            messages.success(request, "تم حفظ التعديلات بنجاح.")
            return redirect("shipment_detail", shipment.pk)
    else:
        form = ShipmentFileUpdateForm(instance=shipment)

    customers_qs = Customer.objects.filter(is_active=True).only("id", "full_name", "phone")
    customers_for_search = json.dumps([
        {
            "id": c.id,
            "name": c.full_name,
            "phone": c.phone or "",
        }
        for c in customers_qs
    ], ensure_ascii=False)

    current_customer = None
    if shipment.customer_id:
        current_customer = Customer.objects.filter(pk=shipment.customer_id).only(
            "id", "full_name", "phone"
        ).first()
        if current_customer and not any(
            c["id"] == current_customer.id
            for c in json.loads(customers_for_search)
        ):
            customers_for_search = json.dumps(
                json.loads(customers_for_search) + [{
                    "id": current_customer.id,
                    "name": current_customer.full_name,
                    "phone": current_customer.phone or "",
                }],
                ensure_ascii=False,
            )

    return render(request, "shipments/shipment_file_create.html", {
        "form": form,
        "title": "تعديل ملف الشحنة",
        "mode": "update",
        "shipment_file": shipment,
        "shipping_agent_suggestions": get_shipping_agent_suggestions(),
        "customers_for_search": customers_for_search,
        "current_customer": current_customer, 
    })


@login_required
@csrf_exempt
def customer_quick_create(request):
    form = CustomerForm(request.POST)
    if form.is_valid():
        customer = form.save(commit=False)
        customer.created_by = request.user
        customer.save()
       
        

        log(request.user, f'إضافة عميل : {customer.full_name}')

        return JsonResponse({
            'success': True,
            'customer': {
                'id': customer.pk,
                'full_name': customer.full_name,
                'phone': customer.phone or '',
            }
        })

    return JsonResponse({
        'success': False,
        'errors': form.errors,
    }, status=400)

@login_required
def add_bill_of_lading_view(request, shipment_pk: int):
    shipment_file = get_object_or_404(ShipmentFile, pk=shipment_pk)
    temp_number = f"TEMP-{shipment_file.file_number}"

    if request.method == "POST":
        uploaded_file = request.FILES.get("original_file") or request.FILES.get("bl_file")
        if not uploaded_file:
            form = BillOfLadingReviewForm(initial={"shipment": shipment_file, "bill_number": temp_number})
            return render(
                request,
                "shipments/add_bill_of_lading.html",
                {"shipment": shipment_file, "form": form, "error": "يرجى اختيار ملف بوليصة PDF."},
            )

        with transaction.atomic():
            bill = ShipmentBillOfLading.objects.create(
                shipment=shipment_file,
                bill_number=temp_number,
                original_file=uploaded_file,
            )
            _set_ocr_status(bill, getattr(ShipmentBillOfLading.OCRStatus, "PENDING", "pending"), save=True)

        _run_bl_extraction_and_populate(bill)
        log(request.user, f'ارفاق بوليصة للشحنة رقم {shipment_file.file_number}')

        return redirect("bill_of_lading_review", bill_pk=bill.pk)

    form = BillOfLadingReviewForm(initial={"shipment": shipment_file, "bill_number": temp_number})
    return render(
        request,
        "shipments/add_bill_of_lading.html",
        {"shipment": shipment_file, "form": form},
    )

@login_required
@transaction.atomic
def shipment_bl_delete(request, bill_pk):
    bill = get_object_or_404(ShipmentBillOfLading, pk=bill_pk)
    shipment = bill.shipment  

    if request.method == "POST":
        if shipment.status == 'open':  
          bill.delete()
          shipment.current_stage = ShipmentFile.Stage.WAITING_BL

          messages.success(request, "تم حذف بوليصة الشحن مع حاوياتها وفاتورتها التجارية.")
        else:
          messages.error(request, "لايمكن حذف البوليصة")

        if shipment_id := getattr(shipment, "pk", None):
            return redirect("shipment_detail", pk=shipment_id)
        shipment.notes = f"{shipment.notes}\nتم  حذف بوليصة الشحنة  من قبل : {request.user}"
        shipment.save(update_fields=['notes', 'updated_at'])

        log(request.user,f'{shipment.file_number}حذف بوليصة الشحنة :')

        return redirect("shipment_list")

    return render(request, "shipments/bill_confirm_delete.html", {
        "bill": bill,
        "containers_count": bill.containers.count(),
        "invoices_count": bill.commercial_invoices.count(),
        "items_count": CommercialInvoiceItem.objects.filter(
            invoice__bill_of_lading=bill
        ).count(),
    })

@login_required
def shipment_upcoming_view(request):



    today = timezone.localdate()
    date_from = today - timedelta(days=3)
    date_to = today + timedelta(days=7)

    upcoming_qs = (
        ShipmentFile.objects
        .select_related('customer')
        .prefetch_related('bills_of_lading')
        .filter(
            expected_delivery_date__isnull=False,
            expected_delivery_date__gte=date_from,
            expected_delivery_date__lte=date_to,
            status='open',
        )
        .exclude(current_stage='completed')
        .order_by('expected_delivery_date', 'file_number')
    )

    count = upcoming_qs.count()

    context = {
        'shipments': upcoming_qs,
        'count': count,
        'today': today,
        'date_from': date_from,
        'date_to': date_to,
    }
    return render(request, 'shipments/shipment_upcoming.html', context)

@login_required
def bill_of_lading_review_view(request, bill_pk: int):
    bill = get_object_or_404(ShipmentBillOfLading, pk=bill_pk)

    if request.method == "POST":
        action = request.POST.get("action", "save")

        if action == "retry" and bill.original_file:
            _run_bl_extraction_and_populate(bill)
            return redirect("bill_of_lading_review", bill_pk=bill.pk)

        post_data = request.POST.copy()
        if not post_data.get("shipment") and bill.shipment_id:
            post_data["shipment"] = str(bill.shipment_id)

        form = BillOfLadingReviewForm(post_data, request.FILES, instance=bill)

        try:
            raw_containers = json.loads(request.POST.get("containers_json") or "[]")
            if not isinstance(raw_containers, list):
                raw_containers = []
        except json.JSONDecodeError:
            raw_containers = []

        valid_containers = []
        for row in raw_containers:
            row_form = ShipmentContainerRowForm(row)
            if row_form.is_valid():
                cd = row_form.cleaned_data
                if cd.get("container_number") or cd.get("container_type"):
                    valid_containers.append(cd)

        try:
            raw_items = json.loads(request.POST.get("items_json") or "[]")
            if not isinstance(raw_items, list):
                raw_items = []
        except json.JSONDecodeError:
            raw_items = []

        valid_items = []
        for row in raw_items:
            item_form = CargoItemRowForm(row)
            if item_form.is_valid():
                cd = item_form.cleaned_data
                if (cd.get("description") or "").strip():
                    valid_items.append(cd)
        percentage = _to_decimal(request.POST.get("percentage"), Decimal("0.1125"))
        coasts = _to_decimal(request.POST.get("coasts"), None)
        total_value_with_costs = _to_decimal(request.POST.get("total_value_with_costs"), None)
        tariff_clause = (request.POST.get("tariff_clause") or "").strip()
        tax_category = _to_decimal(request.POST.get("tax_category"), Decimal("0"))
        tax_amount = _to_decimal(request.POST.get("tax_amount"), None)
            

        if form.is_valid():
            with transaction.atomic():

                saved_bill = form.save(commit=False)
                if not saved_bill.shipment_id and bill.shipment_id:
                    saved_bill.shipment = bill.shipment

                if request.POST.get("total_packages", "").strip() == "":
                    saved_bill.total_packages = 0
                if request.POST.get("total_weigth", "").strip() == "":
                    saved_bill.total_weigth = Decimal("0.00")
                if saved_bill.approved:    
                    log(request.user,f'تعديل واعتماد بيانات بوليصة للشحنة رقم :{saved_bill.shipment.file_number}')

                if action == "approve":
                    saved_bill.approved = True
                    saved_bill.approved_by = request.user
                    saved_bill.approved_at = timezone.now()
                    log(request.user,f'اعتماد بيانات بوليصة للشحنة رقم :{saved_bill.shipment.file_number}')

                    _set_ocr_status(
                        saved_bill,
                        getattr(ShipmentBillOfLading.OCRStatus, "REVIEWED", "reviewed"),
                    )
                else:
                    _set_ocr_status(
                        saved_bill,
                        getattr(ShipmentBillOfLading.OCRStatus, "PROCESSED", "processed"),
                    )
                saved_bill.save()

                saved_bill.containers.all().delete()
                for c in valid_containers:
                    if c.get("container_number"):
                        ShipmentContainer.objects.create(
                            bill_of_lading=saved_bill,
                            container_number=c["container_number"],
                            container_type=c.get("container_type") or "",
                        )

                items_payload = [
                    {"description": (it.get("description") or "").strip(),
                     "container_number": (it.get("container_number") or "").strip(), }
                    for it in valid_items
                    if (it.get("description") or "").strip()
                ]

                if items_payload:
                    marker = "[REVIEW_ITEMS_JSON]"
                    clean_notes = "\n".join(
                        line for line in (saved_bill.notes or "").splitlines()
                        if not line.startswith(marker)
                    ).strip()
                    items_line = f"{marker}{json.dumps(items_payload, ensure_ascii=False)}"
                    saved_bill.notes = f"{clean_notes}\n{items_line}".strip()
                    saved_bill.save(update_fields=["notes", "updated_at"])

                _create_or_update_commercial_invoice(
                        saved_bill,
                        items_payload,
                        post_data=request.POST,
                        percentage=percentage,
                        coasts=coasts,
                        total_value_with_costs=total_value_with_costs,
                        tariff_clause=tariff_clause,
                        tax_category=tax_category,
                        tax_amount=tax_amount,
                )

            return redirect("shipment_detail",bill.shipment.pk)
    else:
        form = BillOfLadingReviewForm(instance=bill)

    initial_containers = [
        {
            "container_number": c.container_number,
            "container_type": c.container_type or "",
        }
        for c in bill.containers.all()
    ]

    if (
        not initial_containers
        and bill.original_file
        and os.path.exists(bill.original_file.path)
    ):
        try:
            _, res = _extract_doc_and_pattern(bill.original_file.path)
            raw_containers = getattr(res, "containers", None) or []
            seen = set()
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
                initial_containers.append({
                    "container_number": container_no,
                    "container_type": container_type,
                })
        except Exception:
            import logging
            logging.getLogger(__name__).exception(
                "Containers fallback failed for bill %s", bill.pk
            )

    initial_items = []
    marker = "[REVIEW_ITEMS_JSON]"
    for line in (bill.notes or "").splitlines():
        if line.startswith(marker):
            try:
                parsed_items = json.loads(line[len(marker):])
                if isinstance(parsed_items, list) and parsed_items:
                    initial_items = [
                        {"description": (it.get("description") or "").strip(), "container_number": (it.get("container_number") or "").strip(),}
                        for it in parsed_items
                        if (it.get("description") or "").strip()
                    ]
            except json.JSONDecodeError:
                pass
            break

    if (
        not initial_items
        and bill.original_file
        and os.path.exists(bill.original_file.path)
    ):
        try:
            _, res = _extract_doc_and_pattern(bill.original_file.path)
            built = _build_items_from_result(bill, res, final_pkgs=bill.total_packages)
            initial_items = [
                {"description": (it.get("description") or "").strip(),
                 "container_number": (it.get("container_number") or "").strip(),}
                for it in built
                if (it.get("description") or "").strip()
            ]
        except Exception:
            initial_items = []

    if not initial_items and bill.goods_kind:
        initial_items.append({"description": bill.goods_kind})

    invoice = bill.commercial_invoices.first()
    invoice_usd_total = invoice.usd_total_value if invoice else None
    invoice_exchange_rate = invoice.exchange_rate if invoice else None
    invoice_lyd_total = invoice.lyd_total_value if invoice else None
    invoice_storage = invoice.storage_location if invoice else ""
    invoice_percentage = invoice.percentage if invoice else Decimal("0.1125")
    invoice_coasts = invoice.coasts if invoice else None
    invoice_total_with_costs = invoice.total_value_with_costs if invoice else None
    invoice_tariff_clause = invoice.tariff_clause if invoice else ""
    invoice_tax_category = invoice.tax_category if invoice else Decimal("0")
    invoice_tax_amount = invoice.tax_amount if invoice else None
    tariffs = _load_tariffs()
    if not invoice_storage:
        invoice_storage = bill.port_of_discharge or ""

    return render(
        request,
        "shipments/bill_of_lading_review.html",
        {
            "bill": bill,
            "form": form,
            "containers": initial_containers,
            "items": initial_items,
            "invoice_usd_total": invoice_usd_total,
            "invoice_exchange_rate": invoice_exchange_rate,
            "invoice_lyd_total": invoice_lyd_total,
            "invoice_storage": invoice_storage,
            "invoice_percentage": invoice_percentage,
            "invoice_coasts": invoice_coasts,
            "invoice_total_with_costs": invoice_total_with_costs,
            "invoice_tariff_clause": invoice_tariff_clause,
            "invoice_tax_category": invoice_tax_category,
            "invoice_tax_amount": invoice_tax_amount,
            "tariffs": tariffs,

        },
    )


@login_required
@require_GET
def shipment_bl_status_view(request, bill_pk: int):
    bill = get_object_or_404(ShipmentBillOfLading, pk=bill_pk)
    return JsonResponse({
        "status": getattr(bill, "ocr_status", "processed"),
        "approved": bill.approved,
        "bill_number": bill.bill_number,
        "total_packages": bill.total_packages,
        "total_weigth": str(bill.total_weigth),
    })


@login_required
@require_POST
def process_bill_now_view(request, bill_pk: int):
    bill = get_object_or_404(ShipmentBillOfLading, pk=bill_pk)
    _, meta = _run_bl_extraction_and_populate(bill)
    return JsonResponse({"status": getattr(bill, "ocr_status", "processed"), "meta": meta})




def upcoming_shipments_count():

    today = timezone.localdate()
    return (
        ShipmentFile.objects
        .filter(
            expected_delivery_date__isnull=False,
            expected_delivery_date__gte=today - timedelta(days=3),
            expected_delivery_date__lte=today + timedelta(days=7),
            status='open',
        )
        .exclude(current_stage='completed')
        .count()
    )

@login_required
def shipment_list_view(request):


    qs = ShipmentFile.objects.select_related('customer').prefetch_related('bills_of_lading')

    q = (request.GET.get('q') or '').strip()
    status = (request.GET.get('status') or '').strip()
    shipment_type = (request.GET.get('shipment_type') or '').strip()
    customer_id = (request.GET.get('customer') or '').strip()
    date_from = (request.GET.get('date_from') or '').strip()
    date_to = (request.GET.get('date_to') or '').strip()

    if q:
        qs = qs.filter(
            Q(file_number__icontains=q) |
            Q(customer__full_name__icontains=q)
        )
    if status:
        qs = qs.filter(status=status)
    if shipment_type:
        qs = qs.filter(shipment_type=shipment_type)
    if customer_id:
        qs = qs.filter(customer_id=customer_id)

    qs = filter_by_date(qs, "created_at", date_from, date_to)

    all_qs = ShipmentFile.objects.all()
    stats = {
        'total': all_qs.count(),
        'open': all_qs.filter(status='open').count(),
        'closed': all_qs.filter(status='closed').count(),
        'cancelled': all_qs.filter(status='cancelled').count(),
        'waiting_bl': all_qs.filter(current_stage='waiting_bl').count(),
        'in_progress': all_qs.exclude(
            current_stage__in=['waiting_bl', 'completed']
        ).filter(status='open').count(),
        'completed': all_qs.filter(current_stage='completed').count(),
    }

    customers = Customer.objects.all().order_by('full_name')
    status_choices = ShipmentFile._meta.get_field('status').choices
    type_choices = ShipmentFile._meta.get_field('shipment_type').choices

    context = {
        'shipments': qs.order_by('-created_at'),
        'stats': stats,
        'customers': customers,
        'status_choices': status_choices,
        'type_choices': type_choices,
        'upcoming_count': upcoming_shipments_count(),
        'filters': {
            'q': q,
            'status': status,
            'shipment_type': shipment_type,
            'customer': customer_id,
            'date_from': date_from,
            'date_to': date_to,
        },
        'has_filters': bool(q or status or shipment_type or customer_id or date_from or date_to),
    }
    return render(request, 'shipments/shipment_list.html', context)


def shipment_detail_view(request, shipment_pk: int):
    shipment = get_object_or_404(ShipmentFile.objects.select_related("customer"), pk=shipment_pk)
    bill = shipment.bills_of_lading.first()
    invoice = shipment.commercial_invoices.first() if hasattr(shipment, "commercial_invoices") else None

    invoice_items = []
    if invoice:
      invoice_items = [{"description": it.item_name} for it in invoice.items.all()]
    

    if not invoice_items:
      marker = "[REVIEW_ITEMS_JSON]"
      bill = shipment.bills_of_lading.first() if hasattr(shipment, "bills_of_lading") else None
      if bill and bill.notes:
        for line in bill.notes.splitlines():
            if line.startswith(marker):
                try:
                    parsed = json.loads(line[len(marker):])
                    if isinstance(parsed, list):
                        invoice_items = [
                            {"description": (it.get("description") or "").strip()}
                            for it in parsed
                            if (it.get("description") or "").strip()
                        ]
                except json.JSONDecodeError:
                    pass
                break

   

    invoice_usd_total = invoice.usd_total_value if invoice else 0
    invoice_exchange_rate = invoice.exchange_rate if invoice else 0
    invoice_lyd_total = invoice.lyd_total_value if invoice else 0
    invoice_storage = (invoice.storage_location if invoice else "") or shipment.port_of_discharge if hasattr(shipment, "port_of_discharge") else ""
    invoice_percentage = invoice.percentage if invoice else 0
    invoice_coasts = invoice.coasts if invoice else 0
    invoice_total_with_costs = invoice.total_value_with_costs if invoice else 0
    invoice_tariff_clause = invoice.tariff_clause if invoice else ""
    invoice_tax_category = invoice.tax_category if invoice else None
    invoice_tax_amount = invoice.tax_amount if invoice else None
    percentage_amount = Decimal('0')
    if shipment.fee_type in ('percentage', 'both') and shipment.fee_amount:
        fixed = Decimal(shipment.fixed_fee or 0)
        percentage_amount = Decimal(shipment.fee_amount or 0) - fixed

    total_packages = bill.total_packages if bill else 0 
    expense_groups_qs = (
        ShipmentExpense.objects
        .filter(shipment=shipment)
        .values('category__id', 'category__name')
        .annotate(
            total_amount=Sum('total_amount'),
            count=Sum('id'),   
        )
        .order_by('category__name')
    )
    expense_groups = []
    for g in expense_groups_qs:
        cat_id = g['category__id']
        cat_expenses = ShipmentExpense.objects.filter(
            shipment=shipment, category_id=cat_id
        )
        if not cat_expenses.exists():
            continue
        expense_groups.append({
            'category_name': g['category__name'],
            'total_amount': g['total_amount'] or Decimal('0'),
            'count': cat_expenses.count(),
            'expenses': cat_expenses.select_related('supplier').order_by('-expense_date'),
        })

    total_expenses_grouped = sum((g['total_amount'] for g in expense_groups), Decimal('0'))

    invoice_total_lyd = shipment.total_invoice_amount or Decimal('0')
    total_expenses_for_profit = shipment.total_expenses or Decimal('0')

    profit_amount = invoice_total_lyd - total_expenses_for_profit
    if invoice_total_lyd > 0:
        profit_percentage = (profit_amount / invoice_total_lyd) * Decimal('100')
    else:
        profit_percentage = Decimal('0')
    return render(request, "shipments/shipment_detail.html", {
        "shipment": shipment,
        "bill": bill,
        "invoice": invoice,
        "invoice_items": invoice_items if invoice_items else [],
        "invoice_usd_total": invoice_usd_total,
        "invoice_exchange_rate": invoice_exchange_rate,
        "invoice_lyd_total": invoice_lyd_total,
        "invoice_storage": invoice_storage,
        "invoice_percentage": invoice_percentage,
        "invoice_coasts": invoice_coasts,
        "invoice_total_with_costs": invoice_total_with_costs,
        "invoice_tariff_clause": invoice_tariff_clause,
        "invoice_tax_category": invoice_tax_category,
        "invoice_tax_amount": invoice_tax_amount,
        "total_packages": total_packages,
        'percentage_amount': percentage_amount,
        'expense_groups': expense_groups,
        'total_expenses_grouped': total_expenses_grouped,
        'profit_amount': profit_amount,
        'profit_percentage': profit_percentage,
        "print_url": reverse("commercial_invoice_print", args=[shipment.pk]),
          
    })

def commercial_invoice_print_view(request, shipment_pk: int):
    shipment = get_object_or_404(ShipmentFile, pk=shipment_pk)
    bill = shipment.bills_of_lading.first() if hasattr(shipment, "bills_of_lading") else None
    invoice = shipment.commercial_invoices.first() if hasattr(shipment, "commercial_invoices") else None

    invoice_items = []
    marker = "[REVIEW_ITEMS_JSON]"
    if bill and bill.notes:
        for line in bill.notes.splitlines():
            if line.startswith(marker):
                try:
                    parsed = json.loads(line[len(marker):])
                    if isinstance(parsed, list):
                        invoice_items = [
                            (it.get("description") or "").strip()
                            for it in parsed
                            if (it.get("description") or "").strip()
                        ]
                except json.JSONDecodeError:
                    pass
                break

    if not invoice_items and bill and bill.goods_kind:
        invoice_items = [bill.goods_kind]

    invoice_items_en = [_translate_car_description(d) for d in invoice_items]

    context = {
        "shipment": shipment,
        "bill": bill,
        "invoice": invoice,
        "invoice_items": invoice_items_en,
        "total_packages": bill.total_packages if bill else 0,
        "total_weight": bill.total_weigth if bill else 0,
        "usd_total": invoice.usd_total_value if invoice else 0,
        "supplier_name": (invoice.supplier_name if invoice else "") or "",
        "customer_name": (invoice.customer_name if invoice else "") or "",
        "print_date": shipment.import_date if shipment.import_date else timezone.now().date(),
    }
    return render(request, "shipments/commercial_invoice_print.html", context)





from .customs_print_html import build_declaration_html



@login_required
def print_declaration(request, shipment_pk):
    shipment = get_object_or_404(
        ShipmentFile.objects.select_related('customer').prefetch_related(
            'bills_of_lading__containers', 'commercial_invoices__items'
        ),
        pk=shipment_pk,
    )
    calibrate = request.GET.get('calibrate') == '1'
    form = request.GET.get('form') == '1'
    boxes = request.GET.get('boxes') == '1'
    return HttpResponse(build_declaration_html(shipment, calibrate=calibrate, form=form, boxes=boxes))


@login_required
def shipment_packing_list_print(request, pk):
    shipment = get_object_or_404(ShipmentFile, pk=pk)
    bills = shipment.bills_of_lading.all()

    qty_mode = request.GET.get('qty_mode', 'weight')
    if qty_mode not in ('weight', 'count'):
        qty_mode = 'weight'

    total_packages = sum((b.total_packages or 0) for b in bills)
    total_weight_kg = sum((Decimal(b.total_weigth or 0) for b in bills), Decimal('0'))
    total_weight_ton = total_weight_kg / Decimal('1000')

    descriptions = []
    for b in bills:
        desc = (b.goods_description or b.goods_kind or '').strip()
        if desc and desc not in descriptions:
            descriptions.append(desc)

    commercial_invoices = CommercialInvoice.objects.filter(shipment=shipment).first()
    goods_desc = '، '.join(descriptions) if descriptions else '-'
    tariff_code = getattr(commercial_invoices, 'tariff_clause', None) 

    if qty_mode == 'weight':
        if total_weight_kg > 0:
            qty_text = f"{total_weight_ton:,.2f}".rstrip('0').rstrip('.') + " طن"
        else:
            qty_text = "-"
    else:  
        if total_packages > 0:
            qty_text = f"{total_packages} طرد"
        else:
            qty_text = "-"

    rows = []
    if goods_desc != '-' or tariff_code != '-':
        rows.append({
            'index': 1,
            'goods_desc': goods_desc,
            'tariff_code': tariff_code,
            'qty_text': qty_text,
        })
    for i in range(len(rows) + 1, 18):
        rows.append({'index': i, 'goods_desc': '', 'tariff_code': '', 'qty_text': ''})

    context = {
        'shipment': shipment,
        'customer': shipment.customer,
        'print_date': timezone.now(),
        'customs_center': 'بنغازي',
        'declarant': 'مكتب الأمير للتخليص الجمركي',
        'rows': rows,
        'qty_mode': qty_mode,
        'has_weight': total_weight_kg > 0,
        'has_packages': total_packages > 0,
    }
    return render(request, 'shipments/packing_list_print.html', context)

@login_required
def shipment_file_send_to_declaration_view(request, pk):
    shipment_file = get_object_or_404(ShipmentFile, pk=pk)



    if shipment_file.current_stage != ShipmentFile.Stage.WAITING_DELIVERY:
        messages.error(
            request,
            "لا يمكن تحويل شحنة إلى إعداد الإقرار الجمركي إلا إذا كانت في مرحلة انتظار أمر التسليم.",
        )
        return redirect("shipment_list")



    if request.method == "POST":
        delivery_order = (request.POST.get("delivery_order") or "").strip()
        delivery_order_date = (request.POST.get("delivery_order_date") or "").strip()

      

        with transaction.atomic():
            shipment_file.delivery_order = delivery_order if delivery_order else "-"
            shipment_file.delivery_order_date = delivery_order_date if delivery_order_date else None
            shipment_file.current_stage = ShipmentFile.Stage.PREPARING_DECLARATION
            

            shipment_file.save(
                update_fields=["delivery_order", "delivery_order_date", "updated_at","current_stage"]
            )
            log(request.user,f'تأكيد استلام امر التسليم للشحنة :{shipment_file.file_number}')

        messages.success(request, "تم تأكيد استلام امر التسليم")
        return redirect("shipment_detail",shipment_file.pk)

    return render(
        request,
        "shipments/shipment_to_declaration.html",
        {
            "shipment_file": shipment_file,
            "delivery_order": shipment_file.delivery_order
            if shipment_file.delivery_order != "-"
            else "",
            "delivery_order_date": shipment_file.delivery_order_date,
            "title": "تأكيد استلام أمر التسليم",
        },
    )


@login_required
def shipment_file_submit_declaration_view(request, pk):
    shipment_file = get_object_or_404(ShipmentFile, pk=pk)


    if shipment_file.current_stage != ShipmentFile.Stage.PREPARING_DECLARATION:
        messages.error(
            request,
            "لا يمكن تقديم الإقرار إلا من حالة «إعداد الإقرار الجمركي».",
        )
        return redirect("shipment_list")


    if request.method == "POST":
        declared_at = (request.POST.get("declared_at") or "").strip()

        errors = {}
        if not declared_at:
            errors["declared_at"] = "تاريخ تقديم الإقرار مطلوب."

        if errors:
            return render(
                request,
                "shipments/shipment_file_submit_declaration.html",
                {
                    "shipment_file": shipment_file,
                    "errors": errors,
                    "declared_at": declared_at,
                    "title": "تقديم الإقرار الجمركي",
                },
            )

        with transaction.atomic():
            shipment_file.declared_at = declared_at
            shipment_file.current_stage = ShipmentFile.Stage.WAITING_RELEASE
            shipment_file.save(update_fields=["declared_at", "updated_at", "current_stage"])
            log(request.user,f'تأكيد  تقديم الاقرار  للشحنة :{shipment_file.file_number}')

        messages.success(request, "تم تقديم الإقرار الجمركي، الشحنة الآن بانتظار الإفراج.")
        return redirect("shipment_detail",shipment_file.pk)

   
    return render(
        request,
        "shipments/shipment_file_submit_declaration.html",
        {
            "shipment_file": shipment_file,
            "declared_at": shipment_file.declared_at,
            "title": "تقديم الإقرار الجمركي",
        },
    )

def _compute_preview(shipment, expenses_base):
    fee_type = shipment.fee_type or 'fixed'
    fixed_fee = _dec(shipment.fixed_fee)
    percentage = _dec(shipment.fee_percentage)
    currency = shipment.currency or 'LYD'
    rate = _dec(shipment.exchange_rate)

    percentage_value = Decimal('0')
    if fee_type in ('percentage', 'both') and percentage > 0:
        percentage_value = expenses_base * (percentage / Decimal('100'))

    base_fee = Decimal('0')
    if fee_type == 'fixed':
        base_fee = fixed_fee
    elif fee_type == 'percentage':
        base_fee = percentage_value
    elif fee_type == 'both':
        base_fee = fixed_fee + percentage_value

    grand_total_lyd = base_fee + expenses_base

    usd_total = Decimal('0')
    eur_total = Decimal('0')
    if currency == 'USD' and rate > 0:
        usd_total = (grand_total_lyd / rate).quantize(Decimal('0.01'))
    elif currency == 'EUR' and rate > 0:
        eur_total = (grand_total_lyd / rate).quantize(Decimal('0.01'))

    return {
        'percentage_value': percentage_value,
        'base_fee': base_fee,
        'fee_amount': base_fee.quantize(Decimal('0.01')),
        'grand_total_converted': grand_total_lyd.quantize(Decimal('0.01')),  # ← بالدينار
        'usd_total': usd_total,
        'eur_total': eur_total,
    }



@login_required
@transaction.atomic
def shipment_finalize(request, pk):
    shipment = get_object_or_404(ShipmentFile, pk=pk)
    customer = get_object_or_404(Customer, pk=shipment.customer.pk)
    expenses_qs = ShipmentExpense.objects.filter(shipment=shipment)
    expenses_base = _dec(
        expenses_qs.aggregate(s=Sum('total_amount'))['s']
    )
    expenses_due = _dec(
        expenses_qs.aggregate(s=Sum('due_amount'))['s']
    )
    expenses_commission = _dec(
        expenses_qs.aggregate(s=Sum('commission'))['s']
    )
    expenses_count = expenses_qs.count()

    if request.method == 'POST':
        form = ShipmentFinalizeForm(request.POST, instance=shipment, request=request)
        if form.is_valid():
            try:
                shipment = form.save(commit=False)

                fee_type = shipment.fee_type
                fixed_fee = _dec(shipment.fixed_fee)
                percentage = _dec(shipment.fee_percentage)
                currency = shipment.currency
                rate = _dec(shipment.exchange_rate)

                percentage_value = Decimal('0')
                if fee_type in ('percentage', 'both') and percentage > 0:
                    percentage_value = expenses_base * (percentage / Decimal('100'))

                base_fee = Decimal('0')
                if fee_type == 'fixed':
                    base_fee = fixed_fee
                elif fee_type == 'percentage':
                    base_fee = percentage_value
                elif fee_type == 'both':
                    base_fee = fixed_fee + percentage_value

                grand_total_lyd = base_fee + expenses_base
                fee_amount = base_fee.quantize(Decimal('0.01'))
                total_lyd = grand_total_lyd.quantize(Decimal('0.01'))

                usd_total = Decimal('0.00')
                eur_total = Decimal('0.00')

                if currency == 'USD':
                    if rate <= 0:
                        form.add_error('exchange_rate', 'سعر الصرف مطلوب للدولار.')
                        raise ValueError('سعر الصرف مطلوب للدولار.')
                    usd_total = (grand_total_lyd / rate).quantize(Decimal('0.01'))
                elif currency == 'EUR':
                    if rate <= 0:
                        form.add_error('exchange_rate', 'سعر الصرف مطلوب لليورو.')
                        raise ValueError('سعر الصرف مطلوب لليورو.')
                    eur_total = (grand_total_lyd / rate).quantize(Decimal('0.01'))

                shipment.fee_amount = fee_amount
                shipment.total_invoice_amount = total_lyd
                shipment.usd_total_invoice_amount = usd_total
                shipment.eur_total_invoice_amount = eur_total

                ZERO = Decimal('0.00')
                if currency == 'USD':
                    customer.usd_debt_balance = (customer.usd_debt_balance or ZERO) + usd_total
                elif currency == 'EUR':
                    customer.eur_debt_balance = (customer.eur_debt_balance or ZERO) + eur_total
                else:
                    customer.lyd_debt_balance = (customer.lyd_debt_balance or ZERO) + total_lyd

                customer.save(update_fields=['lyd_debt_balance', 'usd_debt_balance', 'eur_debt_balance'])

                shipment.current_stage = ShipmentFile.Stage.COMPLETED
                shipment.status = ShipmentFile.FileStatus.CLOSED
                if not shipment.closed_at:
                    shipment.closed_at = timezone.now()

                shipment.save()

                messages.success(
                    request,
                    f'تم إنهاء الشحنة «{shipment.file_number}» بنجاح. '
                    f'الأتعاب: {fee_amount} د.ل — '
                    f'إجمالي العملية: {total_lyd} د.ل'
                    + (f' ({usd_total} USD)' if currency == 'USD' else '')
                    + (f' ({eur_total} EUR)' if currency == 'EUR' else '')
                )
                log(request.user,
                    f' إنهاء الشحنة «{shipment.file_number}». '
                    f'الأتعاب: {fee_amount} د.ل — '
                    f'إجمالي العملية: {total_lyd} د.ل'
                    )

                return redirect('shipment_detail', shipment.pk)
            except ValueError as e:
                form.add_error(None, str(e))
    else:
        initial = {
            'fee_type': shipment.fee_type or 'fixed',
            'fixed_fee': shipment.fixed_fee or Decimal('0'),
            'fee_percentage': shipment.fee_percentage or Decimal('0'),
            'currency': shipment.currency or 'LYD',
            'exchange_rate': shipment.exchange_rate or Decimal('0'),
            'declar_number': shipment.declar_number if shipment.declar_number != '-' else '',
            'declar_approved_at': shipment.declar_approved_at,
        }
        form = ShipmentFinalizeForm(instance=shipment, initial=initial, request=request)

    preview = _compute_preview(shipment, expenses_base)

    return render(request, 'shipments/shipment_finalize.html', {
        'shipment': shipment,
        'form': form,
        'expenses_base': expenses_base,
        'expenses_due': expenses_due,
        'expenses_commission': expenses_commission,
        'expenses_count': expenses_count,
        'preview': preview,
    })

@login_required
@transaction.atomic
def shipment_expense_create(request, shipment_pk=None):
    shipment = None
    if shipment_pk:
        shipment = get_object_or_404(ShipmentFile, pk=shipment_pk)

    if request.method == 'POST':
        form = ShipmentExpenseForm(request.POST, request=request, shipment=shipment)
        if form.is_valid():
            try:
                expense = form.save()
                _sync_shipment_expense_to_expense(expense, 0, None, request.user)
                expense.shipment.recalculate_total_expenses()
                sync_shipment_supplier_payment( expense,user=request.user)

                _adjust_supplier_debt(expense.supplier, expense.remaining_amount or Decimal('0'))

                paid = Decimal(expense.paid_from_due_amount or 0)
                if paid > 0 and expense.wallet:
                    _create_financial_tx(
                        wallet=expense.wallet,
                        tx_type='expense',
                        amount=paid,
                        description=f'مصروف شحنة {expense.shipment.file_number} — {expense.category}',
                        user=request.user,
                    )

                messages.success(request, 'تم إضافة المصروف .')
                log(request.user,
                    f'انشاء مصروف للشحنة :{expense.shipment.file_number} تحت تصنيف {expense.category} ')

                if shipment:
                    return redirect('shipment_detail', shipment.pk)
                return redirect('shipment_expense_list')
            except ValidationError as e:
                form.add_error(None, e.message if hasattr(e, 'message') else str(e))
    else:
        form = ShipmentExpenseForm(request=request, shipment=shipment)

    return render(request, 'shipments/expense_form.html', {
        'form': form,
        'mode': 'create',
        'title': 'إضافة مصروف شحنة',
        'shipment': shipment,
    })

@login_required
@transaction.atomic
def shipment_expense_update(request, pk):
    expense = get_object_or_404(ShipmentExpense, pk=pk)
    old_shipment = expense.shipment
    old_paid = Decimal(expense.paid_from_due_amount or 0)
    old_wallet = expense.wallet
    old_supplier = expense.supplier
    old_remaining = Decimal(expense.remaining_amount or 0)

    shipment = expense.shipment

    if request.method == 'POST':
        form = ShipmentExpenseForm(request.POST, instance=expense, request=request, shipment=shipment)
        if form.is_valid():
            try:
                expense = form.save()
                _sync_shipment_expense_to_expense(
                    expense, old_paid=old_paid, old_wallet=old_wallet, user=request.user
                )
                sync_shipment_supplier_payment( expense,user=request.user)

                if old_supplier and expense.supplier and old_supplier.pk == expense.supplier.pk:
                    delta = (expense.remaining_amount or Decimal('0')) - old_remaining
                    _adjust_supplier_debt(expense.supplier, delta)
                else:
                    if old_supplier:
                        _adjust_supplier_debt(old_supplier, -old_remaining)
                    if expense.supplier:
                        _adjust_supplier_debt(expense.supplier, expense.remaining_amount or Decimal('0'))


                new_paid = Decimal(expense.paid_from_due_amount or 0)
                new_wallet = expense.wallet
                wallet_changed = (old_wallet and new_wallet and old_wallet.pk != new_wallet.pk)
                paid_diff = new_paid - old_paid

                if wallet_changed:
                    if old_wallet and old_paid > 0:
                        _create_financial_tx(
                            wallet=old_wallet,
                            tx_type='income',
                            amount=old_paid,
                            description=f'عكس مصروف شحنة {expense.shipment.file_number} (تغيير المحفظة)',
                            user=request.user,
                        )
                    if new_wallet and new_paid > 0:
                        _create_financial_tx(
                            wallet=new_wallet,
                            tx_type='expense',
                            amount=new_paid,
                            description=f'مصروف شحنة {expense.shipment.file_number} — {expense.category} (تغيير المحفظة)',
                            user=request.user,
                        )
                elif paid_diff > 0:
                    _create_financial_tx(
                        wallet=new_wallet,
                        tx_type='expense',
                        amount=paid_diff,
                        description=f'زيادة مدفوع مصروف شحنة {expense.shipment.file_number} — {expense.category}',
                        user=request.user,
                    )
                elif paid_diff < 0:
                    _create_financial_tx(
                        wallet=new_wallet,
                        tx_type='income',
                        amount=abs(paid_diff),
                        description=f'تخفيض مدفوع مصروف شحنة {expense.shipment.file_number} — {expense.category}',
                        user=request.user,
                    )

                if old_shipment.pk != expense.shipment.pk:
                    old_shipment.recalculate_total_expenses()
                expense.shipment.recalculate_total_expenses()

                log(request.user,
                    f'تعديل مصروف للشحنة :{expense.shipment.file_number} تحت تصنيف {expense.category} '
                    f'— المدفوع: {old_paid} → {new_paid}')

                messages.success(request, 'تم تعديل المصروف .')
                return redirect('shipment_detail', expense.shipment.pk)
            except ValidationError as e:
                form.add_error(None, e.message if hasattr(e, 'message') else str(e))
    else:
        form = ShipmentExpenseForm(instance=expense, request=request, shipment=shipment)

    return render(request, 'shipments/expense_form.html', {
        'form': form,
        'mode': 'update',
        'title': 'تعديل مصروف',
        'expense': expense,
        'shipment': shipment,
    })

@login_required
@transaction.atomic
def shipment_expense_delete(request, pk):
    expense = get_object_or_404(ShipmentExpense, pk=pk)
    shipment = expense.shipment

    if request.method == 'POST':
        paid = Decimal(expense.paid_from_due_amount or 0)
        remaining = Decimal(expense.remaining_amount or 0)
        wallet = expense.wallet
        supplier = expense.supplier
        linked_payment = expense.supplier_payment

        if wallet and paid > 0:
            wallet.balance = wallet.balance + paid
            wallet.save(update_fields=['balance', 'updated_at'])

            _create_financial_tx(
                wallet=wallet,
                tx_type='income',
                amount=paid,
                description=f'إلغاء مصروف شحنة {expense.shipment.file_number} — {expense.category}',
                user=request.user,
            )

        if supplier and remaining > 0:
            _adjust_supplier_debt(supplier, -remaining)

        if linked_payment:
            linked_payment.delete()

        log(request.user,
            f'حذف مصروف للشحنة :{expense.shipment.file_number} تحت تصنيف {expense.category} '
            f'— إرجاع {paid} للمحفظة و {remaining} لدين المورد')

        expense.expenses.all().delete()
        expense.delete()
        shipment.recalculate_total_expenses()

        messages.success(request, 'تم حذف المصروف .')
        return redirect('shipment_expense_list')

    return render(request, 'shipments/expense_confirm_delete.html', {
        'expense': expense,
    })

@login_required
def shipment_expense_list(request):
    qs = ShipmentExpense.objects.select_related(
        'shipment', 'category', 'supplier', 'wallet'
    ).all()

    shipment_id = request.GET.get('shipment')
    supplier_id = request.GET.get('supplier')
    category_id = request.GET.get('category')
    date_from = request.GET.get('date_from')
    date_to = request.GET.get('date_to')
    q = request.GET.get('q')

    if shipment_id:
        qs = qs.filter(shipment_id=shipment_id)
    if supplier_id:
        qs = qs.filter(supplier_id=supplier_id)
    if category_id:
        qs = qs.filter(category_id=category_id)
    if date_from:
        qs = qs.filter(expense_date__gte=date_from)
    if date_to:
        qs = qs.filter(expense_date__lte=date_to)
    if q:
        qs = qs.filter(
            Q(description__icontains=q) |
            Q(notes__icontains=q) |
            Q(shipment__file_number__icontains=q)
        )

    totals = qs.aggregate(
        total_due=Sum('due_amount'),
        total_paid=Sum('paid_from_due_amount'),
        total_remaining=Sum('remaining_amount'),
        total_commission=Sum('commission'),
        total_amount=Sum('total_amount'),
    )

    paginator = Paginator(qs.order_by('-expense_date', '-created_at'), 25)
    page = paginator.get_page(request.GET.get('page'))

    return render(request, 'shipments/expense_list.html', {
        'page_obj': page,
        'totals': totals,
        'shipments': ShipmentFile.objects.all().only('id', 'file_number'),
        'suppliers': Supplier.objects.all().only('id', 'name'),
        'categories': ShipmentExpenseCategory.objects.all().only('id', 'name'),
        'filters': {
            'shipment': shipment_id or '',
            'supplier': supplier_id or '',
            'category': category_id or '',
            'date_from': date_from or '',
            'date_to': date_to or '',
            'q': q or '',
        },
    })

@login_required
def shipment_invoice_print(request, pk):
    shipment = get_object_or_404(ShipmentFile, pk=pk)
    lang = request.GET.get('lang', 'ar')
    if lang not in ('ar', 'en', 'tr'):
        lang = 'ar'

    expenses = (
        ShipmentExpense.objects
        .filter(shipment=shipment)
        .select_related('category', 'supplier')
        .order_by('category__name', 'expense_date')
    )

    categories = ShipmentExpenseCategory.objects.filter(is_active=True).order_by('name')
    rows = []
    for cat in categories:
        cat_expenses = [e for e in expenses if e.category_id == cat.pk]
        if not cat_expenses:
            continue
        total_due = sum(_dec(e.due_amount) for e in cat_expenses)
        total_paid = sum(_dec(e.paid_from_due_amount) for e in cat_expenses)
        total_commission = sum(_dec(e.commission) for e in cat_expenses)
        total_amount = sum(_dec(e.total_amount) for e in cat_expenses)

        if lang == 'en' and cat.name_en:
            cat_name = cat.name_en
        elif lang == 'tr' and cat.name_tr:
            cat_name = cat.name_tr
        else:
            cat_name = cat.name

        rows.append({
            'category': cat,
            'category_name': cat_name,
            'expenses': cat_expenses,
            'total_due': total_due,
            'total_paid': total_paid,
            'total_commission': total_commission,
            'total_amount': total_amount,
        })

    grand_total_expenses = sum(r['total_amount'] for r in rows)
    fee_amount = _dec(shipment.fee_amount)
    grand_grand_total = grand_total_expenses + fee_amount

    exchange_rate = _dec(shipment.exchange_rate)
    is_foreign_currency = shipment.currency != 'LYD'

    def to_foreign(amount_lyd):
        if not is_foreign_currency or exchange_rate <= 0:
            return amount_lyd
        return amount_lyd / exchange_rate

    for r in rows:
        r['total_amount_foreign'] = to_foreign(r['total_amount'])
        r['total_commission_foreign'] = to_foreign(r['total_commission'])

    fee_amount_foreign = to_foreign(fee_amount)
    grand_total_expenses_foreign = to_foreign(grand_total_expenses)
    grand_grand_total_foreign = to_foreign(grand_grand_total)

    bill = shipment.bills_of_lading.first()  
    bill_number = bill.bill_number if bill else '-'
    vessel_name = bill.vessel_name if bill else '-'
    total_packages = bill.total_packages if bill else 0
    containers_count = bill.containers.count() if bill else 0

    if not containers_count:
        containers_count = sum(b.containers.count() for b in shipment.bills_of_lading.all())

    if not total_packages:
        total_packages = sum(b.total_packages or 0 for b in shipment.bills_of_lading.all())

    context = {
        'shipment': shipment,
        'rows': rows,
        'grand_total_expenses': grand_total_expenses,
        'fee_amount': fee_amount,
        'grand_grand_total': grand_grand_total,
        'exchange_rate': exchange_rate,
        'is_foreign_currency': is_foreign_currency,
        'currency': shipment.currency,
        'fee_amount_foreign': fee_amount_foreign,
        'grand_total_expenses_foreign': grand_total_expenses_foreign,
        'grand_grand_total_foreign': grand_grand_total_foreign,
        'notes': shipment.notes,
        'lang': lang,
        'is_rtl': lang == 'ar',

        'bill_number': bill_number,
        'containers_count': containers_count,
        'total_packages': total_packages,
        'shipping_agent': shipment.shipping_agent or '-',
        'declar_number': shipment.declar_number or '-',
        'declar_approved_at': shipment.declar_approved_at,
        'vessel_name': vessel_name,
    }
    return render(request, 'shipments/invoice_print.html', context)

@login_required
def shipment_jl_print(request, pk):
    shipment = get_object_or_404(
        ShipmentFile.objects.select_related('customer'),
        pk=pk
    )

    bills = list(
        shipment.bills_of_lading
        .prefetch_related('containers')
        .order_by('created_at')
    )

  
   

    total_packages = sum((b.total_packages or 0) for b in bills)
   
    kind = 'طرد'

    if  bills[0].goods_kind == 'سيارات':
        kind = 'سيارات'

    if  total_packages > 0:
        packages_summary = f'{total_packages} {kind}'
   
    else:
        packages_summary = '—'

    vessel_names = []
    for b in bills:
        if b.vessel_name and b.vessel_name not in vessel_names:
            vessel_names.append(b.vessel_name)
    vessel_text = '، '.join(vessel_names) if vessel_names else '—'

    marks_list = []
    for b in bills:
        if b.bill_number and b.bill_number not in marks_list:
            marks_list.append(b.bill_number)
    marks_text = '، '.join(marks_list) if marks_list else '—'

    descriptions = []
    for b in bills:
        if b.goods_description:
            descriptions.append(b.goods_description.strip())
        elif b.goods_kind:
            descriptions.append(b.goods_kind.strip())

    if not descriptions and shipment.notes:
        descriptions.append(shipment.notes.strip())

    description_lines = []
    for desc in descriptions:
        for line in desc.replace('،', '،\n').splitlines():
            line = line.strip()
            if line:
                description_lines.append(line)

    if not description_lines:
        description_lines = ['—']

    context = {
        'shipment': shipment,
        'customer': shipment.customer,
        'bills': bills,
        'vessel_text': vessel_text,
        'packages_summary': packages_summary,
        'marks_text': marks_text,
        'description_lines': description_lines,
        'customs_center': 'ميناء بنغازي البحري',
        'print_date': timezone.localdate(),
    }

    return render(request, 'shipments/jl_print.html', context)


@login_required
def supplier_list(request):
    qs = Supplier.objects.all().order_by('name')
    q = request.GET.get('q')
    if q:
        qs = qs.filter(name__icontains=q)

    totals = qs.aggregate(total_debt=Sum('debt'))

    paginator = Paginator(qs, 25)
    page = paginator.get_page(request.GET.get('page'))

    return render(request, 'suppliers/supplier_list.html', {
        'page_obj': page,
        'totals': totals,
        'q': q or '',
    })


@login_required
def supplier_create(request):
    if request.method == 'POST':
        form = SupplierForm(request.POST)
        if form.is_valid():
            form.save()
            messages.success(request, 'تم إضافة المورد بنجاح.')
            log(request.user,f'اضافة المورد :{form.cleaned_data["name"]}')

            return redirect('supplier_list')
    else:
        form = SupplierForm()

    return render(request, 'suppliers/supplier_form.html', {
        'form': form, 'mode': 'create', 'title': 'إضافة مورد',
    })


@login_required
def supplier_update(request, pk):
    supplier = get_object_or_404(Supplier, pk=pk)

    if request.method == 'POST':
        form = SupplierForm(request.POST, instance=supplier)
        if form.is_valid():
            form.save()
            log(request.user,f'نعديل المورد :{form.cleaned_data["name"]}')

            messages.success(request, 'تم تعديل المورد بنجاح.')
            return redirect('supplier_detail', pk=supplier.pk)
    else:
        form = SupplierForm(instance=supplier)

    return render(request, 'suppliers/supplier_form.html', {
        'form': form, 'mode': 'update', 'title': 'تعديل مورد', 'supplier': supplier,
    })


@login_required
@transaction.atomic
def supplier_delete(request, pk):
    supplier = get_object_or_404(Supplier, pk=pk)

    if request.method == 'POST':
        if supplier.payments.exists():
            messages.error(
                request,
                'لا يمكن حذف مورد له تسديدات مسجلة. احذف التسديدات أولاً.'
            )
            return redirect('supplier_detail', pk=supplier.pk)

        name = supplier.name
        log(request.user,f'حذف المورد :{name}')

        supplier.delete()
        messages.success(request, f'تم حذف المورد «{name}».')
        return redirect('supplier_list')

    return render(request, 'suppliers/supplier_confirm_delete.html', {'supplier': supplier})


@login_required
def supplier_detail(request, pk):
    supplier = get_object_or_404(Supplier, pk=pk)
    payments = supplier.payments.select_related('wallet').order_by('-payment_date')

    totals = payments.aggregate(
        total_paid=Sum('amount'),
    )

    paginator = Paginator(payments, 20)
    page = paginator.get_page(request.GET.get('page'))

    return render(request, 'suppliers/supplier_detail.html', {
        'supplier': supplier,
        'page_obj': page,
        'totals': totals,
    })



@login_required
def supplier_payment_list(request):
    qs = SupplierPayment.objects.select_related('supplier', 'wallet').order_by('-payment_date')

    supplier_id = request.GET.get('supplier')
    wallet_id = request.GET.get('wallet')
    date_from = request.GET.get('date_from')
    date_to = request.GET.get('date_to')
    q = request.GET.get('q')

    if supplier_id:
        qs = qs.filter(supplier_id=supplier_id)
    if wallet_id:
        qs = qs.filter(wallet_id=wallet_id)

    qs = filter_by_date(qs, "created_at", date_from, date_to)

    if q:
        qs = qs.filter(
            Q(supplier__name__icontains=q) |
            Q(receipt_number__icontains=q) |
            Q(notes__icontains=q)
        )

    totals = qs.aggregate(total_paid=Sum('amount'))

    paginator = Paginator(qs, 25)
    page = paginator.get_page(request.GET.get('page'))

    return render(request, 'suppliers/payment_list.html', {
        'page_obj': page,
        'totals': totals,
        'suppliers': Supplier.objects.all().only('id', 'name'),
        'wallets': Wallets.objects.filter(currency='LYD', is_active=True),
        'filters': {
            'supplier': supplier_id or '',
            'wallet': wallet_id or '',
            'date_from': date_from or '',
            'date_to': date_to or '',
            'q': q or '',
        },
    })


def _create_financial_txm(wallet, tx_type, amount, description, user):
    if not wallet or not amount or amount <= 0:
        return None
    return FinancialTransaction.objects.create(
        wallet=wallet,
        transaction_type=tx_type,
        amount=Decimal(amount),
        description=description,
        created_by=user,
    )

@login_required
@transaction.atomic
def supplier_payment_create(request, supplier_pk=None):
    initial = {}
    if supplier_pk:
        initial['supplier'] = get_object_or_404(Supplier, pk=supplier_pk)

    if request.method == 'POST':
        form = SupplierPaymentForm(request.POST, request=request, supplier_pk=supplier_pk)
        if form.is_valid():
            try:
                payment = form.save(commit=False)
                payment.created_by = request.user

                supplier = Supplier.objects.select_for_update().get(pk=payment.supplier.pk)
                wallet = Wallets.objects.select_for_update().get(pk=payment.wallet.pk)
                amount = payment.amount

                wallet.balance = wallet.balance - amount
                wallet.save(update_fields=['balance', 'updated_at'])

                supplier.debt = max((supplier.debt or Decimal('0')) - amount, Decimal('0'))
                supplier.save(update_fields=['debt'])

                payment.supplier = supplier
                payment.wallet = wallet
                payment.save()

                leftover = _apply_payment_to_shipment_expenses(supplier, amount)
                if leftover and leftover > 0:
                    log(request.user,
                        f'تحذير: لم يُوزَّع {leftover} من دفعة المورد {supplier.name}.')

                _create_financial_tx(
                    wallet=wallet,
                    tx_type='expense',
                    amount=amount,
                    description=f'تسديد دفعة للمورد {supplier.name} — إيصال {payment.receipt_number}',
                    user=request.user,
                )

                category = get_or_create_shipment_expense_category()
                if category:
                    Expense.objects.create(
                        title=f'تسديد للمورد {supplier.name}',
                        amount=amount,
                        expense_date=payment.payment_date.date() if hasattr(payment.payment_date, 'date') else payment.payment_date,
                        category=category,
                        wallet=wallet,
                        description=(
                            f'تسديد دفعة للمورد {supplier.name} — إيصال {payment.receipt_number}'
                            + (f' — {payment.notes}' if payment.notes else '')
                        ),
                        created_by=request.user,
                        supplier_payment=payment,   
                    )
                else:
                    log(request.user,
                        f'تحذير: لم يتم العثور على فئة "مصاريف الشحنات" — لم يُنشأ مصروف عام.')

                messages.success(
                    request,
                    f'تم تسديد {amount} للمورد «{supplier.name}» وخصمها من المحفظة، '
                )
                log(request.user,
                    f'تسديد دفعة للمورد: {supplier.name} بقيمة {amount}')

                return redirect('supplier_detail', pk=supplier.pk)
            except ValidationError as e:
                form.add_error(None, e.message if hasattr(e, 'message') else str(e))
    else:
        form = SupplierPaymentForm(initial=initial, request=request, supplier_pk=supplier_pk)

    return render(request, 'suppliers/payment_form.html', {
        'form': form,
        'mode': 'create',
        'title': 'إضافة تسديد لمورد',
        'supplier_pk': supplier_pk,
    })

@login_required
@transaction.atomic
def supplier_payment_delete(request, pk):
    payment = get_object_or_404(SupplierPayment, pk=pk)

    if request.method == 'POST':
        supplier = Supplier.objects.select_for_update().get(pk=payment.supplier.pk)
        wallet = Wallets.objects.select_for_update().get(pk=payment.wallet.pk) if payment.wallet else None
        amount = payment.amount

        if wallet:
            wallet.balance = wallet.balance + amount
            wallet.save(update_fields=['balance', 'updated_at'])

        supplier.debt = (supplier.debt or Decimal('0')) + amount
        supplier.save(update_fields=['debt'])

        leftover = _reverse_payment_from_shipment_expenses(supplier, amount)
        if leftover and leftover > 0:
            log(request.user,
                f'تحذير: لم يُرجَع {leftover} من دفعة المورد {supplier.name}.')

        if wallet:
            _create_financial_txm(
                wallet=wallet,
                tx_type='income',
                amount=amount,
                description=f'إلغاء تسديد للمورد {supplier.name} — إيصال {payment.receipt_number}',
                user=request.user,
            )

        linked_expenses = Expense.objects.filter(supplier_payment=payment)
        linked_count = linked_expenses.count()
        linked_expenses.delete()
        if linked_count > 0:
            log(request.user,
                f'حُذف {linked_count} مصروف عام مرتبط بالتسديد «{payment.receipt_number}».')

        receipt = payment.receipt_number
        payment.delete()

        messages.success(
            request,
            f'تم حذف التسديد «{receipt}» وإعادة {amount} للمحفظة   '
        )
        log(request.user,
            f'حذف التسديد «{receipt}» وإعادة {amount} للمحفظة  .')

        return redirect('supplier_detail', pk=supplier.pk)

    return render(request, 'suppliers/payment_confirm_delete.html', {
        'payment': payment,
    })

@login_required
def shipment_expense_category_list(request):
    qs = ShipmentExpenseCategory.objects.annotate(
        expenses_count=Count('expenses')
    ).order_by('name')



    paginator = Paginator(qs, 25)
    page = paginator.get_page(request.GET.get('page'))

    return render(request, 'shipments/category_list.html', {
        'page_obj': page,

    })


@login_required
def shipment_expense_category_create(request):
    if request.method == 'POST':
        form = ShipmentExpenseCategoryForm(request.POST)
        if form.is_valid():
            form.save()
            messages.success(request, 'تم إضافة التصنيف بنجاح.')
            log(request.user,f'انشاء فئة لمضاريف الشحنات')

            return redirect('shipment_expense_category_list')
    else:
        form = ShipmentExpenseCategoryForm()

    return render(request, 'shipments/category_form.html', {
        'form': form, 'mode': 'create', 'title': 'إضافة تصنيف مصروف شحنة',
    })


@login_required
def shipment_expense_category_update(request, pk):
    category = get_object_or_404(ShipmentExpenseCategory, pk=pk)

    if request.method == 'POST':
        form = ShipmentExpenseCategoryForm(request.POST, instance=category)
        if form.is_valid():
            form.save()
            messages.success(request, 'تم تعديل التصنيف بنجاح.')
            log(request.user,f'تعديل فئة لمضاريف الشحنات')

            return redirect('shipment_expense_category_list')
    else:
        form = ShipmentExpenseCategoryForm(instance=category)

    return render(request, 'shipments/category_form.html', {
        'form': form, 'mode': 'update', 'title': 'تعديل تصنيف مصروف شحنة',
        'category': category,
    })


@login_required
def shipment_expense_category_delete(request, pk):
    category = get_object_or_404(ShipmentExpenseCategory, pk=pk)
    expenses_count = category.expenses.count()

    if request.method == 'POST':
        if expenses_count > 0:
            messages.error(
                request,
                f'لا يمكن حذف التصنيف «{category.name}» لأنه مرتبط بـ {expenses_count} مصروف. '
                'يمكنك تعطيله بدلاً من حذفه.'
            )
            return redirect('shipment_expense_category_list')

        try:
            with transaction.atomic():
                name = category.name
                log(request.user,f'حذف فئة لمضاريف الشحنات')

                category.delete()
            messages.success(request, f'تم حذف التصنيف «{name}».')
        except ProtectedError:
            messages.error(
                request,
                'لا يمكن حذف هذا التصنيف لارتباطه بسجلات أخرى.'
            )
        return redirect('shipment_expense_category_list')

    return render(request, 'shipments/category_confirm_delete.html', {
        'category': category,
        'expenses_count': expenses_count,
    })



@login_required
def shipment_expenses_by_shipment(request, shipment_pk):
    shipment = get_object_or_404(ShipmentFile, pk=shipment_pk)
    qs = shipment.expenses.select_related(
        'category', 'supplier', 'wallet'
    ).order_by('-expense_date', '-created_at')

    totals = qs.aggregate(
        total_due=Sum('due_amount'),
        total_paid=Sum('paid_from_due_amount'),
        total_remaining=Sum('remaining_amount'),
        total_commission=Sum('commission'),
        total_amount=Sum('total_amount'),
    )

    paginator = Paginator(qs, 25)
    page = paginator.get_page(request.GET.get('page'))

    return render(request, 'shipments/expense_by_shipment.html', {
        'shipment': shipment,
        'page_obj': page,
        'totals': totals,
    })


@login_required
def shipment_expenses_by_supplier(request, supplier_pk):
    supplier = get_object_or_404(Supplier, pk=supplier_pk)
    qs = ShipmentExpense.objects.filter(supplier=supplier).select_related(
        'shipment', 'category', 'wallet'
    ).order_by('-expense_date', '-created_at')

    totals = qs.aggregate(
        total_due=Sum('due_amount'),
        total_paid=Sum('paid_from_due_amount'),
        total_remaining=Sum('remaining_amount'),
        total_commission=Sum('commission'),
        total_amount=Sum('total_amount'),
    )

    paginator = Paginator(qs, 25)
    page = paginator.get_page(request.GET.get('page'))

    return render(request, 'shipments/expense_by_supplier.html', {
        'supplier': supplier,
        'page_obj': page,
        'totals': totals,
    })




@login_required
def hr_dashboard(request):
    today = timezone.localdate()
    month_start = today.replace(day=1)

    employees = Employee.objects.all()
    employees_count = employees.count()
    active_employees = employees.filter(status='active')
    active_count = active_employees.count()
    inactive_count = employees.filter(status='inactive').count()
    on_leave_count = employees.filter(status='on_leave').count()

    total_monthly_salaries = _dec(
        employees.aggregate(s=Sum('monthly_salary'))['s']
    )

    # ═══════════ حساب المستحقات من سجل كل موظف ═══════════
    total_active_salaries = Decimal('0')
    net_monthly_obligations = Decimal('0')
    remaining_this_month = Decimal('0')

    for employee in employees:
        ledger = employee.build_monthly_ledger(as_of_date=today)
        current_row = ledger.get('current_month_row')
        if not current_row:
            continue
        total_active_salaries += _dec(current_row.get('base_salary'))
        net_monthly_obligations += _dec(current_row.get('net_due'))
        remaining_this_month += _dec(current_row.get('remaining'))

    # ═══════════ الغيابات ═══════════
    month_absences = AbsenceRecord.objects.filter(
        record_type='absence',
        absence_date__year=today.year,
        absence_date__month=today.month,
    )
    total_absences_count = month_absences.count()
    total_absences_deductions = _dec(
        month_absences.aggregate(s=Sum('deduction_amount'))['s']
    )

    # ═══════════ السلف ═══════════
    month_advances = AbsenceRecord.objects.filter(
        record_type='advance',
        absence_date__year=today.year,
        absence_date__month=today.month,
    ).exclude(reason__contains='[ADV_PAY_')
    total_advances_count = month_advances.count()
    total_advances = _dec(
        month_advances.aggregate(s=Sum('deduction_amount'))['s']
    )

    # ═══════════ المكافآت ═══════════
    month_bonuses = EmployeeBonus.objects.filter(
        bonus_date__year=today.year,
        bonus_date__month=today.month,
    )
    total_bonuses_count = month_bonuses.count()
    total_bonuses = _dec(
        month_bonuses.aggregate(s=Sum('amount'))['s']
    )

    # ═══════════ المدفوعات الفعلية خلال الشهر (كما هي) ═══════════
    month_payments = MonthlySalaryPayment.objects.filter(
        payment_date__year=today.year,
        payment_date__month=today.month,
    )
    total_paid_this_month = _dec(
        month_payments.aggregate(s=Sum('amount'))['s']
    )
    payments_count = month_payments.count()

    total_paid_all_time = _dec(
        MonthlySalaryPayment.objects.aggregate(s=Sum('amount'))['s']
    )

    # ═══════════ أحدث السجلات ═══════════
    recent_absences = AbsenceRecord.objects.filter(
        record_type='absence'
    ).select_related('employee').order_by('-absence_date')[:5]

    recent_advances = AbsenceRecord.objects.filter(
        record_type='advance'
    ).exclude(reason__contains='[ADV_PAY_').select_related('employee').order_by('-absence_date')[:5]

    recent_bonuses = EmployeeBonus.objects.select_related('employee').order_by('-bonus_date')[:5]

    recent_payments = MonthlySalaryPayment.objects.select_related('employee').order_by('-payment_date')[:5]

    top_employees = employees.filter(status='active').order_by('-monthly_salary')[:5]

    context = {
        'employees_count': employees_count,
        'active_count': active_count,
        'inactive_count': inactive_count,
        'on_leave_count': on_leave_count,

        'total_monthly_salaries': total_monthly_salaries,
        'total_active_salaries': total_active_salaries,

        'total_absences_count': total_absences_count,
        'total_absences_deductions': total_absences_deductions,

        'total_advances_count': total_advances_count,
        'total_advances': total_advances,

        'total_bonuses_count': total_bonuses_count,
        'total_bonuses': total_bonuses,

        'total_paid_this_month': total_paid_this_month,
        'payments_count': payments_count,
        'total_paid_all_time': total_paid_all_time,

        'net_monthly_obligations': net_monthly_obligations,
        'remaining_this_month': remaining_this_month,

        'recent_absences': recent_absences,
        'recent_advances': recent_advances,
        'recent_bonuses': recent_bonuses,
        'recent_payments': recent_payments,
        'top_employees': top_employees,

        'current_month_label': today.strftime('%Y-%m'),
    }

    return render(request, 'hr_dashboard.html', context)

@login_required
def employee_list(request):
    employees = Employee.objects.all()
    return render(request, 'employee_list.html', {'employees': employees})

@login_required
def employee_create(request):
    if request.method == 'POST':
        full_name = request.POST.get('full_name')
        position = request.POST.get('position')
        phone = request.POST.get('phone')
        monthly_salary = request.POST.get('monthly_salary', 0)
        
        employee = Employee(
            full_name=full_name,
            position=position,
            phone=phone,

            payment_type='monthly',
            

            monthly_salary=monthly_salary,
        )
        employee.save()
        log(request.user,  f' إضافة الموظف {full_name} ')

        messages.success(request, f'تم إضافة الموظف {full_name} بنجاح')
        return redirect('employee_list')
    
    return render(request, 'employee_form.html', {'title': 'إضافة موظف جديد'})

@login_required
def employee_edit(request, pk):
    employee = get_object_or_404(Employee, pk=pk)
    if request.method == 'POST':
        employee.full_name = (request.POST.get('full_name') or '').strip()
        employee.position = (request.POST.get('position') or '').strip()
        employee.phone = (request.POST.get('phone') or '').strip()
        employee.status = request.POST.get('status') or employee.status

        new_salary_raw = request.POST.get('monthly_salary')
        if new_salary_raw not in (None, ''):
            try:
                new_salary = Decimal(str(new_salary_raw))
                if new_salary < Decimal('0'):
                    messages.error(request, 'الراتب الشهري لا يمكن أن يكون سالباً')
                    return render(request, 'employee_form.html', {'employee': employee, 'title': 'تعديل بيانات موظف'})
                employee.monthly_salary = new_salary
            except (InvalidOperation, ValueError):
                messages.error(request, 'قيمة الراتب الشهري غير صالحة')
                return render(request, 'employee_form.html', {'employee': employee, 'title': 'تعديل بيانات موظف'})

        employee.save()
        messages.success(request, f'تم تعديل بيانات {employee.full_name}')
        log(request.user,  f' تعديل بيانات الموظف {employee.full_name} ')

        return redirect('employee_list')

    return render(request, 'employee_form.html', {'employee': employee, 'title': 'تعديل بيانات موظف'})

@login_required
def employee_delete(request, pk):
    employee = get_object_or_404(Employee, pk=pk)
    if request.method == 'POST':
        log(request.user,  f' حذف الموظف {employee.full_name} ')

        employee.delete()
        messages.success(request, 'تم حذف الموظف بنجاح')

        return redirect('employee_list')
    return render(request, 'employee_confirm_delete.html', {'employee': employee})



@login_required
def absence_delete(request, pk):
    absence = get_object_or_404(AbsenceRecord, pk=pk)
    if request.method == 'POST':
        log(request.user,  'حذف تسجيل خصم')

        absence.delete()
        messages.success(request, 'تم حذف تسجيل خصم')
        return redirect('absence_list')
    return render(request, 'absence_confirm_delete.html', {'absence': absence})




@login_required
def absence_create(request):
    if request.method == 'POST':
        employee_id = request.POST.get('employee')
        
        record_type = request.POST.get('record_type')

        absence_date = request.POST.get('absence_date')
        raw_amount = request.POST.get('deduction_amount')
        reason = request.POST.get('reason')

        employee = get_object_or_404(Employee, pk=employee_id)

        try:
            amount = Decimal(str(raw_amount))
            if amount <= Decimal('0'):
                raise InvalidOperation()
        except (InvalidOperation, TypeError, ValueError):
            messages.error(request, 'يرجى إدخال مبلغ صحيح أكبر من الصفر')
            employees = Employee.objects.filter(payment_type='monthly', status='active')
            return render(request, 'absence_form.html', {'employees': employees, 'title': 'تسجيل خصم'})

        AbsenceRecord.objects.create(
            employee=employee,
            record_type=record_type,
            absence_date=absence_date,
            deduction_amount=amount,
            reason=reason
        )
        label = 'سلفة' if record_type == 'advance' else 'غياب'
        messages.success(request, f'تم تسجيل {label} للموظف {employee.full_name} بتاريخ {absence_date}')
        log(request.user, f' تسجيل خصم للموظف  {employee.full_name}')

        return redirect('absence_list')

    employees = Employee.objects.filter(payment_type='monthly', status='active')
    return render(request, 'absence_form.html', {'employees': employees, 'title': 'تسجيل خصم'})


@login_required
def absence_list(request):
    record_type = request.GET.get('type')
    absences = AbsenceRecord.objects.all().select_related('employee')
    if record_type in ('absence', 'advance'):
        absences = absences.filter(record_type=record_type)
    return render(request, 'absence_list.html', {
        'absences': absences,
        'selected_type': record_type or 'all',
    })


@login_required
@transaction.atomic
def monthly_salary_payment(request, employee_id):
    employee = get_object_or_404(Employee, pk=employee_id, payment_type='monthly')
    as_of_param = request.GET.get('as_of')
    ledger = employee.build_monthly_ledger(as_of_date=as_of_param or None)

    wallets = Wallets.objects.filter(currency='LYD', is_active=True).order_by('name')

    if request.method == 'POST':
        raw_amount = request.POST.get('amount')
        payment_date = request.POST.get('payment_date') or timezone.localdate()
        wallet_id = request.POST.get('wallet')
        notes = request.POST.get('notes')

        try:
            amount = Decimal(str(raw_amount))
            if amount <= Decimal('0'):
                raise InvalidOperation()
        except (InvalidOperation, TypeError, ValueError):
            messages.error(request, 'يرجى إدخال مبلغ صحيح أكبر من الصفر')
            return render(request, 'monthly_payment_form.html', {
                'employee': employee,
                'ledger': ledger,
                'wallets': wallets,
            })

        wallet = wallets.filter(pk=wallet_id).first()
        if not wallet:
            messages.error(request, 'يرجى اختيار محفظة صحيحة بعملة الدينار الليبي')
            return render(request, 'monthly_payment_form.html', {
                'employee': employee,
                'ledger': ledger,
                'wallets': wallets,
            })

        if amount > wallet.balance:
            messages.error(
                request,
                f'رصيد المحفظة «{wallet.name}» غير كافٍ. '
                f'المتاح: {wallet.balance} د.ل — المطلوب: {amount} د.ل'
            )
            return render(request, 'monthly_payment_form.html', {
                'employee': employee,
                'ledger': ledger,
                'wallets': wallets,
            })

        with transaction.atomic():
            wallet = Wallets.objects.select_for_update().get(pk=wallet.pk)

            wallet.balance = wallet.balance - amount
            wallet.save(update_fields=['balance', 'updated_at'])

            payment = MonthlySalaryPayment(
                employee=employee,
                amount=amount,
                payment_date=payment_date,
                wallet=wallet,          
                notes=notes,
                created_by=request.user
            )
            payment.save()

            

        messages.success(
            request,
            f'تم تسديد {amount} د.ل للموظف {employee.full_name} '
            f'وخصمها من محفظة «{wallet.name}»'
        )
        log(request.user,
            f'تم تسديد {amount} د.ل للموظف {employee.full_name} من محفظة {wallet.name}')

        return redirect('monthly_salary_statement', employee_id=employee.pk)

    return render(request, 'monthly_payment_form.html', {
        'employee': employee,
        'ledger': ledger,
        'wallets': wallets,
    })


@login_required
def monthly_salary_statement(request, employee_id):
    employee = get_object_or_404(Employee, pk=employee_id, payment_type='monthly')

    as_of_param = request.GET.get('as_of')
    ledger = employee.build_monthly_ledger(as_of_date=as_of_param or None)
    absences = AbsenceRecord.objects.filter(employee=employee, record_type='absence').order_by('-absence_date')
    advances = AbsenceRecord.objects.filter(employee=employee, record_type='advance').order_by('-absence_date')
    payments = MonthlySalaryPayment.objects.filter(employee=employee).order_by('-payment_date', '-id')

    total_deductions = ledger['total_deductions_all']
    total_bonuses = ledger['total_bonuses_all']
    total_entitlements = ledger['total_net_entitlements']
    total_paid = ledger['total_paid_all']
    remaining = ledger['total_remaining_due']
    advance_balance = ledger['advance_balance']

    context = {
        'employee': employee,
        'ledger': ledger,
        'monthly_rows': ledger['rows'],
        'absences': absences,
        'advances': advances,
        'payments': payments,
        'total_deductions': total_deductions,
        'total_bonuses': total_bonuses,
        'net_salary': total_entitlements,
        'total_paid': total_paid,
        'remaining': remaining,
        'advance_balance': advance_balance,
    }
    return render(request, 'monthly_statement.html', context)




@login_required
def expense_list(request):
    qs = Expense.objects.select_related('category').order_by('-expense_date')
    cat = request.GET.get('category', '')
    date_from = request.GET.get('date_from', '')
    date_to = request.GET.get('date_to', '')
    
    if cat:
        qs = qs.filter(category_id=cat)
    if date_from:
        qs = qs.filter(expense_date__gte=date_from)
    if date_to:
        qs = qs.filter(expense_date__lte=date_to)
    
    expenses = qs
    
    total = qs.aggregate(t=Sum('amount'))['t'] or 0
    
    context = {
        'expenses': expenses,
        'categories': ExpenseCategory.objects.all(),
        'selected_category': cat,
        'date_from': date_from,
        'date_to': date_to,
        'total_amount': total,
    }
    return render(request, 'expense_list.html', context)

@login_required
def expense_print(request):
    
    qs = Expense.objects.select_related('category').order_by('-expense_date')
    
    cat = request.GET.get('category', '')
    date_from = request.GET.get('date_from', '')
    date_to = request.GET.get('date_to', '')
    
    if cat:
        qs = qs.filter(category_id=cat)
    if date_from:
        qs = qs.filter(expense_date__gte=date_from)
    if date_to:
        qs = qs.filter(expense_date__lte=date_to)
    
    total = qs.aggregate(t=Sum('amount'))['t'] or 0
    
    category_name = 'جميع الفئات'
    if cat:
        category = ExpenseCategory.objects.filter(id=cat).first()
        if category:
            category_name = category.name
    
    context = {
        'expenses': qs,
        'total_amount': total,
        'date_from': date_from,
        'date_to': date_to,
        'category_name': category_name,
        'now': timezone.now(),
    }
    return render(request, 'expense_print.html', context)


@login_required
def expense_add(request):
    if request.method == 'POST':
        form = ExpenseForm(request.POST)
        if form.is_valid():
            with transaction.atomic():
                expense = form.save(commit=False)
                expense.created_by = request.user
                expense.save()

                wallet = expense.wallet
                wallet.balance = (wallet.balance or Decimal('0')) - expense.amount
                wallet.save(update_fields=['balance', 'updated_at'])

                FinancialTransaction.objects.create(
                    wallet=wallet,
                    transaction_type='expense',
                    amount=expense.amount,
                    description=f'مصروف: {expense.title}',
                    created_by=request.user,
                )

            log(request.user, f'تسجيل مصروف {expense.title} بقيمة {expense.amount} من محفظة {expense.wallet.name}')
            messages.success(request, 'تم تسجيل المصروف وخصمه من رصيد المحفظة')
            return redirect('expense_list')
    else:
        form = ExpenseForm()
    return render(request, 'expense_form.html', {'form': form})


@login_required
def expense_edit(request, pk):
    expense = get_object_or_404(Expense, pk=pk)
    old_wallet = expense.wallet
    old_amount = expense.amount

    if request.method == 'POST':
        form = ExpenseForm(request.POST, instance=expense)
        if form.is_valid():
            with transaction.atomic():
                expense = form.save()

                if old_wallet:
                    old_wallet.balance = (old_wallet.balance or Decimal('0')) + old_amount
                    old_wallet.save(update_fields=['balance', 'updated_at'])

                new_wallet = expense.wallet
                new_wallet.balance = (new_wallet.balance or Decimal('0')) - expense.amount
                new_wallet.save(update_fields=['balance', 'updated_at'])

                FinancialTransaction.objects.create(
                    wallet=new_wallet,
                    transaction_type='expense',
                    amount=expense.amount,
                    description=f'تعديل مصروف: {expense.title}',
                    created_by=request.user,
                )

            messages.success(request, 'تم تحديث المصروف وتعديل رصيد المحفظة')
            log(request.user, f'تعديل مصروف {expense.title} بقيمة {expense.amount}')
            return redirect('expense_list')
    else:
        form = ExpenseForm(instance=expense)

    return render(request, 'expense_form.html', {'form': form})


@login_required
def expense_delete(request, pk):
    expense = get_object_or_404(Expense, pk=pk)

    if request.method == 'POST':
        with transaction.atomic():
            wallet = expense.wallet
            if wallet:
                wallet.balance = (wallet.balance or Decimal('0')) + expense.amount
                wallet.save(update_fields=['balance', 'updated_at'])

                FinancialTransaction.objects.create(
                    wallet=wallet,
                    transaction_type='income',
                    amount=expense.amount,
                    description=f'إلغاء مصروف: {expense.title}',
                    created_by=request.user,
                )

            log(request.user, f'حذف مصروف {expense.title} بقيمة {expense.amount}')
            expense.delete()

        messages.success(request, 'تم حذف المصروف وإرجاع المبلغ إلى المحفظة')
        return redirect('expense_list')

    return render(request, 'confirm_delete.html', {'expense': expense})

@login_required
def expense_category_list(request):
    categories = ExpenseCategory.objects.all()
    return render(request, 'expense_category_list.html', {'categories': categories})


@login_required
def expense_category_add(request):
    if request.method == 'POST':
        form = ExpenseCategoryForm(request.POST)
        if form.is_valid():
            form.save()
            log(request.user, f'اضافة فئة :{form.cleaned_data["name"]}' )

            messages.success(request, 'تم إضافة الفئة')
            return redirect('expense_category_list')
    else:
        form = ExpenseCategoryForm()
    return render(request, 'expense_category_form.html', {'form': form})

@login_required
def expense_category_edit(request, pk):
    category = get_object_or_404(ExpenseCategory, pk=pk)
    
    if request.method == 'POST':
        form = ExpenseCategoryForm(request.POST, instance=category)
        if form.is_valid():
            form.save()
            log(request.user, f'تعديل فئة :{form.cleaned_data["name"]}' )

            messages.success(request, 'تم تحديث الفئة بنجاح')
            return redirect('expense_category_list')
    else:
        form = ExpenseCategoryForm(instance=category)
    
    context = {
        'form': form,
        'object': category,
        
    }
    return render(request, 'expense_category_form.html', context)


@login_required
def bonus_create(request):
    if request.method == 'POST':
        employee_id = request.POST.get('employee')
        amount = request.POST.get('amount')
        bonus_date = request.POST.get('bonus_date')
        reason = request.POST.get('reason')
        notes = request.POST.get('notes', '')

        employee = get_object_or_404(Employee, pk=employee_id)

        EmployeeBonus.objects.create(
            employee=employee,
            amount=amount,
            bonus_date=bonus_date,
            reason=reason,
            notes=notes,
            created_by=request.user
        )
        messages.success(
            request,
            f'تم تسجيل مكافأة {employee.full_name} بتاريخ {bonus_date}'
        )
        log(request.user, f' تسجيل مكافأة {employee.full_name} بتاريخ {bonus_date}')

        return redirect('bonus_list')

    employees = Employee.objects.filter(status='active')
    return render(request, 'bonus_form.html', {
        'employees': employees,
        'title': 'تسجيل مكافأة'
    })


@login_required
def bonus_list(request):
    bonuses = EmployeeBonus.objects.all().select_related('employee', 'created_by')
    return render(request, 'bonus_list.html', {'bonuses': bonuses})


@login_required
def bonus_delete(request, pk):
    bonus = get_object_or_404(EmployeeBonus, pk=pk)
    if request.method == 'POST':
        log(request.user, f'حذف مكافاة :{bonus.employee.full_name}')

        bonus.delete()
        messages.success(request, 'تم حذف تسجيل المكافأة')
        return redirect('bonus_list')
    return render(request, 'bonus_confirm_delete.html', {'bonus': bonus})











@login_required
def activity_log_list(request):
    qs = Activelog.objects.select_related('created_by').order_by('-created_at')

    user_id   = request.GET.get('user') or ''
    date_from = request.GET.get('date_from') or ''
    date_to   = request.GET.get('date_to') or ''
    q         = (request.GET.get('q') or '').strip()

    if user_id:
        qs = qs.filter(created_by_id=user_id)

    qs = filter_by_date(qs, "created_at", date_from, date_to)

    if q:
        qs = qs.filter(
            Q(notes__icontains=q) |
            Q(created_by__username__icontains=q) 
        )

    paginator = Paginator(qs, 30)
    page_obj = paginator.get_page(request.GET.get('page'))

    users = CustomUser.objects.all().only('id', 'username').order_by('username')

    params = request.GET.copy()
    params.pop('page', None)
    querystring = params.urlencode()

    context = {
        'page_obj': page_obj,
        'users': users,
        'total_count': qs.count(),
        'filters': {
            'user': user_id,
            'date_from': date_from,
            'date_to': date_to,
            'q': q,
        },
        'querystring': querystring,
    }
    return render(request, 'activity_log_list.html', context)

