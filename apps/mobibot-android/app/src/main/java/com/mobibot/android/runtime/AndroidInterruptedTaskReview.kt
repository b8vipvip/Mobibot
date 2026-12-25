package com.mobibot.android.runtime

/** A displayed recovery record is not an acknowledgement. Only explicit confirmation consumes it. */
class AndroidInterruptedTaskReview(
    initial: AndroidTaskRecord?,
    private val acknowledge: (String) -> Unit,
) {
    private var pending: AndroidTaskRecord? = initial

    @Synchronized
    fun peek(): AndroidTaskRecord? = pending

    /** Refresh only from the current durable journal, never from a UI callback. */
    @Synchronized
    fun refresh(read: () -> AndroidTaskRecord?): AndroidTaskRecord? {
        val current = read()
        require(current == null || current.status == AndroidTaskJournal.STATUS_INTERRUPTED) {
            "恢复记录并非待确认的中断状态"
        }
        pending = current
        return pending
    }

    @Synchronized
    fun confirm(id: String): AndroidTaskRecord {
        val record = pending ?: throw IllegalStateException("没有待确认的中断任务")
        check(record.id == id) { "中断任务身份已变化，拒绝确认过期记录" }
        acknowledge(id)
        pending = null
        return record
    }
}

/** Reconcile the current journal even when an earlier terminal write failed in this process. */
internal fun recoverJournalForReview(journal: AndroidTaskJournal): AndroidTaskRecord? {
    return try {
        journal.recoverInterrupted()
            ?: journal.load()?.takeIf { it.status == AndroidTaskJournal.STATUS_INTERRUPTED }
    } catch (error: Exception) {
        // Do not lose a readable running record merely because writing the
        // interrupted marker failed. Confirmation will retry that write.
        val current = journal.load()
        if (current != null && (current.status == AndroidTaskJournal.STATUS_RUNNING ||
            current.status == AndroidTaskJournal.STATUS_INTERRUPTED)
        ) {
            current.copy(
                status = AndroidTaskJournal.STATUS_INTERRUPTED,
                message = "上次任务仍有未完成记录，但无法写入中断标记；未自动重放。",
            )
        } else throw error
    }
}

internal fun acknowledgeCurrentJournalReview(journal: AndroidTaskJournal, id: String) {
    journal.acknowledgeReviewedRecord(id)
}


/** Durable review takes precedence over a retained, merely descriptive terminal outcome. */
internal fun presentRetainedTaskTerminal(
    pending: AndroidTaskRecord?,
    outcome: PythonScriptTaskOutcome?,
    fallback: String? = null,
    onReview: (AndroidTaskRecord) -> Unit,
    onStatus: (String) -> Unit,
) {
    if (pending != null) {
        require(pending.status == AndroidTaskJournal.STATUS_INTERRUPTED) { "恢复记录并非待确认的中断状态" }
        onReview(pending)
    } else if (outcome != null) {
        onStatus(outcome.displayMessage(previous = true))
    } else if (fallback != null) {
        onStatus(fallback)
    }
}
