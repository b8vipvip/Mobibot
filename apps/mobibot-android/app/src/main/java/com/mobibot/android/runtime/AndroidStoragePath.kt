package com.mobibot.android.runtime

import java.io.File
import java.io.IOException

/**
 * File.exists() follows aliases and returns false for dangling links and
 * inaccessible entries. A managed storage slot is empty only if its parent
 * can be listed and has no entry with that exact name. This also works on
 * Android API 24/25, without requiring java.nio.file.Files at runtime.
 */
internal fun hasUnreadableManagedEntry(expected: File): Boolean =
    !expected.exists() && expected.parentFile?.list()?.contains(expected.name) != false

/** Reject a storage root that resolves through a symlink or a non-canonical path. */
internal fun requireCanonicalManagedDirectory(directory: File, description: String) {
    val absolute = directory.absoluteFile
    if (absolute.canonicalFile != absolute) {
        throw IOException("${description}不能使用符号链接或非规范路径")
    }
}

/** Validate the current directory before each managed storage access. */
internal fun requireExistingManagedDirectory(directory: File, description: String): File {
    requireCanonicalManagedDirectory(directory, description)
    val absolute = directory.absoluteFile
    if (!absolute.isDirectory) {
        throw IOException("${description}不存在或不是目录")
    }
    return absolute
}
