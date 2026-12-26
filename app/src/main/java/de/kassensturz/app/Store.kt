package de.kassensturz.app

import android.content.ContentValues
import android.content.Context
import android.database.sqlite.SQLiteDatabase
import android.database.sqlite.SQLiteOpenHelper
import org.json.JSONArray
import org.json.JSONObject
import java.io.InputStream
import java.io.OutputStream
import java.time.LocalDate
import java.util.zip.ZipEntry
import java.util.zip.ZipInputStream
import java.util.zip.ZipOutputStream

private fun values(vararg pairs: Pair<String, Any?>) = ContentValues().apply { pairs.forEach { (key, value) ->
    when (value) { null -> putNull(key); is String -> put(key,value); is Long -> put(key,value); is Int -> put(key,value); is ByteArray -> put(key,value); else -> error("Unsupported value") }
} }
private fun JSONObject.exactLong(key: String): Long {
    val raw=get(key).toString()
    require(Regex("-?[0-9]+").matches(raw)) { ("" + L10n.t("Ungültiger ganzzahliger Wert: ") + (key)) }
    return raw.toLong()
}
private fun JSONArray.objects() = (0 until length()).map { getJSONObject(it) }
private fun JSONArray.strings() = (0 until length()).map { getString(it) }

data class BackupSummary(val entries: Int, val receipts: Int, val dataset: String, val createdAt: String)

data class Snapshot(val entries: List<Entry>, val categories: List<String>, val payments: List<String>, val accounts: List<Account>, val transfers: List<Transfer>, val ignored: List<Transfer> = emptyList(), val paymentTypes: Map<String,String> = emptyMap(), val wealth: JSONObject = Wealth.empty())

class Store(context: Context, val demo: Boolean) : SQLiteOpenHelper(context, if (demo) "demo.sqlite3" else "private.sqlite3", null, 7) {
    override fun onConfigure(db: SQLiteDatabase) { db.setForeignKeyConstraintsEnabled(true) }
    override fun onCreate(db: SQLiteDatabase) {
        db.execSQL("CREATE TABLE categories(name TEXT PRIMARY KEY NOT NULL)")
        db.execSQL("CREATE TABLE payments(name TEXT PRIMARY KEY NOT NULL)")
        db.execSQL("CREATE TABLE entries(id INTEGER PRIMARY KEY AUTOINCREMENT,date TEXT NOT NULL,merchant TEXT NOT NULL,amount INTEGER NOT NULL,category TEXT NOT NULL REFERENCES categories(name) ON UPDATE CASCADE,payment TEXT NOT NULL,kind TEXT NOT NULL,notes TEXT NOT NULL,group_name TEXT NOT NULL,parts TEXT NOT NULL,counterparty TEXT NOT NULL,import_key TEXT UNIQUE,expected_contribution INTEGER)")
        db.execSQL("CREATE TABLE receipts(entry_id INTEGER PRIMARY KEY REFERENCES entries(id) ON DELETE CASCADE,image BLOB NOT NULL)")
        db.execSQL("CREATE TABLE accounts(name TEXT PRIMARY KEY REFERENCES payments(name),share INTEGER NOT NULL,share_income INTEGER NOT NULL,iban TEXT NOT NULL)")
        db.execSQL("CREATE TABLE transfers(outgoing INTEGER PRIMARY KEY REFERENCES entries(id) ON DELETE CASCADE,incoming INTEGER UNIQUE REFERENCES entries(id) ON DELETE CASCADE,manual INTEGER NOT NULL DEFAULT 1)")
        db.execSQL("CREATE TABLE ignored(outgoing INTEGER NOT NULL REFERENCES entries(id) ON DELETE CASCADE,incoming INTEGER NOT NULL REFERENCES entries(id) ON DELETE CASCADE,PRIMARY KEY(outgoing,incoming))")
        createCsvUndo(db)
        createPaymentTypes(db)
        createWealth(db)
        createBankAdoption(db)
        listOf("Unkategorisiert","Lebensmittel","Wohnen","Mobilität","Freizeit","Ausgehen","Shopping","Gesundheit","Gehalt","Geschenke","Sonstige Einnahmen").forEach { db.insertOrThrow("categories",null,values("name" to it)) }
        listOf("Bar","PayPal","Bankkarte").forEach { db.insertOrThrow("payments",null,values("name" to it)) }
        if (demo) seed(db)
    }
    override fun onUpgrade(db: SQLiteDatabase, old: Int, new: Int) {
        require(old >= 1 && new <= 7) { ("" + L10n.t("Unbekannte Datenbankversion ") + (old) + L10n.t(" → ") + (new)) }
        if(old < 7) {
            createBankAdoption(db)
            db.execSQL("ALTER TABLE transfers ADD COLUMN manual INTEGER NOT NULL DEFAULT 1")
        }
        if(old < 5) createWealth(db)
        if(old < 6 && !db.rawQuery("PRAGMA table_info(entries)",null).use { c -> var found=false;while(c.moveToNext()) { if(c.getString(1)=="expected_contribution")found=true };found }) db.execSQL("ALTER TABLE entries ADD COLUMN expected_contribution INTEGER")
        if(old < 4) createPaymentTypes(db)
        if(old < 3) createCsvUndo(db)
        if(old < 2) db.insertWithOnConflict("categories",null,values("name" to "Ausgehen"),SQLiteDatabase.CONFLICT_IGNORE)
    }
    private fun createPaymentTypes(db:SQLiteDatabase) { db.execSQL("CREATE TABLE payment_types(name TEXT PRIMARY KEY REFERENCES payments(name) ON DELETE CASCADE,kind TEXT NOT NULL CHECK(kind IN ('cash','other')))") }
    private fun createWealth(db:SQLiteDatabase) { db.execSQL("CREATE TABLE IF NOT EXISTS wealth_state(id INTEGER PRIMARY KEY CHECK(id=1),data TEXT NOT NULL)") }
    private fun wealth(db:SQLiteDatabase=readableDatabase): JSONObject = db.rawQuery("SELECT data FROM wealth_state WHERE id=1",null).use { c -> if(c.moveToFirst())JSONObject(c.getString(0)) else Wealth.empty() }
    private fun putWealth(db:SQLiteDatabase, d:JSONObject) { Wealth.validate(d);db.insertWithOnConflict("wealth_state",null,values("id" to 1,"data" to d.toString()),SQLiteDatabase.CONFLICT_REPLACE) }
    private val providerContext=context.applicationContext
    fun wealthCommand(command:JSONObject) = transaction { db ->
        val current=wealth(db)
        val next=if(command.optString("op")=="provider-snapshot") ProviderCore.call(providerContext,"apply",JSONObject().put("doc",current).put("command",command)) else Wealth.apply(current,command)
        validateWealthLinks(db,next)
        putWealth(db,next)
    }
    private fun validateWealthLinks(db:SQLiteDatabase, next:JSONObject) {
        Wealth.events(next).forEach { e ->
            val linked=e.getJSONArray("entries");val signs=mutableListOf<Boolean>()
            repeat(linked.length()) { i ->
                db.rawQuery("SELECT amount,kind,group_name,parts FROM entries WHERE id=?",arrayOf(linked.getLong(i).toString())).use { c ->
                    require(c.moveToFirst() && c.getString(1)=="expense" && c.getString(2).isEmpty() && JSONArray(c.getString(3)).length()==0 && kotlin.math.abs(c.getLong(0))==e.num("amount")) { L10n.t("Nur passende, ungeteilte Bankbuchungen ohne Gruppe zuordnen.") }
                    signs.add(c.getLong(0)>0)
                }
            }
            require(signs.size<2 || signs[0]!=signs[1]) { L10n.t("Zwei Bankbuchungen müssen entgegengesetzte Vorzeichen haben.") }
        }
    }
    fun refreshWealthQuote(id:Long, name:String, key:String) {
        val original=wealth();val a=Wealth.asset(original,id) ?: error(L10n.t("Depot fehlt."))
        val p=a.getJSONArray("positions").rows().first { it.getString("name")==name }
        val quote=WealthQuotes.fetch(p.getString("symbol"),key)
        transaction { db ->
            val latest=wealth(db);val current=Wealth.asset(latest,id)?.getJSONArray("positions")?.rows()?.find { it.getString("name")==name } ?: error(L10n.t("Position fehlt."))
            require(current.toString()==p.toString()) { L10n.t("Position inzwischen geändert.") }
            require(quote.second>=current.getString("date")) { L10n.t("Anbieter liefert älteren Kurs; gespeicherter Kurs bleibt erhalten.") }
            current.put("price",quote.first).put("date",quote.second);putWealth(db,latest)
        }
    }
    fun configurePayment(name:String,kind:String,account:Account?=null) = transaction { db ->
        val cleaned=name.trim();require(cleaned.isNotEmpty() && cleaned.length<=60 && kind in listOf("cash","bank","other")) { L10n.t("Ungültiges Zahlungsmittel.") }
        if(kind=="bank") { require(account!=null && account.name==cleaned) { L10n.t("Kontoeinstellungen fehlen.") };configure(account) }
        else {
            db.insertWithOnConflict("payments",null,values("name" to cleaned),SQLiteDatabase.CONFLICT_IGNORE)
            for(table in listOf("transfers","ignored")) db.delete(table,"outgoing IN (SELECT id FROM entries WHERE payment=?) OR incoming IN (SELECT id FROM entries WHERE payment=?)",arrayOf(cleaned,cleaned))
            db.delete("accounts","name=?",arrayOf(cleaned))
            db.insertWithOnConflict("payment_types",null,values("name" to cleaned,"kind" to kind),SQLiteDatabase.CONFLICT_REPLACE)
            reconcile()
        }
    }
    private fun createCsvUndo(db: SQLiteDatabase) {
        db.execSQL("CREATE TABLE csv_undo(id INTEGER PRIMARY KEY CHECK(id=1),token TEXT NOT NULL,created_at TEXT NOT NULL)")
        db.execSQL("CREATE TABLE csv_undo_entries(entry_id INTEGER PRIMARY KEY REFERENCES entries(id) ON DELETE CASCADE)")
    }
    data class CsvUndo(val token:String,val createdAt:String,val count:Int)
    fun lastCsvImport(): CsvUndo? = readableDatabase.rawQuery("SELECT token,created_at,(SELECT count(*) FROM csv_undo_entries) FROM csv_undo WHERE id=1",null).use { c ->
        if(c.moveToFirst()) CsvUndo(c.getString(0),c.getString(1),c.getInt(2)) else null
    }
    fun revertCsvImport(token:String): Int = transaction { db ->
        val linked=Wealth.linked(wealth(db))
        require(db.rawQuery("SELECT entry_id FROM csv_undo_entries",null).use { c -> var safe=true;while(c.moveToNext())if(c.getLong(0) in linked)safe=false;safe }) { L10n.t("Zuerst Bankzuordnungen dieses Imports im Vermögensjournal aufheben.") }
        val current=lastCsvImport()
        require(current!=null && current.token==token) { L10n.t("CSV-Import hat sich geändert oder wurde bereits rückgängig gemacht. Bitte erneut prüfen.") }
        val removed=db.delete("entries","id IN (SELECT entry_id FROM csv_undo_entries)",null)
        db.delete("csv_undo_entries",null,null);db.delete("csv_undo",null,null)
        reconcile()
        removed
    }
    private fun partsJson(parts: List<Part>) = JSONArray().apply { parts.forEach { p -> put(JSONObject().put("name",p.name).put("amount",p.amount).put("category",p.category).put("group",p.group ?: JSONObject.NULL)) } }.toString()
    private fun parseParts(raw: String) = JSONArray(raw).objects().map { Part(it.getString("name"),it.exactLong("amount"),it.getString("category"),if (it.isNull("group")) null else it.getString("group")) }
    private fun putEntry(db: SQLiteDatabase, e: Entry): Long {
        Ledger.validate(e)
        require(db.rawQuery("SELECT 1 FROM categories WHERE name=?",arrayOf(e.category)).use { it.moveToFirst() }) { L10n.t("Kategorie existiert nicht.") }
        e.parts.forEach { p -> require(db.rawQuery("SELECT 1 FROM categories WHERE name=?",arrayOf(p.category)).use { it.moveToFirst() }) { L10n.t("Positionskategorie existiert nicht.") } }
        if (e.payment.isNotEmpty()) db.insertWithOnConflict("payments",null,values("name" to e.payment),SQLiteDatabase.CONFLICT_IGNORE)
        val v = values("date" to e.date,"merchant" to e.merchant.trim(),"amount" to e.amount,"category" to e.category,"payment" to e.payment,"kind" to e.kind,"notes" to e.notes,"group_name" to e.group.trim(),"parts" to partsJson(e.parts),"counterparty" to e.counterparty,"import_key" to e.importKey,"expected_contribution" to e.expectedContribution)
        return if (e.id == 0L) db.insertOrThrow("entries",null,v) else { require(db.update("entries",v,"id=?",arrayOf(e.id.toString())) == 1) { L10n.t("Buchung nicht gefunden.") }; e.id }
    }
    fun save(e: Entry, receipt: ByteArray? = null, removeReceipt: Boolean = false): Long = transaction { db ->
        require(e.id !in Wealth.linked(wealth(db))) { L10n.t("Zuerst Bankzuordnung im Vermögensjournal aufheben.") }
        val id = putEntry(db,e)
        // Editing either leg invalidates an earlier manual transfer pairing.
        db.delete("transfers","outgoing=? OR incoming=?",arrayOf(id.toString(),id.toString()))
        if (removeReceipt) db.delete("receipts","entry_id=?",arrayOf(id.toString()))
        if (receipt != null) {
            require(receipt.size <= 4_000_000 && receipt.size > 2 && receipt[0] == 0xff.toByte() && receipt[1] == 0xd8.toByte()) { L10n.t("Ungültiges JPEG.") }
            db.insertWithOnConflict("receipts",null,values("entry_id" to id,"image" to receipt),SQLiteDatabase.CONFLICT_REPLACE)
        }
        reconcile()
        id
    }
    fun delete(id: Long) { require(id !in Wealth.linked(wealth())) { L10n.t("Zuerst Bankzuordnung im Vermögensjournal aufheben.") };writableDatabase.delete("entries","id=?",arrayOf(id.toString())) }
    fun receipt(id: Long): ByteArray? = readableDatabase.rawQuery("SELECT image FROM receipts WHERE entry_id=?",arrayOf(id.toString())).use { if (it.moveToFirst()) it.getBlob(0) else null }
    fun snapshot(): Snapshot {
        val db = readableDatabase
        val entries = db.rawQuery("SELECT e.*,EXISTS(SELECT 1 FROM receipts WHERE entry_id=e.id) AS has_receipt FROM entries e ORDER BY date DESC,id DESC",null).use { c ->
            buildList { while (c.moveToNext()) {
                fun s(key: String) = c.getString(c.getColumnIndexOrThrow(key))
                add(Entry(c.getLong(0),s("date"),s("merchant"),c.getLong(c.getColumnIndexOrThrow("amount")),s("category"),s("payment"),s("kind"),s("notes"),s("group_name"),parseParts(s("parts")),c.getInt(c.getColumnIndexOrThrow("has_receipt")) == 1,s("counterparty"),c.getColumnIndexOrThrow("import_key").let { if (c.isNull(it)) null else c.getString(it) },expectedContribution=c.getColumnIndexOrThrow("expected_contribution").let { if(c.isNull(it)) null else c.getLong(it) }))
            } }
        }
        fun names(table: String) = db.rawQuery("SELECT name FROM $table ORDER BY name COLLATE NOCASE",null).use { c -> buildList { while(c.moveToNext()) add(c.getString(0)) } }
        val accounts = db.rawQuery("SELECT * FROM accounts ORDER BY name",null).use { c -> buildList { while(c.moveToNext()) add(Account(c.getString(0),c.getInt(1),c.getInt(2)==1,c.getString(3))) } }
        val transfers = db.rawQuery("SELECT * FROM transfers",null).use { c -> buildList { while(c.moveToNext()) add(Transfer(c.getLong(0),c.getLong(1))) } }
        val ignored=db.rawQuery("SELECT * FROM ignored",null).use { c -> buildList { while(c.moveToNext()) add(Transfer(c.getLong(0),c.getLong(1))) } }
        val types=db.rawQuery("SELECT name,kind FROM payment_types",null).use { c -> buildMap<String,String> { while(c.moveToNext())put(c.getString(0),c.getString(1)) } }
        val wealth=wealth(db);val linked=Wealth.linked(wealth)
        return Snapshot(entries.map { it.copy(wealthTransfer=it.id in linked) },names("categories"),names("payments"),accounts,transfers,ignored,types,wealth)
    }
    fun addName(name: String, category: Boolean) {
        val cleaned = name.trim(); require(cleaned.isNotEmpty() && cleaned.length <= 60) { L10n.t("Name: 1–60 Zeichen.") }
        writableDatabase.insertOrThrow(if(category) "categories" else "payments",null,values("name" to cleaned))
    }
    fun renameCategory(old: String, name: String) = transaction { db ->
        val cleaned = name.trim(); require(cleaned.isNotEmpty() && cleaned.length <= 60) { L10n.t("Name: 1–60 Zeichen.") }
        require(db.update("categories",values("name" to cleaned),"name=?",arrayOf(old))==1) { L10n.t("Kategorie fehlt.") }
        db.rawQuery("SELECT id,parts FROM entries",null).use { c -> while(c.moveToNext()) {
            val parts = parseParts(c.getString(1)).map { if(it.category == old) it.copy(category=cleaned) else it }
            db.update("entries",values("parts" to partsJson(parts)),"id=?",arrayOf(c.getLong(0).toString()))
        } }
    }
    fun configure(account: Account, autoMatch: Boolean = true) = transaction { db ->
        require(account.name.isNotBlank() && account.name.length <= 60 && account.share in 0..10000) { L10n.t("Ungültige Kontoeinstellungen.") }
        val iban = normalizeIban(account.iban)
        require(iban.isEmpty() || !db.rawQuery("SELECT 1 FROM accounts WHERE iban=? AND name!=?",arrayOf(iban,account.name)).use { it.moveToFirst() }) { L10n.t("IBAN bereits vergeben.") }
        db.insertWithOnConflict("payments",null,values("name" to account.name),SQLiteDatabase.CONFLICT_IGNORE)
        db.delete("payment_types","name=?",arrayOf(account.name))
        // UPDATE instead of REPLACE: preserve foreign-key identity.
        val v = values("share" to account.share,"share_income" to if(account.shareIncome) 1 else 0,"iban" to iban)
        if (db.update("accounts",v,"name=?",arrayOf(account.name))==0) { v.put("name",account.name); db.insertOrThrow("accounts",null,v) }
        if(autoMatch) reconcile()
    }
    fun link(pair: Transfer) = transaction { db ->
        val entries = snapshot().entries.associateBy { it.id }
        val a = entries[pair.outgoing] ?: error(L10n.t("Buchung fehlt.")); val b = entries[pair.incoming] ?: error(L10n.t("Buchung fehlt."))
        require(a.amount > 0 && b.amount == -a.amount && a.payment.isNotEmpty() && b.payment.isNotEmpty() && a.payment != b.payment && a.group.isEmpty() && b.group.isEmpty() && (a.parts+b.parts).none { !it.group.isNullOrEmpty() }) { L10n.t("Keine passenden Gegenbuchungen. Gruppen zuerst entfernen.") }
        require(snapshot().accounts.map { it.name }.containsAll(listOf(a.payment,b.payment))) { L10n.t("Beide Zahlungsmittel als eigene Konten konfigurieren.") }
        require(!db.rawQuery("SELECT 1 FROM transfers WHERE outgoing IN (?,?) OR incoming IN (?,?)",arrayOf(a.id.toString(),b.id.toString(),a.id.toString(),b.id.toString())).use { it.moveToFirst() }) { L10n.t("Buchung bereits zugeordnet.") }
        db.insertOrThrow("transfers",null,values("outgoing" to a.id,"incoming" to b.id))
    }
    fun unlink(pair: Transfer) = transaction { db ->
        db.delete("transfers","outgoing=?",arrayOf(pair.outgoing.toString()))
        db.insertWithOnConflict("ignored",null,values("outgoing" to pair.outgoing,"incoming" to pair.incoming),SQLiteDatabase.CONFLICT_IGNORE)
    }
    fun reconsider(pair: Transfer) { writableDatabase.delete("ignored","outgoing=? AND incoming=?",arrayOf(pair.outgoing.toString(),pair.incoming.toString())) }
    fun transferCandidates(): List<Transfer> { val s=snapshot();return TransferMatcher.candidates(s.entries,s.accounts,s.transfers,s.ignored) }
    private fun reconcile() {
        val s=snapshot()
        val sources=adoptionState().getJSONObject("sources")
        val adopted=sources.keys().asSequence().map { sources.getJSONObject(it).getLong("entry_id") }.toSet()
        TransferMatcher.automatic(s.entries.filter { it.id !in adopted },s.accounts,s.transfers,s.ignored).forEach { pair -> writableDatabase.insertOrThrow("transfers",null,values("outgoing" to pair.outgoing,"incoming" to pair.incoming,"manual" to 0)) }
    }
    fun previewImport(entries: List<Entry>): Pair<Int,Int> {
        val known=readableDatabase.rawQuery("SELECT import_key FROM entries WHERE import_key IS NOT NULL",null).use { c ->
            mutableSetOf<String>().apply { while(c.moveToNext()) add(c.getString(0)) }
        }
        var skipped=0
        entries.forEach { e ->
            Ledger.validate(e)
            if(e.importKey != null && !known.add(e.importKey)) skipped++
        }
        return (entries.size-skipped) to skipped
    }
    fun importEntries(entries: List<Entry>): Pair<Int,Int> = transaction { db ->
        var imported=0; var skipped=0
        entries.forEach { e ->
            if(e.importKey != null && db.rawQuery("SELECT 1 FROM entries WHERE import_key=?",arrayOf(e.importKey)).use { it.moveToFirst() }) skipped++
            else {
                if(imported==0) {
                    db.delete("csv_undo_entries",null,null);db.delete("csv_undo",null,null)
                    db.insertOrThrow("csv_undo",null,values("id" to 1,"token" to java.util.UUID.randomUUID().toString(),"created_at" to java.time.Instant.now().toString()))
                }
                val id=putEntry(db,e.copy(id=0))
                db.insertOrThrow("csv_undo_entries",null,values("entry_id" to id));imported++
            }
        }
        reconcile()
        imported to skipped
    }
    private fun <T> transaction(action: (SQLiteDatabase) -> T): T {
        val db=writableDatabase; db.beginTransaction()
        try { val result=action(db); db.setTransactionSuccessful(); return result } finally { db.endTransaction() }
    }
    private fun seed(db: SQLiteDatabase) {
        val today=LocalDate.now()
        for (i in 0L..11L) {
            val month=today.withDayOfMonth(1).minusMonths(i)
            listOf(
                Entry(date=month.plusDays(1).toString(),merchant="Gehalt · Beispiel",amount=-285000,category="Gehalt",payment="Bankkarte",kind="income"),
                Entry(date=month.plusDays(2).toString(),merchant="Miete",amount=85000,category="Wohnen",payment="Bankkarte"),
                Entry(date=month.plusDays(4).toString(),merchant="Supermarkt",amount=5480+i*137,category="Lebensmittel",payment="Bankkarte"),
                Entry(date=month.plusDays(8).toString(),merchant="Wochenmarkt",amount=2310+i*53,category="Lebensmittel",payment="Bar"),
                Entry(date=month.plusDays(11).toString(),merchant="Bahn",amount=2900+i*120,category="Mobilität",payment="Bankkarte"),
                Entry(date=month.plusDays(15).toString(),merchant="Restaurant",amount=4200,category="Freizeit",payment="Bankkarte",group="Abendessen ${month}"),
                Entry(date=month.plusDays(16).toString(),merchant="Anteil von Alex",amount=-2100,category="Freizeit",payment="PayPal",group="Abendessen ${month}",notes="Erstattung als negative Ausgabe")
            ).forEach { putEntry(db,it) }
        }
    }
    private fun entryJson(e: Entry) = JSONObject().put("id",e.id).put("date",e.date).put("merchant",e.merchant).put("amount",e.amount).put("category",e.category).put("payment",e.payment).put("kind",e.kind).put("notes",e.notes).put("group",e.group).put("parts",JSONArray(partsJson(e.parts))).put("receipt",e.receipt).put("counterparty",e.counterparty).put("import_key",e.importKey ?: JSONObject.NULL).put("expected_contribution",e.expectedContribution ?: JSONObject.NULL)
    private fun createBankAdoption(db:SQLiteDatabase) {
        db.execSQL("CREATE TABLE IF NOT EXISTS bank_adoption_state(id INTEGER PRIMARY KEY CHECK(id=1),data TEXT NOT NULL)")
    }
    private fun adoptionState(db:SQLiteDatabase=readableDatabase):JSONObject = db.rawQuery("SELECT data FROM bank_adoption_state WHERE id=1",null).use { c ->
        if(c.moveToFirst())JSONObject(c.getString(0)) else JSONObject().put("mappings",JSONObject()).put("sources",JSONObject()).put("batches",JSONArray())
    }
    private fun transferFlags(db:SQLiteDatabase=readableDatabase):Map<Long,Int> = db.rawQuery("SELECT outgoing,manual FROM transfers",null).use { c -> buildMap { while(c.moveToNext())put(c.getLong(0),c.getInt(1)) } }
    private fun portableState(db:SQLiteDatabase=readableDatabase):JSONObject {
        val s=snapshot();val flags=transferFlags(db)
        return JSONObject().put("categories",JSONArray(s.categories)).put("payments",JSONArray(s.payments))
            .put("entries",JSONArray().apply { s.entries.forEach { e ->
                put(entryJson(e).put("shortcut_source",false).put("receipt_hash",receipt(e.id)?.let { image -> java.security.MessageDigest.getInstance("SHA-256").digest(image).joinToString("") { "%02x".format(it) } } ?: JSONObject.NULL))
            } })
            .put("accounts",JSONArray().apply { s.accounts.forEach { put(JSONObject().put("name",it.name).put("share",it.share).put("share_income",it.shareIncome).put("iban",it.iban)) } })
            .put("transfers",JSONArray().apply { s.transfers.forEach { put(JSONObject().put("outgoing",it.outgoing).put("incoming",it.incoming).put("manual",flags[it.outgoing] ?: 1)) } })
            .put("ignored",JSONArray().apply { s.ignored.forEach { put(JSONObject().put("outgoing",it.outgoing).put("incoming",it.incoming)) } })
            .put("wealth",s.wealth).put("bank_adoption",adoptionState(db))
    }
    private fun fromPortable(j:JSONObject):Entry = Entry(id=j.exactLong("id"),date=j.getString("date"),merchant=j.getString("merchant"),amount=j.exactLong("amount"),category=j.getString("category"),payment=j.getString("payment"),kind=j.getString("kind"),notes=j.getString("notes"),group=j.getString("group"),parts=parseParts(j.getJSONArray("parts").toString()),receipt=j.optBoolean("receipt"),counterparty=j.getString("counterparty"),importKey=if(j.isNull("import_key"))null else j.getString("import_key"),expectedContribution=if(!j.has("expected_contribution") || j.isNull("expected_contribution"))null else j.exactLong("expected_contribution"))
    private fun canonical(value:Any?):String = when(value) {
        is JSONObject -> value.keys().asSequence().toList().sorted().joinToString(",","{","}") { JSONObject.quote(it)+":"+canonical(value.get(it)) }
        is JSONArray -> (0 until value.length()).joinToString(",","[","]") { canonical(value.get(it)) }
        null,JSONObject.NULL -> "null"
        is String -> JSONObject.quote(value)
        else -> value.toString()
    }
    private fun persistAdoption(db:SQLiteDatabase,before:JSONObject,next:JSONObject) {
        // The shared core only changes ledger rows, links and adoption metadata.
        for(key in listOf("categories","payments","accounts","wealth")) require(canonical(before.get(key))==canonical(next.get(key))) { L10n.t("Ungültige Bankübernahme.") }
        val old=before.getJSONArray("entries").objects().associateBy { it.getLong("id") }
        val fresh=next.getJSONArray("entries").objects().associateBy { it.getLong("id") }
        require(old.keys.filter { it !in fresh }.none { it in Wealth.linked(wealth(db)) }) { L10n.t("Zuerst Bankzuordnung im Vermögensjournal aufheben.") }
        val changedLinks=canonical(before.getJSONArray("transfers"))!=canonical(next.getJSONArray("transfers"))
        val changedIgnored=canonical(before.getJSONArray("ignored"))!=canonical(next.getJSONArray("ignored"))
        if(changedLinks) db.delete("transfers",null,null)
        if(changedIgnored) db.delete("ignored",null,null)
        old.keys.filter { it !in fresh }.forEach { db.delete("entries","id=?",arrayOf(it.toString())) }
        fresh.forEach { (id,j) ->
            if(old[id]==null) {
                val e=fromPortable(j);Ledger.validate(e)
                db.execSQL("INSERT INTO entries(id,date,merchant,amount,category,payment,kind,notes,group_name,parts,counterparty) VALUES (?,?,?,1,?,'','expense','','','[]','')",arrayOf(id,e.date,e.merchant,e.category))
                putEntry(db,e)
            } else if(canonical(old[id])!=canonical(j)) putEntry(db,fromPortable(j))
        }
        if(changedLinks) next.getJSONArray("transfers").objects().forEach { j -> db.insertOrThrow("transfers",null,values("outgoing" to j.exactLong("outgoing"),"incoming" to j.exactLong("incoming"),"manual" to j.optInt("manual",1))) }
        if(changedIgnored) next.getJSONArray("ignored").objects().forEach { j -> db.insertOrThrow("ignored",null,values("outgoing" to j.exactLong("outgoing"),"incoming" to j.exactLong("incoming"))) }
        db.insertWithOnConflict("bank_adoption_state",null,values("id" to 1,"data" to next.getJSONObject("bank_adoption").toString()),SQLiteDatabase.CONFLICT_REPLACE)
    }
    fun bankAdoptionPreview(data:JSONObject):JSONObject {
        require(!demo) { L10n.t("Live-Bankabrufe sind im Demo-Datensatz deaktiviert.") }
        return BankAdoptionCore.call(providerContext,"preview",JSONObject(data.toString()).put("state",portableState()))
    }
    fun bankAdoptionApply(data:JSONObject):JSONObject = transaction { db ->
        require(!demo) { L10n.t("Live-Bankabrufe sind im Demo-Datensatz deaktiviert.") }
        val before=portableState(db)
        val result=BankAdoptionCore.call(providerContext,"apply",JSONObject(data.toString()).put("state",before))
        persistAdoption(db,before,result.getJSONObject("state"));result
    }
    fun bankAdoptionUndo(batchId:String):JSONObject = transaction { db ->
        require(!demo) { L10n.t("Live-Bankabrufe sind im Demo-Datensatz deaktiviert.") }
        val before=portableState(db)
        val result=BankAdoptionCore.call(providerContext,"undo",JSONObject().put("state",before).put("batch_id",batchId))
        persistAdoption(db,before,result.getJSONObject("state"));result
    }
    fun bankAdoptionMappedPayment(account:JSONObject,bankCode:String):String {
        val iban=account.optString("iban").replace(Regex("\\s+"),"").uppercase(java.util.Locale.ROOT)
        val key=if(iban.isNotBlank())"iban:"+iban else "national:"+bankCode+":"+account.optString("account_number")
        return adoptionState().getJSONObject("mappings").optString(key)
    }
    fun bankAdoptionHistory():JSONArray = JSONArray(adoptionState().getJSONArray("batches").toString())
    fun backup(output: OutputStream) = transaction { _ ->
        val s=snapshot()
        require(s.entries.size <= 50000 && s.categories.size <= 2000 && s.payments.size <= 2000) { L10n.t("Datensatz für dieses Sicherungsformat zu groß.") }
        readableDatabase.rawQuery("SELECT COALESCE(SUM(length(image)),0) FROM receipts",null).use { c -> c.moveToFirst();require(c.getLong(0)<=512_000_000) { L10n.t("Belege für dieses Sicherungsformat zu groß (max. 512 MB).") } }
        val metadata=JSONObject().put("format","kassensturz-android").put("version",1).put("category_defaults_version",1).put("dataset",if(demo)"demo" else "private").put("created_at",java.time.Instant.now().toString())
            .put("wealth",s.wealth).put("version",if(adoptionState().getJSONArray("batches").length()>0)4 else if(s.entries.any { it.expectedContribution!=null })3 else if(Wealth.assets(s.wealth).isEmpty())1 else 2)
            .put("payment_types",JSONObject(s.paymentTypes))
            .put("categories",JSONArray(s.categories)).put("payments",JSONArray(s.payments))
            .put("entries",JSONArray().apply { s.entries.forEach { put(entryJson(it)) } })
            .put("accounts",JSONArray().apply { s.accounts.forEach { put(JSONObject().put("name",it.name).put("share",it.share).put("share_income",it.shareIncome).put("iban",it.iban)) } })
            .put("ignored",JSONArray().apply { s.ignored.forEach { put(JSONObject().put("outgoing",it.outgoing).put("incoming",it.incoming)) } })
            .put("transfers",JSONArray().apply { val flags=transferFlags();s.transfers.forEach { put(JSONObject().put("outgoing",it.outgoing).put("incoming",it.incoming).put("manual",flags[it.outgoing] ?: 1)) } })
        if(metadata.getInt("version")==4) metadata.put("bank_adoption",adoptionState())
        val raw=metadata.toString().toByteArray(Charsets.UTF_8)
        require(raw.size <= 16_000_000) { L10n.t("Datensatz für dieses Sicherungsformat zu groß.") }
        ZipOutputStream(output).use { zip ->
            zip.putNextEntry(ZipEntry("data.json")); zip.write(raw); zip.closeEntry()
            s.entries.filter { it.receipt }.forEach { e -> zip.putNextEntry(ZipEntry(("" + L10n.t("receipts/") + (e.id) + L10n.t(".jpg")))); zip.write(receipt(e.id) ?: error(L10n.t("Beleg fehlt."))); zip.closeEntry() }
        }
    }
    fun restore(input: InputStream) = transaction { db ->
        ZipInputStream(input).use { zip ->
            require(zip.nextEntry?.name == "data.json") { L10n.t("Keine Kassensturz-Android-Sicherung.") }
            val meta=JSONObject(readLimited(zip,16_000_000).toString(Charsets.UTF_8))
            require(meta.getString("format")=="kassensturz-android" && meta.getInt("version") in 1..4) { L10n.t("Unbekanntes Sicherungsformat.") }
            val wealth=Wealth.validate(meta.optJSONObject("wealth") ?: Wealth.empty())
            val cats=meta.getJSONArray("categories").strings().toMutableList()
            require(cats.isNotEmpty()) { L10n.t("Ungültige Kategorien in der Sicherung.") }
            // Migrate legacy backups once; modern backups retain renamed defaults.
            if(meta.optInt("category_defaults_version",0)<1 && "Ausgehen" !in cats) cats.add("Ausgehen")
            val payments=meta.getJSONArray("payments").strings()
            require(cats.isNotEmpty() && cats.size <= 2000 && payments.size <= 2000 && (cats+payments).all { it.isNotBlank() && it.length <= 60 }) { L10n.t("Ungültige Kategorien oder Zahlungsmittel.") }
            val rows=meta.getJSONArray("entries").objects()
            require(rows.size <= 50000) { L10n.t("Zu viele Buchungen.") }
            val expectedReceipts=mutableSetOf<Long>()
            listOf("bank_adoption_state","csv_undo_entries","csv_undo","ignored","transfers","receipts","entries","accounts","payment_types","payments","categories").forEach { db.delete(it,null,null) }
            cats.forEach { db.insertOrThrow("categories",null,values("name" to it)) }; payments.forEach { db.insertOrThrow("payments",null,values("name" to it)) }
            rows.forEach { j ->
                val e=Entry(id=j.exactLong("id"),date=j.getString("date"),merchant=j.getString("merchant"),amount=j.exactLong("amount"),category=j.getString("category"),payment=j.getString("payment"),kind=j.getString("kind"),notes=j.getString("notes"),group=j.getString("group"),parts=parseParts(j.getJSONArray("parts").toString()),counterparty=j.getString("counterparty"),importKey=if(j.isNull("import_key")) null else j.getString("import_key"),expectedContribution=if(!j.has("expected_contribution") || j.isNull("expected_contribution")) null else j.exactLong("expected_contribution"))
                require(e.id > 0) { L10n.t("Ungültige ID.") }; Ledger.validate(e)
                // Insert placeholder identity, then use the normal validated write path.
                db.execSQL("INSERT INTO entries(id,date,merchant,amount,category,payment,kind,notes,group_name,parts,counterparty) VALUES (?,?,?,1,?,'','expense','','','[]','')",arrayOf(e.id,e.date,e.merchant,e.category))
                putEntry(db,e)
                if(j.getBoolean("receipt")) expectedReceipts.add(e.id)
            }
            meta.getJSONArray("accounts").objects().forEach { j -> configure(Account(j.getString("name"),j.getInt("share"),j.getBoolean("share_income"),j.getString("iban")),autoMatch=false) }
            meta.optJSONObject("payment_types")?.let { types ->
                require(types.length()<=2000) { L10n.t("Zu viele Zahlungsmitteltypen.") }
                val bankNames=snapshot().accounts.map { it.name }.toSet()
                types.keys().forEach { name -> val kind=types.getString(name);require(name in payments && name !in bankNames && kind in listOf("cash","other")) { L10n.t("Ungültiger Zahlungsmitteltyp.") };db.insertOrThrow("payment_types",null,values("name" to name,"kind" to kind)) }
            }
            meta.getJSONArray("transfers").objects().forEach { j ->
                link(Transfer(j.exactLong("outgoing"),j.exactLong("incoming")))
                require(j.optInt("manual",1) in 0..1) { L10n.t("Ungültige Umbuchungsfreigabe.") }
                db.update("transfers",values("manual" to j.optInt("manual",1)),"outgoing=?",arrayOf(j.exactLong("outgoing").toString()))
            }
            meta.optJSONArray("ignored")?.objects()?.forEach { j ->
                db.insertOrThrow("ignored",null,values("outgoing" to j.exactLong("outgoing"),"incoming" to j.exactLong("incoming")))
            }
            var total=0L
            while(true) {
                val part=zip.nextEntry ?: break
                require(Regex("receipts/[1-9][0-9]*\\.jpg").matches(part.name)) { L10n.t("Unbekannter Archivinhalt.") }
                val id=part.name.removePrefix("receipts/").removeSuffix(".jpg").toLong()
                require(expectedReceipts.remove(id)) { L10n.t("Doppelter oder unbekannter Beleg.") }
                val bytes=readLimited(zip,4_000_000); total += bytes.size
                require(total <= 512_000_000 && bytes.size > 2 && bytes[0] == 0xff.toByte() && bytes[1] == 0xd8.toByte()) { L10n.t("Belegarchiv ist ungültig oder zu groß.") }
                db.insertOrThrow("receipts",null,values("entry_id" to id,"image" to bytes))
            }
            require(expectedReceipts.isEmpty()) { L10n.t("Belege fehlen in der Sicherung.") }
            val ids=snapshot().entries.map { it.id }.toSet()
            require(Wealth.linked(wealth).all { it in ids }) { L10n.t("Vermögensumbuchung verweist auf fehlende Bankbuchung.") }
            validateWealthLinks(db,wealth)
            putWealth(db,wealth)
            if(meta.has("bank_adoption")) {
                val adoption=meta.getJSONObject("bank_adoption")
                val nonempty=adoption.optJSONObject("mappings")?.length()!=0 || adoption.optJSONObject("sources")?.length()!=0 || adoption.optJSONArray("batches")?.length()!=0
                require(!nonempty || meta.getInt("version")==4) { L10n.t("Bankübernahmehistorie benötigt Sicherungsformat 4.") }
                val state=portableState(db).put("bank_adoption",adoption)
                BankAdoptionCore.call(providerContext,"validate",JSONObject().put("state",state))
                db.insertOrThrow("bank_adoption_state",null,values("id" to 1,"data" to meta.getJSONObject("bank_adoption").toString()))
            }
        }
    }
    companion object {
        fun inspectBackup(input: InputStream): BackupSummary = ZipInputStream(input).use { zip ->
            require(zip.nextEntry?.name == "data.json") { L10n.t("Keine Kassensturz-Sicherung.") }
            val meta=JSONObject(readLimited(zip,16_000_000).toString(Charsets.UTF_8))
            require(meta.getString("format")=="kassensturz-android" && meta.getInt("version") in 1..4) { L10n.t("Unbekanntes Sicherungsformat.") }
            Wealth.validate(meta.optJSONObject("wealth") ?: Wealth.empty())
            val entries=meta.getJSONArray("entries").objects()
            require(entries.size<=50000) { L10n.t("Zu viele Buchungen.") }
            BackupSummary(entries.size,entries.count { it.getBoolean("receipt") },meta.optString("dataset","unknown").take(20),meta.optString("created_at","").take(100))
        }
        fun readLimited(input: InputStream, max: Int): ByteArray {
            val out=java.io.ByteArrayOutputStream(); val buffer=ByteArray(8192)
            while(true) { val n=input.read(buffer); if(n<0) break; require(out.size()+n <= max) { L10n.t("Datei ist zu groß.") }; out.write(buffer,0,n) }
            return out.toByteArray()
        }
        fun normalizeIban(raw: String): String {
            val iban=raw.replace(Regex("\\s"),"").uppercase(java.util.Locale.ROOT)
            if(iban.isEmpty()) return ""
            require(Regex("[A-Z]{2}[0-9]{2}[A-Z0-9]{11,30}").matches(iban)) { L10n.t("Ungültige IBAN.") }
            val number=(iban.drop(4)+iban.take(4)).map { if(it.isLetter()) (it.code-55).toString() else it.toString() }.joinToString("")
            require(java.math.BigInteger(number).mod(java.math.BigInteger.valueOf(97)).toInt()==1) { L10n.t("IBAN-Prüfsumme stimmt nicht.") }
            return iban
        }
    }
}
