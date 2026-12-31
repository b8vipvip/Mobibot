package com.mobibot.android.vision

import org.junit.Assert.assertEquals
import org.junit.Assert.assertThrows
import org.junit.Assert.assertTrue
import org.junit.Test

class AndroidTemplateSampleSearchTest {
    private val template = intArrayOf(0xff0000, 0x00ff00, 0x0000ff, 0xffffff)

    private fun sourceAt(x: Int, y: Int): IntArray {
        val source = IntArray(6 * 6)
        for (dy in 0..1) for (dx in 0..1) {
            source[(y + dy) * 6 + x + dx] = template[dy * 2 + dx]
        }
        return source
    }

    @Test
    fun matchesOddPixelPositionPreviouslySkippedByStrideTwo() {
        val matches = mutableListOf<Pair<Int, Int>>()
        scanAndroidTemplateSamples(sourceAt(1, 3), 6, 6, template, 2, 2,
            0, 0, 6, 6, 1.0, 36, AndroidTemplateSearchBudget(1000),
        ) { x, y, score ->
            assertEquals(1.0, score, 0.0)
            matches.add(x to y)
        }
        assertEquals(listOf(1 to 3), matches)
    }

    @Test
    fun exactRegionBoundaryAndScorePreserveThreshold() {
        val source = sourceAt(4, 4)
        source[5 * 6 + 5] = 0
        val results = mutableListOf<Double>()
        fun scan(threshold: Double) = scanAndroidTemplateSamples(
            source, 6, 6, template, 2, 2, 4, 4, 2, 2, threshold, 0,
            AndroidTemplateSearchBudget(100),
        ) { x, y, score ->
            assertEquals(4, x)
            assertEquals(4, y)
            results.add(score)
        }
        scan(0.75)
        scan(0.76)
        assertEquals(listOf(0.75), results)
    }

    @Test
    fun budgetExhaustionIsExplicitInsteadOfReturningPartialResults() {
        val error = assertThrows(IllegalStateException::class.java) {
            scanAndroidTemplateSamples(sourceAt(1, 1), 6, 6, template, 2, 2,
                0, 0, 6, 6, 1.0, 0, AndroidTemplateSearchBudget(1),
            ) { _, _, _ -> throw AssertionError("不得发布预算未完成的匹配") }
        }
        assertTrue(error.message.orEmpty().contains("预算"))
    }

    @Test
    fun alphaOnlyVariationCannotMakeAnRgbTextureReliable() {
        val alphaOnly = intArrayOf(0, 0xff000000.toInt(), 0, 0xff000000.toInt())
        assertThrows(IllegalArgumentException::class.java) {
            scanAndroidTemplateSamples(IntArray(36), 6, 6, alphaOnly, 2, 2,
                0, 0, 6, 6, 1.0, 36, AndroidTemplateSearchBudget(),
            ) { _, _, _ -> }
        }
    }


    @Test
    fun scaledTemplateDimensionsAreResolvedWithoutAllocatingBitmap() {
        assertEquals(
            150 to 300,
            resolveAndroidTemplateScale(100, 200, 1.5, 500, 500),
        )
        assertEquals(
            null,
            resolveAndroidTemplateScale(100, 200, 2.0, 150, 500),
        )
    }

    @Test
    fun scaledTemplatePixelBudgetIsCheckedBeforeBitmapAllocation() {
        val error = assertThrows(IllegalArgumentException::class.java) {
            resolveAndroidTemplateScale(4096, 4096, 4.0, 20_000, 20_000)
        }
        assertTrue(error.message.orEmpty().contains("像素上限"))
    }

    @Test
    fun maximumAllowedScaledTemplateRemainsSupported() {
        assertEquals(
            4096 to 4096,
            resolveAndroidTemplateScale(2048, 2048, 2.0, 4096, 4096),
        )
    }


    @Test
    fun combinedTemplateWorkingSetAllowsNormalScreensAndRejectsTwoLargeBuffers() {
        validateAndroidTemplateWorkingSet(3840, 2160, 1920, 1080)
        val error = assertThrows(IllegalArgumentException::class.java) {
            validateAndroidTemplateWorkingSet(4096, 4096, 4096, 4096)
        }
        assertTrue(error.message.orEmpty().contains("总量"))
    }

    @Test
    fun combinedTemplateWorkingSetUsesLongArithmeticAndRejectsInvalidDimensions() {
        assertThrows(IllegalArgumentException::class.java) {
            validateAndroidTemplateWorkingSet(Int.MAX_VALUE, Int.MAX_VALUE, 2, 2)
        }
        assertThrows(IllegalArgumentException::class.java) {
            validateAndroidTemplateWorkingSet(100, 100, 0, 10)
        }
    }


    @Test
    fun combinedWorkingSetUsesSelectedRegionInsteadOfFullScreenshotDimensions() {
        // A 4096x4096 screenshot may be searched through a 1024x1024 region.
        // The matching IntArray is region-sized, so a 1024x1024 template fits.
        validateAndroidTemplateWorkingSet(1024, 1024, 1024, 1024)
        assertThrows(IllegalArgumentException::class.java) {
            validateAndroidTemplateWorkingSet(4096, 4096, 1024, 1024)
        }
    }

}
