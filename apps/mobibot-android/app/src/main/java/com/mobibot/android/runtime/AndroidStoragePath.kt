package com.mobibot.android.runtime

import java.io.File

/**
 * File.exists() follows aliases and returns false for dangling links and
 * inaccessible entries. A managed storage slot is empty only if its parent
 * can be listed and has no entry with that exact name. This also works on
 * Android API 24/25, without requiring java.nio.file.Files at runtime.
 */
internal fun hasUnreadableManagedEntry(expected: File): Boolean =
    !expected.exists() && expected.parentFile?.list()?.contains(expected.name) != false
