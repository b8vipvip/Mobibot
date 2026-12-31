package com.mobibot.android.runtime

import android.app.Notification
import android.app.NotificationChannel
import android.app.NotificationManager
import android.app.PendingIntent
import android.app.Service
import android.content.Context
import android.content.Intent
import com.mobibot.android.MainActivity
import android.content.pm.ServiceInfo
import android.os.Build
import android.os.IBinder
import android.os.SystemClock

/**
 * Python 脚本执行期间展示持续通知，避免用户切到其他应用后误以为任务已停止。
 *
 * 实际脚本仍由 PythonTaskCoordinator 执行；本服务只负责 Android 前台运行标记和通知。
 */
class PythonTaskForegroundService : Service() {
    private var taskCoordinator: PythonTaskCoordinator? = null
    private var timeoutInterruptionPersisted = false

    override fun onCreate() {
        super.onCreate()
        // Resolve the same process-scoped coordinator used by the Activity. The
        // service keeps the runtime owner reachable while the UI is absent.
        taskCoordinator = PythonTaskCoordinatorOwner.acquire(applicationContext)
        ensureNotificationChannel(this)
    }

    override fun onStartCommand(intent: Intent?, flags: Int, startId: Int): Int {
        if (intent?.action == ACTION_STOP) {
            if (taskCoordinator?.hasActiveScriptTask() == true) {
                android.util.Log.w("Mobibot", "脚本仍在执行，忽略前台服务停止指令")
                return if (AndroidForegroundTaskRestartPolicy.shouldRestartAfterSystemKill(
                    isExplicitStopRequest = true,
                    hasActiveInProcessTask = true,
                )) START_STICKY else START_NOT_STICKY
            }
            progressGate.deactivate(this)
            stopForeground(STOP_FOREGROUND_REMOVE)
            stopSelf(startId)
            return START_NOT_STICKY
        }
        // A null intent means Android recreated the service. Never interpret it
        // as permission to replay a script: only an in-process task may remain active.
        if (intent == null) {
            val disposition = AndroidForegroundTaskRestartPolicy.decide(
                hasActiveInProcessTask = taskCoordinator?.hasActiveScriptTask() == true,
                hasInterruptedTaskForReview = taskCoordinator?.peekRecoveredTask() != null,
            )
            when (disposition) {
                AndroidForegroundTaskRestartPolicy.Disposition.KEEP_ACTIVE_TASK -> Unit
                AndroidForegroundTaskRestartPolicy.Disposition.REQUIRE_MANUAL_REVIEW -> {
                    getSystemService(NotificationManager::class.java).notify(
                        NOTIFICATION_ID,
                        buildNotification(
                            this,
                            "检测到上次脚本任务中断。请打开 Mobibot 人工复核；不会自动重新执行。",
                            "Mobibot 任务需要人工复核",
                        ),
                    )
                    stopSelf(startId)
                    return START_NOT_STICKY
                }
                AndroidForegroundTaskRestartPolicy.Disposition.STOP_IDLE_SERVICE -> {
                    stopSelf(startId)
                    return START_NOT_STICKY
                }
            }
        }
        // The notification deliberately never exposes script names, variables
        // or raw progress/error payloads, including on the lock screen.
        val notification = buildNotification(this, AndroidScriptNotificationText.DEFAULT_STATUS)
        if (Build.VERSION.SDK_INT >= 29) {
            startForeground(
                NOTIFICATION_ID,
                notification,
                ServiceInfo.FOREGROUND_SERVICE_TYPE_DATA_SYNC,
            )
        } else {
            startForeground(NOTIFICATION_ID, notification)
        }
        progressGate.activate(this)
        // A system-killed process must be recreated once so the journal can
        // surface an interrupted task for human review. A recreated process
        // never resumes or replays the script; explicit stop remains non-sticky.
        return if (AndroidForegroundTaskRestartPolicy.shouldRestartAfterSystemKill(
            isExplicitStopRequest = false,
            hasActiveInProcessTask = taskCoordinator?.hasActiveScriptTask() == true,
        )) START_STICKY else START_NOT_STICKY
    }

    /** Android 15 enforces a finite lifetime for dataSync foreground services. */
    override fun onTimeout(startId: Int, fgsType: Int) {
        if (AndroidForegroundTaskTimeoutPolicy.shouldStopForTimeout(
                fgsType,
                ServiceInfo.FOREGROUND_SERVICE_TYPE_DATA_SYNC,
            )
        ) {
            android.util.Log.w("Mobibot", "Android 前台服务达到 dataSync 系统时限，停止脚本并保留人工复核记录")
            timeoutInterruptionPersisted = taskCoordinator?.interruptForForegroundServiceTimeout() == true
            progressGate.deactivate(this)
            stopForeground(STOP_FOREGROUND_REMOVE)
            stopSelf(startId)
            return
        }
        super.onTimeout(startId, fgsType)
    }

    override fun onDestroy() {
        val coordinator = taskCoordinator
        if (AndroidForegroundTaskRestartPolicy.shouldInterruptOnDestroy(
                hasActiveInProcessTask = coordinator?.hasActiveScriptTask() == true,
                timeoutInterruptionPersisted = timeoutInterruptionPersisted,
            )
        ) {
            // Android may destroy a service without delivering the explicit
            // timeout callback. Do not leave a script running without the
            // foreground execution contract: cancel it and persist review state.
            coordinator?.interruptForForegroundServiceLoss(
                "Mobibot 前台任务服务在脚本终态前销毁；任务已请求停止，请人工核对设备状态。未自动重放。",
            )
            android.util.Log.w("Mobibot", "前台服务在脚本终态前销毁；已请求中断并保留人工复核记录")
        }
        taskCoordinator = null
        progressGate.deactivate(this)
        super.onDestroy()
    }

    override fun onBind(intent: Intent?): IBinder? = null

    companion object {
        private const val CHANNEL_ID = "mobibot_python_tasks"
        private const val NOTIFICATION_ID = 7302
        private const val ACTION_START = "com.mobibot.android.action.START_PYTHON_TASK"
        private const val ACTION_STOP = "com.mobibot.android.action.STOP_PYTHON_TASK"
        private val progressGate = AndroidNotificationProgressGate<PythonTaskForegroundService>()
        fun start(context: Context) {
            val intent = Intent(context, PythonTaskForegroundService::class.java)
                .setAction(ACTION_START)
            if (Build.VERSION.SDK_INT >= 26) {
                context.startForegroundService(intent)
            } else {
                context.startService(intent)
            }
        }

        fun updateProgress(context: Context, event: String) {
            val status = AndroidScriptNotificationText.summarize(event)
            // Notification refresh is ancillary to the durable task receipt.
            // Never resurrect a standalone running-task notification after stop,
            // and never abort an executing script solely due to a refresh failure.
            runCatching {
                progressGate.publish(status, SystemClock.elapsedRealtime()) { service, summary ->
                    val manager = service.getSystemService(NotificationManager::class.java)
                    manager.notify(NOTIFICATION_ID, buildNotification(service, summary))
                }
            }.onFailure {
                android.util.Log.w("Mobibot", "脚本任务通知刷新失败，保留既有前台通知")
            }
        }

        fun stop(context: Context) {
            // A stale cleanup callback must never tear down the foreground service
            // while the process-scoped coordinator still owns a running script.
            if (PythonTaskCoordinatorOwner.hasActiveScriptTask()) {
                android.util.Log.w("Mobibot", "脚本仍在执行，忽略过早的前台服务停止请求")
                return
            }
            // Prevent a progress callback from notifying between stopService and
            // the actual lifecycle callback. A new start reserves a fresh gate.
            progressGate.clear()
            context.stopService(Intent(context, PythonTaskForegroundService::class.java))
        }

        private fun ensureNotificationChannel(context: Context) {
            if (Build.VERSION.SDK_INT >= 26) {
                val manager = context.getSystemService(NotificationManager::class.java)
                manager.createNotificationChannel(
                    NotificationChannel(
                        CHANNEL_ID,
                        "Mobibot 脚本任务",
                        NotificationManager.IMPORTANCE_LOW,
                    ).apply {
                        description = "显示正在运行的手机自动化脚本状态"
                        setShowBadge(false)
                        lockscreenVisibility = Notification.VISIBILITY_PRIVATE
                    },
                )
            }
        }

        private fun buildNotification(
            context: Context,
            status: String,
            title: String = "Mobibot 脚本任务运行中",
        ): Notification {
            val builder = if (Build.VERSION.SDK_INT >= 26) {
                Notification.Builder(context, CHANNEL_ID)
            } else {
                @Suppress("DEPRECATION")
                Notification.Builder(context)
            }
            // Make the foreground/recovery notification a direct route back to
            // the editor. On launch, MainActivity restores the process/journal
            // state and presents the retained-task review without replaying it.
            val reviewIntent = Intent(context, MainActivity::class.java).apply {
                addFlags(Intent.FLAG_ACTIVITY_CLEAR_TOP or Intent.FLAG_ACTIVITY_SINGLE_TOP)
            }
            val reviewPendingIntent = PendingIntent.getActivity(
                context,
                NOTIFICATION_ID,
                reviewIntent,
                PendingIntent.FLAG_UPDATE_CURRENT or PendingIntent.FLAG_IMMUTABLE,
            )
            return builder
                .setContentIntent(reviewPendingIntent)
                .setContentTitle(title)
                .setContentText(status.take(180))
                .setStyle(Notification.BigTextStyle().bigText(status.take(500)))
                .setSmallIcon(android.R.drawable.ic_media_play)
                .setVisibility(Notification.VISIBILITY_PRIVATE)
                .setOngoing(true)
                .setOnlyAlertOnce(true)
                .build()
        }
    }
}
