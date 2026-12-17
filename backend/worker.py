import logging
import multiprocessing as mp
import os
import queue
import time
from uuid import uuid4

import httpx
from psycopg.types.json import Jsonb

from .db import Database
from .library import parse_page_limit
from .storage import Originals

LOG = logging.getLogger('practice.worker')
MAX_ATTEMPTS = 3
LEASE_SECONDS = 90
JOB_TIMEOUT = 360
STAGES = {'validation', 'storage', 'extraction', 'ocr', 'structured_parsing', 'indexing', 'finalization'}


class LostLease(Exception):
    pass


class Unreadable(Exception):
    pass


def extract_in_child(events, data, mime, document_id):
    from PIL import Image
    from pymupdf import open as open_pdf

    from .extract import extract

    try:
        events.put(('stage', 'validation'))
        if mime == 'application/pdf':
            try:
                with open_pdf(stream=data, filetype='pdf') as pdf:
                    if pdf.needs_pass or pdf.is_repaired or not 1 <= len(pdf) <= parse_page_limit():
                        raise Unreadable(f'PDF must be readable, unlocked and contain 1–{parse_page_limit()} pages.')
            except RuntimeError as exc:
                raise Unreadable('PDF is damaged or unreadable.') from exc
        else:
            try:
                import io

                with Image.open(io.BytesIO(data)) as image:
                    if image.width * image.height > 20_000_000:
                        raise Unreadable('Images may contain up to 20 megapixels.')
                    image.verify()
            except (OSError, Image.DecompressionBombError) as exc:
                raise Unreadable('Image is damaged or unreadable.') from exc
        events.put(('stage', 'extraction'))
        result = extract(data, mime, document_id, lambda stage: events.put(('stage', stage)))
        if not result['chunks']:
            raise Unreadable('No searchable text was detected. Try a clearer original.')
        events.put(('done', result))
    except (Unreadable, ValueError) as exc:
        events.put(('unreadable', str(exc)[:200]))
    except Exception:
        events.put(('failure', 'Document extraction failed. See worker diagnostics.'))


class Worker:
    def __init__(self, db, store, test_fault=None):
        self.db = db
        self.store = store
        self.test_fault = test_fault

    def claim(self):
        with self.db.tx() as conn:
            locked = conn.execute('SELECT pg_try_advisory_xact_lock(802812) AS acquired').fetchone()
            if not locked['acquired']:
                return None
            conn.execute('''UPDATE documents SET status=CASE WHEN attempts >= %s THEN 'failed' ELSE 'queued' END,
                error='Worker interrupted. Its processing lease expired.', lease_until=NULL, lease_token=NULL,
                next_run=now() WHERE status='processing' AND lease_until < now()
            ''', (MAX_ATTEMPTS,))
            claimed = conn.execute('''
                WITH next_job AS (
                    SELECT d.id FROM documents d JOIN firms f ON f.id=d.firm_id
                    WHERE d.status='queued' AND d.next_run<=now() AND NOT EXISTS (
                        SELECT 1 FROM documents active
                        WHERE active.firm_id=d.firm_id AND active.status='processing'
                    ) ORDER BY f.last_claimed,d.created_at,d.id LIMIT 1 FOR UPDATE OF d SKIP LOCKED
                ) UPDATE documents d SET status='processing',stage='storage',error=NULL,
                    attempts=attempts+1,lease_token=%s,lease_until=now()+make_interval(secs => %s)
                FROM next_job WHERE d.id=next_job.id
                RETURNING d.id,d.firm_id,d.client_id,d.lease_token,d.attempts,d.mime,d.object_key
            ''', (uuid4().hex, LEASE_SECONDS)).fetchone()
            if claimed:
                conn.execute('UPDATE firms SET last_claimed=clock_timestamp() WHERE id=%s', (claimed['firm_id'],))
            return claimed

    def touch(self, job, stage):
        with self.db.tx() as conn:
            self.ensure(conn.execute('''UPDATE documents SET lease_until=now()+make_interval(secs => %s),
                stage=%s WHERE id=%s AND lease_token=%s AND lease_until>now() RETURNING id
            ''', (LEASE_SECONDS, stage, job['id'], job['lease_token'])).fetchone())

    @staticmethod
    def ensure(changed):
        if not changed:
            raise LostLease

    def extract(self, job, data, progress):
        context = mp.get_context('spawn')
        events = context.Queue()
        process = context.Process(target=extract_in_child, args=(events, data, job['mime'], job['id']))
        process.start()
        started = last_touch = time.monotonic()
        try:
            while time.monotonic() - started < JOB_TIMEOUT:
                try:
                    event, payload = events.get(timeout=1)
                except queue.Empty:
                    if not process.is_alive():
                        raise RuntimeError('Document parser stopped unexpectedly.') from None
                    if time.monotonic() - last_touch > 15:
                        progress(None)
                        last_touch = time.monotonic()
                    continue
                if event == 'stage':
                    progress(payload)
                    last_touch = time.monotonic()
                elif event == 'done':
                    return payload
                elif event == 'unreadable':
                    raise Unreadable(payload)
                else:
                    raise RuntimeError(payload)
            raise TimeoutError('Document processing exceeded its time budget.')
        finally:
            process.join(timeout=0.2)
            if process.is_alive():
                process.terminate()
                process.join(timeout=2)
            events.close()

    def publish(self, job, result):
        chunks = result['chunks']
        export = {key: value for key, value in result.items() if key != 'chunks'}
        with self.db.tx() as conn:
            self.ensure(conn.execute('''SELECT id FROM documents WHERE id=%s AND lease_token=%s
                AND lease_until>now() FOR UPDATE
            ''', (job['id'], job['lease_token'])).fetchone())
            conn.execute('DELETE FROM chunks WHERE document_id=%s', (job['id'],))
            with conn.cursor() as cursor:
                cursor.executemany('''INSERT INTO chunks(firm_id,client_id,document_id,page,text,context,kind,bbox,value)
                    VALUES (%s,%s,%s,%s,%s,%s,%s,%s,%s)
                ''', [(job['firm_id'], job['client_id'], job['id'], chunk['page'], chunk['text'],
                       chunk.get('context') or '', chunk['kind'], Jsonb(chunk.get('bbox')),
                       Jsonb(chunk['value']) if chunk.get('value') is not None else None) for chunk in chunks])
            if self.test_fault:
                self.test_fault(job)
            conn.execute('''UPDATE documents SET status='ready',stage='finalization',error=NULL,
                extraction=%s,page_count=%s,ready_at=now(),lease_token=NULL,lease_until=NULL WHERE id=%s
            ''', (Jsonb(export), len(result['pages']), job['id']))
            conn.execute('UPDATE clients SET index_version=index_version+1 WHERE firm_id=%s AND id=%s',
                         (job['firm_id'], job['client_id']))

    def fail(self, job, stage, message, retryable):
        retry = retryable and job['attempts'] < MAX_ATTEMPTS
        delay = 2 ** job['attempts'] if retry else 0
        with self.db.tx() as conn:
            conn.execute('''UPDATE documents SET status=%s,stage=%s,error=%s,
                lease_token=NULL,lease_until=NULL,next_run=now()+make_interval(secs => %s)
                WHERE id=%s AND lease_token=%s AND lease_until>now()
            ''', ('queued' if retry else 'failed', stage, message, delay, job['id'], job['lease_token']))
        LOG.info('job=%s stage=%s attempt=%s outcome=%s', job['id'], stage, job['attempts'],
                 'requeued' if retry else 'failed')

    def run_once(self):
        job = self.claim()
        if job is None:
            return False
        stage = 'storage'
        start = time.monotonic()

        def progress(next_stage):
            nonlocal stage
            if next_stage in STAGES:
                stage = next_stage
            self.touch(job, stage)

        try:
            with self.db.tx() as conn:
                row = conn.execute('SELECT source FROM documents WHERE id=%s', (job['id'],)).fetchone()
            data = self.store.load(row['source'], job['object_key'])
            result = self.extract(job, data, progress)
            progress('indexing')
            self.publish(job, result)
            LOG.info('job=%s outcome=ready pages=%s seconds=%.2f', job['id'], len(result['pages']),
                     time.monotonic() - start)
        except LostLease:
            LOG.info('job=%s outcome=lease_lost', job['id'])
        except Unreadable as exc:
            self.fail(job, stage, str(exc), False)
        except TimeoutError:
            self.fail(job, stage, 'Processing timed out. Retry or upload a smaller file.', True)
        except httpx.HTTPError:
            self.fail(job, stage, 'Private storage was unavailable.', True)
        except Exception as exc:
            LOG.warning('job=%s stage=%s type=%s', job['id'], stage, type(exc).__name__)
            self.fail(job, stage, 'Processing step failed. The job can be retried after recovery.', True)
        return True


def main():
    logging.basicConfig(level=os.getenv('LOG_LEVEL', 'INFO'))
    database = Database()
    database.migrate()
    database.pool.open(wait=True)
    storage = Originals()
    worker = Worker(database, storage)
    delay = 0.5
    try:
        while True:
            try:
                worked = worker.run_once()
            except Exception as exc:
                LOG.warning('queue unavailable type=%s', type(exc).__name__)
                worked = False
            if worked:
                delay = 0.5
            else:
                time.sleep(delay)
                delay = min(5, delay * 1.6)
    except KeyboardInterrupt:
        pass
    finally:
        database.pool.close()
        storage.close()


if __name__ == '__main__':
    main()
