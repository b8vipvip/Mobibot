package com.mobibot.android.runtime

import android.content.Context
import java.io.File
import java.util.concurrent.Executors
import org.json.JSONObject
import java.util.concurrent.RejectedExecutionException
import java.util.concurrent.atomic.AtomicBoolean

interface PythonProgressSink {
    fun onProgress(payload: String)
}

interface PythonFrameSink {
    fun onFrame(base64Jpeg: String)
}

data class PythonScriptTaskOutcome(
    val succeeded: Boolean,
    val message: String,
)

class PythonCancellationToken {
    private val cancelled = AtomicBoolean(false)

    fun cancel() {
        cancelled.set(true)
    }

    fun isCancelled(): Boolean = cancelled.get()
}

class PythonTaskCoordinator(context: Context) {
    private val runtime = PythonRuntimeHost(context)
    private val taskJournal: AndroidTaskJournal? =
        try {
            AndroidTaskJournal(File(context.filesDir, "task-journal"))
        } catch (_: Throwable) {
            null
        }
    @Volatile
    private var recoveredTask: AndroidTaskRecord? =
        try {
            taskJournal?.recoverInterrupted()
                ?: taskJournal?.load()?.takeIf {
                    it.status == AndroidTaskJournal.STATUS_INTERRUPTED
                }
        } catch (_: Throwable) {
            try {
                taskJournal?.load()?.takeIf {
                    it.status == AndroidTaskJournal.STATUS_RUNNING ||
                        it.status == AndroidTaskJournal.STATUS_INTERRUPTED
                }?.copy(
                    status = AndroidTaskJournal.STATUS_INTERRUPTED,
                    message = "上次任务仍有未完成记录，但无法写入中断标记；未自动重放。",
                )
            } catch (_: Throwable) {
                null
            }
        }
    private val executor = Executors.newSingleThreadExecutor()
    private val controlExecutor = Executors.newSingleThreadExecutor()
    private val closed = AtomicBoolean(false)

    @Volatile
    private var activeToken: PythonCancellationToken? = null

    @Volatile
    private var lastScriptTaskOutcome: PythonScriptTaskOutcome? = null

    @Volatile
    private var scriptTaskActive = false

    @Volatile
    private var scriptPaused = false

    fun isScriptPaused(): Boolean = scriptPaused

    fun hasActiveTask(): Boolean = activeToken != null

    fun hasActiveScriptTask(): Boolean = scriptTaskActive

    @Synchronized
    fun takeRecoveredTask(): AndroidTaskRecord? {
        val recovered = recoveredTask ?: return null
        return try {
            val journal = taskJournal
                ?: throw java.io.IOException("任务记录存储不可用，无法确认中断记录")
            journal.acknowledgeInterrupted(recovered.id)
            recoveredTask = null
            recovered
        } catch (error: Exception) {
            recovered.copy(
                message = (recovered.message.orEmpty() +
                    "\n中断记录确认失败，已阻止新任务覆盖：" + error.message).trim(),
            )
        }
    }

    @Synchronized
    fun takeLastScriptTaskOutcome(): PythonScriptTaskOutcome? {
        val outcome = lastScriptTaskOutcome
        lastScriptTaskOutcome = null
        return outcome
    }

    @Synchronized
    fun inspectRuntime(
        onResult: (String) -> Unit,
        onError: (Throwable) -> Unit,
    ) {
        if (closed.get()) {
            onError(IllegalStateException("Python 任务协调器已关闭"))
            return
        }
        try {
            executor.execute {
                try {
                    onResult(runtime.runtimeInfo())
                } catch (error: Throwable) {
                    onError(error)
                }
            }
        } catch (error: RejectedExecutionException) {
            onError(error)
        }
    }

    @Synchronized
    fun inspectAndroidDevice(
        onResult: (String) -> Unit,
        onError: (Throwable) -> Unit,
    ) {
        if (closed.get()) {
            onError(IllegalStateException("Python 任务协调器已关闭"))
            return
        }
        try {
            executor.execute {
                try {
                    onResult(runtime.inspectAndroidDevice())
                } catch (error: Throwable) {
                    onError(error)
                }
            }
        } catch (error: RejectedExecutionException) {
            onError(error)
        }
    }

    @Synchronized
    fun captureScreen(
        onResult: (String) -> Unit,
        onError: (Throwable) -> Unit,
    ) {
        if (closed.get()) {
            onError(IllegalStateException("Python 任务协调器已关闭"))
            return
        }
        try {
            executor.execute {
                try {
                    onResult(runtime.captureScreen())
                } catch (error: Throwable) {
                    onError(error)
                }
            }
        } catch (error: RejectedExecutionException) {
            onError(error)
        }
    }

    @Synchronized
    fun runScreenStream(
        fps: Int,
        onFrame: (String) -> Unit,
        onCompleted: (String) -> Unit,
        onError: (Throwable) -> Unit,
    ) {
        if (closed.get()) {
            onError(IllegalStateException("Python 任务协调器已关闭"))
            return
        }
        require(fps in 1..5) { "实时预览帧率必须在 1 到 5 FPS 之间" }
        if (activeToken != null) {
            onError(IllegalStateException("已有 Python 任务正在运行，请先停止当前任务"))
            return
        }
        val token = PythonCancellationToken()
        lastScriptTaskOutcome = null
        activeToken = token
        try {
            executor.execute {
                try {
                    val sink = object : PythonFrameSink {
                        override fun onFrame(base64Jpeg: String) {
                            onFrame(base64Jpeg)
                        }
                    }
                    val result = runtime.streamScreen(token, sink, fps)
                    onCompleted(result)
                } catch (error: Throwable) {
                    onError(error)
                } finally {
                    synchronized(this) {
                        if (activeToken === token) activeToken = null
                    }
                }
            }
        } catch (error: RejectedExecutionException) {
            if (activeToken === token) activeToken = null
            onError(error)
        }
    }

    @Synchronized
    fun tapScreenText(
        target: String,
        exact: Boolean = true,
        onResult: (String) -> Unit,
        onError: (Throwable) -> Unit,
    ) {
        if (closed.get()) {
            onError(IllegalStateException("Python 任务协调器已关闭"))
            return
        }
        if (activeToken != null) {
            onError(IllegalStateException("当前有持续任务运行，请先停止后再执行文字点击"))
            return
        }
        if (target.isBlank()) {
            onError(IllegalArgumentException("请先输入要点击的屏幕文字"))
            return
        }
        try {
            executor.execute {
                try {
                    onResult(runtime.tapScreenText(target, exact))
                } catch (error: Throwable) {
                    onError(error)
                }
            }
        } catch (error: RejectedExecutionException) {
            onError(error)
        }
    }

    @Synchronized
    fun recognizeScreenText(
        language: String,
        maxResults: Int,
        onResult: (String) -> Unit,
        onError: (Throwable) -> Unit,
    ) {
        if (closed.get()) {
            onError(IllegalStateException("Python 任务协调器已关闭"))
            return
        }
        try {
            executor.execute {
                try {
                    onResult(runtime.recognizeScreenText(language, maxResults))
                } catch (error: Throwable) {
                    onError(error)
                }
            }
        } catch (error: RejectedExecutionException) {
            onError(error)
        }
    }

    @Synchronized
    fun startSemanticEventRecording(onResult: (String) -> Unit, onError: (Throwable) -> Unit) {
        enqueueRecordingCommand(onResult, onError) { runtime.startSemanticEventRecording() }
    }

    @Synchronized
    fun stopSemanticEventRecording(onResult: (String) -> Unit, onError: (Throwable) -> Unit) {
        enqueueRecordingCommand(onResult, onError) { runtime.stopSemanticEventRecording() }
    }

    @Synchronized
    fun startRecording(onResult: (String) -> Unit, onError: (Throwable) -> Unit) {
        enqueueRecordingCommand(onResult, onError) { runtime.startRecording() }
    }

    @Synchronized
    fun pauseRecording(onResult: (String) -> Unit, onError: (Throwable) -> Unit) {
        enqueueRecordingCommand(onResult, onError) { runtime.pauseRecording() }
    }

    @Synchronized
    fun resumeRecording(onResult: (String) -> Unit, onError: (Throwable) -> Unit) {
        enqueueRecordingCommand(onResult, onError) { runtime.resumeRecording() }
    }

    @Synchronized
    fun stopRecording(
        name: String,
        onResult: (String) -> Unit,
        onError: (Throwable) -> Unit,
    ) {
        enqueueRecordingCommand(onResult, onError) { runtime.stopRecording(name) }
    }

    private fun enqueueRecordingCommand(
        onResult: (String) -> Unit,
        onError: (Throwable) -> Unit,
        command: () -> String,
    ) {
        if (closed.get()) {
            onError(IllegalStateException("Python 任务协调器已关闭"))
            return
        }
        if (activeToken != null) {
            onError(IllegalStateException("当前有 Python 持续任务运行，请先结束后再操作录制器"))
            return
        }
        try {
            executor.execute {
                try {
                    onResult(command())
                } catch (error: Throwable) {
                    onError(error)
                }
            }
        } catch (error: RejectedExecutionException) {
            onError(error)
        }
    }

    @Synchronized
    fun runScript(
        scriptJson: String,
        projectAssetsJson: String = "[]",
        scriptName: String? = null,
        onProgress: (String) -> Unit,
        onCompleted: (String) -> Unit,
        onError: (Throwable) -> Unit,
    ) {
        if (closed.get()) {
            onError(IllegalStateException("Python 任务协调器已关闭"))
            return
        }
        if (scriptJson.isBlank()) {
            onError(IllegalArgumentException("脚本内容不能为空"))
            return
        }
        if (activeToken != null) {
            onError(IllegalStateException("已有 Python 任务正在运行，请先停止当前任务"))
            return
        }
        val journal = taskJournal
        if (journal == null) {
            onError(IllegalStateException("任务记录存储不可用，已阻止脚本启动"))
            return
        }
        val taskRecord = try {
            journal.start(scriptName, scriptJson)
        } catch (error: Throwable) {
            onError(IllegalStateException("无法安全记录脚本任务，已阻止启动：${error.message}", error))
            return
        }
        val taskId = taskRecord.id
        val token = PythonCancellationToken()
        lastScriptTaskOutcome = null
        scriptTaskActive = true
        scriptPaused = false
        activeToken = token
        try {
            executor.execute {
                var lastJournalProgressAt = 0L
                try {
                    val sink = object : PythonProgressSink {
                        override fun onProgress(payload: String) {
                            val now = System.currentTimeMillis()
                            val eventType = try {
                                JSONObject(payload).optString("type")
                            } catch (_: Throwable) {
                                ""
                            }
                            val isStepBoundary = eventType == "step" || eventType == "step_result"
                            if (isStepBoundary || now - lastJournalProgressAt >= 1_000L) {
                                try {
                                    journal.updateProgress(taskId, payload, now)
                                    lastJournalProgressAt = now
                                } catch (error: Throwable) {
                                    if (isStepBoundary) {
                                        // 步骤开始/结果是恢复诊断的安全边界；落盘失败时必须中止脚本，
                                        // 不能继续执行一个没有持久化边界的设备副作用。
                                        throw IllegalStateException(
                                            "无法持久化脚本步骤状态，已中止后续设备操作：${error.message}",
                                            error,
                                        )
                                    }
                                }
                            }
                            if (eventType == "breakpoint") scriptPaused = true
                            onProgress(payload)
                        }
                    }
                    val result = runtime.runScript(
                        scriptJson, token, sink, projectAssetsJson
                    )
                    val journalWarning = try {
                        journal.finish(taskId, AndroidTaskJournal.STATUS_SUCCEEDED, result)
                        null
                    } catch (error: Throwable) {
                        "（任务已完成，但任务记录更新失败：${error.message}）"
                    }
                    val displayResult = if (journalWarning == null) result else result + journalWarning
                    lastScriptTaskOutcome = PythonScriptTaskOutcome(true, displayResult)
                    onCompleted(displayResult)
                } catch (error: Throwable) {
                    val taskStatus = if (token.isCancelled()) {
                        AndroidTaskJournal.STATUS_CANCELLED
                    } else {
                        AndroidTaskJournal.STATUS_FAILED
                    }
                    try {
                        journal.finish(
                            taskId, taskStatus, AndroidTaskJournal.formatFailure(error)
                        )
                    } catch (_: Throwable) {
                        // 任务执行结果仍通过回调报告；启动记录保留供下次启动诊断。
                    }
                    lastScriptTaskOutcome = PythonScriptTaskOutcome(
                        false, error.message ?: error.javaClass.simpleName
                    )
                    onError(error)
                } finally {
                    synchronized(this) {
                        if (activeToken === token) activeToken = null
                        scriptTaskActive = false
                        scriptPaused = false
                    }
                }
            }
        } catch (error: RejectedExecutionException) {
            if (activeToken === token) activeToken = null
            scriptTaskActive = false
            scriptPaused = false
            try {
                journal.finish(
                    taskId,
                    AndroidTaskJournal.STATUS_FAILED,
                    AndroidTaskJournal.formatFailure(error),
                )
            } catch (_: Throwable) {
                // 保留 running 记录供下次启动标记为中断。
            }
            lastScriptTaskOutcome = PythonScriptTaskOutcome(
                false, error.message ?: error.javaClass.simpleName
            )
            onError(error)
        }
    }

    @Synchronized
    fun runProbe(
        steps: Int,
        onProgress: (String) -> Unit,
        onCompleted: (String) -> Unit,
        onError: (Throwable) -> Unit,
    ) {
        check(!closed.get()) { "Python 任务协调器已关闭" }
        check(activeToken == null) { "已有 Python 任务正在运行" }
        val token = PythonCancellationToken()
        lastScriptTaskOutcome = null
        activeToken = token
        try {
            executor.execute {
                try {
                    val sink = object : PythonProgressSink {
                        override fun onProgress(payload: String) {
                            onProgress(payload)
                        }
                    }
                    val result = runtime.module()
                        .callAttr("run_probe", steps, token, sink)
                        .toString()
                    onCompleted(result)
                } catch (error: Throwable) {
                    onError(error)
                } finally {
                    synchronized(this) {
                        if (activeToken === token) {
                            activeToken = null
                        }
                    }
                }
            }
        } catch (error: RejectedExecutionException) {
            if (activeToken === token) {
                activeToken = null
            }
            onError(error)
        }
    }

    @Synchronized
    fun controlScript(
        action: String,
        stepIndex: Int? = null,
        onResult: (String) -> Unit,
        onError: (Throwable) -> Unit,
    ) {
        if (closed.get()) {
            onError(IllegalStateException("Python 任务协调器已关闭"))
            return
        }
        if (activeToken == null && action != "toggle_breakpoint") {
            onError(IllegalStateException("当前没有正在运行的脚本"))
            return
        }
        try {
            controlExecutor.execute {
                try {
                    val result = runtime.controlScript(action, stepIndex)
                    when (action) {
                        "pause", "step" -> scriptPaused = true
                        "resume" -> scriptPaused = false
                    }
                    onResult(result)
                } catch (error: Throwable) {
                    onError(error)
                }
            }
        } catch (error: RejectedExecutionException) {
            onError(error)
        }
    }

    fun cancelActive() {
        activeToken?.cancel()
    }

    @Synchronized
    fun shutdown() {
        if (closed.compareAndSet(false, true)) {
            cancelActive()
            executor.shutdown()
            controlExecutor.shutdown()
        }
    }
}
