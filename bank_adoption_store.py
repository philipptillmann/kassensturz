"""Transactional SQLite adapter for the shared, offline bank-adoption core."""
import copy
import hashlib
import json

import app as ledger
import bank_adoption as core
import wealth


def load_state(con):
    parts = {}
    for r in con.execute('SELECT * FROM items ORDER BY id'):
        parts.setdefault(r['transaction_id'], []).append(dict(name=r['name'], amount=r['amount'], category=r['category'], group=r['group_name']))
    receipts = {r['transaction_id']: hashlib.sha256(bytes(r['image'])).hexdigest() for r in con.execute('SELECT * FROM receipt_images')}
    shortcuts = {r[0] for r in con.execute('SELECT transaction_id FROM shortcut_imports WHERE transaction_id IS NOT NULL')}
    entries = [dict(id=r['id'], date=r['date'], merchant=r['merchant'], amount=r['amount'], category=r['category'], payment=r['payment_method'],
                    kind=r['kind'], notes=r['notes'], group=r['group_name'], parts=parts.get(r['id'], []), receipt=r['id'] in receipts,
                    receipt_hash=receipts.get(r['id']), shortcut_source=r['id'] in shortcuts, counterparty=r['counterparty_iban'], import_key=r['import_key'], expected_contribution=r['expected_contribution'])
               for r in con.execute('SELECT * FROM transactions ORDER BY id')]
    def pairs(table):
        return [dict(outgoing=r['outgoing_id'], incoming=r['incoming_id'], **({'manual': r['manual']} if table == 'transfer_links' else {})) for r in con.execute('SELECT * FROM '+table+' ORDER BY outgoing_id,incoming_id')]
    row = con.execute('SELECT data FROM bank_adoption_state WHERE id=1').fetchone()
    return dict(entries=entries, categories=[r[0] for r in con.execute('SELECT name FROM categories ORDER BY name')], server_aliases=dict(con.execute('SELECT alias,name FROM category_aliases')),
                accounts=[dict(name=r['payment_method'], share=r['share_bp'], share_income=bool(r['share_income']), iban=r['iban']) for r in con.execute('SELECT * FROM account_settings ORDER BY payment_method')],
                transfers=pairs('transfer_links'), ignored=pairs('transfer_ignored'), wealth=wealth.load(con),
                bank_adoption=json.loads(row[0]) if row else dict(mappings={}, sources={}, batches=[]))


def store_state(con, before, after):
    """Apply only the shared core's ledger changes; preserve receipts and identities."""
    old, new = ({e['id']: e for e in s['entries']} for s in (before, after))
    # Remove links before their legs; reinsert after rows exist, in this transaction.
    for key, table in [('transfers', 'transfer_links'), ('ignored', 'transfer_ignored')]:
        if before[key] != after[key]:
            con.execute('DELETE FROM '+table)
    for identity in old.keys()-new.keys():
        con.execute('DELETE FROM transactions WHERE id=?', (identity,))
    columns = ('id','date','merchant','amount','category','import_key','group_name','payment_method','kind','notes','counterparty_iban','expected_contribution')
    for identity, e in new.items():
        if old.get(identity) == e:
            continue
        values = (identity,e['date'],e['merchant'],e['amount'],e['category'],e.get('import_key'),e['group'],e['payment'],e['kind'],e['notes'],e['counterparty'],e.get('expected_contribution'))
        if identity in old:
            con.execute('UPDATE transactions SET '+','.join(c+'=?' for c in columns[1:])+' WHERE id=?', (*values[1:],identity))
        else:
            con.execute('INSERT INTO transactions('+','.join(columns)+') VALUES ('+','.join('?' for _ in columns)+')', values)
        if old.get(identity, {}).get('parts', []) != e.get('parts', []):
            con.execute('DELETE FROM items WHERE transaction_id=?', (identity,))
            for p in e['parts']:
                con.execute('INSERT INTO items(id,transaction_id,name,amount,category,group_name) VALUES (?,?,?,?,?,?)', (p.get('id'),identity,p['name'],p['amount'],p['category'],p.get('group')))
    for key, table in [('transfers','transfer_links'), ('ignored','transfer_ignored')]:
        if before[key] != after[key]:
            for p in after[key]:
                values = (p['outgoing'],p['incoming'])+((p.get('manual',1),) if key=='transfers' else ())
                con.execute('INSERT INTO '+table+' VALUES ('+','.join('?' for _ in values)+')', values)
    con.execute('INSERT INTO bank_adoption_state VALUES (1,?) ON CONFLICT(id) DO UPDATE SET data=excluded.data', (json.dumps(after['bank_adoption'], ensure_ascii=False, separators=(',',':')),))


def payload(con, data):
    if not isinstance(data, dict):
        raise ValueError('JSON-Objekt erwartet.')
    key = data.get('connection_id')
    row = con.execute('SELECT config,snapshot FROM fints_connections WHERE id=?', (key,)).fetchone()
    if not row or not row['snapshot']:
        raise ValueError('Zuerst Bankdaten abrufen.')
    config, snapshot = json.loads(row['config']), json.loads(row['snapshot'])
    if snapshot.get('mode', 'accounts') != 'accounts':
        raise ValueError('Für die Umsatzübernahme Konten und Umsätze abrufen.')
    index = data.get('account_index')
    if type(index) is not int or not 0 <= index < len(snapshot.get('accounts', [])):
        raise ValueError('Bankkonto nicht gefunden.')
    return dict(state=load_state(con), connection_id=key, bank_code=config['bank_code'], bank_label=config['label'],
                account=copy.deepcopy(snapshot['accounts'][index]), payment_method=data.get('payment_method',''),
                choices=data.get('choices', []), expected_hash=data.get('expected_hash'))


def preview(db, data):
    with ledger.connect(db) as con:
        con.execute('BEGIN')
        request = payload(con, data)
        result = core.preview(request)
        result.update(categories=request['state']['categories'], accounts=request['state']['accounts'], existing_entries=request['state']['entries'], bank_label=request['bank_label'])
        return result


def apply(db, data):
    with ledger.connect(db) as con:
        con.execute('BEGIN IMMEDIATE')
        request = payload(con, data)
        if not isinstance(data.get('expected_hash'), str) or not data['expected_hash']:
            raise ValueError('Übernahme zuerst prüfen.')
        result = core.apply(request)
        store_state(con, request['state'], result['state'])
        return dict(ok=True, batch=result['batch'])


def history(db):
    with ledger.connect(db) as con:
        row = con.execute('SELECT data FROM bank_adoption_state WHERE id=1').fetchone()
    state = json.loads(row[0]) if row else dict(mappings={}, sources={}, batches=[])
    # Keep before/after financial data private to the undo engine.
    return dict(mappings=state['mappings'], batches=[dict(**{k:b[k] for k in ('id','created_at','bank_label','payment_method','created_count','updated_count','linked_count') if k in b}, undone=bool(b.get('undone_at'))) for b in reversed(state['batches'])])


def undo(db, data):
    if not isinstance(data, dict):
        raise ValueError('JSON-Objekt erwartet.')
    with ledger.connect(db) as con:
        con.execute('BEGIN IMMEDIATE')
        before = load_state(con)
        result = core.undo(dict(state=before, batch_id=data.get('batch_id')))
        store_state(con, before, result['state'])
    return dict(ok=True)
