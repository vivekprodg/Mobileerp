import re
import uuid
from datetime import date, datetime
from decimal import Decimal, ROUND_HALF_UP
from django import forms
from django.forms import inlineformset_factory, BaseInlineFormSet
from django.utils.translation import gettext_lazy as _

from apps.purchases.models import (
    Supplier, PurchaseOrder, PurchaseOrderItem,
    GoodsReceivedNote, GRNItem, SupplierUdhaariLedger,
    PurchaseReturn, PurchaseReturnItem
)
from apps.inventory.models import Product, UnitOfMeasurement, UnitConversion
from apps.branches.models import Branch
from apps.core.models import SystemConfiguration
from apps.core.nepali_calendar import NepaliCalendar
from apps.core.utils.nepali_date_converter import parse_bs_date_components
from apps.accounting.models import AccountingFiscalYear


# ==============================================================================
# 1. SUPPLIER FORM
# ==============================================================================
class SupplierForm(forms.ModelForm):
    class Meta:
        model = Supplier
        fields = [
            'company_name', 'contact_person', 'phone_number', 'address', 'registration_number',
            'supplier_type', 'designation', 'alt_phone', 'email', 'pan_number', 'vat_number',
            'city', 'province', 'country',
            'credit_period_days', 'credit_limit', 'opening_balance', 'balance_type',
            'preferred_payment_method', 'bank_name', 'bank_account_number', 'account_holder_name',
            'bank_branch', 'qr_payment_details',
            'product_categories_supplied', 'brands_supplied', 'is_preferred', 'rating',
            'is_authorized_distributor', 'distributor_tier', 'warranty_support_available',
            'brand_authorization_details', 'warranty_claim_contact', 'doa_policy', 'defective_return_policy',
            'status', 'kyc_document', 'notes'
        ]
        widgets = {
            'company_name': forms.TextInput(attrs={'class': 'form-control', 'placeholder': 'e.g. Apex Mobile Importers Pvt. Ltd.'}),
            'contact_person': forms.TextInput(attrs={'class': 'form-control', 'placeholder': 'e.g. Ramesh Shrestha'}),
            'phone_number': forms.TextInput(attrs={'class': 'form-control font-monospace', 'placeholder': '98XXXXXXXX / 01XXXXXX'}),
            'address': forms.TextInput(attrs={'class': 'form-control', 'placeholder': 'e.g. Tamrakar Complex, 3rd Floor, Pako, New Road'}),
            'registration_number': forms.TextInput(attrs={'class': 'form-control font-monospace', 'placeholder': 'e.g. 102938/078/079'}),
            'supplier_type': forms.Select(attrs={'class': 'form-select'}),
            'designation': forms.TextInput(attrs={'class': 'form-control', 'placeholder': 'e.g. Managing Director / Sales Head'}),
            'alt_phone': forms.TextInput(attrs={'class': 'form-control font-monospace', 'placeholder': 'Optional secondary phone'}),
            'email': forms.EmailInput(attrs={'class': 'form-control', 'placeholder': 'billing@supplier.com.np'}),
            'pan_number': forms.TextInput(attrs={'class': 'form-control font-monospace', 'placeholder': '9-digit PAN (Optional)'}),
            'vat_number': forms.TextInput(attrs={'class': 'form-control font-monospace', 'placeholder': 'VAT Registration No.'}),
            'city': forms.TextInput(attrs={'class': 'form-control', 'placeholder': 'Kathmandu'}),
            'province': forms.Select(attrs={'class': 'form-select'}),
            'country': forms.TextInput(attrs={'class': 'form-control'}),
            'credit_period_days': forms.NumberInput(attrs={'class': 'form-control', 'min': '0', 'step': '1'}),
            'credit_limit': forms.NumberInput(attrs={'class': 'form-control font-monospace', 'step': '0.01', 'min': '0.00'}),
            'opening_balance': forms.NumberInput(attrs={'class': 'form-control font-monospace', 'step': '0.01', 'min': '0.00'}),
            'balance_type': forms.Select(attrs={'class': 'form-select'}),
            'preferred_payment_method': forms.Select(attrs={'class': 'form-select'}),
            'bank_name': forms.TextInput(attrs={'class': 'form-control', 'placeholder': 'e.g. Nabil Bank Ltd.'}),
            'bank_account_number': forms.TextInput(attrs={'class': 'form-control font-monospace', 'placeholder': 'e.g. 01201017500123'}),
            'account_holder_name': forms.TextInput(attrs={'class': 'form-control', 'placeholder': 'e.g. Apex Mobile Importers Pvt. Ltd.'}),
            'bank_branch': forms.TextInput(attrs={'class': 'form-control', 'placeholder': 'e.g. New Road Branch, Kathmandu'}),
            'qr_payment_details': forms.Textarea(attrs={'class': 'form-control font-monospace', 'rows': 2, 'placeholder': 'FonePay Merchant ID / QR payment remarks...'}),
            'product_categories_supplied': forms.TextInput(attrs={'class': 'form-control', 'placeholder': 'e.g. Smartphones, Optical Frames, Tempered Glass, Chargers'}),
            'brands_supplied': forms.TextInput(attrs={'class': 'form-control', 'placeholder': 'e.g. Samsung, Apple, Xiaomi, Vivo, Realme'}),
            'is_preferred': forms.CheckboxInput(attrs={'class': 'form-check-input'}),
            'rating': forms.Select(attrs={'class': 'form-select'}),
            'is_authorized_distributor': forms.CheckboxInput(attrs={'class': 'form-check-input'}),
            'distributor_tier': forms.Select(attrs={'class': 'form-select'}),
            'warranty_support_available': forms.CheckboxInput(attrs={'class': 'form-check-input'}),
            'brand_authorization_details': forms.Textarea(attrs={'class': 'form-control', 'rows': 2, 'placeholder': 'Official authorization certificate reference and brand coverage...'}),
            'warranty_claim_contact': forms.Textarea(attrs={'class': 'form-control', 'rows': 2, 'placeholder': 'Service center lab address, engineer contact numbers, and drop point...'}),
            'doa_policy': forms.Textarea(attrs={'class': 'form-control', 'rows': 2, 'placeholder': '7-Day DOA unboxed dead handset replacement policy...'}),
            'defective_return_policy': forms.Textarea(attrs={'class': 'form-control', 'rows': 2, 'placeholder': 'RMA policy for swollen batteries, green line display claims, and credit notes...'}),
            'status': forms.Select(attrs={'class': 'form-select'}),
            'kyc_document': forms.FileInput(attrs={'class': 'form-control', 'accept': '.pdf,.jpg,.jpeg,.png,.webp'}),
            'notes': forms.Textarea(attrs={'class': 'form-control', 'rows': 2, 'placeholder': 'Internal notes, distributor contact hierarchy, etc.'}),
        }

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields['company_name'].required = True
        self.fields['contact_person'].required = True
        self.fields['phone_number'].required = True
        self.fields['address'].required = True
        self.fields['registration_number'].required = True

        optional_fields = [
            'supplier_type', 'designation', 'alt_phone', 'email', 'pan_number', 'vat_number',
            'city', 'province', 'country', 'credit_period_days', 'credit_limit', 'opening_balance',
            'balance_type', 'preferred_payment_method', 'bank_name', 'bank_account_number',
            'account_holder_name', 'bank_branch', 'qr_payment_details', 'product_categories_supplied',
            'brands_supplied', 'is_preferred', 'rating', 'is_authorized_distributor',
            'distributor_tier', 'warranty_support_available', 'brand_authorization_details',
            'warranty_claim_contact', 'doa_policy', 'defective_return_policy', 'status',
            'kyc_document', 'notes'
        ]
        for f_name in optional_fields:
            if f_name in self.fields:
                self.fields[f_name].required = False

        if not self.instance.pk:
            self.fields['credit_limit'].initial = Decimal('0.00')
            self.fields['opening_balance'].initial = Decimal('0.00')
            self.fields['credit_period_days'].initial = 30
            self.fields['rating'].initial = 5
            self.fields['status'].initial = 'ACTIVE'

    def clean_company_name(self):
        val = self.cleaned_data.get('company_name', '').strip()
        if not val:
            raise forms.ValidationError(_("Company / Firm Name is strictly mandatory."))
        return val

    def clean_contact_person(self):
        val = self.cleaned_data.get('contact_person', '').strip()
        if not val:
            raise forms.ValidationError(_("Contact Person name is strictly mandatory."))
        return val

    def clean_phone_number(self):
        val = self.cleaned_data.get('phone_number', '').strip()
        if not val:
            raise forms.ValidationError(_("Primary mobile / phone number is strictly mandatory."))

        qs = Supplier.objects.filter(phone_number__iexact=val)
        if self.instance and self.instance.pk:
            qs = qs.exclude(pk=self.instance.pk)
        if qs.exists():
            raise forms.ValidationError(_(f"Supplier with phone number '{val}' is already registered."))
        return val

    def clean_address(self):
        val = self.cleaned_data.get('address', '').strip()
        if not val:
            raise forms.ValidationError(_("Street Address / Location is strictly mandatory."))
        return val

    def clean_registration_number(self):
        val = self.cleaned_data.get('registration_number', '').strip()
        if not val:
            raise forms.ValidationError(_("Government / Company Registration Number is strictly mandatory."))
        return val

    def clean_credit_limit(self):
        val = self.cleaned_data.get('credit_limit')
        return val if val is not None else Decimal('0.00')

    def clean_opening_balance(self):
        val = self.cleaned_data.get('opening_balance')
        return val if val is not None else Decimal('0.00')

    def clean_credit_period_days(self):
        val = self.cleaned_data.get('credit_period_days')
        return val if val is not None else 30

    def clean_rating(self):
        val = self.cleaned_data.get('rating')
        return val if val is not None else 5

    def clean_kyc_document(self):
        file_obj = self.cleaned_data.get('kyc_document')
        if file_obj:
            allowed_exts = ['pdf', 'jpg', 'jpeg', 'png', 'webp']
            ext = file_obj.name.split('.')[-1].lower() if '.' in file_obj.name else ''
            if ext not in allowed_exts:
                raise forms.ValidationError(_(f"Unsupported file format (.{ext}). Allowed: PDF, JPG, PNG, WebP."))
            if file_obj.size > 15 * 1024 * 1024:
                raise forms.ValidationError(_("Uploaded document exceeds maximum 15MB size limit."))
        return file_obj


# ==============================================================================
# 2. PURCHASE ORDER (PO) HEADER & LINE ITEM FORMSET
# ==============================================================================
class PurchaseOrderForm(forms.ModelForm):
    class Meta:
        model = PurchaseOrder
        fields = [
            'supplier',
            'order_date',
            'order_date_bs',
            'expected_delivery_date',
            'expected_delivery_date_bs',
            'notes'
        ]
        widgets = {
            'supplier': forms.Select(attrs={'class': 'form-select select2-enable', 'required': 'required'}),
            'order_date': forms.DateInput(attrs={'class': 'form-control', 'type': 'date', 'required': 'required'}),
            'order_date_bs': forms.TextInput(attrs={
                'class': 'form-control font-monospace nepali-datepicker',
                'placeholder': 'YYYY-MM-DD (BS)'
            }),
            'expected_delivery_date': forms.DateInput(attrs={'class': 'form-control', 'type': 'date'}),
            'expected_delivery_date_bs': forms.TextInput(attrs={
                'class': 'form-control font-monospace nepali-datepicker',
                'placeholder': 'YYYY-MM-DD (BS)'
            }),
            'notes': forms.Textarea(attrs={
                'class': 'form-control',
                'rows': 2,
                'placeholder': 'Special delivery instructions, consignment urgency, or payment terms...'
            }),
        }

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields['supplier'].queryset = Supplier.objects.filter(is_active=True).order_by('company_name')

        self.fields['supplier'].required = True
        self.fields['order_date'].required = True
        self.fields['order_date_bs'].required = False
        self.fields['expected_delivery_date'].required = False
        self.fields['expected_delivery_date_bs'].required = False
        self.fields['notes'].required = False

        if not self.instance.pk:
            today = date.today()
            self.fields['order_date'].initial = today
            try:
                bs_y, bs_m, bs_d = NepaliCalendar.ad_to_bs(today)
                self.fields['order_date_bs'].initial = NepaliCalendar.format_bs(bs_y, bs_m, bs_d, lang='en')
            except Exception:
                pass

    def clean(self):
        cleaned_data = super().clean()

        order_date = cleaned_data.get('order_date')
        order_date_bs = (cleaned_data.get('order_date_bs') or '').strip()

        target_order_ad = None
        target_order_bs = None
        target_fiscal_year = None

        if order_date_bs:
            try:
                bs_y, bs_m, bs_d = parse_bs_date_components(order_date_bs)
                target_order_ad = NepaliCalendar.bs_to_ad(bs_y, bs_m, bs_d)
                target_order_bs = f"{bs_y:04d}-{bs_m:02d}-{bs_d:02d}"
                target_fiscal_year = NepaliCalendar.get_fiscal_year(bs_y, bs_m)

                cleaned_data['order_date'] = target_order_ad
                cleaned_data['order_date_bs'] = target_order_bs
            except Exception as e:
                self.add_error('order_date_bs', _(f"Invalid Bikram Sambat order date format: {e}"))
                return cleaned_data
        elif order_date:
            try:
                ad_date = order_date.date() if isinstance(order_date, datetime) else order_date
                bs_y, bs_m, bs_d = NepaliCalendar.ad_to_bs(ad_date)
                target_order_ad = ad_date
                target_order_bs = NepaliCalendar.format_bs(bs_y, bs_m, bs_d, lang='en')
                target_fiscal_year = NepaliCalendar.get_fiscal_year(bs_y, bs_m)

                cleaned_data['order_date'] = target_order_ad
                cleaned_data['order_date_bs'] = target_order_bs
            except Exception as e:
                self.add_error('order_date', _(f"Could not convert order date to Nepali calendar: {e}"))
                return cleaned_data

        exp_date = cleaned_data.get('expected_delivery_date')
        exp_date_bs = (cleaned_data.get('expected_delivery_date_bs') or '').strip()

        if exp_date_bs:
            try:
                e_y, e_m, e_d = parse_bs_date_components(exp_date_bs)
                target_exp_ad = NepaliCalendar.bs_to_ad(e_y, e_m, e_d)
                cleaned_data['expected_delivery_date'] = target_exp_ad
                cleaned_data['expected_delivery_date_bs'] = f"{e_y:04d}-{e_m:02d}-{e_d:02d}"
            except Exception as e:
                self.add_error('expected_delivery_date_bs', _(f"Invalid Bikram Sambat expected delivery date format: {e}"))
        elif exp_date:
            try:
                exp_ad = exp_date.date() if isinstance(exp_date, datetime) else exp_date
                e_y, e_m, e_d = NepaliCalendar.ad_to_bs(exp_ad)
                cleaned_data['expected_delivery_date'] = exp_ad
                cleaned_data['expected_delivery_date_bs'] = NepaliCalendar.format_bs(e_y, e_m, e_d, lang='en')
            except Exception:
                pass

        if target_fiscal_year:
            locked_fy = AccountingFiscalYear.objects.filter(name=target_fiscal_year, is_closed=True).first()
            if locked_fy:
                active_open_fy = AccountingFiscalYear.objects.filter(is_closed=False).order_by('-start_date_ad').first()
                open_name = active_open_fy.name if active_open_fy else "an active open fiscal year"
                error_msg = _(
                    f"Order rejected: Date ({target_order_bs}) belongs to Fiscal Year {target_fiscal_year}, "
                    f"which is locked and audited. Only purchase orders in {open_name} are permitted."
                )
                self.add_error('order_date_bs', error_msg)
                self.add_error('order_date', error_msg)

        return cleaned_data


class PurchaseOrderItemForm(forms.ModelForm):
    VAT_RATE_CHOICES = [
        ('13.00', '13%'),
        ('0.00', '0%'),
    ]

    class Meta:
        model = PurchaseOrderItem
        fields = [
            'product',
            'unit',
            'ordered_quantity',
            'unit_cost_price',
            'vat_rate'
        ]
        widgets = {
            'product': forms.Select(attrs={'class': 'form-select form-select-sm select-po-product', 'required': 'required'}),
            'unit': forms.Select(attrs={'class': 'form-select form-select-sm select-po-unit'}),
            'ordered_quantity': forms.NumberInput(attrs={
                'class': 'form-control form-control-sm text-center font-monospace po-qty',
                'step': '1', 'min': '1', 'value': '1', 'required': 'required'
            }),
            'unit_cost_price': forms.NumberInput(attrs={
                'class': 'form-control form-control-sm text-end font-monospace po-price',
                'step': '0.01', 'min': '0.00', 'placeholder': '0.00', 'required': 'required'
            }),
            'vat_rate': forms.Select(
                attrs={'class': 'form-select form-select-sm po-vat-rate text-center', 'required': 'required'},
                choices=[
                    ('13.00', '13%'),
                    ('0.00', '0%'),
                ]
            ),
        }

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields['product'].required = True
        self.fields['ordered_quantity'].required = True
        self.fields['unit_cost_price'].required = True
        self.fields['vat_rate'].required = True
        self.fields['unit'].required = False

        if not self.instance.pk:
            self.fields['ordered_quantity'].initial = Decimal('1.000')
            self.fields['unit_cost_price'].initial = Decimal('0.00')
            self.fields['vat_rate'].initial = Decimal('13.00')

    def clean_ordered_quantity(self):
        qty = self.cleaned_data.get('ordered_quantity')
        if qty is None or qty <= Decimal('0.000'):
            raise forms.ValidationError(_("Ordered quantity must be greater than zero."))
        return qty

    def clean_unit_cost_price(self):
        price = self.cleaned_data.get('unit_cost_price')
        if price is None or price < Decimal('0.00'):
            raise forms.ValidationError(_("Unit cost price without VAT cannot be negative."))
        return price

    def clean_vat_rate(self):
        val = self.cleaned_data.get('vat_rate')
        if val is None:
            return Decimal('13.00')

        try:
            dec_val = Decimal(str(val))
        except Exception:
            raise forms.ValidationError(_("Invalid VAT rate format."))

        if dec_val not in [Decimal('13.00'), Decimal('0.00'), Decimal('13'), Decimal('0')]:
            raise forms.ValidationError(_("Invalid VAT rate. Only 13% or 0% are permitted."))

        return Decimal('13.00') if dec_val > Decimal('0.00') else Decimal('0.00')


PurchaseOrderItemFormSet = inlineformset_factory(
    PurchaseOrder,
    PurchaseOrderItem,
    form=PurchaseOrderItemForm,
    extra=2,
    can_delete=True
)


# ==============================================================================
# 3. GOODS RECEIVED NOTE (GRN) HEADER FORM
# ==============================================================================
class GoodsReceivedNoteForm(forms.ModelForm):
    # Optional non-model cheque settlement fields for clean HISAAV payment panel
    pay_by_cheque = forms.BooleanField(
        required=False,
        initial=False,
        widget=forms.CheckboxInput(attrs={'class': 'form-check-input'})
    )
    cheque_no = forms.CharField(
        required=False,
        max_length=100,
        widget=forms.TextInput(attrs={'class': 'form-control font-monospace', 'placeholder': 'Cheque #'})
    )
    cheque_date = forms.DateField(
        required=False,
        widget=forms.DateInput(attrs={'class': 'form-control font-monospace', 'type': 'date'})
    )

    class Meta:
        model = GoodsReceivedNote
        fields = [
            'supplier', 'branch', 'purchase_order',
            'supplier_bill_no', 'supplier_product_code', 'bill_date', 'bill_date_bs',
            'challan_no', 'challan_date', 'challan_date_bs',
            'bill_discount_type', 'bill_discount_input_value',
            'vat_handling_mode', 'is_vat_bill', 'vat_rate',
            'extra_freight_charge', 'customs_import_charge', 'other_handling_charge',
            'insurance_charge', 'other_overheads_charge',
            'distributor_mdms_certified', 'mdms_tax_invoice_ref',
            'paid_amount', 'warranty_provider', 'warranty_months',
            'authorized_service_center',
            'consignment_narration', 'receiving_notes', 'internal_notes', 'remarks'
        ]
        widgets = {
            'supplier': forms.Select(attrs={'class': 'form-select select2-enable'}),
            'branch': forms.Select(attrs={'class': 'form-select'}),
            'purchase_order': forms.Select(attrs={'class': 'form-select'}),
            'supplier_bill_no': forms.TextInput(attrs={'class': 'form-control font-monospace', 'placeholder': 'e.g. INV-9908'}),
            'supplier_product_code': forms.TextInput(attrs={'class': 'form-control', 'placeholder': 'e.g. BATCH-SAM-2024-Q3'}),
            'bill_date': forms.DateInput(attrs={'class': 'form-control', 'type': 'date'}),
            'bill_date_bs': forms.TextInput(attrs={'class': 'form-control font-monospace', 'placeholder': 'YYYY-MM-DD (BS)'}),
            'challan_no': forms.TextInput(attrs={'class': 'form-control font-monospace', 'placeholder': 'e.g. CH-2041'}),
            'challan_date': forms.DateInput(attrs={'class': 'form-control', 'type': 'date'}),
            'challan_date_bs': forms.TextInput(attrs={'class': 'form-control font-monospace', 'placeholder': 'YYYY-MM-DD (BS)'}),
            'bill_discount_type': forms.Select(attrs={'class': 'form-select'}),
            'bill_discount_input_value': forms.NumberInput(attrs={
                'class': 'form-control font-monospace', 'step': '0.01', 'min': '0.00', 'placeholder': '0.00'
            }),
            'vat_handling_mode': forms.Select(attrs={'class': 'form-select'}, choices=[
                ('EXCLUSIVE', _('VAT Excluded (Tax on Top)')),
                ('INCLUSIVE', _('VAT Included (Tax Extracted)')),
            ]),
            'is_vat_bill': forms.CheckboxInput(attrs={'class': 'form-check-input'}),
            'vat_rate': forms.HiddenInput(),
            'extra_freight_charge': forms.NumberInput(attrs={'class': 'form-control font-monospace', 'step': '0.01', 'min': '0.00'}),
            'customs_import_charge': forms.NumberInput(attrs={'class': 'form-control font-monospace', 'step': '0.01', 'min': '0.00'}),
            'other_handling_charge': forms.NumberInput(attrs={'class': 'form-control font-monospace', 'step': '0.01', 'min': '0.00'}),
            'insurance_charge': forms.NumberInput(attrs={'class': 'form-control font-monospace', 'step': '0.01', 'min': '0.00'}),
            'other_overheads_charge': forms.NumberInput(attrs={'class': 'form-control font-monospace', 'step': '0.01', 'min': '0.00'}),
            'distributor_mdms_certified': forms.CheckboxInput(attrs={'class': 'form-check-input'}),
            'mdms_tax_invoice_ref': forms.TextInput(attrs={'class': 'form-control', 'placeholder': 'e.g. NTA-PP-2081-82/9012 or Customs PP No.'}),
            'paid_amount': forms.NumberInput(attrs={'class': 'form-control font-monospace', 'step': '0.01', 'min': '0.00'}),
            'warranty_provider': forms.TextInput(attrs={'class': 'form-control', 'placeholder': 'e.g. Samsung Nepal Official / IMS'}),
            'warranty_months': forms.NumberInput(attrs={'class': 'form-control', 'step': '1', 'min': '0'}),
            'authorized_service_center': forms.TextInput(attrs={'class': 'form-control', 'placeholder': 'e.g. CTC Mall 5th Floor Service Center'}),
            'consignment_narration': forms.Textarea(attrs={'class': 'form-control', 'rows': 2, 'placeholder': 'General transaction note for general ledger...'}),
            'receiving_notes': forms.Textarea(attrs={'class': 'form-control', 'rows': 2, 'placeholder': 'Seal conditions, carton numbers, driver remarks...'}),
            'internal_notes': forms.Textarea(attrs={'class': 'form-control', 'rows': 2, 'placeholder': 'Approvals, QC test references, gate passes...'}),
            'remarks': forms.Textarea(attrs={'class': 'form-control', 'rows': 2, 'placeholder': 'Additional remarks...'}),
        }

    def __init__(self, *args, **kwargs):
        self.is_draft = kwargs.pop('is_draft', False)
        super().__init__(*args, **kwargs)

        if not self.is_draft:
            self.fields['supplier'].required = True
            self.fields['supplier_bill_no'].required = True
            self.fields['bill_date'].required = True
        else:
            self.fields['supplier'].required = False
            self.fields['supplier_bill_no'].required = False
            self.fields['bill_date'].required = False

        optional_fields = [
            'branch', 'purchase_order', 'supplier_product_code', 'bill_date_bs',
            'challan_no', 'challan_date', 'challan_date_bs',
            'bill_discount_type', 'bill_discount_input_value',
            'vat_handling_mode', 'is_vat_bill', 'vat_rate',
            'distributor_mdms_certified', 'mdms_tax_invoice_ref',
            'extra_freight_charge', 'customs_import_charge', 'other_handling_charge',
            'insurance_charge', 'other_overheads_charge',
            'paid_amount', 'pay_by_cheque', 'cheque_no', 'cheque_date',
            'warranty_provider', 'warranty_months',
            'authorized_service_center', 'consignment_narration', 'receiving_notes',
            'internal_notes', 'remarks'
        ]
        for f in optional_fields:
            if f in self.fields:
                self.fields[f].required = False

        if not self.instance.pk:
            today = date.today()
            self.fields['bill_date'].initial = today
            self.fields['challan_date'].initial = today
            try:
                bs_y, bs_m, bs_d = NepaliCalendar.ad_to_bs(today)
                bs_str = NepaliCalendar.format_bs(bs_y, bs_m, bs_d, lang='en')
                self.fields['bill_date_bs'].initial = bs_str
                self.fields['challan_date_bs'].initial = bs_str
            except Exception:
                pass

            self.fields['vat_handling_mode'].initial = 'EXCLUSIVE'
            self.fields['bill_discount_type'].initial = 'NONE'
            self.fields['bill_discount_input_value'].initial = Decimal('0.00')
            self.fields['vat_rate'].initial = Decimal('13.00')
            self.fields['warranty_months'].initial = 12
            self.fields['extra_freight_charge'].initial = Decimal('0.00')
            self.fields['customs_import_charge'].initial = Decimal('0.00')
            self.fields['other_handling_charge'].initial = Decimal('0.00')
            self.fields['insurance_charge'].initial = Decimal('0.00')
            self.fields['other_overheads_charge'].initial = Decimal('0.00')
            self.fields['paid_amount'].initial = Decimal('0.00')
            self.fields['distributor_mdms_certified'].initial = True

    def clean_vat_handling_mode(self):
        val = (self.cleaned_data.get('vat_handling_mode') or 'EXCLUSIVE').upper().strip()
        if val not in ['EXCLUSIVE', 'INCLUSIVE']:
            val = 'EXCLUSIVE'
        return val

    def clean_bill_discount_input_value(self):
        val = self.cleaned_data.get('bill_discount_input_value')
        if val is None or val < Decimal('0.00'):
            return Decimal('0.00')
        return val

    def clean_paid_amount(self):
        val = self.cleaned_data.get('paid_amount')
        if val is None or val < Decimal('0.00'):
            return Decimal('0.00')
        return val

    def clean_extra_freight_charge(self):
        val = self.cleaned_data.get('extra_freight_charge')
        return val if (val is not None and val >= Decimal('0.00')) else Decimal('0.00')

    def clean_customs_import_charge(self):
        val = self.cleaned_data.get('customs_import_charge')
        return val if (val is not None and val >= Decimal('0.00')) else Decimal('0.00')

    def clean_other_handling_charge(self):
        val = self.cleaned_data.get('other_handling_charge')
        return val if (val is not None and val >= Decimal('0.00')) else Decimal('0.00')

    def clean_insurance_charge(self):
        val = self.cleaned_data.get('insurance_charge')
        return val if (val is not None and val >= Decimal('0.00')) else Decimal('0.00')

    def clean_other_overheads_charge(self):
        val = self.cleaned_data.get('other_overheads_charge')
        return val if (val is not None and val >= Decimal('0.00')) else Decimal('0.00')

    def clean_warranty_months(self):
        val = self.cleaned_data.get('warranty_months')
        return val if (val is not None and val >= 0) else 12

    def clean(self):
        cleaned_data = super().clean()
        bill_date = cleaned_data.get('bill_date')
        bill_date_bs = (cleaned_data.get('bill_date_bs') or '').strip()
        challan_date = cleaned_data.get('challan_date')
        challan_date_bs = (cleaned_data.get('challan_date_bs') or '').strip()

        if self.is_draft and not (cleaned_data.get('supplier_bill_no') or '').strip():
            cleaned_data['supplier_bill_no'] = f"DRAFT-{uuid.uuid4().hex[:6].upper()}"

        target_date_ad = None
        target_date_bs = None
        target_fiscal_year = None

        # =====================================================================
        # TWO-WAY DATE SYNCHRONIZATION LOGIC (BS <-> AD)
        # =====================================================================
        bs_changed_on_edit = bool(
            self.instance.pk and
            bill_date_bs and
            bill_date_bs != (self.instance.bill_date_bs or '').strip()
        )
        ad_changed_on_edit = bool(
            self.instance.pk and
            bill_date and
            bill_date != self.instance.bill_date
        )

        # Case 1: Editing an existing GRN and BS date was changed (without conflicting AD change, or BS takes priority)
        if bs_changed_on_edit and not ad_changed_on_edit:
            try:
                bs_y, bs_m, bs_d = parse_bs_date_components(bill_date_bs)
                target_date_ad = NepaliCalendar.bs_to_ad(bs_y, bs_m, bs_d)
                target_date_bs = f"{bs_y:04d}-{bs_m:02d}-{bs_d:02d}"
                target_fiscal_year = NepaliCalendar.get_fiscal_year(bs_y, bs_m)

                cleaned_data['bill_date'] = target_date_ad
                cleaned_data['bill_date_bs'] = target_date_bs
            except ValueError as ve:
                self.add_error('bill_date_bs', _(f"Invalid Bikram Sambat date: {ve}"))
                return cleaned_data
            except Exception:
                self.add_error('bill_date_bs', _("Could not convert Nepali date to Gregorian calendar."))
                return cleaned_data

        # Case 2: New bill where user typed/changed bill_date_bs directly, or edited bill where AD changed
        elif bill_date_bs and not bill_date:
            try:
                bs_y, bs_m, bs_d = parse_bs_date_components(bill_date_bs)
                target_date_ad = NepaliCalendar.bs_to_ad(bs_y, bs_m, bs_d)
                target_date_bs = f"{bs_y:04d}-{bs_m:02d}-{bs_d:02d}"
                target_fiscal_year = NepaliCalendar.get_fiscal_year(bs_y, bs_m)

                cleaned_data['bill_date'] = target_date_ad
                cleaned_data['bill_date_bs'] = target_date_bs
            except ValueError as ve:
                self.add_error('bill_date_bs', _(f"Invalid Bikram Sambat date: {ve}"))
                return cleaned_data
            except Exception:
                self.add_error('bill_date_bs', _("Could not convert Nepali date to Gregorian calendar."))
                return cleaned_data

        # Case 3: Both provided (kept synced by UI) or AD date provided -> convert/verify AD <-> BS
        elif bill_date:
            try:
                ad_date = bill_date.date() if isinstance(bill_date, datetime) else bill_date
                bs_y, bs_m, bs_d = NepaliCalendar.ad_to_bs(ad_date)
                target_date_ad = ad_date
                target_date_bs = NepaliCalendar.format_bs(bs_y, bs_m, bs_d, lang='en')
                target_fiscal_year = NepaliCalendar.get_fiscal_year(bs_y, bs_m)

                cleaned_data['bill_date'] = target_date_ad
                cleaned_data['bill_date_bs'] = target_date_bs
            except Exception:
                self.add_error('bill_date', _("Could not convert Gregorian date to Nepali calendar."))
                return cleaned_data

        elif not self.is_draft:
            self.add_error('bill_date', _("Bill date is mandatory."))
            return cleaned_data
        else:
            today = date.today()
            bs_y, bs_m, bs_d = NepaliCalendar.ad_to_bs(today)
            cleaned_data['bill_date'] = today
            cleaned_data['bill_date_bs'] = NepaliCalendar.format_bs(bs_y, bs_m, bs_d, lang='en')

        # =====================================================================
        # OPTIONAL CHALLAN DATE SYNCHRONIZATION (SAFE FALLBACK)
        # =====================================================================
        if self.instance.pk and self.instance.challan_date_bs and challan_date_bs and challan_date_bs != self.instance.challan_date_bs:
            try:
                c_y, c_m, c_d = parse_bs_date_components(challan_date_bs)
                cleaned_data['challan_date'] = NepaliCalendar.bs_to_ad(c_y, c_m, c_d)
                cleaned_data['challan_date_bs'] = f"{c_y:04d}-{c_m:02d}-{c_d:02d}"
            except Exception:
                pass
        elif challan_date:
            try:
                c_ad = challan_date.date() if isinstance(challan_date, datetime) else challan_date
                c_y, c_m, c_d = NepaliCalendar.ad_to_bs(c_ad)
                cleaned_data['challan_date'] = c_ad
                cleaned_data['challan_date_bs'] = NepaliCalendar.format_bs(c_y, c_m, c_d, lang='en')
            except Exception:
                pass
        elif challan_date_bs:
            try:
                c_y, c_m, c_d = parse_bs_date_components(challan_date_bs)
                cleaned_data['challan_date'] = NepaliCalendar.bs_to_ad(c_y, c_m, c_d)
                cleaned_data['challan_date_bs'] = f"{c_y:04d}-{c_m:02d}-{c_d:02d}"
            except Exception:
                pass

        # Fiscal Year Audit Lock Validation
        if target_fiscal_year:
            locked_fy = AccountingFiscalYear.objects.filter(
                name=target_fiscal_year,
                is_closed=True
            ).first()

            if locked_fy:
                active_open_fy = AccountingFiscalYear.objects.filter(is_closed=False).order_by('-start_date_ad').first()
                open_fy_name = active_open_fy.name if active_open_fy else "the active open fiscal year"
                error_msg = _(
                    f"Financial posting rejected: Selected bill date ({target_date_bs}) belongs to Fiscal Year {target_fiscal_year}, "
                    f"which is audited and closed. Only bills within {open_fy_name} are permitted."
                )
                self.add_error('bill_date_bs', error_msg)
                self.add_error('bill_date', error_msg)

        b_type = cleaned_data.get('bill_discount_type')
        b_input = cleaned_data.get('bill_discount_input_value') or Decimal('0.00')

        if b_input > Decimal('0.00') and b_type in ('NONE', '', None):
            cleaned_data['bill_discount_type'] = 'AMOUNT'
            b_type = 'AMOUNT'

        if b_input < Decimal('0.00'):
            self.add_error('bill_discount_input_value', _("Whole-bill discount cannot be negative."))
        elif b_type == 'PERCENTAGE' and b_input > Decimal('100.00'):
            self.add_error('bill_discount_input_value', _("Whole-bill percentage discount cannot exceed 100%."))

        vat_mode = cleaned_data.get('vat_handling_mode') or 'EXCLUSIVE'
        if vat_mode not in ['EXCLUSIVE', 'INCLUSIVE']:
            vat_mode = 'EXCLUSIVE'
        cleaned_data['vat_handling_mode'] = vat_mode

        return cleaned_data


# ==============================================================================
# 4. GRN LINE ITEM FORM & INLINE FORMSET
# ==============================================================================
class GRNItemForm(forms.ModelForm):
    VAT_RATE_CHOICES = [
        ('13.00', _('13% (Taxable)')),
        ('0.00', _('0% (Exempt / PAN)')),
    ]

    class Meta:
        model = GRNItem
        fields = [
            'product', 'supplier_item_code', 'batch_number', 'unit_conversion',
            'purchased_quantity', 'conversion_factor', 'purchase_rate',
            'discount_type', 'discount_input_value',
            'new_selling_price', 'is_vat_applicable', 'vat_rate',
            'default_mdms_status', 'warranty_months', 'warranty_provider', 'scanned_imei_list'
        ]
        widgets = {
            'product': forms.Select(attrs={'class': 'form-select grn-product-select select2-enable'}),
            'supplier_item_code': forms.TextInput(attrs={'class': 'form-control', 'placeholder': 'Supplier SKU'}),
            'batch_number': forms.TextInput(attrs={'class': 'form-control font-monospace item-batch', 'placeholder': 'e.g. BT-2026-A1'}),
            'unit_conversion': forms.Select(attrs={'class': 'form-select grn-conversion-select'}),
            'purchased_quantity': forms.NumberInput(attrs={'class': 'form-control font-monospace grn-qty', 'step': '0.001', 'min': '0.001'}),
            'conversion_factor': forms.NumberInput(attrs={'class': 'form-control font-monospace grn-factor', 'step': '0.001', 'min': '0.001'}),
            'purchase_rate': forms.NumberInput(attrs={
                'class': 'form-control font-monospace text-end grn-rate', 'step': '0.01', 'min': '0.00', 'placeholder': '0.00'
            }),
            'discount_type': forms.Select(attrs={'class': 'form-select form-select-sm grn-discount-type'}),
            'discount_input_value': forms.NumberInput(attrs={
                'class': 'form-control font-monospace form-select-sm text-end grn-discount-input', 'step': '0.01', 'min': '0.00', 'placeholder': '0.00'
            }),
            'new_selling_price': forms.NumberInput(attrs={
                'class': 'form-control font-monospace text-end', 'step': '0.01', 'min': '0.00', 'placeholder': 'MRP / Sell Price'
            }),
            'is_vat_applicable': forms.CheckboxInput(attrs={'class': 'form-check-input grn-vat-check'}),
            'vat_rate': forms.Select(
                attrs={'class': 'form-select form-select-sm grn-vat-rate select-tax-rate text-center font-mono'},
                choices=[
                    ('13.00', _('13%')),
                    ('0.00', _('0% (Exempt)')),
                ]
            ),
            'default_mdms_status': forms.Select(attrs={'class': 'form-select form-select-sm grn-mdms-select'}),
            'warranty_months': forms.NumberInput(attrs={'class': 'form-control', 'step': '1', 'min': '0'}),
            'warranty_provider': forms.TextInput(attrs={'class': 'form-control', 'placeholder': 'Distributor'}),
            'scanned_imei_list': forms.Textarea(attrs={
                'class': 'form-control font-monospace fs-xs',
                'rows': 2,
                'placeholder': 'Dual-IMEI device list (IMEI1|IMEI2 per line)'
            }),
        }

    def __init__(self, *args, **kwargs):
        self.is_draft = kwargs.pop('is_draft', False)
        super().__init__(*args, **kwargs)

        if not self.is_draft:
            self.fields['product'].required = True
            self.fields['purchased_quantity'].required = True
            self.fields['purchase_rate'].required = True
        else:
            self.fields['product'].required = False
            self.fields['purchased_quantity'].required = False
            self.fields['purchase_rate'].required = False

        optional_fields = [
            'supplier_item_code', 'batch_number', 'unit_conversion', 'conversion_factor',
            'discount_type', 'discount_input_value', 'new_selling_price',
            'is_vat_applicable', 'vat_rate', 'default_mdms_status',
            'warranty_months', 'warranty_provider', 'scanned_imei_list'
        ]
        for f in optional_fields:
            if f in self.fields:
                self.fields[f].required = False

        if not self.instance.pk:
            self.fields['conversion_factor'].initial = Decimal('1.000')
            self.fields['discount_type'].initial = 'AMOUNT'
            self.fields['discount_input_value'].initial = Decimal('0.00')
            self.fields['is_vat_applicable'].initial = True
            self.fields['vat_rate'].initial = Decimal('13.00')
            self.fields['default_mdms_status'].initial = 'REGISTERED_OFFICIAL'
            self.fields['warranty_months'].initial = 12

    def clean_conversion_factor(self):
        val = self.cleaned_data.get('conversion_factor')
        return val if (val and val > Decimal('0.000')) else Decimal('1.000')

    def clean_purchase_rate(self):
        val = self.cleaned_data.get('purchase_rate')
        if val is None or val < Decimal('0.00'):
            return Decimal('0.00')
        return val

    def clean_discount_input_value(self):
        val = self.cleaned_data.get('discount_input_value')
        if val is None or val < Decimal('0.00'):
            return Decimal('0.00')
        return val

    def clean_warranty_months(self):
        val = self.cleaned_data.get('warranty_months')
        return val if (val is not None and val >= 0) else 12

    def clean_default_mdms_status(self):
        val = self.cleaned_data.get('default_mdms_status')
        return val or 'REGISTERED_OFFICIAL'

    def clean_vat_rate(self):
        val = self.cleaned_data.get('vat_rate')
        if val is None:
            return Decimal('13.00')

        try:
            dec_val = Decimal(str(val))
        except Exception:
            raise forms.ValidationError(_("Invalid VAT rate format."))

        if dec_val not in [Decimal('13.00'), Decimal('0.00'), Decimal('13'), Decimal('0')]:
            raise forms.ValidationError(_("Invalid VAT rate. Only 13% (Taxable) or 0% (Exempt) are permitted."))

        return Decimal('13.00') if dec_val > Decimal('0.00') else Decimal('0.00')

    def clean(self):
        cleaned_data = super().clean()
        product = cleaned_data.get('product')
        quantity = cleaned_data.get('purchased_quantity') or Decimal('0.000')
        rate = cleaned_data.get('purchase_rate') or Decimal('0.00')
        disc_type = cleaned_data.get('discount_type') or 'NONE'
        disc_input = cleaned_data.get('discount_input_value') or Decimal('0.00')
        scanned_raw = (cleaned_data.get('scanned_imei_list') or '').strip()

        if self.is_draft and not product:
            return cleaned_data

        # Automatically treat HISAAV-style flat rupee discount as AMOUNT whenever > 0
        if disc_input > Decimal('0.00') and disc_type in ('NONE', '', None):
            disc_type = 'AMOUNT'
            cleaned_data['discount_type'] = 'AMOUNT'

        vat_rate = cleaned_data.get('vat_rate')
        if vat_rate == Decimal('13.00'):
            cleaned_data['is_vat_applicable'] = True
        else:
            cleaned_data['is_vat_applicable'] = False
            cleaned_data['vat_rate'] = Decimal('0.00')

        line_gross = (quantity * rate).quantize(Decimal('0.01'), rounding=ROUND_HALF_UP)
        if disc_type == 'PERCENTAGE':
            if disc_input > Decimal('100.00'):
                self.add_error('discount_input_value', _("Percentage discount cannot exceed 100%."))
        elif disc_type == 'AMOUNT':
            if disc_input > line_gross and line_gross > Decimal('0.00'):
                self.add_error(
                    'discount_input_value',
                    _(f"Discount amount (Rs. {disc_input:,.2f}) cannot exceed total line value (Rs. {line_gross:,.2f}).")
                )

        # Non-blocking IMEI handling strictly for IMEI-tracked mobile phones (never for accessories)
        if product and getattr(product, 'requires_imei_tracking', False):
            factor = cleaned_data.get('conversion_factor') or Decimal('1.000')
            base_units = (quantity * factor).quantize(Decimal('0.001'), rounding=ROUND_HALF_UP)

            if base_units % 1 != 0:
                self.add_error(
                    'purchased_quantity',
                    _(f"Handset item '{product.name}' must be received in whole integer units.")
                )

            expected_units = int(base_units)
            raw_tokens = [t.strip() for t in re.split(r'[\n,;]+', scanned_raw) if t.strip()]

            # Sanitize numeric IMEI tokens cleanly without ever raising a blocking ValidationError
            sanitized_tokens = []
            for token in raw_tokens:
                parts = token.split('|')
                im1 = parts[0].strip() if len(parts) > 0 and parts[0].strip() else ''
                im2 = parts[1].strip() if len(parts) > 1 and parts[1].strip() else ''

                clean_im1 = re.sub(r'\D', '', im1)
                clean_im2 = re.sub(r'\D', '', im2) if im2 else ''

                if clean_im1:
                    if clean_im2 and clean_im1 == clean_im2:
                        clean_im2 = ''
                    if clean_im2:
                        sanitized_tokens.append(f"{clean_im1}|{clean_im2}")
                    else:
                        sanitized_tokens.append(clean_im1)

            cleaned_data['scanned_imei_list'] = "\n".join(sanitized_tokens) if sanitized_tokens else ""
            tokens_count = len(sanitized_tokens)

            if expected_units > 0 and tokens_count < expected_units:
                self.instance.has_imei_warning = True
                self.instance.imei_warning_message = (
                    f"IMEI number is not added for '{product.name}' "
                    f"({expected_units - tokens_count} of {expected_units} pending)."
                )
            else:
                self.instance.has_imei_warning = False
                self.instance.imei_warning_message = ""
        else:
            # Accessories and non-IMEI items never trigger IMEI warnings
            self.instance.has_imei_warning = False
            self.instance.imei_warning_message = ""

        return cleaned_data


class BaseGRNItemFormSet(BaseInlineFormSet):
    def __init__(self, *args, **kwargs):
        self.is_draft = kwargs.pop('is_draft', False)
        super().__init__(*args, **kwargs)
        for form in self.forms:
            form.is_draft = self.is_draft

    def clean(self):
        if self.is_draft:
            return
        super().clean()

        has_taxable_item = False
        has_any_imei_warning = False
        warning_messages = []

        for form in self.forms:
            if not hasattr(form, 'cleaned_data') or not form.cleaned_data:
                continue
            if form.cleaned_data.get('DELETE', False):
                continue
            if form.cleaned_data.get('vat_rate') == Decimal('13.00'):
                has_taxable_item = True

            if hasattr(form, 'instance') and getattr(form.instance, 'has_imei_warning', False):
                has_any_imei_warning = True
                msg = getattr(form.instance, 'imei_warning_message', '')
                if msg:
                    warning_messages.append(msg)

        if hasattr(self, 'instance') and self.instance:
            self.instance.is_vat_bill = has_taxable_item
            self.instance.has_imei_warning = has_any_imei_warning
            self.instance.imei_warning_messages = warning_messages


GRNItemFormSet = inlineformset_factory(
    GoodsReceivedNote,
    GRNItem,
    form=GRNItemForm,
    formset=BaseGRNItemFormSet,
    extra=0,
    can_delete=True
)


# ==============================================================================
# 5. COMMERCIAL PURCHASE RETURN (DEBIT NOTE) FORMS & FORMSET
# ==============================================================================
class PurchaseReturnForm(forms.ModelForm):
    class Meta:
        model = PurchaseReturn
        fields = [
            'supplier', 'branch', 'original_grn', 'original_bill_reference',
            'return_date', 'return_date_bs', 'refund_mode', 'remarks'
        ]
        widgets = {
            'supplier': forms.Select(attrs={'class': 'form-select select2-enable', 'required': 'required'}),
            'branch': forms.Select(attrs={'class': 'form-select', 'required': 'required'}),
            'original_grn': forms.Select(attrs={'class': 'form-select'}),
            'original_bill_reference': forms.TextInput(attrs={'class': 'form-control font-monospace', 'placeholder': 'e.g. INV-9908 / GRN-MAIN-000001'}),
            'return_date': forms.DateInput(attrs={'class': 'form-control', 'type': 'date', 'required': 'required'}),
            'return_date_bs': forms.TextInput(attrs={'class': 'form-control font-monospace', 'placeholder': 'YYYY-MM-DD (BS)'}),
            'refund_mode': forms.Select(attrs={'class': 'form-select', 'required': 'required'}),
            'remarks': forms.Textarea(attrs={'class': 'form-control', 'rows': 2, 'placeholder': 'Reason for return, commercial agreement, or supplier RMA authorization note...'}),
        }

    def __init__(self, *args, **kwargs):
        branch = kwargs.pop('branch', None)
        super().__init__(*args, **kwargs)
        self.fields['supplier'].queryset = Supplier.objects.filter(is_active=True).order_by('company_name')
        if branch:
            self.fields['branch'].initial = branch
            self.fields['original_grn'].queryset = GoodsReceivedNote.objects.filter(
                branch=branch, status='RECEIVED'
            ).order_by('-bill_date')
        else:
            self.fields['original_grn'].queryset = GoodsReceivedNote.objects.filter(
                status='RECEIVED'
            ).order_by('-bill_date')

        self.fields['supplier'].required = True
        self.fields['branch'].required = True
        self.fields['return_date'].required = True
        self.fields['refund_mode'].required = True
        self.fields['original_grn'].required = False
        self.fields['original_bill_reference'].required = False
        self.fields['return_date_bs'].required = False
        self.fields['remarks'].required = False

        if not self.instance.pk:
            today = date.today()
            self.fields['return_date'].initial = today
            try:
                y, m, d = NepaliCalendar.ad_to_bs(today)
                self.fields['return_date_bs'].initial = NepaliCalendar.format_bs(y, m, d, lang='en')
            except Exception:
                pass
            self.fields['refund_mode'].initial = 'DEDUCT_FROM_BALANCE'

    def clean(self):
        cleaned_data = super().clean()
        ret_date = cleaned_data.get('return_date')
        ret_date_bs = (cleaned_data.get('return_date_bs') or '').strip()

        target_date_ad = None
        target_date_bs = None
        target_fiscal_year = None

        if ret_date_bs:
            try:
                bs_y, bs_m, bs_d = parse_bs_date_components(ret_date_bs)
                target_date_ad = NepaliCalendar.bs_to_ad(bs_y, bs_m, bs_d)
                target_date_bs = f"{bs_y:04d}-{bs_m:02d}-{bs_d:02d}"
                target_fiscal_year = NepaliCalendar.get_fiscal_year(bs_y, bs_m)

                cleaned_data['return_date'] = target_date_ad
                cleaned_data['return_date_bs'] = target_date_bs
            except Exception as e:
                self.add_error('return_date_bs', _(f"Invalid Bikram Sambat date format: {e}"))
                return cleaned_data
        elif ret_date:
            try:
                ad_date = ret_date.date() if isinstance(ret_date, datetime) else ret_date
                bs_y, bs_m, bs_d = NepaliCalendar.ad_to_bs(ad_date)
                target_date_ad = ad_date
                target_date_bs = NepaliCalendar.format_bs(bs_y, bs_m, bs_d, lang='en')
                target_fiscal_year = NepaliCalendar.get_fiscal_year(bs_y, bs_m)

                cleaned_data['return_date'] = target_date_ad
                cleaned_data['return_date_bs'] = target_date_bs
            except Exception as e:
                self.add_error('return_date', _(f"Could not convert date to Nepali calendar: {e}"))
                return cleaned_data

        if target_fiscal_year:
            locked_fy = AccountingFiscalYear.objects.filter(name=target_fiscal_year, is_closed=True).first()
            if locked_fy:
                active_open_fy = AccountingFiscalYear.objects.filter(is_closed=False).order_by('-start_date_ad').first()
                open_name = active_open_fy.name if active_open_fy else "an active fiscal year"
                error_msg = _(
                    f"Return rejected: Date ({target_date_bs}) belongs to Fiscal Year {target_fiscal_year}, "
                    f"which is audited and closed. Only returns in {open_name} are permitted."
                )
                self.add_error('return_date_bs', error_msg)
                self.add_error('return_date', error_msg)

        return cleaned_data


class PurchaseReturnItemForm(forms.ModelForm):
    class Meta:
        model = PurchaseReturnItem
        fields = [
            'product', 'returned_quantity', 'purchase_rate',
            'tax_rate', 'return_reason', 'returned_imei_list'
        ]
        widgets = {
            'product': forms.Select(attrs={
                'class': 'form-select form-select-sm select-return-product',
                'required': 'required'
            }),
            'returned_quantity': forms.NumberInput(attrs={
                'class': 'form-control form-control-sm text-center font-monospace return-qty-input',
                'step': '1', 'min': '1', 'value': '1', 'required': 'required'
            }),
            'purchase_rate': forms.NumberInput(attrs={
                'class': 'form-control form-control-sm text-end font-monospace return-rate-input',
                'step': '0.01', 'min': '0.00', 'placeholder': '0.00', 'required': 'required'
            }),
            'tax_rate': forms.NumberInput(attrs={
                'class': 'form-control form-control-sm text-center font-monospace return-tax-input',
                'step': '0.01', 'min': '0.00', 'value': '0.00'
            }),
            'return_reason': forms.TextInput(attrs={
                'class': 'form-control form-control-sm',
                'placeholder': 'Defect reason / Dead on Arrival / Damaged box'
            }),
            'returned_imei_list': forms.Textarea(attrs={
                'class': 'form-control form-control-sm font-monospace fs-xs return-imei-box',
                'rows': 2,
                'placeholder': 'Enter/Scan 15-digit IMEI(s), one per line or comma-separated'
            }),
        }

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields['product'].queryset = Product.objects.filter(
            is_active=True
        ).select_related('base_unit').order_by('name')
        self.fields['product'].required = True
        self.fields['returned_quantity'].required = True
        self.fields['purchase_rate'].required = True
        self.fields['tax_rate'].required = False
        self.fields['return_reason'].required = False
        self.fields['returned_imei_list'].required = False

        if not self.instance.pk:
            self.fields['returned_quantity'].initial = Decimal('1.000')
            self.fields['purchase_rate'].initial = Decimal('0.00')
            self.fields['tax_rate'].initial = Decimal('0.00')

    def clean_returned_quantity(self):
        qty = self.cleaned_data.get('returned_quantity')
        if qty is None or qty <= Decimal('0.000'):
            raise forms.ValidationError(_("Returned quantity must be greater than zero."))
        return qty

    def clean_purchase_rate(self):
        rate = self.cleaned_data.get('purchase_rate')
        if rate is None or rate < Decimal('0.00'):
            raise forms.ValidationError(_("Purchase rate cannot be negative."))
        return rate

    def clean(self):
        cleaned_data = super().clean()
        product = cleaned_data.get('product')
        qty = cleaned_data.get('returned_quantity')
        imei_raw = (cleaned_data.get('returned_imei_list') or '').strip()

        if product and (product.requires_imei_tracking or product.requires_serial_tracking):
            expected_units = int(qty or 0)
            tokens = [t.strip() for t in re.split(r'[\n,;]+', imei_raw) if t.strip()]

            sys_config = SystemConfiguration.get_solo()
            enforce_imei = getattr(sys_config, 'enforce_imei_tracking', True)

            if not enforce_imei and len(tokens) == 0:
                return cleaned_data

            if enforce_imei:
                if expected_units > 0 and len(tokens) != expected_units:
                    raise forms.ValidationError(
                        _(f"IMEI Count Mismatch for '{product.name}': You are returning {expected_units} unit(s), "
                          f"but {len(tokens)} IMEI(s) were entered. Exactly {expected_units} IMEI(s) are required.")
                    )
            else:
                if len(tokens) > 0 and len(tokens) != expected_units:
                    raise forms.ValidationError(
                        _(f"IMEI Count Mismatch for '{product.name}': You entered {len(tokens)} IMEI(s) for {expected_units} unit(s). "
                          f"In Backlog Mode, please either leave the IMEI field empty or enter all {expected_units} IMEI(s).")
                    )

            for token in tokens:
                clean_token = token.split('|')[0].strip()
                if not clean_token.isdigit() and len(clean_token) >= 14:
                    raise forms.ValidationError(_(f"Invalid IMEI '{clean_token}'. IMEIs must be numeric digits."))

        return cleaned_data


PurchaseReturnItemFormSet = inlineformset_factory(
    PurchaseReturn,
    PurchaseReturnItem,
    form=PurchaseReturnItemForm,
    extra=1,
    can_delete=True
)


# ==============================================================================
# 6. SUPPLIER PAYMENT / PAYOUT FORM (HISTORICAL DATES INCLUDED)
# ==============================================================================
class SupplierPaymentForm(forms.ModelForm):
    class Meta:
        model = SupplierUdhaariLedger
        fields = ['amount', 'payment_mode', 'reference_number', 'entry_date', 'entry_date_bs', 'cheque_date', 'remarks']
        widgets = {
            'amount': forms.NumberInput(attrs={'class': 'form-control font-monospace', 'step': '0.01', 'min': '0.01'}),
            'payment_mode': forms.Select(attrs={'class': 'form-select'}),
            'reference_number': forms.TextInput(attrs={'class': 'form-control font-monospace', 'placeholder': 'Cheque No. / Bank Ref'}),
            'entry_date': forms.DateInput(attrs={'class': 'form-control', 'type': 'date'}),
            'entry_date_bs': forms.TextInput(attrs={'class': 'form-control font-monospace', 'placeholder': 'YYYY-MM-DD (BS)'}),
            'cheque_date': forms.DateInput(attrs={'class': 'form-control', 'type': 'date'}),
            'remarks': forms.Textarea(attrs={'class': 'form-control', 'rows': 2, 'placeholder': 'Payment notes...'}),
        }

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        if not self.instance.pk:
            today = date.today()
            self.fields['entry_date'].initial = today
            try:
                bs_y, bs_m, bs_d = NepaliCalendar.ad_to_bs(today)
                self.fields['entry_date_bs'].initial = NepaliCalendar.format_bs(bs_y, bs_m, bs_d, lang='en')
            except Exception:
                pass

    def clean_amount(self):
        val = self.cleaned_data.get('amount')
        if val is None or val <= Decimal('0.00'):
            raise forms.ValidationError(_("Payment amount must be greater than zero."))
        return val

    def clean(self):
        cleaned_data = super().clean()
        entry_date = cleaned_data.get('entry_date')
        entry_date_bs = (cleaned_data.get('entry_date_bs') or '').strip()

        target_date_ad = None
        target_date_bs = None
        target_fiscal_year = None

        if entry_date_bs:
            try:
                bs_y, bs_m, bs_d = parse_bs_date_components(entry_date_bs)
                target_date_ad = NepaliCalendar.bs_to_ad(bs_y, bs_m, bs_d)
                target_date_bs = f"{bs_y:04d}-{bs_m:02d}-{bs_d:02d}"
                target_fiscal_year = NepaliCalendar.get_fiscal_year(bs_y, bs_m)

                cleaned_data['entry_date'] = target_date_ad
                cleaned_data['entry_date_bs'] = target_date_bs
            except Exception as e:
                self.add_error('entry_date_bs', _(f"Invalid Bikram Sambat date format: {e}"))
                return cleaned_data
        elif entry_date:
            try:
                ad_date = entry_date.date() if isinstance(entry_date, datetime) else entry_date
                bs_y, bs_m, bs_d = NepaliCalendar.ad_to_bs(ad_date)
                target_date_ad = ad_date
                target_date_bs = NepaliCalendar.format_bs(bs_y, bs_m, bs_d, lang='en')
                target_fiscal_year = NepaliCalendar.get_fiscal_year(bs_y, bs_m)

                cleaned_data['entry_date'] = target_date_ad
                cleaned_data['entry_date_bs'] = target_date_bs
            except Exception as e:
                self.add_error('entry_date', _(f"Could not convert date to Nepali calendar: {e}"))
                return cleaned_data

        if target_fiscal_year:
            locked_fy = AccountingFiscalYear.objects.filter(name=target_fiscal_year, is_closed=True).first()
            if locked_fy:
                active_open_fy = AccountingFiscalYear.objects.filter(is_closed=False).order_by('-start_date_ad').first()
                open_name = active_open_fy.name if active_open_fy else "an active fiscal year"
                error_msg = _(
                    f"Payment rejected: Date ({target_date_bs}) belongs to Fiscal Year {target_fiscal_year}, "
                    f"which is audited and closed. Only payouts in {open_name} are permitted."
                )
                self.add_error('entry_date_bs', error_msg)
                self.add_error('entry_date', error_msg)

        return cleaned_data