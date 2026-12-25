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

    @Test
    fun rejectsNumericalOverflowBeforePlatformJsonParsing() {
        listOf(
            """{"x":1e9999}""",
            """{"x":-1e9999}""",
            """{"array":[{"n":9.9e308}]}""",
            "{\"x\":" + "9".repeat(400) + "}",
        ).forEach { raw ->
            assertThrows(IllegalArgumentException::class.java) {
                StrictAndroidJsonObject.requireValid(raw)
            }
        }
        StrictAndroidJsonObject.requireValid(
            """{"x":1.25e2,"small":1e-300,"large":1e300,"long":9223372036854775807}"""
        )
    }

}
