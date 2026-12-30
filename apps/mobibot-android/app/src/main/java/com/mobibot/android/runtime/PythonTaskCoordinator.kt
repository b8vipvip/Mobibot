package com.mobibot.android.runtime

import android.content.Context
import java.io.File
import java.util.concurrent.RejectedExecutionException
import java.util.concurrent.atomic.AtomicBoolean

interface PythonProgressSink {
    fun onProgress(payload: String)
}

interface PythonFrameSink {
    fun onFrame(base64Jpeg: String)
}

class PythonCancellationToken {
    private val cancelled = AtomicBoolean(false)

    fun cancel() {
        cancelled.set(true)
    }

    fun isCancelled(): Boolean = cancelled.get()
}

class PythonTaskCoordinator(context: Context) {
    private val runtime = PythonRuntimeHost(context)
    private val scriptOwner = Any()
    private val taskJournal: AndroidTaskJournal? =
        try {
            AndroidTaskJournal(File(context.filesDir, "task-journal"))
        } catch (_: Throwable) {
            null
        }
    private val recoveryReview = AndroidInterruptedTaskReview(
        initial = processScriptLease.recoverIfIdle {
            try {
                taskJournal?.let(::recoverJournalForReview)
            } catch (_: Exception) {
                null
            }
        },
        acknowledge = { id ->
            val journal = taskJournal
                ?: throw java.io.IOException("任务记录存储不可用，无法确认中断记录")
            acknowledgeCurrentJournalReview(journal, id)
        },
    )
    private val closed = AtomicBoolean(false)
    private val callbackGate = AndroidTaskCallbackGate()
    private val executor = AndroidPendingTaskQueue(closed::get)
    private val controlExecutor = AndroidPendingTaskQueue(closed::get)

    private fun deliverCallback(callback: () -> Unit) {
        callbackGate.deliver(callback)
    }

    @Volatile
    private var activeToken: PythonCancellationToken? = null

    @Volatile
    private var activeScreenStreamToken: PythonCancellationToken? = null

    @Volatile
    private var lastScriptTaskOutcome: PythonScriptTaskOutcome? = null

    @Volatile
    private var scriptTaskActive = false

    @Volatile
    private var activeScriptId: String? = null

    @Volatile
    private var scriptControlEpoch = 0L

    private var semanticRecordingEpoch = 0L

    @Volatile
    private var scriptPaused = false

    fun isScriptPaused(): Boolean = scriptPaused

    fun hasActiveTask(): Boolean = activeToken != null || processScriptLease.isHeld()

    fun hasAnyScriptTask(): Boolean = processScriptLease.isScriptHeld()

    fun hasActiveScriptTask(): Boolean = scriptTaskActive

    fun peekRecoveredTask(): AndroidTaskRecord? {
        // A prior terminal persistence failure can leave a running record
        // after the in-process task ended. Refresh without requiring a new
        // Activity, but never recover while another owner is executing.
        processScriptLease.recoverIfIdle {
            try {
                recoveryReview.refresh { taskJournal?.let(::recoverJournalForReview) }
            } catch (_: Exception) {
                // Keep existing review evidence on a failed read.
            }
        }
        return recoveryReview.peek()
    }

    fun confirmRecoveredTask(id: String): AndroidTaskRecord =
        processScriptLease.recoverIfIdle { recoveryReview.confirm(id) }
            ?: throw IllegalStateException("设备任务仍在执行，不能确认中断记录")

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
            executor.executeIfOpen {
                val result = runCatching { runtime.runtimeInfo() }
                deliverCallback { result.fold(onSuccess = onResult, onFailure = onError) }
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
            executor.executeIfOpen {
                val result = runCatching { runtime.inspectAndroidDevice() }
                deliverCallback { result.fold(onSuccess = onResult, onFailure = onError) }
            }
        } catch (error: RejectedExecutionException) {
            onError(error)
        }
    }

    @Synchronized
    fun captureScreen(
        onResult: (String) -> Unit,
        onError: (Throwable) -> Unit,
    ) = enqueueExclusiveVision(onResult, onError) { runtime.captureScreen() }

    /** A visible screen read must not queue behind a stale device action or another Activity. */
    private fun enqueueExclusiveVision(
        onResult: (String) -> Unit,
        onError: (Throwable) -> Unit,
        operation: () -> String,
    ) {
        if (closed.get()) {
            onError(IllegalStateException("Python 任务协调器已关闭"))
            return
        }
        if (hasActiveTask()) {
            onError(IllegalStateException("已有设备任务正在运行，请先停止或等待结束"))
            return
        }
        val token = PythonCancellationToken()
        if (!processScriptLease.tryAcquire(token, script = false)) {
            onError(IllegalStateException("另一个窗口正在操作设备，请等待结束"))
            return
        }
        activeToken = token
        fun release() {
            synchronized(this) {
                if (activeToken === token) activeToken = null
                processScriptLease.release(token)
            }
        }
        try {
            // Reserved ownership must drain even on coordinator shutdown.
            executor.execute {
                val result = try {
                    check(!closed.get() && !token.isCancelled()) { "屏幕检查已取消" }
                    val value = operation()
                    check(!token.isCancelled()) { "屏幕检查已取消" }
                    Result.success(value)
                } catch (error: Throwable) {
                    Result.failure(error)
                } finally {
                    release()
                }
                deliverCallback { result.fold(onSuccess = onResult, onFailure = onError) }
            }
        } catch (error: RejectedExecutionException) {
            release()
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
        if (hasActiveTask()) {
            onError(IllegalStateException("已有 Python 任务正在运行，请先停止当前任务"))
            return
        }
        val token = PythonCancellationToken()
        if (!processScriptLease.tryAcquire(token, script = false)) {
            onError(IllegalStateException("另一个窗口正在操作设备，请等待结束"))
            return
        }
        activeToken = token
        activeScreenStreamToken = token
        fun release() {
            synchronized(this) {
                if (activeToken === token) activeToken = null
                if (activeScreenStreamToken === token) activeScreenStreamToken = null
                processScriptLease.release(token)
            }
        }
        try {
            executor.execute {
                val result = try {
                    val sink = object : PythonFrameSink {
                        override fun onFrame(base64Jpeg: String) {
                            if (!token.isCancelled()) {
                                deliverCallback {
                                    if (!token.isCancelled()) onFrame(base64Jpeg)
                                }
                            }
                        }
                    }
                    check(!token.isCancelled()) { "实时预览已在启动前取消" }
                    Result.success(runtime.streamScreen(token, sink, fps))
                } catch (error: Throwable) {
                    Result.failure(error)
                } finally {
                    release()
                }
                // Release exact process ownership before presenting terminal UI or accepting a new preview.
                deliverCallback { result.fold(onSuccess = onCompleted, onFailure = onError) }
            }
        } catch (error: RejectedExecutionException) {
            release()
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
        if (hasActiveTask()) {
            onError(IllegalStateException("当前有持续任务运行，请先停止后再执行文字点击"))
            return
        }
        if (target.isBlank()) {
            onError(IllegalArgumentException("请先输入要点击的屏幕文字"))
            return
        }
        // Reserve the process-wide device-action owner before enqueueing.
        // A second Activity must not start a script while this OCR is pending.
        val owner = Any()
        if (!processScriptLease.tryAcquire(owner, script = false)) {
            onError(IllegalStateException("另一个窗口正在操作设备，请等待结束"))
            return
        }
        val token = PythonCancellationToken()
        activeToken = token
        fun release() {
            synchronized(this) {
                if (activeToken === token) activeToken = null
                processScriptLease.release(owner)
            }
        }
        try {
            executor.execute {
                val result = try {
                    check(!token.isCancelled()) { "文字点击已取消" }
                    Result.success(runtime.tapScreenText(target, exact, token))
                } catch (error: Throwable) {
                    Result.failure(error)
                } finally {
                    release()
                }
                deliverCallback { result.fold(onSuccess = onResult, onFailure = onError) }
            }
        } catch (error: RejectedExecutionException) {
            release()
            onError(error)
        }
    }

    @Synchronized
    fun recognizeScreenText(
        language: String,
        maxResults: Int,
        onResult: (String) -> Unit,
        onError: (Throwable) -> Unit,
    ) = enqueueExclusiveVision(onResult, onError) {
        runtime.recognizeScreenText(language, maxResults)
    }

    @Synchronized
    fun startSemanticEventRecording(onResult: (String) -> Unit, onError: (Throwable) -> Unit) {
        val epoch = semanticRecordingEpoch
        enqueueRecordingCommand(onResult, onError) {
            synchronized(this) {
                check(!closed.get() && semanticRecordingEpoch == epoch) { "语义录制启动请求已过期" }
                runtime.startSemanticEventRecording()
            }
        }
    }

    @Synchronized
    fun stopSemanticEventRecording(onResult: (String) -> Unit, onError: (Throwable) -> Unit) {
        if (closed.get()) {
            onError(IllegalStateException("Python 任务协调器已关闭"))
            return
        }
        semanticRecordingEpoch++
        // Stop must not wait behind a running script or queued start operation.
        try {
            onResult(runtime.stopSemanticEventRecording())
        } catch (error: Throwable) {
            onError(error)
        }
    }

    @Synchronized
    fun closeOwnedSemanticRecording() {
        semanticRecordingEpoch++
        runCatching { runtime.closeOwnedSemanticRecording() }
    }

    @Synchronized
    fun inspectRecordingState(onResult: (String) -> Unit, onError: (Throwable) -> Unit) {
        if (closed.get()) {
            onError(IllegalStateException("Python 任务协调器已关闭"))
            return
        }
        try {
            // Read-only, ordered after earlier recording or device operations,
            // even across Activity reconstruction; never start/stop a recorder.
            executor.executeIfOpen {
                val result = runCatching { runtime.recordingStatus() }
                deliverCallback { result.fold(onSuccess = onResult, onFailure = onError) }
            }
        } catch (error: RejectedExecutionException) {
            onError(error)
        }
    }

    @Synchronized
    fun listRetiredRecordingSessions(onResult: (String) -> Unit, onError: (Throwable) -> Unit) {
        enqueueRecordingCommand(onResult, onError) { runtime.listRetiredRecordingSessions() }
    }

    @Synchronized
    fun inspectRetiredRecordingReport(
        sessionId: String, onResult: (String) -> Unit, onError: (Throwable) -> Unit,
    ) {
        enqueueRecordingCommand(onResult, onError) { runtime.inspectRetiredRecordingReport(sessionId) }
    }

    @Synchronized
    fun acknowledgeRetiredRecordingReport(
        sessionId: String, onResult: (String) -> Unit, onError: (Throwable) -> Unit,
    ) {
        enqueueRecordingCommand(onResult, onError) { runtime.acknowledgeRetiredRecordingReport(sessionId) }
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

    @Synchronized
    fun acknowledgeRecordingReport(
        sessionId: String, onResult: (String) -> Unit, onError: (Throwable) -> Unit,
    ) {
        enqueueRecordingCommand(onResult, onError) { runtime.acknowledgeRecordingReport(sessionId) }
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
        if (hasActiveTask()) {
            onError(IllegalStateException("当前有 Python 持续任务运行，请先结束后再操作录制器"))
            return
        }
        try {
            executor.executeIfOpen {
                val result = runCatching(command)
                deliverCallback { result.fold(onSuccess = onResult, onFailure = onError) }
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
        onCompleted: (PythonScriptTaskOutcome) -> Unit,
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
        if (hasActiveTask()) {
            onError(IllegalStateException("已有 Python 任务正在运行，请先停止当前任务"))
            return
        }
        if (peekRecoveredTask() != null) {
            onError(IllegalStateException("请先人工确认上次中断任务，禁止自动重放"))
            return
        }
        val journal = taskJournal
        if (journal == null) {
            onError(IllegalStateException("任务记录存储不可用，已阻止脚本启动"))
            return
        }
        if (!processScriptLease.tryAcquire(scriptOwner)) {
            onError(IllegalStateException("另一个窗口仍在执行脚本，请先结束当前任务"))
            return
        }
        val taskRecord = try {
            journal.start(scriptName, scriptJson, projectAssetsJson = projectAssetsJson)
        } catch (error: Throwable) {
            processScriptLease.release(scriptOwner)
            onError(IllegalStateException("无法安全记录脚本任务，已阻止启动：${error.message}", error))
            return
        }
        val taskId = taskRecord.id
        val token = PythonCancellationToken()
        lastScriptTaskOutcome = null
        scriptTaskActive = true
        activeScriptId = taskId
        scriptControlEpoch++
        scriptPaused = false
        activeToken = token
        try {
            executor.execute {
                var failure: Throwable? = null
                var terminalOutcome: PythonScriptTaskOutcome? = null
                try {
                    val outcome = try {
                        if (token.isCancelled()) {
                            PythonScriptTaskOutcome.persistCancelledBeforeRuntime(journal, taskId)
                        } else {
                            val sink = object : PythonProgressSink {
                                override fun onProgress(payload: String) {
                                    val eventType = try {
                                        // Only validated start/result boundaries update the
                                        // recovery record; transient UI events leave it intact.
                                        journal.recordScriptProgress(taskId, payload)
                                    } catch (error: Throwable) {
                                        throw IllegalStateException(
                                            "无法持久化脚本步骤状态，已中止后续设备操作：${error.message}",
                                            error,
                                        )
                                    }
                                    if (eventType == "breakpoint") scriptPaused = true
                                    deliverCallback { onProgress(payload) }
                                }
                            }
                            val result = runtime.runScript(
                                scriptJson, token, sink, projectAssetsJson, taskId
                            )
                            PythonScriptTaskOutcome.persistRuntimeResult(journal, taskId, result)
                        }
                    } catch (error: Throwable) {
                        // A cancellation request is not proof of a cooperative stop. The
                        // Python bridge reports that explicitly; an exception is a failure.
                        failure = error
                        try {
                            journal.finishRuntimeFailure(taskId, error)
                        } catch (_: Throwable) {
                            // Preserve the running record for recovery if terminal persistence fails.
                        }
                        PythonScriptTaskOutcome.failed(error)
                    }
                    lastScriptTaskOutcome = outcome
                    terminalOutcome = outcome
                } finally {
                    // Release device ownership before notifying UI. A completion
                    // callback may immediately enqueue the next script.
                    synchronized(this) {
                        if (activeToken === token) activeToken = null
                        scriptTaskActive = false
                        activeScriptId = null
                        scriptPaused = false
                        processScriptLease.release(scriptOwner)
                    }
                }
                // Terminal persistence is committed before callback delivery; a
                // stale Activity callback is discarded after coordinator shutdown.
                terminalOutcome?.let { outcome ->
                    val callbackError = failure
                    deliverCallback {
                        if (callbackError == null) onCompleted(outcome) else onError(callbackError)
                    }
                }
            }
        } catch (error: RejectedExecutionException) {
            if (activeToken === token) activeToken = null
            scriptTaskActive = false
            activeScriptId = null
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
            lastScriptTaskOutcome = PythonScriptTaskOutcome.failed(error)
            processScriptLease.release(scriptOwner)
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
        check(!hasActiveTask()) { "已有 Python 任务正在运行" }
        val token = PythonCancellationToken()
        lastScriptTaskOutcome = null
        activeToken = token
        try {
            executor.execute {
                var result: Result<String>? = null
                try {
                    val sink = object : PythonProgressSink {
                        override fun onProgress(payload: String) {
                            deliverCallback { if (!token.isCancelled()) onProgress(payload) }
                        }
                    }
                    check(!token.isCancelled()) { "诊断任务已在启动前取消" }
                    result = Result.success(
                        runtime.module().callAttr("run_probe", steps, token, sink).toString()
                    )
                } catch (error: Throwable) {
                    result = Result.failure(error)
                } finally {
                    synchronized(this) {
                        if (activeToken === token) activeToken = null
                    }
                }
                result?.let { terminal ->
                    deliverCallback { terminal.fold(onSuccess = onCompleted, onFailure = onError) }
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
        val expectedTaskId = activeScriptId
        val expectedEpoch = scriptControlEpoch
        if (expectedTaskId == null && (hasActiveTask() || action != "toggle_breakpoint")) {
            onError(IllegalStateException("当前没有可控制的脚本任务"))
            return
        }
        try {
            controlExecutor.execute {
                if (closed.get() || scriptControlEpoch != expectedEpoch || activeScriptId != expectedTaskId) return@execute
                try {
                    // Python verifies ownership again under its control lock. A queued
                    // command may otherwise race across the end of one script and start
                    // of the next script between this check and the Python call.
                    val result = runtime.controlScript(action, stepIndex, expectedTaskId)
                    synchronized(this) {
                        if (closed.get() || scriptControlEpoch != expectedEpoch || activeScriptId != expectedTaskId) return@synchronized
                        when (action) {
                            "pause", "step" -> scriptPaused = true
                            "resume" -> scriptPaused = false
                        }
                        onResult(result)
                    }
                } catch (error: Throwable) {
                    synchronized(this) {
                        if (!closed.get() && scriptControlEpoch == expectedEpoch && activeScriptId == expectedTaskId) {
                            onError(error)
                        }
                    }
                }
            }
        } catch (error: RejectedExecutionException) {
            onError(error)
        }
    }

    fun cancelScreenStream() {
        // A stale preview stop must never cancel a newly acquired script/task.
        activeScreenStreamToken?.cancel()
    }

    fun cancelActive() {
        activeToken?.cancel()
    }

    /**
     * A foreground-service loss removes the execution guarantee. Cancel the
     * in-process script and persist an interruption before allowing a later
     * process to present the task for human review; never replay it.
     */
    @Synchronized
    fun interruptForForegroundServiceLoss(reason: String): Boolean {
        val id = activeScriptId ?: return false
        activeToken?.cancel()
        val journal = taskJournal ?: return false
        return try {
            journal.interruptForExternalStop(id, reason)
            true
        } catch (error: Throwable) {
            android.util.Log.e("Mobibot", "前台服务退出后无法提交中断记录；保留运行记录供下次恢复", error)
            false
        }
    }

    /** Android's foreground-service time limit is an interruption, not a successful stop. */
    @Synchronized
    fun interruptForForegroundServiceTimeout(): Boolean =
        interruptForForegroundServiceLoss(
            "Android 前台服务达到系统运行时限；任务已请求停止，请人工核对设备状态。未自动重放。",
        )

    fun shutdown() {
        if (closed.compareAndSet(false, true)) {
            // Close callback delivery before touching the runtime. Do this
            // outside the coordinator monitor so an in-flight UI callback
            // can safely call back into synchronized coordinator methods.
            callbackGate.close()
            synchronized(this) {
                closeOwnedSemanticRecording()
                cancelActive()
                // Serialized with runtime control calls; late queued or in-flight
                // requests cannot recreate this Activity's discarded idle controls.
                runCatching { runtime.closePendingScriptControls() }
                try {
                    executor.shutdown {
                        runCatching { runtime.finalizeRecordingHost() }.onFailure {
                            // Never log captured content or disclose it across Activities.
                            android.util.Log.w("Mobibot", "录制宿主收尾失败，保留原录制证据")
                        }
                    }
                } finally {
                    controlExecutor.shutdown()
                }
            }
        }
    }
    companion object {
        private val processScriptLease = AndroidProcessScriptLease()
    }
}
