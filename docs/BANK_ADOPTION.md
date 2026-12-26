# Bankübernahme / Bank adoption (1.6.0)

Unter Bankabrufe → Umsätze übernehmen ein vorhandenes Bank-Zahlungsmittel zuordnen. Die Vorschau unterscheidet neue, bereits übernommene und unklare Umsätze. Händlertext, Kategorie und Notizen bearbeiten; Gutschriften ausdrücklich als Einnahme, Erstattung oder Umbuchung einordnen. Mögliche CSV-/manuelle Treffer bewusst zuordnen, zusätzlich anlegen oder überspringen. Eigene Umbuchungen können mit früher übernommenen Gegenbuchungen verbunden werden. Erst Bestätigen schreibt in die Übersicht. Kein Zahlungsauftrag wird an die Bank gesendet.

## Verlauf und Rückgängig

Jede Übernahme erhält einen eigenen Verlaufseintrag. Rückgängig entfernt dessen neue Buchungen und stellt zuvor vorhandene Texte, Notizen und Umbuchungsverknüpfungen wieder her. Unabhängige Einträge bleiben erhalten. Spätere Änderungen, neue Belege, Gruppen, Vermögensverknüpfungen oder abhängige Übernahmen blockieren die Rücknahme statt neuere Arbeit zu überschreiben. Zuerst abhängige spätere Vorgänge rückgängig machen. Zurückgenommene Vorgänge bleiben sichtbar; CSV-Rückgängig ist getrennt.

Die vollständige ZIP-Sicherung überträgt diesen Verlauf, Quellkennungen und Kontozuordnungen im Format 4. Alte Apps können Format 4 nicht lesen; Zielinstallation zuerst aktualisieren. Sicherungen enthalten private Finanzdaten und Änderungshistorie. PIN/TAN, Zugangsprofile und Abrufcache bleiben ausgeschlossen.

## Grenzen

Eindeutige Bankreferenzen werden verwendet, sofern vorhanden. Andernfalls zählen unveränderte Bankfelder samt identischen Vorkommen einzeln; zwei gleiche Käufe bleiben zwei Buchungen. Wiederholte vollständige Abrufe werden erkannt. Bei geänderten/verkürzten Antworten und zweifelhaften Treffern bleibt manuelle Prüfung nötig. Eine Garantie für eindeutige Bankdaten ohne belastbare Referenz gibt es nicht. Ein gelöschter importierter Eintrag gilt weiterhin als übernommen, bis sein Vorgang rückgängig gemacht wird. Bestätigte eindeutige Kategorien desselben Händlers können wiederverwendet werden, sonst bleibt Unkategorisiert. Nur EUR, höchstens 10.000 gebuchte Umsätze pro Übernahme. Keine automatische Währungsumrechnung oder Hintergrundübernahme. Eine geänderte Vorschau erfordert erneute Prüfung.

Umbuchungen erfordern einen entgegengesetzten Betrag, ein anderes eigenes Konto und höchstens drei Tage Abstand. Kontohinweise helfen; Betrag und Datum allein führen nicht zu einer automatischen Verknüpfung. Beide Buchungen bleiben einzeln erhalten und verschwinden effektiv. Bestehende Gemeinschaftskonto-Anteile bleiben erhalten.

## English

Under Bank downloads choose Adopt transactions, map to an existing bank payment method, review new/known/uncertain rows and explicitly classify credits as income, reimbursement or own transfer. Edit descriptions, notes and categories before confirming. Exact adopted sources are skipped; possible CSV/manual matches require a decision. Repeated identical rows keep separate occurrences. Missing references and changed/partial histories may require manual review. EUR only, up to 10,000 booked rows, no background adoption.

Confirm own-transfer proposals against an earlier entry from another account. Both entries retain their original dates and are neutral in effective costs. Shared-account settings remain intact. Each confirmed adoption has its own history item and Undo: new entries removed, previous descriptions/notes/classification/links restored. Unrelated later entries survive; conflicting changes and dependent adoptions block undo rather than being overwritten. Undo dependent newer batches first. Already undone items remain visible.

Full ZIP backups preserve adoption history, source identities and account mappings in portable format 4. Update the destination before restoring. Bank credentials and live profile/cache remain excluded. Android compilation/device acceptance is separate; no real bank calls, paid builds or jobs were run for this source feature.
