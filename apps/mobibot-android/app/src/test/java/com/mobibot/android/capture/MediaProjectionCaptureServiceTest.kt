package com.mobibot.android.capture

import java.nio.ByteBuffer
import java.util.concurrent.CountDownLatch
import java.util.concurrent.TimeUnit
import java.util.concurrent.atomic.AtomicBoolean
import org.junit.Assert.assertArrayEquals
import org.junit.Assert.assertEquals
import org.junit.Assert.assertNull
import org.junit.Assert.assertSame
import org.junit.Assert.assertTrue
import org.junit.Assert.assertFalse
import org.junit.Assert.assertThrows
import org.junit.Test

class MediaProjectionCaptureServiceTest {
    @Test
    fun calculatesPaddedWidthForValidRgbaRows() {
        assertEquals(
            104,
            capturePaddedBitmapWidth(
                imageWidth = 100,
                imageHeight = 200,
                pixelStride = 4,
                rowStride = 416,
                bufferRemaining = 416 * 200,
            ),
        )
    }

    @Test
    fun acceptsTightlyPackedRgbaRows() {
        assertEquals(
            100,
            capturePaddedBitmapWidth(
                imageWidth = 100,
                imageHeight = 200,
                pixelStride = 4,
                rowStride = 400,
                bufferRemaining = 400 * 200,
            ),
        )
    }

    @Test
    fun rejectsNonRgbaPixelStride() {
        assertNull(capturePaddedBitmapWidth(100, 200, 3, 400, 80_000))
    }

    @Test
    fun rejectsRowStrideNotAlignedToPixelStride() {
        assertNull(capturePaddedBitmapWidth(100, 200, 4, 401, 80_200))
    }

    @Test
    fun rejectsRowsShorterThanImageWidth() {
        assertNull(capturePaddedBitmapWidth(100, 200, 4, 396, 79_200))
    }

    @Test
    fun rejectsTruncatedImagePlaneBuffer() {
        // 199 full strides + 100 actual RGBA pixels in last row.
        assertNull(capturePaddedBitmapWidth(100, 200, 4, 416, 83_183))
        assertEquals(104, capturePaddedBitmapWidth(100, 200, 4, 416, 83_184))
        assertEquals(104, capturePaddedBitmapWidth(100, 200, 4, 416, 83_199))
    }

    @Test
    fun missingLastRowPaddingIsZeroFilledWithoutChangingSourceOrPixelData() {
        val actual = ByteArray(20) { (it + 1).toByte() }
        val source = ByteBuffer.allocate(22)
        source.put(111.toByte()).put(112.toByte()).put(actual)
        source.position(2)
        val pixels = checkNotNull(prepareCaptureBitmapPixels(2, 2, 4, 12, source))
        assertEquals(3, pixels.paddedWidth)
        val prepared = ByteArray(pixels.buffer.remaining())
        pixels.buffer.get(prepared)
        assertArrayEquals(actual + ByteArray(4), prepared)
        assertEquals(2, source.position())
        source.limit(21) // a real last-row pixel byte is now absent
        assertNull(prepareCaptureBitmapPixels(2, 2, 4, 12, source))
    }

    @Test
    fun fullyMappedRowsUseBoundedSliceOfOriginalBuffer() {
        val source = ByteBuffer.allocate(30)
        source.position(2)
        val pixels = checkNotNull(prepareCaptureBitmapPixels(2, 2, 4, 12, source))
        assertEquals(24, pixels.buffer.remaining())
        assertEquals(2, source.position())
        source.put(2, 55.toByte())
        assertEquals(55.toByte(), pixels.buffer.get(0))
    }

    @Test
    fun rejectsInvalidDimensionsAndOverflowingBufferRequirements() {
        assertNull(capturePaddedBitmapWidth(0, 200, 4, 400, 80_000))
        assertNull(capturePaddedBitmapWidth(100, -1, 4, 400, 80_000))
        assertNull(capturePaddedBitmapWidth(1, Int.MAX_VALUE, 4, Int.MAX_VALUE - 3, Int.MAX_VALUE))
    }
    @Test
    fun acceptsSupportedScreenCaptureDimensions() {
        assertEquals(true, isSupportedCaptureDimensions(4_096, 4_096))
        assertEquals(true, isSupportedCaptureDimensions(1080, 2400))
    }

    @Test
    fun rejectsInvalidOrOversizedScreenCaptureDimensionsWithoutOverflow() {
        assertEquals(false, isSupportedCaptureDimensions(0, 100))
        assertEquals(false, isSupportedCaptureDimensions(100, 0))
        assertEquals(false, isSupportedCaptureDimensions(-1, 100))
        assertEquals(false, isSupportedCaptureDimensions(4_097, 4_097))
        assertEquals(false, isSupportedCaptureDimensions(Int.MAX_VALUE, Int.MAX_VALUE))
    }

    @Test
    fun rejectsRowPaddingThatWouldExceedBitmapAllocationLimit() {
        val width = 4_096
        val height = 4_096
        val rowStride = (width + 1) * 4
        assertNull(
            capturePaddedBitmapWidth(
                imageWidth = width,
                imageHeight = height,
                pixelStride = 4,
                rowStride = rowStride,
                bufferRemaining = rowStride * height,
            ),
        )
    }


    @Test
    fun acceptsOnlyFramesMatchingCurrentCaptureSurfaceDimensions() {
        assertEquals(true, isCurrentCaptureFrame(1080, 2400, 1080, 2400))
        assertEquals(true, isCurrentCaptureFrame(2400, 1080, 2400, 1080))
    }

    @Test
    fun rejectsQueuedFramesFromPreviousDisplayOrientation() {
        assertEquals(false, isCurrentCaptureFrame(1080, 2400, 2400, 1080))
        assertEquals(false, isCurrentCaptureFrame(2400, 1080, 1080, 2400))
    }

    @Test
    fun rejectsInvalidFrameOrCaptureDimensions() {
        assertEquals(false, isCurrentCaptureFrame(0, 2400, 1080, 2400))
        assertEquals(false, isCurrentCaptureFrame(1080, -1, 1080, 2400))
        assertEquals(false, isCurrentCaptureFrame(1080, 2400, 0, 2400))
    }


    @Test
    fun previewFramesAreDownscaledTo720PixelsWithoutChangingAspectRatio() {
        assertEquals(324 to 720, previewFrameDimensions(1080, 2400))
        assertEquals(720 to 405, previewFrameDimensions(1920, 1080))
    }

    @Test
    fun previewFramesAlreadyWithinLimitAreNotUpscaled() {
        assertEquals(360 to 600, previewFrameDimensions(360, 600))
        assertEquals(720 to 720, previewFrameDimensions(720, 720))
    }

    @Test
    fun previewFrameDimensionsRejectInvalidSizesAndLimits() {
        assertNull(previewFrameDimensions(0, 1080))
        assertNull(previewFrameDimensions(1920, -1))
        assertNull(previewFrameDimensions(1920, 1080, maxDimension = 0))
    }

    @Test
    fun mailboxRejectsUnsupportedFormatsAndInvalidQualityBeforeAcquiringRequest() {
        val mailbox = CaptureFrameMailbox()
        val reader = Any()
        mailbox.setSource(reader)
        assertThrows(IllegalArgumentException::class.java) { mailbox.begin(2, 72) }
        assertThrows(IllegalArgumentException::class.java) { mailbox.begin(0, 29) }
        assertThrows(IllegalArgumentException::class.java) { mailbox.begin(1, 96) }
        val valid = mailbox.begin(0, 72)
        assertSame(valid, mailbox.claim(reader))
        mailbox.end(valid)
    }

    @Test
    fun mailboxRejectsEmptyEncodedFramesWithoutConsumingTheRequest() {
        val mailbox = CaptureFrameMailbox()
        val reader = Any()
        mailbox.setSource(reader)
        val request = mailbox.begin(1, 72)
        assertThrows(IllegalArgumentException::class.java) {
            mailbox.complete(reader, request, byteArrayOf())
        }
        assertNull(mailbox.frame(request))
        assertTrue(mailbox.complete(reader, request, byteArrayOf(0xff.toByte(), 0xd8.toByte())))
        assertArrayEquals(byteArrayOf(0xff.toByte(), 0xd8.toByte()), checkNotNull(mailbox.frame(request)))
    }

    @Test
    fun mailboxTakesAnImmutableSnapshotOfPublishedFrameBytes() {
        val mailbox = CaptureFrameMailbox()
        val reader = Any()
        mailbox.setSource(reader)
        val request = mailbox.begin(1, 72)
        val encoded = byteArrayOf(0xff.toByte(), 0xd8.toByte(), 1, 0xff.toByte(), 0xd9.toByte())
        assertTrue(mailbox.complete(reader, request, encoded))
        encoded[2] = 99
        assertArrayEquals(
            byteArrayOf(0xff.toByte(), 0xd8.toByte(), 1, 0xff.toByte(), 0xd9.toByte()),
            checkNotNull(mailbox.frame(request)),
        )
        mailbox.end(request)
    }

    @Test
    fun slowOldEncodingCannotSatisfyNewRequestAfterTimeout() {
        val mailbox = CaptureFrameMailbox()
        val reader = Any()
        mailbox.setSource(reader)
        val expired = mailbox.begin(0, 72)
        assertSame(expired, mailbox.claim(reader))
        mailbox.end(expired)
        val next = mailbox.begin(0, 72)
        assertFalse(mailbox.complete(reader, expired, byteArrayOf(1)))
        assertNull(mailbox.frame(next))
        assertSame(next, mailbox.claim(reader))
        assertTrue(mailbox.complete(reader, next, byteArrayOf(2)))
        assertEquals(listOf(2.toByte()), mailbox.frame(next)!!.toList())
        assertFalse(mailbox.complete(reader, next, byteArrayOf(3)))
        mailbox.end(expired)
        assertEquals(listOf(2.toByte()), mailbox.frame(next)!!.toList())
        mailbox.end(next)
    }

    @Test
    fun expiredJpegCannotConsumeNewPngRequest() {
        val mailbox = CaptureFrameMailbox()
        val reader = Any()
        mailbox.setSource(reader)
        val jpeg = mailbox.begin(1, 92)
        val captured = mailbox.claim(reader)!!
        assertEquals(1, captured.format)
        assertEquals(92, captured.quality)
        mailbox.end(jpeg)
        val png = mailbox.begin(0, 72)
        assertFalse(mailbox.complete(reader, captured, byteArrayOf(1)))
        assertSame(png, mailbox.claim(reader))
        assertEquals(0, png.format)
        assertTrue(mailbox.complete(reader, png, byteArrayOf(2)))
    }

    @Test
    fun readerSwitchFencesQueuedOldCallbacksBeforeNewSurfaceIsReady() {
        val mailbox = CaptureFrameMailbox()
        val oldReader = Any()
        val replacementReader = Any()
        mailbox.setSource(oldReader)
        val request = mailbox.begin(0, 72)
        assertSame(request, mailbox.claim(oldReader))

        // refreshDisplayMetrics installs the replacement as the mailbox source
        // before it resizes/rebinds the VirtualDisplay surface.
        mailbox.setSource(replacementReader)
        assertNull(mailbox.claim(oldReader))
        assertFalse(mailbox.complete(oldReader, request, byteArrayOf(1)))
        assertNull(mailbox.frame(request))

        assertSame(request, mailbox.claim(replacementReader))
        assertTrue(mailbox.complete(replacementReader, request, byteArrayOf(2)))
        assertArrayEquals(byteArrayOf(2), mailbox.frame(request))
        mailbox.end(request)
    }

    @Test
    fun replacementReaderRevokesOldResultEvenWhenDimensionsAreEqual() {
        val mailbox = CaptureFrameMailbox()
        val old = Any()
        val replacement = Any()
        mailbox.setSource(old)
        val request = mailbox.begin(0, 72)
        assertTrue(mailbox.complete(old, request, byteArrayOf(1)))
        mailbox.setSource(replacement)
        assertNull(mailbox.frame(request))
        assertNull(mailbox.claim(old))
        assertFalse(mailbox.complete(old, request, byteArrayOf(2)))
        assertSame(request, mailbox.claim(replacement))
        assertTrue(mailbox.complete(replacement, request, byteArrayOf(3)))
        assertEquals(listOf(3.toByte()), mailbox.frame(request)!!.toList())
    }

    @Test
    fun stopRevokesAllOutstandingOwnership() {
        val mailbox = CaptureFrameMailbox()
        val reader = Any()
        mailbox.setSource(reader)
        assertTrue(mailbox.hasSource())
        val request = mailbox.begin(1, 72)
        mailbox.clear()
        assertFalse(mailbox.hasSource())
        assertNull(mailbox.claim(reader))
        assertNull(mailbox.frame(request))
        assertFalse(mailbox.complete(reader, request, byteArrayOf(1)))
        assertThrows(IllegalStateException::class.java) { mailbox.begin(0, 72) }
    }
    @Test
    fun readerFailureRevokesPendingFrameWithoutAffectingReplacement() {
        val mailbox = CaptureFrameMailbox()
        val old = Any()
        val replacement = Any()
        mailbox.setSource(old)
        val pending = mailbox.begin(0, 72)
        mailbox.setSource(replacement)
        assertTrue(mailbox.complete(replacement, pending, byteArrayOf(2)))
        assertFalse(mailbox.revokeSource(old))
        assertEquals(listOf(2.toByte()), mailbox.frame(pending)!!.toList())
        assertTrue(mailbox.revokeSource(replacement))
        assertFalse(mailbox.hasSource())
        assertNull(mailbox.frame(pending))
        assertNull(mailbox.claim(replacement))
        assertFalse(mailbox.complete(replacement, pending, byteArrayOf(3)))
        assertThrows(IllegalStateException::class.java) { mailbox.begin(0, 72) }
        assertFalse(mailbox.revokeSource(replacement))
    }

    @Test
    fun frameTimeoutIsBoundedBeforeDeadlineArithmetic() {
        assertTrue(isSupportedCaptureTimeout(1L))
        assertTrue(isSupportedCaptureTimeout(2_000L))
        assertTrue(isSupportedCaptureTimeout(10_000L))
        assertFalse(isSupportedCaptureTimeout(0L))
        assertFalse(isSupportedCaptureTimeout(-1L))
        assertFalse(isSupportedCaptureTimeout(10_001L))
        assertFalse(isSupportedCaptureTimeout(Long.MAX_VALUE))
    }

    @Test
    fun serviceIsNotPublishedUntilForegroundAndWorkerBootstrapBothSucceed() {
        val owner = CaptureServiceOwner<Any>()
        val service = Any()
        val events = mutableListOf<String>()

        bootstrapCaptureService(
            owner,
            service,
            startForeground = { events += "foreground" },
            startWorker = { events += "worker" },
            rollback = { events += "rollback" },
        )

        assertEquals(listOf("foreground", "worker"), events)
        assertSame(service, owner.get())
    }

    @Test
    fun failedServiceBootstrapNeverPublishesPartiallyInitializedService() {
        val owner = CaptureServiceOwner<Any>()
        val service = Any()
        val events = mutableListOf<String>()
        val foregroundFailure = assertThrows(IllegalStateException::class.java) {
            bootstrapCaptureService(
                owner,
                service,
                startForeground = { throw IllegalStateException("foreground denied") },
                startWorker = { throw AssertionError("worker must not start") },
                rollback = { events += "foreground rollback" },
            )
        }
        assertEquals("foreground denied", foregroundFailure.message)
        assertNull(owner.get())

        val workerFailure = assertThrows(IllegalStateException::class.java) {
            bootstrapCaptureService(
                owner,
                service,
                startForeground = {},
                startWorker = { throw IllegalStateException("worker failed") },
                rollback = { events += "worker rollback" },
            )
        }
        assertEquals("worker failed", workerFailure.message)
        assertNull(owner.get())
        assertEquals(listOf("foreground rollback", "worker rollback"), events)
    }

    @Test
    fun bootstrapRollbackFailureIsSuppressedWithoutReplacingOriginalCause() {
        val owner = CaptureServiceOwner<Any>()
        val original = IllegalStateException("worker failed")
        val thrown = assertThrows(IllegalStateException::class.java) {
            bootstrapCaptureService(
                owner,
                Any(),
                startForeground = {},
                startWorker = { throw original },
                rollback = { throw IllegalArgumentException("cleanup failed") },
            )
        }
        assertSame(original, thrown)
        assertEquals(1, thrown.suppressed.size)
        assertEquals("cleanup failed", thrown.suppressed.single().message)
        assertNull(owner.get())
    }

    @Test
    fun captureCleanupContinuesAfterFailuresAndReporterFailure() {
        val events = mutableListOf<String>()
        val failures = mutableListOf<String>()
        runCaptureCleanup(
            actions = listOf(
                { events += "display listener" },
                { events += "virtual display"; throw IllegalStateException("display release") },
                { events += "image reader listener" },
                { events += "image reader close"; throw IllegalArgumentException("reader close") },
                { events += "projection" },
                { events += "worker" },
            ),
            onFailure = { error ->
                failures += error.message.orEmpty()
                if (failures.size == 1) throw IllegalStateException("logger failed")
            },
        )
        assertEquals(
            listOf("display listener", "virtual display", "image reader listener",
                "image reader close", "projection", "worker"),
            events,
        )
        assertEquals(listOf("display release", "reader close"), failures)
    }

    @Test
    fun onlySuccessfulSystemConsentWithPayloadIsAcceptedAsProjectionGrant() {
        assertTrue(hasValidProjectionGrant(-1, true))
        assertFalse(hasValidProjectionGrant(0, true))
        assertFalse(hasValidProjectionGrant(-1, false))
        assertFalse(hasValidProjectionGrant(1, true))
    }

    @Test
    fun lateOldServiceStopCannotClearReplacementPublication() {
        val owner = CaptureServiceOwner<Any>()
        val old = Any()
        val replacement = Any()
        owner.replace(old)
        assertSame(old, owner.get())
        owner.replace(replacement)
        assertFalse(owner.clear(old))
        assertSame(replacement, owner.get())
        assertTrue(owner.clear(replacement))
        assertNull(owner.get())
    }

    @Test
    fun captureGateTimesOutDuringContentionAndDoesNotStartASecondRequest() {
        val entered = CountDownLatch(1)
        val release = CountDownLatch(1)
        val gate = CaptureRequestGate { System.nanoTime() / 1_000_000 }
        val secondRan = AtomicBoolean(false)
        val holder = Thread {
            gate.withDeadline(5_000) {
                entered.countDown()
                check(release.await(5, TimeUnit.SECONDS))
            }
        }.apply { start() }
        try {
            assertTrue(entered.await(2, TimeUnit.SECONDS))
            val error = assertThrows(IllegalStateException::class.java) {
                gate.withDeadline(10) { secondRan.set(true) }
            }
            assertTrue(error.message.orEmpty().contains("等待屏幕帧超时"))
            assertFalse(secondRan.get())
        } finally {
            release.countDown()
            holder.join(2_000)
        }
        assertTrue(gate.withDeadline(2_000) { true })
    }

    @Test
    fun interruptedCaptureWaitRestoresTheThreadInterruptFlag() {
        val interrupted = InterruptedException("fixture")
        Thread.interrupted() // Ensure the test starts with a clear interrupt flag.
        try {
            val error = assertThrows(IllegalStateException::class.java) {
                throwCaptureWaitInterrupted(interrupted)
            }
            assertEquals("等待屏幕帧被中断", error.message)
            assertSame(interrupted, error.cause)
            assertTrue(Thread.currentThread().isInterrupted)
        } finally {
            Thread.interrupted() // Do not leak the test's interrupt state to JUnit.
        }
    }

    @Test
    fun captureGateRejectsMonotonicClockRegressionAfterLockAcquisition() {
        var calls = 0
        val gate = CaptureRequestGate {
            calls++
            when (calls) {
                1 -> 100L
                2 -> 101L
                3 -> 99L
                4 -> 200L
                5 -> 201L
                else -> 202L
            }
        }
        var blockRan = false
        val error = assertThrows(IllegalStateException::class.java) {
            gate.withDeadline(100L) { blockRan = true }
        }
        assertEquals("屏幕采集单调时钟不能回退", error.message)
        assertFalse(blockRan)
        assertTrue(gate.withDeadline(100L) { true })
    }

    @Test
    fun captureGateSaturatesDeadlineInsteadOfOverflowing() {
        val gate = CaptureRequestGate { Long.MAX_VALUE - 5L }
        assertEquals(Long.MAX_VALUE, gate.withDeadline(10L) { it })
    }

    @Test
    fun captureGateRestoresInterruptAfterContendedAcquisition() {
        val entered = CountDownLatch(1)
        val release = CountDownLatch(1)
        val waiterStarted = CountDownLatch(1)
        val failure = java.util.concurrent.atomic.AtomicReference<Throwable?>()
        val waiterInterrupted = AtomicBoolean(false)
        val gate = CaptureRequestGate { System.nanoTime() / 1_000_000L }
        val holder = Thread {
            gate.withDeadline(5_000L) {
                entered.countDown()
                check(release.await(5, TimeUnit.SECONDS))
            }
        }.apply { start() }
        val waiter = Thread {
            waiterStarted.countDown()
            try {
                gate.withDeadline(5_000L) { Unit }
            } catch (error: Throwable) {
                failure.set(error)
                waiterInterrupted.set(Thread.currentThread().isInterrupted)
            }
        }
        try {
            assertTrue(entered.await(2, TimeUnit.SECONDS))
            waiter.start()
            assertTrue(waiterStarted.await(2, TimeUnit.SECONDS))
            Thread.sleep(30)
            waiter.interrupt()
            waiter.join(2_000)
            assertFalse(waiter.isAlive)
            assertTrue(failure.get() is IllegalStateException)
            assertTrue(failure.get()?.message.orEmpty().contains("被中断"))
            assertTrue(waiterInterrupted.get())
        } finally {
            release.countDown()
            holder.join(2_000)
            if (waiter.isAlive) {
                waiter.interrupt()
                waiter.join(2_000)
            }
        }
        assertTrue(gate.withDeadline(2_000L) { true })
    }

    @Test
    fun captureGateDoesNotCreateFreshTimeoutAfterAcquiringLock() {
        var now = 100L
        var calls = 0
        val gate = CaptureRequestGate {
            calls++
            if (calls == 3) now += 100
            now
        }
        assertThrows(IllegalStateException::class.java) {
            gate.withDeadline(100) { throw AssertionError("expired request must not run") }
        }
        assertEquals(250L, gate.withDeadline(50) { it })
    }
}
