# Python 自动化脚本格式与执行器

## 脚本文件

Mobibot 脚本使用 UTF-8 JSON，版本字段固定为 1：

\`\`\`json
{
  "version": 1,
  "name": "登录流程",
  "steps": [
    {"action": "tap", "params": {"x": 420, "y": 860}},
    {"action": "text", "params": {"value": "测试账号"}},
    {"action": "wait", "params": {"seconds": 1.0}},
    {"action": "press", "params": {"keycode": "KEYCODE_ENTER"}}
  ]
}
\`\`\`

## 支持动作

- tap：点击坐标。
- long_press：长按坐标。
- swipe：从起点滑动到终点。
- text：输入文本。
- press：发送 Android 按键码。
- wait：等待指定秒数。
- tap_image / wait_image：使用模板图片定位/等待，模板由调用方的 asset_loader 提供。
- tap_color / wait_color：按 RGB 和容差定位/等待。

## Python 使用

\`\`\`python
from mobibot import AdbClient, Phone
from mobibot.script import AutomationScript, ScriptRunner

phone = Phone(AdbClient(), "设备序列号")
script = AutomationScript.from_json(open("登录流程.json", encoding="utf-8").read())
runner = ScriptRunner(phone)
runner.run(
    script,
    asset_loader=lambda name: open(f"templates/{name}", "rb").read(),
    on_step=lambda index, step: print("正在执行", index + 1, step.action),
    should_cancel=lambda: False,
)
\`\`\`

## 录制器

ScriptRecorder 提供 start / record / stop，可由桌面端的点击、长按、滑动、文本输入事件调用 record()，最后生成 AutomationScript 并保存为 JSON。录制器不直接监听设备事件；桌面端需要把用户操作事件接入它。

## 执行约束

- 脚本版本、动作类型、参数和数量在载入时校验。
- 运行器逐步执行，并提供步骤回调、取消检查和带步骤编号的异常。
- 视觉模板通过 asset_loader 加载，脚本不允许自行执行任意文件路径操作。
- 桌面端必须把 ScriptRunner.run() 放入工作线程，不能阻塞 Qt 主线程。
- 已支持 set_variable、if/else/end_if、repeat/end_repeat，支持嵌套循环及条件块。
- ScriptExecutionControl 支持线程安全暂停、继续、单步执行。
- 可通过 add_breakpoint(index)、remove_breakpoint(index)、toggle_breakpoint(index) 管理步骤断点；断点索引从 0 开始。
- ScriptRunner.run() 的 on_breakpoint(index, step) 在命中断点、动作执行前触发；执行控制器自动暂停，调用 resume() 继续或 step() 单步放行。
- 断点仅对当前运行会话生效，不写入 JSON 脚本文件；重新运行时应由桌面端重新装载断点集合。
- 暂不支持函数、条件表达式编辑器和并行任务；后续由可视化脚本编辑器逐步增加。


### 中断后的步骤重放策略

每个 `ScriptStep` 提供 `replay_policy` 元数据：

- `safe`：只用于等待/观察、变量赋值及纯控制流步骤；表示单个步骤本身没有设备写入副作用。
- `confirm`：点击、长按、滑动、拖动、输入、按键及视觉定位后点击等设备写入动作，重做前必须由用户核对设备状态并明确确认。

该字段不是断点续跑许可，也不证明设备状态、变量、应用页面或循环执行上下文已经恢复。即使最近完成的步骤标记为 `safe`，当前版本也不会在进程死亡后自动续跑；任何中断任务都先进入人工复核。只有未来具备完整检查点、变量/控制流快照、设备状态核验和幂等约束后，才可评估显式恢复能力。

### 取消与动作发送边界

结构化执行器在步骤回调、模板资源读取、视觉识别和屏幕尺寸验证后再次检查取消请求；设备 SDK 在实际后端调用前检查取消。双击的两次点击间也可被取消，若首次已发送则明确提示可能存在部分操作。等待图片、颜色或文字期间，取消后不提交迟到匹配结果。

取消只阻止尚未发送的后续操作，不能撤回已交给设备系统的手势或保证回滚。执行时如设备连接中断或操作结果不明确，需由用户核对设备状态；不会自动重放。
