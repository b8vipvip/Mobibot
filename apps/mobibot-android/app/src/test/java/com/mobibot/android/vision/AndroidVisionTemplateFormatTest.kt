package com.mobibot.android.vision

import java.util.Base64
import org.junit.Assert.assertEquals
import org.junit.Assert.assertThrows
import org.junit.Test

class AndroidVisionTemplateFormatTest {
    // Four real tiny images generated from the same RGB pixel fixture.
    private val fixtures = mapOf(
        AndroidVisionTemplateFormat.PNG to "iVBORw0KGgoAAAANSUhEUgAAAAQAAAADCAIAAAA7ljmRAAAAE0lEQVR4nGP8z4AATAxYOYz/GQAodwIF44VtDgAAAABJRU5ErkJggg==",
        AndroidVisionTemplateFormat.JPEG to "/9j/4AAQSkZJRgABAQAAAQABAAD/2wBDAAgGBgcGBQgHBwcJCQgKDBQNDAsLDBkSEw8UHRofHh0aHBwgJC4nICIsIxwcKDcpLDAxNDQ0Hyc5PTgyPC4zNDL/2wBDAQkJCQwLDBgNDRgyIRwhMjIyMjIyMjIyMjIyMjIyMjIyMjIyMjIyMjIyMjIyMjIyMjIyMjIyMjIyMjIyMjIyMjL/wAARCAADAAQDASIAAhEBAxEB/8QAHwAAAQUBAQEBAQEAAAAAAAAAAAECAwQFBgcICQoL/8QAtRAAAgEDAwIEAwUFBAQAAAF9AQIDAAQRBRIhMUEGE1FhByJxFDKBkaEII0KxwRVS0fAkM2JyggkKFhcYGRolJicoKSo0NTY3ODk6Q0RFRkdISUpTVFVWV1hZWmNkZWZnaGlqc3R1dnd4eXqDhIWGh4iJipKTlJWWl5iZmqKjpKWmp6ipqrKztLW2t7i5usLDxMXGx8jJytLT1NXW19jZ2uHi4+Tl5ufo6erx8vP09fb3+Pn6/8QAHwEAAwEBAQEBAQEBAQAAAAAAAAECAwQFBgcICQoL/8QAtREAAgECBAQDBAcFBAQAAQJ3AAECAxEEBSExBhJBUQdhcRMiMoEIFEKRobHBCSMzUvAVYnLRChYkNOEl8RcYGRomJygpKjU2Nzg5OkNERUZHSElKU1RVVldYWVpjZGVmZ2hpanN0dXZ3eHl6goOEhYaHiImKkpOUlZaXmJmaoqOkpaanqKmqsrO0tba3uLm6wsPExcbHyMnK0tPU1dbX2Nna4uPk5ebn6Onq8vP09fb3+Pn6/9oADAMBAAIRAxEAPwDO0DS7O9sHkuId7iUqDuI4wPQ+9FFFfn+Iq1FVklJ/efOcW57mtDO8TSo4mpGKlolOSS9EnY//2Q==",
        AndroidVisionTemplateFormat.BMP to "Qk1aAAAAAAAAADYAAAAoAAAABAAAAAMAAAABABgAAAAAACQAAADEDgAAxA4AAAAAAAAAAAAAAAD/AAD/AAD/AP8AAAD/AAD/AAD/AAD/AAD/AAD/AAD/AAD/",
        AndroidVisionTemplateFormat.WEBP to "UklGRmoAAABXRUJQVlA4IF4AAACQAgCdASoEAAMAAUAmJbACdLoB+AB5KoNgAJHuAAD+815sTf4K69hFqZywBf/P6IXJ+B0OJfPj/+ug/4uc4f4fS8Tv0vf9V+O2Rq3/Dv9CjX+xuzf+1i36XP2MkAAA",
    )

    @Test
    fun recognizesSupportedStaticProjectTemplateContainers() {
        fixtures.forEach { (format, encoded) ->
            val bytes = Base64.getDecoder().decode(encoded)
            assertEquals(format, AndroidVisionTemplateFormat.detect(bytes))
        }
    }

    @Test
    fun rejectsTruncatedOrTrailingDataAndUnrecognizedFormats() {
        fixtures.values.forEach { encoded ->
            val bytes = Base64.getDecoder().decode(encoded)
            assertThrows(IllegalArgumentException::class.java) {
                AndroidVisionTemplateFormat.detect(bytes.copyOf(bytes.size - 1))
            }
            assertThrows(IllegalArgumentException::class.java) {
                AndroidVisionTemplateFormat.detect(bytes + byteArrayOf(1))
            }
        }
        assertThrows(IllegalArgumentException::class.java) {
            AndroidVisionTemplateFormat.detect("GIF89a".toByteArray())
        }
    }

    @Test
    fun rejectsBmpOffsetAndWebpChunkOverflowBeforeDecode() {
        val bmp = Base64.getDecoder().decode(fixtures.getValue(AndroidVisionTemplateFormat.BMP))
        bmp[10] = 0
        assertThrows(IllegalArgumentException::class.java) { AndroidVisionTemplateFormat.detect(bmp) }
        val webp = Base64.getDecoder().decode(fixtures.getValue(AndroidVisionTemplateFormat.WEBP))
        for (i in 16..19) webp[i] = 0xff.toByte()
        assertThrows(IllegalArgumentException::class.java) { AndroidVisionTemplateFormat.detect(webp) }
    }

    @Test
    fun rejectsAnimatedWebpInsteadOfSilentlySelectingFirstFrame() {
        val animated = Base64.getDecoder().decode("UklGRsQAAABXRUJQVlA4WAoAAAACAAAAAQAAAQAAQU5JTQYAAAAAAAAAAABBTk1GSgAAAAAAAAAAAAEAAAEAAGQAAAJWUDggMgAAADABAJ0BKgIAAgABQCYloAADcAD+8ut///mwP/bz/wR6Af//0uD//pcH//S4P/SkAAAAQU5NRkYAAAAAAAAAAAABAAABAABkAAAAVlA4IC4AAAA0AQCdASoCAAIAAAAmJaAAA3AA/vtV4///S4P/+lwf/9Lg/9Lg//rV5Vesq6AA")
        assertThrows(IllegalArgumentException::class.java) {
            AndroidVisionTemplateFormat.detect(animated)
        }
    }

    @Test
    fun rejectsRealAnimatedPngInsteadOfUsingAnUnverifiedFirstFrame() {
        val payload = Base64.getDecoder().decode("iVBORw0KGgoAAAANSUhEUgAAAAQAAAADCAIAAAA7ljmRAAAACGFjVEwAAAACAAAAAPONk3AAAAAaZmNUTAAAAAAAAAAEAAAAAwAAAAAAAAAAAAEACgAAzHMM+wAAABBJREFUeJxj/M+AAEwMuDgAJnYBBeTzuNUAAAAaZmNUTAAAAAEAAAAEAAAAAwAAAAAAAAAAAAEACgAAVwDmLwAAABhmZEFUAAAAAnicY2Rg+M8AA0wMSACFAwAkeAEF9i6KUwAAAABJRU5ErkJggg==")
        assertThrows(IllegalArgumentException::class.java) { AndroidVisionTemplateFormat.detect(payload) }
    }
}
