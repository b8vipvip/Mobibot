package com.mobibot.android.runtime

import android.util.Base64
import org.json.JSONArray
import org.junit.Assert.assertEquals
import org.junit.Test
import org.junit.Assert.assertThrows

class AndroidProjectAssetPayloadTest {
    @Test
    fun encodesProjectAssetsAsUtf8JsonWithBase64Content() {
        val payload = AndroidProjectAssetPayload.encode(
            listOf(AndroidProjectAsset("登录按钮", ".PNG", byteArrayOf(1, 2, 3))),
        )
        val item = JSONArray(payload).getJSONObject(0)

        assertEquals("登录按钮", item.getString("name"))
        assertEquals(".png", item.getString("extension"))
        assertEquals(
            byteArrayOf(1, 2, 3).toList(),
            Base64.decode(item.getString("contentBase64"), Base64.NO_WRAP).toList(),
        )
    }

    @Test
    fun rejectsUnsafeNamesDuplicateNamesAndUnsupportedExtensions() {
        assertThrows(IllegalArgumentException::class.java) {
            AndroidProjectAssetPayload.encode(
                listOf(AndroidProjectAsset("../escape", ".png", byteArrayOf(1))),
            )
        }
        assertThrows(IllegalArgumentException::class.java) {
            AndroidProjectAssetPayload.encode(
                listOf(AndroidProjectAsset("icon", ".svg", byteArrayOf(1))),
            )
        }
        assertThrows(IllegalArgumentException::class.java) {
            AndroidProjectAssetPayload.encode(
                listOf(
                    AndroidProjectAsset("icon", ".png", byteArrayOf(1)),
                    AndroidProjectAsset("icon", ".jpg", byteArrayOf(2)),
                ),
            )
        }
    }

    @Test
    fun rejectsOversizedAndEmptyAssets() {
        assertThrows(IllegalArgumentException::class.java) {
            AndroidProjectAssetPayload.encode(
                listOf(AndroidProjectAsset("empty", ".png", byteArrayOf())),
            )
        }
        assertThrows(IllegalArgumentException::class.java) {
            AndroidProjectAssetPayload.encode(
                listOf(
                    AndroidProjectAsset(
                        "large",
                        ".png",
                        ByteArray(AndroidProjectArchive.MAX_ASSET_BYTES + 1),
                    ),
                ),
            )
        }
    }
}
