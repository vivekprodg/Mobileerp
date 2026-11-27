import csv
import json
import uuid
import re
import logging
from decimal import Decimal, ROUND_HALF_UP
from datetime import date, datetime

from django.shortcuts import render, redirect, get_object_or_404
from django.views.generic import ListView, DetailView, CreateView, UpdateView, View
from django.views.decorators.http import require_http_methods
from django.contrib.auth.decorators import login_required
from django.contrib.auth.mixins import LoginRequiredMixin, UserPassesTestMixin
from django.contrib import messages
from django.urls import reverse_lazy, reverse
from django.db import transaction
from django.db.models import Q, Sum, Count, F, Prefetch, CharField
from django.db.models.functions import Cast
from django.utils import timezone
from django.http import HttpResponse, JsonResponse
from django.core.exceptions import ValidationError

from apps.purchases.models import (
    Supplier, PurchaseOrder, PurchaseOrderItem,
    GoodsReceivedNote, GRNItem, SupplierUdhaariLedger,
    PurchaseReturn, PurchaseReturnItem
)
from apps.purchases.forms import (
    SupplierForm, PurchaseOrderForm, PurchaseOrderItemFormSet,
    GoodsReceivedNoteForm, GRNItemFormSet, SupplierPaymentForm,
    PurchaseReturnForm, PurchaseReturnItemFormSet
)
from apps.purchases.services import PurchaseService, PurchaseReturnService
from apps.branches.models import Branch, BranchDocumentSequence
from apps.inventory.models import Product, ItemInstance, ProductBatch, StockMovementLog
from apps.inventory.services import InventoryService
from apps.reports.exports import sanitize_csv_row
from apps.core.models import SystemConfiguration, AuditLog
from apps.core.nepali_calendar import NepaliCalendar
from apps.core.utils.nepali_date_converter import parse_bs_date_components
from apps.accounting.models import AccountingFiscalYear

logger = logging.getLogger(__name__)

# =============================================================================
# GENERAL LEDGER DISPATCHER BRIDGE (STANDARDIZED TO MASTER COA 1110/1120/2110)
# =============================================================================
try:
    import apps.accounting.services.auto_posting as auto_posting_mod

    if not hasattr(auto_posting_mod, 'post_supplier_payout_journal'):
        def _post_supplier_payout_journal(
            supplier,
            amount,
            payment_mode,
            ref_no=None,
            user=None,
            branch=None,
            ledger_entry=None,
            date_ad=None,
            **kwargs
        ):
            """
            Fallback double-entry poster for supplier payout settlements:
            - Dr: Accounts Payable 2110 (Supplier Control Account)
            - Cr: Cash in Hand 1110 (if CASH) or Bank Current Account 1120
            """
            try:
                from apps.accounting.models import JournalEntry
                from apps.accounting.services.auto_posting import JournalEngine, AutoPostingService
                from apps.branches.models import Branch

                amount_dec = Decimal(str(amount)).quantize(Decimal('0.01'), rounding=ROUND_HALF_UP)
                if amount_dec <= Decimal('0.00'):
                    raise ValidationError("Payout amount must be greater than zero.")

                ref_document = ref_no or f"SUP-PAY-{supplier.id}-{timezone.now().strftime('%Y%m%d%H%M%S')}"
                existing = JournalEntry.objects.filter(
                    voucher_type='PAYMENT',
                    reference_document=ref_document,
                    status='POSTED'
                ).first()
                if existing:
                    return existing

                target_branch = branch or getattr(supplier, 'preferred_branch', None) or Branch.get_default_main_branch()

                cash_acc = AutoPostingService.get_or_create_control_account(
                    target_branch, 'CASH', '1110', 'Cash in Hand (Main Drawer)', 'ASSET', 'DEBIT'
                )
                bank_acc = AutoPostingService.get_or_create_control_account(
                    target_branch, 'BANK', '1120', 'Primary Bank Current Account', 'ASSET', 'DEBIT'
                )
                ap_acc = AutoPostingService.get_or_create_control_account(
                    target_branch, 'ACCOUNTS_PAYABLE', '2110', 'Accounts Payable (Trade Creditors)', 'LIABILITY', 'CREDIT'
                )

                mode_upper = str(payment_mode or '').upper().strip()
                if mode_upper in ['CASH']:
                    src_acc = cash_acc
                elif mode_upper in ['FONEPAY', 'QR', 'DYNAMIC_QR']:
                    src_acc = AutoPostingService.get_or_create_control_account(
                        target_branch, 'FONEPAY', '1130', 'FonePay / QR Settlement Clearing', 'ASSET', 'DEBIT'
                    )
                else:
                    src_acc = bank_acc

                effective_date = date_ad
                if not effective_date and ledger_entry:
                    effective_date = getattr(ledger_entry, 'entry_date', None)
                if not effective_date:
                    effective_date = timezone.now().date()
                elif isinstance(effective_date, datetime):
                    effective_date = effective_date.date()

                lines = [
                    {
                        'account': ap_acc,
                        'debit': amount_dec,
                        'credit': Decimal('0.00'),
                        'supplier': supplier,
                        'narration': f"Payout settlement to {supplier.company_name}"
                    },
                    {
                        'account': src_acc,
                        'debit': Decimal('0.00'),
                        'credit': amount_dec,
                        'supplier': supplier,
                        'narration': f"Disbursement via {mode_upper} (Ref: {ref_document})"
                    }
                ]

                narration = f"Supplier debt payout: {supplier.company_name} (Rs. {amount_dec:.2f}) via {mode_upper}"
                return JournalEngine.create_balanced_entry(
                    voucher_type='PAYMENT',
                    date_ad=effective_date,
                    branch=target_branch,
                    lines=lines,
                    narration=narration,
                    reference_doc=ref_document,
                    source_module='SUPPLIER_PAYMENT',
                    source_id=str(getattr(ledger_entry, 'id', ref_document)),
                    user=user,
                    auto_post=True
                )
            except Exception as err:
                logger.error(f"[post_supplier_payout_journal Fallback Error] Supplier {supplier.id}: {err}", exc_info=True)
                raise

        auto_posting_mod.post_supplier_payout_journal = _post_supplier_payout_journal
except Exception:
    pass


class PurchaseModuleAccessMixin(LoginRequiredMixin, UserPassesTestMixin):
    def test_func(self):
        user = self.request.user
        return user.is_authenticated and (
            user.is_superuser or getattr(user, 'role', '') in ['OWNER', 'MANAGER', 'ACCOUNTANT']
        )

    def handle_no_permission(self):
        messages.error(
            self.request,
            "Permission Denied: Access to procurement records, supplier debit notes, and wholesale data is restricted to Store Owners, Managers, and Accountants."
        )
        return redirect('core:dashboard')


# =============================================================================
# SHARED GRN HELPERS (MOBILE-ONLY IMEI CHECKS & NON-DESTRUCTIVE GL/LEDGER SYNC)
# =============================================================================
def _extract_cheque_payment_meta(post_data):
    """Extracts Pay By Cheque metadata safely from request.POST."""
    raw_toggle = str(post_data.get('pay_by_cheque') or '').strip().lower()
    pay_by_cheque = raw_toggle in ('on', 'true', '1', 'yes')
    cheque_no = (post_data.get('cheque_no') or '').strip()
    cheque_date_raw = (post_data.get('cheque_date') or '').strip()
    parsed_cheque_date = None
    if cheque_date_raw:
        try:
            parsed_cheque_date = date.fromisoformat(cheque_date_raw[:10])
        except ValueError:
            parsed_cheque_date = None
    return pay_by_cheque, cheque_no, parsed_cheque_date


def _check_and_notify_missing_mobile_imeis(request, grn: GoodsReceivedNote, trigger_action: str = 'CREATE'):
    """
    Non-blocking IMEI notification strictly for Mobile Phone Sets (requires_imei_tracking=True).
    Accessories and non-serialized products are completely skipped.
    """
    missing_msgs = []
    for item in grn.items.select_related('product').all():
        product = item.product
        if not product or not getattr(product, 'requires_imei_tracking', False):
            continue

        expected_qty = int(item.base_unit_quantity or item.purchased_quantity or 0)
        if expected_qty <= 0:
            continue

        scanned_tokens = [
            t.strip() for t in re.split(r'[\n,;]+', item.scanned_imei_list or '') if t.strip()
        ]
        db_instances_count = ItemInstance.objects.filter(
            purchase_reference=grn.grn_number,
            product=product,
            branch=grn.branch
        ).exclude(status='ARCHIVED').count()

        linked_count = max(len(scanned_tokens), db_instances_count)
        if linked_count < expected_qty:
            pending = expected_qty - linked_count
            missing_msgs.append(
                f"IMEI number is not added for {product.name} ({pending} of {expected_qty} pending)"
            )

    if missing_msgs:
        combined_msg = "; ".join(missing_msgs)
        messages.warning(
            request,
            f"Notification: {combined_msg}. Bill saved — you can link IMEIs anytime via 'Scan / Enter IMEIs'."
        )
        try:
            AuditLog.objects.create(
                user=request.user,
                branch=grn.branch,
                action_type='UPDATE',
                module='PurchaseGRN_IMEINotice',
                object_repr=grn.grn_number,
                ip_address=request.META.get('REMOTE_ADDR'),
                details={
                    'trigger': trigger_action,
                    'supplier': grn.supplier.company_name if grn.supplier else '',
                    'bill_no': grn.supplier_bill_no,
                    'missing_imeis': missing_msgs,
                }
            )
        except Exception:
            pass

    return missing_msgs


def _annotate_pending_imeis_on_grns(grn_list):
    """
    Efficiently flags GRNs that contain mobile phone sets (requires_imei_tracking=True)
    with missing physical ItemInstance IMEIs (zero N+1 queries).
    """
    grns = list(grn_list)
    if not grns:
        return grns

    active_grns = [g for g in grns if getattr(g, 'status', '') != 'CANCELLED']
    grn_ids = [g.id for g in active_grns]
    grn_numbers = [g.grn_number for g in active_grns if g.grn_number]

    phone_items_by_grn = {}
    if grn_ids:
        phone_items = GRNItem.objects.filter(
            grn_id__in=grn_ids,
            product__requires_imei_tracking=True
        ).values('grn_id', 'product_id', 'base_unit_quantity', 'purchased_quantity', 'scanned_imei_list')

        for row in phone_items:
            qty = int(row['base_unit_quantity'] or row['purchased_quantity'] or 0)
            if qty <= 0:
                continue
            tokens = [t.strip() for t in re.split(r'[\n,;]+', row['scanned_imei_list'] or '') if t.strip()]
            phone_items_by_grn.setdefault(row['grn_id'], []).append({
                'product_id': row['product_id'],
                'expected_qty': qty,
                'scanned_count': len(tokens),
            })

    inst_counts = {}
    if grn_numbers:
        agg = ItemInstance.objects.filter(
            purchase_reference__in=grn_numbers
        ).exclude(status='ARCHIVED').values('purchase_reference', 'product_id').annotate(cnt=Count('id'))
        for row in agg:
            inst_counts[(row['purchase_reference'], row['product_id'])] = row['cnt']

    for g in grns:
        pending_total = 0
        if g.status != 'CANCELLED':
            for p_info in phone_items_by_grn.get(g.id, []):
                db_cnt = inst_counts.get((g.grn_number, p_info['product_id']), 0)
                linked = max(db_cnt, p_info['scanned_count'])
                if linked < p_info['expected_qty']:
                    pending_total += (p_info['expected_qty'] - linked)
        g.has_pending_imeis = (pending_total > 0)
        g.pending_imei_count = pending_total

    return grns


# =============================================================================
# ASYNC SEARCH APIS & QUICK-ADD SUPPLIER API
# =============================================================================
class SupplierSearchAPIView(PurchaseModuleAccessMixin, View):
    def get(self, request, *args, **kwargs):
        query = request.GET.get('q', '').strip()
        limit = min(int(request.GET.get('limit', 150)), 200)

        qs = Supplier.objects.filter(status='ACTIVE')

        if query:
            tokens = [t.strip() for t in query.split() if t.strip()]
            for token in tokens:
                qs = qs.filter(
                    Q(code__icontains=token) |
                    Q(company_name__icontains=token) |
                    Q(contact_person__icontains=token) |
                    Q(phone_number__icontains=token) |
                    Q(registration_number__icontains=token) |
                    Q(pan_number__icontains=token)
                )
        else:
            qs = qs.order_by('company_name')

        results = []
        for s in qs[:limit]:
            bal = s.current_balance or Decimal('0.00')
            if bal > Decimal('0.00'):
                badge = 'PAYABLE'
                badge_text = f"Due: Rs. {bal:,.2f}"
            elif bal < Decimal('0.00'):
                badge = 'ADVANCE'
                badge_text = f"Advance: Rs. {abs(bal):,.2f}"
            else:
                badge = 'SETTLED'
                badge_text = "Settled (Rs. 0.00)"

            clean_classification = re.sub(r'\s*\([^)]*\)', '', s.get_supplier_type_display()).strip()

            results.append({
                'id': s.id,
                'code': s.code,
                'company_name': s.company_name,
                'contact_person': s.contact_person,
                'phone_number': s.phone_number,
                'city': s.city or '',
                'registration_number': s.registration_number or '',
                'pan_number': s.pan_number or '',
                'current_balance': float(bal),
                'current_balance_formatted': f"Rs. {bal:,.2f}",
                'balance_badge': badge,
                'balance_badge_text': badge_text,
                'supplier_type': clean_classification,
                'text': f"{s.company_name} ({s.contact_person} - {s.phone_number})"
            })

        return JsonResponse({'results': results, 'count': len(results)})


class SupplierQuickCreateAPIView(PurchaseModuleAccessMixin, View):
    """
    AJAX Quick-Add Supplier endpoint for the GRN Purchase Bill screen.
    Accepts company_name, pan_number, and phone_number (plus optional contact/address),
    fills safe defaults, prevents duplicate phone/PAN entries, logs to AuditLog,
    and returns JSON so the GRN form selects the new supplier immediately.
    """
    def post(self, request, *args, **kwargs):
        data = request.POST
        if not data and request.content_type == 'application/json':
            try:
                data = json.loads(request.body.decode('utf-8'))
            except Exception:
                data = {}

        company_name = (data.get('company_name') or '').strip()
        pan_number = (data.get('pan_number') or '').strip()
        phone_number = (data.get('phone_number') or '').strip()
        contact_person = (data.get('contact_person') or '').strip() or company_name
        address = (data.get('address') or '').strip() or 'Nepal'
        registration_number = (data.get('registration_number') or '').strip() or pan_number or 'PENDING-REG'

        if not company_name:
            return JsonResponse(
                {'status': 'error', 'message': 'Supplier / Company Name is required.'},
                status=400
            )

        if phone_number:
            if Supplier.objects.filter(phone_number__iexact=phone_number).exists():
                return JsonResponse(
                    {'status': 'error', 'message': f"A supplier with phone number '{phone_number}' is already registered."},
                    status=400
                )
        else:
            phone_number = f"NO-PH-{uuid.uuid4().hex[:6].upper()}"

        if pan_number:
            if Supplier.objects.filter(pan_number__iexact=pan_number).exists():
                return JsonResponse(
                    {'status': 'error', 'message': f"A supplier with PAN '{pan_number}' is already registered."},
                    status=400
                )

        try:
            with transaction.atomic():
                supplier = Supplier.objects.create(
                    company_name=company_name,
                    contact_person=contact_person,
                    phone_number=phone_number,
                    address=address,
                    registration_number=registration_number,
                    pan_number=pan_number or None,
                    status='ACTIVE',
                )

                AuditLog.objects.create(
                    user=request.user,
                    branch=getattr(request, 'active_branch', None),
                    action_type='CREATE',
                    module='SupplierQuickCreate',
                    object_repr=str(supplier),
                    ip_address=request.META.get('REMOTE_ADDR'),
                    details={
                        'code': supplier.code,
                        'company_name': supplier.company_name,
                        'phone_number': supplier.phone_number,
                        'pan_number': supplier.pan_number or '',
                    }
                )

            return JsonResponse({
                'status': 'success',
                'id': supplier.id,
                'code': supplier.code,
                'company_name': supplier.company_name,
                'contact_person': supplier.contact_person,
                'phone_number': supplier.phone_number,
                'pan_number': supplier.pan_number or '',
                'current_balance': 0.0,
                'balance_badge_text': 'Settled (Rs. 0.00)',
            })
        except Exception as err:
            logger.error(f"[SupplierQuickCreateAPIView Error]: {err}", exc_info=True)
            return JsonResponse({'status': 'error', 'message': str(err)}, status=500)


class GRNSearchAPIView(PurchaseModuleAccessMixin, View):
    def get(self, request, *args, **kwargs):
        query = request.GET.get('q', '').strip()
        supplier_id = request.GET.get('supplier_id', '').strip()
        active_branch = getattr(request, 'active_branch', None)
        limit = min(int(request.GET.get('limit', 25)), 50)

        qs = GoodsReceivedNote.objects.filter(status='RECEIVED').select_related('supplier', 'branch').annotate(
            net_amount_str=Cast('net_total_amount', CharField()),
            bill_date_str=Cast('bill_date', CharField())
        )

        if active_branch and not request.user.is_superuser:
            qs = qs.filter(branch=active_branch)

        if supplier_id:
            qs = qs.filter(supplier_id=supplier_id)

        if query:
            tokens = [t.strip() for t in query.split() if t.strip()]
            for token in tokens:
                token_q = (
                    Q(grn_number__icontains=token) |
                    Q(supplier_bill_no__icontains=token) |
                    Q(challan_no__icontains=token) |
                    Q(supplier__company_name__icontains=token) |
                    Q(supplier__code__icontains=token) |
                    Q(bill_date_bs__icontains=token) |
                    Q(fiscal_year__icontains=token) |
                    Q(bill_date_str__icontains=token) |
                    Q(net_amount_str__icontains=token) |
                    Q(status__icontains=token)
                )
                token_lower = token.lower()
                if 'rec' in token_lower:
                    token_q |= Q(status='RECEIVED')
                if 'dra' in token_lower:
                    token_q |= Q(status='DRAFT')
                if 'canc' in token_lower:
                    token_q |= Q(status='CANCELLED')

                qs = qs.filter(token_q)

        qs = qs.order_by('-bill_date', '-id')[:limit]

        results = []
        for grn in qs:
            results.append({
                'id': grn.id,
                'grn_number': grn.grn_number,
                'supplier_bill_no': grn.supplier_bill_no,
                'challan_no': grn.challan_no or '',
                'supplier_id': grn.supplier_id,
                'supplier_name': grn.supplier.company_name,
                'supplier_code': grn.supplier.code,
                'bill_date': str(grn.bill_date),
                'bill_date_bs': grn.bill_date_bs or '',
                'fiscal_year': grn.fiscal_year or '',
                'gross_amount': float(grn.gross_amount),
                'taxable_amount': float(grn.taxable_amount),
                'vat_amount': float(grn.vat_amount),
                'total_landed_cost': float(grn.total_landed_cost),
                'net_total_amount': float(grn.net_total_amount),
                'net_total_amount_formatted': f"Rs. {grn.net_total_amount:,.2f}",
                'due_amount': float(grn.due_amount),
                'status': grn.status,
                'status_display': grn.get_status_display(),
                'items_count': grn.items.count(),
                'text': f"{grn.grn_number} | Bill: {grn.supplier_bill_no} | {grn.supplier.company_name} (Rs. {grn.net_total_amount:,.2f})"
            })

        return JsonResponse({'results': results, 'count': len(results)})


# =============================================================================
# SUPPLIER CRUD & LEDGER VIEWS
# =============================================================================
class SupplierListView(PurchaseModuleAccessMixin, ListView):
    model = Supplier
    template_name = 'purchases/supplier_list.html'
    context_object_name = 'suppliers'
    paginate_by = 25

    def get_queryset(self):
        qs = Supplier.objects.all()
        query = self.request.GET.get('q', '').strip()
        s_type = self.request.GET.get('type', '').strip()
        status_filter = self.request.GET.get('status', '').strip()
        has_due = self.request.GET.get('has_due', '').strip()

        if query:
            tokens = [t.strip() for t in query.split() if t.strip()]
            for token in tokens:
                qs = qs.filter(
                    Q(code__icontains=token) |
                    Q(company_name__icontains=token) |
                    Q(contact_person__icontains=token) |
                    Q(phone_number__icontains=token) |
                    Q(registration_number__icontains=token) |
                    Q(pan_number__icontains=token)
                )
        if s_type:
            qs = qs.filter(supplier_type=s_type)
        if status_filter:
            qs = qs.filter(status=status_filter)
        if has_due == 'true':
            qs = qs.filter(current_balance__gt=Decimal('0.00'))

        return qs.order_by('-current_balance', 'company_name')


class SupplierDetailView(PurchaseModuleAccessMixin, DetailView):
    model = Supplier
    template_name = 'purchases/supplier_detail.html'
    context_object_name = 'supplier'

    def get_context_data(self, **kwargs):
        context = super().get_context_data(**kwargs)
        context['recent_grns'] = self.object.goods_receipts.select_related('branch')[:15]
        context['recent_pos'] = self.object.purchase_orders.select_related('branch')[:10]
        context['recent_returns'] = self.object.purchase_returns.select_related('branch')[:10]
        context['ledger_entries'] = self.object.ledger_entries.select_related('branch', 'recorded_by')[:30]

        today_ad = timezone.now().date()
        try:
            bs_y, bs_m, bs_d = NepaliCalendar.ad_to_bs(today_ad)
            today_bs = NepaliCalendar.format_bs(bs_y, bs_m, bs_d, lang='en')
        except Exception:
            today_bs = ''

        context['payment_form'] = SupplierPaymentForm(initial={
            'entry_date': today_ad,
            'entry_date_bs': today_bs
        })

        try:
            current_fy = NepaliCalendar.get_fiscal_year(bs_y, bs_m)
        except Exception:
            active_fy_obj = AccountingFiscalYear.objects.filter(is_closed=False).first()
            current_fy = active_fy_obj.name if active_fy_obj else '2083/84'

        context['active_fiscal_year'] = current_fy
        return context


class SupplierCreateView(PurchaseModuleAccessMixin, CreateView):
    model = Supplier
    form_class = SupplierForm
    template_name = 'purchases/supplier_form.html'
    success_url = reverse_lazy('purchases:supplier_list')

    def form_valid(self, form):
        response = super().form_valid(form)
        AuditLog.objects.create(
            user=self.request.user,
            branch=getattr(self.request, 'active_branch', None),
            action_type='CREATE',
            module='Supplier',
            object_repr=str(self.object),
            ip_address=self.request.META.get('REMOTE_ADDR'),
            details={
                'code': self.object.code,
                'company_name': self.object.company_name,
                'phone': self.object.phone_number,
                'reg_no': self.object.registration_number
            }
        )
        messages.success(self.request, f"Supplier '{self.object.company_name}' ({self.object.code}) registered successfully.")
        return response


class SupplierUpdateView(PurchaseModuleAccessMixin, UpdateView):
    model = Supplier
    form_class = SupplierForm
    template_name = 'purchases/supplier_form.html'

    def get_success_url(self):
        return reverse('purchases:supplier_detail', kwargs={'pk': self.object.pk})

    def form_valid(self, form):
        response = super().form_valid(form)
        AuditLog.objects.create(
            user=self.request.user,
            branch=getattr(self.request, 'active_branch', None),
            action_type='UPDATE',
            module='Supplier',
            object_repr=str(self.object),
            ip_address=self.request.META.get('REMOTE_ADDR'),
            details={'updated_fields': list(form.changed_data)}
        )
        messages.success(self.request, f"Supplier '{self.object.company_name}' updated successfully.")
        return response


class SupplierPaymentRecordView(PurchaseModuleAccessMixin, View):
    def post(self, request, pk, *args, **kwargs):
        form = SupplierPaymentForm(request.POST)

        if form.is_valid():
            amount = form.cleaned_data['amount']
            payment_mode = form.cleaned_data['payment_mode']
            ref_no = form.cleaned_data.get('reference_number', '')
            cheque_dt = form.cleaned_data.get('cheque_date')
            remarks = form.cleaned_data.get('remarks', '')

            entry_date = form.cleaned_data.get('entry_date')
            entry_date_bs = form.cleaned_data.get('entry_date_bs')

            if entry_date_bs and not entry_date:
                try:
                    bs_y, bs_m, bs_d = parse_bs_date_components(str(entry_date_bs).strip())
                    entry_date = NepaliCalendar.bs_to_ad(bs_y, bs_m, bs_d)
                except Exception as ex:
                    messages.error(request, f"Invalid Nepali payment date: {ex}")
                    return redirect('purchases:supplier_detail', pk=pk)
            elif entry_date and not entry_date_bs:
                try:
                    ad_d = entry_date.date() if isinstance(entry_date, datetime) else entry_date
                    bs_y, bs_m, bs_d = NepaliCalendar.ad_to_bs(ad_d)
                    entry_date_bs = NepaliCalendar.format_bs(bs_y, bs_m, bs_d, lang='en')
                except Exception:
                    pass

            if not entry_date:
                entry_date = timezone.now().date()
            elif isinstance(entry_date, datetime):
                entry_date = entry_date.date()

            try:
                bs_y, bs_m, _ = NepaliCalendar.ad_to_bs(entry_date)
                fy_name = NepaliCalendar.get_fiscal_year(bs_y, bs_m)
                locked_fy = AccountingFiscalYear.objects.filter(name=fy_name, is_closed=True).first()
                if locked_fy:
                    active_open_fy = AccountingFiscalYear.objects.filter(is_closed=False).order_by('-start_date_ad').first()
                    open_name = active_open_fy.name if active_open_fy else "an active fiscal year (2083/84)"
                    messages.error(
                        request,
                        f"Payment Rejected: Date ({entry_date_bs or entry_date}) falls into Fiscal Year {fy_name}, "
                        f"which is audited and closed. Only payouts within {open_name} are permitted."
                    )
                    return redirect('purchases:supplier_detail', pk=pk)
            except Exception as e:
                logger.warning(f"[SupplierPaymentRecordView] FY check: {e}")

            try:
                with transaction.atomic():
                    supplier = Supplier.objects.select_for_update().get(pk=pk)
                    prev_bal = supplier.current_balance or Decimal('0.00')
                    active_branch = getattr(request, 'active_branch', None) or Branch.get_default_main_branch()

                    ledger_entry = SupplierUdhaariLedger.objects.create(
                        supplier=supplier,
                        branch=active_branch,
                        transaction_type='PAYMENT',
                        amount=amount,
                        previous_balance=prev_bal,
                        resulting_balance=prev_bal - amount,
                        payment_mode=payment_mode,
                        reference_number=ref_no,
                        entry_date=entry_date,
                        entry_date_bs=entry_date_bs,
                        cheque_date=cheque_dt,
                        remarks=remarks,
                        recorded_by=request.user
                    )

                    new_bal = supplier.recalculate_balance_from_ledger(save=True)
                    if ledger_entry.resulting_balance != new_bal:
                        ledger_entry.resulting_balance = new_bal
                        ledger_entry.save(update_fields=['resulting_balance'])

                    supplier.last_payment_date = entry_date
                    supplier.save(update_fields=['last_payment_date', 'updated_at'])

                    import apps.accounting.services.auto_posting as auto_posting_service
                    gl_entry = auto_posting_service.post_supplier_payout_journal(
                        ledger_entry=ledger_entry,
                        supplier=supplier,
                        amount=amount,
                        payment_mode=payment_mode,
                        ref_no=ref_no or f"SUP-PAY-{ledger_entry.id}",
                        date_ad=entry_date,
                        user=request.user,
                        branch=active_branch
                    )
                    if gl_entry is None:
                        raise ValidationError(
                            f"General Ledger auto-posting failed for supplier payout to '{supplier.company_name}'. "
                            "Transaction rolled back to preserve ledger consistency."
                        )

                    AuditLog.objects.create(
                        user=request.user,
                        branch=active_branch,
                        action_type='UPDATE',
                        module='SupplierPayment',
                        object_repr=f"Payout to {supplier.company_name}",
                        ip_address=request.META.get('REMOTE_ADDR'),
                        details={
                            'amount': str(amount),
                            'entry_date_ad': str(entry_date),
                            'entry_date_bs': entry_date_bs or '',
                            'prev_balance': str(prev_bal),
                            'new_balance': str(new_bal),
                            'payment_mode': payment_mode,
                            'gl_entry_id': getattr(gl_entry, 'id', str(gl_entry))
                        }
                    )

                date_label = f" ({entry_date_bs} BS)" if entry_date_bs else ""
                messages.success(
                    request,
                    f"Payment of Rs. {amount:,.2f} recorded for {supplier.company_name} on {entry_date}{date_label} "
                    f"(New Balance: Rs. {new_bal:,.2f})."
                )
                return redirect('purchases:supplier_detail', pk=supplier.pk)

            except Supplier.DoesNotExist:
                messages.error(request, "Supplier record not found.")
                return redirect('purchases:supplier_list')
            except (ValidationError, Exception) as e:
                logger.error(f"[Supplier Payment Error] Supplier {pk}: {e}", exc_info=True)
                messages.error(request, f"Error processing payment: {str(e)}")
                return redirect('purchases:supplier_detail', pk=pk)
        else:
            err_msgs = []
            for field, errs in form.errors.items():
                err_msgs.append(f"{field.replace('_', ' ').title()}: {', '.join(errs)}")
            messages.error(request, f"Invalid payment values: {'; '.join(err_msgs)}")
            return redirect('purchases:supplier_detail', pk=pk)


# =============================================================================
# PURCHASE ORDER (PO) VIEWS
# =============================================================================
class PurchaseOrderListView(PurchaseModuleAccessMixin, ListView):
    model = PurchaseOrder
    template_name = 'purchases/po_list.html'
    context_object_name = 'orders'
    paginate_by = 25

    def get_queryset(self):
        qs = PurchaseOrder.objects.select_related('supplier', 'branch', 'created_by').prefetch_related('items__product')
        branch = getattr(self.request, 'active_branch', None)
        if branch and not self.request.user.is_superuser:
            qs = qs.filter(branch=branch)

        q = self.request.GET.get('q', '').strip()
        status_filter = self.request.GET.get('status', '').strip()
        supplier_id = self.request.GET.get('supplier', '').strip()
        start_date = self.request.GET.get('start_date', '').strip()
        end_date = self.request.GET.get('end_date', '').strip()

        if q:
            qs = qs.filter(
                Q(po_number__icontains=q) |
                Q(supplier__company_name__icontains=q) |
                Q(supplier__phone_number__icontains=q) |
                Q(notes__icontains=q)
            )
        if status_filter:
            qs = qs.filter(status=status_filter)
        if supplier_id:
            qs = qs.filter(supplier_id=supplier_id)
        if start_date:
            qs = qs.filter(order_date__gte=start_date)
        if end_date:
            qs = qs.filter(order_date__lte=end_date)

        return qs.order_by('-order_date', '-created_at')

    def get_context_data(self, **kwargs):
        context = super().get_context_data(**kwargs)
        branch = getattr(self.request, 'active_branch', None)
        base_qs = PurchaseOrder.objects.all()
        if branch and not self.request.user.is_superuser:
            base_qs = base_qs.filter(branch=branch)

        context.update({
            'kpi_total_pos': base_qs.count(),
            'kpi_issued_pos': base_qs.filter(status__in=['ISSUED', 'PARTIALLY_RECEIVED']).count(),
            'kpi_pending_value': base_qs.filter(status__in=['ISSUED', 'PARTIALLY_RECEIVED']).aggregate(val=Sum('total_amount'))['val'] or Decimal('0.00'),
            'kpi_completed_pos': base_qs.filter(status='COMPLETED').count(),
            'suppliers': Supplier.objects.filter(is_active=True).order_by('company_name'),
        })
        return context


class PurchaseOrderCreateView(PurchaseModuleAccessMixin, View):
    template_name = 'purchases/po_form.html'

    def get(self, request, *args, **kwargs):
        branch = getattr(request, 'active_branch', None) or Branch.get_default_main_branch()
        form = PurchaseOrderForm()
        formset = PurchaseOrderItemFormSet()
        products = Product.objects.filter(is_active=True).select_related('base_unit').order_by('name')
        return render(request, self.template_name, {
            'form': form,
            'formset': formset,
            'source_branch': branch,
            'products': products
        })

    def post(self, request, *args, **kwargs):
        branch = getattr(request, 'active_branch', None) or Branch.get_default_main_branch()
        form = PurchaseOrderForm(request.POST)
        formset = PurchaseOrderItemFormSet(request.POST)

        if form.is_valid() and formset.is_valid():
            try:
                with transaction.atomic():
                    po = form.save(commit=False)
                    po.branch = branch
                    po.created_by = request.user

                    po_seq = f"PO-{branch.code}-{uuid.uuid4().hex[:6].upper()}"
                    po.po_number = po_seq
                    po.status = 'DRAFT'
                    po.subtotal = Decimal('0.00')
                    po.tax_amount = Decimal('0.00')
                    po.total_amount = Decimal('0.00')
                    po.save()

                    items = formset.save(commit=False)
                    valid_items_count = 0
                    running_pre_vat_subtotal = Decimal('0.00')
                    running_vat_total = Decimal('0.00')

                    for item in items:
                        if item.product and item.ordered_quantity > Decimal('0.000'):
                            item.purchase_order = po
                            if not item.unit_id and item.product.base_unit_id:
                                item.unit = item.product.base_unit

                            cost = item.unit_cost_price if item.unit_cost_price is not None else item.product.purchase_price
                            item.unit_cost_price = cost

                            pre_tax_line = (item.ordered_quantity * cost).quantize(Decimal('0.01'), rounding=ROUND_HALF_UP)

                            v_rate = item.vat_rate if (item.vat_rate is not None and item.vat_rate > Decimal('0.00')) else Decimal('0.00')
                            if v_rate > Decimal('0.00'):
                                item.vat_rate = Decimal('13.00')
                                line_tax = (pre_tax_line * Decimal('0.13')).quantize(Decimal('0.01'), rounding=ROUND_HALF_UP)
                            else:
                                item.vat_rate = Decimal('0.00')
                                line_tax = Decimal('0.00')

                            item.tax_amount = line_tax
                            item.line_total = (pre_tax_line + line_tax).quantize(Decimal('0.01'), rounding=ROUND_HALF_UP)
                            item.received_quantity = Decimal('0.000')
                            item.save()

                            running_pre_vat_subtotal += pre_tax_line
                            running_vat_total += line_tax
                            valid_items_count += 1

                    for del_item in formset.deleted_objects:
                        del_item.delete()

                    if valid_items_count == 0:
                        raise ValidationError("Please add at least one valid product line item with ordered quantity > 0.")

                    po.subtotal = running_pre_vat_subtotal
                    po.tax_amount = running_vat_total
                    po.total_amount = (running_pre_vat_subtotal + running_vat_total).quantize(Decimal('0.01'), rounding=ROUND_HALF_UP)
                    po.save(update_fields=['subtotal', 'tax_amount', 'total_amount', 'updated_at'])

                    AuditLog.objects.create(
                        user=request.user,
                        branch=branch,
                        action_type='CREATE',
                        module='PurchaseOrder',
                        object_repr=po.po_number,
                        ip_address=request.META.get('REMOTE_ADDR'),
                        details={
                            'supplier': po.supplier.company_name,
                            'subtotal': str(po.subtotal),
                            'vat_amount': str(po.tax_amount),
                            'total_amount': str(po.total_amount),
                            'items_count': valid_items_count
                        }
                    )

                messages.success(
                    request,
                    f"Purchase Order {po.po_number} issued successfully with {valid_items_count} item(s) "
                    f"(Pre-VAT Base: Rs. {po.subtotal:,.2f}, 13% VAT: Rs. {po.tax_amount:,.2f}, Total with VAT: Rs. {po.total_amount:,.2f})."
                )
                return redirect('purchases:po_detail', pk=po.pk)

            except Exception as e:
                logger.error(f"[PO Create Error]: {e}", exc_info=True)
                messages.error(request, f"Error generating purchase order: {str(e)}")
        else:
            messages.error(request, "Validation errors occurred in the purchase order submission. Please check all line entries.")

        products = Product.objects.filter(is_active=True).select_related('base_unit').order_by('name')
        return render(request, self.template_name, {
            'form': form,
            'formset': formset,
            'source_branch': branch,
            'products': products
        })


class PurchaseOrderDetailView(PurchaseModuleAccessMixin, DetailView):
    model = PurchaseOrder
    template_name = 'purchases/po_detail.html'
    context_object_name = 'order'

    def get_context_data(self, **kwargs):
        context = super().get_context_data(**kwargs)
        context['items'] = self.object.items.select_related('product', 'unit').all()
        context['linked_grns'] = self.object.grn_vouchers.select_related('branch', 'received_by').all()
        return context


class PurchaseOrderStatusUpdateView(PurchaseModuleAccessMixin, View):
    def post(self, request, pk, *args, **kwargs):
        order = get_object_or_404(PurchaseOrder, pk=pk)
        new_status = request.POST.get('status', '').strip().upper()

        valid_statuses = [choice[0] for choice in PurchaseOrder.PO_STATUS]
        if new_status not in valid_statuses:
            messages.error(request, "Invalid status choice selected.")
            return redirect('purchases:po_detail', pk=order.pk)

        prev_status = order.status
        order.status = new_status
        order.save(update_fields=['status', 'updated_at'])

        AuditLog.objects.create(
            user=request.user,
            branch=order.branch,
            action_type='UPDATE',
            module='PurchaseOrder',
            object_repr=f"Status: {order.po_number}",
            ip_address=request.META.get('REMOTE_ADDR'),
            details={'old_status': prev_status, 'new_status': new_status}
        )

        messages.success(request, f"Purchase Order {order.po_number} status updated to '{order.get_status_display()}'.")
        return redirect('purchases:po_detail', pk=order.pk)


# ==============================================================================
# GOODS RECEIVED NOTE (GRN) & INWARD STOCK VIEWS
# ==============================================================================
class GRNListView(PurchaseModuleAccessMixin, ListView):
    model = GoodsReceivedNote
    template_name = 'purchases/grn_list.html'
    context_object_name = 'grns'
    paginate_by = 25

    MONTH_NAME_MAP = {
        'jan': 1, 'january': 1,
        'feb': 2, 'february': 2,
        'mar': 3, 'march': 3,
        'apr': 4, 'april': 4,
        'may': 5,
        'jun': 6, 'june': 6,
        'jul': 7, 'july': 7,
        'aug': 8, 'august': 8,
        'sep': 9, 'sept': 9, 'september': 9,
        'oct': 10, 'october': 10,
        'nov': 11, 'november': 11,
        'dec': 12, 'december': 12,
    }

    def get_queryset(self):
        qs = GoodsReceivedNote.objects.select_related('supplier', 'branch', 'received_by', 'purchase_order').annotate(
            net_amount_str=Cast('net_total_amount', CharField()),
            bill_date_str=Cast('bill_date', CharField())
        )
        active_branch = getattr(self.request, 'active_branch', None)
        if active_branch and not self.request.user.is_superuser:
            qs = qs.filter(branch=active_branch)

        query = self.request.GET.get('q', '').strip()
        status_filter = self.request.GET.get('status', '').strip()
        vat_mode = self.request.GET.get('vat_mode', '').strip()
        is_vat = self.request.GET.get('is_vat', '').strip()
        supplier_id = self.request.GET.get('supplier', '').strip()
        start_date = self.request.GET.get('start_date', '').strip()
        end_date = self.request.GET.get('end_date', '').strip()

        if query:
            raw_tokens = [t.strip() for t in query.split() if t.strip()]
            meaningful_tokens = [
                t for t in raw_tokens
                if t.strip('.,()').lower() not in {'rs', 'npr', 'bs', '&', '-', '/'}
            ]
            tokens_to_apply = meaningful_tokens if meaningful_tokens else raw_tokens

            for raw_token in tokens_to_apply:
                clean_token = raw_token.strip('(),')
                clean_alpha = clean_token.strip('.').lower()

                token_q = (
                    Q(grn_number__icontains=clean_token) |
                    Q(supplier_bill_no__icontains=clean_token) |
                    Q(challan_no__icontains=clean_token) |
                    Q(supplier__company_name__icontains=clean_token) |
                    Q(supplier__code__icontains=clean_token) |
                    Q(supplier__contact_person__icontains=clean_token) |
                    Q(supplier__phone_number__icontains=clean_token) |
                    Q(bill_date_bs__icontains=clean_token) |
                    Q(fiscal_year__icontains=clean_token) |
                    Q(bill_date_str__icontains=clean_token) |
                    Q(net_amount_str__icontains=clean_token) |
                    Q(status__icontains=clean_token)
                )

                amt_clean = re.sub(r'^(?:rs\.?|npr)\s*', '', clean_token, flags=re.IGNORECASE).replace(',', '').strip()
                if amt_clean and amt_clean != clean_token and any(ch.isdigit() for ch in amt_clean):
                    token_q |= Q(net_amount_str__icontains=amt_clean)

                if any(sep in clean_token for sep in ['/', '.', '-']):
                    norm_date = re.sub(r'[/.]', '-', clean_token).strip('-')
                    if norm_date:
                        token_q |= Q(bill_date_bs__icontains=norm_date) | Q(bill_date_str__icontains=norm_date)
                        parts = norm_date.split('-')
                        if len(parts) == 3 and all(p.isdigit() for p in parts):
                            padded_date = f"{parts[0].zfill(4)}-{parts[1].zfill(2)}-{parts[2].zfill(2)}"
                            token_q |= Q(bill_date_bs__icontains=padded_date) | Q(bill_date_str__icontains=padded_date)

                if clean_alpha in self.MONTH_NAME_MAP:
                    token_q |= Q(bill_date__month=self.MONTH_NAME_MAP[clean_alpha])

                if clean_token.isdigit():
                    num_val = int(clean_token)
                    if 1 <= num_val <= 31:
                        token_q |= Q(bill_date__day=num_val)
                    elif 1900 <= num_val <= 2100:
                        token_q |= Q(bill_date__year=num_val)

                for status_code, status_label in GoodsReceivedNote.GRN_STATUS:
                    if clean_alpha and (clean_alpha in status_code.lower() or clean_alpha in status_label.lower()):
                        token_q |= Q(status=status_code)

                qs = qs.filter(token_q)

        if status_filter:
            qs = qs.filter(status=status_filter)
        if vat_mode:
            qs = qs.filter(vat_handling_mode=vat_mode)
        if is_vat == 'true':
            qs = qs.filter(is_vat_bill=True)
        elif is_vat == 'false':
            qs = qs.filter(is_vat_bill=False)
        if supplier_id:
            qs = qs.filter(supplier_id=supplier_id)
        if start_date:
            qs = qs.filter(bill_date__gte=start_date)
        if end_date:
            qs = qs.filter(bill_date__lte=end_date)

        return qs.order_by('-bill_date', '-created_at')

    def render_to_response(self, context, **response_kwargs):
        if self.request.headers.get('x-requested-with') == 'XMLHttpRequest' or self.request.GET.get('format') == 'json':
            page_obj = context.get('page_obj')
            paginator = context.get('paginator')
            total_count = paginator.count if paginator else len(context['grns'])
            showing_count = len(context['grns'])

            grns_data = []
            for grn in context['grns']:
                net_amt = grn.net_total_amount or Decimal('0.00')
                is_editable = bool(
                    grn.status != 'CANCELLED' and not getattr(grn, 'is_fiscal_year_closed', False)
                )
                grns_data.append({
                    'id': grn.id,
                    'grn_number': grn.grn_number,
                    'supplier_name': grn.supplier.company_name if grn.supplier else '',
                    'supplier_bill_no': grn.supplier_bill_no or '',
                    'challan_no': grn.challan_no or '',
                    'bill_date': grn.bill_date.strftime('%b. %d, %Y') if grn.bill_date else '',
                    'bill_date_bs': grn.bill_date_bs or '',
                    'status': grn.status,
                    'status_display': grn.get_status_display(),
                    'net_total_amount': float(net_amt),
                    'net_total_amount_formatted': f"{net_amt:,.2f}",
                    'has_pending_imeis': bool(getattr(grn, 'has_pending_imeis', False)),
                    'pending_imei_count': int(getattr(grn, 'pending_imei_count', 0)),
                    'detail_url': reverse('purchases:grn_detail', kwargs={'pk': grn.pk}),
                    'edit_url': reverse('purchases:grn_edit', kwargs={'pk': grn.pk}),
                    'is_editable': is_editable,
                })

            return JsonResponse({
                'status': 'success',
                'query': self.request.GET.get('q', '').strip(),
                'count': total_count,
                'total_count': total_count,
                'showing_count': showing_count,
                'pagination': {
                    'is_paginated': bool(context.get('is_paginated', False)),
                    'current_page': page_obj.number if page_obj else 1,
                    'num_pages': paginator.num_pages if paginator else 1,
                    'total_count': total_count,
                    'has_previous': page_obj.has_previous() if page_obj else False,
                    'has_next': page_obj.has_next() if page_obj else False,
                    'previous_page_number': page_obj.previous_page_number() if (page_obj and page_obj.has_previous()) else None,
                    'next_page_number': page_obj.next_page_number() if (page_obj and page_obj.has_next()) else None,
                },
                'results': grns_data
            })
        return super().render_to_response(context, **response_kwargs)

    def get_context_data(self, **kwargs):
        context = super().get_context_data(**kwargs)
        base_qs = self.get_queryset()

        # Flag mobile-only pending IMEIs on current page rows
        _annotate_pending_imeis_on_grns(context.get('grns', []))

        aggregates = base_qs.aggregate(
            total_gross=Sum('gross_amount'),
            total_vat=Sum('vat_amount'),
            total_landed=Sum('total_landed_cost'),
            total_bill=Sum('net_total_amount'),
            total_due=Sum('due_amount')
        )

        context.update({
            'kpi_total_gross': aggregates['total_gross'] or Decimal('0.00'),
            'kpi_total_vat': aggregates['total_vat'] or Decimal('0.00'),
            'kpi_total_landed': aggregates['total_landed'] or Decimal('0.00'),
            'kpi_total_bill': aggregates['total_bill'] or Decimal('0.00'),
            'kpi_total_due': aggregates['total_due'] or Decimal('0.00'),
            'suppliers': Supplier.objects.filter(is_active=True).order_by('company_name'),
            'filters': self.request.GET,
        })
        return context


class GRNDetailView(PurchaseModuleAccessMixin, DetailView):
    model = GoodsReceivedNote
    template_name = 'purchases/grn_detail.html'
    context_object_name = 'grn'

    def get_queryset(self):
        return GoodsReceivedNote.objects.select_related(
            'supplier',
            'branch',
            'received_by',
            'purchase_order'
        )

    def get_context_data(self, **kwargs):
        context = super().get_context_data(**kwargs)
        grn = self.object

        items = list(
            grn.items.select_related(
                'product',
                'product__brand',
                'product__category',
                'product__base_unit',
                'unit_conversion'
            ).all()
        )
        context['items'] = items

        if grn.received_by:
            full_name = grn.received_by.get_full_name()
            if full_name and full_name.strip():
                verified_by_name = full_name.strip()
            elif grn.received_by.username:
                verified_by_name = grn.received_by.username
            else:
                verified_by_name = "Warehouse Staff"
        else:
            verified_by_name = "Warehouse Staff"

        context['verified_by_name'] = verified_by_name

        gross_val = grn.gross_amount or Decimal('0.00')
        taxable_val = grn.taxable_amount or Decimal('0.00')
        vat_val = grn.vat_amount or Decimal('0.00')
        overhead_val = grn.overhead_total or Decimal('0.00')
        landed_val = grn.total_landed_cost or Decimal('0.00')
        net_invoice_val = grn.net_total_amount or Decimal('0.00')
        paid_val = grn.paid_amount or Decimal('0.00')
        due_val = grn.due_amount or Decimal('0.00')

        net_merchandise = max(Decimal('0.00'), net_invoice_val - vat_val)
        non_taxable_val = max(Decimal('0.00'), net_merchandise - taxable_val)

        context['summary_cards'] = {
            'gross_merchandise_value': gross_val,
            'taxable_amount': taxable_val,
            'non_taxable_amount': non_taxable_val,
            'vat_amount': vat_val,
            'total_overheads': overhead_val,
            'total_landed_cost': landed_val,
            'net_total_amount': net_invoice_val,
            'paid_amount': paid_val,
            'due_amount': due_val,
        }
        context['non_taxable_base'] = non_taxable_val

        total_handsets_count = 0
        total_imeis_tracked = 0
        has_imei_products = False
        has_dual_sim_products = False

        for item in items:
            p = item.product
            if p and (p.requires_imei_tracking or p.requires_serial_tracking):
                has_imei_products = True
                base_qty = int(item.base_unit_quantity or item.purchased_quantity or 1)
                total_handsets_count += base_qty

                pairs = item.parsed_imei_pairs
                total_imeis_tracked += len(pairs)

                if getattr(p, 'sim_configuration', 'DUAL_SIM') in ['DUAL_SIM', 'ESIM_DUAL']:
                    has_dual_sim_products = True

        context['has_imei_products'] = has_imei_products
        context['has_dual_sim_products'] = has_dual_sim_products
        context['total_handsets_count'] = total_handsets_count
        context['total_imeis_tracked'] = total_imeis_tracked
        context['is_print'] = (self.request.GET.get('print') == 'true')
        context['SYS_CONFIG'] = SystemConfiguration.get_solo()

        return context


class GRNCreateView(PurchaseModuleAccessMixin, View):
    template_name = 'purchases/grn_form.html'

    def get(self, request, *args, **kwargs):
        branch = getattr(request, 'active_branch', None) or Branch.get_default_main_branch()
        config = SystemConfiguration.get_solo()

        today = timezone.now().date()
        try:
            bs_y, bs_m, bs_d = NepaliCalendar.ad_to_bs(today)
            current_fy = NepaliCalendar.get_fiscal_year(bs_y, bs_m)
            today_bs = NepaliCalendar.format_bs(bs_y, bs_m, bs_d, lang='en')
        except Exception:
            current_fy = '2083/84'
            today_bs = ''

        initial_header = {
            'bill_date': today,
            'bill_date_bs': today_bs,
            'challan_date': today,
            'challan_date_bs': today_bs,
            'branch': branch,
            'vat_handling_mode': 'EXCLUSIVE',
            'is_vat_bill': (getattr(config, 'tax_system_mode', 'VAT') == 'VAT'),
            'vat_rate': getattr(config, 'default_vat_rate', Decimal('13.00')),
            'paid_amount': Decimal('0.00'),
        }

        po_id = request.GET.get('po_id')
        if po_id:
            po = PurchaseOrder.objects.filter(id=po_id, status__in=['ISSUED', 'PARTIALLY_RECEIVED']).first()
            if po:
                initial_header.update({
                    'supplier': po.supplier,
                    'purchase_order': po,
                    'supplier_bill_no': f"PO-{po.po_number}",
                })

        form = GoodsReceivedNoteForm(initial=initial_header)
        formset = GRNItemFormSet()

        context = {
            'form': form,
            'formset': formset,
            'active_branch': branch,
            'branches': Branch.objects.filter(is_active=True).order_by('-is_main_branch', 'name'),
            'suppliers': Supplier.objects.filter(status='ACTIVE').order_by('company_name'),
            'active_fiscal_year': current_fy,
            'default_vat_rate': getattr(config, 'default_vat_rate', Decimal('13.00')),
            'today': today,
            'today_bs': today_bs,
            'SYS_CONFIG': config,
            'config': config,
        }
        return render(request, self.template_name, context)

    def post(self, request, *args, **kwargs):
        branch = getattr(request, 'active_branch', None) or Branch.get_default_main_branch()
        config = SystemConfiguration.get_solo()

        post_data = request.POST.copy()
        if not str(post_data.get('paid_amount', '')).strip():
            post_data['paid_amount'] = '0.00'

        pay_by_cheque, cheque_no, parsed_cheque_date = _extract_cheque_payment_meta(post_data)

        action = (post_data.get('action') or post_data.get('submit_action') or '').strip().lower()
        is_draft = (action in ['save_draft', 'draft'] or 'save_draft' in post_data)

        form = GoodsReceivedNoteForm(post_data, is_draft=is_draft)
        formset = GRNItemFormSet(post_data, is_draft=is_draft)

        if form.is_valid() and formset.is_valid():
            try:
                with transaction.atomic():
                    grn = form.save(commit=False)
                    if grn.paid_amount is None:
                        grn.paid_amount = Decimal('0.00')

                    selected_branch_id = post_data.get('branch') or post_data.get('warehouse')
                    if selected_branch_id:
                        br_obj = Branch.objects.filter(id=selected_branch_id, is_active=True).first()
                        if br_obj:
                            branch = br_obj
                    grn.branch = branch

                    if not grn.grn_number:
                        grn.grn_number = BranchDocumentSequence.get_next_sequence_number(
                            branch=branch,
                            document_type='GOODS_RECEIPT'
                        )

                    # PATH A: SAVE AS DRAFT
                    if is_draft:
                        grn.status = 'DRAFT'
                        grn.save()

                        items = formset.save(commit=False)
                        for item in items:
                            item.grn = grn
                            if item.product_id:
                                factor = item.conversion_factor if (item.conversion_factor and item.conversion_factor > Decimal('0.000')) else Decimal('1.000')
                                item.base_unit_quantity = (item.purchased_quantity * factor).quantize(Decimal('0.001'), rounding=ROUND_HALF_UP)
                                item.save()

                        for del_item in formset.deleted_objects:
                            del_item.delete()

                        PurchaseService.save_grn_draft(grn=grn, items=None, user=request.user)

                        msg = f"GRN Draft {grn.grn_number} saved successfully into local store."
                        if request.headers.get('x-requested-with') == 'XMLHttpRequest' or request.content_type == 'application/json':
                            return JsonResponse({
                                'status': 'success',
                                'message': msg,
                                'grn_id': grn.id,
                                'grn_number': grn.grn_number,
                                'redirect_url': reverse('purchases:grn_detail', kwargs={'pk': grn.pk})
                            })

                        messages.success(request, msg)
                        return redirect('purchases:grn_detail', pk=grn.pk)

                    # PATH B: FINAL VERIFICATION & PHYSICAL STOCK INWARD
                    grn.status = 'DRAFT'
                    grn.save()

                    items = formset.save(commit=False)
                    valid_items_count = 0

                    for item in items:
                        if item.product and item.purchased_quantity > Decimal('0.000'):
                            item.grn = grn
                            factor = item.conversion_factor if (item.conversion_factor and item.conversion_factor > Decimal('0.000')) else Decimal('1.000')
                            item.base_unit_quantity = (item.purchased_quantity * factor).quantize(Decimal('0.001'), rounding=ROUND_HALF_UP)
                            item.save()
                            valid_items_count += 1

                    for deleted_item in formset.deleted_objects:
                        deleted_item.delete()

                    if valid_items_count == 0:
                        raise ValidationError("Please add at least one product line item with quantity > 0.")

                    # Pass transient payment mode attributes for AutoPostingService GL routing
                    paid_val = grn.paid_amount or Decimal('0.00')
                    if paid_val > Decimal('0.00'):
                        grn.payment_mode = 'CHEQUE' if pay_by_cheque else 'CASH'
                        grn.cheque_no = cheque_no
                        grn.cheque_date = parsed_cheque_date

                    PurchaseService.process_grn_approval_and_stock_in(grn=grn, user=request.user)

                    # Sync Cash vs Cheque details onto SupplierUdhaariLedger PAYMENT row
                    if paid_val > Decimal('0.00'):
                        resolved_mode = 'CHEQUE' if pay_by_cheque else 'CASH'
                        cheque_note = f" | Cheque No: {cheque_no}" if (pay_by_cheque and cheque_no) else ""
                        pmt_qs = SupplierUdhaariLedger.objects.filter(
                            supplier=grn.supplier,
                            transaction_type='PAYMENT',
                            reference_number=f"PMT-{grn.grn_number}"
                        )
                        if pmt_qs.exists():
                            pmt_entry = pmt_qs.first()
                            pmt_entry.payment_mode = resolved_mode
                            if pay_by_cheque and parsed_cheque_date:
                                pmt_entry.cheque_date = parsed_cheque_date
                                pmt_entry.cheque_cleared = False
                            pmt_entry.remarks = (
                                f"Spot payment disbursed on receipt of GRN {grn.grn_number} "
                                f"(Supplier Bill: {grn.supplier_bill_no}) via {resolved_mode}{cheque_note}."
                            )
                            pmt_entry.save(update_fields=['payment_mode', 'cheque_date', 'cheque_cleared', 'remarks', 'updated_at'])

                    if grn.supplier:
                        grn.supplier.recalculate_balance_from_ledger(save=True)

                    if grn.purchase_order:
                        po = grn.purchase_order
                        po.status = 'COMPLETED'
                        po.save(update_fields=['status', 'updated_at'])

                # Non-blocking mobile-only IMEI pending notification + AuditLog
                warning_msgs = _check_and_notify_missing_mobile_imeis(request, grn, trigger_action='CREATE')

                success_msg = (
                    f"GRN Voucher {grn.grn_number} verified successfully! Warehouse stock updated. "
                    f"Total Bill: Rs. {grn.net_total_amount:,.2f} (Pre-VAT Base: Rs. {grn.taxable_amount:,.2f}, "
                    f"VAT: Rs. {grn.vat_amount:,.2f}, Net Due: Rs. {grn.due_amount:,.2f})."
                )

                if request.headers.get('x-requested-with') == 'XMLHttpRequest' or request.content_type == 'application/json':
                    return JsonResponse({
                        'status': 'success',
                        'message': success_msg,
                        'warnings': warning_msgs,
                        'grn_id': grn.id,
                        'grn_number': grn.grn_number,
                        'redirect_url': reverse('purchases:grn_detail', kwargs={'pk': grn.pk})
                    })

                messages.success(request, success_msg)
                return redirect('purchases:grn_detail', pk=grn.pk)

            except ValidationError as ve:
                err_text = str(ve.message if hasattr(ve, 'message') else ve)
                if request.headers.get('x-requested-with') == 'XMLHttpRequest' or request.content_type == 'application/json':
                    return JsonResponse({'status': 'error', 'message': err_text}, status=400)
                messages.error(request, f"Validation Error: {err_text}")

            except Exception as e:
                logger.error(f"[GRN Create Error]: {e}", exc_info=True)
                err_text = f"Error processing inward consignment: {str(e)}"
                if request.headers.get('x-requested-with') == 'XMLHttpRequest' or request.content_type == 'application/json':
                    return JsonResponse({'status': 'error', 'message': err_text}, status=500)
                messages.error(request, err_text)

        else:
            messages.error(request, "Validation errors occurred. Please check all line entries, discounts, and IMEI fields.")

        today = timezone.now().date()
        try:
            bs_y, bs_m, bs_d = NepaliCalendar.ad_to_bs(today)
            current_fy = NepaliCalendar.get_fiscal_year(bs_y, bs_m)
            today_bs = NepaliCalendar.format_bs(bs_y, bs_m, bs_d, lang='en')
        except Exception:
            current_fy = '2083/84'
            today_bs = ''

        context = {
            'form': form,
            'formset': formset,
            'active_branch': branch,
            'branches': Branch.objects.filter(is_active=True).order_by('-is_main_branch', 'name'),
            'suppliers': Supplier.objects.filter(status='ACTIVE').order_by('company_name'),
            'active_fiscal_year': current_fy,
            'default_vat_rate': getattr(config, 'default_vat_rate', Decimal('13.00')),
            'today': today,
            'today_bs': today_bs,
            'SYS_CONFIG': config,
            'config': config,
        }
        return render(request, self.template_name, context)


# ==============================================================================
# GRN UPDATE / EDIT VIEW (FULL NON-DESTRUCTIVE STOCK, LEDGER & GL RE-SYNC)
# ==============================================================================
class GRNUpdateView(PurchaseModuleAccessMixin, View):
    template_name = 'purchases/grn_form.html'

    def get(self, request, pk, *args, **kwargs):
        grn = get_object_or_404(
            GoodsReceivedNote.objects.select_related('supplier', 'branch', 'purchase_order'),
            pk=pk
        )
        if grn.status == 'CANCELLED':
            messages.error(request, f"Cannot edit GRN {grn.grn_number}: It is cancelled and voided.")
            return redirect('purchases:grn_detail', pk=grn.pk)

        fy_name = grn.fiscal_year
        if not fy_name and grn.bill_date:
            try:
                bs_y, bs_m, _ = NepaliCalendar.ad_to_bs(grn.bill_date)
                fy_name = NepaliCalendar.get_fiscal_year(bs_y, bs_m)
            except Exception:
                pass

        if fy_name:
            locked_fy = AccountingFiscalYear.objects.filter(name=fy_name, is_closed=True).first()
            if locked_fy:
                messages.error(
                    request,
                    f"Editing Denied: GRN {grn.grn_number} is in Fiscal Year {fy_name}, which is audited and closed."
                )
                return redirect('purchases:grn_detail', pk=grn.pk)

        form = GoodsReceivedNoteForm(instance=grn)
        formset = GRNItemFormSet(instance=grn)
        config = SystemConfiguration.get_solo()

        today = timezone.now().date()
        try:
            bs_y, bs_m, bs_d = NepaliCalendar.ad_to_bs(today)
            today_bs = NepaliCalendar.format_bs(bs_y, bs_m, bs_d, lang='en')
        except Exception:
            today_bs = ''

        context = {
            'form': form,
            'formset': formset,
            'active_branch': grn.branch,
            'branches': Branch.objects.filter(is_active=True).order_by('-is_main_branch', 'name'),
            'suppliers': Supplier.objects.filter(status='ACTIVE').order_by('company_name'),
            'active_fiscal_year': fy_name or '2083/84',
            'default_vat_rate': getattr(config, 'default_vat_rate', Decimal('13.00')),
            'today': today,
            'today_bs': today_bs,
            'SYS_CONFIG': config,
            'config': config,
            'grn': grn,
            'is_edit': True,
        }
        return render(request, self.template_name, context)

    def post(self, request, pk, *args, **kwargs):
        grn = get_object_or_404(
            GoodsReceivedNote.objects.select_related('supplier', 'branch', 'purchase_order'),
            pk=pk
        )
        if grn.status == 'CANCELLED':
            messages.error(request, f"Cannot edit GRN {grn.grn_number}: It is cancelled and voided.")
            return redirect('purchases:grn_detail', pk=grn.pk)

        if grn.fiscal_year:
            locked_fy = AccountingFiscalYear.objects.filter(name=grn.fiscal_year, is_closed=True).first()
            if locked_fy:
                messages.error(
                    request,
                    f"Editing Denied: Original bill date belongs to closed Fiscal Year {grn.fiscal_year}."
                )
                return redirect('purchases:grn_detail', pk=grn.pk)

        post_data = request.POST.copy()
        if not str(post_data.get('paid_amount', '')).strip():
            post_data['paid_amount'] = '0.00'
        if not str(post_data.get('branch', '')).strip() and grn.branch_id:
            post_data['branch'] = str(grn.branch_id)

        pay_by_cheque, cheque_no, parsed_cheque_date = _extract_cheque_payment_meta(post_data)

        action = (post_data.get('action') or post_data.get('submit_action') or '').strip().lower()
        is_draft = (action in ['save_draft', 'draft'] or 'save_draft' in post_data)

        form = GoodsReceivedNoteForm(post_data, instance=grn, is_draft=is_draft)
        formset = GRNItemFormSet(post_data, instance=grn, is_draft=is_draft)

        if form.is_valid() and formset.is_valid():
            try:
                with transaction.atomic():
                    locked_grn = GoodsReceivedNote.objects.select_for_update().get(pk=pk)

                    new_bill_date = form.cleaned_data.get('bill_date')
                    if new_bill_date:
                        bs_y, bs_m, _ = NepaliCalendar.ad_to_bs(new_bill_date)
                        target_fy = NepaliCalendar.get_fiscal_year(bs_y, bs_m)
                        locked_fy = AccountingFiscalYear.objects.filter(name=target_fy, is_closed=True).first()
                        if locked_fy:
                            raise ValidationError(
                                f"Editing Rejected: The selected date falls into Fiscal Year {target_fy}, which is closed and audited."
                            )

                    # Snapshot pre-edit values for delta calculation (RECEIVED bills)
                    was_received = (locked_grn.status == 'RECEIVED')
                    old_supplier_id = locked_grn.supplier_id
                    old_bill_date = locked_grn.bill_date
                    old_bill_date_bs = locked_grn.bill_date_bs
                    old_paid_amount = (locked_grn.paid_amount or Decimal('0.00')).quantize(Decimal('0.01'))
                    old_net_total = (locked_grn.net_total_amount or Decimal('0.00')).quantize(Decimal('0.01'))
                    old_vat_amount = (locked_grn.vat_amount or Decimal('0.00')).quantize(Decimal('0.01'))
                    old_landed_cost = (locked_grn.total_landed_cost or Decimal('0.00')).quantize(Decimal('0.01'))

                    old_qty_by_product = {}
                    if was_received:
                        for old_itm in locked_grn.items.all():
                            q_val = old_itm.base_unit_quantity or old_itm.purchased_quantity or Decimal('0.000')
                            old_qty_by_product[old_itm.product_id] = (
                                old_qty_by_product.get(old_itm.product_id, Decimal('0.000')) + q_val
                            )

                    # Save updated header
                    updated_grn = form.save(commit=False)
                    if updated_grn.paid_amount is None:
                        updated_grn.paid_amount = Decimal('0.00')
                    if not updated_grn.branch_id:
                        updated_grn.branch_id = locked_grn.branch_id
                    updated_grn.save()

                    # Save updated line items
                    items = formset.save(commit=False)
                    for item in items:
                        item.grn = updated_grn
                        factor = item.conversion_factor if (item.conversion_factor and item.conversion_factor > Decimal('0.000')) else Decimal('1.000')
                        item.base_unit_quantity = (item.purchased_quantity * factor).quantize(Decimal('0.001'), rounding=ROUND_HALF_UP)
                        item.save()

                    for deleted_item in formset.deleted_objects:
                        deleted_item.delete()

                    # Branch 1: Save as Draft
                    if is_draft:
                        PurchaseService.save_grn_draft(grn=updated_grn, items=None, user=request.user)

                    # Branch 2: Draft -> Verified & Received
                    elif not was_received:
                        if (updated_grn.paid_amount or Decimal('0.00')) > Decimal('0.00'):
                            updated_grn.payment_mode = 'CHEQUE' if pay_by_cheque else 'CASH'
                            updated_grn.cheque_no = cheque_no
                            updated_grn.cheque_date = parsed_cheque_date

                        PurchaseService.process_grn_approval_and_stock_in(grn=updated_grn, user=request.user)

                        if (updated_grn.paid_amount or Decimal('0.00')) > Decimal('0.00'):
                            resolved_mode = 'CHEQUE' if pay_by_cheque else 'CASH'
                            SupplierUdhaariLedger.objects.filter(
                                supplier=updated_grn.supplier,
                                transaction_type='PAYMENT',
                                reference_number=f"PMT-{updated_grn.grn_number}"
                            ).update(
                                payment_mode=resolved_mode,
                                cheque_date=parsed_cheque_date if pay_by_cheque else None,
                                cheque_cleared=False if pay_by_cheque else True,
                                updated_at=timezone.now()
                            )

                        if updated_grn.supplier:
                            updated_grn.supplier.recalculate_balance_from_ledger(save=True)

                        if updated_grn.purchase_order:
                            po = updated_grn.purchase_order
                            po.status = 'COMPLETED'
                            po.save(update_fields=['status', 'updated_at'])

                    # Branch 3: Already RECEIVED GRN edited -> Full non-destructive Stock, Ledger & GL Re-sync
                    else:
                        updated_grn.recalculate_financials(save=True)

                        # 3A. Reconcile Stock Deltas per Product (Zero Duplicate Stock!)
                        new_qty_by_product = {}
                        active_items = list(updated_grn.items.select_related('product').all())
                        for itm in active_items:
                            q_val = itm.base_unit_quantity or itm.purchased_quantity or Decimal('0.000')
                            new_qty_by_product[itm.product_id] = (
                                new_qty_by_product.get(itm.product_id, Decimal('0.000')) + q_val
                            )

                        for prod_id in (set(old_qty_by_product.keys()) | set(new_qty_by_product.keys())):
                            old_q = old_qty_by_product.get(prod_id, Decimal('0.000'))
                            new_q = new_qty_by_product.get(prod_id, Decimal('0.000'))
                            delta = (new_q - old_q).quantize(Decimal('0.001'), rounding=ROUND_HALF_UP)

                            if delta != Decimal('0.000'):
                                prod_obj = Product.objects.get(pk=prod_id)
                                InventoryService.adjust_stock(
                                    product=prod_obj,
                                    branch=updated_grn.branch,
                                    quantity_delta=delta,
                                    movement_type='PURCHASE' if delta > Decimal('0.000') else 'ADJUSTMENT_SUB',
                                    reference_doc=updated_grn.grn_number,
                                    remarks=f"GRN Edit Stock Re-sync ({updated_grn.grn_number}): {old_q} -> {new_q}",
                                    user=request.user,
                                    allow_negative=True
                                )

                                batch_qs = ProductBatch.objects.filter(
                                    grn_reference=updated_grn.grn_number,
                                    product=prod_obj,
                                    branch=updated_grn.branch
                                ).order_by('-id')
                                if batch_qs.exists():
                                    b_obj = batch_qs.first()
                                    b_obj.quantity_received = max(Decimal('0.000'), new_q)
                                    b_obj.quantity_remaining = max(Decimal('0.000'), (b_obj.quantity_remaining or Decimal('0.000')) + delta)
                                    b_obj.is_depleted = (b_obj.quantity_remaining <= Decimal('0.000'))
                                    b_obj.save(update_fields=['quantity_received', 'quantity_remaining', 'is_depleted', 'updated_at'])

                        # Sync updated landed costs & purchase dates onto Product / Batches / Unsold ItemInstances
                        date_changed = (old_bill_date != updated_grn.bill_date or old_bill_date_bs != updated_grn.bill_date_bs)
                        for itm in active_items:
                            p = itm.product
                            if itm.unit_landed_cost and itm.unit_landed_cost > Decimal('0.00'):
                                p.purchase_price = itm.unit_landed_cost
                                if itm.new_selling_price and itm.new_selling_price > Decimal('0.00'):
                                    p.selling_price = itm.new_selling_price
                                p.save(update_fields=['purchase_price', 'selling_price', 'updated_at'])

                                ProductBatch.objects.filter(
                                    grn_reference=updated_grn.grn_number,
                                    product=p,
                                    branch=updated_grn.branch
                                ).update(
                                    cost_price=itm.unit_landed_cost,
                                    purchase_date=updated_grn.bill_date,
                                    supplier_name=updated_grn.supplier.company_name,
                                    updated_at=timezone.now()
                                )

                                ItemInstance.objects.filter(
                                    purchase_reference=updated_grn.grn_number,
                                    product=p,
                                    branch=updated_grn.branch,
                                    status='IN_STOCK'
                                ).update(
                                    landed_cost=itm.unit_landed_cost,
                                    purchase_date=updated_grn.bill_date,
                                    supplier_name=updated_grn.supplier.company_name,
                                    updated_at=timezone.now()
                                )

                        # 3B. Reconcile SupplierUdhaariLedger (Non-Destructive: Zero Row Deletion!)
                        new_paid_amount = (updated_grn.paid_amount or Decimal('0.00')).quantize(Decimal('0.01'))
                        new_net_total = (updated_grn.net_total_amount or Decimal('0.00')).quantize(Decimal('0.01'))
                        new_due = (updated_grn.due_amount or Decimal('0.00')).quantize(Decimal('0.01'))

                        bill_ledger_qs = SupplierUdhaariLedger.objects.filter(
                            transaction_type='PURCHASE_BILL',
                            reference_number=updated_grn.grn_number
                        ).order_by('id')

                        if bill_ledger_qs.exists():
                            bill_entry = bill_ledger_qs.first()
                            bill_entry.supplier = updated_grn.supplier
                            bill_entry.amount = new_net_total
                            bill_entry.entry_date = updated_grn.bill_date
                            bill_entry.entry_date_bs = updated_grn.bill_date_bs
                            bill_entry.resulting_balance = (bill_entry.previous_balance or Decimal('0.00')) + new_net_total
                            bill_entry.remarks = (
                                f"Inward Consignment ({updated_grn.bill_date_bs or updated_grn.bill_date}). "
                                f"Bill No: {updated_grn.supplier_bill_no} "
                                f"(Gross: Rs. {updated_grn.gross_amount:,.2f}, Taxable: Rs. {updated_grn.taxable_amount:,.2f}, "
                                f"VAT: Rs. {updated_grn.vat_amount:,.2f}, Total: Rs. {new_net_total:,.2f})"
                            )
                            bill_entry.save(update_fields=[
                                'supplier', 'amount', 'entry_date', 'entry_date_bs',
                                'resulting_balance', 'remarks', 'updated_at'
                            ])
                        else:
                            prev_b = updated_grn.supplier.current_balance or Decimal('0.00')
                            SupplierUdhaariLedger.objects.create(
                                supplier=updated_grn.supplier,
                                branch=updated_grn.branch,
                                transaction_type='PURCHASE_BILL',
                                amount=new_net_total,
                                previous_balance=prev_b,
                                resulting_balance=prev_b + new_net_total,
                                payment_mode='OTHER',
                                reference_number=updated_grn.grn_number,
                                entry_date=updated_grn.bill_date,
                                entry_date_bs=updated_grn.bill_date_bs,
                                recorded_by=request.user,
                                remarks=f"Inward Consignment ({updated_grn.bill_date_bs or updated_grn.bill_date}). Bill No: {updated_grn.supplier_bill_no}"
                            )

                        pmt_ledger_qs = SupplierUdhaariLedger.objects.filter(
                            transaction_type='PAYMENT',
                            reference_number=f"PMT-{updated_grn.grn_number}"
                        ).order_by('id')

                        resolved_mode = 'CHEQUE' if pay_by_cheque else 'CASH'
                        cheque_note = f" | Cheque No: {cheque_no}" if (pay_by_cheque and cheque_no) else ""

                        if new_paid_amount > Decimal('0.00'):
                            if pmt_ledger_qs.exists():
                                pmt_entry = pmt_ledger_qs.first()
                                if not pay_by_cheque and pmt_entry.payment_mode:
                                    resolved_mode = pmt_entry.payment_mode
                                pmt_entry.supplier = updated_grn.supplier
                                pmt_entry.amount = new_paid_amount
                                pmt_entry.entry_date = updated_grn.bill_date
                                pmt_entry.entry_date_bs = updated_grn.bill_date_bs
                                pmt_entry.payment_mode = resolved_mode
                                if pay_by_cheque:
                                    pmt_entry.cheque_date = parsed_cheque_date
                                    pmt_entry.cheque_cleared = False
                                pmt_entry.remarks = (
                                    f"Spot payment on GRN {updated_grn.grn_number} "
                                    f"(Bill: {updated_grn.supplier_bill_no}) via {resolved_mode}{cheque_note}."
                                )
                                pmt_entry.save(update_fields=[
                                    'supplier', 'amount', 'entry_date', 'entry_date_bs',
                                    'payment_mode', 'cheque_date', 'cheque_cleared', 'remarks', 'updated_at'
                                ])
                            else:
                                SupplierUdhaariLedger.objects.create(
                                    supplier=updated_grn.supplier,
                                    branch=updated_grn.branch,
                                    transaction_type='PAYMENT',
                                    amount=new_paid_amount,
                                    previous_balance=new_net_total,
                                    resulting_balance=new_due,
                                    payment_mode=resolved_mode,
                                    reference_number=f"PMT-{updated_grn.grn_number}",
                                    entry_date=updated_grn.bill_date,
                                    entry_date_bs=updated_grn.bill_date_bs,
                                    cheque_date=parsed_cheque_date if pay_by_cheque else None,
                                    cheque_cleared=False if pay_by_cheque else True,
                                    recorded_by=request.user,
                                    remarks=(
                                        f"Spot payment on GRN {updated_grn.grn_number} "
                                        f"(Bill: {updated_grn.supplier_bill_no}) via {resolved_mode}{cheque_note}."
                                    )
                                )
                        elif pmt_ledger_qs.exists():
                            # Spot payment reset to 0.00 -> preserve audit row without deleting it
                            for pmt_entry in pmt_ledger_qs:
                                pmt_entry.supplier = updated_grn.supplier
                                pmt_entry.amount = Decimal('0.00')
                                pmt_entry.entry_date = updated_grn.bill_date
                                pmt_entry.entry_date_bs = updated_grn.bill_date_bs
                                pmt_entry.remarks = (
                                    f"[SPOT PAYMENT RESET TO 0.00 ON GRN EDIT] {updated_grn.grn_number} "
                                    f"(Bill: {updated_grn.supplier_bill_no})."
                                )
                                pmt_entry.save(update_fields=[
                                    'supplier', 'amount', 'entry_date', 'entry_date_bs', 'remarks', 'updated_at'
                                ])

                        if updated_grn.supplier:
                            updated_grn.supplier.recalculate_balance_from_ledger(save=True)
                        if old_supplier_id and old_supplier_id != updated_grn.supplier_id:
                            old_sup = Supplier.objects.filter(pk=old_supplier_id).first()
                            if old_sup:
                                old_sup.recalculate_balance_from_ledger(save=True)

                        # 3C. Re-Sync Accounting JournalEntry (Non-Destructive Audit Trail!)
                        from apps.accounting.models import JournalEntry, Account
                        from apps.accounting.services.auto_posting import AutoPostingService

                        financials_changed = (
                            old_supplier_id != updated_grn.supplier_id or
                            old_paid_amount != new_paid_amount or
                            old_net_total != new_net_total or
                            old_vat_amount != (updated_grn.vat_amount or Decimal('0.00')).quantize(Decimal('0.01')) or
                            old_landed_cost != (updated_grn.total_landed_cost or Decimal('0.00')).quantize(Decimal('0.01')) or
                            (pay_by_cheque and new_paid_amount > Decimal('0.00'))
                        )

                        existing_jes = JournalEntry.objects.filter(
                            Q(source_module__in=['PURCHASE', 'PURCHASE_GRN'], source_id=str(updated_grn.id), status='POSTED') |
                            Q(voucher_type='PURCHASE', reference_document=updated_grn.grn_number, status='POSTED')
                        )

                        if financials_changed:
                            # Mark prior POSTED GRN voucher(s) CANCELLED after unwinding their Account.current_balance
                            for orig_je in existing_jes:
                                for j_item in orig_je.items.select_related('account', 'account__group'):
                                    locked_acc = Account.objects.select_for_update().get(pk=j_item.account_id)
                                    is_debit = getattr(locked_acc, 'is_debit_nature', None)
                                    if is_debit is None:
                                        is_debit = (getattr(locked_acc.group, 'nature', 'DEBIT') == 'DEBIT')
                                    cur_b = locked_acc.current_balance or Decimal('0.00')
                                    dr = j_item.debit_amount or Decimal('0.00')
                                    cr = j_item.credit_amount or Decimal('0.00')
                                    if is_debit:
                                        locked_acc.current_balance = cur_b - dr + cr
                                    else:
                                        locked_acc.current_balance = cur_b - cr + dr
                                    locked_acc.save(update_fields=['current_balance', 'updated_at'])

                                orig_je.status = 'CANCELLED'
                                orig_je.narration = f"[SUPERSEDED ON GRN EDIT {timezone.now().strftime('%Y-%m-%d %H:%M')}] {orig_je.narration}"
                                orig_je.save(update_fields=['status', 'narration', 'updated_at'])

                            # Repost accurate balanced voucher with current amounts & payment mode
                            if new_paid_amount > Decimal('0.00'):
                                updated_grn.payment_mode = 'CHEQUE' if pay_by_cheque else 'CASH'
                                updated_grn.cheque_no = cheque_no
                                updated_grn.cheque_date = parsed_cheque_date

                            AutoPostingService.post_grn_receipt(grn=updated_grn, user=request.user)

                        elif date_changed:
                            existing_jes.update(
                                entry_date=updated_grn.bill_date,
                                entry_date_bs=updated_grn.bill_date_bs,
                                fiscal_year=updated_grn.fiscal_year,
                                updated_at=timezone.now()
                            )

                    AuditLog.objects.create(
                        user=request.user,
                        branch=updated_grn.branch,
                        action_type='UPDATE',
                        module='PurchaseGRN',
                        object_repr=updated_grn.grn_number,
                        ip_address=request.META.get('REMOTE_ADDR'),
                        details={
                            'action': 'EDIT_GRN',
                            'bill_no': updated_grn.supplier_bill_no,
                            'bill_date_ad': str(updated_grn.bill_date),
                            'bill_date_bs': updated_grn.bill_date_bs or '',
                            'fiscal_year': updated_grn.fiscal_year or '',
                            'net_amount': str(updated_grn.net_total_amount),
                            'paid_amount': str(updated_grn.paid_amount),
                            'payment_mode': 'CHEQUE' if (pay_by_cheque and (updated_grn.paid_amount or 0) > 0) else 'CASH',
                            'status': updated_grn.status
                        }
                    )

                success_msg = f"GRN {updated_grn.grn_number} updated successfully!"

                # Non-blocking mobile-only IMEI pending notification + AuditLog
                warning_msgs = _check_and_notify_missing_mobile_imeis(request, updated_grn, trigger_action='EDIT')

                if request.headers.get('x-requested-with') == 'XMLHttpRequest' or request.content_type == 'application/json':
                    return JsonResponse({
                        'status': 'success',
                        'message': success_msg,
                        'warnings': warning_msgs,
                        'grn_id': updated_grn.id,
                        'grn_number': updated_grn.grn_number,
                        'redirect_url': reverse('purchases:grn_detail', kwargs={'pk': updated_grn.pk})
                    })

                messages.success(request, success_msg)
                return redirect('purchases:grn_detail', pk=updated_grn.pk)

            except ValidationError as ve:
                err_text = str(ve.message if hasattr(ve, 'message') else ve)
                if request.headers.get('x-requested-with') == 'XMLHttpRequest' or request.content_type == 'application/json':
                    return JsonResponse({'status': 'error', 'message': err_text}, status=400)
                messages.error(request, f"Validation Error: {err_text}")
            except Exception as e:
                logger.error(f"[GRN Edit Error]: {e}", exc_info=True)
                err_text = f"Error updating GRN: {str(e)}"
                if request.headers.get('x-requested-with') == 'XMLHttpRequest' or request.content_type == 'application/json':
                    return JsonResponse({'status': 'error', 'message': err_text}, status=500)
                messages.error(request, err_text)
        else:
            messages.error(request, "Validation errors occurred. Please review the line entries.")

        config = SystemConfiguration.get_solo()
        today = timezone.now().date()
        try:
            bs_y, bs_m, bs_d = NepaliCalendar.ad_to_bs(today)
            today_bs = NepaliCalendar.format_bs(bs_y, bs_m, bs_d, lang='en')
        except Exception:
            today_bs = ''

        context = {
            'form': form,
            'formset': formset,
            'active_branch': grn.branch,
            'branches': Branch.objects.filter(is_active=True).order_by('-is_main_branch', 'name'),
            'suppliers': Supplier.objects.filter(status='ACTIVE').order_by('company_name'),
            'active_fiscal_year': grn.fiscal_year or '2083/84',
            'default_vat_rate': getattr(config, 'default_vat_rate', Decimal('13.00')),
            'today': today,
            'today_bs': today_bs,
            'SYS_CONFIG': config,
            'config': config,
            'grn': grn,
            'is_edit': True,
        }
        return render(request, self.template_name, context)


# ==============================================================================
# DEDICATED PHYSICAL IMEI SCANNER CONTROLLER (AUTO-ENABLES SERIALIZATION ON DEMAND)
# ==============================================================================
class GRNManageIMEIsView(PurchaseModuleAccessMixin, View):
    template_name = 'purchases/grn_manage_imeis.html'

    def get(self, request, pk, *args, **kwargs):
        grn = get_object_or_404(
            GoodsReceivedNote.objects.select_related('supplier', 'branch'),
            pk=pk
        )
        if grn.status == 'CANCELLED':
            messages.error(request, f"Cannot manage IMEIs: Goods Received Note {grn.grn_number} is cancelled.")
            return redirect('purchases:grn_detail', pk=grn.pk)

        grn_items = grn.items.select_related('product', 'product__base_unit').all()

        if not grn_items.exists():
            messages.info(
                request,
                f"Goods Received Note {grn.grn_number} has no line items."
            )
            return redirect('purchases:grn_detail', pk=grn.pk)

        phone_items = []
        initial_data = {}
        total_handsets = 0
        total_linked = 0

        for grn_item in grn_items:
            product = grn_item.product
            base_qty = int(grn_item.base_unit_quantity or grn_item.purchased_quantity or 1)
            total_handsets += base_qty

            existing_instances = list(
                ItemInstance.objects.filter(
                    purchase_reference=grn.grn_number,
                    product=product,
                    branch=grn.branch
                ).order_by('id')
            )

            imeis_list = []
            seen_imei1 = set()

            for inst in existing_instances:
                im1 = inst.imei_1 or ''
                im2 = inst.imei_2 or ''
                if im1:
                    seen_imei1.add(im1)
                imeis_list.append({
                    'imei_1': im1,
                    'imei_2': im2,
                    'is_already_in_db': True,
                    'status': inst.status,
                    'is_sold': (inst.status == 'SOLD'),
                })

            if grn_item.scanned_imei_list:
                tokens = [t.strip() for t in re.split(r'[\n,;]+', grn_item.scanned_imei_list) if t.strip()]
                for token in tokens:
                    parts = token.split('|')
                    im1 = parts[0].strip() if len(parts) > 0 else ''
                    im2 = parts[1].strip() if len(parts) > 1 else ''
                    if im1 and im1 not in seen_imei1:
                        seen_imei1.add(im1)
                        imeis_list.append({
                            'imei_1': im1,
                            'imei_2': im2,
                            'is_already_in_db': False,
                            'status': 'IN_STOCK',
                            'is_sold': False,
                        })

            existing_count = len(imeis_list)
            total_linked += existing_count
            remaining_count = max(0, base_qty - existing_count)

            is_dual_sim = getattr(product, 'sim_configuration', 'DUAL_SIM') in ['DUAL_SIM', 'ESIM_DUAL']

            item_data = {
                'item': grn_item,
                'product': product,
                'base_qty': base_qty,
                'existing_instances': existing_instances,
                'existing_imeis_count': existing_count,
                'remaining_count': remaining_count,
                'is_dual_sim': is_dual_sim,
                'existing_imei_list_text': grn_item.scanned_imei_list or '',
            }
            phone_items.append(item_data)

            initial_data[str(grn_item.id)] = {
                'item_id': grn_item.id,
                'product_id': product.id,
                'product_name': product.name,
                'sku': product.sku,
                'base_qty': base_qty,
                'is_dual_sim': is_dual_sim,
                'batch': grn_item.batch_number or '',
                'imeis': imeis_list,
            }

        total_remaining = max(0, total_handsets - total_linked)

        context = {
            'grn': grn,
            'phone_items': phone_items,
            'initial_data_json': initial_data,
            'total_handsets': total_handsets,
            'total_linked': total_linked,
            'total_remaining': total_remaining,
            'SYS_CONFIG': SystemConfiguration.get_solo(),
            'config': SystemConfiguration.get_solo(),
        }
        return render(request, self.template_name, context)

    def post(self, request, pk, *args, **kwargs):
        grn = get_object_or_404(
            GoodsReceivedNote.objects.select_related('supplier', 'branch'),
            pk=pk
        )
        if grn.status == 'CANCELLED':
            messages.error(request, f"Cannot update IMEIs: Goods Received Note {grn.grn_number} is cancelled.")
            return redirect('purchases:grn_detail', pk=grn.pk)

        payload_json = request.POST.get('imei_payload_json', '').strip()
        if not payload_json:
            if request.content_type == 'application/json':
                try:
                    body_data = json.loads(request.body.decode('utf-8'))
                    payload_json = json.dumps(body_data)
                except Exception:
                    payload_json = ''

        if not payload_json:
            messages.error(request, "No IMEI scan data was received.")
            return redirect('purchases:grn_manage_imeis', pk=grn.pk)

        try:
            items_payload = json.loads(payload_json)
        except Exception as e:
            messages.error(request, f"Invalid IMEI payload format: {e}")
            return redirect('purchases:grn_manage_imeis', pk=grn.pk)

        try:
            with transaction.atomic():
                for item_id_str, item_info in items_payload.items():
                    raw_imeis = item_info.get('imeis', [])
                    if raw_imeis:
                        try:
                            item_id = int(item_id_str)
                            target_item = grn.items.select_related('product').filter(id=item_id).first()
                            if target_item and target_item.product and not target_item.product.requires_imei_tracking:
                                target_item.product.requires_imei_tracking = True
                                target_item.product.save(update_fields=['requires_imei_tracking', 'updated_at'])
                        except (ValueError, TypeError):
                            pass

                total_attached = PurchaseService.attach_imeis_to_received_grn(
                    grn=grn,
                    items_payload=items_payload,
                    user=request.user
                )

            messages.success(
                request,
                f"Successfully linked {total_attached} physical IMEI number(s) to warehouse stock for GRN {grn.grn_number}."
            )
            return redirect('purchases:grn_detail', pk=grn.pk)

        except ValidationError as ve:
            err_msg = str(ve.message if hasattr(ve, 'message') else ve)
            messages.error(request, f"Validation Error: {err_msg}")
            return redirect('purchases:grn_manage_imeis', pk=grn.pk)
        except Exception as err:
            logger.error(f"[GRN Manage IMEIs Error] GRN {grn.grn_number}: {err}", exc_info=True)
            messages.error(request, f"Error saving IMEIs: {err}")
            return redirect('purchases:grn_manage_imeis', pk=grn.pk)


# ==============================================================================
# DEDICATED PURCHASE BILL (GRN) CANCELLATION CONTROLLER (AUDIT COMPLIANT)
# ==============================================================================
@login_required
@require_http_methods(["POST"])
def cancel_grn_view(request, pk):
    grn = get_object_or_404(GoodsReceivedNote, pk=pk)

    is_authorized = (
        request.user.is_superuser or
        getattr(request.user, 'role', '') in ['OWNER', 'MANAGER']
    )
    if not is_authorized:
        err_msg = "Permission Denied: Only store owners and managers can cancel inward purchase bills."
        if request.headers.get('x-requested-with') == 'XMLHttpRequest' or request.content_type == 'application/json':
            return JsonResponse({'status': 'error', 'message': err_msg}, status=403)
        messages.error(request, err_msg)
        return redirect('purchases:grn_detail', pk=grn.pk)

    reason = ""
    if request.content_type == 'application/json':
        try:
            body_data = json.loads(request.body.decode('utf-8'))
            reason = body_data.get('reason') or body_data.get('cancellation_reason', '')
        except Exception:
            reason = ""
    else:
        reason = request.POST.get('cancellation_reason') or request.POST.get('reason', '')

    reason = str(reason or '').strip()

    if not reason or len(reason) < 3:
        err_msg = "A valid, mandatory cancellation reason is required to void this purchase bill (minimum 3 characters)."
        if request.headers.get('x-requested-with') == 'XMLHttpRequest' or request.content_type == 'application/json':
            return JsonResponse({'status': 'error', 'message': err_msg}, status=400)
        messages.error(request, err_msg)
        return redirect('purchases:grn_detail', pk=grn.pk)

    if grn.status == 'CANCELLED':
        err_msg = f"Purchase GRN {grn.grn_number} is already cancelled."
        if request.headers.get('x-requested-with') == 'XMLHttpRequest' or request.content_type == 'application/json':
            return JsonResponse({'status': 'error', 'message': err_msg}, status=400)
        messages.warning(request, err_msg)
        return redirect('purchases:grn_detail', pk=grn.pk)

    try:
        with transaction.atomic():
            grn = GoodsReceivedNote.objects.select_for_update().get(pk=pk)

            instances = ItemInstance.objects.select_for_update().filter(
                purchase_reference=grn.grn_number
            )
            sold_handsets = instances.filter(status='SOLD')
            if sold_handsets.exists():
                sold_imeis = list(sold_handsets.values_list('imei_1', flat=True)[:5])
                raise ValidationError(
                    f"Cannot cancel GRN {grn.grn_number}: {sold_handsets.count()} handset(s) from this inward bill "
                    f"have already been sold to customers (IMEI: {', '.join(sold_imeis)}). "
                    f"Please process a customer sales return first before voiding the inward consignment."
                )

            for item in grn.items.select_related('product', 'product__base_unit').all():
                base_qty = item.base_unit_quantity if item.base_unit_quantity > Decimal('0.000') else item.purchased_quantity

                InventoryService.adjust_stock(
                    product=item.product,
                    branch=grn.branch,
                    quantity_delta=-base_qty,
                    movement_type='ADJUSTMENT_SUB',
                    reference_doc=f"VOID-{grn.grn_number}",
                    remarks=f"Purchase Voided / Cancelled: {grn.grn_number} (Bill: {grn.supplier_bill_no}). Reason: {reason}",
                    user=request.user,
                    allow_negative=True
                )

                ProductBatch.objects.filter(
                    grn_reference=grn.grn_number,
                    product=item.product,
                    branch=grn.branch
                ).update(
                    quantity_remaining=Decimal('0.000'),
                    is_depleted=True,
                    updated_at=timezone.now()
                )

            instances.filter(status='IN_STOCK').update(
                status='ARCHIVED',
                mdms_remarks=f"Consignment voided with GRN {grn.grn_number}: {reason}",
                updated_at=timezone.now()
            )

            supplier = Supplier.objects.select_for_update().get(pk=grn.supplier_id)
            prev_bal = supplier.current_balance or Decimal('0.00')

            due = grn.due_amount or Decimal('0.00')
            paid = grn.paid_amount or Decimal('0.00')

            if due > Decimal('0.00') and paid == Decimal('0.00'):
                new_bal = prev_bal - due
                supplier.current_balance = new_bal
                supplier.save(update_fields=['current_balance', 'updated_at'])

                SupplierUdhaariLedger.objects.create(
                    supplier=supplier,
                    branch=grn.branch,
                    transaction_type='PURCHASE_RETURN',
                    amount=due,
                    previous_balance=prev_bal,
                    resulting_balance=new_bal,
                    payment_mode='OTHER',
                    reference_number=f"VOID-{grn.grn_number}",
                    recorded_by=request.user,
                    remarks=f"Cancellation of unpaid bill {grn.grn_number} (Ref: {grn.supplier_bill_no}). Unpaid debt reversed: Rs. {due:,.2f}. Reason: {reason}"
                )

            elif due > Decimal('0.00') and paid > Decimal('0.00'):
                total_reversal = due + paid
                new_bal = prev_bal - total_reversal
                supplier.current_balance = new_bal
                supplier.save(update_fields=['current_balance', 'updated_at'])

                SupplierUdhaariLedger.objects.create(
                    supplier=supplier,
                    branch=grn.branch,
                    transaction_type='PURCHASE_RETURN',
                    amount=total_reversal,
                    previous_balance=prev_bal,
                    resulting_balance=new_bal,
                    payment_mode='OTHER',
                    reference_number=f"VOID-{grn.grn_number}",
                    recorded_by=request.user,
                    remarks=(
                        f"Cancellation of partially paid bill {grn.grn_number} (Ref: {grn.supplier_bill_no}). "
                        f"Unpaid debt reversed: Rs. {due:,.2f}. Cash paid on delivery (Rs. {paid:,.2f}) recorded as advance due from supplier. Reason: {reason}"
                    )
                )

            else:
                new_bal = prev_bal - paid
                supplier.current_balance = new_bal
                supplier.save(update_fields=['current_balance', 'updated_at'])

                SupplierUdhaariLedger.objects.create(
                    supplier=supplier,
                    branch=grn.branch,
                    transaction_type='PURCHASE_RETURN',
                    amount=paid,
                    previous_balance=prev_bal,
                    resulting_balance=new_bal,
                    payment_mode='OTHER',
                    reference_number=f"VOID-{grn.grn_number}",
                    recorded_by=request.user,
                    remarks=(
                        f"Cancellation of fully paid bill {grn.grn_number} (Ref: {grn.supplier_bill_no}). "
                        f"No credit debt existed. Cash paid on delivery (Rs. {paid:,.2f}) recorded as advance due from supplier / pending refund. Reason: {reason}"
                    )
                )

            try:
                from apps.accounting.models import JournalEntry
                from apps.accounting.services.auto_posting import JournalEngine

                orig_entry = JournalEntry.objects.filter(
                    voucher_type='PURCHASE',
                    reference_document=grn.grn_number,
                    status='POSTED'
                ).first()

                if orig_entry:
                    cross_ref_tag = f"[REVERSED by REV-{grn.grn_number} on {timezone.now().strftime('%Y-%m-%d')}]"
                    if cross_ref_tag not in (orig_entry.narration or ""):
                        orig_entry.narration = f"{orig_entry.narration or ''} {cross_ref_tag}".strip()
                        orig_entry.save(update_fields=['narration', 'updated_at'])

                    reversing_lines = []
                    for itm in orig_entry.items.select_related('account'):
                        reversing_lines.append({
                            'account': itm.account,
                            'debit': itm.credit_amount,
                            'credit': itm.debit_amount,
                            'supplier': itm.supplier,
                            'narration': f"Cancellation reversal of {orig_entry.voucher_number} for {grn.grn_number}"
                        })

                    if reversing_lines:
                        JournalEngine.create_balanced_entry(
                            voucher_type='JOURNAL',
                            date_ad=timezone.now().date(),
                            branch=grn.branch,
                            lines=reversing_lines,
                            narration=f"Full Reversal of Cancelled Purchase GRN {grn.grn_number}. Reason: {reason}",
                            reference_doc=f"REV-{grn.grn_number}",
                            source_module='PURCHASE',
                            source_id=f"REV-{grn.grn_number}",
                            user=request.user,
                            auto_post=True
                        )
            except Exception as gl_err:
                logger.warning(f"[GRN Cancellation GL Reversal]: {gl_err}")

            grn.status = 'CANCELLED'
            if hasattr(grn, 'cancellation_reason'):
                grn.cancellation_reason = reason
                grn.save(update_fields=['status', 'cancellation_reason', 'updated_at'])
            elif hasattr(grn, 'remarks'):
                grn.remarks = f"CANCELLED: {reason}"
                grn.save(update_fields=['status', 'remarks', 'updated_at'])
            else:
                grn.save(update_fields=['status', 'updated_at'])

            AuditLog.objects.create(
                user=request.user,
                branch=grn.branch,
                action_type='BILL_CANCEL',
                module='Purchases',
                object_repr=grn.grn_number,
                ip_address=request.META.get('REMOTE_ADDR'),
                details={
                    'supplier': supplier.company_name,
                    'supplier_bill_no': grn.supplier_bill_no,
                    'reason': reason,
                    'net_amount': str(grn.net_total_amount),
                    'due_amount_reversed': str(due),
                    'paid_amount_reversed': str(paid),
                    'new_supplier_balance': str(new_bal),
                    'items_count': grn.items.count()
                }
            )

        success_msg = f"Purchase Bill {grn.grn_number} (Supplier Ref: {grn.supplier_bill_no}) was successfully voided and stock was reversed."
        if request.headers.get('x-requested-with') == 'XMLHttpRequest' or request.content_type == 'application/json':
            return JsonResponse({'status': 'success', 'message': success_msg, 'grn_number': grn.grn_number})

        messages.success(request, success_msg)
        return redirect('purchases:grn_detail', pk=grn.pk)

    except ValidationError as ve:
        err_text = str(ve.message if hasattr(ve, 'message') else ve)
        if request.headers.get('x-requested-with') == 'XMLHttpRequest' or request.content_type == 'application/json':
            return JsonResponse({'status': 'error', 'message': err_text}, status=400)
        messages.error(request, err_text)
        return redirect('purchases:grn_detail', pk=grn.pk)
    except Exception as err:
        err_msg = f"Error voiding purchase bill {grn.grn_number}: {str(err)}"
        if request.headers.get('x-requested-with') == 'XMLHttpRequest' or request.content_type == 'application/json':
            return JsonResponse({'status': 'error', 'message': err_msg}, status=500)
        messages.error(request, err_msg)
        return redirect('purchases:grn_detail', pk=grn.pk)


class GRNCancelView(PurchaseModuleAccessMixin, View):
    def post(self, request, pk, *args, **kwargs):
        return cancel_grn_view(request, pk)


# ==============================================================================
# COMMERCIAL PURCHASE RETURN & DEBIT NOTE VIEWS
# ==============================================================================
class PurchaseReturnListView(PurchaseModuleAccessMixin, ListView):
    model = PurchaseReturn
    template_name = 'purchases/purchase_return_list.html'
    context_object_name = 'returns'
    paginate_by = 25

    def get_queryset(self):
        qs = PurchaseReturn.objects.select_related('supplier', 'branch', 'processed_by', 'original_grn').prefetch_related('items__product')
        active_branch = getattr(self.request, 'active_branch', None)
        if active_branch and not self.request.user.is_superuser:
            qs = qs.filter(branch=active_branch)

        query = self.request.GET.get('q', '').strip()
        supplier_id = self.request.GET.get('supplier', '').strip()
        status_filter = self.request.GET.get('status', '').strip()
        refund_mode = self.request.GET.get('refund_mode', '').strip()
        start_date = self.request.GET.get('start_date', '').strip()
        end_date = self.request.GET.get('end_date', '').strip()

        if query:
            tokens = [t.strip() for t in query.split() if t.strip()]
            for token in tokens:
                qs = qs.filter(
                    Q(return_number__icontains=token) |
                    Q(original_bill_reference__icontains=token) |
                    Q(supplier__company_name__icontains=token) |
                    Q(remarks__icontains=token) |
                    Q(items__returned_imei_list__icontains=token)
                )

        if supplier_id:
            qs = qs.filter(supplier_id=supplier_id)

        if status_filter:
            qs = qs.filter(status=status_filter)

        if refund_mode:
            qs = qs.filter(refund_mode=refund_mode)

        if start_date:
            qs = qs.filter(return_date__gte=start_date)

        if end_date:
            qs = qs.filter(return_date__lte=end_date)

        return qs.distinct().order_by('-return_date', '-created_at')

    def render_to_response(self, context, **response_kwargs):
        if self.request.GET.get('export') == 'csv':
            return self.export_csv(self.get_queryset())
        return super().render_to_response(context, **response_kwargs)

    def export_csv(self, queryset):
        response = HttpResponse(content_type='text/csv; charset=utf-8')
        response['Content-Disposition'] = 'attachment; filename="Purchase_Returns_Debit_Notes.csv"'
        writer = csv.writer(response)
        writer.writerow([
            'Debit Note No', 'Return Date (AD)', 'Return Date (BS)', 'Supplier Code',
            'Supplier Name', 'Original Bill / GRN Ref', 'Items Count', 'Refund Mode',
            'Gross Total (NPR)', 'Tax (NPR)', 'Net Refund Amount (NPR)', 'Status',
            'Processed By', 'Remarks'
        ])
        for r in queryset:
            writer.writerow(sanitize_csv_row([
                r.return_number,
                r.return_date,
                r.return_date_bs or '',
                r.supplier.code,
                r.supplier.company_name,
                r.original_bill_reference or (r.original_grn.grn_number if r.original_grn else ''),
                r.items.count(),
                r.get_refund_mode_display(),
                f"{r.total_return_amount:.2f}",
                f"{r.tax_amount:.2f}",
                f"{r.net_refund_amount:.2f}",
                r.get_status_display(),
                r.processed_by.username if r.processed_by else 'System',
                r.remarks or ''
            ]))
        return response

    def get_context_data(self, **kwargs):
        context = super().get_context_data(**kwargs)
        base_qs = self.get_queryset()

        total_returns_count = base_qs.count()
        total_refund_amount = base_qs.aggregate(s=Sum('net_refund_amount'))['s'] or Decimal('0.00')
        total_deducted_balance = base_qs.filter(refund_mode='DEDUCT_FROM_BALANCE').aggregate(s=Sum('net_refund_amount'))['s'] or Decimal('0.00')
        total_cash_refunded = base_qs.filter(refund_mode='CASH_REFUND').aggregate(s=Sum('net_refund_amount'))['s'] or Decimal('0.00')

        context.update({
            'total_returns_count': total_returns_count,
            'total_refund_amount': total_refund_amount,
            'total_deducted_balance': total_deducted_balance,
            'total_cash_refunded': total_cash_refunded,
            'suppliers': Supplier.objects.filter(status='ACTIVE').order_by('company_name'),
            'filters': self.request.GET,
        })
        return context


class PurchaseReturnCreateView(PurchaseModuleAccessMixin, View):
    template_name = 'purchases/purchase_return_form.html'

    def get(self, request, *args, **kwargs):
        branch = getattr(request, 'active_branch', None) or Branch.get_default_main_branch()
        form = PurchaseReturnForm(branch=branch)
        formset = PurchaseReturnItemFormSet()

        grn_id = request.GET.get('grn_id')
        supplier_id = request.GET.get('supplier_id')

        if grn_id:
            grn = GoodsReceivedNote.objects.filter(id=grn_id, branch=branch, status='RECEIVED').first()
            if grn:
                form = PurchaseReturnForm(branch=branch, initial={
                    'supplier': grn.supplier,
                    'original_grn': grn,
                    'original_bill_reference': grn.supplier_bill_no,
                    'refund_mode': 'DEDUCT_FROM_BALANCE',
                })
        elif supplier_id:
            sup = Supplier.objects.filter(id=supplier_id, status='ACTIVE').first()
            if sup:
                form = PurchaseReturnForm(branch=branch, initial={'supplier': sup})

        products = Product.objects.filter(is_active=True).select_related('base_unit').order_by('name')

        return render(request, self.template_name, {
            'form': form,
            'formset': formset,
            'branch': branch,
            'products': products
        })

    def post(self, request, *args, **kwargs):
        branch = getattr(request, 'active_branch', None) or Branch.get_default_main_branch()
        form = PurchaseReturnForm(request.POST, branch=branch)
        formset = PurchaseReturnItemFormSet(request.POST)

        if form.is_valid() and formset.is_valid():
            try:
                with transaction.atomic():
                    purchase_return = form.save(commit=False)
                    purchase_return.branch = branch
                    purchase_return.return_number = PurchaseReturnService.generate_return_number(branch)
                    purchase_return.processed_by = request.user
                    purchase_return.status = 'DRAFT'
                    purchase_return.save()

                    items = formset.save(commit=False)
                    valid_items_count = 0
                    running_gross = Decimal('0.00')
                    running_tax = Decimal('0.00')

                    for item in items:
                        if item.product and item.returned_quantity > Decimal('0.000'):
                            item.purchase_return = purchase_return
                            factor = item.conversion_factor if (item.conversion_factor and item.conversion_factor > Decimal('0.000')) else Decimal('1.000')
                            item.base_unit_quantity = (item.returned_quantity * factor).quantize(Decimal('0.001'), rounding=ROUND_HALF_UP)

                            rate = item.purchase_rate or Decimal('0.00')
                            gross = (item.returned_quantity * rate).quantize(Decimal('0.01'), rounding=ROUND_HALF_UP)
                            tax_rate = item.tax_rate or Decimal('0.00')
                            tax = (gross * (tax_rate / Decimal('100.00'))).quantize(Decimal('0.01'), rounding=ROUND_HALF_UP) if tax_rate > Decimal('0.00') else Decimal('0.00')

                            item.tax_amount = tax
                            item.line_total = gross + tax
                            item.save()

                            running_gross += gross
                            running_tax += tax
                            valid_items_count += 1

                    for del_item in formset.deleted_objects:
                        del_item.delete()

                    if valid_items_count == 0:
                        raise ValidationError("Please add at least one product line item to the return voucher.")

                    purchase_return.total_return_amount = running_gross
                    purchase_return.tax_amount = running_tax
                    purchase_return.net_refund_amount = running_gross + running_tax
                    purchase_return.save(update_fields=['total_return_amount', 'tax_amount', 'net_refund_amount'])

                    PurchaseReturnService.process_purchase_return(purchase_return, user=request.user)

                    purchase_return.supplier.recalculate_balance_from_ledger(save=True)

                messages.success(
                    request,
                    f"Purchase Return / Debit Note '{purchase_return.return_number}' processed successfully! "
                    f"Total refund value: Rs. {purchase_return.net_refund_amount:,.2f} ({purchase_return.get_refund_mode_display()})."
                )
                return redirect('purchases:purchase_return_detail', pk=purchase_return.pk)

            except ValidationError as ve:
                messages.error(request, str(ve.message if hasattr(ve, 'message') else ve))
            except Exception as e:
                messages.error(request, f"Error processing purchase return: {str(e)}")
        else:
            messages.error(request, "Validation errors occurred. Please verify product selections, quantities, and scanned IMEIs.")

        products = Product.objects.filter(is_active=True).select_related('base_unit').order_by('name')
        return render(request, self.template_name, {
            'form': form,
            'formset': formset,
            'branch': branch,
            'products': products
        })


class PurchaseReturnDetailView(PurchaseModuleAccessMixin, DetailView):
    model = PurchaseReturn
    template_name = 'purchases/purchase_return_detail.html'
    context_object_name = 'purchase_return'

    def get_context_data(self, **kwargs):
        context = super().get_context_data(**kwargs)
        pret = self.object
        items = list(pret.items.select_related('product', 'product__base_unit', 'unit_conversion', 'item_instance').all())
        context['items'] = items
        config = SystemConfiguration.get_solo()
        context['config'] = config
        context['SYS_CONFIG'] = config

        from apps.accounting.models import JournalEntry
        from apps.taxation.services.vat_ledger_service import VATLedgerService

        vat_drilldown = None
        try:
            vat_drilldown = VATLedgerService.get_purchase_return_vat_drilldown(pret.id)
        except Exception as e:
            logger.warning(f"[PurchaseReturnDetailView] VAT drilldown resolution error for PR #{pret.id}: {e}")

        je_obj = None
        je_obj = JournalEntry.objects.filter(
            source_module='PURCHASE_RETURN',
            source_id=str(pret.id),
            status='POSTED'
        ).prefetch_related('items__account', 'items__supplier').first()

        if not je_obj:
            je_obj = JournalEntry.objects.filter(
                reference_document__iexact=pret.return_number,
                voucher_type='DEBIT_NOTE',
                status='POSTED'
            ).prefetch_related('items__account', 'items__supplier').first()

        if not je_obj:
            je_obj = JournalEntry.objects.filter(
                reference_document__iexact=pret.return_number,
                status='POSTED'
            ).prefetch_related('items__account', 'items__supplier').first()

        if not je_obj:
            je_obj = JournalEntry.objects.filter(
                voucher_number__iexact=pret.return_number,
                status='POSTED'
            ).prefetch_related('items__account', 'items__supplier').first()

        journal_items_list = []
        gl_account_1410_detail = None
        if je_obj:
            for itm in je_obj.items.select_related('account', 'supplier').all():
                is_1410 = bool(
                    itm.account.code == '1410' or
                    itm.account.code.startswith('1410-') or
                    itm.account.system_tag == 'INPUT_VAT'
                )
                item_dict = {
                    'id': itm.id,
                    'account_code': itm.account.code,
                    'account_name': itm.account.name,
                    'debit_amount': itm.debit_amount,
                    'credit_amount': itm.credit_amount,
                    'line_narration': itm.line_narration or '',
                    'is_input_vat_1410': is_1410,
                }
                journal_items_list.append(item_dict)

                if is_1410 and not gl_account_1410_detail:
                    gl_account_1410_detail = item_dict

        if vat_drilldown and vat_drilldown.get('status') == 'SUCCESS':
            context['vat_drilldown'] = vat_drilldown
            context['gl_entry'] = vat_drilldown.get('gl_entry')
            context['gl_journal_entry'] = vat_drilldown.get('gl_journal_entry') or je_obj
            context['journal_items'] = vat_drilldown.get('journal_items') or journal_items_list
            context['gl_account_1410'] = vat_drilldown.get('gl_account_1410') or gl_account_1410_detail
            context['input_vat_1410'] = vat_drilldown.get('input_vat_1410') or gl_account_1410_detail
            context['debit_note'] = vat_drilldown.get('debit_note')
            context['audit_chain'] = vat_drilldown.get('audit_chain')
        else:
            context['vat_drilldown'] = None
            context['gl_journal_entry'] = je_obj
            context['gl_entry'] = {
                'id': je_obj.id,
                'voucher_number': je_obj.voucher_number,
                'voucher_type': je_obj.voucher_type,
                'voucher_type_display': je_obj.get_voucher_type_display(),
                'entry_date': je_obj.entry_date,
                'entry_date_bs': je_obj.entry_date_bs or '',
                'fiscal_year': je_obj.fiscal_year or '',
                'total_debit': je_obj.total_debit,
                'total_credit': je_obj.total_credit,
                'narration': je_obj.narration or '',
            } if je_obj else None
            context['journal_items'] = journal_items_list
            context['gl_account_1410'] = gl_account_1410_detail
            context['input_vat_1410'] = gl_account_1410_detail
            context['debit_note'] = {
                'voucher_number': je_obj.voucher_number,
                'id': je_obj.id,
                'total_amount': je_obj.total_debit,
            } if je_obj else None
            context['audit_chain'] = {
                'purchase_return_number': pret.return_number,
                'debit_note_number': je_obj.voucher_number if je_obj else pret.return_number,
                'gl_journal_voucher': je_obj.voucher_number if je_obj else 'N/A',
                'gl_journal_id': je_obj.id if je_obj else None,
                'journal_items_count': len(journal_items_list),
                'input_vat_account': gl_account_1410_detail['account_code'] if gl_account_1410_detail else '1410',
                'input_vat_reversal_amount': gl_account_1410_detail['credit_amount'] if gl_account_1410_detail else pret.tax_amount,
                'original_grn_number': pret.original_grn.grn_number if pret.original_grn else (pret.original_bill_reference or 'N/A'),
                'is_gl_linked': bool(je_obj is not None),
                'is_vat_1410_linked': bool(gl_account_1410_detail is not None),
            }

        context['tax_summary'] = {
            'total_return_amount': pret.total_return_amount or Decimal('0.00'),
            'taxable_amount': pret.total_return_amount or Decimal('0.00'),
            'vat_amount': pret.tax_amount or Decimal('0.00'),
            'net_refund_amount': pret.net_refund_amount or Decimal('0.00'),
            'has_vat': (pret.tax_amount or Decimal('0.00')) > Decimal('0.00'),
            'original_bill_reference': pret.original_bill_reference or (pret.original_grn.supplier_bill_no if pret.original_grn else ''),
            'original_grn': pret.original_grn,
        }

        source = (self.request.GET.get('source') or self.request.GET.get('from') or '').lower()
        context['is_from_vat_drilldown'] = bool(source in ['vat', 'taxation', 'report', 'audit'] or 'drilldown' in self.request.GET)

        return context