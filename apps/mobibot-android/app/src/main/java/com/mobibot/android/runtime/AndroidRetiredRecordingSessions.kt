package com.mobibot.android.runtime

import org.json.JSONObject

/** Only opaque retired session identities may be listed before explicit selection. */
internal object AndroidRetiredRecordingSessions {
    private val sessionId = Regex("^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$")

    fun parse(payload: String): List<String> {
        StrictAndroidJsonObject.requireValid(payload, maximumChars = 4096)
        val json = JSONObject(payload)
        require(json.length() == 1) { "中断录制列表格式无效" }
        val array = json.optJSONArray("sessions") ?: throw IllegalArgumentException("中断录制列表无效")
        require(array.length() <= 32) { "中断录制列表超出限制" }
        val ids = (0 until array.length()).map { index ->
            val value = array.opt(index) as? String ?: throw IllegalArgumentException("录制身份类型无效")
            require(sessionId.matches(value)) { "录制身份格式无效" }
            value
        }
        require(ids.toSet().size == ids.size) { "中断录制身份重复" }
        return ids
    }
}
