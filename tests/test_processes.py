"""Windowless Windows launches without weakening independent supervision."""

import json
import os
import subprocess
import sys
import threading
import time
from types import SimpleNamespace

import pytest

from labgoblin import processes
from labgoblin.payload import WindowsPayload
from labgoblin.protocol import identifier


WINDOW_PROBE = (
    "import ctypes,json,os;from ctypes import wintypes;"
    "kernel=ctypes.WinDLL('kernel32');user=ctypes.WinDLL('user32');"
    "kernel.GetConsoleWindow.restype=wintypes.HWND;"
    "user.IsWindowVisible.argtypes=[wintypes.HWND];"
    "window=kernel.GetConsoleWindow();"
    "print(json.dumps(dict(pid=os.getpid(),window=window,"
    "visible=bool(window and user.IsWindowVisible(window)),"
    "console_codepage=kernel.GetConsoleCP())),flush=True)"
)


def test_posix_options_preserve_session_behavior(monkeypatch):
    monkeypatch.setattr(processes, "os", SimpleNamespace(name="posix"))
    assert processes.background_options() == {}
    assert processes.background_options(independent=True) == {"start_new_session": True}


@pytest.mark.skipif(os.name == "nt", reason="POSIX unreaped child process")
def test_exited_unreaped_supervisor_is_dead():
    import psutil
    process = subprocess.Popen([sys.executable, "-c", "import time; time.sleep(0.2)"])
    owned = psutil.Process(process.pid)
    handle = {"pid": process.pid, "created": owned.create_time()}
    try:
        assert processes.process_state(handle) == "alive"
        deadline = time.monotonic() + 10
        while owned.status() != psutil.STATUS_ZOMBIE:
            assert time.monotonic() < deadline
            time.sleep(0.02)
        assert owned.is_running()
        assert processes.process_state(handle) == "dead"
    finally:
        process.wait(timeout=10)


def test_unreadable_process_status_is_unknown(monkeypatch):
    import psutil
    handle = processes.own_handle("fixture")

    def denied(process):
        raise psutil.AccessDenied(process.pid)

    monkeypatch.setattr(psutil.Process, "create_time", denied)
    assert processes.process_state(handle) == "unknown"


def test_transient_psutil_memory_error_is_unknown(monkeypatch):
    import psutil
    handle = processes.own_handle("fixture")

    def out_of_memory(process):
        raise MemoryError

    monkeypatch.setattr(psutil.Process, "create_time", out_of_memory)
    assert processes.process_state(handle) == "unknown"


@pytest.mark.skipif(os.name != "nt", reason="Windows process status avoids proc_is_suspended")
def test_windows_process_state_skips_proc_is_suspended_and_detects_exit_with_open_handle(monkeypatch):
    import psutil

    def forbidden_status(process):
        raise AssertionError("Windows process_state must not call psutil.Process.status()")

    monkeypatch.setattr(psutil.Process, "status", forbidden_status)
    assert processes.process_state(processes.own_handle("fixture")) == "alive"

    child = subprocess.Popen([sys.executable, "-c", "import time; time.sleep(0.15)"],
                             **processes.background_options())
    try:
        handle = {"pid": child.pid, "created": psutil.Process(child.pid).create_time()}
        assert processes.process_state(handle) == "alive"
        deadline = time.monotonic() + 10
        while processes.process_state(handle) != "dead":
            assert time.monotonic() < deadline
            time.sleep(0.02)
        # Child exited and is detected as dead even before parent calls child.wait().
        assert processes.process_state(handle) == "dead"
    finally:
        child.wait(timeout=10)


@pytest.mark.skipif(os.name != "nt", reason="Windows console creation flags")
@pytest.mark.parametrize("independent", [False, True])
def test_windows_background_options(independent):
    options = processes.background_options(independent=independent)
    flags = options["creationflags"]
    assert flags & subprocess.CREATE_NO_WINDOW
    assert not flags & (subprocess.DETACHED_PROCESS | subprocess.CREATE_NEW_CONSOLE)
    assert bool(flags & subprocess.CREATE_BREAKAWAY_FROM_JOB) == independent
    assert bool(flags & subprocess.CREATE_NEW_PROCESS_GROUP) == independent
    assert options["startupinfo"].dwFlags & subprocess.STARTF_USESHOWWINDOW
    assert options["startupinfo"].wShowWindow == subprocess.SW_HIDE


@pytest.mark.skipif(os.name != "nt", reason="Actual Windows console and child inheritance")
@pytest.mark.parametrize("launcher", ["supervisor", "payload"])
def test_background_process_and_unmodified_child_have_no_console_window(tmp_path, launcher):
    code = (
        WINDOW_PROBE + ";import subprocess,sys;"
        f"subprocess.run([sys.executable,'-c',{WINDOW_PROBE!r}],check=True)"
    )
    argv = [sys.executable, "-c", code]
    if launcher == "supervisor":
        with (tmp_path / "supervisor.stdout.log").open("wb") as out, (
                tmp_path / "supervisor.stderr.log").open("wb") as err:
            process = subprocess.Popen(argv, cwd=tmp_path, stdin=subprocess.DEVNULL, stdout=out, stderr=err,
                                       **processes.background_options(independent=True))
        try:
            assert process.wait(timeout=15) == 0, (tmp_path / "supervisor.stderr.log").read_text()
        finally:
            if process.poll() is None:
                process.kill()
                process.wait(timeout=5)
        output = (tmp_path / "supervisor.stdout.log").read_text()
    else:
        with (tmp_path / "stdout.log").open("wb") as out, (tmp_path / "stderr.log").open("wb") as err:
            process = WindowsPayload(argv, str(tmp_path), os.environ.copy(), out, err,
                                     {"cpus": 1, "memory_mb": 256, "token": identifier()})
            try:
                deadline = time.monotonic() + 15
                while process.poll() is None:
                    assert time.monotonic() < deadline
                    time.sleep(0.05)
                assert process.poll() == 0, (tmp_path / "stderr.log").read_text()
            finally:
                process.close()
        output = (tmp_path / "stdout.log").read_text()
    rows = [json.loads(line) for line in output.splitlines()]
    assert len(rows) == 2
    assert rows[0]["pid"] != rows[1]["pid"]
    assert all(not row["window"] and not row["visible"] and row["console_codepage"] for row in rows)

def test_temporary_cleanup_retries_only_transient_windows_sharing(monkeypatch):
    from labgoblin import processes
    calls = []
    class Directory:
        name = "owned"
        def cleanup(self):
            calls.append("cleanup")
            if len(calls) == 1:
                error = PermissionError("working directory handle not released yet")
                error.winerror = 32
                raise error
    monkeypatch.setattr(processes.tempfile, "TemporaryDirectory", lambda **kwargs: Directory())
    monkeypatch.setattr(processes.time, "sleep", lambda delay: None)
    with processes.temporary_directory(prefix="test-") as name:
        assert name == "owned"
    assert calls == ["cleanup", "cleanup"]
    def denied(self):
        raise PermissionError("Not a sharing violation")
    monkeypatch.setattr(Directory, "cleanup", denied)
    with pytest.raises(PermissionError, match="Not a sharing violation"):
        with processes.temporary_directory(prefix="test-"):
            pass


@pytest.mark.parametrize("winerror", [5, 32, 33])
def test_atomic_publication_outlasts_brief_windows_reader(monkeypatch, tmp_path, winerror):
    from labgoblin.storage import atomic_json, read_json
    target = tmp_path / "events-manifest.json"
    atomic_json(target, {"revision": 1})
    replace = processes.os.replace
    elapsed = 0.0

    def sleep(delay):
        nonlocal elapsed
        elapsed += delay

    def locked(source, destination):
        if elapsed < 0.4:
            error = PermissionError("Temporary Windows reader")
            error.winerror = winerror
            raise error
        replace(source, destination)

    monkeypatch.setattr(processes.os, "replace", locked)
    monkeypatch.setattr(processes.time, "sleep", sleep)
    atomic_json(target, {"revision": 2})
    assert read_json(target) == {"revision": 2}
    assert list(tmp_path.iterdir()) == [target]


@pytest.mark.parametrize("winerror", [5, None])
def test_failed_atomic_publication_is_bounded_and_preserves_record(monkeypatch, tmp_path, winerror):
    from labgoblin.storage import atomic_json, read_json
    target = tmp_path / "events-manifest.json"
    atomic_json(target, {"revision": 1})
    delays = []
    calls = []

    def denied(source, destination):
        calls.append(destination)
        error = PermissionError("Publication remains denied")
        if winerror is not None:
            error.winerror = winerror
        raise error

    monkeypatch.setattr(processes.os, "replace", denied)
    monkeypatch.setattr(processes.time, "sleep", delays.append)
    with pytest.raises(PermissionError, match="Publication remains denied"):
        atomic_json(target, {"revision": 2})
    assert 0 <= sum(delays) < 2
    if winerror is None:
        assert len(calls) == 1 and not delays
    assert read_json(target) == {"revision": 1}
    assert list(tmp_path.iterdir()) == [target]


@pytest.mark.skipif(os.name != "nt", reason="Native Windows reader blocks atomic replacement")
def test_atomic_publication_survives_native_windows_reader(tmp_path):
    from labgoblin.storage import atomic_json, read_json
    target = tmp_path / "events-manifest.json"
    atomic_json(target, {"revision": 1})
    reader = target.open("rb")
    release = threading.Timer(0.4, reader.close)
    release.start()
    try:
        atomic_json(target, {"revision": 2})
    finally:
        release.join()
        reader.close()
    assert read_json(target) == {"revision": 2}
    assert list(tmp_path.iterdir()) == [target]


@pytest.mark.skipif(os.name != "nt", reason="Windows POSIX FileRenameInfoEx against persistent FILE_SHARE_DELETE handles")
def test_atomic_publication_replaces_immediately_while_shared_delete_reader_stays_open(monkeypatch, tmp_path):
    from labgoblin.storage import atomic_json, read_json
    target = tmp_path / "events-manifest.json"
    atomic_json(target, {"revision": 1})
    sleeps = []
    monkeypatch.setattr(processes.time, "sleep", sleeps.append)
    # Simulates Windows Defender / Search Indexer / file watcher or LabGoblin open_shared_read holding target open indefinitely
    with processes.open_shared_read(target) as open_reader:
        atomic_json(target, {"revision": 2})
        assert json.loads(open_reader.read()) == {"revision": 1}
        assert read_json(target) == {"revision": 2}
    assert sleeps == []
    assert list(tmp_path.iterdir()) == [target]


@pytest.mark.skipif(os.name != "nt", reason="Windows NUL device and filename error preservation")
def test_open_shared_read_preserves_windows_nul_device_and_error_filename(tmp_path):
    with processes.open_shared_read("NUL") as nul_stream:
        assert nul_stream.read() == b""
    missing = tmp_path / "does-not-exist.json"
    with pytest.raises(FileNotFoundError) as exc_info:
        processes.open_shared_read(missing)
    assert exc_info.value.filename == os.fspath(missing)


def test_cli_json_output_survives_cp1252_redirected_streams(monkeypatch):
    import io
    from labgoblin import cli

    expected = {
        "id": "baaf8564acdc452b81b8599fd9058c8e",
        "status": "checkpointed",
        "answer": "Phase 1 \u2192 Phase 2 (\u00b10.5%, \u226595 cm) \U0001f9ea",
        "metadata": {"provider": {"checkpoint_reason": "supervisor_review"}},
    }
    raw_out = io.BytesIO()
    raw_err = io.BytesIO()
    out_wrapper = io.TextIOWrapper(raw_out, encoding="cp1252", errors="strict")
    err_wrapper = io.TextIOWrapper(raw_err, encoding="cp1252", errors="strict")
    try:
        with monkeypatch.context() as patch:
            patch.setattr(cli.runtime, "run", lambda *args, **kwargs: expected)
            patch.setattr(cli.sys, "stdout", out_wrapper)
            patch.setattr(cli.sys, "stderr", err_wrapper)
            code = cli.main(["run", "demo"])
        out_wrapper.flush()
        err_wrapper.flush()
        wire = raw_out.getvalue()
        assert code == 0
        assert raw_err.getvalue() == b""
        assert all(byte < 128 for byte in wire)
        assert json.loads(wire.decode("utf-8")) == expected
        assert json.loads(wire.decode("cp1252")) == expected

        raw_err_2 = io.BytesIO()
        err_wrapper_2 = io.TextIOWrapper(raw_err_2, encoding="cp1252", errors="strict")
        try:
            with monkeypatch.context() as patch:
                def fail(_project):
                    raise ValueError("Invalid transition A \u2192 B \U0001f9ea")
                patch.setattr(cli.runtime, "status", fail)
                patch.setattr(cli.sys, "stderr", err_wrapper_2)
                err_code = cli.main(["status", "demo"])
            err_wrapper_2.flush()
            err_wire = raw_err_2.getvalue()
            assert err_code == 1
            assert all(byte < 128 for byte in err_wire)
            assert json.loads(err_wire.decode("utf-8")) == {
                "error": {"type": "ValueError", "message": "Invalid transition A \u2192 B \U0001f9ea"}
            }
        finally:
            err_wrapper_2.close()
    finally:
        out_wrapper.close()
        err_wrapper.close()


def test_safe_print_survives_cp1252_and_strict_custom_streams():
    import io

    raw = io.BytesIO()
    wrapper = io.TextIOWrapper(raw, encoding="cp1252", errors="strict")
    try:
        processes.safe_print("Diagnostic: A \u2192 B (\u2265 10) \U0001f9ea", file=wrapper, flush=True)
        rendered = raw.getvalue().decode("cp1252")
        assert "\\u2192" in rendered and "\\u2265" in rendered and "\\U0001f9ea" in rendered
    finally:
        wrapper.close()

    class AsciiOnlyStream:
        encoding = "utf-8"

        def __init__(self):
            self.chunks = []

        def write(self, text):
            text.encode("ascii")
            self.chunks.append(text)
            return len(text)

        def flush(self):
            pass

    strict = AsciiOnlyStream()
    processes.safe_print("Fallback \u2192 ok", file=strict, flush=True)
    assert "Fallback \\u2192 ok" in "".join(strict.chunks)
    strict_json = AsciiOnlyStream()
    processes.print_json({"arrow": "\u2192", "emoji": "\U0001f9ea"}, file=strict_json, flush=True)
    assert json.loads("".join(strict_json.chunks)) == {"arrow": "\u2192", "emoji": "\U0001f9ea"}


def test_cli_subprocess_with_strict_cp1252_io_encoding(tmp_path):
    repo_root = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
    env = dict(os.environ)
    env.pop("PYTHONUTF8", None)
    env["PYTHONIOENCODING"] = "cp1252:strict"
    env["PYTHONPATH"] = repo_root + (os.pathsep + env["PYTHONPATH"] if env.get("PYTHONPATH") else "")

    project = tmp_path / "campaign"
    ledger = tmp_path / "ledger.db"
    draft = tmp_path / "note.md"
    draft.write_text("# Heading A \u2192 B (\u00b11, \u22652) \U0001f9ea\n", encoding="utf-8")

    init_proc = subprocess.run(
        [sys.executable, "-X", "utf8=0", "-m", "labgoblin.cli", "init", str(project),
         "--no-git", "--no-research-venv", "--no-operator", "--ledger", str(ledger)],
        cwd=str(tmp_path),
        capture_output=True,
        env=env,
        check=True,
    )
    assert json.loads(init_proc.stdout.decode("utf-8"))["id"]

    title = "Transition A \u2192 B \u00b1 \u2265 \U0001f9ea"
    pub_proc = subprocess.run(
        [sys.executable, "-X", "utf8=0", "-m", "labgoblin.cli", "ideas", "publish", str(project),
         "--file", str(draft), "--title", title],
        cwd=str(tmp_path),
        capture_output=True,
        env=env,
        check=True,
    )
    assert json.loads(pub_proc.stdout.decode("utf-8"))["revision"]

    status_proc = subprocess.run(
        [sys.executable, "-X", "utf8=0", "-m", "labgoblin.cli", "ideas", "status", str(project)],
        cwd=str(tmp_path),
        capture_output=True,
        env=env,
        check=True,
    )
    assert all(byte < 128 for byte in status_proc.stdout)
    parsed = json.loads(status_proc.stdout.decode("utf-8"))
    assert parsed["entries"][0]["title"] == title
