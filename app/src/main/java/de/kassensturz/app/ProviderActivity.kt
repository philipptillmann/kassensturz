package de.kassensturz.app

import android.app.Activity
import android.app.AlertDialog
import android.content.Intent
import android.net.Uri
import android.os.Bundle
import android.provider.OpenableColumns
import android.widget.*
import com.google.android.gms.tasks.Tasks
import com.google.mlkit.vision.common.InputImage
import com.google.mlkit.vision.text.TextRecognition
import com.google.mlkit.vision.text.latin.TextRecognizerOptions
import org.json.JSONArray
import org.json.JSONObject
import java.time.LocalDate
import java.util.concurrent.Executors
import java.util.concurrent.TimeUnit

/** Reviewed provider statements. No portal passwords, API subscriptions or background sync. */
class ProviderActivity:Activity() {
    private val worker=Executors.newSingleThreadExecutor()
    private lateinit var store:Store
    private var doc=JSONObject()
    private var providers=emptyList<JSONObject>()
    private var csv=""
    private var busy=false
    private var source:JSONObject?=null
    private var kinds=listOf("brokerage")
    private var targets=listOf(0L)
    private lateinit var provider:Spinner
    private lateinit var kind:Spinner
    private lateinit var target:Spinner
    private lateinit var valuation:Spinner
    private lateinit var locale:Spinner
    private lateinit var delimiter:Spinner
    private lateinit var name:EditText
    private lateinit var ref:EditText
    private lateinit var date:EditText
    private lateinit var value:EditText
    private lateinit var note:TextView
    private lateinit var document:EditText
    private lateinit var ack:CheckBox
    private lateinit var mappingBox:LinearLayout
    private val mappings=linkedMapOf<String,Spinner>()
    private var headers=emptyList<String>()
    private val demo get()=intent.getBooleanExtra("demo",false)
    private fun t(s:String)=L10n.t(s)
    private fun box()=LinearLayout(this).apply { orientation=LinearLayout.VERTICAL;setPadding(24,16,24,16) }
    private fun label(p:LinearLayout,s:String)=TextView(this).apply { text=s;textSize=16f;p.addView(this) }
    private fun field(p:LinearLayout,title:String,value:String="")=EditText(this).apply { hint=t(title);contentDescription=t(title);setText(value);p.addView(this) }
    private fun button(p:LinearLayout,title:String,action:()->Unit)=Button(this).apply { text=t(title);isAllCaps=false;p.addView(this);setOnClickListener { if(!busy)action() } }
    private fun select(p:LinearLayout,title:String)=Spinner(this).also { label(p,t(title));p.addView(it) }
    private fun options(s:Spinner,items:List<String>,selected:Int=0) { s.adapter=ArrayAdapter(this,android.R.layout.simple_spinner_dropdown_item,items);s.setSelection(selected.coerceIn(0,(items.size-1).coerceAtLeast(0))) }
    private fun <T> work(task:()->T,done:(T)->Unit) {
        if(busy)return;busy=true
        worker.execute { val result=runCatching(task);runOnUiThread { busy=false;if(!isDestroyed)result.fold(done) { Toast.makeText(this,it.message ?: t("Vorgang fehlgeschlagen"),Toast.LENGTH_LONG).show() } } }
    }
    override fun onCreate(state:Bundle?) {
        super.onCreate(state);L10n.init(this);store=Store(this,demo)
        work({ ProviderCore.call(this,"catalogue",JSONObject()).getJSONArray("providers").rows() to store.snapshot().wealth }) { (catalog,wealth) ->
            providers=catalog;doc=wealth
            if(intent.hasExtra("fints_connection")) {
                val records=JSONArray(getSharedPreferences("fints-private",MODE_PRIVATE).getString("connections","[]"))
                val record=records.rows().find { it.getString("id")==intent.getStringExtra("fints_connection") }
                val snapshot=record?.optJSONObject("snapshot")
                if(snapshot!=null && !demo) {
                    val account=snapshot.getJSONArray("accounts").getJSONObject(intent.getIntExtra("fints_index",0))
                    source=JSONObject().put("provider","bank").put("source","fints").put("source_ref",account.getString("account_number"))
                    if(snapshot.getString("mode")=="holdings")source!!.put("kind","brokerage").put("valuation","holdings").put("holdings",account.getJSONArray("holdings")).put("date",snapshot.getString("as_of"))
                    else { val balance=account.getJSONObject("balance");source!!.put("kind","building").put("valuation","balance").put("value",balance.getString("amount")).put("date",balance.getString("date")).put("decimal","en").put("currency",balance.getString("currency")) }
                    source!!.put("suggested_name",record.getJSONObject("config").getString("label")+" · "+account.getString("account_number"))
                }
            }
            render()
        }
    }
    override fun onDestroy() { worker.execute { store.close() };worker.shutdown();super.onDestroy() }
    private fun render() {
        val scroll=ScrollView(this);val form=box();scroll.addView(form);setContentView(scroll)
        scroll.setOnApplyWindowInsetsListener { view,insets->view.setPadding(insets.systemWindowInsetLeft,insets.systemWindowInsetTop,insets.systemWindowInsetRight,insets.systemWindowInsetBottom);insets }
        button(form,"Schließen") { finish() };label(form,t("Anbieter und Bestandsübernahme"))
        provider=select(form,"Anbieter");options(provider,providers.map { t(it.getString("name")) },if(source!=null)0 else 1)
        note=label(form,"")
        button(form,"Anbieterinformationen") { val url=providers[provider.selectedItemPosition].optString("portal");if(url.isNotEmpty())startActivity(Intent(Intent.ACTION_VIEW,Uri.parse(url))) }
        button(form,"FinTS-Verbindungen öffnen") { if(demo)Toast.makeText(this,t("Live-Bankabrufe sind im Demo-Datensatz deaktiviert."),Toast.LENGTH_LONG).show() else startActivity(Intent(this,FinTSActivity::class.java)) }
        kind=select(form,"Produktart")
        target=select(form,"Zielanlage");targets=listOf(0L)+Wealth.assets(doc).map { it.num("id") };options(target,listOf(t("Neue Anlage"))+Wealth.assets(doc).map { it.getString("name") })
        name=field(form,"Anlagename",source?.optString("suggested_name") ?: "")
        ref=field(form,"Vertrags-/Depotkennung (optional)",source?.optString("source_ref") ?: "")
        date=field(form,"Bestandsdatum",source?.optString("date") ?: LocalDate.now().toString())
        valuation=select(form,"Wertart")
        value=field(form,"Bestandswert in EUR",source?.optString("value")?.let { if(L10n.language=="de")it.replace('.',',') else it } ?: "")
        locale=select(form,"Zahlenformat");options(locale,listOf("1.234,56","1,234.56"),if(L10n.language=="de")0 else 1)
        delimiter=select(form,"CSV-Trennzeichen");options(delimiter,listOf(";",",",t("Tabulator")))
        if(source==null)button(form,"CSV oder Dokument (PDF/Bild)") { startActivityForResult(Intent(Intent.ACTION_OPEN_DOCUMENT).apply { type="*/*";addCategory(Intent.CATEGORY_OPENABLE);putExtra(Intent.EXTRA_MIME_TYPES,arrayOf("text/*","application/pdf","image/*")) },155) }
        document=field(form,"Dokumententext zur Prüfung");document.inputType=android.text.InputType.TYPE_CLASS_TEXT or android.text.InputType.TYPE_TEXT_FLAG_MULTI_LINE;document.keyListener=null;document.setTextIsSelectable(true);document.minLines=4;document.maxLines=8;document.visibility=android.view.View.GONE
        mappingBox=box();form.addView(mappingBox)
        label(form,t("Nur EUR. Dokumententext dient zur Prüfung; Wert und Stichtag selbst prüfen. Kein automatischer Anbieter-Login."))
        ack=CheckBox(this).apply { text=t("Ich habe aktuellen Wert, EUR, Stichtag und vollständigen Bestand geprüft; keine Versicherungs-/Bausparsumme oder Ablaufprognose.") };form.addView(ack)
        button(form,"Vorschau prüfen") { preview() }
        onSelection(target) { pos -> if(pos>0)name.setText(Wealth.assets(doc)[pos-1].getString("name"));ack.isChecked=false }
        onSelection(provider) { updateProvider() }
        onSelection(kind) { updateKind() }
        updateProvider()
        if(source!=null) {provider.isEnabled=false;kind.isEnabled=false;date.isEnabled=false;ref.isEnabled=false}
    }
    private fun onSelection(input:Spinner, action:(Int)->Unit) {
        input.onItemSelectedListener=object:AdapterView.OnItemSelectedListener {
            override fun onNothingSelected(parent:AdapterView<*>?) { }
            override fun onItemSelected(parent:AdapterView<*>?,view:android.view.View?,position:Int,id:Long) { action(position) }
        }
    }
    private fun updateProvider() {
        val selected=providers[provider.selectedItemPosition];note.text=t(selected.getString("note"))
        kinds=(0 until selected.getJSONArray("kinds").length()).map { selected.getJSONArray("kinds").getString(it) }
        options(kind,kinds.map { t(when(it){"brokerage"->"Depot";"building"->"Bausparvertrag";else->"Versicherung"}) },kinds.indexOf(source?.optString("kind")).coerceAtLeast(0))
        updateKind()
    }
    private fun updateKind() {
        val current=kinds[kind.selectedItemPosition.coerceAtLeast(0)]
        options(valuation,if(current=="insurance")listOf(t("Rückkaufswert"),t("Aktueller Vertragswert")) else listOf(t(if(current=="brokerage")"Depotpositionen" else "Aktuelles Guthaben")))
        value.visibility=if(current=="brokerage")android.view.View.GONE else android.view.View.VISIBLE;ack.isChecked=false
    }
    private fun mapColumns() {
        mappingBox.removeAllViews();mappings.clear()
        val titles=linkedMapOf("name" to "Wertpapiername","isin" to "ISIN","units" to "Stückzahl","price" to "Kurs","value" to "Positions-/Vertragswert","currency" to "Währung","date" to "Kursdatum")
        val guesses=mapOf("name" to listOf("name","bezeichnung","wertpapier"),"isin" to listOf("isin"),"units" to listOf("stück","stückzahl","bestand","quantity","units"),"price" to listOf("kurs","preis","marktpreis","price"),"value" to listOf("wert","marktwert","kurswert","value"),"currency" to listOf("währung","currency"),"date" to listOf("datum","kursdatum","date"))
        titles.forEach { (key,title) -> val input=select(mappingBox,title);options(input,listOf(t("Nicht zugeordnet"))+headers,headers.indexOfFirst { it.lowercase() in guesses[key].orEmpty() }+1);mappings[key]=input }
    }
    override fun onActivityResult(code:Int,result:Int,intent:Intent?) {
        super.onActivityResult(code,result,intent)
        if(code!=155||result!=RESULT_OK)return
        val uri=intent?.data ?: return;ack.isChecked=false;csv="";mappingBox.removeAllViews();mappings.clear();document.setText("")
        val filename=contentResolver.query(uri,arrayOf(OpenableColumns.DISPLAY_NAME),null,null,null)?.use { c->if(c.moveToFirst())c.getString(0) else "" } ?: ""
        if(filename.lowercase().endsWith(".csv") || contentResolver.getType(uri) in listOf("text/csv","application/csv","text/comma-separated-values")) work({
            val bytes=contentResolver.openInputStream(uri)!!.use { Store.readLimited(it,2_000_000) }
            val raw=runCatching { Charsets.UTF_8.newDecoder().onMalformedInput(java.nio.charset.CodingErrorAction.REPORT).decode(java.nio.ByteBuffer.wrap(bytes)).toString() }.getOrElse { bytes.toString(charset("windows-1252")) }
            raw to ProviderCore.call(this,"headers",JSONObject().put("csv",raw).put("delimiter",listOf(";",",","\t")[delimiter.selectedItemPosition]))
        }) { (raw,info)->csv=raw;headers=(0 until info.getJSONArray("headers").length()).map { info.getJSONArray("headers").getString(it) };document.visibility=android.view.View.GONE;mapColumns() }
        else work({
            val jpeg=ReceiptImages.jpeg(this,uri);val bitmap=android.graphics.BitmapFactory.decodeByteArray(jpeg,0,jpeg.size)
            val reader=TextRecognition.getClient(TextRecognizerOptions.DEFAULT_OPTIONS)
            try { Tasks.await(reader.process(InputImage.fromBitmap(bitmap,0)),60,TimeUnit.SECONDS).text.also { require(it.length<=50000) } } finally { reader.close();bitmap.recycle() }
        }) { text->document.setText(text);document.visibility=android.view.View.VISIBLE;value.setText("") }
    }
    private fun preview() {
        if(!ack.isChecked) { Toast.makeText(this,t("Bestandsangaben zuerst bestätigen."),Toast.LENGTH_LONG).show();return }
        val current=kinds[kind.selectedItemPosition]
        val data=JSONObject().put("provider",providers[provider.selectedItemPosition].getString("id")).put("kind",current).put("id",targets[target.selectedItemPosition]).put("name",name.text.toString()).put("source_ref",ref.text.toString()).put("date",date.text.toString())
            .put("valuation",if(current=="brokerage")"holdings" else if(current=="building")"balance" else if(valuation.selectedItemPosition==0)"surrender" else "contract_value")
            .put("value",value.text.toString()).put("decimal",if(locale.selectedItemPosition==0)"de" else "en").put("source",if(document.visibility==android.view.View.VISIBLE)"document" else "manual")
        if(csv.isNotEmpty()) { val mapping=JSONObject();mappings.forEach { (key,input)->if(input.selectedItemPosition>0)mapping.put(key,headers[input.selectedItemPosition-1]) };data.put("csv",csv).put("mapping",mapping).put("delimiter",listOf(";",",","\t")[delimiter.selectedItemPosition]).put("source","file") }
        source?.let { record->record.keys().forEach { key->if(key!="suggested_name")data.put(key,record.get(key)) } }
        work({ ProviderCore.call(this,"preview",JSONObject().put("doc",store.snapshot().wealth).put("data",data)) }) { proposed ->
            val summary=proposed.getJSONObject("summary")
            AlertDialog.Builder(this).setTitle(t("Vorschau prüfen")).setMessage(summary.getString("provider")+" · "+summary.getString("name")+"\n"+summary.getString("date")+" · "+Wealth.decimal(summary.num("value"))+" EUR\n"+summary.num("positions")+" "+t("Positionen")+"\n\n"+t("Übernahme ersetzt den bestätigten Bestand. Depot-Verrechnungsguthaben bleibt erhalten. Keine Einnahme/Ausgabe oder Handelsorder. Vorher sichern."))
                .setNegativeButton(t("Abbrechen"),null).setPositiveButton(t("Bestand übernehmen")){_,_->work({store.wealthCommand(proposed.getJSONObject("command"));store.snapshot().wealth}) { doc=it;Toast.makeText(this,t("Anbieterbestand übernommen."),Toast.LENGTH_LONG).show();setResult(RESULT_OK);finish() }}.show()
        }
    }
}
