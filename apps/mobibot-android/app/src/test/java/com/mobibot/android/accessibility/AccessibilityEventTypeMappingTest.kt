package com.mobibot.android.accessibility

import android.view.accessibility.AccessibilityEvent
import org.junit.Assert.assertEquals
import org.junit.Assert.assertNull
import org.junit.Test

class AccessibilityEventTypeMappingTest {
    @Test
    fun mapsTouchInteractionLifecycleWithoutClaimingCoordinates() {
        assertEquals(
            "touch_interaction_start",
            MobibotAccessibilityService.semanticActionFor(
                AccessibilityEvent.TYPE_TOUCH_INTERACTION_START,
            ),
        )
        assertEquals(
            "touch_interaction_end",
            MobibotAccessibilityService.semanticActionFor(
                AccessibilityEvent.TYPE_TOUCH_INTERACTION_END,
            ),
        )
    }

    @Test
    fun keepsExistingClickAndScrollSemantics() {
        assertEquals(
            "view_clicked",
            MobibotAccessibilityService.semanticActionFor(
                AccessibilityEvent.TYPE_VIEW_CLICKED,
            ),
        )
        assertEquals(
            "view_scrolled",
            MobibotAccessibilityService.semanticActionFor(
                AccessibilityEvent.TYPE_VIEW_SCROLLED,
            ),
        )
    }

    @Test
    fun ignoresUnrequestedAndContentBearingEventTypes() {
        assertNull(
            MobibotAccessibilityService.semanticActionFor(
                AccessibilityEvent.TYPE_VIEW_TEXT_CHANGED,
            ),
        )
        assertNull(
            MobibotAccessibilityService.semanticActionFor(
                AccessibilityEvent.TYPE_WINDOW_CONTENT_CHANGED,
            ),
        )
    }
}
