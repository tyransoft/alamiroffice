from django.db import models
from django.contrib.auth.models import AbstractUser
from django.core.validators import MinValueValidator, MaxValueValidator
from django.conf import settings
from django.db.models import Q,Sum
from decimal import Decimal
from django.conf import settings
from django.db import models
from django.utils import timezone
from datetime import date, datetime, timedelta
from django.core.cache import cache
# Create your models here.

class Role(models.TextChoices):
    SUPER_ADMIN = 'super_admin', 'مدير النظام'
    ADMIN = 'admin', 'مدير'
    ACCOUNTANT = 'accountant', 'محاسب'


class CustomUser(AbstractUser):
    role = models.CharField(max_length=30, choices=Role.choices, default=Role.SUPER_ADMIN, verbose_name='الدور')
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        verbose_name = 'مستخدم'
        verbose_name_plural = 'المستخدمون'

    def __str__(self):
        return f"{self.get_full_name() or self.username} ({self.get_role_display()})"

    def is_main_admin(self):
        return self.role in [Role.SUPER_ADMIN, Role.ADMIN]
    def can_see_all_data(self):
        return self.role in [Role.SUPER_ADMIN, Role.ADMIN]

    def is_accountant(self):
        return self.role == Role.ACCOUNTANT

class Wallets(models.Model):
    KIND_CHOICES = [
        ('cash', 'نقدي'),
        ('bank', 'بنكي')
    ]
    Currency_CHOICES = [
        ('USD', 'دولار أمريكي'),
        ('LYD', 'ليبي دينار'),
        ('EUR','اليورو'),
    ]

    name = models.CharField(max_length=255, verbose_name='اسم المحفظة')
    kind = models.CharField(max_length=255, choices=KIND_CHOICES, default='cash', verbose_name='نوع المحفظة')
    currency = models.CharField(max_length=3, choices=Currency_CHOICES, default='LYD', verbose_name='العملة')
    balance = models.DecimalField(max_digits=12, decimal_places=2, default=0.00)

    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)
    is_active = models.BooleanField(default=True, verbose_name='نشط')

    class Meta:
        verbose_name = 'محفظة'
        verbose_name_plural = 'المحافظ'

    def __str__(self):
        return f"{self.name} - الرصيد: {self.balance}"


class FinancialTransaction(models.Model):
    TRANSACTION_TYPE_CHOICES = [
        ('income', 'إيراد'),
        ('expense', 'مصروف')
    ]
    wallet = models.ForeignKey(Wallets, on_delete=models.CASCADE, related_name='transactions', verbose_name='المحفظة')
    transaction_type = models.CharField(max_length=10, choices=TRANSACTION_TYPE_CHOICES, verbose_name='نوع العملية')
    amount = models.DecimalField(max_digits=12, decimal_places=2, verbose_name='المبلغ')
    description = models.TextField(blank=True, null=True, verbose_name='الوصف')
    created_by = models.ForeignKey(CustomUser, on_delete=models.SET_NULL, null=True, blank=True, related_name='created_transactions', verbose_name='تمت العملية بواسطة')
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        verbose_name = 'عملية مالية'
        verbose_name_plural = 'العمليات المالية'

    def __str__(self):
        return f"{self.get_transaction_type_display()} - {self.amount} - {self.wallet.name}"    



class Customer(models.Model):

    full_name = models.CharField(max_length=30, verbose_name='الاسم الكامل')

    phone = models.CharField(max_length=20, blank=True, null=True , verbose_name='رقم الهاتف')

    address = models.TextField(blank=True , null=True , verbose_name='العنوان')
    lyd_debt_balance = models.DecimalField(max_digits=12, decimal_places=2, default=0,verbose_name='رصيد الدين')

    usd_debt_balance = models.DecimalField(max_digits=12, decimal_places=2, default=0,verbose_name='رصيد الدين الدولار')
    eur_debt_balance = models.DecimalField(max_digits=12, decimal_places=2, default=0,verbose_name='رصيد الدين اليورو')

    census_number=models.CharField(max_length=100,verbose_name='رقم الاحصاءة')
    created_by = models.ForeignKey('core.CustomUser', on_delete=models.SET_NULL,null=True, blank=True, verbose_name='أنشأ بواسطة' )
    is_active = models.BooleanField(default=True, verbose_name='نشط')
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        verbose_name = 'عميل'
        verbose_name_plural = 'العملاء'
        ordering = ['full_name']

    def __str__(self):
        return self.full_name


class CustomerPayment(models.Model):
    customer = models.ForeignKey(Customer, on_delete=models.CASCADE, related_name='payments')
    amount = models.DecimalField(max_digits=12, decimal_places=2, verbose_name='المبلغ المسدد')
    payment_date = models.DateTimeField(verbose_name='تاريخ التسديد')
    wallet = models.ForeignKey(Wallets, on_delete=models.PROTECT,  related_name='customer_payments', verbose_name='المحفظة')
    notes = models.TextField(blank=True, verbose_name='ملاحظات')
    receipt_number = models.CharField(max_length=50, unique=True, blank=True, verbose_name='رقم الإيصال')
    created_by = models.ForeignKey('core.CustomUser', on_delete=models.SET_NULL, null=True, verbose_name='تم بواسطة')
    created_at = models.DateTimeField(auto_now_add=True)
    
    class Meta:
        verbose_name = 'تسديد دين عميل'
        verbose_name_plural = 'تسديدات ديون العملاء'
        ordering = ['-payment_date']
    
    def __str__(self):
        return f"{self.customer.full_name} - {self.amount} - {self.payment_date}"
    
    def save(self, *args, **kwargs):
        if not self.receipt_number:
            self.receipt_number = self._generate_receipt_number()
        super().save(*args, **kwargs)
    
    def _generate_receipt_number(self):

       date_str = timezone.now().strftime('%Y%m%d')
       prefix = date_str

       last_number = CustomerPayment.objects.filter(
              receipt_number__startswith=prefix
       ).order_by('-receipt_number').values_list(
              'receipt_number', flat=True
       ).first()

       if last_number:
              try:
                     next_number = int(last_number[len(prefix):]) + 1
              except ValueError:
                     next_number = 1
       else:
              next_number = 1

       while True:
              receipt_number = f"{prefix}{next_number:04d}"

              exists = CustomerPayment.objects.filter(
                     receipt_number=receipt_number
              ).exists()

              if not exists:
                     return receipt_number

              next_number += 1





class ShipmentFile(models.Model):

    class ShipmentType(models.TextChoices):
        IMPORT = 'import', 'استيراد'
        EXPORT = 'export', 'تصدير'

    class TransportType(models.TextChoices):
        SEA = 'sea', 'بحري'
        AIR = 'air', 'جوي'

    class Stage(models.TextChoices):
        WAITING_BL = 'waiting_bl', 'بانتظار بوليصة الشحن'
        WAITING_DELIVERY = 'waiting_delivery', 'بانتظار إذن التسليم'
        PREPARING_DECLARATION = 'preparing_declaration', 'إعداد الإقرار الجمركي'
        WAITING_RELEASE = 'waiting_release', 'بانتظار الإفراج'
        COMPLETED = 'completed', 'تم إنهاء الشحنة'

    class FileStatus(models.TextChoices):
        OPEN = 'open', 'مفتوح'
        CLOSED = 'closed', 'مغلق'

    class FeeType(models.TextChoices):
        FIXED = 'fixed', 'مبلغ ثابت'
        PERCENTAGE = 'percentage', 'نسبة مئوية'
        BOTH = "both", "ثابتة + نسبة"

    file_number = models.CharField(max_length=30,unique=True,verbose_name='رقم الملف')
    customer = models.ForeignKey(Customer,on_delete=models.PROTECT,related_name='shipment_files',verbose_name='العميل')
    shipment_type = models.CharField(max_length=20,choices=ShipmentType.choices,default=ShipmentType.IMPORT,verbose_name='نوع العملية')
    credit_bank = models.CharField(max_length=50,null=True,blank=True,verbose_name='اسم المصرف')
    credit_number=models.CharField(max_length=100,null=True,blank=True,verbose_name='رقم الاعتماد')
    
    import_date = models.DateField(blank=True,null=True,verbose_name='تاريخ الاستيراد ')
    import_license = models.CharField(max_length=100,default='-',verbose_name='رخصة الاستيراد')
    transport_type = models.CharField(max_length=20,choices=TransportType.choices,default=TransportType.SEA,verbose_name='نوع النقل')
    notes = models.TextField(blank=True,verbose_name='ملاحظات',default="  ")
    fee_type = models.CharField(max_length=20,choices=FeeType.choices,default=FeeType.FIXED,verbose_name='طريقة احتساب الأتعاب')
    fixed_fee = models.DecimalField(max_digits=12,decimal_places=2,default=0,validators=[MinValueValidator(0)],verbose_name='الأتعاب الثابتة')
    fee_percentage = models.DecimalField(max_digits=5,decimal_places=2,default=0,validators=[MinValueValidator(0),MaxValueValidator(100)],verbose_name='نسبة الأتعاب %')
    fee_amount = models.DecimalField(max_digits=12,decimal_places=2,default=0,validators=[MinValueValidator(0)],verbose_name='قيمة الأتعاب')
    expected_delivery_date = models.DateField(blank=True,null=True,verbose_name='تاريخ الوصول المتوقع')

    current_stage = models.CharField(max_length=30,choices=Stage.choices,default=Stage.WAITING_BL,verbose_name='المرحلة الحالية')
    currency = models.CharField(max_length=3,choices=[('USD','دولار أمريكي'),('LYD','ليبي دينار'),('EUR','يورو')],default='LYD',verbose_name='العملة')
    status = models.CharField(max_length=20,choices=FileStatus.choices,default=FileStatus.OPEN,verbose_name='حالة الملف')
    
    customs_computer_number = models.CharField(max_length=100,default='34-80536',verbose_name='الحاسب الالي بالجمارك')
    assigned_to = models.CharField(max_length=100,default='احمد ابراهيم/620353/ب',verbose_name='المخول الجمركي')
    
    created_by = models.ForeignKey(settings.AUTH_USER_MODEL,on_delete=models.SET_NULL,null=True,blank=True,related_name='created_shipments',verbose_name='أنشئ بواسطة')
    created_at = models.DateTimeField(auto_now_add=True,verbose_name='تاريخ فتح الملف')
    updated_at = models.DateTimeField(auto_now=True,verbose_name='آخر تحديث')
    total_expenses = models.DecimalField(max_digits=10,decimal_places=2,default=0,verbose_name='إجمالي المصروفات')
    closed_at = models.DateTimeField(null=True,blank=True,verbose_name='تاريخ إغلاق الملف')
    #الايرادات
    total_invoice_amount = models.DecimalField(max_digits=12,decimal_places=2,default=0,verbose_name='إجمالي قيمةالفاتورة')   
    usd_total_invoice_amount = models.DecimalField(max_digits=12,decimal_places=2,default=0,verbose_name='إجمالي قيمة الفاتورة بالدولار')
    eur_total_invoice_amount = models.DecimalField(max_digits=12,decimal_places=2,default=0,verbose_name='إجمالي قيمة الفاتورة ياليورو')
    
    exchange_rate = models.DecimalField(max_digits=12,decimal_places=2,default=0,verbose_name='سعر الصرف')
    copeis_count = models.IntegerField(default=6,verbose_name='عدد النسخ')
    
    delivery_order=models.CharField(max_length=100,default='-',verbose_name='رقم امر التسليم')
    delivery_order_date = models.DateField(null=True,blank=True,verbose_name='تاريخ امر التسليم ')
    declared_at = models.DateField(null=True,blank=True,verbose_name='تاريخ تقديم الإقرار الجمركي')

    declar_approved_at = models.DateField(null=True,blank=True,verbose_name='تاريخ الموافقة علي الإقرار الجمركي')
    declar_number = models.CharField(max_length=200,default='-',verbose_name='رقم الاقرار')
    shipping_agent = models.CharField(max_length=200,blank=True,default='-',verbose_name='الوكيل الملاحي')
    class Meta:
        verbose_name = 'ملف شحنة'
        verbose_name_plural = 'ملفات الشحنات'
        ordering = ['-created_at']

    def __str__(self):
        return f"{self.file_number} - {self.customer.full_name}"

    def save(self, *args, **kwargs):
        if not self.file_number:
            self.file_number = self._generate_file_number()
        super().save(*args, **kwargs)

    def _generate_file_number(self):

       date_str = timezone.now().strftime('%Y%m%d')
       prefix = date_str

       last_number = self.__class__.objects.filter(
              file_number__startswith=prefix
       ).order_by('-file_number').values_list(
              'file_number', flat=True
       ).first()

       if last_number:
              try:
                     next_number = int(last_number[len(prefix):]) + 1
              except ValueError:
                     next_number = 1
       else:
              next_number = 1

       while True:
              file_number = f"{prefix}{next_number:04d}"

              exists = self.__class__.objects.filter(
                     file_number=file_number
              ).exists()

              if not exists:
                     return file_number

              next_number += 1
    def recalculate_total_expenses(self, save=True):
      total = self.expenses.aggregate(s=Sum('total_amount'))['s'] or Decimal('0')
      self.total_expenses = total
      if save:
        self.save(update_fields=['total_expenses', 'updated_at'])
      return total



class ShipmentBillOfLading(models.Model):

    class OCRStatus(models.TextChoices):
        PENDING = 'pending', 'لم تتم المعالجة'
        PROCESSED = 'processed', 'تم استخراج البيانات'
        PROCESSING = "processing", "قيد المعالجة"

        REVIEWED = 'reviewed', 'تمت المراجعة'
        FAILED = 'failed', 'فشل الاستخراج'

    shipment = models.ForeignKey(ShipmentFile,on_delete=models.PROTECT,blank=True,default="",related_name='bills_of_lading',verbose_name='ملف الشحنة')
    bill_number = models.CharField(max_length=100,verbose_name='رقم البوليصة')
    shipper = models.CharField(max_length=255,blank=True,verbose_name='الشاحن')
    consignee = models.CharField(max_length=255,blank=True,verbose_name='المستلم')
    vessel_name = models.CharField(max_length=255,blank=True,verbose_name='اسم السفينة')
    voyage_number = models.CharField(max_length=100,blank=True,verbose_name='رقم الرحلة')
    goods_kind = models.CharField(max_length=100,blank=True,verbose_name='نوع البضاعة')
    goods_description = models.TextField(verbose_name='وصف البضاعة')    

    port_of_loading = models.CharField(max_length=255,blank=True,verbose_name='ميناء الشحن')
    port_of_discharge = models.CharField(max_length=255,blank=True,verbose_name='ميناء التفريغ')
    shipment_date = models.DateField(null=True,blank=True,verbose_name='تاريخ الشحن')
    original_file = models.FileField(upload_to='shipments/bills_of_lading/',null=True,blank=True,verbose_name='ملف البوليصة الأصلي')
    approved = models.BooleanField(default=False,verbose_name='تم اعتماد البيانات')
    ocr_status = models.CharField(max_length=20,choices=OCRStatus.choices,default=OCRStatus.PENDING,verbose_name='حالة الاستخراج')
    total_weigth=models.DecimalField(max_digits=12,decimal_places=2,default=0,validators=[MinValueValidator(0)],verbose_name='اجمالي الوزن')
    total_packages=models.IntegerField(default=0,verbose_name='اجمالي الطرود')
    created_country=models.CharField(max_length=255,blank=True,verbose_name='بلد المنشأ')
    approved_by = models.ForeignKey('core.CustomUser',on_delete=models.SET_NULL,null=True,blank=True,related_name='approved_bills',verbose_name='اعتمد بواسطة')
    approved_at = models.DateTimeField(null=True,blank=True,verbose_name='تاريخ الاعتماد')
   
    notes = models.TextField(blank=True,verbose_name='ملاحظات')
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        verbose_name = 'بوليصة شحن'
        verbose_name_plural = 'بوالص الشحن'
        ordering = ['-created_at']

    def __str__(self):
        return self.bill_number


class ShipmentContainer(models.Model):

    bill_of_lading = models.ForeignKey(ShipmentBillOfLading,on_delete=models.CASCADE,related_name='containers',verbose_name='بوليصة الشحن')
    container_number = models.CharField(max_length=50,verbose_name='رقم الحاوية')
    container_type = models.CharField(max_length=50,blank=True,verbose_name='نوع الحاوية')
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)
    class Meta:
        verbose_name = 'حاوية'
        verbose_name_plural = 'الحاويات'
     
    def __str__(self):
        return self.container_number    

    


class CommercialInvoice(models.Model):

    shipment = models.ForeignKey(ShipmentFile,on_delete=models.PROTECT,related_name='commercial_invoices',verbose_name='ملف الشحنة')
    invoice_number = models.CharField(max_length=100,verbose_name='رقم الفاتورة التجارية')
    bill_of_lading = models.ForeignKey(ShipmentBillOfLading,on_delete=models.CASCADE ,null=True, blank=True,related_name='commercial_invoices',verbose_name='بوليصة الشحن')
    supplier_name = models.CharField(max_length=255,blank=True,verbose_name='اسم المورد')
    customer_name = models.CharField(max_length=255,blank=True,verbose_name='اسم العميل')

    invoice_date = models.DateField(null=True,blank=True,verbose_name='تاريخ الفاتورة')
    origin_country = models.CharField( max_length=100,blank=True, verbose_name='بلد المنشأ')
    exchange_rate = models.DecimalField(max_digits=16,decimal_places=3,null=True,blank=True,default=None,verbose_name="سعر صرف الدولار الجمركي",)

    usd_total_value = models.DecimalField(max_digits=16,decimal_places=3,null=True,blank=True,default=None,verbose_name="الاجمالي بالدولار")
    lyd_total_value = models.DecimalField(max_digits=16,decimal_places=3,null=True,blank=True,default=None,verbose_name="الاجمالي بالدينار")

    percentage = models.DecimalField(max_digits=5,decimal_places=4,choices=[(0.01, '0.01%'),(0.0125, '0.0125%'),(0.0225, '0.0225%'),(0.09, '0.09%'),(0.10, '0.10%'),(0.1125, '0.1125%'),],default=0.1125,verbose_name='نسبة')
    coasts = models.DecimalField(max_digits=16,decimal_places=3,null=True,blank=True,default=None,verbose_name="التكاليف")

    total_value_with_costs = models.DecimalField(max_digits=16,decimal_places=3,null=True,blank=True,default=None,verbose_name="الاجمالي+التكاليف")
    storage_location =models.CharField(max_length=255,blank=True,verbose_name='مكان التخزين')
   
    tariff_clause = models.CharField(max_length=255,blank=True,verbose_name='بند التعرفية')
    tax_category =models.DecimalField(max_digits=5,decimal_places=2,default=0,verbose_name='فئة الضريبة')
    tax_amount = models.DecimalField(max_digits=16,decimal_places=3,null=True,blank=True,default=None,verbose_name="قيمة الضريبة")
   
    notes = models.TextField(blank=True,verbose_name='ملاحظات')
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)
    class Meta:
        verbose_name = 'فاتورة تجارية'
        verbose_name_plural = 'الفواتير التجارية'
 

    def __str__(self):
        return self.invoice_number


class CommercialInvoiceItem(models.Model):

    invoice = models.ForeignKey(CommercialInvoice,on_delete=models.CASCADE,related_name='items',verbose_name='الفاتورة التجارية')
    item_name= models.CharField(max_length=250,verbose_name='اسم العنصر')
    container_number = models.CharField(null=True,blank=True,max_length=50,verbose_name='رقم الحاوية')


    class Meta:
        verbose_name = 'صنف فاتورة تجارية'
        verbose_name_plural = 'أصناف الفاتورة التجارية'
     
    def __str__(self):
        return self.item_name


class Supplier(models.Model):
    name= models.CharField(max_length=250,verbose_name='اسم المورد')
    debt = models.DecimalField(max_digits=16,decimal_places=2,default=0)
    created_at=models.DateField(auto_now_add=True)

    def __str__(self):
        return self.name

    def total_paid_lyd(self):
        total = (
            self.payments
            .filter(wallet__currency='LYD')
            .aggregate(s=Sum('amount'))['s']
        )
        return total or Decimal('0')

    @property
    def total_paid_lyd_display(self):
        return f"{self.total_paid_lyd():,.2f} د.ل"
class SupplierPayment(models.Model):
    supplier = models.ForeignKey(Supplier, on_delete=models.CASCADE, related_name='payments')
    amount = models.DecimalField(max_digits=12, decimal_places=3, verbose_name='المبلغ المسدد')
    payment_date = models.DateTimeField(verbose_name='تاريخ التسديد')
    wallet = models.ForeignKey(Wallets, null=True,on_delete=models.SET_NULL,  related_name='supplier_payments', verbose_name='المحفظة')
    notes = models.TextField(blank=True, verbose_name='ملاحظات')
    receipt_number = models.CharField(max_length=50, unique=True, blank=True, verbose_name='رقم الإيصال')
    created_by = models.ForeignKey('core.CustomUser', on_delete=models.SET_NULL, null=True, verbose_name='تم بواسطة')
    created_at = models.DateTimeField(auto_now_add=True)
    
    class Meta:
        verbose_name = 'تسديد دين لمورد'
        verbose_name_plural = 'تسديدات ديون الموردين'
        ordering = ['-payment_date']
    
    def __str__(self):
        return f"{self.supplier.name} - {self.amount} - {self.payment_date}"
    
    def save(self, *args, **kwargs):
        if not self.receipt_number:
            self.receipt_number = self._generate_receipt_number()
        super().save(*args, **kwargs)
    
    def _generate_receipt_number(self):

       date_str = timezone.now().strftime('%Y%m%d')
       prefix = date_str

       last_number = SupplierPayment.objects.filter(
              receipt_number__startswith=prefix
       ).order_by('-receipt_number').values_list(
              'receipt_number', flat=True
       ).first()

       if last_number:
              try:
                     next_number = int(last_number[len(prefix):]) + 1
              except ValueError:
                     next_number = 1
       else:
              next_number = 1

       while True:
              receipt_number = f"{prefix}{next_number:04d}"

              exists = SupplierPayment.objects.filter(
                     receipt_number=receipt_number
              ).exists()

              if not exists:
                     return receipt_number

              next_number += 1    
    

class ShipmentExpenseCategory(models.Model):
    name = models.CharField(max_length=100,unique=True,verbose_name='اسم التصنيف')
    name_en = models.CharField(max_length=100,null=True,verbose_name='اسم التصنيف الانجليزي')
    name_tr = models.CharField(max_length=100,null=True,verbose_name='اسم التصنيف بالتركي')


    is_active = models.BooleanField(default=True,verbose_name='نشط')

    def __str__(self):
        return self.name


class ShipmentExpense(models.Model):
    shipment = models.ForeignKey(ShipmentFile,on_delete=models.PROTECT,related_name='expenses',verbose_name='ملف الشحنة')
    category = models.ForeignKey(ShipmentExpenseCategory,on_delete=models.PROTECT,related_name='expenses',verbose_name='تصنيف المصروف')
    supplier = models.ForeignKey(Supplier,on_delete=models.SET_NULL , null=True,related_name='suppliers',verbose_name='المورد')

    description = models.CharField(max_length=255,blank=True,verbose_name='تفاصيل المصروف')
    due_amount = models.DecimalField(max_digits=14,decimal_places=3,validators=[MinValueValidator(0)],verbose_name='المبلغ المستحق')
    paid_from_due_amount = models.DecimalField(max_digits=14,decimal_places=3,verbose_name='المدفوع')
    remaining_amount=models.DecimalField(max_digits=14,decimal_places=3,verbose_name='الدين للمورد')
    commission = models.DecimalField(max_digits=14,decimal_places=3,default=0,verbose_name='العمولة')
    total_amount=models.DecimalField(max_digits=14,decimal_places=3,verbose_name='الاجمالي')
    supplier_payment = models.OneToOneField('SupplierPayment',on_delete=models.SET_NULL,null=True,blank=True,related_name='source_expense',verbose_name='دفعة المورد المرتبطة',)
    wallet = models.ForeignKey(Wallets, on_delete=models.PROTECT,  related_name='ship_expenses', verbose_name='المحفظة')
    expense_date = models.DateField(verbose_name='تاريخ المصروف')
    notes = models.TextField(blank=True,verbose_name='ملاحظات')
    created_by = models.ForeignKey(settings.AUTH_USER_MODEL,on_delete=models.SET_NULL,null=True,blank=True,verbose_name='أضيف بواسطة')
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)
    class Meta:
        verbose_name = 'مصروف شحنة'
        verbose_name_plural = 'مصروفات الشحنات'
        ordering = ['-expense_date', '-created_at']

    def __str__(self):
        return f'{self.category} - {self.total_amount}'




class ExpenseCategory(models.Model):
    name = models.CharField(max_length=200, verbose_name='اسم الفئة')
    description = models.TextField(blank=True, null=True, verbose_name='الوصف')
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        verbose_name = 'فئة مصروف'
        verbose_name_plural = 'فئات المصروفات'

    def __str__(self):
        return self.name

    @property
    def total_expenses(self):
        return self.expenses.aggregate(total=models.Sum('amount'))['total'] or 0


class Expense(models.Model):
    title = models.CharField(max_length=200, verbose_name='عنوان المصروف')
    amount = models.DecimalField(max_digits=15, decimal_places=0, verbose_name='المبلغ')
    wallet = models.ForeignKey(Wallets, on_delete=models.PROTECT,  related_name='expenses', verbose_name='المحفظة')
    expense_date = models.DateField(verbose_name='التاريخ')
    is_shipment_expense=models.BooleanField(default=False)
    shipment_expense= models.ForeignKey(ShipmentExpense, on_delete=models.SET_NULL, null=True,blank=True, related_name='expenses', verbose_name='مصروف الشحنة')

    category = models.ForeignKey(ExpenseCategory, on_delete=models.SET_NULL, null=True, blank=True, related_name='expenses', verbose_name='الفئة')
    description = models.TextField(blank=True, null=True, verbose_name='الوصف')
    created_by = models.ForeignKey(CustomUser, on_delete=models.SET_NULL, null=True, blank=True, verbose_name='سجّل بواسطة')
    created_at = models.DateTimeField(auto_now_add=True)
    supplier_payment = models.ForeignKey(
        'SupplierPayment',
        on_delete=models.SET_NULL,
        null=True, blank=True,
        related_name='general_expenses',
        verbose_name='دفعة مورد '
    )
    class Meta:
        verbose_name = 'مصروف'
        verbose_name_plural = 'المصروفات'
        ordering = ['-expense_date']

    def __str__(self):
        return f"{self.title} - {self.amount}"




def _month_start(d):
    return date(d.year, d.month, 1)


def _add_months(year, month, delta):
    total = (year * 12 + (month - 1)) + delta
    new_year = total // 12
    new_month = (total % 12) + 1
    return new_year, new_month


def _iter_months(start_d, end_d):
    curr_y, curr_m = start_d.year, start_d.month
    end_y, end_m = end_d.year, end_d.month
    while (curr_y, curr_m) <= (end_y, end_m):
        yield curr_y, curr_m
        curr_y, curr_m = _add_months(curr_y, curr_m, 1)

class Employee(models.Model):
    PAYMENT_TYPE_CHOICES = [
        ('monthly', 'شهري'),
    ]

    STATUS_CHOICES = [
        ('active', 'نشط'),
        ('inactive', 'غير نشط'),
        ('on_leave', 'في إجازة'),
    ]

    full_name = models.CharField(max_length=200, verbose_name='الاسم الكامل')
    position = models.CharField(max_length=200, verbose_name='الوظيفة')
    phone = models.CharField(max_length=30, blank=True, null=True, verbose_name='الهاتف')

    payment_type = models.CharField(max_length=20, choices=PAYMENT_TYPE_CHOICES, verbose_name='نظام الدفع')
    status = models.CharField(max_length=20, choices=STATUS_CHOICES, default='active', verbose_name='الحالة')

    monthly_salary = models.DecimalField(max_digits=15, decimal_places=0, default=0, verbose_name='الراتب الشهري')
    expected_work_days = models.IntegerField(default=26, verbose_name='أيام العمل المتوقعة شهرياً')

    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        verbose_name = 'موظف'
        verbose_name_plural = 'الموظفون'
        ordering = ['full_name']

    def __str__(self):
        return f"{self.full_name} - {self.position}"

    def _status_history_key(self):
      return f"emp_status_hist_{self.pk}"


    def _get_status_history(self):
     if not self.pk:
        return []

     return cache.get(self._status_history_key(), [])


    def _set_status_history(self, history):
      if self.pk:
        cache.set(
            self._status_history_key(),
            history,
            timeout=None
        )


    def _record_status_event(self, status, effective_date=None):
      if not self.pk:
        return

      event_date = effective_date or timezone.localdate()

      if isinstance(event_date, str):
        event_date = datetime.strptime(
            event_date, '%Y-%m-%d'
        ).date()

      history = self._get_status_history()

      history.append({
        'status': status,
        'date': event_date.isoformat()
      })

      history.sort(key=lambda x: x['date'])

      self._set_status_history(history)


    def _is_active_on(self, target_date):
      history = self._get_status_history()

      current_status = 'active'

      for event in history:
        event_date = datetime.strptime(
            event['date'], '%Y-%m-%d'
        ).date()

        if event_date <= target_date:
            current_status = event['status']
        else:
            break

      return current_status == 'active'

    def _salary_history_key(self):
        return f"emp_salary_hist_{self.pk}"

    def _get_salary_history(self):
        if not self.pk:
            return []
        return cache.get(self._salary_history_key(), [])

    def _set_salary_history(self, history):
        if not self.pk:
            return
        cache.set(self._salary_history_key(), history, timeout=None)

    def _record_salary_snapshot(self, salary_val, effective_date=None):
        if not self.pk:
            return
        eff_date = effective_date or timezone.localdate()
        if isinstance(eff_date, str):
            eff_date = datetime.strptime(eff_date, '%Y-%m-%d').date()

        salary_dec = Decimal(str(salary_val or 0))
        history = self._get_salary_history()

        ym_key = f"{eff_date.year:04d}-{eff_date.month:02d}"
        updated = False
        for item in history:
            if item.get('ym') == ym_key:
                item['salary'] = str(salary_dec)
                updated = True
                break

        if not updated:
            history.append({'ym': ym_key, 'salary': str(salary_dec)})
            history.sort(key=lambda x: x['ym'])

        self._set_salary_history(history)

    def save(self, *args, **kwargs):
      old_salary = None
      old_status = None
      is_new = self.pk is None

      if self.pk:
        old_data = (
            Employee.objects
            .filter(pk=self.pk)
            .values('monthly_salary', 'status')
            .first()
        )

        if old_data:
            old_salary = old_data['monthly_salary']
            old_status = old_data['status']

      super().save(*args, **kwargs)

      new_salary = Decimal(str(self.monthly_salary or 0))
      history = self._get_salary_history()

      if not history:
        self._record_salary_snapshot(
            new_salary,
            effective_date='2026-10-01'
        )

      elif (
        old_salary is not None
        and Decimal(str(old_salary)) != new_salary
      ):
        self._record_salary_snapshot(new_salary)

      if is_new:
        if self.status != 'active':
            self._record_status_event(
                self.status,
                timezone.localdate(self.created_at)
            )

      elif old_status != self.status:
        self._record_status_event(
            self.status,
            timezone.localdate()
        )

    def _salary_for_month(self, year, month):
        current_salary = Decimal(str(self.monthly_salary or 0))
        history = self._get_salary_history()
        if not history:
            return current_salary

        target_ym = f"{year:04d}-{month:02d}"
        matched = None
        for item in history:
            if item['ym'] <= target_ym:
                matched = Decimal(item['salary'])
            else:
                break

        return matched if matched is not None else current_salary

    def get_payment_type_display_ar(self):
        return dict(self.PAYMENT_TYPE_CHOICES).get(self.payment_type, self.payment_type)

    def _get_start_date(self):
        base_date = timezone.localdate(self.created_at) if self.created_at else timezone.localdate()
        earliest_candidates = [base_date]

        first_abs = self.absences.order_by('absence_date').values_list('absence_date', flat=True).first()
        if first_abs:
            earliest_candidates.append(first_abs)

        first_bonus = self.bonuses.order_by('bonus_date').values_list('bonus_date', flat=True).first()
        if first_bonus:
            earliest_candidates.append(first_bonus)

        first_pay = self.monthly_payments.order_by('payment_date').values_list('payment_date', flat=True).first()
        if first_pay:
            earliest_candidates.append(first_pay)

        return min(earliest_candidates)

    def build_monthly_ledger(self, as_of_date=None):
        if as_of_date is None:
            as_of_date = timezone.localdate()
        elif isinstance(as_of_date, str):
            as_of_date = datetime.strptime(as_of_date, '%Y-%m-%d').date()

        start_date = self._get_start_date()
        if _month_start(start_date) > _month_start(as_of_date):
            start_date = as_of_date

        absences_qs = self.absences.filter(
            record_type='absence',
            absence_date__lte=as_of_date
        )
        direct_advances_qs = self.absences.filter(
            record_type='advance',
            absence_date__lte=as_of_date
        ).exclude(reason__contains='[ADV_PAY_')

        bonuses_qs = self.bonuses.filter(
            bonus_date__lte=as_of_date
        )
        payments_qs = self.monthly_payments.filter(
            payment_date__lte=as_of_date
        ).order_by('payment_date', 'id')

        deductions_by_ym = {}
        for rec in absences_qs:
            key = (rec.absence_date.year, rec.absence_date.month)
            deductions_by_ym[key] = deductions_by_ym.get(key, Decimal('0')) + Decimal(rec.deduction_amount or 0)

        bonuses_by_ym = {}
        for bonus in bonuses_qs:
            key = (bonus.bonus_date.year, bonus.bonus_date.month)
            bonuses_by_ym[key] = bonuses_by_ym.get(key, Decimal('0')) + Decimal(bonus.amount or 0)

        advances_by_ym = {}
        for adv in direct_advances_qs:
            key = (adv.absence_date.year, adv.absence_date.month)
            advances_by_ym[key] = advances_by_ym.get(key, Decimal('0')) + Decimal(adv.deduction_amount or 0)

        payments_by_ym = {}
        total_paid_all = Decimal('0')
        for pay in payments_qs:
            amt = Decimal(pay.amount or 0)
            total_paid_all += amt
            key = (pay.payment_date.year, pay.payment_date.month)
            payments_by_ym[key] = payments_by_ym.get(key, Decimal('0')) + amt

        months = list(_iter_months(start_date, as_of_date))
        rows = []
        advance_pool = Decimal('0')
        pending_next_month_advance = Decimal('0')
        for y, m in months:

            base_salary = self._salary_for_month(y, m)

            if y == as_of_date.year and m == as_of_date.month:
              check_date = as_of_date
            else:
              next_year, next_month = _add_months(y, m, 1)

              check_date = (
                datetime(next_year, next_month, 1).date()
               - timedelta(days=1)
              )

            if not self._is_active_on(check_date):
              base_salary = Decimal('0')

            deductions = deductions_by_ym.get(
              (y, m), Decimal('0')
            )

            bonuses = bonuses_by_ym.get(
                  (y, m), Decimal('0')
                    )

            advance_pool += pending_next_month_advance
            pending_next_month_advance = advances_by_ym.get((y, m), Decimal('0'))

            gross_net = base_salary - deductions + bonuses
            if gross_net < Decimal('0'):
                gross_net = Decimal('0')

            direct_adv_deducted = min(advance_pool, gross_net)
            advance_pool -= direct_adv_deducted
            net_after_direct_adv = gross_net - direct_adv_deducted

            rows.append({
                'year': y,
                'month': m,
                'month_label': f"{y}-{m:02d}",
                'base_salary': base_salary,
                'deductions': deductions,
                'bonuses': bonuses,
                'advance_deducted': direct_adv_deducted,
                'net_due': net_after_direct_adv,
                'paid_allocated': Decimal('0'),
                'remaining': net_after_direct_adv,
                'payments_in_month': payments_by_ym.get((y, m), Decimal('0')),
            })

        advance_pool += pending_next_month_advance

        overpayment_pool = Decimal('0')
        for row in rows:
            if overpayment_pool > Decimal('0') and row['remaining'] > Decimal('0'):
                used_from_overpayment = min(overpayment_pool, row['remaining'])
                row['advance_deducted'] += used_from_overpayment
                row['net_due'] -= used_from_overpayment
                row['remaining'] -= used_from_overpayment
                overpayment_pool -= used_from_overpayment

            available_cash = payments_by_ym.get((row['year'], row['month']), Decimal('0'))

            if available_cash > Decimal('0'):
                for prev_row in rows:
                    if prev_row['remaining'] <= Decimal('0') or available_cash <= Decimal('0'):
                        continue
                    if (prev_row['year'], prev_row['month']) > (row['year'], row['month']):
                        break
                    alloc = min(prev_row['remaining'], available_cash)
                    prev_row['paid_allocated'] += alloc
                    prev_row['remaining'] -= alloc
                    available_cash -= alloc

                if available_cash > Decimal('0'):
                    overpayment_pool += available_cash

        advance_pool += overpayment_pool

        total_base_salaries = sum((r['base_salary'] for r in rows), Decimal('0'))
        total_deductions_all = sum((r['deductions'] for r in rows), Decimal('0'))
        total_bonuses_all = sum((r['bonuses'] for r in rows), Decimal('0'))
        total_net_entitlements = sum((r['net_due'] for r in rows), Decimal('0'))
        total_remaining_due = sum((r['remaining'] for r in rows), Decimal('0'))

        curr_y, curr_m = as_of_date.year, as_of_date.month
        curr_row = next((r for r in rows if r['year'] == curr_y and r['month'] == curr_m), None)

        return {
            'rows': rows,
            'current_month_row': curr_row,
            'months_count': len(rows),
            'total_base_salaries': total_base_salaries,
            'total_deductions_all': total_deductions_all,
            'total_bonuses_all': total_bonuses_all,
            'total_net_entitlements': total_net_entitlements,
            'total_paid_all': total_paid_all,
            'total_remaining_due': max(total_remaining_due, Decimal('0')),
            'advance_balance': max(advance_pool, Decimal('0')),
        }

    @property
    def total_absence_deductions(self):
        today = timezone.localdate()
        return self.absences.filter(
            record_type='absence',
            absence_date__year=today.year,
            absence_date__month=today.month
        ).aggregate(total=models.Sum('deduction_amount'))['total'] or Decimal('0')

    @property
    def total_monthly_paid(self):
        return self.monthly_payments.aggregate(total=models.Sum('amount'))['total'] or Decimal('0')

    @property
    def total_monthly_bonuses(self):
        today = timezone.localdate()
        return self.bonuses.filter(
            bonus_date__year=today.year,
            bonus_date__month=today.month
        ).aggregate(total=models.Sum('amount'))['total'] or Decimal('0')

    @property
    def net_monthly_salary(self):
        net = (
            Decimal(self.monthly_salary or 0)
            - Decimal(self.total_absence_deductions or 0)
            + Decimal(self.total_monthly_bonuses or 0)
        )
        return max(net, Decimal('0'))

    @property
    def total_cumulative_entitlements(self):
        return self.build_monthly_ledger()['total_net_entitlements']

    @property
    def advance_balance(self):
        return self.build_monthly_ledger()['advance_balance']

    @property
    def monthly_remaining(self):
        return self.build_monthly_ledger()['total_remaining_due']

class AbsenceRecord(models.Model):
    RECORD_TYPE_CHOICES = [
        ('absence', 'غياب'),
        ('advance', 'سلفة'),
    ]

    employee = models.ForeignKey(Employee, on_delete=models.CASCADE, related_name='absences', verbose_name='الموظف')
    record_type = models.CharField(
        max_length=20,
        choices=RECORD_TYPE_CHOICES,
        default='absence',
        verbose_name='نوع السجل'
    )
    absence_date = models.DateField(verbose_name='التاريخ')
    deduction_amount = models.DecimalField(max_digits=15, decimal_places=0, verbose_name='قيمة الخصم / السلفة')
    reason = models.CharField(max_length=200, blank=True, null=True, verbose_name='السبب / البيان')
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        verbose_name = 'تسجيل غياب أو سلفة'
        verbose_name_plural = 'سجل الغيابات والسلف'
        ordering = ['-absence_date']
        unique_together = ['employee', 'absence_date', 'record_type']

    def __str__(self):
        type_label = dict(self.RECORD_TYPE_CHOICES).get(self.record_type, self.record_type)
        return f"{self.employee.full_name} - {type_label} - {self.absence_date} - {self.deduction_amount}"


class MonthlySalaryPayment(models.Model):

    employee = models.ForeignKey(Employee, on_delete=models.CASCADE, related_name='monthly_payments', verbose_name='الموظف')
    amount = models.DecimalField(max_digits=15, decimal_places=0, verbose_name='المبلغ المدفوع')
    payment_date = models.DateField(verbose_name='تاريخ الدفع')
    wallet = models.ForeignKey(Wallets, on_delete=models.PROTECT,  related_name='monthsalary', verbose_name='المحفظة')

    receipt_number = models.CharField(max_length=200, unique=True, verbose_name='رقم الإيصال')
    notes = models.TextField(blank=True, null=True, verbose_name='ملاحظات')
    created_by = models.ForeignKey(CustomUser, on_delete=models.SET_NULL, null=True, blank=True, verbose_name='تم بواسطة')
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        verbose_name = 'دفعة راتب شهري'
        verbose_name_plural = 'مدفوعات الرواتب الشهرية'
        ordering = ['-payment_date']

    def __str__(self):
        return f"{self.employee.full_name} - {self.amount} - {self.receipt_number}"

    def save(self, *args, **kwargs):
        from core.models import ExpenseCategory, Expense

        is_new = self.pk is None
        paid_amount = Decimal(str(self.amount or 0))
        self.amount = paid_amount

        pay_date = self.payment_date
        if isinstance(pay_date, str):
            pay_date = datetime.strptime(pay_date, '%Y-%m-%d').date()
            self.payment_date = pay_date

        if not self.receipt_number:
            date_str = pay_date.strftime('%Y%m%d')
            last_payment = (
                MonthlySalaryPayment.objects
                .filter(receipt_number__startswith=date_str)
                .order_by('-id')
                .first()
            )
            if last_payment and last_payment.receipt_number:
                try:
                    last_num = int(last_payment.receipt_number[-4:])
                    new_num = last_num + 1
                except (ValueError, TypeError):
                    new_num = 1
            else:
                new_num = 1
            self.receipt_number = f"{date_str}{new_num:04d}"

        other_payments_total = Decimal('0')
        if not is_new:
            other_payments_total = (
                MonthlySalaryPayment.objects
                .filter(employee=self.employee)
                .exclude(pk=self.pk)
                .aggregate(total=models.Sum('amount'))['total'] or Decimal('0')
            )
        else:
            other_payments_total = (
                MonthlySalaryPayment.objects
                .filter(employee=self.employee)
                .aggregate(total=models.Sum('amount'))['total'] or Decimal('0')
            )

        ledger_before = self.employee.build_monthly_ledger(as_of_date=pay_date)
        net_entitlements_up_to_date = ledger_before['total_net_entitlements']
        remaining_before_this = max(net_entitlements_up_to_date - other_payments_total, Decimal('0'))
        overpayment_advance = max(paid_amount - remaining_before_this, Decimal('0'))

        super().save(*args, **kwargs)

        advance_tag = f"[ADV_PAY_{self.pk}]"
        existing_advance = AbsenceRecord.objects.filter(
            employee=self.employee,
            record_type='advance',
            reason__contains=advance_tag
        ).first()

        if overpayment_advance > Decimal('0'):
            same_day_advance = AbsenceRecord.objects.filter(
                employee=self.employee,
                absence_date=pay_date,
                record_type='advance'
            ).exclude(pk=existing_advance.pk if existing_advance else None).first()

            if existing_advance:
                existing_advance.absence_date = pay_date
                existing_advance.deduction_amount = overpayment_advance
                existing_advance.reason = f"سلفة فائض دفعة إيصال {self.receipt_number} {advance_tag}"
                existing_advance.save()
            elif same_day_advance:
                same_day_advance.deduction_amount = Decimal(same_day_advance.deduction_amount or 0) + overpayment_advance
                old_reason = same_day_advance.reason or ""
                if advance_tag not in old_reason:
                    same_day_advance.reason = f"{old_reason} | سلفة فائض دفعة إيصال {self.receipt_number} {advance_tag}".strip(" |")
                same_day_advance.save()
            else:
                AbsenceRecord.objects.create(
                    employee=self.employee,
                    record_type='advance',
                    absence_date=pay_date,
                    deduction_amount=overpayment_advance,
                    reason=f"سلفة فائض دفعة إيصال {self.receipt_number} {advance_tag}"
                )
        elif existing_advance:
            existing_advance.delete()

        receipt_marker = f"إيصال رقم {self.receipt_number}"
        existing_expense = Expense.objects.filter(description__contains=receipt_marker).first()
        category, _ = ExpenseCategory.objects.get_or_create(
             name='مرتبات الموظفين',
             defaults={
         'description': 'مصروفات رواتب الموظفين',
            })

        if is_new and not existing_expense and category:
            Expense.objects.create(
                title=f'صرف راتب شهري - {self.employee.full_name}',
                amount=paid_amount,
                expense_date=pay_date,
                wallet=self.wallet,
                category=category,
                description=f'تسديد راتب للموظف {self.employee.full_name} - {receipt_marker}',
                created_by=self.created_by
            )
        elif existing_expense:
            existing_expense.amount = paid_amount
            existing_expense.expense_date = pay_date
            existing_expense.title = f'صرف راتب شهري - {self.employee.full_name}'
            existing_expense.description = f'تسديد راتب للموظف {self.employee.full_name} - {receipt_marker}'
            existing_expense.save()

        tx_marker = f"[SALARY_TX_{self.pk}]"

        existing_tx = FinancialTransaction.objects.filter(
            description__contains=tx_marker
        ).first()

        if is_new and not existing_tx:
            FinancialTransaction.objects.create(
                wallet=self.wallet,
                transaction_type='expense',
                amount=paid_amount,
                description=f'صرف راتب شهري - {self.employee.full_name} - إيصال {self.receipt_number} {tx_marker}',
                created_by=self.created_by,
            )
        elif existing_tx:
            existing_tx.wallet = self.wallet
            existing_tx.amount = paid_amount
            existing_tx.description = (
                f'صرف راتب شهري - {self.employee.full_name} - '
                f'إيصال {self.receipt_number} {tx_marker}'
            )
            existing_tx.save()            


class EmployeeBonus(models.Model):
    employee = models.ForeignKey(
        Employee,
        on_delete=models.CASCADE,
        related_name='bonuses',
        verbose_name='الموظف'
    )
    amount = models.DecimalField(
        max_digits=15,
        decimal_places=0,
        verbose_name='قيمة المكافأة'
    )
    bonus_date = models.DateField(verbose_name='تاريخ المكافأة')
    reason = models.CharField(
        max_length=255,
        verbose_name='سبب المكافأة'
    )
    notes = models.TextField(blank=True, null=True)
    created_by = models.ForeignKey(
        CustomUser,
        on_delete=models.SET_NULL,
        null=True,
        blank=True
    )
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        verbose_name = 'مكافأة موظف'
        verbose_name_plural = 'مكافآت الموظفين'
        ordering = ['-bonus_date']

    def __str__(self):
        return f"{self.employee.full_name} - {self.amount}"            


class Activelog(models.Model):
    notes = models.TextField(blank=True, null=True)
    created_by = models.ForeignKey(CustomUser,on_delete=models.SET_NULL,null=True,blank=True)   
    created_at = models.DateTimeField(auto_now_add=True)

    def __str__(self):
        return f"{self.created_by.username}-{self.created_at}"
