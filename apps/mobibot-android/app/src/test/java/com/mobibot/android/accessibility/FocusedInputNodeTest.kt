package com.mobibot.android.accessibility

import org.junit.Assert.assertEquals
import org.junit.Assert.assertThrows
import org.junit.Test

class FocusedInputNodeTest {
    @Test
    fun staleNodeNeverDispatchesAndReleasesRootAndFocus() {
        val root = Any()
        val focus = Any()
        val trace = mutableListOf<String>()
        assertThrows(IllegalStateException::class.java) {
            withFocusedInputNode(
                root, { focus },
                { trace.add(if (it === root) "root released" else "focus released") },
                { trace.add("refresh"); false },
                { trace.add("owner") },
            ) { trace.add("dispatch") }
        }
        assertEquals(listOf("owner", "refresh", "focus released", "root released"), trace)
    }

    @Test
    fun sameHandleIsReleasedOnlyOnceAfterOwnerRecheckAndDispatch() {
        val root = Any()
        val trace = mutableListOf<String>()
        withFocusedInputNode(
            root, { it }, { trace.add("released") },
            { trace.add("refresh"); true }, { trace.add("owner") },
        ) { trace.add("dispatch") }
        assertEquals(listOf("owner", "refresh", "owner", "dispatch", "released"), trace)
    }

    @Test
    fun missingFocusAndDispatchFailureStillReleaseRoot() {
        val root = Any()
        val focus = Any()
        val released = mutableListOf<Any>()
        assertThrows(IllegalStateException::class.java) {
            withFocusedInputNode(root, { null }, { released.add(it) }, { true }, {}) { }
        }
        assertEquals(listOf(root), released)
        released.clear()
        assertThrows(IllegalArgumentException::class.java) {
            withFocusedInputNode(root, { focus }, { released.add(it) }, { true }, {}) {
                throw IllegalArgumentException("dispatch failure")
            }
        }
        assertEquals(listOf(focus, root), released)
    }
}
