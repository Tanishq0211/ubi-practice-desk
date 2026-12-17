import os
import re
from contextlib import asynccontextmanager
from pathlib import Path
from threading import Lock
from typing import Annotated, Literal
from urllib.parse import quote
from uuid import uuid4

import httpx
from fastapi import FastAPI, File, HTTPException, Request, Response, UploadFile
from fastapi.exceptions import RequestValidationError
from fastapi.responses import FileResponse, JSONResponse
from fastapi.staticfiles import StaticFiles
from psycopg import errors
from pydantic import BaseModel, Field, StringConstraints

from . import chat, library
from .db import Database
from .security import (
    ADMIN,
    COOKIE,
    PASSWORDS,
    SECURE,
    admin_role,
    digest,
    identity,
    limit,
    start_session,
    verify_password,
    workspace,
)
from .storage import Originals

Name = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=120)]
Email = Annotated[str, StringConstraints(strip_whitespace=True, to_lower=True, max_length=254,
                                         pattern=r'^[^\s@]+@[^\s@]+\.[^\s@]+$')]
FIRM = '/api/firms/{firm}'
CLIENT = FIRM + '/clients/{client}'
DOC = CLIENT + '/documents/{document}'
PREVIEW_LOCK = Lock()


class Credentials(BaseModel):
    email: Email
    password: str = Field(min_length=1, max_length=128)


class Registration(Credentials):
    name: Name
    password: str = Field(min_length=12, max_length=128)


class Named(BaseModel):
    name: Name


class Membership(BaseModel):
    email: Email
    role: Literal['admin', 'accountant', 'client']
    client_ids: list[str] = Field(default_factory=list, max_length=100)


class Question(BaseModel):
    query: Annotated[str, StringConstraints(strip_whitespace=True, min_length=2, max_length=800)]
    document_id: str | None = Field(default=None, max_length=64)


def create_app(db=None, store=None):
    db = db or Database()
    store = store or Originals()
    cache = chat.SearchCache()
    allowed_origins = {item.strip().rstrip('/') for item in os.getenv('APP_ORIGINS', '').split(',') if item.strip()}
    if SECURE and not allowed_origins:
        raise ValueError('Set APP_ORIGINS to the exact HTTPS frontend origin when COOKIE_SECURE=1.')

    @asynccontextmanager
    async def lifespan(_):
        db.pool.open(wait=True)
        yield
        db.pool.close()
        store.close()

    app = FastAPI(title='Practice Desk API', version='1.0', lifespan=lifespan,
                  docs_url='/api/docs', openapi_url='/api/openapi.json', redoc_url=None)

    @app.exception_handler(RequestValidationError)
    async def invalid_request(_request, _error):
        return JSONResponse({'detail': 'Check the required fields and input limits.'}, status_code=422)

    @app.exception_handler(httpx.HTTPError)
    async def storage_error(_request, _error):
        return JSONResponse({'detail': 'Private file storage is temporarily unavailable.'}, status_code=503)

    @app.middleware('http')
    async def boundaries(request, call_next):
        if request.method not in {'GET', 'HEAD', 'OPTIONS'}:
            origin = request.headers.get('origin', '').rstrip('/')
            if (request.headers.get('sec-fetch-site') == 'cross-site'
                    or (origin and origin not in (allowed_origins or {str(request.base_url).rstrip('/')}))):
                return JSONResponse({'detail': 'Cross-origin writes are disabled.'}, status_code=403)
            declared = request.headers.get('content-length')
            if declared is None and not request.headers.get('transfer-encoding'):
                declared = '0'
            if declared is None or not re.fullmatch(r'[0-9]{1,12}', declared):
                return JSONResponse({'detail': 'Content-Length is required.'}, status_code=411)
            cap = library.MAX_BYTES + 8192 if request.url.path.endswith('/documents') else 32768
            if int(declared) > cap:
                return JSONResponse({'detail': 'Request exceeds the upload size limit.'}, status_code=413)
        response = await call_next(request)
        response.headers['X-Content-Type-Options'] = 'nosniff'
        response.headers['Referrer-Policy'] = 'no-referrer'
        response.headers['X-Frame-Options'] = 'DENY'
        if request.url.path.startswith('/api/'):
            response.headers['Cache-Control'] = 'private, no-store'
        return response

    def throttle(key, count, window):
        with db.tx() as conn:
            denied = limit(conn, key, count, window)
        if denied:
            raise HTTPException(429, 'Too many requests. Try again later.')

    @app.get('/healthz')
    def health():
        with db.tx() as conn:
            conn.execute('SELECT 1 FROM schema_migrations LIMIT 1').fetchone()
        return {'status': 'ok'}

    @app.post('/api/signup', status_code=201)
    def signup(form: Registration, request: Request, response: Response):
        if os.getenv('SIGNUP_ENABLED', '1') != '1':
            raise HTTPException(403, 'Registration is closed for this instance.')
        throttle('signup:' + request.client.host, 12, 600)
        with db.tx() as conn:
            user = conn.execute('''INSERT INTO users VALUES (%s,%s,%s,%s)
                ON CONFLICT (email) DO NOTHING RETURNING id,email,name
            ''', (uuid4().hex, form.email, form.name, PASSWORDS.hash(form.password))).fetchone()
            if not user:
                raise HTTPException(409, 'This email is already registered.')
            start_session(conn, request, response, user['id'])
            return user

    @app.post('/api/login')
    def login(form: Credentials, request: Request, response: Response):
        throttle('login-ip:' + request.client.host, 25, 300)
        throttle('login-email:' + digest(form.email).hex(), 12, 300)
        with db.tx() as conn:
            user = conn.execute('SELECT id,email,name,password_hash FROM users WHERE email=%s',
                                (form.email,)).fetchone()
            verified = verify_password(user['password_hash'] if user else None, form.password)
            if not verified or user is None:
                raise HTTPException(401, 'Email or password is incorrect.')
            user.pop('password_hash')
            start_session(conn, request, response, user['id'])
            return user

    @app.post('/api/logout')
    def logout(request: Request, response: Response):
        if token := request.cookies.get(COOKIE):
            with db.tx() as conn:
                conn.execute('DELETE FROM sessions WHERE digest=%s', (digest(token),))
        response.delete_cookie(COOKIE, secure=SECURE, httponly=True, samesite='lax')
        return {'status': 'signed out'}

    @app.get('/api/me')
    def me(request: Request):
        with db.tx() as conn:
            user = identity(conn, request)
            firms = conn.execute('''
                SELECT firms.id,firms.name,role FROM firms_users JOIN firms ON firms.id=firm_id
                WHERE user_id=%s ORDER BY firms.name,firms.id
            ''', (user['id'],)).fetchall()
            for firm in firms:
                firm['clients'] = conn.execute('''
                    SELECT id,name FROM clients WHERE firm_id=%s AND (%s OR EXISTS (
                        SELECT 1 FROM clients_users WHERE clients_users.firm_id=clients.firm_id
                          AND client_id=clients.id AND user_id=%s
                    )) ORDER BY name,id
                ''', (firm['id'], firm['role'] in ADMIN, user['id'])).fetchall()
            return {**user, 'firms': firms}

    @app.post('/api/firms', status_code=201)
    def create_firm(form: Named, request: Request):
        with db.tx() as conn:
            user = identity(conn, request)
            conn.execute('SELECT id FROM users WHERE id=%s FOR UPDATE', (user['id'],))
            count = conn.execute("SELECT count(*) FROM firms_users WHERE user_id=%s AND role='owner'",
                                 (user['id'],)).fetchone()['count']
            if count >= 5:
                raise HTTPException(409, 'You already own five practices.')
            firm_id = uuid4().hex
            conn.execute('INSERT INTO firms(id,name) VALUES (%s,%s)', (firm_id, form.name))
            conn.execute("INSERT INTO firms_users VALUES (%s,%s,'owner')", (firm_id, user['id']))
            return {'id': firm_id, 'name': form.name, 'role': 'owner', 'clients': []}

    @app.post(FIRM + '/clients', status_code=201)
    def create_client(firm: str, form: Named, request: Request):
        with db.tx() as conn:
            user = identity(conn, request)
            admin_role(conn, user['id'], firm)
            result = conn.execute('''INSERT INTO clients(firm_id,id,name) VALUES (%s,%s,%s)
                ON CONFLICT (firm_id,name) DO NOTHING RETURNING id,name
            ''', (firm, uuid4().hex, form.name)).fetchone()
            if not result:
                raise HTTPException(409, 'This practice already has a workspace with that name.')
            return result

    @app.get(FIRM + '/members')
    def members(firm: str, request: Request):
        with db.tx() as conn:
            admin_role(conn, identity(conn, request)['id'], firm)
            return conn.execute('''
                SELECT users.id,users.email,users.name,fu.role,ARRAY(
                    SELECT client_id FROM clients_users WHERE firm_id=fu.firm_id AND user_id=fu.user_id
                    ORDER BY client_id
                ) AS client_ids FROM firms_users fu JOIN users ON users.id=fu.user_id
                WHERE fu.firm_id=%s ORDER BY users.name,users.id
            ''', (firm,)).fetchall()

    def membership_actor(conn, request, firm):
        user = identity(conn, request)
        conn.execute('SELECT id FROM firms WHERE id=%s FOR UPDATE', (firm,))
        return admin_role(conn, user['id'], firm)

    def check_member_change(role, current, new=None):
        if current == 'owner' or (role != 'owner' and 'admin' in {current, new}):
            raise HTTPException(403, 'Only a practice owner can manage administrator access.')

    @app.put(FIRM + '/members')
    def assign_member(firm: str, form: Membership, request: Request):
        with db.tx() as conn:
            role = membership_actor(conn, request, firm)
            target = conn.execute('''SELECT id,email,name,role FROM users LEFT JOIN firms_users
                ON user_id=users.id AND firm_id=%s WHERE email=%s
            ''', (firm, form.email)).fetchone()
            if not target:
                raise HTTPException(404, 'Ask the team member to register before assigning them.')
            check_member_change(role, target['role'], form.role)
            ids = sorted(set(form.client_ids)) if form.role != 'admin' else []
            if form.role == 'client' and len(ids) != 1:
                raise HTTPException(422, 'Client access requires exactly one workspace.')
            valid = conn.execute('SELECT count(*) FROM clients WHERE firm_id=%s AND id=ANY(%s)',
                                 (firm, ids)).fetchone()['count']
            if valid != len(ids):
                raise HTTPException(404, 'One of the selected workspaces was not found.')
            conn.execute('''INSERT INTO firms_users VALUES (%s,%s,%s)
                ON CONFLICT (firm_id,user_id) DO UPDATE SET role=EXCLUDED.role
            ''', (firm, target['id'], form.role))
            conn.execute('DELETE FROM clients_users WHERE firm_id=%s AND user_id=%s', (firm, target['id']))
            with conn.cursor() as cursor:
                cursor.executemany('INSERT INTO clients_users VALUES (%s,%s,%s)',
                                   [(firm, client_id, target['id']) for client_id in ids])
            return {**target, 'role': form.role, 'client_ids': ids}

    @app.delete(FIRM + '/members/{member}')
    def remove_member(firm: str, member: str, request: Request):
        with db.tx() as conn:
            role = membership_actor(conn, request, firm)
            target = conn.execute('SELECT role FROM firms_users WHERE firm_id=%s AND user_id=%s',
                                  (firm, member)).fetchone()
            if not target:
                raise HTTPException(404, 'Practice member was not found.')
            check_member_change(role, target['role'])
            conn.execute('DELETE FROM firms_users WHERE firm_id=%s AND user_id=%s', (firm, member))
            return {'removed': True}

    @app.get(CLIENT + '/documents')
    def documents(firm: str, client: str, request: Request):
        with db.tx() as conn:
            workspace(conn, identity(conn, request)['id'], firm, client)
            return library.list_documents(conn, firm, client)

    @app.post(CLIENT + '/documents', status_code=202)
    def upload(firm: str, client: str, request: Request, file: Annotated[UploadFile, File()]):
        with db.tx() as conn:
            user = identity(conn, request)
            workspace(conn, user['id'], firm, client)
        throttle('upload:' + user['id'], 100, 600)
        data = file.file.read(library.MAX_BYTES + 1)
        with db.tx() as conn:
            workspace(conn, user['id'], firm, client)
            return library.enqueue(conn, store, firm, client, file.filename, data)

    @app.get(DOC)
    def status(firm: str, client: str, document: str, request: Request):
        with db.tx() as conn:
            workspace(conn, identity(conn, request)['id'], firm, client)
            return library.get_document(conn, firm, client, document)

    @app.get(DOC + '/extraction')
    def extraction(firm: str, client: str, document: str, request: Request):
        with db.tx() as conn:
            workspace(conn, identity(conn, request)['id'], firm, client)
            row = library.get_document(conn, firm, client, document, 'extraction')
            if row['status'] != 'ready':
                raise HTTPException(409, 'Extraction is available after the document is ready.')
            return row['extraction']

    def original_row(firm, client, document, request):
        with db.tx() as conn:
            workspace(conn, identity(conn, request)['id'], firm, client)
            return library.get_document(conn, firm, client, document, 'source', 'object_key')

    @app.get(DOC + '/original')
    def original(firm: str, client: str, document: str, request: Request):
        row = original_row(firm, client, document, request)
        return Response(store.load(row['source'], row['object_key']), media_type='application/octet-stream',
                        headers={'Content-Disposition': "attachment; filename*=UTF-8''" + quote(row['name'], safe='')})

    @app.get(DOC + '/pages/{page}')
    def page_preview(firm: str, client: str, document: str, page: int, request: Request):
        from .extract import render_page

        row = original_row(firm, client, document, request)
        if row['status'] != 'ready' or not 1 <= page <= row['page_count']:
            raise HTTPException(404, 'The requested evidence page is unavailable.')
        data = store.load(row['source'], row['object_key'])
        with PREVIEW_LOCK:
            rendered = render_page(data, row['mime'], page)
        return Response(rendered, media_type='image/png')

    @app.post(DOC + '/retry')
    def retry(firm: str, client: str, document: str, request: Request):
        with db.tx() as conn:
            access = workspace(conn, identity(conn, request)['id'], firm, client)
            if access['role'] == 'client':
                raise HTTPException(403, 'Ask your accountant to retry this document.')
            library.get_document(conn, firm, client, document)
            changed = conn.execute('''UPDATE documents SET status='queued', error=NULL, stage='validation',
                attempts=0, next_run=now() WHERE firm_id=%s AND client_id=%s AND id=%s AND status='failed'
                AND stage IN ('storage','ocr','extraction','structured_parsing','indexing','finalization') RETURNING id
            ''', (firm, client, document)).fetchone()
            if not changed:
                raise HTTPException(409, 'Only failed processing jobs can be retried.')
            return library.get_document(conn, firm, client, document)

    @app.get(CLIENT + '/chat')
    def chat_history(firm: str, client: str, request: Request):
        with db.tx() as conn:
            user = identity(conn, request)
            workspace(conn, user['id'], firm, client)
            return chat.history(conn, firm, client, user['id'])

    @app.post(CLIENT + '/chat')
    def ask(firm: str, client: str, form: Question, request: Request):
        with db.tx() as conn:
            user = identity(conn, request)
            workspace(conn, user['id'], firm, client)
        throttle('query:' + user['id'], 50, 60)
        with db.tx() as conn:
            access = workspace(conn, user['id'], firm, client)
            if form.document_id is not None:
                row = library.get_document(conn, firm, client, form.document_id)
                if row['status'] != 'ready':
                    raise HTTPException(409, 'Select a ready document or search all ready documents.')
            return chat.ask(conn, cache, firm, client, user['id'], access, form.query, form.document_id)

    @app.exception_handler(errors.UniqueViolation)
    async def conflict(_request, _error):
        return JSONResponse({'detail': 'This item already exists.'}, status_code=409)

    ui = Path(__file__).resolve().parents[1] / 'frontend' / 'dist'
    if (ui / 'index.html').is_file():
        app.mount('/assets', StaticFiles(directory=ui / 'assets'), name='assets')

        @app.get('/', include_in_schema=False)
        def index():
            return FileResponse(ui / 'index.html')

    return app


app = create_app()
