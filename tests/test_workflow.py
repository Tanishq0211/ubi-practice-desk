import os
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timezone
from uuid import uuid4

import pytest
from fastapi.testclient import TestClient
from psycopg import connect, sql

from backend.app import create_app
from backend.db import Database
from backend.storage import Originals
from backend.worker import Worker
from scripts.synthetic import agreement, invoice

PASSWORD = 'Local-test-password-500'


@pytest.fixture
def system():
    url = os.getenv('TEST_DATABASE_URL')
    if not url:
        pytest.skip('Set TEST_DATABASE_URL to a local PostgreSQL database for integration tests.')
    name = 'test_' + uuid4().hex
    db = Database(url, schema=name)
    db.migrate()
    storage = Originals()
    app = create_app(db, storage)
    try:
        with TestClient(app, client=('127.0.0.5', 9925)) as owner:
            register(owner, 'owner')
            firm = create(owner, '/api/firms', 'Fieldmark Accounting')
            june = create(owner, firm + '/clients', 'Sample Workspace')
            other = create(owner, firm + '/clients', 'Second Workspace')
            yield owner, app, db, storage, firm, june, other
    finally:
        with connect(url) as connection:
            connection.execute(sql.SQL('DROP SCHEMA {} CASCADE').format(sql.Identifier(name)))


def register(client, name):
    response = client.post('/api/signup', json={'name': name, 'email': f'{name}@example.test', 'password': PASSWORD})
    assert response.status_code == 201, response.text
    return response.json()


def create(client, path, name):
    response = client.post(path, json={'name': name})
    assert response.status_code == 201, response.text
    return path + '/' + response.json()['id']


def upload(client, workspace, data, name='shared-name.pdf'):
    response = client.post(workspace + '/documents', files={'file': (name, data)})
    assert response.status_code == 202, response.text
    return response.json()


def retrieve(client, workspace, query, document_id=None):
    response = client.post(workspace + '/chat', json={'query': query, 'document_id': document_id})
    assert response.status_code == 200, response.text
    return response.json()


def test_login_logout_and_denial(system):
    owner, app, *_ = system
    assert owner.get('/api/me').json()['email'] == 'owner@example.test'
    assert owner.post('/api/logout').status_code == 200
    assert owner.get('/api/me').status_code == 401
    assert owner.post('/api/login', json={'email': 'owner@example.test', 'password': 'bad'}).status_code == 401
    assert owner.post('/api/login', json={'email': 'owner@example.test', 'password': PASSWORD}).status_code == 200
    assert owner.post('/api/firms', headers={'Origin': 'https://another.example'}, json={'name': 'Other'}).status_code == 403
    assert TestClient(app).get('/api/me').status_code == 401


def test_practice_and_workspace_permissions(system):
    owner, app, _, _, firm, workspace, second = system
    assigned = TestClient(app)
    contact = TestClient(app)
    outsider = TestClient(app)
    register(assigned, 'accountant')
    register(contact, 'client')
    register(outsider, 'outsider')
    create(outsider, '/api/firms', 'Separate Practice')
    assert assigned.get('/api/me').json()['firms'] == []
    assert assigned.get(workspace + '/documents').status_code == 404
    member = {'email': 'accountant@example.test', 'role': 'accountant', 'client_ids': [workspace.rsplit('/', 1)[-1]]}
    assert owner.put(firm + '/members', json=member).status_code == 200
    assert assigned.get(workspace + '/documents').status_code == 200
    assert assigned.get(second + '/documents').status_code == 404
    assert outsider.get(workspace + '/documents').status_code == 404
    assert assigned.post(firm + '/clients', json={'name': 'Unauthorized'}).status_code == 403
    assert assigned.get(firm + '/members').status_code == 403
    assert owner.put(firm + '/members', json={**member, 'email': 'client@example.test', 'role': 'client'}).status_code == 200
    document = upload(contact, workspace, invoice())
    assert contact.post(workspace + f'/documents/{document["id"]}/retry').status_code == 403
    assert contact.get(second + '/documents').status_code == 404
    member_id = assigned.get('/api/me').json()['id']
    assert owner.delete(firm + '/members/' + member_id).status_code == 200
    assert assigned.get(workspace + '/documents').status_code == 404


def test_dedup_concurrent_and_independent_names(system):
    owner, app, _, _, _, workspace, second = system
    data = invoice()

    def send(_):
        reviewer = TestClient(app, cookies=owner.cookies)
        return upload(reviewer, workspace, data)

    with ThreadPoolExecutor(max_workers=6) as pool:
        uploaded = list(pool.map(send, range(6)))
    assert len({item['id'] for item in uploaded}) == 1
    assert sum(not item['duplicate'] for item in uploaded) == 1
    assert upload(owner, workspace, invoice(number='AC-8232'))['id'] != uploaded[0]['id']
    assert upload(owner, second, data)['id'] != uploaded[0]['id']
    assert len(owner.get(workspace + '/documents').json()) == 2


def test_input_signature_size_and_workspace_pdf_cap(system):
    owner, _, _, _, _, workspace, _ = system
    assert owner.post(workspace + '/documents', files={'file': ('pretend.pdf', b'Invalid bytes')}).status_code == 415
    oversized = b'%PDF-1.7\n' + b'x' * (4 * 1024 * 1024)
    assert owner.post(workspace + '/documents', files={'file': ('big.pdf', oversized)}).status_code == 413
    for i in range(50):
        upload(owner, workspace, invoice(number=f'LIMIT-{i}'))
    response = owner.post(workspace + '/documents', files={'file': ('overflow.pdf', invoice(number='LIMIT-50'))})
    assert response.status_code == 409
    assert upload(owner, workspace, invoice(number='LIMIT-0'))['duplicate']


def test_atomic_publish_failure_crash_recovery_and_isolation(system):
    owner, app, db, storage, _, workspace, second = system
    first = upload(owner, workspace, invoice())
    baseline_worker = Worker(db, storage)
    assert baseline_worker.run_once()
    query = 'Who supplied copper couplers?'
    baseline = retrieve(owner, workspace, query)
    assert 'Alder Copper Supply' in baseline['answer']
    assert baseline['cache'] == 'MISS'
    assert retrieve(owner, workspace, query)['cache'] == 'HIT'
    pending = upload(owner, workspace, invoice(vendor='Clove Bolt Supply', number='CB-393', item='Titanium bolts'))
    separate_firm = create(owner, '/api/firms', 'Other Practice')
    separate_client = create(owner, separate_firm + '/clients', 'Other Practice Workspace')
    corrupt = upload(owner, separate_client, b'%PDF-1.7\nBroken PDF')
    novel_query = 'Who supplied titanium bolts?'
    assert retrieve(owner, workspace, novel_query)['answer'] == 'Not found in the indexed documents.'
    assert retrieve(owner, workspace, query)['cache'] == 'HIT'
    abandoned = baseline_worker.claim()
    assert abandoned['id'] == corrupt['id']  # The separate practice has the oldest claim timestamp.
    with db.tx() as conn:
        conn.execute("UPDATE documents SET lease_until=now()-interval '1 second' WHERE id=%s", (abandoned['id'],))

    def fail_once(_):
        raise RuntimeError('Controlled post-write failure')

    assert Worker(db, storage, test_fault=fail_once).run_once()
    failed = owner.get(workspace + '/documents/' + pending['id']).json()
    assert failed['status'] == 'queued' and failed['stage'] == 'indexing' and failed['attempts'] == 1
    assert baseline_worker.run_once()
    recovered = owner.get(separate_client + '/documents/' + corrupt['id']).json()
    assert recovered['status'] == 'failed' and recovered['stage'] == 'validation' and recovered['attempts'] == 2
    assert retrieve(owner, workspace, query)['cache'] == 'HIT'
    with db.tx() as conn:
        assert conn.execute('SELECT count(*) FROM chunks WHERE document_id=%s', (pending['id'],)).fetchone()['count'] == 0
        conn.execute('UPDATE documents SET next_run=%s WHERE id=%s', (datetime.now(timezone.utc), pending['id']))
    assert retrieve(owner, workspace, novel_query)['cache'] == 'HIT'
    assert baseline_worker.run_once()
    novel = retrieve(owner, workspace, novel_query)
    assert novel['cache'] == 'MISS' and 'Clove Bolt Supply' in novel['answer']
    assert retrieve(owner, workspace, novel_query, first['id'])['answer'] == 'Not found in the indexed documents.'
    assert retrieve(owner, second, query)['answer'] == 'Not found in the indexed documents.'
    outsider = TestClient(app)
    register(outsider, 'different-firm')
    for suffix in ('', '/original', '/extraction', '/pages/1'):
        path = workspace + '/documents/' + pending['id'] + suffix
        assert owner.get(path).status_code == 200
        assert outsider.get(path).status_code == 404
        assert owner.get(path.replace(workspace, second)).status_code == 404
    assert outsider.get(workspace + '/chat').status_code == 404
    assert owner.get(second + '/chat').json()[0]['answer'] == 'Not found in the indexed documents.'


def test_exact_clause_and_pdf_citation(system):
    owner, _, db, storage, _, workspace, _ = system
    file = upload(owner, workspace, agreement(), 'Transport agreement.pdf')
    assert Worker(db, storage).run_once()
    result = retrieve(owner, workspace, 'What is the deadline for a late refrigerated delivery?', file['id'])
    assert '9 calendar days' in result['answer']
    evidence = result['citations'][0]
    assert evidence['page'] == 4 and evidence['document_id'] == file['id']
    assert owner.get(workspace + f'/documents/{file["id"]}/pages/{evidence["page"]}').content.startswith(b'\x89PNG')
    assert retrieve(owner, workspace, 'What is the satellite serial number?')['citations'] == []


def test_exhausted_job_can_be_retried_manually(system):
    owner, _, db, storage, _, workspace, _ = system
    file = upload(owner, workspace, invoice())
    document_path = workspace + '/documents/' + file['id']

    def unavailable(_):
        raise RuntimeError('Controlled failure after chunk writes')

    worker = Worker(db, storage, test_fault=unavailable)
    for expected_attempt in range(1, 4):
        assert worker.run_once()
        status = owner.get(document_path).json()
        assert status['attempts'] == expected_attempt
        assert status['status'] == ('queued' if expected_attempt < 3 else 'failed')
        assert owner.get(document_path + '/extraction').status_code == 409
        with db.tx() as conn:
            conn.execute('UPDATE documents SET next_run=now() WHERE id=%s', (file['id'],))
    assert not worker.run_once()
    reset = owner.post(document_path + '/retry').json()
    assert reset['status'] == 'queued' and reset['attempts'] == 0
    assert Worker(db, storage).run_once()
    assert owner.get(document_path).json()['status'] == 'ready'
    assert owner.post(document_path + '/retry').status_code == 409
