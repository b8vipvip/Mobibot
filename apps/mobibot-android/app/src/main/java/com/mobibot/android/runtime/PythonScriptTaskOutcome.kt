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
    val partialEffectPossible: Boolean = false,
) {
    val succeeded: Boolean get() = status == PythonScriptTerminalStatus.COMPLETED
    val cancelled: Boolean get() = status == PythonScriptTerminalStatus.CANCELLED

    fun displayMessage(previous: Boolean = false): String {
        val prefix = if (previous) "上一次脚本" else "脚本"
        return when (status) {
            PythonScriptTerminalStatus.COMPLETED -> "${prefix}执行结束：\n$message"
            PythonScriptTerminalStatus.CANCELLED -> {
                val partial = if (partialEffectPossible) "\n当前步骤已发送部分动作，最终效果未知。" else ""
                "${prefix}已取消：\n$message$partial\n已发送的设备动作可能已生效；请核对设备状态，不会自动重放。"
            }
            PythonScriptTerminalStatus.FAILED -> "${prefix}执行失败：$message"
        }
    }

    companion object {
        fun fromRuntimeResult(result: String): PythonScriptTaskOutcome {
            val payload = try {
                StrictAndroidJsonObject.requireValid(result, maximumChars = 1024 * 1024)
                JSONObject(result)
            } catch (error: Exception) {
                throw IllegalStateException("Python 脚本返回无效终态", error)
            }
            val status = when (payload.opt("status")) {
                "completed" -> PythonScriptTerminalStatus.COMPLETED
                "cancelled" -> PythonScriptTerminalStatus.CANCELLED
                else -> throw IllegalStateException("Python 脚本返回不支持的终态")
            }
            val name = (payload.opt("name") as? String)?.takeIf { it.isNotBlank() }
                ?: throw IllegalStateException("Python 脚本返回终态缺少脚本名称")
            fun count(key: String, maximum: Int): Int {
                val number = payload.opt(key)
                val value = when (number) {
                    is Int -> number.toLong()
                    is Long -> number
                    else -> throw IllegalStateException("Python 脚本返回无效步骤计数：$key")
                }
                if (value !in 0L..maximum.toLong()) {
                    throw IllegalStateException("Python 脚本步骤计数超出范围：$key")
                }
                return value.toInt()
            }
            val executed = count("executed_steps", 100_000)
            // Persist bounded, validated facts only; a long name or extra value
            // cannot truncate the terminal JSON and erase the confirmed count.
            val normalized = JSONObject()
                .put("status", payload.opt("status"))
                .put("name", boundedDisplayText(name, 80))
                .put("executed_steps", executed)
            val partial = if (payload.has("partial_effect_possible")) {
                if (status != PythonScriptTerminalStatus.CANCELLED || payload.opt("partial_effect_possible") != true) {
                    throw IllegalStateException("Python 脚本返回无效的部分动作标记")
                }
                normalized.put("partial_effect_possible", true)
                true
            } else false
            if (status == PythonScriptTerminalStatus.COMPLETED) {
                val steps = count("steps", Int.MAX_VALUE)
                val results = count("results", 100_000)
                if (results != executed || (steps == 0) != (executed == 0)) {
                    throw IllegalStateException("Python 脚本完成结果与步骤计数不一致")
                }
                normalized.put("steps", steps).put("results", results)
            }
            return PythonScriptTaskOutcome(status, normalized.toString(), partial)
        }

        fun failed(error: Throwable): PythonScriptTaskOutcome {
            val raw = error.message ?: error.javaClass.simpleName
            val bounded = if (raw.length <= 5_000) boundedDisplayText(raw, 5_000)
                else boundedDisplayText(raw, 4_999) + "…"
            return PythonScriptTaskOutcome(PythonScriptTerminalStatus.FAILED, bounded)
        }

        /** The task owner knows no Python invocation was made when cancellation precedes dispatch. */
        fun persistCancelledBeforeRuntime(journal: AndroidTaskJournal, taskId: String): PythonScriptTaskOutcome {
            val outcome = PythonScriptTaskOutcome(
                PythonScriptTerminalStatus.CANCELLED, "脚本在运行时调用前取消，未开始执行设备动作。"
            )
            return try {
                journal.finish(taskId, outcome.status.journalStatus, outcome.message)
                outcome
            } catch (error: Exception) {
                outcome.copy(message = outcome.message + "（任务记录更新失败：${error.message}）")
            }
        }

        fun persistRuntimeResult(
            journal: AndroidTaskJournal,
            taskId: String,
            result: String,
        ): PythonScriptTaskOutcome {
            val outcome = try {
                fromRuntimeResult(result)
            } catch (error: IllegalStateException) {
                throw RuntimeCompletionMismatchException("Python 脚本终态无效，必须人工复核", error)
            }
            return try {
                val facts = JSONObject(outcome.message)
                if (outcome.succeeded) {
                    journal.finishRuntimeCompleted(
                        taskId, facts.getInt("steps"), facts.getInt("executed_steps"), outcome.message,
                    )
                    outcome
                } else {
                    val needsReview = journal.finishRuntimeCancelled(
                        taskId, facts.getInt("executed_steps"), outcome.partialEffectPossible, outcome.message,
                    )
                    if (needsReview) outcome.copy(message = outcome.message + "\n请先人工确认中断记录，再启动新的任务。")
                    else outcome
                }
            } catch (error: java.io.IOException) {
                if (outcome.succeeded) {
                    failed(IllegalStateException("运行时报告完成，但无法核实或持久化成功终态；请人工复核", error))
                } else {
                    outcome.copy(message = outcome.message + "（任务已结束，但任务记录更新失败：${error.message}）")
                }
            }
        }
    }
}
