package de.kassensturz.app

import android.app.Activity
import android.app.AlertDialog
import android.os.Bundle
import android.view.View
import android.widget.*
import org.json.JSONArray
import org.json.JSONObject
import java.text.NumberFormat
import java.util.concurrent.Executors

/** Explicit review/apply and persisted undo history, independent of bank network jobs. */
class BankAdoptionActivity:Activity() {
    private val worker=Executors.newSingleThreadExecutor()
    private lateinit var store:Store
    private lateinit var content:LinearLayout
    private var busy=false
    private var source:JSONObject?=null
    private var preview:JSONObject?=null
    private val choices=linkedMapOf<String,JSONObject>()
    private var rows=listOf<JSONObject>()
    private var selectedPayment=""
    private fun t(value:String)=L10n.t(value)
    private fun box()=LinearLayout(this).apply { orientation=LinearLayout.VERTICAL;setPadding(24,16,24,16) }
    private fun label(parent:LinearLayout,value:String)=TextView(this).apply { text=value;textSize=16f;setPadding(0,8,0,8);parent.addView(this) }
    private fun button(parent:LinearLayout,title:String,action:()->Unit)=Button(this).apply { text=t(title);isAllCaps=false;parent.addView(this);setOnClickListener { if(!busy)action() } }
    private fun field(parent:LinearLayout,title:String,value:String)=EditText(this).apply { hint=t(title);contentDescription=t(title);setText(value);parent.addView(this) }
    private fun money(cents:Long)=NumberFormat.getCurrencyInstance(L10n.locale).apply { currency=java.util.Currency.getInstance("EUR") }.format(java.math.BigDecimal.valueOf(cents,2))
    private fun spinner(parent:LinearLayout,title:String,labels:List<String>,selected:Int=0)=Spinner(this).apply {
        label(parent,t(title));contentDescription=t(title);adapter=ArrayAdapter(this@BankAdoptionActivity,android.R.layout.simple_spinner_dropdown_item,labels);setSelection(selected.coerceIn(0,labels.lastIndex.coerceAtLeast(0)));parent.addView(this)
    }
    override fun onCreate(state:Bundle?) {
        super.onCreate(state);L10n.init(this);store=Store(this,false)
        renderRoot()
        if(intent.getBooleanExtra("history",false)) history() else {
            val record=JSONArray(getSharedPreferences("fints-private",MODE_PRIVATE).getString("connections","[]")).rows().find { it.optString("id")==intent.getStringExtra("connection") }
            val account=record?.optJSONObject("snapshot")?.optJSONArray("accounts")?.optJSONObject(intent.getIntExtra("account_index",-1))
            if(record==null||account==null) { label(content,t("Bankabruf nicht mehr vorhanden. Bitte erneut abrufen."));return }
            source=JSONObject().put("connection_id",record.getString("id")).put("bank_code",record.getJSONObject("config").getString("bank_code")).put("bank_label",record.getJSONObject("config").getString("label")).put("account",account)
            selectAccount()
        }
    }
    override fun onDestroy() { worker.execute { store.close() };worker.shutdown();super.onDestroy() }
    private fun renderRoot() {
        val scroll=ScrollView(this);content=box();scroll.addView(content);setContentView(scroll)
        scroll.setOnApplyWindowInsetsListener { view,insets -> view.setPadding(insets.systemWindowInsetLeft,insets.systemWindowInsetTop,insets.systemWindowInsetRight,insets.systemWindowInsetBottom);insets }
        button(content,"Zurück") { finish() }
    }
    private fun run(action:()->JSONObject,done:(JSONObject)->Unit) {
        if(busy)return;busy=true
        worker.execute {
            val result=runCatching(action)
            runOnUiThread {
                busy=false;if(isFinishing||isDestroyed)return@runOnUiThread
                result.fold(done) { e -> AlertDialog.Builder(this).setMessage(e.message ?: t("Bankübernahme fehlgeschlagen.")).setPositiveButton(t("Schließen"),null).show() }
            }
        }
    }
    private fun currentSource():JSONObject {
        val record=JSONArray(getSharedPreferences("fints-private",MODE_PRIVATE).getString("connections","[]")).rows().find { it.optString("id")==intent.getStringExtra("connection") }
        val account=record?.optJSONObject("snapshot")?.optJSONArray("accounts")?.optJSONObject(intent.getIntExtra("account_index",-1))
        require(record!=null && account!=null) { t("Bankabruf nicht mehr vorhanden. Bitte erneut abrufen.") }
        val current=JSONObject().put("connection_id",record.getString("id")).put("bank_code",record.getJSONObject("config").getString("bank_code")).put("bank_label",record.getJSONObject("config").getString("label")).put("account",account)
        require(current.toString()==source?.toString()) { t("Bankabruf wurde inzwischen geändert. Vorschau erneut öffnen.") }
        return current
    }
    private fun selectAccount() {
        label(content,t("Umsätze übernehmen"));label(content,t("Bankkonto einmal einem eigenen Bank-Zahlungsmittel zuordnen. Dessen Einstellungen für Gemeinschaftskonten bleiben erhalten."))
        val request=source ?: return
        val account=request.getJSONObject("account")
        label(content,request.getString("bank_label")+" · "+account.optString("iban").ifBlank { account.optString("account_number") })
        val snapshot=store.snapshot();val names=snapshot.accounts.map { it.name }
        if(names.isEmpty()) { label(content,t("Bitte zuerst unter Einstellungen ein Zahlungsmittel vom Typ Bank anlegen."));return }
        val mapped=store.bankAdoptionMappedPayment(account,request.getString("bank_code"))
        val default=(if(mapped.isNotBlank())names.indexOf(mapped) else names.indexOfFirst { name -> snapshot.accounts.find { it.name==name }?.iban?.let { it.isNotBlank()&&it==account.optString("iban") }==true }).coerceAtLeast(0)
        val payment=spinner(content,"Zahlungsmittel",names,default)
        button(content,"Vorschau") {
            selectedPayment=names[payment.selectedItemPosition]
            run({store.bankAdoptionPreview(currentSource().put("payment_method",selectedPayment))}) { result ->
                preview=result;rows=result.getJSONArray("rows").rows();choices.clear();showPreview()
            }
        }
        button(content,"Übernahmeverlauf") { history() }
    }
    private fun choice(row:JSONObject):JSONObject=choices[row.getString("key")] ?: JSONObject().put("key",row.getString("key")).put("action",if(row.getString("status")=="duplicate")"skip" else "new")
        .put("merchant",row.getString("merchant")).put("notes",row.optString("notes")).put("category",row.getString("category")).put("kind",row.optString("kind"))
    private fun rowLabel(row:JSONObject):String {
        val c=choice(row);val status=when { c.optString("action")=="skip" -> t("Überspringen");c.optString("action")=="existing" -> t("Vorhandener Eintrag");row.getString("status")=="review" -> t("Prüfen");else -> t("Neu") }
        val kind=when(c.optString("kind")) { "income"->t("Einnahme");"reimbursement"->t("Erstattung");"transfer"->t("Umbuchung");"expense"->t("Ausgabe");else->t("Art auswählen") }
        return row.getString("date")+" · "+money(row.getLong("amount"))+" · "+status+"\n"+c.optString("merchant")+" · "+kind+" · "+c.optString("category")
    }
    private fun showPreview() {
        renderRoot();label(content,t("Übernahme prüfen"))
        label(content,t("Nur bestätigte Einträge werden übernommen. Gleiche Beträge allein sind keine sicheren Duplikate. Gutschriften als Einnahme, Erstattung oder Umbuchung einordnen."))
        val uncertain=rows.count { it.getString("status")=="review" }
        label(content,t("Umsätze")+": "+rows.size+" · "+t("Prüfen")+": "+uncertain)
        // ListView keeps large bank histories from allocating one view per row.
        ListView(this).apply {
            adapter=ArrayAdapter(this@BankAdoptionActivity,android.R.layout.simple_list_item_1,rows.map { rowLabel(it) })
            layoutParams=LinearLayout.LayoutParams(LinearLayout.LayoutParams.MATCH_PARENT,(resources.displayMetrics.density*330).toInt());content.addView(this)
            setOnItemClickListener { _,_,index,_->if(!busy)editRow(rows[index]) }
        }
        button(content,"Übernahme bestätigen") {
            val pending=rows.filter { val c=choice(it);c.optString("action")!="skip" && (c.optString("kind").isBlank() || it.getString("status")=="review" && !choices.containsKey(it.getString("key"))) }
            if(pending.isNotEmpty()) { Toast.makeText(this,t("Bitte unklare Umsätze und Gutschriften zuerst prüfen."),Toast.LENGTH_LONG).show();return@button }
            val chosen=JSONArray(rows.map { choice(it) })
            val count=rows.count { choice(it).optString("action")!="skip" }
            AlertDialog.Builder(this).setTitle(t("Umsätze übernehmen")).setMessage(count.toString()+" · "+t("Ausgewählte Umsätze übernehmen? Dieser Vorgang wird mit Rückgängig-Funktion gespeichert."))
                .setNegativeButton(t("Abbrechen"),null).setPositiveButton(t("Übernehmen")){_,_->
                    val request=JSONObject(source!!.toString()).put("payment_method",selectedPayment).put("choices",chosen).put("expected_hash",preview!!.getString("state_hash"))
                    run({currentSource();store.bankAdoptionApply(request)}) { _ -> Toast.makeText(this,t("Übernahme gespeichert."),Toast.LENGTH_LONG).show();history() }
                }.show()
        }
        button(content,"Übernahmeverlauf") { history() }
    }
    private fun editRow(row:JSONObject) {
        val c=JSONObject(choice(row).toString());val form=box();val snapshot=store.snapshot();val existing=snapshot.entries.associateBy { it.id }
        label(form,row.getString("date")+" · "+money(row.getLong("amount")))
        val matches=row.optJSONArray("duplicate_ids") ?: JSONArray()
        val baseActions=if(row.optBoolean("identity_ambiguous"))listOf("skip") else listOf("new","skip")
        val actions=baseActions+(0 until matches.length()).map { "existing:"+matches.getLong(it) }
        val actionLabels=baseActions.map { if(it=="new")t("Als neuen Eintrag übernehmen") else t("Überspringen") }+(0 until matches.length()).map { i -> val e=existing[matches.getLong(i)];t("Vorhandenen Eintrag verwenden")+" · "+(e?.merchant ?: matches.getLong(i).toString()) }
        val current=if(c.optString("action")=="existing")"existing:"+c.optLong("existing_id") else c.optString("action")
        val action=spinner(form,"Übernahme",actionLabels,actions.indexOf(current).coerceAtLeast(0))
        val merchant=field(form,"Bezeichnung",c.getString("merchant"));val notes=field(form,"Notizen",c.optString("notes"))
        val cats=snapshot.categories;val category=spinner(form,"Kategorie",cats,cats.indexOf(c.getString("category")).coerceAtLeast(0))
        val kinds=if(row.getLong("amount")>0)listOf("expense","transfer") else listOf("","income","reimbursement","transfer")
        val kindNames=kinds.map { when(it) { "expense"->t("Ausgabe");"income"->t("Einnahme");"reimbursement"->t("Erstattung");"transfer"->t("Umbuchung");else->t("Art auswählen") } }
        val kind=spinner(form,"Art",kindNames,kinds.indexOf(c.optString("kind")).coerceAtLeast(0))
        var lastAction=action.selectedItemPosition
        action.onItemSelectedListener=object:AdapterView.OnItemSelectedListener {
            override fun onItemSelected(parent:AdapterView<*>?,view:View?,position:Int,id:Long) {
                if(position!=lastAction) {
                    lastAction=position
                    val selected=actions[position]
                    if(selected.startsWith("existing:")) {
                        val previousEntry=existing[selected.substringAfter(':').toLong()]
                        if(previousEntry!=null) {
                            merchant.setText(previousEntry.merchant);notes.setText(previousEntry.notes)
                            category.setSelection(cats.indexOf(previousEntry.category).coerceAtLeast(0))
                            val previousKind=if(previousEntry.amount<0 && previousEntry.kind=="expense")"reimbursement" else previousEntry.kind
                            kind.setSelection(kinds.indexOf(previousKind).coerceAtLeast(0))
                        }
                    } else if(selected=="new") {
                        merchant.setText(row.getString("merchant"));notes.setText(row.optString("notes"))
                        category.setSelection(cats.indexOf(row.getString("category")).coerceAtLeast(0))
                        kind.setSelection(kinds.indexOf(row.optString("kind")).coerceAtLeast(0))
                    }
                }
            }
            override fun onNothingSelected(parent:AdapterView<*>?) { }
        }
        val candidates=row.optJSONArray("transfer_candidates")?.rows() ?: emptyList()
        val transferIds=listOf(0L)+candidates.map { it.getLong("id") }
        val counterpart=spinner(form,"Gegenbuchung auf anderem Konto",listOf(t("Keine Gegenbuchung verbinden"))+candidates.map { it.getString("date")+" · "+it.getString("merchant")+if(it.optBoolean("evidence"))" · "+t("Kontohinweis vorhanden") else "" },transferIds.indexOf(c.optLong("transfer_id",0)).coerceAtLeast(0))
        label(form,t("Umbuchungen werden erst nach Verbindung mit einer Gegenbuchung effektiv neutral. Vorschläge müssen geprüft werden."))
        val previous=candidates.find { it.optLong("id")==c.optLong("transfer_id") }?.let { existing[it.getLong("id")] }
        val previousText=field(form,"Bezeichnung der Gegenbuchung (optional)",c.optString("counterpart_merchant",previous?.merchant ?: ""))
        val previousNotes=field(form,"Notizen der Gegenbuchung (optional)",c.optString("counterpart_notes",previous?.notes ?: ""))
        var lastCounterpart=counterpart.selectedItemPosition
        counterpart.onItemSelectedListener=object:AdapterView.OnItemSelectedListener {
            override fun onItemSelected(parent:AdapterView<*>?,view:View?,position:Int,id:Long) {
                if(position!=lastCounterpart) {
                    lastCounterpart=position
                    val selected=existing[transferIds[position]]
                    previousText.setText(selected?.merchant ?: "");previousNotes.setText(selected?.notes ?: "")
                }
            }
            override fun onNothingSelected(parent:AdapterView<*>?) { }
        }
        val dialog=AlertDialog.Builder(this).setTitle(t("Umsatz prüfen")).setView(ScrollView(this).apply { addView(form) }).setNegativeButton(t("Abbrechen"),null).setPositiveButton(t("Speichern"),null).create()
        dialog.setOnShowListener { dialog.getButton(AlertDialog.BUTTON_POSITIVE).setOnClickListener {
            val mode=actions[action.selectedItemPosition];val k=kinds[kind.selectedItemPosition];val target=transferIds[counterpart.selectedItemPosition]
            if(mode!="skip" && k.isBlank()) { Toast.makeText(this,t("Art auswählen"),Toast.LENGTH_LONG).show();return@setOnClickListener }
            if(mode!="skip" && k=="transfer" && target==0L) { Toast.makeText(this,t("Für eine Umbuchung bitte eine Gegenbuchung auswählen."),Toast.LENGTH_LONG).show();return@setOnClickListener }
            if(target!=0L && k!="transfer") { Toast.makeText(this,t("Für eine Gegenbuchung bitte Umbuchung auswählen."),Toast.LENGTH_LONG).show();return@setOnClickListener }
            if(target!=0L && previousText.text.isBlank()) { Toast.makeText(this,t("Bezeichnung der Gegenbuchung fehlt."),Toast.LENGTH_LONG).show();return@setOnClickListener }
            c.put("action",if(mode.startsWith("existing:"))"existing" else mode).put("merchant",merchant.text.toString()).put("notes",notes.text.toString()).put("category",cats[category.selectedItemPosition]).put("kind",k)
            if(mode.startsWith("existing:"))c.put("existing_id",mode.substringAfter(':').toLong()) else c.remove("existing_id")
            if(target!=0L) c.put("transfer_id",target) else c.remove("transfer_id")
            if(target!=0L)c.put("counterpart_merchant",previousText.text.toString()) else c.remove("counterpart_merchant")
            if(target!=0L)c.put("counterpart_notes",previousNotes.text.toString()) else c.remove("counterpart_notes")
            choices[row.getString("key")]=c;dialog.dismiss();showPreview()
        } };dialog.show()
    }
    private fun history() {
        renderRoot();label(content,t("Bankübernahmen"));label(content,t("Rückgängig entfernt neue Einträge und stellt frühere Werte einschließlich Textänderungen wieder her. Spätere Änderungen an betroffenen Einträgen müssen zuerst geklärt werden."))
        val batches=store.bankAdoptionHistory().rows().asReversed()
        if(batches.isEmpty())label(content,t("Noch keine Bankübernahmen."))
        batches.forEach { b ->
            label(content,b.optString("created_at")+" · "+b.optString("bank_label")+" · "+b.optString("payment_method"))
            label(content,t("Neu")+": "+b.optInt("created_count")+" · "+t("Geändert")+": "+b.optInt("updated_count")+" · "+t("Verbunden")+": "+b.optInt("linked_count"))
            button(content,"Änderungen anzeigen") {
                val before=b.getJSONObject("before").getJSONObject("entries");val after=b.getJSONObject("after").getJSONObject("entries")
                val details=after.keys().asSequence().map { key ->
                    val previous=before.optJSONObject(key);val next=after.getJSONObject(key)
                    next.getString("date")+" · "+money(next.getLong("amount"))+"\n"+
                        (previous?.getString("merchant") ?: t("Neuer Eintrag"))+" → "+next.getString("merchant")+"\n"+
                        t("Kategorie")+": "+(previous?.getString("category") ?: "")+" → "+next.getString("category")+"\n"+
                        t("Notizen")+": "+(previous?.optString("notes") ?: "")+" → "+next.optString("notes")
                }.toList()
                AlertDialog.Builder(this).setTitle(t("Änderungen anzeigen")).setView(ListView(this).apply { adapter=ArrayAdapter(this@BankAdoptionActivity,android.R.layout.simple_list_item_1,details) }).setPositiveButton(t("Schließen"),null).show()
            }
            if(!b.isNull("undone_at") && b.optString("undone_at").isNotBlank())label(content,t("Rückgängig gemacht")) else button(content,"Rückgängig") {
                AlertDialog.Builder(this).setMessage(t("Diese Bankübernahme vollständig rückgängig machen? Auch die dabei vorgenommenen Textänderungen werden zurückgesetzt."))
                    .setNegativeButton(t("Abbrechen"),null).setPositiveButton(t("Rückgängig")){_,_->run({store.bankAdoptionUndo(b.getString("id"))}) { history() }}.show()
            }
        }
    }
}
