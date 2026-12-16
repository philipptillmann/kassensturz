import datetime as dt
from copy import deepcopy
import unittest
from types import SimpleNamespace as NS
from unittest.mock import patch

import wealth
import wealth_providers as providers
from fints_readonly import Manager,parse_holdings_responses,ALLOWED_SEGMENTS
from fints.client import FinTSOperations
from test_fints import FakeClient,CONFIG,START,END,wait_state

CSV='Name;ISIN;Stück;Kurs;Währung;Wert\nSynthetic Fund;DE0000000001;2,5;12,00;EUR;30,00\n'
DATA=dict(provider='smartbroker',kind='brokerage',valuation='holdings',name='Synthetic depot',date='2026-01-31',source_ref='synthetic-depot',csv=CSV,mapping=dict(name='Name',isin='ISIN',units='Stück',price='Kurs',currency='Währung',value='Wert'),decimal='de',source='file')


def add(doc,name='Cash',kind='cash',value=10000):
    return wealth.apply(doc,dict(op='asset',name=name,type=kind,rate_bp=0,maturity='',date='2026-01-01',value=value),today='2026-01-31')


class ProviderTests(unittest.TestCase):
    def test_named_providers_have_honest_methods(self):
        catalog={p['id']:p for p in providers.catalogue()}
        self.assertTrue({'smartbroker','wuestenrot','alte_leipziger','allianz','bank'}<=set(catalog))
        for key in ['smartbroker','wuestenrot','alte_leipziger','allianz']:self.assertEqual(catalog[key]['method'],'file')
        self.assertEqual(catalog['bank']['method'],'fints')

    def test_csv_review_atomic_replace_no_double_count_and_cash_preserved(self):
        doc=add(wealth.empty(),'Synthetic depot','brokerage',10000)
        preview=providers.preview(doc,{**DATA,'id':1},today='2026-01-31')
        self.assertEqual(preview['summary']['value'],3000)
        result=wealth.apply(doc,preview['command'],today='2026-01-31')
        self.assertEqual(wealth.cash(result,result['assets'][0],'2026-01-31'),10000)
        self.assertEqual(wealth.holding(result['assets'][0]),3000)
        self.assertEqual(result['events'],[])
        self.assertEqual(wealth.apply(result,preview['command'],today='2026-01-31'),result)
        second=providers.preview(result,{**DATA,'id':1},today='2026-01-31')
        self.assertTrue(second['duplicate'])
        changed={**DATA,'id':1,'csv':CSV.replace('2,5','5,0').replace('30,00','60,00')}
        third=providers.preview(result,changed,today='2026-01-31')
        result=wealth.apply(result,third['command'],today='2026-01-31')
        self.assertEqual(len(result['assets'][0]['positions']),1)
        self.assertEqual(wealth.holding(result['assets'][0]),6000)
        self.assertEqual(doc['assets'][0]['positions'],[])

    def test_wuestenrot_and_insurance_actual_values_not_promised_sums(self):
        for provider,kind,valuation in [('wuestenrot','building','balance'),('alte_leipziger','insurance','surrender'),('allianz','insurance','contract_value')]:
            data=dict(provider=provider,kind=kind,valuation=valuation,name=provider,date='2026-01-31',value='1.234,56',decimal='de',source='document')
            response=providers.preview(wealth.empty(),data,today='2026-01-31')
            result=wealth.apply(wealth.empty(),response['command'],today='2026-01-31')
            a=result['assets'][0]
            self.assertEqual(a['snapshots'][0]['value'],123456)
            self.assertEqual(a['provider']['id'],provider)
            if kind=='insurance':self.assertEqual(a['type'],'other')
            for invalid in ['insured_sum','bausparsumme','projection']:
                with self.assertRaises(ValueError):providers.preview(wealth.empty(),{**data,'valuation':invalid},today='2026-01-31')

    def test_ambiguity_foreign_currency_bad_precision_and_totals_rejected(self):
        for raw in [CSV.replace('EUR','USD'),CSV.replace('30,00','40,00'),CSV.replace('2,5','-2,5'),CSV.replace('12,00','12,0000001')]:
            with self.assertRaises(ValueError):providers.preview(wealth.empty(),{**DATA,'csv':raw},today='2026-01-31')
        for value in ['1.23','NaN','-1','1e9']:
            with self.assertRaises(ValueError):providers.decimal(value,'de')
        self.assertEqual(providers.decimal('1,234.56','en'),providers.decimal('1.234,56','de'))

    def test_concurrent_stale_or_partial_import_cannot_overwrite(self):
        doc=add(wealth.empty(),'Synthetic depot','brokerage',1000)
        preview=providers.preview(doc,{**DATA,'id':1},today='2026-01-31')
        changed=add(doc,'Second asset')
        with self.assertRaisesRegex(ValueError,'inzwischen'):wealth.apply(changed,preview['command'],today='2026-01-31')
        newer=wealth.apply(doc,dict(op='asset',id=1,name='Synthetic depot',type='brokerage',rate_bp=0,maturity='',date='2026-02-01',value=1000),today='2026-02-01')
        with self.assertRaises(ValueError):providers.preview(newer,{**DATA,'id':1},today='2026-02-01')
        for value in ['USD','CHF']:
            with self.assertRaises(ValueError):providers.preview(wealth.empty(),dict(provider='allianz',kind='insurance',valuation='surrender',date='2026-01-31',name='Policy',value='20',currency=value),today='2026-01-31')

    def test_contract_csv_and_backup_compatible_provenance(self):
        data=dict(provider='allianz',kind='insurance',valuation='surrender',name='Policy',date='2026-01-31',csv='Wert;Währung\n1500,00;EUR\n',mapping={'value':'Wert','currency':'Währung'})
        response=providers.preview(wealth.empty(),data,today='2026-01-31')
        result=wealth.apply(wealth.empty(),response['command'],today='2026-01-31');wealth.validate(result)
        self.assertEqual(result['assets'][0]['snapshots'][0]['value'],150000)
        self.assertEqual(result['version'],1)
        with self.assertRaises(ValueError):providers.preview(wealth.empty(),{**data,'csv':data['csv']+'1000,00;EUR\n'},today='2026-01-31')


class HoldingsTests(unittest.TestCase):
    def test_mt535_is_decimal_and_fails_for_nominal_quote(self):
        raw=b'''\r\n:16R:FIN\r\n:35B:ISIN DE0000000001\r\n/DE/SYNTH\r\nSynthetic fund\r\n:90B::MRKT//ACTU/EUR12,000001\r\n:98A::PRIC//20260130\r\n:93B::AGGR//UNIT/2,500001\r\n:19A::HOLD//EUR30,00\r\n:16S:FIN\r\n'''
        result=parse_holdings_responses([NS(holdings=raw)])
        self.assertEqual(len(result),1)
        self.assertEqual(result[0]['units'],'2.500001')
        self.assertEqual(result[0]['price'],'12.000001')
        self.assertEqual(result[0]['date'],'2026-01-30')
        with self.assertRaises(ValueError):parse_holdings_responses([NS(holdings=raw.replace(b':90B::MRKT//ACTU/EUR12,000001',b':90A::MRKT//PRCT/99,00'))])

    def test_national_depot_without_sepa_and_balance_only(self):
        class Depot(FakeClient):
            def get_sepa_accounts(self):raise AssertionError('No SEPA query for depot')
            def get_transactions(self,*a,**kw):raise AssertionError('No transaction query in wealth modes')
            def get_information(self):return {'accounts':[dict(account_number='12345',iban='',product_name='Synthetic depot',supported_operations={FinTSOperations.GET_HOLDINGS:True,FinTSOperations.GET_BALANCE:True})]}
            def get_holdings(self,account):
                assert not account.iban and account.accountnumber=='12345'
                return [dict(name='Synthetic Fund',isin='DE0000000001',units='2.5',price='12.00',market_value='30.00',currency='EUR',date='2026-01-30')]
        for mode in ('holdings','balance'):
            manager=Manager(lambda config,pin:Depot())
            key=manager.start('owner','id',{**CONFIG,'read_mode':mode},'pin',START,END)
            result=wait_state(manager.get('owner',key),{'done','error'})
            self.assertEqual(result['state'],'done',result)
            self.assertEqual(result['snapshot']['mode'],mode)
            self.assertEqual(result['snapshot']['accounts'][0]['account_number'],'12345')
        self.assertIn('HKWPD',ALLOWED_SEGMENTS)
        self.assertFalse({'HKWPO','HKWPL','HKCCS'} & ALLOWED_SEGMENTS)

class ProviderHttpTests(unittest.TestCase):
    def test_preview_apply_backup_and_fints_cache_are_scoped(self):
        import tempfile,json,io,zipfile
        from pathlib import Path
        import app as ledger
        from server import create_app
        old=ledger.DB
        with tempfile.TemporaryDirectory() as folder:
            try:
                ledger.DB=Path(folder)/'expenses.sqlite3';web=create_app(password='synthetic-provider-password',public_url='');client=web.test_client()
                csrf=client.post('/api/login',json={'password':'synthetic-provider-password'},headers={'Origin':'http://localhost'}).json['csrf']
                auth={'Origin':'http://localhost','X-CSRF-Token':csrf}
                self.assertEqual(web.test_client().get('/api/wealth-providers').status_code,401)
                self.assertEqual(client.post('/api/wealth-provider-preview',json=DATA,headers={'Origin':'http://localhost'}).status_code,403)
                preview=client.post('/api/wealth-provider-preview',json=DATA,headers=auth)
                self.assertEqual(preview.status_code,200,preview.text)
                self.assertEqual(client.get('/api/data').json['wealth']['assets'],[])
                result=client.post('/api/wealth',json=preview.json['command'],headers=auth);self.assertEqual(result.status_code,200,result.text)
                self.assertEqual(client.get('/api/data').json['transactions'],[])
                self.assertEqual(client.post('/api/wealth',json=preview.json['command'],headers=auth).status_code,200)
                self.assertEqual(len(client.get('/api/data').json['wealth']['assets']),1)
                with client.get('/api/backup') as backup:
                    archive=backup.data
                restored=client.post('/api/backup-restore',data=archive,headers={**auth,'Content-Type':'application/zip','X-Backup-Confirm':'private'})
                self.assertEqual(restored.status_code,200,restored.text)
                self.assertEqual(client.get('/api/data').json['wealth']['assets'][0]['provider']['id'],'smartbroker')
                # A cached FinTS depot can be reviewed without accepting browser-supplied holdings.
                key=client.post('/api/fints/connections',json={'config':{**CONFIG,'read_mode':'holdings'}},headers=auth).json['id']
                cache=dict(mode='holdings',as_of='2026-01-31',accounts=[dict(account_number='12345',holdings=[dict(name='Cached fund',isin='DE0000000002',units='2',price='5',currency='EUR',date='2026-01-30',market_value='10')])])
                with ledger.connect() as con:con.execute('UPDATE fints_connections SET snapshot=? WHERE id=?',(json.dumps(cache),key))
                data=dict(source='fints',connection_id=key,account_index=0,name='Bank depot',id=0,provider='bank',kind='brokerage',valuation='holdings',date='2026-01-31')
                response=client.post('/api/wealth-provider-preview',json=data,headers=auth)
                self.assertEqual(response.status_code,200,response.text);self.assertEqual(response.json['summary']['value'],1000)
                self.assertEqual(client.post('/api/wealth-provider-preview?dataset=demo',json=data,headers=auth).status_code,400)
                self.assertEqual(len(client.get('/api/data').json['wealth']['assets']),1)
            finally:ledger.DB=old
