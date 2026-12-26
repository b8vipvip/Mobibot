# Android 语义录制增量读取（#172）

仅供进程内调用。启动后取得 activeSessionId，按设备与会话调用 readBatch。首次 after 为 0，每次读取 1 至 128 条。确认消费后才提交 next_cursor。has_more 为真时继续读取。空页可检查会话状态。重复读取不会删除记录，消费者按会话和 sequence 去重。

version 为 1。序号从 1 开始。dropped_events 是累计淘汰数，lost_since_cursor 只统计游标之后已淘汰的条数。沿用原有字段白名单和不可回放标记。Android 时间仅用于溯源。停止、撤权或屏幕尺寸变化后拒绝读取，旧回调不能写入或停止新会话。

设备标识和会话号只用于隔离，不能证明调用者身份。本批没有开放网络端口。后续需在已授权 ADB 通道绑定桌面会话、验证双方授权、设置超时，并由桌面接收时钟排序。尚未进行 Android 到 Windows 真机验收。

## Python 接收端

桌面录制启动且手机授权后，为本次连接创建 SemanticReceiver。按 cursor 单次串行请求，将请求发出时绑定的桌面录制 ID 作为 desktop_session 传给 accept。每页使用同一个桌面接收时间，保留 Android 原始时间。重复或乱序页抛出 ValueError，整页不写入。lost 统计未读就被淘汰的事件。

每十秒内需接收有效页（可为空），超时在下次接收时检查。断连、撤权、暂停和切换设备时调用方须立即 close，重新授权后创建新对象。此接口尚未接入实际传输或桌面按钮。

## ADB 单次配对（替代前述未接入传输的状态）

先让本机 ADB 服务运行并确认设备已授权。手机启动语义录制，再点击允许共享。该授权包含本次录制缓冲区已有记录。桌面工作线程启动 OperationRecorder 后用 AdbSemanticSession(recorder, code) 输入手机显示的 16 位数字字符串。每秒调用 poll()，在 finally 中调用 close()。手机再次点击可停止共享。本批提供 SDK 接口，Windows 界面尚未接线。

客户端连接本机 5037，通过 host:transport 选择录制设备，再请求 localabstract。配对码前半用于随机抽象套接字名，后半作为单次校验值。只接受 shell UID 2000，首次连接失败即失效。60 秒内需配对，连接后读取超时 10 秒。会话使用 ASCII UUID，游标为大端 8 字节，响应为大端 4 字节长度和 UTF-8 JSON。仅把该连接的 android-local 映射到已选序列号。

信任本机 ADB 服务和已授权主机，配对不能抵御已被控制的主机。不要记录配对码。断开后重新配对会从缓冲区起点读取，应新建桌面录制以免重复。待实测厂商系统对套接字的限制、撤权和旋转、双机隔离及 Windows 展示。


## 64 位丢失计数与游标

Android 缓冲区的累计 dropped_events 使用有符号 64 位计数，避免长时间录制时 32 位计数回绕并破坏序号、lost_since_cursor 和 next_cursor。批次序号与 Python SDK 接收端均按 64 位非负整数校验；事件行数仍受每页 128 条和缓冲容量限制。回归覆盖淘汰后首批丢失计数、跨页序号连续性，以及超过 2^31 的 SDK 接收计数。


## Android 事件间隔与时钟域

桌面接收端不比较 Android 与 Windows 的绝对单调时钟值。它保留 Android 原始 elapsed_realtime_ns，并在同一 Android 会话内按事件源时间戳的非负差值恢复观察事件之间的毫秒间隔；首次观察使用桌面录制器已有的时间基准。批次跨页继续计算，空页不重置基准；乱序/倒退的 Android 时间戳使整页原子拒绝。设备重启或重新授权应开启新会话。


## 来源时间戳单调性

Android 缓冲区只接受非负且不倒退的 elapsed_realtime_ns。若来源时间戳倒退，当前语义录制立即以 source_timestamp_regressed 停止，保留此前有效事件并拒绝异常事件；新录制会话重新建立时间基准。这样可在 Android 侧阻止异常页进入桌面接收端，避免整页被拒绝或跨页时间线污染。


## 增量批次 JSON 顶层字段与终止快照分离

- `readBatch()` 的在线增量响应严格匹配 Python `SemanticReceiver` 的版本 1 header：`version`、`source`、`session_id`、`coordinate_precision`、`replayable`、`events`、`dropped_events`、`lost_since_cursor`、`next_cursor`、`has_more`。
- `stop_reason` 仅属于录制结束后的最终快照，不属于活动会话的增量页；增量页不得附加该字段，否则 Python 接收端的精确字段白名单会拒绝整页。
- Android 单测逐字段核对非空页与空页 envelope；最终停止快照仍单独验证停止原因字段。


## 来源时钟倒退时的会话所有者清理

- 若缓冲区检测到 Android 来源时间戳倒退，会立即停止并保留此前有效事件。
- 事件源所有者必须同步感知缓冲区的自发停止：清空活动 session 身份、关闭该 session 的 ADB 共享观察者，并解绑无障碍回调；不能只依赖下一次轮询发现读取失败。
- 新会话可在清理后重新授权；旧回调不得写入新会话，旧共享通道不得延迟到新会话停止时才被关闭。
- Android 单测覆盖回退事件、观察者恰好通知一次、回调解绑、终止原因保留及旧回调拒绝。


## 空增量页与心跳契约回归

- 初始空缓冲区和消费者追平最新游标时，`readBatch()` 都返回完整且相同的 version 1 header；`events=[]`、`has_more=false`，游标与丢失计数保持稳定。
- 空页仍是有效心跳，可刷新 Python `SemanticReceiver` 的十秒活动期限，但不能改变事件时间基准、丢失计数或游标。
- 空页若声明 `has_more=true` 属于不一致协议，必须整页拒绝且不提交任何状态。
- Android 与 Python 单测分别覆盖初始空页、追平空页、有效空心跳和错误 has_more 标志。


## 语义坐标证据的边界校验

- 含 `view_bounds` 的行必须精确提供 `left/top/right/bottom` 四个整数，不允许布尔值、额外文本字段、负坐标、反向矩形或超出本次录制屏幕尺寸的坐标。
- 不含坐标的行必须显式使用 `coordinate_kind=none` 和 `confidence=semantic_only`；有边界证据时必须使用 `view_bounds` 与 `estimated`。
- 桌面接收端先在独立 recorder 副本中验证整页，只有全部行有效才提交事件、游标、丢失计数和时间基准。任何一行坐标异常都不能留下部分记录。
- ADB 传输层只接受 Android 端固定的 `android-local` 设备标识，再映射到用户本次明确选择的设备；传输层不得自行接受或覆盖其它设备身份。
- 回归覆盖缺失/额外边界字段、bool 坐标、负值、反向矩形、屏幕外坐标、不可变坐标快照及 ADB 设备身份异常。
