package com.mobibot.android.runtime

import org.junit.Assert.assertEquals
import org.junit.Test

class AndroidActivityTaskExitPolicyTest {
    @Test
    fun finishingActivityPreservesRunningScriptOwner() {
        assertEquals(
            ActivityTaskExitAction.PRESERVE_RUNNING_SCRIPT,
            AndroidActivityTaskExitPolicy.decide(isChangingConfigurations = false, hasActiveScriptTask = true),
        )
    }

    @Test
    fun configurationChangePreservesRunningScriptOwner() {
        assertEquals(
            ActivityTaskExitAction.PRESERVE_RUNNING_SCRIPT,
            AndroidActivityTaskExitPolicy.decide(isChangingConfigurations = true, hasActiveScriptTask = true),
        )
    }

    @Test
    fun configurationChangeCancelsOnlyIdleNonScriptOperations() {
        assertEquals(
            ActivityTaskExitAction.CANCEL_RETAINED_TASK,
            AndroidActivityTaskExitPolicy.decide(isChangingConfigurations = true, hasActiveScriptTask = false),
        )
    }

    @Test
    fun finalIdleActivityReleasesCoordinator() {
        assertEquals(
            ActivityTaskExitAction.RELEASE_IDLE_OWNER,
            AndroidActivityTaskExitPolicy.decide(isChangingConfigurations = false, hasActiveScriptTask = false),
        )
    }
}
