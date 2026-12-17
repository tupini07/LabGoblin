import asyncio
from dataclasses import replace
import json
import io
from pathlib import Path
import time
from types import SimpleNamespace

import pytest

from labgoblin import credits, guidance, provider
from labgoblin.storage import read_json
from tests.conftest import arm


def model_info(model_id="model-free", **changes):
    from copilot import Model
    return Model.from_dict({
        "id": model_id, "name": model_id,
        "capabilities": {"supports": {"vision": True, "reasoningEffort": True}},
        "policy": {"state": "enabled", "terms": ""},
        "supportedReasoningEfforts": ["none", "minimal", "low", "medium", "high", "xhigh", "max"],
        **changes,
    })


class Value:
    def __init__(self, value):
        self.value = value

    def to_dict(self):
        return self.value


class Event:
    def __init__(self, kind, **data):
        self.type = SimpleNamespace(value=kind)
        self.data = SimpleNamespace(**data)
        self.raw = {"type": kind, "data": data}

    def to_dict(self):
        return self.raw


def test_retention_failure_does_not_hide_idle_or_credit_exhaustion(project, ledger, monkeypatch):
    envelope = arm(project, ledger)
    session = provider.Session(envelope, "researcher", "fixture", envelope.allowance_nano,
                               FakeClient({}), time.monotonic() + 90)
    session.observed_turn = True
    try:
        def fail(*args, **kwargs):
            raise OSError("Injected storage failure")
        monkeypatch.setattr(session.events, "append", fail)
        with pytest.raises(OSError, match="storage"):
            session.event(Event("session.idle"))
        assert session.idle.is_set() and "retention failed" in session.failure
        with pytest.raises(OSError, match="storage"):
            session.event(Event("session.error", message="Quota reached", error_type="session_limits_exhausted"))
        assert session.limit_reached
        assert "retention failed" in session.failure and not session.failure_is_limit
    finally:
        session.events.close()


class FakeSession:
    def __init__(self, options, script):
        self.options, self.script = options, script
        self.session_id = options.get("session_id")
        self.used = script.get("initial_used_nano", 0)
        self.prompts, self.aborted, self.updates = [], False, []
        self.tool_results = []
        self.hook_results = []
        self.tool_worker = None
        self.rpc = SimpleNamespace(
            remote=SimpleNamespace(enable=self.set_remote),
            model=SimpleNamespace(get_current=self.current_model),
            permissions=SimpleNamespace(set_mode=self.permissions),
            usage=SimpleNamespace(get_metrics=self.metrics),
            options=SimpleNamespace(update=self.update),
            tasks=SimpleNamespace(list=self.tasks, wait_for_pending=self.wait_for_tasks),
            tools=SimpleNamespace(initialize_and_validate=self.initialize_tools, get_current_metadata=self.metadata))

    async def set_remote(self, request):
        assert request.mode.value == "off"
        return Value(self.script.get("session_privacy", {"started": False, "remoteSteerable": False}))

    async def initialize_tools(self):
        return Value({"success": True})

    async def tasks(self):
        return Value({"tasks": self.script.get("tasks", []) if self.prompts else []})

    async def wait_for_tasks(self, **kwargs):
        return Value({})

    async def current_model(self):
        return Value(self.script.get("applied_model", {
            "modelId": self.options["model"], "reasoningEffort": self.options["inference"]["reasoning_effort"]}))

    async def metadata(self):
        if self.script.get("metadata_unavailable"):
            return Value({"tools": None})
        names = [tool.name for tool in self.options["tools"].get("definitions", [])]
        if "on_post_tool_use" in self.options["hooks"]["handlers"] and not self.script.get("missing_web"):
            names.append("web_fetch")
        return Value({"tools": [{"name": name} for name in names]})

    async def permissions(self, request):
        return Value({"success": True, "mode": request.mode.value})

    async def metrics(self):
        if self.prompts and self.script.get("missing_usage"):
            raise RuntimeError("Deliberate missing adviser usage")
        return Value({"totalNanoAiu": self.used, "model_free_fixture": True})

    async def update(self, request):
        self.updates.append(request.execution.limits.max_ai_credits)
        return Value({"success": not (self.script.get("update_error", False)
                                      or self.script.get("update_error_at") == len(self.updates))})

    def event(self, kind, **data):
        self.options["events"]["on_event"](Event(kind, **data))

    async def send(self, prompt):
        self.prompts.append(prompt)
        self.event("assistant.turn_start")
        self.used += self.script.get("cost_nano", self.script.get("cost", 10) * credits.NANO)
        if self.script.get("wait"):
            if self.script.get("cancel"):
                Path(self.script["cancel"]).write_text("operator stop\n", encoding="utf-8")
            return
        if self.script.get("consult"):
            self.tool_worker = asyncio.create_task(self.consult_and_finish())
            return
        if self.script.get("pre_tools"):
            self.tool_worker = asyncio.create_task(self.hooks_and_finish())
            return
        for args in self.script.get("trajectory_reads", []):
            tool = next(tool for tool in self.options["tools"]["definitions"] if tool.name == "labgoblin_read_trajectory")
            self.tool_results.append(tool.handler(SimpleNamespace(arguments=args)))
        await self.finish()

    async def hooks_and_finish(self):
        async def hook(name):
            value = self.options["hooks"]["handlers"]["on_pre_tool_use"](
                {"sessionId": self.options["session_id"], "toolName": name, "toolArgs": {}},
                {"session_id": self.options["session_id"]})
            if asyncio.iscoroutine(value):
                value = await value
            self.hook_results.append(value)
        if self.script.get("parallel_hooks"):
            await asyncio.gather(*(hook(name) for name in self.script["pre_tools"]))
        else:
            for name in self.script["pre_tools"]:
                await hook(name)
        await self.finish()

    async def consult_and_finish(self):
        if self.script.get("concurrent"):
            tool = next(tool for tool in self.options["tools"]["definitions"] if tool.name == "labgoblin_consult")
            self.tool_results = await asyncio.gather(*(tool.handler(SimpleNamespace(
                session_id=self.options["session_id"], tool_call_id=f"call-{index}",
                tool_name=tool.name, arguments=args)) for index, args in enumerate(self.script["consult"])))
            await self.finish()
            return
        for index, args in enumerate(self.script["consult"]):
            tool = next(tool for tool in self.options["tools"]["definitions"] if tool.name == "labgoblin_consult")
            call = SimpleNamespace(session_id=self.options["session_id"], tool_call_id=f"call-{index}",
                                   tool_name=tool.name, arguments=args)
            result = await tool.handler(call)
            self.tool_results.append(result)
            if self.script.get("duplicate"):
                self.tool_results.append(await tool.handler(call))
            if self.script.get("changed_duplicate"):
                call.arguments = {**args, "question": "A different question under the same call ID"}
                self.tool_results.append(await tool.handler(call))
            if self.script.get("changed_purpose"):
                call.arguments = {**args, "purpose": "claim_review"}
                self.tool_results.append(await tool.handler(call))
        await self.finish()

    async def finish(self):
        script = {**self.script, **self.script.get("turns", [{}] * len(self.prompts))[len(self.prompts) - 1]}
        if self.script.get("error"):
            self.event("session.error", message="ordinary failure", error_type="ordinary")
            self.event("session.error", message="quota failure", error_type="session_limits_exhausted")
        if "decision" in script and not script.get("no_decision"):
            tools = self.options["tools"]["definitions"]
            tool = next(tool for tool in tools if tool.name == "labgoblin_review_decision")
            args = {
                "decision": script["decision"], "reason": script.get("reason", "A meaningful stopping assessment"),
                "question": "Does the result hold on the required second family?",
                "coverage": "Read the supplied goal and retained answer; geometry not independently recomputed",
            }
            if self.prompts[-1].startswith("Stopping review after researcher follow-up"):
                args.update(progress=script.get("progress", "none"),
                            progress_reason=script.get("progress_reason", "The fixture supplies no changed scientific evidence."))
            if "critique_response" in script:
                args["critique_response"] = script["critique_response"]
                args["required_corrections"] = script.get("required_corrections", [])
            elif "required_corrections" in script:
                args["required_corrections"] = script["required_corrections"]
            if script["decision"] == "needs_operator":
                args.update(dependency="permission", question="May I access the required unavailable input?")
            if script["decision"] == "checkpoint":
                args["checkpoint_reason"] = script["checkpoint_reason"]
            result = await tool.handler(SimpleNamespace(tool_name="labgoblin_review_decision", arguments=args))
            assert result.result_type == script.get("decision_result_type", "success")
        self.event("assistant.message", content=script.get("answer", "Research answer with retained evidence"))
        if self.script.get("quota"):
            self.event("session.info", info_type="session_limits",
                       message="Session limit reached. Increase or unset the session limit to continue.")
        self.event("session.idle")

    async def abort(self):
        self.aborted = True
        if self.tool_worker is not None and not self.tool_worker.done():
            self.tool_worker.cancel()
            try:
                await self.tool_worker
            except asyncio.CancelledError:
                pass
        self.event("session.idle")

    async def disconnect(self):
        pass


class FakeClient:
    def __init__(self, script):
        self.script = script
        self.stopped = False
        self.session = None
        self.rpc = SimpleNamespace(sessions=SimpleNamespace(get_remote_control_status=self.remote_status))

    async def remote_status(self):
        return Value({"status": {"state": self.script.get("remote_control", "off")}})

    async def start(self):
        if self.script.get("startup_error"):
            raise RuntimeError("Runtime unavailable")

    async def create_session(self, **options):
        if self.script.get("create_auth_error"):
            raise RuntimeError(self.script["create_auth_error"])
        self.session = FakeSession(options, self.script)
        return self.session

    async def resume_session(self, session_id, **options):
        assert options.get("continue_pending_work") is False
        assert "cloud" not in options
        self.session = FakeSession({"session_id": session_id, **options}, self.script)
        self.session.session_id = self.script.get("resumed_session_id", session_id)
        return self.session

    async def list_models(self):
        if self.script.get("catalog_error"):
            raise RuntimeError("Model catalog unavailable")
        if self.script.get("auth_error"):
            raise RuntimeError(self.script["auth_error"])
        return self.script.get("models", [model_info()])

    async def stop(self):
        self.stopped = True

    async def force_stop(self):
        self.stopped = True


def exercise(envelope, scripts, *, seconds=120):
    clients = []
    def factory(envelope, *, coach=False):
        value = FakeClient(scripts[len(clients)])
        clients.append(value)
        return value
    result = asyncio.run(provider.drive(envelope, time.monotonic() + seconds, client_factory=factory))
    return result, clients, read_json(Path(envelope.root) / "result.json")


def test_shutdown_retains_original_stop_and_each_failed_stage_after_log_cutoff(project, ledger, monkeypatch):
    root, config, record = project
    envelope = arm((root, replace(config, max_event_log_bytes=1), record), ledger)
    async def abort_failure(self):
        raise TimeoutError("Deliberate abort timeout")
    async def disconnect_failure(self):
        raise RuntimeError("Deliberate disconnect failure")
    monkeypatch.setattr(FakeSession, "abort", abort_failure)
    monkeypatch.setattr(FakeSession, "disconnect", disconnect_failure)
    code, clients, result = exercise(envelope, [{"wait": True, "cancel": str(Path(envelope.root) / "cancel")}])
    assert code == 1 and result["status"] == "failed"
    assert result["primary_outcome"]["status"] == "cancelled"
    assert "Operator cancellation" in result["reason"]
    assert "abort: TimeoutError" in result["reason"] and "disconnect: RuntimeError" in result["reason"]
    directory = Path(envelope.root)
    assert read_json(directory / "stop.json")["status"] == "cancelled"
    shutdown = read_json(directory / "sessions" / "researcher" / "shutdown.json")
    assert [item["stage"] for item in shutdown["errors"]] == ["abort", "disconnect"]
    assert "Traceback" in shutdown["errors"][0]["traceback"]
    assert not shutdown["usage_complete"] and not (directory / "usage.json").exists()
    assert read_json(directory / "sessions" / "researcher" / "events-manifest.json")["omitted"]
    assert clients[0].stopped


def test_shutdown_identifies_idle_wait_timeout_without_promoting_partial_usage(project, ledger, monkeypatch):
    envelope = arm(project, ledger)
    async def no_idle(self):
        self.aborted = True
    bounded = provider.Session.bounded
    async def short_idle_wait(self, awaitable, seconds=10):
        return await bounded(self, awaitable, 0.001 if self.aborting and seconds == 10 else seconds)
    monkeypatch.setattr(FakeSession, "abort", no_idle)
    monkeypatch.setattr(provider.Session, "bounded", short_idle_wait)
    code, clients, result = exercise(envelope, [{"wait": True, "cancel": str(Path(envelope.root) / "cancel")}])
    assert code == 1 and "wait for idle after abort: TimeoutError" in result["reason"]
    assert "timed out after" in result["reason"]
    assert not (Path(envelope.root) / "usage.json").exists() and clients[0].stopped


@pytest.mark.parametrize("defect", [
    None, "missing_start", "wrong_session", "wrong_start_time", "nonroutine", "decreasing",
    "invalid_amount", "wrong_model", "duplicate_start", "duplicate_shutdown", "later_event",
    "omitted", "tampered", "stop_failure", "log_close_failure", "paged", "too_large", "missing_model",
])
def test_terminal_shutdown_recovers_billing_without_recovering_research(project, ledger, monkeypatch, defect):
    root, config, record = project
    if defect == "omitted":
        config = replace(config, max_event_log_bytes=1)
    envelope = arm((root, config, record), ledger)
    start = FakeClient.create_session
    bounded = provider.Session.bounded
    metrics = provider.Session.metrics

    async def create(self, **options):
        session = await start(self, **options)
        if defect != "missing_start":
            session.event("session.start", sessionId="another-session" if defect == "wrong_session" else options["session_id"],
                          startTime="2026-11-11T19:15:13.777Z")
            if defect == "duplicate_start":
                session.event("session.start", sessionId=options["session_id"], startTime="2026-11-11T19:15:13.777Z")
        return session

    async def send(self, prompt):
        self.prompts.append(prompt)
        self.used = 10 * credits.NANO
        self.event("assistant.turn_start")

    async def captured_metrics(self):
        await metrics(self)
        if self.sent:
            self.session.event("session.error", message="Connection timed out after five retries", error_type="network")

    async def no_idle(self):
        self.aborted = True

    async def disconnect(self):
        if defect == "missing_model":
            self.options["events"]["on_event"].__self__.model_snapshot.clear()
        self.event("session.shutdown", shutdownType="crash" if defect == "nonroutine" else "routine",
                   sessionStartTime=1794424513778 if defect == "wrong_start_time" else 1794424513777,
                   currentModel=(None if defect == "missing_model" else
                                 "other-model" if defect == "wrong_model" else "auto"),
                   totalNanoAiu=(-1 if defect == "invalid_amount" else
                                 9 * credits.NANO if defect == "decreasing" else 12 * credits.NANO),
                   extra="x" * (20000 if defect == "paged" else 65536 if defect == "too_large" else 0))
        if defect == "duplicate_shutdown":
            self.event("session.shutdown", shutdownType="routine", sessionStartTime=1794424513777,
                       currentModel="auto", totalNanoAiu=12 * credits.NANO)
        if defect == "later_event":
            self.event("assistant.turn_start")
        if defect == "tampered":
            path = Path(envelope.root) / "sessions" / "researcher" / "events.jsonl"
            body = path.read_bytes()
            path.write_bytes(body.replace(b"12000000000", b"13000000000"))

    async def stop(self):
        if defect == "stop_failure":
            raise RuntimeError("Owned runtime stop failed")
        self.stopped = True

    async def short_wait(self, awaitable, seconds=10):
        return await bounded(self, awaitable, .001 if self.aborting and seconds == 10 else seconds)

    monkeypatch.setattr(FakeClient, "create_session", create)
    monkeypatch.setattr(FakeClient, "stop", stop)
    monkeypatch.setattr(FakeSession, "send", send)
    monkeypatch.setattr(FakeSession, "abort", no_idle)
    monkeypatch.setattr(FakeSession, "disconnect", disconnect)
    monkeypatch.setattr(provider.Session, "bounded", short_wait)
    monkeypatch.setattr(provider.Session, "metrics", captured_metrics)
    if defect == "log_close_failure":
        close = provider.EventLog.close

        def fail_close(self):
            close(self)
            raise OSError("Sealed manifest publication failed")

        monkeypatch.setattr(provider.EventLog, "close", fail_close)
    code, clients, result = exercise(envelope, [{}])
    assert code == 1 and result["status"] == result["primary_outcome"]["status"] == "failed"
    assert result["primary_outcome"]["reason"] == "Connection timed out after five retries"
    assert "wait for idle after abort: TimeoutError" in result["reason"]
    assert clients[0].stopped and len(clients[0].session.prompts) == 1
    assert clients[0].session.options["events"]["on_event"].__self__.waiting
    directory = Path(envelope.root)
    shutdown = read_json(directory / "sessions" / "researcher" / "shutdown.json")
    assert read_json(directory / "sessions" / "researcher" / "usage-progress.json")["usage"]["totalNanoAiu"] == 10 * credits.NANO
    assert shutdown["errors"][0]["stage"] == "wait for idle after abort"
    if defect in (None, "paged"):
        usage = read_json(directory / "usage.json")
        assert usage["complete"] and usage["totalNanoAiu"] == 12 * credits.NANO
        assert shutdown["usage_complete"]
        session = usage["sessions"][0]
        assert session["event_log"]["closed"] and session["complete"]
        assert session["terminal_usage_evidence"]["shutdown"]["sequence"] > 0
        assert not (directory / "sessions" / "researcher" / "settled-prompt-1.json").exists()
    else:
        assert not shutdown["usage_complete"]
        assert not (directory / "usage.json").exists()


@pytest.mark.parametrize("operation,stage", [("disconnect", "disconnect"), ("stop", "stop runtime")])
def test_stalled_shutdown_respects_session_deadline_and_retains_failure(
        project, ledger, monkeypatch, operation, stage):
    envelope = arm(project, ledger)
    client = FakeClient({})

    async def check():
        session = provider.Session(envelope, "goal-review-0", "stalled-shutdown",
                                   30 * credits.NANO, client, time.monotonic() + 120, purpose="coach")
        await session.start()
        await session.ask("Check the retained evidence.", lambda: None)
        forced = []

        async def stall():
            await asyncio.Event().wait()

        async def force_stop():
            forced.append(True)
            client.stopped = True

        monkeypatch.setattr(client.session if operation == "disconnect" else client, operation, stall)
        monkeypatch.setattr(client, "force_stop", force_stop)
        started = time.monotonic()
        session.deadline = deadline = started + 0.05
        with pytest.raises(RuntimeError, match=f"{stage}: TimeoutError"):
            await session.close()
        assert time.monotonic() - started < 2
        assert session.deadline == deadline and forced == [True] and client.stopped
        shutdown = read_json(session.directory / "shutdown.json")
        assert shutdown["usage_complete"] and session.events.closed
        assert [error["stage"] for error in shutdown["errors"]] == [stage]
        assert read_json(session.directory / "usage.json")["complete"]

    asyncio.run(check())


def test_console_encoding_does_not_interrupt_original_unicode_retention(project, ledger, monkeypatch):
    envelope = arm(project, ledger)
    session = provider.Session(envelope, "researcher", envelope.id, envelope.allowance_nano,
                               FakeClient({}), time.monotonic() + 60)
    raw = io.BytesIO()
    output = io.TextIOWrapper(raw, encoding="cp1252")
    try:
        with monkeypatch.context() as patch:
            patch.setattr(provider.sys, "stdout", output)
            session.event(Event("assistant.message", content="A \u2192 B \u2265 C"))
        assert b"\\u2192" in raw.getvalue() and b"\\u2265" in raw.getvalue()
        assert session.answer == "A \u2192 B \u2265 C"
        assert json.loads((session.directory / "events.jsonl").read_bytes())["data"]["content"] == session.answer
    finally:
        session.events.close()
        output.close()


@pytest.mark.parametrize("filename,stage", [
    ("stop.json", "Publish primary outcome"),
    ("shutdown.json", "publish shutdown record"),
    ("usage.json", "Publish aggregate usage"),
])
def test_finalization_publication_failure_still_retires_clients_and_keeps_primary_outcome(
        project, ledger, monkeypatch, filename, stage):
    envelope = arm(project, ledger)
    original = provider.publish_json
    def fail(path, value):
        if Path(path).name == filename and (filename != "usage.json" or Path(path).parent == Path(envelope.root)):
            raise OSError("Deliberate diagnostic publication failure")
        original(path, value)
    monkeypatch.setattr(provider, "publish_json", fail)
    code, clients, result = exercise(envelope, [{}])
    assert code == 1 and result["status"] == "failed"
    assert stage in result["reason"] and "Deliberate diagnostic publication failure" in result["reason"]
    assert result["primary_outcome"]["status"] == "completed"
    assert clients[0].stopped


@pytest.mark.parametrize("coach", [False, True])
def test_client_disables_sync_without_removed_remote_flag(project, ledger, monkeypatch, coach):
    import copilot
    monkeypatch.setattr(copilot, "CopilotClient", lambda **options: options)
    envelope = arm(project, ledger)
    options = provider.client_for(envelope, coach=coach)
    command = read_json(Path(envelope.root) / "prompt.json")["provider_command"]
    assert options["runtime"].path == command[0]
    assert options["runtime"].args == (
        *command[1:], "--no-auto-update", "--sync-session=off", "--no-remote-export",
        "--no-ask-user", "--disable-builtin-mcps")
    assert options["mode"] == ("empty" if coach else "coding-agent")


@pytest.mark.parametrize("role,purpose", [
    ("researcher", None), ("coach-0", None), ("consult-0", "advice"),
    ("consult-1", "claim_review"), ("consult-2", "closure_critique"),
    ("adjudicator-1", "coach"),
])
def test_every_role_explicitly_disables_remote_session_and_operator_discovery(project, ledger, role, purpose):
    envelope = arm(project, ledger)
    client = FakeClient({})
    session = provider.Session(envelope, role, envelope.id, 30 * credits.NANO,
                               client, time.monotonic() + 60, purpose=purpose)

    async def check():
        try:
            await session.start()
            options = client.session.options
            assert options["cloud"] is None
            assert options["github"]["fetch_managed_settings"] is True
            decision = options["permissions"]["on_request"](
                SimpleNamespace(managed_approval_required=True), {"managed_settings_enabled": True})
            assert decision.to_dict()["kind"] == ("user-not-available" if role == "researcher" else "denied-by-rules")
            assert options["enable_config_discovery"] is False
            assert options["instructions"]["skip_custom_instructions"] is True
            assert options["instructions"]["on_demand_discovery"] is False
            assert options["agents"]["definitions"] == []
            assert options["skills"]["enabled"] is False
            assert options["plugins"]["directories"] == []
            assert not client.session.prompts
        finally:
            await session.close()

    asyncio.run(check())
    assert client.stopped


@pytest.mark.parametrize("privacy", [{"started": True, "remoteSteerable": False},
                                     {"started": False, "remoteSteerable": True}, {"remoteSteerable": False}])
def test_unconfirmed_remote_privacy_fails_before_prompt(project, ledger, privacy):
    code, clients, result = exercise(arm(project, ledger), [{"session_privacy": privacy}])
    assert code == 1 and "session export and steering" in result["reason"]
    assert clients[0].stopped and not clients[0].session.prompts


def test_plain_research_is_one_normal_session_without_handoffs(project, ledger):
    envelope = arm(project, ledger)
    result, clients, outcome = exercise(envelope, [{}])
    assert result == 0
    assert outcome["status"] == "completed"
    assert len(clients) == 1
    options = clients[0].session.options
    assert "definitions" not in options["tools"] and "available_tools" not in options["tools"]
    assert options["system_message"]["mode"] == "append"
    assert options["execution"]["limits"] == {"max_ai_credits": 300.0}
    assert clients[0].stopped
    usage = read_json(Path(envelope.root) / "usage.json")
    assert usage["complete"] and usage["totalNanoAiu"] == 10 * credits.NANO
    assert not list(Path(envelope.project).rglob("handoff.json"))


def test_locked_usage_progress_never_kills_research_or_blocks_final_usage_json(project, ledger, monkeypatch, capsys):
    from labgoblin import storage
    envelope = arm(project, ledger)
    real_atomic = storage.atomic_json

    def deny_progress(path, value, **kwargs):
        if Path(path).name == "usage-progress.json":
            err = PermissionError("Antivirus locked usage-progress.json")
            err.winerror = 5
            raise err
        return real_atomic(path, value, **kwargs)

    monkeypatch.setattr(storage, "atomic_json", deny_progress)
    code, clients, outcome = exercise(envelope, [{}])
    assert code == 0 and outcome["status"] == "completed"
    assert outcome["finalization_errors"] == []
    root = Path(envelope.root)
    usage = read_json(root / "usage.json")
    assert usage["complete"] is True and usage["totalNanoAiu"] == 10 * credits.NANO
    assert read_json(root / "sessions" / "researcher" / "usage.json")["complete"] is True
    assert "usage progress publication deferred" in capsys.readouterr().err


def test_locked_final_event_manifest_preserves_settled_aggregate_billing_and_records_error(project, ledger, monkeypatch):
    from labgoblin import session_log, storage
    envelope = arm(project, ledger)
    real_atomic = storage.atomic_json

    def deny_manifests_after_init(path, value, **kwargs):
        if Path(path).name == "events-manifest.json" and value.get("seen", 0) > 0:
            err = PermissionError("Persistent exclusive lock on events-manifest.json")
            err.winerror = 32
            raise err
        return real_atomic(path, value, **kwargs)

    monkeypatch.setattr(storage, "atomic_json", deny_manifests_after_init)
    monkeypatch.setattr(session_log, "atomic_json", deny_manifests_after_init)
    monkeypatch.setattr(session_log, "_DEFAULT_ATOMIC_JSON", deny_manifests_after_init)
    code, clients, outcome = exercise(envelope, [{}])
    # Primary research prompt succeeded without crashing mid-turn on live manifest lock;
    # finalization honestly reports the failed close while still saving complete aggregate usage.json!
    assert code == 1 and outcome["status"] == "failed"
    assert outcome["primary_outcome"]["status"] == "completed"
    assert any("close event log" in e for e in outcome["finalization_errors"])
    root = Path(envelope.root)
    usage = read_json(root / "usage.json")
    assert usage["complete"] is True and usage["totalNanoAiu"] == 10 * credits.NANO
    assert usage["sessions"][0]["event_log"]["closed"] is False




def test_coach_pushback_continues_same_researcher_and_uses_one_pool(project, ledger):
    envelope = arm(project, ledger, coach=True)
    result, clients, outcome = exercise(envelope, [{}, {"decision": "continue"}, {"decision": "accept"}])
    assert result == 0 and len(clients) == 3
    assert len(clients[0].session.prompts) == 2
    assert clients[0].session.updates == [260.0]
    assert clients[0].session.options["execution"]["limits"] == {"max_ai_credits": 270.0}
    assert clients[1].session.options["execution"]["limits"] == {"max_ai_credits": 230.0}
    assert clients[2].session.options["execution"]["limits"] == {"max_ai_credits": 210.0}
    assert all(client.stopped for client in clients)
    assert [item["decision"] for item in outcome["reviews"]] == ["continue", "accept"]
    usage = read_json(Path(envelope.root) / "usage.json")
    assert usage["totalNanoAiu"] == 40 * credits.NANO
    assert len({session["session_id"] for session in usage["sessions"]}) == 3
    assert clients[1].session.options["system_message"]["mode"] == "replace"
    assert clients[1].session.options["system_message"]["content"] == guidance.COACH
    assert clients[2].session.options["system_message"]["content"] == guidance.COACH
    follow_up = clients[0].session.prompts[1]
    assert "Does the result hold on the required second family?" in follow_up
    assert "use its result to choose the next investigation" in follow_up
    assert "Keep going while consequential feasible work remains toward the original goal." in follow_up
    assert "Keep the original goal and operational boundaries unchanged." in follow_up
    assert guidance.CLOSING_CHALLENGE not in follow_up
    assert {tool.name for tool in clients[1].session.options["tools"]["definitions"]} == {
        "labgoblin_read_evidence", "labgoblin_list_evidence", "labgoblin_review_decision"}


@pytest.mark.parametrize("allowance", [300 * credits.NANO, None])
def test_initial_acceptance_gets_one_neutral_challenge_and_final_review(project, ledger, allowance):
    root, config, record = project
    if allowance is None:
        config = replace(config, max_ai_credits="unlimited")
    envelope = arm((root, config, record), ledger, coach=True, allowance=allowance)
    result, clients, outcome = exercise(envelope, [{}, {"decision": "accept"}, {"decision": "accept"}])
    assert result == 0 and outcome["status"] == "completed"
    assert len(clients) == 3
    researcher = clients[0].session
    assert len(researcher.prompts) == 2
    assert researcher.updates == ([] if allowance is None else [260.0])
    follow_up = researcher.prompts[1]
    assert follow_up == "Original goal:\nAnswer the original question\n\n" + guidance.CLOSING_CHALLENGE
    assert "A meaningful stopping assessment" not in follow_up
    assert '"decision": "accept"' not in follow_up
    assert clients[1].session.prompts[0].startswith("Initial stopping review (provisional).")
    assert clients[2].session.prompts[0].startswith("Stopping review after researcher follow-up 1.")
    assert [item["decision"] for item in outcome["reviews"]] == ["accept", "accept"]
    usage = read_json(Path(envelope.root) / "usage.json")
    assert usage["totalNanoAiu"] == 40 * credits.NANO
    assert [s["prompts"] for s in usage["sessions"]] == [2, 1, 1]
    assert all(client.stopped for client in clients)


def test_final_review_receives_updated_answer_and_can_refuse_stopping(project, ledger, monkeypatch):
    envelope = arm(project, ledger, coach=True)
    send = FakeSession.send

    async def investigate(self, prompt):
        if self.prompts and self.options["system_message"]["mode"] == "append":
            self.script["answer"] = "The additional control failed; the original question remains unresolved."
            (Path(envelope.project) / "research-notes.md").write_text(self.script["answer"], encoding="utf-8")
        await send(self, prompt)

    monkeypatch.setattr(FakeSession, "send", investigate)
    result, clients, outcome = exercise(envelope, [
        {}, {"decision": "accept"}, {"decision": "continue"}, {"decision": "accept"}])
    assert result == 0 and outcome["status"] == "completed"
    assert len(clients) == 4 and len(clients[0].session.prompts) == 3
    assert "additional control failed" in clients[2].session.prompts[0]
    assert "additional control failed" in (Path(envelope.root) / "sessions" / "researcher" / "answer-2.txt").read_text()
    assert [item["decision"] for item in outcome["reviews"]] == ["accept", "continue", "accept"]
    assert sum(guidance.CLOSING_CHALLENGE in prompt for prompt in clients[0].session.prompts) == 1


@pytest.mark.parametrize("final", [{}, {"startup_error": True}])
def test_provisional_acceptance_cannot_mask_a_failed_final_review(project, ledger, final):
    envelope = arm(project, ledger, coach=True)
    result, clients, outcome = exercise(envelope, [{}, {"decision": "accept"}, final])
    assert result == 1 and outcome["status"] == "review_unavailable"
    assert [item["decision"] for item in outcome["reviews"]] == ["accept"]
    assert len(clients[0].session.prompts) == 2
    assert all(client.stopped for client in clients)


def test_provisional_acceptance_does_not_buy_an_unfunded_challenge(project, ledger):
    envelope = arm(project, ledger, coach=True)
    result, clients, outcome = exercise(envelope, [{}, {"decision": "accept", "cost": 240}])
    assert result == 1 and outcome["status"] == "budget_exhausted"
    assert "cannot fund continuation" in outcome["reason"]
    assert len(clients) == 2 and len(clients[0].session.prompts) == 1
    assert clients[0].session.updates == []
    assert [item["decision"] for item in outcome["reviews"]] == ["accept"]
    assert read_json(Path(envelope.root) / "usage.json")["totalNanoAiu"] == 250 * credits.NANO


@pytest.mark.parametrize("boundary", ["cancelled", "timed_out"])
def test_provisional_acceptance_respects_cancellation_and_deadline(project, ledger, monkeypatch, boundary):
    envelope = arm(project, ledger, coach=True)
    close = provider.Session.close

    async def finish_at_boundary(self):
        await close(self)
        if self.role == "coach-0":
            if boundary == "cancelled":
                (Path(envelope.root) / "cancel").write_text("Operator stop", encoding="utf-8")
            else:
                await asyncio.sleep(max(0, self.deadline - provider.GRACE_SECONDS - time.monotonic()) + 0.02)

    monkeypatch.setattr(provider.Session, "close", finish_at_boundary)
    result, clients, outcome = exercise(envelope, [{}, {"decision": "accept"}], seconds=32)
    assert result == (130 if boundary == "cancelled" else 124)
    assert outcome["status"] == boundary
    assert len(clients) == 2 and len(clients[0].session.prompts) == 1
    assert [item["decision"] for item in outcome["reviews"]] == ["accept"]
    assert read_json(Path(envelope.root) / "usage.json")["complete"]


def test_quota_during_challenge_does_not_start_another_review(project, ledger, monkeypatch):
    envelope = arm(project, ledger, coach=True)
    send = FakeSession.send

    async def exhaust_on_follow_up(self, prompt):
        if self.prompts:
            self.script["quota"] = True
        await send(self, prompt)

    monkeypatch.setattr(FakeSession, "send", exhaust_on_follow_up)
    result, clients, outcome = exercise(envelope, [{}, {"decision": "accept"}])
    assert result == 1 and outcome["status"] == "budget_exhausted"
    assert len(clients) == 2 and len(clients[0].session.prompts) == 2
    assert [item["decision"] for item in outcome["reviews"]] == ["accept"]
    assert read_json(Path(envelope.root) / "usage.json")["totalNanoAiu"] == 30 * credits.NANO


@pytest.mark.parametrize("decision", ["continue", "needs_operator"])
def test_bounded_disagreement_does_not_create_infinite_continuation(project, ledger, decision):
    envelope = arm(project, ledger, coach=True)
    scripts = [{}, {"decision": decision}] + [{"decision": "continue"}] * 10
    result, clients, outcome = exercise(envelope, scripts)
    assert result == 1
    assert outcome["status"] == ("checkpointed" if decision == "continue" else "needs_operator")
    assert len(clients) == (12 if decision == "continue" else 2)
    assert len(clients[0].session.prompts) == (11 if decision == "continue" else 1)
    if decision == "continue":
        assert outcome["reviews"][-1]["stalled_reviews"] == 10
        assert outcome["checkpoint_reason"] == "stalled_reviews"
        assert "scientifically exhausted" in outcome["reason"]
    else:
        assert "May I access" in outcome["reason"]
        assert outcome["checkpoint_reason"] is None


def test_failed_coach_is_not_silent_acceptance(project, ledger):
    envelope = arm(project, ledger, coach=True)
    result, clients, outcome = exercise(envelope, [{}, {}])
    assert result == 1 and outcome["status"] == "review_unavailable"
    assert "without recording" in outcome["reason"]
    assert len(clients[0].session.prompts) == 1
    assert read_json(Path(envelope.root) / "usage.json")["totalNanoAiu"] == 20 * credits.NANO


def test_actual_soft_cap_overshoot_prevents_another_review(project, ledger):
    envelope = arm(project, ledger, coach=True)
    result, clients, outcome = exercise(envelope, [{"cost": 290}])
    assert result == 1 and outcome["status"] == "budget_exhausted"
    assert len(clients) == 1
    assert read_json(Path(envelope.root) / "usage.json")["totalNanoAiu"] == 290 * credits.NANO


def test_ordinary_error_has_precedence_over_later_limit_error(project, ledger):
    envelope = arm(project, ledger)
    result, clients, outcome = exercise(envelope, [{"error": True}])
    assert outcome["status"] == "failed"
    assert outcome["reason"] == "ordinary failure"
    assert len(clients) == 1


def test_quota_stop_never_buys_a_shrinking_retry(project, ledger):
    envelope = arm(project, ledger, coach=True)
    result, clients, outcome = exercise(envelope, [{"quota": True}])
    assert outcome["status"] == "budget_exhausted"
    assert len(clients) == 1
    assert len(clients[0].session.prompts) == 1
    assert (Path(envelope.root) / "sessions" / "researcher" / "answer-1.txt").exists()


@pytest.mark.parametrize("checkins", [False, True])
def test_quota_without_idle_stops_before_deadline_and_retains_usage(project, ledger, monkeypatch, checkins):
    envelope = arm(project, ledger, checkins=checkins)
    send = FakeSession.send

    async def exhaust_without_idle(session, prompt):
        await send(session, prompt)
        session.event("session.info", info_type="session_limits",
                      message="Session limit reached. Increase or unset the session limit to continue.")

    monkeypatch.setattr(FakeSession, "send", exhaust_without_idle)
    result, clients, outcome = exercise(envelope, [{"wait": True}], seconds=provider.GRACE_SECONDS + 1)
    assert result == 1 and outcome["status"] == "budget_exhausted", outcome
    assert len(clients) == 1 and len(clients[0].session.prompts) == 1
    assert clients[0].session.aborted and clients[0].stopped
    assert not clients[0].session.updates and not outcome["finalization_errors"]
    usage = read_json(Path(envelope.root) / "usage.json")
    assert usage["complete"] and usage["totalNanoAiu"] == 10 * credits.NANO


@pytest.mark.parametrize("pre", [False, True])
def test_cancellation_aborts_and_collects_settled_usage(project, ledger, pre):
    envelope = arm(project, ledger)
    path = Path(envelope.root) / "cancel"
    if pre:
        path.write_text("operator stop\n", encoding="utf-8")
    result, clients, outcome = exercise(envelope, [{"wait": True, "cancel": str(path)}])
    assert result == 130
    assert outcome["status"] == "cancelled"
    assert clients[0].session.aborted is not pre
    usage = read_json(Path(envelope.root) / "usage.json")
    assert usage["complete"] is True
    assert usage["totalNanoAiu"] == (0 if pre else 10 * credits.NANO)


def test_startup_failure_records_no_prompt_and_zero_spend(project, ledger):
    envelope = arm(project, ledger)
    result, clients, outcome = exercise(envelope, [{"startup_error": True}])
    assert result == 1 and "Runtime unavailable" in outcome["reason"]
    assert clients[0].session is None and clients[0].stopped
    assert read_json(Path(envelope.root) / "usage.json")["totalNanoAiu"] == 0


def test_coach_cannot_read_state_or_escape_workspace(project):
    root, config, record = project
    tools = {tool.name: tool for tool in provider.coach_tools(root, {})}
    assert all(tool.skip_permission and tool.defer == "never" for tool in tools.values())
    for path in ("..", ".labgoblin\\project.json"):
        response = asyncio.run(tools["labgoblin_read_evidence"].handler(
            SimpleNamespace(tool_name="labgoblin_read_evidence", arguments={"path": path})))
        assert response.result_type == "failure"


@pytest.mark.parametrize("name", ["task", "functions.run_subagent", "run-dynamic-workflow", "fleet", "delegate", "manage_schedule"])
def test_nested_model_calls_are_denied(name):
    assert provider.research_guard({"toolName": name}, {})["permissionDecision"] == "deny"


def test_research_guard_does_not_override_normal_permission_policy():
    assert provider.research_guard({"toolName": "powershell"}, {}) == {}


@pytest.mark.parametrize("path", [".ENV", "nested/.env.production", ".SSH/identity", ".AWS/credentials", ".Copilot/auth.json"])
def test_coach_rejects_common_credential_names_independently_of_case(project, path):
    root, _, _ = project
    target = root / path
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_text("synthetic private fixture", encoding="utf-8")
    tool = next(tool for tool in provider.coach_tools(root, {}) if tool.name == "labgoblin_read_evidence")
    response = asyncio.run(tool.handler(SimpleNamespace(tool_name=tool.name, arguments={"path": path})))
    assert response.result_type == "failure"
    assert "not coach evidence" in response.error


def test_coach_tools_advertise_and_enforce_exact_page_bounds(project):
    root, _, _ = project
    (root / "inputs").mkdir()
    (root / "inputs" / "evidence.txt").write_text("x" * 20000, encoding="utf-8")
    tools = {tool.name: tool for tool in provider.coach_tools(root, {})}
    for name, maximum, path in (("labgoblin_read_evidence", 16384, "inputs/evidence.txt"),
                                ("labgoblin_list_evidence", 256, "inputs")):
        tool = tools[name]
        assert tool.parameters["properties"]["limit"]["maximum"] == maximum
        response = asyncio.run(tool.handler(SimpleNamespace(tool_name=name, arguments={"path": path})))
        assert response.result_type == "success"
        accepted = asyncio.run(tool.handler(SimpleNamespace(
            tool_name=name, arguments={"path": path, "limit": maximum})))
        assert accepted.result_type == "success"
        rejected = asyncio.run(tool.handler(SimpleNamespace(
            tool_name=name, arguments={"path": path, "limit": maximum + 1})))
        assert rejected.result_type == "failure"
        if name == "labgoblin_read_evidence":
            assert len(json.loads(accepted.text_result_for_llm)["text"]) == maximum
            assert json.loads(accepted.text_result_for_llm)["next_offset"] == maximum


def test_transient_capi_connection_reset_retries_in_session_and_preserves_prompt_count(project, ledger, monkeypatch):
    from labgoblin.runtime import usage_record
    monkeypatch.setattr(provider, "MODEL_RETRY_DELAYS", (0.05, 0.05))
    monkeypatch.setattr(provider, "MODEL_ERROR_IDLE_SECONDS", 0.5)
    envelope = arm(project, ledger, coach=True)
    orig_send = FakeSession.send
    calls = {"researcher": 0}
    capi_reset_msg = (
        "Execution failed: Failed to get response from the AI model; retried 5 times (total retry wait time: 23.00 seconds) "
        "Last error: Failed native model HTTP request: error sending request for url "
        "(https://api.enterprise.githubcopilot.com/chat/completions): client error (SendRequest): "
        "connection error: An existing connection was forcibly closed by the remote host. (os error 10054)"
    )

    async def flaky_send(self, prompt):
        if self.options["session_id"] == str(__import__("uuid").UUID(envelope.id)):
            calls["researcher"] += 1
            if calls["researcher"] == 1:
                self.prompts.append(prompt)
                self.used += 10 * credits.NANO
                self.event("assistant.turn_start")
                self.event("session.error", message=capi_reset_msg, error_type="network")
                self.event("session.idle")
                return
        await orig_send(self, prompt)

    monkeypatch.setattr(FakeSession, "send", flaky_send)
    result, clients, outcome = exercise(envelope, [{}, {"decision": "accept"}, {"decision": "accept"}])
    assert result == 0 and outcome["status"] == "completed", outcome
    assert calls["researcher"] == 3
    retry_rec = read_json(Path(envelope.root) / "sessions" / "researcher" / "transient-retry-1-1.json")
    assert "os error 10054" in retry_rec["error"] and retry_rec["prompt"] == 1 and retry_rec["attempt"] == 1
    validated = usage_record(envelope, complete=True)
    researcher_usage = next(s for s in validated["sessions"] if s["role"] == "researcher")
    assert researcher_usage["prompts"] == 2
    assert validated["totalNanoAiu"] == 50 * credits.NANO


def test_exhausted_transient_capi_retries_still_fail_closed(project, ledger, monkeypatch):
    monkeypatch.setattr(provider, "MODEL_RETRY_DELAYS", (0.02, 0.02))
    monkeypatch.setattr(provider, "MODEL_ERROR_IDLE_SECONDS", 0.3)
    envelope = arm(project, ledger)
    capi_reset_msg = (
        "Execution failed: Failed to get response from the AI model; Last error: "
        "Failed native model HTTP request: connection error: os error 10054"
    )

    async def always_reset(self, prompt):
        self.prompts.append(prompt)
        self.used += 5 * credits.NANO
        self.event("session.error", message=capi_reset_msg, error_type="network")
        self.event("session.idle")

    monkeypatch.setattr(FakeSession, "send", always_reset)
    result, clients, outcome = exercise(envelope, [{}])
    assert result == 1 and outcome["status"] == "failed"
    assert "os error 10054" in outcome["reason"]
    assert len(clients[0].session.prompts) == 3
    assert (Path(envelope.root) / "sessions" / "researcher" / "transient-retry-1-2.json").exists()
    assert read_json(Path(envelope.root) / "usage.json")["complete"] is True


def test_coach_models_list_transient_auth_refusal_retries_with_fresh_client(project, ledger, monkeypatch):
    from labgoblin.runtime import usage_record
    monkeypatch.setattr(provider, "STARTUP_RETRY_DELAYS", (0.03, 0.03, 0.03))
    root, config, record = project
    envelope = arm((root, replace(config, model="model-free"), record), ledger, coach=True)
    auth_err = (
        "Copilot transport: JSON-RPC Error -32603: Request models.list failed with message: "
        "Not authenticated. Please authenticate first."
    )
    result, clients, outcome = exercise(envelope, [
        {},
        {"decision": "continue"},
        {"auth_error": auth_err},
        {"create_auth_error": auth_err},
        {"decision": "accept", "progress": "meaningful", "progress_reason": "Completed v10.6 checks"},
    ])
    assert result == 0 and outcome["status"] == "completed", outcome
    assert len(clients) == 5
    assert clients[2].stopped and clients[3].stopped
    retry_1 = read_json(Path(envelope.root) / "sessions" / "coach-1" / "startup-retry-1.json")
    retry_2 = read_json(Path(envelope.root) / "sessions" / "coach-1" / "startup-retry-2.json")
    assert "Not authenticated" in retry_1["error"] and retry_1["attempt"] == 1
    assert "Not authenticated" in retry_2["error"] and retry_2["attempt"] == 2
    validated = usage_record(envelope, complete=True)
    assert validated["complete"] is True


def test_persistent_auth_refusal_exhausts_startup_retries_and_settles_zero_usage(project, ledger, monkeypatch):
    monkeypatch.setattr(provider, "STARTUP_RETRY_DELAYS", (0.02, 0.02))
    root, config, record = project
    envelope = arm((root, replace(config, model="model-free"), record), ledger, coach=True)
    auth_err = (
        "Copilot transport: JSON-RPC Error -32603: Request models.list failed with message: "
        "Not authenticated. Please authenticate first."
    )
    result, clients, outcome = exercise(envelope, [
        {},
        {"auth_error": auth_err},
        {"auth_error": auth_err},
        {"auth_error": auth_err},
    ])
    assert result == 1 and outcome["status"] == "review_unavailable", outcome
    assert "Not authenticated. Please authenticate first." in outcome["reason"]
    assert len(clients) == 4 and all(c.stopped for c in clients)
    assert (Path(envelope.root) / "sessions" / "coach-0" / "startup-retry-2.json").exists()
    coach_usage = read_json(Path(envelope.root) / "sessions" / "coach-0" / "usage.json")
    assert coach_usage["complete"] is True and coach_usage["usage"]["totalNanoAiu"] == 0
    assert read_json(Path(envelope.root) / "usage.json")["complete"] is True


def test_mid_session_transient_auth_error_and_send_rpc_error_recover_in_place(project, ledger, monkeypatch):
    from labgoblin.runtime import usage_record
    monkeypatch.setattr(provider, "STARTUP_RETRY_DELAYS", (0.03, 0.03))
    monkeypatch.setattr(provider, "MODEL_RETRY_DELAYS", (0.03, 0.03))
    monkeypatch.setattr(provider, "MODEL_ERROR_IDLE_SECONDS", 0.5)
    envelope = arm(project, ledger)
    orig_send = FakeSession.send
    calls = {"count": 0}
    auth_rpc = "Copilot transport: JSON-RPC Error -32603: Not authenticated. Please authenticate first."

    async def flaky_auth_send(self, prompt):
        calls["count"] += 1
        if calls["count"] == 1:
            raise RuntimeError(auth_rpc)
        if calls["count"] == 2:
            self.prompts.append(prompt)
            self.used += 10 * credits.NANO
            self.event("assistant.turn_start")
            self.event("session.error", message="Not authenticated. Please authenticate first.", error_type="auth")
            self.event("session.idle")
            return
        await orig_send(self, prompt)

    monkeypatch.setattr(FakeSession, "send", flaky_auth_send)
    result, clients, outcome = exercise(envelope, [{}])
    assert result == 0 and outcome["status"] == "completed", outcome
    assert calls["count"] == 3
    assert "Not authenticated" in read_json(
        Path(envelope.root) / "sessions" / "researcher" / "send-retry-1-1.json")["error"]
    assert "Not authenticated" in read_json(
        Path(envelope.root) / "sessions" / "researcher" / "transient-retry-1-1.json")["error"]
    validated = usage_record(envelope, complete=True)
    assert validated["sessions"][0]["prompts"] == 1


def test_cancel_during_startup_auth_backoff_stops_without_spawning_retry_client(project, ledger, monkeypatch):
    monkeypatch.setattr(provider, "STARTUP_RETRY_DELAYS", (5.0, 5.0))
    root, config, record = project
    envelope = arm((root, replace(config, model="model-free"), record), ledger)
    auth_err = "Copilot transport: JSON-RPC Error -32603: Request models.list failed with message: Not authenticated."

    async def cancel_soon():
        await asyncio.sleep(0.1)
        (Path(envelope.root) / "cancel").write_bytes(b"1")

    clients = []

    def factory(env, *, coach=False):
        client = FakeClient({"auth_error": auth_err})
        clients.append(client)
        return client

    async def run_with_cancel():
        canceller = asyncio.create_task(cancel_soon())
        try:
            return await provider.drive(envelope, time.monotonic() + 60, client_factory=factory)
        finally:
            await canceller

    t0 = time.monotonic()
    code = asyncio.run(run_with_cancel())
    elapsed = time.monotonic() - t0
    outcome = read_json(Path(envelope.root) / "result.json")
    assert code == 130 and outcome["status"] == "cancelled"
    assert elapsed < 2.5
    assert len(clients) == 1 and clients[0].stopped


def test_assistant_idle_with_background_tasks_retries_transient_etimedout_and_resets_consecutive_budget(
    project, ledger, monkeypatch
):
    from labgoblin.runtime import usage_record

    monkeypatch.setattr(provider, "MODEL_RETRY_DELAYS", (0.03,))
    monkeypatch.setattr(provider, "MODEL_ERROR_IDLE_SECONDS", 0.5)
    envelope = arm(project, ledger)
    orig_send = FakeSession.send
    calls = {"count": 0}
    etimedout_msg = (
        "Execution failed: Failed to get response from the AI model; retried 5 times "
        "(total retry wait time: 23.00 seconds) Last error: error sending request for url "
        "(https://api.enterprise.githubcopilot.com/chat/completions): client error (Connect): "
        "tcp connect error: deadline has elapsed [ETIMEDOUT]"
    )

    async def send_with_bg_tasks(self, prompt):
        calls["count"] += 1
        if calls["count"] == 1:
            self.prompts.append(prompt)
            self.used += 10 * credits.NANO
            self.event("assistant.turn_start")
            self.event("session.error", message=etimedout_msg, error_type="network")
            self.event("assistant.idle")
            self.event("session.background_tasks_changed")
            return
        if calls["count"] == 2:
            # Healthy progress before a later transient ETIMEDOUT must reset the 1-attempt consecutive budget!
            self.prompts.append(prompt)
            self.used += 10 * credits.NANO
            self.event("assistant.turn_start")
            self.event("tool.execution_start", toolName="powershell", toolCallId="bg-1")
            self.event("tool.execution_complete", toolCallId="bg-1", success=True)
            self.event("session.error", message=etimedout_msg, error_type="network")
            self.event("assistant.idle")
            return
        await orig_send(self, prompt)

    monkeypatch.setattr(FakeSession, "send", send_with_bg_tasks)
    code, clients, outcome = exercise(envelope, [{}])
    assert code == 0 and outcome["status"] == "completed", outcome
    assert calls["count"] == 3
    r_1 = read_json(Path(envelope.root) / "sessions" / "researcher" / "transient-retry-1-1.json")
    r_2 = read_json(Path(envelope.root) / "sessions" / "researcher" / "transient-retry-1-2.json")
    assert r_1["attempt"] == 1 and r_1["total_retry"] == 1
    assert r_2["attempt"] == 1 and r_2["total_retry"] == 2
    validated = usage_record(envelope, complete=True)
    assert validated["complete"] is True and validated["sessions"][0]["prompts"] == 1


def test_terminal_shutdown_recovers_usage_despite_trailing_background_tasks_changed(project, ledger, monkeypatch):
    from datetime import datetime

    envelope = arm(project, ledger)
    start = FakeClient.create_session
    bounded = provider.Session.bounded
    metrics = provider.Session.metrics

    async def create(self, **options):
        session = await start(self, **options)
        session.event("session.start", sessionId=options["session_id"], startTime="2026-12-16T20:46:17.483Z")
        return session

    async def send(self, prompt):
        self.prompts.append(prompt)
        self.used = 10 * credits.NANO
        self.event("assistant.turn_start")

    async def captured_metrics(self):
        await metrics(self)
        if self.sent:
            self.session.event("session.error", message="Non-retryable model error", error_type="fatal")

    async def no_idle(self):
        self.aborted = True

    async def disconnect(self):
        self.event(
            "session.shutdown",
            shutdownType="routine",
            sessionStartTime=round(datetime.fromisoformat("2026-12-16T20:46:17.483Z").timestamp() * 1000),
            currentModel="auto",
            totalNanoAiu=14 * credits.NANO,
        )
        self.event("session.background_tasks_changed")
        self.event("session.background_tasks_changed")

    async def short_wait(self, awaitable, seconds=10):
        return await bounded(self, awaitable, 0.001 if self.aborting and seconds == 10 else seconds)

    monkeypatch.setattr(FakeClient, "create_session", create)
    monkeypatch.setattr(FakeSession, "send", send)
    monkeypatch.setattr(FakeSession, "abort", no_idle)
    monkeypatch.setattr(FakeSession, "disconnect", disconnect)
    monkeypatch.setattr(provider.Session, "bounded", short_wait)
    monkeypatch.setattr(provider.Session, "metrics", captured_metrics)

    code, clients, result = exercise(envelope, [{}])
    assert code == 1 and result["status"] == "failed"
    usage = read_json(Path(envelope.root) / "usage.json")
    assert usage["complete"] is True and usage["totalNanoAiu"] == 14 * credits.NANO


