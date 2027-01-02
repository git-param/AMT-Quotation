"""Load quotation copies for the chosen dates and share them between all users.

Rows read from the database stay in memory, so everyone who opens the same dates
gets the same rows without another database call. They are read again when someone
presses Refresh, and after 12:00 AM India time.

The memory belongs to one server process. The app runs one gunicorn worker; with
more workers, each one would keep its own copy.
"""
from collections import OrderedDict
from datetime import date, datetime, timedelta, timezone
import json
from threading import Lock

from backend.database import get_db
from backend.quotation_copy_report.formatting import describe_copy_type

INDIA = timezone(timedelta(hours=5, minutes=30))
MAX_SAVED_RANGES = 20   # Oldest date ranges are dropped first

_saved = OrderedDict()  # (first day, last day) -> result of _read_copies
_saved_day = None       # India date on which the saved rows were read
_lock = Lock()          # Makes simultaneous requests share one database call


def get_quotation_copies(period, date_from='', date_to='', refresh=False):
    """Return the copies for a period, from memory when possible.

    refresh=True reads that period from the database again, for every user.
    Raises ValueError when the period or its dates are not valid.
    """
    global _saved_day
    with _lock:
        today = datetime.now(INDIA).date()
        days = _period_days(period, date_from, date_to, today)
        if _saved_day != today:
            _saved.clear()
            _saved_day = today
        if refresh or days not in _saved:
            _saved[days] = _read_copies(*days)
        _saved.move_to_end(days)
        if len(_saved) > MAX_SAVED_RANGES:
            _saved.popitem(last=False)
        return _saved[days]


def clear_saved_copies():
    """Forget all saved rows. Call this after deleting audit logs."""
    with _lock:
        _saved.clear()


def _period_days(period, date_from, date_to, today):
    """Return the first and last day as YYYY-MM-DD text. Empty text means no limit."""
    if period == 'all':
        return '', ''
    if period == 'custom':
        return _custom_days(date_from, date_to)
    first_days = {
        'today': today,
        'week': today - timedelta(days=today.weekday()),  # Weeks start on Monday
        'month': today.replace(day=1),
        'year': today.replace(month=1, day=1),
    }
    if period not in first_days:
        raise ValueError('Choose a valid date filter.')
    return first_days[period].isoformat(), today.isoformat()


def _custom_days(date_from, date_to):
    """Check the custom dates. One of the two may be left empty."""
    if not date_from and not date_to:
        raise ValueError('Choose a From or To date.')
    try:
        first, last = (date.fromisoformat(day).isoformat() if day else '' for day in (date_from, date_to))
    except ValueError:
        raise ValueError('Use YYYY-MM-DD for dates.') from None
    if first and last and first > last:
        raise ValueError('The From date is after the To date.')
    return first, last


def _read_copies(first, last):
    """Read the copies between two days from the database, newest first."""
    clauses, values = ["action = 'sku_copy'"], []
    # The query takes one extra day on each side because a stored time may be in
    # another time zone. _in_range then checks the exact India date.
    if first:
        clauses.append("date(created_at) >= date(?, '-1 day')")
        values.append(first)
    if last:
        clauses.append("date(created_at) <= date(?, '+1 day')")
        values.append(last)
    connection = get_db()
    try:
        records = connection.execute(
            'SELECT actor_name, created_at, details FROM audit_logs WHERE '
            + ' AND '.join(clauses) + ' ORDER BY julianday(created_at) DESC, id DESC',
            values).fetchall()
    finally:
        connection.close()
    rows = [_to_row(record) for record in records]
    return {
        'rows': [row for row in rows if _in_range(row['created_at'], first, last)],
        'from': first,
        'to': last,
        'loaded_at': datetime.now(timezone.utc).isoformat(timespec='seconds'),
    }


def _in_range(created_at, first, last):
    """Check whether a row's India date is within the chosen days."""
    day = created_at[:10]
    return (not first or day >= first) and (not last or day <= last)


def _to_row(record):
    """Turn one audit log record into the values shown in the table."""
    try:
        details = json.loads(record['details'] or '{}')
    except (TypeError, ValueError):
        details = {}
    if not isinstance(details, dict):
        details = {}
    skus = details.get('skus')
    return {
        'name': record['actor_name'] or 'Unknown',
        'created_at': _india_time(record['created_at']),
        **describe_copy_type(details.get('copy_type')),
        'skus': [str(sku) for sku in skus] if isinstance(skus, list) else [],
    }


def _india_time(value):
    """Return India time as 2026-12-25T17:43:00. Times without a zone are already India time."""
    text = str(value or '')
    try:
        parsed = datetime.fromisoformat(text.replace('Z', '+00:00'))
    except ValueError:
        return text
    if parsed.tzinfo:
        parsed = parsed.astimezone(INDIA).replace(tzinfo=None)
    return parsed.isoformat(timespec='seconds')
