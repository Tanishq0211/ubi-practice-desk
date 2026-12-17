import hashlib
import os
import unicodedata
from uuid import uuid4

from fastapi import HTTPException
from psycopg import sql

MAX_BYTES = 4 * 1024 * 1024
FORMATS = [(b'%PDF-', 'application/pdf'), (b'\x89PNG\r\n\x1a\n', 'image/png'), (b'\xff\xd8\xff', 'image/jpeg')]
META = sql.SQL('id,name,mime,status,stage,error,attempts,created_at,ready_at,page_count,size_bytes')
MAX_PDFS = 50
MAX_IMAGES = 30
MAX_WORKSPACE_BYTES = 100 * 1024 * 1024


def check_upload(name, data):
    name = unicodedata.normalize('NFKC', (name or '').replace('\\', '/').split('/')[-1])
    name = ''.join(char for char in name if char.isprintable() and char not in '/\\')[:180]
    if len(data) > MAX_BYTES:
        raise HTTPException(413, 'Each file must be 4 MiB or smaller.')
    mime = next((kind for header, kind in FORMATS if data.startswith(header)), None)
    if not mime:
        raise HTTPException(415, 'Choose a file with a valid PDF, PNG or JPEG signature.')
    return name.strip() or 'Untitled document', mime


def list_documents(conn, firm, client):
    return conn.execute(sql.SQL('SELECT {} FROM documents WHERE firm_id=%s AND client_id=%s '
                                'ORDER BY created_at DESC, id').format(META), (firm, client)).fetchall()


def get_document(conn, firm, client, document_id, *columns):
    projection = sql.SQL(',').join([META, *map(sql.Identifier, columns)])
    result = conn.execute(sql.SQL('SELECT {} FROM documents WHERE firm_id=%s AND client_id=%s AND id=%s')
                          .format(projection), (firm, client, document_id)).fetchone()
    if not result:
        raise HTTPException(404, 'Document was not found in this workspace.')
    return result


def enqueue(conn, store, firm, client, name, data):
    name, mime = check_upload(name, data)
    checksum = hashlib.sha256(data).digest()
    conn.execute('SELECT 1 FROM clients WHERE firm_id=%s AND id=%s FOR UPDATE', (firm, client))
    duplicate = conn.execute(sql.SQL('SELECT {} FROM documents WHERE firm_id=%s AND client_id=%s AND sha256=%s')
                             .format(META), (firm, client, checksum)).fetchone()
    if duplicate:
        return {**duplicate, 'duplicate': True}
    counts = conn.execute('''
        SELECT count(*) FILTER (WHERE mime='application/pdf') AS pdfs,
               count(*) FILTER (WHERE mime<>'application/pdf') AS images,
               coalesce(sum(size_bytes), 0) AS bytes
        FROM documents WHERE firm_id=%s AND client_id=%s
    ''', (firm, client)).fetchone()
    if ((mime == 'application/pdf' and counts['pdfs'] >= MAX_PDFS)
            or (mime != 'application/pdf' and counts['images'] >= MAX_IMAGES)
            or counts['bytes'] + len(data) > MAX_WORKSPACE_BYTES):
        raise HTTPException(409, 'Workspace limit reached (50 PDFs, 30 images or 100 MiB total).')
    document_id = uuid4().hex
    source, key = store.store(f'{firm}/{client}/{checksum.hex()}', data, mime)
    document = conn.execute(sql.SQL('''
        INSERT INTO documents(firm_id,client_id,id,name,mime,sha256,size_bytes,source,object_key)
        VALUES (%s,%s,%s,%s,%s,%s,%s,%s,%s) RETURNING {}
    ''').format(META), (firm, client, document_id, name, mime, checksum, len(data), source, key)).fetchone()
    return {**document, 'duplicate': False}


def parse_page_limit():
    return min(100, max(24, int(os.getenv('MAX_PDF_PAGES', '60'))))
