# Read-only FinTS / FinTS-Lesezugriff (1.4.0)

## Deutsch

Die optionale FinTS-Anbindung liest Konten, gebuchte Kontostände und gebuchte
Umsätze von mehreren Banken. Sie führt keine Überweisungen, Lastschriften,
Daueraufträge, PIN-Änderungen oder sonstigen Zahlungsaufträge aus. Der gemeinsame
Lesekern prüft ausgehende FinTS-Segmente einschließlich ihrer verschachtelten
Inhalte gegen eine feste Positivliste. TAN-Anforderungen entstehen ausschließlich
bei diesen Lesezugriffen und der notwendigen Anmeldung/Dialogverwaltung.

Die Produktregistrierung ist die eigene Kennung der Deutschen Kreditwirtschaft,
nicht die Benutzerkennung oder PIN einer Bank. Sie ersetzt nicht die Freischaltung
von FinTS durch die jeweilige Bank. Eine Bank kann FinTS oder bestimmte Konten,
TAN-Verfahren beziehungsweise Abfragezeiträume einschränken. Insbesondere bedeutet
eine Produktregistrierung nicht automatisch, dass ING oder eine andere konkrete
Bank den gewünschten Abruf erlaubt. Maßgeblich sind deren aktuelle FinTS-Angaben.

### Server und Local einrichten

1. Die offiziellen FinTS-HTTPS-Adresse, BLZ und FinTS-Benutzer-/Kundenkennung von
   der Bank ermitteln. Die Kennungen können von den normalen Web-Logindaten
   abweichen. Keine Zugangsdaten in GitHub-Issues oder diesen Chat kopieren.
2. In der nicht versionierten `.env` des Servers die exakten Bank-API-Hostnamen
   freigeben. Optional dort die Produktregistrierung als Vorgabe hinterlegen:

   ```dotenv
   FINTS_ALLOWED_HOSTS=bank.example,second-bank.example
   FINTS_PRODUCT_ID=EIGENE_PRODUKTREGISTRIERUNG
   ```

   Dies sind Platzhalter, keine echten Bankadressen oder Registrierungsnummern.
   Keine PIN/TAN in `.env` eintragen. Normales Update mit der bestehenden
   Bereitstellungsvariante durchführen; der externe Caddy-Modus bleibt unterstützt.
   Beim Python-Local-Starter gelten dieselben Umgebungsvariablen; Local Compose
   reicht sie ebenfalls durch. Keine direkte unsichere Netzwerkfreigabe einrichten.
3. Unter **Bankabrufe → Bankverbindung hinzufügen** Namen, achtstellige BLZ,
   FinTS-Adresse, Benutzerkennung und gegebenenfalls Kundenkennung/TAN-Medium
   speichern. Die Produktregistrierung kann stattdessen pro Verbindung in der
   Oberfläche eingetragen werden; ein leeres Feld verwendet die Servervorgabe.
4. **Abrufen** wählen, Von/Bis-Datum und Bank-PIN eingeben. Es werden höchstens
   366 Tage bis heute angefordert. Die Bank kann weniger Historie liefern.
5. Wenn nötig das angebotene TAN-Verfahren auswählen, eine TAN eingeben oder den
   Zugriff in der Bank-App freigeben und **Freigabe prüfen** drücken. Zwischen
   Push-Statusprüfungen mindestens fünf Sekunden warten. Bild-/QR-Challenges
   werden angezeigt; ein animiertes chipTAN-Flickerfeld ist nicht implementiert.
   Wenn verfügbar ein Push-, Photo- oder manuell nutzbares Verfahren wählen.
6. Alle zurückgelieferten SEPA-Konten erscheinen unter der Bank. Der Saldo trägt
   sein eigenes Bankdatum; die Umsatzliste zeigt den angefragten Zeitraum und nur
   gebuchte Umsätze. Der Abrufzeitpunkt ist separat sichtbar. Vorgemerkte Umsätze
   und Kreditlinien werden nicht als gebuchte Beträge dargestellt.

Die ausdrücklich bestätigte Umsatzübernahme und ihr Rücknahmeverlauf sind in [BANK_ADOPTION.md](BANK_ADOPTION.md) beschrieben. Der reine Abruf bleibt davon getrennt.

Es gibt keine automatischen Hintergrundabrufe. Ein neuer Abruf ersetzt nur den
letzten lokalen Abrufstand dieser Bank; er legt keine Kassensturz-Ausgaben an und
verändert keine CSV-Importe, Kategorien, Gruppen oder Diagrammsummen. Dadurch
entstehen beim reinen Anzeigen keine Doppelbuchungen. Negative Bankbeträge sind
Belastungen, positive Gutschriften; dies ist die Bankdarstellung, nicht die
Vorzeichenkonvention des manuellen Ausgabenformulars. Geldbeträge behalten ihre
Währung. Kontostand und Umsatzzeitraum sind voneinander unabhängig.

Pro Installation/Benutzer sind bis zu 20 Bankverbindungen und pro Abruf bis zu 20
SEPA-Konten vorgesehen. Sehr große Antworten/Listen werden abgebrochen, nicht
still gekürzt. Serverabrufe sind an die jeweilige angemeldete Sitzung gebunden.
Andere Benutzer und der Demo-Datensatz sehen sie nicht. Ein Fehler oder Abbruch
ersetzt den bisherigen erfolgreichen Abrufstand nicht. Eine Änderung/Löschung
der Verbindung entfernt ihren bisherigen Abrufstand. Bei Serverneustart oder
Ablauf muss die PIN für einen neuen Abruf erneut eingegeben werden.

### Android

Unter **Mehr → Bankverbindungen öffnen** gibt es dieselben Profile und
Leseabrufe. Der FinTS-Python-Kern läuft über die eingebettete quelloffene
Chaquopy/CPython-Laufzeit direkt auf dem Gerät, ohne Kassensturz-Server. Auf dem
Gerät ist keine separate Server-Hostfreigabe erforderlich. FinTS braucht Internet;
die übrige App und gespeicherte Abrufstände bleiben offline nutzbar. Verbindungen
stehen nur im privaten Datensatz zur Verfügung. Beim Schließen der Bankansicht
wird ein laufender Dialog abgebrochen; während einer Bank-App-Freigabe kann man
zurück zur geöffneten Bankansicht wechseln.

Die neue Laufzeit und Abhängigkeiten vergrößern die APK. Der Quellstand muss vor
der Verwendung als APK gebaut und auf einem echten Gerät getestet werden;
Quelltexttests sind keine Zusicherung einer erfolgreichen Android-Installation.
Es wurden keine Bankzugänge in der Cloud getestet oder APK-Builds gestartet.

### Speicherung und Fehler

PIN und TAN werden nicht in Datenbank, Einstellungen, `.env`, Logs, Git oder
ZIP-Sicherungen gespeichert. Sie werden bei jedem Abruf/Freigabeschritt neu
angefordert und nur im laufenden Prozess benutzt; das ist keine Zusicherung einer
sicheren Speicherlöschung oder verschlüsselten Betriebssystem-Auslagerung.
Profilkennungen und letzter erfolgreicher Abrufstand sind hingegen private
App-Daten: auf dem Server in der jeweiligen Benutzerdatenbank (SQLCipher nur bei
aktivierter optionaler Datenbankverschlüsselung), auf Android im privaten
App-Speicher. Bankverbindungen/Abrufstände gehören nicht zur portablen finanziellen
ZIP-Sicherung und müssen nach einer Wiederherstellung gegebenenfalls neu angelegt
werden. Originale Bankauszüge separat aufbewahren. CSV bleibt unverändert nutzbar.

Bei einem Fehler zuerst Adresse, Produktregistrierung, FinTS-Freischaltung,
Benutzer-/Kundenkennung, TAN-Medium und Bankhinweise prüfen. Es gibt keinen
unbegrenzten automatischen PIN-/TAN-Wiederholungsversuch. Den Bank-PIN nicht mit
dem Kassensturz-Anmeldepasswort verwechseln. Keine Debug-Protokollierung kompletter
Banknachrichten aktivieren und keine privaten Auszüge in Fehlermeldungen posten.

## English

FinTS is optional and read-only: it lists multiple bank connections, their SEPA
accounts, booked balances with bank dates, and booked transactions for a chosen
period (up to 366 days through today). A fixed outgoing-segment allowlist blocks
payments, direct debits, standing orders and PIN changes. Authentication/session
messages and TAN approval needed for reading remain permitted.

Your own product registration is separate from your bank login. It does not
activate FinTS at a bank or guarantee that a specific bank/account supports it.
Obtain the official FinTS HTTPS endpoint, eight-digit bank code and bank user/
customer ID from each bank. On Server/Local, approve exact bank hostnames using
`FINTS_ALLOWED_HOSTS` (comma-separated), optionally set `FINTS_PRODUCT_ID`, then
update using your existing deployment mode. Do not put bank PINs/TANs in `.env`.

Open **Bank downloads → Add bank connection**, enter the profile, then choose
**Download** and provide dates and the bank PIN. Product registration may be
entered per connection, or inherited from the server environment. Select a TAN
method if prompted. Enter the TAN or approve in the bank app and choose **Check
approval**; wait at least five seconds between push status checks. Image/QR
challenges are supported; animated chipTAN flicker is not implemented. Bank-supplied
messages remain in the bank's own language. FinTS capabilities, available history
and authentication depend on each institution.

Explicit reviewed adoption and Undo are described in [BANK_ADOPTION.md](BANK_ADOPTION.md). Downloading alone remains separate.

Each successful read replaces that bank's last cached download. It never imports
expenses, changes CSV entries or affects expense totals. Bank debits are negative,
credits positive; currencies are retained. The booked balance has its own date
and is independent of the selected transaction period. Pending transactions are
excluded. There are no scheduled/background bank requests. Failures/cancellation
keep the previous successful snapshot; editing/removing a profile clears its cache.
Demo disables live access; Server isolates profiles by user and approval by session.
Large results fail rather than being silently truncated (20 connections, up to 20
accounts per download, bounded responses and transaction counts).

Android provides **More → Open bank connections** and runs the same reader on-device
with bundled open-source Chaquopy/CPython, without a Kassensturz server. No separate
server hostname allowlist is needed there. Internet is required for downloading;
saved results remain viewable offline. The embedded runtime increases APK size.
The new APK must be built and tested on a physical device; no build or live-bank
acceptance is implied by the source update. No build was triggered in the Cloud.

PIN/TAN are used in process memory only, never persisted/exported/logged by the
integration; this does not promise secure memory erasure or encrypted OS swap.
Profile identifiers and cached bank data are stored privately in the user's server
database (encrypted only if SQLCipher was enabled) or Android app storage. They
are excluded from portable financial ZIP backups; recreate profiles after restore
if needed. Keep original statements separately. Never post credentials or real
financial data in issues. Check bank support, endpoint, product registration,
login/customer ID and TAN medium before retrying a failed read.
