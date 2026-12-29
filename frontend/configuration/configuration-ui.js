/* Configuration page interface helpers.
   Purely additive: this file never calls the API and saves only by submitting the
   page's own forms, so every rule in configuration.js still applies. Without it the
   page works as plain forms. It loads before configuration.js so that it can note
   each saved value as configuration.js fills it in. */
(() => {
  const get = id => document.getElementById(id);
  const find = (name, value) => document.querySelector(`[data-cfg-${name}="${value}"]`);
  const make = (tag, className, text) => {
    const node = document.createElement(tag);
    if (className) node.className = className;
    if (text != null) node.textContent = text;
    return node;
  };
  const button = (className, text, onClick) => {
    const node = make('button', className, text);
    node.type = 'button';
    node.addEventListener('click', onClick);
    return node;
  };
  const watch = (node, callback, options = {childList: true}) => new MutationObserver(callback).observe(node, options);
  const amount = value => value.toLocaleString('en-US', {minimumFractionDigits: 2, maximumFractionDigits: 2});
  const count = value => value.toLocaleString('en-US');
  const layout = document.querySelector('.cfg-layout');
  layout.classList.add('cfg-js');

  /* ---------- Saved value and draft for each setting ---------- */
  const nativeValue = Object.getOwnPropertyDescriptor(HTMLInputElement.prototype, 'value');
  const fields = {};

  function track(key, {inputId, formId, messageId, name, show, keepDraft = false, confirmOnMessage = false}) {
    const input = get(inputId);
    const form = get(formId);
    const message = get(messageId);
    const read = () => nativeValue.get.call(input);
    const write = value => nativeValue.set.call(input, value);
    const same = (a, b) => input.type === 'number' && a !== '' && b !== '' ? Number(a) === Number(b) : a.trim() === b.trim();
    let submitted = null;
    const field = {
      key, input, form, name, show, read,
      saved: null,
      get dirty() { return field.saved !== null && !same(read(), field.saved); },
      edit(value) {
        write(value);
        input.dispatchEvent(new Event('input', {bubbles: true}));
      },
      undo() { field.edit(field.saved); },
    };

    // configuration.js assigns input.value only with values that came from the server.
    Object.defineProperty(input, 'value', {
      configurable: true,
      get: read,
      set(value) {
        const draft = keepDraft && field.dirty && submitted === null ? read() : null;
        write(value);
        field.saved = read();
        if (draft !== null) write(draft);   // a background refresh must not wipe an unsaved edit
        queueMicrotask(refresh);            // never run display code inside configuration.js
      },
    });
    input.addEventListener('input', () => refresh());

    form.addEventListener('submit', () => {
      submitted = read();
      form.dataset.busy = '';
    });
    watch(message, () => {
      if (submitted === null) return;
      if (confirmOnMessage && message.textContent && !message.classList.contains('error')) field.saved = submitted;
      submitted = null;
      delete form.dataset.busy;
      refresh();
    });

    const actions = find('actions', key);
    field.was = make('span', 'cfg-was');
    field.undoButton = button('cfg-undo', 'Undo', () => { field.undo(); input.focus(); });
    field.undoButton.setAttribute('aria-label', `Undo change to ${name}`);
    const note = make('span', 'cfg-change');
    note.append(field.was, field.undoButton);
    actions.prepend(note);
    fields[key] = field;
  }

  track('hsn', {inputId: 'hsnCode', formId: 'settingsForm', messageId: 'message', name: 'HSN code', show: value => value || 'Not set'});
  track('discount', {inputId: 'discountLimit', formId: 'discountLimitForm', messageId: 'discountLimitMessage', name: 'PI discount', confirmOnMessage: true, show: value => value === '' ? 'Not set' : `${Number(value)}%`});
  track('sku', {inputId: 'skuLookupLimit', formId: 'skuLookupLimitForm', messageId: 'skuLookupLimitMessage', name: 'SKU lookup limit', show: value => value === '' ? 'Not set' : `${count(Number(value))} SKUs`});
  track('counter', {inputId: 'piNumberLastUsed', formId: 'piNumberCounterForm', messageId: 'piNumberCounterMessage', name: 'PI numbering', show: value => value === '' ? 'Not set' : `Last used ${value}`});
  track('prefix', {inputId: 'piPrefix', formId: 'departmentPrefixForm', messageId: 'prefixMessage', name: 'Department prefix', show: value => value || 'No prefix'});
  track('interval', {inputId: 'rateRefreshHours', formId: 'currencyRatesForm', messageId: 'currencyRatesMessage', name: 'Refresh interval', keepDraft: true, show: value => value === '' ? 'Not set' : `${Number(value)} hours`});

  /* ---------- Sliders and quick choices ---------- */
  const synced = [];
  function slider(key, {min, max, step, label}) {
    const {input} = fields[key];
    const range = make('input', 'cfg-range');
    Object.assign(range, {type: 'range', min, max, step});
    range.setAttribute('aria-label', label);
    range.addEventListener('input', () => fields[key].edit(range.value));
    input.closest('.cfg-affix').after(range);
    synced.push(() => {
      const value = Number(input.value) || 0;
      if (document.activeElement !== range || Number(range.value) !== value) range.value = value;
      range.style.setProperty('--fill', `${Math.min(100, Math.max(0, (value - min) / (max - min) * 100))}%`);
      range.disabled = input.disabled;
    });
  }
  function presets(key, host, label, choices) {
    host.setAttribute('role', 'group');
    host.setAttribute('aria-label', label);
    choices.forEach(([value, text]) => {
      const chip = button('cfg-chip', text, () => fields[key].edit(value));
      host.append(chip);
      synced.push(() => chip.setAttribute('aria-pressed', String(fields[key].read() !== '' && Number(fields[key].read()) === value)));
    });
  }
  slider('discount', {min: 0, max: 100, step: 0.5, label: 'Maximum discount, percent'});
  slider('sku', {min: 1, max: 500, step: 1, label: 'Maximum SKUs per request'});
  const discountChips = make('div', 'cfg-presets');
  document.querySelector('#discountLimitForm .cfg-range').after(discountChips);
  presets('discount', discountChips, 'Common discount limits', [[0, '0%'], [5, '5%'], [10, '10%'], [15, '15%'], [20, '20%']]);
  const skuChips = make('div', 'cfg-presets');
  document.querySelector('#skuLookupLimitForm .cfg-range').after(skuChips);
  presets('sku', skuChips, 'Common SKU limits', [[25, '25'], [50, '50'], [100, '100'], [250, '250'], [500, '500']]);
  presets('interval', find('presets', 'interval'), 'Common refresh intervals', [[6, '6 hours'], [12, '12 hours'], [24, 'Daily'], [168, 'Weekly']]);

  /* ---------- What each value means, live ---------- */
  function say(key, nodes, warn = false) {
    const host = find('readout', key);
    host.classList.toggle('is-warn', warn);
    host.replaceChildren(...nodes);
  }
  const line = (...parts) => {
    const node = make('p');
    parts.forEach(part => node.append(Array.isArray(part) ? make('strong', '', part[0]) : part));
    return node;
  };

  const hsnLevels = ['Chapter', 'Heading', 'Subheading', 'Tariff item'];
  function renderHsn() {
    const value = fields.hsn.read().trim();
    const levels = make('ol', 'cfg-hsn');
    hsnLevels.forEach((label, index) => {
      const pair = value.slice(index * 2, index * 2 + 2);
      const level = make('li', pair.length === 2 ? 'is-set' : '');
      level.append(make('strong', '', pair.padEnd(2, '–')), make('span', '', label));
      levels.append(level);
    });
    const digits = /^\d*$/.test(value);
    const valid = digits && [0, 4, 6, 8].includes(value.length);
    const nodes = [levels];
    if (!valid) nodes.push(line(digits ? `${value.length} ${value.length === 1 ? 'digit' : 'digits'} so far. Use 4, 6 or 8.` : 'Use digits only.'));
    say('hsn', nodes, !valid);
  }

  function renderDiscount() {
    const raw = fields.discount.read();
    if (raw === '') return say('discount', []);
    const value = Number(raw);
    if (value < 0 || value > 100) return say('discount', [line('Choose a limit from 0 to 100%.')], true);
    if (value === 0) return say('discount', [line('At 0%, nobody can give a discount or lower an invoice price.')], true);
    if (value === 100) return say('discount', [line('At 100%, an item can be discounted to zero.')], true);
    const price = make('div', 'cfg-price');
    const bar = make('div', 'cfg-price-bar');
    bar.setAttribute('aria-hidden', 'true');
    const [kept, given] = [make('span'), make('span')];
    kept.style.width = `${100 - value}%`;
    given.style.width = `${value}%`;
    bar.append(kept, given);
    const key = make('div', 'cfg-price-key');
    const [lowest, most] = [make('span', '', 'Lowest price '), make('span', '', 'Most off ')];
    lowest.append(make('strong', '', amount(10000 - value * 100)));
    most.append(make('strong', '', amount(value * 100)));
    key.append(lowest, most);
    price.append(line('For an item priced ', ['10,000.00']), bar, key);
    say('discount', [price]);
  }

  function renderSku() {
    const value = Number(fields.sku.read());
    if (!Number.isInteger(value) || value < 1) return say('sku', []);
    if (value > 500) return say('sku', [line('The highest limit is 500.')], true);
    say('sku', [line(`A request with ${value} ${value === 1 ? 'SKU' : 'SKUs'} goes through. `, [`${value + 1} is rejected.`])]);
  }

  const departmentsList = get('departmentsList');
  const nextNumber = () => {
    const raw = fields.counter.read();
    return raw === '' || !Number.isInteger(Number(raw)) || Number(raw) < 0 ? null : Number(raw) + 1;
  };
  function renderCounter() {
    const next = nextNumber();
    if (next === null) return say('counter', []);
    const prefixes = [...new Set(departmentRows().map(row => row.prefix).filter(Boolean))];
    const ticket = make('div', 'cfg-ticket');
    ticket.append(make('span', 'cfg-ticket-label', 'Next PI number'), make('strong', '', String(next)));
    if (prefixes.length) {
      const shown = prefixes.slice(0, 3).map(prefix => `${prefix}/${next}`).join(', ');
      const more = prefixes.length > 3 ? ` and ${prefixes.length - 3} more` : '';
      ticket.append(make('span', 'cfg-ticket-note', `${shown}${more}, whichever department is first`));
    }
    const nodes = [ticket];
    const {saved} = fields.counter;
    const lowered = saved !== null && saved !== '' && next <= Number(saved);
    if (lowered) nodes.push(line(`Lower than the saved number ${saved}. `, [next === Number(saved) ? `${next} could be used twice.` : `${next} to ${saved} could be used twice.`]));
    say('counter', nodes, lowered);
  }

  /* ---------- Departments ---------- */
  const prefixForm = get('departmentPrefixForm');
  const prefixSelect = get('prefixDepartment');
  const departmentRows = () => [...departmentsList.children].map(decorate).map(item => ({item, name: item.dataset.name, prefix: item.dataset.prefix}));

  function editPrefix(name) {
    const option = [...prefixSelect.options].find(choice => choice.textContent === name);
    if (!option) return;
    if (prefixSelect.value !== option.value) {
      prefixSelect.value = option.value;
      prefixSelect.dispatchEvent(new Event('change', {bubbles: true}));
    }
    prefixForm.scrollIntoView({block: 'nearest', behavior: reduceMotion.matches ? 'auto' : 'smooth'});
    fields.prefix.input.focus({preventScroll: true});
    fields.prefix.input.select();
  }
  function decorate(item) {
    // configuration.js writes each row as "Name" or "Name · PREFIX/".
    if (item.dataset.name === undefined) {
      const [, name, prefix] = item.textContent.match(/^(.*) · (.+)\/$/s) || [null, item.textContent, ''];
      item.dataset.name = name;
      item.dataset.prefix = prefix;
      const initial = make('span', 'cfg-dept-initial', name.trim().charAt(0) || '?');
      initial.setAttribute('aria-hidden', 'true');
      const edit = button('cfg-dept-edit', prefix ? 'Edit prefix' : 'Add prefix', () => editPrefix(name));
      edit.setAttribute('aria-label', `${edit.textContent} for ${name}`);
      item.replaceChildren(initial, make('span', 'cfg-dept-name', name),
        make('span', 'cfg-dept-prefix' + (prefix ? '' : ' is-none'), prefix ? `${prefix}/` : 'No PI prefix'), edit);
    }
    return item;
  }
  function renderDepartments() {
    const rows = departmentRows();
    const canEdit = !prefixForm.hidden;
    rows.forEach(({item, name}) => {
      item.querySelector('.cfg-dept-edit').hidden = !canEdit;
      item.classList.toggle('is-editing', canEdit && prefixSelect.selectedOptions[0]?.textContent === name);
    });
  }
  function renderPrefix() {
    const value = fields.prefix.read().trim();
    const next = nextNumber();
    if (!value) return say('prefix', []);
    say('prefix', [next === null ? line('PI numbers start with ', [`${value}/`]) : line('Next PI from this department: ', [`${value}/${next}`])]);
  }
  function renderNewDepartment() {
    const name = get('departmentName').value.trim().toLowerCase();
    const existing = name && departmentRows().find(row => row.name.trim().toLowerCase() === name);
    say('newDepartment', existing ? [line([existing.name], ' is already in the list.')] : [], Boolean(existing));
  }

  /* ---------- Currency converter ---------- */
  const codes = ['INR', 'AED', 'GBP', 'EUR', 'SGD'];
  const convert = get('cfgConvertAmount');
  function renderConverted() {
    const dollars = Number(convert.value);
    const usable = convert.value !== '' && Number.isFinite(dollars) && dollars >= 0;
    codes.forEach(code => {
      const rate = Number(get('rate' + code).textContent);
      const host = find('converted', code);
      host.replaceChildren();
      if (!usable || !(rate > 0)) return;
      host.append(make('span', '', `${dollars.toLocaleString('en-US')} USD is`), make('strong', '', `${code} ${amount(dollars * rate)}`));
    });
  }
  document.querySelector('[data-cfg-converter]').hidden = false;
  convert.addEventListener('input', renderConverted);
  codes.forEach(code => watch(get('rate' + code), renderConverted));

  /* ---------- Section list with the saved values ---------- */
  const reduceMotion = window.matchMedia('(prefers-reduced-motion: reduce)');
  const nav = document.querySelector('.cfg-nav');
  const navList = nav.querySelector('ul');
  const sections = [...nav.querySelectorAll('a[data-cfg-target]')]
    .map(link => ({link, item: link.closest('li'), section: get(link.dataset.cfgTarget)}))
    .filter(entry => entry.section);
  const health = get('currencyRateHealth');
  const sectionFields = {hsn: ['hsn'], discount: ['discount'], sku: ['sku'], counter: ['counter'], departments: ['prefix'], rates: ['interval']};

  function renderNav() {
    const values = {
      hsn: fields.hsn.saved, discount: fields.discount.saved, sku: fields.sku.saved, counter: fields.counter.saved,
    };
    Object.keys(sectionFields).forEach(key => {
      const host = find('value', key);
      let text;
      if (key === 'departments') text = departmentsList.children.length ? String(departmentsList.children.length) : '';
      else if (key === 'rates') text = health.textContent.replace(/^Rates (.)/, (match, first) => first.toUpperCase());
      else text = values[key] === null ? '' : fields[key].show(values[key]);
      const unsaved = sectionFields[key].some(name => fields[name].dirty);
      host.textContent = unsaved ? 'Unsaved change' : text;
      host.classList.toggle('is-unsaved', unsaved);
      host.classList.toggle('is-stale', key === 'rates' && !unsaved && health.classList.contains('is-stale'));
    });
  }
  watch(health, renderNav, {childList: true, attributes: true, attributeFilter: ['class']});

  /* ---------- Unsaved changes ---------- */
  const bar = get('cfgSaveBar');
  const barText = bar.querySelector('p');
  const saveAll = bar.querySelector('[data-cfg-save-all]');
  const dirtyFields = () => Object.values(fields).filter(field => field.dirty);
  function renderDrafts() {
    Object.values(fields).forEach(field => {
      const {dirty} = field;
      field.form.classList.toggle('is-dirty', dirty);
      field.form.closest('.settings-card').classList.toggle('has-draft', dirty);
      field.was.textContent = dirty ? `Saved: ${field.show(field.saved)}` : '';
      field.undoButton.hidden = !dirty;
    });
    const drafts = dirtyFields();
    // One change is handled on its own card; the bar is for when there are several.
    bar.hidden = drafts.length < 2;
    const text = bar.hidden ? '' : `${drafts.length} unsaved changes: ${drafts.map(field => field.name).join(', ')}`;
    if (barText.textContent !== text) barText.textContent = text;
  }
  saveAll.addEventListener('click', () => {
    const drafts = dirtyFields();
    const invalid = drafts.find(field => !field.form.checkValidity());
    if (invalid) {
      invalid.form.reportValidity();
      return;
    }
    drafts.forEach(field => field.form.requestSubmit());
  });
  bar.querySelector('[data-cfg-discard]').addEventListener('click', () => dirtyFields().forEach(field => field.undo()));

  function refresh() {
    renderHsn(); renderDiscount(); renderSku(); renderCounter();
    renderDepartments(); renderPrefix(); renderNewDepartment();
    synced.forEach(sync => sync());
    renderDrafts();
    renderNav();
  }

  watch(departmentsList, refresh);
  watch(prefixForm, refresh, {attributes: true, attributeFilter: ['hidden']});
  prefixSelect.addEventListener('change', () => refresh());
  get('departmentName').addEventListener('input', renderNewDepartment);
  const refreshRates = get('refreshCurrencyRates');
  watch(refreshRates, () => { refreshRates.toggleAttribute('data-busy', refreshRates.disabled); }, {attributes: true, attributeFilter: ['disabled']});

  /* ---------- Follow the section on screen ---------- */
  let active = null;
  let pinned = null;     // section the user just clicked; stays marked while it is on screen
  let pinnedAt = 0;
  let ticking = false;
  sections.forEach(entry => entry.section.setAttribute('tabindex', '-1'));
  const syncVisibility = () => sections.forEach(entry => { entry.item.hidden = entry.section.hidden; });

  function mark(entry) {
    if (entry === active) return;
    active = entry;
    sections.forEach(other => {
      const on = other === entry;
      other.link.classList.toggle('is-active', on);
      if (on) other.link.setAttribute('aria-current', 'location');
      else other.link.removeAttribute('aria-current');
    });
    if (navList.scrollWidth > navList.clientWidth) {   // small screens: keep the active item in view
      const left = entry.link.offsetLeft - (navList.clientWidth - entry.link.offsetWidth) / 2;
      navList.scrollTo({left, behavior: reduceMotion.matches ? 'auto' : 'smooth'});
    }
  }
  function spy() {
    ticking = false;
    const shown = sections.filter(entry => !entry.section.hidden);
    if (!shown.length) return;
    const top = entry => entry.section.getBoundingClientRect().top;
    if (pinned && !pinned.section.hidden) {
      const travelling = performance.now() - pinnedAt < 1200;   // smooth scroll still in progress
      if (travelling || (top(pinned) > -40 && top(pinned) < window.innerHeight * 0.7)) { mark(pinned); return; }
    }
    pinned = null;
    let current = shown[0];
    for (const entry of shown) if (top(entry) <= window.innerHeight * 0.35) current = entry;
    // Cards side by side share the same top: choose the first of that row.
    current = shown.find(entry => Math.abs(top(entry) - top(current)) < 6) || current;
    if (window.scrollY > 0 && window.innerHeight + window.scrollY >= document.documentElement.scrollHeight - 4) current = shown[shown.length - 1];
    mark(current);
  }
  const queueSpy = () => { if (!ticking) { ticking = true; requestAnimationFrame(spy); } };
  // configuration.js reveals sections once permissions are known.
  sections.forEach(entry => watch(entry.section, () => { syncVisibility(); active = null; queueSpy(); }, {attributes: true, attributeFilter: ['hidden']}));
  sections.forEach(entry => entry.link.addEventListener('click', () => {
    pinned = entry;
    pinnedAt = performance.now();
    mark(entry);
    window.setTimeout(() => entry.section.focus({preventScroll: true}), 0);
  }));
  window.addEventListener('scroll', queueSpy, {passive: true});
  window.addEventListener('resize', queueSpy);

  /* ---------- Brief highlight after a successful save ---------- */
  const flashTimers = new WeakMap();
  document.querySelectorAll('.settings-card p[role="status"]').forEach(status => watch(status, () => {
    if (status.classList.contains('error') || !/saved|added|refreshed/i.test(status.textContent)) return;
    const card = status.closest('.settings-card');
    card.classList.add('is-flash');
    clearTimeout(flashTimers.get(card));
    flashTimers.set(card, setTimeout(() => card.classList.remove('is-flash'), 1400));
  }));

  syncVisibility();
  refresh();
  queueSpy();
})();
