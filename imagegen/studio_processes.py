"""Track local processes started by this FrameForge server."""
import logging
import os
import subprocess
import threading
import weakref

log = logging.getLogger(__name__)
_children = weakref.WeakSet()
_lock = threading.Lock()
_stopping = False


def spawn(*args, **kwargs):
    with _lock:
        if _stopping:
            raise RuntimeError("FrameForge is shutting down.")
        process = subprocess.Popen(*args, **kwargs)
        _children.add(process)
        return process


def run_captured(command, *, timeout, **kwargs):
    with spawn(command, stdout=subprocess.PIPE, stderr=subprocess.PIPE, **kwargs) as process:
        try:
            output, errors = process.communicate(timeout=timeout)
        except BaseException:
            process.kill()
            process.wait()
            raise
        return subprocess.CompletedProcess(command, process.returncode, output, errors)


def stop_children():
    global _stopping
    with _lock:
        _stopping = True
        children = list(_children)
    for process in children:
        if process.poll() is not None:
            continue
        try:
            if os.name == "nt":
                # venv redirectors may have started a second Python process.
                subprocess.run(["taskkill", "/PID", str(process.pid), "/T", "/F"],
                               stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                               creationflags=subprocess.CREATE_NO_WINDOW, timeout=5)
            if process.poll() is None:
                process.terminate()
            process.wait(timeout=3)
        except subprocess.TimeoutExpired:
            process.kill()
            process.wait(timeout=3)
        except OSError:
            if process.poll() is None:
                log.exception("Cannot stop FrameForge child process %s", process.pid)
