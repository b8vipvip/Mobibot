package com.mobibot.android.runtime

import org.junit.Assert.assertThrows
import org.junit.Test

class StrictAndroidJsonObjectTest {
    @Test
    fun acceptsStandardJsonObjectsIncludingEscapesAndNumbers() {
        StrictAndroidJsonObject.requireValid(
            """{"name":"a\u0062","array":[-1.25e+2,true,false,null,{"emoji":"\uD83D\uDE00"}],"slash":"\\\""}"""
        )
        StrictAndroidJsonObject.requireValid(" {} \n")
    }

    @Test
    fun rejectsDecodedDuplicateKeysAtAnyObjectDepth() {
        listOf(
            """{"name":"one","na\u006de":"two"}""",
            """{"nested":[{"x":1,"x":1}]}""",
            """{"\uD83D\uDE00":1,"😀":2}""",
        ).forEach { invalid ->
            assertThrows(IllegalArgumentException::class.java) { StrictAndroidJsonObject.requireValid(invalid) }
        }
    }

    @Test
    fun rejectsLenientSyntaxMalformedUnicodeAndExcessDepth() {
        listOf(
            "{'x':1}", "{x:1}", """{"x":01}""", """{"x":NaN}""",
            """{"x":1,}""", """{"x":[1,]}""", """{"x":-}""", """{"x":1e+}""",
            """{"x":"\uD800"}""", """{"x":"\q"}""", "{}{}", "[]",
            "{\"x\":\"\n\"}", "{\"x\":" + "[".repeat(20) + "]".repeat(20) + "}",
        ).forEach { invalid ->
            assertThrows(IllegalArgumentException::class.java) { StrictAndroidJsonObject.requireValid(invalid) }
        }
    }
}
