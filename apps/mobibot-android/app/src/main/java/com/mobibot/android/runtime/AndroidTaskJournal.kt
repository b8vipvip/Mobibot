package com.mobibot.android.runtime

import java.io.ByteArrayOutputStream
import java.io.File
import java.io.FileInputStream
import java.io.FileOutputStream
import java.io.IOException
import java.nio.ByteBuffer
import java.nio.charset.CodingErrorAction
import java.nio.charset.CharacterCodingException
import java.security.MessageDigest
import java.util.UUID
import org.json.JSONObject

internal class RuntimeCompletionMismatchException(message: String, cause: Throwable? = null) :
    IllegalStateException(message, cause)

/** A readable but incompatible schema is not ordinary recoverable corruption. */
private class TaskJournalSchemaException(message: String, cause: Throwable? = null) :
    IOException(message, cause)

data class AndroidTaskRecord(
    val id: String,
    val scriptName: String?,
    val scriptSha256: String,
    val status: String,
    val startedAtMillis: Long,
    val updatedAtMillis: Long,
    val progress: String?,
    val message: String?,
    val projectAssetsSha256: String? = null,
    val scriptIdentityKnown: Boolean = true,
)

/**
 * 单任务持久化日志。进程重启后只标记中断，不自动重放有设备副作用的脚本。
 */
class AndroidTaskJournal internal constructor(
    private val directory: File,
    private val syncDirectory: (File) -> Unit,
) {
    constructor(directory: File) : this(directory, { AndroidTaskJournalDirectorySync.sync(it) })

    companion object {
        const val STATUS_RUNNING = "running"
        const val STATUS_SUCCEEDED = "succeeded"
        const val STATUS_FAILED = "failed"
        const val STATUS_CANCELLED = "cancelled"
        const val STATUS_INTERRUPTED = "interrupted"
        const val STATUS_ACKNOWLEDGED = "acknowledged"
        private const val CURRENT_SCHEMA_VERSION = 1
        // Activity recreation can open multiple journal instances for the same app process.
        // Serialize the whole read/restore/write transaction, not only a single instance.
        private val processJournalLock = Any()
        // Do not trust replay-policy metadata supplied by the embedded Python runtime.
        // Bind the policy to the action again at the native persistence boundary.
        private val SAFE_REPLAY_ACTIONS = setOf(
            "wait", "wait_image", "wait_color", "wait_text", "set_variable",
            "repeat", "end_repeat", "if", "else", "end_if",
        )
        private val CONFIRM_REPLAY_ACTIONS = setOf(
            "tap", "double_tap", "long_press", "swipe", "drag", "text", "press",
            "tap_image", "tap_color", "tap_text",
        )

        internal fun expectedReplayPolicy(action: String): String? = when {
            action in SAFE_REPLAY_ACTIONS -> "safe"
            action in CONFIRM_REPLAY_ACTIONS -> "confirm"
            else -> null
        }
        private const val MAX_RECORD_BYTES = 128 * 1024
        private const val MAX_PROGRESS_CHARS = 1_000
        private const val MAX_MESSAGE_CHARS = 5_000
        private const val MAX_ASSET_PAYLOAD_BYTES = 32 * 1024 * 1024
        private const val UNKNOWN_RECOVERY_MESSAGE =
            "当前任务记录缺失或损坏；历史备份仅能证明更早任务的终态，最新任务身份与结果未知。请人工确认，未自动重放。"

        /** Hash the exact UTF-8 payload supplied to Python, without persisting resource contents. */
        internal fun digestAssetPayload(payload: String): String {
            require(payload.isNotEmpty() && payload.length <= MAX_ASSET_PAYLOAD_BYTES) { "资源运行载荷大小无效" }
            val digest = MessageDigest.getInstance("SHA-256")
            var start = 0
            var total = 0
            while (start < payload.length) {
                var end = minOf(start + 8192, payload.length)
                if (end < payload.length && payload[end - 1].isHighSurrogate()) end--
                val bytes = AndroidScriptTransfer.encodeUtf8(payload.substring(start, end), 4 * 8192)
                total += bytes.size
                require(total <= MAX_ASSET_PAYLOAD_BYTES) { "资源运行载荷超过大小限制" }
                digest.update(bytes)
                start = end
            }
            return digest.digest().joinToString("") { "%02x".format(it) }
        }

        /** 保留本地任务失败的完整调用栈，但严格遵守单条记录大小上限。 */
        fun formatFailure(error: Throwable): String =
            boundedTaskFailure(error, MAX_MESSAGE_CHARS)
    }

    init {
        requireCanonicalManagedDirectory(directory, "任务记录目录")
        if (!directory.exists() && !directory.mkdirs() && !directory.isDirectory) {
            throw IOException("无法创建任务记录目录")
        }
        requireExistingManagedDirectory(directory, "任务记录目录")
    }

    fun start(
        scriptName: String?, scriptJson: String, nowMillis: Long = System.currentTimeMillis(),
        projectAssetsJson: String? = null,
    ): AndroidTaskRecord = synchronized(processJournalLock) {
        require(scriptJson.isNotBlank()) { "脚本内容不能为空" }
        require(nowMillis >= 0L) { "任务启动时间无效" }
        val existing = load()
        if (existing?.status == STATUS_RUNNING || existing?.status == STATUS_INTERRUPTED) {
            throw IOException("存在尚未确认的运行中断任务；请先查看并确认中断记录，禁止覆盖")
        }
        val record = AndroidTaskRecord(
            id = UUID.randomUUID().toString(),
            scriptName = scriptName?.let { boundedDisplayText(it, 80) },
            scriptSha256 = sha256(AndroidScriptTransfer.encodeUtf8(scriptJson, AndroidScriptStore.MAX_SCRIPT_BYTES)),
            status = STATUS_RUNNING,
            startedAtMillis = nowMillis,
            updatedAtMillis = nowMillis,
            progress = null,
            message = "脚本已启动",
            projectAssetsSha256 = projectAssetsJson?.let { digestAssetPayload(it) },
        )
        write(record)
        return@synchronized record
    }

    fun updateProgress(id: String, progress: String, nowMillis: Long = System.currentTimeMillis()): Unit = synchronized(processJournalLock) {
        requireNonNegativeTimestamp(nowMillis, "任务进度更新时间")
        val current = load()
            ?: throw IOException("任务记录不存在，无法安全持久化步骤进度")
        if (current.id != id) {
            throw IOException("任务记录 ID 已变化，拒绝写入过期任务进度")
        }
        if (current.status != STATUS_RUNNING) {
            throw IOException("任务已不处于运行状态，拒绝继续执行步骤")
        }
        // Durable progress is evidence, not display text: never truncate JSON or
        // replace malformed Unicode in a confirmed boundary.
        require(progress.length <= MAX_PROGRESS_CHARS) { "任务进度超过大小限制" }
        if (progress.isNotEmpty()) {
            AndroidScriptTransfer.encodeUtf8(progress, 4 * MAX_PROGRESS_CHARS)
        }
        write(current.copy(
            updatedAtMillis = maxOf(nowMillis, current.updatedAtMillis),
            progress = progress,
        ))
    }

    /**
     * Keep only validated durable step boundaries for recovery. UI-only events
     * cannot replace a confirmed result, and long display fields are omitted
     * instead of truncating JSON partway through a value.
     */
    fun recordScriptProgress(
        id: String, payload: String, nowMillis: Long = System.currentTimeMillis(),
    ): String = synchronized(processJournalLock) {
        requireNonNegativeTimestamp(nowMillis, "脚本步骤更新时间")
        val event = try {
            StrictAndroidJsonObject.requireValid(payload, maximumChars = MAX_RECORD_BYTES, maximumDepth = 64)
            JSONObject(payload)
        } catch (error: Exception) {
            throw IOException("脚本进度事件格式无效", error)
        }
        val type = event.opt("type") as? String ?: throw IOException("脚本进度事件缺少类型")
        val current = load() ?: throw IOException("任务记录不存在，无法安全持久化步骤进度")
        if (current.id != id || current.status != STATUS_RUNNING) {
            throw IOException("过期或已结束任务拒绝记录脚本步骤")
        }
        if (type == "breakpoint" || type == "variables") {
            // Transient UI events do not carry evidence of an executed action.
            return@synchronized type
        }
        if (type != "step" && type != "step_result") {
            throw IOException("脚本进度事件类型无效")
        }
        fun positiveInt(key: String): Int {
            val value = event.opt(key)
            return when (value) {
                is Int -> value.takeIf { it > 0 }
                is Long -> value.takeIf { it in 1L..Int.MAX_VALUE.toLong() }?.toInt()
                else -> null
            } ?: throw IOException("脚本步骤序号无效")
        }
        val index = positiveInt("index")
        val total = positiveInt("total")
        if (index > total) throw IOException("脚本步骤序号超出总步数")
        val action = event.opt("action") as? String
            ?: throw IOException("脚本动作标识无效")
        if (!action.matches(Regex("[a-z][a-z0-9_]{0,63}")) || expectedReplayPolicy(action) == null) {
            throw IOException("脚本动作标识无效或不受支持")
        }
        val previous = current.progress?.let {
            try {
                StrictAndroidJsonObject.requireValid(it, maximumChars = MAX_PROGRESS_CHARS)
                JSONObject(it)
            } catch (error: Exception) {
                throw IOException("上一持久化步骤边界损坏，拒绝覆盖未知动作", error)
            }
        }
        val completedCount = if (previous == null) 0 else {
            val count = previous.opt("completed_count")
            val exact = when (count) {
                is Int -> count
                is Long -> count.takeIf { it in 0L..100_000L }?.toInt()
                else -> null
            } ?: throw IOException("上一持久化步骤缺少准确完成计数")
            if (exact !in 0..100_000 || previous.exactPositiveInt("total") != total) {
                throw IOException("脚本总步数或完成计数与上一边界不一致")
            }
            exact
        }
        val normalized = JSONObject()
            .put("type", type)
            .put("index", index)
            .put("total", total)
            .put("action", action)
            .put("completed_count", completedCount)
        if (type == "step_result") {
            if (
                previous == null || previous.opt("type") != "step" ||
                previous.exactPositiveInt("index") != index ||
                previous.exactPositiveInt("total") != total || previous.opt("action") != action
            ) {
                throw IOException("脚本步骤结果与已记录的开始边界不匹配")
            }
            val status = event.opt("status") as? String
            val policy = event.opt("replay_policy") as? String
            if (
                status !in setOf("completed", "failed") ||
                policy != expectedReplayPolicy(action)
            ) {
                throw IOException("脚本步骤结果或动作重放策略不匹配")
            }
            if (status == "completed" && completedCount >= 100_000) {
                throw IOException("脚本完成计数超过执行上限")
            }
            normalized.put("status", status).put("replay_policy", policy)
                .put("completed_count", completedCount + if (status == "completed") 1 else 0)
        } else if (previous != null &&
            (previous.opt("type") != "step_result" || previous.opt("status") != "completed")
        ) {
            throw IOException("上一动作尚未确认完成，拒绝覆盖未知或失败边界")
        }
        updateProgress(id, normalized.toString(), nowMillis)
        return@synchronized type
    }

    /** Successful runtime claims must agree with the durable step boundary, including loops. */
    internal fun finishRuntimeCompleted(
        id: String, steps: Int, executed: Int, message: String,
        nowMillis: Long = System.currentTimeMillis(),
    ): Unit = synchronized(processJournalLock) {
        requireNonNegativeTimestamp(nowMillis, "任务完成时间")
        val current = load() ?: throw IOException("任务记录不存在，无法核对终态")
        if (current.id != id || current.status != STATUS_RUNNING) {
            throw RuntimeCompletionMismatchException("任务身份或运行状态已变化")
        }
        if (executed == 0) {
            if (steps != 0 || current.progress != null) {
                throw RuntimeCompletionMismatchException("空脚本终态与持久化进度不一致")
            }
        } else {
            val boundary = try {
                val progress = current.progress ?: error("缺少持久化步骤边界")
                StrictAndroidJsonObject.requireValid(progress, maximumChars = MAX_PROGRESS_CHARS)
                JSONObject(progress)
            } catch (error: Exception) {
                throw RuntimeCompletionMismatchException("脚本终态缺少有效的持久化步骤边界", error)
            }
            if (
                boundary.opt("type") != "step_result" || boundary.opt("status") != "completed" ||
                    boundary.exactPositiveInt("total") != steps ||
                    boundary.exactPositiveInt("completed_count") != executed
            ) throw RuntimeCompletionMismatchException("脚本完成终态与持久化完成计数不一致")
        }
        finish(id, STATUS_SUCCEEDED, message, nowMillis)
    }

    /**
     * Runtime failure after a possibly dispatched effect must remain explicitly
     * reviewable. This is not a retry or a claim that a device action occurred.
     */
    internal fun finishRuntimeFailure(
        id: String, error: Throwable, nowMillis: Long = System.currentTimeMillis(),
    ): Unit = synchronized(processJournalLock) {
        requireNonNegativeTimestamp(nowMillis, "任务失败时间")
        val current = load() ?: throw IOException("任务记录不存在，无法保存运行失败状态")
        if (current.id != id || current.status != STATUS_RUNNING) {
            throw IOException("任务身份或运行状态已变化，拒绝覆盖")
        }
        if (error is RuntimeCompletionMismatchException || hasUnknownEffectBoundary(current.progress)) {
            val explanation = "脚本运行失败或终态无法核实；请先人工确认中断记录，未自动重放。"
            write(current.copy(
                status = STATUS_INTERRUPTED,
                updatedAtMillis = maxOf(nowMillis, current.updatedAtMillis),
                message = explanation,
            ))
        } else {
            finish(id, STATUS_FAILED, formatFailure(error), nowMillis)
        }
    }

    /**
     * A cooperative stop is distinct from proof that no device effect occurred.
     * The terminal completed count must match the durable, possibly open boundary.
     */
    internal fun finishRuntimeCancelled(
        id: String, executed: Int, partial: Boolean, message: String,
        nowMillis: Long = System.currentTimeMillis(),
    ): Boolean = synchronized(processJournalLock) {
        requireNonNegativeTimestamp(nowMillis, "任务取消时间")
        val current = load() ?: throw IOException("任务记录不存在，无法核对取消终态")
        if (current.id != id || current.status != STATUS_RUNNING) {
            throw RuntimeCompletionMismatchException("任务身份或运行状态已变化")
        }
        val count = if (current.progress == null) 0 else {
            val boundary = try {
                StrictAndroidJsonObject.requireValid(current.progress, maximumChars = MAX_PROGRESS_CHARS)
                JSONObject(current.progress)
            } catch (error: Exception) {
                throw RuntimeCompletionMismatchException("取消终态缺少有效步骤边界", error)
            }
            val value = boundary.opt("completed_count")
            val exact = when (value) {
                is Int -> value
                is Long -> value.takeIf { it in 0L..100_000L }?.toInt()
                else -> null
            } ?: throw RuntimeCompletionMismatchException("取消终态缺少持久化完成计数")
            val index = boundary.exactPositiveInt("index")
            val total = boundary.exactPositiveInt("total")
            val type = boundary.opt("type")
            if (exact !in 0..100_000 || index == null || total == null || index > total ||
                (type != "step" && !(type == "step_result" && boundary.opt("status") == "completed")) ||
                (type == "step_result" && exact == 0)
            ) throw RuntimeCompletionMismatchException("取消终态与持久化步骤边界矛盾")
            exact
        }
        if (count != executed) {
            throw RuntimeCompletionMismatchException("取消终态与持久化完成计数不一致")
        }
        val needsReview = partial || hasUnknownEffectBoundary(current.progress)
        if (needsReview) {
            write(current.copy(
                status = STATUS_INTERRUPTED,
                updatedAtMillis = maxOf(nowMillis, current.updatedAtMillis),
                message = boundedDisplayText(message, MAX_MESSAGE_CHARS),
            ))
        } else {
            finish(id, STATUS_CANCELLED, message, nowMillis)
        }
        needsReview
    }

    private fun hasUnknownEffectBoundary(progress: String?): Boolean {
        if (progress == null) return false
        val event = try {
            StrictAndroidJsonObject.requireValid(progress, maximumChars = MAX_PROGRESS_CHARS)
            JSONObject(progress)
        } catch (_: Exception) {
            return true
        }
        val action = event.opt("action") as? String ?: return true
        val index = event.exactPositiveInt("index") ?: return true
        val total = event.exactPositiveInt("total") ?: return true
        if (index > total || !action.matches(Regex("[a-z][a-z0-9_]{0,63}"))) return true
        val type = event.opt("type")
        val expectedPolicy = expectedReplayPolicy(action) ?: return true
        if (type == "step") {
            // A started effect has no confirmed outcome, even if it later fails.
            return expectedPolicy != "safe"
        }
        if (type != "step_result") return true
        val policy = event.opt("replay_policy") as? String
        if (policy != expectedPolicy) return true
        if (event.opt("status") == "completed") {
            // A legacy or externally modified journal must not turn a mismatched
            // action/policy pair into a trusted recovery boundary.
            return event.exactPositiveInt("completed_count") == null
        }
        if (event.opt("status") == "failed") return expectedPolicy != "safe"
        return true
    }

    fun finish(
        id: String,
        status: String,
        message: String,
        nowMillis: Long = System.currentTimeMillis(),
    ): Unit = synchronized(processJournalLock) {
        requireNonNegativeTimestamp(nowMillis, "任务结束时间")
        require(status in setOf(STATUS_SUCCEEDED, STATUS_FAILED, STATUS_CANCELLED)) {
            "无效的任务结束状态"
        }
        val current = load()
            ?: throw IOException("任务记录不存在，无法安全持久化结束状态")
        if (current.id != id) {
            throw IOException("任务记录 ID 已变化，拒绝结束过期任务")
        }
        if (current.status != STATUS_RUNNING) {
            throw IOException("任务已不处于运行状态，拒绝覆盖结束状态")
        }
        write(current.copy(
            status = status,
            updatedAtMillis = maxOf(nowMillis, current.updatedAtMillis),
            message = boundedDisplayText(message, MAX_MESSAGE_CHARS),
        ))
    }

    /**
     * Mark an interrupted task as reviewed only when the host has surfaced its
     * recovery details to the user. This preserves the record until that point.
     */
    fun acknowledgeInterrupted(id: String, nowMillis: Long = System.currentTimeMillis()): Unit = synchronized(processJournalLock) {
        requireNonNegativeTimestamp(nowMillis, "中断任务确认时间")
        val current = load()
            ?: throw IOException("中断任务记录不存在，无法确认")
        if (current.id != id) throw IOException("任务记录 ID 已变化，拒绝确认过期任务")
        if (current.status != STATUS_INTERRUPTED) {
            throw IOException("任务并非待确认的中断状态")
        }
        write(current.copy(
            status = STATUS_ACKNOWLEDGED,
            updatedAtMillis = maxOf(nowMillis, current.updatedAtMillis),
            message = "用户已查看上次中断任务记录；任务未自动重放。",
        ))
    }

    /** Retry marking the reviewed running record and acknowledge it under one transaction. */
    internal fun acknowledgeReviewedRecord(id: String, nowMillis: Long = System.currentTimeMillis()): Unit =
        synchronized(processJournalLock) {
            requireNonNegativeTimestamp(nowMillis, "中断任务复核时间")
            val current = load() ?: throw IOException("中断任务记录不存在，无法确认")
            if (current.id != id) throw IOException("任务记录 ID 已变化，拒绝确认过期任务")
            if (current.status == STATUS_RUNNING) {
                recoverInterrupted(nowMillis)
            }
            acknowledgeInterrupted(id, nowMillis)
        }

    /** Persist an external foreground-service deadline as an interruption, never a success. */
    internal fun interruptForExternalStop(
        id: String,
        message: String,
        nowMillis: Long = System.currentTimeMillis(),
    ): AndroidTaskRecord = synchronized(processJournalLock) {
        require(nowMillis >= 0L) { "任务中断时间无效" }
        val current = load() ?: throw IOException("任务记录不存在，无法保存外部中断状态")
        if (current.id != id) throw IOException("任务记录 ID 已变化，拒绝中断过期任务")
        if (current.status != STATUS_RUNNING) {
            throw IOException("任务已不处于运行状态，拒绝覆盖终态")
        }
        val interrupted = current.copy(
            status = STATUS_INTERRUPTED,
            updatedAtMillis = maxOf(nowMillis, current.updatedAtMillis),
            message = boundedDisplayText(message, MAX_MESSAGE_CHARS),
        )
        write(interrupted)
        interrupted
    }

    fun recoverInterrupted(nowMillis: Long = System.currentTimeMillis()): AndroidTaskRecord? = synchronized(processJournalLock) {
        requireNonNegativeTimestamp(nowMillis, "任务恢复时间")
        val current = load() ?: return@synchronized null
        if (current.status != STATUS_RUNNING) return@synchronized null
        val interrupted = current.copy(
            status = STATUS_INTERRUPTED,
            updatedAtMillis = maxOf(nowMillis, current.updatedAtMillis),
            message = interruptionMessage(current),
        )
        write(interrupted)
        return@synchronized interrupted
    }

    fun load(): AndroidTaskRecord? = synchronized(processJournalLock) {
        val target = recordFile()
        val backup = directRecordFile(".active-task.backup")
        requireRegularRecordOrMissing(target)
        requireRegularRecordOrMissing(backup)
        if (target.isFile) {
            val activeRecord = try {
                readRecord(target)
            } catch (activeError: IOException) {
                // A downgrade must not quarantine a newer record and restore older state.
                if (activeError is TaskJournalSchemaException || !backup.isFile) throw activeError
                val backupRecord = try {
                    readRecord(backup)
                } catch (backupError: IOException) {
                    activeError.addSuppressed(backupError)
                    throw activeError
                }
                return@synchronized restoreBackup(target, backup, backupRecord, activeError)
            }
            // Do not allow a later write to erase an incompatible historical backup.
            // Ordinary damage to a stale backup does not invalidate a readable active record.
            if (backup.isFile) {
                try {
                    readRecord(backup)
                } catch (schemaError: TaskJournalSchemaException) {
                    throw schemaError
                } catch (_: IOException) {
                    // Active record remains authoritative for ordinary backup damage.
                }
            }
            return@synchronized activeRecord
        }
        if (!backup.isFile) return@synchronized null
        return@synchronized restoreBackup(target, backup, readRecord(backup), null)
    }

    private fun restoreBackup(
        target: File,
        backup: File,
        backupRecord: AndroidTaskRecord,
        activeError: IOException?,
    ): AndroidTaskRecord {
        val terminalBackup = backupRecord.status != STATUS_RUNNING && backupRecord.status != STATUS_INTERRUPTED
        // A terminal historical backup cannot prove that the missing/corrupt newer
        // active task was never started or had no side effects. Require review.
        val restored = if (terminalBackup) backupRecord.copy(
            // This is a new uncertainty record, not the previously reviewed task.
            // Reusing the historical ID would let an old confirmation consume it.
            id = UUID.randomUUID().toString(),
            scriptName = null,
            status = STATUS_INTERRUPTED,
            updatedAtMillis = maxOf(System.currentTimeMillis(), backupRecord.updatedAtMillis),
            progress = null,
            message = UNKNOWN_RECOVERY_MESSAGE,
            projectAssetsSha256 = null,
            scriptIdentityKnown = false,
        ) else backupRecord
        val quarantine = if (activeError != null) directRecordFile(".active-task.corrupt") else null
        // Persist the uncertain state before moving evidence. Never expose the
        // historical success as the current outcome, even if recovery is interrupted.
        // Stage a separate copy for all recovery paths so even a failed directory
        // sync or read-back cannot consume the last readable backup.
        val temporary = File.createTempFile(".mobibot-task-restore-", ".tmp", directory)
        try {
            FileOutputStream(temporary).use { output ->
                output.write(encodeRecord(restored))
                output.fd.sync()
            }
            if (quarantine != null) {
                if (quarantine.exists()) {
                    throw IOException("已存在历史损坏记录，保留原证据并拒绝覆盖", activeError)
                }
                if (!target.renameTo(quarantine)) {
                    throw IOException("无法隔离损坏的任务记录", activeError)
                }
            }
            if (!temporary.renameTo(target)) {
                quarantine?.renameTo(target)
                throw IOException("无法恢复有效的任务记录备份", activeError)
            }
            syncDirectory(directory)
            val committed = try {
                readRecord(target)
            } catch (error: IOException) {
                throw IOException("任务记录恢复后无法重新读取；旧记录备份已保留", error)
            }
            if (committed != restored) {
                throw IOException("任务记录恢复后内容与预期不一致；旧记录备份已保留")
            }
            // A terminal historical backup is evidence of an earlier task and
            // remains until the new uncertainty record is explicitly reviewed.
            if (!terminalBackup) backup.delete()
            return committed
        } finally {
            temporary.delete()
        }
    }

    private fun readRecord(source: File): AndroidTaskRecord {
        if (source.length() <= 0L || source.length() > MAX_RECORD_BYTES) {
            throw IOException("任务记录为空或超过大小限制")
        }
        val bytes = FileInputStream(source).use { input ->
            val output = ByteArrayOutputStream()
            val buffer = ByteArray(8192)
            while (true) {
                val count = input.read(buffer)
                if (count < 0) break
                if (count == 0) {
                    val single = input.read()
                    if (single < 0) break
                    if (output.size() == MAX_RECORD_BYTES) {
                        throw IOException("任务记录超过大小限制")
                    }
                    output.write(single)
                    continue
                }
                if (count > MAX_RECORD_BYTES - output.size()) {
                    throw IOException("任务记录超过大小限制")
                }
                output.write(buffer, 0, count)
            }
            if (output.size() == 0) throw IOException("任务记录为空")
            output.toByteArray()
        }
        val text = try {
            Charsets.UTF_8.newDecoder()
                .onMalformedInput(CodingErrorAction.REPORT)
                .onUnmappableCharacter(CodingErrorAction.REPORT)
                .decode(ByteBuffer.wrap(bytes))
                .toString()
        } catch (error: CharacterCodingException) {
            throw IOException("任务记录不是有效的 UTF-8 文本", error)
        }
        val json = try {
            StrictAndroidJsonObject.requireValid(text, maximumChars = MAX_RECORD_BYTES)
            JSONObject(text)
        } catch (error: Exception) {
            throw IOException("任务记录格式无效", error)
        }
        val schemaVersion = try {
            if (json.has("schemaVersion")) json.integerField("schemaVersion") else 0L
        } catch (error: Exception) {
            throw TaskJournalSchemaException("任务记录版本字段无效", error)
        }
        if (schemaVersion !in 0L..CURRENT_SCHEMA_VERSION.toLong()) {
            throw TaskJournalSchemaException("任务记录版本不受支持：$schemaVersion")
        }
        val record = try {
            AndroidTaskRecord(
                id = json.stringField("id"),
                scriptName = json.optionalStringField("scriptName"),
                scriptSha256 = json.stringField("scriptSha256"),
                status = json.stringField("status"),
                startedAtMillis = json.integerField("startedAtMillis"),
                updatedAtMillis = json.integerField("updatedAtMillis"),
                progress = json.optionalStringField("progress"),
                message = json.optionalStringField("message"),
                projectAssetsSha256 = if (json.has("projectAssetsSha256") && !json.isNull("projectAssetsSha256")) {
                    json.stringField("projectAssetsSha256")
                } else null,
                // Old records written from terminal backups retained historical script hashes.
                scriptIdentityKnown = if (json.has("scriptIdentityKnown")) {
                    json.opt("scriptIdentityKnown") as? Boolean
                        ?: throw IOException("任务脚本身份状态无效")
                } else json.optionalStringField("message") != UNKNOWN_RECOVERY_MESSAGE,
            )
        } catch (error: Exception) {
            throw IOException("任务记录字段缺失或类型无效", error)
        }
        try {
            validate(record)
        } catch (error: IllegalArgumentException) {
            throw IOException("任务记录字段校验失败", error)
        }
        return record
    }

    private fun JSONObject.stringField(key: String): String =
        opt(key) as? String ?: throw IOException("任务记录字段必须为字符串：$key")

    private fun JSONObject.optionalStringField(key: String): String? =
        if (!has(key) || isNull(key)) null else stringField(key).takeIf { it.isNotBlank() }

    private fun JSONObject.integerField(key: String): Long = when (val value = opt(key)) {
        is Int -> value.toLong()
        is Long -> value
        else -> throw IOException("任务记录字段必须为整数：$key")
    }

    private fun encodeRecord(record: AndroidTaskRecord): ByteArray {
        validate(record)
        val json = JSONObject()
            .put("schemaVersion", CURRENT_SCHEMA_VERSION)
            .put("id", record.id)
            .put("scriptName", record.scriptName)
            .put("scriptSha256", record.scriptSha256)
            .put("status", record.status)
            .put("startedAtMillis", record.startedAtMillis)
            .put("updatedAtMillis", record.updatedAtMillis)
            .put("progress", record.progress)
            .put("message", record.message)
            .put("projectAssetsSha256", record.projectAssetsSha256)
            .put("scriptIdentityKnown", record.scriptIdentityKnown)
            .toString()
        return AndroidScriptTransfer.encodeUtf8(json, MAX_RECORD_BYTES)
    }

    private fun write(record: AndroidTaskRecord) {
        val json = encodeRecord(record)
        val target = recordFile()
        val backup = directRecordFile(".active-task.backup")
        requireRegularRecordOrMissing(target)
        requireRegularRecordOrMissing(backup)
        val temporary = File.createTempFile(".mobibot-task-", ".tmp", directory)
        try {
            FileOutputStream(temporary).use { output ->
                output.write(json)
                output.fd.sync()
            }
            if (!target.exists() && backup.exists()) {
                throw IOException("任务记录在写入前发生变化，保留原备份")
            }
            if (target.exists()) {
                if (backup.exists() && !backup.delete()) {
                    throw IOException("无法清理任务记录备份")
                }
                if (!target.renameTo(backup)) {
                    throw IOException("无法备份上一次任务记录")
                }
            }
            if (!temporary.renameTo(target)) {
                val restored = !backup.exists() || backup.renameTo(target)
                throw IOException(if (restored) "写入任务记录失败" else "写入失败，旧记录备份已保留")
            }
            // Persist the parent directory entry where Android supports it;
            // this is distinct from syncing the temporary file contents.
            syncDirectory(directory)
            // Rename success alone is not sufficient evidence that the committed
            // record is readable and identical. Keep the previous record until a
            // strict read-back validates the exact new transaction.
            val committed = try {
                readRecord(target)
            } catch (error: IOException) {
                throw IOException("任务记录提交后无法重新读取；旧记录备份已保留", error)
            }
            val expected = record.copy(
                scriptName = record.scriptName?.takeIf { it.isNotBlank() },
                progress = record.progress?.takeIf { it.isNotBlank() },
                message = record.message?.takeIf { it.isNotBlank() },
            )
            if (committed != expected) {
                throw IOException("任务记录提交后内容与预期不一致；旧记录备份已保留")
            }
            // Only a successful replacement and strict read-back permits cleanup.
            if (backup.exists()) backup.delete()
        } finally {
            temporary.delete()
        }
    }

    private fun JSONObject.exactPositiveInt(key: String): Int? = when (val value = opt(key)) {
        is Int -> value.takeIf { it > 0 }
        is Long -> value.takeIf { it in 1L..Int.MAX_VALUE.toLong() }?.toInt()
        else -> null
    }

    private fun interruptionMessage(record: AndroidTaskRecord): String {
        val event = record.progress?.let { payload ->
            runCatching {
                StrictAndroidJsonObject.requireValid(payload, maximumChars = MAX_PROGRESS_CHARS)
                JSONObject(payload)
            }.getOrNull()
        }
        if (event == null) {
            if (record.progress != null) return "应用进程已中断，步骤记录无法核实，动作结果未知；未自动重放。"
            return "应用进程已中断。为避免重复点击、提交或支付等设备操作，脚本未自动重放。"
        }
        val index = event.exactPositiveInt("index")
        val action = event.opt("action") as? String
        val total = event.exactPositiveInt("total")
        val valid = index != null && action != null && action.matches(Regex("[a-z][a-z0-9_]{0,63}")) &&
            (!event.has("total") || (total != null && index <= total))
        if (!valid) {
            return "应用进程已中断，步骤记录无法核实，动作结果未知；未自动重放。"
        }
        val stepLabel = "第${index}步（${action}）"
        return when (event.opt("type")) {
            "step" ->
                "应用在${stepLabel}开始后中断，动作结果未知；为避免重复点击、提交或支付，未自动重放。"
            "step_result" -> {
                val policy = event.opt("replay_policy") as? String
                if (policy != expectedReplayPolicy(action)) {
                    "应用进程已中断，步骤结果无法核实，动作结果未知；未自动重放。"
                } else when (event.opt("status")) {
                    "completed" ->
                        "最近确认${stepLabel}已完成，重放策略：$policy；后续步骤状态未知，未自动重放。"
                    "failed" ->
                        "${stepLabel}执行失败后应用中断；重放策略：$policy；未自动重放。"
                    else -> "应用进程已中断，步骤结果未知；为避免重复设备操作，未自动重放。"
                }
            }
            else ->
                "应用进程已中断。为避免重复点击、提交或支付等设备操作，脚本未自动重放。"
        }
    }

    private fun requireNonNegativeTimestamp(value: Long, label: String) {
        require(value >= 0L) { "${label}无效" }
    }

    private fun validate(record: AndroidTaskRecord) {
        require(runCatching { UUID.fromString(record.id).toString() == record.id }.getOrDefault(false)) {
            "任务记录 ID 无效"
        }
        require(record.scriptSha256.matches(Regex("^[a-f0-9]{64}$"))) {
            "任务脚本 SHA-256 无效"
        }
        require(record.projectAssetsSha256 == null || record.projectAssetsSha256.matches(Regex("^[a-f0-9]{64}$"))) {
            "任务资源载荷 SHA-256 无效"
        }
        require(record.scriptIdentityKnown || record.projectAssetsSha256 == null) { "未知任务身份不能声明资源摘要" }
        require(record.status in setOf(
            STATUS_RUNNING, STATUS_SUCCEEDED, STATUS_FAILED, STATUS_CANCELLED, STATUS_INTERRUPTED,
            STATUS_ACKNOWLEDGED
        )) { "任务记录状态无效" }
        require(record.startedAtMillis >= 0L && record.updatedAtMillis >= record.startedAtMillis) {
            "任务记录时间无效"
        }
        require((record.scriptName?.length ?: 0) <= 80) { "任务脚本名称超过大小限制" }
        require((record.progress?.length ?: 0) <= MAX_PROGRESS_CHARS) { "任务进度超过大小限制" }
        require((record.message?.length ?: 0) <= MAX_MESSAGE_CHARS) { "任务消息超过大小限制" }
    }

    private fun requireRegularRecordOrMissing(file: File) {
        if (file.exists() && !file.isFile) {
            throw IOException("任务记录路径不是普通文件，保留现有内容：${file.name}")
        }
    }

    private fun recordFile(): File = directRecordFile("active-task.json")

    private fun directRecordFile(fileName: String): File {
        val root = requireExistingManagedDirectory(directory, "任务记录目录")
        val expected = File(root, fileName)
        if (expected.canonicalFile != expected || hasUnreadableManagedEntry(expected)) {
            throw IOException("无效的任务记录路径或别名：$fileName")
        }
        return expected
    }

    private fun sha256(bytes: ByteArray): String =
        MessageDigest.getInstance("SHA-256").digest(bytes).joinToString("") {
            "%02x".format(it)
        }
}
