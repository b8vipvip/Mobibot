package com.mobibot.android.runtime

import java.util.UUID
import org.json.JSONArray
import org.json.JSONObject

/** A stop report is an envelope, not a script; the inner JSON schema stays unchanged. */
internal data class AndroidRecordingReviewReport(
    val sessionId: String,
    val name: String,
    val scriptJson: String,
    val stopReason: String?,
) {
    companion object {
        fun parse(payload: String): AndroidRecordingReviewReport {
            StrictAndroidJsonObject.requireValid(payload, maximumChars = 8 * AndroidScriptStore.MAX_SCRIPT_BYTES)
            val root = JSONObject(payload)
            require(root.keys().asSequence().toSet() == setOf(
                "session_id", "name", "script_json", "stop_reason",
            )) { "录制结果字段无效" }
            val session = root.opt("session_id") as? String
                ?: throw IllegalArgumentException("缺少录制会话身份")
            require(runCatching { UUID.fromString(session).toString() == session }.getOrDefault(false)) {
                "录制会话身份无效"
            }
            val name = root.opt("name") as? String ?: throw IllegalArgumentException("缺少录制名称")
            require(name.isNotBlank() && name.length <= 256) { "录制名称无效" }
            val script = root.opt("script_json") as? String ?: throw IllegalArgumentException("缺少录制脚本")
            StrictAndroidJsonObject.requireValid(script, maximumChars = 2 * AndroidScriptStore.MAX_SCRIPT_BYTES, maximumDepth = 64)
            val document = JSONObject(script)
            require(document.keys().asSequence().toSet() == setOf("version", "name", "steps") &&
                document.opt("version") == 1 && document.opt("name") == name &&
                document.opt("steps") is JSONArray) { "录制结果与脚本身份不一致" }
            val reason = if (root.isNull("stop_reason")) {
                null
            } else {
                root.opt("stop_reason") as? String
                    ?: throw IllegalArgumentException("录制结束说明无效")
            }
            require(reason == null || (reason.isNotBlank() && reason.length <= 500)) { "录制结束说明无效" }
            return AndroidRecordingReviewReport(session, name, script, reason)
        }
    }
}
