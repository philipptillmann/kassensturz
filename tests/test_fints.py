import datetime as dt
import json
from pathlib import Path
import tempfile
import threading
import time
from types import SimpleNamespace as NS
import unittest
from unittest.mock import patch

import app as ledger
from fints.client import NeedTANResponse
from fints.exceptions import FinTSUnsupportedOperation
from fints.models import SEPAAccount
from fints_readonly import Manager, ReadConnection, configuration, camt_rows, public_host
from server import create_app
import mt940.models as models

CONFIG=dict(label='Synthetic bank',bank_code='12345678',endpoint='https://bank.example/fints',user_id='synthetic-user',customer_id='',product_id='SYNTHETICREGISTRATION',tan_medium='')
START='2026-01-01'
END='2026-01-31'


def wait_state(job, states):
    with job.condition:
        # Worker completion sets state without necessarily notifying; use small condition waits.
        for _ in range(500):
            if job.state['state'] in states:return dict(job.state)
            job.condition.wait(.01)
    raise AssertionError(job.state)


class FakeClient:
    init_tan_response=None
    def __init__(self,*args):
        self.connection=NS(session=NS(close=lambda:None))
        self.pin='synthetic-pin'
        self.calls=[]
    def fetch_tan_mechanisms(self):self.calls.append('mechanisms')
    def get_tan_mechanisms(self):return {}
    def __enter__(self):return self
    def __exit__(self,*args):pass
    def get_sepa_accounts(self):return [SEPAAccount('DE-SYNTHETIC-1','BIC','1','','12345678'),SEPAAccount('DE-SYNTHETIC-2','BIC','2','','12345678')]
    def get_balance(self,account):return models.Balance('D','12.34',dt.date(2026,1,31),currency='EUR')
    def get_transactions(self,account,**kwargs):
        assert kwargs['include_pending'] is False
        return [NS(data=dict(date=dt.date(2026,1,3),entry_date=dt.date(2026,1,4),amount=models.Amount('2.34','D','EUR'),purpose='Synthetic expense',applicant_name='Demo'))]


class CoreTests(unittest.TestCase):
    def test_multiple_accounts_negative_balances_and_booked_debits(self):
        saved=[];client=FakeClient();manager=Manager(lambda config,pin:client)
        key=manager.start('owner','connection',CONFIG,'not-a-real-pin',START,END,saved.append)
        job=manager.get('owner',key);state=wait_state(job,{'done','error'})
        self.assertEqual(state['state'],'done',state)
        self.assertEqual(len(saved[0]['accounts']),2)
        for account in saved[0]['accounts']:
            self.assertEqual(account['balance']['amount'],'-12.34')
            self.assertEqual(account['transactions'][0]['amount'],'-2.34')
            self.assertEqual(account['transactions'][0]['booking_date'],'2026-01-04')
        self.assertIsNone(client.pin)
        with self.assertRaises(ValueError):manager.get('other-owner',key)

    def test_network_allowlist_blocks_payment_even_inside_envelope(self):
        # find_segments is recursive in python-fints; simulate its full traversal.
        for code in ['HKCCS','HKUEB','HKDSE','HKPAE','HKXYZ']:
            message=NS(find_segments=lambda code=code:iter([NS(header=NS(type='HNVSD')),NS(header=NS(type=code))]))
            connection=ReadConnection(CONFIG['endpoint'])
            with patch.object(connection.session,'post') as post:
                with self.assertRaisesRegex(ValueError,'ausschließlich lesende'):connection.send(message)
                post.assert_not_called()
            connection.session.close()

    def test_methods_tan_challenge_stale_answers_and_cancel(self):
        class Challenge(NeedTANResponse):
            def __init__(self):
                self.challenge='Synthetic approval';self.decoupled=False;self.challenge_matrix=None;self.challenge_hhduc=None
        class WithTan(FakeClient):
            def get_tan_mechanisms(self):return {'900':NS(name='Method A'),'901':NS(name='Method B')}
            def set_tan_mechanism(self,code):self.selected=code
            def get_sepa_accounts(self):return Challenge()
            def send_tan(self,challenge,tan):
                assert tan=='123456'
                return super().get_sepa_accounts()
        client=WithTan();manager=Manager(lambda config,pin:client)
        key=manager.start('owner','id',CONFIG,'temporary-pin',START,END)
        job=manager.get('owner',key);state=wait_state(job,{'method'})
        with self.assertRaises(ValueError):job.answer({'prompt_id':-1,'value':'900'})
        job.answer({'prompt_id':state['prompt_id'],'value':'901'})
        state=wait_state(job,{'tan'})
        self.assertNotIn('temporary-pin',json.dumps(state))
        with self.assertRaises(ValueError):job.answer({'prompt_id':1,'value':'123456'})
        job.answer({'prompt_id':state['prompt_id'],'value':'123456'})
        self.assertEqual(wait_state(job,{'done','error'})['state'],'done')
        self.assertEqual(client.selected,'901')
        key=manager.start('owner','id-2',CONFIG,'temporary-pin',START,END)
        job=manager.get('owner',key);wait_state(job,{'method'});job.cancel()
        self.assertEqual(wait_state(job,{'cancelled'})['state'],'cancelled')

    def test_decoupled_approval_and_camt_fallback(self):
        class Challenge(NeedTANResponse):
            def __init__(self):
                self.challenge='Approve in bank app';self.decoupled=True;self.challenge_matrix=None;self.challenge_hhduc=None
        class Push(FakeClient):
            init_tan_response=Challenge()
            def send_tan(self,challenge,tan):
                assert tan==''
                return None
            def get_transactions(self,*args,**kwargs):raise FinTSUnsupportedOperation('CAMT only')
            def get_transactions_xml(self,*args,**kwargs):
                return ([b'<Document><Ntry><Amt Ccy="EUR">1.00</Amt><CdtDbtInd>CRDT</CdtDbtInd><Sts>BOOK</Sts><BookgDt><Dt>2026-01-05</Dt></BookgDt></Ntry></Document>'],[b'pending-not-parsed'])
        manager=Manager(lambda config,pin:Push());key=manager.start('owner','push',CONFIG,'pin',START,END)
        job=manager.get('owner',key);state=wait_state(job,{'tan'})
        self.assertTrue(state['decoupled'])
        job.answer({'prompt_id':state['prompt_id'],'value':''})
        state=wait_state(job,{'done','error'});self.assertEqual(state['state'],'done',state)
        self.assertEqual(state['snapshot']['accounts'][0]['transactions'][0]['amount'],'1.00')
        self.assertIsNone(job.answer_value)

    def test_error_does_not_save_or_expose_secret_and_validates_dates(self):
        def fail(config,pin):raise RuntimeError('SECRET PIN '+pin)
        manager=Manager(fail);saved=[]
        key=manager.start('owner','id',CONFIG,'secret-123',START,END,saved.append)
        state=wait_state(manager.get('owner',key),{'error'})
        self.assertEqual(saved,[]);self.assertNotIn('secret',json.dumps(state))
        for start,end in [('2026-01-31','2026-01-01'),('2020-01-01','2026-01-01')]:
            with self.assertRaises(ValueError):manager.start('owner','id',CONFIG,'pin',start,end)
        for endpoint in ['http://bank.example','https://user:pass@bank.example','https://bank.example:8443','https://bank.example/?secret=1']:
            with self.assertRaises(ValueError):configuration({**CONFIG,'endpoint':endpoint})
        with self.assertRaises(ValueError):configuration({**CONFIG,'pin':'must-not-be-persisted'})
        with patch('socket.getaddrinfo',return_value=[(0,0,0,0,('127.0.0.1',443))]):
            with self.assertRaises(ValueError):public_host('bank.example')

    def test_camt_booked_only_and_entities_rejected(self):
        xml=b'''<Document xmlns="urn:iso:std:iso:20022:tech:xsd:camt.052.001.08"><Rpt>
        <Ntry><Amt Ccy="EUR">12.50</Amt><CdtDbtInd>DBIT</CdtDbtInd><Sts><Cd>BOOK</Cd></Sts><BookgDt><Dt>2026-01-04</Dt></BookgDt><NtryDtls><TxDtls><RmtInf><Ustrd>Synthetic</Ustrd></RmtInf></TxDtls></NtryDtls></Ntry>
        <Ntry><Amt Ccy="EUR">99</Amt><Sts><Cd>PDNG</Cd></Sts></Ntry></Rpt></Document>'''
        rows=camt_rows([xml]);self.assertEqual(len(rows),1);self.assertEqual(rows[0]['amount'],'-12.50')
        from defusedxml.common import DefusedXmlException
        with self.assertRaises(DefusedXmlException):camt_rows([b'<!DOCTYPE a [<!ENTITY x "EXPAND">]><a>&x;</a>'])


class HttpTests(unittest.TestCase):
    def setUp(self):
        self.tmp=tempfile.TemporaryDirectory();self.old=ledger.DB;ledger.DB=Path(self.tmp.name)/'expenses.sqlite3'
        self.web=create_app(password='fints-test-password-only',public_url='')
        self.web.extensions['fints_manager'].factory=lambda config,pin:FakeClient()
        self.client=self.web.test_client();self.other=self.web.test_client()
        self.csrf=self.login(self.client);self.other_csrf=self.login(self.other)
    def tearDown(self):ledger.DB=self.old;self.tmp.cleanup()
    def login(self,client):return client.post('/api/login',json={'password':'fints-test-password-only'},headers={'Origin':'http://localhost'}).json['csrf']
    def post(self,path,data,csrf=None,client=None):return (client or self.client).post('/api/fints/'+path,json=data,headers={'Origin':'http://localhost','X-CSRF-Token':csrf or self.csrf})
    def test_session_scoping_read_only_api_cache_and_export_exclusion(self):
        self.assertEqual(self.web.test_client().get('/api/fints/connections').status_code,401)
        self.assertEqual(self.post('connections',{'config':CONFIG},csrf='wrong').status_code,403)
        result=self.post('connections',{'config':CONFIG});self.assertEqual(result.status_code,200,result.text);key=result.json['id']
        request=dict(id=key,pin='must-not-persist',start_date=START,end_date=END)
        self.assertEqual(self.post('start',request).status_code,400)
        with patch.dict('os.environ',{'FINTS_ALLOWED_HOSTS':'bank.example'}):
            result=self.post('start',request)
        self.assertEqual(result.status_code,200,result.text);job_id=result.json['job_id']
        job=self.web.extensions['fints_manager'].jobs[job_id]
        self.assertEqual(wait_state(job,{'done','error'})['state'],'done')
        self.assertEqual(self.other.get('/api/fints/status/'+job_id).status_code,400)
        self.assertEqual(self.client.get('/api/fints/status/'+job_id).status_code,200)
        listing=self.client.get('/api/fints/connections');self.assertEqual(len(listing.json['connections'][0]['snapshot']['accounts']),2)
        self.assertNotIn('must-not-persist',listing.text)
        self.assertEqual(self.post('transfer',{}).status_code,404)
        self.assertEqual(self.client.get('/api/data').json['transactions'],[])
        with ledger.connect() as con:
            self.assertNotIn('must-not-persist',con.execute('SELECT config||snapshot FROM fints_connections').fetchone()[0])
        self.assertEqual(self.client.get('/api/fints/connections?dataset=demo').json['connections'],[])
        self.assertEqual(self.client.post('/api/fints/start?dataset=demo',json=request,headers={'Origin':'http://localhost','X-CSRF-Token':self.csrf}).status_code,400)
        with self.client.get('/api/backup') as backup:
            import zipfile,io
            with zipfile.ZipFile(io.BytesIO(backup.data)) as archive:
                self.assertNotIn('fints_connections',archive.read('data.json').decode())
        self.assertEqual(self.post('remove',{'id':key}).status_code,200)
        self.assertEqual(self.client.get('/api/fints/connections').json['connections'],[])

    def test_named_users_never_share_bank_profiles(self):
        import users
        users.create(ledger.DB,dict(username='owner',password='synthetic-owner-password'),migrate=True)
        users.create(ledger.DB,dict(username='other',password='synthetic-other-password'))
        response=self.client.post('/api/login',json={'username':'owner','password':'synthetic-owner-password'},headers={'Origin':'http://localhost'})
        self.csrf=response.json['csrf']
        result=self.post('connections',{'config':CONFIG});key=result.json['id']
        response=self.other.post('/api/login',json={'username':'other','password':'synthetic-other-password'},headers={'Origin':'http://localhost'})
        self.other_csrf=response.json['csrf']
        self.assertEqual(self.other.get('/api/fints/connections').json['connections'],[])
        self.assertEqual(self.post('remove',{'id':key},csrf=self.other_csrf,client=self.other).status_code,400)
        self.assertEqual(len(self.client.get('/api/fints/connections').json['connections']),1)
