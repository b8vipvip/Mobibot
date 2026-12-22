# Android 语义录制增量读取（#172）

仅供进程内调用。启动后取得 activeSessionId，按设备与会话调用 readBatch。首次 after 为 0，每次读取 1 至 128 条。确认消费后才提交 next_cursor。has_more 为真时继续读取。空页可检查会话状态。重复读取不会删除记录，消费者按会话和 sequence 去重。

version 为 1。序号从 1 开始。dropped_events 是累计淘汰数，lost_since_cursor 只统计游标之后已淘汰的条数。沿用原有字段白名单和不可回放标记。Android 时间仅用于溯源。停止、撤权或屏幕尺寸变化后拒绝读取，旧回调不能写入或停止新会话。

设备标识和会话号只用于隔离，不能证明调用者身份。本批没有开放网络端口。后续需在已授权 ADB 通道绑定桌面会话、验证双方授权、设置超时，并由桌面接收时钟排序。尚未进行 Android 到 Windows 真机验收。

## Python 接收端

桌面录制启动且手机授权后，为本次连接创建 SemanticReceiver。按 cursor 单次串行请求，将请求发出时绑定的桌面录制 ID 作为 desktop_session 传给 accept。每页使用同一个桌面接收时间，保留 Android 原始时间。重复或乱序页抛出 ValueError，整页不写入。lost 统计未读就被淘汰的事件。

每十秒内需接收有效页（可为空），超时在下次接收时检查。断连、撤权、暂停和切换设备时调用方须立即 close，重新授权后创建新对象。此接口尚未接入实际传输或桌面按钮。
