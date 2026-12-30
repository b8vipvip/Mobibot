package com.mobibot.android.runtime

import org.junit.Assert.assertFalse
import org.junit.Assert.assertNull
import org.junit.Assert.assertSame
import org.junit.Assert.assertTrue
import org.junit.Test

class ProcessOwnerRegistryTest {
    @Test
    fun acquireReturnsTheSameProcessOwnerAcrossCallers() {
        val registry = ProcessOwnerRegistry<Any>()
        val first = Any()
        var factories = 0
        assertSame(first, registry.acquire { factories++; first })
        assertSame(first, registry.acquire { factories++; Any() })
        assertSame(first, registry.peek())
        assertTrue(factories == 1)
    }

    @Test
    fun staleOwnerCannotReleaseAReplacement() {
        val registry = ProcessOwnerRegistry<Any>()
        val first = Any()
        val replacement = Any()
        assertSame(first, registry.acquire { first })
        assertTrue(registry.release(first))
        assertSame(replacement, registry.acquire { replacement })
        assertFalse(registry.release(first))
        assertSame(replacement, registry.peek())
    }

    @Test
    fun ownerRemainsPublishedUntilRetirementCallbackCompletes() {
        val registry = ProcessOwnerRegistry<Any>()
        val owner = Any()
        assertSame(owner, registry.acquire { owner })

        var callbackObservedPublishedOwner = false
        val released = registry.release(owner) {
            callbackObservedPublishedOwner = registry.peek() === owner
            // Re-entrant acquisition during retirement must still resolve the old
            // owner; another thread is blocked on the registry monitor until this
            // callback finishes and the slot is cleared.
            assertSame(owner, registry.acquire { Any() })
        }

        assertTrue(released)
        assertTrue(callbackObservedPublishedOwner)
        assertNull(registry.peek())
        val replacement = Any()
        assertSame(replacement, registry.acquire { replacement })
    }

    @Test
    fun retirementCallbackIsNotRunForStaleOwner() {
        val registry = ProcessOwnerRegistry<Any>()
        val owner = Any()
        val replacement = Any()
        registry.acquire { owner }
        registry.release(owner)
        registry.acquire { replacement }

        var retired = false
        assertFalse(registry.release(owner) { retired = true })
        assertFalse(retired)
        assertSame(replacement, registry.peek())
    }
}
