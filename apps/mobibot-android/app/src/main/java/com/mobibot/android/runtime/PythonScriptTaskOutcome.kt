package com.mobibot.android.runtime

import org.json.JSONObject

enum class PythonScriptTerminalStatus(val journalStatus: String) {
    COMPLETED(AndroidTaskJournal.STATUS_SUCCEEDED),
    CANCELLED(AndroidTaskJournal.STATUS_CANCELLED),
    FAILED(AndroidTaskJournal.STATUS_FAILED),
}

/** Status reported by Python, not inferred from a cancellation request or callback delivery. */
data class PythonScriptTaskOutcome(
    val status: PythonScriptTerminalStatus,
    val message: String,
) {
    val succeeded: Boolean get() = status == PythonScriptTerminalStatus.COMPLETED
    val cancelled: Boolean get() = status == PythonScriptTerminalStatus.CANCELLED

    fun displayMessage(previous: Boolean = false): String {
        val prefix = if (previous) "上一次脚本" else "脚本"
        return when (status) {
            PythonScriptTerminalStatus.COMPLETED -> "${prefix}执行结束：\n$message"
            PythonScriptTerminalStatus.CANCELLED -> "${prefix}已取消：\n$message"
            PythonScriptTerminalStatus.FAILED -> "${prefix}执行失败：$message"
        }
    }

    companion object {
        fun fromRuntimeResult(result: String): PythonScriptTaskOutcome {
            val terminal = try {
                JSONObject(result).opt("status") as? String
            } catch (error: Exception) {
                throw IllegalStateException("Python 脚本返回无效终态", error)
            }
            val status = when (terminal) {
                "completed" -> PythonScriptTerminalStatus.COMPLETED
                "cancelled" -> PythonScriptTerminalStatus.CANCELLED
                else -> throw IllegalStateException("Python 脚本返回不支持的终态")
            }
            return PythonScriptTaskOutcome(status, result)
        }

        fun failed(error: Throwable): PythonScriptTaskOutcome =
            PythonScriptTaskOutcome(PythonScriptTerminalStatus.FAILED, error.message ?: error.javaClass.simpleName)

        fun persistRuntimeResult(
            journal: AndroidTaskJournal,
            taskId: String,
            result: String,
        ): PythonScriptTaskOutcome {
            val outcome = fromRuntimeResult(result)
            return try {
                journal.finish(taskId, outcome.status.journalStatus, result)
                outcome
            } catch (error: Exception) {
                outcome.copy(message = result + "（任务已结束，但任务记录更新失败：${error.message}）")
            }
        }
    }
}
