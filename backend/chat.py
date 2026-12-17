import re
from collections import OrderedDict
from threading import Lock
from time import monotonic
from uuid import uuid4

from psycopg.types.json import Jsonb

from .retrieval import RETRIEVAL_VERSION, rank_answer, search_terms


class SearchCache:
    def __init__(self, capacity=256, ttl=240):
        self.capacity = capacity
        self.ttl = ttl
        self.entries = OrderedDict()
        self.lock = Lock()

    def get(self, key):
        with self.lock:
            entry = self.entries.pop(key, None)
            if entry and entry[0] > monotonic():
                self.entries[key] = entry
                return entry[1]
        return None

    def put(self, key, result):
        with self.lock:
            self.entries.pop(key, None)
            self.entries[key] = (monotonic() + self.ttl, result)
            while len(self.entries) > self.capacity:
                self.entries.popitem(last=False)


def candidates(conn, firm, client, document_id, query):
    tokens = [term for term in search_terms(query) if re.fullmatch(r'\w+', term)]
    scoped = '''c.firm_id=%s AND c.client_id=%s AND d.status='ready'
        AND (%s::text IS NULL OR c.document_id=%s)'''
    projection = 'c.id,c.document_id,d.name AS title,c.page,c.text,c.context,c.kind,c.bbox,c.value'
    scope = (firm, client, document_id, document_id)
    supplement = conn.execute(f'''
        SELECT {projection} FROM chunks c JOIN documents d ON c.document_id=d.id
        WHERE {scoped} AND (c.kind LIKE 'field%%' OR c.value IS NOT NULL)
        ORDER BY c.document_id,c.id LIMIT 1600
    ''', scope).fetchall()
    hits = []
    if tokens:
        tsquery = ' | '.join(tokens)
        hits = conn.execute(f'''
            WITH matched AS (
                SELECT {projection}, ts_rank_cd(c.terms, to_tsquery('simple', %s)) AS score
                FROM chunks c JOIN documents d ON c.document_id=d.id
                WHERE {scoped} AND c.terms @@ to_tsquery('simple', %s)
            ), ranked AS (
                SELECT *, row_number() OVER (PARTITION BY document_id ORDER BY score DESC,id) AS position
                FROM matched
            ) SELECT *, -score AS rank FROM ranked WHERE position<=48 ORDER BY score DESC,id LIMIT 420
        ''', (tsquery, *scope, tsquery)).fetchall()
    matched_ids = {hit['id'] for hit in hits}
    hits.extend(row for row in supplement if row['id'] not in matched_ids)
    return hits


def ask(conn, cache, firm, client, user, access, query, document_id):
    started = monotonic()
    scope = (firm, client, user, access['role'], access['index_version'], document_id,
             ' '.join(query.split()).casefold(), RETRIEVAL_VERSION)
    result = cache.get(scope)
    verdict = 'HIT' if result is not None else 'MISS'
    if result is None:
        result = rank_answer(query, candidates(conn, firm, client, document_id, query))
        cache.put(scope, result)
    elapsed = round((monotonic() - started) * 1000, 2)
    turn_id = uuid4().hex
    conn.execute('''
        INSERT INTO conversations(id,firm_id,client_id,user_id,document_id,query,result,cache,milliseconds)
        VALUES (%s,%s,%s,%s,%s,%s,%s,%s,%s)
    ''', (turn_id, firm, client, user, document_id, query, Jsonb(result), verdict, elapsed))
    return {'id': turn_id, 'query': query, 'document_id': document_id, **result,
            'cache': verdict, 'milliseconds': elapsed}


def history(conn, firm, client, user):
    messages = conn.execute('''
        SELECT id,document_id,query,result,cache,milliseconds FROM conversations
        WHERE firm_id=%s AND client_id=%s AND user_id=%s ORDER BY created_at DESC, id DESC LIMIT 50
    ''', (firm, client, user)).fetchall()
    for message in messages:
        message.update(message.pop('result'))
    return messages[::-1]
