package com.mobibot.android.runtime

import org.junit.Assert.assertEquals
import org.junit.Test

class AndroidForegroundTaskRestartPolicyTest {
    @Test fun activeInProcessTaskKeepsForegroundOwnership() {
        assertEquals(AndroidForegroundTaskRestartPolicy.Disposition.KEEP_ACTIVE_TASK,
            AndroidForegroundTaskRestartPolicy.decide(true, false))
    }

    @Test fun interruptedRecordRequiresReviewAndNeverMeansResume() {
        assertEquals(AndroidForegroundTaskRestartPolicy.Disposition.REQUIRE_MANUAL_REVIEW,
            AndroidForegroundTaskRestartPolicy.decide(false, true))
    }

    @Test fun emptyServiceStopsInsteadOfShowingFalseRunningState() {
        assertEquals(AndroidForegroundTaskRestartPolicy.Disposition.STOP_IDLE_SERVICE,
            AndroidForegroundTaskRestartPolicy.decide(false, false))
    }

    @Test fun activeTaskTakesPrecedenceOverStaleReviewSnapshot() {
        assertEquals(AndroidForegroundTaskRestartPolicy.Disposition.KEEP_ACTIVE_TASK,
            AndroidForegroundTaskRestartPolicy.decide(true, true))
    }
    @Test fun normalTaskServiceStartRemainsStickyForInterruptionReview() {
        assertEquals(true, AndroidForegroundTaskRestartPolicy.shouldRestartAfterSystemKill(
            isExplicitStopRequest = false,
            hasActiveInProcessTask = true,
        ))
    }

    @Test fun explicitStopIsNotStickyWhenNoTaskIsActive() {
        assertEquals(false, AndroidForegroundTaskRestartPolicy.shouldRestartAfterSystemKill(
            isExplicitStopRequest = true,
            hasActiveInProcessTask = false,
        ))
    }

    @Test fun staleStopCannotDisableRestartWhileTaskIsStillActive() {
        assertEquals(true, AndroidForegroundTaskRestartPolicy.shouldRestartAfterSystemKill(
            isExplicitStopRequest = true,
            hasActiveInProcessTask = true,
        ))
    }

}
