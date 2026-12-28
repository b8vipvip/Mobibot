package com.mobibot.android.runtime

/** Decides whether Activity teardown may affect the process-scoped Python task owner. */
internal enum class ActivityTaskExitAction {
    PRESERVE_RUNNING_SCRIPT,
    CANCEL_RETAINED_TASK,
    RELEASE_IDLE_OWNER,
}

internal object AndroidActivityTaskExitPolicy {
    fun decide(isChangingConfigurations: Boolean, hasActiveScriptTask: Boolean): ActivityTaskExitAction =
        when {
            hasActiveScriptTask -> ActivityTaskExitAction.PRESERVE_RUNNING_SCRIPT
            isChangingConfigurations -> ActivityTaskExitAction.CANCEL_RETAINED_TASK
            else -> ActivityTaskExitAction.RELEASE_IDLE_OWNER
        }
}
