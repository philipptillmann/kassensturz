"""Synthetic end-to-end bank UI check. No bank/network provider calls."""
import os
import sys
import tempfile
import threading
from pathlib import Path
from unittest.mock import patch

sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
from test_fints import FakeClient
from fints.client import NeedTANResponse
from types import SimpleNamespace as NS
import app as ledger
from server import create_app
from werkzeug.serving import make_server
from playwright.sync_api import sync_playwright


class Challenge(NeedTANResponse):
    def __init__(self):
        self.challenge='Synthetic approval <script>not executable</script>'
        self.decoupled=False;self.challenge_matrix=None;self.challenge_hhduc=None


class Bank(FakeClient):
    def get_tan_mechanisms(self):return {'900':NS(name='Synthetic method A'),'901':NS(name='Synthetic method B')}
    def set_tan_mechanism(self,code):pass
    def get_sepa_accounts(self):return Challenge()
    def send_tan(self,challenge,tan):
        assert tan=='123456'
        return super().get_sepa_accounts()


def run():
    old=ledger.DB
    with tempfile.TemporaryDirectory() as folder, patch.dict(os.environ,{'FINTS_ALLOWED_HOSTS':'bank.example'}):
        ledger.DB=Path(folder)/'expenses.sqlite3'
        web=create_app(password='synthetic-browser-password',public_url='')
        web.extensions['fints_manager'].factory=lambda config,pin:Bank()
        http=make_server('127.0.0.1',0,web,threaded=True)
        origin='http://127.0.0.1:'+str(http.server_port)
        threading.Thread(target=http.serve_forever,daemon=True).start()
        try:
            with sync_playwright() as playwright:
                browser=playwright.chromium.launch(executable_path='/usr/bin/chromium',headless=True,args=['--no-sandbox'])
                page=browser.new_page(viewport={'width':390,'height':844});errors=[]
                page.on('pageerror',lambda error:errors.append(str(error)))
                page.goto(origin+'/login');page.select_option('#language','en');page.wait_for_load_state('networkidle')
                page.fill('#password','synthetic-browser-password');page.click('#submit');page.wait_for_url(origin+'/')
                page.click('[data-view="banking"]');page.get_by_role('button',name='Add bank connection').click()
                dialog=page.locator('dialog[open]')
                for name,value in [('Name','Synthetic bank'),('Bank code (BLZ)','12345678'),('FinTS endpoint (HTTPS)','https://bank.example/fints'),('Bank user ID','synthetic-user'),('Product registration (or server default)','SYNTHETICREGISTRATION')]:
                    dialog.get_by_label(name,exact=True).fill(value)
                dialog.get_by_role('button',name='Save',exact=True).click()
                page.locator('#bankingContent').get_by_role('button',name='Download',exact=True).click()
                dialog=page.locator('dialog[open]')
                dialog.get_by_label('From',exact=True).fill('2026-01-01');dialog.get_by_label('To',exact=True).fill('2026-01-31')
                dialog.get_by_label('Bank PIN',exact=True).fill('SYNTHETIC-PIN')
                dialog.get_by_role('button',name='Download',exact=True).click()
                dialog.get_by_role('combobox').select_option('901')
                dialog.get_by_role('button',name='Confirm',exact=True).click()
                dialog.get_by_label('TAN',exact=True).wait_for()
                page.reload();page.click('[data-view="banking"]')
                page.get_by_role('button',name='Resume download',exact=True).click()
                dialog=page.locator('dialog[open]')
                dialog.get_by_label('TAN',exact=True).fill('123456')
                assert '<script>not executable</script>' in dialog.inner_text()
                assert not dialog.locator('script').count()
                dialog.get_by_role('button',name='Confirm',exact=True).click()
                page.wait_for_function("() => !document.querySelector('dialog[open]')")
                page.get_by_text('DE-SYNTHETIC-1',exact=True).wait_for()
                page.get_by_text('DE-SYNTHETIC-2',exact=True).wait_for()
                summaries=page.locator('#bankingContent summary')
                assert summaries.count()==2
                summaries.first.click()
                page.get_by_text(' · Demo · Synthetic expense',exact=True).first.wait_for()
                page.reload();page.click('[data-view="banking"]')
                page.get_by_text('DE-SYNTHETIC-1',exact=True).wait_for()
                listing=page.evaluate("fetch('/api/fints/connections').then(r=>r.json())")
                assert 'SYNTHETIC-PIN' not in str(listing)
                assert not page.evaluate("fetch('/api/data').then(r=>r.json()).then(d=>d.transactions.length)")
                page.select_option('#dataset','demo')
                page.get_by_text('Live bank downloads are disabled in the Demo dataset.',exact=True).wait_for()
                assert not page.get_by_text('DE-SYNTHETIC-1',exact=True).count()
                assert not errors,errors
                browser.close()
                print('FinTS browser check passed: multi-account display, method/TAN approval, cache reload, no PIN retention, no ledger changes and Demo isolation.')
        finally:
            http.shutdown();ledger.DB=old


if __name__=='__main__':run()
