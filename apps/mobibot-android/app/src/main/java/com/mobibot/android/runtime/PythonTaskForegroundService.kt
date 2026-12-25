package com.mobibot.android.runtime

import android.app.Notification
import android.app.NotificationChannel
import android.app.NotificationManager
import android.app.Service
import android.content.Context
import android.content.Intent
import android.content.pm.ServiceInfo
import android.os.Build
import android.os.IBinder

/**
 * Python 脚本执行期间展示持续通知，避免用户切到其他应用后误以为任务已停止。
 *
 * 实际脚本仍由 PythonTaskCoordinator 执行；本服务只负责 Android 前台运行标记和通知。
 */
class PythonTaskForegroundService : Service() {
    override fun onCreate() {
        super.onCreate()
        ensureNotificationChannel(this)
    }

    override fun onStartCommand(intent: Intent?, flags: Int, startId: Int): Int {
        if (intent?.action == ACTION_STOP) {
            stopForeground(STOP_FOREGROUND_REMOVE)
            stopSelf(startId)
            return START_NOT_STICKY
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
        return START_NOT_STICKY
    }

    override fun onBind(intent: Intent?): IBinder? = null

    companion object {
        private const val CHANNEL_ID = "mobibot_python_tasks"
        private const val NOTIFICATION_ID = 7302
        private const val ACTION_START = "com.mobibot.android.action.START_PYTHON_TASK"
        private const val ACTION_STOP = "com.mobibot.android.action.STOP_PYTHON_TASK"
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
            ensureNotificationChannel(context)
            val manager = context.getSystemService(NotificationManager::class.java)
            manager.notify(NOTIFICATION_ID, buildNotification(context, AndroidScriptNotificationText.summarize(event)))
        }

        fun stop(context: Context) {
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

        private fun buildNotification(context: Context, status: String): Notification {
            val builder = if (Build.VERSION.SDK_INT >= 26) {
                Notification.Builder(context, CHANNEL_ID)
            } else {
                @Suppress("DEPRECATION")
                Notification.Builder(context)
            }
            return builder
                .setContentTitle("Mobibot 脚本任务运行中")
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
