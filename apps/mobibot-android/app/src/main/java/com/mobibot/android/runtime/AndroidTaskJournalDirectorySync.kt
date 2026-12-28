package com.mobibot.android.runtime

import android.annotation.TargetApi
import android.os.Build
import java.io.File
import java.io.IOException
import java.nio.channels.FileChannel
import java.nio.file.StandardOpenOption

/** Persist the directory entry after an atomic task-journal replacement where supported. */
internal object AndroidTaskJournalDirectorySync {
    fun sync(
        directory: File,
        sdkInt: Int = Build.VERSION.SDK_INT,
        syncEntry: (File) -> Unit = ::syncWithFileChannel,
    ) {
        if (sdkInt < Build.VERSION_CODES.O) return
        try {
            syncEntry(directory)
        } catch (error: Exception) {
            throw IOException("无法同步任务记录目录；旧备份仍保留", error)
        }
    }

    @TargetApi(Build.VERSION_CODES.O)
    private fun syncWithFileChannel(directory: File) {
        FileChannel.open(directory.toPath(), StandardOpenOption.READ).use { channel ->
            channel.force(true)
        }
    }
}
