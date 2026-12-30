package com.mobibot.android.runtime

/**
 * Decides how a sticky/recreated foreground service may represent task state.
 * A process restart never resumes Python execution. Interrupted work is surfaced
 * for explicit human review; an idle service has no work to own.
 */
internal object AndroidForegroundTaskRestartPolicy {
    enum class Disposition { KEEP_ACTIVE_TASK, REQUIRE_MANUAL_REVIEW, STOP_IDLE_SERVICE }

    /** Keep Android's service restart contract while work may still be in process. */
    fun shouldRestartAfterSystemKill(
        isExplicitStopRequest: Boolean,
        hasActiveInProcessTask: Boolean,
    ): Boolean = !isExplicitStopRequest || hasActiveInProcessTask

    /** A destroyed service must interrupt active work unless timeout handling already persisted it. */
    fun shouldInterruptOnDestroy(
        hasActiveInProcessTask: Boolean,
        timeoutInterruptionPersisted: Boolean,
    ): Boolean = hasActiveInProcessTask && !timeoutInterruptionPersisted

    fun decide(hasActiveInProcessTask: Boolean, hasInterruptedTaskForReview: Boolean): Disposition = when {
        hasActiveInProcessTask -> Disposition.KEEP_ACTIVE_TASK
        hasInterruptedTaskForReview -> Disposition.REQUIRE_MANUAL_REVIEW
        else -> Disposition.STOP_IDLE_SERVICE
    }
}

/** Isolates Android 15 foreground-service timeout routing for deterministic tests. */
internal object AndroidForegroundTaskTimeoutPolicy {
    fun shouldStopForTimeout(fgsType: Int, dataSyncType: Int): Boolean =
        dataSyncType != 0 && (fgsType and dataSyncType) != 0
}
