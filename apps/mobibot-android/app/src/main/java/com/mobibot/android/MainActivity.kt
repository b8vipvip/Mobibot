package com.mobibot.android

import android.app.Activity
import android.app.AlertDialog
import android.graphics.BitmapFactory
import android.graphics.Bitmap
import android.graphics.Color
import android.media.projection.MediaProjectionManager
import android.content.Intent
import android.content.ClipData
import android.content.ClipboardManager
import android.os.Bundle
import android.os.Handler
import android.os.Looper
import android.provider.Settings
import android.util.Base64
import android.net.Uri
import android.view.ViewGroup
import android.widget.Button
import android.widget.EditText
import android.widget.ImageView
import android.widget.LinearLayout
import android.widget.ScrollView
import android.widget.TextView
import java.io.ByteArrayOutputStream
import java.lang.ref.WeakReference
import java.util.UUID
import com.mobibot.android.accessibility.MobibotAccessibilityService
import com.mobibot.android.capture.MediaProjectionCaptureService
import com.mobibot.android.runtime.AndroidEditorStores
import com.mobibot.android.runtime.AndroidEditorScreenConsent
import com.mobibot.android.runtime.AndroidEditorScreenConsentRequestCodes
import com.mobibot.android.runtime.AndroidEditorDraftStateKeys
import com.mobibot.android.runtime.AndroidEditorDraftStateKeys.STATE_HAS_EDITOR_DRAFT
import com.mobibot.android.runtime.AndroidEditorDraftStateKeys.STATE_DRAFT_SHA256
import com.mobibot.android.runtime.AndroidEditorDraftStateKeys.STATE_DRAFT_IS_PROJECT
import com.mobibot.android.runtime.AndroidEditorDraftStateKeys.STATE_DRAFT_IS_DIRTY
import com.mobibot.android.runtime.AndroidEditorDraftStateKeys.STATE_DRAFT_NAME_OVERRIDE
import com.mobibot.android.runtime.AndroidEditorDraftStateKeys.STATE_DRAFT_SCRIPT_OVERRIDE
import com.mobibot.android.runtime.AndroidEditorDraftStateKeys.STATE_DRAFT_STORED_PROJECT_NAME
import com.mobibot.android.runtime.AndroidEditorDraftStateKeys.STATE_DRAFT_STORED_PROJECT_SHA
import com.mobibot.android.runtime.AndroidEditorDraftStateKeys.STATE_DRAFT_STORED_SCRIPT_NAME
import com.mobibot.android.runtime.AndroidEditorDraftStateKeys.STATE_DRAFT_STORED_SCRIPT_SHA
import com.mobibot.android.runtime.AndroidEditorDraftStateKeys.STATE_ASSET_EDITOR_EPOCH
import com.mobibot.android.runtime.AndroidEditorDraftStateKeys.STATE_ASSET_IMPORT_SCOPE
import com.mobibot.android.runtime.AndroidEditorDraftStateKeys.STATE_DOCUMENT_SCRIPT_IMPORT_SCOPE
import com.mobibot.android.runtime.AndroidEditorDraftStateKeys.STATE_DOCUMENT_PROJECT_IMPORT_SCOPE
import com.mobibot.android.runtime.AndroidProjectArchive
import com.mobibot.android.runtime.AndroidProjectDraftGuard
import com.mobibot.android.runtime.AndroidProjectDraftStore
import com.mobibot.android.runtime.AndroidProjectAsset
import com.mobibot.android.runtime.AndroidProjectAssetPayload
import com.mobibot.android.runtime.AndroidProjectImageContract
import com.mobibot.android.vision.AndroidVisionTemplateFormat
import com.mobibot.android.runtime.AndroidProjectAssetEditScope
import com.mobibot.android.runtime.AndroidDocumentImportGuard
import com.mobibot.android.runtime.AndroidPendingTaskQueue
import com.mobibot.android.runtime.AndroidLatestPreviewFrame
import com.mobibot.android.runtime.AndroidDisplayedPreviewFrame
import com.mobibot.android.runtime.AndroidPreviewFrameContract
import com.mobibot.android.runtime.AndroidProjectBundle
import com.mobibot.android.runtime.AndroidProjectStore
import com.mobibot.android.runtime.AndroidProjectSnapshot
import com.mobibot.android.runtime.AndroidScriptStore
import com.mobibot.android.runtime.AndroidScriptSnapshot
import com.mobibot.android.runtime.AndroidStoredEditorIdentity
import com.mobibot.android.runtime.AndroidScriptTransfer
import com.mobibot.android.runtime.PythonTaskCoordinator
import com.mobibot.android.runtime.PythonTaskCoordinatorOwner
import com.mobibot.android.runtime.AndroidActivityTaskExitPolicy
import com.mobibot.android.runtime.ActivityTaskExitAction
import com.mobibot.android.runtime.AndroidScriptForegroundGuard
import com.mobibot.android.runtime.AndroidTaskRecord
import com.mobibot.android.runtime.AndroidInterruptedTaskReport
import com.mobibot.android.runtime.presentRetainedTaskTerminal
import com.mobibot.android.runtime.PythonTaskForegroundService
import com.mobibot.android.runtime.AndroidRecordingControlState
import com.mobibot.android.runtime.AndroidRetiredRecordingSessions
import com.mobibot.android.runtime.AndroidRecordingReviewReport
import com.mobibot.android.runtime.RecordingHistory
import com.mobibot.android.runtime.RecordingScriptEditor
import org.json.JSONObject

class MainActivity : Activity() {
    private val mainHandler = Handler(Looper.getMainLooper())
    @Volatile
    private var activityDestroyed = false
    private val documentImportQueue = AndroidPendingTaskQueue({ activityDestroyed }, maximumPending = 1)
    private var projectValidationEpoch = 0L
    private var editorReady = false
    private val screenConsent = AndroidEditorScreenConsent()
    // A recreated Activity gets a different code, so a delayed prior result cannot
    // be mistaken for the current Activity's pending consent request.
    private val screenCaptureRequestCode = AndroidEditorScreenConsentRequestCodes.next()
    private var blockedDraftState: Bundle? = null
    private lateinit var coordinator: PythonTaskCoordinator
    private lateinit var scriptStore: AndroidScriptStore
    private lateinit var projectStore: AndroidProjectStore
    private lateinit var projectDraftStore: AndroidProjectDraftStore
    private var activeProject: AndroidProjectBundle? = null
    private var activeProjectAssetsDirty = false
    private var activeProjectStoredIdentity: Pair<String, String>? = null
    private var retainedEditorDraftSha256: String? = null
    private var standaloneStoredIdentity: Pair<String, String>? = null
    private var standaloneBaselineName = ""
    private var standaloneBaselineScript = ""
    private lateinit var status: TextView
    private lateinit var accessibilityStatus: TextView
    private lateinit var runtimeButton: Button
    private lateinit var deviceButton: Button
    private lateinit var capturePermissionButton: Button
    private lateinit var screenshotTestButton: Button
    private lateinit var ocrButton: Button
    private lateinit var ocrTapInput: EditText
    private lateinit var ocrTapButton: Button
    private lateinit var captureStopButton: Button
    private lateinit var streamButton: Button
    private lateinit var previewImage: ImageView
    @Volatile
    private var screenStreaming = false
    private val previewFrames = AndroidLatestPreviewFrame<Bitmap> { if (!it.isRecycled) it.recycle() }
    private var previewSession: Long? = null
    private val displayedPreviewFrame = AndroidDisplayedPreviewFrame<Bitmap>()
    private lateinit var scriptInput: EditText
    private lateinit var scriptNameInput: EditText
    private lateinit var runButton: Button
    private lateinit var cancelButton: Button
    private var pauseScriptButton: Button? = null
    private var resumeScriptButton: Button? = null
    private var stepScriptButton: Button? = null
    private var pendingExportContent: String? = null
    private var pendingExportProject: AndroidProjectBundle? = null
    private var assetEditorEpoch = UUID.randomUUID().toString()
    private var pendingAssetImportScope: String? = null
    private var pendingScriptImportScope: String? = null
    private var pendingProjectImportScope: String? = null
    private var startRecordingButton: Button? = null
    private var pauseRecordingButton: Button? = null
    private var resumeRecordingButton: Button? = null
    private var stopRecordingButton: Button? = null
    private var retiredRecordingButton: Button? = null
    private var recordingStatusView: TextView? = null
    private var pendingRecordingHistory: RecordingHistory? = null
    private var recordingReviewBusy = false
    private var recordingStateKnown = false
    private var recordingStatusQueryEpoch = 0L

    private fun refreshRecordingControls(prefix: String? = null) {
        val epoch = ++recordingStatusQueryEpoch
        recordingStateKnown = false
        startRecordingButton?.isEnabled = false
        pauseRecordingButton?.isEnabled = false
        resumeRecordingButton?.isEnabled = false
        stopRecordingButton?.isEnabled = false
        retiredRecordingButton?.isEnabled = false
        recordingStatusView?.text = "正在核对录制状态（旧录制可能仍在进行）"
        fun unable(message: String) {
            if (epoch != recordingStatusQueryEpoch) return
            recordingStatusView?.text = listOfNotNull(prefix, message).joinToString("；")
            stopRecordingButton?.text = "重新核对录制状态"
            stopRecordingButton?.isEnabled = true
        }
        coordinator.inspectRecordingState(
            onResult = { payload ->
                postUi {
                    if (epoch != recordingStatusQueryEpoch) return@postUi
                    try {
                        val state = AndroidRecordingControlState.parse(payload)
                        if (pendingRecordingHistory?.retired == true && state == AndroidRecordingControlState.IDLE) {
                            recordingStateKnown = true
                            recordingStatusView?.text = listOfNotNull(prefix, "中断录制待人工复核").joinToString("；")
                            stopRecordingButton?.text = "查看待确认录制结果"
                            stopRecordingButton?.isEnabled = true
                            return@postUi
                        }
                        if (pendingRecordingHistory != null && state != AndroidRecordingControlState.REVIEW) {
                            unable("原待确认结果与当前状态不一致，已保留原结果")
                            return@postUi
                        }
                        recordingStateKnown = true
                        recordingStatusView?.text = listOfNotNull(prefix, state.message).joinToString("；")
                        startRecordingButton?.isEnabled = state.startEnabled
                        pauseRecordingButton?.isEnabled = state.pauseEnabled
                        resumeRecordingButton?.isEnabled = state.resumeEnabled
                        stopRecordingButton?.isEnabled = state.stopEnabled
                        retiredRecordingButton?.isEnabled = state == AndroidRecordingControlState.IDLE &&
                            pendingRecordingHistory == null && !recordingReviewBusy
                        stopRecordingButton?.text = if (state == AndroidRecordingControlState.REVIEW) {
                            "查看待确认录制结果"
                        } else "停止／查看录制结果"
                    } catch (error: Throwable) {
                        unable("无法核对录制状态：${error.message}")
                    }
                }
            },
            onError = { error -> postUi { unable("无法核对录制状态：${error.message}") } },
        )
    }

    private fun openRetiredRecordingPicker() {
        if (!recordingStateKnown || recordingReviewBusy || pendingRecordingHistory != null) return
        recordingReviewBusy = true
        ++recordingStatusQueryEpoch
        startRecordingButton?.isEnabled = false
        retiredRecordingButton?.isEnabled = false
        stopRecordingButton?.isEnabled = false
        recordingStatusView?.text = "正在查询本应用进程内已终止的录制会话"
        fun finish(message: String? = null) {
            recordingReviewBusy = false
            refreshRecordingControls(message)
        }
        coordinator.listRetiredRecordingSessions(
            onResult = { payload ->
                postUi {
                    val sessions = try {
                        AndroidRetiredRecordingSessions.parse(payload)
                    } catch (error: Throwable) {
                        finish("中断录制列表无效：${error.message}")
                        return@postUi
                    }
                    if (sessions.isEmpty()) {
                        finish("没有可复核的中断录制")
                        return@postUi
                    }
                    AlertDialog.Builder(this)
                        .setTitle("选择并查看已终止的录制（不会自动执行）")
                        .setItems(sessions.toTypedArray()) { _, index ->
                            if (index !in sessions.indices) {
                                finish("中断录制选择已失效")
                                return@setItems
                            }
                            val selected = sessions[index]
                            coordinator.inspectRetiredRecordingReport(
                                selected,
                                onResult = { reportPayload ->
                                    postUi {
                                        try {
                                            val report = AndroidRecordingReviewReport.parse(reportPayload)
                                            require(report.sessionId == selected) { "中断录制身份已变化" }
                                            val history = RecordingHistory(
                                                report.name, report.scriptJson, report.sessionId,
                                                report.stopReason, retired = true,
                                            )
                                            pendingRecordingHistory = history
                                            recordingReviewBusy = false
                                            recordingStateKnown = true
                                            recordingStatusView?.text = "中断录制待人工复核"
                                            stopRecordingButton?.text = "查看待确认录制结果"
                                            stopRecordingButton?.isEnabled = true
                                            showRecordingEventPreview(history)
                                        } catch (error: Throwable) {
                                            finish("中断录制解析失败，已保留原结果：${error.message}")
                                        }
                                    }
                                },
                                onError = { error ->
                                    postUi { finish("无法查看中断录制：${error.message}") }
                                },
                            )
                        }
                        .setNegativeButton("取消") { _, _ -> finish() }
                        .setOnCancelListener { finish() }
                        .show()
                }
            },
            onError = { error -> postUi { finish("无法查询中断录制：${error.message}") } },
        )
    }

    private fun showRecordingEventPreview(history: RecordingHistory) {
        val currentScript = history.current
        val summaries = try {
            RecordingScriptEditor.describe(currentScript)
        } catch (error: Throwable) {
            status.text = "录制事件解析失败，已保留原录制结果：${error.message}"
            return
        }
        val labels = mutableListOf("＋ 在开头插入步骤")
        if (history.canUndo) labels.add("撤销上次编辑")
        if (history.canRedo) labels.add("重做上次编辑")
        val offset = labels.size
        labels.addAll(summaries.map { "${it.index + 1}. ${it.description}" })
        AlertDialog.Builder(this)
            .setTitle(if (history.stopReason == null) "录制事件列表（${summaries.size} 项）"
                else "部分录制事件（${summaries.size} 项，请人工检查）")
            .setItems(labels.toTypedArray()) { _, index ->
                when {
                    index >= offset -> showRecordingEventActions(currentScript, index - offset, history)
                    index == 0 -> showRecordingInsertStep(currentScript, 0, history)
                    else -> {
                        if (history.canUndo && index == 1) history.undo() else history.redo()
                        showRecordingEventPreview(history)
                    }
                }
            }
            .setPositiveButton("载入编辑器") { _, _ -> loadRecordingReview(history, currentScript) }
            .setNeutralButton("放弃录制") { _, _ ->
                AlertDialog.Builder(this)
                    .setTitle("放弃本次录制？")
                    .setMessage("将清除尚未确认的录制结果，不会执行任何动作。")
                    .setPositiveButton("确认放弃") { _, _ -> acknowledgeRecordingReview(history, "已放弃录制结果") }
                    .setNegativeButton("返回", null)
                    .show()
            }
            .setNegativeButton("关闭（保留）", null)
            .show()
    }

    private fun loadRecordingReview(history: RecordingHistory, source: String) {
        if (pendingRecordingHistory !== history || recordingReviewBusy) return
        val scope = currentDocumentImportScope()
        confirmDiscardUnsavedProject {
            try {
                require(pendingRecordingHistory === history && history.current == source) { "录制结果已变化，请重新查看" }
                AndroidDocumentImportGuard.requireCurrent(scope, currentDocumentImportScope())
                val name = history.name
                val validName = name.matches(Regex("^[\\u4e00-\\u9fffA-Za-z0-9_-]{1,40}$"))
                // Persist the exact selected content as an editor draft before
                // acknowledging the in-memory original. A failing write leaves
                // both the existing editor and the pending recording unchanged.
                retainedEditorDraftSha256 = projectDraftStore.saveExpected(
                    AndroidProjectBundle(if (validName) name else "draft", source, emptyList()),
                    retainedEditorDraftSha256,
                )
                resetAssetEditorScope()
                activeProject = null
                activeProjectStoredIdentity = null
                activeProjectAssetsDirty = false
                standaloneStoredIdentity = null
                scriptNameInput.setText(name)
                scriptInput.setText(source)
                val message = if (history.stopReason == null) "录制脚本已载入编辑器并暂存草稿"
                    else "部分录制已载入编辑器并暂存草稿，请检查后再运行"
                status.text = message
                acknowledgeRecordingReview(history, message)
            } catch (error: Throwable) {
                status.text = "载入录制结果失败，保留待确认录制：${error.message}"
            }
        }
    }

    private fun acknowledgeRecordingReview(history: RecordingHistory, message: String) {
        if (pendingRecordingHistory !== history || recordingReviewBusy) return
        val sessionId = history.reportSessionId ?: return
        recordingReviewBusy = true
        stopRecordingButton?.isEnabled = false
        val onResult: (String) -> Unit = {
            postUi {
                if (pendingRecordingHistory === history) {
                    pendingRecordingHistory = null
                    recordingReviewBusy = false
                    refreshRecordingControls(message)
                }
            }
        }
        val onError: (Throwable) -> Unit = { error ->
            postUi {
                recordingReviewBusy = false
                stopRecordingButton?.isEnabled = true
                recordingStatusView?.text = "录制确认失败，保留结果：${error.message}"
            }
        }
        if (history.retired) {
            coordinator.acknowledgeRetiredRecordingReport(sessionId, onResult, onError)
        } else {
            coordinator.acknowledgeRecordingReport(sessionId, onResult, onError)
        }
    }

    private fun showRecordingEventActions(source: String, index: Int, history: RecordingHistory) {
        val steps = try {
            RecordingScriptEditor.describe(source)
        } catch (error: Throwable) {
            status.text = "读取录制事件失败：${error.message}"
            return
        }
        if (index !in steps.indices) {
            status.text = "录制步骤已变化，请重新打开列表"
            return
        }
        val step = steps[index]
        val actions = mutableListOf<String>()
        actions += "在此后插入新步骤"
        actions += "复制步骤"
        if (index > 0) actions += "上移一步"
        if (index < steps.lastIndex) actions += "下移一步"
        actions += "编辑动作参数"
        actions += "删除此步骤"
        if (step.isWait) actions += "调整等待时间"

        AlertDialog.Builder(this)
            .setTitle("第 ${index + 1} 项：${step.action}")
            .setItems(actions.toTypedArray()) { _, selected ->
                try {
                    val edited = when (actions[selected]) {
                        "在此后插入新步骤" -> {
                            showRecordingInsertStep(source, index + 1, history)
                            return@setItems
                        }
                        "复制步骤" -> RecordingScriptEditor.duplicateStep(source, index)
                        "上移一步" -> RecordingScriptEditor.moveStep(source, index, index - 1)
                        "下移一步" -> RecordingScriptEditor.moveStep(source, index, index + 1)
                        "编辑动作参数" -> {
                            showRecordingParamsEditor(source, index, history)
                            return@setItems
                        }
                        "删除此步骤" -> RecordingScriptEditor.deleteStep(source, index)
                        "调整等待时间" -> {
                            showRecordingWaitEditor(source, index, history)
                            return@setItems
                        }
                        else -> return@setItems
                    }
                    status.text = when (actions[selected]) {
                        "复制步骤" -> "已复制第 ${index + 1} 项"
                        "上移一步" -> "已将第 ${index + 1} 项上移"
                        "下移一步" -> "已将第 ${index + 1} 项下移"
                        else -> "已删除第 ${index + 1} 项"
                    }
                    history.commit(edited)
                    showRecordingEventPreview(history)
                } catch (error: Throwable) {
                    status.text = "编辑录制事件失败：${error.message}"
                    showRecordingEventPreview(history)
                }
            }
            .setNegativeButton("取消") { _, _ -> showRecordingEventPreview(history) }
            .setOnCancelListener { showRecordingEventPreview(history) }
            .show()
    }

    private fun showRecordingInsertStep(source: String, insertIndex: Int, history: RecordingHistory) {
        val supportedActions = arrayOf(
            "tap", "long_press", "swipe", "text", "press", "wait",
            "tap_image", "wait_image", "tap_color", "wait_color",
            "tap_text", "wait_text", "set_variable", "repeat", "end_repeat",
            "if", "else", "end_if",
        )
        AlertDialog.Builder(this)
            .setTitle("选择要插入的动作")
            .setItems(supportedActions) { _, selected ->
                val action = supportedActions[selected]
                val defaults = when (action) {
                    "tap" -> """{"x":0,"y":0}"""
                    "long_press" -> """{"x":0,"y":0,"duration":1.0}"""
                    "swipe" -> """{"x1":0,"y1":0,"x2":100,"y2":100,"duration":0.3}"""
                    "text" -> """{"value":"要输入的文字"}"""
                    "press" -> """{"keycode":"BACK"}"""
                    "wait" -> """{"seconds":1.0}"""
                    "tap_image" -> """{"template":"模板资源标识"}"""
                    "wait_image" -> """{"template":"模板资源标识","timeout":10,"interval":0.5}"""
                    "tap_color" -> """{"rgb":[255,0,0]}"""
                    "wait_color" -> """{"rgb":[255,0,0],"timeout":10,"interval":0.5}"""
                    "tap_text" -> """{"target":"要查找的文字"}"""
                    "wait_text" -> """{"target":"要查找的文字","timeout":10,"interval":0.5}"""
                    "set_variable" -> """{"name":"result","value":""}"""
                    "repeat" -> """{"count":3}"""
                    "if" -> """{"left":1,"operator":"eq","right":1}"""
                    else -> "{}"
                }
                showRecordingInsertParamsEditor(source, insertIndex, history, action, defaults)
            }
            .setNegativeButton("取消") { _, _ -> showRecordingEventPreview(history) }
            .setOnCancelListener { showRecordingEventPreview(history) }
            .show()
    }

    private fun showRecordingInsertParamsEditor(
        source: String,
        insertIndex: Int,
        history: RecordingHistory,
        action: String,
        defaults: String,
    ) {
        val input = EditText(this).apply {
            hint = "JSON 动作参数"
            minLines = 5
            maxLines = 12
            gravity = android.view.Gravity.TOP or android.view.Gravity.START
            inputType = android.text.InputType.TYPE_CLASS_TEXT or
                android.text.InputType.TYPE_TEXT_FLAG_MULTI_LINE or
                android.text.InputType.TYPE_TEXT_FLAG_NO_SUGGESTIONS
            textSize = 14f
            setText(defaults)
        }
        AlertDialog.Builder(this)
            .setTitle("插入动作：$action")
            .setMessage("请按动作要求修改参数。坐标使用当前设备屏幕坐标，执行前请检查。")
            .setView(input)
            .setPositiveButton("校验并插入") { _, _ ->
                try {
                    val edited = RecordingScriptEditor.insertStep(
                        source, insertIndex, action, input.text.toString(),
                    )
                    status.text = "已插入动作：$action"
                    history.commit(edited)
                    showRecordingEventPreview(history)
                } catch (error: Throwable) {
                    status.text = "插入动作失败：${error.message}"
                    AlertDialog.Builder(this)
                        .setTitle("动作参数校验失败")
                        .setMessage(error.message ?: "参数不符合动作要求")
                        .setPositiveButton("返回修改") { _, _ ->
                            showRecordingInsertParamsEditor(
                                source, insertIndex, history, action, input.text.toString(),
                            )
                        }
                        .setNegativeButton("返回列表") { _, _ -> showRecordingEventPreview(history) }
                        .setOnCancelListener { showRecordingEventPreview(history) }
                        .show()
                }
            }
            .setNegativeButton("取消") { _, _ -> showRecordingEventPreview(history) }
            .setOnCancelListener { showRecordingEventPreview(history) }
            .show()
    }

    private fun showRecordingParamsEditor(source: String, index: Int, history: RecordingHistory) {
        val paramsInput = try {
            val step = JSONObject(source).getJSONArray("steps").getJSONObject(index)
            (step.optJSONObject("params") ?: JSONObject()).toString(2)
        } catch (error: Throwable) {
            status.text = "读取动作参数失败：${error.message}"
            return
        }
        val input = EditText(this).apply {
            hint = "JSON 动作参数"
            minLines = 5
            maxLines = 12
            gravity = android.view.Gravity.TOP or android.view.Gravity.START
            inputType = android.text.InputType.TYPE_CLASS_TEXT or
                android.text.InputType.TYPE_TEXT_FLAG_MULTI_LINE or
                android.text.InputType.TYPE_TEXT_FLAG_NO_SUGGESTIONS
            textSize = 14f
            setText(paramsInput)
        }
        AlertDialog.Builder(this)
            .setTitle("编辑第 ${index + 1} 项动作参数（JSON）")
            .setMessage("仅允许修改当前动作支持的参数；必填参数和未知参数会自动校验。")
            .setView(input)
            .setPositiveButton("校验并应用") { _, _ ->
                try {
                    val edited = RecordingScriptEditor.updateStepParams(source, index, input.text.toString())
                    status.text = "第 ${index + 1} 项参数已更新"
                    history.commit(edited)
                    showRecordingEventPreview(history)
                } catch (error: Throwable) {
                    status.text = "动作参数无效：${error.message}"
                    AlertDialog.Builder(this)
                        .setTitle("参数校验失败")
                        .setMessage(error.message ?: "参数不符合动作要求")
                        .setPositiveButton("返回修改") { _, _ ->
                            showRecordingParamsEditor(source, index, history)
                        }
                        .setNegativeButton("返回列表") { _, _ -> showRecordingEventPreview(history) }
                        .setOnCancelListener { showRecordingEventPreview(history) }
                        .show()
                }
            }
            .setNegativeButton("取消") { _, _ -> showRecordingEventPreview(history) }
            .setOnCancelListener { showRecordingEventPreview(history) }
            .show()
    }

    private fun showRecordingWaitEditor(source: String, index: Int, history: RecordingHistory) {
        val currentSeconds = try {
            JSONObject(source).getJSONArray("steps")
                .getJSONObject(index).getJSONObject("params").getDouble("seconds")
        } catch (error: Throwable) {
            status.text = "读取等待时间失败：${error.message}"
            return
        }
        val input = EditText(this).apply {
            hint = "等待秒数（0～86400）"
            inputType = android.text.InputType.TYPE_CLASS_NUMBER or
                android.text.InputType.TYPE_NUMBER_FLAG_DECIMAL
            setSingleLine(true)
            setText(currentSeconds.toString())
        }
        AlertDialog.Builder(this)
            .setTitle("调整第 ${index + 1} 项等待时间")
            .setView(input)
            .setPositiveButton("保存") { _, _ ->
                try {
                    val seconds = input.text.toString().trim().toDouble()
                    val edited = RecordingScriptEditor.updateWaitSeconds(source, index, seconds)
                    status.text = "等待时间已更新"
                    history.commit(edited)
                    showRecordingEventPreview(history)
                } catch (error: Throwable) {
                    status.text = "等待时间无效：${error.message}"
                    showRecordingEventPreview(history)
                }
            }
            .setNegativeButton("取消") { _, _ -> showRecordingEventPreview(history) }
            .setOnCancelListener { showRecordingEventPreview(history) }
            .show()
    }

    private fun decodePreviewFrame(bytes: ByteArray): Bitmap {
        val bounds = BitmapFactory.Options().apply { inJustDecodeBounds = true }
        BitmapFactory.decodeByteArray(bytes, 0, bytes.size, bounds)
        AndroidPreviewFrameContract.requireDimensions(bounds.outWidth, bounds.outHeight, bounds.outMimeType)
        val bitmap = BitmapFactory.decodeByteArray(bytes, 0, bytes.size)
            ?: throw IllegalArgumentException("实时预览 JPEG 实际解码失败")
        if (bitmap.width != bounds.outWidth || bitmap.height != bounds.outHeight) {
            bitmap.recycle()
            throw IllegalArgumentException("实时预览 JPEG 实际尺寸与元数据不一致")
        }
        return bitmap
    }

    private fun recyclePreviewBitmap(bitmap: Bitmap) {
        if (!bitmap.isRecycled) bitmap.recycle()
    }

    /** Detach the previous drawable before releasing its backing pixel buffer. */
    private fun showPreviewBitmap(bitmap: Bitmap) {
        previewImage.setImageBitmap(bitmap)
        displayedPreviewFrame.replace(bitmap)?.let(::recyclePreviewBitmap)
    }

    private fun clearPreviewBitmap() {
        if (::previewImage.isInitialized) previewImage.setImageDrawable(null)
        displayedPreviewFrame.clear()?.let(::recyclePreviewBitmap)
    }

    private fun stopPreviewSession(clearImage: Boolean) {
        previewSession?.let { previewFrames.finish(it) }
        if (clearImage) clearPreviewBitmap()
        if (screenStreaming) {
            coordinator.cancelScreenStream()
            if (::streamButton.isInitialized) {
                streamButton.isEnabled = false
                streamButton.text = "正在停止实时预览……"
            }
        }
    }

    private fun finishPreviewSession(session: Long, message: String) {
        if (previewSession != session) return
        previewSession = null
        screenStreaming = false
        clearPreviewBitmap()
        streamButton.isEnabled = true
        streamButton.text = "开始实时屏幕预览"
        status.text = message
    }

    private fun postUi(action: () -> Unit) {
        mainHandler.post {
            if (!activityDestroyed && !isFinishing) {
                action()
            }
        }
    }

    override fun onCreate(savedInstanceState: Bundle?) {
        super.onCreate(savedInstanceState)
        // Resolve one process-scoped coordinator. Activity recreation and the
        // foreground service must never create competing Python runtimes.
        coordinator = PythonTaskCoordinatorOwner.acquire(
            applicationContext,
            lastNonConfigurationInstance as? PythonTaskCoordinator,
        )
        try {
            val stores = AndroidEditorStores.open(filesDir)
            scriptStore = stores.scripts
            projectStore = stores.projects
            projectDraftStore = stores.drafts
        } catch (error: Exception) {
            showBlockedEditorStartup(error, savedInstanceState)
            return
        }

        val content = LinearLayout(this).apply {
            orientation = LinearLayout.VERTICAL
            setPadding(32, 40, 32, 24)
        }
        val heading = TextView(this).apply {
            text = "Mobibot Android Runtime"
            textSize = 22f
        }
        status = TextView(this).apply {
            text = "等待检测 Python 运行时"
            textSize = 14f
            setPadding(0, 24, 0, 24)
        }
        accessibilityStatus = TextView(this).apply {
            text = "无障碍服务：尚未连接"
            textSize = 14f
            setPadding(0, 8, 0, 8)
        }
        val accessibilityButton = Button(this).apply {
            text = "开启无障碍服务"
            setOnClickListener {
                startActivity(Intent(Settings.ACTION_ACCESSIBILITY_SETTINGS))
            }
        }
        runtimeButton = Button(this).apply {
            text = "检测 Python 运行时"
            setOnClickListener {
                isEnabled = false
                status.text = "正在启动嵌入式 Python……"
                coordinator.inspectRuntime(
                    onResult = { result ->
                        postUi {
                            status.text = "Python 运行时正常：\n$result"
                            runtimeButton.isEnabled = true
                        }
                    },
                    onError = { error ->
                        postUi {
                            status.text = "Python 启动失败：${error.message}"
                            runtimeButton.isEnabled = true
                        }
                    },
                )
            }
        }
        deviceButton = Button(this).apply {
            text = "连接 Android 原生设备"
            setOnClickListener {
                isEnabled = false
                status.text = "正在通过 Python Phone 检查 Android 原生设备……"
                coordinator.inspectAndroidDevice(
                    onResult = { result ->
                        postUi {
                            status.text = "Android 原生设备已连接：\n$result"
                            deviceButton.isEnabled = true
                        }
                    },
                    onError = { error ->
                        postUi {
                            status.text = "Android 设备连接失败：${error.message}"
                            deviceButton.isEnabled = true
                        }
                    },
                )
            }
        }
        capturePermissionButton = Button(this).apply {
            text = "申请屏幕采集授权"
            setOnClickListener {
                if (MediaProjectionCaptureService.isRunning()) {
                    status.text = "屏幕采集已经运行，无需重复授权"
                } else {
                    if (!screenConsent.begin(screenCaptureRequestCode)) {
                        status.text = "屏幕采集授权请求仍在等待处理"
                        return@setOnClickListener
                    }
                    try {
                        val manager = getSystemService(MEDIA_PROJECTION_SERVICE) as MediaProjectionManager
                        startActivityForResult(manager.createScreenCaptureIntent(), screenCaptureRequestCode)
                    } catch (error: Exception) {
                        screenConsent.consume(screenCaptureRequestCode)
                        status.text = "申请屏幕采集授权失败：${error.message}"
                    }
                }
            }
        }
        screenshotTestButton = Button(this).apply {
            text = "测试屏幕截图"
            setOnClickListener {
                isEnabled = false
                status.text = "正在通过 Python Phone 获取屏幕 PNG……"
                coordinator.captureScreen(
                    onResult = { result ->
                        postUi {
                            status.text = "屏幕截图成功：\n$result"
                            screenshotTestButton.isEnabled = true
                        }
                    },
                    onError = { error ->
                        postUi {
                            status.text = "屏幕截图失败：${error.message}"
                            screenshotTestButton.isEnabled = true
                        }
                    },
                )
            }
        }
        ocrButton = Button(this).apply {
            text = "识别屏幕文字（中文/英文）"
            setOnClickListener {
                if (!MediaProjectionCaptureService.isRunning()) {
                    status.text = "请先申请并确认 Android 系统屏幕采集授权"
                    return@setOnClickListener
                }
                isEnabled = false
                status.text = "正在使用设备端 ML Kit 识别屏幕文字……"
                coordinator.recognizeScreenText(
                    language = "zh",
                    maxResults = 100,
                    onResult = { result ->
                        postUi {
                            status.text = "屏幕文字识别完成：\n$result"
                            ocrButton.isEnabled = true
                        }
                    },
                    onError = { error ->
                        postUi {
                            status.text = "屏幕文字识别失败：${error.message}"
                            ocrButton.isEnabled = true
                        }
                    },
                )
            }
        }
        ocrTapInput = EditText(this).apply {
            hint = "输入要点击的屏幕文字（必须唯一）"
            setSingleLine(true)
            textSize = 16f
        }
        ocrTapButton = Button(this).apply {
            text = "识别并点击唯一文字"
            setOnClickListener {
                val target = ocrTapInput.text.toString().trim()
                if (target.isEmpty()) {
                    status.text = "请先输入要点击的屏幕文字"
                    return@setOnClickListener
                }
                if (!MediaProjectionCaptureService.isRunning()) {
                    status.text = "请先申请并确认 Android 系统屏幕采集授权"
                    return@setOnClickListener
                }
                if (!MobibotAccessibilityService.isConnected()) {
                    status.text = "请先在系统设置中开启 Mobibot 无障碍服务"
                    return@setOnClickListener
                }
                isEnabled = false
                status.text = "正在识别“$target”，确认页面未变化后执行点击……"
                coordinator.tapScreenText(
                    target = target,
                    exact = true,
                    onResult = { result ->
                        postUi {
                            status.text = "文字点击执行结果：\n$result"
                            ocrTapButton.isEnabled = true
                        }
                    },
                    onError = { error ->
                        postUi {
                            status.text = "文字点击失败：${error.message}"
                            ocrTapButton.isEnabled = true
                        }
                    },
                )
            }
        }
        captureStopButton = Button(this).apply {
            text = "停止屏幕采集"
            setOnClickListener {
                stopPreviewSession(clearImage = true)
                MediaProjectionCaptureService.stop(applicationContext)
                status.text = "已请求停止屏幕采集，系统投屏授权将随服务释放"
            }
        }
        previewImage = ImageView(this).apply {
            adjustViewBounds = true
            scaleType = ImageView.ScaleType.FIT_CENTER
            setBackgroundColor(Color.DKGRAY)
            maxHeight = (resources.displayMetrics.density * 420).toInt()
            contentDescription = "Android 实时屏幕预览"
        }
        streamButton = Button(this).apply {
            text = "开始实时屏幕预览"
            setOnClickListener {
                if (screenStreaming) {
                    stopPreviewSession(clearImage = true)
                    status.text = "已发送实时预览停止请求"
                } else if (!MediaProjectionCaptureService.isRunning()) {
                    status.text = "请先申请并确认 Android 系统屏幕采集授权"
                } else {
                    val session = previewFrames.begin()
                    previewSession = session
                    screenStreaming = true
                    isEnabled = true
                    text = "正在启动实时预览……"
                    status.text = "正在启动实时预览（最高 3 FPS）"
                    coordinator.runScreenStream(
                        fps = 3,
                        onFrame = frameCallback@{ encoded ->
                            if (!previewFrames.isActive(session)) return@frameCallback
                            val expected = AndroidPreviewFrameContract.decodedLength(encoded)
                            val bytes = Base64.decode(encoded, Base64.NO_WRAP)
                            AndroidPreviewFrameContract.requireJpeg(bytes, expected)
                            val bitmap = decodePreviewFrame(bytes)
                            if (previewFrames.offer(session, bitmap)) {
                                postUi {
                                    val latest = previewFrames.take(session) ?: return@postUi
                                    if (previewSession != session || !screenStreaming || !previewFrames.isActive(session)) {
                                        if (!latest.isRecycled) latest.recycle()
                                        return@postUi
                                    }
                                    showPreviewBitmap(latest)
                                    streamButton.isEnabled = true
                                    streamButton.text = "停止实时屏幕预览"
                                    status.text = "实时预览运行中（3 FPS 上限）"
                                }
                            }
                        },
                        onCompleted = { result ->
                            previewFrames.finish(session)
                            postUi { finishPreviewSession(session, "实时预览已停止：\n$result") }
                        },
                        onError = { error ->
                            previewFrames.finish(session)
                            postUi { finishPreviewSession(session, "实时预览失败：${error.message}") }
                        },
                    )
                }
            }
        }
        val recordingLabel = TextView(this).apply {
            text = "操作录制器"
            textSize = 18f
            setPadding(0, 24, 0, 8)
        }
        val recordingHint = TextView(this).apply {
            text = "录制通过 Mobibot Phone API 执行的操作；开始录制后运行脚本，停止后可将结果载入编辑器。不会监听其他应用中的任意手指触摸。"
            textSize = 13f
            setPadding(0, 0, 0, 8)
        }
        val semanticRecordingStatus = TextView(this).apply {
            text = "无障碍语义录制：未开始"
            textSize = 14f
            setPadding(0, 8, 0, 8)
        }
        var stopSemanticRecordingButton: Button? = null
        lateinit var startSemanticRecordingButton: Button
        startSemanticRecordingButton = Button(this).apply {
            text = "开始无障碍语义录制"
            setOnClickListener {
                if (!MobibotAccessibilityService.isConnected()) {
                    semanticRecordingStatus.text = "请先在系统设置中启用 Mobibot 无障碍服务"
                    return@setOnClickListener
                }
                isEnabled = false
                semanticRecordingStatus.text = "正在开启语义事件录制……"
                coordinator.startSemanticEventRecording(
                    onResult = { result ->
                        postUi {
                            semanticRecordingStatus.text = "无障碍语义录制中（仅控件点击/滚动语义，不是原始手指坐标）"
                            startSemanticRecordingButton.isEnabled = false
                            stopSemanticRecordingButton?.isEnabled = true
                        }
                    },
                    onError = { error ->
                        postUi {
                            semanticRecordingStatus.text = "启动语义录制失败：${error.message}"
                            startSemanticRecordingButton.isEnabled = true
                        }
                    },
                )
            }
        }
        stopSemanticRecordingButton = Button(this).apply {
            text = "停止并查看语义事件"
            isEnabled = false
            setOnClickListener {
                isEnabled = false
                semanticRecordingStatus.text = "正在停止并整理语义事件……"
                sharing?.close()
                coordinator.stopSemanticEventRecording(
                    onResult = { payload ->
                        postUi {
                            startSemanticRecordingButton.isEnabled = true
                            stopSemanticRecordingButton?.isEnabled = false
                            try {
                                val document = JSONObject(payload)
                                val events = document.getJSONArray("events")
                                val dropped = document.optInt("dropped_events", 0)
                                val labels = (0 until events.length()).map { index ->
                                    val event = events.getJSONObject(index)
                                    val bounds = event.optJSONObject("view_bounds")
                                    val location = if (bounds != null) {
                                        "边界 ${bounds.optInt("left")},${bounds.optInt("top")}–${bounds.optInt("right")},${bounds.optInt("bottom")}"
                                    } else {
                                        "无坐标"
                                    }
                                    "${index + 1}. ${event.optString("action")} · ${event.optString("package_name")} · $location"
                                }.toTypedArray()
                                val sessionId = document.optString("session_id", "未知")
                                val stopReason = when (document.optString("stop_reason")) {
                                    "screen_configuration_changed" -> "屏幕方向/尺寸变化，已自动停止以防坐标混用"
                                    "accessibility_service_revoked" -> "无障碍服务已断开或授权已撤销"
                                    "screen_size_unavailable" -> "无法继续获取屏幕尺寸"
                                    "activity_destroyed" -> "录制页面已关闭，已停止录制"
                                    else -> "用户停止"
                                }
                                semanticRecordingStatus.text =
                                    "语义录制已停止：${events.length()} 条，丢弃 ${dropped} 条；${stopReason}；会话 ${sessionId.take(8)}"
                                AlertDialog.Builder(this@MainActivity)
                                    .setTitle("无障碍语义事件（${events.length()} 条）")
                                    .setItems(labels) { _, index ->
                                        val event = events.getJSONObject(index)
                                        AlertDialog.Builder(this@MainActivity)
                                            .setTitle("事件 ${index + 1}")
                                            .setMessage(event.toString(2))
                                            .setPositiveButton("关闭", null)
                                            .show()
                                    }
                                    .setPositiveButton("关闭", null)
                                    .show()
                            } catch (error: Throwable) {
                                semanticRecordingStatus.text = "语义事件解析失败：${error.message}"
                            }
                        }
                    },
                    onError = { error ->
                        postUi {
                            semanticRecordingStatus.text = "停止语义录制失败：${error.message}"
                            stopSemanticRecordingButton?.isEnabled = true
                        }
                    },
                )
            }
        }
        val recordingNameInput = EditText(this).apply {
            hint = "录制脚本名称"
            setSingleLine(true)
            setText("手机操作录制")
            textSize = 16f
        }
        val recordingStatus = TextView(this).apply {
            text = "正在核对录制状态（旧录制可能仍在进行）"
            textSize = 14f
            setPadding(0, 8, 0, 8)
        }
        recordingStatusView = recordingStatus
        startRecordingButton = Button(this).apply {
            text = "开始录制"
            isEnabled = false
            setOnClickListener {
                isEnabled = false
                recordingStatus.text = "正在启动录制器……"
                retiredRecordingButton?.isEnabled = false
                coordinator.startRecording(
                    onResult = { session ->
                        postUi {
                            recordingStatus.text = "录制中：$session"
                            pauseRecordingButton?.isEnabled = true
                            resumeRecordingButton?.isEnabled = false
                            stopRecordingButton?.isEnabled = true
                            startRecordingButton?.isEnabled = false
                        }
                    },
                    onError = { error ->
                        postUi {
                            refreshRecordingControls("启动录制失败：${error.message}")
                        }
                    },
                )
            }
        }
        pauseRecordingButton = Button(this).apply {
            text = "暂停录制"
            isEnabled = false
            setOnClickListener {
                isEnabled = false
                coordinator.pauseRecording(
                    onResult = {
                        postUi {
                            recordingStatus.text = "录制已暂停"
                            resumeRecordingButton?.isEnabled = true
                        }
                    },
                    onError = { error ->
                        postUi {
                            refreshRecordingControls("暂停录制失败：${error.message}")
                        }
                    },
                )
            }
        }
        resumeRecordingButton = Button(this).apply {
            text = "继续录制"
            isEnabled = false
            setOnClickListener {
                isEnabled = false
                coordinator.resumeRecording(
                    onResult = {
                        postUi {
                            recordingStatus.text = "录制中"
                            pauseRecordingButton?.isEnabled = true
                        }
                    },
                    onError = { error ->
                        postUi {
                            refreshRecordingControls("继续录制失败：${error.message}")
                        }
                    },
                )
            }
        }
        stopRecordingButton = Button(this).apply {
            text = "停止／查看录制结果"
            isEnabled = false
            setOnClickListener {
                if (!recordingStateKnown) {
                    refreshRecordingControls()
                    return@setOnClickListener
                }
                pendingRecordingHistory?.let { history ->
                    showRecordingEventPreview(history)
                    return@setOnClickListener
                }
                isEnabled = false
                recordingStatus.text = "正在生成录制脚本……"
                val name = recordingNameInput.text.toString().trim().ifBlank { "手机操作录制" }
                coordinator.stopRecording(
                    name = name,
                    onResult = { payload ->
                        postUi {
                            try {
                                val report = AndroidRecordingReviewReport.parse(payload)
                                val history = RecordingHistory(report.name, report.scriptJson, report.sessionId, report.stopReason)
                                pendingRecordingHistory = history
                                recordingStatus.text = report.stopReason ?: "录制已停止，请确认录制结果"
                                startRecordingButton?.isEnabled = false
                                pauseRecordingButton?.isEnabled = false
                                resumeRecordingButton?.isEnabled = false
                                stopRecordingButton?.text = "查看待确认录制结果"
                                stopRecordingButton?.isEnabled = true
                                showRecordingEventPreview(history)
                            } catch (error: Throwable) {
                                refreshRecordingControls("录制结果解析失败，已保留原结果：${error.message}")
                            }
                        }
                    },
                    onError = { error ->
                        postUi {
                            refreshRecordingControls("停止录制失败：${error.message}")
                        }
                    },
                )
            }
        }

        retiredRecordingButton = Button(this).apply {
            text = "查看中断录制"
            isEnabled = false
            setOnClickListener { openRetiredRecordingPicker() }
        }

        val scriptLabel = TextView(this).apply {
            text = "Python 自动化脚本（JSON）"
            textSize = 16f
            setPadding(0, 20, 0, 8)
        }
        scriptInput = EditText(this).apply {
            hint = "在此编辑 Mobibot JSON 脚本"
            setText(
                """{
  "version": 1,
  "name": "我的第一个脚本",
  "steps": [
    {"action": "wait", "params": {"seconds": 0.5}}
  ]
}""".trimIndent()
            )
            minLines = 7
            maxLines = 14
            gravity = android.view.Gravity.TOP or android.view.Gravity.START
            inputType = android.text.InputType.TYPE_CLASS_TEXT or
                android.text.InputType.TYPE_TEXT_FLAG_MULTI_LINE or
                android.text.InputType.TYPE_TEXT_FLAG_NO_SUGGESTIONS
            textSize = 14f
        }
        scriptNameInput = EditText(this).apply {
            hint = "脚本名称（中文、英文、数字、下划线）"
            setSingleLine(true)
            textSize = 16f
        }
        markStandaloneEditorBaseline()
        val saveScriptButton = Button(this).apply {
            text = "保存脚本到手机"
            setOnClickListener {
                try {
                    val source = scriptInput.text.toString()
                    saveScriptWithConfirmation(scriptNameInput.text.toString(), source, fromEditor = true) { saved ->
                        standaloneStoredIdentity = saved.script.name to saved.sha256
                        activeProject = activeProject
                            ?.copy(scriptName = saved.script.name, scriptContent = saved.content)
                        activeProjectAssetsDirty = activeProject != null
                        val draftNote = if (activeProject == null) {
                            scriptNameInput.setText(saved.script.name)
                            markStandaloneEditorBaseline()
                            resolveRetainedEditorDraft()
                        } else ""
                        status.text = "脚本已保存：${saved.script.name}$draftNote"
                    }
                } catch (error: Throwable) {
                    status.text = "保存脚本失败：${error.message}"
                }
            }
        }
        val openScriptButton = Button(this).apply {
            text = "打开已保存脚本"
            setOnClickListener {
                val scripts = try {
                    scriptStore.list()
                } catch (error: Exception) {
                    status.text = "读取脚本列表失败：${error.message}"
                    return@setOnClickListener
                }
                if (scripts.isEmpty()) {
                    status.text = "手机中还没有已保存的脚本"
                } else {
                    val names = scripts.map { it.name }.toTypedArray()
                    AlertDialog.Builder(this@MainActivity)
                        .setTitle("选择要打开的脚本")
                        .setItems(names) { _, index ->
                            val selected = try {
                                scriptStore.loadSnapshot(scripts[index].name)
                            } catch (error: Throwable) {
                                status.text = "读取所选脚本失败：${error.message}"
                                return@setItems
                            }
                            confirmDiscardUnsavedProject {
                                try {
                                    val current = scriptStore.loadSnapshot(selected.script.name)
                                    if (current.sha256 != selected.sha256) {
                                        throw IllegalStateException("脚本已被替换，请重新选择")
                                    }
                                    scriptInput.setText(current.content)
                                    scriptNameInput.setText(current.script.name)
                                    resetAssetEditorScope()
                                    activeProject = null
                                    activeProjectStoredIdentity = null
                                    activeProjectAssetsDirty = false
                                    standaloneStoredIdentity = current.script.name to current.sha256
                                    markStandaloneEditorBaseline()
                                    status.text = "已打开脚本：${current.script.name}${resolveRetainedEditorDraft()}"
                                } catch (error: Throwable) {
                                    status.text = "打开脚本失败：${error.message}"
                                }
                            }
                        }
                        .setNegativeButton("取消", null)
                        .show()
                }
            }
        }
        val deleteScriptButton = Button(this).apply {
            text = "删除已保存脚本"
            setOnClickListener {
                val scripts = try {
                    scriptStore.list()
                } catch (error: Exception) {
                    status.text = "读取脚本列表失败：${error.message}"
                    return@setOnClickListener
                }
                if (scripts.isEmpty()) {
                    status.text = "没有可删除的脚本"
                } else {
                    val names = scripts.map { it.name }.toTypedArray()
                    AlertDialog.Builder(this@MainActivity)
                        .setTitle("选择要删除的脚本")
                        .setItems(names) { _, index ->
                            val selected = try {
                                scriptStore.loadSnapshot(scripts[index].name)
                            } catch (error: Throwable) {
                                status.text = "读取待删除脚本失败：${error.message}"
                                return@setItems
                            }
                            AlertDialog.Builder(this@MainActivity)
                                .setMessage("确定删除脚本“${selected.script.name}”吗？此操作不可撤销，当前编辑器内容不受影响。")
                                .setPositiveButton("删除") { _, _ ->
                                    try {
                                        if (scriptStore.deleteExpected(selected.script.name, selected.sha256)) {
                                            if (standaloneStoredIdentity?.first == selected.script.name) {
                                                standaloneStoredIdentity = null
                                            }
                                            if (activeProject == null && standaloneBaselineName == selected.script.name) {
                                                // Editor content still exists, but its previously saved copy is gone.
                                                standaloneBaselineName = ""
                                                standaloneBaselineScript = ""
                                            }
                                            status.text = "已删除磁盘脚本：${selected.script.name}，编辑器内容保持不变"
                                        } else {
                                            status.text = "脚本已变化或无法删除，请重新选择"
                                        }
                                    } catch (error: Throwable) {
                                        status.text = "删除脚本失败：${error.message}"
                                    }
                                }
                                .setNegativeButton("取消", null)
                                .show()
                        }
                        .setNegativeButton("取消", null)
                        .show()
                }
            }
        }

        val importScriptButton = Button(this).apply {
            text = "从文件导入脚本"
            setOnClickListener {
                try {
                    pendingScriptImportScope = currentDocumentImportScope()
                    val intent = Intent(Intent.ACTION_OPEN_DOCUMENT).apply {
                        addCategory(Intent.CATEGORY_OPENABLE)
                        type = "application/json"
                    }
                    startActivityForResult(intent, REQUEST_IMPORT_SCRIPT)
                } catch (error: Throwable) {
                    pendingScriptImportScope = null
                    status.text = "无法打开脚本选择器：${error.message}"
                }
            }
        }
        val exportScriptButton = Button(this).apply {
            text = "导出当前脚本到文件"
            setOnClickListener {
                val source = scriptInput.text.toString()
                if (source.isBlank()) {
                    status.text = "当前脚本内容为空，无法导出"
                    return@setOnClickListener
                }
                pendingExportContent = source
                val safeName = scriptNameInput.text.toString().trim()
                    .takeIf { it.matches(Regex("^[\\u4e00-\\u9fffA-Za-z0-9_-]{1,40}$")) }
                    ?: "mobibot_script"
                val intent = Intent(Intent.ACTION_CREATE_DOCUMENT).apply {
                    addCategory(Intent.CATEGORY_OPENABLE)
                    type = "application/json"
                    putExtra(Intent.EXTRA_TITLE, "$safeName.json")
                }
                startActivityForResult(intent, REQUEST_EXPORT_SCRIPT)
            }
        }

        val saveProjectButton = Button(this).apply {
            text = "保存完整项目到手机"
            setOnClickListener {
                try {
                    val project = currentProjectBundle()
                    saveProjectWithConfirmation(project, fromEditor = true) { saved ->
                        markSavedProject(saved)
                        status.text = "完整项目已保存：${saved.stored.name}（资源 ${saved.project.assets.size} 项）${resolveRetainedEditorDraft()}"
                    }
                } catch (error: Throwable) {
                    status.text = "保存完整项目失败：${error.message}"
                }
            }
        }
        val openProjectButton = Button(this).apply {
            text = "打开已保存项目"
            setOnClickListener {
                val projects = try {
                    projectStore.list()
                } catch (error: Exception) {
                    status.text = "读取项目列表失败：${error.message}"
                    return@setOnClickListener
                }
                if (projects.isEmpty()) {
                    status.text = "手机中还没有已保存的完整项目"
                } else {
                    val names = projects.map { it.name }.toTypedArray()
                    AlertDialog.Builder(this@MainActivity)
                        .setTitle("选择要打开的完整项目")
                        .setItems(names) { _, index ->
                            val selected = try {
                                projectStore.loadSnapshot(projects[index].name)
                            } catch (error: Throwable) {
                                status.text = "读取所选项目失败：${error.message}"
                                return@setItems
                            }
                            confirmDiscardUnsavedProject {
                                try {
                                    val current = projectStore.loadSnapshot(selected.stored.name)
                                    if (current.sha256 != selected.sha256) {
                                        throw IllegalStateException("项目已被替换，请重新选择")
                                    }
                                    applyProject(current.project, current.stored.name to current.sha256)
                                    status.text = "已打开项目：${current.stored.name}（资源 ${current.project.assets.size} 项）${resolveRetainedEditorDraft()}"
                                } catch (error: Throwable) {
                                    status.text = "打开项目失败：${error.message}"
                                }
                            }
                        }
                        .setNegativeButton("取消", null)
                        .show()
                }
            }
        }
        val deleteProjectButton = Button(this).apply {
            text = "删除已保存项目"
            setOnClickListener {
                val projects = try {
                    projectStore.list()
                } catch (error: Exception) {
                    status.text = "读取项目列表失败：${error.message}"
                    return@setOnClickListener
                }
                if (projects.isEmpty()) {
                    status.text = "没有可删除的完整项目"
                } else {
                    val names = projects.map { it.name }.toTypedArray()
                    AlertDialog.Builder(this@MainActivity)
                        .setTitle("选择要删除的完整项目")
                        .setItems(names) { _, index ->
                            val selected = try {
                                projectStore.loadSnapshot(projects[index].name)
                            } catch (error: Throwable) {
                                status.text = "读取待删除项目失败：${error.message}"
                                return@setItems
                            }
                            AlertDialog.Builder(this@MainActivity)
                                .setMessage("确定删除项目“${selected.stored.name}”吗？此操作不会清空当前编辑内容。")
                                .setPositiveButton("删除") { _, _ ->
                                    try {
                                        if (!projectStore.deleteExpected(selected.stored.name, selected.sha256)) {
                                            throw IllegalStateException("项目已变化或无法删除，请重新选择")
                                        }
                                        if (activeProject?.scriptName == selected.stored.name ||
                                            activeProjectStoredIdentity?.first == selected.stored.name
                                        ) {
                                            activeProjectStoredIdentity = null
                                            activeProjectAssetsDirty = true
                                        }
                                        status.text = "已删除磁盘项目：${selected.stored.name}，编辑器内容保持不变"
                                    } catch (error: Throwable) {
                                        status.text = "删除项目失败：${error.message}"
                                    }
                                }
                                .setNegativeButton("取消", null)
                                .show()
                        }
                        .setNegativeButton("取消", null)
                        .show()
                }
            }
        }
        val importProjectButton = Button(this).apply {
            text = "从 ZIP 导入完整项目"
            setOnClickListener {
                try {
                    pendingProjectImportScope = currentDocumentImportScope()
                    val intent = Intent(Intent.ACTION_OPEN_DOCUMENT).apply {
                        addCategory(Intent.CATEGORY_OPENABLE)
                        type = "application/zip"
                    }
                    startActivityForResult(intent, REQUEST_IMPORT_PROJECT)
                } catch (error: Throwable) {
                    pendingProjectImportScope = null
                    status.text = "无法打开项目选择器：${error.message}"
                }
            }
        }
        val addProjectAssetButton = Button(this).apply {
            text = "导入项目图片资源"
            setOnClickListener {
                try {
                    val scope = currentAssetEditorScope()
                    val intent = Intent(Intent.ACTION_OPEN_DOCUMENT).apply {
                        addCategory(Intent.CATEGORY_OPENABLE)
                        type = "image/*"
                    }
                    pendingAssetImportScope = scope
                    startActivityForResult(intent, REQUEST_IMPORT_PROJECT_ASSET)
                } catch (error: Throwable) {
                    pendingAssetImportScope = null
                    status.text = "无法打开项目资源选择器：${error.message}"
                }
            }
        }
        val viewProjectAssetsButton = Button(this).apply {
            text = "查看/管理项目资源"
            setOnClickListener { showProjectAssets() }
        }
        val exportProjectButton = Button(this).apply {
            text = "导出完整项目 ZIP"
            setOnClickListener {
                try {
                    val project = currentProjectBundle()
                    pendingExportProject = project
                    val intent = Intent(Intent.ACTION_CREATE_DOCUMENT).apply {
                        addCategory(Intent.CATEGORY_OPENABLE)
                        type = "application/zip"
                        putExtra(Intent.EXTRA_TITLE, "${project.scriptName}.mobiproj")
                    }
                    startActivityForResult(intent, REQUEST_EXPORT_PROJECT)
                } catch (error: Throwable) {
                    status.text = "准备项目导出失败：${error.message}"
                }
            }
        }

        runButton = Button(this).apply {
            text = "运行当前 Python 脚本"
            setOnClickListener {
                coordinator.peekRecoveredTask()?.let { recovered ->
                    showInterruptedTaskReview(recovered)
                    return@setOnClickListener
                }
                val source = scriptInput.text.toString()
                if (source.isBlank()) {
                    status.text = "脚本内容不能为空"
                    return@setOnClickListener
                }
                val appContext = applicationContext
                val prepared = try {
                    AndroidScriptForegroundGuard.prepare(
                        hasActiveTask = coordinator::hasActiveTask,
                        readAssets = this@MainActivity::currentProjectAssetsJson,
                        startForeground = { PythonTaskForegroundService.start(appContext) },
                        stopForeground = { PythonTaskForegroundService.stop(appContext) },
                    )
                } catch (error: Throwable) {
                    status.text = "无法启动脚本：${error.message}"
                    return@setOnClickListener
                }
                isEnabled = false
                cancelButton.isEnabled = true
                pauseScriptButton?.isEnabled = false
                resumeScriptButton?.isEnabled = false
                stepScriptButton?.isEnabled = false
                status.text = "正在校验并执行本机 Python 脚本……"
                val activityReference = WeakReference(this@MainActivity)
                try {
                    coordinator.runScript(
                        scriptJson = source,
                        projectAssetsJson = prepared.assets,
                        scriptName = scriptNameInput.text.toString().trim(),
                        onProgress = { event ->
                            PythonTaskForegroundService.updateProgress(appContext, event)
                            activityReference.get()?.let { activity ->
                                activity.postUi {
                                    val progress = try {
                                        JSONObject(event)
                                    } catch (_: Throwable) {
                                        null
                                    }
                                    val hitBreakpoint = progress?.optString("type") == "breakpoint"
                                    activity.status.text = if (hitBreakpoint) {
                                        activity.resumeScriptButton?.isEnabled = true
                                        activity.stepScriptButton?.isEnabled = true
                                        activity.pauseScriptButton?.isEnabled = false
                                        "命中断点，脚本已暂停：第 ${progress.optInt("index")} 步 / ${progress.optInt("total")} 步（${progress.optString("action")}）"
                                    } else {
                                        activity.pauseScriptButton?.isEnabled = true
                                        "脚本执行进度：\\n$event"
                                    }
                                }
                            }
                        },
                        onCompleted = { outcome ->
                            val notice = AndroidScriptForegroundGuard.finish(prepared) {
                                PythonTaskForegroundService.stop(appContext)
                            }
                            activityReference.get()?.let { activity ->
                                activity.postUi {
                                    activity.status.text = outcome.displayMessage() + notice
                                    activity.runButton.isEnabled = true
                                    activity.cancelButton.isEnabled = false
                                    activity.pauseScriptButton?.isEnabled = false
                                    activity.resumeScriptButton?.isEnabled = false
                                    activity.stepScriptButton?.isEnabled = false
                                    activity.refreshRecordingControls()
                                }
                            }
                        },
                        onError = { error ->
                            val notice = AndroidScriptForegroundGuard.finish(prepared) {
                                PythonTaskForegroundService.stop(appContext)
                            }
                            activityReference.get()?.let { activity ->
                                activity.postUi {
                                    activity.status.text = "脚本执行失败：${error.message}" + notice
                                    activity.runButton.isEnabled = true
                                    activity.cancelButton.isEnabled = false
                                    activity.pauseScriptButton?.isEnabled = false
                                    activity.resumeScriptButton?.isEnabled = false
                                    activity.stepScriptButton?.isEnabled = false
                                    activity.refreshRecordingControls()
                                }
                            }
                        },
                    )
                } catch (error: Throwable) {
                    val notice = AndroidScriptForegroundGuard.finish(prepared) {
                        PythonTaskForegroundService.stop(appContext)
                    }
                    status.text = "无法启动脚本：${error.message}" + notice
                    isEnabled = true
                    cancelButton.isEnabled = false
                    pauseScriptButton?.isEnabled = false
                    resumeScriptButton?.isEnabled = false
                    stepScriptButton?.isEnabled = false
                }
            }
        }
        val breakpointButton = Button(this).apply {
            text = "设置脚本断点"
            setOnClickListener {
                val steps = try {
                    RecordingScriptEditor.describe(scriptInput.text.toString())
                } catch (error: Throwable) {
                    status.text = "无法读取脚本步骤：${error.message}"
                    return@setOnClickListener
                }
                if (steps.isEmpty()) {
                    status.text = "当前脚本没有可设置断点的步骤"
                    return@setOnClickListener
                }
                val labels = steps.map {
                    "${it.index + 1}. ${it.action}  ${it.description}"
                }.toTypedArray()
                AlertDialog.Builder(this@MainActivity)
                    .setTitle("选择要切换断点的步骤")
                    .setItems(labels) { _, index ->
                        coordinator.controlScript(
                            action = "toggle_breakpoint",
                            stepIndex = index,
                            onResult = { result ->
                                postUi { status.text = "断点设置结果：\\n$result" }
                            },
                            onError = { error ->
                                postUi { status.text = "设置断点失败：${error.message}" }
                            },
                        )
                    }
                    .setNegativeButton("取消", null)
                    .show()
            }
        }
        pauseScriptButton = Button(this).apply {
            text = "暂停脚本"
            isEnabled = false
            setOnClickListener {
                isEnabled = false
                coordinator.controlScript(
                    action = "pause",
                    onResult = { result ->
                        postUi {
                            status.text = "脚本已请求暂停：\\n$result"
                            resumeScriptButton?.isEnabled = true
                            stepScriptButton?.isEnabled = true
                        }
                    },
                    onError = { error ->
                        postUi {
                            status.text = "暂停脚本失败：${error.message}"
                            pauseScriptButton?.isEnabled = true
                        }
                    },
                )
            }
        }
        resumeScriptButton = Button(this).apply {
            text = "继续运行脚本"
            isEnabled = false
            setOnClickListener {
                isEnabled = false
                coordinator.controlScript(
                    action = "resume",
                    onResult = { result ->
                        postUi {
                            status.text = "脚本已继续：\\n$result"
                            pauseScriptButton?.isEnabled = true
                            stepScriptButton?.isEnabled = false
                        }
                    },
                    onError = { error ->
                        postUi {
                            status.text = "继续脚本失败：${error.message}"
                            resumeScriptButton?.isEnabled = true
                        }
                    },
                )
            }
        }
        stepScriptButton = Button(this).apply {
            text = "单步执行"
            isEnabled = false
            setOnClickListener {
                isEnabled = false
                coordinator.controlScript(
                    action = "step",
                    onResult = { result ->
                        postUi {
                            status.text = "已放行一个脚本步骤：\\n$result"
                            stepScriptButton?.isEnabled = true
                            resumeScriptButton?.isEnabled = true
                        }
                    },
                    onError = { error ->
                        postUi {
                            status.text = "单步执行失败：${error.message}"
                            stepScriptButton?.isEnabled = true
                        }
                    },
                )
            }
        }
        cancelButton = Button(this).apply {
            text = "取消任务"
            isEnabled = false
            setOnClickListener {
                coordinator.cancelActive()
                status.text = "已发送取消请求，等待 Python 安全检查点……"
                isEnabled = false
            }
        }

        content.addView(heading)
        content.addView(status)
        content.addView(accessibilityStatus)
        content.addView(accessibilityButton)
        content.addView(runtimeButton)
        content.addView(deviceButton)
        content.addView(capturePermissionButton)
        content.addView(screenshotTestButton)
        content.addView(ocrButton)
        content.addView(ocrTapInput)
        content.addView(ocrTapButton)
        content.addView(captureStopButton)
        content.addView(streamButton)
        content.addView(previewImage)
        content.addView(recordingLabel)
        content.addView(recordingHint)
        content.addView(semanticRecordingStatus)
        content.addView(startSemanticRecordingButton)
        content.addView(stopSemanticRecordingButton)
        content.addView(Button(this).apply {
            val prompt = "允许 ADB 桌面读取本次录制（含已录包名、控件范围和滚动信息）"
            text = prompt
            setOnClickListener {
                val current = sharing
                if (current != null) {
                    current.close()
                    sharing = null
                    text = prompt
                } else {
                    try {
                        val channel = com.mobibot.android.accessibility.SemanticSocket()
                        sharing = channel
                        text = "一次性配对码 ${channel.code}（60 秒内连接）· 点击停止共享"
                        channel.start {
                            postUi {
                                if (sharing === channel) {
                                    sharing = null
                                    text = prompt
                                }
                            }
                        }
                    } catch (_: Exception) {
                        sharing?.close()
                        sharing = null
                        text = prompt
                        semanticRecordingStatus.text = "无法共享，请先启动语义录制并检查连接"
                    }
                }
            }
        })
        content.addView(recordingNameInput)
        content.addView(recordingStatus)
        content.addView(startRecordingButton!!)
        content.addView(pauseRecordingButton!!)
        content.addView(resumeRecordingButton!!)
        content.addView(stopRecordingButton!!)
        content.addView(retiredRecordingButton!!)
        content.addView(scriptLabel)
        content.addView(scriptNameInput)
        content.addView(scriptInput)
        content.addView(saveScriptButton)
        content.addView(openScriptButton)
        content.addView(deleteScriptButton)
        content.addView(importScriptButton)
        content.addView(exportScriptButton)
        content.addView(saveProjectButton)
        content.addView(openProjectButton)
        content.addView(deleteProjectButton)
        content.addView(importProjectButton)
        content.addView(exportProjectButton)
        content.addView(addProjectAssetButton)
        content.addView(viewProjectAssetsButton)
        content.addView(runButton)
        content.addView(breakpointButton)
        content.addView(pauseScriptButton)
        content.addView(resumeScriptButton)
        content.addView(stepScriptButton)
        content.addView(cancelButton)
        val scroll = ScrollView(this).apply {
            addView(
                content,
                ViewGroup.LayoutParams(
                    ViewGroup.LayoutParams.MATCH_PARENT,
                    ViewGroup.LayoutParams.WRAP_CONTENT,
                ),
            )
        }
        setContentView(scroll)
        editorReady = true
        restoreEditorDraft(savedInstanceState)
        syncRetainedTaskState()
        refreshRecordingControls()
    }

    private fun showBlockedEditorStartup(error: Exception, savedInstanceState: Bundle?) {
        // A retry may itself recreate the Activity. Carry the exact prior ownership
        // metadata only; never save an empty placeholder or restore stale imports.
        blockedDraftState = savedInstanceState?.let { previous ->
            Bundle().apply {
                AndroidEditorDraftStateKeys.copyForBlockedStartup(
                    readText = { previous.getString(it) },
                    readFlag = { previous.getBoolean(it) },
                    writeText = { key, value -> putString(key, value) },
                    writeFlag = { key, value -> putBoolean(key, value) },
                )
            }
        }
        val content = LinearLayout(this).apply {
            orientation = LinearLayout.VERTICAL
            setPadding(32, 40, 32, 24)
        }
        content.addView(TextView(this).apply {
            text = "Mobibot 暂时无法打开编辑器"
            textSize = 22f
        })
        content.addView(TextView(this).apply {
            text = "初始化失败：${error.message ?: error.javaClass.simpleName}\n" +
                "未清理脚本、项目或草稿。请确认应用存储正常后重试；此页面不会启动新任务。"
            setPadding(0, 24, 0, 24)
        })
        if (::coordinator.isInitialized && coordinator.hasActiveScriptTask()) {
            val taskStatus = TextView(this).apply {
                text = "页面重建前的任务可能仍在运行，可请求停止。"
            }
            content.addView(taskStatus)
            content.addView(Button(this).apply {
                text = "停止当前任务"
                setOnClickListener {
                    isEnabled = false
                    if (coordinator.hasActiveScriptTask()) {
                        coordinator.cancelActive()
                        taskStatus.text = "已请求停止，请等待任务实际结束。"
                    } else {
                        taskStatus.text = "当前页面已没有运行中的脚本任务。"
                    }
                }
            })
        }
        content.addView(Button(this).apply {
            text = "重试初始化"
            setOnClickListener {
                isEnabled = false
                recreate()
            }
        })
        setContentView(ScrollView(this).apply { addView(content) })
    }

    @Deprecated("使用系统 MediaProjection 授权流程")
    override fun onActivityResult(requestCode: Int, resultCode: Int, data: Intent?) {
        super.onActivityResult(requestCode, resultCode, data)
        if (!editorReady) return
        if (requestCode == REQUEST_IMPORT_PROJECT_ASSET) {
            val approvedScope = pendingAssetImportScope
            pendingAssetImportScope = null
            if (resultCode != RESULT_OK || data?.data == null) {
                status.text = "已取消项目资源导入"
                return
            }
            try {
                require(approvedScope != null && currentAssetEditorScope() == approvedScope) {
                    "项目已变化，请重新选择要导入的资源"
                }
                importProjectAsset(data.data!!, approvedScope)
            } catch (error: Throwable) {
                status.text = "导入项目资源失败：${error.message}"
            }
            return
        }
        if (requestCode == REQUEST_IMPORT_PROJECT) {
            val requestedScope = pendingProjectImportScope
            pendingProjectImportScope = null
            if (resultCode != RESULT_OK || data?.data == null) {
                status.text = "已取消完整项目导入"
                return
            }
            try {
                val approvedScope = AndroidDocumentImportGuard.requireCurrent(requestedScope, currentDocumentImportScope())
                val selectedUri = data.data!!
                val validationEpoch = ++projectValidationEpoch
                status.text = "正在核对项目归档与图片资源……"
                documentImportQueue.executeIfOpen {
                    val result = runCatching {
                        val project = applicationContext.contentResolver.openInputStream(selectedUri)?.use { input ->
                            AndroidProjectArchive.read(input)
                        } ?: throw IllegalStateException("无法读取所选项目包")
                        AndroidDocumentImportGuard.validateImages(project.assets) { asset ->
                            validateProjectImage(asset.content, asset.extension, requireDecoded = true)
                        }
                        project
                    }
                    postUi {
                        if (projectValidationEpoch != validationEpoch) return@postUi
                        try {
                            val project = result.getOrThrow()
                            AndroidDocumentImportGuard.requireCurrent(approvedScope, currentDocumentImportScope())
                            importProjectBundle(project, approvedScope)
                        } catch (error: Throwable) {
                            status.text = "完整项目导入失败：${error.message}"
                        }
                    }
                }
            } catch (error: Throwable) {
                status.text = "完整项目导入失败：${error.message}"
            }
            return
        }
        if (requestCode == REQUEST_IMPORT_SCRIPT) {
            val requestedScope = pendingScriptImportScope
            pendingScriptImportScope = null
            if (resultCode != RESULT_OK || data?.data == null) {
                status.text = "已取消脚本导入"
                return
            }
            try {
                val approvedScope = AndroidDocumentImportGuard.requireCurrent(requestedScope, currentDocumentImportScope())
                val uri = data.data!!
                val source = contentResolver.openInputStream(uri)?.use { input ->
                    AndroidScriptTransfer.readUtf8(input)
                } ?: throw IllegalStateException("无法读取所选文件")
                val displayName = queryDisplayName(uri)
                val proposedName = displayName.substringBeforeLast(".", displayName)
                    .replace(Regex("[^\\u4e00-\\u9fffA-Za-z0-9_-]"), "_")
                    .take(40)
                    .ifBlank { "imported_script" }
                AndroidDocumentImportGuard.requireCurrent(approvedScope, currentDocumentImportScope())
                confirmDiscardUnsavedProject {
                    try {
                        saveScriptWithConfirmation(proposedName, source, fromEditor = false, approvedScope = approvedScope) { saved ->
                            resetAssetEditorScope()
                            activeProject = null
                            activeProjectStoredIdentity = null
                            activeProjectAssetsDirty = false
                            standaloneStoredIdentity = saved.script.name to saved.sha256
                            scriptNameInput.setText(saved.script.name)
                            scriptInput.setText(saved.content)
                            markStandaloneEditorBaseline()
                            status.text = "脚本导入成功并已保存到手机：${saved.script.name}${resolveRetainedEditorDraft()}"
                        }
                    } catch (error: Throwable) {
                        status.text = "脚本导入失败：${error.message}"
                    }
                }
            } catch (error: Throwable) {
                status.text = "脚本导入失败：${error.message}"
            }
            return
        }
        if (requestCode == REQUEST_EXPORT_PROJECT) {
            val project = pendingExportProject
            pendingExportProject = null
            if (resultCode != RESULT_OK || data?.data == null || project == null) {
                status.text = "已取消完整项目导出"
                return
            }
            try {
                contentResolver.openOutputStream(data.data!!, "wt")?.use { output ->
                    AndroidProjectArchive.write(output, project)
                } ?: throw IllegalStateException("无法写入目标项目包")
                status.text = "完整项目导出成功：${project.scriptName}（资源 ${project.assets.size} 项）"
            } catch (error: Throwable) {
                status.text = "完整项目导出失败：${error.message}"
            }
            return
        }
        if (requestCode == REQUEST_EXPORT_SCRIPT) {
            val source = pendingExportContent
            pendingExportContent = null
            if (resultCode != RESULT_OK || data?.data == null || source == null) {
                status.text = "已取消脚本导出"
                return
            }
            try {
                contentResolver.openOutputStream(data.data!!, "wt")?.use { output ->
                    AndroidScriptTransfer.writeUtf8(output, source)
                } ?: throw IllegalStateException("无法写入目标文件")
                status.text = "脚本导出成功"
            } catch (error: Throwable) {
                status.text = "脚本导出失败：${error.message}"
            }
            return
        }
        if (requestCode != screenCaptureRequestCode) return
        if (!screenConsent.consume(requestCode)) {
            status.text = "原屏幕采集授权请求已失效，请重新申请"
            return
        }
        if (resultCode == RESULT_OK && data != null) {
            try {
                MediaProjectionCaptureService.start(applicationContext, resultCode, data)
                status.text = "屏幕采集已授权，正在启动前台采集服务……"
            } catch (error: Throwable) {
                status.text = "启动屏幕采集失败：${error.message}"
            }
        } else {
            status.text = "用户取消了屏幕采集授权"
        }
    }

    private fun saveScriptWithConfirmation(
        name: String,
        source: String,
        fromEditor: Boolean,
        approvedScope: String? = null,
        onSaved: (AndroidScriptSnapshot) -> Unit,
    ) {
        val safeName = name.trim()
        val operationScope = approvedScope ?: currentDocumentImportScope()
        fun persist(expected: String?) {
            try {
                AndroidDocumentImportGuard.requireCurrent(operationScope, currentDocumentImportScope())
                if (fromEditor && (scriptNameInput.text.toString().trim() != safeName ||
                        scriptInput.text.toString() != source)
                ) {
                    throw IllegalStateException("确认期间编辑内容已变化，请重新保存")
                }
                onSaved(scriptStore.saveSnapshotExpected(safeName, source, expected))
            } catch (error: Throwable) {
                status.text = "脚本保存未确认，编辑内容已保留：${error.message}"
            }
        }
        try {
            AndroidDocumentImportGuard.requireCurrent(operationScope, currentDocumentImportScope())
            val known = standaloneStoredIdentity?.takeIf { fromEditor && it.first == safeName }
            if (known != null) {
                persist(known.second)
                return
            }
            val existing = scriptStore.loadSnapshotIfPresent(safeName)
            if (existing == null) {
                persist(null)
            } else {
                AlertDialog.Builder(this)
                    .setTitle("脚本已存在")
                    .setMessage("脚本“$safeName”已存在。是否覆盖此次确认的磁盘版本？")
                    .setPositiveButton("确认覆盖") { _, _ -> persist(existing.sha256) }
                    .setNegativeButton("取消") { _, _ -> status.text = "已取消脚本保存，原文件未更改" }
                    .show()
            }
        } catch (error: Throwable) {
            status.text = "脚本读取或保存失败，编辑内容未改变：${error.message}"
        }
    }

    private fun markStandaloneEditorBaseline() {
        standaloneBaselineName = scriptNameInput.text.toString().trim()
        standaloneBaselineScript = scriptInput.text.toString()
    }

    private fun hasUnsavedProjectChanges(): Boolean {
        if (activeProject == null) {
            return AndroidProjectDraftGuard.hasUnsavedStandaloneChanges(
                standaloneBaselineName,
                standaloneBaselineScript,
                scriptNameInput.text.toString().trim(),
                scriptInput.text.toString(),
                retainedEditorDraftSha256 != null,
            )
        }
        return AndroidProjectDraftGuard.hasUnsavedChanges(
            activeProject,
            scriptNameInput.text.toString().trim(),
            scriptInput.text.toString(),
            activeProjectAssetsDirty,
        )
    }

    private fun confirmDiscardUnsavedProject(onContinue: () -> Unit) {
        if (!hasUnsavedProjectChanges()) {
            onContinue()
            return
        }
        AlertDialog.Builder(this)
            .setTitle("编辑器有未保存的修改")
            .setMessage("当前脚本或图片资源尚未保存。成功打开其他内容后将放弃这些修改，是否继续？")
            .setPositiveButton("放弃修改并继续") { _, _ -> onContinue() }
            .setNegativeButton("返回编辑", null)
            .show()
    }

    private fun currentProjectBundle(): AndroidProjectBundle {
        val name = scriptNameInput.text.toString().trim()
        require(name.matches(Regex("^[\\u4e00-\\u9fffA-Za-z0-9_-]{1,40}$"))) {
            "项目名称只能包含中文、英文、数字、下划线或连字符，长度 1～40"
        }
        val source = scriptInput.text.toString()
        require(source.isNotBlank()) { "当前脚本内容为空，无法保存或导出项目" }
        val assets = activeProject?.assets.orEmpty()
        return AndroidProjectBundle(name, source, assets)
    }

    private fun currentProjectAssetsJson(): String {
        val currentName = scriptNameInput.text.toString().trim()
        val assets = activeProject?.assets.orEmpty()
        return AndroidProjectAssetPayload.encode(assets)
    }

    private fun applyProject(project: AndroidProjectBundle, storedIdentity: Pair<String, String>? = null) {
        resetAssetEditorScope()
        standaloneStoredIdentity = null
        activeProject = project
        activeProjectStoredIdentity = storedIdentity
        activeProjectAssetsDirty = false
        scriptNameInput.setText(project.scriptName)
        scriptInput.setText(project.scriptContent)
    }

    private fun editorStillMatchesProject(project: AndroidProjectBundle): Boolean {
        if (scriptNameInput.text.toString().trim() != project.scriptName ||
            scriptInput.text.toString() != project.scriptContent
        ) return false
        val current = activeProject?.assets.orEmpty()
        return current.size == project.assets.size && current.zip(project.assets).all { (a, b) ->
            a.name == b.name && a.extension == b.extension && a.content.contentEquals(b.content)
        }
    }

    private fun markSavedProject(saved: AndroidProjectSnapshot) {
        activeProject = saved.project
        activeProjectStoredIdentity = saved.stored.name to saved.sha256
        activeProjectAssetsDirty = false
    }

    // Opened projects keep the exact identity of the archive they were based on.
    // A new name or import needs explicit consent before replacing an existing archive.
    private fun saveProjectWithConfirmation(
        project: AndroidProjectBundle,
        fromEditor: Boolean,
        approvedScope: String? = null,
        onSaved: (AndroidProjectSnapshot) -> Unit,
    ) {
        val operationScope = approvedScope ?: currentDocumentImportScope()
        fun persist(expected: String?) {
            try {
                AndroidDocumentImportGuard.requireCurrent(operationScope, currentDocumentImportScope())
                if (fromEditor && !editorStillMatchesProject(project)) {
                    throw IllegalStateException("确认期间编辑内容已变化，请重新保存")
                }
                onSaved(projectStore.saveSnapshotExpected(project, expected))
            } catch (error: Throwable) {
                status.text = "项目保存未确认，编辑内容已保留：${error.message}"
            }
        }
        try {
            AndroidDocumentImportGuard.requireCurrent(operationScope, currentDocumentImportScope())
            val known = activeProjectStoredIdentity?.takeIf { fromEditor && it.first == project.scriptName }
            if (known != null) {
                persist(known.second)
                return
            }
            val existing = projectStore.loadSnapshotIfPresent(project.scriptName)
            if (existing == null) {
                persist(null)
            } else {
                AlertDialog.Builder(this)
                    .setTitle("项目已存在")
                    .setMessage("项目“${project.scriptName}”已存在。是否覆盖此次确认所选的磁盘归档？")
                    .setPositiveButton("确认覆盖") { _, _ -> persist(existing.sha256) }
                    .setNegativeButton("取消") { _, _ -> status.text = "已取消保存，原项目未更改" }
                    .show()
            }
        } catch (error: Throwable) {
            status.text = "项目读取或保存失败，编辑内容未改变：${error.message}"
        }
    }

    private fun importProjectBundle(project: AndroidProjectBundle, approvedScope: String) {
        confirmDiscardUnsavedProject {
            saveProjectWithConfirmation(project, fromEditor = false, approvedScope = approvedScope) { saved ->
                applyProject(saved.project, saved.stored.name to saved.sha256)
                status.text = "完整项目导入成功：${saved.stored.name}（资源 ${saved.project.assets.size} 项）${resolveRetainedEditorDraft()}"
            }
        }
    }

    private fun resetAssetEditorScope() {
        projectValidationEpoch++
        assetEditorEpoch = UUID.randomUUID().toString()
        pendingAssetImportScope = null
        pendingScriptImportScope = null
        pendingProjectImportScope = null
    }

    // Unlike an asset edit, importing a document may begin from a blank or invalid draft.
    private fun currentDocumentImportScope(): String = AndroidProjectAssetEditScope.fingerprint(
        AndroidProjectBundle(scriptNameInput.text.toString().trim(), scriptInput.text.toString(), activeProject?.assets.orEmpty()),
        assetEditorEpoch, activeProject != null, activeProjectStoredIdentity, standaloneStoredIdentity,
    )

    private fun currentAssetEditorScope(): String = AndroidProjectAssetEditScope.fingerprint(
        currentProjectBundle(), assetEditorEpoch, activeProject != null,
        activeProjectStoredIdentity, standaloneStoredIdentity,
    )

    private fun importProjectAsset(uri: Uri, approvedScope: String) {
        require(currentAssetEditorScope() == approvedScope) { "项目已变化，请重新选择资源" }
        val displayName = queryDisplayName(uri)
        val extension = ".${displayName.substringAfterLast('.', "").lowercase()}"
        require(extension in setOf(".png", ".jpg", ".jpeg", ".bmp", ".webp")) {
            "仅支持 PNG、JPG、JPEG、BMP 和 WEBP 图片"
        }
        val rawName = displayName.substringBeforeLast('.', displayName)
        val name = rawName
            .replace(Regex("[^\\u4e00-\\u9fffA-Za-z0-9_-]+"), "_")
            .trim('_')
            .take(40)
            .ifBlank { "image" }
        val content = readProjectAsset(uri)
        validateProjectImage(content, extension, requireDecoded = true)
        require(currentAssetEditorScope() == approvedScope) { "项目已变化，请重新选择资源" }
        val project = currentProjectBundle()
        val asset = AndroidProjectAsset(name, extension, content)
        val existingAsset = project.assets.firstOrNull { it.name == name }
        if (existingAsset != null) {
            val sameFormat = existingAsset.extension.equals(extension, ignoreCase = true)
            val message = if (sameFormat) {
                "资源“$name$extension”已存在，是否覆盖？"
            } else {
                "当前项目已有“$name${existingAsset.extension}”。导入“$name$extension”将替换该资源，是否继续？"
            }
            AlertDialog.Builder(this)
                .setTitle(if (sameFormat) "项目资源已存在" else "项目资源名称冲突")
                .setMessage(message)
                .setPositiveButton("覆盖") { _, _ -> applyProjectAsset(approvedScope, asset) }
                .setNegativeButton("取消", null)
                .show()
        } else {
            applyProjectAsset(approvedScope, asset)
        }
    }

    private fun validateProjectImage(
        content: ByteArray, extension: String, requireDecoded: Boolean = false,
    ): AndroidProjectImageContract.Bounds {
        require(content.isNotEmpty() && content.size <= AndroidProjectArchive.MAX_ASSET_BYTES) {
            "单项项目资源为空或超过 5 MiB"
        }
        // New project imports must satisfy the static template contract used
        // at execution; existing legacy resources may still be previewed/deleted.
        val templateFormat = if (requireDecoded) AndroidVisionTemplateFormat.detect(content) else null
        val options = BitmapFactory.Options().apply { inJustDecodeBounds = true }
        BitmapFactory.decodeByteArray(content, 0, content.size, options)
        require(templateFormat == null || options.outMimeType?.lowercase() in templateFormat.mimeTypes) {
            "模板容器格式与实际解码格式不一致"
        }
        val bounds = AndroidProjectImageContract.validate(
            options.outWidth, options.outHeight, options.outMimeType, extension,
            forNewImport = requireDecoded,
        )
        if (requireDecoded) {
            val decoded = BitmapFactory.decodeByteArray(content, 0, content.size,
                BitmapFactory.Options().apply { inSampleSize = bounds.sampleSize })
                ?: throw IllegalArgumentException("图片实际解码失败")
            try {
                bounds.requireDecoded(decoded.width, decoded.height)
            } finally {
                decoded.recycle()
            }
        }
        return bounds
    }

    private fun readProjectAsset(uri: Uri): ByteArray {
        val input = contentResolver.openInputStream(uri)
            ?: throw IllegalStateException("无法读取所选图片")
        val output = ByteArrayOutputStream()
        input.use { stream ->
            val buffer = ByteArray(8192)
            var total = 0
            while (true) {
                val count = stream.read(buffer)
                if (count < 0) break
                if (count == 0) {
                    val single = stream.read()
                    if (single < 0) break
                    require(total < AndroidProjectArchive.MAX_ASSET_BYTES) { "单项项目资源不能超过 5 MiB" }
                    output.write(single)
                    total++
                    continue
                }
                total += count
                require(total <= AndroidProjectArchive.MAX_ASSET_BYTES) {
                    "单项项目资源不能超过 5 MiB"
                }
                output.write(buffer, 0, count)
            }
        }
        require(output.size() > 0) { "所选图片内容为空" }
        return output.toByteArray()
    }

    private fun applyProjectAsset(approvedScope: String, asset: AndroidProjectAsset) {
        try {
            require(currentAssetEditorScope() == approvedScope) { "确认期间项目已变化，请重新选择资源" }
            val project = currentProjectBundle()
            val updatedAssets = project.assets.filterNot { it.name == asset.name } + asset
            require(updatedAssets.size <= AndroidProjectArchive.MAX_ASSETS) { "项目资源不能超过 100 项" }
            val totalBytes = project.scriptContent.toByteArray(Charsets.UTF_8).size.toLong() +
                updatedAssets.sumOf { it.content.size.toLong() }
            require(totalBytes <= AndroidProjectArchive.MAX_TOTAL_BYTES) { "项目脚本与资源总大小不能超过 20 MiB" }
            activeProject = project.copy(assets = updatedAssets)
            activeProjectAssetsDirty = true
            status.text = "已添加项目资源：${asset.name}${asset.extension}；请保存完整项目以持久化更改"
        } catch (error: Throwable) {
            status.text = "项目资源未更改：${error.message}"
        }
    }

    private fun showProjectAssets() {
        try {
            val project = currentProjectBundle()
            val approvedScope = currentAssetEditorScope()
            if (project.assets.isEmpty()) {
                status.text = "当前项目没有图片资源，可先导入 PNG/JPG/WEBP 图片"
                return
            }
            val labels = project.assets.map {
                "${it.name}${it.extension}（${it.content.size / 1024} KB）"
            }.toTypedArray()
            AlertDialog.Builder(this)
                .setTitle("项目资源：${project.scriptName}")
                .setItems(labels) { _, index ->
                    try {
                        require(currentAssetEditorScope() == approvedScope) { "项目已变化，请重新选择资源" }
                        showProjectAssetPreview(project.assets[index], approvedScope)
                    } catch (error: Throwable) {
                        status.text = "无法预览项目资源：${error.message}"
                    }
                }
                .setNegativeButton("关闭", null)
                .show()
        } catch (error: Throwable) {
            status.text = "无法查看项目资源：${error.message}"
        }
    }

    private fun showProjectAssetPreview(asset: AndroidProjectAsset, approvedScope: String) {
        val bounds = try {
            validateProjectImage(asset.content, asset.extension)
        } catch (error: Throwable) {
            status.text = "图片资源尺寸或格式无效：${error.message}"
            return
        }
        val sampleOptions = BitmapFactory.Options().apply { inSampleSize = bounds.sampleSize }
        val bitmap = BitmapFactory.decodeByteArray(
            asset.content, 0, asset.content.size, sampleOptions
        )
        if (bitmap == null) {
            status.text = "图片资源预览失败：${asset.name}${asset.extension}"
            return
        }
        try {
            bounds.requireDecoded(bitmap.width, bitmap.height)
        } catch (error: IllegalArgumentException) {
            bitmap.recycle()
            status.text = "图片资源预览失败：${error.message}"
            return
        }
        val details = TextView(this).apply {
            text = "${asset.name}${asset.extension} · ${bounds.width}×${bounds.height} · ${asset.content.size / 1024} KB"
            setPadding(16, 12, 16, 12)
        }
        val preview = ImageView(this).apply {
            setImageBitmap(bitmap)
            scaleType = ImageView.ScaleType.FIT_CENTER
            adjustViewBounds = true
            layoutParams = LinearLayout.LayoutParams(
                ViewGroup.LayoutParams.MATCH_PARENT,
                (resources.displayMetrics.density * 360).toInt(),
            )
        }
        val container = LinearLayout(this).apply {
            orientation = LinearLayout.VERTICAL
            addView(details)
            addView(preview)
        }
        val dialog = AlertDialog.Builder(this)
            .setTitle("项目图片预览")
            .setView(container)
            .setPositiveButton("关闭", null)
            .setNeutralButton("删除资源") { _, _ ->
                AlertDialog.Builder(this)
                    .setMessage("确定从当前项目删除“${asset.name}${asset.extension}”吗？")
                    .setPositiveButton("删除") { _, _ ->
                        try {
                            require(currentAssetEditorScope() == approvedScope) { "确认期间项目已变化，请重新选择资源" }
                            val current = currentProjectBundle()
                            val exact = current.assets.singleOrNull {
                                it.name == asset.name && it.extension == asset.extension && it.content.contentEquals(asset.content)
                            } ?: throw IllegalStateException("所选资源已变化")
                            activeProject = current.copy(assets = current.assets.filterNot { it === exact })
                            activeProjectAssetsDirty = true
                            status.text = "已从当前项目删除资源；请保存完整项目以持久化更改"
                        } catch (error: Throwable) {
                            status.text = "项目资源未删除：${error.message}"
                        }
                    }
                    .setNegativeButton("取消", null)
                    .show()
            }
            .create()
        dialog.setOnDismissListener { bitmap.recycle() }
        dialog.show()
    }

    private fun queryDisplayName(uri: Uri): String {
        val cursor = contentResolver.query(uri, arrayOf(android.provider.OpenableColumns.DISPLAY_NAME), null, null, null)
        return cursor?.use {
            if (it.moveToFirst()) it.getString(0) else "imported_script.json"
        } ?: "imported_script.json"
    }

    private fun finishBackNavigation() {
        super.onBackPressed()
    }

    @Deprecated("使用系统返回导航回调")
    override fun onBackPressed() {
        if (!editorReady) {
            super.onBackPressed()
            return
        }
        if (!::scriptInput.isInitialized || !hasUnsavedProjectChanges()) {
            resolveRetainedEditorDraft()
            super.onBackPressed()
            return
        }
        AlertDialog.Builder(this)
            .setTitle("编辑器有未保存的修改")
            .setMessage("退出前是否保存当前脚本和图片资源？")
            .setPositiveButton("保存并退出") { _, _ ->
                try {
                    if (activeProject == null) {
                        saveScriptWithConfirmation(scriptNameInput.text.toString(), scriptInput.text.toString(), fromEditor = true) { saved ->
                            standaloneStoredIdentity = saved.script.name to saved.sha256
                            scriptNameInput.setText(saved.script.name)
                            markStandaloneEditorBaseline()
                            resolveRetainedEditorDraft()
                            finishBackNavigation()
                        }
                        return@setPositiveButton
                    } else {
                        val project = currentProjectBundle()
                        saveProjectWithConfirmation(project, fromEditor = true) { saved ->
                            markSavedProject(saved)
                            resolveRetainedEditorDraft()
                            finishBackNavigation()
                        }
                        return@setPositiveButton
                    }
                } catch (error: Throwable) {
                    status.text = "保存失败，仍停留在编辑器：${error.message}"
                }
            }
            .setNeutralButton("放弃修改并退出") { _, _ ->
                resolveRetainedEditorDraft()
                finishBackNavigation()
            }
            .setNegativeButton("继续编辑", null)
            .show()
    }

    override fun onSaveInstanceState(outState: Bundle) {
        super.onSaveInstanceState(outState)
        if (!editorReady) {
            if (!isFinishing) blockedDraftState?.let { outState.putAll(it) }
            return
        }
        if (isFinishing || !::scriptNameInput.isInitialized || !::scriptInput.isInitialized ||
            !::projectDraftStore.isInitialized
        ) return

        try {
            val name = scriptNameInput.text.toString().trim()
            val source = scriptInput.text.toString()
            val validName = name.matches(Regex("^[\\u4e00-\\u9fffA-Za-z0-9_-]{1,40}$"))
            val archiveName = if (validName) {
                name
            } else {
                activeProject?.scriptName
                    ?.takeIf { it.matches(Regex("^[\\u4e00-\\u9fffA-Za-z0-9_-]{1,40}$")) }
                    ?: "draft"
            }
            val isProject = activeProject != null
            val assets = activeProject?.assets.orEmpty()
            val draftSha256 = projectDraftStore.saveExpected(
                AndroidProjectBundle(archiveName, source.ifBlank { " " }, assets),
                retainedEditorDraftSha256,
            )
            retainedEditorDraftSha256 = draftSha256
            outState.putString(STATE_DRAFT_SHA256, draftSha256)
            outState.putString(STATE_DRAFT_NAME_OVERRIDE, if (validName) null else name)
            outState.putString(STATE_DRAFT_SCRIPT_OVERRIDE, source.takeIf { it.isBlank() })
            outState.putBoolean(STATE_HAS_EDITOR_DRAFT, true)
            outState.putBoolean(STATE_DRAFT_IS_PROJECT, isProject)
            outState.putBoolean(STATE_DRAFT_IS_DIRTY, isProject && hasUnsavedProjectChanges())
            // These are the original file identities, never a fresh read of a replacement.
            outState.putString(STATE_DRAFT_STORED_PROJECT_NAME, activeProjectStoredIdentity?.first.takeIf { isProject })
            outState.putString(STATE_DRAFT_STORED_PROJECT_SHA, activeProjectStoredIdentity?.second.takeIf { isProject })
            outState.putString(STATE_DRAFT_STORED_SCRIPT_NAME, standaloneStoredIdentity?.first)
            outState.putString(STATE_DRAFT_STORED_SCRIPT_SHA, standaloneStoredIdentity?.second)
            outState.putString(STATE_ASSET_EDITOR_EPOCH, assetEditorEpoch)
            outState.putString(STATE_ASSET_IMPORT_SCOPE, pendingAssetImportScope)
            outState.putString(STATE_DOCUMENT_SCRIPT_IMPORT_SCOPE, pendingScriptImportScope)
            outState.putString(STATE_DOCUMENT_PROJECT_IMPORT_SCOPE, pendingProjectImportScope)
        } catch (error: Throwable) {
            // A failed replacement must never delete the previous valid draft.
            outState.remove(STATE_DRAFT_SHA256)
            outState.remove(STATE_DRAFT_STORED_PROJECT_NAME)
            outState.remove(STATE_DRAFT_STORED_PROJECT_SHA)
            outState.remove(STATE_DRAFT_STORED_SCRIPT_NAME)
            outState.remove(STATE_DRAFT_STORED_SCRIPT_SHA)
            outState.remove(STATE_ASSET_EDITOR_EPOCH)
            outState.remove(STATE_ASSET_IMPORT_SCOPE)
            outState.remove(STATE_DOCUMENT_SCRIPT_IMPORT_SCOPE)
            outState.remove(STATE_DOCUMENT_PROJECT_IMPORT_SCOPE)
            outState.putBoolean(STATE_HAS_EDITOR_DRAFT, false)
            if (::status.isInitialized) {
                status.text = "暂存编辑草稿失败，已保留此前草稿：${error.message}"
            }
        }
    }

    private fun restoreEditorDraft(savedInstanceState: Bundle?) {
        val expected = savedInstanceState?.getString(STATE_DRAFT_SHA256)
        if (savedInstanceState?.getBoolean(STATE_HAS_EDITOR_DRAFT) != true || expected == null) {
            offerUnclaimedEditorDraft()
            return
        }
        try {
            val snapshot = projectDraftStore.loadSnapshot(expected)
                ?: throw IllegalStateException("找不到上次暂存的项目草稿")
            val draft = snapshot.project
            val restoredName = savedInstanceState.getString(STATE_DRAFT_NAME_OVERRIDE)
                ?: draft.scriptName
            val restoredScript = savedInstanceState.getString(STATE_DRAFT_SCRIPT_OVERRIDE)
                ?: draft.scriptContent
            val restoredDraft = draft.copy(
                scriptName = restoredName,
                scriptContent = restoredScript,
            )
            val originalProjectIdentity = AndroidStoredEditorIdentity.forExactDraft(
                expected, snapshot.sha256,
                savedInstanceState.getString(STATE_DRAFT_STORED_PROJECT_NAME),
                savedInstanceState.getString(STATE_DRAFT_STORED_PROJECT_SHA),
            )
            val originalScriptIdentity = AndroidStoredEditorIdentity.forExactDraft(
                expected, snapshot.sha256,
                savedInstanceState.getString(STATE_DRAFT_STORED_SCRIPT_NAME),
                savedInstanceState.getString(STATE_DRAFT_STORED_SCRIPT_SHA),
            )
            if (savedInstanceState.getBoolean(STATE_DRAFT_IS_PROJECT)) {
                applyProject(restoredDraft, originalProjectIdentity)
                standaloneStoredIdentity = originalScriptIdentity
                activeProjectAssetsDirty =
                    savedInstanceState.getBoolean(STATE_DRAFT_IS_DIRTY)
                status.text = if (activeProjectAssetsDirty) {
                    "已恢复上次未保存的项目修改，请保存完整项目以持久化"
                } else {
                    "已恢复上次编辑的完整项目"
                }
            } else {
                activeProject = null
                activeProjectStoredIdentity = null
                standaloneStoredIdentity = originalScriptIdentity
                activeProjectAssetsDirty = false
                scriptNameInput.setText(restoredDraft.scriptName)
                scriptInput.setText(restoredDraft.scriptContent)
                status.text = "已恢复上次编辑的脚本草稿"
            }
            // Keep the exact archive until a successful save or explicit discard.
            retainedEditorDraftSha256 = snapshot.sha256
            savedInstanceState.getString(STATE_ASSET_EDITOR_EPOCH)?.let { epoch ->
                val parsed = runCatching { UUID.fromString(epoch) }.getOrNull()
                if (parsed?.toString() == epoch) {
                    assetEditorEpoch = epoch
                    pendingAssetImportScope = savedInstanceState.getString(STATE_ASSET_IMPORT_SCOPE)?.takeIf {
                        runCatching { currentAssetEditorScope() }.getOrNull() == it
                    }
                    val documentScope = currentDocumentImportScope()
                    pendingScriptImportScope = savedInstanceState.getString(STATE_DOCUMENT_SCRIPT_IMPORT_SCOPE)?.takeIf { it == documentScope }
                    pendingProjectImportScope = savedInstanceState.getString(STATE_DOCUMENT_PROJECT_IMPORT_SCOPE)?.takeIf { it == documentScope }
                }
            }
        } catch (error: Throwable) {
            status.text = "恢复编辑草稿失败，草稿已保留：${error.message}"
            offerUnclaimedEditorDraft()
        }
    }

    /** Called only after a durable save, completed replacement or explicit exit/discard. */
    private fun resolveRetainedEditorDraft(): String {
        val expected = retainedEditorDraftSha256 ?: return ""
        // Relinquish this Activity's token even if another record has replaced it.
        retainedEditorDraftSha256 = null
        return try {
            if (projectDraftStore.clearExpected(expected)) ""
            else "（草稿身份已变化，未清理其他记录）"
        } catch (error: Throwable) {
            "（草稿清理未完成：${error.message}）"
        }
    }

    private fun offerUnclaimedEditorDraft() {
        val snapshot = try {
            projectDraftStore.loadSnapshot()
        } catch (error: Throwable) {
            status.text = "草稿无法读取，原文件已保留：${error.message}"
            return
        } ?: return
        AlertDialog.Builder(this)
            .setTitle("发现未确认的项目草稿")
            .setMessage("上次暂存的“${snapshot.project.scriptName}”没有对应的界面状态。可作为未保存的完整项目恢复，或先保留。")
            .setPositiveButton("恢复草稿") { _, _ ->
                try {
                    val current = projectDraftStore.loadSnapshot(snapshot.sha256)
                        ?: throw IllegalStateException("草稿已变化，请重新打开")
                    applyProject(current.project)
                    activeProjectAssetsDirty = true
                    status.text = "已恢复未确认草稿，请保存完整项目。"
                    retainedEditorDraftSha256 = current.sha256
                } catch (error: Throwable) {
                    status.text = "恢复草稿失败，已保留记录：${error.message}"
                }
            }
            .setNeutralButton("明确删除此草稿") { _, _ ->
                try {
                    status.text = if (projectDraftStore.clearExpected(snapshot.sha256)) {
                        "已按确认删除该草稿。"
                    } else {
                        "草稿身份已变化，未删除其他记录。"
                    }
                } catch (error: Throwable) {
                    status.text = "删除草稿失败：${error.message}"
                }
            }
            .setNegativeButton("保留草稿", null)
            .show()
    }

    override fun onResume() {
        super.onResume()
        if (::accessibilityStatus.isInitialized) {
            accessibilityStatus.text = if (MobibotAccessibilityService.isConnected()) {
                "无障碍服务：已连接"
            } else {
                "无障碍服务：未连接，请在系统设置中主动授权"
            }
            capturePermissionButton.text = if (MediaProjectionCaptureService.isRunning()) {
                "屏幕采集已授权"
            } else {
                "申请屏幕采集授权"
            }
        }
    }

    private var retainedTaskPoll: Runnable? = null

    override fun onRetainNonConfigurationInstance(): Any? =
        if (::coordinator.isInitialized) coordinator else null

    private fun showInterruptedTaskReview(recovered: AndroidTaskRecord) {
        val report = AndroidInterruptedTaskReport.build(
            recovered, scriptInput.text.toString(),
            if (recovered.projectAssetsSha256 != null) {
                runCatching { currentProjectAssetsJson() }.getOrNull()
            } else null,
        )
        val details = buildString {
            append(report.summary)
            recovered.message?.let { append("\n").append(it) }
            append("\n\n请核对实际设备状态，再确认。确认不会自动重放，也不会自动启动新脚本。")
        }
        status.text = details
        AlertDialog.Builder(this)
            .setTitle("需确认上次中断任务")
            .setMessage(details)
            .setNegativeButton("稍后确认", null)
            .setNeutralButton("复制诊断摘要") { _, _ ->
                try {
                    require(coordinator.peekRecoveredTask() == recovered) { "中断记录已变化，请重新查看" }
                    val current = AndroidInterruptedTaskReport.build(
                        recovered, scriptInput.text.toString(),
                        if (recovered.projectAssetsSha256 != null) {
                            runCatching { currentProjectAssetsJson() }.getOrNull()
                        } else null,
                    )
                    val clipboard = getSystemService(CLIPBOARD_SERVICE) as ClipboardManager
                    clipboard.setPrimaryClip(ClipData.newPlainText("Mobibot 中断诊断", current.copyText))
                    status.text = "已复制中断诊断摘要（不含脚本正文或完整日志）；仍需核对设备并确认。"
                } catch (error: Throwable) {
                    status.text = "复制中断诊断失败：${error.message}"
                }
            }
            .setPositiveButton("我已核对") { _, _ ->
                try {
                    require(coordinator.peekRecoveredTask() == recovered) { "中断记录已变化，请重新查看" }
                    coordinator.confirmRecoveredTask(recovered.id)
                    status.text = "已确认上次中断任务。没有自动重放；如需新任务，请手动点击运行。"
                } catch (error: Throwable) {
                    status.text = "中断记录确认失败：${error.message}；新任务仍被阻止。"
                }
            }
            .show()
    }

    private fun displayRetainedTerminal(fallback: String? = null) {
        val pending = coordinator.peekRecoveredTask()
        val outcome = coordinator.takeLastScriptTaskOutcome()
        presentRetainedTaskTerminal(
            pending, outcome, fallback,
            onReview = this::showInterruptedTaskReview,
            onStatus = { status.text = it },
        )
    }

    private fun syncRetainedTaskState() {
        if (!coordinator.hasActiveScriptTask()) {
            if (coordinator.hasAnyScriptTask()) {
                status.text = "另一个 Mobibot 界面仍在执行脚本，请返回原界面停止或等待结束。"
                return
            }
            displayRetainedTerminal()
            return
        }

        runButton.isEnabled = false
        cancelButton.isEnabled = true
        val paused = coordinator.isScriptPaused()
        pauseScriptButton?.isEnabled = !paused
        resumeScriptButton?.isEnabled = paused
        stepScriptButton?.isEnabled = paused
        status.text = if (paused) {
            "页面重建前的脚本已暂停；可继续运行、单步执行或停止"
        } else {
            "页面重建前启动的脚本仍在运行；可暂停或停止，完成后自动恢复状态"
        }
        val poll = object : Runnable {
            override fun run() {
                if (activityDestroyed) return
                val currentlyPaused = coordinator.isScriptPaused()
                pauseScriptButton?.isEnabled = !currentlyPaused
                resumeScriptButton?.isEnabled = currentlyPaused
                stepScriptButton?.isEnabled = currentlyPaused
                if (coordinator.hasActiveScriptTask()) {
                    mainHandler.postDelayed(this, 500)
                    return
                }
                runButton.isEnabled = true
                cancelButton.isEnabled = false
                pauseScriptButton?.isEnabled = false
                resumeScriptButton?.isEnabled = false
                stepScriptButton?.isEnabled = false
                retainedTaskPoll = null
                displayRetainedTerminal("上一次设备任务已结束")
            }
        }
        retainedTaskPoll = poll
        mainHandler.postDelayed(poll, 500)
    }

    private var sharing: com.mobibot.android.accessibility.SemanticSocket? = null

    override fun onDestroy() {
        activityDestroyed = true
        previewFrames.close()
        previewSession = null
        clearPreviewBitmap()
        projectValidationEpoch++
        documentImportQueue.shutdown()
        sharing?.close()
        retainedTaskPoll?.let { mainHandler.removeCallbacks(it) }
        retainedTaskPoll = null
        if (::coordinator.isInitialized) {
            when (AndroidActivityTaskExitPolicy.decide(isChangingConfigurations, coordinator.hasActiveScriptTask())) {
                ActivityTaskExitAction.PRESERVE_RUNNING_SCRIPT -> {
                    // The foreground service and process-scoped registry own the
                    // running task. Activity teardown must not cancel or close it.
                }
                ActivityTaskExitAction.CANCEL_RETAINED_TASK -> {
                    coordinator.closeOwnedSemanticRecording()
                    coordinator.cancelActive()
                }
                ActivityTaskExitAction.RELEASE_IDLE_OWNER -> {
                    coordinator.closeOwnedSemanticRecording()
                    coordinator.cancelActive()
                    PythonTaskCoordinatorOwner.releaseAndShutdown(coordinator)
                    // An idle Activity may be the last owner of a stale notification.
                    AndroidScriptForegroundGuard.cleanupUnowned(coordinator::hasAnyScriptTask) {
                        PythonTaskForegroundService.stop(this)
                    }
                }
            }
        }
        super.onDestroy()
    }

    companion object {
        private const val REQUEST_IMPORT_SCRIPT = 7403
        private const val REQUEST_EXPORT_SCRIPT = 7404
        private const val REQUEST_IMPORT_PROJECT = 7405
        private const val REQUEST_EXPORT_PROJECT = 7406
        private const val REQUEST_IMPORT_PROJECT_ASSET = 7407
    }
}
