package com.mobibot.android.runtime

import java.io.File
import java.security.SecureRandom
import java.util.concurrent.atomic.AtomicInteger

/** Publish the editor stores as one group only after all three initialize. */
internal data class AndroidEditorStores(
    val scripts: AndroidScriptStore,
    val projects: AndroidProjectStore,
    val drafts: AndroidProjectDraftStore,
) {
    companion object {
        fun open(filesDirectory: File): AndroidEditorStores {
            val root = requireExistingManagedDirectory(filesDirectory, "应用私有文件目录")
            return AndroidEditorStores(
                AndroidScriptStore(File(root, "scripts")),
                AndroidProjectStore(File(root, "projects")),
                AndroidProjectDraftStore(File(root, "drafts")),
            )
        }
    }
}

/** Exact editor draft ownership, kept separately from pending external activity results. */
internal object AndroidEditorDraftStateKeys {
    const val STATE_HAS_EDITOR_DRAFT = "has_editor_draft"
    const val STATE_DRAFT_SHA256 = "draft_sha256"
    const val STATE_DRAFT_IS_PROJECT = "draft_is_project"
    const val STATE_DRAFT_IS_DIRTY = "draft_is_dirty"
    const val STATE_DRAFT_NAME_OVERRIDE = "draft_name_override"
    const val STATE_DRAFT_SCRIPT_OVERRIDE = "draft_script_override"
    const val STATE_DRAFT_STORED_PROJECT_NAME = "draft_stored_project_name"
    const val STATE_DRAFT_STORED_PROJECT_SHA = "draft_stored_project_sha"
    const val STATE_DRAFT_STORED_SCRIPT_NAME = "draft_stored_script_name"
    const val STATE_DRAFT_STORED_SCRIPT_SHA = "draft_stored_script_sha"
    const val STATE_ASSET_EDITOR_EPOCH = "asset_editor_epoch"
    const val STATE_ASSET_IMPORT_SCOPE = "asset_import_scope"
    const val STATE_DOCUMENT_SCRIPT_IMPORT_SCOPE = "document_script_import_scope"
    const val STATE_DOCUMENT_PROJECT_IMPORT_SCOPE = "document_project_import_scope"

    /**
     * Carry only a previously claimed draft through the initialization-error screen.
     * No file is read or saved here. In particular, do not renew import permissions or
     * associate a pending system result with an editor that never finished opening.
     */
    fun copyForBlockedStartup(
        readText: (String) -> String?,
        readFlag: (String) -> Boolean,
        writeText: (String, String?) -> Unit,
        writeFlag: (String, Boolean) -> Unit,
    ) {
        if (!readFlag(STATE_HAS_EDITOR_DRAFT)) return
        val digest = readText(STATE_DRAFT_SHA256) ?: return
        if (!digest.matches(Regex("^[0-9a-f]{64}$"))) return
        writeFlag(STATE_HAS_EDITOR_DRAFT, true)
        writeText(STATE_DRAFT_SHA256, digest)
        for (key in listOf(STATE_DRAFT_IS_PROJECT, STATE_DRAFT_IS_DIRTY)) {
            writeFlag(key, readFlag(key))
        }
        for (key in listOf(
            STATE_DRAFT_NAME_OVERRIDE, STATE_DRAFT_SCRIPT_OVERRIDE,
            STATE_DRAFT_STORED_PROJECT_NAME, STATE_DRAFT_STORED_PROJECT_SHA,
            STATE_DRAFT_STORED_SCRIPT_NAME, STATE_DRAFT_STORED_SCRIPT_SHA,
        )) {
            writeText(key, readText(key))
        }
    }
}

/**
 * Allocate Android-compatible request codes that are distinct across Activity recreation.
 * The randomized process start also makes a process restart very unlikely to reuse a
 * request code that was still outstanding when the prior process was reclaimed.
 */
internal object AndroidEditorScreenConsentRequestCodes {
    private const val FIRST_CODE = 10_000
    private const val CODE_COUNT = 65_536 - FIRST_CODE
    private val nextCode = AtomicInteger(FIRST_CODE + SecureRandom().nextInt(CODE_COUNT))

    fun next(): Int = nextCode.getAndUpdate { current ->
        if (current >= 65_535) FIRST_CODE else current + 1
    }
}

/** Screen consent belongs to one exact Activity request, not merely a pending boolean. */
internal class AndroidEditorScreenConsent {
    private var pendingRequestCode: Int? = null

    fun begin(requestCode: Int): Boolean {
        require(requestCode in 0..65_535) { "屏幕采集请求编号超出 Android 范围" }
        if (pendingRequestCode != null) return false
        pendingRequestCode = requestCode
        return true
    }

    /** A stale result must not consume a newer Activity's outstanding request. */
    fun consume(requestCode: Int): Boolean {
        if (pendingRequestCode != requestCode) return false
        pendingRequestCode = null
        return true
    }
}
