package com.mobibot.android.runtime

/** 判断切换项目或脚本前是否需要提示用户保存当前项目草稿。 */
object AndroidProjectDraftGuard {
    fun hasUnsavedStandaloneChanges(
        baselineName: String,
        baselineScript: String,
        currentName: String,
        currentScript: String,
        retainedDraft: Boolean,
    ): Boolean = baselineName != currentName ||
        baselineScript != currentScript ||
        (retainedDraft && (currentName.isNotBlank() || currentScript.isNotBlank()))

    fun hasUnsavedChanges(
        activeProject: AndroidProjectBundle?,
        currentName: String,
        currentScript: String,
        assetsDirty: Boolean,
    ): Boolean {
        val active = activeProject ?: return false
        return assetsDirty ||
            currentName != active.scriptName ||
            currentScript != active.scriptContent
    }
}
