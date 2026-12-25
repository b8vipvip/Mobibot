package com.mobibot.android.runtime

import org.json.JSONObject

/** A status-only UI contract. No recorded event data is required to restore controls. */
internal enum class AndroidRecordingControlState(
    val message: String,
    val startEnabled: Boolean,
    val pauseEnabled: Boolean,
    val resumeEnabled: Boolean,
    val stopEnabled: Boolean,
) {
    IDLE("录制器：可开始录制", true, false, false, false),
    RECORDING("录制中", false, true, false, true),
    PAUSED("录制已暂停", false, false, true, true),
    REVIEW("录制已停止，请确认录制结果", false, false, false, true);

    companion object {
        fun parse(payload: String): AndroidRecordingControlState {
            require(payload.length <= 128) { "录制状态响应超出限制" }
            StrictAndroidJsonObject.requireValid(payload)
            val json = JSONObject(payload)
            require(json.length() == 1) { "录制状态响应格式无效" }
            return when (json.opt("status") as? String) {
                "idle" -> IDLE
                "recording" -> RECORDING
                "paused" -> PAUSED
                "review" -> REVIEW
                else -> throw IllegalArgumentException("未知录制状态")
            }
        }
    }
}
