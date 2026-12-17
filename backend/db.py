import os
from contextlib import contextmanager
from pathlib import Path

from dotenv import load_dotenv
from psycopg import connect, sql
from psycopg.rows import dict_row
from psycopg_pool import ConnectionPool

load_dotenv()


def database_url():
    return os.environ.get('DATABASE_URL', 'postgresql://practice:practice@127.0.0.1:5432/practice')


class Database:
    def __init__(self, url=None, *, schema='practice'):
        self.url = url or database_url()
        self.schema = sql.Identifier(schema)
        self.pool = ConnectionPool(
            self.url, kwargs={'row_factory': dict_row, 'prepare_threshold': None},
            min_size=1, max_size=8, open=False, timeout=8,
        )

    def migrate(self):
        with connect(self.url, autocommit=False, connect_timeout=8, row_factory=dict_row) as conn:
            conn.execute('SELECT pg_advisory_xact_lock(802811)')
            conn.execute(sql.SQL('CREATE SCHEMA IF NOT EXISTS {}').format(self.schema))
            conn.execute(sql.SQL('REVOKE ALL ON SCHEMA {} FROM PUBLIC').format(self.schema))
            conn.execute(sql.SQL('SET LOCAL search_path TO {}, pg_catalog').format(self.schema))
            conn.execute('CREATE TABLE IF NOT EXISTS schema_migrations (name text PRIMARY KEY)')
            for migration in sorted(Path(__file__).with_name('migrations').glob('*.sql')):
                if conn.execute('SELECT 1 FROM schema_migrations WHERE name=%s', (migration.name,)).fetchone():
                    continue
                conn.execute(migration.read_text(encoding='utf-8'))
                conn.execute('INSERT INTO schema_migrations VALUES (%s)', (migration.name,))

    @contextmanager
    def tx(self):
        with self.pool.connection() as conn:
            conn.execute(sql.SQL('SET LOCAL search_path TO {}, pg_catalog').format(self.schema))
            yield conn


if __name__ == '__main__':
    Database().migrate()
