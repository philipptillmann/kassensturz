# Android-App installieren

Voraussetzung: Android 9 oder neuer. Die App speichert ihre Daten auf dem Telefon
und funktioniert auch im Flugmodus.

Neue Builds werden erst nach ausdrücklicher Zustimmung zu möglichen Kosten
gestartet. Ein Push allein erzeugt keine neue APK.

## APK herunterladen

1. Auf GitHub [Actions → Android standalone](https://github.com/philipptillmann/kassensturz/actions/workflows/android.yml) öffnen und gegebenenfalls anmelden.
2. Den neuesten erfolgreichen Lauf für den Branch **android-standalone** öffnen.
3. Unter **Artifacts** die Datei **kassensturz-android-debug** herunterladen.
4. Das ZIP entpacken. Darin liegt **app-debug.apk**.

## Auf dem Telefon installieren

1. Die APK auf das Telefon übertragen oder dort herunterladen.
2. In der Dateien-App **app-debug.apk** antippen.
3. Falls Android fragt, für diese Dateien-App bzw. den Browser **Apps aus dieser Quelle installieren** erlauben.
4. **Installieren** wählen und anschließend **Kassensturz** öffnen.

Es wird keine Serveradresse und kein Serverpasswort benötigt. Oben rechts
zwischen **Privat** und **Demo** wechseln. **Demo** enthält Beispieldaten;
**Privat** beginnt leer. Über **+ Buchung** den ersten eigenen Eintrag anlegen.

## Daten sichern und Updates installieren

Unter **Mehr → Vollständige Sicherung erstellen** eine ZIP-Datei außerhalb der
App speichern. Sie enthält den ausgewählten Datensatz einschließlich Belegen.
Privat und Demo werden getrennt gesichert.

Beim Auswählen einer Sicherung zeigt die App vor dem Ersetzen die Anzahl der
Buchungen und Belege sowie Datensatz und Zeitpunkt an, soweit diese Angaben
in der Datei vorhanden sind. Abbrechen ändert keine Daten. Auch ältere ZIPs
bleiben verwendbar; der vollständige Archivinhalt wird beim Wiederherstellen
geprüft. Eine abgelehnte Sicherung lässt die bisherigen Daten unverändert.

Eine neue APK über die vorhandene App installieren. Bei gleicher Signatur bleiben
die Daten erhalten. Die aktuellen APKs sind Testversionen mit Debug-Signatur.
Falls Android wegen einer abweichenden Signatur ein Update ablehnt, zuerst mit
der noch installierten App sichern. Eine Deinstallation löscht lokale Daten;
nach einer Neuinstallation die Sicherung über **Mehr → Sicherung wiederherstellen**
einlesen. Eine dauerhafte Release-Signatur wird vor einer regulären Veröffentlichung eingerichtet.

## Bisherige Serverdaten übernehmen

Die Anleitung und das Exportkommando stehen im Abschnitt
[Move one existing server account to Android](README.md#move-one-existing-server-account-to-android).
Der Export wählt genau einen Benutzer aus und erzeugt eine ZIP-Datei mit dessen
Finanzdaten und Belegen. Die ZIP auf das Telefon übertragen und in **Privat**
unter **Mehr → Sicherung wiederherstellen** auswählen. Dieser Vorgang ersetzt
den ausgewählten lokalen Datensatz; vorher vorhandene lokale Daten sichern.
Anschließend Beträge, Gruppen und Belege prüfen. Server und Android-App arbeiten
danach unabhängig; es gibt keine automatische Synchronisierung.

## Belege

In einer Buchung **Beleg fotografieren** oder **Belegfoto auswählen** wählen.
Das Foto wird als komprimiertes JPEG mit der Buchung gespeichert.
**Text aus Beleg lesen** erkennt Text lokal. Ergebnis prüfen und in die Notizen
übernehmen; ein erkannter Gesamtbetrag kann optional übernommen werden.
HEIC-Unterstützung hängt vom Bilddecoder des Android-Geräts ab.

## Auf dem Telefon testen

Für den ersten Durchlauf **Demo** auswählen:

1. **Übersicht**, **Diagramme** und **Buchungen** öffnen und zwischen Monaten wechseln.
2. Eine Ausgabe, eine Erstattung und eine Einnahme anlegen. Einen Eintrag bearbeiten und löschen.
3. Eine Ausgabe und eine Erstattung derselben Gruppe zuordnen. **Effektive Kosten** einschalten und die Summe prüfen.
4. Eine Buchung in Positionen aufteilen. Nur einer Position eine Gruppe geben und die übrige Position außerhalb der Gruppe lassen.
5. Ein eigenes Konto mit 50 % Anteil konfigurieren. Eine Buchung mit diesem Zahlungsmittel erfassen und die effektive Summe prüfen.
6. Einen Beleg fotografieren, speichern, erneut öffnen und die Lesbarkeit prüfen. Auch ein HEIC-Bild aus der Dateien-App ausprobieren, falls vorhanden.
7. **Text aus Beleg lesen** ausprobieren und das Ergebnis prüfen.
8. Flugmodus einschalten, die App neu öffnen und Buchungen sowie OCR erneut testen.
9. Eine vollständige Demo-Sicherung erstellen. Danach einen Eintrag ändern und die Sicherung zurückspielen; Beträge und Beleg müssen wieder vorhanden sein.
10. Zwischen **Demo** und **Privat** wechseln und prüfen, dass die Daten getrennt bleiben.

Fehler bitte mit Android-Version, Gerätemodell und den Schritten zum Nachstellen
melden. Bei Screenshots aus dem privaten Datensatz sensible Angaben ausblenden.
Für das Testen per APK sind kein Computer, Emulator oder USB-Debugging erforderlich.

## FinTS ab 1.4.0

Unter Mehr → Bankverbindungen öffnen lassen sich Kontostände und gebuchte Umsätze
mehrerer Banken lesend abrufen. Dafür braucht das Telefon Internet, die offizielle
FinTS-Adresse der Bank, ihre Benutzer-/Kundenkennung und die eigene
Produktregistrierung. Es gibt keine Zahlungsfunktionen und keine PIN-/TAN-Speicherung.
Die übrige App und gespeicherte Abrufstände bleiben offline nutzbar.
[Einrichtung und Grenzen](docs/FINTS.md).

Beim Bauen wird jetzt die freie Chaquopy-16.1/CPython-3.11-Laufzeit mit
python-fints eingebettet. Für einen lokalen Android-Studio/Gradle-Build zusätzlich
Python 3.11 auf dem Entwicklungsrechner installieren und im PATH bereitstellen.
Das Telefon benötigt keine separate Python-Installation. Die weiterhin rein
manuelle GitHub-Workflow-Konfiguration enthält dafür setup-python 3.11; ein Push
startet sie nicht. Die APK wird durch die Laufzeit größer. Neue Builds bleiben
zustimmungspflichtig; der Quellstand allein ist keine getestete APK.
