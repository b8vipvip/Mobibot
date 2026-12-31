package com.mobibot.android.vision

/**
 * Resolve a scaled template before allocating a Bitmap or pixel array.
 * Scales that cannot fit the requested search region are ignored; viable
 * scales must remain within the shared 16 Mi-pixel decode/allocation budget.
 */
internal fun resolveAndroidTemplateScale(
    width: Int, height: Int, scale: Double, searchWidth: Int, searchHeight: Int,
): Pair<Int, Int>? {
    require(width > 0 && height > 0) { "模板尺寸无效" }
    require(scale.isFinite() && scale in 0.25..4.0) { "模板缩放比例无效" }
    require(searchWidth > 0 && searchHeight > 0) { "找图区域尺寸无效" }
    val scaledWidth = kotlin.math.round(width.toDouble() * scale).toInt().coerceAtLeast(1)
    val scaledHeight = kotlin.math.round(height.toDouble() * scale).toInt().coerceAtLeast(1)
    if (scaledWidth < 2 || scaledHeight < 2 ||
        scaledWidth > searchWidth || scaledHeight > searchHeight
    ) return null
    validateAndroidVisionImageDimensions(scaledWidth, scaledHeight)
    return scaledWidth to scaledHeight
}


/**
 * Bound the simultaneous source/template IntArray buffers used by matching.
 * Each pixel occupies four bytes; a combined cap prevents two individually
 * valid 16 Mi-pixel images from allocating 128 MiB of pixel arrays at once.
 */
internal const val MAX_ANDROID_TEMPLATE_WORKING_PIXELS = 16_777_216L

internal fun validateAndroidTemplateWorkingSet(
    sourceWidth: Int,
    sourceHeight: Int,
    templateWidth: Int,
    templateHeight: Int,
) {
    validateAndroidVisionImageDimensions(sourceWidth, sourceHeight)
    validateAndroidVisionImageDimensions(templateWidth, templateHeight)
    val sourcePixels = sourceWidth.toLong() * sourceHeight.toLong()
    val templatePixels = templateWidth.toLong() * templateHeight.toLong()
    require(sourcePixels <= MAX_ANDROID_TEMPLATE_WORKING_PIXELS - templatePixels) {
        "找图截图与缩放模板的像素缓冲总量超过安全上限，请缩小截图/模板或降低 scales"
    }
}

/**
 * One actual-work budget across all template scales and candidate suppression.
 * Failure is explicit: never publish an incomplete candidate list as a match.
 * The cap bounds work, not wall time or interruption of an in-flight native call.
 */
internal class AndroidTemplateSearchBudget(private val maxWork: Long = 100_000_000L) {
    init { require(maxWork > 0) }
    private var used = 0L

    fun charge(cost: Long = 1L) {
        require(cost > 0)
        check(cost <= maxWork - used) {
            "找图计算预算已达上限，请缩小搜索区域或减少 scales"
        }
        used += cost
    }
}

private fun sameRgb(actual: Int, expected: Int, tolerance: Int): Boolean {
    return kotlin.math.abs((actual ushr 16 and 0xff) - (expected ushr 16 and 0xff)) <= tolerance &&
        kotlin.math.abs((actual ushr 8 and 0xff) - (expected ushr 8 and 0xff)) <= tolerance &&
        kotlin.math.abs((actual and 0xff) - (expected and 0xff)) <= tolerance
}

/** Sample template colors but check EVERY possible start coordinate, including odd pixels. */
internal fun scanAndroidTemplateSamples(
    source: IntArray, sourceWidth: Int, sourceHeight: Int,
    template: IntArray, templateWidth: Int, templateHeight: Int,
    left: Int, top: Int, searchWidth: Int, searchHeight: Int,
    threshold: Double, tolerance: Int, budget: AndroidTemplateSearchBudget,
    onMatch: (Int, Int, Double) -> Unit,
) {
    require(sourceWidth > 0 && sourceHeight > 0 &&
        source.size <= 16_777_216 &&
        sourceWidth.toLong() * sourceHeight == source.size.toLong()) { "截图像素尺寸无效" }
    require(templateWidth >= 2 && templateHeight >= 2 &&
        template.size <= 16_777_216 &&
        templateWidth.toLong() * templateHeight == template.size.toLong()) { "模板像素尺寸无效" }
    require(left >= 0 && top >= 0 && left <= sourceWidth && top <= sourceHeight &&
        searchWidth in templateWidth..(sourceWidth - left) &&
        searchHeight in templateHeight..(sourceHeight - top)) { "找图区域或模板尺寸无效" }
    require(threshold.isFinite() && threshold in 0.0..1.0 && tolerance in 0..255) {
        "模板相似度或颜色容差无效"
    }
    val nx = minOf(12, templateWidth)
    val ny = minOf(12, templateHeight)
    val count = nx * ny
    val offsets = IntArray(count)
    val colors = IntArray(count)
    var cursor = 0
    for (iy in 0 until ny) {
        val y = iy * (templateHeight - 1) / (ny - 1)
        for (ix in 0 until nx) {
            val x = ix * (templateWidth - 1) / (nx - 1)
            offsets[cursor] = y * sourceWidth + x
            colors[cursor] = template[y * templateWidth + x] and 0xffffff
            cursor++
        }
    }
    require(colors.toSet().size > 1) { "模板图片纹理信息不足，无法可靠匹配" }
    // Retain the old floating-point threshold semantics exactly while finding
    // the integer count at which a candidate can still match.
    var required = kotlin.math.ceil(threshold * count).toInt()
    while (required > 0 && (required - 1).toDouble() / count >= threshold) required--
    while (required.toDouble() / count < threshold) required++

    for (y in top..(top + searchHeight - templateHeight)) {
        for (x in left..(left + searchWidth - templateWidth)) {
            val start = y * sourceWidth + x
            var matched = 0
            var tested = 0
            while (tested < count) {
                budget.charge()
                if (sameRgb(source[start + offsets[tested]], colors[tested], tolerance)) matched++
                tested++
                if (matched + count - tested < required) break
            }
            if (tested == count && matched >= required) {
                budget.charge()
                onMatch(x, y, matched.toDouble() / count)
            }
        }
    }
}
