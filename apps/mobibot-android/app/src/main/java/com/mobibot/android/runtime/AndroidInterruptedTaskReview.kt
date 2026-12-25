package com.mobibot.android.runtime

/** A displayed recovery record is not an acknowledgement. Only explicit confirmation consumes it. */
class AndroidInterruptedTaskReview(
    initial: AndroidTaskRecord?,
    private val acknowledge: (String) -> Unit,
) {
    private var pending: AndroidTaskRecord? = initial

    @Synchronized
    fun peek(): AndroidTaskRecord? = pending

    @Synchronized
    fun confirm(id: String): AndroidTaskRecord {
        val record = pending ?: throw IllegalStateException("没有待确认的中断任务")
        check(record.id == id) { "中断任务身份已变化，拒绝确认过期记录" }
        acknowledge(id)
        pending = null
        return record
    }
}
