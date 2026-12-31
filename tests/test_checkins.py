import asyncio
from dataclasses import replace
import json
from pathlib import Path
import time
import threading
from types import SimpleNamespace

import pytest

from labgoblin import checkins, consultation, credits, guidance, provider, review_headings, runtime
from labgoblin.config import Config
from labgoblin.inspection_evidence import Evidence
from labgoblin.protocol import UncertainExecution
from labgoblin.storage import atomic_json, read_json
from tests.conftest import arm
from tests.test_simple_provider import Event, FakeClient, FakeSession, exercise
from tests.test_simple_runtime import fixture_provider


@pytest.fixture
def due(monkeypatch):
    original = checkins.Checkins.__init__
    def initialize(self, *args):
        original(self, *args)
        self.next_review = 0
    monkeypatch.setattr(checkins.Checkins, "__init__", initialize)


def test_frozen_configs_and_prompts_do_not_acquire_checkins(project, ledger, due):
    assert Config.parse({"version": 5}, frozen=True).goal_review_interval_seconds == 0
    assert Config.parse({"version": 5}).goal_review_interval_seconds == 10800
    for bad in (-1, True, 0.1, "10800"):
        with pytest.raises(ValueError):
            Config(goal_review_interval_seconds=bad)
    with pytest.raises(ValueError, match="capability"):
        checkins.enabled({"research_checkins_version": True})
    envelope = arm(project, ledger, coach=True)
    code, clients, _ = exercise(envelope, [
        {"pre_tools": ["read_file"]}, {"decision": "accept"}, {"decision": "accept"}])
    assert code == 0 and len(clients) == 3
    assert all(value == {} for value in clients[0].session.hook_results)
    assert not (Path(envelope.root) / "checkins").exists()


@pytest.mark.parametrize("unlimited", [False, True])
def test_mid_turn_review_coalesces_parallel_hooks_and_preserves_stopping(
        project, ledger, due, unlimited):
    root, config, record = project
    config = replace(config, max_ai_credits="unlimited" if unlimited else 300,
                     coach_model="model-free")
    envelope = arm((root, config, record), ledger, coach=True, checkins=True,
                   allowance=None if unlimited else 300 * credits.NANO)
    code, clients, outcome = exercise(envelope, [
        {"pre_tools": ["read_file", "powershell"], "parallel_hooks": True},
        {"answer": "The goal gap remains; retaining the current direction is reasonable.",
         "trajectory_reads": [{}, {"path": "outside"}]},
        {"decision": "accept"}, {"decision": "accept", "progress": "meaningful"}])
    assert code == 0, outcome
    researcher, reviewer = clients[0].session, clients[1].session
    assert len(clients) == 4 and len(researcher.prompts) == 2
    assert len(outcome["reviews"]) == 2
    feedback = [value["additionalContext"] for value in researcher.hook_results if value]
    assert len(feedback) == 1 and "staying the course" in feedback[0].lower()
    assert "goal gap" in feedback[0]
    assert "available_tools" not in researcher.options["tools"]
    assert not researcher.options["tools"].get("definitions")
    assert guidance.CONSULT_CALLER not in researcher.options["system_message"]["content"]
    assert reviewer.options["system_message"]["content"] == guidance.GOAL_REVIEW
    assert reviewer.options["model"] == "model-free"
    assert {tool.name for tool in reviewer.options["tools"]["definitions"]} == {
        "labgoblin_read_evidence", "labgoblin_list_evidence", "labgoblin_read_trajectory",
        "labgoblin_review_headings"}
    assert reviewer.tool_results[0].result_type == "success"
    assert "assistant.turn_start" in reviewer.tool_results[0].text_result_for_llm
    assert reviewer.tool_results[1].result_type == "failure"
    if unlimited:
        assert researcher.updates == [] and reviewer.options["execution"]["limits"] is None
    else:
        assert researcher.updates[:2] == [40, 260]
        assert reviewer.options["execution"]["limits"] == {"max_ai_credits": 230.0}
    directory = Path(envelope.root)
    request = read_json(directory / "sessions" / "goal-review-0" / "request.json")
    assert request["tool_call_id"] is None and len(request["hook_id"]) == 32
    assert read_json(directory / "checkins" / request["hook_id"] / "response.json")["status"] == "success"
    if not unlimited:
        transfer = read_json(directory / "sessions" / "researcher" / "allowance-1-0.json")
        assert transfer["tool_call_id"] is None and transfer["hook_id"] == request["hook_id"]
    usage = runtime.usage_record(envelope, complete=True)
    assert [row["role"] for row in usage["sessions"]] == [
        "researcher", "goal-review-0", "coach-0", "coach-1"]
    assert all(client.stopped for client in clients)
    hook_path = directory / "checkins" / request["hook_id"] / "request.json"
    hook = read_json(hook_path)
    for changed in ({"prompt": 0}, {"prompt": 3}, {"interval_seconds": 1}, {"trigger": "invented"}):
        atomic_json(hook_path, {**hook, **changed})
        with pytest.raises(ValueError):
            runtime.usage_record(envelope, complete=True)
    atomic_json(hook_path, hook)
    assert runtime.usage_record(envelope, complete=True) == usage
    request["hook_id"] = "0" * 32
    atomic_json(directory / "sessions" / "goal-review-0" / "request.json", request)
    with pytest.raises((ValueError, OSError)):
        runtime.usage_record(envelope, complete=True)


@pytest.mark.parametrize("script, expected", [
    ({"update_error_at": 1}, "failed"),
    ({"update_error_at": 2}, "failed"),
    ({}, "failed"),
    ({}, "budget_exhausted"),
])
def test_unsafe_review_never_releases_the_hook(project, ledger, due, script, expected):
    envelope = arm(project, ledger, coach=True, checkins=True)
    adviser = ({"missing_usage": True} if not script and expected == "failed"
               else {"cost": 250} if expected == "budget_exhausted" else {})
    code, clients, outcome = exercise(envelope, [{"pre_tools": ["read_file"], **script}, adviser])
    assert code == 1 and outcome["status"] == expected, outcome
    assert not clients[0].session.hook_results
    assert clients[0].session.aborted and all(client.stopped for client in clients)
    assert not (Path(envelope.root) / "checkins" / "deadline-notice.json").exists()
    if adviser.get("missing_usage"):
        assert not (Path(envelope.root) / "usage.json").exists()


@pytest.mark.parametrize("event", ["session.info", "session.error", "tool.execution_complete"])
@pytest.mark.parametrize("idle", [False, True])
def test_exhausted_caller_checkin_stops_without_another_review(
        project, ledger, due, monkeypatch, event, idle):
    envelope = arm(project, ledger, coach=True, checkins=True)
    hooks = FakeSession.hooks_and_finish

    async def exhaust_before_hook(session):
        if event == "session.info":
            session.event(event, info_type="session_limits",
                          message="Session limit reached. Increase or unset the session limit to continue.")
        elif event == "session.error":
            session.event(event, message="Session credit quota exhausted", error_type="session_limits_exhausted")
        else:
            session.event(event, error={"code": "session_limits_exhausted"})
        if idle:
            session.event("session.idle")
        await hooks(session)

    monkeypatch.setattr(FakeSession, "hooks_and_finish", exhaust_before_hook)
    code, clients, outcome = exercise(envelope, [{"pre_tools": ["read_file"]}])
    assert code == 1 and outcome["status"] == "budget_exhausted", outcome
    assert outcome["primary_outcome"]["status"] == "budget_exhausted"
    assert len(clients) == 1 and len(clients[0].session.prompts) == 1
    assert not clients[0].session.hook_results and not clients[0].session.updates
    assert not (Path(envelope.root) / "checkins").exists()
    assert clients[0].stopped and not outcome["finalization_errors"]
    assert runtime.usage_record(envelope, complete=True)["totalNanoAiu"] == 10 * credits.NANO


@pytest.mark.parametrize("invalid", ["request_identity", "context_identity", "ordinary_failure",
                                   "inactive_without_limit"])
def test_limit_checkin_does_not_hide_unrelated_caller_failures(project, ledger, invalid):
    envelope = arm(project, ledger, coach=True, checkins=True)

    async def scenario():
        caller = provider.Session(envelope, "researcher", "exact", envelope.allowance_nano,
                                  FakeClient({}), time.monotonic() + 120)
        pool = provider.Consultations(envelope, {}, [caller], caller.deadline, None, lambda: None)
        timer = caller.checkins = checkins.Checkins(caller, pool, caller.deadline)
        caller.waiting = True
        caller.limit_reached = True
        request, context = {"sessionId": caller.id, "toolName": "read_file"}, {"session_id": caller.id}
        if invalid == "request_identity":
            request["sessionId"] = "another-session"
        elif invalid == "context_identity":
            context["session_id"] = "another-session"
        elif invalid == "ordinary_failure":
            caller.failure = "Retained ordinary provider failure"
        else:
            caller.limit_reached = False
            caller.idle.set()
        try:
            with pytest.raises(asyncio.CancelledError):
                await timer.before_tool(request, context)
            assert caller.failure and not caller.failure_is_limit
            if invalid == "ordinary_failure":
                assert caller.failure == "Retained ordinary provider failure"
            assert pool.active is None and not timer.directory.exists()
        finally:
            caller.events.close()

    asyncio.run(scenario())


def test_settled_review_failure_returns_explicit_feedback_without_stopping(project, ledger, due):
    envelope = arm(project, ledger, coach=True, checkins=True)
    code, clients, outcome = exercise(envelope, [
        {"pre_tools": ["read_file"]}, {"answer": ""},
        {"decision": "accept"}, {"decision": "accept"}])
    assert code == 0, outcome
    assert "nonempty" in clients[0].session.hook_results[0]["additionalContext"]
    assert runtime.usage_record(envelope, complete=True)["totalNanoAiu"] == 50 * credits.NANO


@pytest.fixture
def due_each_tool(monkeypatch):
    original = checkins.Checkins.before_tool

    async def elapsed(self, request, context):
        if self.caller.turns == 1:
            self.next_review = 0
        return await original(self, request, context)

    monkeypatch.setattr(checkins.Checkins, "before_tool", elapsed)


def test_timed_reviews_deliver_observed_brief_sizes_in_full(project, ledger, due_each_tool):
    envelope = arm(project, ledger, coach=True, checkins=True)
    sizes = [4002, 4044, 3763, 4143, 4196]
    briefs = ["x" * size for size in sizes]
    code, clients, outcome = exercise(envelope, [
        {"pre_tools": ["read_file"] * len(briefs)},
        *({"answer": brief} for brief in briefs),
        {"decision": "accept"}, {"decision": "accept"}])
    assert code == 0, outcome
    for i, brief in enumerate(briefs):
        assert brief in clients[0].session.hook_results[i]["additionalContext"]
        directory = Path(envelope.root) / "sessions" / f"goal-review-{i}"
        response = read_json(directory / "response.json")
        assert response["brief"] == brief
        assert brief in (Path(envelope.project) / response["artifact"]).read_text(encoding="utf-8")
        context = read_json(directory / "request.json")["review_context"]
        assert context["focus"] == ("strategic" if i == 3 else "progress")
        if i:
            assert context["previous_advice"]["brief"] == briefs[i - 1]


def test_failed_comparison_keeps_last_success_and_does_not_add_an_invocation(project, ledger, due_each_tool):
    envelope = arm(project, ledger, coach=True, checkins=True)
    conclusion = "The control invalidated the older lead"
    at_limit = conclusion.ljust(8190, ".") + "\u00e9"
    code, clients, outcome = exercise(envelope, [
        {"pre_tools": ["read_file"] * 6},
        {"answer": "First suggestion"}, {"answer": "Second suggestion"},
        {"answer": "Recheck the negative control"}, {"answer": at_limit + "!"},
        {"answer": at_limit}, {"answer": "Continue exploring"},
        {"decision": "accept"}, {"decision": "accept"}])
    assert code == 0, outcome
    sessions = Path(envelope.root) / "sessions"
    reviews = [read_json(sessions / f"goal-review-{i}" / "request.json") for i in range(6)]
    contexts = [r["review_context"] for r in reviews]
    assert [c["focus"] for c in contexts] == ["progress"] * 3 + ["strategic"] * 2 + ["progress"]
    assert contexts[0]["previous_advice"] is None
    assert contexts[3]["previous_advice"] == contexts[4]["previous_advice"]
    assert contexts[4]["previous_advice"]["hook_id"] == reviews[2]["hook_id"]
    assert contexts[5]["previous_advice"]["role"] == "goal-review-4"
    assert "Recheck the negative control" in clients[5].session.prompts[0]
    assert "Second suggestion" not in clients[5].session.prompts[0]
    assert "8192 bytes" in clients[0].session.hook_results[3]["additionalContext"]
    assert at_limit in clients[0].session.hook_results[4]["additionalContext"]
    assert contexts[5]["previous_advice"]["brief"] == at_limit
    assert conclusion in clients[6].session.prompts[0]
    assert len(clients) == 9 and len(outcome["reviews"]) == 2
    assert len(clients[0].session.prompts) == 2
    assert runtime.usage_record(envelope, complete=True)["totalNanoAiu"] == 100 * credits.NANO


def test_history_sampling_rotates_without_crossing_evidence_or_audit_bounds(tmp_path):
    body = b"Early result\n" + b"ordinary prose\n" * 40000 + b"Later counterexample"
    (tmp_path / "report.md").write_bytes(body)
    (tmp_path / "research-notes.md").mkdir()
    audit = consultation.EvidenceAudit(tmp_path / "audit")
    positions = set()
    for number in (1, 4, 8):
        before = audit.count
        missing, report = checkins.history_samples(tmp_path, number, "run-one", audit)
        assert "Unavailable" in missing["coverage"]
        assert "Partial" in report["coverage"]
        pages = report["pages"]
        assert len(pages) == audit.count - before == (3 if number == 1 else 4)
        assert pages[0]["text"].startswith("Early result")
        assert pages[-1]["text"].endswith("Later counterexample")
        positions.add(pages[1]["offset"])
        for i, page in enumerate(pages, before):
            record = read_json(audit.directory / f"evidence-{i}.json")
            assert record["source"] == "automatic_preview"
            assert record["arguments"]["offset"] == page["offset"]
            assert record["result"]["text"] == page["text"]
            assert page["text"].encode() == body[page["offset"]:page["offset"] + 1024]
    assert len(positions) == 3
    audit.count = consultation.MAX_READS - 1
    with pytest.raises(ValueError, match="retained reads"):
        checkins.history_samples(tmp_path, 9, "run-one", audit)


def test_history_sampling_discards_changed_pages_and_marks_gaps(tmp_path, monkeypatch):
    report = tmp_path / "report.md"
    report.write_text("obsolete " * 500)
    original = consultation.read_evidence

    def changing(project, args):
        page = original(project, args)
        if not args["offset"]:
            report.write_text("new version")
        return page

    monkeypatch.setattr(consultation, "read_evidence", changing)
    audit = consultation.EvidenceAudit(tmp_path / "audit")
    missing, changed = checkins.history_samples(tmp_path, 1, "run-one", audit)
    assert "Unavailable" in missing["coverage"] and "Changed" in changed["coverage"]
    assert "pages" not in changed and audit.count == 2


@pytest.mark.parametrize("size", [560_000, 3_280_046])
def test_progress_and_strategic_samples_cover_distinct_bytes_per_execution(size):
    def interiors(run):
        return [offset for n in range(1, 33)
                for offset in checkins._history_offsets(size, n, run, "report.md")[:-1]]

    offsets = interiors("first")
    assert offsets == interiors("first") and offsets != interiors("second")
    assert len(offsets) == 40
    starts = sorted([0, *offsets, size - 1024])
    assert all(end - start >= 1024 for start, end in zip(starts, starts[1:]))


def test_search_discovers_unsampled_lead_and_correction_with_exact_byte_pointers(tmp_path):
    name = "report.md"
    padding = ("plain \u03b1 text\r\n" * 8000).encode()
    body = (padding + b"## 2026-01-03: Drift result\r\nPromising improvement.\r\n" + padding +
            b"### Drift correction\r\nNegative control failed.\r\n" + padding)
    (tmp_path / name).write_bytes(body)
    audit = consultation.EvidenceAudit(tmp_path / "audit")
    samples = checkins.history_samples(tmp_path, 4, "one", audit)
    assert "Drift" not in json.dumps(samples)
    tool = review_headings.headings_tool(tmp_path, audit)
    result = tool.handler(SimpleNamespace(arguments={"path": name, "query": "dRiFT"}))
    page = json.loads(result.text_result_for_llm)
    assert page["next_offset"] is None
    assert [item["offset"] for item in page["headings"]] == [body.index(b"## "), body.index(b"### ")]
    for item, claim in zip(page["headings"], ["Promising improvement", "Negative control failed"]):
        evidence = consultation.read_evidence(tmp_path, {"path": name, "offset": item["offset"]})
        assert claim in evidence["text"]
    assert audit.automatic_reads == 4 and audit.count == 5
    assert read_json(audit.directory / "evidence-4.json")["source"] == "tool_call"


def test_heading_cursor_handles_fences_long_lines_and_pages_without_hits(tmp_path, monkeypatch):
    monkeypatch.setattr(review_headings, "SCAN_BYTES", 64)
    monkeypatch.setattr(review_headings, "PAGE_TITLES", 1)
    name = "research-notes.md"
    body = (b"```python\n" + b"abc\n" * 16 + b"# not a title\n```\n" + b"x" * 180 +
            b"\n# First\n## Second\n~~~\n# hidden\n~~~\n   ### End")
    (tmp_path / name).write_bytes(body)
    audit = consultation.EvidenceAudit(tmp_path / "audit")
    tool = review_headings.headings_tool(tmp_path, audit)
    titles, offset, skipped = [], 0, 0
    while offset is not None:
        result = tool.handler(SimpleNamespace(arguments={"path": name, "offset": offset}))
        page = json.loads(result.text_result_for_llm)
        assert 0 < page["scanned_bytes"] <= 64
        assert page["next_offset"] is None or page["next_offset"] > offset
        titles.extend(item["title"] for item in page["headings"])
        skipped += page["oversize_lines_skipped"]
        offset = page["next_offset"]
    assert titles == ["First", "Second", "End"] and skipped == 1
    assert audit.count > len(titles)


def test_heading_tool_rejects_stale_and_forged_cursors_and_respects_audit(tmp_path):
    audit = consultation.EvidenceAudit(tmp_path / "audit")
    path = tmp_path / "report.md"
    path.write_text("## Lead\n" * 100)
    tool = review_headings.headings_tool(tmp_path, audit)

    def call(**args):
        return tool.handler(SimpleNamespace(arguments=args))

    for name in ("../report.md", "other.md", ".labgoblin/report.md"):
        assert call(path=name).result_type == "failure"
    assert call(path=path.name, offset=1).result_type == "failure"
    first = json.loads(call(path=path.name).text_result_for_llm)
    cursor = first["next_offset"]
    assert cursor and call(path=path.name, offset=cursor, query="changed").result_type == "failure"
    path.write_text("## Replaced")
    assert call(path=path.name, offset=cursor).result_type == "failure"
    assert audit.count == 1
    audit.count = consultation.MAX_READS
    assert call(path=path.name).result_type == "failure"


@pytest.mark.parametrize("configured,seconds,expected", [
    (None, 86400, 1800), (2400, 86400, 2400), (None, 1200, 1050),
])
def test_goal_review_uses_its_own_timeout_without_consuming_checkpoint_time(
        project, ledger, due, monkeypatch, configured, seconds, expected):
    root, config, record = project
    config = replace(config, timeout_seconds=seconds, consultation_timeout_seconds=60)
    if configured is not None:
        config = replace(config, goal_review_timeout_seconds=configured)
    envelope = arm((root, config, record), ledger, coach=True, checkins=True)
    remaining = {}
    ask = provider.Session.ask

    async def observe(session, prompt, checkpoint, **kwargs):
        remaining[session.role] = session.deadline - time.monotonic()
        return await ask(session, prompt, checkpoint, **kwargs)

    monkeypatch.setattr(provider.Session, "ask", observe)
    code, clients, outcome = exercise(envelope, [
        {"pre_tools": ["read_file"]}, {"answer": "Staying the course is reasonable."},
        {"decision": "accept"}, {"decision": "accept"}], seconds=seconds)
    assert code == 0, outcome
    assert expected - 5 < remaining["goal-review-0"] <= expected
    assert len(clients[0].session.prompts) == 2
    assert all(client.stopped for client in clients)
    assert runtime.usage_record(envelope, complete=True)["complete"]


@pytest.mark.parametrize("timed", [False, True])
def test_cancellation_during_adviser_settlement_preserves_final_usage(
        project, ledger, due, monkeypatch, timed):
    envelope = arm(project, ledger, coach=timed, consultant=not timed, checkins=timed)
    ask, abort = provider.Session.ask, FakeSession.abort

    async def expire_adviser(session, prompt, checkpoint, **kwargs):
        if session.role == "researcher":
            return await ask(session, prompt, checkpoint, **kwargs)
        def expire():
            checkpoint()
            session.deadline = time.monotonic() + provider.GRACE_SECONDS - 1
        return await ask(session, prompt, expire, **kwargs)

    async def cancel_during_abort(session):
        await abort(session)
        if session.options["events"]["on_event"].__self__.role != "researcher":
            Path(envelope.root, "cancel").write_text("operator stop\n", encoding="utf-8")
            await asyncio.sleep(0.5)

    monkeypatch.setattr(provider.Session, "ask", expire_adviser)
    monkeypatch.setattr(FakeSession, "abort", cancel_during_abort)
    caller = {"pre_tools": ["read_file"]} if timed else {"consult": [{"question": "Check the evidence."}]}
    code, clients, outcome = exercise(envelope, [caller, {"wait": True}])
    assert code == 130 and outcome["status"] == "cancelled", outcome
    assert not clients[0].session.hook_results and not clients[0].session.tool_results
    assert all(client.stopped for client in clients)
    assert all(session["complete"] for session in outcome["sessions"])
    assert runtime.usage_record(envelope, complete=True)["totalNanoAiu"] == 20 * credits.NANO


def test_insufficient_shared_funds_skips_review_without_losing_stopping_reserve(project, ledger, due):
    root, config, record = project
    envelope = arm((root, replace(config, max_ai_credits=80), record), ledger,
                   coach=True, checkins=True, allowance=80 * credits.NANO)
    code, clients, outcome = exercise(envelope, [
        {"pre_tools": ["read_file"]}, {"decision": "accept"}, {"decision": "accept"}])
    assert code == 0, outcome
    assert len(clients) == 3
    assert "no adviser started" in clients[0].session.hook_results[0]["additionalContext"]
    assert not (Path(envelope.root) / "sessions" / "goal-review-0").exists()


def test_deadline_notice_once_without_prompt_or_deadline_extension(project, ledger, due, monkeypatch):
    monkeypatch.setattr(checkins.Checkins, "checkpoint_at", lambda self: time.monotonic() - 1)
    envelope = arm(project, ledger, checkins=True)
    code, clients, outcome = exercise(envelope, [{"pre_tools": ["powershell", "read_file"]}])
    assert code == 0 and len(clients) == 1, outcome
    assert len(clients[0].session.prompts) == 1
    assert clients[0].session.hook_results == [{"additionalContext": guidance.DEADLINE_CHECKPOINT}, {}]
    notice = read_json(Path(envelope.root) / "checkins" / "deadline-notice.json")
    assert notice["delivery"] == "pre_tool_hook_response" and notice["prompt"] == 1
    assert runtime.usage_record(envelope, complete=True)["totalNanoAiu"] == 10 * credits.NANO


@pytest.mark.parametrize("coach, interval, tools", [(False, 1, ["read_file"]), (True, 0, ["read_file"]),
                                                 (True, 1, [])])
def test_disabled_or_missing_boundary_starts_no_goal_review(project, ledger, due, coach, interval, tools):
    root, config, record = project
    envelope = arm((root, replace(config, goal_review_interval_seconds=interval), record), ledger,
                   coach=coach, checkins=True)
    scripts = [{"pre_tools": tools}] + ([{"decision": "accept"}, {"decision": "accept"}] if coach else [])
    code, clients, outcome = exercise(envelope, scripts)
    assert code == 0, outcome
    assert len(clients) == len(scripts)
    assert not (Path(envelope.root) / "checkins").exists()


def test_due_review_defers_near_checkpoint_window(project, ledger, due, monkeypatch):
    monkeypatch.setattr(checkins.Checkins, "checkpoint_at", lambda self: time.monotonic() + 40)
    envelope = arm(project, ledger, coach=True, checkins=True)
    code, clients, outcome = exercise(envelope, [
        {"pre_tools": ["read_file"]}, {"decision": "accept"}, {"decision": "accept"}])
    assert code == 0 and len(clients) == 3, outcome
    assert all(value == {} for value in clients[0].session.hook_results)
    assert not (Path(envelope.root) / "checkins").exists()


def test_unexpected_resumption_and_forged_hook_transfer_fail_closed(project, ledger):
    envelope = arm(project, ledger, checkins=True)
    async def scenario():
        caller = provider.Session(envelope, "researcher", "exact", envelope.allowance_nano,
                                  FakeClient({}), time.monotonic() + 120)
        pool = provider.Consultations(envelope, {}, [caller], caller.deadline, None, lambda: None)
        timer = caller.checkins = checkins.Checkins(caller, pool, caller.deadline)
        caller.waiting = True
        caller.consultation_call_id = "unowned"
        try:
            async with timer.lock:
                timer.active_hook_id = "owned"
                with pytest.raises(ValueError, match="exact held"):
                    await caller.set_consultation_allowance(40 * credits.NANO, "unowned", hook=True)
                for kind in ("assistant.turn_start", "session.idle"):
                    caller.event(Event(kind))
                    assert "before its owned check-in returned" in caller.failure
        finally:
            caller.events.close()
    asyncio.run(scenario())


def test_trajectory_reader_bounds_original_events_and_rejects_other_paths(project, ledger):
    envelope = arm(project, ledger, checkins=True)
    caller = provider.Session(envelope, "researcher", "exact", envelope.allowance_nano,
                              FakeClient({}), time.monotonic() + 120)
    audit = consultation.EvidenceAudit(Path(envelope.root) / "audit")
    tool = checkins.trajectory_tool(caller, audit)
    try:
        event = Event("tool.execution_complete", toolCallId="scientific-work",
                      result={"text": "\u00e9\n" * 30000}).to_dict()
        caller.events.append(event, prompt=1)
        offset, fragments = 0, []
        while offset is not None:
            response = tool.handler(SimpleNamespace(arguments={"event": 0, "offset": offset}))
            assert response.result_type == "success"
            assert len(response.text_result_for_llm.encode()) <= 20000
            page = json.loads(response.text_result_for_llm)
            assert page["text"] and page["role"] == "researcher"
            fragments.append(page["text"])
            assert page["next_offset"] is None or page["next_offset"] > offset
            offset = page["next_offset"]
        assert json.loads("".join(fragments)) == event
        assert audit.count == len(fragments) > 1
        for args in ({"path": "..\\secret"}, {"role": "coach-0"}, {"offset": -1}):
            assert tool.handler(SimpleNamespace(arguments=args)).result_type == "failure"
    finally:
        caller.events.close()


def test_active_owned_work_defers_and_cancelled_hook_does_not_resume(project, ledger):
    envelope = arm(project, ledger, coach=True, checkins=True)
    async def scenario():
        caller = provider.Session(envelope, "researcher", "exact", 270 * credits.NANO,
                                  FakeClient({}), time.monotonic() + 120)
        pool = provider.Consultations(envelope, {}, [caller], caller.deadline, None, lambda: None)
        timer = caller.checkins = checkins.Checkins(caller, pool, caller.deadline)
        caller.waiting = True
        timer.next_review = 0
        request, context = {"sessionId": caller.id, "toolName": "powershell"}, {"session_id": caller.id}
        try:
            pool.active = object()
            assert await timer.before_tool(request, context) == {}
            pool.active = None
            pool.evaluation = SimpleNamespace(active=object())
            assert await timer.before_tool(request, context) == {}
            assert timer.next_review == 0
            pool.evaluation.active = None
            timer.reviews_allowed = False
            assert await timer.before_tool(request, context) == {}
            assert not timer.directory.exists()
            Path(envelope.root, "cancel").write_text("stop", encoding="utf-8")
            with pytest.raises(asyncio.CancelledError):
                await timer.before_tool(request, context)
            assert "Operator cancellation" in caller.failure
        finally:
            caller.events.close()
    asyncio.run(scenario())


@pytest.mark.parametrize("shutdown_delays", [
    {}, {"session.detach": 4}, {"runtime.shutdown": 6},
], ids=["normal", "slow-detach", "slow-runtime-stop"])
def test_native_sdk_checkin_before_first_answer_and_owned_experiment_survives(
        project, ledger, monkeypatch, shutdown_delays):
    root, config, _ = project
    (root / "labgoblin.toml").write_text(replace(
        config, model="model-free", coach_model="fixture-coach", coach=True,
        goal_review_interval_seconds=1, timeout_seconds=180).toml(), encoding="utf-8")
    fixture_provider(root, monkeypatch, mode="goal_checkins")
    atomic_json(root / "fixture-provider.json", {
        **read_json(root / "fixture-provider.json"), "models": ["model-free", "fixture-coach"],
        "shutdown_delays": {"goal-review": shutdown_delays}})
    result = runtime.run(root)
    assert result["status"] == "completed", result
    directory = root / ".labgoblin" / "runs" / result["id"]
    sessions = result["usage"]["sessions"]
    assert [item["role"] for item in sessions] == ["researcher", "goal-review-0", "coach-0", "coach-1"]
    assert sessions[0]["prompts"] == 2
    assert all(item["prompts"] == 1 for item in sessions[1:])
    assert [item["model"] for item in sessions] == ["model-free"] + ["fixture-coach"] * 3
    request = read_json(directory / "sessions" / "goal-review-0" / "request.json")
    assert read_json(directory / "checkins" / request["hook_id"] / "request.json")["prompt"] == 1
    observed = read_json(root / "fixture-checkin-observed.json")
    assert observed["experiment_returncode"] == 0 and observed["experiment_output"] == "experiment survived"
    assert "original intended use" in observed["feedback"]
    shutdown = read_json(directory / "sessions" / "goal-review-0" / "shutdown.json")
    assert shutdown["usage_complete"] and not shutdown["errors"]
    assert result["quiescent"] and runtime.payload.tree_state(directory / "process", result["id"]) == "dead"
    view = Evidence(root, runtime.project_record(root)[2]["id"]).session({
        "run": result["id"], "role": "goal-review-0"})
    assert view["events"] and not view["live"] and view["receipt_verified"]
    assert not ledger.rows()


def test_native_sdk_fourth_checkin_compares_history_in_same_call(project, ledger, monkeypatch):
    root, config, _ = project
    (root / "labgoblin.toml").write_text(replace(
        config, coach=True, goal_review_interval_seconds=1, timeout_seconds=180).toml(), encoding="utf-8")
    (root / "report.md").write_text("## Old lead\n" + "evidence\n" * 900 + "## Failed control; lead shelved.")
    fixture_provider(root, monkeypatch, mode="goal_checkins")
    brief = "The original intended use remains the goal.".rjust(4196, "x")
    atomic_json(root / "fixture-provider.json", {**read_json(root / "fixture-provider.json"),
                                                "extra_checkins": 3, "goal_review_answer": brief})
    result = runtime.run(root)
    assert result["status"] == "completed", result
    sessions = result["usage"]["sessions"]
    assert [s["role"] for s in sessions] == [
        "researcher", "goal-review-0", "goal-review-1", "goal-review-2", "goal-review-3", "coach-0", "coach-1"]
    assert [s["prompts"] for s in sessions] == [2, 1, 1, 1, 1, 1, 1]
    assert result["usage"]["totalNanoAiu"] == 80 * credits.NANO
    directory = root / ".labgoblin" / "runs" / result["id"] / "sessions"
    for i, session in enumerate(sessions[1:5]):
        prompt = (root / f"fixture-prompt-{session['session_id']}-1.txt").read_text(encoding="utf-8")
        request = read_json(directory / session["role"] / "request.json")
        context = request["review_context"]
        assert json.loads(prompt.splitlines()[-1]) == context
        assert "Old lead" in prompt and "Failed control; lead shelved" in prompt
        assert context["focus"] == ("progress" if i < 3 else "strategic")
        assert ("broaden this same review" in prompt) == (i < 3)
        assert "strongest earlier lead" in prompt
        if i:
            prior = read_json(directory / f"goal-review-{i-1}" / "response.json")
            assert context["previous_advice"]["brief"] == prior["brief"]
            assert context["previous_advice"]["hook_id"] == prior["hook_id"]
        response = read_json(directory / session["role"] / "response.json")
        assert response["brief"] == brief
        assert response["automatic_preview_reads"] == (4 if i < 3 else 5)
        assert response["reviewer_reads"] == 4
        assert response["evidence_reads"] == response["automatic_preview_reads"] + response["reviewer_reads"]
        last_read = read_json(directory / session["role"] / f"evidence-{response['evidence_reads'] - 1}.json")
        assert last_read["source"] == "tool_call" and last_read["result"]["text"].startswith("## Failed control")
    assert result["quiescent"] and not ledger.rows()


@pytest.mark.parametrize("late_hook", [False, True])
def test_native_sdk_limit_stops_without_new_calls_and_settles_usage(
        project, ledger, monkeypatch, late_hook):
    root, config, _ = project
    (root / "labgoblin.toml").write_text(replace(
        config, coach=True, goal_review_interval_seconds=1, timeout_seconds=180).toml(), encoding="utf-8")
    fixture_provider(root, monkeypatch, mode="checkin_quota")
    atomic_json(root / "fixture-provider.json", {
        **read_json(root / "fixture-provider.json"), "late_hook": late_hook})
    result = runtime.run(root)
    assert result["status"] == "budget_exhausted" and result["quiescent"], result
    assert result["metadata"]["provider"]["primary_outcome"]["status"] == "budget_exhausted"
    assert not result["metadata"]["provider"]["finalization_errors"]
    assert result["usage"]["complete"] and result["usage"]["totalNanoAiu"] == 10 * credits.NANO
    assert len(result["usage"]["sessions"]) == 1
    assert result["usage"]["sessions"][0]["prompts"] == 1
    assert not (root / "fixture-exhausted-hook-released.json").exists()
    calls = [json.loads(line)["method"] for line in (root / "fixture-rpc.jsonl").read_text().splitlines()]
    assert calls.count("session.create") == calls.count("session.send") == 1
    assert "session.options.update" not in calls[calls.index("session.send") + 1:]
    directory = root / ".labgoblin" / "runs" / result["id"]
    assert read_json(directory / "receipt.json") == result
    assert runtime.status(root)["budget"]["active"] == []
    assert not ledger.rows()


@pytest.mark.parametrize("failure", ["wait", "missing_usage"])
def test_native_sdk_checkin_cancellation_or_unknown_usage_never_returns_advice(
        project, ledger, monkeypatch, failure):
    root, config, _ = project
    (root / "labgoblin.toml").write_text(replace(
        config, coach=True, goal_review_interval_seconds=1, timeout_seconds=180).toml(), encoding="utf-8")
    fixture_provider(root, monkeypatch, mode="goal_checkins")
    atomic_json(root / "fixture-provider.json", {
        **read_json(root / "fixture-provider.json"), "checkin_failure": failure})
    errors = []
    def cancel():
        until = time.monotonic() + 40
        while time.monotonic() < until:
            if (root / "fixture-goal-review-ready").exists():
                runtime.stop(root)
                return
            time.sleep(0.05)
        errors.append("Goal review never started")
    thread = threading.Thread(target=cancel) if failure == "wait" else None
    if thread:
        thread.start()
    try:
        result = runtime.run(root)
    finally:
        if thread:
            thread.join(timeout=45)
    assert not errors and (thread is None or not thread.is_alive())
    assert result["status"] == ("cancelled" if thread else "failed"), result
    assert not (root / "fixture-checkin-observed.json").exists()
    assert not ledger.rows()
    if thread:
        assert result["usage"]["totalNanoAiu"] == 20 * credits.NANO
    else:
        assert result["usage"] is None
        with pytest.raises(UncertainExecution, match="Final credit usage"):
            runtime.run(root, resume=True)
