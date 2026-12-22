package com.mobibot.android.runtime

import android.content.Context
import java.util.concurrent.Executors
import java.util.concurrent.atomic.AtomicBoolean

interface PythonProgressSink {
    fun onProgress(payload: String)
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
    private val executor = Executors.newSingleThreadExecutor()
    @Volatile
    private var activeToken: PythonCancellationToken? = null

    fun inspectRuntime(
        onResult: (String) -> Unit,
        onError: (Throwable) -> Unit,
    ) {
        executor.execute {
            try {
                onResult(runtime.runtimeInfo())
            } catch (error: Throwable) {
                onError(error)
            }
        }
    }

    @Synchronized
    fun runProbe(
        steps: Int,
        onProgress: (String) -> Unit,
        onCompleted: (String) -> Unit,
        onError: (Throwable) -> Unit,
    ) {
        check(activeToken == null) { "已有 Python 任务正在运行" }
        val token = PythonCancellationToken()
        activeToken = token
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
    }

    fun cancelActive() {
        activeToken?.cancel()
    }

    fun shutdown() {
        cancelActive()
        executor.shutdown()
    }
}
