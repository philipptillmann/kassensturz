"""Shared, standalone FinTS reader. No payment API; no disk storage or logging of PIN/TAN."""
import base64
import datetime as dt
from decimal import Decimal
import ipaddress
import json
import logging
import re
import secrets
import socket
import threading
import time
from urllib.parse import urlsplit

from defusedxml import ElementTree as XML
from fints.client import FinTS3PinTanClient, NeedTANResponse, FinTSOperations
from fints.connection import FinTSHTTPSConnection
from fints.exceptions import FinTSUnsupportedOperation
from fints.formals import SupportedMessageTypes, BankIdentifier
from fints.models import SEPAAccount
from fints.segments.depot import HKWPD5, HKWPD6
from fints.segments.saldo import HKSAL5, HKSAL6, HKSAL7
from fints.utils import MT535_Miniparser
from fints.segments.statement import HKCAZ1
import requests

# Never log bank messages, account identifiers, challenges or credentials.
for name in ('fints', 'fints.connection', 'fints.client', 'fints.dialog', 'mt940', 'mt940.tags'):
    logging.getLogger(name).disabled = True

ALLOWED_SEGMENTS = frozenset('HNHBK HNHBS HNVSK HNVSD HNSHK HNSHA HKIDN HKVVB HKSYN HKEND HKTAN HKSPA HKSAL HKKAZ HKCAZ HKWPD'.split())
MAX_AGE = 900


def configuration(data):
    fields = ('label', 'bank_code', 'endpoint', 'user_id', 'customer_id', 'product_id', 'tan_medium', 'read_mode', 'account_number')
    if not isinstance(data, dict) or set(data)-set(fields):
        raise ValueError('Ungültige FinTS-Einstellungen.')
    out = {}
    for key in fields:
        value = data.get(key, 'accounts' if key=='read_mode' else '')
        if not isinstance(value, str) or len(value) > (500 if key == 'endpoint' else 120):
            raise ValueError('Ungültige FinTS-Einstellungen.')
        out[key] = value.strip()
    if not out['label'] or not out['user_id'] or not re.fullmatch(r'\d{8}', out['bank_code']):
        raise ValueError('Name, achtstellige BLZ und Benutzerkennung sind erforderlich.')
    if out['read_mode'] not in ('accounts','holdings','balance') or out['account_number'] and not re.fullmatch(r'[A-Za-z0-9]{1,34}',out['account_number']):
        raise ValueError('Abrufart oder Konto-/Depotnummer ist ungültig.')
    parsed = urlsplit(out['endpoint'])
    if (parsed.scheme != 'https' or not parsed.hostname or parsed.username or parsed.password or
            parsed.port not in (None, 443) or parsed.fragment or parsed.query or
            not re.fullmatch(r'[A-Za-z0-9.-]+', parsed.hostname)):
        raise ValueError('FinTS benötigt eine HTTPS-Bankadresse ohne Zugangsdaten, Parameter oder Sonderport.')
    if out['product_id'] and not re.fullmatch(r'[A-Za-z0-9]{1,25}', out['product_id']):
        raise ValueError('Ungültige FinTS-Produktregistrierung.')
    return out


def public_host(host):
    addresses = socket.getaddrinfo(host, 443, type=socket.SOCK_STREAM)
    if not addresses or any(not ipaddress.ip_address(row[4][0]).is_global for row in addresses):
        raise ValueError('Die FinTS-Bankadresse muss öffentlich erreichbar sein.')


class ReadSession(requests.Session):
    def __init__(self):
        super().__init__()
        self.total_bytes = 0

    def request(self, method, url, **kwargs):
        # Never follow a redirect with signed bank messages and credentials.
        kwargs.update(timeout=(10, 45), allow_redirects=False, stream=True)
        public_host(urlsplit(url).hostname)
        response = super().request(method, url, **kwargs)
        content = bytearray()
        try:
            for chunk in response.iter_content(65536):
                content.extend(chunk)
                self.total_bytes += len(chunk)
                if len(content) > 8_000_000 or self.total_bytes > 32_000_000:
                    raise ValueError('FinTS-Bankantwort ist zu groß.')
            response._content = bytes(content)
            response._content_consumed = True
            return response
        finally:
            response.close()


class ReadConnection(FinTSHTTPSConnection):
    def __init__(self, url):
        super().__init__(url)
        self.session.close()
        self.session = ReadSession()
        self.calls = 0

    def send(self, message):
        self.calls += 1
        if self.calls > 200:
            raise ValueError('FinTS-Abruf ist zu groß. Bitte kürzeren Zeitraum wählen.')
        # Inspect recursively, including signed/encrypted envelope containers.
        if any(segment.header.type not in ALLOWED_SEGMENTS or
               segment.header.type == 'HKTAN' and getattr(segment, 'segment_type', None) not in (None, '', 'HKIDN', 'HKSPA', 'HKSAL', 'HKKAZ', 'HKCAZ', 'HKWPD')
               for segment in message.find_segments()):
            raise ValueError('FinTS erlaubt hier ausschließlich lesende Geschäftsvorfälle.')
        return super().send(message)


class ReaderClient(FinTS3PinTanClient):
    def get_balance(self, account):
        # Upstream KTI1 conversion omits national account identifiers without IBAN.
        with self._get_dialog() as dialog:
            command=self._find_highest_supported_command(HKSAL5,HKSAL6,HKSAL7)
            account_type=command._fields['account'].type
            target=account_type.from_sepa_account(account)
            if not account.iban and 'bank_identifier' in target._fields:
                target.account_number=account.accountnumber
                target.subaccount_number=account.subaccount
                target.bank_identifier=BankIdentifier('280',account.blz)
            return self._send_with_possible_retry(dialog,command(account=target,all_accounts=False),self._get_balance)

    def get_holdings(self, account):
        # Parse in the touchdown response processor, so TAN continuation also parses MT535.
        with self._get_dialog() as dialog:
            command=self._find_highest_supported_command(HKWPD5,HKWPD6)
            return self._fetch_with_touchdowns(dialog,
                lambda touchdown:command(account=command._fields['account'].type.from_sepa_account(account),touchdown_point=touchdown),
                parse_holdings_responses,'HIWPD')

    def get_transactions_xml(self, account, start_date=None, end_date=None):
        # Upstream 4.2 advertises only legacy CAMT .02. Also accept modern .08.
        with self._get_dialog() as dialog:
            command = self._find_highest_supported_command(HKCAZ1)
            return self._fetch_with_touchdowns(dialog,
                lambda touchdown: command(account=command._fields['account'].type.from_sepa_account(account),
                    all_accounts=False, date_start=start_date, date_end=end_date, touchdown_point=touchdown,
                    supported_camt_messages=SupportedMessageTypes([
                        'urn:iso:std:iso:20022:tech:xsd:camt.052.001.08',
                        'urn:iso:std:iso:20022:tech:xsd:camt.052.001.02'])),
                self._response_handler_get_transactions_xml, 'HICAZ')


def parse_holdings_responses(responses):
    positions=[]
    parser=MT535_Miniparser()
    for response in responses:
        raw=response.holdings.decode('iso-8859-1') if isinstance(response.holdings,bytes) else response.holdings
        clauses=[];current=''
        for line in str(raw).splitlines():
            if line.startswith(':'):
                if current:clauses.append(current)
                current=line
            elif line.startswith('-'):
                if current:clauses.append(current)
                current=''
            elif current:
                current+='|'+line
        if current:clauses.append(current)
        if sum(c==':16R:FIN' for c in clauses)!=sum(c==':16S:FIN' for c in clauses):
            raise ValueError('Unvollständige Depotaufstellung.')
        sections=parser.grab_financial_instrument_segments(clauses)
        for section in sections:
            item={}
            for clause in section:
                if clause.startswith(':35B:ISIN '):
                    parts=clause[len(':35B:ISIN '):].split('|')
                    item['isin']=parts[0].strip();item['name']=parts[-1].strip() if len(parts)>1 else parts[0].strip()
                match=re.fullmatch(r':93B::AGGR//UNIT/(\d+),(\d*)',clause)
                if match:item['units']=str(Decimal(match[1]+'.'+(match[2] or '0')))
                match=re.fullmatch(r':90B::MRKT//ACTU/([A-Z]{3})(\d+),(\d*)',clause)
                if match:item.update(currency=match[1],price=str(Decimal(match[2]+'.'+(match[3] or '0'))))
                match=re.fullmatch(r':98A::PRIC//(\d{8})',clause)
                if match:item['date']=dt.datetime.strptime(match[1],'%Y%m%d').date().isoformat()
                match=re.fullmatch(r':19A::HOLD//([A-Z]{3})(\d+),(\d*)',clause)
                if match:item.update(value_currency=match[1],market_value=str(Decimal(match[2]+'.'+(match[3] or '0'))))
            if not all(key in item for key in ('isin','name','units','currency','price','date')) or item.get('value_currency',item['currency'])!=item['currency']:
                raise ValueError('Depotnotierung unvollständig, nominal oder währungsübergreifend. Bitte geprüften Dateiimport verwenden.')
            positions.append(item)
            if len(positions)>1000:raise ValueError('Zu viele Depotpositionen.')
    return positions


def client_for(config, pin):
    client = ReaderClient(config['bank_code'], config['user_id'], pin, config['endpoint'],
        customer_id=config['customer_id'] or None, product_id=config['product_id'], product_version='1.5.0')
    client.connection.session.close()
    client.connection = ReadConnection(config['endpoint'])
    return client


def currency_code(value):
    if not isinstance(value, str) or not re.fullmatch(r'[A-Z]{3}', value):
        raise ValueError('Ungültige Bankwährung.')
    return value


def number(value):
    value = Decimal(str(value))
    if not value.is_finite() or abs(value) > Decimal('1e15'):
        raise ValueError('Ungültiger Bankbetrag.')
    return str(value)


def date_text(value):
    if isinstance(value, dt.datetime):
        value = value.date()
    if isinstance(value, dt.date):
        return value.isoformat()
    return dt.date.fromisoformat(str(value)[:10]).isoformat()


def mt_rows(rows, currency):
    result = []
    for row in rows:
        data = row.data
        amount = data['amount']
        result.append(dict(date=date_text(data['date']), booking_date=date_text(data.get('entry_date') or data['date']),
            amount=number(amount.amount), currency=currency_code(amount.currency or currency),
            description=str(data.get('purpose') or data.get('transaction_details') or '')[:4000],
            counterparty=str(data.get('applicant_name') or '')[:250],
            counterparty_iban=str(data.get('applicant_iban') or data.get('gvc_applicant_iban') or '')[:42],
            bank_reference=str(data.get('bank_reference') or '')[:250]))
    return result


def camt_rows(streams):
    """Booked CAMT entries only; namespace-version independent and entities disabled."""
    result = []
    for stream in streams:
        if len(stream) > 8_000_000:
            raise ValueError('Bankantwort ist zu groß.')
        root = XML.fromstring(stream)
        def text(node, path, default=''):
            found = node.find(path)
            return found.text if found is not None and found.text else default
        for entry in root.findall('.//{*}Ntry'):
            status = text(entry, '{*}Sts/{*}Cd', text(entry, '{*}Sts'))
            if status and status != 'BOOK':
                continue
            amount = entry.find('{*}Amt')
            if amount is None:
                raise ValueError('Ungültige Bankantwort.')
            direction = text(entry, '{*}CdtDbtInd')
            if direction not in ('DBIT','CRDT'):
                raise ValueError('Ungültige Bankantwort.')
            sign = -1 if direction == 'DBIT' else 1
            date = text(entry, '{*}BookgDt/{*}Dt', text(entry, '{*}BookgDt/{*}DtTm'))
            # Keep one bank entry intact; don't duplicate its amount for batch details.
            notes = [n.text for n in entry.findall('.//{*}Ustrd') if n.text]
            names = [n.text for n in entry.findall('.//{*}RltdPties//{*}Nm') if n.text]
            party = 'CdtrAcct' if direction == 'DBIT' else 'DbtrAcct'
            ibans = {n.text for n in entry.findall('.//{*}RltdPties/{*}'+party+'/{*}Id/{*}IBAN') if n.text}
            # Entry-level references only: detail-level IDs may belong to a batched payment.
            reference = text(entry, '{*}AcctSvcrRef')
            result.append(dict(date=date_text(date), booking_date=date_text(date), amount=number(Decimal(amount.text)*sign),
                currency=currency_code(amount.attrib['Ccy']), description=' · '.join(notes)[:4000], counterparty=' · '.join(names)[:250],
                counterparty_iban=next(iter(ibans))[:42] if len(ibans)==1 else '', bank_reference=reference[:250]))
    return result


class Cancelled(Exception):
    pass


class Job:
    def __init__(self, owner, connection_id):
        self.id = secrets.token_urlsafe(24)
        self.owner, self.connection_id = owner, connection_id
        self.created = time.monotonic()
        self.condition = threading.Condition()
        self.state = {'state': 'working'}
        self.answer_value = None
        self.cancelled = False
        self.round = 0
        self.last_answer = 0

    def check(self):
        if self.cancelled or time.monotonic()-self.created > MAX_AGE:
            raise Cancelled()

    def ask(self, state):
        with self.condition:
            self.check()
            self.round += 1
            self.answer_value = None
            self.state = {**state, 'prompt_id': self.round}
            ready = self.condition.wait_for(lambda: self.answer_value is not None or self.cancelled, timeout=300)
            self.check()
            if not ready:
                raise Cancelled()
            answer = self.answer_value
            self.answer_value = None
            self.state = {'state': 'working'}
            return answer

    def answer(self, data):
        with self.condition:
            self.check()
            if self.state['state'] not in ('method', 'tan') or data.get('prompt_id') != self.round or self.answer_value is not None:
                raise ValueError('Freigabe ist nicht mehr aktuell.')
            value = data.get('value', '')
            if not isinstance(value, str) or len(value) > 128:
                raise ValueError('Ungültige Freigabe.')
            if self.state['state'] == 'method':
                if value not in self.state['choices']:
                    raise ValueError('Ungültiges TAN-Verfahren.')
            elif self.state.get('decoupled'):
                if time.monotonic()-self.last_answer < 5:
                    raise ValueError('Bitte fünf Sekunden bis zur nächsten Freigabeprüfung warten.')
            elif not value.strip():
                raise ValueError('Bitte TAN eingeben.')
            self.last_answer = time.monotonic()
            self.answer_value = value
            self.state = {'state': 'working'}
            self.condition.notify_all()

    def cancel(self):
        with self.condition:
            self.cancelled = True
            self.condition.notify_all()

    def finish_tan(self, client, result):
        attempts = 0
        while isinstance(result, NeedTANResponse):
            self.check()
            attempts += 1
            if attempts > 30:
                raise ValueError('Zu viele Freigabeversuche.')
            challenge = {'state': 'tan', 'text': str(result.challenge or '')[:8000], 'decoupled': bool(result.decoupled)}
            matrix = result.challenge_matrix
            if matrix and matrix[0] in ('image/png', 'image/jpeg') and len(matrix[1]) <= 200_000:
                challenge['image'] = 'data:' + matrix[0] + ';base64,' + base64.b64encode(matrix[1]).decode('ascii')
            if result.challenge_hhduc:
                challenge['flicker_code'] = str(result.challenge_hhduc)[:2000]
            result = client.send_tan(result, self.ask(challenge))
        return result

    def read_wealth(self, client, config):
        info=client.get_information()
        op=FinTSOperations.GET_HOLDINGS if config['read_mode']=='holdings' else FinTSOperations.GET_BALANCE
        candidates=info.get('accounts',[])
        wanted=config['account_number']
        if wanted:
            chosen=[a for a in candidates if wanted in (a.get('account_number'),a.get('iban'))]
            if not chosen:chosen=[dict(account_number=wanted,iban='',subaccount_number='',product_name='')]
        else:
            chosen=[a for a in candidates if a.get('supported_operations',{}).get(op)]
        if not 1<=len(chosen)<=20:
            raise ValueError('Keine passenden FinTS-Bestände. Gegebenenfalls Konto-/Depotnummer angeben oder Dateiimport verwenden.')
        result=[]
        for data in chosen:
            self.check()
            identifier=data.get('bank_identifier')
            bank_code=getattr(identifier,'bank_code',None) or config['bank_code']
            account=SEPAAccount(data.get('iban') or '',data.get('bic') or '',data['account_number'],data.get('subaccount_number') or '',bank_code)
            item=dict(iban=account.iban,account_number=account.accountnumber,product_name=data.get('product_name') or '',transactions=[])
            if config['read_mode']=='holdings':
                holdings=self.finish_tan(client,client.get_holdings(account))
                if not isinstance(holdings,list) or len(holdings)>1000:raise ValueError('Ungültiger Depotbestand.')
                item.update(holdings=holdings,balance=None)
            else:
                balance=self.finish_tan(client,client.get_balance(account))
                if balance is None:raise ValueError('Kein gebuchter Kontostand verfügbar.')
                item.update(balance=dict(amount=number(balance.amount.amount),currency=currency_code(balance.amount.currency),date=date_text(balance.date)))
            result.append(item)
        return result

    def run(self, config, pin, start, end, factory, save):
        client = None
        try:
            client = factory(config, pin)
            pin = None
            client.fetch_tan_mechanisms()
            choices = {str(code): str(getattr(method, 'name', code)) for code, method in client.get_tan_mechanisms().items() if str(code) != '999'}
            if choices:
                selected = next(iter(choices)) if len(choices) == 1 else self.ask({'state':'method', 'choices':choices})
                client.set_tan_mechanism(selected)
            if config['tan_medium']:
                client.set_tan_medium(config['tan_medium'])
            with client:
                if client.init_tan_response:
                    self.finish_tan(client, client.init_tan_response)
                if config['read_mode']=='accounts':
                    accounts = self.finish_tan(client, client.get_sepa_accounts())
                    if not 1 <= len(accounts) <= 20:
                        raise ValueError('Keine Konten oder zu viele Konten erhalten.')
                    result = []
                    for account in accounts:
                        self.check()
                        balance = self.finish_tan(client, client.get_balance(account))
                        if balance is None:
                            raise ValueError('Kein gebuchter Kontostand verfügbar.')
                        try:
                            transactions = self.finish_tan(client, client.get_transactions(account, start_date=start, end_date=end, include_pending=False))
                            rows = mt_rows(transactions, balance.amount.currency)
                        except FinTSUnsupportedOperation:
                            booked, _pending = self.finish_tan(client, client.get_transactions_xml(account, start_date=start, end_date=end))
                            rows = camt_rows(booked)
                        rows = [r for r in rows if start.isoformat() <= r['booking_date'] <= end.isoformat()]
                        if sum(len(a['transactions']) for a in result) + len(rows) > 10000:
                            raise ValueError('Zu viele Umsätze. Bitte einen kürzeren Zeitraum wählen.')
                        result.append(dict(iban=account.iban, bic=account.bic, account_number=account.accountnumber,
                            balance=dict(amount=number(balance.amount.amount), currency=currency_code(balance.amount.currency), date=date_text(balance.date)), transactions=rows))
                else:
                    result=self.read_wealth(client,config)
            snapshot = dict(mode=config['read_mode'],as_of=dt.date.today().isoformat(),updated_at=dt.datetime.now(dt.timezone.utc).isoformat(), start_date=start.isoformat(), end_date=end.isoformat(), accounts=result)
            if len(json.dumps(snapshot).encode('utf-8')) > 8_000_000:
                raise ValueError('FinTS-Abruf ist zu groß. Bitte kürzeren Zeitraum wählen.')
            with self.condition:
                self.check()
                save(snapshot)
                self.state = {'state':'done', 'snapshot':snapshot}
        except Cancelled:
            with self.condition:
                self.state = {'state':'cancelled'}
        except Exception:
            # Bank/library exceptions may contain credentials or complete messages.
            with self.condition:
                self.state = {'state':'error', 'error':'FinTS-Abruf fehlgeschlagen. Zugangsdaten, Bankunterstützung und TAN-Freigabe prüfen.'}
        finally:
            pin = None
            if client is not None:
                client.connection.session.close()
                client.pin = None
                client._pending_tan = None


class Manager:
    def __init__(self, factory=client_for):
        self.jobs, self.lock, self.factory = {}, threading.Lock(), factory

    def start(self, owner, connection_id, config, pin, start_date, end_date, save=lambda snapshot: None):
        config = configuration(config)
        if not config['product_id']:
            raise ValueError('FinTS-Produktregistrierung fehlt.')
        if not isinstance(pin, str) or not 1 <= len(pin) <= 128:
            raise ValueError('Bitte Bank-PIN eingeben.')
        start, end = dt.date.fromisoformat(start_date), dt.date.fromisoformat(end_date)
        if start > end or (end-start).days > 366 or end > dt.date.today():
            raise ValueError('FinTS-Zeitraum: maximal 366 Tage bis heute.')
        with self.lock:
            for key, job in list(self.jobs.items()):
                if time.monotonic()-job.created > MAX_AGE:
                    job.cancel()
                    del self.jobs[key]
            if len(self.jobs) >= 16 or sum(j.state['state'] in ('working','method','tan') for j in self.jobs.values()) >= 4:
                raise ValueError('Zu viele FinTS-Abrufe. Bitte später erneut versuchen.')
            if any(j.owner == owner and j.connection_id == connection_id and j.state['state'] in ('working','method','tan') for j in self.jobs.values()):
                raise ValueError('Für diese Bank läuft bereits ein Abruf.')
            job = Job(owner, connection_id)
            self.jobs[job.id] = job
        threading.Thread(target=job.run, args=(config,pin,start,end,self.factory,save), daemon=True).start()
        return job.id

    def get(self, owner, key):
        with self.lock:
            job = self.jobs.get(key)
        if job is None or job.owner != owner:
            raise ValueError('FinTS-Abruf nicht gefunden.')
        if time.monotonic()-job.created > MAX_AGE:
            job.cancel()
            raise ValueError('FinTS-Abruf ist abgelaufen.')
        return job
