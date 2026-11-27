// ============================================================================
// 0. GLOBAL SECURITY, FORMATTING & UTILITIES
// ============================================================================
function escapeHtml(str) {
    if (str === null || str === undefined) return '';
    return String(str)
        .replace(/&/g, '&amp;')
        .replace(/</g, '&lt;')
        .replace(/>/g, '&gt;')
        .replace(/"/g, '&quot;')
        .replace(/'/g, '&#039;');
}

function escapeRegex(text) {
    if (!text) return '';
    return String(text).replace(/[-[\]{}()*+?.,\\^$|#\s]/g, '\\$&');
}

function highlightMatch(fullText, query) {
    if (!query || !fullText) return escapeHtml(fullText);
    const escaped = escapeHtml(fullText);
    const regex = new RegExp(`(${escapeRegex(query)})`, 'gi');
    return escaped.replace(regex, '<span class="fw-extrabold text-decoration-underline" style="color: #0d9488;">$1</span>');
}

function formatCurrencyNPR(num) {
    const val = Number(num) || 0;
    return 'Rs. ' + val.toLocaleString('en-IN', {
        minimumFractionDigits: 2,
        maximumFractionDigits: 2
    });
}

function formatNumberPlain(num) {
    const val = Number(num) || 0;
    return val.toLocaleString('en-IN', {
        minimumFractionDigits: 2,
        maximumFractionDigits: 2
    });
}

function getCsrfToken() {
    const tokenEl = document.querySelector('[name=csrfmiddlewaretoken]');
    if (tokenEl && tokenEl.value) return tokenEl.value;

    const cookieMatch = document.cookie.match(/csrftoken=([^;]+)/);
    return cookieMatch ? decodeURIComponent(cookieMatch[1]) : '';
}

function generateUUID() {
    return 'xxxxxxxx-xxxx-4xxx-yxxx-xxxxxxxxxxxx'.replace(/[xy]/g, function (c) {
        const r = Math.random() * 16 | 0;
        const v = c === 'x' ? r : (r & 0x3 | 0x8);
        return v.toString(16);
    });
}

// ============================================================================
// 1. WEB AUDIO FEEDBACK SYNTHESIZER
// ============================================================================
class POSAudioSynthesizer {
    static play(type = 'success') {
        try {
            const AudioContext = window.AudioContext || window.webkitAudioContext;
            if (!AudioContext) return;
            const ctx = new AudioContext();
            const osc = ctx.createOscillator();
            const gain = ctx.createGain();

            osc.type = 'sine';
            if (type === 'success') {
                osc.frequency.setValueAtTime(1800, ctx.currentTime);
            } else if (type === 'second') {
                osc.frequency.setValueAtTime(2400, ctx.currentTime);
            } else {
                osc.frequency.setValueAtTime(420, ctx.currentTime);
            }

            gain.gain.setValueAtTime(0.12, ctx.currentTime);
            gain.gain.exponentialRampToValueAtTime(0.001, ctx.currentTime + 0.09);
            osc.connect(gain);
            gain.connect(ctx.destination);
            osc.start();
            osc.stop(ctx.currentTime + 0.09);
        } catch (e) {
            // Audio policy handled gracefully
        }
    }
}

// ============================================================================
// 2. CUSTOMER MANAGEMENT (AUTOCOMPLETE, BALANCE PILL & QUICK-ADD)
// ============================================================================
class POSCustomerManager {
    constructor(engine) {
        this.engine = engine;
        this.searchApiUrl = '/customers/api/search/';

        this.customerInput = document.getElementById('posCustomerInput') || document.getElementById('cust-name');
        this.customerIdInput = document.getElementById('posCustomerId');
        this.customerPanInput = document.getElementById('posCustomerPanInput') || document.getElementById('cust-pan');
        this.customerMobileInput = document.getElementById('posCustomerMobileInput') || document.getElementById('cust-mobile');
        this.dropdownEl = document.getElementById('customerSearchDropdown');

        this.duePill = document.getElementById('customerDuePill');
        this.dueLabel = document.getElementById('customerDueLabel');
        this.dueVal = document.getElementById('customerDueVal');

        this.clearNameBtn = document.getElementById('clearCustomerNameBtn');
        this.clearPanBtn = document.getElementById('clearCustomerPanBtn');
        this.clearMobileBtn = document.getElementById('clearCustomerMobileBtn');
        this.quickWalkInBtn = document.getElementById('quickWalkInCustomerBtn');

        this.selectedCustomer = null;
        this.debounceTimer = null;
        this.currentResults = [];
        this.activeIndex = -1;

        this.initEvents();
        this.initQuickAddCustomerModal();
    }

    initEvents() {
        if (this.clearNameBtn && this.customerInput) {
            this.clearNameBtn.addEventListener('click', () => {
                this.customerInput.value = '';
                if (this.customerIdInput) this.customerIdInput.value = '';
                this.customerInput.focus();
                this.clearCustomer(false);
            });
        }

        if (this.clearPanBtn && this.customerPanInput) {
            this.clearPanBtn.addEventListener('click', () => {
                this.customerPanInput.value = '';
                this.engine.cart.customerPan = '';
            });
        }

        if (this.clearMobileBtn && this.customerMobileInput) {
            this.clearMobileBtn.addEventListener('click', () => {
                this.customerMobileInput.value = '';
                this.engine.cart.customerPhone = '';
            });
        }

        if (this.quickWalkInBtn) {
            this.quickWalkInBtn.addEventListener('click', () => {
                this.setWalkInCustomer();
            });
        }

        if (this.customerPanInput) {
            this.customerPanInput.addEventListener('input', (e) => {
                this.engine.cart.customerPan = e.target.value.trim();
            });
        }

        if (this.customerMobileInput) {
            this.customerMobileInput.addEventListener('input', (e) => {
                this.engine.cart.customerPhone = e.target.value.trim();
            });
        }

        if (this.customerInput) {
            this.customerInput.addEventListener('focus', () => {
                const val = this.customerInput.value.trim();
                this.fetchAndRenderCustomers(val);
            });

            this.customerInput.addEventListener('click', () => {
                if (this.dropdownEl && this.dropdownEl.classList.contains('d-none')) {
                    const val = this.customerInput.value.trim();
                    this.fetchAndRenderCustomers(val);
                }
            });

            this.customerInput.addEventListener('input', (e) => {
                const query = e.target.value.trim();
                if (this.customerIdInput) this.customerIdInput.value = '';
                if (this.selectedCustomer && this.selectedCustomer.name !== e.target.value) {
                    this.selectedCustomer = null;
                    this.updateDuePill(null);
                }

                clearTimeout(this.debounceTimer);
                this.debounceTimer = setTimeout(() => {
                    this.fetchAndRenderCustomers(query);
                }, 150);
            });

            this.customerInput.addEventListener('keydown', (e) => {
                if (!this.dropdownEl || this.dropdownEl.classList.contains('d-none')) return;

                const items = this.dropdownEl.querySelectorAll('.pos-suggestion-item');
                if (!items.length) return;

                if (e.key === 'ArrowDown') {
                    e.preventDefault();
                    this.activeIndex = (this.activeIndex + 1) % items.length;
                    this.updateActiveItem(items);
                } else if (e.key === 'ArrowUp') {
                    e.preventDefault();
                    this.activeIndex = (this.activeIndex - 1 + items.length) % items.length;
                    this.updateActiveItem(items);
                } else if (e.key === 'Enter') {
                    if (this.activeIndex >= 0 && this.currentResults[this.activeIndex]) {
                        e.preventDefault();
                        this.selectCustomer(this.currentResults[this.activeIndex]);
                    }
                } else if (e.key === 'Escape') {
                    this.closeDropdown();
                }
            });
        }

        document.addEventListener('click', (e) => {
            if (this.dropdownEl && !this.dropdownEl.contains(e.target) && e.target !== this.customerInput) {
                this.closeDropdown();
            }
        });
    }

    initQuickAddCustomerModal() {
        const modalEl = document.getElementById('addCustomerModal');
        const formEl = document.getElementById('quickCustomerAddForm');
        const errAlert = document.getElementById('quickCustomerErrorAlert');
        const submitBtn = document.getElementById('quickCustSubmitBtn');

        if (!modalEl || !formEl || formEl.dataset.listenerAttached) return;
        formEl.dataset.listenerAttached = 'true';

        modalEl.addEventListener('shown.bs.modal', () => {
            if (errAlert) {
                errAlert.classList.add('d-none');
                errAlert.textContent = '';
            }
            const nameInp = document.getElementById('quickCustName');
            if (nameInp) nameInp.focus();
        });

        formEl.addEventListener('submit', async (e) => {
            e.preventDefault();
            if (errAlert) {
                errAlert.classList.add('d-none');
                errAlert.textContent = '';
            }

            if (submitBtn) {
                submitBtn.disabled = true;
                submitBtn.innerHTML = '<span class="spinner-border spinner-border-sm me-1"></span> Saving...';
            }

            try {
                const formData = new FormData(formEl);
                const actionUrl = formEl.getAttribute('action') || '/customers/api/quick-create/';
                const resp = await fetch(actionUrl, {
                    method: 'POST',
                    body: formData,
                    headers: {
                        'X-Requested-With': 'XMLHttpRequest',
                        'X-CSRFToken': getCsrfToken()
                    }
                });

                const data = await resp.json();

                if (resp.ok && data.status === 'success' && data.customer) {
                    this.selectCustomer(data.customer);
                    const modalInst = typeof bootstrap !== 'undefined' ? bootstrap.Modal.getInstance(modalEl) : null;
                    if (modalInst) modalInst.hide();
                    formEl.reset();
                    this.engine.showNotification(data.message || `Customer '${data.customer.name}' added.`, 'success');
                } else {
                    const errMsg = data.message || data.error || 'Could not create customer. Please verify Name and Mobile.';
                    if (errAlert) {
                        errAlert.textContent = errMsg;
                        errAlert.classList.remove('d-none');
                    } else {
                        alert(errMsg);
                    }
                }
            } catch (err) {
                console.error('[POSCustomerManager] Quick-create error:', err);
                if (errAlert) {
                    errAlert.textContent = 'Network error while creating customer.';
                    errAlert.classList.remove('d-none');
                }
            } finally {
                if (submitBtn) {
                    submitBtn.disabled = false;
                    submitBtn.innerHTML = '<i class="fas fa-check-circle me-1"></i> Save &amp; Select Customer';
                }
            }
        });
    }

    updateDuePill(customer) {
        if (!this.duePill) return;
        if (!customer || !customer.id) {
            this.duePill.classList.add('d-none');
            return;
        }
        const due = parseFloat(customer.credit_balance || 0);
        this.duePill.classList.remove('d-none');
        if (due > 0) {
            this.duePill.style.background = '#fef2f2';
            this.duePill.style.border = '1px solid #fecaca';
            this.duePill.style.color = '#b91c1c';
            if (this.dueLabel) this.dueLabel.textContent = 'Existing Udhaari:';
            if (this.dueVal) this.dueVal.textContent = formatCurrencyNPR(due);
        } else {
            this.duePill.style.background = '#f0fdfa';
            this.duePill.style.border = '1px solid #99f6e4';
            this.duePill.style.color = '#0f766e';
            if (this.dueLabel) this.dueLabel.textContent = 'Account Balance:';
            if (this.dueVal) this.dueVal.textContent = 'Clear (Rs. 0.00)';
        }
    }

    async fetchAndRenderCustomers(query = '') {
        if (!this.dropdownEl) return;

        try {
            this.dropdownEl.innerHTML = '<div class="p-3 text-center text-muted fs-xs"><i class="fas fa-spinner fa-spin me-1" style="color: #0d9488;"></i> Loading customers...</div>';
            this.dropdownEl.classList.remove('d-none');

            const url = query ? `${this.searchApiUrl}?q=${encodeURIComponent(query)}&limit=15` : `${this.searchApiUrl}?limit=15`;
            const resp = await fetch(url);
            if (!resp.ok) throw new Error('Search failed');

            const data = await resp.json();
            this.currentResults = data.results || (Array.isArray(data) ? data : []);
            this.activeIndex = -1;

            if (this.currentResults.length === 0) {
                this.dropdownEl.innerHTML = `
                    <div class="p-3 text-center text-muted fs-xs">
                        <i class="fas fa-user-slash text-secondary opacity-50 d-block mb-1"></i>
                        No customer found matching "<strong>${escapeHtml(query)}</strong>"
                    </div>`;
                return;
            }

            let html = '';
            this.currentResults.forEach((c, idx) => {
                const extra = c.extra_data || {};
                const name = c.name || extra.name || c.title || 'Customer';
                const phone = c.phone || extra.phone_number || extra.phone || '';
                const pan = c.pan || extra.pan_number || extra.pan || '';
                const dueBalance = parseFloat(c.credit_balance || extra.credit_balance || 0);

                let badgeHtml = '';
                if (dueBalance > 0) {
                    badgeHtml = `<span class="badge bg-danger bg-opacity-10 text-danger border border-danger border-opacity-25 pos-suggestion-badge">Due: Rs. ${dueBalance.toLocaleString('en-IN', { minimumFractionDigits: 2 })}</span>`;
                } else if (pan) {
                    badgeHtml = `<span class="badge bg-primary bg-opacity-10 text-primary border border-primary border-opacity-25 pos-suggestion-badge">PAN: ${escapeHtml(pan)}</span>`;
                } else {
                    badgeHtml = `<span class="badge bg-success bg-opacity-10 text-success border border-success border-opacity-25 pos-suggestion-badge">Clear</span>`;
                }

                html += `
                    <div class="pos-suggestion-item" data-index="${idx}">
                        <div>
                            <div class="pos-suggestion-title">${highlightMatch(name, query)}</div>
                            <div class="pos-suggestion-subtitle">
                                <span class="font-mono">${phone ? highlightMatch(phone, query) : 'No Phone'}</span>
                                ${pan ? ` &bull; PAN: ${highlightMatch(pan, query)}` : ''}
                            </div>
                        </div>
                        <div class="text-end ps-2">
                            ${badgeHtml}
                        </div>
                    </div>
                `;
            });

            this.dropdownEl.innerHTML = html;

            this.dropdownEl.querySelectorAll('.pos-suggestion-item').forEach(itemEl => {
                itemEl.addEventListener('click', () => {
                    const idx = parseInt(itemEl.dataset.index, 10);
                    if (this.currentResults[idx]) {
                        this.selectCustomer(this.currentResults[idx]);
                    }
                });
            });

        } catch (err) {
            console.warn('[POSCustomerManager] Search error:', err);
            this.dropdownEl.innerHTML = '<div class="p-2 text-center text-danger fs-xs">Search unavailable</div>';
        }
    }

    updateActiveItem(items) {
        items.forEach((item, idx) => {
            if (idx === this.activeIndex) {
                item.classList.add('active');
                item.scrollIntoView({ block: 'nearest' });
            } else {
                item.classList.remove('active');
            }
        });
    }

    closeDropdown() {
        if (this.dropdownEl) {
            this.dropdownEl.classList.add('d-none');
            this.activeIndex = -1;
        }
    }

    setWalkInCustomer() {
        if (this.customerInput) this.customerInput.value = 'Walk-in Customer';
        if (this.customerPanInput) this.customerPanInput.value = '-';
        if (this.customerMobileInput) this.customerMobileInput.value = '-';
        if (this.customerIdInput) this.customerIdInput.value = '';

        this.selectCustomer({
            id: null,
            name: 'Walk-in Customer',
            phone: '-',
            pan: '-',
            customer_type: 'RETAIL',
            credit_balance: 0
        });
    }

    selectCustomer(rawItem) {
        const extra = rawItem.extra_data || {};
        const customer = {
            id: rawItem.id || extra.id || null,
            name: rawItem.name || extra.name || rawItem.title || 'Walk-in Customer',
            phone: rawItem.phone || rawItem.phone_number || extra.phone_number || extra.phone || '',
            pan: rawItem.pan || rawItem.pan_number || extra.pan_number || extra.pan || '',
            customer_type: rawItem.customer_type || extra.customer_type || 'RETAIL',
            credit_balance: parseFloat(rawItem.credit_balance !== undefined ? rawItem.credit_balance : (extra.credit_balance || 0))
        };

        this.selectedCustomer = customer;
        this.engine.cart.setCustomer(customer);

        if (this.customerInput) this.customerInput.value = customer.name;
        if (this.customerIdInput) this.customerIdInput.value = customer.id || '';
        if (this.customerPanInput) {
            this.customerPanInput.value = customer.pan || '';
            this.engine.cart.customerPan = customer.pan || '';
        }
        if (this.customerMobileInput) {
            this.customerMobileInput.value = customer.phone || '';
            this.engine.cart.customerPhone = customer.phone || '';
        }

        this.updateDuePill(customer);
        this.closeDropdown();
        POSAudioSynthesizer.play('success');
        this.engine.showNotification(`Customer "${customer.name}" linked to bill.`, 'success');
    }

    clearCustomer(clearInputs = true) {
        this.selectedCustomer = null;
        this.engine.cart.clearCustomer();
        this.updateDuePill(null);

        if (clearInputs) {
            if (this.customerInput) this.customerInput.value = '';
            if (this.customerIdInput) this.customerIdInput.value = '';
            if (this.customerPanInput) this.customerPanInput.value = '';
            if (this.customerMobileInput) this.customerMobileInput.value = '';
        }
        this.closeDropdown();
    }
}

// ============================================================================
// 3. SPACIOUS HISAAV TABLE CART & DUAL TAX MODE CALCULATION ENGINE
// ============================================================================
class POSCart {
    constructor(engine) {
        this.engine = engine;
        this.items = [];

        this.customer = null;
        this.customerPhone = '';
        this.customerPan = '';
        this.customerType = 'RETAIL';

        this.activeCartIdempotencyKey = generateUUID();

        // Tax Mode State: 'INCLUSIVE' (MRP Mode) vs 'EXCLUSIVE' (Base Rate Mode)
        this.taxMode = 'INCLUSIVE';

        // Whole-Bill Discount State
        this.billDiscountType = 'PERCENTAGE';
        this.billDiscountValue = 0;
        this.billDiscountAmount = 0;
        this.billDiscountPercent = 0;

        // Container & Controls
        this.container = null;
        this.addRowBtn = document.getElementById('btnAddCartRow') || document.querySelector('.btn-add-table-row');

        // Summary Fields
        this.subtotalText = document.getElementById('posSubtotalText');
        this.discountText = document.getElementById('posDiscountTotalText');
        this.nonTaxableText = document.getElementById('posNonTaxableText');
        this.taxableText = document.getElementById('posTaxableText');
        this.vatText = document.getElementById('posVatText');
        this.vatRow = document.getElementById('posVatRow');

        // Interactive Bill Discount Controls
        this.btnDiscountPercent = document.getElementById('btnDiscountModePercent');
        this.btnDiscountFixed = document.getElementById('btnDiscountModeFixed');
        this.billDiscountInput = document.getElementById('posBillDiscountInput');
        this.billDiscountSymbol = document.getElementById('billDiscountSymbolDisplay');
        this.billDiscountSavingsBadge = document.getElementById('billDiscountSavingsBadge');

        // Trade-In Display & Input
        this.tradeInInput = document.getElementById('trade-in-input');
        this.tradeInText = document.getElementById('posTradeInText');
        this.tradeInSummaryRow = document.getElementById('posTradeInSummaryRow');
        this.tradeInRowBox = document.getElementById('posTradeInRow');
        this.removeTradeInBtn = document.getElementById('posRemoveTradeInBtn');

        // Grand Total Display
        this.grandTotalText = document.getElementById('posGrandTotalText');

        // Narration, Terms & Notes
        this.narrationInput = document.getElementById('posBillNarration');
        this.termsInput = document.getElementById('posBillTerms');
        this.notesInput = document.getElementById('posBillNotes');

        // Mobile-only optional IMEI banner & modal state
        this.phoneImeiBanner = document.getElementById('phoneImeiBanner');
        this.activeImeiRowIdx = null;

        this.initBillDiscountControls();
        this.initTaxModeControls();
        this.initImeiCaptureModal();
        this.initEvents();

        // Start immediately with Row 1 ready
        this.items = [this.createEmptyItem()];
    }

    createEmptyItem() {
        return {
            id: Date.now() + Math.random(),
            product_id: null,
            item_instance_id: null,
            name: '',
            quantity: 1,
            unit_price: 0,
            discount_type: 'PERCENTAGE',
            discount_value: 0,
            discount_percent: 0,
            tax_type: '13%',
            tax_pricing_type: this.taxMode,
            requires_imei: false,
            imei_1: '',
            imei_2: '',
            secondary_imei: '',
            unit_code: 'Pcs',
            is_discountable: true,
            is_repair_service: false,
            repair_ticket_id: null
        };
    }

    getContainer() {
        if (!this.container || !document.body.contains(this.container)) {
            this.container = document.getElementById('itemsTableBody')
                || document.getElementById('itemsContainer')
                || document.getElementById('posCartTableBody')
                || document.getElementById('cartTableBody');
        }
        return this.container;
    }

    initTaxModeControls() {
        const btnInclusive = document.getElementById('btnTaxModeInclusive');
        const btnExclusive = document.getElementById('btnTaxModeExclusive');

        if (btnInclusive) {
            btnInclusive.addEventListener('click', (e) => {
                e.preventDefault();
                this.setTaxPricingMode('INCLUSIVE');
            });
        }

        if (btnExclusive) {
            btnExclusive.addEventListener('click', (e) => {
                e.preventDefault();
                this.setTaxPricingMode('EXCLUSIVE');
            });
        }

        this.syncTaxModeUI();
    }

    setTaxPricingMode(mode) {
        const normalized = (mode === 'EXCLUSIVE') ? 'EXCLUSIVE' : 'INCLUSIVE';
        if (this.taxMode === normalized && this.items.length > 0 && this.items[0].tax_pricing_type === normalized) {
            this.syncTaxModeUI();
            return;
        }

        const previousMode = this.taxMode;
        this.taxMode = normalized;

        this.items.forEach(item => {
            if (item.tax_type === '13%') {
                item.tax_pricing_type = this.taxMode;
                if (previousMode === 'INCLUSIVE' && normalized === 'EXCLUSIVE' && item.unit_price > 0) {
                    item.unit_price = Math.round((item.unit_price / 1.13) * 100) / 100;
                } else if (previousMode === 'EXCLUSIVE' && normalized === 'INCLUSIVE' && item.unit_price > 0) {
                    item.unit_price = Math.round((item.unit_price * 1.13) * 100) / 100;
                }
            }
        });

        this.syncTaxModeUI();
        this.render();

        const modeLabel = (this.taxMode === 'EXCLUSIVE') ? 'Base Rate Mode (+13% VAT Added)' : 'MRP Mode (Tax Included)';
        if (this.engine && typeof this.engine.showNotification === 'function') {
            this.engine.showNotification(`Pricing Mode Switched: ${modeLabel}`, 'info');
        }
    }

    syncTaxModeUI() {
        const btnInclusive = document.getElementById('btnTaxModeInclusive');
        const btnExclusive = document.getElementById('btnTaxModeExclusive');
        const badge = document.getElementById('taxModeSummaryBadge');
        const subtotalLabel = document.getElementById('posSubtotalLabel');
        const vatLabel = document.getElementById('posVatLabel');

        if (this.taxMode === 'EXCLUSIVE') {
            if (btnInclusive) btnInclusive.classList.remove('active');
            if (btnExclusive) btnExclusive.classList.add('active');
            if (badge) {
                badge.textContent = 'Base Rate (+13% VAT)';
                badge.className = 'badge bg-warning bg-opacity-10 text-warning-emphasis border border-warning border-opacity-25 font-mono';
            }
            if (subtotalLabel) subtotalLabel.textContent = 'Sub Total (Base Rate)';
            if (vatLabel) vatLabel.textContent = 'Tax (+13% Added)';
        } else {
            if (btnExclusive) btnExclusive.classList.remove('active');
            if (btnInclusive) btnInclusive.classList.add('active');
            if (badge) {
                badge.textContent = 'MRP Mode (Tax Incl.)';
                badge.className = 'badge bg-light text-dark border font-mono';
            }
            if (subtotalLabel) subtotalLabel.textContent = 'Sub Total';
            if (vatLabel) vatLabel.textContent = 'Tax (13% VAT)';
        }
    }

    initBillDiscountControls() {
        if (this.btnDiscountPercent) {
            this.btnDiscountPercent.addEventListener('click', (e) => {
                e.preventDefault();
                this.setBillDiscountMode('PERCENTAGE');
            });
        }

        if (this.btnDiscountFixed) {
            this.btnDiscountFixed.addEventListener('click', (e) => {
                e.preventDefault();
                this.setBillDiscountMode('AMOUNT');
            });
        }

        if (this.billDiscountInput) {
            this.billDiscountInput.addEventListener('input', (e) => {
                let val = parseFloat(e.target.value);
                if (isNaN(val) || val < 0) val = 0;

                if (this.billDiscountType === 'PERCENTAGE' && val > 100) {
                    val = 100;
                    e.target.value = '100';
                }

                this.billDiscountValue = val;
                this.recalculateTotals();
            });
        }

        this.syncBillDiscountUI();
    }

    setBillDiscountMode(mode) {
        const normalized = (mode === 'AMOUNT' || mode === 'FIXED') ? 'AMOUNT' : 'PERCENTAGE';
        if (this.billDiscountType === normalized) {
            this.syncBillDiscountUI();
            return;
        }

        this.billDiscountType = normalized;

        if (this.billDiscountType === 'PERCENTAGE' && this.billDiscountValue > 100) {
            this.billDiscountValue = 0;
            if (this.billDiscountInput) this.billDiscountInput.value = '0';
        }

        this.syncBillDiscountUI();
        this.recalculateTotals();
    }

    syncBillDiscountUI() {
        const isFixed = (this.billDiscountType === 'AMOUNT');

        if (this.btnDiscountPercent && this.btnDiscountFixed) {
            if (isFixed) {
                this.btnDiscountPercent.classList.remove('active');
                this.btnDiscountFixed.classList.add('active');
            } else {
                this.btnDiscountFixed.classList.remove('active');
                this.btnDiscountPercent.classList.add('active');
            }
        }

        if (this.billDiscountSymbol) {
            this.billDiscountSymbol.innerText = isFixed ? 'Rs.' : '%';
        }

        if (this.billDiscountInput) {
            this.billDiscountInput.placeholder = isFixed ? '0.00' : '0';
            if (isFixed) {
                this.billDiscountInput.removeAttribute('max');
                this.billDiscountInput.step = '1';
            } else {
                this.billDiscountInput.max = '100';
                this.billDiscountInput.step = '0.5';
            }
        }
    }

    initImeiCaptureModal() {
        const modalEl = document.getElementById('imeiCaptureModal');
        const stockSelect = document.getElementById('modalInStockSelect');
        const imei1Input = document.getElementById('modalInputImei1');
        const imei2Input = document.getElementById('modalInputImei2');
        const confirmBtn = document.getElementById('confirmImeiModalBtn');
        const skipBtn = document.getElementById('skipImeiModalBtn');

        if (!modalEl) return;

        if (stockSelect) {
            stockSelect.addEventListener('change', () => {
                const selectedOpt = stockSelect.options[stockSelect.selectedIndex];
                if (!selectedOpt || !selectedOpt.value) return;
                if (imei1Input) imei1Input.value = selectedOpt.dataset.imei1 || '';
                if (imei2Input) imei2Input.value = selectedOpt.dataset.imei2 || '';
            });
        }

        if (confirmBtn) {
            confirmBtn.addEventListener('click', () => {
                const idx = this.activeImeiRowIdx;
                if (idx === null || !this.items[idx]) return;

                const val1 = (imei1Input?.value || '').trim();
                const val2 = (imei2Input?.value || '').trim();

                // Check for duplicate IMEI in another row
                if (val1) {
                    const dup = this.items.find((it, i) => i !== idx && ((it.imei_1 || '').trim() === val1 || (it.imei_2 || '').trim() === val1));
                    if (dup) {
                        this.engine.showNotification(`IMEI "${val1}" is already assigned to another row.`, 'warning');
                        POSAudioSynthesizer.play('error');
                        return;
                    }
                }

                const selectedOpt = stockSelect && stockSelect.selectedIndex > 0 ? stockSelect.options[stockSelect.selectedIndex] : null;
                this.items[idx].imei_1 = val1;
                this.items[idx].imei_2 = val2;
                this.items[idx].secondary_imei = val2;
                if (selectedOpt && selectedOpt.dataset.instanceId) {
                    this.items[idx].item_instance_id = selectedOpt.dataset.instanceId;
                }

                const modalInst = typeof bootstrap !== 'undefined' ? bootstrap.Modal.getInstance(modalEl) : null;
                if (modalInst) modalInst.hide();
                this.render();
                POSAudioSynthesizer.play('success');
            });
        }

        if (skipBtn) {
            skipBtn.addEventListener('click', () => {
                const modalInst = typeof bootstrap !== 'undefined' ? bootstrap.Modal.getInstance(modalEl) : null;
                if (modalInst) modalInst.hide();
            });
        }
    }

    async openImeiModalForRow(idx) {
        const item = this.items[idx];
        if (!item || !item.requires_imei) return;

        const modalEl = document.getElementById('imeiCaptureModal');
        if (!modalEl || typeof bootstrap === 'undefined') return;

        this.activeImeiRowIdx = idx;

        const phoneNameEl = document.getElementById('imeiModalPhoneName');
        const stockSelect = document.getElementById('modalInStockSelect');
        const imei1Input = document.getElementById('modalInputImei1');
        const imei2Input = document.getElementById('modalInputImei2');
        const skipBtn = document.getElementById('skipImeiModalBtn');

        if (phoneNameEl) phoneNameEl.textContent = item.name || 'Mobile Phone Set';
        if (imei1Input) imei1Input.value = item.imei_1 || '';
        if (imei2Input) imei2Input.value = item.imei_2 || '';
        if (skipBtn) skipBtn.classList.remove('d-none');

        if (stockSelect) {
            stockSelect.innerHTML = '<option value="">-- Loading in-stock IMEIs... --</option>';
            try {
                let instances = [];
                if (item.product_id) {
                    const resp = await fetch(`/products/api/search/?mode=pos&q=${encodeURIComponent(item.name || '')}&limit=30`);
                    if (resp.ok) {
                        const data = await resp.json();
                        const results = data.results || [];
                        instances = results.filter(r => (r.product_id === item.product_id || r.id === item.product_id) && r.imei_1);
                    }
                }
                if (instances.length > 0) {
                    stockSelect.innerHTML = '<option value="">-- Choose from In-Stock Phone Boxes --</option>' +
                        instances.map(inst => `
                            <option value="${escapeHtml(inst.imei_1)}"
                                    data-imei1="${escapeHtml(inst.imei_1)}"
                                    data-imei2="${escapeHtml(inst.imei_2 || '')}"
                                    data-instance-id="${escapeHtml(inst.item_instance_id || '')}">
                                IMEI 1: ${escapeHtml(inst.imei_1)}${inst.imei_2 ? ` | IMEI 2: ${escapeHtml(inst.imei_2)}` : ''}
                            </option>
                        `).join('');
                } else {
                    stockSelect.innerHTML = '<option value="">-- No pre-scanned IMEIs in stock (scan/type below) --</option>';
                }
            } catch (e) {
                stockSelect.innerHTML = '<option value="">-- Type or scan IMEI below --</option>';
            }
        }

        bootstrap.Modal.getOrCreateInstance(modalEl).show();
        setTimeout(() => {
            if (imei1Input) imei1Input.focus();
        }, 250);
    }

    initEvents() {
        if (this.addRowBtn) {
            this.addRowBtn.addEventListener('click', (e) => {
                e.preventDefault();
                this.addEmptyRow();
            });
        }

        const container = this.getContainer();
        if (container) {
            container.addEventListener('input', (e) => {
                const target = e.target;
                const row = target.closest('tr.cart-item-row, .item-card');
                if (!row) return;

                const idx = parseInt(row.dataset.index, 10);
                if (isNaN(idx) || !this.items[idx]) return;

                if (target.classList.contains('cart-qty-input') || target.classList.contains('calc-qty')) {
                    this.items[idx].quantity = Math.max(1, parseFloat(target.value) || 1);
                    this.updateRowCalculations(idx);
                } else if (target.classList.contains('cart-price-input') || target.classList.contains('calc-rate')) {
                    this.items[idx].unit_price = Math.max(0, parseFloat(target.value) || 0);
                    this.updateRowCalculations(idx);
                } else if (target.classList.contains('cart-disc-input') || target.classList.contains('calc-discount')) {
                    let dVal = Math.max(0, parseFloat(target.value) || 0);
                    if (this.items[idx].discount_type === 'PERCENTAGE' && dVal > 100) {
                        dVal = 100;
                        target.value = '100';
                    }
                    this.items[idx].discount_value = dVal;
                    this.updateRowCalculations(idx);
                } else if (target.classList.contains('product-name-input')) {
                    this.items[idx].name = target.value;
                }
            });

            container.addEventListener('change', (e) => {
                const target = e.target;
                const row = target.closest('tr.cart-item-row, .item-card');
                if (!row) return;

                const idx = parseInt(row.dataset.index, 10);
                if (isNaN(idx) || !this.items[idx]) return;

                if (target.classList.contains('cart-tax-select') || target.classList.contains('calc-tax')) {
                    this.items[idx].tax_type = target.value;
                    this.items[idx].tax_pricing_type = (target.value === '13%') ? this.taxMode : 'EXEMPT';
                    this.updateRowCalculations(idx);
                }
            });

            container.addEventListener('click', (e) => {
                const imeiPillBtn = e.target.closest('.btn-imei-pill');
                if (imeiPillBtn) {
                    e.preventDefault();
                    const row = imeiPillBtn.closest('tr.cart-item-row, .item-card');
                    const idx = row ? parseInt(row.dataset.index, 10) : parseInt(imeiPillBtn.dataset.index, 10);
                    if (!isNaN(idx)) {
                        this.openImeiModalForRow(idx);
                    }
                    return;
                }

                const modeBtn = e.target.closest('.item-disc-mode-btn');
                if (modeBtn) {
                    e.preventDefault();
                    const row = modeBtn.closest('tr.cart-item-row, .item-card');
                    if (!row) return;

                    const idx = parseInt(row.dataset.index, 10);
                    if (isNaN(idx) || !this.items[idx]) return;

                    const newMode = modeBtn.dataset.mode;
                    this.items[idx].discount_type = newMode;

                    if (newMode === 'PERCENTAGE' && this.items[idx].discount_value > 100) {
                        this.items[idx].discount_value = 100;
                    }

                    const toggleGroup = row.querySelector('.item-disc-toggle-group');
                    if (toggleGroup) {
                        toggleGroup.querySelectorAll('.item-disc-mode-btn').forEach(btn => {
                            if (btn.dataset.mode === newMode) {
                                btn.classList.add('active');
                            } else {
                                btn.classList.remove('active');
                            }
                        });
                    }

                    const discInput = row.querySelector('.cart-disc-input');
                    if (discInput) {
                        discInput.value = this.items[idx].discount_value || 0;
                        if (newMode === 'PERCENTAGE') {
                            discInput.max = '100';
                        } else {
                            const qty = Math.max(0, parseFloat(this.items[idx].quantity) || 0);
                            const rate = Math.max(0, parseFloat(this.items[idx].unit_price) || 0);
                            discInput.max = (qty * rate).toString();
                        }
                    }

                    this.updateRowCalculations(idx);
                    return;
                }

                const deleteBtn = e.target.closest('.cart-remove-btn, .btn-row-del, .btn-remove');
                if (deleteBtn) {
                    const row = deleteBtn.closest('tr.cart-item-row, .item-card');
                    if (row) {
                        const idx = parseInt(row.dataset.index, 10);
                        if (!isNaN(idx)) {
                            this.removeItem(idx);
                        }
                    }
                }
            });

            this.initTableRowAutocomplete();
        }

        if (this.tradeInInput) {
            this.tradeInInput.addEventListener('input', () => {
                this.recalculateTotals();
            });
        }

        if (this.removeTradeInBtn) {
            this.removeTradeInBtn.addEventListener('click', () => {
                if (this.engine.tradeInManager) {
                    this.engine.tradeInManager.remove();
                } else {
                    if (this.tradeInInput) this.tradeInInput.value = '0.00';
                    if (this.tradeInRowBox) this.tradeInRowBox.style.display = 'none';
                    this.recalculateTotals();
                }
            });
        }
    }

    initTableRowAutocomplete() {
        // Fixed-position portal dropdown on document.body so table horizontal scroll never clips suggestions
        let fixedDropdown = document.getElementById('posRowProductFixedDropdown');
        if (!fixedDropdown) {
            fixedDropdown = document.createElement('div');
            fixedDropdown.id = 'posRowProductFixedDropdown';
            fixedDropdown.className = 'row-product-search-dropdown-fixed d-none';
            document.body.appendChild(fixedDropdown);
        }

        let activeInputEl = null;
        let activeRowIdx = -1;
        let rowDebounceTimer = null;
        let activeRowSuggestionIdx = -1;
        let currentRowResults = [];

        const positionDropdown = (inputEl) => {
            if (!inputEl || fixedDropdown.classList.contains('d-none')) return;
            const rect = inputEl.getBoundingClientRect();
            const spaceBelow = window.innerHeight - rect.bottom;
            const width = Math.max(rect.width, 360);
            fixedDropdown.style.width = `${width}px`;
            fixedDropdown.style.left = `${Math.min(rect.left, window.innerWidth - width - 12)}px`;
            if (spaceBelow < 220 && rect.top > 240) {
                fixedDropdown.style.top = 'auto';
                fixedDropdown.style.bottom = `${window.innerHeight - rect.top + 4}px`;
            } else {
                fixedDropdown.style.bottom = 'auto';
                fixedDropdown.style.top = `${rect.bottom + 3}px`;
            }
        };

        const closeRowDropdown = () => {
            fixedDropdown.classList.add('d-none');
            fixedDropdown.innerHTML = '';
            activeInputEl = null;
            activeRowIdx = -1;
            activeRowSuggestionIdx = -1;
            currentRowResults = [];
        };

        const container = this.getContainer();
        if (!container) return;

        container.addEventListener('focusin', (e) => {
            const input = e.target.closest('.product-name-input');
            if (!input) return;

            const row = input.closest('tr.cart-item-row, .item-card');
            if (!row) return;

            activeInputEl = input;
            activeRowIdx = parseInt(row.dataset.index, 10);
            fetchRowProducts(input.value.trim(), input, activeRowIdx);
        });

        container.addEventListener('input', (e) => {
            const input = e.target.closest('.product-name-input');
            if (!input) return;

            const row = input.closest('tr.cart-item-row, .item-card');
            if (!row) return;

            activeInputEl = input;
            activeRowIdx = parseInt(row.dataset.index, 10);

            clearTimeout(rowDebounceTimer);
            rowDebounceTimer = setTimeout(() => {
                fetchRowProducts(input.value.trim(), input, activeRowIdx);
            }, 150);
        });

        container.addEventListener('keydown', (e) => {
            const input = e.target.closest('.product-name-input');
            if (!input || fixedDropdown.classList.contains('d-none')) return;

            const row = input.closest('tr.cart-item-row, .item-card');
            const rowIdx = row ? parseInt(row.dataset.index, 10) : activeRowIdx;
            const items = fixedDropdown.querySelectorAll('.pos-suggestion-item');
            if (!items.length) return;

            if (e.key === 'ArrowDown') {
                e.preventDefault();
                activeRowSuggestionIdx = (activeRowSuggestionIdx + 1) % items.length;
                updateActiveRowItem(items);
            } else if (e.key === 'ArrowUp') {
                e.preventDefault();
                activeRowSuggestionIdx = (activeRowSuggestionIdx - 1 + items.length) % items.length;
                updateActiveRowItem(items);
            } else if (e.key === 'Enter') {
                if (activeRowSuggestionIdx >= 0 && currentRowResults[activeRowSuggestionIdx]) {
                    e.preventDefault();
                    selectRowProduct(currentRowResults[activeRowSuggestionIdx], rowIdx);
                }
            } else if (e.key === 'Escape') {
                closeRowDropdown();
            }
        });

        const updateActiveRowItem = (items) => {
            items.forEach((item, idx) => {
                if (idx === activeRowSuggestionIdx) {
                    item.classList.add('active');
                    item.scrollIntoView({ block: 'nearest' });
                } else {
                    item.classList.remove('active');
                }
            });
        };

        const fetchRowProducts = async (query, inputEl, rowIdx) => {
            try {
                fixedDropdown.innerHTML = '<div class="p-2 text-center text-muted fs-xs"><i class="fas fa-spinner fa-spin me-1" style="color: #0d9488;"></i> Querying catalog...</div>';
                fixedDropdown.classList.remove('d-none');
                positionDropdown(inputEl);

                const url = query ? `/products/api/search/?mode=simple&q=${encodeURIComponent(query)}&limit=15` : `/products/api/search/?mode=simple&limit=15`;
                const res = await fetch(url);
                if (!res.ok) throw new Error('Search failed');

                const data = await res.json();
                currentRowResults = data.results || (Array.isArray(data) ? data : []);
                activeRowSuggestionIdx = -1;

                if (!currentRowResults.length) {
                    fixedDropdown.innerHTML = `<div class="p-2 text-center text-muted fs-xs">No matching products found.</div>`;
                    positionDropdown(inputEl);
                    return;
                }

                let html = '';
                currentRowResults.forEach((p, idx) => {
                    const price = parseFloat(p.price || p.selling_price || 0);
                    const stock = parseFloat(p.available_stock || 0);
                    const isPhone = Boolean(p.requires_imei || p.requires_imei_tracking);

                    html += `
                        <div class="pos-suggestion-item py-1.5 px-2" data-index="${idx}">
                            <div class="text-truncate pe-2">
                                <div class="pos-suggestion-title fs-xs">${highlightMatch(p.name, query)}</div>
                                <div class="pos-suggestion-subtitle fs-2xs">
                                    SKU: ${escapeHtml(p.sku || 'N/A')} &bull; Stock: <strong class="${stock > 0 ? 'text-success' : 'text-danger'}">${stock}</strong>
                                    ${isPhone ? '<span class="badge bg-warning bg-opacity-25 text-dark ms-1 font-mono">Phone</span>' : ''}
                                </div>
                            </div>
                            <div class="text-end font-mono fw-bold fs-xs" style="color: #0f766e;">
                                Rs. ${price.toLocaleString('en-IN', { minimumFractionDigits: 2 })}
                            </div>
                        </div>
                    `;
                });

                fixedDropdown.innerHTML = html;
                positionDropdown(inputEl);

                fixedDropdown.querySelectorAll('.pos-suggestion-item').forEach(itemEl => {
                    itemEl.addEventListener('click', () => {
                        const idx = parseInt(itemEl.dataset.index, 10);
                        if (currentRowResults[idx]) {
                            selectRowProduct(currentRowResults[idx], rowIdx);
                        }
                    });
                });

            } catch (err) {
                fixedDropdown.innerHTML = `<div class="p-2 text-center text-danger fs-xs">Failed to load products</div>`;
            }
        };

        const selectRowProduct = (item, rowIdx) => {
            if (!this.items[rowIdx]) return;

            const isVatApplicable = item.is_vat_applicable !== false && item.tax_pricing_type !== 'EXEMPT';
            const isExclusive = (this.taxMode === 'EXCLUSIVE');

            let price = 0;
            if (isExclusive && isVatApplicable) {
                if (item.cost_price !== undefined && item.cost_price !== null && !isNaN(parseFloat(item.cost_price)) && parseFloat(item.cost_price) > 0) {
                    price = parseFloat(item.cost_price);
                } else if (item.purchase_price !== undefined && item.purchase_price !== null && !isNaN(parseFloat(item.purchase_price)) && parseFloat(item.purchase_price) > 0) {
                    price = parseFloat(item.purchase_price);
                } else if (item.wholesale_price !== undefined && item.wholesale_price !== null && !isNaN(parseFloat(item.wholesale_price)) && parseFloat(item.wholesale_price) > 0) {
                    price = parseFloat(item.wholesale_price);
                } else if (item.base_price !== undefined && item.base_price !== null && !isNaN(parseFloat(item.base_price)) && parseFloat(item.base_price) > 0) {
                    price = parseFloat(item.base_price);
                } else {
                    const rawSelling = parseFloat(item.price || item.selling_price || 0);
                    price = rawSelling > 0 ? Math.round((rawSelling / 1.13) * 100) / 100 : 0;
                }
            } else {
                price = parseFloat(item.price || item.selling_price || 0);
            }

            // Strictly mobile-only IMEI tracking (never set true for accessories/spare parts)
            const isPhone = Boolean(item.requires_imei || item.requires_imei_tracking);

            this.items[rowIdx].product_id = item.id || item.product_id;
            this.items[rowIdx].name = item.name || item.title;
            this.items[rowIdx].unit_price = price;
            this.items[rowIdx].tax_type = isVatApplicable ? '13%' : 'No';
            this.items[rowIdx].tax_pricing_type = isVatApplicable ? this.taxMode : 'EXEMPT';
            this.items[rowIdx].requires_imei = isPhone;
            this.items[rowIdx].imei_1 = isPhone ? (item.imei_1 || '') : '';
            this.items[rowIdx].imei_2 = isPhone ? (item.imei_2 || '') : '';
            this.items[rowIdx].secondary_imei = isPhone ? (item.imei_2 || '') : '';
            this.items[rowIdx].is_discountable = item.is_discountable !== false;

            closeRowDropdown();
            POSAudioSynthesizer.play('success');
            this.render();

            const c = this.getContainer();
            if (c) {
                const rows = c.querySelectorAll('tr.cart-item-row, .item-card');
                if (rows[rowIdx]) {
                    const qtyInput = rows[rowIdx].querySelector('.cart-qty-input') || rows[rowIdx].querySelector('.calc-qty');
                    if (qtyInput) qtyInput.focus();
                }
            }
        };

        window.addEventListener('resize', () => {
            if (activeInputEl && !fixedDropdown.classList.contains('d-none')) {
                positionDropdown(activeInputEl);
            }
        });

        const tableWrap = document.querySelector('.hisaav-table-wrap');
        if (tableWrap) {
            tableWrap.addEventListener('scroll', () => {
                if (activeInputEl && !fixedDropdown.classList.contains('d-none')) {
                    positionDropdown(activeInputEl);
                }
            });
        }

        document.addEventListener('click', (e) => {
            if (!fixedDropdown.contains(e.target) && !e.target.classList.contains('product-name-input')) {
                closeRowDropdown();
            }
        });
    }

    renewIdempotencyKey() {
        this.activeCartIdempotencyKey = generateUUID();
    }

    setCustomer(customer) {
        this.customer = customer;
        this.customerPhone = customer.phone || '';
        this.customerPan = customer.pan || this.customerPan || '';
        this.customerType = customer.customer_type || 'RETAIL';
    }

    clearCustomer() {
        this.customer = null;
        this.customerPhone = '';
        this.customerPan = '';
        this.customerType = 'RETAIL';
    }

    addEmptyRow() {
        this.items.push(this.createEmptyItem());
        this.render();

        const container = this.getContainer();
        if (container) {
            const rows = container.querySelectorAll('tr.cart-item-row, .item-card');
            const lastRow = rows[rows.length - 1];
            if (lastRow) {
                const nameInp = lastRow.querySelector('.product-name-input');
                if (nameInp) nameInp.focus();
            }
        }
    }

    addItem(product) {
        if (!product) return;

        const isRepair = Boolean(product.is_repair_service || product.repair_ticket_id);
        const isPhone = !isRepair && Boolean(product.requires_imei || product.requires_imei_tracking || product.match_type === 'IMEI');

        const incomingImei1 = isPhone ? (product.imei_1 || product.imei1 || product.imei_number || product.imei || '').trim() : '';
        const incomingImei2 = isPhone ? (product.imei_2 || product.imei2 || product.secondary_imei || '').trim() : '';

        if (incomingImei1 || incomingImei2) {
            const duplicateItem = this.items.find(existingItem => {
                const existingImei1 = (existingItem.imei_1 || existingItem.imei_number || '').trim();
                const existingImei2 = (existingItem.imei_2 || existingItem.secondary_imei || '').trim();

                const imei1Collision = incomingImei1 && (existingImei1 === incomingImei1 || existingImei2 === incomingImei1);
                const imei2Collision = incomingImei2 && (existingImei1 === incomingImei2 || existingImei2 === incomingImei2);

                return imei1Collision || imei2Collision;
            });

            if (duplicateItem) {
                const matchedImei = incomingImei1 || incomingImei2;
                this.engine.showNotification(`Handset with IMEI "${matchedImei}" is already in the bill.`, 'warning');
                POSAudioSynthesizer.play('error');
                return;
            }
        }

        let rawPrice = 0;
        if (product.unit_price !== undefined && product.unit_price !== null && !isNaN(parseFloat(product.unit_price))) {
            rawPrice = parseFloat(product.unit_price);
        } else if (product.price !== undefined && product.price !== null && !isNaN(parseFloat(product.price))) {
            rawPrice = parseFloat(product.price);
        } else if (product.selling_price !== undefined && product.selling_price !== null && !isNaN(parseFloat(product.selling_price))) {
            rawPrice = parseFloat(product.selling_price);
        }

        let taxType = '13%';
        if (product.is_vat_applicable === false || product.tax_pricing_type === 'EXEMPT') {
            taxType = 'No';
        }

        const isExclusive = (this.taxMode === 'EXCLUSIVE');
        let extractedPrice = Math.max(0, rawPrice);

        if (isExclusive && taxType === '13%') {
            if (product.cost_price !== undefined && product.cost_price !== null && !isNaN(parseFloat(product.cost_price)) && parseFloat(product.cost_price) > 0) {
                extractedPrice = parseFloat(product.cost_price);
            } else if (product.purchase_price !== undefined && product.purchase_price !== null && !isNaN(parseFloat(product.purchase_price)) && parseFloat(product.purchase_price) > 0) {
                extractedPrice = parseFloat(product.purchase_price);
            } else if (product.wholesale_price !== undefined && product.wholesale_price !== null && !isNaN(parseFloat(product.wholesale_price)) && parseFloat(product.wholesale_price) > 0) {
                extractedPrice = parseFloat(product.wholesale_price);
            } else if (product.base_price !== undefined && product.base_price !== null && !isNaN(parseFloat(product.base_price)) && parseFloat(product.base_price) > 0) {
                extractedPrice = parseFloat(product.base_price);
            } else if (extractedPrice > 0) {
                extractedPrice = Math.round((extractedPrice / 1.13) * 100) / 100;
            }
        }

        const extractedQuantity = (product.quantity !== undefined && product.quantity !== null && parseFloat(product.quantity) > 0)
            ? parseFloat(product.quantity)
            : 1;

        let discountType = 'PERCENTAGE';
        if (product.discount_type) {
            const rawType = String(product.discount_type).toUpperCase().trim();
            if (rawType === 'AMOUNT' || rawType === 'FIXED') {
                discountType = 'AMOUNT';
            } else if (rawType === 'PERCENTAGE') {
                discountType = 'PERCENTAGE';
            }
        }
        let discountValue = parseFloat(product.discount_value) || 0;

        const existingNonImei = (!isPhone && !isRepair)
            ? this.items.find(i => (i.product_id === (product.product_id || product.id)) && !i.imei_1)
            : null;

        if (existingNonImei) {
            existingNonImei.quantity += extractedQuantity;
            this.engine.showNotification(`Incremented ${existingNonImei.name} (Qty: ${existingNonImei.quantity}).`, 'info');
        } else {
            const newItemObj = {
                id: Date.now() + Math.random(),
                product_id: product.product_id || product.id,
                item_instance_id: product.item_instance_id || null,
                name: product.name,
                quantity: extractedQuantity,
                unit_price: extractedPrice,
                discount_type: discountType,
                discount_value: discountValue,
                discount_percent: discountType === 'PERCENTAGE' ? discountValue : 0,
                tax_type: taxType,
                tax_pricing_type: (taxType === '13%') ? this.taxMode : 'EXEMPT',
                requires_imei: isPhone,
                imei_1: incomingImei1,
                imei_2: incomingImei2,
                secondary_imei: incomingImei2,
                unit_code: product.unit_code || 'Pcs',
                is_discountable: product.is_discountable !== false,
                is_repair_service: isRepair,
                repair_ticket_id: product.repair_ticket_id || null
            };

            if (this.items.length === 1 && !this.items[0].product_id && !this.items[0].name && this.items[0].unit_price === 0) {
                this.items[0] = newItemObj;
            } else {
                this.items.push(newItemObj);
            }

            this.engine.showNotification(`Added ${product.name} to bill.`, 'success');
        }

        POSAudioSynthesizer.play('success');
        this.render();
    }

    removeItem(index) {
        if (index >= 0 && index < this.items.length) {
            const removed = this.items.splice(index, 1)[0];
            if (removed && removed.is_repair_service) {
                this.engine.repairTicketId = null;
                const repairCard = document.getElementById('linkedRepairCard');
                if (repairCard) repairCard.classList.add('d-none');
            }
            if (this.items.length === 0) {
                this.items.push(this.createEmptyItem());
            }
            this.render();
        }
    }

    clear(resetDate = true) {
        this.items = [this.createEmptyItem()];
        this.billDiscountType = 'PERCENTAGE';
        this.billDiscountValue = 0;
        this.billDiscountAmount = 0;
        this.billDiscountPercent = 0;
        if (this.billDiscountInput) this.billDiscountInput.value = '0';
        this.syncBillDiscountUI();
        this.syncTaxModeUI();

        this.renewIdempotencyKey();
        if (this.tradeInInput) this.tradeInInput.value = '0.00';
        if (this.tradeInRowBox) this.tradeInRowBox.style.display = 'none';
        if (this.narrationInput) this.narrationInput.value = '';
        if (this.termsInput) this.termsInput.value = '';
        if (this.notesInput) this.notesInput.value = '';

        if (this.engine) {
            this.engine.paymentManuallyEdited = false;
            this.engine.resetChequeDetails();
            if (resetDate && typeof this.engine.resetBillDateToToday === 'function') {
                this.engine.resetBillDateToToday();
            }
        }

        this.render();
    }

    getValidBillItems() {
        return this.items.filter(item => item.product_id || (item.name && item.name.trim() !== ''));
    }

    getPhonesMissingImei() {
        return this.getValidBillItems().filter(item => item.requires_imei === true && !(item.imei_1 || '').trim());
    }

    updateMissingImeiBanner() {
        if (!this.phoneImeiBanner) return;
        const missingPhones = this.getPhonesMissingImei();
        if (missingPhones.length > 0) {
            this.phoneImeiBanner.classList.remove('d-none');
        } else {
            this.phoneImeiBanner.classList.add('d-none');
        }
    }

    updateRowCalculations(idx) {
        const item = this.items[idx];
        if (!item) return;

        const qty = Math.max(0, parseFloat(item.quantity) || 0);
        const rate = Math.max(0, parseFloat(item.unit_price) || 0);
        const gross = qty * rate;

        let lineDisc = 0;
        let effectivePct = 0;

        if (item.is_discountable !== false) {
            const discVal = Math.max(0, parseFloat(item.discount_value) || 0);
            const discType = item.discount_type || 'PERCENTAGE';

            if (discType === 'PERCENTAGE') {
                effectivePct = Math.min(100, discVal);
                lineDisc = gross * (effectivePct / 100);
            } else {
                lineDisc = Math.min(gross, discVal);
                effectivePct = gross > 0 ? (lineDisc / gross) * 100 : 0;
            }
            item.discount_percent = effectivePct;
        } else {
            item.discount_percent = 0;
            item.discount_value = 0;
        }

        const netLine = Math.max(0, gross - lineDisc);

        const container = this.getContainer();
        if (container) {
            const rows = container.querySelectorAll('tr.cart-item-row, .item-card');
            const row = rows[idx];
            if (row) {
                const grossEl = row.querySelector('.row-gross-amount') || row.querySelector('.calc-amount');
                const netEl = row.querySelector('.row-net-amount') || row.querySelector('.calc-net');

                if (grossEl) grossEl.value = formatNumberPlain(gross);
                if (netEl) netEl.value = formatNumberPlain(netLine);
            }
        }

        this.recalculateTotals();
    }

    recalculateTotals() {
        let subTotal = 0;
        let itemDiscountTotal = 0;

        for (const item of this.items) {
            const qty = Math.max(0, parseFloat(item.quantity) || 0);
            const rate = Math.max(0, parseFloat(item.unit_price) || 0);
            const gross = qty * rate;

            let lineDisc = 0;
            if (item.is_discountable !== false) {
                const discVal = Math.max(0, parseFloat(item.discount_value) || 0);
                const discType = item.discount_type || 'PERCENTAGE';
                if (discType === 'PERCENTAGE') {
                    lineDisc = gross * (Math.min(100, discVal) / 100);
                } else {
                    lineDisc = Math.min(gross, discVal);
                }
            }

            subTotal += gross;
            itemDiscountTotal += lineDisc;
        }

        const netAfterItemDisc = Math.max(0, subTotal - itemDiscountTotal);

        let billDiscountAmt = 0;
        let effectiveBillPct = 0;
        const rawBillInput = Math.max(0, parseFloat(this.billDiscountValue) || 0);

        if (netAfterItemDisc > 0 && rawBillInput > 0) {
            if (this.billDiscountType === 'PERCENTAGE') {
                effectiveBillPct = Math.min(100, rawBillInput);
                billDiscountAmt = netAfterItemDisc * (effectiveBillPct / 100);
            } else {
                billDiscountAmt = Math.min(rawBillInput, netAfterItemDisc);
                effectiveBillPct = (billDiscountAmt / netAfterItemDisc) * 100;
            }
        }

        this.billDiscountAmount = billDiscountAmt;
        this.billDiscountPercent = effectiveBillPct;

        let taxableAmount = 0;
        let nonTaxableAmount = 0;
        let vatAmount = 0;

        for (const item of this.items) {
            const qty = Math.max(0, parseFloat(item.quantity) || 0);
            const rate = Math.max(0, parseFloat(item.unit_price) || 0);
            const gross = qty * rate;

            let lineDisc = 0;
            if (item.is_discountable !== false) {
                const discVal = Math.max(0, parseFloat(item.discount_value) || 0);
                const discType = item.discount_type || 'PERCENTAGE';
                if (discType === 'PERCENTAGE') {
                    lineDisc = gross * (Math.min(100, discVal) / 100);
                } else {
                    lineDisc = Math.min(gross, discVal);
                }
            }

            const lineNet = Math.max(0, gross - lineDisc);
            const lineBillDisc = netAfterItemDisc > 0 ? (billDiscountAmt * (lineNet / netAfterItemDisc)) : 0;
            const finalLinePayable = Math.max(0, lineNet - lineBillDisc);

            const isTaxable = (item.tax_type === '13%');
            const taxMode = (item.tax_pricing_type || this.taxMode || 'INCLUSIVE').toUpperCase().trim();

            if (isTaxable) {
                if (taxMode === 'EXCLUSIVE') {
                    const lineBase = finalLinePayable;
                    const lineTax = Math.round(lineBase * 0.13 * 100) / 100;
                    taxableAmount += lineBase;
                    vatAmount += lineTax;
                } else {
                    const lineBase = Math.round((finalLinePayable / 1.13) * 100) / 100;
                    const lineTax = Math.round((finalLinePayable - lineBase) * 100) / 100;
                    taxableAmount += lineBase;
                    vatAmount += lineTax;
                }
            } else {
                nonTaxableAmount += finalLinePayable;
            }
        }

        let tradeInCredit = 0;
        if (this.tradeInInput) {
            tradeInCredit = Math.max(0, parseFloat(this.tradeInInput.value) || 0);
        } else if (this.engine.tradeInManager) {
            tradeInCredit = this.engine.tradeInManager.getCreditAmount();
        }

        const isBaseRateMode = (this.taxMode === 'EXCLUSIVE');
        const payableTotal = isBaseRateMode
            ? Math.max(0, (taxableAmount + nonTaxableAmount + vatAmount) - tradeInCredit)
            : Math.max(0, (subTotal - itemDiscountTotal - billDiscountAmt) - tradeInCredit);

        const grandTotal = Math.round(payableTotal * 100) / 100;
        const combinedDiscount = itemDiscountTotal + billDiscountAmt;

        if (this.subtotalText) {
            this.subtotalText.innerText = formatNumberPlain(subTotal);
        }
        if (this.discountText) {
            this.discountText.innerText = formatNumberPlain(combinedDiscount);
        }
        if (this.billDiscountSavingsBadge) {
            if (billDiscountAmt <= 0) {
                this.billDiscountSavingsBadge.innerText = '-Rs. 0.00';
            } else if (this.billDiscountType === 'PERCENTAGE') {
                this.billDiscountSavingsBadge.innerText = `-Rs. ${formatNumberPlain(billDiscountAmt)}`;
            } else {
                this.billDiscountSavingsBadge.innerText = `-Rs. ${formatNumberPlain(billDiscountAmt)} (${effectiveBillPct.toFixed(1)}%)`;
            }
        }
        if (this.nonTaxableText) {
            this.nonTaxableText.innerText = formatNumberPlain(nonTaxableAmount);
        }
        if (this.taxableText) {
            this.taxableText.innerText = formatNumberPlain(taxableAmount);
        }
        if (this.vatText) {
            this.vatText.innerText = formatCurrencyNPR(vatAmount);
        }

        if (this.tradeInText) {
            this.tradeInText.innerText = `-Rs. ${formatNumberPlain(tradeInCredit)}`;
        }
        if (this.tradeInSummaryRow) {
            this.tradeInSummaryRow.style.display = tradeInCredit > 0 ? 'flex' : 'none';
        }

        if (this.grandTotalText) {
            this.grandTotalText.innerText = formatCurrencyNPR(grandTotal);
        }

        // Keep Cash / Credit inputs synced when not manually overridden
        if (this.engine && typeof this.engine.syncPaymentSplitWithTotal === 'function') {
            this.engine.syncPaymentSplitWithTotal(grandTotal);
        }

        return {
            subTotal,
            itemDiscountTotal,
            billDiscountAmt,
            billDiscountPercent: effectiveBillPct,
            totalDiscount: combinedDiscount,
            taxableAmount,
            nonTaxableAmount,
            vatAmount,
            tradeInCredit,
            grandTotal
        };
    }

    render() {
        const container = this.getContainer();
        if (!container) {
            console.error('[POSCart] Target items table body (#itemsContainer) not found in DOM.');
            return;
        }

        if (this.items.length === 0) {
            this.items.push(this.createEmptyItem());
        }

        container.innerHTML = '';

        this.items.forEach((item, idx) => {
            const qty = Math.max(1, parseFloat(item.quantity) || 1);
            const rate = Math.max(0, parseFloat(item.unit_price) || 0);
            const gross = qty * rate;

            let lineDisc = 0;
            if (item.is_discountable !== false) {
                const discVal = Math.max(0, parseFloat(item.discount_value) || 0);
                if (item.discount_type === 'PERCENTAGE') {
                    lineDisc = gross * (Math.min(100, discVal) / 100);
                } else {
                    lineDisc = Math.min(gross, discVal);
                }
            }

            const netLine = Math.max(0, gross - lineDisc);
            const primaryImei = (item.imei_1 || item.imei_number || '').trim();
            const isPhone = Boolean(item.requires_imei);

            const tr = document.createElement('tr');
            tr.className = 'cart-item-row';
            tr.id = `item-row-${idx + 1}`;
            tr.dataset.index = idx;

            // Optional IMEI pill ONLY rendered for Mobile Phone Sets (never accessories/spare parts)
            let imeiBarHtml = '';
            if (isPhone) {
                const hasImei = Boolean(primaryImei);
                const pillClass = hasImei ? 'btn-imei-pill added' : 'btn-imei-pill';
                const pillLabel = hasImei
                    ? `IMEI Added: ${escapeHtml(primaryImei)}`
                    : 'IMEI Missing (0/1) - Optional';
                imeiBarHtml = `
                    <div class="imei-inline-bar">
                        <button type="button" class="${pillClass}" data-index="${idx}" title="Click to scan or select IMEI (optional)">
                            <i class="fas fa-barcode"></i> ${pillLabel}
                        </button>
                    </div>
                `;
            }

            tr.innerHTML = `
                <td class="col-sn">${idx + 1}</td>
                <td class="col-product">
                    <input type="hidden" class="row-product-id" value="${item.product_id || ''}">
                    <input type="text"
                           class="tbl-input product-name-input"
                           value="${escapeHtml(item.name)}"
                           placeholder="Type product name or scan IMEI..."
                           autocomplete="off">
                    ${imeiBarHtml}
                </td>
                <td class="col-qty">
                    <input type="number"
                           class="tbl-input calc-qty cart-qty-input font-mono text-center"
                           value="${qty}"
                           min="1"
                           step="any">
                </td>
                <td class="col-rate">
                    <input type="number"
                           step="0.01"
                           min="0"
                           class="tbl-input calc-rate cart-price-input font-mono text-end"
                           value="${rate.toFixed(2)}">
                </td>
                <td class="col-amount">
                    <input type="text"
                           class="tbl-input tbl-input-readonly calc-amount row-gross-amount font-mono text-end"
                           value="${formatNumberPlain(gross)}"
                           readonly>
                </td>
                <td class="col-discount">
                    <div class="row-disc-box">
                        <div class="btn-group btn-group-sm item-disc-toggle-group" role="group">
                            <button type="button"
                                    class="btn btn-sm btn-outline-secondary ${item.discount_type !== 'AMOUNT' ? 'active' : ''} item-disc-mode-btn"
                                    data-index="${idx}"
                                    data-mode="PERCENTAGE">%</button>
                            <button type="button"
                                    class="btn btn-sm btn-outline-secondary ${item.discount_type === 'AMOUNT' ? 'active' : ''} item-disc-mode-btn"
                                    data-index="${idx}"
                                    data-mode="AMOUNT">Rs.</button>
                        </div>
                        <input type="number"
                               step="any"
                               min="0"
                               ${item.discount_type !== 'AMOUNT' ? 'max="100"' : `max="${gross}"`}
                               class="tbl-input calc-discount cart-disc-input font-mono text-end"
                               value="${item.discount_value || 0}"
                               placeholder="0"
                               autocomplete="off">
                    </div>
                </td>
                <td class="col-tax">
                    <select class="tbl-select calc-tax cart-tax-select">
                        <option value="13%" ${item.tax_type === '13%' ? 'selected' : ''}>13%</option>
                        <option value="No" ${item.tax_type === 'No' ? 'selected' : ''}>No</option>
                    </select>
                </td>
                <td class="col-net">
                    <input type="text"
                           class="tbl-input tbl-net-input calc-net row-net-amount font-mono text-end"
                           value="${formatNumberPlain(netLine)}"
                           readonly>
                </td>
                <td class="col-del">
                    <button type="button" class="btn-row-del cart-remove-btn" title="Remove row">&times;</button>
                </td>
            `;

            container.appendChild(tr);
        });

        this.updateMissingImeiBanner();
        this.recalculateTotals();
    }
}

// ============================================================================
// 4. TRADE-IN / BUY-BACK VOUCHER ATTACHMENT MANAGER
// ============================================================================
class POSTradeInManager {
    constructor(engine) {
        this.engine = engine;
        this.voucherId = null;
        this.voucherNumber = '';
        this.creditAmount = 0;
        this.tradeInDetails = null;
        this.selectedVoucherObj = null;

        this.row = document.getElementById('posTradeInRow');
        this.text = document.getElementById('posTradeInText');
        this.tag = document.getElementById('posTradeInTag');

        this.initExchangeModalEvents();
    }

    getCreditAmount() {
        return this.creditAmount;
    }

    initExchangeModalEvents() {
        const searchInput = document.getElementById('tradeInVoucherSearchInput');
        const browseBtn = document.getElementById('btnBrowseAvailableVouchers');
        const clearBtn = document.getElementById('clearTradeInSearchBtn');
        const dropdown = document.getElementById('tradeInSearchResultsDropdown');
        const applyBtn = document.getElementById('applyTradeInVoucherBtn');
        const detachBtn = document.getElementById('btnDetachTradeInVoucher');
        const modalEl = document.getElementById('exchangeModal');

        if (!modalEl) return;

        let debounce = null;

        const searchVouchers = async (q = '') => {
            if (!dropdown) return;
            dropdown.style.display = 'block';
            dropdown.innerHTML = '<div class="list-group-item text-center text-muted fs-xs py-2"><i class="fas fa-spinner fa-spin me-1"></i> Searching vouchers...</div>';

            try {
                const url = `/sales/api/trade-in/lookup/?q=${encodeURIComponent(q)}`;
                const resp = await fetch(url);
                const data = await resp.json();
                const results = data.results || [];

                if (results.length === 0) {
                    dropdown.innerHTML = '<div class="list-group-item text-center text-muted fs-xs py-2">No active Trade-In vouchers found.</div>';
                    return;
                }

                dropdown.innerHTML = results.map((v, idx) => `
                    <button type="button" class="list-group-item list-group-item-action py-2 px-3 d-flex justify-content-between align-items-center tradein-res-item" data-idx="${idx}">
                        <div>
                            <strong class="font-mono text-primary fs-xs">${escapeHtml(v.voucher_number)}</strong>
                            <div class="fs-2xs text-dark">${escapeHtml(v.brand_name)} ${escapeHtml(v.model_name)} &bull; IMEI: <span class="font-mono">${escapeHtml(v.imei_1)}</span></div>
                            <div class="fs-2xs text-muted">${escapeHtml(v.customer_name || '')} ${v.customer_phone ? `(${escapeHtml(v.customer_phone)})` : ''}</div>
                        </div>
                        <div class="text-end font-mono fw-bold text-danger fs-xs">
                            Rs. ${formatNumberPlain(v.final_trade_in_value)}
                        </div>
                    </button>
                `).join('');

                dropdown.querySelectorAll('.tradein-res-item').forEach(btn => {
                    btn.addEventListener('click', () => {
                        const v = results[parseInt(btn.dataset.idx, 10)];
                        if (v) {
                            this.previewVoucher(v);
                            dropdown.style.display = 'none';
                        }
                    });
                });
            } catch (err) {
                dropdown.innerHTML = '<div class="list-group-item text-center text-danger fs-xs py-2">Error searching trade-in vouchers.</div>';
            }
        };

        if (searchInput) {
            searchInput.addEventListener('input', () => {
                const q = searchInput.value.trim();
                if (clearBtn) clearBtn.style.display = q ? 'inline-block' : 'none';
                clearTimeout(debounce);
                debounce = setTimeout(() => searchVouchers(q), 220);
            });
        }

        if (clearBtn && searchInput) {
            clearBtn.addEventListener('click', () => {
                searchInput.value = '';
                clearBtn.style.display = 'none';
                if (dropdown) dropdown.style.display = 'none';
            });
        }

        if (browseBtn) {
            browseBtn.addEventListener('click', () => searchVouchers(''));
        }

        if (applyBtn) {
            applyBtn.addEventListener('click', () => {
                if (!this.selectedVoucherObj) return;
                const v = this.selectedVoucherObj;
                this.voucherId = v.id;
                this.voucherNumber = v.voucher_number;
                this.creditAmount = parseFloat(v.final_trade_in_value || 0);
                this.tradeInDetails = { model: `${v.brand_name || ''} ${v.model_name || ''}`.trim(), value: this.creditAmount };

                const tradeInInp = document.getElementById('trade-in-input');
                if (tradeInInp) tradeInInp.value = this.creditAmount.toFixed(2);
                if (this.row) this.row.style.display = 'block';
                if (this.tag) this.tag.textContent = `${this.voucherNumber} (${this.tradeInDetails.model})`;

                const modalInst = typeof bootstrap !== 'undefined' ? bootstrap.Modal.getInstance(modalEl) : null;
                if (modalInst) modalInst.hide();

                this.engine.cart.recalculateTotals();
                this.engine.showNotification(`Trade-In voucher ${this.voucherNumber} applied (-Rs. ${this.creditAmount.toFixed(2)}).`, 'success');
            });
        }

        if (detachBtn) {
            detachBtn.addEventListener('click', () => {
                this.selectedVoucherObj = null;
                const card = document.getElementById('selectedVoucherCard');
                if (card) card.classList.add('d-none');
                if (applyBtn) applyBtn.disabled = true;
                this.remove();
            });
        }
    }

    previewVoucher(v) {
        this.selectedVoucherObj = v;
        const card = document.getElementById('selectedVoucherCard');
        const applyBtn = document.getElementById('applyTradeInVoucherBtn');

        if (document.getElementById('dispVoucherNumber')) document.getElementById('dispVoucherNumber').textContent = v.voucher_number;
        if (document.getElementById('dispConditionGrade')) document.getElementById('dispConditionGrade').textContent = v.condition_grade_display || v.recommended_condition_grade || '';
        if (document.getElementById('dispMdmsBadge')) document.getElementById('dispMdmsBadge').textContent = v.mdms_status || 'MDMS';
        if (document.getElementById('dispDeviceModel')) document.getElementById('dispDeviceModel').textContent = `${v.brand_name || ''} ${v.model_name || ''}`.trim();
        if (document.getElementById('dispDeviceSpecs')) document.getElementById('dispDeviceSpecs').textContent = `${v.storage_capacity || ''} ${v.color_variant || ''}`.trim();
        if (document.getElementById('dispCustomerName')) document.getElementById('dispCustomerName').textContent = v.customer_name || 'Walk-in';
        if (document.getElementById('dispCustomerPhone')) document.getElementById('dispCustomerPhone').textContent = v.customer_phone || '-';
        if (document.getElementById('dispDeviceImei')) document.getElementById('dispDeviceImei').textContent = v.imei_1 || '-';
        if (document.getElementById('dispTradeInAmount')) document.getElementById('dispTradeInAmount').textContent = formatCurrencyNPR(v.final_trade_in_value);

        if (card) card.classList.remove('d-none');
        if (applyBtn) applyBtn.disabled = false;
    }

    setDirectExchange(modelName, value) {
        this.voucherId = null;
        this.voucherNumber = 'EXCHANGE-DIRECT';
        this.creditAmount = Math.max(0, parseFloat(value) || 0);
        this.tradeInDetails = { model: modelName, value: this.creditAmount };
        const tradeInInp = document.getElementById('trade-in-input');
        if (tradeInInp) tradeInInp.value = this.creditAmount.toFixed(2);
        if (this.row) this.row.style.display = this.creditAmount > 0 ? 'block' : 'none';
        this.engine.cart.recalculateTotals();
    }

    async attachByVoucherNumber(voucherNum) {
        if (!voucherNum || voucherNum.trim() === '') return;
        try {
            const resp = await fetch(`/sales/api/trade-in/lookup/?voucher=${encodeURIComponent(voucherNum.trim())}`);
            if (!resp.ok) {
                const errData = await resp.json();
                this.engine.showNotification(errData.error || 'Trade-in voucher not found.', 'danger');
                return;
            }
            const data = await resp.json();
            const voucher = data.voucher || (Array.isArray(data.results) ? data.results[0] : data);

            this.voucherId = voucher.id;
            this.voucherNumber = voucher.voucher_number;
            this.creditAmount = parseFloat(voucher.final_trade_in_value || voucher.amount || 0);
            this.tradeInDetails = { model: `${voucher.brand_name || ''} ${voucher.model_name || ''}`.trim(), value: this.creditAmount };

            const tradeInInp = document.getElementById('trade-in-input');
            if (tradeInInp) tradeInInp.value = this.creditAmount.toFixed(2);
            if (this.row) this.row.style.display = 'block';
            if (this.tag) this.tag.textContent = `${this.voucherNumber} (${this.tradeInDetails.model})`;

            this.engine.showNotification(`Trade-In voucher ${this.voucherNumber} attached (Credit: Rs. ${this.creditAmount.toFixed(2)}).`, 'success');
            this.engine.cart.recalculateTotals();
        } catch (err) {
            console.error('[POSTradeInManager] Error attaching voucher:', err);
            this.engine.showNotification('Failed to look up trade-in voucher.', 'danger');
        }
    }

    remove() {
        this.voucherId = null;
        this.voucherNumber = '';
        this.creditAmount = 0;
        this.tradeInDetails = null;
        const tradeInInp = document.getElementById('trade-in-input');
        if (tradeInInp) tradeInInp.value = '0.00';
        if (this.row) this.row.style.display = 'none';
        if (this.tag) this.tag.textContent = '';
        this.engine.cart.recalculateTotals();
    }
}

// ============================================================================
// 5. PARKED BILL / HOLD CART MANAGER MODULE (F9 / F10)
// ============================================================================
class POSHoldCartManager {
    constructor(engine) {
        this.engine = engine;
        this.apiUrl = '/pos/api/hold-carts/';
        this.holdBtn = document.getElementById('posHoldCartBtn');
        this.modalEl = document.getElementById('holdBillsModal');
        this.tableBody = document.getElementById('heldCartsTableBody');

        this.initEvents();
    }

    initEvents() {
        if (this.holdBtn) {
            this.holdBtn.addEventListener('click', () => this.holdCurrentCart());
        }

        if (this.tableBody) {
            this.tableBody.addEventListener('click', (e) => {
                const recallBtn = e.target.closest('.recall-held-cart-btn');
                if (recallBtn) {
                    const ref = recallBtn.dataset.holdRef;
                    this.recallCart(ref);
                    return;
                }

                const deleteBtn = e.target.closest('.delete-held-cart-btn');
                if (deleteBtn) {
                    const ref = deleteBtn.dataset.holdRef;
                    this.deleteHeldCart(ref);
                }
            });
        }
    }

    async holdCurrentCart() {
        const validItems = this.engine.cart.getValidBillItems();
        if (validItems.length === 0) {
            this.engine.showNotification('Cannot hold an empty bill.', 'warning');
            return;
        }

        const totals = this.engine.cart.recalculateTotals();
        const customerName = document.getElementById('posCustomerInput')?.value.trim() || 'Walk-in Customer';
        const customerPhone = document.getElementById('posCustomerMobileInput')?.value.trim() || '';
        const customerPan = document.getElementById('posCustomerPanInput')?.value.trim() || '';
        const notes = prompt('Enter a short note for this held bill (optional):') || 'Held at counter';

        const serializedItems = validItems.map(item => ({
            product_id: item.product_id,
            name: item.name,
            quantity: item.quantity,
            unit_price: item.unit_price,
            discount_type: item.discount_type || 'PERCENTAGE',
            discount_value: item.discount_value || 0,
            discount_input_value: item.discount_value || 0,
            discount_percent: item.discount_percent || 0,
            tax_type: item.tax_type || '13%',
            tax_pricing_type: item.tax_pricing_type || this.engine.cart.taxMode || 'INCLUSIVE',
            requires_imei: Boolean(item.requires_imei),
            imei_1: item.imei_1 || '',
            imei_2: item.imei_2 || '',
            is_repair_service: Boolean(item.is_repair_service),
            repair_ticket_id: item.repair_ticket_id || null
        }));

        const tradeInDeduction = parseFloat(document.getElementById('trade-in-input')?.value) || 0;
        const effectiveBillDateBs = this.engine.getEffectiveBillDateBs();

        const payload = {
            cart: serializedItems,
            subtotal: totals.subTotal,
            customer_name: customerName,
            customer_phone: customerPhone,
            customer_pan: customerPan,
            bill_date_bs: effectiveBillDateBs || '',
            bill_type: this.engine.billType || 'SALES',
            tax_mode: this.engine.cart.taxMode || 'INCLUSIVE',
            tax_pricing_type: this.engine.cart.taxMode || 'INCLUSIVE',
            bill_discount_type: this.engine.cart.billDiscountType,
            bill_discount_input_value: this.engine.cart.billDiscountValue,
            bill_discount_value: this.engine.cart.billDiscountValue,
            bill_discount_amount: totals.billDiscountAmt,
            bill_discount_percent: totals.billDiscountPercent,
            discount_percent: totals.billDiscountPercent,
            trade_in_voucher_id: this.engine.tradeInManager ? this.engine.tradeInManager.voucherId : null,
            trade_in_credit_amount: tradeInDeduction,
            notes: notes
        };

        try {
            const resp = await fetch(this.apiUrl, {
                method: 'POST',
                headers: {
                    'Content-Type': 'application/json',
                    'X-CSRFToken': getCsrfToken()
                },
                body: JSON.stringify(payload)
            });

            const data = await resp.json();
            if (resp.ok && data.status === 'success') {
                this.engine.showNotification(`Bill parked successfully (${data.hold_reference}).`, 'success');
                this.engine.cart.clear();
                this.engine.customerManager.clearCustomer(true);
            } else {
                this.engine.showNotification(data.error || 'Failed to hold bill.', 'danger');
            }
        } catch (err) {
            console.error('[POSHoldCartManager] Hold error:', err);
            this.engine.showNotification('Network error while holding bill.', 'danger');
        }
    }

    async openRecallModal() {
        const modalDom = document.getElementById('holdBillsModal') || this.modalEl;
        if (!modalDom || typeof bootstrap === 'undefined') return;
        const modal = bootstrap.Modal.getOrCreateInstance(modalDom);
        modal.show();
        await this.loadHeldCarts();
    }

    async loadHeldCarts() {
        if (!this.tableBody) return;
        this.tableBody.innerHTML = `
            <tr>
                <td colspan="6" class="text-center py-4 text-muted">
                    <span class="spinner-border spinner-border-sm me-2" style="color: #0d9488;"></span> Loading parked bills...
                </td>
            </tr>
        `;

        try {
            const resp = await fetch(this.apiUrl);
            if (!resp.ok) throw new Error('Failed to fetch held bills');
            const data = await resp.json();
            const carts = data.held_carts || [];

            if (carts.length === 0) {
                this.tableBody.innerHTML = `
                    <tr>
                        <td colspan="6" class="text-center py-4 text-muted">
                            <i class="fas fa-pause-circle fs-3 d-block mb-2 opacity-25"></i>
                            No parked bills currently on hold.
                        </td>
                    </tr>
                `;
                return;
            }

            this.tableBody.innerHTML = carts.map(c => {
                const itemCount = (c.cart_payload && c.cart_payload.items) ? c.cart_payload.items.length : 0;
                const createdTime = c.created_at ? new Date(c.created_at).toLocaleTimeString([], { hour: '2-digit', minute: '2-digit' }) : '-';

                return `
                    <tr>
                        <td class="ps-4 font-mono fw-bold text-primary">${escapeHtml(c.hold_reference)}</td>
                        <td>
                            <strong>${escapeHtml(c.customer_name || 'Walk-in')}</strong>
                            ${c.customer_phone ? `<small class="text-muted d-block font-mono">${escapeHtml(c.customer_phone)}</small>` : ''}
                        </td>
                        <td><span class="badge bg-light text-dark border">${itemCount} Items</span></td>
                        <td class="font-mono fw-bold">Rs. ${parseFloat(c.subtotal || 0).toFixed(2)}</td>
                        <td class="text-muted fs-xs">${createdTime}</td>
                        <td class="text-end pe-4">
                            <button type="button" class="btn btn-primary btn-sm rounded-pill px-3 recall-held-cart-btn me-1" data-hold-ref="${escapeHtml(c.hold_reference)}">
                                <i class="fas fa-play me-1"></i> Recall
                            </button>
                            <button type="button" class="btn btn-outline-danger btn-sm rounded-circle p-1 delete-held-cart-btn" data-hold-ref="${escapeHtml(c.hold_reference)}" title="Discard">
                                <i class="fas fa-trash-can"></i>
                            </button>
                        </td>
                    </tr>
                `;
            }).join('');
        } catch (err) {
            this.tableBody.innerHTML = `
                <tr>
                    <td colspan="6" class="text-center py-4 text-danger">
                        <i class="fas fa-exclamation-triangle me-1"></i> Error loading held bills.
                    </td>
                </tr>
            `;
        }
    }

    async recallCart(reference) {
        try {
            const resp = await fetch(`${this.apiUrl}${encodeURIComponent(reference)}/`);
            if (!resp.ok) {
                this.engine.showNotification('Could not retrieve parked bill.', 'danger');
                return;
            }
            const data = await resp.json();
            const items = (data.cart_payload && data.cart_payload.items) ? data.cart_payload.items : [];

            if (items.length > 0) {
                this.engine.cart.clear(false);

                const recalledTaxMode = (data.cart_payload && (data.cart_payload.tax_mode || data.cart_payload.tax_pricing_type)) || data.tax_mode || 'INCLUSIVE';
                this.engine.cart.taxMode = recalledTaxMode;

                items.forEach(item => {
                    this.engine.cart.addItem({
                        ...item,
                        unit_price: item.unit_price || item.price || 0,
                        discount_value: item.discount_value || item.discount_amount || 0,
                        tax_type: item.tax_type || (item.tax_pricing_type === 'EXEMPT' ? 'No' : '13%'),
                        tax_pricing_type: item.tax_pricing_type || this.engine.cart.taxMode
                    });
                });

                this.engine.cart.syncTaxModeUI();

                const recalledBsDate = (data.cart_payload && data.cart_payload.bill_date_bs) || data.bill_date_bs || '';
                if (recalledBsDate) {
                    this.engine.setCustomBillDateBs(recalledBsDate);
                } else {
                    this.engine.resetBillDateToToday();
                }

                const recalledBillType = (data.cart_payload && data.cart_payload.bill_type) || data.bill_type || 'SALES';
                this.engine.setBillType(recalledBillType);

                const billDiscType = (data.cart_payload && data.cart_payload.bill_discount_type) || data.bill_discount_type || 'PERCENTAGE';
                const billDiscVal = (data.cart_payload && data.cart_payload.bill_discount_value !== undefined)
                    ? data.cart_payload.bill_discount_value
                    : (data.bill_discount_value !== undefined ? data.bill_discount_value : (data.discount_percent || 0));

                this.engine.cart.billDiscountType = (billDiscType === 'AMOUNT' || billDiscType === 'FIXED') ? 'AMOUNT' : 'PERCENTAGE';
                this.engine.cart.billDiscountValue = parseFloat(billDiscVal) || 0;
                if (this.engine.cart.billDiscountInput) {
                    this.engine.cart.billDiscountInput.value = this.engine.cart.billDiscountValue;
                }
                this.engine.cart.syncBillDiscountUI();

                if (data.customer_name && data.customer_name !== 'Walk-in' && data.customer_name !== 'Walk-in Customer') {
                    const custInput = document.getElementById('posCustomerInput');
                    if (custInput) custInput.value = data.customer_name;
                    if (data.customer_phone) {
                        const mobInput = document.getElementById('posCustomerMobileInput');
                        if (mobInput) mobInput.value = data.customer_phone;
                    }
                    if (data.customer_pan) {
                        const panInput = document.getElementById('posCustomerPanInput');
                        if (panInput) panInput.value = data.customer_pan;
                    }
                }

                await fetch(`${this.apiUrl}${encodeURIComponent(reference)}/`, {
                    method: 'DELETE',
                    headers: { 'X-CSRFToken': getCsrfToken() }
                });

                const modalDom = document.getElementById('holdBillsModal') || this.modalEl;
                if (modalDom && typeof bootstrap !== 'undefined') {
                    const modal = bootstrap.Modal.getInstance(modalDom);
                    if (modal) modal.hide();
                }

                this.engine.cart.render();
                this.engine.showNotification(`Restored held bill ${reference}.`, 'success');
            }
        } catch (err) {
            console.error('[POSHoldCartManager] Recall error:', err);
            this.engine.showNotification('Error restoring bill.', 'danger');
        }
    }

    async deleteHeldCart(reference) {
        if (!confirm(`Permanently delete held bill ${reference}?`)) return;
        try {
            const resp = await fetch(`${this.apiUrl}${encodeURIComponent(reference)}/`, {
                method: 'DELETE',
                headers: { 'X-CSRFToken': getCsrfToken() }
            });
            if (resp.ok) {
                this.engine.showNotification(`Deleted held bill ${reference}.`, 'info');
                await this.loadHeldCarts();
            }
        } catch (err) {
            this.engine.showNotification('Error deleting bill.', 'danger');
        }
    }
}

// ============================================================================
// 6. CHECKOUT, NON-BLOCKING IMEI CHECK, PIN OVERRIDE & PAYMENTS
// ============================================================================
class POSCheckout {
    constructor(engine) {
        this.engine = engine;
        this.checkoutApiUrl = '/sales/api/checkout/';
        this.isProcessing = false;
        this.managerPin = null;
        this.pendingSubmitAction = null;

        this.initMissingImeiModal();
    }

    initMissingImeiModal() {
        const proceedBtn = document.getElementById('proceedCreateBillWithoutImeiBtn');
        const enterBtn = document.getElementById('enterImeisNowBtn');
        const modalEl = document.getElementById('missingImeiNoticeModal');

        if (proceedBtn) {
            proceedBtn.addEventListener('click', async () => {
                if (modalEl && typeof bootstrap !== 'undefined') {
                    const inst = bootstrap.Modal.getInstance(modalEl);
                    if (inst) inst.hide();
                }
                if (typeof this.pendingSubmitAction === 'function') {
                    const fn = this.pendingSubmitAction;
                    this.pendingSubmitAction = null;
                    await fn(true);
                }
            });
        }

        if (enterBtn) {
            enterBtn.addEventListener('click', () => {
                this.pendingSubmitAction = null;
                const firstMissingIdx = this.engine.cart.items.findIndex(
                    item => (item.product_id || (item.name && item.name.trim())) && item.requires_imei === true && !(item.imei_1 || '').trim()
                );
                if (firstMissingIdx >= 0) {
                    setTimeout(() => this.engine.cart.openImeiModalForRow(firstMissingIdx), 200);
                }
            });
        }
    }

    checkMobileImeiBeforeSubmit(retryFn) {
        const missingPhones = this.engine.cart.getPhonesMissingImei();
        if (missingPhones.length === 0) return true;

        const modalEl = document.getElementById('missingImeiNoticeModal');
        const listEl = document.getElementById('missingImeiPhoneList');
        if (!modalEl || typeof bootstrap === 'undefined') {
            return true;
        }

        if (listEl) {
            listEl.innerHTML = missingPhones.map(p => `<li>${escapeHtml(p.name)} (Qty: ${p.quantity})</li>`).join('');
        }
        this.pendingSubmitAction = retryFn;
        bootstrap.Modal.getOrCreateInstance(modalEl).show();
        return false;
    }

    setButtonsDisabled(disabled) {
        this.isProcessing = disabled;
        const createBtn = document.getElementById('posCreateBillBtn');
        const cancelBtn = document.getElementById('posCancelBillBtn');
        const splitBtn = document.getElementById('posSplitPaymentBtn');
        const confirmSplitBtn = document.getElementById('confirmSplitPaymentBtn');

        if (createBtn) {
            createBtn.disabled = disabled;
            createBtn.innerHTML = disabled
                ? '<i class="fas fa-spinner fa-spin me-1"></i> Creating Bill...'
                : '<i class="fas fa-check-circle me-1"></i> Create Bill';
        }
        if (cancelBtn) cancelBtn.disabled = disabled;
        if (splitBtn) splitBtn.disabled = disabled;
        if (confirmSplitBtn) {
            confirmSplitBtn.disabled = disabled;
            confirmSplitBtn.innerHTML = disabled
                ? '<i class="fas fa-spinner fa-spin me-2"></i> Finalizing...'
                : '<i class="fas fa-check-circle me-1"></i> Finalize Split Payment';
        }
    }

    promptForManagerPin(reason = 'Supervisor authorization PIN is required.') {
        return new Promise((resolve) => {
            const modalEl = document.getElementById('posManagerPinModal');
            const reasonEl = document.getElementById('posPinModalReasonText');
            const pinInput = document.getElementById('posManagerPinInput');
            const submitBtn = document.getElementById('submitManagerPinBtn');

            if (!modalEl || !pinInput || !submitBtn || typeof bootstrap === 'undefined') {
                const raw = prompt(reason);
                resolve(raw ? raw.trim() : null);
                return;
            }

            if (reasonEl) reasonEl.textContent = reason;
            pinInput.value = '';
            const errAlert = document.getElementById('posPinErrorAlert');
            if (errAlert) errAlert.classList.add('d-none');

            const modalInst = bootstrap.Modal.getOrCreateInstance(modalEl);
            let resolved = false;

            const cleanup = () => {
                submitBtn.removeEventListener('click', onSubmit);
                pinInput.removeEventListener('keydown', onKeydown);
                modalEl.removeEventListener('hidden.bs.modal', onHidden);
            };

            const onSubmit = () => {
                const val = pinInput.value.trim();
                if (!val) {
                    if (errAlert) {
                        errAlert.textContent = 'Please enter a valid PIN.';
                        errAlert.classList.remove('d-none');
                    }
                    return;
                }
                resolved = true;
                cleanup();
                modalInst.hide();
                resolve(val);
            };

            const onKeydown = (e) => {
                if (e.key === 'Enter') {
                    e.preventDefault();
                    onSubmit();
                }
            };

            const onHidden = () => {
                if (!resolved) {
                    cleanup();
                    resolve(null);
                }
            };

            submitBtn.addEventListener('click', onSubmit);
            pinInput.addEventListener('keydown', onKeydown);
            modalEl.addEventListener('hidden.bs.modal', onHidden);

            modalInst.show();
            setTimeout(() => pinInput.focus(), 250);
        });
    }

    async processCreateBill(confirmIncompleteImei = false) {
        if (this.isProcessing) return;

        const validItems = this.engine.cart.getValidBillItems();
        if (validItems.length === 0) {
            this.engine.showNotification('Bill is empty. Scan barcodes or select a product in Row 1.', 'warning');
            return;
        }

        if (!confirmIncompleteImei) {
            const ok = this.checkMobileImeiBeforeSubmit((confirmed) => this.processCreateBill(confirmed));
            if (!ok) return;
        }

        const totals = this.engine.cart.recalculateTotals();
        const grandTotal = totals.grandTotal;

        const cashInputEl = document.getElementById('posCashAmountInput') || document.getElementById('cashPaidInput');
        const creditInputEl = document.getElementById('posCreditAmountInput') || document.getElementById('creditAmountInput');
        const payByChequeEl = document.getElementById('posPayByChequeToggle');
        const chequeNoEl = document.getElementById('posChequeNoInput');
        const chequeDateEl = document.getElementById('posChequeDateInput');

        let paidAmt = cashInputEl ? (parseFloat(cashInputEl.value) || 0) : grandTotal;
        let creditAmt = creditInputEl ? (parseFloat(creditInputEl.value) || 0) : 0;

        if (!this.engine.paymentManuallyEdited && cashInputEl && creditInputEl) {
            paidAmt = grandTotal;
            creditAmt = 0;
        }

        const totalAllocated = paidAmt + creditAmt;
        if (grandTotal > 0 && Math.abs(totalAllocated - grandTotal) > 0.05) {
            this.engine.showNotification(
                `Cash/Paid (Rs. ${paidAmt.toFixed(2)}) + Credit (Rs. ${creditAmt.toFixed(2)}) must equal Total (Rs. ${grandTotal.toFixed(2)}).`,
                'danger'
            );
            POSAudioSynthesizer.play('error');
            return;
        }

        if (creditAmt > 0) {
            const custName = document.getElementById('posCustomerInput')?.value.trim() || '';
            const custId = document.getElementById('posCustomerId')?.value || (this.engine.cart.customer ? this.engine.cart.customer.id : null);
            const isAnonymous = !custId && (!custName || custName.toLowerCase() === 'walk-in customer' || custName.toLowerCase() === 'walk-in' || custName === '-');
            if (isAnonymous) {
                this.engine.showNotification('Credit sales (Udhaari) strictly require selecting or adding a customer.', 'danger');
                POSAudioSynthesizer.play('error');
                document.getElementById('posCustomerInput')?.focus();
                return;
            }
        }

        const isCheque = Boolean(payByChequeEl && payByChequeEl.checked);
        const chequeNo = (chequeNoEl?.value || '').trim();
        const chequeDate = (chequeDateEl?.value || '').trim();

        if (isCheque && paidAmt > 0 && !chequeNo) {
            this.engine.showNotification('Please enter the Cheque Number for cheque payment.', 'warning');
            chequeNoEl?.focus();
            return;
        }

        const payments = [];
        let payModeLabel = 'CASH (नगद)';

        if (paidAmt > 0) {
            if (isCheque) {
                const refText = `Cheque #${chequeNo}${chequeDate ? ` (${chequeDate})` : ''}`;
                payments.push({ mode: 'BANK_TRANSFER', amount: paidAmt, transaction_ref: refText });
                payModeLabel = creditAmt > 0 ? 'CHEQUE + CREDIT' : `CHEQUE (${chequeNo})`;
            } else {
                payments.push({ mode: 'CASH', amount: paidAmt, transaction_ref: '' });
                payModeLabel = creditAmt > 0 ? 'CASH + CREDIT' : 'CASH (नगद)';
            }
        }

        if (creditAmt > 0) {
            payments.push({ mode: 'CREDIT', amount: creditAmt, transaction_ref: 'UDHAARI' });
            if (paidAmt <= 0) payModeLabel = 'CREDIT (उधारो)';
        }

        const payload = this.buildPayload(payments, confirmIncompleteImei);
        this.setButtonsDisabled(true);
        await this.executeSubmit(payload, payModeLabel);
    }

    async processDirectCash(confirmIncompleteImei = false) {
        if (this.isProcessing) return;

        const validItems = this.engine.cart.getValidBillItems();
        if (validItems.length === 0) {
            this.engine.showNotification('Bill is empty. Scan barcodes or add items before checkout.', 'warning');
            return;
        }

        if (!confirmIncompleteImei) {
            const ok = this.checkMobileImeiBeforeSubmit((confirmed) => this.processDirectCash(confirmed));
            if (!ok) return;
        }

        const totals = this.engine.cart.recalculateTotals();
        const payload = this.buildPayload([{ mode: 'CASH', amount: totals.grandTotal, transaction_ref: '' }], confirmIncompleteImei);

        this.setButtonsDisabled(true);
        await this.executeSubmit(payload, 'CASH (नगद)');
    }

    async processCreditCheckout(confirmIncompleteImei = false) {
        if (this.isProcessing) return;

        const validItems = this.engine.cart.getValidBillItems();
        if (validItems.length === 0) {
            this.engine.showNotification('Bill is empty.', 'warning');
            return;
        }

        const custName = document.getElementById('posCustomerInput')?.value.trim() || '';
        const custId = document.getElementById('posCustomerId')?.value || (this.engine.cart.customer ? this.engine.cart.customer.id : null);

        if (!custId && (!custName || custName.toLowerCase() === 'walk-in customer' || custName.toLowerCase() === 'walk-in' || custName === '-')) {
            this.engine.showNotification('Credit sales (Udhaari) strictly require a registered customer profile.', 'danger');
            POSAudioSynthesizer.play('error');
            document.getElementById('posCustomerInput')?.focus();
            return;
        }

        if (!confirmIncompleteImei) {
            const ok = this.checkMobileImeiBeforeSubmit((confirmed) => this.processCreditCheckout(confirmed));
            if (!ok) return;
        }

        const totals = this.engine.cart.recalculateTotals();
        const payload = this.buildPayload([{ mode: 'CREDIT', amount: totals.grandTotal, transaction_ref: 'UDHAARI' }], confirmIncompleteImei);
        this.setButtonsDisabled(true);
        await this.executeSubmit(payload, 'CREDIT (उधारो)');
    }

    async processSplitCheckout(confirmIncompleteImei = false) {
        if (this.isProcessing) return;

        const validItems = this.engine.cart.getValidBillItems();
        if (validItems.length === 0) {
            this.engine.showNotification('Bill is empty. Add items before checking out.', 'warning');
            return;
        }

        if (!confirmIncompleteImei) {
            const ok = this.checkMobileImeiBeforeSubmit((confirmed) => this.processSplitCheckout(confirmed));
            if (!ok) return;
        }

        const totals = this.engine.cart.recalculateTotals();
        const grandTotal = totals.grandTotal;

        const cash = parseFloat(document.getElementById('splitCashAmt')?.value) || 0;
        const credit = parseFloat(document.getElementById('splitCreditAmt')?.value) || 0;
        const fonepay = parseFloat(document.getElementById('splitFonepayAmt')?.value) || 0;
        const fonepayRef = (document.getElementById('splitFonepayRef')?.value || '').trim();
        const esewa = parseFloat(document.getElementById('splitEsewaAmt')?.value) || 0;
        const esewaRef = (document.getElementById('splitEsewaRef')?.value || '').trim();
        const khalti = parseFloat(document.getElementById('splitKhaltiAmt')?.value) || 0;
        const khaltiRef = (document.getElementById('splitKhaltiRef')?.value || '').trim();
        const card = parseFloat(document.getElementById('splitCardAmt')?.value) || 0;
        const cardRef = (document.getElementById('splitCardRef')?.value || '').trim();
        const bank = parseFloat(document.getElementById('splitBankAmt')?.value) || 0;
        const bankRef = (document.getElementById('splitBankRef')?.value || '').trim();

        const payments = [];
        if (cash > 0) payments.push({ mode: 'CASH', amount: cash, transaction_ref: '' });
        if (fonepay > 0) payments.push({ mode: 'FONEPAY', amount: fonepay, transaction_ref: fonepayRef });
        if (esewa > 0) payments.push({ mode: 'ESEWA', amount: esewa, transaction_ref: esewaRef });
        if (khalti > 0) payments.push({ mode: 'KHALTI', amount: khalti, transaction_ref: khaltiRef });
        if (card > 0) payments.push({ mode: 'CARD', amount: card, transaction_ref: cardRef });
        if (bank > 0) payments.push({ mode: 'BANK_TRANSFER', amount: bank, transaction_ref: bankRef });
        if (credit > 0) payments.push({ mode: 'CREDIT', amount: credit, transaction_ref: 'UDHAARI' });

        const totalTendered = cash + fonepay + esewa + khalti + card + bank + credit;

        if (Math.abs(totalTendered - grandTotal) > 0.05) {
            const diff = grandTotal - totalTendered;
            this.engine.showNotification(
                `Payment distribution mismatch: Total entered (Rs. ${totalTendered.toLocaleString('en-IN', { minimumFractionDigits: 2 })}) ` +
                `must equal Grand Total (Rs. ${grandTotal.toLocaleString('en-IN', { minimumFractionDigits: 2 })}). ` +
                `Remaining Balance: Rs. ${diff.toFixed(2)}`,
                'danger'
            );
            POSAudioSynthesizer.play('error');
            return;
        }

        const isCreditSale = credit > 0 || totalTendered < grandTotal;
        const custName = document.getElementById('posCustomerInput')?.value.trim() || '';
        const custId = document.getElementById('posCustomerId')?.value || (this.engine.cart.customer ? this.engine.cart.customer.id : null);
        const isAnonymous = !custName || custName.toLowerCase() === 'walk-in customer' || custName.toLowerCase() === 'walk-in' || custName === '-';

        if (isCreditSale && isAnonymous && !custId) {
            this.engine.showNotification(
                'Customer Udhaari (Credit) strictly requires selecting or registering a customer profile.',
                'danger'
            );
            POSAudioSynthesizer.play('error');
            const custInput = document.getElementById('posCustomerInput');
            if (custInput) custInput.focus();
            return;
        }

        const payload = this.buildPayload(payments, confirmIncompleteImei);
        this.setButtonsDisabled(true);

        const modalEl = document.getElementById('splitPaymentModal');
        if (modalEl && typeof bootstrap !== 'undefined') {
            const modalInstance = bootstrap.Modal.getInstance(modalEl);
            if (modalInstance) modalInstance.hide();
        }

        await this.executeSubmit(payload, 'SPLIT PAYMENT');
    }

    buildPayload(payments, confirmIncompleteImei = false) {
        const custName = document.getElementById('posCustomerInput')?.value.trim() || 'Walk-in Customer';
        const custPhone = document.getElementById('posCustomerMobileInput')?.value.trim() || '';
        const custPan = document.getElementById('posCustomerPanInput')?.value.trim() || '';
        const custId = document.getElementById('posCustomerId')?.value || null;
        const narration = document.getElementById('posBillNarration')?.value.trim() || '';
        const billTerms = document.getElementById('posBillTerms')?.value.trim() || '';
        const billNotes = document.getElementById('posBillNotes')?.value.trim() || '';

        const effectiveBsDate = this.engine.getEffectiveBillDateBs();
        const effectiveAdDate = this.engine.getEffectiveBillDateAd();
        const activeTaxMode = this.engine.cart.taxMode || 'INCLUSIVE';

        const validItems = this.engine.cart.getValidBillItems();

        const packagedCartItems = validItems.map(item => {
            const qty = Math.max(1, parseFloat(item.quantity) || 1);
            const price = Math.max(0, parseFloat(item.unit_price) || 0);
            const discVal = Math.max(0, parseFloat(item.discount_value) || 0);
            const discType = item.discount_type || 'PERCENTAGE';
            const gross = price * qty;

            let effectivePct = 0;
            if (discType === 'PERCENTAGE') {
                effectivePct = Math.min(100, discVal);
            } else if (gross > 0) {
                effectivePct = (Math.min(discVal, gross) / gross) * 100;
            }

            const isTaxable = (item.tax_type === '13%');
            const taxPricingType = isTaxable ? activeTaxMode : 'EXEMPT';

            return {
                product_id: item.product_id,
                item_instance_id: item.item_instance_id || null,
                name: item.name,
                unit_price: price,
                price: price,
                quantity: qty,
                discount_type: discType,
                discount_value: discVal,
                discount_input_value: discVal,
                discount_percent: effectivePct,
                tax_pricing_type: taxPricingType,
                is_vat_applicable: isTaxable,
                vat_rate: isTaxable ? 13 : 0,
                requires_imei: Boolean(item.requires_imei),
                imei_1: item.requires_imei ? (item.imei_1 || '') : '',
                imei_number: item.requires_imei ? (item.imei_1 || '') : '',
                imei_2: item.requires_imei ? (item.imei_2 || '') : '',
                secondary_imei: item.requires_imei ? (item.imei_2 || '') : '',
                repair_ticket_id: item.repair_ticket_id || null,
                is_repair_service: Boolean(item.is_repair_service)
            };
        });

        const totals = this.engine.cart.recalculateTotals();
        const tradeInDeduction = parseFloat(document.getElementById('trade-in-input')?.value) || 0;

        const combinedNotesParts = [];
        if (narration) combinedNotesParts.push(narration);
        if (billTerms) combinedNotesParts.push(`Terms: ${billTerms}`);
        if (billNotes) combinedNotesParts.push(`Notes: ${billNotes}`);

        return {
            idempotency_key: this.engine.cart.activeCartIdempotencyKey,
            cart: packagedCartItems,
            payments: payments,
            bill_type: this.engine.billType || 'SALES',
            tax_mode: activeTaxMode,
            tax_pricing_type: activeTaxMode,
            customer_id: custId || (this.engine.cart.customer ? this.engine.cart.customer.id : null),
            customer_name: custName,
            customer_phone: custPhone,
            customer_pan: custPan,
            bill_date_bs: effectiveBsDate || '',
            bill_date_ad: effectiveAdDate || '',
            bill_discount_type: this.engine.cart.billDiscountType,
            bill_discount_input_value: this.engine.cart.billDiscountValue,
            bill_discount_value: this.engine.cart.billDiscountValue,
            bill_discount_amount: totals.billDiscountAmt,
            bill_discount_percent: totals.billDiscountPercent,
            discount_percent: totals.billDiscountPercent,
            trade_in_voucher_id: this.engine.tradeInManager ? this.engine.tradeInManager.voucherId : null,
            trade_in_credit_amount: tradeInDeduction,
            repair_ticket_id: this.engine.repairTicketId || null,
            manager_pin: this.managerPin || '',
            narration: narration,
            bill_terms: billTerms,
            notes: combinedNotesParts.join(' | '),
            raw_notes: billNotes,
            confirm_incomplete_imei: Boolean(confirmIncompleteImei)
        };
    }

    async executeSubmit(payload, payModeDisplay = 'CASH') {
        const csrfToken = getCsrfToken();

        try {
            const response = await fetch(this.checkoutApiUrl, {
                method: 'POST',
                headers: {
                    'Content-Type': 'application/json',
                    'X-CSRFToken': csrfToken,
                    'X-Idempotency-Key': payload.idempotency_key
                },
                body: JSON.stringify(payload)
            });

            const data = await response.json();

            if (response.status === 403 && (data.message || '').toLowerCase().includes('manager pin')) {
                this.setButtonsDisabled(false);
                const pin = await this.promptForManagerPin(data.message || 'Supervisor authorization PIN required for this discount or credit override:');
                if (pin) {
                    this.managerPin = pin;
                    payload.manager_pin = pin;
                    this.setButtonsDisabled(true);
                    return await this.executeSubmit(payload, payModeDisplay);
                } else {
                    this.engine.showNotification('Checkout cancelled: Supervisor PIN authorization was not provided.', 'warning');
                    this.managerPin = null;
                    return;
                }
            }

            if (response.ok && data.status === 'success') {
                this.managerPin = null;
                const totals = this.engine.cart.recalculateTotals();

                const printUrl = data.print_url || (data.estimate_id ? `/sales/estimates/${data.estimate_id}/thermal-slip/` : '');
                const billTypeSubmitted = payload.bill_type || this.engine.billType || 'SALES';

                this.engine.showThermalReceipt(
                    data.estimate_number,
                    payload.customer_name,
                    payModeDisplay,
                    totals,
                    printUrl,
                    data.estimate_id,
                    billTypeSubmitted
                );

                this.engine.showNotification(`Bill ${data.estimate_number} finalized successfully!`, 'success');
                if (Array.isArray(data.warnings) && data.warnings.length > 0) {
                    this.engine.showNotification(data.warnings.join(' '), 'warning');
                }
                POSAudioSynthesizer.play('success');

                this.engine.cart.clear(true);
                this.engine.customerManager.clearCustomer(true);
                this.engine.resetBillDateToToday();
            } else {
                this.engine.showNotification(`Checkout failed: ${data.message || 'Validation error'}`, 'danger');
                POSAudioSynthesizer.play('error');
            }
        } catch (err) {
            console.error('[POSCheckout] Submission error:', err);
            this.engine.showNotification('Network communication error during checkout.', 'danger');
        } finally {
            this.setButtonsDisabled(false);
        }
    }
}

// ============================================================================
// 7. MASTER POS ENGINE ORCHESTRATOR
// ============================================================================
class SmartPOSEngine {
    constructor() {
        const taxConfigEl = document.getElementById('posTaxConfigMeta');
        this.enforceImei = taxConfigEl ? (taxConfigEl.dataset.enforceImei !== 'false') : true;

        this.todayBs = (taxConfigEl?.dataset.todayBs || '').trim();
        this.todayAd = (taxConfigEl?.dataset.todayAd || '').trim() || new Date().toISOString().slice(0, 10);
        this.activeFiscalYear = (taxConfigEl?.dataset.activeFiscalYear || '2083/84').trim();
        this.canBackdate = taxConfigEl ? (taxConfigEl.dataset.canBackdate === 'true') : true;
        this.isPrivileged = taxConfigEl ? (taxConfigEl.dataset.isPrivileged === 'true') : false;

        this.billType = 'SALES'; // 'SALES' or 'ESTIMATE'
        this.customBillDateBs = null;
        this.customBillDateAd = null;
        this.isSyncingDate = false;
        this.paymentManuallyEdited = false;

        this.splitGrandTotal = 0;
        this.activePrintUrl = '';
        this.repairTicketId = null;

        this.initDomElements();

        // Instantiate Modules
        this.customerManager = new POSCustomerManager(this);
        this.tradeInManager = new POSTradeInManager(this);
        this.cart = new POSCart(this);
        this.holdCartManager = new POSHoldCartManager(this);
        this.checkout = new POSCheckout(this);

        this.bindEvents();
        this.initDateControls();
        this.initPaymentSplitControls();
        this.initHotkeys();
        this.initBarcodeSearchTypeahead();
        this.initCameraScanner();
        this.initSplitModalDynamicCalculations();

        // Render Row 1 immediately on load
        this.cart.render();
    }

    initDomElements() {
        this.scannerInput = document.getElementById('posProductSearchInput');
        this.barcodeDropdown = document.getElementById('barcodeSearchDropdown');
        this.splitBtn = document.getElementById('posSplitPaymentBtn');
        this.splitModalEl = document.getElementById('splitPaymentModal');

        this.btnBillTypeSales = document.getElementById('btnBillTypeSales');
        this.btnBillTypeEstimate = document.getElementById('btnBillTypeEstimate');

        this.btnResetTodayDate = document.getElementById('btnResetTodayDate');
        this.posBillDateBsInput = document.getElementById('posBillDateBsInput') || document.getElementById('billDateBs');
        this.posBillDateAdInput = document.getElementById('posBillDateAdInput') || document.getElementById('billDateAd');
        this.dateValidationErrorAlert = document.getElementById('dateValidationErrorAlert');

        this.cashInput = document.getElementById('posCashAmountInput') || document.getElementById('cashPaidInput');
        this.creditInput = document.getElementById('posCreditAmountInput') || document.getElementById('creditAmountInput');
        this.btnFullCashFill = document.getElementById('btnFullCashFill');
        this.btnFullCreditFill = document.getElementById('btnFullCreditFill');
        this.payByChequeToggle = document.getElementById('posPayByChequeToggle');
        this.chequeDetailsBox = document.getElementById('chequeDetailsBox');
        this.chequeNoInput = document.getElementById('posChequeNoInput');
        this.chequeDateInput = document.getElementById('posChequeDateInput');

        this.createBillBtn = document.getElementById('posCreateBillBtn');
        this.cancelBillBtn = document.getElementById('posCancelBillBtn');

        this.printThermalReceiptModalBtn = document.getElementById('printThermalReceiptModalBtn');
        this.finishReceiptBtn = document.getElementById('finishReceiptBtn');
    }

    setBillType(type) {
        this.billType = (type === 'ESTIMATE') ? 'ESTIMATE' : 'SALES';

        if (this.btnBillTypeSales && this.btnBillTypeEstimate) {
            if (this.billType === 'SALES') {
                this.btnBillTypeSales.classList.add('active');
                this.btnBillTypeEstimate.classList.remove('active');
            } else {
                this.btnBillTypeSales.classList.remove('active');
                this.btnBillTypeEstimate.classList.add('active');
            }
        }

        const modeLabel = (this.billType === 'SALES') ? 'Sales Bill (Tax Invoice)' : 'Estimation Slip';
        this.showNotification(`Billing Mode Switched: ${modeLabel}`, 'info');
    }

    setTaxPricingMode(mode) {
        if (this.cart) {
            this.cart.setTaxPricingMode(mode);
        }
    }

    initPaymentSplitControls() {
        if (this.cashInput) {
            this.cashInput.addEventListener('input', () => {
                this.paymentManuallyEdited = true;
                const totals = this.cart.recalculateTotals();
                const gt = totals.grandTotal;
                let cashVal = Math.max(0, parseFloat(this.cashInput.value) || 0);
                if (cashVal > gt) cashVal = gt;
                const remCredit = Math.max(0, gt - cashVal);
                if (this.creditInput) {
                    this.creditInput.value = remCredit.toFixed(2);
                }
            });
        }

        if (this.creditInput) {
            this.creditInput.addEventListener('input', () => {
                this.paymentManuallyEdited = true;
                const totals = this.cart.recalculateTotals();
                const gt = totals.grandTotal;
                let credVal = Math.max(0, parseFloat(this.creditInput.value) || 0);
                if (credVal > gt) credVal = gt;
                const remCash = Math.max(0, gt - credVal);
                if (this.cashInput) {
                    this.cashInput.value = remCash.toFixed(2);
                }
            });
        }

        if (this.btnFullCashFill) {
            this.btnFullCashFill.addEventListener('click', () => {
                this.paymentManuallyEdited = false;
                const totals = this.cart.recalculateTotals();
                if (this.cashInput) this.cashInput.value = totals.grandTotal.toFixed(2);
                if (this.creditInput) this.creditInput.value = '0.00';
            });
        }

        if (this.btnFullCreditFill) {
            this.btnFullCreditFill.addEventListener('click', () => {
                this.paymentManuallyEdited = true;
                const totals = this.cart.recalculateTotals();
                if (this.cashInput) this.cashInput.value = '0.00';
                if (this.creditInput) this.creditInput.value = totals.grandTotal.toFixed(2);
            });
        }

        if (this.payByChequeToggle && this.chequeDetailsBox) {
            this.payByChequeToggle.addEventListener('change', () => {
                if (this.payByChequeToggle.checked) {
                    this.chequeDetailsBox.classList.remove('d-none');
                    if (this.chequeDateInput && !this.chequeDateInput.value) {
                        this.chequeDateInput.value = this.getEffectiveBillDateAd() || this.todayAd;
                    }
                    if (this.chequeNoInput) this.chequeNoInput.focus();
                } else {
                    this.chequeDetailsBox.classList.add('d-none');
                }
            });
        }
    }

    syncPaymentSplitWithTotal(grandTotal) {
        if (!this.paymentManuallyEdited) {
            if (this.cashInput) this.cashInput.value = grandTotal.toFixed(2);
            if (this.creditInput) this.creditInput.value = '0.00';
        }
    }

    resetChequeDetails() {
        if (this.payByChequeToggle) this.payByChequeToggle.checked = false;
        if (this.chequeDetailsBox) this.chequeDetailsBox.classList.add('d-none');
        if (this.chequeNoInput) this.chequeNoInput.value = '';
        if (this.chequeDateInput) this.chequeDateInput.value = '';
    }

    getEffectiveBillDateBs() {
        if (this.customBillDateBs) return this.customBillDateBs;
        if (this.posBillDateBsInput && this.posBillDateBsInput.value) {
            const rawVal = this.posBillDateBsInput.value.trim().replace(/\//g, '-').replace(/\./g, '-');
            if (/^\d{4}-\d{2}-\d{2}$/.test(rawVal)) return rawVal;
        }
        return this.todayBs || '';
    }

    getEffectiveBillDateAd() {
        if (this.customBillDateAd) return this.customBillDateAd;
        if (this.posBillDateAdInput && this.posBillDateAdInput.value) {
            return this.posBillDateAdInput.value.trim();
        }
        return this.todayAd || '';
    }

    setCustomBillDateBs(dateStr) {
        if (!dateStr) return;
        const normalized = dateStr.trim().replace(/\//g, '-').replace(/\./g, '-');
        this.customBillDateBs = normalized;
        if (this.posBillDateBsInput) this.posBillDateBsInput.value = normalized;
        if (this.btnResetTodayDate) {
            if (this.todayBs && normalized !== this.todayBs) {
                this.btnResetTodayDate.classList.remove('d-none');
            } else {
                this.btnResetTodayDate.classList.add('d-none');
            }
        }
        this.syncBsToAd(normalized);
        this.hideDateError();
    }

    resetBillDateToToday() {
        this.customBillDateBs = null;
        this.customBillDateAd = null;
        this.isSyncingDate = true;
        if (this.posBillDateBsInput) this.posBillDateBsInput.value = this.todayBs || '';
        if (this.posBillDateAdInput) this.posBillDateAdInput.value = this.todayAd || '';
        this.isSyncingDate = false;
        if (this.btnResetTodayDate) this.btnResetTodayDate.classList.add('d-none');
        this.hideDateError();
    }

    showDateError(msg) {
        if (this.dateValidationErrorAlert) {
            this.dateValidationErrorAlert.innerText = msg;
            this.dateValidationErrorAlert.classList.remove('d-none');
        } else {
            this.showNotification(msg, 'danger');
        }
    }

    hideDateError() {
        if (this.dateValidationErrorAlert) {
            this.dateValidationErrorAlert.innerText = '';
            this.dateValidationErrorAlert.classList.add('d-none');
        }
    }

    deriveBsFiscalYear(bsYear, bsMonth) {
        if (bsMonth >= 4) {
            const nextShort = String(bsYear + 1).slice(-2);
            return `${bsYear}/${nextShort}`;
        } else {
            const prevYear = bsYear - 1;
            const currShort = String(bsYear).slice(-2);
            return `${prevYear}/${currShort}`;
        }
    }

    async convertBsToAdString(bsDateStr) {
        try {
            if (window.NepaliFunctions && typeof window.NepaliFunctions.BS2AD === 'function') {
                const res = window.NepaliFunctions.BS2AD(bsDateStr, 'YYYY-MM-DD', 'YYYY-MM-DD');
                if (res) return typeof res === 'string' ? res : `${res.year}-${String(res.month).padStart(2, '0')}-${String(res.day).padStart(2, '0')}`;
            }
        } catch (e) {}

        try {
            const resp = await fetch(`/api/convert-date/?action=bs_to_ad&date=${encodeURIComponent(bsDateStr)}`);
            if (resp.ok) {
                const data = await resp.json();
                if (data.status === 'success' && (data.ad_date || data.date_ad || data.result)) {
                    return data.ad_date || data.date_ad || data.result;
                }
            }
        } catch (e) {}
        return null;
    }

    async convertAdToBsString(adDateStr) {
        try {
            if (window.NepaliFunctions && typeof window.NepaliFunctions.AD2BS === 'function') {
                const res = window.NepaliFunctions.AD2BS(adDateStr, 'YYYY-MM-DD', 'YYYY-MM-DD');
                if (res) return typeof res === 'string' ? res : `${res.year}-${String(res.month).padStart(2, '0')}-${String(res.day).padStart(2, '0')}`;
            }
        } catch (e) {}

        try {
            const resp = await fetch(`/api/convert-date/?action=ad_to_bs&date=${encodeURIComponent(adDateStr)}`);
            if (resp.ok) {
                const data = await resp.json();
                if (data.status === 'success' && (data.bs_date || data.date_bs || data.result)) {
                    return data.bs_date || data.date_bs || data.result;
                }
            }
        } catch (e) {}
        return null;
    }

    async syncBsToAd(bsStr) {
        if (this.isSyncingDate || !bsStr) return;
        this.isSyncingDate = true;
        try {
            const adStr = await this.convertBsToAdString(bsStr);
            if (adStr && this.posBillDateAdInput) {
                this.posBillDateAdInput.value = adStr;
                this.customBillDateAd = adStr;
            }
        } finally {
            this.isSyncingDate = false;
        }
    }

    async syncAdToBs(adStr) {
        if (this.isSyncingDate || !adStr) return;
        this.isSyncingDate = true;
        try {
            const bsStr = await this.convertAdToBsString(adStr);
            if (bsStr && this.posBillDateBsInput) {
                this.posBillDateBsInput.value = bsStr;
                await this.validateAndApplyCustomDate(bsStr, false);
            }
        } finally {
            this.isSyncingDate = false;
        }
    }

    async validateAndApplyCustomDate(rawVal, syncAd = true) {
        this.hideDateError();
        if (!rawVal) return false;

        const cleanVal = rawVal.trim().replace(/\//g, '-').replace(/\./g, '-');
        const parts = cleanVal.split('-').map(Number);
        if (parts.length !== 3 || isNaN(parts[0]) || isNaN(parts[1]) || isNaN(parts[2])) {
            this.showDateError('Invalid BS date format. Expected YYYY-MM-DD (e.g. 2083-06-12).');
            return false;
        }

        const [year, month, day] = parts;
        if (year < 2000 || year > 2095 || month < 1 || month > 12 || day < 1 || day > 32) {
            this.showDateError('B.S. date is outside supported Nepali calendar range.');
            return false;
        }

        const formattedDate = `${year}-${String(month).padStart(2, '0')}-${String(day).padStart(2, '0')}`;
        const derivedFy = this.deriveBsFiscalYear(year, month);

        if (this.activeFiscalYear && derivedFy !== this.activeFiscalYear) {
            this.showDateError(`Selected date (${formattedDate}) belongs to Fiscal Year ${derivedFy}. Only active FY (${this.activeFiscalYear}) is allowed.`);
            return false;
        }

        if (!this.isPrivileged && !this.canBackdate && this.todayBs && formattedDate !== this.todayBs) {
            const pin = await this.checkout.promptForManagerPin('Supervisor PIN is required to change or backdate the bill date.');
            if (!pin) {
                this.showDateError('Date change cancelled: Supervisor PIN required.');
                this.resetBillDateToToday();
                return false;
            }
            this.checkout.managerPin = pin;
        }

        this.customBillDateBs = formattedDate;
        if (this.posBillDateBsInput) this.posBillDateBsInput.value = formattedDate;
        if (this.btnResetTodayDate) {
            if (this.todayBs && formattedDate !== this.todayBs) {
                this.btnResetTodayDate.classList.remove('d-none');
            } else {
                this.btnResetTodayDate.classList.add('d-none');
            }
        }
        if (syncAd) {
            await this.syncBsToAd(formattedDate);
        }
        return true;
    }

    bindNepaliDatePicker() {
        if (!this.posBillDateBsInput) return;
        if (typeof this.posBillDateBsInput.nepaliDatePicker === 'function') {
            try {
                this.posBillDateBsInput.nepaliDatePicker({
                    ndpYear: true,
                    ndpMonth: true,
                    ndpYearCount: 25,
                    readOnlyInput: false,
                    dateFormat: 'YYYY-MM-DD',
                    language: 'english',
                    onChange: (e) => {
                        const pickedDate = (e && e.bs) ? e.bs : (this.posBillDateBsInput ? this.posBillDateBsInput.value : '');
                        if (pickedDate) {
                            this.validateAndApplyCustomDate(pickedDate, true);
                        }
                    }
                });
                this.posBillDateBsInput.dataset.ndpInitialized = 'true';
            } catch (err) {
                console.warn('[SmartPOSEngine] Datepicker binding warning:', err);
            }
        }
    }

    initDateControls() {
        if (!this.todayBs && this.posBillDateBsInput) {
            this.todayBs = this.posBillDateBsInput.value.trim();
        }
        if (this.posBillDateAdInput && !this.posBillDateAdInput.value) {
            this.posBillDateAdInput.value = this.todayAd;
        }

        this.bindNepaliDatePicker();

        if (this.posBillDateBsInput) {
            this.posBillDateBsInput.addEventListener('dateSelect', (e) => {
                const selectedVal = e.detail?.value || this.posBillDateBsInput.value;
                if (selectedVal) this.validateAndApplyCustomDate(selectedVal, true);
            });

            this.posBillDateBsInput.addEventListener('change', (e) => {
                const selectedVal = e.target.value;
                if (selectedVal && /^\d{4}[-/. ]\d{1,2}[-/. ]\d{1,2}$/.test(selectedVal.trim())) {
                    this.validateAndApplyCustomDate(selectedVal, true);
                }
            });
        }

        if (this.posBillDateAdInput) {
            this.posBillDateAdInput.addEventListener('change', (e) => {
                const adVal = e.target.value.trim();
                if (adVal) {
                    this.customBillDateAd = adVal;
                    this.syncAdToBs(adVal);
                }
            });
        }

        if (this.btnResetTodayDate) {
            this.btnResetTodayDate.addEventListener('click', (e) => {
                e.preventDefault();
                this.resetBillDateToToday();
                this.showNotification('Bill date reset to today.', 'info');
            });
        }
    }

    bindEvents() {
        if (this.btnBillTypeSales) {
            this.btnBillTypeSales.addEventListener('click', (e) => {
                e.preventDefault();
                this.setBillType('SALES');
            });
        }
        if (this.btnBillTypeEstimate) {
            this.btnBillTypeEstimate.addEventListener('click', (e) => {
                e.preventDefault();
                this.setBillType('ESTIMATE');
            });
        }

        if (this.createBillBtn) {
            this.createBillBtn.addEventListener('click', (e) => {
                e.preventDefault();
                this.checkout.processCreateBill(false);
            });
        }

        if (this.cancelBillBtn) {
            this.cancelBillBtn.addEventListener('click', (e) => {
                e.preventDefault();
                const hasItems = this.cart.getValidBillItems().length > 0;
                if (hasItems && !confirm('Clear all items and reset this sales bill?')) return;
                this.cart.clear(true);
                this.customerManager.clearCustomer(true);
                this.tradeInManager.remove();
                this.showNotification('Sales bill reset.', 'info');
            });
        }

        if (this.splitBtn) {
            this.splitBtn.addEventListener('click', (e) => {
                e.preventDefault();
                this.openSplitPaymentModal();
            });
        }

        const attachRepairBtn = document.getElementById('attachRepairPromptBtn');
        if (attachRepairBtn) {
            attachRepairBtn.addEventListener('click', () => {
                const repModal = document.getElementById('repairTicketSearchModal');
                if (repModal && typeof bootstrap !== 'undefined') {
                    bootstrap.Modal.getOrCreateInstance(repModal).show();
                }
            });
        }

        if (this.printThermalReceiptModalBtn) {
            this.printThermalReceiptModalBtn.addEventListener('click', (e) => {
                e.preventDefault();
                this.triggerThermalPrint();
            });
        }

        if (this.finishReceiptBtn) {
            this.finishReceiptBtn.addEventListener('click', () => {
                if (this.scannerInput) {
                    setTimeout(() => this.scannerInput.focus(), 200);
                }
            });
        }
    }

    initCameraScanner() {
        const openCamBtn = document.getElementById('posOpenCameraButton');
        const camModalEl = document.getElementById('posCameraScannerModal');
        const videoEl = document.getElementById('posCameraFeedVideo');
        const switchLensBtn = document.getElementById('posSwitchLensBtn');
        const fileInput = document.getElementById('posModalImageFileInput');
        const statusText = document.getElementById('posCameraStatusText');

        if (!openCamBtn || !camModalEl || typeof CameraBarcodeScanner === 'undefined') return;

        const scanner = new CameraBarcodeScanner({ facingMode: 'environment', cooldown: 1200 });

        openCamBtn.addEventListener('click', () => {
            if (typeof bootstrap !== 'undefined') {
                bootstrap.Modal.getOrCreateInstance(camModalEl).show();
            }
        });

        camModalEl.addEventListener('shown.bs.modal', async () => {
            if (videoEl) {
                await scanner.start(
                    videoEl,
                    async (code) => {
                        if (statusText) statusText.textContent = `Scanned: ${code}`;
                        const inst = bootstrap.Modal.getInstance(camModalEl);
                        if (inst) inst.hide();
                        await this.handleDirectImeiOrBarcodeScan(code);
                    },
                    (err) => {
                        if (statusText) statusText.textContent = err.message || 'Camera unavailable';
                    }
                );
            }
        });

        camModalEl.addEventListener('hidden.bs.modal', () => {
            scanner.stop();
        });

        if (switchLensBtn) {
            switchLensBtn.addEventListener('click', () => scanner.switchCamera());
        }

        if (fileInput) {
            fileInput.addEventListener('change', async (e) => {
                const file = e.target.files && e.target.files[0];
                if (!file) return;
                try {
                    const code = await scanner.decodeFromImageFile(file);
                    if (code) {
                        const inst = bootstrap.Modal.getInstance(camModalEl);
                        if (inst) inst.hide();
                        await this.handleDirectImeiOrBarcodeScan(code);
                    }
                } catch (err) {
                    if (statusText) statusText.textContent = err.message;
                } finally {
                    fileInput.value = '';
                }
            });
        }
    }

    triggerThermalPrint() {
        if (this.activePrintUrl) {
            if (typeof ThermalPrinterHelper !== 'undefined' && typeof ThermalPrinterHelper.printSlipFromUrl === 'function') {
                ThermalPrinterHelper.printSlipFromUrl(this.activePrintUrl);
            } else {
                const printWindow = window.open(this.activePrintUrl, '_blank', 'width=380,height=650,location=no,toolbar=no,scrollbars=yes');
                if (printWindow) {
                    printWindow.focus();
                }
            }
        } else {
            window.print();
        }
    }

    initHotkeys() {
        window.addEventListener('keydown', (e) => {
            if (e.key === 'F2') {
                e.preventDefault();
                if (this.scannerInput) {
                    this.scannerInput.focus();
                    this.scannerInput.select();
                }
            } else if (e.key === 'F4') {
                e.preventDefault();
                this.checkout.processDirectCash(false);
            } else if (e.key === 'F6') {
                e.preventDefault();
                const excModal = document.getElementById('exchangeModal');
                if (excModal && typeof bootstrap !== 'undefined') {
                    bootstrap.Modal.getOrCreateInstance(excModal).show();
                }
            } else if (e.key === 'F7') {
                e.preventDefault();
                const repModal = document.getElementById('repairTicketSearchModal');
                if (repModal && typeof bootstrap !== 'undefined') {
                    bootstrap.Modal.getOrCreateInstance(repModal).show();
                }
            } else if (e.key === 'F8') {
                e.preventDefault();
                this.openSplitPaymentModal();
            } else if (e.key === 'F9') {
                e.preventDefault();
                this.holdCartManager.holdCurrentCart();
            } else if (e.key === 'F10') {
                e.preventDefault();
                this.holdCartManager.openRecallModal();
            }
        });
    }

    openSplitPaymentModal() {
        const modalEl = document.getElementById('splitPaymentModal');
        if (!modalEl || typeof bootstrap === 'undefined') return;

        const validItems = this.cart.getValidBillItems();
        const totals = this.cart.recalculateTotals();

        if (validItems.length === 0 || totals.grandTotal <= 0) {
            this.showNotification('Cannot open Split Payment: Cart is empty or bill total is zero.', 'warning');
            POSAudioSynthesizer.play('error');
            return;
        }

        this.splitGrandTotal = totals.grandTotal;

        const payableEl = document.getElementById('splitModalPayableTotal');
        if (payableEl) {
            payableEl.innerText = formatCurrencyNPR(totals.grandTotal);
        }

        const cashInput = document.getElementById('splitCashAmt');
        const creditInput = document.getElementById('splitCreditAmt');
        const fonepayInput = document.getElementById('splitFonepayAmt');
        const fonepayRef = document.getElementById('splitFonepayRef');
        const esewaInput = document.getElementById('splitEsewaAmt');
        const esewaRef = document.getElementById('splitEsewaRef');
        const khaltiInput = document.getElementById('splitKhaltiAmt');
        const khaltiRef = document.getElementById('splitKhaltiRef');
        const cardInput = document.getElementById('splitCardAmt');
        const cardRef = document.getElementById('splitCardRef');
        const bankInput = document.getElementById('splitBankAmt');
        const bankRef = document.getElementById('splitBankRef');

        [cashInput, creditInput, fonepayInput, esewaInput, khaltiInput, cardInput, bankInput].forEach(inp => {
            if (inp) inp.value = '';
        });

        [fonepayRef, esewaRef, khaltiRef, cardRef, bankRef].forEach(ref => {
            if (ref) ref.value = '';
        });

        const remBalEl = document.getElementById('splitRemainingBalance');
        if (remBalEl) {
            remBalEl.innerText = formatCurrencyNPR(totals.grandTotal);
            remBalEl.className = 'fs-4 fw-bold text-danger font-mono';
        }

        bootstrap.Modal.getOrCreateInstance(modalEl).show();

        setTimeout(() => {
            if (cashInput) cashInput.focus();
        }, 300);
    }

    initSplitModalDynamicCalculations() {
        const modalEl = document.getElementById('splitPaymentModal');
        if (!modalEl) return;

        const inputs = modalEl.querySelectorAll('.split-pay-input');
        const cashInput = document.getElementById('splitCashAmt');
        const creditInput = document.getElementById('splitCreditAmt');
        const fonepayInput = document.getElementById('splitFonepayAmt');
        const esewaInput = document.getElementById('splitEsewaAmt');
        const khaltiInput = document.getElementById('splitKhaltiAmt');
        const cardInput = document.getElementById('splitCardAmt');
        const bankInput = document.getElementById('splitBankAmt');
        const remBalEl = document.getElementById('splitRemainingBalance');

        const recalculateSplitRemaining = () => {
            const grandTotal = this.splitGrandTotal || this.cart.recalculateTotals().grandTotal;

            const cash = parseFloat(cashInput?.value) || 0;
            const fonepay = parseFloat(fonepayInput?.value) || 0;
            const esewa = parseFloat(esewaInput?.value) || 0;
            const khalti = parseFloat(khaltiInput?.value) || 0;
            const card = parseFloat(cardInput?.value) || 0;
            const bank = parseFloat(bankInput?.value) || 0;
            const credit = parseFloat(creditInput?.value) || 0;

            const totalImmediatePaid = cash + fonepay + esewa + khalti + card + bank;
            const totalTendered = totalImmediatePaid + credit;
            const netRemainingBalance = grandTotal - totalTendered;

            if (remBalEl) {
                if (Math.abs(netRemainingBalance) < 0.01) {
                    remBalEl.innerText = 'Rs. 0.00 (Balanced)';
                    remBalEl.className = 'fs-4 fw-bold text-success font-mono';
                } else if (netRemainingBalance > 0) {
                    remBalEl.innerText = formatCurrencyNPR(netRemainingBalance);
                    remBalEl.className = 'fs-4 fw-bold text-danger font-mono';
                } else {
                    remBalEl.innerText = `Overpaid: ${formatCurrencyNPR(Math.abs(netRemainingBalance))}`;
                    remBalEl.className = 'fs-4 fw-bold text-warning font-mono';
                }
            }
        };

        inputs.forEach(inp => {
            inp.addEventListener('input', recalculateSplitRemaining);
        });

        if (creditInput) {
            const allocateRemainingToUdhaari = () => {
                const currentCreditVal = parseFloat(creditInput.value) || 0;
                if (currentCreditVal === 0) {
                    const grandTotal = this.splitGrandTotal || this.cart.recalculateTotals().grandTotal;

                    const cash = parseFloat(cashInput?.value) || 0;
                    const fonepay = parseFloat(fonepayInput?.value) || 0;
                    const esewa = parseFloat(esewaInput?.value) || 0;
                    const khalti = parseFloat(khaltiInput?.value) || 0;
                    const card = parseFloat(cardInput?.value) || 0;
                    const bank = parseFloat(bankInput?.value) || 0;

                    const totalImmediatePaid = cash + fonepay + esewa + khalti + card + bank;
                    const unpaidBeforeCredit = Math.max(0, grandTotal - totalImmediatePaid);

                    if (unpaidBeforeCredit > 0) {
                        creditInput.value = unpaidBeforeCredit.toFixed(2);
                        recalculateSplitRemaining();
                    }
                }
            };

            creditInput.addEventListener('focus', allocateRemainingToUdhaari);
            creditInput.addEventListener('click', allocateRemainingToUdhaari);
        }

        const confirmSplitBtn = document.getElementById('confirmSplitPaymentBtn');
        if (confirmSplitBtn) {
            confirmSplitBtn.addEventListener('click', (e) => {
                e.preventDefault();
                this.checkout.processSplitCheckout(false);
            });
        }
    }

    initBarcodeSearchTypeahead() {
        if (!this.scannerInput || !this.barcodeDropdown) return;

        let debounceTimer = null;
        let activeIndex = -1;
        let currentResults = [];

        const closeDropdown = () => {
            this.barcodeDropdown.classList.add('d-none');
            this.barcodeDropdown.innerHTML = '';
            activeIndex = -1;
            currentResults = [];
        };

        const fetchAndRenderProducts = async (query = '') => {
            try {
                this.barcodeDropdown.innerHTML = '<div class="p-3 text-center text-muted fs-xs"><i class="fas fa-spinner fa-spin me-1" style="color: #0d9488;"></i> Querying stock...</div>';
                this.barcodeDropdown.classList.remove('d-none');

                const url = query ? `/products/api/search/?mode=pos&q=${encodeURIComponent(query)}&limit=15` : `/products/api/search/?mode=pos&limit=15`;
                const resp = await fetch(url);
                if (!resp.ok) throw new Error('Search failed');

                const data = await resp.json();
                currentResults = data.results || (Array.isArray(data) ? data : []);
                activeIndex = -1;

                if (!currentResults.length) {
                    this.barcodeDropdown.innerHTML = `
                        <div class="p-3 text-center text-muted fs-xs">
                            <i class="fas fa-box-open opacity-50 d-block mb-1"></i>
                            No products found matching "<strong>${escapeHtml(query)}</strong>"
                        </div>`;
                    return;
                }

                let html = '';
                currentResults.forEach((p, idx) => {
                    const price = parseFloat(p.price || p.selling_price || 0);
                    const stock = parseFloat(p.available_stock || 0);
                    const isImei = Boolean(p.requires_imei || p.requires_imei_tracking || p.match_type === 'IMEI');
                    const subtitle = p.specs || p.model_name || `SKU: ${p.sku || 'N/A'}`;

                    html += `
                        <div class="pos-suggestion-item" data-index="${idx}">
                            <div>
                                <div class="pos-suggestion-title">
                                    ${highlightMatch(p.name, query)}
                                    ${isImei ? '<span class="badge bg-warning bg-opacity-25 text-dark ms-1 font-mono fs-2xs">Phone</span>' : ''}
                                </div>
                                <div class="pos-suggestion-subtitle">
                                    ${escapeHtml(subtitle)} &bull; Stock: <strong class="${stock > 0 ? 'text-success' : 'text-danger'}">${stock}</strong>
                                    ${p.imei_1 ? ` &bull; IMEI: <span class="font-mono text-dark fw-bold">${highlightMatch(p.imei_1, query)}</span>` : ''}
                                </div>
                            </div>
                            <div class="text-end ps-3">
                                <div class="fw-bold font-mono fs-xs" style="color: #0f766e;">Rs. ${price.toLocaleString('en-IN', { minimumFractionDigits: 2 })}</div>
                                <div class="fs-3xs text-muted font-mono mt-0.5">${p.unit_code || 'Pcs'}</div>
                            </div>
                        </div>
                    `;
                });

                this.barcodeDropdown.innerHTML = html;

                this.barcodeDropdown.querySelectorAll('.pos-suggestion-item').forEach(itemEl => {
                    itemEl.addEventListener('click', () => {
                        const idx = parseInt(itemEl.dataset.index, 10);
                        if (currentResults[idx]) {
                            this.selectProductItem(currentResults[idx]);
                        }
                    });
                });

            } catch (err) {
                console.warn('[SmartPOSEngine] Product typeahead error:', err);
                this.barcodeDropdown.innerHTML = '<div class="p-2 text-center text-danger fs-xs">Catalog lookup unavailable</div>';
            }
        };

        const updateActiveItem = (items) => {
            items.forEach((item, idx) => {
                if (idx === activeIndex) {
                    item.classList.add('active');
                    item.scrollIntoView({ block: 'nearest' });
                } else {
                    item.classList.remove('active');
                }
            });
        };

        this.scannerInput.addEventListener('focus', () => {
            const val = this.scannerInput.value.trim();
            fetchAndRenderProducts(val);
        });

        this.scannerInput.addEventListener('click', () => {
            if (this.barcodeDropdown.classList.contains('d-none')) {
                const val = this.scannerInput.value.trim();
                fetchAndRenderProducts(val);
            }
        });

        this.scannerInput.addEventListener('input', (e) => {
            const query = e.target.value.trim();

            if (query.length >= 14 && /^\d+$/.test(query)) {
                clearTimeout(debounceTimer);
                closeDropdown();
                return;
            }

            clearTimeout(debounceTimer);
            debounceTimer = setTimeout(() => {
                fetchAndRenderProducts(query);
            }, 150);
        });

        this.scannerInput.addEventListener('keydown', async (e) => {
            if (e.key === 'Enter') {
                e.preventDefault();
                const code = this.scannerInput.value.trim();

                if (activeIndex >= 0 && currentResults[activeIndex]) {
                    this.selectProductItem(currentResults[activeIndex]);
                    return;
                }

                if (code) {
                    clearTimeout(debounceTimer);
                    closeDropdown();
                    await this.handleDirectImeiOrBarcodeScan(code);
                    this.scannerInput.value = '';
                }
                return;
            }

            if (this.barcodeDropdown.classList.contains('d-none')) return;

            const items = this.barcodeDropdown.querySelectorAll('.pos-suggestion-item');
            if (!items.length) return;

            if (e.key === 'ArrowDown') {
                e.preventDefault();
                activeIndex = (activeIndex + 1) % items.length;
                updateActiveItem(items);
            } else if (e.key === 'ArrowUp') {
                e.preventDefault();
                activeIndex = (activeIndex - 1 + items.length) % items.length;
                updateActiveItem(items);
            } else if (e.key === 'Escape') {
                closeDropdown();
            }
        });

        document.addEventListener('click', (e) => {
            if (!this.barcodeDropdown.contains(e.target) && e.target !== this.scannerInput) {
                closeDropdown();
            }
        });
    }

    selectProductItem(item) {
        if (!item) return;
        this.cart.addItem(item);
        if (this.scannerInput) this.scannerInput.value = '';
        if (this.barcodeDropdown) {
            this.barcodeDropdown.classList.add('d-none');
            this.barcodeDropdown.innerHTML = '';
        }
        POSAudioSynthesizer.play('success');
    }

    async handleDirectImeiOrBarcodeScan(code) {
        try {
            const resp = await fetch(`/products/api/search/?q=${encodeURIComponent(code)}&customer_type=RETAIL`);
            if (!resp.ok) throw new Error('Search failed');
            const data = await resp.json();
            const results = data.results || [];

            if (results.length > 0) {
                const item = results[0];
                this.cart.addItem(item);
                POSAudioSynthesizer.play('success');
            } else {
                const looksLikeImei = code.length >= 14 && /^\d+$/.test(code);
                this.cart.addItem({
                    product_id: null,
                    name: `Scanned Device (${code})`,
                    unit_price: 0,
                    imei_1: looksLikeImei ? code : '',
                    requires_imei: looksLikeImei,
                    tax_type: '13%',
                    tax_pricing_type: this.cart ? this.cart.taxMode : 'INCLUSIVE'
                });
                this.showNotification(`Item '${code}' added to bill. Please verify name and rate.`, 'info');
                POSAudioSynthesizer.play('second');
            }
        } catch (err) {
            console.error('[SmartPOSEngine] Scanner lookup error:', err);
            this.showNotification('Error querying barcode catalog.', 'danger');
        }
    }

    showThermalReceipt(slipNo, custName, payMode, totals, printUrl = '', estimateId = null, billType = 'SALES') {
        this.activePrintUrl = printUrl || (estimateId ? `/sales/estimates/${estimateId}/thermal-slip/` : '');

        const modalTitleEl = document.querySelector('#receiptModal .modal-title') || document.getElementById('recModalTitle');
        if (modalTitleEl) {
            if (billType === 'SALES') {
                modalTitleEl.innerHTML = '<i class="fas fa-file-invoice text-success me-1"></i> Sales Bill / Tax Invoice';
            } else {
                modalTitleEl.innerHTML = '<i class="fas fa-print text-warning me-1"></i> Estimation Bill Slip';
            }
        }

        const headerBanner = document.getElementById('recBillHeaderBanner') || document.querySelector('#thermalReceiptContent div[style*="border-top: 1px dashed"]');
        if (headerBanner) {
            if (billType === 'SALES') {
                headerBanner.innerHTML = '*** TAX INVOICE / SALES BILL ***';
            } else {
                headerBanner.innerHTML = '*** ESTIMATE BILL / ESTIMATION SLIP ***';
            }
        }

        const slipEl = document.getElementById('recSlipNo');
        const custEl = document.getElementById('recCustomer');
        const subtotalEl = document.getElementById('recSubtotal');
        const grandEl = document.getElementById('recGrandTotal');
        const payModeEl = document.getElementById('recPayMode');
        const dateEl = document.getElementById('recBillDate');

        const effectiveBsDate = this.getEffectiveBillDateBs();
        if (dateEl) {
            dateEl.innerText = effectiveBsDate ? `${effectiveBsDate} BS` : '';
        }

        if (slipEl) slipEl.innerText = slipNo;
        if (custEl) custEl.innerText = custName;
        if (subtotalEl) subtotalEl.innerText = formatCurrencyNPR(totals.subTotal);
        if (grandEl) grandEl.innerText = formatCurrencyNPR(totals.grandTotal);
        if (payModeEl) payModeEl.innerText = payMode;

        const validItems = this.cart.getValidBillItems();
        const itemsContainer = document.getElementById('recItemsContainer');
        if (itemsContainer && validItems.length > 0) {
            itemsContainer.innerHTML = validItems.map(i => {
                const qty = i.quantity || 1;
                const price = (i.unit_price !== undefined) ? i.unit_price : 0;
                const imei = i.requires_imei ? (i.imei_1 || i.imei_number || '') : '';
                return `
                    <div class="mb-1">
                        <div class="d-flex justify-content-between">
                            <strong>${escapeHtml(i.name)}</strong>
                            <span>${qty} x Rs. ${price.toLocaleString('en-IN', { minimumFractionDigits: 2 })}</span>
                        </div>
                        ${imei ? `<div class="text-muted" style="font-size: 8.5px;">&bull; IMEI: ${escapeHtml(imei)}</div>` : ''}
                    </div>
                `;
            }).join('');
        }

        const exRow = document.getElementById('recExchangeRow');
        const exText = document.getElementById('recExchange');
        if (totals.tradeInCredit > 0 && exRow) {
            exRow.style.display = 'flex';
            if (exText) exText.innerText = `-Rs. ${totals.tradeInCredit.toFixed(2)}`;
        } else if (exRow) {
            exRow.style.display = 'none';
        }

        const printBtn = document.getElementById('printThermalReceiptModalBtn');
        if (printBtn) {
            printBtn.disabled = false;
            printBtn.dataset.printUrl = this.activePrintUrl;
        }

        const modalEl = document.getElementById('receiptModal');
        if (modalEl && typeof bootstrap !== 'undefined') {
            bootstrap.Modal.getOrCreateInstance(modalEl).show();
        }
    }

    showNotification(message, type = 'info') {
        const container = document.getElementById('posNotificationArea') || document.body;
        const toast = document.createElement('div');
        toast.className = `alert alert-${type} alert-dismissible fade show position-fixed top-0 end-0 m-3 shadow-lg rounded-4 p-3 fs-xs fw-bold`;
        toast.style.zIndex = '9999';
        toast.style.maxWidth = '380px';
        toast.innerHTML = `
            <div>${escapeHtml(message)}</div>
            <button type="button" class="btn-close" data-bs-dismiss="alert" aria-label="Close"></button>
        `;
        container.appendChild(toast);
        setTimeout(() => toast.remove(), 4000);
    }
}

// Global initialization
window.POSEngine = SmartPOSEngine;

function initializePOS() {
    if (!window.smartPos) {
        window.smartPos = new SmartPOSEngine();
        window.posEngine = window.smartPos;
    }
}

if (document.readyState === 'loading') {
    document.addEventListener('DOMContentLoaded', initializePOS);
} else {
    initializePOS();
}