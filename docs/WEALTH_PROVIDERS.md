# Vermögensanbieter / Wealth providers — 1.5.0

## Verfügbare Wege

| Anbieter | Implementierter Weg | Grenze |
| --- | --- | --- |
| Banken mit passendem FinTS | Depotbestand über HKWPD, separater Saldoabruf über HKSAL, anschließend geprüfte Übernahme | Bank muss Konto/Depot und Geschäftsvorfall freigeben; keine pauschale Zusage für jede Bank |
| Smartbroker+ | Geprüfte CSV-Zuordnung oder Dokumententext zur Wertprüfung | REST-Direktkonnektor nicht aktiviert; Anbieter nennt 29,90 €/Monat, für VIP enthalten |
| Wüstenrot | Bausparguthaben bzw. Kapitalwert aus Kundenportal/Jahresauszug, CSV oder Dokument übernehmen | Kein freigegebener Portal-/API-Direktkonnektor vorhanden |
| Alte Leipziger | Kapitalwert/Bestand aus fin4u oder Vertragsdokument, CSV oder Dokument übernehmen | Kein freigegebener Portal-/API-Direktkonnektor vorhanden |
| Allianz | Rückkaufs-/Vertragswert aus Meine Allianz/Standmitteilung, CSV oder Dokument übernehmen | Kein freigegebener Portal-/API-Direktkonnektor vorhanden |

Die benannten Anbieter sind auswählbar, auch wenn sie aktuell nicht genutzt werden.
Ihre Aufnahme bedeutet keine automatische Anmeldung beim Anbieter. Es werden weder
Portalzugänge gespeichert noch kostenpflichtige Schnittstellen freigeschaltet.
Voraussetzungen für weitere Direktkonnektoren bleiben in GitHub-Issue #98 offen.
Smartbroker (ältere Depotbank) und Smartbroker+ sind gegebenenfalls zu unterscheiden;
FinTS nur verwenden, wenn das zuständige Institut den Zugang tatsächlich bereitstellt.

## Bedienung

Unter **Vermögen → Anbieter / Bestände** (Android derselbe Menüpunkt) Anbieter,
Produktart und neue oder bestehende Zielanlage auswählen. Quellen werden vor einer
Übernahme geprüft und als Vorschau angezeigt. Erst **Bestand übernehmen** schreibt
in die Vermögensübersicht; Bank/Depot/Vertrag selbst wird nicht geändert.

### Depot-CSV

Ein vollständiger aktueller Bestand wird eingelesen, keine Kauf-/Verkaufsliste.
Zahlenformat und CSV-Trennzeichen ausdrücklich wählen. Spalten für Namen, Stückzahl,
ISIN, aktuellen Kurs oder Positionswert, EUR und optional Kursdatum zuordnen.
Bei fehlendem Kurs kann dieser aus Positionswert/Stückzahl mit sechs Nachkommastellen
ermittelt werden; die Wertabweichung darf höchstens einen Cent betragen.
Einstandskurse nicht als aktuelle Marktpreise zuordnen. Fremdwährungen und nominale/
prozentuale Anleihennotierungen werden nicht automatisch umgerechnet.

[Generisches Beispiel](../sample-data/wealth-holdings-example.csv) mit erfundenen
Wertpapieren. Es ist kein behauptetes natives Exportformat eines Anbieters; seine
Spaltenzuordnung muss zum eigenen Export passen. Kopfzeile und höchstens 100
Positionen/30 Spalten, 2 MB CSV. Doppelte/fehlende Spalten, widersprüchliche Werte,
negative Stückzahlen, leere oder doppelte Positionen werden abgelehnt.

Die Übernahme **ersetzt** die bestätigten Depotpositionen. Vorher sichern; fehlende
Positionen werden nicht als zusätzliche vorhandene Bestände weitergezählt. Das
bestehende Verrechnungsguthaben bleibt erhalten, weil eine Depotaufstellung dieses
nicht zuverlässig mitliefert. Bei einem neuen Depot beträgt das separat zu erfassende
Verrechnungsguthaben zunächst null. Es entsteht keine Handelsorder und keine Ausgabe.

### Bausparen und Versicherungen

Bei Bausparen zählt das aktuelle **Guthaben**, nicht die Bausparsumme oder ein
künftiger Darlehensanspruch. Bei Lebens-/Rentenversicherungen den aktuellen
**Rückkaufswert** oder ausdrücklich bestätigten **Vertragswert** auswählen, nicht die
Versicherungssumme, Beitragszahlung oder prognostizierte Ablaufleistung. Eine reine
Risiko-/Sachversicherung besitzt dadurch keinen positiven Vermögenswert. Falls kein
aktueller Kapitalwert vorliegt, keine fiktive Versicherungssumme als Vermögen erfassen.

Ein Vertragswert kann manuell geprüft oder aus einer CSV mit genau einer Datenzeile
übernommen werden; Wert-/Währungsspalte zuordnen. Wenn eine Datumsspalte ausgewählt
ist, muss sie zum ausdrücklich eingegebenen Bestandsdatum passen.
[Generisches Vertragsbeispiel](../sample-data/wealth-contract-example.csv).

PDF-/Bilddokumente lassen sich lokal per OCR in Text umwandeln (PDF 1–5 Seiten,
bis 12 MB). Text wird zur Prüfung angezeigt; Betrag und Stichtag bleiben bewusste
Benutzereingaben. Es gibt keine automatische Auswahl einer möglicherweise falschen
Versicherungssumme aus mehreren Zahlen. OCR kann Fehler machen. Unter Android läuft
sie auf dem Gerät; Server/Local nutzt die bestehende lokale Belegerkennung. Originale
Vertragsdateien werden dadurch nicht dauerhaft angehängt/gespeichert; separat behalten.

Versicherungs-Kapitalwerte werden im kompatiblen Vermögensmodell als sonstige Anlage
mit Anbieter-/Versicherungskennzeichnung gespeichert. Sie bekommen dadurch keine
angenommene Rendite oder garantierte Auszahlungsprognose. Ein neu angelegter Vertrag
hat zunächst 0 % Modellzins; bestehende Planungseinstellungen bleiben erhalten.

### FinTS-Depots / Salden

Unter **Bankabrufe** die Verbindung bearbeiten und **Abrufart → Depotbestand** oder
**Vertrags-/Kontostand** wählen. Optional die nationale Depot-/Kontonummer angeben,
wenn die Bank sie nicht passend in der Kontoliste meldet. Depots brauchen keine
SEPA-IBAN. Unterstützte Konten werden aus Bank-/Benutzerparametern ermittelt; für
Kontostandsabrufe ohne IBAN werden nationale Kontodaten übertragen.

Nach Abruf **In Vermögen übernehmen** wählen und eine Zielanlage zuordnen. Diese
Übernahme ist bewusst vom reinen Bankabruf getrennt. Nur EUR kann in das bisherige
EUR-Vermögensmodell übernommen werden. Nicht unterstützte Geschäftsvorfälle, Notierungen
oder unvollständige MT535-Daten werden abgelehnt; es werden keine Orders versendet.
Die bestehende FinTS-HTTPS-/Hostfreigabe-/PIN-/TAN-Konfiguration bleibt erforderlich.

## Konsistenz und Sicherungen

Jede Übernahme speichert Anbieter, Quelle, Referenz, Stichtag und Wertart an der
Vermögensanlage. Wiederholungen derselben Übernahme zählen nicht doppelt. Eine
inzwischen geänderte Vermögensübersicht erfordert eine neue Vorschau. Ältere Stände
vor neueren Bestandswerten, Kursdaten oder späteren Bewegungen werden zurückgewiesen.
Ausgaben, Einnahmen, CSV-Umsatzimporte und deren Rückgängig-Historie bleiben getrennt.

Übernommene Werte/Positionen und Anbieterkennzeichnungen sind Teil der finanziellen
ZIP-Sicherung. FinTS-Zugänge und rohe Abruf-Caches bleiben davon ausgeschlossen,
ebenso nicht angehängte Quelldokumente. Portable ZIPs enthalten private Klartextdaten;
nicht in Git speichern. Versicherungen bleiben für ältere Leser als sonstige Anlage
interpretierbar; die bestehenden Vermögens-/Backup-Formatnummern bleiben erhalten.

## Offizielle Recherchequellen und offene Direktabrufe

Diese Quellen belegen Portal-/Dokumentenangebote bzw. Smartbroker-API-Konditionen,
nicht eine erfolgreich getestete direkte Verbindung zu privaten Verträgen:

- Smartbroker+: https://www.smartbrokerplus.de/de-de/api-trading/
- Wüstenrot Kundenportal: https://www.wuestenrot.de/service-und-kontakt/kundenportal
- Alte Leipziger fin4u: https://www.alte-leipziger.de/service/rund-um-ihre-vertraege/kundenportal-fin4u
- Allianz Kundenservice/Meine Allianz: https://www.allianz.de/service/faq/

Für einen Smartbroker-REST-Direktabruf fehlen noch die konkreten API-/Authentifizierungs-
unterlagen und gegebenenfalls ausdrückliche Kostenfreigabe. Für die anderen genannten
Anbieter wurde keine freigegebene persönliche Lese-API verifiziert. Vermittler-/BiPRO-
Schnittstellen sind keine automatisch nutzbaren Privatkunden-Zugänge. Es wurden weder
Anbieter angeschrieben noch Abonnements aktiviert, private Portale automatisiert oder
Zugangsdaten angefordert. Keine generische API-Verfügbarkeit wird behauptet.

## English

Open **Wealth → Providers / balances**. Smartbroker+, Wüstenrot, Alte Leipziger and
Allianz are selectable with honest file/document-import status; generic banks can
supply FinTS securities holdings or account balances when supported. No paid API
or provider-portal login has been activated. Smartbroker advertises EUR 29.90/month
API access, included for VIP; its direct connector and undocumented provider APIs
remain pending in issue #98.

Import a complete positions CSV with explicit column, delimiter and number-format
mapping, or review a current contract balance. Only EUR is accepted. Securities
positions are replaced after preview/confirmation; existing settlement cash is
retained. A new brokerage asset starts with separately entered settlement cash of
zero. At most 100 unique positions, 30 columns and 2 MB CSV; no silent truncation.
Do not map acquisition prices as market prices. Percent/nominal bond quotes and
foreign currencies require a separately reviewed conversion; the app does not guess.

Building savings uses actual cash, never the target savings sum or a future loan.
Insurance uses current surrender/contract value, never insured sum, premiums or
maturity forecasts. Pure risk cover has no implied positive wealth value. A contract
CSV must contain exactly one data row; mapped dates must match the chosen as-of date.
PDF/image OCR displays text for human review (PDF 1–5 pages / 12 MB); it does not
pick one of several amounts automatically. Keep original statements separately.

FinTS connections offer download types Accounts/transactions, Securities holdings,
and Contract/account balance, with optional national account/depot number. No SEPA
IBAN is required for a securities account. HKWPD/HKSAL reads remain constrained by
the bank's advertised permissions and the outgoing read-only allowlist. Select
**Import into wealth** after a successful read; this does not place an order.

Repeated imports are idempotent, stale previews and older conflicting dates are
rejected, and expense/income entries remain unchanged. Provider provenance and
accepted balances/positions are included in financial ZIP backups; credentials,
raw FinTS caches and unattached source documents are not. Insurance capital values
use the backwards-compatible other-asset model with provider/insurance metadata.
Android uses the same pure snapshot rules and on-device OCR without a server.
APK/build, real-device and live-provider acceptance remain separate; no metered
job, subscription or real banking request has been triggered by this development.
