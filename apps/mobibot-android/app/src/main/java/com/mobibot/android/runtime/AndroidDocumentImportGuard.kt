package com.mobibot.android.runtime

/** File selection and every later confirmation must still belong to the exact editor. */
internal object AndroidDocumentImportGuard {
    fun requireCurrent(approved: String?, current: String): String {
        require(approved != null && approved == current) { "编辑器或文件选择已变化，请重新操作" }
        return approved
    }

    /** A project is not committed or applied until every imported image was validated. */
    fun validateImages(assets: List<AndroidProjectAsset>, validate: (AndroidProjectAsset) -> Unit) {
        require(assets.size <= AndroidProjectArchive.MAX_ASSETS) { "项目资源不能超过 100 项" }
        assets.forEach { asset ->
            try {
                validate(asset)
            } catch (error: Exception) {
                throw IllegalArgumentException("项目图片资源无效：${asset.name}${asset.extension}", error)
            }
        }
    }
}
