"""Seed two practices with real jobs and store random reviewer passwords privately."""

import argparse
import json
import os
import secrets
from pathlib import Path
from uuid import NAMESPACE_URL, uuid5

from backend.db import Database
from backend.library import enqueue
from backend.security import PASSWORDS
from backend.storage import Originals

from .synthetic import agreement, invoice, pdf_pages

ACCOUNTS = (
    ('owner-a', 'Practice A owner', 'owner', 0, ()),
    ('admin-a', 'Practice A administrator', 'admin', 0, ()),
    ('accountant-a', 'Assigned accountant', 'accountant', 0, (0,)),
    ('unassigned-a', 'Unassigned accountant', 'accountant', 0, ()),
    ('client-a', 'Client contact', 'client', 0, (0,)),
    ('owner-b', 'Practice B owner', 'owner', 1, ()),
    ('accountant-b', 'Practice B accountant', 'accountant', 1, (2,)),
)


def synthetic_files():
    return [
        [('Copper fittings invoice.pdf', invoice()),
         ('Safety equipment invoice.pdf', invoice('Bracken Workwear', 'BW-472', item='Safety goggles'))],
        [('Bearing invoice.pdf', invoice('Orchard Bearing Sales', 'OB-812', 'Pavilion Works', 'Roller bearings'))],
        [('Transport agreement.pdf', agreement()), ('Dispatch report.pdf', pdf_pages([
            'Dispatch report', 'This notice records a late refrigerated shipment.',
            'This notice does not establish or change the claim deadline. Refer to the signed agreement.',
        ]))],
    ]


def stable_id(mode, name):
    return uuid5(NAMESPACE_URL, f'https://practice-desk.invalid/demo/{mode}/{name}').hex


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--fixture-dir', type=Path, help='Optional approved, extracted candidate fixture directory')
    args = parser.parse_args()
    mode = 'candidate' if args.fixture_dir else 'synthetic'
    names = ['Harbour Design', 'Pavilion Works', 'Beacon Dispatch']
    if args.fixture_dir:
        directories = sorted(path for path in args.fixture_dir.iterdir() if path.is_dir())
        if len(directories) != 4 or not all(path.name.startswith(f'0{i}_') for i, path in enumerate(directories, 1)):
            parser.error('Select the extracted candidate root containing the four numbered directories.')
        names = [directory.name[3:].replace('_', ' ') for directory in directories[:3]]
        sources = [[(path.name, path.read_bytes()) for path in sorted(directory.iterdir()) if path.is_file()]
                   for directory in directories]
        sources[0].extend(sources.pop())
    else:
        sources = synthetic_files()

    private = Path('.private/submission')
    private.mkdir(parents=True, exist_ok=True)
    credentials_path = private / f'.{mode}-passwords.json'
    if credentials_path.exists():
        credentials = json.loads(credentials_path.read_text(encoding='utf-8'))
    else:
        credentials = {account[0]: secrets.token_urlsafe(22) for account in ACCOUNTS}
        fd = os.open(credentials_path, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
        with os.fdopen(fd, 'w', encoding='utf-8') as stream:
            json.dump(credentials, stream)

    firms = [(stable_id(mode, name), name) for name in ['Rowan Accounting', 'Kestrel Advisory']]
    clients = [(firms[0 if i < 2 else 1][0], stable_id(mode, name), name) for i, name in enumerate(names)]
    db = Database()
    db.migrate()
    db.pool.open(wait=True)
    store = Originals()
    rows = []
    try:
        with db.tx() as conn:
            for firm in firms:
                conn.execute('INSERT INTO firms(id,name) VALUES (%s,%s) ON CONFLICT DO NOTHING', firm)
            for client in clients:
                conn.execute('INSERT INTO clients(firm_id,id,name) VALUES (%s,%s,%s) ON CONFLICT DO NOTHING', client)
            for account, label, role, firm_index, scope in ACCOUNTS:
                user = stable_id(mode, account)
                firm = firms[firm_index][0]
                password = credentials[account]
                email = f'{account}@{mode}.practice-desk.example'
                conn.execute('INSERT INTO users VALUES (%s,%s,%s,%s) ON CONFLICT DO NOTHING',
                             (user, email, label, PASSWORDS.hash(password)))
                conn.execute('INSERT INTO firms_users VALUES (%s,%s,%s) ON CONFLICT DO NOTHING', (firm, user, role))
                for index in scope:
                    conn.execute('INSERT INTO clients_users VALUES (%s,%s,%s) ON CONFLICT DO NOTHING',
                                 (firm, clients[index][1], user))
                access = ', '.join(names[index] for index in scope) or ('All practice workspaces' if role in {'owner','admin'} else 'None')
                rows.append(f'| {email} | `{password}` | {role} | {firms[firm_index][1]} | {access} |')
        for (firm, client, _name), files in zip(clients, sources, strict=True):
            for filename, data in files:
                with db.tx() as conn:
                    enqueue(conn, store, firm, client, filename, data)
        output = private / ('DEMO_CREDENTIALS.md' if mode == 'candidate' else 'SYNTHETIC_DEMO_CREDENTIALS.md')
        output.write_text('# Reviewer accounts (private)\n\n'
                          '| Email | Password | Role | Practice | Workspace access |\n'
                          '| --- | --- | --- | --- | --- |\n' + '\n'.join(rows) + '\n', encoding='utf-8')
        print(f'Enqueued {sum(map(len, sources))} demo uploads (exact-byte duplicates reused). Accounts: {output}')
    finally:
        db.pool.close()
        store.close()


if __name__ == '__main__':
    main()
