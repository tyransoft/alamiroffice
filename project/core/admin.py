from django.contrib import admin
from .models import *


admin.site.register(CustomUser)  
admin.site.register(Customer)  
admin.site.register(CustomerPayment)  
admin.site.register(Wallets)  
admin.site.register(FinancialTransaction)  
admin.site.register(ShipmentFile)  
admin.site.register(ShipmentBillOfLading)  
admin.site.register(ShipmentContainer) 
admin.site.register(CommercialInvoice) 
admin.site.register(CommercialInvoiceItem)  
admin.site.register(ShipmentExpenseCategory)  
admin.site.register(ShipmentExpense)  
admin.site.register(ExpenseCategory)  
admin.site.register(Expense)  
admin.site.register(Employee)  
admin.site.register(AbsenceRecord)  
admin.site.register(MonthlySalaryPayment)  
admin.site.register(EmployeeBonus)  

admin.site.register(Activelog)  

