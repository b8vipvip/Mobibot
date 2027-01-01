package com.mobibot.android.runtime

import org.json.JSONObject
import org.junit.Assert.assertEquals
import org.junit.Assert.assertFalse
import org.junit.Assert.assertTrue
import org.junit.Test

class RecordingScriptEditorTest {
    private val source = """
        {
          "version": 1,
          "name": "录制测试",
          "steps": [
            {"action": "wait", "params": {"seconds": 0.4}},
            {"action": "tap", "params": {"x": 10, "y": 20}},
            {"action": "text", "params": {"value": "hello"}}
          ]
        }
    """.trimIndent()

    @Test
    fun describesStepsInOriginalOrder() {
        val steps = RecordingScriptEditor.describe(source)
        assertEquals(listOf("wait", "tap", "text"), steps.map { it.action })
        assertTrue(steps.first().isWait)
        assertFalse(steps[1].isWait)
        assertTrue(steps[0].description.contains("0.4"))
    }

    @Test
    fun deletesOnlySelectedStepAndKeepsDocumentMetadata() {
        val edited = JSONObject(RecordingScriptEditor.deleteStep(source, 1))
        assertEquals("录制测试", edited.getString("name"))
        val steps = edited.getJSONArray("steps")
        assertEquals(2, steps.length())
        assertEquals("wait", steps.getJSONObject(0).getString("action"))
        assertEquals("text", steps.getJSONObject(1).getString("action"))
    }

    @Test
    fun updatesOnlyWaitDuration() {
        val edited = JSONObject(RecordingScriptEditor.updateWaitSeconds(source, 0, 1.25))
        val wait = edited.getJSONArray("steps").getJSONObject(0)
        assertEquals(1.25, wait.getJSONObject("params").getDouble("seconds"), 0.0001)
    }

    @Test(expected = IllegalArgumentException::class)
    fun refusesToUpdateDurationOfNonWaitStep() {
        RecordingScriptEditor.updateWaitSeconds(source, 1, 1.0)
    }

    @Test(expected = IllegalArgumentException::class)
    fun refusesInvalidDuration() {
        RecordingScriptEditor.updateWaitSeconds(source, 0, Double.NaN)
    }

    @Test(expected = IllegalArgumentException::class)
    fun refusesOutOfRangeStepDeletion() {
        RecordingScriptEditor.deleteStep(source, 9)
    }

    @Test
    fun duplicatesStepImmediatelyAfterOriginal() {
        val edited = JSONObject(RecordingScriptEditor.duplicateStep(source, 1))
        val steps = edited.getJSONArray("steps")
        assertEquals(4, steps.length())
        assertEquals("tap", steps.getJSONObject(1).getString("action"))
        assertEquals("tap", steps.getJSONObject(2).getString("action"))
        assertEquals("text", steps.getJSONObject(3).getString("action"))
    }

    @Test
    fun reordersStepsWithoutDroppingOrReplacingOthers() {
        val edited = JSONObject(RecordingScriptEditor.moveStep(source, 2, 0))
        val steps = edited.getJSONArray("steps")
        assertEquals(listOf("text", "wait", "tap"), (0 until steps.length()).map {
            steps.getJSONObject(it).getString("action")
        })
    }

    @Test
    fun editsActionParametersWithoutChangingAction() {
        val edited = JSONObject(
            RecordingScriptEditor.updateStepParams(source, 1, """{"x":40,"y":50}"""),
        )
        val step = edited.getJSONArray("steps").getJSONObject(1)
        assertEquals("tap", step.getString("action"))
        assertEquals(40, step.getJSONObject("params").getInt("x"))
        assertEquals(50, step.getJSONObject("params").getInt("y"))
    }

    @Test(expected = IllegalArgumentException::class)
    fun refusesUnknownParametersWhenEditingAction() {
        RecordingScriptEditor.updateStepParams(source, 1, """{"x":40,"y":50,"duration":1}""")
    }

    @Test(expected = IllegalArgumentException::class)
    fun refusesMissingRequiredParametersWhenEditingAction() {
        RecordingScriptEditor.updateStepParams(source, 1, """{"x":40}""")
    }

    @Test(expected = IllegalArgumentException::class)
    fun refusesLongPressWithoutRequiredDuration() {
        val longPressSource = """
            {"version":1,"name":"长按","steps":[
              {"action":"long_press","params":{"x":10,"y":20,"duration":1.2}}
            ]}
        """.trimIndent()
        RecordingScriptEditor.updateStepParams(
            longPressSource, 0, """{"x":40,"y":50}""",
        )
    }

    @Test
    fun acceptsLongPressWithRequiredDuration() {
        val longPressSource = """
            {"version":1,"name":"长按","steps":[
              {"action":"long_press","params":{"x":10,"y":20,"duration":1.2}}
            ]}
        """.trimIndent()
        val edited = JSONObject(
            RecordingScriptEditor.updateStepParams(
                longPressSource, 0, """{"x":11,"y":21,"duration":1.5}""",
            ),
        )
        val params = edited.getJSONArray("steps").getJSONObject(0).getJSONObject("params")
        assertEquals(1.5, params.getDouble("duration"), 0.0001)
    }


    @Test
    fun insertsNewStepAtRequestedPositionWithoutReplacingNeighbors() {
        val edited = JSONObject(
            RecordingScriptEditor.insertStep(
                source, 1, "press", """{"keycode":"BACK"}""",
            ),
        )
        val steps = edited.getJSONArray("steps")
        assertEquals(4, steps.length())
        assertEquals("wait", steps.getJSONObject(0).getString("action"))
        assertEquals("press", steps.getJSONObject(1).getString("action"))
        assertEquals("tap", steps.getJSONObject(2).getString("action"))
        assertEquals("text", steps.getJSONObject(3).getString("action"))
    }

    @Test
    fun insertsStepAtBeginningAndAtEnd() {
        val atStart = JSONObject(
            RecordingScriptEditor.insertStep(source, 0, "press", """{"keycode":"HOME"}"""),
        ).getJSONArray("steps")
        assertEquals("press", atStart.getJSONObject(0).getString("action"))

        val atEnd = JSONObject(
            RecordingScriptEditor.insertStep(source, 3, "press", """{"keycode":"BACK"}"""),
        ).getJSONArray("steps")
        assertEquals("press", atEnd.getJSONObject(3).getString("action"))
    }

    @Test(expected = IllegalArgumentException::class)
    fun refusesInsertWithInvalidActionParameters() {
        RecordingScriptEditor.insertStep(source, 1, "tap", """{"x":10}""")
    }
    @Test
    fun refusesToDuplicateWhenScriptAlreadyHasMaximumSteps() {
        val steps = org.json.JSONArray()
        repeat(10_000) {
            steps.put(JSONObject().put("action", "wait").put("params", JSONObject().put("seconds", 0)))
        }
        val fullScript = JSONObject().put("version", 1).put("name", "测试脚本").put("steps", steps).toString()

        org.junit.Assert.assertThrows(IllegalArgumentException::class.java) {
            RecordingScriptEditor.duplicateStep(fullScript, 0)
        }
    }

    @Test
    fun duplicatesStepWhenScriptIsBelowMaximumStepCount() {
        val steps = org.json.JSONArray()
        repeat(9_999) {
            steps.put(JSONObject().put("action", "wait").put("params", JSONObject().put("seconds", 0)))
        }
        val source = JSONObject().put("version", 1).put("name", "测试脚本").put("steps", steps).toString()

        val duplicated = JSONObject(RecordingScriptEditor.duplicateStep(source, 0))
            .getJSONArray("steps")
        assertEquals(10_000, duplicated.length())
    }

    @Test
    fun acceptsSdkSupportedImageScalesWhenEditingRecordedImageActions() {
        val imageScript = """
            {"version":1,"name":"测试脚本","steps":[
              {"action":"tap_image","params":{"template":"button.png"}},
              {"action":"wait_image","params":{"template":"button.png"}}
            ]}
        """.trimIndent()
        val edited = JSONObject(
            RecordingScriptEditor.updateStepParams(
                imageScript, 0,
                """{"template":"button.png","threshold":0.9,"scales":[0.8,1.0,1.2],"region":[0,0,100,100]}""",
            ),
        )
        val params = edited.getJSONArray("steps").getJSONObject(0).getJSONObject("params")
        assertEquals(3, params.getJSONArray("scales").length())
        assertEquals(0.9, params.getDouble("threshold"), 0.0001)
    }

    @Test
    fun acceptsSdkSupportedColorModeWhenEditingRecordedColorActions() {
        val colorScript = """
            {"version":1,"name":"测试脚本","steps":[
              {"action":"tap_color","params":{"rgb":[10,20,30]}},
              {"action":"wait_color","params":{"rgb":[10,20,30]}}
            ]}
        """.trimIndent()
        val edited = JSONObject(
            RecordingScriptEditor.updateStepParams(
                colorScript, 1,
                """{"rgb":[10,20,30],"mode":"euclidean","tolerance":100,"timeout":5,"interval":0.2}""",
            ),
        )
        val params = edited.getJSONArray("steps").getJSONObject(1).getJSONObject("params")
        assertEquals("euclidean", params.getString("mode"))
        assertEquals(100, params.getInt("tolerance"))
    }


    @Test
    fun acceptsSdkSupportedDoubleTapAndOptionalInterval() {
        val script = """{"version":1,"name":"测试脚本","steps":[
            {"action":"double_tap","params":{"x":10,"y":20}},
            {"action":"double_tap","params":{"x":30,"y":40,"interval":0.2}}
        ]}"""
        val edited = JSONObject(
            RecordingScriptEditor.updateStepParams(
                script, 1, """{"x":31,"y":41,"interval":0.3}""",
            ),
        )
        val params = edited.getJSONArray("steps").getJSONObject(1).getJSONObject("params")
        assertEquals(31, params.getInt("x"))
        assertEquals(41, params.getInt("y"))
        assertEquals(0.3, params.getDouble("interval"), 0.0001)
    }

    @Test
    fun acceptsSdkSupportedDragAction() {
        val script = """{"version":1,"name":"测试脚本","steps":[
            {"action":"drag","params":{"x1":10,"y1":20,"x2":30,"y2":40,"duration":0.8}}
        ]}"""
        val edited = JSONObject(
            RecordingScriptEditor.updateStepParams(
                script, 0,
                """{"x1":11,"y1":21,"x2":31,"y2":41,"duration":1.0}""",
            ),
        )
        val params = edited.getJSONArray("steps").getJSONObject(0).getJSONObject("params")
        assertEquals(11, params.getInt("x1"))
        assertEquals(21, params.getInt("y1"))
        assertEquals(31, params.getInt("x2"))
        assertEquals(41, params.getInt("y2"))
        assertEquals(1.0, params.getDouble("duration"), 0.0001)
    }


    @Test
    fun rejectsInvalidDoubleTapIntervalAndCoordinates() {
        val script = """{"version":1,"name":"测试脚本","steps":[
            {"action":"double_tap","params":{"x":10,"y":20}}
        ]}"""
        listOf(
            """{"x":10,"y":20,"interval":0.01}""",
            """{"x":10,"y":20,"interval":1.1}""",
            """{"x":10.5,"y":20}""",
            """{"x":true,"y":20}""",
            """{"x":-1,"y":20}""",
        ).forEach { params ->
            org.junit.Assert.assertThrows(IllegalArgumentException::class.java) {
                RecordingScriptEditor.updateStepParams(script, 0, params)
            }
        }
    }

    @Test
    fun rejectsInvalidDragCoordinatesAndDuration() {
        val script = """{"version":1,"name":"测试脚本","steps":[
            {"action":"drag","params":{"x1":10,"y1":20,"x2":30,"y2":40,"duration":0.8}}
        ]}"""
        listOf(
            """{"x1":10,"y1":20,"x2":30.5,"y2":40,"duration":0.8}""",
            """{"x1":10,"y1":20,"x2":30,"y2":40,"duration":0}""",
            """{"x1":10,"y1":20,"x2":30,"y2":40,"duration":-1}""",
            """{"x1":10,"y1":20,"x2":30,"y2":40,"duration":true}""",
        ).forEach { params ->
            org.junit.Assert.assertThrows(IllegalArgumentException::class.java) {
                RecordingScriptEditor.updateStepParams(script, 0, params)
            }
        }
    }


    @Test
    fun rejectsInvalidExistingActionParametersLikeSdk() {
        val invalidCases = listOf(
            "wait" to """{"seconds":-0.1}""",
            "press" to """{"keycode":""}""",
            "text" to """{"value":42}""",
            "tap_image" to """{"template":" "}""",
            "tap_image" to """{"template":"button.png","threshold":1.1}""",
            "tap_image" to """{"template":"button.png","scales":[]}""",
            "wait_image" to """{"template":"button.png","timeout":0}""",
            "tap_color" to """{"rgb":[0,0,256]}""",
            "tap_color" to """{"rgb":[1.0,0,0]}""",
            "tap_color" to """{"rgb":[0,0,0],"mode":"unsupported"}""",
            "tap_color" to """{"rgb":[0,0,0],"tolerance":256}""",
            "tap_text" to """{"target":" "}""",
            "tap_text" to """{"target":"登录","language":"unsupported"}""",
            "tap_text" to """{"target":"登录","exact":"true"}""",
            "wait_text" to """{"target":"登录","interval":0}""",
            "set_variable" to """{"name":"bad-name","value":1}""",
            "repeat" to """{"count":10001}""",
            "repeat" to """{"count":1.0}""",
            "if" to """{"left":1,"operator":"execute","right":2}""",
            "tap_image" to """{"template":"button.png","region":[0,0,0,100]}""",
            "tap_image" to """{"template":"button.png","region":[0,0,1.0,100]}""",
        )
        invalidCases.forEach { (action, params) ->
            val source = JSONObject()
                .put("version", 1)
                .put("name", "测试脚本")
                .put("steps", org.json.JSONArray().put(
                    JSONObject().put("action", action).put("params", JSONObject("{}")),
                ))
                .toString()
            org.junit.Assert.assertThrows(
                "Expected $action to reject $params",
                IllegalArgumentException::class.java,
            ) {
                RecordingScriptEditor.updateStepParams(source, 0, params)
            }

    }

    }

    @Test
    fun acceptsSdkValidExistingActionParameters() {
        val variableRef = JSONObject().put("$" + "var", "username").toString()
        val cases = listOf(
            "double_tap" to """{"x":0,"y":0,"interval":0.05}""",
            "text" to JSONObject().put("value", JSONObject(variableRef)).toString(),
            "tap_image" to """{"template":"button.png","threshold":0.9,"scales":[0.8,1.0,1.2],"region":[0,0,100,80]}""",
            "tap_color" to """{"rgb":[10,20,30],"mode":"euclidean","tolerance":442,"region":[0,0,100,80]}""",
            "wait_text" to """{"target":"登录","exact":true,"language":"zh-CN","timeout":5,"interval":0.2,"region":[0,0,100,80]}""",
            "set_variable" to """{"name":"user_name2","value":{"nested":[1,true,"ok"]}}""",
            "repeat" to """{"count":0}""",
            "if" to """{"left":1,"operator":"gte","right":0}""",
        )
        cases.forEach { (action, params) ->
            val source = JSONObject()
                .put("version", 1)
                .put("name", "测试脚本")
                .put("steps", org.json.JSONArray().put(
                    JSONObject().put("action", action).put("params", JSONObject("{}")),
                ))
                .toString()
            RecordingScriptEditor.updateStepParams(source, 0, params)
        }
    }

    @Test
    fun refusesDeletingControlMarkerThatWouldLeaveUnclosedBlock() {
        val source = """{"version":1,"name":"测试脚本","steps":[
            {"action":"repeat","params":{"count":2}},
            {"action":"wait","params":{"seconds":0}},
            {"action":"end_repeat","params":{}}
        ]}"""
        org.junit.Assert.assertThrows(IllegalArgumentException::class.java) {
            RecordingScriptEditor.deleteStep(source, 2)
        }
    }

    @Test
    fun refusesReorderingControlMarkersIntoInvalidNesting() {
        val source = """{"version":1,"name":"测试脚本","steps":[
            {"action":"repeat","params":{"count":2}},
            {"action":"wait","params":{"seconds":0}},
            {"action":"end_repeat","params":{}}
        ]}"""
        org.junit.Assert.assertThrows(IllegalArgumentException::class.java) {
            RecordingScriptEditor.moveStep(source, 2, 0)
        }
    }

    @Test
    fun refusesInsertingUnmatchedElseAndDuplicatingRepeatStart() {
        val empty = """{"version":1,"name":"测试脚本","steps":[]}"""
        org.junit.Assert.assertThrows(IllegalArgumentException::class.java) {
            RecordingScriptEditor.insertStep(empty, 0, "else", "{}")
        }

        val repeat = """{"version":1,"name":"测试脚本","steps":[
            {"action":"repeat","params":{"count":2}},
            {"action":"wait","params":{"seconds":0}},
            {"action":"end_repeat","params":{}}
        ]}"""
        org.junit.Assert.assertThrows(IllegalArgumentException::class.java) {
            RecordingScriptEditor.duplicateStep(repeat, 0)
        }
    }

    @Test
    fun acceptsProperlyNestedIfAndRepeatControlFlow() {
        val source = """{"version":1,"name":"测试脚本","steps":[
            {"action":"repeat","params":{"count":2}},
            {"action":"if","params":{"left":1,"operator":"eq","right":1}},
            {"action":"wait","params":{"seconds":0}},
            {"action":"else","params":{}},
            {"action":"tap","params":{"x":1,"y":2}},
            {"action":"end_if","params":{}},
            {"action":"end_repeat","params":{}}
        ]}"""
        assertEquals(7, RecordingScriptEditor.describe(source).size)
        val deleted = RecordingScriptEditor.deleteStep(source, 2)
        assertEquals(6, RecordingScriptEditor.describe(deleted).size)
    }


    @Test
    fun malformedControlFlowCanStillBeOpenedAndRepaired() {
        val malformed = """{"version":1,"name":"测试脚本","steps":[
            {"action":"else","params":{}}
        ]}"""
        assertEquals(1, RecordingScriptEditor.describe(malformed).size)
        val repaired = RecordingScriptEditor.deleteStep(malformed, 0)
        assertEquals(0, RecordingScriptEditor.describe(repaired).size)
    }


    @Test
    fun rejectsSdkInvalidScriptEnvelopeAndStepShapes() {
        val invalidScripts = listOf(
            """{"version":1,"steps":[]}""",
            """{"version":1,"name":" ","steps":[]}""",
            """{"version":1.0,"name":"test","steps":[]}""",
            """{"version":1,"name":"test","steps":[],"extra":true}""",
            """{"version":1,"name":"test","steps":[{"action":"tap","params":{},"extra":1}]}""",
            """{"version":1,"name":"test","steps":[{"action":"tap","params":[]}]}""",
        )
        invalidScripts.forEach { script ->
            org.junit.Assert.assertThrows(
                "Expected invalid script envelope to be rejected: $script",
                IllegalArgumentException::class.java,
            ) {
                RecordingScriptEditor.describe(script)
            }
        }
    }

    @Test
    fun rejectsScriptOverSdkStepLimitBeforeEditing() {
        val steps = org.json.JSONArray()
        repeat(10001) {
            steps.put(JSONObject().put("action", "wait").put("params", JSONObject().put("seconds", 0)))
        }
        val script = JSONObject()
            .put("version", 1)
            .put("name", "too many")
            .put("steps", steps)
            .toString()
        org.junit.Assert.assertThrows(IllegalArgumentException::class.java) {
            RecordingScriptEditor.describe(script)
        }
    }


    @Test
    fun rejectsDuplicateJsonFieldsIncludingEscapedEquivalentKeys() {
        val invalid = listOf(
            """{"version":1,"version":1,"name":"demo","steps":[]}""",
            """{"version":1,"name":"demo","steps":[{"action":"wait","action":"tap","params":{}}]}""",
            """{"version":1,"name":"demo","steps":[{"action":"tap","params":{"x":1,"x":2,"y":3}}]}""",
            """{"version":1,"name":"demo","steps":[{"action":"set_variable","params":{"name":"data","value":{"x":1,"\u0078":2}}}]}""",
        )
        invalid.forEach { source ->
            org.junit.Assert.assertThrows(
                IllegalArgumentException::class.java,
            ) { RecordingScriptEditor.describe(source) }
        }
    }

    @Test
    fun rejectsNonFiniteJsonNumbersAndMalformedUnicode() {
        listOf("NaN", "Infinity", "-Infinity", "1e9999").forEach { number ->
            val source = """{"version":1,"name":"demo","steps":[{"action":"set_variable","params":{"name":"data","value":$number}}]}"""
            org.junit.Assert.assertThrows(IllegalArgumentException::class.java) {
                RecordingScriptEditor.describe(source)
            }
        }
        val invalidUnicode = listOf(
            """{"version":1,"name":"\ud800","steps":[]}""",
            """{"version":1,"name":"demo","steps":[{"action":"text","params":{"value":"\ud800"}}]}""",
            """{"version":1,"name":"demo","steps":[{"action":"set_variable","params":{"name":"data","value":{"\udc00":1}}}]}""",
        )
        invalidUnicode.forEach { source ->
            org.junit.Assert.assertThrows(IllegalArgumentException::class.java) {
                RecordingScriptEditor.describe(source)
            }
        }
    }

    @Test
    fun rejectsOverBudgetAndOverNestedScriptJsonBeforeOrgJsonParsing() {
        val valid = """{"version":1,"name":"demo","steps":[]}"""
        val oversized = valid + " ".repeat(16 * 1024 * 1024)
        org.junit.Assert.assertThrows(IllegalArgumentException::class.java) {
            RecordingScriptEditor.describe(oversized)
        }

        val nested = "[".repeat(65) + "0" + "]".repeat(65)
        val deeplyNested = """{"version":1,"name":"demo","steps":[{"action":"set_variable","params":{"name":"data","value":$nested}}]}"""
        org.junit.Assert.assertThrows(IllegalArgumentException::class.java) {
            RecordingScriptEditor.describe(deeplyNested)
        }
    }

    @Test
    fun acceptsEscapedDuplicateLookingKeysAndValidUnicodePairs() {
        val valid = """{"version":1,"name":"\ud83d\ude00","steps":[{"action":"set_variable","params":{"name":"data","value":{"x":1,"y":2}}}]}"""
        assertEquals(1, RecordingScriptEditor.describe(valid).size)
    }


    @Test
    fun acceptsArbitraryPrecisionJsonIntegersLikePythonSdk() {
        val hugeInteger = "9".repeat(400)
        val variableScript = """{"version":1,"name":"demo","steps":[{"action":"set_variable","params":{"name":"data","value":$hugeInteger}}]}"""
        assertEquals(1, RecordingScriptEditor.describe(variableScript).size)

        val conditionScript = """{"version":1,"name":"demo","steps":[{"action":"if","params":{"left":$hugeInteger,"operator":"eq","right":$hugeInteger}},{"action":"end_if","params":{}}]}"""
        assertEquals(2, RecordingScriptEditor.describe(conditionScript).size)
    }


    @Test
    fun rejectsEditedScriptWhenPrettySerializedOutputExceedsSdkByteBudget() {
        val maxBytes = 16 * 1024 * 1024
        fun script(value: String): String {
            val steps = org.json.JSONArray()
                .put(
                    JSONObject()
                        .put("action", "set_variable")
                        .put("params", JSONObject().put("name", "data").put("value", value)),
                )
                .put(
                    JSONObject()
                        .put("action", "wait")
                        .put("params", JSONObject().put("seconds", 0)),
                )
            return JSONObject()
                .put("version", 1)
                .put("name", "demo")
                .put("steps", steps)
                .toString()
        }
        val empty = script("")
        val valueLength = maxBytes - 1 - empty.toByteArray(Charsets.UTF_8).size
        val input = script("x".repeat(valueLength))
        assertTrue(input.toByteArray(Charsets.UTF_8).size < maxBytes)

        org.junit.Assert.assertThrows(IllegalArgumentException::class.java) {
            RecordingScriptEditor.updateWaitSeconds(input, 1, 0.5)
        }
    }


    @Test
    fun rejectsDuplicateFieldsInEditedActionParametersBeforeOrgJsonNormalization() {
        val duplicateParams = listOf(
            """{"x":40,"x":50,"y":60}""",
            """{"x":40,"\\u0078":50,"y":60}""",
        )
        duplicateParams.forEach { params ->
            org.junit.Assert.assertThrows(IllegalArgumentException::class.java) {
                RecordingScriptEditor.updateStepParams(source, 1, params)
            }
            org.junit.Assert.assertThrows(IllegalArgumentException::class.java) {
                RecordingScriptEditor.insertStep(source, 1, "tap", params)
            }
        }
    }

    @Test
    fun rejectsMalformedAndNonFiniteEditedActionParameterJson() {
        val invalidParams = listOf(
            """{"x":40,"y":NaN}""",
            """{"x":40,"y":1e9999}""",
            """{"x":40,"y":"\\ud800"}""",
            """{"x":40,"y":60} trailing""",
        )
        invalidParams.forEach { params ->
            org.junit.Assert.assertThrows(IllegalArgumentException::class.java) {
                RecordingScriptEditor.updateStepParams(source, 1, params)
            }
        }
    }


    @Test
    fun rejectsFullScriptsWhoseStepsDoNotMatchSdkActionSchema() {
        val invalidScripts = listOf(
            """{"version":1,"name":"demo","steps":[{"action":"unknown_action","params":{}}]}""",
            """{"version":1,"name":"demo","steps":[{"action":"tap","params":{"x":1}}]}""",
            """{"version":1,"name":"demo","steps":[{"action":"wait","params":{"seconds":-1}}]}""",
            """{"version":1,"name":"demo","steps":[{"action":"repeat","params":{"count":1.5}},{"action":"end_repeat","params":{}}]}""",
            """{"version":1,"name":"demo","steps":[{"action":"text","params":{"value":42}}]}""",
        )
        invalidScripts.forEach { script ->
            org.junit.Assert.assertThrows(IllegalArgumentException::class.java) {
                RecordingScriptEditor.describe(script)
            }
        }
    }

    @Test
    fun acceptsValidFullScriptStepSchemaAcrossActionFamilies() {
        val valid = """{"version":1,"name":"demo","steps":[
            {"action":"tap","params":{"x":1,"y":2}},
            {"action":"wait","params":{"seconds":0}},
            {"action":"set_variable","params":{"name":"n","value":123456789012345678901234567890}},
            {"action":"if","params":{"left":1,"operator":"eq","right":1}},
            {"action":"else","params":{}},
            {"action":"end_if","params":{}}
        ]}"""
        assertEquals(6, RecordingScriptEditor.describe(valid).size)
    }

    @Test
    fun acceptsSdkValidExistingActionParameters() {
        val variableRef = JSONObject().put("$" + "var", "username").toString()
        val cases = listOf(
            "double_tap" to """{"x":0,"y":0,"interval":0.05}""",
            "text" to JSONObject().put("value", JSONObject(variableRef)).toString(),
            "tap_image" to """{"template":"button.png","threshold":0.9,"scales":[0.8,1.0,1.2],"region":[0,0,100,80]}""",
            "tap_color" to """{"rgb":[10,20,30],"mode":"euclidean","tolerance":442,"region":[0,0,100,80]}""",
            "wait_text" to """{"target":"登录","exact":true,"language":"zh-CN","timeout":5,"interval":0.2,"region":[0,0,100,80]}""",
            "set_variable" to """{"name":"user_name2","value":{"nested":[1,true,"ok"]}}""",
            "repeat" to """{"count":0}""",
            "if" to """{"left":1,"operator":"gte","right":0}""",
        )
        cases.forEach { (action, params) ->
            val steps = org.json.JSONArray().put(
                JSONObject().put("action", action).put("params", JSONObject(params)),
            )
            when (action) {
                "repeat" -> steps.put(JSONObject().put("action", "end_repeat").put("params", JSONObject()))
                "if" -> steps.put(JSONObject().put("action", "end_if").put("params", JSONObject()))
            }
            val source = JSONObject()
                .put("version", 1)
                .put("name", "测试脚本")
                .put("steps", steps)
                .toString()
            RecordingScriptEditor.updateStepParams(source, 0, params)
        }
    }

}
