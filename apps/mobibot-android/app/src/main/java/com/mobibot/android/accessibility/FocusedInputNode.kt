package com.mobibot.android.accessibility

/** Own both accessibility handles and reject a known stale focus before dispatch. */
internal fun <T : Any, R> withFocusedInputNode(
    root: T?,
    findFocus: (T) -> T?,
    recycle: (T) -> Unit,
    refreshAndFocused: (T) -> Boolean,
    recheckOwner: () -> Unit,
    dispatch: (T) -> R,
): R {
    val selectedRoot = root ?: throw IllegalStateException("当前没有活动的输入窗口")
    try {
        val node = findFocus(selectedRoot)
            ?: throw IllegalStateException("当前没有可输入文本的焦点控件")
        try {
            recheckOwner()
            check(refreshAndFocused(node)) { "当前输入焦点已变化，未继续发送文本" }
            recheckOwner()
            return dispatch(node)
        } finally {
            if (node !== selectedRoot) recycle(node)
        }
    } finally {
        recycle(selectedRoot)
    }
}
