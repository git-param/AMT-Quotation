"""Show '*required' beside missing consignee contacts, the way GST No. does.

The marker is added only when a PI is laid out, so the preview, PDF and Excel
all show it, while the saved order keeps just the details the user entered.
"""
import re

MARKER = '*required'
# In the order they appear on the PI.
CONTACTS = (
    ('Tel/Phone', re.compile(r'^\s*(?:Tel(?:/Phone)?|Telephone|Phone)\s*:\s*(.*)$', re.I)),
    ('PIC', re.compile(r'^\s*PIC\s*:\s*(.*)$', re.I)),
    ('Email', re.compile(r'^\s*E-?mail\s*:\s*(.*)$', re.I)),
)


def _is_missing(label, value):
    # A phone number of under 7 digits, such as '+65', is unfinished.
    return not value or (label == 'Tel/Phone' and len(re.sub(r'\D', '', value)) < 7)


def _without_marker(value):
    return re.sub(r'\*required', '', value, flags=re.I).strip()


def add_required(text):
    """Return consignee text with a marker for each missing phone, PIC and email."""
    lines = text.splitlines()
    for index, (label, pattern) in enumerate(CONTACTS):
        rows = [row for row, line in enumerate(lines) if pattern.match(line)]
        for row in rows:
            value = _without_marker(pattern.match(lines[row])[1])
            prefix = lines[row][:lines[row].index(':') + 1]
            lines[row] = ' '.join(filter(None, [prefix, value, MARKER if _is_missing(label, value) else '']))
        if not rows:
            later = [row for row, line in enumerate(lines)
                     if any(other.match(line) for _, other in CONTACTS[index + 1:])]
            lines.insert(later[0] if later else len(lines), f'{label}: {MARKER}')
    return '\n'.join(lines)


def strip_required(text):
    """Remove the markers, and contact lines left empty, before saving or validating."""
    lines = []
    for line in text.splitlines():
        match = next((found for _, pattern in CONTACTS if (found := pattern.match(line))), None)
        if match and MARKER in line.lower():
            value = _without_marker(match[1])
            if not value:
                continue
            line = line[:line.index(':') + 1] + ' ' + value
        lines.append(line)
    return '\n'.join(lines)


def without_calling_code_only(text):
    """Drop a phone line holding only a calling code; it cannot be validated yet."""
    return '\n'.join(line for line in text.splitlines()
                     if not re.fullmatch(CONTACTS[0][1].pattern[:-len('(.*)$')] + r'\+\d{1,6}\s*', line, re.I))
