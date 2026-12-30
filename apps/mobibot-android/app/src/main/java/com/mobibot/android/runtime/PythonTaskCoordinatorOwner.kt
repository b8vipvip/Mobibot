package com.mobibot.android.runtime

import android.content.Context

/**
 * A single coordinator belongs to the app process, not to an Activity instance.
 * The foreground service and every recreated Activity must resolve this same owner.
 */
internal object PythonTaskCoordinatorOwner {
    private val registry = ProcessOwnerRegistry<PythonTaskCoordinator>()

    fun acquire(context: Context, retained: PythonTaskCoordinator? = null): PythonTaskCoordinator =
        registry.acquire { retained ?: PythonTaskCoordinator(context.applicationContext) }

    fun release(coordinator: PythonTaskCoordinator): Boolean = registry.release(coordinator)

    /** Shutdown and remove the coordinator as one atomic owner-registry transition. */
    fun releaseAndShutdown(coordinator: PythonTaskCoordinator): Boolean =
        registry.release(coordinator) { coordinator.shutdown() }

    fun hasActiveScriptTask(): Boolean = registry.peek()?.hasActiveScriptTask() == true
}
