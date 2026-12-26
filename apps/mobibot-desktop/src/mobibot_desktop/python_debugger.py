"""Python 源码级调试后端，提供断点暂停、继续、单步和变量快照。"""
from __future__ import annotations

import ast
import bdb
import operator
import linecache
import math
import queue
import threading
import traceback
from pathlib import Path
from typing import Callable


class DebugExpressionError(ValueError):
    """调试表达式不符合安全求值子集。"""


def safe_evaluate_expression(
    expression: str,
    local_values: dict[str, object],
    global_values: dict[str, object] | None = None,
) -> object:
    """只解释受限 AST；禁止调用、属性访问、赋值、导入及内置函数。"""
    if not expression or len(expression) > 256:
        raise DebugExpressionError("表达式不能为空且长度不能超过 256 个字符")
    try:
        root = ast.parse(expression, mode="eval")
    except SyntaxError as exc:
        raise DebugExpressionError(f"表达式语法错误：{exc.msg}") from exc
    nodes = list(ast.walk(root))
    if len(nodes) > 64:
        raise DebugExpressionError("表达式过于复杂")
    remaining = 512
    namespace: dict[str, object] = {}

    def sanitize(value: object, depth: int = 0) -> object:
        nonlocal remaining
        remaining -= 1
        if remaining < 0 or depth >= 5:
            raise DebugExpressionError("变量快照超出安全预算")
        kind = type(value)
        if value is None or kind is bool:
            return value
        if kind is int:
            if value.bit_length() > 4096:
                raise DebugExpressionError("变量整数过大")
            return value
        if kind is float:
            if not math.isfinite(value):
                raise DebugExpressionError("变量浮点值必须为有限值")
            return value
        if kind is str:
            if len(value) > 1000:
                raise DebugExpressionError("变量字符串过长")
            return value
        if kind is list or kind is tuple:
            if len(value) > 100:
                raise DebugExpressionError("变量容器过大")
            items = [sanitize(item, depth + 1) for item in value]
            return items if kind is list else tuple(items)
        if kind is dict:
            if len(value) > 100:
                raise DebugExpressionError("变量容器过大")
            result = {}
            for key, item in value.items():
                safe_key = sanitize(key, depth + 1)
                key_type = type(safe_key)
                if not (safe_key is None or key_type is str or key_type is int
                        or key_type is float or key_type is bool):
                    raise DebugExpressionError("不支持该字典键类型")
                result[safe_key] = sanitize(item, depth + 1)
            return result
        raise DebugExpressionError("不支持安全求值的变量类型")

    def lookup(name: str) -> object:
        if name.startswith("__"):
            raise DebugExpressionError(f"变量不存在：{name}")
        if name in namespace:
            return namespace[name]
        for values in (local_values, global_values):
            if values is None:
                continue
            if type(values) is not dict:
                raise DebugExpressionError("不支持该变量命名空间")
            for index, (key, value) in enumerate(values.items()):
                if index >= 10_000:
                    raise DebugExpressionError("变量命名空间超出安全预算")
                if type(key) is str and key == name:
                    namespace[name] = sanitize(value)
                    return namespace[name]
        raise DebugExpressionError(f"变量不存在：{name}")

    binary = {
        ast.Add: operator.add, ast.Sub: operator.sub,
        ast.Mult: operator.mul, ast.Div: operator.truediv,
        ast.FloorDiv: operator.floordiv, ast.Mod: operator.mod,
    }
    unary = {ast.UAdd: operator.pos, ast.USub: operator.neg, ast.Not: operator.not_}
    comparisons = {
        ast.Eq: operator.eq, ast.NotEq: operator.ne,
        ast.Lt: operator.lt, ast.LtE: operator.le,
        ast.Gt: operator.gt, ast.GtE: operator.ge,
    }

    def evaluate(node: ast.AST) -> object:
        if isinstance(node, ast.Expression):
            return evaluate(node.body)
        if isinstance(node, ast.Constant):
            if isinstance(node.value, (str, int, float, bool, type(None))):
                return sanitize(node.value)
            raise DebugExpressionError("不支持该常量类型")
        if isinstance(node, ast.Name):
            return lookup(node.id)
        if isinstance(node, (ast.List, ast.Tuple)):
            values = [evaluate(item) for item in node.elts]
            return values if isinstance(node, ast.List) else tuple(values)
        if isinstance(node, ast.Dict):
            return {evaluate(k): evaluate(v) for k, v in zip(node.keys, node.values)}
        if isinstance(node, ast.UnaryOp) and type(node.op) in unary:
            value = evaluate(node.operand)
            if not isinstance(value, (int, float, bool)):
                raise DebugExpressionError("一元运算仅支持数字和布尔值")
            return unary[type(node.op)](value)
        if isinstance(node, ast.BinOp) and type(node.op) in binary:
            left, right = evaluate(node.left), evaluate(node.right)
            if not isinstance(left, (int, float, bool)) or not isinstance(right, (int, float, bool)):
                raise DebugExpressionError("算术运算仅支持数字，禁止容器扩张")
            try:
                result = binary[type(node.op)](left, right)
            except (ArithmeticError, TypeError, ValueError) as exc:
                raise DebugExpressionError(f"算术求值失败：{exc}") from exc
            if type(result) is int and result.bit_length() > 4096:
                raise DebugExpressionError("整数结果过大")
            if type(result) is float and not math.isfinite(result):
                raise DebugExpressionError("浮点结果必须为有限值")
            return result
        if isinstance(node, ast.Subscript):
            value, index = evaluate(node.value), evaluate(node.slice)
            if type(value) not in (list, tuple, dict, str):
                raise DebugExpressionError("下标访问仅支持内置列表、元组、字典和字符串")
            if not isinstance(index, (int, str)):
                raise DebugExpressionError("下标类型不支持")
            try:
                return value[index]
            except (IndexError, KeyError, TypeError) as exc:
                raise DebugExpressionError(f"下标访问失败：{exc}") from exc
        if isinstance(node, ast.BoolOp) and type(node.op) in (ast.And, ast.Or):
            result = evaluate(node.values[0])
            for item in node.values[1:]:
                if isinstance(node.op, ast.And) and not result:
                    return result
                if isinstance(node.op, ast.Or) and result:
                    return result
                result = evaluate(item)
            return result
        if isinstance(node, ast.Compare):
            left = evaluate(node.left)
            for op, comparator in zip(node.ops, node.comparators):
                if type(op) not in comparisons:
                    raise DebugExpressionError("比较运算符不支持")
                right = evaluate(comparator)
                try:
                    matched = comparisons[type(op)](left, right)
                except TypeError as exc:
                    raise DebugExpressionError(f"比较失败：{exc}") from exc
                if not matched:
                    return False
                left = right
            return True
        if isinstance(node, ast.IfExp):
            return evaluate(node.body if evaluate(node.test) else node.orelse)
        raise DebugExpressionError(f"不支持的表达式语法：{type(node).__name__}")

    try:
        result = evaluate(root)
    except DebugExpressionError:
        raise
    except (ArithmeticError, TypeError, ValueError, KeyError, IndexError, RuntimeError) as exc:
        raise DebugExpressionError(f"表达式求值失败：{exc}") from exc
    try:
        rendered = repr(result)
    except Exception as exc:
        raise DebugExpressionError("表达式结果无法安全显示") from exc
    if len(rendered) > 1000:
        raise DebugExpressionError("表达式结果过长")
    return result


# bdb.Breakpoint registries and linecache.cache are process-global, even
# though tracing and commands run in a separate worker thread.
_DEBUG_PROCESS_LOCK = threading.Lock()
_MAX_PENDING_EVALUATIONS = 128


class PythonDebugSession:
    """在独立调试线程执行脚本；控制命令由 UI 线程安全投递。"""

    def __init__(
        self,
        source: str,
        filename: str,
        breakpoints: set[int] | frozenset[int],
        on_event: Callable[[dict], None],
        breakpoint_conditions: dict[int, str] | None = None,
    ) -> None:
        self.source = source
        self.filename = str(Path(filename).resolve())
        self.breakpoints = frozenset(int(line) for line in breakpoints if int(line) > 0)
        self.breakpoint_conditions = {
            int(line): condition.strip()
            for line, condition in (breakpoint_conditions or {}).items()
            if int(line) in self.breakpoints and condition.strip()
        }
        self.on_event = on_event
        # One reserved slot for a control command even with a full evaluation queue.
        self._commands: queue.Queue[tuple[str, str]] = queue.Queue(
            maxsize=_MAX_PENDING_EVALUATIONS + 1
        )
        self._owns_process_debugger = False
        self._thread: threading.Thread | None = None
        self._debugger: bdb.Bdb | None = None
        self._finished = threading.Event()
        self._has_paused = False
        self._paused = threading.Event()
        self._command_lock = threading.Lock()
        self._resume_command_pending = False
        self._stop_requested = threading.Event()

    @property
    def is_running(self) -> bool:
        return self._thread is not None and self._thread.is_alive()

    @property
    def is_finished(self) -> bool:
        return self._finished.is_set()

    def start(self) -> None:
        with self._command_lock:
            if self._thread is not None:
                raise RuntimeError("调试会话不能重复启动")
            if not _DEBUG_PROCESS_LOCK.acquire(blocking=False):
                raise RuntimeError("另一个 Python 调试会话仍在运行或清理，请先等待结束")
            self._owns_process_debugger = True
            try:
                self._thread = threading.Thread(
                    target=self._run, name="MobibotPythonDebugger", daemon=True,
                )
                self._thread.start()
            except BaseException:
                self._thread = None
                self._owns_process_debugger = False
                _DEBUG_PROCESS_LOCK.release()
                raise

    def command(self, action: str) -> bool:
        if action not in {"continue", "step", "next", "stop"}:
            raise ValueError(f"不支持的调试命令：{action}")
        with self._command_lock:
            if self.is_finished or self._stop_requested.is_set():
                return False
            if action == "stop":
                self._stop_requested.set()
                # A pending command already wakes a paused worker when the queue
                # is full. The stop flag takes precedence over every queued eval.
                try:
                    self._commands.put_nowait((action, ""))
                except queue.Full:
                    pass
                return True
            if not self._paused.is_set() or self._resume_command_pending:
                return False
            try:
                self._commands.put_nowait((action, ""))
            except queue.Full:
                return False
            self._resume_command_pending = True
            return True

    def evaluate_expression(self, expression: str) -> bool:
        if not isinstance(expression, str) or not 0 < len(expression) <= 256:
            raise DebugExpressionError("表达式不能为空且长度不能超过 256 个字符")
        with self._command_lock:
            if (
                self.is_finished or self._stop_requested.is_set()
                or not self._paused.is_set() or self._resume_command_pending
                or self._commands.qsize() >= _MAX_PENDING_EVALUATIONS
            ):
                return False
            self._commands.put_nowait(("evaluate", expression))
            return True

    def wait(self, timeout: float | None = None) -> bool:
        return self._finished.wait(timeout)

    @staticmethod
    def _safe_value_repr(value: object, depth: int = 0, budget: list[int] | None = None) -> str:
        """只格式化精确内置类型，不调用用户对象或元类的协议。"""
        if budget is None:
            budget = [256]
        budget[0] -= 1
        if budget[0] < 0:
            return "<预览预算已截断>"
        value_type = type(value)
        if value is None or value_type is bool or value_type is float:
            return repr(value)
        if value_type is int:
            return repr(value) if value.bit_length() <= 4096 else "<整数过大>"
        if value_type is str:
            suffix = "…" if len(value) > 256 else ""
            return repr(value[:256]) + suffix
        if depth >= 4:
            return "<嵌套层级已截断>"
        if value_type is list or value_type is tuple:
            parts = []
            for item in value[:20]:
                if budget[0] <= 0:
                    parts.append("…")
                    break
                parts.append(PythonDebugSession._safe_value_repr(item, depth + 1, budget))
            if len(value) > 20:
                parts.append("…")
            opening, closing = ("[", "]") if value_type is list else ("(", ")")
            return opening + ", ".join(parts) + closing
        if value_type is dict:
            parts = []
            for index, (key, item) in enumerate(value.items()):
                if index >= 20 or budget[0] <= 1:
                    parts.append("…")
                    break
                safe_key = PythonDebugSession._safe_value_repr(key, depth + 1, budget)
                safe_item = PythonDebugSession._safe_value_repr(item, depth + 1, budget)
                parts.append(f"{safe_key}: {safe_item}")
            return "{" + ", ".join(parts) + "}"
        return "<对象预览已禁用>"

    @staticmethod
    def _snapshot(namespace: dict) -> dict[str, str]:
        if type(namespace) is not dict:
            return {}
        result: dict[str, str] = {}
        remaining = 2048
        for index, (name, value) in enumerate(namespace.items()):
            if index >= 200 or remaining <= 0:
                result["…"] = "<变量数量已截断>"
                break
            if type(name) is not str or name.startswith("__"):
                continue
            budget = [min(256, remaining)]
            initial = budget[0]
            result[name[:256]] = PythonDebugSession._safe_value_repr(value, budget=budget)[:1000]
            remaining -= initial - budget[0]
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
                is_script = self.canonic(frame.f_code.co_filename) == self.canonic(session.filename)
                if not is_script:
                    # 调试器只映射当前编辑文件；跳过标准库和第三方模块内部帧。
                    self.set_step()
                    return
                is_breakpoint = frame.f_lineno in session.breakpoints
                if not session._has_paused and not is_breakpoint:
                    # 首次暂停前逐行追踪，直到命中用户断点。
                    self.set_step()
                    return
                condition = session.breakpoint_conditions.get(frame.f_lineno) if is_script and is_breakpoint else None
                if condition:
                    try:
                        matched = safe_evaluate_expression(
                            condition, frame.f_locals, frame.f_globals
                        )
                    except DebugExpressionError as exc:
                        session._emit({
                            "type": "breakpoint_condition_error",
                            "line": frame.f_lineno,
                            "condition": condition,
                            "message": str(exc),
                        })
                    else:
                        if not matched:
                            self.set_continue()
                            return
                session._has_paused = True
                session._paused.set()
                stack = []
                current = frame
                while current is not None:
                    if self.canonic(current.f_code.co_filename) == self.canonic(session.filename):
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
                    action, payload = session._commands.get()
                    if session._stop_requested.is_set():
                        session._paused.clear()
                        with session._command_lock:
                            session._resume_command_pending = False
                        self.set_quit()
                        return
                    if action == "evaluate":
                        try:
                            value = safe_evaluate_expression(
                                payload, frame.f_locals, frame.f_globals
                            )
                            try:
                                rendered = repr(value)
                            except Exception:
                                rendered = f"<{type(value).__name__}>"
                            if not session._stop_requested.is_set():
                                session._emit({
                                    "type": "expression_result",
                                    "expression": payload,
                                    "result": rendered[:1000],
                                })
                        except DebugExpressionError as exc:
                            if not session._stop_requested.is_set():
                                session._emit({
                                    "type": "expression_error",
                                    "expression": payload,
                                    "message": str(exc),
                                })
                        continue
                    if action in {"continue", "step", "next", "stop"}:
                        session._paused.clear()
                        with session._command_lock:
                            session._resume_command_pending = False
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
            terminal = {"type": "stopped" if self._stop_requested.is_set() else "finished"}
        except bdb.BdbQuit:
            terminal = {"type": "stopped"}
        except BaseException as exc:
            terminal = {
                "type": "exception",
                "exception": type(exc).__name__,
                "message": str(exc),
                "traceback": traceback.format_exc(),
            }
        finally:
            try:
                if self._debugger is not None:
                    try:
                        self._debugger.clear_all_breaks()
                    finally:
                        if previous_cache is None:
                            linecache.cache.pop(cache_key, None)
                        else:
                            linecache.cache[cache_key] = previous_cache
            except BaseException as cleanup_error:
                if terminal.get("type") != "exception":
                    terminal = {
                        "type": "exception",
                        "exception": type(cleanup_error).__name__,
                        "message": str(cleanup_error),
                        "traceback": traceback.format_exc(),
                    }
            finally:
                self._paused.clear()
                if self._owns_process_debugger:
                    self._owns_process_debugger = False
                    _DEBUG_PROCESS_LOCK.release()
                self._finished.set()
        # Do not enable a replacement debugger until this worker has released
        # linecache and breakpoint state. The terminal callback runs last.
        self._emit(terminal)
