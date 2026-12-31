
from django.urls import path
from .views import *


urlpatterns = [
    path('',home,name='home'),
    path('dashboard/', dashboard, name='dashboard'),

    path('accounts/login/', login_view, name='user_login'),
    path('logout/', logout_view, name='logout'),
    path('users/', users_list, name='users_list'),
    path('users/create/', user_create, name='user_create'),
    path('users/<int:pk>/edit/', user_edit, name='user_edit'),
    path('users/<int:pk>/delete/', user_delete, name='user_delete'),

    path('treasury/', treasury_overview, name='treasury_overview'),
    path('treasury/wallets/create/', wallet_create, name='wallet_create'),
    path('treasury/wallets/<int:pk>/edit/', wallet_edit, name='wallet_edit'),
    path('treasury/wallets/<int:wallet_id>/transaction/', wallet_transaction, name='wallet_transaction'),
    path('treasury/transactions/', transactions_list, name='transactions_list'), 
    path('treasury/wallets/<int:pk>/activate/', wallet_activate, name='wallet_activate'),
    path('treasury/wallets/transfer/', wallet_transfer, name='wallet_transfer'),
    path('treasury/currency-exchange/', currency_exchange, name='currency_exchange'),
    path('treasury/wallets/<int:pk>/add-balance/', wallet_add_balance, name='wallet_add_balance'),
    path('customers/', customers_list, name='customers_list'),
    path('customers/create/', customer_create, name='customer_create'),
    path('customers/<int:pk>/edit/', customer_update, name='customer_update'),
    path('customers/<int:pk>/delete/', customer_delete, name='customer_delete'),
    path('customers/<int:pk>/', customer_detail, name='customer_detail'),
    path('customers/payments/', customer_payment_list, name='customer_payment_list'),
    path('customers/quick-create/', customer_quick_create, name='customer_quick_create'), 
    path('customers/statment/<int:pk>', customer_statement, name='customer_statement'), 
       
    path('customers/<int:pk>/payments/', customer_payments, name='customer_payments'),
    path('customers/<int:customer_id>/payments/create/', payment_create, name='payment_create'),
    path('payments/<int:pk>/edit/', payment_update, name='payment_update'),
    path('payments/<int:pk>/delete/', payment_delete, name='payment_delete'),
    path('payments/<int:pk>/receipt/', payment_receipt_print, name='payment_receipt_print'),

    path("shipments/create/", shipment_file_create_view, name="shipment_create"),

    path("shipments/", shipment_list_view, name="shipment_list"),
    path("shipments/<int:shipment_pk>/", shipment_detail_view, name="shipment_detail"),
    path("shipments/<int:shipment_pk>/bl/add/", add_bill_of_lading_view, name="shipment_bl_add"),
    path("shipments/<int:pk>/edit/", shipment_file_update_view, name="shipment_file_update"), 
    path("shipments/<int:pk>/send-to-declaration/",shipment_file_send_to_declaration_view,name="shipment_to_declaration"),
    path("shipments/<int:pk>/submit-declaration/",shipment_file_submit_declaration_view,name="shipment_file_submit_declaration"),
    path('shipments/<int:pk>/finalize/', shipment_finalize, name='shipment_finalize'),
    path('shipments/<int:pk>/invoice/', shipment_invoice_print, name='shipment_invoice_print'),
    path("shipments/<int:shipment_pk>/invoice/print/", commercial_invoice_print_view, name="commercial_invoice_print"),
    path("bl/<int:bill_pk>/review/", bill_of_lading_review_view, name="bill_of_lading_review"),
    path('shipments/upcoming/', shipment_upcoming_view, name='shipment_upcoming'),
    path("bl/<int:bill_pk>/status/", shipment_bl_status_view, name="shipment_bl_status"),
    path("bl/<int:bill_pk>/process/", process_bill_now_view, name="process_bill_now"),
    path("bl/<int:bill_pk>/delete/",shipment_bl_delete,name="shipment_bl_delete"),
    path('shipments/<int:pk>/jl-print/', shipment_jl_print, name='shipment_jl_print'),
    path('shipments/<int:pk>/packing-list/print/',shipment_packing_list_print,name='shipment_packing_list_print'),
    path('shipments/<int:pk>/origin-print/',print_country_document,name='print_country_document'),

    
    
    path('expenses/shipments/', shipment_expense_list, name='shipment_expense_list'),
    path('expenses/shipments/create/', shipment_expense_create, name='shipment_expense_create'),
    path('expenses/shipments/create/<int:shipment_pk>/', shipment_expense_create, name='shipment_expense_create_for_shipment'),
    path('expenses/shipments/<int:pk>/edit/', shipment_expense_update, name='shipment_expense_update'),
    path('expenses/shipments/<int:pk>/delete/', shipment_expense_delete, name='shipment_expense_delete'),
    path('expenses/shipments/by-shipment/<int:shipment_pk>/', shipment_expenses_by_shipment, name='shipment_expenses_by_shipment'),
    path('expenses/shipments/by-supplier/<int:supplier_pk>/', shipment_expenses_by_supplier, name='shipment_expenses_by_supplier'),


    path("shipments/<int:shipment_pk>/print-declaration/", print_declaration, name="print_declaration"),
    path('expenses/',expense_list, name='expense_list'),
    path('expenses/add/',expense_add, name='expense_add'),
    path('expenses/<int:pk>/edit/',expense_edit, name='expense_edit'),
    path('expenses/<int:pk>/delete/',expense_delete, name='expense_delete'),
    path('expense-categories/',expense_category_list, name='expense_category_list'),
    path('expense-categories/add/',expense_category_add, name='expense_category_add'),
    path('expense-category/<int:pk>/edit/', expense_category_edit, name='expense_category_edit'),
    path('expense/print/', expense_print, name='expense_print'),

    path('suppliers/', supplier_list, name='supplier_list'),
    path('suppliers/create/', supplier_create, name='supplier_create'),
    path('suppliers/<int:pk>/', supplier_detail, name='supplier_detail'),
    path('suppliers/<int:pk>/edit/', supplier_update, name='supplier_update'),
    path('suppliers/<int:pk>/delete/', supplier_delete, name='supplier_delete'),

    path('shipment-expense-categories/', shipment_expense_category_list,name='shipment_expense_category_list'),
    path('shipment-expense-categories/create/', shipment_expense_category_create,name='shipment_expense_category_create'),
    path('shipment-expense-categories/<int:pk>/edit/', shipment_expense_category_update,name='shipment_expense_category_update'),
    path('shipment-expense-categories/<int:pk>/delete/', shipment_expense_category_delete,name='shipment_expense_category_delete'),    
    
    path('supplier-payments/', supplier_payment_list, name='supplier_payment_list'),
    path('supplier-payments/create/', supplier_payment_create, name='supplier_payment_create'),
    path('supplier-payments/create/<int:supplier_pk>/', supplier_payment_create, name='supplier_payment_create_for_supplier'),
    path('supplier-payments/<int:pk>/delete/', supplier_payment_delete, name='supplier_payment_delete'),

    path('hr/', hr_dashboard, name='hr_dashboard'),
    path('hr/employees/', employee_list, name='employee_list'),
    path('hr/employees/create/', employee_create, name='employee_create'),
    path('hr/employees/<int:pk>/edit/', employee_edit, name='employee_edit'),
    path('hr/employees/<int:pk>/delete/', employee_delete, name='employee_delete'),
    
    path('hr/absences/', absence_list, name='absence_list'),
    path('hr/absences/create/', absence_create, name='absence_create'),
    path('hr/absences/<int:pk>/delete/', absence_delete, name='absence_delete'),
    
    path('hr/monthly/<int:employee_id>/payment/', monthly_salary_payment, name='monthly_salary_payment'),
    path('hr/monthly/<int:employee_id>/statement/', monthly_salary_statement, name='monthly_salary_statement'),
    path('hr/bonuses/', bonus_list, name='bonus_list'),
    path('hr/bonuses/create/', bonus_create, name='bonus_create'),
    path('hr/bonuses/<int:pk>/delete/', bonus_delete, name='bonus_delete'),

    path('activity-log/', activity_log_list, name='activity_log_list'),

    
]  
  
  

