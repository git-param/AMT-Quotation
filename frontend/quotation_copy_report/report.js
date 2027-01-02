/* Quotation Copies page.
   The date filter decides what the server returns, and changes only on Apply.
   Name, currency and type narrow the loaded rows at once, without a request.
   The server keeps loaded rows in memory for all users; Refresh reads them again. */
(() => {
  const DATA_URL = '/api/quotation-copies';
  const EXPORT_URL = '/api/quotation-copies/export';
  const DAY_CHECK_MS = 60 * 1000;
  const ROWS_PER_PAGE = 50;
  const VISIBLE_SKUS = 6;
  const INDIA_OFFSET_MS = 5.5 * 60 * 60 * 1000;
  const TYPE_ORDER = ['WhatsApp', 'Email', 'Table'];
  const PERIOD_LABELS = {today: 'Today', all: 'All time', week: 'This week', month: 'This month', year: 'This year', custom: 'Custom dates'};

  const element = id => document.getElementById(id);
  const formatNumber = value => value.toLocaleString('en-IN');

  let copies = [];      // Rows loaded for the applied dates
  let matching = [];    // Rows that also match name, currency and type: shown and exported
  let applied = {period: 'month', from: '', to: ''};  // Dates of the rows on the page
  let chosen = {...applied};                          // Dates picked but maybe not applied yet
  const filters = {name: '', currency: '', types: []};
  let loadedAt = '';    // When the server read the rows from the database
  let lastLoadDay = ''; // India day of the last load attempt
  let loading = false;
  let ready = false;    // True once the first rows have loaded
  let exporting = false;
  let page = 1;

  /* ---------- Dates (always India time) ---------- */

  // Return today's date in India, e.g. 2026-12-25.
  function indiaToday() {
    return new Date(Date.now() + INDIA_OFFSET_MS).toISOString().slice(0, 10);
  }

  // Format a day such as 2026-12-25 as "25 Dec 2026".
  function formatDay(day) {
    return new Date(day + 'T00:00:00Z').toLocaleDateString('en-IN', {timeZone: 'UTC', day: 'numeric', month: 'short', year: 'numeric'});
  }

  // Format the last load time in India time, e.g. "25 Dec, 5:57 pm".
  function formatUpdated(time) {
    return new Date(time).toLocaleString('en-IN', {timeZone: 'Asia/Kolkata', day: 'numeric', month: 'short', hour: 'numeric', minute: '2-digit'});
  }

  /* ---------- Date filter and loading ---------- */

  // Check whether the picked dates differ from the rows on the page.
  function hasNewDates() {
    if (chosen.period !== applied.period) return true;
    return chosen.period === 'custom' && (chosen.from !== applied.from || chosen.to !== applied.to);
  }

  // Return what is wrong with the picked custom dates, or empty text.
  function customDateError() {
    if (chosen.period !== 'custom') return '';
    if (!chosen.from && !chosen.to) return 'Pick a From or To date.';
    return chosen.from && chosen.to && chosen.from > chosen.to ? 'The From date is after the To date.' : '';
  }

  // Show the picked dates and whether Apply is needed.
  function renderDates() {
    for (const button of element('periodButtons').children) button.setAttribute('aria-pressed', String(button.dataset.period === chosen.period));
    const isCustom = chosen.period === 'custom';
    const isNew = hasNewDates();
    element('customDates').hidden = !isCustom;
    element('periodButtons').querySelector('[data-period="custom"]').setAttribute('aria-expanded', String(isCustom));
    element('applyDates').disabled = loading || !isNew || Boolean(customDateError());
    element('refreshReport').disabled = loading;
    let hint = '';
    if (isNew && !loading) hint = customDateError() || `Press Apply to load ${PERIOD_LABELS[chosen.period].toLowerCase()}.`;
    element('dateHint').textContent = hint;
  }

  // Ask the server for the rows of one date filter.
  async function fetchCopies({period, from, to}, refresh) {
    const params = new URLSearchParams({period});
    if (period === 'custom') { params.set('from', from); params.set('to', to); }
    if (refresh) params.set('refresh', '1');
    const response = await fetch(`${DATA_URL}?${params}`);
    const isJson = (response.headers.get('Content-Type') || '').includes('json');
    if (response.ok && isJson) return response.json();
    const problem = isJson ? (await response.json()).error : '';
    throw new Error(problem || 'Unable to load quotation copies. Please try again.');
  }

  // Load the rows for the given dates and show them. refresh makes the server
  // read the database again. If loading fails, the rows on the page stay.
  async function load(dates, {refresh = false, showPage = 1} = {}) {
    if (loading) return;
    const status = element('reportStatus');
    loading = true;
    lastLoadDay = indiaToday();
    status.classList.remove('is-error');
    status.textContent = `Loading ${PERIOD_LABELS[dates.period].toLowerCase()}…`;
    renderDates();
    updateExportButton();
    try {
      const result = await fetchCopies(dates, refresh);
      copies = result.rows;
      applied = {period: dates.period, from: result.from, to: result.to};
      loadedAt = result.loaded_at;
      ready = true;
      page = showPage;
      status.textContent = '';
    } catch (error) {
      status.classList.add('is-error');
      status.textContent = error.message;
    } finally {
      loading = false;
      element('reportUpdated').textContent = ready ? `Updated ${formatUpdated(loadedAt)}` : '';
      renderDates();
      fillFilterOptions();
      applyFilters(page);
    }
  }

  // Read the applied dates again. Picked dates that are not applied stay picked.
  function refreshCopies() {
    load(applied, {refresh: true, showPage: page});
  }

  // Load again once the day changes at 12:00 AM India time.
  function loadIfNewDay() {
    if (lastLoadDay !== indiaToday()) load(applied, {showPage: page});
  }

  /* ---------- Filtering ---------- */

  // Return the type used for filters and colours; unknown types count as Other.
  function typeGroup(copy) {
    return TYPE_ORDER.includes(copy.type) ? copy.type : 'Other';
  }

  // List each person once in the name box, and offer Other only when it is used.
  function fillFilterOptions() {
    const names = [...new Set(copies.map(copy => copy.name))].sort((a, b) => a.localeCompare(b));
    element('nameOptions').replaceChildren(...names.map(name => new Option(name, name)));
    element('otherType').hidden = !filters.types.includes('Other') && !copies.some(copy => typeGroup(copy) === 'Other');
  }

  // Build a test for the name filter. A full name matches only that person;
  // anything shorter matches every name containing it.
  function nameMatcher() {
    const search = filters.name.trim().toLowerCase();
    const isFullName = copies.some(copy => copy.name.toLowerCase() === search);
    return name => isFullName ? name.toLowerCase() === search : name.toLowerCase().includes(search);
  }

  // Narrow the loaded rows by name, currency and type and redraw everything that depends on them.
  function applyFilters(showPage = 1) {
    const matchesName = nameMatcher();
    matching = copies.filter(copy => matchesName(copy.name)
      && (!filters.currency || copy.currency === filters.currency)
      && (!filters.types.length || filters.types.includes(typeGroup(copy))));
    page = Math.min(Math.max(showPage, 1), pageCount());
    renderFilters();
    renderSummary();
    renderTable();
    updateExportButton();
  }

  function pageCount() {
    return Math.max(1, Math.ceil(matching.length / ROWS_PER_PAGE));
  }

  function hasFilters() {
    return Boolean(filters.name.trim() || filters.currency || filters.types.length);
  }

  /* ---------- Drawing ---------- */

  // Create an element with a class and safe text.
  function make(tag, className = '', text = '') {
    const node = document.createElement(tag);
    if (className) node.className = className;
    node.textContent = text;
    return node;
  }

  // Show which filter buttons are active.
  function renderFilters() {
    for (const button of element('currencyButtons').children) button.setAttribute('aria-pressed', String(button.dataset.currency === filters.currency));
    element('clearFilters').hidden = !hasFilters();
  }

  // Fill the navy summary panel from the matching rows.
  function renderSummary() {
    const show = (id, value) => { element(id).textContent = ready ? formatNumber(value) : '–'; };
    show('summaryPeople', new Set(matching.map(copy => copy.name)).size);
    show('summarySkus', matching.reduce((sum, copy) => sum + copy.skus.length, 0));
    show('summaryInr', matching.filter(copy => copy.currency === 'INR').length);
    show('summaryUsd', matching.filter(copy => copy.currency === 'USD').length);
    element('summaryCopies').textContent = ready ? `${formatNumber(matching.length)} ${matching.length === 1 ? 'copy' : 'copies'}` : '–';
    element('summaryPeriod').textContent = PERIOD_LABELS[applied.period];
    element('summaryDates').textContent = ready ? describeDates() : '';
    renderTypes();
  }

  // Describe the applied days in words, e.g. "1 Dec 2026 to 25 Dec 2026".
  function describeDates() {
    const {from, to} = applied;
    if (from && to) return from === to ? formatDay(from) : `${formatDay(from)} to ${formatDay(to)}`;
    if (from) return `From ${formatDay(from)}`;
    return to ? `Up to ${formatDay(to)}` : 'Every recorded copy';
  }

  // Draw the bar and legend showing how many copies went to each channel.
  function renderTypes() {
    const counts = new Map(TYPE_ORDER.map(type => [type, 0]));
    for (const copy of matching) {
      const type = typeGroup(copy);
      counts.set(type, (counts.get(type) || 0) + 1);
    }
    const segments = [];
    const legend = [];
    for (const [type, count] of counts) {
      if (count) {
        const segment = make('span');
        segment.dataset.type = type;
        segment.style.flexGrow = count;
        segment.title = `${type}: ${formatNumber(count)}`;
        segments.push(segment);
      }
      const item = make('li', '', type);
      item.dataset.type = type;
      item.append(make('strong', '', ready ? formatNumber(count) : '–'));
      legend.push(item);
    }
    element('typeBar').replaceChildren(...segments);
    element('typeLegend').replaceChildren(...legend);
  }

  // Draw the current page of the table with its count and page buttons.
  function renderTable() {
    const start = (page - 1) * ROWS_PER_PAGE;
    const visible = matching.slice(start, start + ROWS_PER_PAGE);
    element('reportRows').replaceChildren(...visible.map(makeRow));
    if (ready && !visible.length) element('reportRows').append(makeEmptyRow());

    let count = '';
    if (visible.length) count = `Showing ${formatNumber(start + 1)} to ${formatNumber(start + visible.length)} of ${formatNumber(matching.length)}`;
    element('reportCount').textContent = count;
    element('reportPage').textContent = `Page ${page} of ${pageCount()}`;
    element('reportPrev').disabled = page <= 1;
    element('reportNext').disabled = page >= pageCount();
  }

  // Build one table row. data-label gives each value its heading on phones.
  function makeRow(copy) {
    const row = make('tr');
    const addCell = (label, ...content) => {
      const cell = make('td');
      cell.dataset.label = label;
      cell.append(...content);
      row.append(cell);
    };
    const type = make('span', 'qc-type', copy.type);
    type.dataset.type = typeGroup(copy);
    addCell('Name', make('span', 'qc-name', copy.name));
    addCell('Date & time', ...makeDate(copy));
    addCell('Type', type);
    addCell('Currency', copy.currency ? make('span', 'qc-currency', copy.currency) : '—');
    addCell('SKUs', makeSkus(copy.skus));
    return row;
  }

  // Show the day with the time below it, or the original text if it is not a date.
  function makeDate(copy) {
    if (!/^\d{4}-\d\d-\d\dT/.test(copy.created_at)) return [copy.created_at || '—'];
    const time = new Date(copy.created_at + 'Z').toLocaleTimeString('en-IN', {timeZone: 'UTC', hour: 'numeric', minute: '2-digit'});
    return [make('span', 'qc-day', formatDay(copy.created_at.slice(0, 10))), make('span', 'qc-time', time)];
  }

  // Show the first few SKUs, with a button to open and close the rest.
  function makeSkus(skus) {
    if (!skus.length) return '—';
    const list = make('div', 'qc-skus');
    const draw = expanded => {
      const shown = expanded ? skus : skus.slice(0, VISIBLE_SKUS);
      list.replaceChildren(...shown.map(sku => make('span', 'qc-sku', sku)));
      if (skus.length <= VISIBLE_SKUS) return;
      const toggle = make('button', 'qc-link', expanded ? 'Show less' : `+${skus.length - VISIBLE_SKUS} more`);
      toggle.type = 'button';
      toggle.setAttribute('aria-expanded', String(expanded));
      toggle.onclick = () => { draw(!expanded); list.querySelector('button').focus(); };
      list.append(toggle);
    };
    draw(false);
    return list;
  }

  // Explain an empty table.
  function makeEmptyRow() {
    const row = make('tr', 'qc-empty');
    const cell = make('td', '', hasFilters() ? 'No quotation copies match these filters.' : 'No quotation copies recorded for these dates.');
    cell.colSpan = 5;
    row.append(cell);
    return row;
  }

  /* ---------- Excel export ---------- */

  function updateExportButton() {
    element('exportExcel').disabled = !ready || loading || exporting || !matching.length;
    element('exportLabel').textContent = exporting ? 'Preparing file…' : 'Export to Excel';
  }

  // Name the file after its dates, e.g. quotation-copies_2026-12-01_to_2026-12-25.xlsx.
  function exportFileName() {
    const {from, to} = applied;
    const dates = [from && `_${from}`, to && `_to_${to}`].filter(Boolean).join('');
    return `quotation-copies${dates || '_all'}.xlsx`;
  }

  // Explain why the server did not return an Excel file.
  function exportErrorMessage(response) {
    const code = response.status;
    if (response.redirected || code === 401 || code === 403) return 'The server refused the export. Sign in again, or check your access.';
    if (code === 404 || code === 405) return `The Excel export route is missing on the server (error ${code}).`;
    if (code === 413) return 'Too many rows for the server to accept. Choose a shorter date range (error 413).';
    if (code >= 500) return `The server failed while creating the Excel file (error ${code}). Check the server log.`;
    return `Unable to create the Excel file (error ${code}).`;
  }

  // Send every matching row, on all pages, to the server and download the file.
  async function exportToExcel() {
    const status = element('reportStatus');
    const fileName = exportFileName();
    const rows = matching;
    exporting = true;
    status.classList.remove('is-error');
    status.textContent = '';
    updateExportButton();
    try {
      const response = await fetch(EXPORT_URL, {
        method: 'POST', headers: {'Content-Type': 'application/json'}, body: JSON.stringify({rows}),
      });
      const isExcel = (response.headers.get('Content-Type') || '').includes('spreadsheetml');
      if (!response.ok || !isExcel) throw new Error(exportErrorMessage(response));
      downloadFile(await response.blob(), fileName);
      status.textContent = `Exported ${formatNumber(rows.length)} ${rows.length === 1 ? 'row' : 'rows'} to ${fileName}`;
    } catch (error) {
      status.classList.add('is-error');
      status.textContent = error.message;
    } finally {
      exporting = false;
      updateExportButton();
    }
  }

  // Save a file through a temporary link.
  function downloadFile(blob, fileName) {
    const link = make('a');
    link.href = URL.createObjectURL(blob);
    link.download = fileName;
    document.body.append(link);
    link.click();
    link.remove();
    setTimeout(() => URL.revokeObjectURL(link.href), 1000);
  }

  /* ---------- Events ---------- */

  // Change name, currency or type and go back to the first page.
  function setFilters(changes) {
    Object.assign(filters, changes);
    if (!loading && !element('reportStatus').classList.contains('is-error')) element('reportStatus').textContent = '';
    applyFilters();
  }

  // Pick other dates. Nothing loads until Apply is pressed.
  function chooseDates(changes) {
    chosen = {...chosen, ...changes};
    renderDates();
  }

  // Move to another page of the table.
  function goToPage(number) {
    page = number;
    renderTable();
    element('reportCard').scrollIntoView({block: 'start'});
  }

  element('periodButtons').onclick = event => {
    const button = event.target.closest('button');
    if (button) chooseDates({period: button.dataset.period});
  };
  element('currencyButtons').onclick = event => {
    const button = event.target.closest('button');
    if (button) setFilters({currency: button.dataset.currency});
  };
  // Any number of types can be ticked; none ticked means every type.
  element('typeChecks').onchange = () => {
    setFilters({types: [...element('typeChecks').querySelectorAll('input:checked')].map(input => input.value)});
  };
  element('filterName').oninput = event => setFilters({name: event.target.value});
  element('dateFrom').oninput = event => chooseDates({from: event.target.value});
  element('dateTo').oninput = event => chooseDates({to: event.target.value});
  element('dateFilter').onsubmit = event => {
    event.preventDefault();
    if (!element('applyDates').disabled) load(chosen);
  };
  element('rowFilters').onsubmit = event => event.preventDefault();
  element('clearFilters').onclick = () => {
    element('rowFilters').reset();
    setFilters({name: '', currency: '', types: []});
    element('filterName').focus();
  };
  element('refreshReport').onclick = refreshCopies;
  element('reportPrev').onclick = () => goToPage(page - 1);
  element('reportNext').onclick = () => goToPage(page + 1);
  element('exportExcel').onclick = exportToExcel;

  // Check for midnight while the page is open, and when the tab is shown again.
  setInterval(loadIfNewDay, DAY_CHECK_MS);
  document.addEventListener('visibilitychange', () => { if (!document.hidden) loadIfNewDay(); });

  renderFilters();
  load(applied);
})();
