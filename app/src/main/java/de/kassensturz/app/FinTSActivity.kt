package de.kassensturz.app

import android.app.Activity
import android.app.AlertDialog
import android.os.Bundle
import android.os.Handler
import android.os.Looper
import android.text.InputType
import android.widget.*
import com.chaquo.python.Python
import com.chaquo.python.android.AndroidPlatform
import org.json.JSONArray
import org.json.JSONObject
import java.math.BigDecimal
import java.text.NumberFormat
import java.time.LocalDate
import java.util.UUID
import java.util.Currency
import java.util.concurrent.Executors

/** Optional, standalone bank reader. Never exposes payment operations or persists PIN/TAN. */
class FinTSActivity:Activity() {
    private val worker=Executors.newSingleThreadExecutor()
    private val handler=Handler(Looper.getMainLooper())
    private val preferences get()=getSharedPreferences("fints-private",MODE_PRIVATE)
    private var records=JSONArray()
    private var jobId:String?=null
    private var connectionId:String?=null
    private var activeConfig:String?=null
    private var promptId=-1
    private var challenge:AlertDialog?=null
    private lateinit var content:LinearLayout
    private fun t(value:String)=L10n.t(value)
    private fun box()=LinearLayout(this).apply { orientation=LinearLayout.VERTICAL;setPadding(24,16,24,16) }
    private fun label(parent:LinearLayout,value:String)=TextView(this).apply { text=value;textSize=16f;setPadding(0,8,0,8);parent.addView(this) }
    private fun button(parent:LinearLayout,title:String,action:()->Unit)=Button(this).apply { text=t(title);isAllCaps=false;parent.addView(this);setOnClickListener { action() } }
    private fun field(parent:LinearLayout,title:String,value:String="",password:Boolean=false)=EditText(this).apply {
        hint=t(title);contentDescription=t(title);setText(value);inputType=if(password) InputType.TYPE_CLASS_TEXT or InputType.TYPE_TEXT_VARIATION_PASSWORD else InputType.TYPE_CLASS_TEXT
        if(password) importantForAutofill=android.view.View.IMPORTANT_FOR_AUTOFILL_NO
        parent.addView(this)
    }
    private fun money(amount:String,currency:String)=runCatching { NumberFormat.getCurrencyInstance(L10n.locale).apply { this.currency=Currency.getInstance(currency) }.format(BigDecimal(amount)) }.getOrDefault(amount+" "+currency)
    override fun onCreate(state:Bundle?) {
        super.onCreate(state);L10n.init(this)
        records=JSONArray(preferences.getString("connections","[]"))
        jobId=state?.getString("job");connectionId=state?.getString("connection");activeConfig=state?.getString("activeConfig")
        render()
        if(jobId!=null) poll()
    }
    override fun onSaveInstanceState(out:Bundle) { super.onSaveInstanceState(out);out.putString("job",jobId);out.putString("connection",connectionId);out.putString("activeConfig",activeConfig) }
    override fun onDestroy() {
        handler.removeCallbacksAndMessages(null)
        val key=jobId
        if(isFinishing && key!=null) worker.execute {
            runCatching { if(Python.isStarted()) Python.getInstance().getModule("fints_android").callAttr("invoke","cancel",JSONObject().put("job_id",key).toString()) }
        }
        worker.shutdown();challenge?.dismiss();super.onDestroy()
    }
    private fun call(action:String,data:JSONObject,onError:()->Unit={},done:(JSONObject)->Unit) {
        worker.execute {
            val result=runCatching {
                synchronized(Python::class.java) { if(!Python.isStarted()) Python.start(AndroidPlatform(applicationContext)) }
                JSONObject(Python.getInstance().getModule("fints_android").callAttr("invoke",action,data.toString()).toString())
            }
            // Don't retain the request JSON with credentials while displaying results.
            if(action=="start") data.remove("pin")
            if(action=="answer") data.remove("value")
            runOnUiThread {
                if(isDestroyed||isFinishing)return@runOnUiThread
                result.fold({ response ->
                    if(response.has("error")) { Toast.makeText(this,t(response.getString("error")),Toast.LENGTH_LONG).show();onError() } else done(response)
                },{ Toast.makeText(this,t("FinTS-Anfrage fehlgeschlagen. Bitte erneut versuchen."),Toast.LENGTH_LONG).show();jobId=null })
            }
        }
    }
    private fun save() { preferences.edit().putString("connections",records.toString()).apply() }
    private fun render() {
        val scroll=ScrollView(this);content=box();scroll.addView(content);setContentView(scroll)
        scroll.setOnApplyWindowInsetsListener { view,insets -> view.setPadding(insets.systemWindowInsetLeft,insets.systemWindowInsetTop,insets.systemWindowInsetRight,insets.systemWindowInsetBottom);insets }
        button(content,"Zurück") { finish() }
        label(content,t("Bankabrufe"));label(content,t("Nur Kontostände und gebuchte Umsätze. Keine Überweisungen oder Zahlungsaufträge. Die PIN wird nicht gespeichert."))
        label(content,t("Abrufen verändert die Übersicht nicht. Umsätze können nach Prüfung separat übernommen werden. Profile und Abrufstände sind nicht in ZIP-Sicherungen enthalten."))
        button(content,"Übernahmeverlauf") { startActivity(android.content.Intent(this,BankAdoptionActivity::class.java).putExtra("history",true)) }
        button(content,"Bankverbindung hinzufügen") { if(jobId==null) edit(null) }
        records.rows().forEach { record ->
            val config=record.getJSONObject("config");label(content,config.getString("label"));label(content,config.getString("bank_code")+" · "+config.getString("endpoint"))
            button(content,"Abrufen") { if(jobId==null) start(record) }
            button(content,"Bearbeiten") { if(jobId==null) edit(record) }
            button(content,"Entfernen") {
                if(jobId==null) AlertDialog.Builder(this).setMessage(t("Bankverbindung und lokalen Abrufstand entfernen?"))
                    .setNegativeButton(t("Abbrechen"),null).setPositiveButton(t("Entfernen")){_,_->records=JSONArray(records.rows().filter { it.getString("id")!=record.getString("id") });save();render()}.show()
            }
            val snapshot=record.optJSONObject("snapshot")
            if(snapshot==null)label(content,t("Noch kein Abruf gespeichert.")) else {
                label(content,t("Letzter Abruf: ")+snapshot.getString("updated_at")+" · "+snapshot.getString("start_date")+" – "+snapshot.getString("end_date"))
                snapshot.getJSONArray("accounts").rows().forEachIndexed { index,account ->
                    label(content,account.optString("iban").ifBlank { account.getString("account_number") })
                    val balance=account.optJSONObject("balance")
                    if(balance!=null) label(content,t("Gebuchter Kontostand: ")+money(balance.getString("amount"),balance.getString("currency"))+" · "+balance.getString("date"))
                    if(account.has("holdings")) {
                        val values=account.getJSONArray("holdings").rows().map { p -> p.getString("name")+" · "+p.getString("isin")+"\n"+p.getString("units")+" × "+p.getString("price")+" "+p.getString("currency")+" · "+p.getString("date") }
                        button(content,"Depotpositionen") { AlertDialog.Builder(this).setTitle(t("Depotpositionen")).setView(ListView(this).apply { adapter=ArrayAdapter(this@FinTSActivity,android.R.layout.simple_list_item_1,values) }).setPositiveButton(t("Schließen"),null).show() }
                    }
                    if(snapshot.optString("mode") in listOf("holdings","balance")) button(content,"In Vermögen übernehmen") {
                        if(balance!=null && balance.optString("currency")!="EUR" || account.optJSONArray("holdings")?.rows()?.any { it.optString("currency")!="EUR" }==true) Toast.makeText(this,t("Vermögensimport unterstützt nur EUR; keine automatische Währungsumrechnung."),Toast.LENGTH_LONG).show()
                        else startActivity(android.content.Intent(this,ProviderActivity::class.java).putExtra("fints_connection",record.getString("id")).putExtra("fints_index",index))
                    }
                    if(snapshot.optString("mode","accounts")=="accounts") button(content,"Umsätze übernehmen") {
                        startActivity(android.content.Intent(this,BankAdoptionActivity::class.java).putExtra("connection",record.getString("id")).putExtra("account_index",index))
                    }
                    button(content,"Umsätze") {
                        val rows=account.getJSONArray("transactions").rows().map { row ->
                            row.getString("booking_date")+" · "+money(row.getString("amount"),row.getString("currency"))+"\n"+row.getString("counterparty")+" · "+row.getString("description")
                        }
                        val list=ListView(this).apply { adapter=ArrayAdapter(this@FinTSActivity,android.R.layout.simple_list_item_1,rows) }
                        AlertDialog.Builder(this).setTitle(t("Umsätze")).setView(list).setPositiveButton(t("Schließen"),null).show()
                    }
                }
            }
        }
        if(jobId!=null)button(content,"Freigabe prüfen") { promptId=-1;poll() }
    }
    private fun edit(record:JSONObject?) {
        if(record==null && records.length()>=20) { Toast.makeText(this,t("Maximal 20 Bankverbindungen."),Toast.LENGTH_LONG).show();return }
        val form=box();val config=record?.getJSONObject("config") ?: JSONObject()
        val fields=linkedMapOf("label" to "Name","bank_code" to "BLZ","endpoint" to "FinTS-Adresse (HTTPS)","user_id" to "Benutzerkennung","customer_id" to "Kundenkennung (optional)","product_id" to "Produktregistrierung","tan_medium" to "TAN-Medium (optional)","account_number" to "Konto-/Depotnummer (optional)")
            .mapValues { (key,title)->field(form,title,config.optString(key,if(key=="product_id") preferences.getString("product_id","") ?: "" else "")) }
        val modes=listOf("accounts","holdings","balance")
        label(form,t("Abrufart"));val mode=Spinner(this).apply { adapter=ArrayAdapter(this@FinTSActivity,android.R.layout.simple_spinner_dropdown_item,listOf(t("Konten und Umsätze"),t("Depotbestand"),t("Vertrags-/Kontostand")));setSelection(modes.indexOf(config.optString("read_mode","accounts")).coerceAtLeast(0));form.addView(this) }
        val dialog=AlertDialog.Builder(this).setTitle(t("Bankverbindung")).setView(ScrollView(this).apply { addView(form) }).setNegativeButton(t("Abbrechen"),null).setPositiveButton(t("Speichern"),null).create()
        dialog.setOnShowListener { dialog.getButton(AlertDialog.BUTTON_POSITIVE).setOnClickListener {
            val data=JSONObject().put("read_mode",modes[mode.selectedItemPosition]);fields.forEach { (key,input)->data.put(key,input.text.toString()) }
            call("validate",data) { normalized ->
                if(record==null)records.put(JSONObject().put("id",UUID.randomUUID().toString()).put("config",normalized))
                else {record.put("config",normalized);record.remove("snapshot")}
                preferences.edit().putString("product_id",normalized.optString("product_id")).apply()
                save();dialog.dismiss();render()
            }
        } };dialog.show()
    }
    private fun start(record:JSONObject) {
        val form=box();val from=field(form,"Von",LocalDate.now().minusDays(30).toString());val to=field(form,"Bis",LocalDate.now().toString());val pin=field(form,"Bank-PIN",password=true)
        val dialog=AlertDialog.Builder(this).setTitle(record.getJSONObject("config").getString("label")).setView(form).setNegativeButton(t("Abbrechen"),null).setPositiveButton(t("Abrufen"),null).create()
        if(record.getJSONObject("config").optString("read_mode","accounts")!="accounts") {from.visibility=android.view.View.GONE;to.visibility=android.view.View.GONE}
        var accepted=false;var cancelled=false
        dialog.setOnDismissListener { pin.text.clear();if(!accepted)cancelled=true }
        dialog.setOnShowListener { dialog.getButton(AlertDialog.BUTTON_POSITIVE).setOnClickListener {
            val data=JSONObject().put("id",record.getString("id")).put("config",record.getJSONObject("config")).put("pin",pin.text.toString()).put("start_date",from.text.toString()).put("end_date",to.text.toString())
            pin.text.clear();dialog.getButton(AlertDialog.BUTTON_POSITIVE).isEnabled=false
            call("start",data,onError={dialog.getButton(AlertDialog.BUTTON_POSITIVE).isEnabled=true}) { response->
                if(cancelled) { call("cancel",JSONObject().put("job_id",response.getString("job_id"))) { };return@call }
                accepted=true;jobId=response.getString("job_id");connectionId=record.getString("id");activeConfig=record.getJSONObject("config").toString();promptId=-1;dialog.dismiss();render();poll() }
        } };dialog.show()
    }
    private fun poll() {
        val key=jobId ?: return
        call("status",JSONObject().put("job_id",key),onError={jobId=null;challenge?.dismiss();render()}) { state ->
            when(state.getString("state")) {
                "working" -> handler.postDelayed({poll()},1200)
                "done" -> {
                    records=JSONArray(preferences.getString("connections","[]"))
                    val record=records.rows().find { it.getString("id")==connectionId }
                    if(record!=null && record.getJSONObject("config").toString()==activeConfig) { record.put("snapshot",state.getJSONObject("snapshot"));save() }
                    jobId=null;challenge?.dismiss();render()
                }
                "error","cancelled" -> { jobId=null;challenge?.dismiss();Toast.makeText(this,t(state.optString("error","Bankabruf abgebrochen.")),Toast.LENGTH_LONG).show();render() }
                else -> if(promptId!=state.getInt("prompt_id")) { promptId=state.getInt("prompt_id");showChallenge(state,key) }
            }
        }
    }
    private fun showChallenge(state:JSONObject,key:String) {
        challenge?.dismiss();val form=box();var input:EditText?=null;var method:Spinner?=null
        val choices=state.optJSONObject("choices");val codes=choices?.keys()?.asSequence()?.toList() ?: emptyList()
        if(state.getString("state")=="method") {
            label(form,t("TAN-Verfahren auswählen"));method=Spinner(this).apply { adapter=ArrayAdapter(this@FinTSActivity,android.R.layout.simple_spinner_dropdown_item,codes.map { choices!!.getString(it) });form.addView(this) }
        } else {
            label(form,state.optString("text"))
            if(state.has("image")) {
                val bytes=android.util.Base64.decode(state.getString("image").substringAfter(','),android.util.Base64.DEFAULT)
                form.addView(ImageView(this).apply { adjustViewBounds=true;setImageBitmap(android.graphics.BitmapFactory.decodeByteArray(bytes,0,bytes.size)) })
            }
            if(state.has("flicker_code"))label(form,t("Manueller TAN-Code: ")+state.getString("flicker_code"))
            if(!state.optBoolean("decoupled"))input=field(form,"TAN",password=true)
        }
        val dialog=AlertDialog.Builder(this).setTitle(t("TAN-Freigabe")).setView(ScrollView(this).apply { addView(form) }).setCancelable(false)
            .setNegativeButton(t("Abbrechen")){_,_->call("cancel",JSONObject().put("job_id",key)) { jobId=null;render() }}
            .setPositiveButton(t(if(state.optBoolean("decoupled")) "Freigabe prüfen" else "Bestätigen"),null).create()
        dialog.setOnDismissListener { input?.text?.clear() }
        dialog.setOnShowListener { dialog.getButton(AlertDialog.BUTTON_POSITIVE).setOnClickListener {
            val value=if(method!=null)codes[method!!.selectedItemPosition] else input?.text?.toString() ?: ""
            val data=JSONObject().put("job_id",key).put("prompt_id",state.getInt("prompt_id")).put("value",value)
            input?.text?.clear()
            call("answer",data) { dialog.dismiss();promptId=-1;poll() }
        } };challenge=dialog;dialog.show()
    }
}
