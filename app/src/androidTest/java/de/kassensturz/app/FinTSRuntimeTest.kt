package de.kassensturz.app

import androidx.test.ext.junit.runners.AndroidJUnit4
import androidx.test.platform.app.InstrumentationRegistry
import com.chaquo.python.Python
import com.chaquo.python.android.AndroidPlatform
import org.json.JSONObject
import org.junit.Assert.*
import org.junit.Test
import org.junit.runner.RunWith

/** Packaging/import checks only: no PIN and no bank network calls. */
@RunWith(AndroidJUnit4::class)
class FinTSRuntimeTest {
    @Test fun standaloneReaderLoadsAndRejectsCredentialPersistence() {
        val context=InstrumentationRegistry.getInstrumentation().targetContext
        synchronized(Python::class.java) { if(!Python.isStarted()) Python.start(AndroidPlatform(context)) }
        val module=Python.getInstance().getModule("fints_android")
        val profile=JSONObject().put("label","Synthetic bank").put("bank_code","12345678")
            .put("endpoint","https://bank.example/fints").put("user_id","synthetic-user")
            .put("customer_id","").put("product_id","SYNTHETICREGISTRATION").put("tan_medium","")
        val normalized=JSONObject(module.callAttr("invoke","validate",profile.toString()).toString())
        assertFalse(normalized.has("error"));assertEquals("12345678",normalized.getString("bank_code"))
        profile.put("pin","must-not-be-saved")
        val rejected=JSONObject(module.callAttr("invoke","validate",profile.toString()).toString())
        assertTrue(rejected.has("error"));assertFalse(rejected.toString().contains("must-not-be-saved"))
        profile.remove("pin");profile.put("endpoint","http://bank.example")
        assertTrue(JSONObject(module.callAttr("invoke","validate",profile.toString()).toString()).has("error"))
    }
}
