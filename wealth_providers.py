"""Portable provider catalogue and reviewed wealth snapshots. No network or banking writes."""
from copy import deepcopy
import csv
import datetime as dt
from decimal import Decimal, ROUND_HALF_UP
import hashlib
import io
import json
import re

PROVIDERS = [
    dict(id='bank', name='Bank / FinTS', kinds=['brokerage','building'], method='fints', portal='',
         note='Direktabruf nur, wenn die Bank Depot- oder Vertragsbestände über FinTS bereitstellt.'),
    dict(id='smartbroker', name='Smartbroker+', kinds=['brokerage'], method='file', portal='https://www.smartbrokerplus.de/de-de/api-trading/',
         note='Datei-/Dokumentenimport. API laut Anbieter 29,90 € monatlich, für VIP enthalten. Kein API-Abonnement oder Direktabruf aktiviert.'),
    dict(id='wuestenrot', name='Wüstenrot', kinds=['building','insurance'], method='file', portal='https://www.wuestenrot.de/service-und-kontakt/kundenportal',
         note='Bestandswert aus Kundenportal/Jahresauszug übernehmen. Kein freigegebener Direktkonnektor vorhanden.'),
    dict(id='alte_leipziger', name='Alte Leipziger', kinds=['insurance','building','brokerage'], method='file', portal='https://www.alte-leipziger.de/service/rund-um-ihre-vertraege/kundenportal-fin4u',
         note='Stand aus fin4u oder Vertragsdokument übernehmen. Kein freigegebener Direktkonnektor vorhanden.'),
    dict(id='allianz', name='Allianz', kinds=['insurance'], method='file', portal='https://www.allianz.de/service/faq/',
         note='Aktuellen Rückkaufs-/Vertragswert aus Meine Allianz oder Standmitteilung übernehmen. Kein freigegebener Direktkonnektor vorhanden.'),
    dict(id='other', name='Weiterer Anbieter', kinds=['brokerage','building','insurance'], method='file', portal='',
         note='Geprüfter CSV-/Dokumentenimport ohne automatische Anmeldung beim Anbieter.')]
MAX = 99_999_999_999


def catalogue():
    return deepcopy(PROVIDERS)


def day(value):
    if not isinstance(value, str):
        raise ValueError('Bestandsdatum fehlt.')
    if re.fullmatch(r'\d{2}\.\d{2}\.\d{4}', value):
        value = dt.datetime.strptime(value, '%d.%m.%Y').date().isoformat()
    return dt.date.fromisoformat(value).isoformat()


def decimal(value, locale='de'):
    if not isinstance(value, (str,int)) or isinstance(value,bool):
        raise ValueError('Ungültiger Bestandsbetrag.')
    raw = str(value).strip().replace('\u00a0','').replace(' ','').replace('€','').replace('EUR','')
    if len(raw) > 60 or locale not in ('de','en'):
        raise ValueError('Ungültiges Zahlenformat.')
    group, point = ('.',',') if locale == 'de' else (',','.')
    if group in raw:
        before = raw.split(point)[0]
        if not re.fullmatch(r'[+-]?\d{1,3}(?:'+re.escape(group)+r'\d{3})+', before):
            raise ValueError('Tausender- und Dezimaltrennzeichen prüfen.')
        raw = raw.replace(group,'')
    raw = raw.replace(point,'.')
    if not re.fullmatch(r'[+-]?\d+(?:\.\d+)?',raw):
        raise ValueError('Ungültiger Bestandsbetrag.')
    value = Decimal(raw)
    if not value.is_finite() or value < 0:
        raise ValueError('Bestandswerte dürfen nicht negativ sein.')
    return value


def scaled(value, factor, maximum):
    number = value * factor
    integer = number.to_integral_value(rounding=ROUND_HALF_UP)
    if number != integer or not 0 <= integer <= maximum:
        raise ValueError('Betrag zu groß oder zu viele Nachkommastellen.')
    return int(integer)


def table(raw, delimiter=';'):
    if not isinstance(raw,str) or len(raw)>2_000_000 or delimiter not in (';',',','\t'):
        raise ValueError('CSV ist zu groß oder ungültig.')
    rows=list(csv.reader(io.StringIO(raw.lstrip('\ufeff')),delimiter=delimiter))
    rows=[row for row in rows if any(cell.strip() for cell in row)]
    if not rows or len(rows)>101 or len(rows[0])>30:
        raise ValueError('CSV benötigt Kopfzeile und höchstens 100 Positionen.')
    headers=[cell.strip() for cell in rows[0]]
    if not all(headers) or len(set(headers)) != len(headers):
        raise ValueError('CSV-Spaltennamen fehlen oder sind doppelt.')
    if any(len(row)!=len(headers) for row in rows):
        raise ValueError('CSV-Zeilen haben unterschiedliche Spaltenzahlen.')
    return headers, rows[1:]


def position(name, isin, units, price, price_date, stated=None):
    if not isinstance(name,str) or not name.strip() or len(name)>250 or '\0' in name:
        raise ValueError('Positionsname fehlt oder ist zu lang.')
    if isin and not re.fullmatch(r'[A-Z0-9]{12}',isin):
        raise ValueError('ISIN muss zwölf Buchstaben/Ziffern enthalten.')
    if units <= 0:
        raise ValueError('Nur aktuelle positive Stückbestände importieren, keine Umsatzliste.')
    u=scaled(units,1_000_000,10**12)
    p=scaled(price,1_000_000,10**12)
    total=int((units*price*100).quantize(Decimal(1),rounding=ROUND_HALF_UP))
    if total>MAX or stated is not None and abs(total-scaled(stated,100,MAX))>1:
        raise ValueError('Positionswert passt nicht zu Stückzahl und Kurs.')
    title=name.strip()[:(85 if isin else 100)] + (' ['+isin+']' if isin else '')
    return dict(name=title,symbol='',isin=isin,units=u,price=p,date=day(price_date))


def holdings_from_csv(raw, mapping, date, locale='de', delimiter=';'):
    headers,rows=table(raw,delimiter)
    if not isinstance(mapping,dict):
        raise ValueError('CSV-Spalten zuordnen.')
    for key in ('name','units'):
        if mapping.get(key) not in headers:
            raise ValueError('Name und Stückzahl müssen zugeordnet sein.')
    if mapping.get('price') not in headers and mapping.get('value') not in headers:
        raise ValueError('Kurs oder Positionswert zuordnen.')
    positions=[]
    for row in rows:
        def cell(key):
            return row[headers.index(mapping[key])].strip() if mapping.get(key) in headers else ''
        currency=cell('currency')
        if currency and currency!='EUR':
            raise ValueError('Vermögensimport unterstützt nur EUR; keine automatische Währungsumrechnung.')
        units=decimal(cell('units'),locale)
        stated=decimal(cell('value'),locale) if cell('value') else None
        if cell('price'):
            price=decimal(cell('price'),locale)
        elif units>0 and stated is not None:
            price=(stated/units).quantize(Decimal('.000001'),rounding=ROUND_HALF_UP)
        else:
            raise ValueError('Kurs oder Positionswert fehlt.')
        positions.append(position(cell('name'),cell('isin'),units,price,cell('date') or date,stated))
    return positions


def base_hash(doc):
    return hashlib.sha256(json.dumps(doc,sort_keys=True,separators=(',',':'),ensure_ascii=False).encode()).hexdigest()


def preview(doc, data, today=None):
    today=today or dt.date.today().isoformat()
    if not isinstance(data,dict):
        raise ValueError('JSON-Objekt erwartet.')
    provider=next((p for p in PROVIDERS if p['id']==data.get('provider')),None)
    kind=data.get('kind')
    if provider is None or kind not in provider['kinds']:
        raise ValueError('Anbieter und Produktart passen nicht zusammen.')
    date=day(data.get('date'))
    if date>today:
        raise ValueError('Bestandsdatum liegt in der Zukunft.')
    name=data.get('name','').strip()
    if not name or len(name)>100 or '\0' in name:
        raise ValueError('Anlagename fehlt oder ist zu lang.')
    source_ref=data.get('source_ref','').strip()
    if len(source_ref)>100 or '\0' in source_ref:
        raise ValueError('Vertrags-/Depotkennung ist zu lang.')
    valuation=data.get('valuation')
    if valuation not in (('holdings',) if kind=='brokerage' else ('balance',) if kind=='building' else ('surrender','contract_value')):
        raise ValueError('Nur aktuelles Guthaben bzw. Rückkaufs-/Vertragswert verwenden, keine Versicherungs- oder Bausparsumme und keine Ablaufprognose.')
    locale=data.get('decimal','de')
    cash=0;positions=[]
    if kind=='brokerage':
        if 'holdings' in data:
            for row in data['holdings']:
                if row.get('currency')!='EUR':
                    raise ValueError('Vermögensimport unterstützt nur EUR; keine automatische Währungsumrechnung.')
                positions.append(position(row['name'],row.get('isin',''),decimal(row['units'],'en'),decimal(row['price'],'en'),row['date'],decimal(row['market_value'],'en') if row.get('market_value') is not None else None))
        else:
            positions=holdings_from_csv(data.get('csv',''),data.get('mapping'),date,locale,data.get('delimiter',';'))
        if not positions or len(positions)>100 or len({p['name'] for p in positions})!=len(positions):
            raise ValueError('Ein vollständiger Depotbestand mit 1–100 eindeutigen Positionen ist erforderlich.')
        if any(p['date']>date for p in positions):
            raise ValueError('Kursdatum liegt nach dem Bestandsdatum.')
    else:
        value=data.get('value','')
        if data.get('csv'):
            headers,rows=table(data['csv'],data.get('delimiter',';'))
            mapping=data.get('mapping',{})
            if len(rows)!=1 or mapping.get('value') not in headers:
                raise ValueError('Für einen Vertrag genau eine CSV-Datenzeile und die Wertspalte auswählen.')
            value=rows[0][headers.index(mapping['value'])]
            if mapping.get('date') in headers and rows[0][headers.index(mapping['date'])].strip() and day(rows[0][headers.index(mapping['date'])].strip())!=date:
                raise ValueError('CSV-Datum und Bestandsdatum stimmen nicht überein.')
            if mapping.get('currency') in headers and rows[0][headers.index(mapping['currency'])].strip()!='EUR':
                raise ValueError('Vermögensimport unterstützt nur EUR; keine automatische Währungsumrechnung.')
        if data.get('currency','EUR')!='EUR':
            raise ValueError('Vermögensimport unterstützt nur EUR; keine automatische Währungsumrechnung.')
        cash=scaled(decimal(value,locale),100,MAX)
    target=data.get('id',0)
    if type(target) is not int or target<0:
        raise ValueError('Ungültige Zielanlage.')
    metadata=dict(id=provider['id'],label=provider['name'],kind=kind,valuation=valuation,date=date,source_ref=source_ref,source=data.get('source','file'))
    if metadata['source'] not in ('file','document','manual','fints'):
        raise ValueError('Ungültige Bestandsquelle.')
    payload=dict(name=name,type='brokerage' if kind=='brokerage' else 'building' if kind=='building' else 'other',date=date,value=cash,positions=sorted(positions,key=lambda p:p['name']),provider=metadata)
    fingerprint=base_hash(payload)
    command=dict(op='provider-snapshot',id=target,base_hash=base_hash(doc),payload=payload,fingerprint=fingerprint)
    # Validate the full effect before returning a confirmable proposal.
    result=apply(doc,command,today)
    total=cash+sum(int((Decimal(p['units'])*p['price']/Decimal(10**10)).quantize(1,rounding=ROUND_HALF_UP)) for p in positions)
    return dict(command=command,summary=dict(provider=provider['name'],name=name,date=date,value=total,positions=len(positions),kind=kind,valuation=valuation),duplicate=result==doc)


def apply(source, command, today=None):
    today=today or dt.date.today().isoformat()
    doc=deepcopy(source)
    payload=command['payload']
    metadata=payload.get('provider',{})
    provider=next((p for p in PROVIDERS if p['id']==metadata.get('id')),None)
    kind=metadata.get('kind')
    expected='brokerage' if kind=='brokerage' else 'building' if kind=='building' else 'other'
    if (provider is None or kind not in provider['kinds'] or metadata.get('label')!=provider['name'] or not isinstance(metadata.get('source_ref'),str) or len(metadata['source_ref'])>100 or payload.get('type')!=expected or
            metadata.get('valuation') not in (('holdings',) if kind=='brokerage' else ('balance',) if kind=='building' else ('surrender','contract_value')) or
            metadata.get('source') not in ('file','document','manual','fints') or metadata.get('date')!=payload.get('date') or
            not isinstance(payload.get('name'),str) or not 1<=len(payload['name'].strip())<=100 or
            not isinstance(payload.get('positions'),list) or (kind=='brokerage' and not 1<=len(payload['positions'])<=100) or
            (kind!='brokerage' and payload['positions']) or type(payload.get('value')) is not int or not 0<=payload['value']<=MAX):
        raise ValueError('Ungültiger Anbieter-Bestandsvorschlag.')
    if command.get('fingerprint')!=base_hash(payload):
        raise ValueError('Bestandsvorschau wurde verändert.')
    old=next((a for a in doc['assets'] if a['id']==command.get('id')),None)
    matches=[a for a in doc['assets'] if a.get('provider',{}).get('fingerprint')==command['fingerprint'] and (not command.get('id') or a['id']==command['id'])]
    current_hash=base_hash(source)
    if matches and (command.get('base_hash')!=current_hash or any(a['name']==payload['name'] and (a['positions']==payload['positions'] if payload['type']=='brokerage' else any(s['date']==payload['date'] and s['value']==payload['value'] for s in a['snapshots'])) for a in matches)):
        return doc
    if command.get('base_hash')!=current_hash:
        raise ValueError('Vermögen wurde inzwischen geändert. Bitte Vorschau neu erstellen.')
    if command.get('id') and old is None:
        raise ValueError('Zielanlage wurde nicht gefunden.')
    if old and old['type']!=payload['type']:
        raise ValueError('Zielanlage hat eine andere Produktart.')
    date=day(payload['date'])
    if date>today or old and (any(s['date']>date for s in old['snapshots']) or any(p['date']>date for p in old['positions']) or any(e['date']>date and old['id'] in (e['from'],e['to']) for e in doc['events'])):
        raise ValueError('Bestand ist veraltet oder liegt vor späteren Bewegungen.')
    # Don't assume zero settlement cash from a securities-only holding statement.
    a=deepcopy(old) if old else dict(id=max((a['id'] for a in doc['assets']),default=0)+1,name=payload['name'],type=payload['type'],rate_bp=0,maturity='',snapshots=[],positions=[])
    a['name']=payload['name']
    if payload['type']!='brokerage' or not old:
        value=payload['value']
        if type(value) is not int or not 0<=value<=MAX:
            raise ValueError('Ungültiger Bestandswert.')
        a['snapshots']=[s for s in a['snapshots'] if s['date']!=date]+[dict(date=date,value=value,seq=max((e['id'] for e in doc['events']),default=0))]
    if payload['type']=='brokerage':
        a['positions']=deepcopy(payload['positions'])
    a['provider']={**payload['provider'],'fingerprint':command['fingerprint']}
    if old:doc['assets'][doc['assets'].index(old)]=a
    else:doc['assets'].append(a)
    return doc


def invoke(action, payload):
    """JSON facade also used by the standalone Android app; never performs I/O."""
    try:
        data=json.loads(payload)
        if action=='catalogue':result={'providers':catalogue()}
        elif action=='headers':
            headers,rows=table(data['csv'],data.get('delimiter',';'))
            result={'headers':headers,'count':len(rows)}
        elif action=='preview':result=preview(data['doc'],data['data'])
        elif action=='apply':result=apply(data['doc'],data['command'])
        else:raise ValueError('Unbekannte Anbieteraktion.')
        return json.dumps(result,ensure_ascii=False)
    except (ValueError,TypeError,KeyError,ArithmeticError,csv.Error) as error:
        return json.dumps({'error':str(error)},ensure_ascii=False)
