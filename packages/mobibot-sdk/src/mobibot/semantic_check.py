"""手机语义录制链路自检，仅输出汇总数据。"""

import argparse
import getpass
import json
import sys
import time
import warnings
from collections import Counter
from collections.abc import Sequence

from mobibot.adb import AdbClient
from mobibot.errors import AdbNotFoundError, MobibotError
from mobibot.models import DeviceState
from mobibot.recording import OperationRecorder
from mobibot.semantic_adb import AdbSemanticSession


def _sample(link: AdbSemanticSession, seconds: int, report: dict[str, object]) -> str:
    for _ in range(64):
        if not link.poll():
            break
    else:
        return "历史事件未排空，请重新开始手机录制"
    report["基线序号"] = link.receiver.cursor
    before = link.receiver.lost
    print("请现在点击并滚动手机，保持屏幕方向不变。", file=sys.stderr, flush=True)
    counts: Counter[str] = Counter()
    report["动作次数"] = counts
    end = time.monotonic() + seconds
    while time.monotonic() < end:
        rows = link.poll()
        for event in rows:
            if event.replayable:
                return "检测到可回放标记异常"
            counts[str(event.params["semantic_action"])] += 1
        report["采样丢失"] = link.receiver.lost - before
        if not rows:
            time.sleep(0.2)
    if link.receiver.lost != before:
        return "采样期间发生丢失"
    if not counts["view_clicked"] or not counts["view_scrolled"]:
        return "未同时收到点击和滚动"
    return "采样通过"


def check(serial: str, seconds: int, report: dict[str, object]) -> str:
    stage = "设备检查"
    try:
        device = AdbClient().get_device_info(serial)
        if device.state == DeviceState.UNAUTHORIZED:
            return "请在手机确认 USB 调试授权"
        if not device.is_ready:
            return "设备离线或未就绪"
        size = device.screen_size
        if size is None:
            return "无法读取屏幕尺寸"
        report["API"] = device.android_api_level
        report["采样秒数"] = seconds
        report["尺寸"] = [size.width, size.height]
        recorder = OperationRecorder()
        recorder.start(serial, size.width, size.height,
                       "landscape" if size.width >= size.height else "portrait")
        stage = "配对"
        with warnings.catch_warnings():
            warnings.simplefilter("error", getpass.GetPassWarning)
            code = getpass.getpass("手机一次性配对码（输入不显示）：")
        link = AdbSemanticSession(recorder, code, approved_device=device)
        try:
            stage = "读取基线或采样"
            return _sample(link, seconds, report)
        finally:
            link.close()
    except AdbNotFoundError:
        return "未找到 adb，请安装 Android Platform Tools 并检查 PATH"
    except (getpass.GetPassWarning, EOFError):
        return "请在支持隐藏输入的交互终端运行"
    except TimeoutError:
        return stage + "超时"
    except (MobibotError, OSError, ValueError, KeyError, TypeError, RuntimeError):
        return stage + "失败，请核对设备、授权及手机共享状态"


def main(argv: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--serial", required=True, help="指定 adb devices 中的设备")
    parser.add_argument("--seconds", type=int, choices=(10, 30, 60), default=30)
    args = parser.parse_args(argv)
    report: dict[str, object] = {}
    try:
        result = check(args.serial, args.seconds, report)
    except KeyboardInterrupt:
        result = "已取消"
    report["结果"] = result
    print(json.dumps(report, ensure_ascii=False))
    return 0 if result == "采样通过" else 1


if __name__ == "__main__":
    sys.exit(main())
