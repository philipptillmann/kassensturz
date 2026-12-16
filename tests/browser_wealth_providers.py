"""Synthetic provider imports, no provider/bank network access."""
import io
import sys
import tempfile
import threading
from pathlib import Path
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
import app as ledger
from server import create_app
from werkzeug.serving import make_server
from playwright.sync_api import sync_playwright
from PIL import Image,ImageDraw,ImageFont
from test_wealth_providers import CSV


def run():
    previous=ledger.DB
    with tempfile.TemporaryDirectory() as folder:
        ledger.DB=Path(folder)/'expenses.sqlite3';web=create_app(password='synthetic-provider-browser',public_url='')
        http=make_server('127.0.0.1',0,web,threaded=True);origin='http://127.0.0.1:'+str(http.server_port)
        threading.Thread(target=http.serve_forever,daemon=True).start()
        try:
            with sync_playwright() as playwright:
                browser=playwright.chromium.launch(executable_path='/usr/bin/chromium',headless=True,args=['--no-sandbox'])
                page=browser.new_page(viewport={'width':390,'height':844});errors=[];page.on('pageerror',lambda e:errors.append(str(e)))
                page.goto(origin+'/login');page.fill('#password','synthetic-provider-browser');page.click('#submit');page.wait_for_url(origin+'/')
                page.click('[data-view="wealth"]');page.click('#wealthProviders')
                dialog=page.locator('dialog[open]')
                dialog.get_by_label('Anlagename',exact=True).fill('Synthetic Smartbroker')
                dialog.get_by_label('Bestandsdatum',exact=True).fill('2026-01-31')
                dialog.locator('input[type="file"]').set_input_files({'name':'synthetic.csv','mimeType':'text/csv','buffer':CSV.encode()})
                dialog.get_by_label('Wertpapiername',exact=True).wait_for()
                dialog.get_by_role('checkbox').check()
                dialog.get_by_role('button',name='Vorschau prüfen',exact=True).click()
                dialog.get_by_role('button',name='Bestand übernehmen',exact=True).click()
                page.wait_for_function("() => !document.querySelector('dialog[open]')")
                page.get_by_text('Synthetic Smartbroker',exact=True).first.wait_for()
                data=page.evaluate("fetch('/api/data').then(r=>r.json())")
                assert len(data['wealth']['assets'])==1 and not data['transactions']
                assert data['wealth']['assets'][0]['positions'][0]['units']==2500000
                # Explicit named insurer with local PDF OCR and human-reviewed amount/date.
                page.click('#wealthProviders');dialog=page.locator('dialog[open]');dialog.get_by_label('Anbieter',exact=True).select_option('allianz')
                dialog.get_by_label('Anlagename',exact=True).fill('Synthetic policy')
                dialog.get_by_label('Bestandsdatum',exact=True).fill('2026-01-31')
                image=Image.new('RGB',(1400,900),'white');draw=ImageDraw.Draw(image);font=ImageFont.truetype('/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf',44)
                draw.text((60,60),'Synthetic policy statement\nStand: 31.01.2026\nRueckkaufswert: 1234,56 EUR',font=font,fill='black')
                stream=io.BytesIO();image.save(stream,format='PDF');image.close()
                dialog.locator('input[type="file"]').set_input_files({'name':'synthetic-policy.pdf','mimeType':'application/pdf','buffer':stream.getvalue()})
                dialog.locator('textarea').wait_for(state='visible');assert '1234' in dialog.locator('textarea').input_value()
                dialog.get_by_label('Bestandswert in EUR',exact=True).fill('1.234,56');dialog.get_by_role('checkbox').check()
                dialog.get_by_role('button',name='Vorschau prüfen',exact=True).click();dialog.get_by_role('button',name='Bestand übernehmen',exact=True).click()
                page.wait_for_function("() => !document.querySelector('dialog[open]')")
                data=page.evaluate("fetch('/api/data').then(r=>r.json())")
                assert len(data['wealth']['assets'])==2 and not data['wealth']['events'] and not data['transactions']
                policy=next(a for a in data['wealth']['assets'] if a['name']=='Synthetic policy')
                assert policy['provider']['id']=='allianz' and policy['snapshots'][0]['value']==123456
                assert policy['provider']['valuation']=='surrender'
                # Other named providers are available, not advertised as live connectors.
                page.click('#wealthProviders');dialog=page.locator('dialog[open]')
                for key in ['wuestenrot','alte_leipziger']:
                    dialog.get_by_label('Anbieter',exact=True).select_option(key)
                    assert 'Kein freigegebener Direktkonnektor' in dialog.inner_text()
                dialog.get_by_role('button',name='Schließen',exact=True).click()
                assert not errors,errors
                browser.close();print('Provider browser check passed: Smartbroker CSV, Allianz PDF OCR/review, Wüstenrot/Alte Leipziger choices, no duplicate ledger income/expense.')
        finally:http.shutdown();ledger.DB=previous


if __name__=='__main__':run()
