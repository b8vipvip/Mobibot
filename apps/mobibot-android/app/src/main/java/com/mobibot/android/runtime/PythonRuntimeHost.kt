package com.mobibot.android.runtime

import android.content.Context
import com.chaquo.python.PyObject
import com.chaquo.python.Python
import com.chaquo.python.android.AndroidPlatform
import com.mobibot.android.accessibility.AndroidNativeDeviceBridge
import java.util.UUID

class PythonRuntimeHost(context: Context) {
    private val applicationContext = context.applicationContext
    private val deviceBridge = AndroidNativeDeviceBridge()
    private val controlHostId = UUID.randomUUID().toString()
    private var controlsClosed = false
    private var controlUsed = false

    @Synchronized
    fun module(): PyObject {
        initializationGate.ensureStarted({ Python.isStarted() }) {
            Python.start(AndroidPlatform(applicationContext))
        }
        return Python.getInstance().getModule("mobibot_android_entry")
    }

    fun runtimeInfo(): String = module().callAttr("runtime_info").toString()

    /**
     * Inject the app-owned Kotlin bridge into the embedded Python SDK.
     * The Python Phone constructor performs the authorization/readiness check.
     */
    fun inspectAndroidDevice(): String =
        module().callAttr("inspect_android_device", deviceBridge).toString()

    fun captureScreen(): String =
        module().callAttr("capture_screen", deviceBridge).toString()

    fun streamScreen(
        cancellation: PythonCancellationToken,
        progress: PythonFrameSink,
        fps: Int,
    ): String = module()
        .callAttr("stream_screen", deviceBridge, cancellation, progress, fps)
        .toString()

    fun recognizeScreenText(language: String, maxResults: Int): String =
        module().callAttr("recognize_screen_text", deviceBridge, "android-local", language, maxResults)
            .toString()

    fun tapScreenText(target: String, exact: Boolean, cancellation: PythonCancellationToken): String =
        module().callAttr("tap_screen_text", deviceBridge, target, "android-local", exact, cancellation)
            .toString()

    fun startSemanticEventRecording(): String {
        deviceBridge.start_semantic_event_recording("android-local")
        return """{"status":"recording","source":"accessibility_semantic"}"""
    }

    fun stopSemanticEventRecording(): String =
        deviceBridge.stop_semantic_event_recording("android-local")

    fun closeOwnedSemanticRecording() = deviceBridge.closeOwnedSemanticRecording()

    fun recordingStatus(): String =
        module().callAttr("recording_status", deviceBridge).toString()

    fun finalizeRecordingHost() {
        // No Python initialization or device access solely for teardown.
        if (Python.isStarted()) module().callAttr(
            "finalize_recording_host", deviceBridge, "android-local", controlHostId,
        )
    }

    fun listRetiredRecordingSessions(): String =
        module().callAttr("list_retired_recording_sessions", controlHostId).toString()

    fun inspectRetiredRecordingReport(sessionId: String): String =
        module().callAttr("inspect_retired_recording_report", sessionId, controlHostId).toString()

    fun acknowledgeRetiredRecordingReport(sessionId: String): String =
        module().callAttr("acknowledge_retired_recording_report", sessionId, controlHostId).toString()

    fun startRecording(): String =
        module().callAttr("start_recording", deviceBridge).toString()

    fun pauseRecording(): String =
        module().callAttr("pause_recording", deviceBridge).toString()

    fun resumeRecording(): String =
        module().callAttr("resume_recording", deviceBridge).toString()

    fun stopRecording(name: String): String =
        module().callAttr("stop_recording_report", deviceBridge, name).toString()

    fun acknowledgeRecordingReport(sessionId: String): String =
        module().callAttr("acknowledge_recording_report", deviceBridge, sessionId).toString()

    fun runScript(
        scriptJson: String,
        cancellation: PythonCancellationToken,
        progress: PythonProgressSink,
        projectAssetsJson: String = "[]",
        taskId: String,
    ): String = module()
        .callAttr(
            "run_script", deviceBridge, scriptJson, cancellation, progress, projectAssetsJson,
            "android-local", taskId, controlHostId
        )
        .toString()

    @Synchronized
    fun controlScript(action: String, stepIndex: Int?, expectedTaskId: String?): String {
        check(!controlsClosed) { "脚本控制宿主已关闭" }
        controlUsed = true
        return module().callAttr("control_script", action, stepIndex, expectedTaskId, controlHostId).toString()
    }

    @Synchronized
    fun closePendingScriptControls() {
        if (controlsClosed) return
        controlsClosed = true
        if (controlUsed && Python.isStarted()) {
            module().callAttr("clear_pending_script_breakpoints", controlHostId)
        }
    }

    companion object {
        // All Activity hosts use the same process-global Chaquopy runtime.
        private val initializationGate = AndroidPythonInitializationGate()
    }
}
