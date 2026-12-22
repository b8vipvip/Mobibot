package com.mobibot.android.runtime

import android.content.Context
import com.chaquo.python.PyObject
import com.chaquo.python.Python
import com.chaquo.python.android.AndroidPlatform

class PythonRuntimeHost(context: Context) {
    private val applicationContext = context.applicationContext

    @Synchronized
    fun module(): PyObject {
        if (!Python.isStarted()) {
            Python.start(AndroidPlatform(applicationContext))
        }
        return Python.getInstance().getModule("mobibot_android_entry")
    }

    fun runtimeInfo(): String = module().callAttr("runtime_info").toString()
}
