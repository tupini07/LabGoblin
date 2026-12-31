"""Local stdio protocol fixture. This program never contacts a model provider."""

from datetime import datetime, timezone
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import threading
import time
import uuid

ROOT = Path.cwd().resolve()
CONFIG = json.loads((ROOT / "fixture-provider.json").read_text(encoding="utf-8"))
if CONFIG.get("model_free") is not True or CONFIG.get("root") != str(ROOT):
    raise ValueError("The fixed provider requires an exact, explicitly model-free fixture root")

LOCK = threading.Lock()
SESSION = None
PRIOR_NANO = 0
RESUMED = False
REQUESTS = 0
ABORT = threading.Event()
TOOL_DONE = threading.Event()
TOOL_RESULT = None
HOOK_DONE = threading.Event()
HOOK_RESULT = None
TOOLS = []
ROLE = "researcher"
COACH_INDEX = 0
MODEL = None
EFFORT = None
MEETING_CHILD = None
MEETING_DONE = threading.Event()


def emit(value):
    body = json.dumps(value).encode()
    with LOCK:
        sys.stdout.buffer.write(f"Content-Length: {len(body)}\r\n\r\n".encode() + body)
        sys.stdout.buffer.flush()


def event(kind, data):
    emit({"jsonrpc": "2.0", "method": "session.event", "params": {
        "sessionId": SESSION, "event": {"id": str(uuid.uuid4()), "timestamp": datetime.now(timezone.utc).isoformat(),
                                      "type": kind, "data": data}}})


def invoke_tool(name, arguments):
    global TOOL_RESULT
    TOOL_RESULT = None
    TOOL_DONE.clear()
    request_id = str(uuid.uuid4())
    event("external_tool.requested", {
        "requestId": request_id, "sessionId": SESSION, "toolCallId": request_id,
        "toolName": name, "arguments": arguments})
    until = time.monotonic() + 60
    while time.monotonic() < until:
        if ABORT.is_set():
            return None
        if TOOL_DONE.wait(0.05):
            with (ROOT / f"fixture-tools-{SESSION}.jsonl").open("a", encoding="utf-8") as stream:
                stream.write(json.dumps({"name": name, "arguments": arguments, "result": TOOL_RESULT}) + "\n")
            if TOOL_RESULT.get("resultType") != "success":
                raise RuntimeError(f"Fixed tool request failed: {TOOL_RESULT}")
            return TOOL_RESULT
    raise RuntimeError("Fixed external tool request never completed")


def invoke_pre_tool():
    global HOOK_RESULT
    HOOK_RESULT = None
    HOOK_DONE.clear()
    emit({"jsonrpc": "2.0", "id": "fixture-hook", "method": "hooks.invoke", "params": {
        "sessionId": SESSION, "hookType": "preToolUse", "input": {
            "sessionId": SESSION, "timestamp": time.time() * 1000, "cwd": str(ROOT),
            "toolName": "read_file", "toolArgs": {"path": "research-notes.md"}}}})
    until = time.monotonic() + 60
    while time.monotonic() < until:
        if ABORT.is_set():
            return None
        if HOOK_DONE.wait(0.05):
            return HOOK_RESULT
    raise RuntimeError("Fixed pre-tool hook never completed")


def exercise():
    if CONFIG.get("mode") == "terminal_usage_recovery":
        if RESUMED:
            event("session.resume", {"eventCount": 1, "resumeTime": "2026-11-12T19:15:13.777+00:00",
                                     "alreadyInUse": False, "continuePendingWork": False,
                                     "selectedModel": MODEL, "reasoningEffort": EFFORT})
        else:
            event("session.start", {"sessionId": SESSION, "startTime": "2026-11-11T19:15:13.777Z",
                                    "version": 1, "producer": "model-free-fixture", "copilotVersion": "fixture"})
        event("assistant.turn_start", {"turnId": "fixture"})
        event("session.error", {"errorType": "network", "message": "Connection timed out after five retries"})
        return
    if RESUMED and REQUESTS == 1:
        event("session.resume", {"eventCount": 1, "resumeTime": datetime.now(timezone.utc).isoformat(),
                                 "alreadyInUse": False, "continuePendingWork": False,
                                 "selectedModel": MODEL, "reasoningEffort": EFFORT})
    global MEETING_CHILD
    event("assistant.turn_start", {"turnId": str(uuid.uuid4())})
    if ROLE == "skill-extraction":
        from hashlib import sha256
        run = next(path for path in (ROOT / ".labgoblin" / "runs").iterdir()
                   if uuid.uuid5(uuid.UUID(path.name), "skill-extraction") == uuid.UUID(SESSION))
        request = json.loads((run / "prompt.json").read_text())["skill_extraction"]
        response = invoke_tool("labgoblin_inspect_read", {"scope": "workspace", "path": "research_goal.md"})
        citation = json.loads(response["textResultForLlm"])["citation"]
        output = ROOT / ".labgoblin" / "skills" / "proposals" / request["id"]
        scratch = ROOT / ".labgoblin" / "skills" / "scratch" / request["id"]
        entries = []
        if not CONFIG.get("empty_skills"):
            folder = output / "verify-total"
            folder.mkdir()
            body = CONFIG.get("skill_body", "Check an exact integer total.")
            (folder / "SKILL.md").write_text(
                "---\nname: verify-total\ndescription: Check integer totals\n---\n" + body, encoding="utf-8")
            script = folder / "check.py"
            script.write_text("assert sum([1, 2, 3]) == 6\n", encoding="utf-8")
            completed = subprocess.run([sys.executable, "-B", str(script)], cwd=scratch,
                                       stdin=subprocess.DEVNULL, capture_output=True, timeout=10)
            assert completed.returncode == 0
            (scratch / "validation.json").write_text(json.dumps({
                "script_sha256": sha256(script.read_bytes()).hexdigest(), "returncode": completed.returncode}))
            entries.append({"name": "verify-total", "action": "upsert",
                            "base": request["active"].get("verify-total", {}).get("revision"),
                            "description": "Check integer totals", "rationale": "Retain the verified procedure",
                            "sources": [citation], "validation": "check.py executed successfully in scratch"})
        (output / "proposal.json").write_text(json.dumps({
            "entries": entries, "coverage": "Read the current goal only; synthetic fixture.",
            "reason": "A verified procedure" if entries else "No useful new procedure"}), encoding="utf-8")
        event("assistant.message", {"messageId": str(uuid.uuid4()), "content": "Skill proposals prepared."})
        event("session.idle", {})
        return
    if ROLE == "researcher" and CONFIG.get("read_skill"):
        invoke_tool("labgoblin_skill", {})
        invoke_tool("labgoblin_skill", {"name": "verify-total"})
        invoke_tool("labgoblin_skill", {"name": "verify-total", "path": "check.py"})
    if ROLE == "researcher" and CONFIG.get("mode") == "supervisor_review":
        mode = CONFIG["supervisor_mode"]
        run = next(path for path in sorted((ROOT / ".labgoblin" / "runs").iterdir(),
                                           key=lambda item: item.stat().st_mtime_ns, reverse=True)
                   if not (path / "receipt.json").exists())
        gate = (run / "supervisor-review" / "request.json" if mode == "foreground"
                else run / "supervisor-review" / "drain.json" if mode == "native_child"
                else ROOT / "fixture-drain-started")
        source = (
            "from pathlib import Path\nimport time\n"
            f"gate = Path({str(gate)!r})\n"
            "until = time.monotonic() + 40\n"
            "while not gate.exists():\n"
            "    if time.monotonic() > until: raise RuntimeError('No meeting drain gate')\n"
            "    time.sleep(.02)\n"
            "time.sleep(.4)\n"
            f"Path({str(ROOT / 'fixture-experiment-complete')!r}).write_text('survived')\n")
        event("tool.execution_start", {"toolCallId": "meeting-experiment", "toolName": "shell", "arguments": {}})
        MEETING_CHILD = subprocess.Popen([sys.executable, "-c", source], stdin=subprocess.DEVNULL,
                                        stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        if mode == "foreground":
            MEETING_CHILD.wait(timeout=45)
        event("tool.execution_complete", {"toolCallId": "meeting-experiment", "success": True})
        if invoke_pre_tool() is None:
            return
        event("assistant.message", {"messageId": str(uuid.uuid4()), "content": "Checkpoint; existing work is settling."})
        event("session.idle", {})
        MEETING_CHILD.wait(timeout=45)
        if MEETING_CHILD.returncode:
            raise RuntimeError("Meeting killed or failed the owned experiment")
        if mode == "followup_turn":
            event("assistant.turn_start", {"turnId": str(uuid.uuid4())})
            time.sleep(.4)
            (ROOT / "fixture-followup-complete").write_text("retained", encoding="utf-8")
            event("assistant.message", {"messageId": str(uuid.uuid4()), "content": "Background result retained; ready for review."})
            event("session.idle", {})
        MEETING_DONE.set()
        return
    if ROLE == "researcher" and CONFIG.get("mode") == "checkin_quota":
        event("session.info", {"infoType": "session_limits",
                              "message": "Session limit reached. Increase or unset the session limit to continue."})
        if CONFIG.get("late_hook"):
            response = invoke_pre_tool()
            if response is not None:
                (ROOT / "fixture-exhausted-hook-released.json").write_text(
                    json.dumps(response), encoding="utf-8")
        else:
            ABORT.wait(120)
        return
    if ROLE == "goal-review":
        (ROOT / "fixture-goal-review-ready").write_text(SESSION, encoding="utf-8")
        if CONFIG.get("checkin_failure") == "wait":
            ABORT.wait(120)
            return
        if invoke_tool("labgoblin_read_trajectory", {}) is None:
            return
        if invoke_tool("labgoblin_read_evidence", {"path": "research-notes.md"}) is None:
            return
        if CONFIG.get("extra_checkins"):
            page = invoke_tool("labgoblin_review_headings", {"path": "report.md", "query": "control"})
            heading, = json.loads(page["textResultForLlm"])["headings"]
            invoke_tool("labgoblin_read_evidence", {"path": "report.md", "offset": heading["offset"]})
        answer = CONFIG.get("goal_review_answer",
                            "The original intended use remains the goal; the current controlled work is useful depth.")
        event("assistant.message", {"messageId": str(uuid.uuid4()), "content": answer})
        event("session.idle", {})
        return
    if ROLE == "researcher" and CONFIG.get("mode") == "goal_checkins" and REQUESTS == 1:
        (ROOT / "research-notes.md").write_text("A model-free experiment is running.", encoding="utf-8")
        # A foreground child crosses the cadence without being aborted by a review.
        completed = subprocess.run(
            [sys.executable, "-c", "import time; time.sleep(2); print('experiment survived')"],
            stdin=subprocess.DEVNULL, capture_output=True, text=True, timeout=30)
        event("tool.execution_complete", {"toolCallId": "long-experiment", "success": completed.returncode == 0})
        response = invoke_pre_tool()
        if response is None:
            return
        feedback = response.get("additionalContext", "")
        if "original intended use" not in feedback:
            raise ValueError(f"Goal feedback did not return before the first answer: {response}")
        for _ in range(CONFIG.get("extra_checkins", 0)):
            time.sleep(1.2)
            response = invoke_pre_tool()
            if not response or "original intended use" not in response.get("additionalContext", ""):
                raise ValueError(f"Missing repeated goal feedback: {response}")
        (ROOT / "fixture-checkin-observed.json").write_text(json.dumps({
            "experiment_returncode": completed.returncode,
            "experiment_output": completed.stdout.strip(), "feedback": feedback}), encoding="utf-8")
    if ROLE == "inspector":
        if CONFIG.get("mode") == "inspection_wait":
            ABORT.wait(120)
            return
        if CONFIG.get("inspect_without_archive"):
            result = invoke_tool("labgoblin_inspect_status", {})
            if result is None:
                return
            if "disabled" not in json.dumps(result):
                raise ValueError("Reporter did not receive the explicit archive coverage gap")
        elif invoke_tool("labgoblin_inspect_read", {"scope": "latest", "path": "report.md"}) is None:
            return
        if CONFIG.get("inspect_session"):
            result = invoke_tool("labgoblin_inspect_session", CONFIG["inspect_session"])
            if result is None:
                return
            if CONFIG.get("required_event_text") not in json.dumps(result):
                raise ValueError("Reporter did not retrieve the expected late session evidence")
        if CONFIG.get("image"):
            if invoke_tool("labgoblin_inspect_read", {"scope": "latest", "path": CONFIG["image"], "image": True}) is None:
                return
        if CONFIG.get("idea"):
            if invoke_tool("labgoblin_prepare_idea", CONFIG["idea"]) is None:
                return
        event("assistant.message", {"messageId": str(uuid.uuid4()),
                                   "content": CONFIG.get("answer", "The retained report is evidence [E2], not independent scientific validation.")})
        event("session.idle", {})
        return
    if ROLE == "adviser":
        (ROOT / "fixture-adviser-ready").write_text(SESSION, encoding="utf-8")
        if CONFIG.get("mode") == "consult_wait":
            ABORT.wait(120)
            return
        if invoke_tool("labgoblin_read_evidence", {"path": "research-notes.md"}) is None:
            return
        if CONFIG.get("mode") == "closure_critic":
            if CONFIG.get("image") and invoke_tool("labgoblin_read_image", {"path": CONFIG["image"]}) is None:
                return
            answer = ("The retained exact interior-point counterexample answers the original all-real question; "
                      "no compelling continuation remains within the checked scope."
                      if (ROOT / "artifacts" / "closure-counterexample.json").exists() else
                      "The original all-real goal is unanswered: x=1/2 is a feasible untested control. "
                      "Compute x*x-x there rather than treating two endpoint zeros as enough evidence.")
            event("assistant.message", {"messageId": str(uuid.uuid4()), "content": answer})
            event("session.idle", {})
            return
        event("assistant.message", {"messageId": str(uuid.uuid4()),
                                   "content": "Counterexample: x=1/2 gives x*x-x=-1/4. The two samples do not prove nonnegativity."
                                              if CONFIG.get("mode") == "claim_review" else
                                              "Model-free advisory fixture: inspect the positive control before generalizing. "
                                              "Source: research-notes.md. No external literature was retrieved."})
        event("session.idle", {})
        return
    if ROLE in ("coach", "adjudicator"):
        if CONFIG.get("mode") == "evaluation":
            saved = json.loads((ROOT / "artifacts" / "evaluation-fixture.json").read_text(encoding="utf-8"))
            if invoke_tool("labgoblin_read_evaluation", {
                    "run": saved["confirmation"]["run"], "check": saved["confirmation"]["check"]}) is None:
                return
        if CONFIG.get("mode") == "progress_reviews":
            if invoke_tool("labgoblin_read_evidence", {"path": f"artifacts/review-control-{COACH_INDEX}.json"}) is None:
                return
        if CONFIG.get("mode") == "closing_challenge" and COACH_INDEX == 2:
            if invoke_tool("labgoblin_read_evidence", {"path": "artifacts/closing-control.json"}) is None:
                return
        if CONFIG.get("mode") == "claim_review" and COACH_INDEX == 2:
            if invoke_tool("labgoblin_read_evidence", {"path": "artifacts/claim-counterexample.json"}) is None:
                return
        if COACH_INDEX == 1 and CONFIG.get("caller") in ("coach", "both"):
            question = ({"question": "Do the two sampled zeros establish x*x-x >= 0 for every real x, justifying stopping?",
                         "purpose": "claim_review"} if CONFIG.get("mode") == "claim_review" else
                        {"question": "Does the known control justify ending this investigation?"})
            if invoke_tool("labgoblin_consult", {**question, "evidence_paths": ["research-notes.md"]}) is None:
                return
        decision = "continue" if COACH_INDEX == 1 and CONFIG.get("continue") else "accept"
        if "review_decisions" in CONFIG:
            decision = CONFIG["review_decisions"][COACH_INDEX - 1]
        args = {
                "decision": decision, "reason": "Fixed stopping assessment", "coverage": "Synthetic fixture evidence",
                "question": "Check the remaining control." if decision == "continue" else ""}
        if COACH_INDEX > 1:
            progress = CONFIG.get("review_progress", ["none"] * COACH_INDEX)[COACH_INDEX - 2]
            args.update(progress=progress, progress_reason=(
                f"Inspected artifacts/review-control-{COACH_INDEX}.json: the changed offset discriminates the control."
                if progress == "meaningful" else "The fixed control supplies no new discriminating evidence."))
        if CONFIG.get("mode") == "claim_review":
            args.update(reason="The all-real claim needs a counterexample check." if COACH_INDEX == 1 else
                        "The retained exact counterexample refutes the original all-real claim.",
                        question="Does the all-real claim survive an interior-point check?" if COACH_INDEX == 1 else "",
                        coverage="Inspected the targeted review." if COACH_INDEX == 1 else
                        "Read artifacts/claim-counterexample.json; exact researcher computation retained.")
            if COACH_INDEX > 1:
                args.update(progress="meaningful",
                            progress_reason="artifacts/claim-counterexample.json contains a new exact refutation, not review prose.")
        if decision == "checkpoint":
            args["checkpoint_reason"] = CONFIG["checkpoint_reason"]
        if CONFIG.get("mode") == "closure_critic" and COACH_INDEX > 1:
            args.update(decision="accept", question="", progress="none")
            if ROLE == "adjudicator":
                args["critique_response"] = (
                    "Inspected artifacts/closure-counterexample.json: x=1/2 gives -1/4. "
                    "This refutes the original all-real claim and resolves the critic's objection.")
                if invoke_tool("labgoblin_read_evidence", {"path": "artifacts/closure-counterexample.json"}) is None:
                    return
                corrected_report = invoke_tool("labgoblin_read_evidence", {"path": "report.md"})
                if corrected_report is None:
                    return
                if "all-real claim is false" not in json.dumps(corrected_report):
                    raise ValueError("The required report correction was not published before adjudication")
                args.update(progress="meaningful", required_corrections=[],
                            progress_reason="The new exact counterexample refutes the original claim; critic prose alone did not.")
        if invoke_tool("labgoblin_review_decision", args) is None:
            return
        event("assistant.message", {"messageId": str(uuid.uuid4()), "content": "The fixed stopping review is recorded."})
        event("session.idle", {})
        return
    if CONFIG.get("mode") == "wait":
        ABORT.wait(120)
        return
    if CONFIG.get("mode") == "wait_for_release":
        while not (ROOT / "finish-fixture").exists():
            if ABORT.wait(0.05):
                return
    output = ROOT / "artifacts"
    output.mkdir(exist_ok=True)
    selected = os.environ.get("LABGOBLIN_RESEARCH_PYTHON") or shutil.which("python")
    if CONFIG.get("scientific_wheel") and REQUESTS == 1:
        for command in (
            [selected, "-I", "-B", "-m", "ensurepip"],
            [selected, "-I", "-B", "-m", "pip", "--isolated", "install", "--no-index",
             "--no-deps", "--no-cache-dir", "--disable-pip-version-check", CONFIG["scientific_wheel"]],
        ):
            subprocess.run(command, stdin=subprocess.DEVNULL, stdout=subprocess.PIPE,
                           stderr=subprocess.PIPE, check=True, timeout=60)
        trained = subprocess.check_output([
            selected, "-I", "-B", "-c",
            "import json,sys; from lg_science_fixture import fit;"
            "print(json.dumps({'python':sys.executable,'prefix':sys.prefix,"
            "'weights':fit([(0,1),(1,3)])}))",
        ], stdin=subprocess.DEVNULL, text=True, timeout=10)
        (output / "science-model.json").write_text(trained, encoding="utf-8")
    (ROOT / "python-selection.json").write_text(json.dumps({
        "resolved": selected, "parent": sys.executable}), encoding="utf-8")
    child = subprocess.Popen([selected, "-c", "import sys;print(sys.executable)"],
                             stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True)
    (ROOT / "python-child.json").write_text(json.dumps({"pid": child.pid}), encoding="utf-8")
    try:
        stdout, stderr = child.communicate(timeout=10)
    except subprocess.TimeoutExpired:
        (ROOT / "python-timeout.json").write_text(json.dumps({"pid": child.pid, "returncode": child.poll()}))
        child.kill()
        child.communicate(timeout=5)
        raise
    if child.returncode:
        raise RuntimeError(f"Selected Python failed: {child.returncode}: {stderr}")
    selected_python = stdout.strip()
    if CONFIG.get("mode") == "closing_challenge" and REQUESTS == 2:
        control = subprocess.check_output([
            selected_python, "-I", "-c",
            "import json; values=[2,4,6]; print(json.dumps({'baseline':sum(values)/3,"
            "'shifted':sum(v+1 for v in values)/3}))",
        ], stdin=subprocess.DEVNULL, text=True, timeout=10)
        (output / "closing-control.json").write_text(control, encoding="utf-8")
    if CONFIG.get("mode") == "progress_reviews":
        offset = 1 if REQUESTS < 3 else 2
        control = subprocess.check_output([
            selected_python, "-I", "-c",
            "import json; values=[2,4,6]; print(json.dumps({'baseline':sum(values)/3,"
            f"'shifted':sum(v+{offset} for v in values)/3}}))",
        ], stdin=subprocess.DEVNULL, text=True, timeout=10)
        (output / f"review-control-{REQUESTS}.json").write_text(control, encoding="utf-8")
    result = {"means": [4, 4, 5], "model_free_fixture": True, "python_executable": selected_python}
    (output / "metrics.json").write_text(json.dumps(result), encoding="utf-8")
    (ROOT / "report.md").write_text("Fixed protocol qualification: means are 4, 4 and 5. No model call occurred.\n",
                                  encoding="utf-8")
    (ROOT / "research-notes.md").write_text("Retain the deterministic fixture results.\n", encoding="utf-8")
    if CONFIG.get("mode") == "evaluation" and REQUESTS == 1:
        candidate = ROOT / "candidate"
        candidate.mkdir()
        (candidate / "model.json").write_text(json.dumps({"lookup": {"0": 1, "1": 3}, "fallback": 0}), encoding="utf-8")
        measured = invoke_tool("labgoblin_evaluate", {"stage": "development", "candidate": "candidate"})
        if measured is None:
            return
        development = json.loads(measured["textResultForLlm"])
        (candidate / "model.json").write_text(json.dumps({"slope": 2, "intercept": 1}), encoding="utf-8")
        measured = invoke_tool("labgoblin_evaluate", {
            "stage": "confirmation", "source_run": development["run"], "source_check": development["check"]})
        if measured is None:
            return
        confirmation = json.loads(measured["textResultForLlm"])
        measured = invoke_tool("labgoblin_evaluate", {
            "stage": "regression", "candidate": "candidate",
            "source_run": confirmation["run"], "source_check": confirmation["check"]})
        if measured is None:
            return
        regression = json.loads(measured["textResultForLlm"])
        (output / "evaluation-fixture.json").write_text(json.dumps({
            "development": development, "confirmation": confirmation, "regression": regression}), encoding="utf-8")
    if CONFIG.get("mode") == "operator_ideas":
        prompt = (ROOT / f"fixture-prompt-{SESSION}-{REQUESTS}.txt").read_text(encoding="utf-8")
        relative = prompt.split("captured delivery index:\n", 1)[1].splitlines()[0]
        delivery = json.loads((ROOT / relative).read_text(encoding="utf-8"))
        item = delivery["items"][0]
        document = json.loads((ROOT / item["file"]).read_text(encoding="utf-8"))
        offset = document["offset"]
        if type(offset) is not int:
            raise ValueError("The model-free idea fixture requires an integer offset")
        control = subprocess.check_output([
            selected_python, "-I", "-c",
            "import json;values=[2,4,6];"
            f"print(json.dumps({{'baseline':sum(values)/3,'shifted':sum(v+{offset} for v in values)/3}}))",
        ], stdin=subprocess.DEVNULL, text=True, timeout=10)
        (output / "idea-control.json").write_text(control, encoding="utf-8")
        (output / "idea-source.json").write_text(json.dumps(item), encoding="utf-8")
    if CONFIG.get("mode") == "claim_review":
        claim = "Claim: x*x-x is nonnegative for every real x because it is zero at x=0 and x=1."
        if REQUESTS == 1:
            (ROOT / "research-notes.md").write_text(claim, encoding="utf-8")
            (ROOT / "report.md").write_text(claim, encoding="utf-8")
        else:
            control = subprocess.check_output([
                selected_python, "-I", "-c",
                "import json;from fractions import Fraction;x=Fraction(1,2);"
                "print(json.dumps({'x':str(x),'value':str(x*x-x)}))",
            ], stdin=subprocess.DEVNULL, text=True, timeout=10)
            (output / "claim-counterexample.json").write_text(control, encoding="utf-8")
            (ROOT / "report.md").write_text("The all-real nonnegativity claim is false: at x=1/2 the value is -1/4.\n",
                                          encoding="utf-8")
    if CONFIG.get("mode") == "closure_critic":
        claim = "Claim: two zeros at x=0 and x=1 justify ending investigation of whether x*x-x >= 0 for all real x."
        if REQUESTS < 3:
            (ROOT / "research-notes.md").write_text(claim, encoding="utf-8")
            (ROOT / "report.md").write_text(claim, encoding="utf-8")
        else:
            control = subprocess.check_output([
                selected_python, "-I", "-c",
                "import json;from fractions import Fraction;x=Fraction(1,2);"
                "print(json.dumps({'x':str(x),'value':str(x*x-x)}))",
            ], stdin=subprocess.DEVNULL, text=True, timeout=10)
            (output / "closure-counterexample.json").write_text(control, encoding="utf-8")
            for name in ("research-notes.md", "report.md"):
                (ROOT / name).write_text("The exact x=1/2 counterexample gives -1/4; the all-real claim is false.\n", encoding="utf-8")
    if CONFIG.get("mode", "").startswith("consult") and REQUESTS == 1 and CONFIG.get("caller", "researcher") in ("researcher", "both"):
        if invoke_tool("labgoblin_consult", {"question": "What does this known-answer control establish?",
                                           "evidence_paths": ["research-notes.md"]}) is None:
            return
    event("assistant.message", {"messageId": str(uuid.uuid4()), "content": "The fixed fixture completed; see report.md."})
    event("session.idle", {})


def exercise_checked():
    try:
        exercise()
    except (OSError, ValueError, RuntimeError, subprocess.SubprocessError) as error:
        event("session.error", {"errorType": "fixture_failure", "message": str(error)})
        event("session.idle", {})


while True:
    header = sys.stdin.buffer.readline()
    if not header:
        break
    if not header.startswith(b"Content-Length:"):
        raise ValueError(f"Unexpected RPC header: {header!r}")
    size = int(header.split(b":", 1)[1])
    if size > 1024 * 1024 or sys.stdin.buffer.readline() != b"\r\n":
        raise ValueError("Invalid bounded RPC frame")
    request = json.loads(sys.stdin.buffer.read(size))
    if request.get("id") == "fixture-hook" and "method" not in request:
        if "error" in request:
            raise ValueError(f"SDK hook dispatch failed: {request['error']}")
        HOOK_RESULT = request["result"]["output"]
        HOOK_DONE.set()
        continue
    method, params = request["method"], request.get("params", {})
    with (ROOT / "fixture-rpc.jsonl").open("a", encoding="utf-8") as stream:
        stream.write(json.dumps({"method": method, "session_id": params.get("sessionId"),
                                 "session_limits": params.get("execution", {}).get("limits")}) + "\n")
    if method == "connect":
        result = {"ok": True, "protocolVersion": 4, "version": "model-free-fixture"}
    elif method == "models.list":
        result = {"models": [
            {"id": name, "name": name, "policy": {"state": "enabled", "terms": ""},
             "capabilities": {"supports": {"vision": True, "reasoningEffort": True}},
             "supportedReasoningEfforts": ["none", "minimal", "low", "medium", "high", "xhigh", "max"]}
            for name in CONFIG.get("models", ["model-free"])]}
    elif method in ("session.create", "session.resume"):
        SESSION = params["sessionId"]
        RESUMED = method == "session.resume"
        session_record = ROOT / f"fixture-session-{SESSION}.json"
        usage_record_path = ROOT / f"fixture-session-usage-{SESSION}.json"
        if RESUMED:
            if not session_record.exists():
                emit({"jsonrpc": "2.0", "id": request["id"],
                      "error": {"code": -32603, "message": f"Failed to load session events: Session not found: {SESSION}"}})
                continue
            PRIOR_NANO = (json.loads(usage_record_path.read_text(encoding="utf-8"))["totalNanoAiu"]
                          if usage_record_path.exists() else 0) + CONFIG.get("tamper_session_nano", 0)
            limits = (params.get("execution") or {}).get("limits") or {}
            if limits.get("maxAiCredits") is not None and limits["maxAiCredits"] * 1_000_000_000 <= PRIOR_NANO:
                emit({"jsonrpc": "2.0", "id": request["id"],
                      "error": {"code": -32603, "message": (
                          f"session resume failed: GenericFailure, This session has already used "
                          f"{PRIOR_NANO / 1_000_000_000:.2f} AI credits. The session limit must be above "
                          f"{PRIOR_NANO / 1_000_000_000:.2f}.")}})
                continue
        else:
            PRIOR_NANO = 0
        MODEL, EFFORT = params["model"], params["inference"]["reasoningEffort"]
        TOOLS = params["tools"].get("definitions", [])
        names = {tool["name"] for tool in TOOLS}
        ROLE = ("skill-extraction" if "labgoblin_skill_history" in names
                else "inspector" if "labgoblin_inspect_read" in names else "coach" if "labgoblin_review_decision" in names
                else "goal-review" if "labgoblin_read_trajectory" in names
                else "adviser" if "labgoblin_read_evidence" in names else "researcher")
        if "FRESH closure adjudicator" in params.get("systemMessage", {}).get("content", ""):
            ROLE = "adjudicator"
        if ROLE in ("coach", "adjudicator"):
            counter = ROOT / "fixture-coach-count"
            COACH_INDEX = int(counter.read_text()) if counter.exists() else 0
            if ROLE == "coach":
                COACH_INDEX += 1
                counter.write_text(str(COACH_INDEX), encoding="utf-8")
        session_record.write_text(json.dumps(params), encoding="utf-8")
        result = {"sessionId": SESSION, "workspacePath": str(ROOT)}
    elif method == "session.remote.enable" and params["mode"] == "off":
        result = {"started": False, "remoteSteerable": False}
    elif method == "sessions.getRemoteControlStatus":
        result = {"status": {"state": "off"}}
    elif method == "session.model.getCurrent":
        result = {"modelId": MODEL, "reasoningEffort": EFFORT}
    elif method == "session.tools.initializeAndValidate":
        result = {}
    elif method == "session.tools.getCurrentMetadata":
        result = {"tools": [{"name": tool["name"], "description": tool.get("description", "")} for tool in TOOLS] +
                           ([{"name": "web_fetch", "description": "Model-free fixture; no actual HTTP request"}]
                            if ROLE == "adviser" else [])}
    elif method == "session.tools.handlePendingToolCall":
        TOOL_RESULT = params.get("result", {"resultType": "failure", "error": params.get("error")})
        TOOL_DONE.set()
        result = {"success": True}
    elif method == "session.permissions.setMode":
        result = {"success": True, "mode": params["mode"]}
    elif method == "session.tasks.list":
        tasks = []
        if (MEETING_CHILD is not None and MEETING_CHILD.poll() is None
                and CONFIG.get("supervisor_mode") in ("tracked_task", "followup_turn")):
            tasks.append({"id": "meeting-child", "type": "shell", "attachmentMode": "detached",
                          "command": "model-free child", "description": "Owned synthetic experiment",
                          "startedAt": datetime.now(timezone.utc).isoformat(), "status": "running",
                          "pid": MEETING_CHILD.pid})
        result = {"tasks": tasks}
    elif method == "session.tasks.waitForPending":
        (ROOT / "fixture-drain-started").write_text("requested", encoding="utf-8")
        def finish_wait(request_id):
            if CONFIG.get("supervisor_mode") in ("tracked_task", "followup_turn"):
                MEETING_DONE.wait(45)
            emit({"jsonrpc": "2.0", "id": request_id, "result": {}})
        threading.Thread(target=finish_wait, args=(request["id"],), daemon=True).start()
        continue
    elif method in ("session.options.update", "session.detach", "session.abort", "runtime.shutdown"):
        if method == "session.options.update":
            limits = (params.get("execution") or {}).get("limits") or {}
            current_nano = PRIOR_NANO + REQUESTS * CONFIG.get("role_costs", {}).get(ROLE, CONFIG.get("cost", 10_000_000_000))
            if limits.get("maxAiCredits") is not None and limits["maxAiCredits"] * 1_000_000_000 <= current_nano:
                emit({"jsonrpc": "2.0", "id": request["id"],
                      "error": {"code": -32603, "message": "Cumulative session limit must exceed current session usage"}})
                continue
        if method in ("session.detach", "runtime.shutdown"):
            time.sleep(CONFIG.get("shutdown_delays", {}).get(ROLE, {}).get(method, 0))
        if method == "session.detach" and CONFIG.get("mode") == "terminal_usage_recovery":
            event("session.shutdown", {
                "shutdownType": "routine", "sessionStartTime": 1794424513777,
                "currentModel": MODEL, "totalNanoAiu": PRIOR_NANO + 12_000_000_000,
                "totalApiDurationMs": 0, "modelMetrics": {},
                "codeChanges": {"filesModified": [], "linesAdded": 0, "linesRemoved": 0},
            })
        result = {"success": True}
    elif method == "session.usage.getMetrics":
        if REQUESTS and (CONFIG.get("mode") == "missing_usage" or
                         ROLE == "adviser" and CONFIG.get("mode") == "consult_missing_usage" or
                         ROLE == "goal-review" and CONFIG.get("checkin_failure") == "missing_usage"):
            emit({"jsonrpc": "2.0", "id": request["id"],
                  "error": {"code": -32000, "message": "Deliberate final usage failure"}})
            continue
        total_nano = PRIOR_NANO + REQUESTS * CONFIG.get("role_costs", {}).get(ROLE, CONFIG.get("cost", 10_000_000_000))
        if SESSION is not None:
            (ROOT / f"fixture-session-usage-{SESSION}.json").write_text(
                json.dumps({"totalNanoAiu": total_nano}), encoding="utf-8")
        result = {
            "codeChanges": {"filesModified": [], "filesModifiedCount": 0, "linesAdded": 0, "linesRemoved": 0},
            "lastCallInputTokens": 0, "lastCallOutputTokens": 0, "modelMetrics": {},
            "sessionStartTime": "2026-10-14T00:00:00Z", "totalApiDurationMs": 0,
            "totalPremiumRequestCost": 0, "totalUserRequests": REQUESTS,
            "totalNanoAiu": total_nano,
        }
    elif method == "session.send":
        REQUESTS += 1
        if ROLE in ("inspector", "goal-review") or CONFIG.get("mode") in ("closing_challenge", "progress_reviews", "claim_review", "closure_critic", "operator_ideas", "supervisor_review"):
            (ROOT / f"fixture-prompt-{SESSION}-{REQUESTS}.txt").write_text(params["prompt"], encoding="utf-8")
        result = {"messageId": str(uuid.uuid4())}
    else:
        emit({"jsonrpc": "2.0", "id": request.get("id"),
              "error": {"code": -32601, "message": f"Unimplemented model-free method: {method}"}})
        continue
    emit({"jsonrpc": "2.0", "id": request["id"], "result": result})
    if method == "session.send":
        threading.Thread(target=exercise_checked, daemon=True).start()
    elif method == "session.abort":
        ABORT.set()
        if CONFIG.get("mode") != "terminal_usage_recovery":
            event("session.idle", {"aborted": True})
    elif method == "runtime.shutdown":
        break
