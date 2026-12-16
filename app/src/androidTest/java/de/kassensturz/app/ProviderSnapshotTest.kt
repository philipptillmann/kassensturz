package de.kassensturz.app

import androidx.test.ext.junit.runners.AndroidJUnit4
import androidx.test.platform.app.InstrumentationRegistry
import org.json.JSONObject
import org.junit.Assert.*
import org.junit.Test
import org.junit.runner.RunWith

/** Pure local snapshot rules; no provider credentials or network calls. */
@RunWith(AndroidJUnit4::class)
class ProviderSnapshotTest {
    @Test fun insuranceValueAndIdempotenceUseSameRulesAsServer() {
        val context=InstrumentationRegistry.getInstrumentation().targetContext
        val source=Wealth.empty()
        val input=JSONObject().put("provider","allianz").put("kind","insurance").put("valuation","surrender")
            .put("name","Synthetic policy").put("date","2026-01-31").put("value","1.234,56").put("decimal","de").put("source","document")
        val preview=ProviderCore.call(context,"preview",JSONObject().put("doc",source).put("data",input))
        assertEquals(123456L,preview.getJSONObject("summary").getLong("value"))
        val result=ProviderCore.call(context,"apply",JSONObject().put("doc",source).put("command",preview.getJSONObject("command")))
        Wealth.validate(result)
        assertEquals("other",result.getJSONArray("assets").getJSONObject(0).getString("type"))
        assertEquals("allianz",result.getJSONArray("assets").getJSONObject(0).getJSONObject("provider").getString("id"))
        val again=ProviderCore.call(context,"apply",JSONObject().put("doc",result).put("command",preview.getJSONObject("command")))
        assertEquals(1,again.getJSONArray("assets").length())
        assertEquals(0,again.getJSONArray("events").length())
        input.put("valuation","insured_sum")
        try { ProviderCore.call(context,"preview",JSONObject().put("doc",source).put("data",input));fail("Insured sum must not be a wealth value") } catch(expected:IllegalArgumentException) { }
        val catalog=ProviderCore.call(context,"catalogue",JSONObject()).getJSONArray("providers").rows()
        assertTrue(catalog.map { it.getString("id") }.containsAll(listOf("smartbroker","wuestenrot","alte_leipziger","allianz")))
    }
}
