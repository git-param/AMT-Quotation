const assert = require('node:assert/strict');
const fs = require('node:fs');
const path = require('node:path');
const test = require('node:test');

const html = fs.readFileSync(path.join(__dirname, '../frontend/quotation_copy_report/report.html'), 'utf8');
const source = fs.readFileSync(path.join(__dirname, '../frontend/quotation_copy_report/report.js'), 'utf8');

test('quotation copy report includes a date and time column', () => {
  assert.match(html, /<th scope="col">Date &amp; time<\/th>/);
  assert.match(source, /formatTimestamp\(event\.created_at\)/);
  assert.match(source, /timeZone: 'Asia\/Kolkata'/);
});
