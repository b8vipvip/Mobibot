package com.mobibot.android.runtime

/**
 * Decides how a sticky/recreated foreground service may represent task state.
 * A process restart never resumes Python execution. Interrupted work is surfaced
 * for explicit human review; an idle service has no work to own.
 */
internal object AndroidForegroundTaskRestartPolicy {
    enum class Disposition { KEEP_ACTIVE_TASK, REQUIRE_MANUAL_REVIEW, STOP_IDLE_SERVICE }

    fun decide(hasActiveInProcessTask: Boolean, hasInterruptedTaskForReview: Boolean): Disposition = when {
        hasActiveInProcessTask -> Disposition.KEEP_ACTIVE_TASK
        hasInterruptedTaskForReview -> Disposition.REQUIRE_MANUAL_REVIEW
        else -> Disposition.STOP_IDLE_SERVICE
    }
}
