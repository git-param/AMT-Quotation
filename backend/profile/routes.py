"""Private profile details and safe self-service updates."""

import re
import sqlite3

from flask import Blueprint, jsonify, request, send_file, session

from backend.common.auth import ROLE_LABELS, get_current_user, permission_required
from backend.config import FRONTEND_DIR
from backend.database import get_db
from backend.security.audit import record_action

bp = Blueprint('profile', __name__)


@bp.get('/profile')
@permission_required('account.self')
def page():
    return send_file(str(FRONTEND_DIR / 'profile' / 'profile.html'))


@bp.get('/api/profile')
@permission_required('account.self')
def details():
    """Return only the signed-in user's own profile and organizational labels."""
    user = get_current_user()
    con = get_db()
    try:
        row = con.execute(
            'SELECT u.id,u.username,u.email,u.phone_country_code,u.phone_number,'
            'u.profile_photo,u.department,u.role,u.supervisor_user_id,s.username supervisor '
            'FROM users u LEFT JOIN users s ON s.id=u.supervisor_user_id WHERE u.id=?',
            (user['id'],),
        ).fetchone()
        return jsonify({**dict(row), 'role_label': ROLE_LABELS.get(row['role'], row['role'])})
    finally:
        con.close()


@bp.put('/api/profile')
@permission_required('account.self')
def update():
    """Users may edit contact details and photo, never their managed team fields."""
    data = request.get_json(silent=True) or {}
    if not isinstance(data, dict):
        return jsonify(error='Invalid profile details.'), 400
    username = data.get('username')
    email = data.get('email', '')
    phone_code = data.get('phone_country_code', '')
    phone = data.get('phone_number', '')
    photo = data.get('profile_photo', '')
    if not isinstance(username, str) or not 1 <= len(username.strip()) <= 40:
        return jsonify(error='Name / username must be 1 to 40 characters.'), 400
    if not isinstance(email, str) or len(email) > 254 or (email and not re.fullmatch(r'[^\s@]+@[^\s@]+\.[^\s@]+', email)):
        return jsonify(error='Enter a valid email address.'), 400
    if not isinstance(phone_code, str) or len(phone_code) > 4 or not isinstance(phone, str) or len(phone) > 15:
        return jsonify(error='Enter a valid phone number.'), 400
    if phone and (not phone_code or not re.fullmatch(r'[0-9 ()+-]+', phone) or not 7 <= len(re.sub(r'\D', '', phone_code + phone)) <= 15):
        return jsonify(error='Enter a country code and a phone number with 7 to 15 digits.'), 400
    if not isinstance(photo, str) or (photo and not re.fullmatch(r'data:image/(?:png|jpeg|webp);base64,[A-Za-z0-9+/=]+', photo)):
        return jsonify(error='Choose a PNG, JPG or WebP photo.'), 400
    user = get_current_user()
    con = get_db()
    try:
        with con:
            duplicate = con.execute('SELECT 1 FROM users WHERE email=? COLLATE NOCASE AND id<>? AND trim(email)<>\'\' LIMIT 1',
                                    (email.strip(), user['id'])).fetchone()
            if email.strip() and duplicate:
                return jsonify(error='That email address is already in use.'), 409
            con.execute('UPDATE users SET username=?,email=?,phone_country_code=?,phone_number=?,profile_photo=? WHERE id=?',
                        (username.strip(), email.strip(), phone_code.strip(), phone.strip(), photo, user['id']))
            session['username'] = username.strip()
            record_action('profile_update', 'user', user['id'], {'fields': ['username', 'email', 'phone', 'photo']}, connection=con)
        return jsonify(ok=True)
    except sqlite3.IntegrityError as error:
        if 'EMAIL' in str(error).upper():
            return jsonify(error='That email address is already in use.'), 409
        if 'USERNAME' in str(error).upper():
            return jsonify(error='That username is already in use.'), 409
        raise
    finally:
        con.close()
