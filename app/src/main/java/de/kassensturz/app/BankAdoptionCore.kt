package de.kassensturz.app

import android.content.Context
import com.chaquo.python.Python
import com.chaquo.python.android.AndroidPlatform
import org.json.JSONObject

/** Shared offline bank adoption/reversal planner; never makes bank requests. */
object BankAdoptionCore {
    fun call(context:Context,action:String,data:JSONObject):JSONObject {
        synchronized(Python::class.java) { if(!Python.isStarted())Python.start(AndroidPlatform(context.applicationContext)) }
        val result=JSONObject(Python.getInstance().getModule("bank_adoption").callAttr("invoke",action,data.toString()).toString())
        require(!result.has("error")) { L10n.t(result.optString("error")) }
        return result
    }
}
