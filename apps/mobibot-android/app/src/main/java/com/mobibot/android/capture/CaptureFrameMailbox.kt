package com.mobibot.android.capture

/**
 * Exact frame-request and reader ownership. The service calls these methods
 * under its frameLock; expensive encoding runs outside that lock.
 */
internal class CaptureFrameMailbox {
    class Request internal constructor(val format: Int, val quality: Int)

    private var source: Any? = null
    private var active: Request? = null
    private var received: ByteArray? = null

    fun isCurrentSource(candidate: Any): Boolean = source === candidate

    /** A revoked reader cannot satisfy or keep a pending capture request alive. */
    fun hasSource(): Boolean = source != null

    fun setSource(candidate: Any) {
        if (source !== candidate) {
            source = candidate
            // Rotation/resize invalidates even a received but not consumed
            // frame; keep the current request eligible on the new reader.
            received = null
        }
    }

    fun begin(format: Int, quality: Int): Request {
        require(format == FORMAT_PNG || format == FORMAT_JPEG) { "屏幕帧格式不受支持" }
        require(quality in 30..95) { "屏幕帧质量必须在 30 到 95 之间" }
        check(source != null) { "屏幕采集表面尚未就绪" }
        check(active == null) { "已有屏幕帧请求" }
        received = null
        return Request(format, quality).also { active = it }
    }

    fun claim(candidate: Any): Request? =
        if (isCurrentSource(candidate) && received == null) active else null

    fun complete(candidate: Any, request: Request, bytes: ByteArray): Boolean {
        if (!isCurrentSource(candidate) || active !== request || received != null) return false
        require(bytes.isNotEmpty()) { "屏幕帧编码结果不能为空" }
        // Take ownership so a producer cannot mutate a frame after publication.
        received = bytes.copyOf()
        return true
    }

    fun frame(request: Request): ByteArray? = if (active === request) received else null

    fun end(request: Request) {
        if (active === request) {
            active = null
            received = null
        }
    }

    /** Invalidate only the reader that actually failed; a late callback is harmless. */
    fun revokeSource(candidate: Any): Boolean {
        if (!isCurrentSource(candidate)) return false
        clear()
        return true
    }

    fun clear() {
        source = null
        active = null
        received = null
    }

    private companion object {
        const val FORMAT_PNG = 0
        const val FORMAT_JPEG = 1
    }
}
