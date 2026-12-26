package de.kassensturz.app

import androidx.test.ext.junit.runners.AndroidJUnit4
import androidx.test.platform.app.InstrumentationRegistry
import org.json.JSONArray
import org.json.JSONObject
import org.junit.Assert.*
import org.junit.Test
import org.junit.runner.RunWith

/** Synthetic on-device adapter tests; never connects to a bank. Not run in Cloud. */
@RunWith(AndroidJUnit4::class)
class BankAdoptionTest {
    private fun isolatedContext():android.content.Context {
        val base=InstrumentationRegistry.getInstrumentation().targetContext
        val root=java.io.File(base.cacheDir,"bank-adoption-test-"+java.util.UUID.randomUUID().toString()).apply { mkdirs() }
        return object:android.content.ContextWrapper(base) {
            override fun getDatabasePath(name:String)=java.io.File(root,name)
            override fun openOrCreateDatabase(name:String,mode:Int,factory:android.database.sqlite.SQLiteDatabase.CursorFactory?):android.database.sqlite.SQLiteDatabase = android.database.sqlite.SQLiteDatabase.openOrCreateDatabase(getDatabasePath(name),factory)
            override fun openOrCreateDatabase(name:String,mode:Int,factory:android.database.sqlite.SQLiteDatabase.CursorFactory?,errorHandler:android.database.DatabaseErrorHandler?):android.database.sqlite.SQLiteDatabase = android.database.sqlite.SQLiteDatabase.openOrCreateDatabase(getDatabasePath(name).path,factory,errorHandler)
            override fun deleteDatabase(name:String)=android.database.sqlite.SQLiteDatabase.deleteDatabase(getDatabasePath(name))
        }
    }
    private fun payload():JSONObject = JSONObject().put("connection_id","synthetic-profile").put("bank_code","00000000").put("bank_label","Synthetic Bank").put("payment_method","Synthetic Bank A")
        .put("account",JSONObject().put("account_number","test-account").put("transactions",JSONArray().put(JSONObject().put("booking_date","2026-01-03").put("amount","-10.00").put("currency","EUR").put("counterparty","Synthetic shop").put("description","Synthetic receipt"))))
    @Test fun sqliteCommitDuplicateUndoAndBackupHistory() {
        val context=isolatedContext()
        context.deleteDatabase("private.sqlite3")
        val store=Store(context,false)
        try {
            store.configure(Account("Synthetic Bank A"))
            val initialArchive=java.io.ByteArrayOutputStream();store.backup(initialArchive)
            java.util.zip.ZipInputStream(java.io.ByteArrayInputStream(initialArchive.toByteArray())).use { zip ->
                zip.nextEntry;val metadata=JSONObject(Store.readLimited(zip,16_000_000).toString(Charsets.UTF_8))
                assertFalse(metadata.has("bank_adoption"))
            }
            val input=payload();val report=store.bankAdoptionPreview(input)
            assertEquals("new",report.getJSONArray("rows").getJSONObject(0).getString("status"))
            val result=store.bankAdoptionApply(input.put("expected_hash",report.getString("state_hash")).put("choices",JSONArray().put(JSONObject().put("key",report.getJSONArray("rows").getJSONObject(0).getString("key")).put("action","new").put("kind","expense"))))
            assertEquals(1,store.snapshot().entries.size)
            assertEquals("duplicate",store.bankAdoptionPreview(payload()).getJSONArray("rows").getJSONObject(0).getString("status"))
            val archive=java.io.ByteArrayOutputStream();store.backup(archive)
            java.util.zip.ZipInputStream(java.io.ByteArrayInputStream(archive.toByteArray())).use { zip ->
                zip.nextEntry;val metadata=JSONObject(Store.readLimited(zip,16_000_000).toString(Charsets.UTF_8))
                assertEquals(4,metadata.getInt("version"));assertTrue(metadata.has("bank_adoption"))
            }
            store.restore(java.io.ByteArrayInputStream(archive.toByteArray()))
            assertEquals(1,store.bankAdoptionHistory().length())
            store.bankAdoptionUndo(result.getJSONObject("batch").getString("id"))
            assertEquals(0,store.snapshot().entries.size)
            assertEquals("new",store.bankAdoptionPreview(payload()).getJSONArray("rows").getJSONObject(0).getString("status"))
        } finally { store.close();context.deleteDatabase("private.sqlite3") }
    }
    @Test fun lateTransferRestoresPreviousTextsAndRejectsLaterEdits() {
        val context=isolatedContext()
        context.deleteDatabase("private.sqlite3")
        val store=Store(context,false)
        try {
            store.configure(Account("Synthetic Bank A"));store.configure(Account("Synthetic Bank B"))
            val old=store.save(Entry(date="2026-01-03",merchant="Original text",amount=-1000,category="Unkategorisiert",payment="Synthetic Bank B",kind="income",notes="Original note"))
            val input=payload();val report=store.bankAdoptionPreview(input);val row=report.getJSONArray("rows").getJSONObject(0)
            val choice=JSONObject().put("key",row.getString("key")).put("action","new").put("kind","transfer").put("transfer_id",old).put("counterpart_merchant","Edited in review").put("counterpart_notes","Reviewed note")
            val result=store.bankAdoptionApply(input.put("expected_hash",report.getString("state_hash")).put("choices",JSONArray().put(choice)))
            assertEquals(1,store.snapshot().transfers.size)
            assertEquals("Edited in review",store.snapshot().entries.first { it.id==old }.merchant)
            store.bankAdoptionUndo(result.getJSONObject("batch").getString("id"))
            assertEquals(1,store.snapshot().entries.size)
            assertEquals("Original text",store.snapshot().entries.single().merchant)
            assertEquals("Original note",store.snapshot().entries.single().notes)
            assertEquals("income",store.snapshot().entries.single().kind)
            assertEquals(0,store.snapshot().transfers.size)
            val fresh=payload();val nextPreview=store.bankAdoptionPreview(fresh);val next=store.bankAdoptionApply(fresh.put("expected_hash",nextPreview.getString("state_hash")).put("choices",JSONArray().put(JSONObject().put("key",nextPreview.getJSONArray("rows").getJSONObject(0).getString("key")).put("action","new").put("kind","expense"))))
            val added=store.snapshot().entries.first { it.id!=old };store.save(added.copy(notes="Later unrelated edit"))
            try { store.bankAdoptionUndo(next.getJSONObject("batch").getString("id"));fail("Undo must preserve later user edits") } catch(expected:IllegalArgumentException) { }
        } finally { store.close();context.deleteDatabase("private.sqlite3") }
    }
}
