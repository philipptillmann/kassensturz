"""Synthetic cache-to-ledger browser acceptance. Never contacts a bank or builds."""
import json
import sys
import tempfile
import threading
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import app as ledger
import accounts
from server import create_app
from werkzeug.serving import make_server
from playwright.sync_api import sync_playwright


def run():
    previous = ledger.DB
    with tempfile.TemporaryDirectory(prefix='bank-adoption-browser-') as folder:
        ledger.DB = database = Path(folder)/'expenses.sqlite3'
        web = create_app(password='synthetic-adoption-browser', public_url='')
        accounts.configure_account(dict(name='Bank A', iban='', share_percent=100), database)
        accounts.configure_account(dict(name='Bank B', iban='', share_percent=50), database)
        with ledger.connect(database) as con:
            con.execute('CREATE TABLE IF NOT EXISTS fints_connections (id TEXT PRIMARY KEY, config TEXT NOT NULL, snapshot TEXT)')
            for key, amount, number in [('bank-a', '-50.00', '1'), ('bank-b', '50.00', '2')]:
                config = dict(label='Synthetic '+key, bank_code='12345678', endpoint='https://bank.example/fints', user_id='synthetic', customer_id='', product_id='synthetic', tan_medium='', read_mode='accounts')
                snapshot = dict(mode='accounts', updated_at='2026-01-30T12:00:00Z', start_date='2026-01-01', end_date='2026-01-30', accounts=[dict(iban='', account_number=number, transactions=[dict(booking_date='2026-01-12', date='2026-01-12', amount=amount, currency='EUR', description='Synthetic own transfer', counterparty='Synthetic account')])])
                con.execute('INSERT INTO fints_connections VALUES (?,?,?)', (key, json.dumps(config), json.dumps(snapshot)))
        http = make_server('127.0.0.1', 0, web, threaded=True)
        origin = 'http://127.0.0.1:'+str(http.server_port)
        threading.Thread(target=http.serve_forever, daemon=True).start()
        try:
            with sync_playwright() as playwright:
                browser = playwright.chromium.launch(executable_path='/usr/bin/chromium', headless=True, args=['--no-sandbox'])
                page = browser.new_page(viewport={'width':390, 'height':844})
                errors = []
                page.on('pageerror', lambda error: errors.append(str(error)))
                page.on('dialog', lambda dialog: dialog.accept())
                page.goto(origin+'/login')
                page.fill('#password', 'synthetic-adoption-browser')
                page.click('#submit')
                page.wait_for_url(origin+'/')
                page.click('[data-view="banking"]')
                card_a = page.locator('#bankingContent article').filter(has=page.get_by_role('heading', name='Synthetic bank-a', exact=True))
                card_a.get_by_role('button', name='Umsätze übernehmen', exact=True).click()
                dialog = page.locator('#bankAdoptionDialog')
                dialog.get_by_label('Bankkonto in Kassensturz', exact=True).select_option('Bank A')
                dialog.get_by_role('button', name='Vorschau prüfen', exact=True).click()
                details = dialog.locator('details').first
                details.locator('summary').click()
                details.get_by_label('Händler / Beschreibung', exact=True).fill('Before counterpart adoption')
                details.get_by_label('Notizen (optional)', exact=True).fill('Before counterpart note')
                details.get_by_label('Kategorie', exact=True).select_option('Freizeit')
                assert not page.evaluate("fetch('/api/data').then(r=>r.json()).then(d=>d.transactions.length)")
                assert page.evaluate('document.documentElement.scrollWidth <= innerWidth'), 'mobile page overflow before adoption'
                assert dialog.evaluate('(d)=>d.scrollWidth<=d.clientWidth'), 'mobile adoption dialog overflow'
                dialog.get_by_role('button', name='Geprüfte Umsätze übernehmen', exact=True).click()
                page.wait_for_function("!document.querySelector('#bankAdoptionDialog')")
                with ledger.connect(database) as con:
                    before = dict(con.execute('SELECT * FROM transactions').fetchone())
                assert before['payment_method']=='Bank A' and before['merchant']=='Before counterpart adoption'
                # A repeat download is acknowledged and cannot create another row.
                card_a = page.locator('#bankingContent article').filter(has=page.get_by_role('heading', name='Synthetic bank-a', exact=True))
                card_a.get_by_role('button', name='Umsätze übernehmen', exact=True).click()
                dialog = page.locator('#bankAdoptionDialog')
                assert dialog.get_by_label('Bankkonto in Kassensturz', exact=True).input_value()=='Bank A'
                dialog.get_by_role('button', name='Vorschau prüfen', exact=True).click()
                dialog.get_by_text('bereits vorhanden', exact=False).first.wait_for()
                assert dialog.get_by_role('button', name='Geprüfte Umsätze übernehmen', exact=True).is_disabled()
                dialog.get_by_role('button', name='Abbrechen', exact=True).click()
                # The second bank credit requires an explicit classification and old counterpart.
                card_b = page.locator('#bankingContent article').filter(has=page.get_by_role('heading', name='Synthetic bank-b', exact=True))
                card_b.get_by_role('button', name='Umsätze übernehmen', exact=True).click()
                dialog = page.locator('#bankAdoptionDialog')
                dialog.get_by_label('Bankkonto in Kassensturz', exact=True).select_option('Bank B')
                dialog.get_by_role('button', name='Vorschau prüfen', exact=True).click()
                adopt = dialog.get_by_role('button', name='Geprüfte Umsätze übernehmen', exact=True)
                assert adopt.is_disabled()
                details = dialog.locator('details').first
                details.locator('summary').click()
                details.get_by_label('Übernahmeaktion', exact=True).select_option('new')
                details.get_by_label('Buchungstyp', exact=True).select_option('transfer')
                assert adopt.is_disabled()
                details.get_by_label('Vorhandene Gegenbuchung', exact=True).select_option(str(before['id']))
                details.get_by_label('Text der vorhandenen Gegenbuchung', exact=True).fill('Edited during Bank B adoption')
                details.get_by_label('Notizen der vorhandenen Gegenbuchung', exact=True).fill('Edited prior text during adoption')
                assert dialog.evaluate('(d)=>d.scrollWidth<=d.clientWidth'), 'mobile transfer-review overflow'
                adopt.click()
                page.wait_for_function("!document.querySelector('#bankAdoptionDialog')")
                data = page.evaluate("fetch('/api/data').then(r=>r.json())")
                assert len(data['transactions'])==2 and len(data['transfer_links'])==1
                assert all(row['internal_transfer'] for row in data['transactions'])
                with ledger.connect(database) as con:
                    assert con.execute('SELECT merchant FROM transactions WHERE id=?', (before['id'],)).fetchone()[0]=='Edited during Bank B adoption'
                # History is newest first. Undo removes Bank B and restores Bank A exactly.
                history = page.locator('#bankingContent article').filter(has=page.get_by_role('heading', name='Übernahmeverlauf', exact=True))
                history.get_by_role('button', name='Übernahme rückgängig machen', exact=True).first.click()
                page.get_by_text('Rückgängig gemacht', exact=True).wait_for()
                with ledger.connect(database) as con:
                    restored = [dict(row) for row in con.execute('SELECT * FROM transactions')]
                    assert restored==[before]
                    assert con.execute('SELECT count(*) FROM transfer_links').fetchone()[0]==0
                page.reload();page.click('[data-view="banking"]')
                page.get_by_text('Rückgängig gemacht', exact=True).wait_for()
                assert page.evaluate('document.documentElement.scrollWidth <= innerWidth'), 'mobile history overflow'
                # Demo does not expose private imports or their history.
                page.select_option('#dataset', 'demo')
                page.get_by_text('Live-Bankabrufe sind im Demo-Datensatz deaktiviert.', exact=True).wait_for()
                assert not page.get_by_role('heading', name='Übernahmeverlauf', exact=True).count()
                assert not errors, errors
                browser.close()
                print('Bank adoption browser check passed: reviewed expense, persisted mapping, repeat duplicate, explicit credit/transfer, prior text edits, effective linking, persisted undo and Demo isolation at 390px without overflow.')
        finally:
            http.shutdown()
            ledger.DB = previous


if __name__=='__main__':
    run()
