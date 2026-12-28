package com.mobibot.android.runtime

import org.junit.Assert.assertFalse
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
}
