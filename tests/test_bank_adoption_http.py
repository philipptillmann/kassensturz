"""Synthetic cache-to-ledger integration; never contact a bank."""
import copy
import io
import json
from pathlib import Path
import tempfile
import unittest
import zipfile

import app as ledger
import accounts
import backups
from server import create_app


class AdoptionHttpTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.old = ledger.DB
        ledger.DB = self.db = Path(self.tmp.name)/'expenses.sqlite3'
        self.web = create_app(password='synthetic-adoption-password', public_url='')
        self.client = self.web.test_client()
        self.csrf = self.client.post('/api/login', json={'password':'synthetic-adoption-password'}, headers={'Origin':'http://localhost'}).json['csrf']
        accounts.configure_account(dict(name='Bank A', iban='', share_percent=100), self.db)
        accounts.configure_account(dict(name='Bank B', iban='', share_percent=50), self.db)
        self.cache('one', '-50.00', 'Synthetic shop')

    def tearDown(self):
        ledger.DB = self.old
        self.tmp.cleanup()

    def post(self, action, data, **kw):
        return self.client.post('/api/fints/'+action, json=data, headers={'Origin':'http://localhost', 'X-CSRF-Token':kw.get('csrf',self.csrf)})

    def cache(self, key, amount, description, number='1', currency='EUR', rows=None):
        config = dict(label='Synthetic '+key, bank_code='12345678', endpoint='https://bank.example/fints', user_id='synthetic', customer_id='', product_id='synthetic', tan_medium='')
        snap = dict(mode='accounts', updated_at='2026-01-30T12:00:00Z', start_date='2026-01-01', end_date='2026-01-30', accounts=[dict(iban='', account_number=number, transactions=rows or [dict(booking_date='2026-01-12', date='2026-01-12', amount=amount, currency=currency, description=description, counterparty='Synthetic')])])
        # Initialize metadata table via the real authenticated API.
        self.client.get('/api/fints/connections')
        with ledger.connect(self.db) as con:
            con.execute('INSERT OR REPLACE INTO fints_connections VALUES (?,?,?)', (key,json.dumps(config),json.dumps(snap)))

    def preview(self, key='one', payment='Bank A'):
        body = dict(connection_id=key, account_index=0, payment_method=payment)
        result = self.post('adoption-preview', body)
        self.assertEqual(result.status_code,200,result.text)
        return body, result.json

    def adopt(self, body, preview, kind='expense', **changes):
        choices = [{**dict(key=r['key'], action='skip' if r['status']=='duplicate' else 'new', merchant=r['merchant'], notes=r['notes'], category=r['category'], kind=kind), **changes} for r in preview['rows']]
        return self.post('adoption-apply', {**body, 'expected_hash':preview['state_hash'], 'choices':choices})

    def entries(self):
        with ledger.connect(self.db) as con:
            return [dict(r) for r in con.execute('SELECT * FROM transactions ORDER BY id')]

    def test_preview_commit_history_repeat_and_undo(self):
        body, preview = self.preview()
        self.assertEqual(self.entries(), [])
        self.assertEqual(preview['rows'][0]['amount'],5000)
        result = self.adopt(body,preview,merchant='Edited during adoption',notes='Synthetic note')
        self.assertEqual(result.status_code,200,result.text)
        entry = self.entries()[0]
        self.assertEqual(entry['merchant'],'Edited during adoption')
        self.assertEqual(entry['notes'],'Synthetic note')
        self.assertEqual(entry['payment_method'],'Bank A')
        history = self.client.get('/api/fints/adoptions').json['batches']
        self.assertEqual(len(history),1)
        self.assertEqual(history[0]['created_count'],1)
        _, repeat = self.preview()
        self.assertEqual(repeat['rows'][0]['status'],'duplicate')
        response = self.post('adoption-undo', dict(batch_id=history[0]['id']))
        self.assertEqual(response.status_code,200,response.text)
        self.assertEqual(self.entries(),[])
        self.assertTrue(self.client.get('/api/fints/adoptions').json['batches'][0]['undone'])
        self.assertNotEqual(self.preview()[1]['rows'][0]['status'],'duplicate')

    def test_existing_csv_match_requires_review_and_restores_manual_texts(self):
        identity = ledger.save_transaction(dict(date='2026-01-12', amount='50.00', merchant='Before', category='Shopping', payment_method='Bank A', notes='Before note'),self.db)['id']
        body, preview = self.preview()
        row = preview['rows'][0]
        self.assertEqual(row['status'],'review')
        self.assertIn(identity,row['duplicate_ids'])
        choice = dict(key=row['key'], action='existing', existing_id=identity, merchant='Changed in review', notes='Changed note', category='Freizeit', kind='expense')
        result = self.post('adoption-apply', {**body,'expected_hash':preview['state_hash'],'choices':[choice]})
        self.assertEqual(result.status_code,200,result.text)
        self.assertEqual(len(self.entries()),1)
        batch = self.client.get('/api/fints/adoptions').json['batches'][0]
        self.assertEqual(self.entries()[0]['merchant'],'Changed in review')
        result = self.post('adoption-undo',dict(batch_id=batch['id']))
        self.assertEqual(result.status_code,200,result.text)
        restored = self.entries()[0]
        self.assertEqual((restored['merchant'],restored['notes'],restored['category']),('Before','Before note','Shopping'))

    def test_second_bank_links_prior_entry_and_undo_restores_it(self):
        body, preview = self.preview()
        self.assertEqual(self.adopt(body,preview).status_code,200)
        first = self.entries()[0]
        self.cache('two','50.00','Synthetic own transfer',number='2')
        body, preview = self.preview('two','Bank B')
        self.assertTrue(any(c['id']==first['id'] for c in preview['rows'][0]['transfer_candidates']))
        result = self.adopt(body,preview,kind='transfer',transfer_id=first['id'],counterpart_merchant='Corrected counterpart',counterpart_notes='During bank B adoption')
        self.assertEqual(result.status_code,200,result.text)
        with ledger.connect(self.db) as con:
            self.assertEqual(con.execute('SELECT count(*) FROM transfer_links').fetchone()[0],1)
        batch = self.client.get('/api/fints/adoptions').json['batches'][0]
        # A separate, unrelated manual transaction must survive undo.
        other = ledger.save_transaction(dict(date='2026-01-15', amount='3', merchant='Unrelated', category='Freizeit'), self.db)['id']
        result = self.post('adoption-undo',dict(batch_id=batch['id']))
        self.assertEqual(result.status_code,200,result.text)
        entries = self.entries()
        self.assertEqual({e['id'] for e in entries},{first['id'],other})
        self.assertEqual(entries[0],first)
        with ledger.connect(self.db) as con:
            self.assertEqual(con.execute('SELECT count(*) FROM transfer_links').fetchone()[0],0)

    def test_later_edits_and_stale_preview_abort_without_partial_changes(self):
        body, preview = self.preview()
        ledger.save_transaction(dict(date='2026-01-13',amount='1',merchant='Unrelated',category='Freizeit'), self.db)
        result = self.adopt(body,preview)
        self.assertEqual(result.status_code,400,result.text)
        self.assertEqual(len(self.entries()),1)
        body, preview = self.preview()
        self.assertEqual(self.adopt(body,preview).status_code,200)
        batch = self.client.get('/api/fints/adoptions').json['batches'][0]
        with ledger.connect(self.db) as con:
            con.execute("UPDATE transactions SET notes='Later edit' WHERE payment_method='Bank A'")
        before = self.entries()
        result = self.post('adoption-undo',dict(batch_id=batch['id']))
        self.assertEqual(result.status_code,400,result.text)
        self.assertEqual(self.entries(),before)

    def test_auth_dataset_foreign_currency_and_client_snapshot_guards(self):
        self.assertEqual(self.web.test_client().get('/api/fints/adoptions').status_code,401)
        self.assertEqual(self.post('adoption-preview',{},csrf='bad').status_code,403)
        self.assertEqual(self.post('adoption-preview?dataset=demo',dict(connection_id='one',account_index=0,payment_method='Bank A')).status_code,400)
        self.assertEqual(self.post('adoption-preview',dict(connection_id='missing',account_index=0,payment_method='Bank A',account={'transactions':[]})).status_code,400)
        self.cache('foreign','-3','Synthetic USD',currency='USD')
        result = self.post('adoption-preview',dict(connection_id='foreign',account_index=0,payment_method='Bank A'))
        self.assertEqual(result.status_code,400,result.text)
        self.assertEqual(self.entries(),[])

    def test_backup_keeps_journal_and_undo_after_restore(self):
        body, preview = self.preview()
        self.assertEqual(self.adopt(body,preview).status_code,200)
        output = io.BytesIO()
        backups.write_archive(self.db,output,dataset='private')
        with zipfile.ZipFile(output) as z:
            meta = json.loads(z.read('data.json'))
        self.assertEqual(meta['version'],4)
        self.assertIn('bank_adoption',meta)
        output.seek(0)
        backups.restore(output,self.db)
        batch = self.client.get('/api/fints/adoptions').json['batches'][0]
        result = self.post('adoption-undo',dict(batch_id=batch['id']))
        self.assertEqual(result.status_code,200,result.text)
        self.assertEqual(self.entries(),[])


if __name__ == '__main__':
    unittest.main()
