"""离线 OCR 子进程和 Windows CPU 限额。"""
import ctypes
import math
import multiprocessing
import os
import sys
from contextlib import contextmanager
from ctypes import wintypes

CPU_SHARE = 0.30


class _JobLimits(ctypes.Structure):
    _fields_ = [
        ("per_process_time", ctypes.c_int64), ("per_job_time", ctypes.c_int64),
        ("flags", wintypes.DWORD), ("min_working_set", ctypes.c_size_t),
        ("max_working_set", ctypes.c_size_t), ("active_processes", wintypes.DWORD),
        ("affinity", ctypes.c_size_t), ("priority", wintypes.DWORD),
        ("scheduling_class", wintypes.DWORD),
    ]


class _ExtendedLimits(ctypes.Structure):
    _fields_ = [
        ("basic", _JobLimits), ("io_counters", ctypes.c_uint64 * 6),
        ("process_memory", ctypes.c_size_t), ("job_memory", ctypes.c_size_t),
        ("peak_process_memory", ctypes.c_size_t), ("peak_job_memory", ctypes.c_size_t),
    ]


class _CpuRate(ctypes.Structure):
    _fields_ = [("flags", wintypes.DWORD), ("rate", wintypes.DWORD)]


@contextmanager
def _cpu_limit(pid):
    if sys.platform != "win32":
        yield
        return

    kernel = ctypes.WinDLL("kernel32", use_last_error=True)
    kernel.CreateJobObjectW.argtypes = (ctypes.c_void_p, wintypes.LPCWSTR)
    kernel.CreateJobObjectW.restype = wintypes.HANDLE
    kernel.SetInformationJobObject.argtypes = (
        wintypes.HANDLE, ctypes.c_int, ctypes.c_void_p, wintypes.DWORD)
    kernel.SetInformationJobObject.restype = wintypes.BOOL
    kernel.OpenProcess.argtypes = (wintypes.DWORD, wintypes.BOOL, wintypes.DWORD)
    kernel.OpenProcess.restype = wintypes.HANDLE
    kernel.AssignProcessToJobObject.argtypes = (wintypes.HANDLE, wintypes.HANDLE)
    kernel.AssignProcessToJobObject.restype = wintypes.BOOL
    kernel.CloseHandle.argtypes = (wintypes.HANDLE,)
    kernel.CloseHandle.restype = wintypes.BOOL

    job = kernel.CreateJobObjectW(None, None)
    if not job:
        raise ctypes.WinError(ctypes.get_last_error())
    try:
        # 最后一个 Job 句柄关闭时一并结束 OCR，包括主程序意外退出的情况。
        limits = _ExtendedLimits()
        limits.basic.flags = 0x2000  # JOB_OBJECT_LIMIT_KILL_ON_JOB_CLOSE
        rate = _CpuRate(0x1 | 0x4, round(CPU_SHARE * 10_000))  # ENABLE | HARD_CAP
        for info_class, info in ((9, limits), (15, rate)):
            if not kernel.SetInformationJobObject(
                    job, info_class, ctypes.byref(info), ctypes.sizeof(info)):
                raise ctypes.WinError(ctypes.get_last_error())
        process = kernel.OpenProcess(0x0100 | 0x0001, False, pid)  # SET_QUOTA | TERMINATE
        if not process:
            raise ctypes.WinError(ctypes.get_last_error())
        try:
            if not kernel.AssignProcessToJobObject(job, process):
                raise ctypes.WinError(ctypes.get_last_error())
        finally:
            kernel.CloseHandle(process)
        yield
    finally:
        kernel.CloseHandle(job)


def _recognize_child(connection):
    with connection:
        try:
            # 等主程序挂好 CPU 限额再加载模型和开始计算。
            source, fixes = connection.recv()
        except EOFError:
            return
        try:
            import cv2
            import recognizer

            cv2.setNumThreads(1)
            recognizer.set_custom_fixes(fixes)
            threads = max(1, math.ceil((os.cpu_count() or 1) * CPU_SHARE))
            names = recognizer.recognize(
                source,
                on_update=lambda names, index: connection.send(("row", names, index)),
                threads=threads,
            )
            connection.send(("done", names, None))
        except Exception as error:
            connection.send(("error", str(error), None))


def recognize(source, fixes, cancelled, on_update):
    """返回识别结果，取消时回收子进程并返回 None。"""
    if cancelled.is_set():
        return None
    context = multiprocessing.get_context("spawn")
    parent, child = context.Pipe()
    process = context.Process(target=_recognize_child, args=(child,), daemon=True)
    with parent, child:
        process.start()
        child.close()
        try:
            with _cpu_limit(process.pid):
                if cancelled.is_set():
                    return None
                parent.send((source, fixes))
                while not cancelled.is_set():
                    if not parent.poll(0.05):
                        continue
                    kind, value, index = parent.recv()
                    if kind == "row":
                        on_update(value, index)
                    elif kind == "done":
                        return value
                    elif kind == "error":
                        raise RuntimeError(value)
        except EOFError as error:
            raise RuntimeError("离线 OCR 进程意外退出") from error
        except OSError as error:
            raise RuntimeError(f"无法运行受限的离线 OCR：{error}") from error
        finally:
            if process.is_alive():
                process.terminate()
            process.join()
            process.close()
    return None
