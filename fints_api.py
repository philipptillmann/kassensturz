"""Authenticated per-dataset FinTS connection metadata and cached read-only results."""
import json
import os
import secrets
import time
from urllib.parse import urlsplit
from flask import g, jsonify, request
import app as ledger
from fints_readonly import Manager, configuration
import bank_adoption_store as adoption


def register(web, failure):
    manager = Manager()
    web.extensions['fints_manager'] = manager

    def db():
        if g.dataset != 'private':
            raise ValueError('Live-Bankabrufe sind im Demo-Datensatz deaktiviert.')
        path = g.dataset_paths[g.dataset]
        with ledger.connect(path) as con:
            con.execute('CREATE TABLE IF NOT EXISTS fints_connections (id TEXT PRIMARY KEY, config TEXT NOT NULL, snapshot TEXT)')
        return path

    def owner(path):
        return str(path.resolve()) + ':' + g.session_hash

    def record(path, key):
        with ledger.connect(path) as con:
            row = con.execute('SELECT * FROM fints_connections WHERE id=?', (key,)).fetchone()
        if not row:
            raise ValueError('Bankverbindung nicht gefunden.')
        return row

    @web.after_request
    def forget_closed_sessions(response):
        if response.status_code < 300 and request.path in ('/api/logout', '/api/users/password', '/api/users/migrate') and hasattr(g, 'session_hash'):
            path = g.dataset_paths['private']
            prefix = str(path.resolve()) + ':'
            with manager.lock:
                for job in manager.jobs.values():
                    if (job.owner == prefix + g.session_hash or request.path != '/api/logout' and job.owner.startswith(prefix)):
                        job.cancel()
        return response

    @web.get('/api/fints/connections')
    def listing():
        if g.dataset != 'private':
            return jsonify(connections=[], demo=True)
        path = db()
        with ledger.connect(path) as con:
            rows = con.execute('SELECT * FROM fints_connections ORDER BY id').fetchall()
        with manager.lock:
            active = {job.connection_id:job.id for job in manager.jobs.values() if job.owner == owner(path) and not job.cancelled and job.state['state'] in ('working','method','tan') and time.monotonic()-job.created < 900}
        mappings = adoption.history(path)['mappings']
        connections = []
        for r in rows:
            config = json.loads(r['config'])
            snapshot = json.loads(r['snapshot']) if r['snapshot'] else None
            if snapshot:
                for account in snapshot['accounts']:
                    account['adoption_payment_method'] = mappings.get(adoption.core.account_key(account, config['bank_code']), '')
            connections.append(dict(id=r['id'], config=config, snapshot=snapshot, active_job=active.get(r['id'])))
        return jsonify(connections=connections, demo=False,
            product_configured=bool(os.environ.get('FINTS_PRODUCT_ID')), allowed_hosts=[s.strip() for s in os.environ.get('FINTS_ALLOWED_HOSTS','').split(',') if s.strip()])

    @web.get('/api/fints/adoptions')
    def adoption_history():
        return jsonify(adoption.history(db()))

    @web.post('/api/fints/adoption-preview')
    def adoption_preview():
        return jsonify(adoption.preview(db(), request.get_json()))

    @web.post('/api/fints/adoption-apply')
    def adoption_apply():
        return jsonify(adoption.apply(db(), request.get_json()))

    @web.post('/api/fints/adoption-undo')
    def adoption_undo():
        return jsonify(adoption.undo(db(), request.get_json()))

    @web.post('/api/fints/connections')
    def save():
        path = db()
        data = request.get_json()
        config = configuration(data['config'])
        key = data.get('id')
        if key:
            record(path, key)
        else:
            key = secrets.token_hex(16)
        with ledger.connect(path) as con:
            if not data.get('id') and con.execute('SELECT count(*) FROM fints_connections').fetchone()[0] >= 20:
                raise ValueError('Maximal 20 Bankverbindungen.')
            # Editing a connection must never show an unrelated previous bank's cache.
            con.execute('INSERT INTO fints_connections VALUES (?,?,NULL) ON CONFLICT(id) DO UPDATE SET config=excluded.config,snapshot=NULL', (key,json.dumps(config)))
        return jsonify(id=key)

    @web.post('/api/fints/remove')
    def remove():
        path = db()
        key = request.get_json()['id']
        record(path, key)
        with manager.lock:
            for job in manager.jobs.values():
                if job.owner.startswith(str(path.resolve()) + ':') and job.connection_id == key:
                    job.cancel()
        with ledger.connect(path) as con:
            con.execute('DELETE FROM fints_connections WHERE id=?', (key,))
        return jsonify(ok=True)

    @web.post('/api/fints/start')
    def start():
        path = db()
        data = request.get_json()
        row = record(path, data['id'])
        config = json.loads(row['config'])
        config['product_id'] = config['product_id'] or os.environ.get('FINTS_PRODUCT_ID', '')
        allowed = {host.strip().lower() for host in os.environ.get('FINTS_ALLOWED_HOSTS', '').split(',') if host.strip()}
        if urlsplit(config['endpoint']).hostname.lower() not in allowed:
            raise ValueError('Bankadresse zuerst in FINTS_ALLOWED_HOSTS auf dem Server freigeben.')
        def persist(snapshot):
            with ledger.connect(path) as con:
                # No resurrection if removed or changed during the network operation.
                cursor = con.execute('UPDATE fints_connections SET snapshot=? WHERE id=? AND config=?', (json.dumps(snapshot),row['id'],row['config']))
                if cursor.rowcount != 1:
                    raise ValueError('Bankverbindung wurde inzwischen geändert.')
        key = web.extensions['fints_manager'].start(owner(path),row['id'],config,data.get('pin'),data.get('start_date'),data.get('end_date'),persist)
        return jsonify(job_id=key)

    @web.get('/api/fints/status/<key>')
    def status(key):
        path = db()
        job = web.extensions['fints_manager'].get(owner(path), key)
        with job.condition:
            return jsonify(job.state)

    @web.post('/api/fints/answer')
    def answer():
        path = db()
        data = request.get_json()
        web.extensions['fints_manager'].get(owner(path), data['job_id']).answer(data)
        return jsonify(ok=True)

    @web.post('/api/fints/cancel')
    def cancel():
        path = db()
        web.extensions['fints_manager'].get(owner(path), request.get_json()['job_id']).cancel()
        return jsonify(ok=True)
