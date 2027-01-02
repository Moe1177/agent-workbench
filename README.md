# Agent Workbench

Local tools for Claude Code, Codex and T3 Code. Review a Git diff, test whether a suite catches faults, keep source-linked decisions across sessions and steer T3 threads from a local dashboard.

## Quick start

Use Python 3.11+, Node.js 22+ with npm, and Git. The dashboard opens in Edge or Chrome and needs a compatible local T3 installation. The code checks work without T3.

```sh
git clone https://github.com/Moe1177/agent-workbench.git
cd agent-workbench
python install.py --instructions
python "$HOME/.ai-workflow/dashboard.py"
```

The installer stages a clean copy in your home directory and checks Vitest before installing. Omit --instructions to leave agent instructions alone. Existing instruction files are preserved. Merge [the defaults](templates/defaults.md) yourself when needed. The installer refuses an existing ~/.ai-workflow. For upgrades back up that directory, compare changed tools, retain local reports and decisions, and run npm ci --ignore-scripts --include=optional in lab after updating its lockfile. The tools never install Git hooks.

## Review a change

From the target repository run

```sh
python "$HOME/.ai-workflow/quality.py"
python "$HOME/.ai-workflow/quality.py" origin/main
python "$HOME/.ai-workflow/quality.py" --mutate src/total.ts src/total.test.ts
```

The default base is HEAD. The check includes the combined working tree and nonignored new JS, TS and Python files. It reports changed call sites, dependency edges and substantial duplicate bodies. Existing code provides context. Run project-native tests, type checks and lint too.

- Domain code must stay independent of application, UI and adapter code. Application code cannot depend on UI or adapters. UI and adapters cannot import each other. Use a composition root to connect them. Transitive checks begin at changed imports.
- The checker detects cycles through resolved static imports, re-exports and literal dynamic imports. It skips explicit TS type-only imports. It uses local tsconfig or jsconfig resolution and common Python imports. Computed imports, runtime aliases, generated sources and package-specific loaders can escape detection.
- Known network, storage and external clients belong at reviewed boundaries. Function-body matching ignores formatting and comments. It does not infer semantic equivalence. Common directory names and API names are heuristics.
- Direct effects, product timers, debug statements, restricted tests, suppressions and narration are flagged. Keep narrow license, public API and external-reference exceptions. JS test files can use timers. Python comment checks use tokenize.
- Change directory conventions in a repository-root .agent-architecture.json. Fields replace individual layer or dependency lists. Clients extend the built-in list. A directory rule matches a segment, nearest directory first. Next.js app/api and pages/api paths are treated as adapters when api is in the adapter list.

```json
{
  "layers": {"domain": ["domain", "business"], "adapter": ["io", "integrations"]},
  "forbid": {"domain": ["ui", "application", "adapter"]},
  "clients": ["example-sdk"]
}
```

A local reviewed exception can go in ai-workflow/lint-allow.json under the Git common directory, for example {"src/io/clock.ts":{"timer":"Owns cancellation and cleanup"}}. Use exact repository-relative paths and a nonempty reason. Architecture keys are boundary, integration, side-effect, duplicate and cycle. A file exception applies to the whole rule in that file.

Mutation mode supports self-contained TypeScript modules with a Vitest test file and simple @ imports. It runs trusted code in temporary copies, not a security sandbox. The project setup and full dependency graph are not loaded. A finding or survivor exits 1. Incomplete mutation runs exit 2. Review survivors for equivalent behavior. Reports stay in lab. Check summaries in local/checks.jsonl contain project folder name, timestamp, counts and pass status.

## Project memory

```sh
python "$HOME/.ai-workflow/memory.py"
python "$HOME/.ai-workflow/memory.py" build --save package.json "Use the pinned toolchain to match CI"
python "$HOME/.ai-workflow/memory.py" build
```

Each topic has one current decision. A changed or missing source hides stale advice. Local worktrees share the Git common directory. Separate clones are independent. Never store secrets or rely on a digest as proof of correctness.

## Reproduce and review before pushing

Show expected and observed behavior on the original revision. Minimize the failing case, trace the cause and replay it after the fix. If reproduction is unsafe or blocked, document the risk and missing evidence. Reviewers follow the same rule.

Ask an independent provider to review the outgoing diff against the request and test evidence. For example, have Anthropic review OpenAI work or Google review Anthropic work. Fix verified blockers and request fresh review for any new head. Hold the push if independent approval is unavailable.

The defaults apply across projects. For local enforcement run the following in each trusted repository where desired. The installer refuses to overwrite a hook or custom hooks path. With existing hooks, integrate the check subcommand yourself, forwarding the original pre-push stdin to each consumer.

```sh
python "$HOME/.ai-workflow/review_gate.py" install-hook
# After actual approval, use the full reviewed commit IDs and a local review reference
python "$HOME/.ai-workflow/review_gate.py" record --base BASE_SHA --head HEAD_SHA --author openai --reviewer anthropic --evidence REVIEW_REFERENCE --approved
```

Use provider organizations, not model names. The receipt in the Git common directory under ai-workflow/reviews is a local attestation. Provider identity and approval rely on truthful recording. The hook checks each outgoing object against its current remote base. For new refs use NEW and review the content being introduced. For annotated tags review the tag message and target, then supply the tag object ID from git rev-parse refs/tags/TAG. Deletions are exempt. Local hooks can be bypassed and are no substitute for server policy. To uninstall, remove only the pre-push file created by this installer.

Limit the review loop, so it ends with a decision instead of another finding. Log each review that finds blockers, one slug per blocker and the same slug for the same cause:

```sh
python "$HOME/.ai-workflow/review_gate.py" round --reviewer openai --cause stale-cache
python "$HOME/.ai-workflow/review_gate.py" rounds
# After two blocking rounds it prints STOP. Ask the user, then record their words
python "$HOME/.ai-workflow/review_gate.py" decide --quote "one more round"
# Only when the user chooses to go on without approval
python "$HOME/.ai-workflow/review_gate.py" waive --base BASE_SHA --head HEAD_SHA --author anthropic --quote "merge it" --follow-up ISSUE_LINK
```

A decision allows one more round. An approval starts the count again for the branches that end at the approved commit. The push check accepts a waiver and prints that the review was waived. Counts depend on logging each round truthfully.

## Agent health

Open **Threads**, then **Run health**, or run `python "$HOME/.ai-workflow/agent_health.py"` for a read-only list of live runs and flagged latest runs ending within 30 days, limited to unarchived threads. Add `--check` for live alerts only. Exit codes are 0 for clear, 1 for alerts and 2 for unavailable data. Output includes local thread titles and IDs. Keep it private.

- A live delegate can be flagged when its launching run was cancelled, interrupted, rolled back or failed, or its parent was deleted. Normal completion may be intentional. Only the first delegate run is checked against the launch record. A resumed run may have been started independently. Missing links leave parent state unknown.
- After ten minutes, a known wait tool covering at least 95% of elapsed time triggers **Mostly waiting**. Overlapping work and child or input spans are excluded from wait time. **Sparse activity** marks a single gap covering at least 95% of a run with events. **Quiet now** means ten minutes without a visible signal on a running thread.
- These are timing hints. Long commands, hidden activity, missing timestamps and legitimate waits can distort them. Check the task, parent and pending input in T3. No automatic termination occurs. The list is read-only.

## Dashboard

`python "$HOME/.ai-workflow/dashboard.py"` opens one window and stops a few seconds after you close it. It follows the light or dark setting of your system.

- **Now** answers what is running, what needs you and what went wrong.
- **Threads** nests delegates under the thread that started them. Choose one to see its details, then confirm a message to steer it. A message can launch a turn or answer a pending question. **Ask to stop** sends a cooperative instruction. Requests for a delegate go through its parent. Nothing is interrupted by force or sent without your confirmation.
- **Memory** shows what agents load and when, see below.
- **Usage** shows the latest reported Codex and Claude usage windows with observation and reset times, and tokens by local day and model. Missing or expired readings are never assumed to mean zero. Codex windows come from local token-count events. Claude needs the optional status-line integration below. Codex cumulative counters are differenced per session. Reasoning is included in output. Claude records are grouped by message ID. Cache writes count as input. Cached reads are hidden until you select **All tokens**. These estimates include CLI sessions beyond T3 and may be incomplete after deletion, compaction or session copying. They are not invoices.
- **Models** uses terminal T3 runs, including delegates and archived threads, grouped by start date. Compare completion rate, median completed-run duration and volume. Interrupted and cancelled runs count in the denominator. Completion is a runtime status, not a quality grade.
- **Checks** lists local quality checks and mutation reports. See [benchmarking](BENCHMARK.md) and [model selection](RESULTS.md).
- **Map** draws which thread started which, or the JS, TS and Python imports of a Git repository you trust. Only resolved local edges are included.

Thread data comes from the local T3 statev2 SQLite projections, opened read-only, using the latest run of each unarchived thread. It does not fetch chat messages. Schema changes may require an adapter update. The default path is ~/.t3/userdata/statev2.sqlite and T3CODE_HOME can override the home. Use the same T3 home as your CLI. T3 Labs workflows and standalone CLI processes are outside this view.

### Memory

The layout follows the catalog and shelf pattern: a small catalog lists topics, so an agent opens only what a task needs.

1. Every session loads ~/.claude/CLAUDE.md or ~/.codex/AGENTS.md. The two should be identical.
2. Opening a project adds its own CLAUDE.md or AGENTS.md. Claude also loads the MEMORY.md catalog of its memory folder. Topics and workbench decisions stay on the shelf until looked up.
3. Workbench documents are read only when asked.

The view marks topics missing from the catalog, catalog lines that point at nothing, wikilinks without a topic, and decisions whose source file changed. A changed source asks for a check. The decision may still be true. Token figures assume four bytes per token.

### How it runs

The page is served by Python's standard library on 127.0.0.1 with a random port. Each launch creates a new token, and every data request must carry it with the expected Host and Origin. The page loads nothing from the internet and shows all text as plain text. Other programs running under your account can already read the same files, so this does not protect against them. Use it on a personal machine.

Opening Usage or Models reads the local Codex sessions and archived_sessions directories and Claude projects JSONL files. Records may contain sensitive conversations. Only counters, timestamps, model names and deduplication keys are retained in memory. The app does not display or copy prompts. CODEX_HOME and CLAUDE_CONFIG_DIR override the defaults.

For Claude Code diagnostics run measure.py with an output path, then context_report.py with that path.

For Claude Code, after an existing Bash status-line command captures stdin into the variable input, add the following line. It saves only percentages, reset times and observation time in local/claude-limits.json. Existing output stays unchanged. Remove the line to disable capture. Availability depends on the provider and client. See [Claude status-line fields](https://code.claude.com/docs/en/statusline).

    printf '%s' "$input" | python "$HOME/.ai-workflow/claude_limits.py" >/dev/null 2>&1 || true

## Development

```sh
npm ci --prefix lab --ignore-scripts --include=optional
python -m unittest discover -v
```

Keep credentials, transcripts, machine settings and real-project fixtures out of commits. Local logs and dependencies are ignored. Review staged files before sharing.

Inspired by [pstack](https://github.com/cursor/plugins/tree/main/pstack), [gstack](https://github.com/garrytan/gstack), [Matt Pocock's skills](https://github.com/mattpocock/skills), [ICM Architect](https://github.com/RinDig/icm-architect) and [Karpathy's LLM Wiki](https://gist.github.com/karpathy/442a6bf555914893e9891c11519de94f). No third-party skill installation is required.

[MIT license](LICENSE)
