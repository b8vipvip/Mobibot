package com.mobibot.android.runtime

import android.util.Base64
import org.json.JSONArray
import org.json.JSONObject

/** Encodes the currently active project's image assets for the embedded Python runtime. */
object AndroidProjectAssetPayload {
    private val validName = Regex("^[\\u4e00-\\u9fffA-Za-z0-9_-]{1,40}$")
    private val validExtensions = setOf(".png", ".jpg", ".jpeg", ".bmp", ".webp")

    fun encode(
        assets: List<AndroidProjectAsset>,
        base64Encoder: (ByteArray) -> String = {
            Base64.encodeToString(it, Base64.NO_WRAP)
        },
    ): String {
        require(assets.size <= AndroidProjectArchive.MAX_ASSETS) {
            "项目资源不能超过 100 个"
        }
        val seenNames = mutableSetOf<String>()
        var totalBytes = 0L
        val payload = JSONArray()
        assets.forEach { asset ->
            require(validName.matches(asset.name)) { "项目资源名称无效：${asset.name}" }
            val extension = asset.extension.lowercase()
            require(extension in validExtensions) { "项目资源扩展名无效：$extension" }
            require(seenNames.add(asset.name)) { "项目资源名称重复：${asset.name}" }
            require(asset.content.isNotEmpty()) { "项目资源不能为空：${asset.name}" }
            require(asset.content.size <= AndroidProjectArchive.MAX_ASSET_BYTES) {
                "项目资源超过 5 MiB：${asset.name}"
            }
            totalBytes += asset.content.size
            require(totalBytes <= AndroidProjectArchive.MAX_TOTAL_BYTES) {
                "项目资源总大小不能超过 20 MiB"
            }
            payload.put(
                JSONObject()
                    .put("name", asset.name)
                    .put("extension", extension)
                    .put(
                        "contentBase64",
                        base64Encoder(asset.content.copyOf()),
                    ),
            )
        }
        return payload.toString()
    }
}
