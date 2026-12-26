# Android 投屏采集器切换生命周期

## 旋转与显示尺寸变化

`MediaProjectionCaptureService.refreshDisplayMetrics()` 在同一个生命周期锁内重建 ImageReader。旧 reader 可能仍有已排队的回调，因此必须先在 `frameLock` 下把 `CaptureFrameMailbox` 的当前 source 切换到新 reader，再调用 VirtualDisplay 的 `resize()` 和 `setSurface()`。

这个顺序形成明确的 reader fence：

1. 创建新的 ImageReader，但尚未把它绑定到 VirtualDisplay。
2. 在 `frameLock` 下发布新 reader 为 mailbox source；这会清除已接收但尚未消费的旧帧，并保留当前请求。
3. 调整 VirtualDisplay 尺寸并切换 surface。
4. 更新服务当前 reader 与捕获宽高/密度。
5. 解绑并关闭旧 reader。

旧 reader 在步骤 2 后到达的回调不能再 claim 请求，也不能 complete 当前请求。新 reader 仍可满足原请求；若切换失败，则停止整个授权采集并清理 mailbox，不返回旧坐标空间帧。

## 锁与回调约束

- 生命周期变更持有 `lifecycleLock`；mailbox 状态变更持有 `frameLock`。
- ImageReader 回调只在短临界区内检查/claim/complete；图像复制与编码在锁外执行。
- reader 失败回调先在 `frameLock` 下撤销当前 source，再把服务停止动作投递到 worker，避免回调线程与生命周期锁形成反向等待。
- 旋转期间不混用旧、新尺寸的帧；未被当前请求消费的旧帧也必须失效。

## 验证边界

Kotlin 单测覆盖 mailbox source 切换后旧回调不能 claim/complete、新 reader 可以继续满足原请求。该测试验证状态机与并发边界，不替代 Android 真机旋转、投屏连续帧和厂商 ImageReader 行为验收。