# Operating the simplified researcher

## Prepare explicitly

Use Python 3.11+ in a persistent environment, an installed authenticated Copilot
CLI, and a separate research workspace. Install LabGoblin from the checkout with
`python -m pip install -e .`. The pinned Copilot SDK is a core dependency; the
harness never downloads the CLI, installs experiment dependencies or chooses a
different backend. Windows also uses pywin32 for owned Job Objects.

New initialization prepares an empty project `.venv` with the existing Python,
without pip, downloads or experiment packages. An existing isolated `.venv` is
checked and reused without modification; directory aliases, shared site-packages
and reuse of the harness's own environment are rejected. Its absolute Python path
and exact local-research authorization are recorded in `.labgoblin/project.json`.
Initialization calls no model and starts no research.

Write the operator's high-level question, intended use, relevant known context
and genuine boundaries in `research_goal.md`. With neither `--goal-file` nor an
existing goal, init supplies optional prompts for these topics, not a required
questionnaire. Replace the prompts or write a free-form brief. The untouched
scaffold is refused, including whitespace-only or line-ending changes.
Supplied briefs are copied unchanged, not expanded or semantically reviewed.
Separate known facts from assumptions and unverified prior findings.

The researcher owns and revises the scientific formulation, methods, evaluations
and sequencing in ordinary `research-notes.md`. That working plan is not operator
authority and cannot redefine the goal. Do not invent prototype/pilot
phases, method checklists or narrower completion targets while preparing a
campaign. A working component or honest partial report is an intermediate result
unless the operator explicitly requested that scope. This does not require
spending the allowance, running until the deadline or pursuing exhausted ideas.

The recorded environment authorization grants broad ordinary local scientific
work: researcher-managed dependencies, public license-compatible code/data/model downloads, local inference,
training and fine-tuning, among other appropriate techniques. This is not an
exhaustive whitelist; unlisted local methods do not need individual approval.
Explicit goal/instruction restrictions always take precedence. It does not grant
hosted model calls, paid/remote compute, additional agents, unadmitted GPUs,
private-data uploads, secrets access or changes to shared/system/harness software.

**Models in the software under test.** The researcher can build and test a
pipeline with a mock model client. A pipeline that uses a Copilot SDK agent to
classify an input is not delegating research. Asking that agent to implement
the pipeline or choose the next investigation is delegation, even through a
script. The researcher's own subagent tools remain disabled.

For live calls, record the operator's approval in the goal or project instructions:
name the service and account, permitted inputs and spending limit. Keep the
approval and allowance outside the research workspace too. Neither a signed-in
CLI nor campaign credits authorize these calls. LabGoblin does not include them
in its usage receipts or enforce their spending limit, even on the same account.
Track usage separately and keep the experiment in the owned process tree within
the execution deadline. Existing disclosure restrictions still apply.
For existing projects, check `.github/copilot-instructions.md` for older
restrictions before approving live calls. Upgrades do not rewrite that file.

Use the recorded absolute scientific Python for commands and scoring, not bare
`python` or the harness interpreter. Already-installed uv can target it with
`uv pip --python ABSOLUTE_PYTHON`; alternatively use that Python's `-m ensurepip`
and `-m pip`. No automatic uv installation is required. The owned researcher
receives `LABGOBLIN_RESEARCH_PYTHON`, `VIRTUAL_ENV` and project-local package/model
cache defaults. Preserve dependency versions/locks, model source/license/revision
and useful checkpoints in ordinary research artifacts. The `.venv` and its caches
are excluded from output snapshots.

Use `init --no-research-venv` to retain manual preparation instead. Explicitly
name any separate scientific environment and installation/download permissions in
the goal. Existing projects without the recorded authorization keep this older
policy; an upgrade or resume never creates an environment or adds permission.
The recorded authority and interpreter are frozen for each newly admitted
execution; historical prompts, receipts and running installations are unchanged.

```powershell
labgoblin init .\campaign --goal-file .\question.md --credits 1000
labgoblin run .\campaign
```

Initialization creates one campaign folder with two separate subdirectories:

```text
campaign\
  research\   Scientific files, labgoblin.toml, .venv, Git and .labgoblin
  operator\   Selectable Copilot operator profile, handoff and operational notes
```

Commands accept either the outer campaign folder or its exact research path.
Existing direct-root projects remain supported without relocation. The outer
folder has no second project identity. Conflicting project markers at both levels,
incomplete initialization and automatic child aliases are refused, not silently
redirected to another project.

Inside research, initialization makes `labgoblin.toml`, a goal if absent, short
instructions if absent, a separate `.venv` by default, and `.labgoblin` state.
Place any existing scientific files in that subdirectory first; init never moves
files from the outer folder. It preserves existing
goal/instruction content and refuses existing configuration/state. An incomplete initialization is not a valid
project. A failed environment preparation leaves its partial files for explicit
operator inspection, never overwrites an existing environment or publishes a ready
project. No model is called during initialization.

By default init also initializes Git (without a commit) or reuses the existing
containing repository. It preserves its branch, index, configuration and existing
ignore text, appending ignores for runtime state, `.venv`, inputs, caches and
common credentials. It does not exclude an entire artifact folder or configure
global Git identity. Git must already be installed; `--no-git` skips this step.
Failed preparation never publishes a ready project; partially created Git files
remain for explicit inspection, not destructive rollback.

The researcher chooses folder organization and meaningful local commits, especially
before risky edits. Prefer reverting a commit or restoring selected files while
preserving unrelated work, historical results and evaluation exposure. Notes can
reference useful versions; no fixed cadence or automatic commits/pushes are imposed.
Ignored/untracked data needs its own retention, and a local repository is not an
independent backup. Missing commit identity can be configured repository-locally.

No machine-capacity configuration is required. The first explicit run creates an
absent execution/accounting ledger; initialization and status reads do not.
Projects share hardware under normal OS scheduling, without whole-session
reservations or an idle-GPU prerequisite. Concurrent work can contend for CPU,
RAM and GPU memory; optional local limits do not guarantee capacity is available.
`machine status` reads execution claims and labels retained capacity settings
historical. Old installed executions and their reservations are left unchanged.

## Configuration

The default configuration is flat TOML:

```toml
version = 5
model = "gpt-6.1-sol"
reasoning_effort = "high"
max_ai_credits = 1000
timeout_seconds = 86400
cpus = "unlimited"
memory_mb = "unlimited"
gpus = []
coach = true
goal_review_interval_seconds = 10800
goal_review_timeout_seconds = 1800
max_stalled_reviews = 10
consultant = true
consultation_timeout_seconds = 3600
closure_critic = true
coach_model = "gpt-6-astra"
closure_critic_model = "gpt-6-astra"
advice_model = "gpt-6-astra"
claim_review_model = "gpt-6-astra"
ledger = ""
max_snapshot_bytes = 68719476736
archive_workspace = false
max_event_log_bytes = 8589934592
```

Coaching, consultations/claim review and independent closing criticism default on.
Use `init --no-coach --no-consultant` for research alone, or
`init --no-closure-critic` to keep coaching and advice without closing criticism.
Disabling either prerequisite at init also disables the default critic; explicitly
requesting `--closure-critic` without both prerequisites fails before creating files.
For an existing TOML, set `closure_critic = false` when disabling either prerequisite.
Omitted candidate settings use the new defaults at the next execution. Explicit
settings remain respected, and historical frozen records keep their old defaults;
upgrading never rewrites configuration or changes an active execution.

`model` and `reasoning_effort` are passed to Copilot; the default research profile
is `gpt-6.1-sol` / `high`. The SDK transport and ordinary researcher tools remain the
same with coaching on or off. Automatic skill discovery, extensions, MCP servers, automatic custom
instruction discovery, memory, scheduled prompts and unrestricted nested agents are disabled;
the reviewed project instructions are supplied explicitly.

### Campaign-local procedural skills

Set `extract_skills = true` (or `init --extract-skills`) to propose useful
procedures after scheduled human-review pauses. The default is off. Extraction
uses `advice_model` and the shared reasoning effort, with 3600 seconds for work
plus up to 300 seconds for cleanup. Its cost draws from the cumulative campaign
pool, not the inspector allowance; `status --json` exposes research and extraction
subtotals under `budget.by_purpose`. A valid outcome can be no useful skill.

The extractor reads retained research and works in the campaign root, writing
only proposal folders and dedicated test scratch under `.labgoblin\skills`.
It can test supporting scripts there, but cannot install packages or alter
research, environments, goals or permissions. Native same-user execution is not
an adversarial filesystem sandbox. Evidence coverage and extractor-reported
validation remain distinct from host integrity checks.

```powershell
labgoblin skills extract PROJECT --run RUN_ID --request-id REQUEST_ID
labgoblin skills list PROJECT
labgoblin skills show PROJECT --batch BATCH_ID
labgoblin skills review PROJECT --batch BATCH_ID --name SKILL --decision reject --expected none
labgoblin run PROJECT --resume --reviewed RUN_ID --skills-batch BATCH_ID
```

IDs are exact 32-character hexadecimal execution/request identities. A manual
request names a settled research execution; reuse its request ID to retrieve the
same attempt, never to purchase a retry. An explicit new ID requests a new attempt.
These commands emit JSON directly. The first review decision uses `--expected none`.
`reconcile` can retain missing scheduled intent but does not dispatch it; explicitly
invoke `skills extract --request-id ID` to dispatch an unlaunched pending request.
Read-only status/list/show never launch extraction.

At daily review, the external operator agent performs the technical review:
inspect the exact batch, skill text, supporting files and diffs, source evidence,
validation, coverage and cost. It assesses correctness and likely reuse against
context/maintenance cost, then recommends keeping eligible, rejecting,
challenging or deferring each change with reasons and concrete corrections.
The human screens that assessment and decides; manual inspection of raw skill
files is not expected. Preserve the agent's exact-batch/revision assessment in
operator notes, separate from authorized decisions. Reading a proposal does not
authorize executing its scripts, and a recommendation does not activate it.

Decisions are `eligible` (the initial default), `reject`,
`challenge`, or `defer`. Challenge requires `--feedback`; it does not buy another
extraction. Subsequent decisions require `--expected REVISION` from the last
review result. Published bytes and past decisions cannot be edited in place.

Nothing activates merely because extraction or review finished. Explicit
`--skills-batch` binds that exact batch and decision revision at admission;
concurrent changes invalidate preparation. Rejected/challenged/deferred replacements
retain their old active versions. Alternatively `--defer-skills` continues with
the current active set and explicitly defers pending attempts. A scheduled hold
still separately requires its exact `--reviewed RUN_ID`; manual extraction does
not invent or acknowledge such a hold. Failed attempts never activate.

Each later researcher gets a frozen skill index and bounded `labgoblin_skill`
reads of instructions/supporting files. Global, operator-local and arbitrary
workspace discovery stays disabled. Loading a script never runs it; deliberate
use retains ordinary research permissions. Skills are optional procedural help,
not scientific evidence, operator authority or proof of improved research.

Optional `evaluation_spec` is an absolute path to an operator-reviewed external
JSON evaluation kit. `init --evaluation-spec PATH` resolves it without executing
anything. Each new execution captures the kit; changing its source or TOML cannot
change an admitted execution. Omit the setting to keep the ordinary research path.
The [synthetic example](../examples/evaluation/README.md) documents inputs, output
validation, exact-candidate confirmation and retained regression replay.
The view-only inspector's **Paired evaluation checks** button and
`evaluations PROJECT --run RUN_ID [--check CHECK_ID] [--offset N]` read the same
qualified evidence. Neither command executes the evaluator or buys model calls.

Four model presets default to `gpt-6-astra` for fresh review sessions:

| Setting | Session selected |
|---|---|
| `coach_model` | Every stopping coach, timed goal reviewer and fresh closure adjudicator. |
| `closure_critic_model` | The host-triggered adversarial closure critic. |
| `advice_model` | A consultation with omitted purpose or `purpose="advice"`. |
| `claim_review_model` | A consultation with `purpose="claim_review"`. |

For example, customize the coach while explicitly inheriting the researcher
model for ordinary advice and claim review:

```toml
model = "gpt-6.1-sol"
reasoning_effort = "high"
coach = true
consultant = true
closure_critic = true
coach_model = "claude-opus-5.5"
closure_critic_model = "gpt-6-astra"
advice_model = "inherit"
claim_review_model = "inherit"
```

This is a configuration example, not a claim that these models are available to
every account or that mixing them improves scientific quality. In this example,
advice and claim review inherit `gpt-6.1-sol`, even when the requesting coach uses
Opus. Use `"inherit"` to follow `model`; omitting a preset selects Astra, and empty
strings are invalid. The Python configuration API also accepts `None` for inheritance,
serialized explicitly as `"inherit"` so it survives saving and reloading. The matching
initialization options are `--coach-model`, `--closure-critic-model`,
`--advice-model` and `--claim-review-model`. Setting an override does not enable
its role or create any additional session.

The common `reasoning_effort` must be supported by every enabled named model.
Inside the owned runtime, the harness checks all enabled named selections against
Copilot's catalog before the first research prompt, including vision support for
image-enabled coaches and critics. Each fresh session also verifies its applied
model/effort and restricted tool allowlist. A mismatch, unavailable selection or
unsupported capability is an explicit failure, never silent substitution or
approval of an incomplete review. Availability can still change during a long run.
Disabled roles' presets are not queried. `auto` remains Copilot-controlled routing,
not a pinned concrete model; choose explicit IDs for reproducible role assignments.
The current CLI rejects a reasoning-effort setting with `auto`.

Session identity, `model.json`, usage checkpoints and final session records retain
the requested and confirmed selection. Raw SDK usage retains any provider-reported
per-model breakdown; the selection `auto` is not evidence of which concrete model
handled each response. Attribution does not depend on the bounded event spool.
Selections are frozen with the execution, and later prompts must preserve the
same selected model/effort; a fresh adjudicator uses the configured coach model. There is no
researcher rotation. These settings do not affect the independently configured
inspector or change limits, permissions, review counts or cumulative accounting.

`max_ai_credits` is cumulative across all executions of this project. Use at least
90 credits for the default support combination, 60 for coaching-only or
consultation-only, or 30 with both disabled. `"unlimited"` explicitly
removes the cap; zero does not. The cap is post-response and therefore soft.
There are no separate coach, task or report budgets within research. The independent
inspector has its own explicit allowance; research configuration does not enable it.
Consultations are enabled by default (`init --no-consultant` disables them).
They require at least 60 remaining credits without coaching or 90 with coaching.
Review sessions share this allowance, not a separate or increased budget; they can
consume a substantial share without guaranteeing scientific validity.
Missing role flags in historical frozen format-5 records remain disabled, and
missing model presets there still inherit the historical campaign model.

`timeout_seconds` is the finite deadline for the entire owned execution, including
the persistent researcher, optional reviews, consultations, continuation and shutdown.
New configurations default to 86400 seconds (24 hours); `init --timeout SECONDS`
overrides it. Existing explicit durations are unchanged, and an omitted duration
in a historical frozen record retains 5400 seconds (90 minutes). It must
be at least 60 seconds. The final 30 seconds are reserved for bounded settlement.
Normal progress and output flooding never renew the deadline.
TOML also accepts a quoted arithmetic expression, for example
`timeout_seconds = "48 * 60 * 60"`. Numbers, parentheses and `+`, `-`, `*`, `/`
are supported, including unary signs; names, calls and other operators are not.
Expressions are limited to 256 characters and 64 syntax nodes and must remain
finite. Configuration loading resolves the expression to numeric seconds for
the frozen execution without rewriting TOML. Other numeric fields and CLI
`--timeout` remain numeric-only.

`max_stalled_reviews` defaults to 10 and must be a positive integer. It counts
consecutive follow-up stopping reviews without meaningful progress, not all
reviews in the project. The initial review establishes the baseline. The coach
compares each follow-up with the previous review and cites inspected evidence;
meaningful progress resets only this counter. Report polish, renamed questions
and inconsequential artifacts do not qualify. This is a fallible review judgment,
not a machine-certified progress metric. `init --max-stalled-reviews` sets it for
a new project; editing TOML takes effect only on a new execution.

`goal_review_interval_seconds` is a nonnegative integer, defaulting to 10800
(three hours). With coaching enabled, a fresh advisory coach can inspect the
original intended use, recent actual researcher events and ordinary evidence.
It returns one or two observations/questions, not a method prescription or stop
vote. The researcher may adopt, adapt or reject them; productive depth and staying
the course remain legitimate. No status report, commit format or separate reply
is required. Reviewers aim for about 500 words or fewer. The host rejects
advice over 8 KiB of UTF-8 text rather than delivering a partial answer.
Set `0` to disable these reviews without disabling stopping coaching.

Each timed review asks what has actually been learned and what evidence would
change the advice. It can reconsider the last successful timed review in this
execution, including whether that advice was wrong. Every fourth successful
review compares continuing the current investigation with revisiting the
strongest earlier lead the reviewer can substantiate. A reviewer noticing
diminishing returns can make that comparison sooner within the same call.
There is no automatic pivot, extra call or requirement to find a viable rival.

The reviewer sees rotating excerpts from ordinary `research-notes.md` and
`report.md` plus starting points for older events. These are **samples**, not
a complete history or a ranking of discoveries. A timed reviewer can also
browse Markdown `#` headings or search their titles in either file, then read
the relevant sections by byte offset. This helps find both an earlier finding
and a later correction without sending the entire report to the reviewer.
The excerpts remain useful for unstructured files. Reviewers should check
original results, failed controls and reasons for shelving ideas.
Missing files are fine; no new notes format or progress checklist is required.

The host checks elapsed time at an awaited pre-tool boundary, without sending
another researcher prompt, resetting its context or aborting running experiments.
Intervals coalesce rather than accumulating missed meetings. Active consultation
or paired evaluation defers a review. Each review defaults to at most thirty
minutes (`goal_review_timeout_seconds = 1800`), including shutdown, inside the
original deadline and shared research credit pool. The researcher waits at that
tool boundary until the review finishes; a larger ceiling does not require using it.
It needs enough remaining allowance for the caller response and stopping review;
unavailable advice is explicit, never a successful review. Goal reviews do not
increment or reset `max_stalled_reviews` and do not run during a closing-critique response.

New executions also receive one best-effort checkpoint reminder at a tool boundary,
up to fifteen minutes (ten percent for shorter runs) before shutdown grace begins,
even with coaching disabled. Preserve completed/partial work, useful pointers,
reasons for setting work aside and resume instructions rather than rushing every
branch to completion. A long tool or uninterrupted reasoning can delay either
notice past the deadline: delivery and saved work are not guaranteed. Neither
notice extends limits or authorizes another execution. Existing frozen executions
retain their original behavior; config edits and upgrades affect only new runs.

### Scheduled supervisor meetings

Human review meetings are separate from automatic advisory coaching. They are
off unless the following table is added to `labgoblin.toml`, for example:

```toml
[supervisor_review]
time = "09:00"
timezone = "America/Los_Angeles"
start_date = "2026-11-10"
every_days = 2
```

Use an explicit IANA timezone, `HH:MM` local time, date anchor and positive
integer day interval (`1` for daily). Windows installs the declared `tzdata`
dependency. An ambiguous autumn time occurs only once, at its first occurrence;
a nonexistent spring time moves forward to the first valid local minute.
Each new execution freezes the next strictly future appointment. Missed meetings
coalesce: a later explicit continuation chooses the next future appointment,
not a backlog of overdue meetings. Editing TOML cannot alter a running appointment.

The appointment requests a checkpoint, not a cancellation. A prompt or the next
awaited tool boundary asks the researcher to stop starting new investigations,
finish or safely checkpoint existing experiments, and retain ordinary resume
pointers. The harness waits for the response, tracked SDK tasks and their
automatic follow-up turns, and owned experimental processes to settle before
closing the execution. A successful scheduled hold returns `checkpointed` with
`checkpoint_reason = "supervisor_review"` and exit code zero; it is not scientific
completion. An idle message alone is insufficient. Unknown process/task state
cannot count as quiescence. Existing cancellation, failures, credit limits and
the hard deadline still apply and can interrupt wrap-up; no allowance is extended.
Notice delivery and useful scientific checkpoint contents are not guaranteed.

`status` and the inspector distinguish a scheduled appointment, pending request,
wrap-up/waiting work, settled `awaiting_review`, and interrupted wrap-up. No research
continues after the settled hold while the human is absent. Use the existing inspector or
an external operator session to examine results,
limitations and next questions; chat still needs its separate approved allowance.
With full archival disabled, explicitly select **Current workspace** to read
mutable files rather than treating them as a historical snapshot. Discussion does
not steer research; publish any chosen suggestion explicitly through the ideas inbox.

After review, use the exact execution ID shown by status:

```powershell
# Default (--session fresh): start a fresh conversation from retained files
labgoblin run --resume --reviewed RUN_ID

# Optional: resume the reviewed run's Copilot researcher session directly
labgoblin run --resume --reviewed RUN_ID --preserve-session
```

The acknowledgment binds that execution's settled receipt. Plain `--resume`,
a stale ID, inspector discussion or removing the schedule cannot bypass an
existing hold. Admission consumes the acknowledgment even if the new execution
later proves not started; an unarmed preparation does not. By default (`--session fresh`),
continuation starts a fresh conversation from retained files (best for pivots,
updated goals/skills, or model changes). Passing `--preserve-session` (`--session preserve`)
resumes the settled `awaiting_review` researcher conversation directly when the
researcher model is unchanged, charging only incremental credits (`totalNanoAiu`
above the reviewed session baseline). Both modes preserve cumulative credits and
apply the full configured execution timeout. The schedule neither starts research
nor grants permission for additional spending, automatic continuation or a paid review.

### Operating through a normal Copilot CLI session

The integrated **Inspector** is optional. A normal Copilot CLI session can serve
as your external operator: read status and retained evidence, discuss results,
and execute specifically authorized lifecycle commands. LabGoblin still owns
the managed researcher, process tree, deadlines and cumulative research accounting.
The operator session's own usage is not charged to LabGoblin's research pool.

New initialization creates an external operator companion by default:

```powershell
labgoblin init .\my-research
Set-Location .\my-research\operator
copilot --agent labgoblin-operator
```

The default companion is the outer campaign folder's `operator` subdirectory,
beside `research`. `init .` creates both inside the current directory.
Use `--no-operator` to create only the research subdirectory; it cannot be
combined with `--operator-dir` or `--operator-cli`.

Use `--operator-dir` to select another external location, including the parent
in an existing campaign/research layout. For an already initialized project,
`operator-init PROJECT` requires an explicit destination and never reinitializes
research:

```powershell
labgoblin operator-init .\campaign --operator-dir .\campaign\operator
Set-Location .\campaign\operator
copilot --agent labgoblin-operator
```

Both commands create `.github\agents\labgoblin-operator.agent.md` and
`labgoblin-operator.md` in the companion directory, never in
the research workspace. The handoff binds the absolute project, identity and
installed CLI; `--operator-cli PATH` overrides the console script from the
generator's Python environment. Use the campaign's dedicated executable when
it differs. If that executable is missing, generation fails explicitly; supply
its exact path or opt out at init. Generation does not initialize a ledger,
spend credits or start research. Existing companions are not relocated or
automatically regenerated.

Existing byte-identical generated files are reusable. Different content,
including customized profiles or a binding to another project, fails before
publication rather than being overwritten; retain/review it or select another
operator directory. Aliased output paths and hardlinked destination files
are refused. A publication failure removes only unchanged files created by
that attempt; concurrent edits remain. Cross-file creation is not atomic.
For a companion failure during init, no ready project identity is published.

Start a **fresh** CLI session in that directory after generating the profile, or
select it through `/agent` in a fresh session there. The profile is user-invocable
and disables automatic model invocation; it pins neither model nor permissions.
This is an ordinary shell-capable CLI role, not the Inspector's enforced
read-only tool boundary. Personal profiles with the same ID can override it.
Direct selection still loads applicable user/repository instructions: check
`/instructions`, especially if the operator directory is in another repository.
Managed LabGoblin sessions disable custom-agent/config discovery and consume
only their explicit frozen research/review guidance; they do not load this profile.

Open the operator session in the companion directory, not the research
workspace. The workspace's
`.github\copilot-instructions.md` is a scientist charter, not operator guidance;
check the session's loaded instructions and state its operator role explicitly.
Keep operator handoff notes/logs outside research. Do not overwrite that charter
or run a second scientist against the same working files.

Give the new session the absolute project and installed CLI paths, project ID,
goal/input boundaries, selected models/limits/review schedule, latest retained
operational evidence and the exact actions you authorize. Begin with
`status PROJECT`; a saved handoff is not a current liveness or accounting check.
Distinguish pending tools/experiments from idle work and partial usage from final
billing. Do not infer death from quiet logs or permission to restart from unused
credits. Use supported commands, never direct edits to ledger rows, receipts,
frozen runtimes or active scientific files. Publish chosen feedback explicitly
through `ideas publish`, not by silently editing research.

After explicit launch approval, start one controller using the selected CLI's
`run PROJECT`, with durable external logs and a detached lifetime when it must
outlive the operator session. Verify the exact execution/owner and actual
researcher activity, not merely a live wrapper. If execution already exists,
inspect ownership before any recovery/adoption action; never launch blindly.
After a scheduled hold, review the evidence and obtain continuation approval
before `run PROJECT --resume --reviewed RUN_ID`. Each continuation preserves
spending and gets a fresh conversation/full configured timeout.

Monitoring and notifications depend on the operator session or a separately
arranged watcher; a detached controller is not an OS-restart service. No automatic
retry, top-up, accounting estimate, paid inspector/report or recurring monitoring
is implied. If separately authorized remote jobs exist, retain/reconcile exact
remote IDs: local shutdown or a review hold does not prove remote quiescence.

### Local resources and retention

`cpus` and `memory_mb` accept a positive integer or `"unlimited"` independently.
Existing numeric settings retain their limits. With no limit, the harness adds
no affinity, thread-count hint or RAM cap. Finite limits cover the owned
provider/experiment process tree, not unrelated applications. On Windows, a
Job Object applies CPU affinity and aggregate committed-memory limits before
the suspended payload resumes. CPU affinity is not a percentage throttle or an
exclusive core reservation. On Linux, affinity and monitored process-session RSS
are used; RSS monitoring is not a kernel-hard memory quota. Linux requires pidfd
support for identity-safe shutdown. Ownership and tree cleanup remain mandatory
even without CPU/RAM caps.

CUDA-visible GPU UUIDs must be explicitly configured and visible, but may already
be in use. The harness does not reserve GPUs or cap VRAM/utilization. Visibility
is a cooperative environment restriction, not a hostile-code isolation boundary.
An empty `gpus` list keeps CUDA devices hidden. GPU permission never implies
permission for hosted/remote compute or additional model services.

`ledger = ""` selects the normal local machine ledger, or the explicit
`LABGOBLIN_RESOURCE_DB` override. The first run records its exact path and
identity. Subsequent runs refuse a different ledger; accounting cannot be reset
by changing this setting.

Full-workspace archival is opt-in: `init --archive-workspace` or
`archive_workspace = true`. `max_snapshot_bytes` defaults to 64 GiB and also
bounds exact evaluation captures when full archival is off. The archive has a 100,000-entry
bound and requires 512 MiB of free-space headroom per copied file. These are soft
storage safeguards, not a filesystem quota.

**Every configuration edit requires a new execution.** A running worker consumes
its frozen snapshot, not current TOML. `status` reports the loaded budget and
separately displays candidate configuration or a candidate parse error.

## Research files

The goal and short charter are supplied once to an ordinary, persistent SDK
conversation. Use normal code, foreground experiments and artifacts; no research
publication CLI exists. The researcher chooses an investigation, carries it out,
examines the evidence and uses it to choose the next useful investigation. It
continues without asking whether to keep going while consequential feasible work
remains. It maintains `research-notes.md` and `report.md` at meaningful checkpoints,
retains failures and negative evidence, and puts important results in `artifacts`.
Reports, working tools and answered reviewer objections are not automatic endpoints.

The notes also retain promising untried ideas and reasons remaining leads cannot
usefully proceed. Stopping requires the original goal's evidence requirements
to be met or credible feasible avenues to be exhausted for supported reasons;
an honest bounded negative report alone is not enough. Exhausted avenues remain
unresolved, and hard spending, deadline and permission limits still take precedence.

With coaching enabled, initial acceptance is provisional. The first
researcher follow-up supplies either the coach's concrete question or a neutral
closing challenge grounded in the original goal, failed controls and strongest
remaining lead. The researcher may investigate or justify stopping without
inventing extra work; the next coach reviews the updated answer and evidence.
Later reviews can accept or request further useful work in the same conversation.
There is no additional neutral challenge, even after a progress-counter reset.
A genuine operator
dependency stops immediately, and insufficient time or credits preserves an
incomplete execution rather than turning provisional approval into completion.
Neither a partial checkpoint near the deadline nor a completed execution proves
scientific exhaustion. No automatic new execution is started.

Reaching the stalled-review ceiling yields `checkpointed`. A coach may request
that outcome earlier for clear repetition after at least two consecutive
no-progress follow-ups, or during the final 60 seconds before the absolute
deadline, including the 30-second shutdown reserve. The host validates these
boundaries; it does not infer an expired deadline from researcher prose.
Checkpoint reasons and the remaining uncertainty are retained. The ceiling is
not a requirement to perform ten reviews or spend unused credits.

New executions always include the installed package's current research charter;
different project instructions are appended as project-specific guidance.
Initialization and package upgrades do not overwrite existing instruction files.
Review the goal and project instructions when adopting changed guidance, preserving
human-authored constraints and old execution snapshots. Already-admitted work
keeps its frozen instructions and coach code.

Large source datasets belong in read-only `inputs` or outside the workspace.
They are intentionally not copied into every result snapshot. Pin important input
identities and reproducible commands in the scientific report. The harness does
not certify dataset provenance or reconstruct overwritten intermediate results.

When requested, the final workspace snapshot excludes `.git`, `.labgoblin`, its lock,
environments, Python/pytest caches, `node_modules`, `inputs`, common credential
paths (such as `.ssh`, `.aws`, `.copilot` and `.env*`), links and special files.
Name exclusions are case-insensitive; they are not a general secret scanner.
The manifest explicitly lists exclusions and hashes every retained regular
file. A growing/changed file, exhausted limit or copy failure is an explicit
archive error, not a truncated success. Its separate receipt metadata and `status`
entry report failure without replacing the research status/reason or final usage.
Disabling archival skips the whole-workspace traversal/copy; it does not disable
exact evaluation captures, logs, receipts or independent reporter source captures.
Old immutable archives remain readable alongside editable working files.
Without a qualified archive, historical file inspection reports the coverage gap;
Git history is not automatically imported as captured research evidence.

## Run, stop and continue

```powershell
labgoblin status .\research
labgoblin stop .\research
labgoblin reconcile .\research
labgoblin run .\research --resume
```

`run` blocks until the execution settles. Its worker is independently supervised;
abrupt controller death does not kill admitted research or extend its deadline.
Calling `run` while that worker is active adopts it. It does not start another
conversation or grant. Only one controller/accounting editor owns a project.

Ctrl+C requests cancellation; `stop` can do the same from another terminal.
Provider abortion and final usage capture receive bounded time before the owned
tree is retired. Inspect the resulting receipt rather than assuming cancellation
was instantaneous or free.

After a settled execution, `run --resume` explicitly starts another conversation
from retained notes/files. It uses the current configuration and remaining
cumulative budget. It does not secretly restore a killed SDK process, replay
uncertain work or retry a quota-exhausted session at a smaller allowance.

`reconcile` does not need readable current TOML. It can consume an existing
matching receipt or recover an exactly dead owner with proven tree quiescence.
Before a supervisor claim, an exactly dead launcher can be fenced as not started.
A racing claim prevents that recovery. Unknown liveness keeps the reservation.
Neither `status` nor `machine status` performs recovery.

Completion means the provider loop and required finalization finished, not that an
optional full archive succeeded. Primary stopping reasons are preserved separately
from settlement errors; shutdown records identify abort, idle wait, metrics,
disconnect and runtime-stop failures, with bounded tracebacks. They survive a
filled event-log allowance, but storage/OS failures can still prevent publication.
Missing final billing remains unknown and blocks capped admission. A coach's
acceptance is a stopping assessment, not scientific certification. `checkpointed`
means unfinished work at an operational boundary, with `checkpoint_reason` exposed
in status. `needs_operator` instead requires the exact human question, dependency
kind (permission, input or scope), and an explanation of why useful work cannot
proceed within the existing scope. Choosing methods or asking whether unfinished
research should continue is not by itself an operator dependency.
`needs_operator`,
`review_unavailable`, `budget_exhausted`, cancellation, timeout and operational
failure remain distinct in the retained result/receipt.

## Optional research consultation

`consultant = true` supplies
`labgoblin_consult(question, evidence_paths=[], purpose="advice")`
to the ordinary researcher and, when enabled, the stopping coach. It authorizes
a fresh, synchronous read-only adviser, not arbitrary delegation. Its model is
selected by purpose from `advice_model` or `claim_review_model`, falling back to
the campaign `model`, not the caller's override. It retains the common
`reasoning_effort` and stays in the existing owned process tree.

Ask a concrete question about literature, an assumption or a materially different
approach. The host supplies the frozen original goal and scope instructions.
Questions are limited to 4096 UTF-8 bytes and eight ordinary evidence paths.
The initial context includes the first 8 KiB of each selected file; omitted
content has a paging pointer, not a claim of complete inspection.

The adviser has only bounded workspace read/list tools and Copilot's built-in
`web_fetch`. Public bibliographic discovery can use Crossref's metadata API,
followed by primary publisher/arXiv HTML. This is not a general search service
or PDF reader. Access failures, incomplete extraction and unverified leads must
remain explicit. Public queries may contain scientific concepts, never private
dataset contents or secrets. Native execution and content-disclosure rules are
trusted policy, not a hostile-agent sandbox or general secret detector.

Calls are one at a time, without a background queue or recursion. Each ordinary
advice or claim-review call defaults to at most 60 minutes including shutdown
(`consultation_timeout_seconds = 3600`),
128 evidence reads, 16 KiB text pages (16384 characters for web pages), and a
16 KiB final brief. The original execution
deadline and cancellation always take precedence. The researcher retains its
ordinary coding tools; neither the adviser nor coach receives a shell.
The time limit is a ceiling, not a target duration. Existing executions retain
their frozen adviser policy; the longer limit requires an updated runtime for
a new execution.

`init --consultation-timeout` and `init --goal-review-timeout` set these ceilings
in seconds for a new project. Both fields accept finite numeric seconds (at least
60, including shutdown) or arithmetic expressions in TOML, such as `"60 * 60"`.
Editing them requires a new execution; omitted fields in old frozen records
retain the historical 30-minute consultation and 15-minute goal-review limits.
New candidate configurations with omitted fields use the longer defaults.
These settings do not change the campaign timeout, credit pool, check-in cadence,
closing critic's two-hour ceiling or SDK/final-billing timeouts.

There is no separate adviser credit quota. While the caller is blocked on its
owned consultation tool, the harness reduces its cumulative ceiling to observed
spending plus the provider's 30-credit minimum for a response. Only after that
update succeeds can the adviser receive the remaining campaign allowance,
excluding protected stopping-review funds. Final adviser spending is counted
before unused funds are returned to the caller and its tool result is released.
An unlimited campaign imposes no adviser credit cap.

If the shared balance cannot fund both adviser and caller response, the tool
explicitly declines without starting another session. A failed limit transfer,
unknown final spending or overshoot into protected campaign headroom blocks
further inference; unused credits do not excuse uncertain accounting. Unspent
project credits and all actual spending persist across explicit resumes.

Exact requests, inspected pages, web results, answers and usage are retained
under the execution's `sessions/consult-N` directory. Successful readable briefs
are also published under `artifacts/consultations` and included when full-workspace
archival is enabled. The original session records survive independently of that
optional copy. Tool-call replay does not purchase the same consultation twice.
Coach-requested consultation artifact paths accompany any researcher follow-up.
The researcher alone chooses what to adopt and updates `research-notes.md`;
advice is neither an independent validation nor a binding instruction.

### Targeted scientific review before stopping

With both `coach = true` and `consultant = true`, the closing guidance asks the
coach to identify a consequential claim on which stopping depends. When that
claim lacks adequate independent support or has an important unchecked assumption,
the coach requests `purpose="claim_review"` through the same consultation tool.
The question must state the exact claim, scope and decision relevance; at least
one ordinary evidence path is required. The researcher can also request this
mode during ordinary work.

The fresh adviser checks assumptions, quantifiers, primary evidence and possible
counterexamples rather than endorsing the report. Its brief separates supported
steps, gaps, attempted objections and unverified coverage, with a discriminating
check when useful. It has no shell or experiment capability. Neither another
model's agreement nor a successful consultation is scientific certification.

Completed briefs include their purpose and content digest. Coaches receive this
execution's brief index so they can inspect applicable prior reviews rather than
repeat an unchanged question; older executions' artifacts remain browsable.
Stopping records link consultations completed by
that coach, and the same researcher's follow-up receives the artifact pointers
and instructions to address material objections. Ordinary artifact copies can
change; the retained request, response and digest preserve what was delivered.
Reuse requires checking that the reviewed claim, assumptions and evidence still
apply; the host does not automatically certify semantic freshness.

Selection and scientific judgment are model-guided, not a deterministic proof
checker or a mandatory additional call on every stop. The host does enforce
request shape, the read-only tool boundary, settling an active consultation before
recording a stopping decision, ownership and existing accounting. No new budget,
review loop or automatic restart is introduced by a claim-review request. With the
consultant disabled, no adviser is invoked. Failed or inconclusive reviews remain
explicit limitations, not approval or a new `needs_operator` escape hatch.

Invalid requests and settled adviser failures return explicit tool errors.
Missing final adviser usage blocks further inference and leaves total usage
unknown, not zero. A failed consultation or unsuccessful literature lookup is
not evidence that all scientific avenues have been exhausted.

### Adversarial closure criticism

`closure_critic = true` requires both `coach = true` and `consultant = true`.
It defaults on when both prerequisites are enabled; use `init --no-closure-critic`
or explicit `closure_critic = false` to disable it. Missing flags in old frozen
format-5 records remain off. Configuration changes require a new execution;
resuming preserves cumulative spending and the completed execution's evidence.

The initial neutral challenge and ordinary coach continuations are unchanged.
When a later coach proposes final acceptance, the host retains that proposal
and starts a fresh adviser with a different mandate: find the strongest
substantiated reason to continue toward the original goal, not help defend the
researcher's stopping case. The critic receives the original goal, scope,
researcher's response and actual remaining time/resources, not the preliminary
coach verdict. It can browse notes, artifacts and prior briefs. No compelling
objection is a legitimate limited result; speculation is not compulsory work.

The proposing coach closes without adjudicating its own proposal. The full
retained critique goes directly to the persistent researcher for one closing
response. The researcher chooses an investigation, correction, evidence-based
rebuttal or genuine limitation, and applies any required report changes.
A fresh read-only adjudicator then receives the original goal, critique, updated
response and evidence tools, but not the proposing coach's approval. It uses
`coach_model`; there is no additional model-selection setting or consultation loop.

Its required `critique_response` addresses the strongest objection, consequence
for the original goal, and inspected evidence supporting continuation or dismissal.
It must explicitly list `required_corrections`; `accept` rejects a nonempty list.
Outstanding required changes need `continue` and a concrete correction request.
The judge must inspect the actual report, not accept a promise of later edits.
This is a declared obligation check, not automated understanding of every claim.
Narrowing a report or deciding against product release does not automatically
justify stopping on an unmet goal. Progress is assessed once against the previous
review, including intervening research and the closing response, not critic prose.
There is no critic veto, repeated critic/judge debate inside this decision, or
automatic restart. A later researcher stopping proposal may receive a fresh
challenge; both roles should inspect prior briefs rather than repeat answered
objections. Semantic freshness and scientific judgment remain fallible.

Critic and enabled coaches also have `labgoblin_read_image(path)`: PNG/JPEG
files each at most 4 MiB, 16 million pixels and 16384 pixels
per dimension. Exact bytes and hashes are retained before SDK image delivery.
SVG/HTML, external paths, credentials and runtime state are rejected. Existing
ordinary advisers remain text-only. Image viewing is not numerical reproduction.
Coaches retain their 128-read/eight-image count limits. The critic has no
read-count or image-count cap; each evidence record remains size-bounded.

Closing-phase allocation requires a verified settled/idle boundary.
The critic can use the unspent pool except a provider-minimum allowance
each for the researcher response and fresh adjudicator; these cannot be dropped
to make an otherwise unaffordable critique start.
It has no separate credit cap, including in an unlimited project. The finite
coach's cumulative limit is reduced before funding the critic. After settled
criticism and proposer shutdown, unused funds go to the researcher response,
then the fresh adjudicator. Ordinary consultation transfers use the exact blocked
tool boundary described above, not an arbitrary waiting session. No concurrent
spending commitments overlap, and all prior spending remains counted.

The critic gets at most two hours including shutdown, with ten minutes retained
for the researcher response and another ten for fresh adjudication inside the
original campaign deadline. The researcher can use more remaining time, but its
closing response must end before the final ten-minute adjudication reserve.
The host retains these timing facts in its request records but does not insert
routine countdowns in critic prompts or evidence responses.
The coach has no separate time cap.
The two-hour limit is a ceiling, not a target duration. At least 60 seconds must
remain for starting the critic itself. These are operational safeguards, not
task-cost predictions or a guarantee the review can finish. Insufficient time
or funds, failed criticism, response or adjudication produces an explicit
incomplete outcome, not completion. Unknown spend and overlapping soft overshoot stop inference;
cancellation, quota and genuine operator dependencies retain their usual outcomes.

Inspect `review-N-proposal.json`, `sessions/consult-N/request.json`,
`response.json`, retained evidence, the coach's `closure-allocation.json`,
`closure-settlement.json`, revision-qualified `allowance-*.json` records and
`closure/N/{request,submitted,response}.json`, its exact `prompt.txt`,
`sessions/adjudicator-N/closure-adjudication.json`, and final `review-N.json`.
These distinguish a proposal, actual criticism, attempted/submitted/settled
researcher response and a fresh adjudicated outcome. No source, receipt or
scientific conclusion from an earlier execution is rewritten.

## Campaign chat and research inspection

`labgoblin inspect PROJECT --open` starts a small loopback browser interface.
It shows harness-computed execution state and spending, ordinary text files,
bounded search, PNG/JPEG images, the original frozen goal, stopping reviews and
qualified public session excerpts. Opening, refreshing, browsing and loading
retained conversation never call a model. A completed execution defaults to its
retained snapshot if available; otherwise it reports unavailable historical
coverage. Select **Working files** explicitly to inspect current mutable files.
For an active execution, the latest source is the mutable workspace.

To ask questions, supply an explicit model and a **separate finite cumulative**
soft cap of at least 30 credits:

```powershell
labgoblin inspect .\research --open --credits 100 --model MODEL_ID --reasoning-effort medium --timeout 300
```

Replace `MODEL_ID` with an installed/enabled Copilot model. `auto` is rejected
because it does not support the selected reasoning effort. These options do not
edit research TOML or change the researcher's model. Repeating `--credits 100`
preserves prior inspection spending; increasing it is an explicit top-up of the
cumulative ceiling. Omitting `--credits` always starts view-only, even if an old
approval exists. Submitting a question authorizes that one call. Background
reporting requires the separate `run --handoff` opt-in described below; opening
the inspector never starts summaries or model polling.

### Indexed logs and dated terminal handoffs

New research sessions retain original SDK events in 8-MiB segments, defaulting to
8 GiB per session including navigation indexes. Set `max_event_log_bytes` in TOML
or `init --max-event-log-bytes` to a positive byte budget up to 64 GiB.
New inspection approvals use the same default; existing approved/frozen profiles
retain their recorded policy. Disk headroom is best-effort, not a reservation:
the writer checks for 512 MiB free beyond log bytes at most every 8 MiB or five
seconds of writing. Low space or total-cap exhaustion stops bulk retention, not
usage observation or cancellation. Original logs are never evicted.
Events over 1 MiB are explicitly omitted;
later ordinary events can still be retained. Total-cap exhaustion leaves an
explicit missing tail, not an apparently complete history. Sequence, prompt,
timestamp and tool-call metadata locate original bytes. The browser supports
prompt/type/tool filters and full-event paging; older unindexed logs retain their
byte-based reader and cannot gain missing historical events retroactively.
Navigation fields are capped at 128 characters and marked when shortened;
longer identifiers require unfiltered inspection of original event bytes.

After authorizing inspection with `inspect --credits ... --model ...`, close the
browser if it is not needed, then select automatic reporting for each execution:

```powershell
labgoblin run .\research --handoff
labgoblin run .\research --resume --handoff
labgoblin handoffs .\research
labgoblin handoff .\research --run EXACT_TERMINAL_RUN_ID
```

`--handoff` freezes the existing inspection approval and requests one report
after the research worker has captured and settled its terminal receipt.
The fresh reporter shares the separate cumulative inspection pool with chat;
it has no new allowance, prior chat, researcher attachment or idea-drafting tool.
Only that exact run's frozen goal, captured session/review/evaluation evidence and
any qualified immutable archive are accessible. Missing archives are explicit
limitations, not reporting failures by themselves. Later mutable files cannot enter the report.
The existing inspection model, finite deadline and evidence bounds apply.

The research command can return before reporting finishes. Refresh the inspector
or use `handoffs` for the chronological index. Reports contain separately labeled
host facts and model interpretation, captured citations and a dated local HTML file.
They live under the external inspection directory's `.labgoblin\handoffs`, not
in the research workspace. Each restart adds another execution entry; old reports
and original research receipts never change. Reading history does not call a model.

Insufficient inspection funds, failed local admission, changed approval, missing evidence,
unknown spending and report failures remain explicit. They never turn research
success into failure or restart research. There is no automatic retry; repeated
requests for an attempted run return its retained result. If a crash prevented
any attempt, the explicit `handoff --run` command can request the missing report.
Reconciliation/status reads never start reports. Historical or interrupted logs
may be incomplete, and a reporter's interpretation is not scientific validation.

### Chat evidence and permissions

Each question creates one fresh empty-mode SDK session with curated status,
execution, file/list/search, image, session-event and operator-inbox tools.
One additional tool can prepare an idea draft outside research; it cannot publish.
There is no shell, general filesystem, web, research editing/control or
session-attachment capability. Up to eight recent exchanges (32 KiB combined) provide conversational
context; omitted history is reported. Each answer refreshes evidence rather than
treating earlier answers as current fact. Clicking an `[E...]` button opens the
exact captured source and, for images, an inline preview. Source IDs are local
to their answer and become available after the inspection settles, never while
their files are being written. Completed captures are verified against their
receipt; interrupted captures without that binding are explicitly unverified.
Statements remain explanations, not independent scientific
certification or verified causal assessments.

Inspection history, approval records, owned session logs and source captures
are outside research: `%LOCALAPPDATA%\labgoblin\inspections\PROJECT_ID` on
Windows, or `~/.local/state/labgoblin/inspections/PROJECT_ID` on Linux.
The printed location is authoritative. They are not injected into researcher
context or research snapshots. Only explicitly published idea files and their
attribution cross into the research workspace. The deterministic inspection owner shares the
project's execution ledger but not its research credit pool. Inspection keeps
local limits of one CPU and 1024 MiB, without reserving them or interrupting research.
Each question has a finite deadline, at least 60 seconds,
including shutdown. The default is five minutes.

Use the exact printed `http://127.0.0.1:PORT/#TOKEN` URL. The token stays in the
browser tab's session storage after the fragment is removed, so refresh works.
Do not publish it or expose the port through a proxy. Cross-origin requests
are refused; untrusted HTML/Markdown is shown as text, never executed.
Only bounded PNG/JPEG images are rendered, not SVG or research-generated HTML.
The inspector excludes inputs, runtime directories, environments and common
credential names; these exclusions are not a general secret scanner. A question
may send its selected ordinary evidence to Copilot under the operator's normal
data-sharing policy. Browsing alone keeps that evidence local.

Evidence limits are explicit: 16-KiB text pages from ordinary files up to 8 MiB
(published idea files support streaming reads up to 512 MiB); images
up to 4 MiB/16 million pixels; 128 reads/eight images per answer. Literal search
scans at most 64 files/2 MiB per page and retains 32 hits. Narrow a directory
with more than 10,000 entries. No-match or truncated search is not absence;
oversized files are reported as skipped. Session pages select up to 30 public
message/tool events from a bounded scan, not private reasoning. Final usage
records expose retained-event truncation when known. Live file pages reject
changed hashes rather than combine incompatible versions.

Cancel stops only this server's current answer. Ctrl+C also requests owned
answer cancellation and waits up to 45 seconds; it never stops research. If
settlement remains unresolved, the server exits with an explicit error while
the independent worker's deadline and reservation remain. Abrupt inspector
death also leaves that worker under the original deadline. After it settles, or when its
owner is proven dead, explicitly recover only inspection with:

```powershell
labgoblin reconcile .\research --inspection
labgoblin record-usage .\research --inspection --run INSPECTION_RUN_ID --credits 42.5 --reason "Recovered final metrics; source: ..." --confirm PROJECT_ID
```

The second command is needed only for missing final usage, with genuine attributed
evidence; add `--estimate` only for a deliberately approved audited estimate.
Unknown bills block new questions even after a cap increase. Partial lower bounds,
estimates and reported spending remain distinct; original receipts survive.
Recovery and accounting controls are operator CLI actions, not browser/model tools.

### Sending ideas through the same chat

Ask the inspector to prepare an idea, discuss/revise its proposal, then open
**Review idea draft**. The preview shows exact text, attachment identities and
source provenance. Attachment buttons read the captured copies, not whatever the
original file contains later. **Publish idea** is a separate authenticated human
action; a model cannot call it. Until then nothing enters research. Each question
can prepare eight drafts, each with 64 KiB of text and sixteen selected evidence
files. Attach large documents instead of asking the model to reproduce them.
The ordinary evidence exclusions also apply to draft attachments.

Publication itself spends no model credits. The CLI provides the same publication
contract for files you authored or explicitly selected outside the chat's narrower
evidence scope:

```powershell
labgoblin ideas publish .\research --id material-lead --title "An alternative mapping control" --file .\ideas_inbox\drafts\material-lead.md --attachment .\supporting-analysis.md
labgoblin ideas status .\research
labgoblin ideas publish .\research --id material-lead --base CURRENT_REVISION --title "An alternative mapping control" --file .\ideas_inbox\drafts\material-lead.md
```

The draft path is your choice; create/edit it normally. `--sha256 HASH` optionally
requires the reviewed primary-file bytes. Updates must name the current revision;
stale updates fail rather than overwrite another publication. Repeating the same
publication is idempotent. The inbox supports 128 idea identities, with 128 files
and 512 MiB total per revision. Selected files are streamed, hashed and checked
for concurrent changes. Published copies live under
`ideas_inbox\published\ID\REVISION`; never edit those copies. Draft changes do not
republish themselves. Failed captures/index commits are not admitted publications.

New-runtime executions deliver pending revisions to the same researcher at
startup and stopping boundaries, including runs without a coach. Only a short
notice and a captured index path enter its prompt. The researcher reads files as
needed and explains investigation, prior coverage, rejection or deferral in its
normal answer/notes. The coach and closure critic get the same file/reply pointers.
There is no compulsory experiment or structured scientific acceptance schema.

**Pending** includes every revision without a retained reply. **Prepared** means a
notice was captured; **submitted** means its SDK send returned, not proof that the
model read every file. **Responded** requires the exact researcher prompt to
settle and return successfully, with a retained reply. It does not certify that
the idea was investigated or correct. Interrupted/quota-exhausted responses stay
pending. Delivery indexes and replies remain under `ideas_inbox\deliveries`.
One execution permits at most 1024 delivery batches; exhaustion is explicit.

Publication and final closure share a short, separate lock. An idea published
before the closure cutoff must be returned to the researcher before discretionary
completion; an arrival during critic/adjudication cannot hide behind an earlier
acceptance. A post-cutoff publication remains pending for a later explicitly
authorized execution. Hard stops and genuine operator dependencies still take
precedence. Neither publication nor prose resets spending, time or stalled-review
counters. Existing frozen executions do not gain this capability retroactively;
deploy and explicitly resume to use it. Native processes remain trusted, not
filesystem-sandboxed; captured hashes detect changes rather than physically
preventing an operator or shell-capable researcher from modifying files.

## Missing credit usage

Accounting uses integer nano-units: one credit is `1,000,000,000 totalNanoAiu`.
Partial checkpoints are lower bounds. They cannot authorize another run when the
final bill is unknown, including after an apparently successful experiment.

If the operator obtains a final, attributable total, append it without altering
the original receipt:

```powershell
labgoblin record-usage .\research --run RUN_ID --credits 42.5 --reason "Recovered final provider metrics; source: ..." --confirm PROJECT_ID
```

When final usage cannot be recovered, a deliberate audited estimate is separate:

```powershell
labgoblin record-usage .\research --run RUN_ID --credits 60 --estimate --reason "Explicit upper estimate; evidence: ..." --confirm PROJECT_ID
```

An estimate cannot be below already observed usage. It counts against the cap,
stays labeled as estimated, and never becomes reported spend. Later final usage
may supersede it by appending evidence; conflicting final records are rejected.
These commands only apply to exact quiescent executions with missing usage.

## Existing installations and removed features

Old campaign databases and formats are rejected, not migrated. Retain the
compatible legacy installation for their status/recovery. Do not edit their
envelopes, receipts or installed frozen helpers to make the new executable read
them. Moving/cloning project state is not supported as a way to reset identity.

The shared machine ledger retains version 3. New executions use a compatible
v3 exchange envelope/receipt containing the new private execution record, so
legacy installed readers can still observe pending reservations. The new runtime
does not reevaluate another runtime's eligibility, parse its campaign database
or release its grants.

Managed WSL/Docker execution, Claude, assisted initialization, the dashboard and
observer, scientific publications, handoffs, delegated scopes, memos, generations,
scheduled reflection/compaction and separate final-analysis/report agents are
not part of this replacement. There are no old command aliases.
