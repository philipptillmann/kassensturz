"""Synthetic provider-agnostic adoption plans and exact scoped undo."""
from copy import deepcopy
import json
from pathlib import Path
import sys
import unittest
sys.path.insert(0, str(Path(__file__).parents[1]))
import bank_adoption as core


def state(entries=None):
    return dict(entries=entries or [], categories=['Unkategorisiert', 'Gehalt', 'Shopping'], payments=['A','B'],
        accounts=[dict(name='A',share=10000,share_income=True,iban='DE11111111111111111111'),
                  dict(name='B',share=5000,share_income=True,iban='DE22222222222222222222')],
        transfers=[],ignored=[],wealth={'events':[]})


def entry(identity=1, amount=50000, payment='A', kind='expense'):
    return dict(id=identity,date='2026-01-02',merchant='Original text',amount=amount,category='Unkategorisiert',
        payment=payment,kind=kind,notes='Keep me',group='',parts=[],receipt=False,counterparty='',import_key=None,
        expected_contribution=None,receipt_hash=None,shortcut_source=False)


def payload(doc=None, amount='-500.00', payment='B', **row_changes):
    account = dict(iban='DE22222222222222222222',account_number='2',transactions=[{**dict(date='2026-01-02',booking_date='2026-01-02',amount=amount,currency='EUR',counterparty='Synthetic bank party',description='Statement description'),**row_changes}])
    return dict(state=doc or state(),account=account,bank_code='12345678',bank_label='Synthetic bank',connection_id='profile',payment_method=payment)


def choose(data, **choice):
    report=core.preview(data)
    return {**data,'expected_hash':report['state_hash'],'choices':[dict(key=report['rows'][0]['key'],**choice)]}


def adopt(data):
    if 'expected_hash' not in data:
        report=core.preview(data)
        data={**data,'expected_hash':report['state_hash'],'choices':[
            dict(key=row['key'],action='skip' if row['status']=='duplicate' else 'new',**({'kind':row['kind']} if row['kind'] else {})) for row in report['rows']]}
    return core.apply(data)


class BankAdoptionCoreTests(unittest.TestCase):
    def test_long_bank_text_preserved_in_notes_and_native_amount_limit(self):
        data=payload(counterparty='X'*250,description='Original purpose')
        result=adopt(data)['state']['entries'][0]
        self.assertEqual(len(result['merchant']),200)
        self.assertIn('X'*250,result['notes'])
        self.assertIn('Original purpose',result['notes'])
        with self.assertRaisesRegex(ValueError,'Bereichs'):
            core.preview(payload(amount='-1000000000.00'))

    def test_preview_does_not_mutate_and_exact_money_signs(self):
        data=payload(amount='-12.34'); before=deepcopy(data)
        report=core.preview(data)
        self.assertEqual(report['rows'][0]['amount'],1234)
        self.assertEqual(report['rows'][0]['kind'],'expense')
        self.assertEqual(report['rows'][0]['status'],'new')
        self.assertEqual(data,before)
        self.assertEqual(core.account_key(data['account']),'iban:DE22222222222222222222')
        self.assertEqual(core.account_key({'account_number':'100'},'12345678'),'national:12345678:100')

    def test_adopt_text_and_undo(self):
        data=choose(payload(),action='new',merchant='My merchant',notes='My edited note',category='Shopping')
        result=adopt(data); row=result['state']['entries'][0]
        self.assertEqual(row['merchant'],'My merchant');self.assertEqual(row['notes'],'My edited note')
        self.assertEqual(row['category'],'Shopping')
        self.assertTrue(row['import_key'].startswith('bank-adoption:'))
        self.assertIsNone(row['receipt_hash']);self.assertFalse(row['shortcut_source'])
        restored=core.undo(dict(state=result['state'],batch_id=result['batch']['id']))['state']
        self.assertEqual(restored['entries'],[])
        self.assertEqual(restored['bank_adoption']['sources'],{})
        self.assertTrue(restored['bank_adoption']['batches'][0]['undone_at'])
        # Undo enables a deliberate later adoption.
        self.assertEqual(core.preview({**data,'state':restored})['rows'][0]['status'],'new')

    def test_repeated_download_and_two_identical_legitimate_payments(self):
        data=payload(amount='-3.00'); data['account']['transactions']*=2
        report=core.preview(data)
        self.assertEqual(len({r['key'] for r in report['rows']}),2)
        result=adopt(data)
        self.assertEqual(len(result['state']['entries']),2)
        repeated={**data,'state':result['state']}
        self.assertEqual([r['status'] for r in core.preview(repeated)['rows']],['duplicate','duplicate'])
        self.assertIsNone(adopt(repeated)['batch'])
        self.assertEqual(len(adopt(repeated)['state']['entries']),2)

    def test_credit_requires_classification(self):
        data=payload(amount='35.00')
        self.assertEqual(core.preview(data)['rows'][0]['kind'],'')
        with self.assertRaisesRegex(ValueError,'Gutschrift'):adopt(data)
        for kind in ['income','reimbursement','expense']:
            result=adopt(choose(data,action='new',kind=kind))
            row=result['state']['entries'][0]
            self.assertEqual(row['amount'],-3500)
            self.assertEqual(row['kind'],'income' if kind=='income' else 'expense')

    def test_historical_csv_is_only_possible_duplicate(self):
        existing=entry(amount=50000,payment='B');existing['import_key']='csv-key'
        data=payload(state([existing]))
        row=core.preview(data)['rows'][0]
        self.assertEqual(row['status'],'review');self.assertEqual(row['duplicate_ids'],[1])
        with self.assertRaisesRegex(ValueError,'bestätigen|Doppelbuchung'):
            report=core.preview(data); core.apply({**data,'expected_hash':report['state_hash'],'choices':[]})
        # Explicitly confirmed separate identical purchase remains possible.
        self.assertEqual(len(adopt(choose(data,action='new'))['state']['entries']),2)

    def test_existing_link_text_edits_receipt_and_parts_undo_exactly(self):
        existing=entry(amount=50000,payment='B')
        existing['parts']=[dict(id=4,name='Part',amount=50000,category='Shopping',group=None)]
        existing['receipt']=True;existing['receipt_hash']='abc'
        data=choose(payload(state([existing])),action='existing',existing_id=1,merchant='Edited',notes='New note',category='Shopping')
        result=adopt(data)
        self.assertEqual(len(result['state']['entries']),1)
        self.assertEqual(result['state']['entries'][0]['parts'],existing['parts'])
        self.assertTrue(result['state']['entries'][0]['receipt'])
        self.assertEqual(result['batch']['updated_count'],1)
        restored=core.undo(dict(state=result['state'],batch_id=result['batch']['id']))['state']
        self.assertEqual(restored['entries'],[existing])

    def test_second_bank_pairs_prior_income_and_undo_restores_classification_text(self):
        existing=entry(amount=-50000,payment='A',kind='income')
        data=payload(state([existing]),amount='-500.00')
        row=core.preview(data)['rows'][0]
        self.assertEqual(row['transfer_candidates'][0]['id'],1)
        result=adopt(choose(data,action='new',kind='transfer',transfer_id=1,counterpart_merchant='Corrected transfer',counterpart_notes='Linked during adoption'))
        self.assertEqual(result['state']['transfers'],[dict(outgoing=2,incoming=1,manual=1)])
        self.assertEqual(result['state']['entries'][0]['kind'],'expense')
        self.assertEqual(result['state']['entries'][0]['merchant'],'Corrected transfer')
        self.assertEqual(result['batch']['updated_count'],1)
        restored=core.undo(dict(state=result['state'],batch_id=result['batch']['id']))['state']
        self.assertEqual(restored['entries'],[existing]);self.assertEqual(restored['transfers'],[])

    def test_transfer_requires_confirmation_and_preserves_bank_date(self):
        data=payload(state([entry(amount=-50000,payment='A')]))
        result=adopt(data)
        self.assertEqual(result['state']['transfers'],[])
        with self.assertRaisesRegex(ValueError,'bestätigen'):
            adopt(choose(data,action='new',transfer_id=1))
        data['account']['transactions'][0]['booking_date']='2026-01-04'
        linked=adopt(choose(data,action='new',kind='transfer',transfer_id=1))['state']
        self.assertEqual({e['date'] for e in linked['entries']},{'2026-01-02','2026-01-04'})

    def test_stale_preview_and_modified_entry_or_receipt_blocks_undo(self):
        data=choose(payload(),action='new')
        data['state']['entries']=[entry(amount=1,payment='A')]
        with self.assertRaisesRegex(ValueError,'inzwischen'):adopt(data)
        result=adopt(payload())
        for field,value in [('notes','later edit'),('receipt',True),('receipt_hash','different')]:
            later=deepcopy(result['state']);later['entries'][0][field]=value
            with self.assertRaisesRegex(ValueError,'später geändert'):
                core.undo(dict(state=later,batch_id=result['batch']['id']))

    def test_wealth_group_and_transfer_dependencies_block_unsafe_mutations(self):
        data=payload(state([entry(amount=-50000,payment='A')]))
        data['state']['wealth']['events']=[dict(entries=[1])]
        self.assertEqual(core.preview(data)['rows'][0]['transfer_candidates'],[])
        result=adopt(payload())
        later=result['state'];later['wealth']['events']=[dict(entries=[1])]
        with self.assertRaisesRegex(ValueError,'später geändert'):
            core.undo(dict(state=later,batch_id=result['batch']['id']))
        data=payload(state([entry(amount=50000,payment='B')]))
        data['state']['entries'][0]['group']='Gift'
        with self.assertRaisesRegex(ValueError,'Gruppierte'):
            adopt(choose(data,action='existing',existing_id=1))

    def test_disjoint_later_batch_and_independent_undo(self):
        first=adopt(payload(amount='-4.00'))
        second=adopt(payload(first['state'],amount='-7.00'))
        undone=core.undo(dict(state=second['state'],batch_id=first['batch']['id']))['state']
        self.assertEqual([e['amount'] for e in undone['entries']],[700])
        self.assertEqual(undone['bank_adoption']['mappings']['iban:DE22222222222222222222'],'B')
        undone=core.undo(dict(state=undone,batch_id=second['batch']['id']))['state']
        self.assertEqual(undone['entries'],[])
        self.assertEqual(undone['bank_adoption']['mappings'],{})

    def test_later_overlapping_adoption_dependency_and_reverse_order(self):
        first=adopt(payload(amount='-4.00'))
        existing=first['state']['entries'][0]
        second_data=payload(first['state'],amount='-4.00')
        second_data['account']['transactions'][0]['description']='Changed bank detail'
        second=adopt(choose(second_data,action='existing',existing_id=existing['id'],merchant='New text'))
        with self.assertRaises(ValueError):core.undo(dict(state=second['state'],batch_id=first['batch']['id']))
        restored=core.undo(dict(state=second['state'],batch_id=second['batch']['id']))['state']
        restored=core.undo(dict(state=restored,batch_id=first['batch']['id']))['state']
        self.assertEqual(restored['entries'],[])

    def test_source_reference_identity_and_changed_bank_data_rejected(self):
        data=payload(bank_reference='bank-unique-123')
        first=adopt(data)
        repeated={**data,'state':first['state'],'connection_id':'recreated-profile'}
        self.assertEqual(core.preview(repeated)['rows'][0]['status'],'duplicate')
        changed=deepcopy(repeated);changed['account']['transactions'][0]['amount']='-501.00'
        with self.assertRaisesRegex(ValueError,'andere Daten'):core.preview(changed)
        duplicate=deepcopy(data);duplicate['account']['transactions']*=2
        with self.assertRaisesRegex(ValueError,'Doppelte Bankreferenz'):core.preview(duplicate)

    def test_foreign_currency_invalid_precision_and_account_mismatch_rejected(self):
        for value in ['1.001','NaN','Infinity','1e2',1.2,True]:
            with self.subTest(value=value),self.assertRaises(ValueError):core.preview(payload(amount=value))
        with self.assertRaisesRegex(ValueError,'nur EUR'):core.preview(payload(currency='USD'))
        data=payload();data['account']['iban']='DE33333333333333333333'
        with self.assertRaisesRegex(ValueError,'IBAN'):core.preview(data)

    def test_history_validation_backup_and_invoke(self):
        result=adopt(payload())
        self.assertEqual(core.validate({'state':result['state']})['state'],result['state'])
        serialized=core.invoke('preview',json.dumps(payload()))
        self.assertIn('rows',json.loads(serialized))
        self.assertIn('error',json.loads(core.invoke('unknown','{}')))
        damaged=deepcopy(result['state'])
        batch=damaged['bank_adoption']['batches'][0]
        batch['after']['entries']['999']=batch['after']['entries'].pop('1')
        with self.assertRaisesRegex(ValueError,'referenz'):core.validate({'state':damaged})

    def test_preview_hash_binds_bank_cache_and_requires_explicit_choices(self):
        data=choose(payload(),action='new')
        data['account']['transactions'].append({**data['account']['transactions'][0],'amount':'-1.00'})
        with self.assertRaisesRegex(ValueError,'inzwischen'):core.apply(data)
        fresh=payload();report=core.preview(fresh)
        with self.assertRaisesRegex(ValueError,'ausdrücklich'):
            core.apply({**fresh,'expected_hash':report['state_hash'],'choices':[]})
        with self.assertRaisesRegex(ValueError,'inzwischen'):core.apply(fresh)

    def test_confirmed_categories_reused_only_when_unanimous_and_same_direction(self):
        first=adopt(choose(payload(amount='-4.00'),action='new',category='Shopping'))
        next_data=payload(first['state'],amount='-7.00')
        self.assertEqual(core.preview(next_data)['rows'][0]['category'],'Shopping')
        self.assertEqual(core.preview(payload(first['state'],amount='7.00'))['rows'][0]['category'],'Unkategorisiert')
        second=adopt(choose(next_data,action='new',category='Gehalt'))
        self.assertEqual(core.preview(payload(second['state'],amount='-8.00'))['rows'][0]['category'],'Unkategorisiert')
        # Unadopted historical entries are not automatic classification rules.
        historical=entry();historical['category']='Shopping';historical['merchant']='Synthetic bank party'
        self.assertEqual(core.preview(payload(state([historical]),amount='-8.00'))['rows'][0]['category'],'Unkategorisiert')

    def test_partial_identical_occurrences_require_review(self):
        data=payload(amount='-3.00');data['account']['transactions']*=2
        first=adopt(data)
        subset=payload(first['state'],amount='-3.00')
        row=core.preview(subset)['rows'][0]
        self.assertEqual(row['status'],'review');self.assertTrue(row['identity_ambiguous'])
        skipped=adopt(choose(subset,action='skip'))
        self.assertIsNone(skipped['batch']);self.assertEqual(len(skipped['state']['entries']),2)

    def test_source_tombstones_do_not_offer_unrelated_reused_id(self):
        first=adopt(payload(amount='-4.00'))
        later=deepcopy(first['state']);later['entries']=[entry(amount=100,payment='B')]
        report=core.preview(payload(later,amount='-4.00'))
        self.assertEqual(report['rows'][0]['status'],'duplicate')
        self.assertEqual(report['rows'][0]['duplicate_ids'],[])
        later['entries']=[]
        new=adopt(payload(later,amount='-8.00'))
        self.assertEqual(new['state']['entries'][0]['id'],2)

    def test_forged_journal_cannot_change_immutable_amount_or_invent_created_row(self):
        first=adopt(choose(payload(state([entry(amount=50000,payment='B')])),action='existing',existing_id=1,merchant='Reviewed'))
        damaged=deepcopy(first['state'])
        damaged['bank_adoption']['batches'][0]['before']['entries']['1']['amount']=999
        with self.assertRaisesRegex(ValueError,'Unzulässige'):core.validate({'state':damaged})
        damaged=deepcopy(first['state'])
        damaged['bank_adoption']['batches'][0]['before']['entries']['1']=None
        damaged['bank_adoption']['batches'][0]['created_count']=1
        with self.assertRaisesRegex(ValueError,'Bankquelle'):core.validate({'state':damaged})


if __name__ == '__main__':unittest.main()
