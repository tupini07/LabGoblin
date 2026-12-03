"""Installed-wheel acceptance with actual owned trees and a model-free SDK server."""

import argparse
from dataclasses import replace
import json
from pathlib import Path
import shutil
import sys
import threading
import time
from urllib.request import Request, urlopen

import labgoblin
from labgoblin import handoffs, ideas, inspector, payload, runtime, skills, supervisor
from labgoblin.inspection_evidence import Evidence
from labgoblin.inspection_server import InspectionServer
from labgoblin.config import Config
from labgoblin.scheduler import ResourceLedger
from labgoblin.storage import atomic_json, hash_file, publish_json, read_json, read_text


parser = argparse.ArgumentParser()
parser.add_argument("--root", type=Path, required=True)
args = parser.parse_args()
assert sys.flags.isolated, "Use python -I to exclude source imports"
assert Path(labgoblin.__file__).resolve().is_relative_to(Path(sys.prefix).resolve()), labgoblin.__file__
assert labgoblin.__version__ == "3.0.0"
root = args.root.resolve()
root.mkdir()
example = Path(sys.prefix) / "share" / "labgoblin" / "examples" / "local-synthetic"
assert (example / "experiment.py").is_file(), example
campaign = root / "project"
project = campaign / "research"
project.mkdir(parents=True)
for name in ("experiment.py", "research_goal.md"):
    shutil.copyfile(example / name, project / name)
metrics = root / "standalone-metrics.json"
payload.probe([sys.executable, "-I", str(project / "experiment.py"), "--offset", "1", "--output", str(metrics)])
assert read_json(metrics)["mean"] == 5
ledger_path = root / "machine.db"
plain = Config(model="auto", reasoning_effort="medium", coach=False, consultant=False, closure_critic=False,
               coach_model=None, closure_critic_model=None, advice_model=None, claim_review_model=None)
cli = Path(sys.executable).parent / ("labgoblin.exe" if sys.platform == "win32" else "labgoblin")
record = json.loads(payload.probe([
    str(cli), "init", str(campaign), "--model", "auto", "--reasoning-effort", "medium",
    "--no-coach", "--no-consultant", "--cpus", "1", "--memory-mb", "1024",
    "--timeout", "60", "--credits", "300", "--ledger", str(ledger_path), "--archive-workspace"]))
assert record["root"] == str(project)
assert record["operator"]["project_id"] == record["id"]
assert record["operator"]["cli"] == str(cli)
assert Path(record["operator"]["profile"]).is_relative_to(campaign / "operator")
assert Path(record["operator"]["handoff"]).is_file()
assert not (project / ".github" / "agents").exists()
assert runtime.project_record(campaign) == runtime.project_record(project)
provider = root / "fixed-copilot.py"
shutil.copyfile(Path(__file__).with_name("fixed_copilot.py"), provider)
publish_json(project / "fixture-provider.json", {"model_free": True, "root": str(project)})
runtime.provider.capabilities = lambda: {"command": [sys.executable, str(provider)]}
result = runtime.run(campaign)
ledger = ResourceLedger(ledger_path)
assert ledger.capacity() is None
assert result["status"] == "completed", result
assert result["usage"]["totalNanoAiu"] == 10_000_000_000
snapshot = project / ".labgoblin" / "runs" / result["id"] / "snapshot"
assert read_json(snapshot / "artifacts" / "metrics.json")["means"] == [4, 4, 5]
assert read_json(snapshot / "artifacts" / "metrics.json")["python_executable"] == record["research_environment"]["python"]
assert not (snapshot / ".venv").exists()
assert runtime.status(campaign)["budget"]["remaining"] == 290
assert not ledger.rows()
checkin_project = root / "checkins"
runtime.initialize(checkin_project, replace(plain,
    cpus=1, memory_mb=1024, timeout_seconds=180, coach=True, max_ai_credits=300,
    goal_review_interval_seconds=1, ledger=str(ledger.path), model="model-free", coach_model="fixture-coach"),
    goal="Keep a model-free experiment intact while reviewing the original intended use.")
publish_json(checkin_project / "fixture-provider.json", {
    "model_free": True, "root": str(checkin_project), "mode": "goal_checkins",
    "models": ["model-free", "fixture-coach"]})
checked_in = runtime.run(checkin_project)
assert checked_in["status"] == "completed", checked_in
assert checked_in["usage"]["totalNanoAiu"] == 50_000_000_000
assert [item["role"] for item in checked_in["usage"]["sessions"]] == [
    "researcher", "goal-review-0", "coach-0", "coach-1"]
assert [item["prompts"] for item in checked_in["usage"]["sessions"]] == [2, 1, 1, 1]
assert [item["model"] for item in checked_in["usage"]["sessions"]] == ["model-free"] + ["fixture-coach"] * 3
observed_checkin = read_json(checkin_project / "fixture-checkin-observed.json")
assert observed_checkin["experiment_returncode"] == 0
assert "original intended use" in observed_checkin["feedback"]
checkin_view = Evidence(checkin_project, runtime.project_record(checkin_project)[2]["id"]).session(
    {"run": checked_in["id"], "role": "goal-review-0"})
assert checkin_view["events"] and checkin_view["receipt_verified"] and not checkin_view["live"]
assert runtime.status(checkin_project)["budget"]["remaining"] == 250
assert not ledger.rows()
meeting_project = root / "supervisor-review"
runtime.initialize(meeting_project, replace(plain,
    cpus=1, memory_mb=1024, timeout_seconds=180, max_ai_credits=300, ledger=str(ledger.path),
    extract_skills=True,
    supervisor_review=supervisor.Schedule("09:00", "UTC", "2026-01-01")),
    goal="Retain an experiment and wait for an explicitly reviewed continuation.")
publish_json(meeting_project / "fixture-provider.json", {
    "model_free": True, "root": str(meeting_project), "mode": "supervisor_review",
    "supervisor_mode": "followup_turn"})
next_appointment = supervisor.Schedule.next_after
try:
    supervisor.Schedule.next_after = lambda self, now: time.time() - .1
    paused = runtime.run(meeting_project)
finally:
    supervisor.Schedule.next_after = next_appointment
assert paused["status"] == "checkpointed" and paused["usage"]["complete"], paused
assert runtime.status(meeting_project)["supervisor_review"]["state"] == "awaiting_review"
skill_store = skills.Store(meeting_project)
proposals = skill_store.listing()
assert len(proposals["attempts"]) == 1, proposals
skill_batch = proposals["attempts"][0]["id"]
assert proposals["attempts"][0]["status"] == "proposed", proposals
assert proposals["active"] == {}
assert {item["path"] for item in skill_store.show(skill_batch)["changes"]} == {"SKILL.md", "check.py"}
assert (meeting_project / "fixture-experiment-complete").read_text() == "survived"
meeting_directory = meeting_project / ".labgoblin" / "runs" / paused["id"]
assert payload.tree_state(meeting_directory / "process", paused["id"]) == "dead"
assert (meeting_directory / "supervisor-review" / "response.txt").read_text() == (
    "Background result retained; ready for review.")
spent_before = runtime.status(meeting_project)["budget"]["used_nano"]
atomic_json(meeting_project / "fixture-provider.json", {
    "model_free": True, "root": str(meeting_project), "mode": "supervisor_review",
    "supervisor_mode": "foreground", "read_skill": True})
next_appointment = supervisor.Schedule.next_after
try:
    supervisor.Schedule.next_after = lambda self, now: time.time() - .1
    preserved_run = runtime.run(meeting_project, resume=True, reviewed=paused["id"],
                                session="preserve", skills_batch=skill_batch)
finally:
    supervisor.Schedule.next_after = next_appointment
assert preserved_run["status"] == "checkpointed" and preserved_run["usage"]["complete"], preserved_run
assert (paused["metadata"]["provider"]["sessions"][0]["session_id"]
        == preserved_run["metadata"]["provider"]["sessions"][0]["session_id"])
assert preserved_run["metadata"]["provider"]["sessions"][0]["usage"]["sessionBaselineNanoAiu"] == (
    paused["metadata"]["provider"]["sessions"][0]["usage"]["totalNanoAiu"])
spent_after_preserved = runtime.status(meeting_project)["budget"]["used_nano"]
assert spent_after_preserved > spent_before
second_batch = skills.Store(meeting_project).listing()["attempts"][-1]["id"]
candidate = replace(Config.load(meeting_project), supervisor_review=None, extract_skills=False)
(meeting_project / "labgoblin.toml").write_text(candidate.toml(), encoding="utf-8")
try:
    runtime.run(meeting_project, resume=True)
except ValueError as error:
    assert "--reviewed" in str(error), error
else:
    raise AssertionError("Removing the schedule bypassed its persistent review hold")
atomic_json(meeting_project / "fixture-provider.json", {
    "model_free": True, "root": str(meeting_project), "read_skill": True})
continued = runtime.run(meeting_project, resume=True, reviewed=preserved_run["id"], defer_skills=True)
assert continued["status"] == "completed", continued
assert list(skill_store.listing()["active"]) == ["verify-total"]
skill_calls = [json.loads(line) for path in meeting_project.glob("fixture-tools-*.jsonl")
               for line in path.read_text().splitlines()]
assert sum(call["name"] == "labgoblin_skill" for call in skill_calls) == 6
assert (meeting_project / ".labgoblin" / "runs" / continued["id"] /
        "skills" / "verify-total" / "check.py").is_file()
meeting_status = runtime.status(meeting_project)
assert meeting_status["budget"]["used_nano"] > spent_after_preserved
assert meeting_status["supervisor_review"] is None
assert meeting_status["runs"][-1]["config"]["timeout_seconds"] == 180
assert (preserved_run["metadata"]["provider"]["sessions"][0]["session_id"]
        != continued["metadata"]["provider"]["sessions"][0]["session_id"])
assert not ledger.rows()
evaluation_kit = root / "evaluation-kit"
shutil.copytree(example.parent / "evaluation", evaluation_kit,
                ignore=shutil.ignore_patterns("__pycache__"))
evaluation_project = root / "evaluation"
runtime.initialize(evaluation_project, replace(plain,
    cpus=1, memory_mb=1024, timeout_seconds=180, coach=True, max_ai_credits=300,
    ledger=str(ledger.path), evaluation_spec=str(evaluation_kit / "spec.json")),
    goal="Distinguish development fit from unseen confirmation and retained regression.")
publish_json(evaluation_project / "fixture-provider.json", {
    "model_free": True, "root": str(evaluation_project), "mode": "evaluation"})
evaluated = runtime.run(evaluation_project)
assert evaluated["status"] == "completed", evaluated
assert evaluated["usage"]["totalNanoAiu"] == 40_000_000_000
assert len(evaluated["metadata"]["evaluations"]) == 3
assert evaluated["metadata"]["archive"]["status"] == "disabled"
assert not (evaluation_project / ".labgoblin" / "runs" / evaluated["id"] / "snapshot").exists()
checks = read_json(evaluation_project / "artifacts" / "evaluation-fixture.json")
assert [checks[stage]["summary"]["candidate_passed"]
        for stage in ("development", "confirmation", "regression")] == [2, 0, 2]
assert checks["development"]["candidate_sha256"] == checks["confirmation"]["candidate_sha256"]
evaluation_before = {str(path): hash_file(path) for path in evaluation_project.rglob("*")
                     if path.is_file() and path.name not in (".labgoblin.lock", "evaluation.lock")}
evaluation_evidence = Evidence(evaluation_project, runtime.project_record(evaluation_project)[2]["id"])
for check in checks.values():
    retained = evaluation_evidence.evaluations({"run": evaluated["id"], "check": check["check"]})
    assert retained["status"] == "completed" and not retained["live"]
assert evaluation_before == {str(path): hash_file(path) for path in evaluation_project.rglob("*")
                             if path.is_file() and path.name not in (".labgoblin.lock", "evaluation.lock")}
assert runtime.status(evaluation_project)["budget"]["remaining"] == 260
assert not ledger.rows()
role_models = {"model": "model-free", "coach_model": "fixture-coach",
               "closure_critic_model": "fixture-critic", "advice_model": "fixture-advice",
               "claim_review_model": "fixture-review"}
model_catalog = list(role_models.values())
consulting = root / "consulting"
runtime.initialize(consulting, replace(plain, cpus=1, memory_mb=1024, timeout_seconds=180,
                                     coach=True, consultant=True, max_ai_credits=1000, ledger=str(ledger.path),
                                     **role_models),
                   goal="Qualify a model-free research and coach consultation.")
publish_json(consulting / "fixture-provider.json", {"model_free": True, "root": str(consulting),
                                                    "mode": "consult", "caller": "both", "continue": True,
                                                    "models": model_catalog,
                                                    "role_costs": {"adviser": 400_000_000_000}})
advised = runtime.run(consulting)
assert advised["status"] == "completed", advised
assert advised["usage"]["totalNanoAiu"] == 840_000_000_000
assert runtime.status(consulting)["budget"]["remaining"] == 160
assert len([s for s in advised["usage"]["sessions"] if s["role"].startswith("consult-")]) == 2
assert len(list((consulting / "artifacts" / "consultations").glob("*.md"))) == 2
assert [s["model"] for s in advised["usage"]["sessions"]] == [
    "model-free", "fixture-advice", "fixture-coach", "fixture-advice", "fixture-coach"]
assert not ledger.rows()
claim_review = root / "claim-review"
runtime.initialize(claim_review, replace(plain, cpus=1, memory_mb=1024, timeout_seconds=180,
                                       coach=True, consultant=True, max_ai_credits=1000, ledger=str(ledger.path),
                                       archive_workspace=True, **role_models),
                   goal="Determine whether x*x-x is nonnegative for all real x.")
publish_json(claim_review / "fixture-provider.json", {"model_free": True, "root": str(claim_review),
                                                      "mode": "claim_review", "caller": "coach", "continue": True,
                                                      "models": model_catalog})
reviewed = runtime.run(claim_review)
assert reviewed["status"] == "completed", reviewed
assert reviewed["usage"]["totalNanoAiu"] == 50_000_000_000
assert [s["model"] for s in reviewed["usage"]["sessions"]] == [
    "model-free", "fixture-coach", "fixture-review", "fixture-coach"]
claim_run = claim_review / ".labgoblin" / "runs" / reviewed["id"]
assert read_json(claim_run / "snapshot" / "artifacts" / "claim-counterexample.json") == {"x": "1/2", "value": "-1/4"}
claim_decisions = reviewed["metadata"]["provider"]["reviews"]
assert [decision["decision"] for decision in claim_decisions] == ["continue", "accept"]
claim_brief = claim_decisions[0]["consultations"][0]
assert claim_brief["purpose"] == "claim_review"
assert hash_file(claim_run / "snapshot" / claim_brief["artifact"]) == claim_brief["artifact_sha256"]
assert claim_decisions[1]["consultations"] == []
assert not ledger.rows()
critic_project = root / "closure-critic"
runtime.initialize(critic_project, Config(cpus=1, memory_mb=1024, timeout_seconds=1800,
                                         max_ai_credits=300, ledger=str(ledger.path),
                                         archive_workspace=True),
                   goal="Determine whether x*x-x is nonnegative for all real x.")
publish_json(critic_project / "fixture-provider.json", {
    "model_free": True, "root": str(critic_project), "mode": "closure_critic",
    "models": ["gpt-6.1-sol", "gpt-6-astra"]})
critic_result = runtime.run(critic_project)
assert critic_result["status"] == "completed", critic_result
assert critic_result["usage"]["totalNanoAiu"] == 70_000_000_000
assert [s["prompts"] for s in critic_result["usage"]["sessions"]] == [3, 1, 1, 1, 1]
assert [s["model"] for s in critic_result["usage"]["sessions"]] == [
    "gpt-6.1-sol", "gpt-6-astra", "gpt-6-astra", "gpt-6-astra", "gpt-6-astra"]
critic_run = critic_project / ".labgoblin" / "runs" / critic_result["id"]
assert read_json(critic_run / "snapshot" / "artifacts" / "closure-counterexample.json") == {"x": "1/2", "value": "-1/4"}
assert [read_json(critic_run / f"review-{i}.json")["decision"] for i in range(2)] == ["accept", "accept"]
assert "all-real claim is false" in read_text(critic_run / "snapshot" / "report.md")
assert read_json(critic_run / "closure" / "1" / "response.json")["answer_sha256"]
critic_view = Evidence(critic_project, runtime.project_record(critic_project)[2]["id"]).session(
    {"run": critic_result["id"], "role": "adjudicator-1"})
assert critic_view["events"] and not critic_view["live"]
assert not ledger.rows()
closing = root / "closing"
runtime.initialize(closing, replace(plain, cpus=1, memory_mb=1024, timeout_seconds=180,
                                  coach=True, max_ai_credits=300, ledger=str(ledger.path), archive_workspace=True),
                   goal="Qualify useful work after provisional stopping approval.")
publish_json(closing / "fixture-provider.json", {"model_free": True, "root": str(closing),
                                               "mode": "closing_challenge"})
challenged = runtime.run(closing)
assert challenged["status"] == "completed", challenged
assert challenged["usage"]["totalNanoAiu"] == 40_000_000_000
assert [s["prompts"] for s in challenged["usage"]["sessions"]] == [2, 1, 1]
closing_run = closing / ".labgoblin" / "runs" / challenged["id"]
assert read_json(closing_run / "snapshot" / "artifacts" / "closing-control.json") == {"baseline": 4, "shifted": 5}
assert [read_json(closing_run / f"review-{index}.json")["decision"] for index in range(2)] == ["accept", "accept"]
assert not ledger.rows()
progress = root / "progress"
runtime.initialize(progress, replace(plain, cpus=1, memory_mb=1024, timeout_seconds=180,
                                   coach=True, max_stalled_reviews=2, max_ai_credits=300, ledger=str(ledger.path),
                                   archive_workspace=True),
                   goal="Qualify progress-aware continuation without renewing spending or the closing challenge.")
publish_json(progress / "fixture-provider.json", {
    "model_free": True, "root": str(progress), "mode": "progress_reviews",
    "review_decisions": ["accept", "continue", "continue", "continue", "accept"],
    "review_progress": ["none", "meaningful", "none", "none"],
})
progressed = runtime.run(progress)
assert progressed["status"] == "completed", progressed
assert progressed["usage"]["totalNanoAiu"] == 100_000_000_000
assert [s["prompts"] for s in progressed["usage"]["sessions"]] == [5, 1, 1, 1, 1, 1]
progress_run = progress / ".labgoblin" / "runs" / progressed["id"]
assert [read_json(progress_run / f"review-{i}.json")["stalled_reviews"] for i in range(5)] == [0, 1, 0, 1, 2]
assert read_json(progress_run / "snapshot" / "artifacts" / "review-control-3.json") == {"baseline": 4, "shifted": 6}
assert runtime.status(progress)["budget"]["remaining"] == 200
assert not ledger.rows()
stalled = root / "stalled"
runtime.initialize(stalled, replace(plain, cpus=1, memory_mb=1024, timeout_seconds=120,
                                  coach=True, max_stalled_reviews=2, max_ai_credits=300, ledger=str(ledger.path)),
                   goal="Qualify unfinished checkpoints separately from operator dependencies.")
publish_json(stalled / "fixture-provider.json", {
    "model_free": True, "root": str(stalled), "review_decisions": ["continue"] * 3,
})
checkpoint = runtime.run(stalled)
assert checkpoint["status"] == "checkpointed", checkpoint
assert checkpoint["metadata"]["provider"]["checkpoint_reason"] == "stalled_reviews"
assert runtime.status(stalled)["runs"][-1]["checkpoint_reason"] == "stalled_reviews"
assert checkpoint["usage"]["totalNanoAiu"] == 60_000_000_000
assert not ledger.rows()
before = {str(path): hash_file(path) for path in project.rglob("*")
          if path.is_file() and path.name != ".labgoblin.lock"}
observer = inspector.Inspector(project, directory=root / "inspection")
observer.approve(100, model="model-free", timeout=60)
publish_json(observer.root / "fixture-provider.json", {"model_free": True, "root": str(observer.root)})
inspected = observer.ask("Explain the retained outcome", command=[sys.executable, str(provider)])
assert inspected["status"] == "completed", inspected
assert observer.source(inspected["id"], "E2")["result"]["scope"] == result["id"]
assert observer.status()["inspection"]["budget"]["remaining"] == 90
assert runtime.status(project)["budget"]["remaining"] == 290
assert before == {str(path): hash_file(path) for path in project.rglob("*")
                  if path.is_file() and path.name != ".labgoblin.lock"}
handoff = handoffs.create(observer, result["id"], command=[sys.executable, str(provider)])
assert handoff["status"] == "completed", handoff
assert Path(handoff["report"]).is_file()
assert read_json(observer.state / "runs" / handoff["inspection_id"] / "prompt.json")["history"] == []
assert observer.source(handoff["inspection_id"], "E2")["result"]["scope"] == result["id"]
assert observer.status()["inspection"]["budget"]["remaining"] == 80
assert before == {str(path): hash_file(path) for path in project.rglob("*")
                  if path.is_file() and path.name != ".labgoblin.lock"}
evidence = Evidence(closing, runtime.project_record(closing)[2]["id"])
assert len(evidence.execution({"run": challenged["id"]})["reviews"]) == 2
assert evidence.session({"run": challenged["id"]})["events"]
server = InspectionServer(observer)
thread = threading.Thread(target=server.serve_forever, daemon=True)
thread.start()
try:
    for route in ("/", "/inspector.js", "/inspector.css", "/api/status", "/api/history"):
        with urlopen(Request(server.origin + route, headers={"Authorization": "Bearer " + server.token}), timeout=5) as response:
            assert response.status == 200 and response.read()
finally:
    server.shutdown()
    server.server_close()
    thread.join(timeout=5)
assert not ledger.rows()
atomic_json(observer.root / "fixture-provider.json", {
    "model_free": True, "root": str(observer.root),
    "idea": {"title": "Try an offset of two", "message": json.dumps({"offset": 2}),
             "sources": [{"scope": "latest", "path": "report.md"}]}})
drafted = observer.ask("Prepare my offset-of-two control as an operator idea.",
                       command=[sys.executable, str(provider)])
assert drafted["status"] == "completed", drafted
assert before == {str(path): hash_file(path) for path in project.rglob("*")
                  if path.is_file() and path.name != ".labgoblin.lock"}
draft = observer.history()["messages"][-1]["idea_drafts"][0]
published = observer.publish_idea(drafted["id"], draft["id"], draft["sha256"])
assert ideas.Inbox(project).status()["pending"] == 1
atomic_json(project / "fixture-provider.json", {"model_free": True, "root": str(project), "mode": "operator_ideas"})
with_idea = runtime.run(project, resume=True)
assert with_idea["status"] == "completed", with_idea
assert read_json(project / "artifacts" / "idea-control.json") == {"baseline": 4, "shifted": 6}
assert read_json(project / "artifacts" / "idea-source.json")["revision"] == published["revision"]
assert ideas.Inbox(project).status()["pending"] == 0
assert runtime.status(project)["budget"]["remaining"] == 280
assert observer.status()["inspection"]["budget"]["remaining"] == 70
assert not ledger.rows()
print(json.dumps({"model_free": True, "package": labgoblin.__file__, "project_id": record["id"],
                  "run_id": result["id"], "mean": read_json(metrics)["mean"], "status": result["status"],
                  "evaluation_run_id": evaluated["id"], "evaluation_status": evaluated["status"],
                  "consultation_run_id": advised["id"], "consultation_status": advised["status"],
                  "claim_review_run_id": reviewed["id"], "claim_review_status": reviewed["status"],
                  "closure_critic_run_id": critic_result["id"], "closure_critic_status": critic_result["status"],
                  "closing_run_id": challenged["id"], "closing_status": challenged["status"],
                  "progress_run_id": progressed["id"], "progress_status": progressed["status"],
                  "checkpoint_run_id": checkpoint["id"], "checkpoint_status": checkpoint["status"],
                  "inspection_run_id": inspected["id"], "inspection_status": inspected["status"],
                  "idea_draft_run_id": drafted["id"], "idea_delivery_run_id": with_idea["id"],
                  "published_idea_revision": published["revision"]}))
