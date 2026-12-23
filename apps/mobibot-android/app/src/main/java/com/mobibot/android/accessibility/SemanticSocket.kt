package com.mobibot.android.accessibility

import android.net.LocalServerSocket
import android.net.LocalSocket
import android.system.Os
import android.system.OsConstants
import android.system.StructPollfd
import java.io.DataInputStream
import java.io.DataOutputStream
import java.security.SecureRandom
import java.util.Timer
import kotlin.concurrent.schedule
import kotlin.concurrent.thread

internal class SemanticSocket : AutoCloseable {
    private val source = AndroidNativeDeviceBridge.semanticEventSource
    private val id = checkNotNull(source.activeSessionId()) { "请先启动语义录制" }
    private val random = SecureRandom()
    val code = List(16) { random.nextInt(10) }.joinToString("")
    private val server = LocalServerSocket("mobibot.semantic." + code.take(8))
    private val timer = Timer(true)
    private var peer: LocalSocket? = null
    private var closed = false

    fun start(done: () -> Unit) {
        timer.schedule(1000L, 1000L) {
            if (source.activeSessionId() != id) close()
        }
        val expiry = timer.schedule(60000L) { close() }
        thread(isDaemon = true) {
            try {
                val poll = StructPollfd().apply {
                    fd = server.fileDescriptor
                    events = OsConstants.POLLIN.toShort()
                }
                while (Os.poll(arrayOf(poll), 500) == 0) {
                    synchronized(this) { check(!closed) }
                }
                val socket = server.accept()
                socket.use {
                    synchronized(this) {
                        check(!closed)
                        peer = socket
                    }
                    check(socket.peerCredentials.uid == 2000)
                    socket.soTimeout = 10000
                    val input = DataInputStream(socket.inputStream)
                    val output = DataOutputStream(socket.outputStream)
                    check(input.readInt() == code.takeLast(8).toInt())
                    expiry.cancel()
                    output.write(id.toByteArray(Charsets.US_ASCII))
                    while (true) {
                        val cursor = input.readLong()
                        if (cursor == -1L) break
                        val page = source.readBatch("android-local", id, cursor, 64)
                        val bytes = page.toByteArray(Charsets.UTF_8)
                        output.writeInt(bytes.size)
                        output.write(bytes)
                    }
                }
            } catch (_: Exception) {
                // 断连、超时或授权失效均销毁单次连接，不记录事件或配对码。
            } finally {
                close()
                done()
            }
        }
    }

    @Synchronized
    override fun close() {
        if (closed) return
        closed = true
        timer.cancel()
        runCatching { peer?.shutdownInput() }
        runCatching { peer?.shutdownOutput() }
        runCatching { peer?.close() }
        runCatching { server.close() }
    }
}
