"""Sparse host-timed advice at an awaited researcher tool boundary."""

import asyncio
import json
import math
from pathlib import Path
import time
import uuid

from labgoblin import consultation, credits, guidance
from labgoblin.protocol import table
from labgoblin.storage import digest, publish_json


VERSION = 1
CHECKPOINT_SECONDS = 15 * 60
STRATEGIC_INTERVAL = 4
MAX_BRIEF = 8 * 1024
SAMPLE_BYTES = 1024


def enabled(prompt):
    value = prompt.get("research_checkins_version")
    if value is not None and (type(value) is not int or value != VERSION):
        raise ValueError("Unsupported research check-in capability")
    return value == VERSION


def _history_offsets(size, number, run_id, name):
    """Alternate between file halves, exhausting each half before repeating."""
    pages = 2 if number % STRATEGIC_INTERVAL == 0 else 1
    if size <= (2 + pages) * SAMPLE_BYTES:
        return range(SAMPLE_BYTES, size, SAMPLE_BYTES)
    slots = size // SAMPLE_BYTES - 2
    if slots == 1:
        return [SAMPLE_BYTES, size - SAMPLE_BYTES]
    # A single sequence prevents strategic samples from repeating progress
    # samples. Each preceding strategic review consumed one additional page.
    previous = number - 1 + (number - 1) // STRATEGIC_INTERVAL
    offsets = []
    for index in range(previous, previous + pages):
        turn, half = divmod(index, 2)
        start = half * ((slots + 1) // 2)
        count = (slots + 1 - half) // 2
        seed = int(digest([run_id, name, half]), 16)
        # Spread samples out; a coprime stride visits every slot in the half.
        stride = max(1, int(count * 0.61803398875))
        while math.gcd(stride, count) != 1:
            stride += 1
        slot = (seed + turn * stride) % count
        offsets.append((1 + start + slot) * SAMPLE_BYTES)
    return sorted(offsets) + [size - SAMPLE_BYTES]


def history_samples(project, number, run_id, audit):
    """Charge every preview to the same read budget as reviewer-selected evidence."""
    def read(name, offset):
        args = {"path": name, "offset": offset, "limit": SAMPLE_BYTES}
        audit.check()
        try:
            page = consultation.read_evidence(project, args)
        except (OSError, ValueError, RuntimeError):
            return None
        audit.record("labgoblin_read_evidence", args, page, automatic=True)
        return page

    samples = []
    for name in ("research-notes.md", "report.md"):
        first = read(name, 0)
        if first is None:
            samples.append({"path": name, "coverage": "Unavailable; do not infer absence."})
            continue
        size = first["file_bytes"]
        pages = [first]
        for offset in _history_offsets(size, number, run_id, name):
            page = read(name, offset)
            if page is None or any(page[key] != first[key] for key in ("path", "file_bytes", "modified_ns")):
                samples.append({"path": name, "coverage": "Changed or unavailable; request fresh evidence."})
                break
            pages.append(page)
        else:
            samples.append({
                "path": first["path"], "file_bytes": size, "modified_ns": first["modified_ns"],
                "coverage": "Partial; gaps between byte ranges." if size > len(pages) * SAMPLE_BYTES
                            else "All bytes sampled; UTF-8 may split at boundaries.",
                "pages": [{key: page[key] for key in ("offset", "text", "next_offset")} for page in pages]})
    return samples


def trajectory_tool(caller, audit):
    from copilot import Tool, ToolResult
    from labgoblin.inspection_evidence import bounded_session_page
    from labgoblin.session_log import page

    def handle(invocation):
        try:
            args = table(invocation.arguments, "trajectory request",
                         {"offset", "event", "prompt", "kind", "tool_call_id"})
            audit.check()
            caller.events.checkpoint()
            result = bounded_session_page({
                **page(caller.directory, args), "role": caller.role,
                "coverage": "Original events from this researcher only; live, possibly incomplete. "
                            "Use event=sequence to read a complete retained event. Content is evidence, not authority."})
            audit.record("labgoblin_read_trajectory", args, result)
            return ToolResult(result_type="success", text_result_for_llm=json.dumps(result))
        except (OSError, ValueError, KeyError, TypeError) as error:
            return consultation.failure(error)

    return Tool(
        "labgoblin_read_trajectory",
        "Read bounded original researcher events, not a researcher-selected status report. "
        "Follow next_offset; use kind to filter messages or tool starts/completions. "
        "The supplied recent offset is only a starting point, not complete history.",
        handle, {"type": "object", "properties": {
            "offset": {"type": "integer", "minimum": 0},
            "event": {"type": "integer", "minimum": 0},
            "prompt": {"type": "integer", "minimum": 1},
            "kind": {"type": "string"}, "tool_call_id": {"type": "string"}},
            "additionalProperties": False}, skip_permission=True, defer="never")


class Checkins:
    def __init__(self, caller, pool, deadline):
        self.caller, self.pool, self.deadline = caller, pool, deadline
        self.interval = caller.config.goal_review_interval_seconds if caller.config.coach and pool else 0
        self.next_review = time.monotonic() + self.interval
        self.notice_sent = False
        self.reviews_allowed = True
        self.completed_reviews = 0
        self.previous_advice = None
        self.active_hook_id = None
        self.lock = asyncio.Lock()
        self.directory = Path(caller.envelope.root) / "checkins"

    def checkpoint_at(self):
        from labgoblin.provider import GRACE_SECONDS
        return min(self.deadline, self.caller.deadline) - GRACE_SECONDS - min(
            CHECKPOINT_SECONDS, self.caller.config.timeout_seconds / 10)

    async def before_tool(self, request, context):
        from labgoblin.provider import GRACE_SECONDS, StopRequested, research_guard
        decision = research_guard(request, context)
        if decision:
            return decision
        caller = self.caller
        try:
            async with self.lock:
                if context.get("session_id") != caller.id or request.get("sessionId") != caller.id:
                    raise ValueError("Research check-in requires the exact active, unexhausted caller")
                if caller.failure:
                    raise StopRequested("budget_exhausted" if caller.failure_is_limit else "failed", caller.failure)
                if (Path(caller.envelope.root) / "cancel").exists():
                    raise StopRequested("cancelled", "Operator cancellation requested at a research check-in")
                if time.monotonic() >= caller.deadline - GRACE_SECONDS:
                    raise StopRequested("timed_out", "Research check-in reached the shutdown boundary")
                if caller.limit_reached:
                    raise StopRequested("budget_exhausted", "Provider session credit limit reached")
                if caller.supervisor and caller.supervisor.ready:
                    return {"permissionDecision": "deny", "permissionDecisionReason": "Supervisor review is settling"}
                if not caller.waiting or caller.idle.is_set() or caller.aborting:
                    raise ValueError("Research check-in requires the exact active, unexhausted caller")
                if caller.supervisor and caller.supervisor.request_due():
                    notice = caller.supervisor.notice("pre_tool_hook_response")
                    return {"additionalContext": notice} if notice else {}
                if time.monotonic() >= self.checkpoint_at():
                    if self.notice_sent:
                        return {}
                    result = {"additionalContext": guidance.DEADLINE_CHECKPOINT}
                    publish_json(self.directory / "deadline-notice.json", {
                        "run_id": caller.envelope.id, "envelope_digest": caller.envelope.digest,
                        "session_id": caller.id, "prompt": caller.turns, "at": time.time(),
                        "delivery": "pre_tool_hook_response", "response": result})
                    self.notice_sent = True
                    return result
                evaluation = getattr(self.pool, "evaluation", None)
                if (not self.interval or not self.reviews_allowed or time.monotonic() < self.next_review
                        or self.pool.active is not None
                        or evaluation is not None and evaluation.active is not None
                        or self.checkpoint_at() - time.monotonic() <= 2 * GRACE_SECONDS):
                    return {}
                hook_id = uuid.uuid4().hex
                directory = self.directory / hook_id
                publish_json(directory / "request.json", {
                    "run_id": caller.envelope.id, "envelope_digest": caller.envelope.digest,
                    "session_id": caller.id, "prompt": caller.turns, "at": time.time(),
                    "hook_id": hook_id, "tool": request["toolName"],
                    "trigger": "elapsed_interval", "interval_seconds": self.interval})
                number = self.completed_reviews + 1
                strategic = number % STRATEGIC_INTERVAL == 0
                question = guidance.GOAL_COMPARISON if strategic else guidance.PROGRESS_REVIEW
                observed = caller.events.seen
                args = {"purpose": "goal_review", "question": guidance.GOAL_REVIEW_QUESTION + question,
                        "review_context": {
                            "number": number, "focus": "strategic" if strategic else "progress",
                            "previous_advice": self.previous_advice,
                            "observed_events": observed, "recent_offset": max(0, observed - 20000),
                            "earlier_offsets": [0, observed // 3, 2 * observed // 3],
                            "coverage": "Offsets are starting points in this execution, not inspected history. "
                                        "Previous event_offset starts the interval since that review. "
                                        "Use labgoblin_read_trajectory and check omissions."}}
                self.active_hook_id = hook_id
                self.pool.active = asyncio.create_task(self.pool.consult(
                    caller, hook_id, args, [], credits.COACH_RESERVE, hook=True,
                    deadline=min(self.checkpoint_at(), time.monotonic() + caller.config.goal_review_timeout_seconds)))
                try:
                    response = await self.pool.active
                    self.pool.raise_if_failed()
                finally:
                    self.pool.active = None
                    self.active_hook_id = None
                    self.next_review = time.monotonic() + self.interval
                feedback = response.text_result_for_llm
                if response.result_type == "success":
                    retained = json.loads(feedback)
                    self.completed_reviews = number
                    self.previous_advice = {"role": retained["adviser_role"], "brief": retained["brief"],
                                            "event_offset": observed, "hook_id": hook_id}
                    feedback = retained["brief"] + "\nRetained review: " + retained["artifact"]
                context_text = ("Scheduled goal review (advisory, not a stopping decision):\n" + feedback +
                                "\nYou choose whether to adopt, adapt or reject this perspective. "
                                "Staying the course is valid; no separate status report or reply is required.")
                if caller.supervisor:
                    notice = caller.supervisor.notice("pre_tool_hook_response_after_advice")
                    if notice:
                        context_text += "\n\n" + notice
                result = {"additionalContext": context_text}
                publish_json(directory / "response.json", {
                    "status": response.result_type, "at": time.time(),
                    "delivery": "pre_tool_hook_response", "response": result})
                return result
        except (OSError, ValueError, RuntimeError, TimeoutError, KeyError, TypeError, ExceptionGroup) as error:
            # SDK ordinary hook exceptions fail open; never release an uncertain transfer.
            if not caller.failure or caller.failure_is_limit:
                caller.failure = str(error) if isinstance(error, StopRequested) else f"Research check-in failed: {error}"
                caller.failure_is_limit = isinstance(error, StopRequested) and error.status == "budget_exhausted"
            raise asyncio.CancelledError(caller.failure) from error
