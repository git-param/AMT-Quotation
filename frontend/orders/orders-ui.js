/* PI workspace interface helpers.
   Loaded after orders.js and purely additive: it reads the state that orders.js
   already holds, never calls the API itself, and saves only by pressing the page's
   own buttons. If this file is missing, the page works exactly as before. */
(() => {
  const get = id => document.getElementById(id);
  const embedded = document.body.classList.contains('embedded');
  const make = (tag, text, className) => {
    const node = document.createElement(tag);
    if (text != null) node.textContent = text;
    if (className) node.className = className;
    return node;
  };
  const onChange = (id, callback, options = {childList: true}) => new MutationObserver(callback).observe(get(id), options);
  const isOpen = id => !get(id).hidden;

  /* ---------- Record header: status chips and key facts ---------- */
  const tone = label => {
    const key = label.toLowerCase();
    if (['complete', 'completed'].includes(key)) return 'done';
    if (['pending', 'draft'].includes(key)) return 'pending';
    if (key === 'cancelled') return 'stopped';
    return 'neutral';
  };
  const shortDate = value => /^\d{4}-\d{2}-\d{2}$/.test(value || '')
    ? new Date(value + 'T00:00:00').toLocaleDateString('en-GB', {day: 'numeric', month: 'short', year: 'numeric'})
    : value;
  let focusPurchaseOrder = false;

  function renderHeader() {
    if (!current) return;
    const {order, lines, subtotals} = current;
    get('detailAccess').classList.add('sr-only');
    get('detailChips').replaceChildren(...get('detailAccess').textContent.split(' / ').map((label, index) =>
      make('span', label, 'record-chip' + (index ? '' : ' is-' + tone(label)))));
    get('copyReference').hidden = !navigator.clipboard;

    const fact = (label, value, className) => {
      const group = make('div', null, className);
      const detail = make('dd');
      detail.append(value);
      group.append(make('dt', label), detail);
      return group;
    };
    let purchaseOrder = order.po_reference || 'Not added';
    if (!order.po_reference && order.can_edit) {
      purchaseOrder = make('button', 'Add PO number', 'record-fact-action');
      purchaseOrder.type = 'button';
      purchaseOrder.onclick = () => { focusPurchaseOrder = true; get('editOrder').click(); };
    }
    const totals = Object.entries(subtotals || {}).map(([code, total]) => `${code} ${formattedAmount(total)}`).join(' + ');
    get('detailFacts').replaceChildren(
      fact('Client', order.client_name || '—'),
      fact('PI number', order.pi_reference || 'Assigned on generation', order.pi_reference ? '' : 'is-quiet'),
      fact('PO number', purchaseOrder, order.po_reference ? '' : 'is-missing'),
      fact('PI date', shortDate(order.order_date) || '—'),
      fact(order.discount ? 'Subtotal before discount' : 'Goods subtotal', totals || '—', 'is-total'),
    );
    get('detailFacts').hidden = false;
    get('tabItems').dataset.count = lines.length;
    renderSteps();
    syncChoices();
  }
  onChange('detailAccess', renderHeader);

  get('copyReference').onclick = async () => {
    const button = get('copyReference');
    try {
      await navigator.clipboard.writeText(get('detailTitle').textContent);
      button.textContent = 'Copied';
      setTimeout(() => { button.textContent = 'Copy'; }, 1500);
    } catch { message('Could not copy the reference.', true); }
  };

  /* ---------- Items: filter, bulk condition, changed rows ---------- */
  let rendered = [];
  const changedItems = () => rendered.filter(({item, hsn, condition}) => item.hsn.value !== hsn || item.condition.value !== condition);
  const itemRows = () => rendered.length || current?.lines.length ? [...get('lineRows').rows] : [];

  function applyFilter() {
    const query = get('lineFilter').value.trim().toLowerCase();
    const rows = itemRows();
    for (const row of rows) row.hidden = Boolean(query) && !row.cells[0].textContent.toLowerCase().includes(query);
    const shown = rows.filter(row => !row.hidden).length;
    get('lineFilterCount').textContent = query ? `${shown} of ${rows.length} items` : '';
    get('bulkConditionLabel').textContent = query ? `Set condition for ${shown} shown` : 'Set condition for all items';
    get('bulkCondition').disabled = !shown;
  }
  onChange('lineRows', () => {
    if (!current) return;
    rendered = commercialInputs.map(item => ({item, hsn: item.hsn.value, condition: item.condition.value}));
    get('lineFilter').value = '';
    get('lineFilterField').hidden = current.lines.length < 7;
    get('bulkConditionField').hidden = rendered.length < 2;
    get('lineTools').hidden = get('lineFilterField').hidden && get('bulkConditionField').hidden;
    applyFilter();
    renderItemState();
  });
  get('lineFilter').oninput = applyFilter;
  /* A filtered-out row cannot receive focus, so show everything first. */
  get('completeItemDetails').addEventListener('click', () => { get('lineFilter').value = ''; applyFilter(); }, true);
  get('bulkCondition').onchange = () => {
    const value = get('bulkCondition').value;
    if (!value) return;
    for (const {item} of rendered) {
      if (item.condition.closest('tr').hidden || item.condition.value === value) continue;
      item.condition.value = value;
      item.condition.dispatchEvent(new Event('change', {bubbles: true}));
    }
    get('bulkCondition').value = '';
  };
  get('discardItemDetails').onclick = () => {
    for (const {item, hsn, condition} of changedItems()) {
      item.hsn.value = hsn;
      item.condition.value = condition;
      item.condition.dispatchEvent(new Event('change', {bubbles: true}));
    }
  };

  function renderItemState() {
    const changed = changedItems();
    for (const {item} of rendered) item.condition.closest('tr')?.classList.toggle('is-changed', changed.some(entry => entry.item === item));
    get('discardItemDetails').hidden = !changed.length;
    get('discardItemDetails').disabled = savingCommercial;
    get('discardItemDetails').textContent = `Discard ${changed.length} change${changed.length === 1 ? '' : 's'}`;
    for (const {item} of rendered) item.condition.dataset.condition = item.condition.value;
    renderSteps();
    get('jumpToInvoice').hidden = !get('piReadiness').classList.contains('is-ready') || get('piForm').hidden;
  }
  /* orders.js rewrites this title every time it re-evaluates the items. */
  onChange('readinessTitle', renderItemState);

  /* ---------- Invoice shortcuts ---------- */
  get('jumpToInvoice').onclick = () => {
    get('piForm').closest('section').scrollIntoView({behavior: 'smooth', block: 'start'});
    get('piForm').querySelector('[role=radio][tabindex="0"]')?.focus({preventScroll: true});
  };
  /* ---------- Orders list: readable status ---------- */
  onChange('orders', () => {
    for (const row of get('orders').rows) {
      const cell = row.cells[4];
      if (cell && !cell.firstElementChild) cell.replaceChildren(make('span', cell.textContent, 'record-chip is-' + tone(cell.textContent)));
    }
  });

  /* ---------- Unsaved work ---------- */
  const edited = new Set();
  const panels = {editor: 'the PI form', lineForm: 'the item editor', discountForm: 'the discount', lineDrafts: 'the new SKU lines', piPreview: 'the invoice preview'};
  for (const id of Object.keys(panels)) {
    const track = event => {
      if (!event.isTrusted) return;
      edited.add(id);
      if (id === 'piPreview') get(id).dataset.unsaved = 'true';
    };
    const clear = () => { edited.delete(id); delete get(id).dataset.unsaved; };
    get(id).addEventListener('input', track);
    get(id).addEventListener('change', track);
    onChange(id, clear, {attributes: true, attributeFilter: ['hidden']});
    if (id === 'piPreview' || id === 'lineDrafts') onChange(id, clear);
  }
  get('lineRows').addEventListener('click', event => { if (event.target.closest('.order-action-icon')) edited.delete('lineForm'); });

  function unsaved() {
    if (isOpen('editor')) return edited.has('editor') ? panels.editor : '';
    if (!isOpen('detail')) return '';
    if (changedItems().length) return 'the item details';
    const id = Object.keys(panels).find(key => key !== 'editor' && edited.has(key) && isOpen(key));
    return id ? panels[id] : '';
  }
  /* The Clients & PI dialog asks this before it closes. */
  window.piWorkspaceUnsaved = unsaved;
  document.addEventListener('click', event => {
    if (!event.target.closest?.('#cancel,#closeDetail,#editOrder,.record-fact-action')) return;
    const place = unsaved();
    if (!place) return;
    if (window.confirm(`You have unsaved changes in ${place}. Continue without saving?`)) {
      edited.clear();
      rendered = [];
    } else {
      event.preventDefault();
      event.stopImmediatePropagation();
    }
  }, true);
  if (!embedded) window.addEventListener('beforeunload', event => { if (unsaved()) event.preventDefault(); });

  /* ---------- Focus and keyboard ---------- */
  onChange('editor', () => {
    if (!isOpen('editor') || !focusPurchaseOrder) return;
    focusPurchaseOrder = false;
    get('po_reference').focus({preventScroll: true});
  }, {attributes: true, attributeFilter: ['hidden']});
  onChange('lineForm', () => {
    if (isOpen('lineForm')) get('lineForm').querySelector('input:not([readonly]),select:not([disabled])')?.focus({preventScroll: true});
  }, {attributes: true, attributeFilter: ['hidden']});

  document.addEventListener('keydown', event => {
    if (event.key === 'Escape') {
      for (const [form, cancel] of [['lineForm', 'cancelLine'], ['discountForm', 'cancelDiscount']]) {
        if (get(form).contains(event.target) && !edited.has(form)) { event.preventDefault(); get(cancel).click(); return; }
      }
      return;
    }
    if (event.key.toLowerCase() !== 's' || !(event.ctrlKey || event.metaKey) || event.shiftKey || event.altKey) return;
    if (get('piPreview').contains(event.target)) return;
    const button = isOpen('editor') ? get('save')
      : !isOpen('detail') || !isOpen('itemsTab') ? null
      : isOpen('lineForm') ? get('lineForm').querySelector('button[type="submit"]')
      : get('saveItemDetails');
    if (!button) return;
    event.preventDefault();
    if (!event.repeat && !button.disabled && !button.hidden) button.click();
  });
  /* ---------- Progress: what is done and what is next ---------- */
  function renderSteps() {
    if (!current) return;
    const {order, lines} = current;
    const missing = lines.some(line => !line.hsn_code || !line.item_condition);
    const show = node => node.scrollIntoView({behavior: 'smooth', block: 'start'});
    const items = () => { selectOrderTab('items'); show(get('skuSection')); };
    const steps = [
      ['Items added', lines.length > 0, () => { items(); if (!lines.length && order.can_edit && !isOpen('lineDrafts')) get('addLine').click(); }],
      ['Item details', lines.length > 0 && !missing, () => { if (missing && order.can_edit) get('completeItemDetails').click(); else items(); }],
      ['PO number', Boolean(order.po_reference), () => { if (order.po_reference || !order.can_edit) selectOrderTab('details'); else get('detailFacts').querySelector('.record-fact-action')?.click(); }],
      ['Invoice generated', get('invoiceList').children.length > 0, () => { selectOrderTab('items'); show(get('invoiceList').closest('section')); }],
    ];
    const next = steps.findIndex(([, done]) => !done);
    get('recordSteps').replaceChildren(...steps.map(([label, done, go], index) => {
      const step = make('li', null, done ? 'is-done' : index === next ? 'is-next' : '');
      const button = make('button', label);
      button.type = 'button';
      button.append(make('span', done ? ' (done)' : index === next ? ' (next step)' : ' (to do)', 'sr-only'));
      button.onclick = go;
      step.append(button);
      return step;
    }));
    get('recordSteps').hidden = false;
  }
  onChange('invoiceList', renderSteps);

  /* ---------- Direct choices in place of short dropdowns ----------
     The original <select> stays in the form as the single source of truth, so
     orders.js reads, validates and reacts to it exactly as before. */
  const choiceGroups = [];
  const syncChoices = () => choiceGroups.forEach(sync => sync());
  const announce = (control, type) => {
    const form = control.closest('form')?.id;
    if (form in panels) edited.add(form);
    control.dispatchEvent(new Event(type, {bubbles: true}));
  };
  function directChoices(id, className, labels = {}) {
    const select = get(id);
    const label = select.closest('.form-field').querySelector('label');
    label.id ||= id + 'Label';
    const group = make('div', null, 'choices ' + className);
    group.setAttribute('role', 'radiogroup');
    group.setAttribute('aria-labelledby', label.id);
    const buttons = [...select.options].filter(option => option.value).map(option => {
      const button = make('button', labels[option.value] || option.textContent);
      button.type = 'button';
      button.dataset.value = option.value;
      button.setAttribute('role', 'radio');
      button.onclick = () => {
        if (select.value === option.value) return;
        select.value = option.value;
        announce(select, 'change');
      };
      return button;
    });
    const sync = () => {
      const selected = buttons.findIndex(button => button.dataset.value === select.value);
      buttons.forEach((button, index) => {
        button.setAttribute('aria-checked', String(index === selected));
        button.tabIndex = index === Math.max(0, selected) ? 0 : -1;
        button.disabled = select.disabled;
        if (id === 'piCurrency') button.classList.toggle('is-order-currency', button.dataset.value === current?.order.currency);
      });
      if (selected >= 0) group.classList.remove('is-invalid');
    };
    group.onkeydown = event => {
      const step = {ArrowRight: 1, ArrowDown: 1, ArrowLeft: -1, ArrowUp: -1}[event.key];
      if (!step) return;
      event.preventDefault();
      const next = buttons[(buttons.indexOf(event.target) + step + buttons.length) % buttons.length];
      next.click();
      next.focus();
    };
    select.classList.add('choice-source');
    select.tabIndex = -1;
    select.setAttribute('aria-hidden', 'true');
    select.addEventListener('change', sync);
    select.addEventListener('invalid', () => group.classList.add('is-invalid'));
    select.after(group);
    group.append(...buttons);
    choiceGroups.push(sync);
    sync();
  }
  directChoices('piCurrency', 'choices--tiles', {AED: 'AED', GBP: 'GBP', EUR: 'EUR', SGD: 'SGD'});
  directChoices('lineUom', 'choices--segment', {set: 'Set'});
  directChoices('lineCondition', 'choices--condition');
  directChoices('discountMethod', 'choices--segment', {individual: 'Each SKU', shared: 'Same for selected'});
  directChoices('discountType', 'choices--segment', {percent: 'Percentage', amount: 'Amount per unit'});
  directChoices('discountScope', 'choices--segment', {all: 'All SKUs', single: 'One SKU', multiple: 'Several SKUs', total: 'PI total'});

  /* ---------- Live figures ---------- */
  const calm = matchMedia('(prefers-reduced-motion: reduce)');
  const money = value => formattedAmount(Number(value).toFixed(2));
  const running = new WeakMap();
  function showFigure(node, value, instant = false) {
    const from = Number(node.dataset.value || 0);
    cancelAnimationFrame(running.get(node));
    node.dataset.value = value;
    if (instant || calm.matches || from === value) { node.textContent = money(value); return; }
    const started = performance.now();
    const tick = now => {
      const progress = Math.min(1, (now - started) / 260);
      node.textContent = money(from + (value - from) * (1 - (1 - progress) ** 3));
      if (progress < 1) running.set(node, requestAnimationFrame(tick));
    };
    running.set(node, requestAnimationFrame(tick));
  }

  /* Item editor: quantity stepper and line total */
  const quantity = get('lineQuantity');
  const stepper = make('div', null, 'stepper');
  quantity.before(stepper);
  const stepButton = (text, label, change) => {
    const button = make('button', text);
    button.type = 'button';
    button.setAttribute('aria-label', label);
    button.onclick = () => {
      quantity.value = Math.min(999999, Math.max(1, (Math.trunc(Number(quantity.value)) || 0) + change));
      announce(quantity, 'input');
    };
    return button;
  };
  stepper.append(stepButton('−', 'Decrease quantity', -1), quantity, stepButton('+', 'Increase quantity', 1));
  let savedLineTotal = 0;
  const lineTotal = () => (Number(get('linePrice').value) || 0) * (Number(quantity.value) || 0);
  function renderTicket(instant = false) {
    const total = lineTotal(), currency = get('lineCurrency').value, change = total - savedLineTotal;
    get('ticketCurrency').textContent = currency;
    showFigure(get('ticketTotal'), total, instant);
    get('ticketMath').textContent = `${quantity.value || 0} ${get('lineUom').selectedOptions[0]?.textContent || ''} × ${money(get('linePrice').value || 0)}`;
    get('ticketSaved').textContent = money(savedLineTotal);
    get('ticketChange').textContent = Math.abs(change) < 0.005 ? 'No change' : (change > 0 ? '+' : '−') + money(Math.abs(change));
    get('ticketChangeRow').className = Math.abs(change) < 0.005 ? '' : 'is-strong';
    stepper.children[0].disabled = quantity.readOnly || Number(quantity.value) <= 1;
    stepper.children[2].disabled = quantity.readOnly;
  }
  get('lineForm').addEventListener('input', () => renderTicket());
  get('lineForm').addEventListener('change', () => renderTicket());
  /* orders.js scrolls to the editor once all its fields are filled, including when
     another item is opened while the editor is already showing. */
  get('lineForm').scrollIntoView = function (options) {
    savedLineTotal = lineTotal();
    get('lineTicket').hidden = false;
    syncChoices();
    renderTicket(true);
    [...get('lineRows').rows].forEach((row, index) => row.classList.toggle('is-editing', current?.lines[index]?.id === editingLine));
    Element.prototype.scrollIntoView.call(this, options);
  };
  onChange('lineForm', () => {
    if (!isOpen('lineForm')) get('lineRows').querySelector('.is-editing')?.classList.remove('is-editing');
  }, {attributes: true, attributeFilter: ['hidden']});

  /* Discount: presets, sliders, per-row savings and the running total */
  let discountRows = [];
  const limit = () => maximumDiscountPercent === null ? 100 : Number(maximumDiscountPercent);
  const paintSlider = (slider, value, max) => {
    slider.max = max;
    slider.value = value;
    slider.style.setProperty('--fill', `${max ? Math.min(100, value / max * 100) : 0}%`);
  };
  function setDiscount(input, value) {
    input.value = get('discountType').value === 'amount' ? Number(value).toFixed(2) : String(Number(value));
    announce(input, 'input');
  }
  function buildDiscountRows() {
    if (!current || !discountPriceInputs.length) return;
    discountRows = discountPriceInputs.map((price, index) => {
      const input = discountRowInputs[index], line = current.lines[index], row = price.closest('tr');
      row.cells[0].append(make('small', line.description, 'discount-item-name'));
      const slider = make('input');
      slider.type = 'range';
      slider.min = 0;
      slider.tabIndex = -1;
      slider.setAttribute('aria-label', `Discount slider for ${line.sku}`);
      slider.oninput = event => { event.stopPropagation(); setDiscount(input, slider.value); };
      const cell = make('div', null, 'discount-cell');
      input.before(cell);
      cell.append(slider, input);
      const shown = make('strong'), saving = make('small');
      price.classList.add('choice-source');
      price.tabIndex = -1;
      price.after(shown, saving);
      return {price, input, slider, shown, saving, row, choice: discountChoices[index], original: Number(price.dataset.original), quantity: Number(line.quantity)};
    });
    get('discountCard').hidden = false;
    syncChoices();
    renderDiscount(true);
  }
  function renderDiscount(instant = false) {
    if (!discountRows.length || !current) return;
    const total = get('discountScope').value === 'total', shared = get('discountMethod').value === 'shared';
    const amount = get('discountType').value === 'amount', currency = current.order.currency, max = limit();
    const all = discountRows.reduce((sum, row) => sum + row.original * row.quantity, 0);
    let before = 0, after = 0, highest = 0, count = 0;
    for (const row of discountRows) {
      const selected = row.choice.checked, price = Number(row.price.value) || 0, value = Number(row.input.value) || 0;
      row.row.classList.toggle('is-skipped', !selected);
      row.slider.hidden = shared;
      row.slider.step = amount ? 0.01 : 0.5;
      paintSlider(row.slider, value, amount ? Math.floor(row.original * max) / 100 : max);
      row.shown.textContent = `${currency} ${money(selected ? price : row.original)}`;
      const off = selected ? row.original - price : 0;
      row.saving.textContent = Math.abs(off) < 0.005 ? 'No discount' : `${off > 0 ? '−' : '+'}${money(Math.abs(off))} per unit`;
      row.row.classList.remove('is-over');
      if (!selected) continue;
      count++;
      before += row.original * row.quantity;
      after += price * row.quantity;
      const percent = amount ? (row.original ? value / row.original * 100 : 0) : value;
      row.row.classList.toggle('is-over', maximumDiscountPercent !== null && percent > max + 1e-6);
      highest = Math.max(highest, percent);
    }
    const main = Number(get('discountValue').value) || 0;
    if (total) {
      before = all;
      after = Math.max(0, all - (amount ? main : all * main / 100));
      highest = amount ? (all ? main / all * 100 : 0) : main;
    }
    const saved = before - after;
    get('dealCurrency').textContent = currency;
    showFigure(get('dealSaved'), Math.round(saved * 100) / 100, instant);
    get('dealBefore').textContent = money(before);
    get('dealAfter').textContent = money(after);
    get('dealNote').textContent = total ? 'Taken off the PI total' : count ? `Across ${count} of ${discountRows.length} SKUs` : 'Select an item to begin';
    const over = maximumDiscountPercent !== null && highest > max + 1e-6;
    get('dealGauge').hidden = maximumDiscountPercent === null;
    get('dealGauge').classList.toggle('is-over', over);
    get('dealGauge').style.setProperty('--fill', `${Math.min(100, max ? highest / max * 100 : 0)}%`);
    get('dealLimit').textContent = over ? `${compactDiscountNumber(highest.toFixed(2))}% is above the ${max}% limit` : `Highest discount ${compactDiscountNumber(highest.toFixed(2))}% of ${max}% allowed`;

    /* Quick set: presets for percentages, one slider when a single value drives the discount */
    const single = total || shared;
    get('discountSlider').hidden = !single;
    get('discountSlider').step = amount ? 0.01 : 0.5;
    const smallest = Math.min(...discountRows.filter(row => row.choice.checked).map(row => row.original));
    const top = !amount ? max : Math.floor((total ? all : Number.isFinite(smallest) ? smallest : 0) * max) / 100;
    if (single) paintSlider(get('discountSlider'), main, top);
    get('discountQuick').hidden = amount && !single;
    get('discountQuickLabel').textContent = single ? 'Quick set' : 'Set all selected to';
    const presets = amount ? [] : [...new Set([0, 5, 10, 15, max].filter(value => value <= max))].sort((a, b) => a - b);
    const key = presets.join() + (maximumDiscountPercent === null);
    if (get('discountPresets').dataset.key !== key) {
      get('discountPresets').dataset.key = key;
      get('discountPresets').replaceChildren(...presets.map(value => {
        const button = make('button', value === max && maximumDiscountPercent !== null ? `Max ${value}%` : `${value}%`);
        button.type = 'button';
        button.dataset.value = value;
        button.onclick = () => {
          if (get('discountMethod').value === 'shared' || get('discountScope').value === 'total') setDiscount(get('discountValue'), value);
          else for (const row of discountRows) if (row.choice.checked) setDiscount(row.input, value);
        };
        return button;
      }));
    }
    const values = single ? [main] : discountRows.filter(row => row.choice.checked).map(row => Number(row.input.value) || 0);
    for (const button of get('discountPresets').children) {
      button.disabled = !total && !count;
      button.setAttribute('aria-pressed', String(values.length > 0 && values.every(value => value === Number(button.dataset.value))));
    }
  }
  get('discountSlider').oninput = event => { event.stopPropagation(); setDiscount(get('discountValue'), get('discountSlider').value); };
  get('discountForm').addEventListener('input', () => renderDiscount());
  get('discountForm').addEventListener('change', () => renderDiscount());
  onChange('discountSkuChoices', buildDiscountRows);
  onChange('discountLimitHint', () => renderDiscount(true));

  for (const id of ['save', 'saveItemDetails']) get(id).title = 'Ctrl + S';
})();
