"""Pure reviewed FinTS-to-ledger adoption and scoped, conflict-safe undo.

No network, database or credentials. Both platform adapters supply a consistent
private-dataset snapshot and persist the returned state in one local transaction.
"""
from collections import Counter
from copy import deepcopy
from datetime import date, datetime, timezone
from decimal import Decimal, InvalidOperation
import hashlib
import json
import re
import uuid

MAX_ROWS = 10000
MAX_HISTORY_BYTES = 12_000_000
MAX_BATCHES = 1000


def _json(value):
    return json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(',', ':'), allow_nan=False)


def _hash(value):
    return hashlib.sha256(_json(value).encode()).hexdigest()


def _text(value, maximum=4000, empty=True):
    if not isinstance(value, str) or len(value) > maximum or '\x00' in value or (not empty and not value.strip()):
        raise ValueError('Ungültiger Text in der Bankübernahme.')
    return value.strip()


def _integer(value, low=1, high=2**53-1):
    if type(value) is not int or not low <= value <= high:
        raise ValueError('Ungültige Zahl in der Bankübernahme.')
    return value


def _day(value):
    value = _text(value, 10, False)
    if not re.fullmatch(r'\d{4}-\d{2}-\d{2}', value):
        raise ValueError('Ungültiges Buchungsdatum.')
    date.fromisoformat(value)
    return value


def _iban(value):
    return re.sub(r'\s+', '', _text(value or '', 64)).upper()


def account_key(account, bank_code=''):
    """Independent of local connection IDs, so recreating a profile is safe."""
    if not isinstance(account, dict):
        raise ValueError('Bankkonto fehlt.')
    iban = _iban(account.get('iban', ''))
    if iban:
        return 'iban:' + iban
    code = _text(str(bank_code), 20, False)
    number = _text(str(account.get('account_number', '')), 60, False)
    return 'national:' + code + ':' + number


def _adoption(state):
    return state.get('bank_adoption') or {'mappings': {}, 'sources': {}, 'batches': []}


def state_hash(state):
    """Exclude portable-archive timestamps, not concurrent financial changes."""
    return _hash({key: state.get(key) for key in ('entries', 'categories', 'accounts', 'payments',
        'transfers', 'ignored', 'wealth', 'bank_adoption')})


def _entry(row, categories=None):
    if not isinstance(row, dict):
        raise ValueError('Ungültige Buchung in der Übernahmehistorie.')
    _integer(row['id'])
    _day(row['date'])
    _text(row['merchant'], 4000, False)
    _integer(row['amount'], -(2**53-1), 2**53-1)
    category = _text(row['category'], 60, False)
    if categories is not None and category not in categories:
        raise ValueError('Kategorie fehlt. Übernahme bitte erneut prüfen.')
    _text(row.get('payment', ''), 60)
    _text(row.get('notes', ''), 10000)
    _text(row.get('group', ''), 100)
    _text(row.get('counterparty', ''), 64)
    if row.get('kind') not in ('expense', 'income') or row['kind'] == 'income' and row['amount'] > 0:
        raise ValueError('Ungültige Buchungsart.')
    if type(row.get('receipt', False)) is not bool:
        raise ValueError('Ungültige Belegangabe.')
    expected = row.get('expected_contribution')
    if expected is not None:
        _integer(expected, 0, 99999999999)
        if row['kind'] != 'expense' or row['amount'] >= 0:
            raise ValueError('Vereinbarter Beitrag nur bei Erstattungen.')
    key = row.get('import_key')
    if key is not None:
        _text(key, 512, False)
    parts = row.get('parts', [])
    if not isinstance(parts, list) or len(parts) > 2000:
        raise ValueError('Ungültige Positionen.')
    for part in parts:
        _text(part['name'], 4000, False)
        _integer(part['amount'], -(2**53-1), 2**53-1)
        _text(part['category'], 60, False)
        if part.get('group') is not None:
            _text(part['group'], 100)
        if 'id' in part:
            _integer(part['id'])
    if parts and sum(p['amount'] for p in parts) != row['amount']:
        raise ValueError('Positionssumme stimmt nicht mit Buchung überein.')
    return row


def _pair(pair, manual=False):
    if not isinstance(pair, dict):
        raise ValueError('Ungültige Umbuchung in der Übernahmehistorie.')
    _integer(pair['outgoing'])
    _integer(pair['incoming'])
    if pair['outgoing'] == pair['incoming']:
        raise ValueError('Ungültige Umbuchung.')
    if manual and pair.get('manual', 1) not in (0, 1):
        raise ValueError('Ungültige Umbuchungsfreigabe.')


def _validate_history(state):
    """Validate untrusted portable metadata without requiring an undo to be safe.

    Edits/deletions outside adoption may legitimately make older journals stale;
    their exact after-state is checked only when the user requests Undo.
    """
    history = _adoption(state)
    if not isinstance(history, dict) or set(history) != {'mappings', 'sources', 'batches'}:
        raise ValueError('Ungültige Bankübernahmehistorie.')
    if len(_json(history).encode()) > MAX_HISTORY_BYTES:
        raise ValueError('Bankübernahmehistorie ist zu groß.')
    mappings, sources, batches = history['mappings'], history['sources'], history['batches']
    if not isinstance(mappings, dict) or len(mappings) > 2000 or not isinstance(sources, dict) or len(sources) > 100000:
        raise ValueError('Zu viele Bankzuordnungen.')
    if not isinstance(batches, list) or len(batches) > MAX_BATCHES:
        raise ValueError('Zu viele Bankübernahmen.')
    for key, payment in mappings.items():
        _text(key, 120, False)
        _text(payment, 60, False)
    ids = set()
    for batch in batches:
        if not isinstance(batch, dict):
            raise ValueError('Ungültige Bankübernahme.')
        bid = _text(batch['id'], 64, False)
        if bid in ids:
            raise ValueError('Doppelte Bankübernahme.')
        ids.add(bid)
        for field in ('account_key', 'payment_method', 'bank_label', 'created_at'):
            _text(batch[field], 120, False)
        if batch.get('undone_at') is not None:
            _text(batch['undone_at'], 100, False)
        for field in ('created_count', 'updated_count', 'linked_count'):
            _integer(batch[field], 0, MAX_ROWS)
        for side in ('before', 'after'):
            section = batch[side]
            if not isinstance(section, dict) or set(section) != {'entries', 'transfers', 'ignored', 'mapping'}:
                raise ValueError('Ungültiger Änderungsverlauf.')
            rows = section['entries']
            if not isinstance(rows, dict) or len(rows) > 2 * MAX_ROWS:
                raise ValueError('Zu viele Änderungen.')
            for key, row in rows.items():
                if not re.fullmatch(r'[1-9]\d{0,15}', key):
                    raise ValueError('Ungültige Änderungsreferenz.')
                if row is not None:
                    _entry(row)
                    if row['id'] != int(key):
                        raise ValueError('Änderungsreferenz stimmt nicht.')
            for field in ('transfers', 'ignored'):
                pairs = section[field]
                if not isinstance(pairs, list) or len(pairs) > 2 * MAX_ROWS:
                    raise ValueError('Zu viele Umbuchungsänderungen.')
                for pair in pairs:
                    _pair(pair, field == 'transfers')
                    if not {str(pair['outgoing']), str(pair['incoming'])} & rows.keys():
                        raise ValueError('Umbuchungsänderung gehört nicht zur Übernahme.')
            if section['mapping'] is not None:
                _text(section['mapping'], 60, False)
        if batch['before']['entries'].keys() != batch['after']['entries'].keys():
            raise ValueError('Unvollständiger Änderungsverlauf.')
        created = 0
        for key, old in batch['before']['entries'].items():
            new = batch['after']['entries'][key]
            if new is None:
                raise ValueError('Eine Übernahme darf keine vorhandenen Buchungen löschen.')
            if old is None:
                created += 1
                source_key = (new.get('import_key') or '').removeprefix('bank-adoption:')
                if new.get('import_key') != 'bank-adoption:'+source_key or batch.get('sources', {}).get(source_key, {}).get('entry_id') != new['id']:
                    raise ValueError('Neue Buchung ohne passende Bankquelle.')
            else:
                for field in set(old) | set(new):
                    if field not in {'merchant', 'notes', 'category', 'kind', 'expected_contribution'} and old.get(field) != new.get(field):
                        raise ValueError('Unzulässige Änderung in der Übernahmehistorie.')
        if created != batch['created_count']:
            raise ValueError('Anzahl neuer Buchungen stimmt nicht.')
        if _pairset(batch['before']['ignored']) != _pairset(batch['after']['ignored']):
            raise ValueError('Unzulässige Ablehnungsänderung.')
        if batch['after']['mapping'] != batch['payment_method']:
            raise ValueError('Kontozuordnung stimmt nicht.')
        if not isinstance(batch['sources'], dict) or len(batch['sources']) > MAX_ROWS:
            raise ValueError('Ungültige Bankquellen.')
        for key, source in batch['sources'].items():
            if not re.fullmatch(r'[a-f0-9]{64}', key) or not isinstance(source, dict):
                raise ValueError('Ungültige Bankquelle.')
            if source.get('batch_id') != bid:
                raise ValueError('Bankquelle gehört zu anderer Übernahme.')
            _integer(source['entry_id'])
            if str(source['entry_id']) not in batch['after']['entries']:
                raise ValueError('Bankquelle verweist außerhalb der Übernahme.')
    batch_by_id = {batch['id']: batch for batch in batches}
    for key, source in sources.items():
        if not re.fullmatch(r'[a-f0-9]{64}', key) or not isinstance(source, dict):
            raise ValueError('Ungültige Bankquelle.')
        _integer(source['entry_id'])
        if source.get('batch_id') not in ids:
            raise ValueError('Übernahme für Bankquelle fehlt.')
        owner = batch_by_id[source['batch_id']]
        if owner.get('undone_at') or owner['sources'].get(key) != source:
            raise ValueError('Bankquelle stimmt nicht mit aktiver Übernahme überein.')
        if source.get('signature') is not None and not re.fullmatch(r'[a-f0-9]{64}', source['signature']):
            raise ValueError('Ungültiger Bankquellenvergleich.')
    return deepcopy(history)


def validate_history(state):
    try:
        return _validate_history(state)
    except (KeyError, TypeError, IndexError, AttributeError) as error:
        raise ValueError('Ungültige Bankübernahmehistorie.') from error


def validate(payload):
    state = payload['state']
    validate_history(state)
    entries = state.get('entries', [])
    if not isinstance(entries, list) or len(entries) > 50000:
        raise ValueError('Zu viele Buchungen.')
    seen = set()
    for row in entries:
        _entry(row, state['categories'])
        if row['id'] in seen:
            raise ValueError('Doppelte Buchungs-ID.')
        seen.add(row['id'])
    return {'state': state}


def _protected(entry, state):
    if entry.get('group') or any(part.get('group') for part in entry.get('parts', [])):
        return True
    if entry.get('wealthTransfer') or entry.get('wealth_transfer'):
        return True
    # Wealth linked bank entries are stored on event keys, not only UI flags.
    for event in (state.get('wealth') or {}).get('events', []):
        if entry['id'] in event.get('entries', []) or entry['id'] in [event.get('entry'), event.get('entry_id'), event.get('transaction_id'), event.get('bank_entry')]:
            return True
    return False


def _used(state):
    return {link[key] for link in state.get('transfers', []) for key in ('outgoing', 'incoming')}


def _candidate_index(state):
    settings = {a['name']: a for a in state.get('accounts', [])}
    used = _used(state)
    wealth_ids = {identity for event in (state.get('wealth') or {}).get('events', []) for identity in event.get('entries', [])}
    ignored = {pair[key] for pair in state.get('ignored', []) for key in ('outgoing', 'incoming')}
    index = {}
    for entry in state['entries']:
        if entry['id'] in used or entry['id'] in ignored or entry['id'] in wealth_ids or entry.get('payment') not in settings:
            continue
        if _protected(entry, {'wealth': {}}):
            continue
        index.setdefault((entry['amount'], entry['date']), []).append(entry)
    return settings, index


def _candidates(row, state, payment, prepared=None):
    from datetime import timedelta
    settings, index = prepared or _candidate_index(state)
    result = []
    day = date.fromisoformat(row['date'])
    nearby = []
    for delta in range(-3, 4):
        nearby.extend(index.get((-row['amount'], (day + timedelta(days=delta)).isoformat()), []))
    for entry in nearby:
        if entry.get('payment') == payment:
            continue
        own_iban = _iban(settings.get(payment, {}).get('iban', ''))
        other_iban = _iban(settings[entry['payment']].get('iban', ''))
        evidence = bool(other_iban and row['counterparty'] == other_iban or own_iban and _iban(entry.get('counterparty', '')) == own_iban)
        result.append({'id': entry['id'], 'merchant': entry['merchant'], 'date': entry['date'], 'evidence': evidence})
    return result


def _raw_rows(account, code):
    identity = account_key(account, code)
    transactions = account.get('transactions', [])
    if not isinstance(transactions, list) or len(transactions) > MAX_ROWS:
        raise ValueError('Zu viele Bankumsätze für eine Übernahme.')
    count, references, rows = Counter(), {}, []
    for raw in transactions:
        if not isinstance(raw, dict):
            raise ValueError('Ungültiger Bankumsatz.')
        currency = raw.get('currency')
        if currency != 'EUR':
            raise ValueError('Bankübernahme unterstützt nur EUR; keine automatische Währungsumrechnung.')
        value = raw.get('amount')
        if isinstance(value, bool) or not isinstance(value, (str, int)) or not re.fullmatch(r'[+-]?\d+(?:\.\d{1,2})?', str(value)):
            raise ValueError('Bankbetrag muss ein genauer EUR-Centbetrag sein.')
        try:
            bank_amount = Decimal(str(value)) * 100
        except InvalidOperation:
            raise ValueError('Ungültiger Bankbetrag.') from None
        if not bank_amount.is_finite() or not -99999999999 <= bank_amount <= 99999999999:
            raise ValueError('Bankbetrag außerhalb des zulässigen Bereichs.')
        amount = -int(bank_amount)
        day = _day(raw.get('booking_date') or raw.get('date'))
        merchant = _text(raw.get('counterparty', '') or raw.get('description', '') or 'Bankumsatz', 4000, False)
        notes = _text(raw.get('description', ''), 4000)
        counterparty = _iban(raw.get('counterparty_iban', ''))
        reference = _text(raw.get('bank_reference', ''), 512)
        if reference.upper().replace(' ', '') in ('NOTPROVIDED', 'NONREF', 'NOTAVAILABLE', 'N/A', '0'):
            reference = ''
        raw_signature = _hash([day, amount, currency, merchant, notes, counterparty])
        if reference:
            # A reference claimed as stable may occur only once per response.
            if reference in references:
                raise ValueError('Doppelte Bankreferenz. Übernahme bitte prüfen.')
            references[reference] = raw_signature
            key = _hash([identity, 'reference', reference])
        else:
            count[raw_signature] += 1
            key = _hash([identity, 'occurrence', raw_signature, count[raw_signature]])
        display_notes = (merchant+' · '+notes) if len(merchant)>200 else notes
        rows.append(dict(key=key, date=day, amount=amount, bank_amount=str(raw['amount']), merchant=merchant[:200],
            notes=display_notes, counterparty=counterparty, currency=currency, signature=raw_signature))
    return identity, rows


def preview(payload):
    state = payload['state']
    history = validate_history(state)
    identity, rows = _raw_rows(payload['account'], payload.get('bank_code', ''))
    payment = payload.get('payment_method') or history['mappings'].get(identity)
    settings = {a['name']: a for a in state.get('accounts', [])}
    if payment not in settings:
        raise ValueError('Bankkonto zuerst einem vorhandenen Bank-Zahlungsmittel zuordnen.')
    mapped = history['mappings'].get(identity)
    if mapped and mapped != payment:
        raise ValueError('Dieses Bankkonto ist bereits einem anderen Zahlungsmittel zugeordnet.')
    own = _iban(payload['account'].get('iban', ''))
    configured = _iban(settings[payment].get('iban', ''))
    if own and configured and own != configured:
        raise ValueError('Die IBAN passt nicht zum gewählten Zahlungsmittel.')
    aliases = state.get('server_aliases') or {}
    category = aliases.get('Unkategorisiert', 'Unkategorisiert')
    if category not in state['categories']:
        category = state['categories'][0]
    owner_accounts = {batch['id']: batch['account_key'] for batch in history['batches']}
    imported_counts = Counter(source.get('signature') for source in history['sources'].values()
        if owner_accounts.get(source['batch_id']) == identity)
    observed_counts = Counter(row['signature'] for row in rows)
    linked_ids = {source['entry_id'] for source in history['sources'].values()}
    def party(value):
        return ' '.join(value.casefold().split())
    learned_index, duplicate_index, entry_index = {}, {}, {}
    for entry in state['entries']:
        entry_index[entry['id']] = entry
        duplicate_index.setdefault((entry.get('payment'), entry['date'], entry['amount']), []).append(entry['id'])
        if entry['id'] in linked_ids and entry['category'] != category and entry['category'] in state['categories']:
            learned_index.setdefault((party(entry['merchant']), entry['amount'] > 0), set()).add(entry['category'])
    candidate_index = _candidate_index(state)
    for row in rows:
        learned = learned_index.get((party(row['merchant']), row['amount'] > 0), set())
        suggested_category = next(iter(learned)) if len(learned) == 1 else category
        source = history['sources'].get(row['key'])
        if source and source.get('signature') and source['signature'] != row['signature']:
            raise ValueError('Bankreferenz liefert inzwischen andere Daten. Bitte manuell prüfen.')
        matches = duplicate_index.get((payment, row['date'], row['amount']), [])[:]
        if source:
            # Deleted/edited rows remain acknowledged sources, but never offer an
            # unrelated row which reused the same SQLite integer ID for editing.
            entry = entry_index.get(source['entry_id'])
            matches = [entry['id']] if entry and entry.get('payment') == payment and entry['date'] == row['date'] and entry['amount'] == row['amount'] else []
        row.update(category=suggested_category, kind='expense' if row['amount'] > 0 else '',
            status='duplicate' if source else 'review' if matches or row['amount'] <= 0 else 'new', duplicate_ids=matches,
            transfer_candidates=_candidates(row, state, payment, candidate_index), payment=payment)
        if row['amount'] == 0:
            row['status'] = 'review'
        row['identity_ambiguous'] = bool(source and imported_counts[row['signature']] > observed_counts[row['signature']])
        if row['identity_ambiguous']:
            row['status'] = 'review'
    return dict(account_key=identity, payment_method=payment, state_hash=_hash([state_hash(state), identity, payment, rows]), rows=rows,
                mapping=mapped, bank_label=_text(payload.get('bank_label') or payment, 120, False))


def _touching(pairs, ids):
    return [deepcopy(p) for p in pairs if p['outgoing'] in ids or p['incoming'] in ids]


def _pairset(pairs):
    return sorted(_json(p) for p in pairs)


def apply(payload):
    original = payload['state']
    report = preview(payload)
    if not payload.get('expected_hash') or payload['expected_hash'] != report['state_hash']:
        raise ValueError('Daten wurden inzwischen geändert. Vorschau erneut öffnen.')
    state = deepcopy(original)
    state['bank_adoption'] = deepcopy(_adoption(state))
    history = state['bank_adoption']
    if len(history['batches']) >= MAX_BATCHES:
        raise ValueError('Zu viele Bankübernahmen in der Historie.')
    choices = payload.get('choices', [])
    if not isinstance(choices, list) or len(choices) > MAX_ROWS:
        raise ValueError('Ungültige Übernahmeauswahl.')
    by_key = {}
    valid_keys = {row['key'] for row in report['rows']}
    for choice in choices:
        if not isinstance(choice, dict) or choice.get('key') not in valid_keys or choice['key'] in by_key:
            raise ValueError('Ungültige oder doppelte Übernahmeauswahl.')
        by_key[choice['key']] = choice
    if any(row['status'] != 'duplicate' and row['key'] not in by_key for row in report['rows']):
        raise ValueError('Jeden neuen oder unklaren Umsatz ausdrücklich bestätigen oder überspringen.')
    entries = {row['id']: row for row in state['entries']}
    before, sources = {}, {}
    reserved_ids = list(entries) + [source['entry_id'] for source in history['sources'].values()]
    reserved_ids += [int(key) for batch in history['batches'] for key in batch['after']['entries']]
    next_id = max(reserved_ids, default=0) + 1
    batch_id = uuid.uuid4().hex
    created = updated = linked = 0
    touched_existing = set()
    def remember(entry_id):
        if str(entry_id) not in before:
            before[str(entry_id)] = deepcopy(entries.get(entry_id))
    for row in report['rows']:
        choice = by_key.get(row['key'], {})
        action = choice.get('action', 'skip' if row['status'] == 'duplicate' else 'new')
        if action not in ('new', 'skip', 'existing'):
            raise ValueError('Ungültige Übernahmeaktion.')
        if action == 'skip':
            continue
        if not row['amount']:
            raise ValueError('Nullbuchungen bitte überspringen.')
        if row['key'] in history['sources'] and action == 'new':
            raise ValueError('Bereits übernommene Bankbuchung nicht erneut anlegen.')
        if row['status'] == 'review' and row['duplicate_ids'] and not choice:
            raise ValueError('Mögliche Doppelbuchung zuerst prüfen.')
        kind = choice.get('kind') or row['kind']
        if kind not in ('expense', 'income', 'reimbursement', 'transfer') or row['amount'] > 0 and kind in ('income', 'reimbursement'):
            raise ValueError('Gutschrift als Einnahme, Erstattung oder Umbuchung einordnen.')
        if kind == 'transfer' and not choice.get('transfer_id'):
            raise ValueError('Gegenbuchung für die Umbuchung auswählen.')
        if kind != 'transfer' and choice.get('transfer_id'):
            raise ValueError('Umbuchung ausdrücklich bestätigen.')
        if action == 'existing':
            txid = _integer(choice.get('existing_id'))
            if txid not in row['duplicate_ids'] or txid not in entries or txid in touched_existing:
                raise ValueError('Bestehende Buchung passt nicht oder wurde mehrfach ausgewählt.')
            touched_existing.add(txid)
            if _protected(entries[txid], state) or txid in _used(state):
                raise ValueError('Gruppierte, verknüpfte oder Vermögensbuchung zuerst separat prüfen.')
            remember(txid)
            target = entries[txid]
            updated += 1
        else:
            txid = next_id
            next_id += 1
            _integer(txid)
            remember(txid)
            target = dict(id=txid, date=row['date'], merchant=row['merchant'], amount=row['amount'], category=row['category'],
                payment=report['payment_method'], kind='expense', notes=row['notes'], group='', parts=[], receipt=False,
                counterparty=row['counterparty'], import_key='bank-adoption:'+row['key'], expected_contribution=None,
                receipt_hash=None, shortcut_source=False)
            entries[txid] = target
            created += 1
        target['merchant'] = _text(choice.get('merchant', target['merchant']), 200, False)
        target['notes'] = _text(choice.get('notes', target.get('notes', '')), 10000)
        target['category'] = _text(choice.get('category', target['category']), 60, False)
        target['kind'] = 'income' if kind == 'income' else 'expense'
        if target['kind'] == 'income' or target['amount'] >= 0:
            target['expected_contribution'] = None
        _entry(target, state['categories'])
        if kind == 'transfer':
            counterpart_id = _integer(choice['transfer_id'])
            if counterpart_id not in {p['id'] for p in row['transfer_candidates']} or counterpart_id not in entries:
                raise ValueError('Keine passende Gegenbuchung.')
            counterpart = entries[counterpart_id]
            if counterpart_id in _used(state) or txid in _used(state) or counterpart_id == txid:
                raise ValueError('Buchung wurde bereits als Umbuchung verknüpft.')
            remember(counterpart_id)
            counterpart['merchant'] = _text(choice.get('counterpart_merchant', counterpart['merchant']), 4000, False)
            counterpart['notes'] = _text(choice.get('counterpart_notes', counterpart.get('notes', '')), 10000)
            counterpart['kind'] = target['kind'] = 'expense'
            counterpart['expected_contribution'] = target['expected_contribution'] = None
            _entry(counterpart, state['categories'])
            outgoing, incoming = (txid, counterpart_id) if target['amount'] > 0 else (counterpart_id, txid)
            state.setdefault('transfers', []).append(dict(outgoing=outgoing, incoming=incoming, manual=1))
            linked += 1
        if row['key'] not in history['sources']:
            sources[row['key']] = dict(entry_id=txid, batch_id=batch_id, signature=row['signature'])
    if not before:
        return {'state': original, 'batch': None}
    state['entries'] = sorted(entries.values(), key=lambda e: e['id'])
    ids = {int(key) for key in before}
    before_mapping = history['mappings'].get(report['account_key'])
    history['mappings'][report['account_key']] = report['payment_method']
    history['sources'].update(sources)
    batch = dict(id=batch_id, account_key=report['account_key'], payment_method=report['payment_method'],
        bank_label=report['bank_label'], created_at=datetime.now(timezone.utc).isoformat(), undone_at=None,
        created_count=created, updated_count=updated, linked_count=linked,
        before=dict(entries=before, transfers=_touching(original.get('transfers', []), ids),
            ignored=_touching(original.get('ignored', []), ids), mapping=before_mapping),
        after=dict(entries={str(i): deepcopy(entries[i]) for i in ids}, transfers=_touching(state.get('transfers', []), ids),
            ignored=_touching(state.get('ignored', []), ids), mapping=report['payment_method']), sources=sources)
    batch['updated_count'] = sum(row is not None and row != batch['after']['entries'][key] for key, row in before.items())
    history['batches'].append(batch)
    validate_history(state)
    return {'state': state, 'batch': batch}


def undo(payload):
    original = payload['state']
    validate_history(original)
    state = deepcopy(original)
    history = state['bank_adoption']
    batch = next((b for b in history['batches'] if b['id'] == payload.get('batch_id')), None)
    if not batch or batch.get('undone_at'):
        raise ValueError('Bankübernahme wurde bereits rückgängig gemacht oder nicht gefunden.')
    current = {row['id']: row for row in state['entries']}
    after, before = batch['after'], batch['before']
    ids = {int(key) for key in after['entries']}
    conflict = 'Betroffene Buchungen wurden später geändert. Spätere Änderungen zuerst zurücknehmen; es wurde nichts verändert.'
    for key, row in after['entries'].items():
        if current.get(int(key)) != row or row is not None and _protected(row, state):
            raise ValueError(conflict)
    for field in ('transfers', 'ignored'):
        if _pairset(_touching(state.get(field, []), ids)) != _pairset(after[field]):
            raise ValueError(conflict)
    if history['mappings'].get(batch['account_key']) != after['mapping']:
        raise ValueError(conflict)
    for key, source in batch['sources'].items():
        if history['sources'].get(key) != source:
            raise ValueError(conflict)
    created_ids = {int(key) for key, row in before['entries'].items() if row is None}
    if any(source['entry_id'] in created_ids and key not in batch['sources'] for key, source in history['sources'].items()):
        raise ValueError(conflict)
    # A later journal touching these rows may still depend on this adoption even
    # if its user-visible values happen to be identical.
    seen_batch = False
    for other in history['batches']:
        if other['id'] == batch['id']:
            seen_batch = True
        elif seen_batch and not other.get('undone_at') and ids & {int(k) for k in other['after']['entries']}:
            raise ValueError(conflict)
    for key, row in before['entries'].items():
        if row is None:
            current.pop(int(key), None)
        else:
            _entry(row, state['categories'])
            current[int(key)] = deepcopy(row)
    state['entries'] = sorted(current.values(), key=lambda e: e['id'])
    for field in ('transfers', 'ignored'):
        state[field] = [p for p in state.get(field, []) if not (p['outgoing'] in ids or p['incoming'] in ids)] + deepcopy(before[field])
    for key in batch['sources']:
        del history['sources'][key]
    batch['undone_at'] = datetime.now(timezone.utc).isoformat()
    same_account = [b for b in history['batches'] if b['account_key'] == batch['account_key']]
    active = [b for b in same_account if not b.get('undone_at')]
    restored_mapping = active[-1]['after']['mapping'] if active else same_account[0]['before']['mapping']
    if restored_mapping is None:
        history['mappings'].pop(batch['account_key'], None)
    else:
        history['mappings'][batch['account_key']] = restored_mapping
    validate_history(state)
    return {'state': state, 'batch': batch}


def invoke(action, payload):
    try:
        data = json.loads(payload) if isinstance(payload, str) else payload
        if not isinstance(data, dict):
            raise ValueError('JSON-Objekt erwartet.')
        handler = {'preview': preview, 'apply': apply, 'undo': undo, 'validate': validate}[action]
        return _json(handler(data))
    except (ValueError, KeyError, TypeError, IndexError, OverflowError) as error:
        message = str(error) if isinstance(error, ValueError) else 'Ungültige Bankübernahmedaten.'
        return _json({'error': message})
