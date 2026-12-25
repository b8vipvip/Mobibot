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
    private var termination: AutoCloseable? = null
    private var started = false

    fun start(done: () -> Unit) {
        synchronized(this) {
            check(!started && !closed) { "共享连接已启动或关闭" }
            started = true
        }
        val registration = source.observeTermination(id) { close() }
            ?: run {
                close()
                throw IllegalStateException("录制会话已停止，不能开启共享")
            }
        val registered = synchronized(this) {
            if (closed) false else {
                termination = registration
                true
            }
        }
        if (!registered) {
            registration.close()
            throw IllegalStateException("录制会话已停止，不能开启共享")
        }
        val expiry = try {
            timer.schedule(60000L) { close() }
        } catch (error: IllegalStateException) {
            close()
            throw error
        }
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
                    checkActive()
                    check(socket.peerCredentials.uid == 2000)
                    socket.soTimeout = 10000
                    val input = DataInputStream(socket.inputStream)
                    val output = DataOutputStream(socket.outputStream)
                    check(input.readInt() == code.takeLast(8).toInt())
                    expiry.cancel()
                    checkActive()
                    output.write(id.toByteArray(Charsets.US_ASCII))
                    while (true) {
                        val cursor = input.readLong()
                        if (cursor == -1L) break
                        checkActive()
                        val page = source.readBatch("android-local", id, cursor, 64)
                        val bytes = page.toByteArray(Charsets.UTF_8)
                        checkActive()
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

    private fun checkActive() {
        synchronized(this) { check(!closed) { "共享已关闭" } }
        check(source.activeSessionId() == id) { "录制授权已失效" }
    }

    override fun close() {
        val resources = synchronized(this) {
            if (closed) return
            closed = true
            val retained = peer to termination
            peer = null
            termination = null
            retained
        }
        // Never hold the socket lock while entering the source monitor.
        // Source termination may concurrently call close with its own monitor held.
        timer.cancel()
        runCatching { resources.first?.shutdownInput() }
        runCatching { resources.first?.shutdownOutput() }
        runCatching { resources.first?.close() }
        runCatching { server.close() }
        runCatching { resources.second?.close() }
    }
}
