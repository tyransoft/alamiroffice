from decimal import Decimal
from django.core.validators import FileExtensionValidator
from django import forms
from django.contrib.auth.forms import UserCreationForm
from .models import *
from django.utils import timezone
from django.contrib.auth import get_user_model
from django.core.exceptions import ValidationError
from .utils import log

WIDGET_ATTRS = {
    'class': 'form-control',
    'placeholder': 'أدخل النص هنا'
}



DATE_ATTRS = {
    'class': 'form-control',
    'type': 'date'
      
}



class LoginForm(forms.Form):
    username = forms.CharField(
        label='اسم المستخدم',
        widget=forms.TextInput(attrs={'class': 'form-control', 'placeholder': 'أدخل اسم المستخدم', 'autofocus': True})
    )
    password = forms.CharField(
        label='كلمة المرور',
        widget=forms.PasswordInput(attrs={'class': 'form-control', 'placeholder': 'أدخل كلمة المرور'})
    )


class UserCreateForm(UserCreationForm):
    role = forms.ChoiceField(label='الدور', choices=Role.choices, widget=forms.Select(attrs={'class': 'form-select'}))


    class Meta:
        model = CustomUser
        fields = ['username', 'role',  'password1', 'password2']
        widgets = {
            'username': forms.TextInput(attrs={'class': 'form-control'}),
        }

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields['password1'].widget.attrs['class'] = 'form-control'
        self.fields['password2'].widget.attrs['class'] = 'form-control'
        self.fields['password1'].label = 'كلمة المرور'
        self.fields['password2'].label = 'تأكيد كلمة المرور'



class UserEditForm(forms.ModelForm):
    new_password = forms.CharField(
        label='كلمة المرور الجديدة',
        required=False,
        widget=forms.PasswordInput(attrs={
            'class': 'form-control',
            'placeholder': 'اتركه فارغاً إذا لا تريد تغيير كلمة المرور'
        })
    )

    confirm_password = forms.CharField(
        label='تأكيد كلمة المرور',
        required=False,
        widget=forms.PasswordInput(attrs={
            'class': 'form-control',
            'placeholder': 'أعد كتابة كلمة المرور الجديدة'
        })
    )

    class Meta:
        model = CustomUser
        fields = ['role', 'is_active']
        widgets = {
            'role': forms.Select(attrs={'class': 'form-select'}),
            'is_active': forms.CheckboxInput(
                attrs={'class': 'form-check-input'}
            ),
        }
        labels = {
            'role': 'الدور',
            'is_active': 'نشط',
        }

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)

    def clean(self):
        cleaned_data = super().clean()
        password = cleaned_data.get('new_password')
        confirm_password = cleaned_data.get('confirm_password')

        if password or confirm_password:
            if not password:
                self.add_error(
                    'new_password',
                    'يرجى إدخال كلمة المرور الجديدة'
                )
            elif password != confirm_password:
                self.add_error(
                    'confirm_password',
                    'كلمتا المرور غير متطابقتين'
                )

        return cleaned_data

    def save(self, commit=True):
        user = super().save(commit=False)
        password = self.cleaned_data.get('new_password')

        if password:
            user.set_password(password)

        if commit:
            user.save()
            self.save_m2m()

        return user


class WalletForm(forms.ModelForm):
    initial_balance = forms.DecimalField(
        max_digits=12,
        decimal_places=2,
        required=False,
        initial=0,
        label='الرصيد الافتتاحي',
        widget=forms.NumberInput(attrs={
            'class': 'form-control',
            'placeholder': '0.00',
            'step': '1',
            'min': '0'
        })
    )

    class Meta:
        model = Wallets
        fields = ['name', 'kind',  'currency']
        widgets = {
            'name': forms.TextInput(attrs={
                'class': 'form-control',
            }),
            'kind': forms.Select(attrs={'class': 'form-control'}),
            'currency': forms.Select(attrs={'class': 'form-control'}),
        }

    def save(self, commit=True, user=None):
        wallet = super().save(commit=False)
        initial = self.cleaned_data.get('initial_balance') or 0
        wallet.balance = initial

        if commit:
            wallet.save()
            if initial > 0:
                FinancialTransaction.objects.create(
                    wallet=wallet,
                    transaction_type='income',
                    amount=initial,
                    description='رصيد افتتاحي',
                    created_by=user,
                )
                log(user,'انشاء حركة مالية تلقائيا نتجية انشاء محفظة برصيد افتتاحي')
        return wallet


class WalletEditForm(forms.ModelForm):
    class Meta:
        model = Wallets
        fields = ['name', 'kind']  
        widgets = {
            'name': forms.TextInput(attrs={'class': 'form-control'}),
            'kind': forms.Select(attrs={'class': 'form-control'}),
        }

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)

class WalletTransactionForm(forms.Form):
    TRANSACTION_CHOICES = [
        ('income', 'إضافة رصيد (إيراد)'),
        ('expense', 'خصم رصيد (مصروف)'),
    ]

    transaction_type = forms.ChoiceField(
        choices=TRANSACTION_CHOICES,
        label='نوع العملية',
        widget=forms.Select(attrs={'class': 'form-control'})
    )
    amount = forms.DecimalField(
        max_digits=12,
        decimal_places=2,
        min_value=0.01,
        label='المبلغ',
        widget=forms.NumberInput(attrs={
            'class': 'form-control',
            'placeholder': '0.00',
            'step': '1',
            'min': '0.01'
        })
    )
    description = forms.CharField(
        required=False,
        label='الوصف',
        widget=forms.Textarea(attrs={
            'class': 'form-control',
            'rows': 3,
            'placeholder': 'سبب العملية (اختياري)'
        })
    )


class WalletTransferForm(forms.Form):
    from_wallet = forms.ModelChoiceField(
        queryset=Wallets.objects.filter(is_active=True).order_by('name'),
        label='من محفظة (المصدر) *',
        empty_label='اختر المحفظة المصدر',
        widget=forms.Select(attrs={'class': 'form-control'})
    )
    to_wallet = forms.ModelChoiceField(
        queryset=Wallets.objects.filter(is_active=True).order_by('name'),
        label='إلى محفظة (المستقبل) *',
        empty_label='اختر المحفظة المستقبلة',
        widget=forms.Select(attrs={'class': 'form-control'})
    )
    amount = forms.DecimalField(
        max_digits=12,
        decimal_places=2,
        min_value=0.01,
        label='المبلغ *',
        widget=forms.NumberInput(attrs={
            'class': 'form-control',
            'placeholder': '0.00',
            'step': '0.01',
            'min': '0.01'
        })
    )
    notes = forms.CharField(
        required=False,
        label='ملاحظات',
        widget=forms.Textarea(attrs={
            'class': 'form-control',
            'rows': 3,
            'placeholder': 'سبب النقل (اختياري)'
        })
    )

    def clean(self):
        cleaned = super().clean()
        from_wallet = cleaned.get('from_wallet')
        to_wallet = cleaned.get('to_wallet')
        amount = cleaned.get('amount')

        if from_wallet and to_wallet and from_wallet == to_wallet:
            raise forms.ValidationError('لا يمكن النقل لنفس المحفظة. اختر محفظتين مختلفتين.')

        if from_wallet and to_wallet and from_wallet.currency != to_wallet.currency:
            raise forms.ValidationError('لا يمكن النقل بين محفظتين بعملتين مختلفتين.   .')

        if from_wallet and amount and amount > from_wallet.balance:
            raise forms.ValidationError(
                f'رصيد المحفظة المصدر غير كافٍ. المتاح: {from_wallet.balance}'
            )

        return cleaned
CustomUser = get_user_model()


class TransactionFilterForm(forms.Form):
    wallet = forms.ModelChoiceField(
        queryset=Wallets.objects.all().order_by('name'),
        required=False,
        empty_label='كل المحافظ',
        label='المحفظة',
        widget=forms.Select(attrs={'class': 'form-control'})
    )
    transaction_type = forms.ChoiceField(
        choices=[('', 'كل الأنواع')] + FinancialTransaction.TRANSACTION_TYPE_CHOICES,
        required=False,
        label='نوع العملية',
        widget=forms.Select(attrs={'class': 'form-control'})
    )
    currency = forms.ChoiceField(          
        choices=[('', 'كل العملات')] + Wallets.Currency_CHOICES,
        required=False,
        label='العملة',
        widget=forms.Select(attrs={'class': 'form-control'})
    )
    user = forms.ModelChoiceField(
        queryset=CustomUser.objects.all().order_by('username'),
        required=False,
        empty_label='كل المستخدمين',
        label='المستخدم',
        widget=forms.Select(attrs={'class': 'form-control'})
    )
    date_from = forms.DateField(
        required=False,
        label='من تاريخ',
        widget=forms.DateInput(attrs={'class': 'form-control', 'type': 'date'})
    )
    date_to = forms.DateField(
        required=False,
        label='إلى تاريخ',
        widget=forms.DateInput(attrs={'class': 'form-control', 'type': 'date'})
    )    

    def clean(self):
       cleaned = super().clean()
       wallet = cleaned.get('wallet')
       currency = cleaned.get('currency')
       if wallet and currency and wallet.currency != currency:
              raise forms.ValidationError(
                     f'المحفظة "{wallet.name}" عملتها {wallet.get_currency_display()} '
                     f'ولا تطابق العملة المحددة.'
              )
       return cleaned


class CurrencyExchangeForm(forms.Form):
    from_wallet = forms.ModelChoiceField(
        queryset=Wallets.objects.filter(is_active=True),
        label='من محفظة',
        widget=forms.Select(attrs={'class': 'form-control', 'id': 'id_from_wallet'}),
    )
    to_wallet = forms.ModelChoiceField(
        queryset=Wallets.objects.filter(is_active=True),
        label='إلى محفظة',
        widget=forms.Select(attrs={'class': 'form-control', 'id': 'id_to_wallet'}),
    )
    amount = forms.DecimalField(
        max_digits=12, decimal_places=2, min_value=0.01,
        label='المبلغ',
        widget=forms.NumberInput(attrs={'class': 'form-control', 'step': '0.01', 'min': '0.01', 'id': 'id_amount'}),
    )
    exchange_rate = forms.DecimalField(
        max_digits=18, decimal_places=6, min_value=0.000001,
        label='سعر الصرف',
        widget=forms.NumberInput(attrs={'class': 'form-control', 'step': '0.1', 'min': '0.1', 'id': 'id_exchange_rate'}),
    )
    notes = forms.CharField(
        required=False, label='ملاحظات',
        widget=forms.Textarea(attrs={'class': 'form-control', 'rows': 2}),
    )

    def clean(self):
        cleaned = super().clean()
        frm = cleaned.get('from_wallet')
        to = cleaned.get('to_wallet')
        amount = cleaned.get('amount')
        rate = cleaned.get('exchange_rate')

        if frm and to:
            if frm.id == to.id:
                raise forms.ValidationError('لا يمكن التحويل إلى نفس المحفظة.')
            if frm.currency == to.currency:
                raise forms.ValidationError(
                    'هذه الصفحة مخصصة للتحويل بين عملات مختلفة. '
                    'استخدم "نقل رصيد" للتحويل بين محافظ بنفس العملة.'
                )
        if frm and amount and frm.balance < amount:
            self.add_error(
                'amount',
                f'الرصيد غير كافٍ في "{frm.name}". المتاح: {frm.balance} {frm.currency}'
            )

        return cleaned

    def converted_amount(self):
        amount = self.cleaned_data.get('amount') or Decimal('0')
        rate = self.cleaned_data.get('exchange_rate') or Decimal('0')
        return (amount * rate).quantize(Decimal('0.01'))  


class CustomerForm(forms.ModelForm):
    lyd_debt_balance = forms.DecimalField(
        max_digits=12,
        decimal_places=2,
        required=False,
        initial=0,
        label='الدين الافتتاحي (د.ل)',
        widget=forms.NumberInput(attrs={
            'class': 'form-control',
            'step': '0.01',
            'min': '0',
            'placeholder': '0.00',
        })
    )

    usd_debt_balance = forms.DecimalField(
        max_digits=12,
        decimal_places=2,
        required=False,
        initial=0,
        label='الدين الافتتاحي (USD)',
        widget=forms.NumberInput(attrs={
            'class': 'form-control',
            'step': '0.01',
            'min': '0',
            'placeholder': '0.00',
        })
    )

    eur_debt_balance = forms.DecimalField(
        max_digits=12,
        decimal_places=2,
        required=False,
        initial=0,
        label='الدين الافتتاحي (EUR)',
        widget=forms.NumberInput(attrs={
            'class': 'form-control',
            'step': '0.01',
            'min': '0',
            'placeholder': '0.00',
        })
    )

    class Meta:
        model = Customer
        fields = [
            'full_name', 'phone', 'address', 'census_number', 'is_active',
            'lyd_debt_balance', 'usd_debt_balance', 'eur_debt_balance',
        ]
        widgets = {
            'full_name': forms.TextInput(attrs={'class': 'form-control', 'placeholder': 'الاسم الكامل'}),
            'phone': forms.TextInput(attrs={'class': 'form-control', 'placeholder': '09xxxxxxxx'}),
            'census_number': forms.TextInput(attrs={'class': 'form-control', 'placeholder': 'XXXX'}),
            'address': forms.Textarea(attrs={'class': 'form-control', 'rows': 3, 'placeholder': 'العنوان'}),
            'is_active': forms.CheckboxInput(attrs={'class': 'form-check-input'}),
        }

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)

        if self.instance and self.instance.pk:
            for field_name in ('lyd_debt_balance', 'usd_debt_balance', 'eur_debt_balance'):
                self.fields[field_name].disabled = True
                self.fields[field_name].widget.attrs['readonly'] = True

    def save(self, commit=True):
        customer = super().save(commit=False)

        if not customer.pk:
            customer.lyd_debt_balance = self.cleaned_data.get('lyd_debt_balance') or Decimal('0')
            customer.usd_debt_balance = self.cleaned_data.get('usd_debt_balance') or Decimal('0')
            customer.eur_debt_balance = self.cleaned_data.get('eur_debt_balance') or Decimal('0')

        if commit:
            customer.save()
        return customer


class CustomerPaymentForm(forms.ModelForm):
    currency = forms.ChoiceField(
        choices=Wallets.Currency_CHOICES,
        label='العملة',
        widget=forms.Select(attrs={'class': 'form-control', 'id': 'id_currency'}),
    )

    class Meta:
        model = CustomerPayment
        fields = ['currency', 'amount', 'payment_date', 'wallet', 'notes']
        widgets = {
            'amount': forms.NumberInput(attrs={
                'class': 'form-control', 'placeholder': '0.00',
                'step': '0.01', 'min': '0.01'
            }),
            'payment_date': forms.DateTimeInput(attrs={
                'class': 'form-control', 'type': 'datetime-local'
            }),
            'wallet': forms.Select(attrs={'class': 'form-control', 'id': 'id_wallet'}),
            'notes': forms.Textarea(attrs={
                'class': 'form-control', 'rows': 3, 'placeholder': 'ملاحظات (اختياري)'
            }),
        }

    def __init__(self, *args, customer=None, **kwargs):
        super().__init__(*args, **kwargs)
        self.customer = customer

        self.fields['wallet'].queryset = Wallets.objects.filter(is_active=True).order_by('name')
        self.fields['wallet'].empty_label = 'اختر المحفظة'

        if self.instance.pk and self.instance.wallet_id:
            self.fields['currency'].initial = self.instance.wallet.currency

        if not self.instance.pk:
            self.fields['payment_date'].initial = timezone.now().strftime('%Y-%m-%dT%H:%M')

    def clean_amount(self):
        amount = self.cleaned_data.get('amount')
        if amount is None or amount <= 0:
            raise forms.ValidationError('المبلغ يجب أن يكون أكبر من صفر.')
        return amount

    def clean(self):
        cleaned = super().clean()
        currency = cleaned.get('currency')
        wallet = cleaned.get('wallet')
        amount = cleaned.get('amount')

        if wallet and currency and wallet.currency != currency:
            self.add_error(
                'wallet',
                f'المحفظة المختارة عملتها {wallet.get_currency_display()} '
                f'ولا تطابق العملة {dict(Wallets.Currency_CHOICES).get(currency, currency)}.'
            )

        if self.customer and currency and amount:
            debt_field = 'usd_debt_balance' if currency == 'USD' else 'lyd_debt_balance'

            current_debt = getattr(self.customer, debt_field)
            if self.instance.pk and self.instance.wallet_id:
                old_currency = self.instance.wallet.currency
                old_field = 'usd_debt_balance' if old_currency == 'USD' else 'lyd_debt_balance'
                if old_field == debt_field:
                    current_debt += self.instance.amount



        return cleaned

MAX_BL_FILE_SIZE = 20 * 1024 * 1024


def validate_bl_file(uploaded_file):
    if not uploaded_file:
        return uploaded_file
    if uploaded_file.size > MAX_BL_FILE_SIZE:
        raise ValidationError("حجم الملف يجب ألا يتجاوز 20 ميغابايت.")
    if not uploaded_file.name.lower().endswith(".pdf"):
        raise ValidationError("يجب أن يكون الملف بصيغة PDF.")
    return uploaded_file


def get_shipping_agent_suggestions():
    fixed_agents = [
        'SEDRALINES',
        'EVERGREEN',
        'COSGO',
        'AKKON',
        'ARKAS',
        'MEDKON',
    ]

    db_agents = ShipmentFile.objects.exclude(
        shipping_agent__isnull=True
    ).exclude(
        shipping_agent__exact=''
    ).values_list(
        'shipping_agent', flat=True
    ).distinct()

    return sorted(
        set(fixed_agents) | set(db_agents),
        key=str.casefold
    )


class ShipmentFileBaseForm(forms.ModelForm):

    customer = forms.ModelChoiceField(
        queryset=Customer.objects.filter(is_active=True),
        label="العميل",
        required=True,
        widget=forms.Select(attrs={
            "class": "form-control",
            "id": "id_customer",
            "data-search": "true",
        }),
    )
    transport_type = forms.ChoiceField(
        choices=ShipmentFile.TransportType.choices,
        label="طريقة الشحن",
        required=True,
        widget=forms.Select(attrs={"class": "form-control", "id": "id_transport_type"}),
    )
    shipping_agent = forms.CharField(
        label="الوكيل الملاحي",
        required=False,
        widget=forms.TextInput(attrs={
            "class": "form-control",
            "id": "id_shipping_agent",
            "list": "shipping_agent_list",
            "placeholder": "اكتب أو اختر الوكيل الملاحي",
            "autocomplete": "off",
        }),
    )

    class Meta:
        model = ShipmentFile
        fields = [
            "customer",
            "shipment_type",
            "transport_type",
            "shipping_agent",
            "customs_computer_number",
            "assigned_to",
            "expected_delivery_date",
            "import_date",
            "import_license",
            "delivery_order",
            "delivery_order_date",
            "notes",
        ]
        widgets = {
            "shipment_type": forms.Select(attrs={"class": "form-control"}),
            "customs_computer_number": forms.TextInput(
                attrs={"class": "form-control", "placeholder": "34-80536"}
            ),
            "assigned_to": forms.TextInput(
                attrs={"class": "form-control", "placeholder": "احمد ابراهيم/620353/ب"}
            ),
            "expected_delivery_date": forms.DateInput(
                attrs={"type": "date", "class": "form-control"}
            ),
            "import_date": forms.DateInput(
                attrs={"type": "date", "class": "form-control"}
            ),
            "import_license": forms.TextInput(
                attrs={"class": "form-control", "placeholder": "رقم الرخصة"}
            ),
            "delivery_order": forms.TextInput(
                attrs={"class": "form-control", "placeholder": "رقم أمر التسليم"}
            ),
            "delivery_order_date": forms.DateInput(
                attrs={"type": "date", "class": "form-control"}
            ),
            "notes": forms.Textarea(attrs={"class": "form-control", "rows": 3}),
        }
 

    DELIVERY_ORDER_STAGES = (
        ShipmentFile.Stage.WAITING_DELIVERY,
        ShipmentFile.Stage.WAITING_BL,
    )

    def _stage_allows_delivery_order(self) -> bool:
        stage = getattr(self.instance, "current_stage", None)
        if not stage:
            return False
        return stage not in self.DELIVERY_ORDER_STAGES

    def clean_delivery_order(self):
        value = self.cleaned_data.get("delivery_order")
        if not self._stage_allows_delivery_order():
            return "-"
        return value or "-"

    def clean_delivery_order_date(self):
        value = self.cleaned_data.get("delivery_order_date")
        if not self._stage_allows_delivery_order():
            return None
        return value

    def clean(self):
        cleaned = super().clean()
        if not self._stage_allows_delivery_order():
            cleaned["delivery_order"] = "-"
            cleaned["delivery_order_date"] = None
        return cleaned

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields["delivery_order"].required = False
        self.fields["delivery_order_date"].required = False
        self.fields["shipping_agent"].required = False

        self.shipping_agent_suggestions = get_shipping_agent_suggestions()


class ShipmentFileCreateForm(ShipmentFileBaseForm):

    bl_file = forms.FileField(
        required=False,
        label="ملف البوليصة (اختياري)",
        validators=[
            FileExtensionValidator(allowed_extensions=["pdf"]),
            validate_bl_file,
        ],
        widget=forms.FileInput(
            attrs={
                "class": "form-control",
                "accept": ".pdf,application/pdf",
                "id": "id_bl_file",
            }
        ),
    )

    class Meta(ShipmentFileBaseForm.Meta):
        fields = ShipmentFileBaseForm.Meta.fields + ["bl_file"]

    def clean_bl_file(self):
        uploaded = self.cleaned_data.get("bl_file")
        if uploaded:
            validate_bl_file(uploaded)
        return uploaded

class ShipmentFileUpdateForm(ShipmentFileBaseForm):

    class Meta(ShipmentFileBaseForm.Meta):
        fields = [
            f for f in ShipmentFileBaseForm.Meta.fields
            if f not in ("delivery_order", "delivery_order_date")
        ] + [
            "current_stage",
            "status",
            "declar_number",
            "declared_at",
            "declar_approved_at",
            "delivery_order",
            "delivery_order_date",
        ]

        widgets = {
            **ShipmentFileBaseForm.Meta.widgets,
            "current_stage": forms.Select(attrs={"class": "form-control"}),
            "status": forms.Select(attrs={"class": "form-control"}),
            "declar_number": forms.TextInput(
                attrs={"class": "form-control", "placeholder": "رقم الإقرار الجمركي"}
            ),
            "declared_at": forms.DateInput(
                attrs={"type": "date", "class": "form-control"}
            ),
            "declar_approved_at": forms.DateInput(
                attrs={"type": "date", "class": "form-control"}
            ),
        }

    PROTECTED_FIELDS = ("total_expenses",)

    BASE_EDITABLE_FIELDS = (
        "customer",
        "shipment_type",
        "transport_type",
        "shipping_agent",
        "customs_computer_number",
        "assigned_to",
        "expected_delivery_date",
        "import_date",
        "import_license",
        "notes",
    )

    ALWAYS_EDITABLE = (
        "current_stage",
        "status",
    )

    STAGE_EDITABLE_FIELDS = {
        ShipmentFile.Stage.PREPARING_DECLARATION: (
            "delivery_order",
            "delivery_order_date",
        ),
        ShipmentFile.Stage.WAITING_RELEASE: (
            "declar_number",
            "declared_at",
            "declar_approved_at",
        ),
        ShipmentFile.Stage.COMPLETED: None, 
    }

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)

        self.fields["current_stage"].required = True
        self.fields["status"].required = True

        for name in ("declar_number", "declared_at", "declar_approved_at"):
            self.fields[name].required = False

        for f in self.PROTECTED_FIELDS:
            if f in self.fields:
                self.fields[f].disabled = True

        self._apply_stage_rules()

    def _is_closed(self) -> bool:
        if not self.instance or not self.instance.pk:
            return False
        return self.instance.status == ShipmentFile.FileStatus.CLOSED

    def _editable_for_current_stage(self) -> set:
        stage = getattr(self.instance, "current_stage", None)

        editable = set(self.BASE_EDITABLE_FIELDS) | set(self.ALWAYS_EDITABLE)

        stage_fields = self.STAGE_EDITABLE_FIELDS.get(stage, ())
        if stage_fields is None:
            editable |= {
                name for name in self.fields
                if name not in self.PROTECTED_FIELDS
            }
        else:
            editable |= set(stage_fields)

        return editable

    def _apply_stage_rules(self):
      
        if not self.instance or not self.instance.pk:
            return

        editable = self._editable_for_current_stage()

        if self._is_closed():
            editable = set(self.ALWAYS_EDITABLE)

        for name, field in self.fields.items():
            if name in self.PROTECTED_FIELDS:
                field.disabled = True
                continue
            if name in editable:
                field.disabled = False
            else:
                field.disabled = True
                field.required = False

        if not self._stage_allows_delivery_order():
            for name in ("delivery_order", "delivery_order_date"):
                if name in self.fields:
                    self.fields[name].disabled = True
                    self.fields[name].widget.attrs["class"] += " d-none"
                    self.fields[name].required = False

    def clean(self):
        cleaned = super().clean()

        if not self._stage_allows_delivery_order():
            cleaned["delivery_order"] = "-"
            cleaned["delivery_order_date"] = None

        for f in self.PROTECTED_FIELDS:
            if f in self.fields and f in cleaned:
                cleaned[f] = getattr(self.instance, f)

        if self.instance and self.instance.pk:
            for name, field in self.fields.items():
                if field.disabled and name not in self.ALWAYS_EDITABLE:
                    original = getattr(self.instance, name, None)
                    if name in cleaned:
                        cleaned[name] = original

        return cleaned

class BillOfLadingReviewForm(forms.ModelForm):
    original_file = forms.FileField(
        required=False,
        validators=[validate_bl_file],
        label="ملف بوليصة الشحن",
        widget=forms.FileInput(
            attrs={"class": "form-control", "accept": ".pdf,application/pdf"}
        ),
    )
    total_packages = forms.IntegerField(
        required=False,
        min_value=0,
        label="إجمالي عدد الطرود",
        widget=forms.NumberInput(attrs={"class": "form-control", "min": "0", "step": "1"}),
    )
    total_weigth = forms.DecimalField(
        required=False,
        max_digits=12,
        decimal_places=2,
        validators=[MinValueValidator(0)],
        label="إجمالي الوزن",
        widget=forms.NumberInput(
            attrs={"class": "form-control", "min": "0", "step": "0.001"}
        ),
    )

    class Meta:
        model = ShipmentBillOfLading
        fields = [
            "shipment",
            "bill_number",
            "shipper",
            "consignee",
            "vessel_name",
            "voyage_number",
            "goods_kind",
            "goods_description", 
            "port_of_loading",
            "port_of_discharge",
            "created_country",
            "shipment_date",
            "total_packages",
            "total_weigth",
            "original_file",
            "notes",
            "approved",
        ]
        widgets = {
            "shipment": forms.HiddenInput(),
            "bill_number": forms.TextInput(attrs={"class": "form-control"}),
            "shipper": forms.TextInput(attrs={"class": "form-control"}),
            "consignee": forms.TextInput(attrs={"class": "form-control"}),
            "vessel_name": forms.TextInput(attrs={"class": "form-control"}),
            "voyage_number": forms.TextInput(attrs={"class": "form-control"}),
            "goods_kind": forms.TextInput(attrs={"class": "form-control"}),
            "goods_description": forms.Textarea(attrs={"class": "form-control", "rows": 3}),  
            "port_of_loading": forms.TextInput(attrs={"class": "form-control"}),
            "port_of_discharge": forms.TextInput(attrs={"class": "form-control"}),
            "created_country": forms.TextInput(attrs={"class": "form-control"}),
            "shipment_date": forms.DateInput(attrs={"type": "date", "class": "form-control"}),
            "notes": forms.Textarea(attrs={"class": "form-control", "rows": 3}),
            "approved": forms.CheckboxInput(attrs={"class": "form-check-input"}),
        }

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        if "shipment" in self.fields:
            self.fields["shipment"].required = False

    def clean_total_packages(self):
        val = self.cleaned_data.get("total_packages")
        return 0 if val is None else val

    def clean_total_weigth(self):
        val = self.cleaned_data.get("total_weigth")
        return 0 if val is None else val


class ShipmentContainerRowForm(forms.Form):
    container_number = forms.CharField(required=False, max_length=50)
    container_type = forms.CharField(required=False, max_length=50)
   
class CargoItemRowForm(forms.Form):
    key = forms.CharField(required=False, max_length=64)
    description = forms.CharField(required=False, max_length=4000)
    container_number = forms.CharField(required=False)   




class SupplierForm(forms.ModelForm):
    class Meta:
        model = Supplier
        fields = ['name', 'debt']
        widgets = {
            'name': forms.TextInput(attrs={'class': 'form-control', 'placeholder': 'اسم المورد'}),
            'debt': forms.NumberInput(attrs={'class': 'form-control', 'step': '0.01', 'min': '0'}),
        }
    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)

        if self.instance and self.instance.pk:
            self.fields['debt'].disabled = True
            self.fields['debt'].help_text = 'الدين لا يمكن تعديله بعد إنشاء المورد.'
            self.fields['debt'].widget.attrs['readonly'] = True

    def clean_debt(self):
        debt = self.cleaned_data.get('debt') or Decimal('0')
        if debt < 0:
            raise forms.ValidationError('الدين لا يمكن أن يكون سالباً.')
        return debt


class SupplierPaymentForm(forms.ModelForm):
    class Meta:
        model = SupplierPayment
        fields = ['supplier', 'amount', 'payment_date', 'wallet', 'notes']
        widgets = {
            'supplier': forms.Select(attrs={'class': 'form-control'}),
            'amount': forms.NumberInput(attrs={'class': 'form-control', 'step': '0.01', 'min': '0', 'id': 'id_amount'}),
            'payment_date': forms.DateTimeInput(attrs={'class': 'form-control', 'type': 'datetime-local'}, format='%Y-%m-%dT%H:%M'),
            'wallet': forms.Select(attrs={'class': 'form-control'}),
            'notes': forms.Textarea(attrs={'class': 'form-control', 'rows': 3}),
        }

    def __init__(self, *args, **kwargs):
        self.request = kwargs.pop('request', None)
        self.supplier_pk = kwargs.pop('supplier_pk', None)
        super().__init__(*args, **kwargs)

        self.fields['payment_date'].input_formats = ['%Y-%m-%dT%H:%M']

        self.fields['supplier'].queryset = Supplier.objects.all().order_by('name')
        self.fields['supplier'].empty_label = '— اختر المورد —'

        self.fields['wallet'].queryset = Wallets.objects.filter(currency='LYD', is_active=True)
        self.fields['wallet'].empty_label = '— اختر المحفظة —'

        if self.supplier_pk:
            self.fields['supplier'].queryset = Supplier.objects.filter(pk=self.supplier_pk)
            self.fields['supplier'].initial = self.supplier_pk

        if self.instance and self.instance.pk and self.instance.wallet_id:
            current = self.instance.wallet
            if current and current.currency != 'LYD':
                self.fields['wallet'].queryset = (
                    self.fields['wallet'].queryset | Wallets.objects.filter(pk=current.pk)
                )

    def clean(self):
        cleaned = super().clean()
        supplier = cleaned.get('supplier')
        amount = cleaned.get('amount') or Decimal('0')
        wallet = cleaned.get('wallet')

        if amount <= 0:
            self.add_error('amount', 'المبلغ يجب أن يكون أكبر من صفر.')

        if wallet:
            if wallet.currency != 'LYD':
                self.add_error('wallet', 'المحفظة يجب أن تكون بعملة الدينار الليبي (LYD).')
            else:
                available = wallet.balance
                if self.instance and self.instance.pk:
                    if self.instance.wallet_id == wallet.pk:
                        available += (self.instance.amount or Decimal('0'))
                if amount > available:
                    self.add_error(
                        'wallet',
                        f'رصيد المحفظة غير كافٍ. المتاح: {available} — المطلوب: {amount}.'
                    )

        if supplier and amount > 0:
            max_debt = supplier.debt or Decimal('0')
            if self.instance and self.instance.pk:
                if self.instance.supplier_id == supplier.pk:
                    max_debt += (self.instance.amount or Decimal('0'))
            if amount > max_debt:
                self.add_error(
                    'amount',
                    f'المبلغ يتجاوز دين المورد. الدين المتاح: {max_debt} — المطلوب: {amount}.'
                )

        return cleaned


class ShipmentExpenseCategoryForm(forms.ModelForm):
    class Meta:
        model = ShipmentExpenseCategory
        fields = ['name','name_en','name_tr', 'is_active']
        widgets = {
            'name': forms.TextInput(attrs={
                'class': 'form-control',
                'placeholder': 'اسم التصنيف',
            }),
            'name_en': forms.TextInput(attrs={
                'class': 'form-control',
                'placeholder': 'اسم التصنيف بالانجليزي',
            }),
            'name_tr': forms.TextInput(attrs={
                            'class': 'form-control',
                            'placeholder': 'اسم التصنيف بالتركي',
                        }),


            'is_active': forms.CheckboxInput(attrs={'class': 'form-check-input'}),
        }

    def clean_name(self):
        name = (self.cleaned_data.get('name') or '').strip()
        if not name:
            raise forms.ValidationError('اسم التصنيف مطلوب.')

        qs = ShipmentExpenseCategory.objects.filter(name__iexact=name)
        if self.instance and self.instance.pk:
            qs = qs.exclude(pk=self.instance.pk)
        if qs.exists():
            raise forms.ValidationError('يوجد تصنيف بنفس الاسم بالفعل.')

        return name

class ShipmentExpenseForm(forms.ModelForm):
    class Meta:
        model = ShipmentExpense
        fields = [
            'category', 'supplier',
            'description', 'due_amount', 'paid_from_due_amount',
            'commission', 'wallet', 'expense_date',
            'notes',
        ]
        widgets = {
            'category': forms.Select(attrs={'class': 'form-control'}),
            'supplier': forms.Select(attrs={'class': 'form-control'}),
            'description': forms.TextInput(attrs={'class': 'form-control', 'placeholder': 'تفاصيل المصروف'}),
            'due_amount': forms.NumberInput(attrs={'class': 'form-control', 'step': '0.001', 'min': '0', 'id': 'id_due_amount'}),
            'paid_from_due_amount': forms.NumberInput(attrs={'class': 'form-control', 'step': '0.001', 'min': '0', 'id': 'id_paid_from_due_amount'}),
            'commission': forms.NumberInput(attrs={'class': 'form-control', 'step': '0.001', 'min': '0', 'id': 'id_commission'}),
            'wallet': forms.Select(attrs={'class': 'form-control'}),
            'expense_date': forms.DateInput(attrs={'class': 'form-control', 'type': 'date'}),
            'notes': forms.Textarea(attrs={'class': 'form-control', 'rows': 3}),
        }

    def __init__(self, *args, **kwargs):
        self.request = kwargs.pop('request', None)
        self.shipment = kwargs.pop('shipment', None) 
        super().__init__(*args, **kwargs)

        self.fields['category'].empty_label = '— اختر التصنيف —'
        self.fields['supplier'].empty_label = '— اختر المورد —'
        self.fields['wallet'].empty_label = '— اختر المحفظة —'

        self.fields['wallet'].queryset = Wallets.objects.filter(
            currency='LYD',
            is_active=True,
        )
        self.fields['category'].queryset = ShipmentExpenseCategory.objects.filter(is_active=True)

        if self.instance and self.instance.pk and self.instance.category_id:
            current = self.instance.category
            if current and not current.is_active:
                self.fields['category'].queryset = (
                    self.fields['category'].queryset
                    | ShipmentExpenseCategory.objects.filter(pk=current.pk)
                )

    def clean(self):
        cleaned = super().clean()
        due = cleaned.get('due_amount') or Decimal('0')
        paid = cleaned.get('paid_from_due_amount') or Decimal('0')
        commission = cleaned.get('commission') or Decimal('0')
        wallet = cleaned.get('wallet')

        if paid > due:
            self.add_error('paid_from_due_amount',
                           'المبلغ المدفوع لا يمكن أن يتجاوز المبلغ المستحق.')

        if wallet and paid > 0:
            if wallet.currency != "LYD":
                self.add_error('wallet', 'المحفظة المختارة يجب أن تكون بعملة الدينار الليبي (LYD).')
            else:
                old_paid = Decimal('0')
                old_wallet = None
                if self.instance and self.instance.pk:
                    old_paid = self.instance.paid_from_due_amount or Decimal('0')
                    old_wallet = self.instance.wallet

                available = wallet.balance
                if old_wallet and old_wallet.pk == wallet.pk:
                    available += old_paid

                if paid > available:
                    self.add_error(
                        'wallet',
                        f"رصيد المحفظة غير كافٍ. المتاح: {available} — المطلوب: {paid}."
                    )

        cleaned['remaining_amount'] = due - paid
        cleaned['total_amount'] = due + commission
        return cleaned

    def save(self, commit=True):
        obj = super().save(commit=False)

        if self.shipment and not obj.shipment_id:
            obj.shipment = self.shipment

        obj.remaining_amount = self.cleaned_data['remaining_amount']
        obj.total_amount = self.cleaned_data['total_amount']

        if self.request and not obj.pk:
            obj.created_by = self.request.user

        if commit:
            obj.save()
        return obj    









class ExpenseForm(forms.ModelForm):
    wallet = forms.ModelChoiceField(
        queryset=Wallets.objects.none(),
        required=True,
        label='المحفظة',
        empty_label='اختر المحفظة',
        widget=forms.Select(attrs=WIDGET_ATTRS),
    )

    class Meta:
        model = Expense
        fields = ['title', 'amount', 'expense_date', 'category', 'wallet', 'description']
        widgets = {
            'title': forms.TextInput(attrs=WIDGET_ATTRS),
            'amount': forms.NumberInput(attrs={**WIDGET_ATTRS, 'step': '0.01', 'min': '0'}),
            'expense_date': forms.DateInput(attrs=DATE_ATTRS),
            'category': forms.Select(attrs=WIDGET_ATTRS),
            'description': forms.Textarea(attrs={**WIDGET_ATTRS, 'rows': 3}),
        }
        labels = {
            'title': 'عنوان المصروف',
            'amount': 'المبلغ (دينار)',
            'expense_date': 'التاريخ',
            'category': 'الفئة',
            'wallet': 'المحفظة',
            'description': 'الوصف',
        }

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields['wallet'].queryset = Wallets.objects.filter(
            currency='LYD',
            is_active=True
        ).order_by('name')

    def clean_amount(self):
        amount = self.cleaned_data.get('amount')
        if amount is None or amount <= 0:
            raise forms.ValidationError('المبلغ يجب أن يكون أكبر من صفر')
        return amount

    def clean(self):
        cleaned = super().clean()
        wallet = cleaned.get('wallet')
        amount = cleaned.get('amount')

        if wallet and amount:
            old_amount = 0
            if self.instance and self.instance.pk:
                old_amount = self.instance.amount or 0
                if self.instance.wallet_id != wallet.pk:
                    available = wallet.balance
                else:
                    available = wallet.balance + old_amount
            else:
                available = wallet.balance

            if amount > available:
                raise forms.ValidationError(
                    f'رصيد المحفظة «{wallet.name}» غير كافٍ. '
                    f'المتاح: {available} د.ل — المطلوب: {amount} د.ل'
                )
        return cleaned


class ExpenseCategoryForm(forms.ModelForm):
    class Meta:
        model = ExpenseCategory
        fields = ['name', 'description']
        widgets = {
            'name': forms.TextInput(attrs=WIDGET_ATTRS),
            'description': forms.Textarea(attrs={**WIDGET_ATTRS, 'rows': 3}),
        }
        labels = {'name': 'اسم الفئة', 'description': 'الوصف'}            


class EmployeeForm(forms.ModelForm):
    class Meta:
        model = Employee
        fields = '__all__'
        exclude = ['created_at']
     
    
    def clean(self):
        cleaned_data = super().clean()
        payment_type = cleaned_data.get('payment_type')
        
        if payment_type == 'monthly' and cleaned_data.get('monthly_salary', 0) <= 0:
            self.add_error('monthly_salary', 'الراتب الشهري مطلوب للموظف الشهري')

        
        return cleaned_data

class ShipmentFinalizeForm(forms.ModelForm):
    class Meta:
        model = ShipmentFile
        fields = [
            'fee_type', 'fixed_fee', 'fee_percentage',
            'currency', 'exchange_rate',
            'declar_number', 'declar_approved_at',
            'closed_at',
        ]
        widgets = {
            'fee_type': forms.Select(attrs={'class': 'form-control'}),
            'fixed_fee': forms.NumberInput(attrs={'class': 'form-control', 'step': '0.01', 'min': '0', 'id': 'id_fixed_fee'}),
            'fee_percentage': forms.NumberInput(attrs={'class': 'form-control', 'step': '0.01', 'min': '0', 'max': '100', 'id': 'id_fee_percentage'}),
            'currency': forms.Select(attrs={'class': 'form-control', 'id': 'id_currency'}),
            'exchange_rate': forms.NumberInput(attrs={'class': 'form-control', 'step': '0.001', 'min': '0', 'id': 'id_exchange_rate'}),
            'declar_number': forms.TextInput(attrs={'class': 'form-control', 'placeholder': 'رقم الإقرار الجمركي'}),
            'declar_approved_at': forms.DateInput(attrs={'class': 'form-control', 'type': 'date'}, format='%Y-%m-%d'),
            'closed_at': forms.DateTimeInput(attrs={'class': 'form-control', 'type': 'datetime-local'}, format='%Y-%m-%dT%H:%M'),
        }

    def __init__(self, *args, **kwargs):
        self.request = kwargs.pop('request', None)
        super().__init__(*args, **kwargs)
        self.fields['closed_at'].input_formats = ['%Y-%m-%dT%H:%M']
        self.fields['closed_at'].required = False
        self.fields['fixed_fee'].required = False
        self.fields['fee_percentage'].required = False
        self.fields['exchange_rate'].required = False
        self.fields['declar_approved_at'].input_formats = ['%Y-%m-%d']
        self.fields['declar_approved_at'].required = False
        self.fields['declar_number'].required = False

    def clean(self):
        cleaned = super().clean()
        fee_type = cleaned.get('fee_type')
        fixed_fee = cleaned.get('fixed_fee') or Decimal('0')
        percentage = cleaned.get('fee_percentage') or Decimal('0')
        currency = cleaned.get('currency')
        rate = cleaned.get('exchange_rate') or Decimal('0')

        if fee_type in ('fixed', 'both') and fixed_fee <= 0:
            self.add_error('fixed_fee', 'يجب إدخال الأتعاب الثابتة.')

        if fee_type in ('percentage', 'both') and percentage <= 0:
            self.add_error('fee_percentage', 'يجب إدخال نسبة الأتعاب.')

        if currency in ('USD', 'EUR') and rate <= 0:
            self.add_error('exchange_rate', 'يجب إدخال سعر الصرف عند اختيار الدولار أو اليورو.')

        return cleaned