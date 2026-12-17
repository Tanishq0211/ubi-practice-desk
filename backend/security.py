import hashlib
import os
import secrets

from argon2 import PasswordHasher
from argon2.exceptions import VerificationError
from fastapi import HTTPException

PASSWORDS = PasswordHasher(time_cost=2, memory_cost=19456, parallelism=1)
DUMMY_HASH = PASSWORDS.hash(secrets.token_urlsafe(32))
SECURE = os.getenv('COOKIE_SECURE', '0') == '1'
COOKIE = '__Host-practice' if SECURE else 'practice'
ADMIN = {'owner', 'admin'}


def digest(token):
    return hashlib.sha256(token.encode()).digest()


def verify_password(hash_value, password):
    try:
        return PASSWORDS.verify(hash_value or DUMMY_HASH, password)
    except VerificationError:
        return False


def start_session(conn, request, response, user_id):
    token = secrets.token_urlsafe(32)
    if old_token := request.cookies.get(COOKIE):
        conn.execute('DELETE FROM sessions WHERE digest=%s', (digest(old_token),))
    conn.execute('DELETE FROM sessions WHERE expires_at < now()')
    conn.execute("INSERT INTO sessions VALUES (%s,%s,now()+interval '12 hours')", (digest(token), user_id))
    response.set_cookie(COOKIE, token, secure=SECURE, httponly=True, samesite='lax', max_age=43200)


def identity(conn, request):
    token = request.cookies.get(COOKIE)
    if token and len(token) == 43:
        user = conn.execute(
            'SELECT users.id,users.name,users.email FROM users JOIN sessions ON users.id=sessions.user_id '
            'WHERE sessions.digest=%s AND expires_at > now()', (digest(token),),
        ).fetchone()
        if user:
            return user
    raise HTTPException(401, 'Sign in to continue.')


def firm_role(conn, user_id, firm_id):
    membership = conn.execute(
        'SELECT role FROM firms_users WHERE firm_id=%s AND user_id=%s', (firm_id, user_id),
    ).fetchone()
    if not membership:
        raise HTTPException(404, 'Practice or workspace was not found.')
    return membership['role']


def admin_role(conn, user_id, firm_id):
    role = firm_role(conn, user_id, firm_id)
    if role not in ADMIN:
        raise HTTPException(403, 'This action requires a practice owner or administrator.')
    return role


def workspace(conn, user_id, firm_id, client_id):
    result = conn.execute('''
        SELECT clients.id, clients.name, clients.index_version, firms_users.role FROM clients
        JOIN firms_users ON firms_users.firm_id=clients.firm_id AND firms_users.user_id=%s
        WHERE clients.firm_id=%s AND clients.id=%s AND (firms_users.role IN ('owner','admin') OR EXISTS (
            SELECT 1 FROM clients_users WHERE clients_users.firm_id=clients.firm_id
                AND clients_users.client_id=clients.id AND clients_users.user_id=firms_users.user_id
        ))
    ''', (user_id, firm_id, client_id)).fetchone()
    if not result:
        raise HTTPException(404, 'Practice or workspace was not found.')
    return result


def limit(conn, key, maximum, seconds):
    counter = conn.execute('''
        INSERT INTO rate_limits VALUES (%s, 1, now()+make_interval(secs => %s))
        ON CONFLICT (key) DO UPDATE SET
            count=CASE WHEN rate_limits.expires_at < now() THEN 1 ELSE rate_limits.count+1 END,
            expires_at=CASE WHEN rate_limits.expires_at < now() THEN EXCLUDED.expires_at
                       ELSE rate_limits.expires_at END
        RETURNING count
    ''', (key, seconds)).fetchone()
    return counter['count'] > maximum
