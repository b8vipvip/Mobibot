"""Python 源码级调试后端，提供断点暂停、继续、单步和变量快照。"""
from __future__ import annotations

import bdb
import linecache
import queue
import threading
import traceback
from pathlib import Path
from typing import Callable


class PythonDebugSession:
    """在独立调试线程执行脚本；控制命令由 UI 线程安全投递。"""

    def __init__(
        self,
        source: str,
        filename: str,
        breakpoints: set[int] | frozenset[int],
        on_event: Callable[[dict], None],
    ) -> None:
        self.source = source
        self.filename = str(Path(filename).resolve())
        self.breakpoints = frozenset(int(line) for line in breakpoints if int(line) > 0)
        self.on_event = on_event
        self._commands: queue.Queue[str] = queue.Queue()
        self._thread: threading.Thread | None = None
        self._debugger: bdb.Bdb | None = None
        self._finished = threading.Event()
        self._has_paused = False
        self._stop_requested = threading.Event()

    @property
    def is_running(self) -> bool:
        return self._thread is not None and self._thread.is_alive()

    @property
    def is_finished(self) -> bool:
        return self._finished.is_set()

    def start(self) -> None:
        if self._thread is not None:
            raise RuntimeError("调试会话不能重复启动")
        self._thread = threading.Thread(target=self._run, name="MobibotPythonDebugger", daemon=True)
        self._thread.start()

    def command(self, action: str) -> None:
        if action not in {"continue", "step", "next", "stop"}:
            raise ValueError(f"不支持的调试命令：{action}")
        if self.is_finished:
            return
        if action == "stop":
            self._stop_requested.set()
        self._commands.put(action)

    def wait(self, timeout: float | None = None) -> bool:
        return self._finished.wait(timeout)

    @staticmethod
    def _snapshot(namespace: dict) -> dict[str, str]:
        result: dict[str, str] = {}
        for name, value in namespace.items():
            if name.startswith("__"):
                continue
            try:
                rendered = repr(value)
            except Exception:
                rendered = f"<{type(value).__name__}>"
            result[name] = rendered[:1000]
        return result

    def _emit(self, event: dict) -> None:
        try:
            self.on_event(event)
        except Exception:
            # UI 回调故障不能让被调试脚本在未报告的状态下崩溃。
            pass

    def _run(self) -> None:
        session = self

        class _Debugger(bdb.Bdb):
            def trace_dispatch(self, frame, event, arg):
                if session._stop_requested.is_set():
                    raise bdb.BdbQuit
                return super().trace_dispatch(frame, event, arg)

            def set_continue(self) -> None:
                self._set_stopinfo(self.botframe, None, -1)

            def user_line(self, frame) -> None:
                if not session._has_paused and (self.canonic(frame.f_code.co_filename) != self.canonic(session.filename)
                        or frame.f_lineno not in session.breakpoints):
                    # 保持逐行 trace，避免 set_continue 在部分解释器版本中
                    # 因断点表尚未建立而关闭 tracing。
                    self.set_step()
                    return
                session._has_paused = True
                stack = []
                current = frame
                while current is not None:
                    if current.f_code.co_filename == session.filename:
                        stack.append({
                            "filename": current.f_code.co_filename,
                            "line": current.f_lineno,
                            "function": current.f_code.co_name,
                            "locals": session._snapshot(current.f_locals),
                        })
                    current = current.f_back
                stack.reverse()
                session._emit({
                    "type": "paused",
                    "filename": frame.f_code.co_filename,
                    "line": frame.f_lineno,
                    "function": frame.f_code.co_name,
                    "locals": session._snapshot(frame.f_locals),
                    "globals": session._snapshot(frame.f_globals),
                    "stack": stack,
                })
                while True:
                    action = session._commands.get()
                    if action == "continue":
                        self.set_continue()
                        return
                    if action == "step":
                        self.set_step()
                        return
                    if action == "next":
                        self.set_next(frame)
                        return
                    if action == "stop":
                        session._stop_requested.set()
                        self.set_quit()
                        return

        try:
            debugger = _Debugger()
            cache_key = debugger.canonic(self.filename)
            previous_cache = linecache.cache.get(cache_key)
            self._debugger = debugger
            # 让 bdb 在内存源码（含尚未保存的编辑内容）上也能校验断点行。
            source_lines = self.source.splitlines(keepends=True)
            linecache.cache[cache_key] = (
                len(self.source), None, source_lines, self.filename
            )
            for line in self.breakpoints:
                debugger.set_break(self.filename, line)
            namespace = {"__name__": "__main__", "__file__": self.filename}
            code = compile(self.source, self.filename, "exec")
            debugger.runctx(code, namespace, namespace)
            self._emit({"type": "stopped" if self._stop_requested.is_set() else "finished"})
        except bdb.BdbQuit:
            self._emit({"type": "stopped"})
        except BaseException as exc:
            self._emit({
                "type": "exception",
                "exception": type(exc).__name__,
                "message": str(exc),
                "traceback": traceback.format_exc(),
            })
        finally:
            if self._debugger is not None:
                self._debugger.clear_all_breaks()
                if previous_cache is None:
                    linecache.cache.pop(cache_key, None)
                else:
                    linecache.cache[cache_key] = previous_cache
            self._finished.set()
