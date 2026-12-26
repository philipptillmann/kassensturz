#!/usr/bin/env python3
"""Export one server dataset to an Android backup without authentication records.

Run as the server operator against a local data directory or a complete backup.
Plain SQLite export needs only the standard library. Encrypted sources require
the optional SQLCipher driver and key-file environment. Sources are read-only.
"""
import argparse
from contextlib import closing
import datetime
import json
import os
from pathlib import Path
import re
import sys
if __package__ in (None, ''):
    sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import storage
from storage import sqlite3
import zipfile


def connect(path):
    con = storage.connect(Path(path).resolve().as_uri() + '?mode=ro', uri=True)
    con.row_factory = sqlite3.Row
    return con


def source_database(root, username=None, legacy=False, dataset='private'):
    root = Path(root)
    auth_db = root / 'expenses.sqlite3'
    with connect(auth_db) as con:
        exists = con.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='users'").fetchone()
        has_users = exists and con.execute('SELECT 1 FROM users LIMIT 1').fetchone()
        if legacy:
            if has_users:
                raise ValueError('Named accounts exist; select --username instead of --legacy.')
            folder = root
        else:
            if not has_users:
                raise ValueError('No named accounts exist. Use --legacy for the original dataset.')
            row = con.execute('SELECT data_key,owns_legacy FROM users WHERE username=?', (username.strip().lower(),)).fetchone()
            if row is None:
                raise ValueError('Account not found.')
            if row['owns_legacy']:
                folder = root
            else:
                if not re.fullmatch('[a-f0-9]{32}', row['data_key']):
                    raise ValueError('Invalid account storage key.')
                folder = root / 'users' / row['data_key']
    return folder / ('expenses.sqlite3' if dataset == 'private' else 'demo.sqlite3')


def write_archive(source, output, dataset=None):
    """Write a consistent, credential-free portable ZIP to an open binary stream."""
    with closing(connect(source)) as con, con:
        con.execute('BEGIN')  # One consistent snapshot, including WAL and receipt blobs.
        for table, limit in [('transactions',50000),('categories',2000),('payment_methods',2000)]:
            if con.execute('SELECT count(*) FROM ' + table).fetchone()[0] > limit:
                raise ValueError('Dataset exceeds the Android backup limits.')
        categories = [r[0] for r in con.execute('SELECT name FROM categories ORDER BY name')]
        payments = [r[0] for r in con.execute('SELECT name FROM payment_methods ORDER BY name')]
        parts = {}
        for row in con.execute('SELECT * FROM items ORDER BY id'):
            parts.setdefault(row['transaction_id'], []).append(dict(id=row['id'], name=row['name'], amount=row['amount'], category=row['category'], group=row['group_name']))
        receipt_ids = {r[0] for r in con.execute('SELECT transaction_id FROM receipt_images')}
        receipt_size = con.execute('SELECT COALESCE(SUM(length(image)),0),COALESCE(MAX(length(image)),0) FROM receipt_images').fetchone()
        if receipt_size[0] > 512_000_000 or receipt_size[1] > 4_000_000:
            raise ValueError('Receipt images exceed the Android backup limits.')
        entries = []
        for row in con.execute('SELECT * FROM transactions ORDER BY date DESC,id DESC'):
            entries.append(dict(id=row['id'], date=row['date'], merchant=row['merchant'], amount=row['amount'], category=row['category'], payment=row['payment_method'], kind=row['kind'], notes=row['notes'], group=row['group_name'], parts=parts.get(row['id'], []), receipt=row['id'] in receipt_ids, counterparty=row['counterparty_iban'], import_key=row['import_key'],expected_contribution=row['expected_contribution'] if 'expected_contribution' in row.keys() else None))
        accounts = [dict(name=r['payment_method'], share=r['share_bp'], share_income=bool(r['share_income']), iban=r['iban']) for r in con.execute('SELECT * FROM account_settings')]
        def pairs(table):
            return [dict(outgoing=r['outgoing_id'], incoming=r['incoming_id'], **({'manual': r['manual']} if table == 'transfer_links' else {})) for r in con.execute('SELECT * FROM ' + table)]
        meta = dict(format='kassensturz-android', version=1, categories=categories, payments=payments, entries=entries, accounts=accounts, transfers=pairs('transfer_links'), ignored=pairs('transfer_ignored'))
        if con.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='payment_types'").fetchone():
            meta['payment_types'] = dict(con.execute('SELECT name,kind FROM payment_types'))
        # A renamed server default is still represented by its category alias.
        if con.execute("SELECT 1 FROM category_aliases WHERE alias='Ausgehen'").fetchone():
            meta['category_defaults_version'] = 1
        meta['server_aliases'] = dict(con.execute('SELECT alias,name FROM category_aliases'))
        if con.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='shortcut_imports'").fetchone():
            count, size = con.execute('SELECT count(*),COALESCE(SUM(length(CAST(payload AS BLOB))),0) FROM shortcut_imports').fetchone()
            if count > 50000 or size > 16_000_000:
                raise ValueError('Shortcut history exceeds the portable backup limits.')
            meta['server_shortcut_imports'] = [dict(r) for r in con.execute('SELECT * FROM shortcut_imports ORDER BY request_id')]
        if con.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='wealth_state'").fetchone():
            row = con.execute('SELECT data FROM wealth_state WHERE id=1').fetchone()
            if row:
                meta['wealth'] = json.loads(row[0])
                if meta['wealth']['assets']:
                    meta['version'] = 2
        if any(e.get('expected_contribution') is not None for e in entries): meta['version'] = 3
        if con.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='bank_adoption_state'").fetchone():
            row = con.execute('SELECT data FROM bank_adoption_state WHERE id=1').fetchone()
            if row:
                import bank_adoption
                meta['bank_adoption'] = json.loads(row[0])
                bank_adoption.validate_history(meta)
                meta['version'] = 4
        meta['created_at'] = datetime.datetime.now(datetime.timezone.utc).isoformat()
        if dataset is not None:
            meta['dataset'] = dataset
        encoded = json.dumps(meta, ensure_ascii=False, separators=(',', ':')).encode('utf-8')
        if len(encoded) > 16_000_000 or len(entries) > 50000 or len(categories) > 2000 or len(payments) > 2000:
            raise ValueError('Dataset exceeds the Android backup limits.')
        with zipfile.ZipFile(output, 'w', zipfile.ZIP_DEFLATED) as archive:
            archive.writestr('data.json', encoded)
            for row in con.execute('SELECT transaction_id,image FROM receipt_images ORDER BY transaction_id'):
                archive.writestr(f"receipts/{row['transaction_id']}.jpg", row['image'])
        return len(entries), len(receipt_ids)


def export(source, output):
    output = Path(output)
    created = False
    try:
        fd = os.open(output, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
        created = True
        with os.fdopen(fd, 'wb') as file:
            return write_archive(source, file)
    except BaseException:
        if created:
            output.unlink(missing_ok=True)
        raise


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--data-dir', required=True, type=Path)
    owner = parser.add_mutually_exclusive_group(required=True)
    owner.add_argument('--username')
    owner.add_argument('--legacy', action='store_true')
    parser.add_argument('--dataset', choices=['private', 'demo'], default='private')
    parser.add_argument('--output', required=True, type=Path)
    args = parser.parse_args()
    try:
        source = source_database(args.data_dir, args.username, args.legacy, args.dataset)
        transactions, receipts = export(source, args.output)
    except (ValueError, OSError, sqlite3.Error) as error:
        parser.exit(1, f'Export failed: {error}\n')
    print(f'Exported {transactions} transactions and {receipts} receipts to {args.output}')


if __name__ == '__main__':
    main()
