/* Quotation Copies page: loads every recorded copy, filters them in the
   browser, and sends the matching rows to the server for the Excel file.
   Loaded copies are kept in this browser tab, so returning to the page does not
   call the database. Refresh, or a new day in India, loads them again. */
(() => {
  const DATA_URL = '/api/quotation-copies';
  const EXPORT_URL = '/api/quotation-copies/export';
  const SAVED_KEY = 'quotation-copies-v1';
  const DAY_CHECK_MS = 60 * 1000;
  const ROWS_PER_PAGE = 50;
  const PARALLEL_REQUESTS = 4;
  const VISIBLE_SKUS = 6;
  const INDIA_OFFSET_MS = 5.5 * 60 * 60 * 1000;
  const TYPE_ORDER = ['WhatsApp', 'Email', 'Table'];
  const PERIOD_LABELS = {all: 'All time', week: 'This week', month: 'This month', year: 'This year', custom: 'Custom dates'};

  const element = id => document.getElementById(id);
  const formatNumber = value => value.toLocaleString('en-IN');

  let copies = [];      // Every recorded copy
  let matching = [];    // Copies that match the filters: shown and exported
  let loadedAt = 0;     // When the copies were read from the database
  let lastLoadDay = ''; // India day of the last load attempt
  let loading = false;
  let page = 1;
  let ready = false;    // True once every record has loaded
  let exporting = false;
  const filters = {name: '', period: 'all', from: '', to: '', currency: '', types: []};

  /* ---------- Dates (always India time) ---------- */

  // Read a server timestamp. One without a time zone is already India time.
  function parseTimestamp(value) {
    if (!value) return null;
    let text = String(value);
    if (!/[zZ]|[+-]\d\d:\d\d$/.test(text)) text = text.replace(' ', 'T') + '+05:30';
    const parsed = new Date(text);
    return Number.isNaN(parsed.getTime()) ? null : parsed;
  }

  // Return India date and time as 2026-12-25T17:43:00, which sorts and compares as text.
  function toIndiaText(date) {
    return new Date(date.getTime() + INDIA_OFFSET_MS).toISOString().slice(0, 19);
  }

  // Return today's date in India, e.g. 2026-12-25.
  function indiaToday() {
    return toIndiaText(new Date()).slice(0, 10);
  }

  // Format a day such as 2026-12-25 as "25 Dec 2026".
  function formatDay(day) {
    return new Date(day + 'T00:00:00Z').toLocaleDateString('en-IN', {timeZone: 'UTC', day: 'numeric', month: 'short', year: 'numeric'});
  }

  // Return the first and last day of the chosen period. Weeks start on Monday.
  function periodDays() {
    if (filters.period === 'custom') return {from: filters.from, to: filters.to};
    if (filters.period === 'all') return {from: '', to: ''};
    const today = indiaToday();
    if (filters.period === 'month') return {from: today.slice(0, 8) + '01', to: today};
    if (filters.period === 'year') return {from: today.slice(0, 5) + '01-01', to: today};
    const monday = new Date(today + 'T00:00:00Z');
    monday.setUTCDate(monday.getUTCDate() - (monday.getUTCDay() + 6) % 7);
    return {from: monday.toISOString().slice(0, 10), to: today};
  }

  /* ---------- Loading ---------- */

  // Convert one API event into the simple record used by the table and the export.
  function toCopy(event) {
    let details = {};
    try { details = JSON.parse(event.details || '{}') || {}; } catch {}
    const report = event.copy_report || {};
    const date = parseTimestamp(event.created_at);
    return {
      name: event.username || 'Unknown',
      created_at: date ? toIndiaText(date) : String(event.created_at || ''),
      hasDate: Boolean(date),
      type: report.type || 'Unknown',
      currency: report.currency || '',
      skus: Array.isArray(details.skus) ? details.skus.map(String) : [],
    };
  }

  // Fetch one page of records from the server.
  async function fetchPage(number) {
    const params = new URLSearchParams({action: 'sku_copy', page: String(number), page_size: '50'});
    const response = await fetch(`${DATA_URL}?${params}`);
    if (!response.ok) throw new Error('Unable to load quotation copies.');
    return response.json();
  }

  // Fetch every page, a few at a time. Starts again if a new copy is recorded
  // meanwhile, because that shifts the pages and would repeat or skip a row.
  async function fetchAllCopies(attempt = 1) {
    const first = await fetchPage(1);
    const results = [first];
    let next = 2;
    async function worker() {
      while (next <= first.pages) {
        const number = next++;
        results[number - 1] = await fetchPage(number);
        const loaded = results.reduce((sum, result) => sum + result.events.length, 0);
        element('reportStatus').textContent = `Loading ${formatNumber(loaded)} of ${formatNumber(first.total)} copies…`;
      }
    }
    await Promise.all(Array.from({length: PARALLEL_REQUESTS}, worker));
    if (attempt < 3 && results.some(result => result.total !== first.total)) return fetchAllCopies(attempt + 1);
    return results.flatMap(result => result.events).map(toCopy);
  }

  // Read all copies from the database and save them for the next visit.
  // If this fails, any copies already on the page stay there.
  async function load() {
    if (loading) return;
    const status = element('reportStatus');
    loading = true;
    lastLoadDay = indiaToday();
    status.classList.remove('is-error');
    status.textContent = 'Loading quotation copies…';
    element('refreshReport').disabled = true;
    updateExportButton();
    try {
      copies = await fetchAllCopies();
      loadedAt = Date.now();
      ready = true;
      saveCopies();
      status.textContent = '';
    } catch (error) {
      status.classList.add('is-error');
      status.textContent = `${error.message} Use Refresh to try again.`;
    } finally {
      loading = false;
      element('refreshReport').disabled = false;
      showCopies();
    }
  }

  // Redraw the page from the loaded copies, keeping the current filters and page.
  function showCopies() {
    element('reportUpdated').textContent = ready ? `Updated ${formatUpdated(loadedAt)}` : '';
    fillFilterOptions();
    applyFilters(page);
  }

  // Format the last load time in India time, e.g. "25 Dec, 5:57 pm".
  function formatUpdated(time) {
    return new Date(time).toLocaleString('en-IN', {timeZone: 'Asia/Kolkata', day: 'numeric', month: 'short', hour: 'numeric', minute: '2-digit'});
  }

  /* ---------- Saved copies ---------- */

  // Keep the copies in this tab. If they do not fit, the page simply loads next time.
  function saveCopies() {
    try {
      sessionStorage.setItem(SAVED_KEY, JSON.stringify({loadedAt, copies}));
    } catch {
      try { sessionStorage.removeItem(SAVED_KEY); } catch {}
    }
  }

  // Use the saved copies if they were loaded today (India time). Returns true if used.
  function restoreCopies() {
    try {
      const saved = JSON.parse(sessionStorage.getItem(SAVED_KEY));
      const savedDay = toIndiaText(new Date(saved.loadedAt)).slice(0, 10);
      if (savedDay !== indiaToday() || !Array.isArray(saved.copies)) return false;
      ({copies, loadedAt} = saved);
      lastLoadDay = savedDay;
      ready = true;
      return true;
    } catch {
      return false;
    }
  }

  // Load fresh copies once the day changes at 12:00 AM India time.
  function loadIfNewDay() {
    if (lastLoadDay !== indiaToday()) load();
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

  // Work out the matching rows and redraw everything that depends on them.
  function applyFilters(showPage = 1) {
    const {from, to} = periodDays();
    const matchesName = nameMatcher();
    element('dateError').textContent = from && to && from > to ? 'The From date is after the To date.' : '';
    matching = copies.filter(copy => {
      const day = copy.created_at.slice(0, 10);
      if ((from || to) && !copy.hasDate) return false;
      return matchesName(copy.name)
        && (!from || day >= from)
        && (!to || day <= to)
        && (!filters.currency || copy.currency === filters.currency)
        && (!filters.types.length || filters.types.includes(typeGroup(copy)));
    });
    page = Math.min(Math.max(showPage, 1), pageCount());
    renderFilters();
    renderSummary(from, to);
    renderTable();
    updateExportButton();
  }

  function pageCount() {
    return Math.max(1, Math.ceil(matching.length / ROWS_PER_PAGE));
  }

  function hasFilters() {
    return Boolean(filters.name.trim() || filters.currency || filters.types.length || filters.period !== 'all');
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
    for (const button of element('periodButtons').children) button.setAttribute('aria-pressed', String(button.dataset.period === filters.period));
    for (const button of element('currencyButtons').children) button.setAttribute('aria-pressed', String(button.dataset.currency === filters.currency));
    const isCustom = filters.period === 'custom';
    element('customDates').hidden = !isCustom;
    element('periodButtons').querySelector('[data-period="custom"]').setAttribute('aria-expanded', String(isCustom));
    element('clearFilters').hidden = !hasFilters();
  }

  // Fill the navy summary panel from the matching rows.
  function renderSummary(from, to) {
    const show = (id, value) => { element(id).textContent = ready ? formatNumber(value) : '–'; };
    show('summaryPeople', new Set(matching.map(copy => copy.name)).size);
    show('summarySkus', matching.reduce((sum, copy) => sum + copy.skus.length, 0));
    show('summaryInr', matching.filter(copy => copy.currency === 'INR').length);
    show('summaryUsd', matching.filter(copy => copy.currency === 'USD').length);
    element('summaryCopies').textContent = ready ? `${formatNumber(matching.length)} ${matching.length === 1 ? 'copy' : 'copies'}` : '–';
    element('summaryPeriod').textContent = PERIOD_LABELS[filters.period];
    element('summaryDates').textContent = describeDates(from, to);
    renderTypes();
  }

  // Describe the chosen days in words, e.g. "1 Dec 2026 to 25 Dec 2026".
  function describeDates(from, to) {
    if (from && to) return from === to ? formatDay(from) : `${formatDay(from)} to ${formatDay(to)}`;
    if (from) return `From ${formatDay(from)}`;
    if (to) return `Up to ${formatDay(to)}`;
    return filters.period === 'custom' ? 'Pick a From or To date' : 'Every recorded copy';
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
    if (!copy.hasDate) return [copy.created_at || '—'];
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
    const cell = make('td', '', hasFilters() ? 'No quotation copies match these filters.' : 'No quotation copies recorded.');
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
    const {from, to} = periodDays();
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
    const rows = matching.map(({name, created_at, type, currency, skus}) => ({name, created_at, type, currency, skus}));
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

  // Change one or more filters and go back to the first page.
  function setFilters(changes) {
    Object.assign(filters, changes);
    if (!element('reportStatus').classList.contains('is-error') && ready && !loading) element('reportStatus').textContent = '';
    applyFilters();
  }

  // Move to another page of the table.
  function goToPage(number) {
    page = number;
    renderTable();
    element('reportFilters').scrollIntoView({block: 'start'});
  }

  element('periodButtons').onclick = event => {
    const button = event.target.closest('button');
    if (button) setFilters({period: button.dataset.period});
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
  element('dateFrom').onchange = event => setFilters({from: event.target.value});
  element('dateTo').onchange = event => setFilters({to: event.target.value});
  element('reportFilters').onsubmit = event => event.preventDefault();
  element('clearFilters').onclick = () => {
    element('reportFilters').reset();
    setFilters({name: '', period: 'all', from: '', to: '', currency: '', types: []});
    element('filterName').focus();
  };
  element('refreshReport').onclick = load;
  element('reportPrev').onclick = () => goToPage(page - 1);
  element('reportNext').onclick = () => goToPage(page + 1);
  element('exportExcel').onclick = exportToExcel;

  // Check for midnight while the page is open, and when the tab is shown again.
  setInterval(loadIfNewDay, DAY_CHECK_MS);
  document.addEventListener('visibilitychange', () => { if (!document.hidden) loadIfNewDay(); });

  renderFilters();
  if (restoreCopies()) showCopies();
  else load();
})();
