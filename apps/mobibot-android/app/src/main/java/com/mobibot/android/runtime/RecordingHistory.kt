package com.mobibot.android.runtime

/** 每次录制预览独享历史，不将包含输入内容的脚本写入磁盘。 */
internal class RecordingHistory(
    val name: String,
    initial: String,
    val reportSessionId: String? = null,
    val stopReason: String? = null,
    val retired: Boolean = false,
) {
    private val versions = mutableListOf(initial)
    private var position = 0
    val current: String get() = versions[position]
    val canUndo: Boolean get() = position > 0
    val canRedo: Boolean get() = position < versions.lastIndex

    fun commit(script: String) {
        if (script == current) return
        versions.subList(position + 1, versions.size).clear()
        versions.add(script)
        while (versions.size > 21 ||
            (versions.size > 1 && versions.sumOf { it.length.toLong() } > 2_000_000L)
        ) {
            versions.removeAt(0)
        }
        position = versions.lastIndex
    }

    fun undo() {
        if (canUndo) position--
    }

    fun redo() {
        if (canRedo) position++
    }
}
