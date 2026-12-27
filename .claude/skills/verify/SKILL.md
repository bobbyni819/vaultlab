---
name: verify
description: Check a change to vaultlab before you commit it. Runs the suite, ruff, the formatter, mypy and a set of fixed readings on your code and on the commit your branch started from, then compares every outcome. Use after editing anything under src/ or tests/, and before any commit.
---

# Check your change to vaultlab

About 45 seconds, measured on the lab PC (20 cores) on 2026-12-24. Everything runs twice — once on the
commit your branch started from, once on your working files — and the two are compared, because
`origin/main` already carries a failing test and a few hundred lint, formatting and type findings with the
tool versions that install today. Only what *your change* did to them is yours. The run prints the counts
it measured; do not copy them into a doc, they move with the tool versions.

Green tests are not enough here either. Changing Welch's t-test to Student's in `analysis/stats.py` leaves
all 2,207 tests passing and silently changes the statistics vaultlab reports. That is why step 2 also takes
a set of fixed readings from the library and compares those.

## 1. Set up the interpreter once, and check which code it loads

Anaconda cannot run this suite: it has pytest 7.4.4 and `pyproject.toml` sets `minversion = 8.0`, so pytest
exits before collecting. It also has `vaultlab` installed editable from
another checkout on the machine (run `python -c "import vaultlab; print(vaultlab.__file__)"` to see which),
so an `import vaultlab` from anywhere loads **that** checkout, not yours. Make your own environment inside your worktree:

```bash
uv venv --python 3.13 .venv
uv pip install -e ".[dev,slides,figures,research,citations]" --python .venv/Scripts/python.exe
```

That is CI's own install line from `.github/workflows/test.yml`. **Do not `pip install` into Anaconda:** it
would repoint the editable install that other chats share. `.venv/` is gitignored, so it stays out of your
commit.

Then confirm which source tree you are about to test:

```bash
export PYTHONPATH="$(cygpath -w "$PWD/src" 2>/dev/null || echo "$PWD/src")"
.venv/Scripts/python.exe -c "import vaultlab, os, sys; print('source tree:', os.path.dirname(vaultlab.__file__)); sys.exit(0 if os.path.samefile(os.path.dirname(os.path.dirname(vaultlab.__file__)), os.environ['PYTHONPATH']) else 1)" \
  || echo "WRONG SOURCE TREE: this python is not reading your src. Stop and fix PYTHONPATH."
```

If you see `WRONG SOURCE TREE`, nothing below it means anything. The check in step 2 asserts the same thing
on both sides and refuses to judge if either one loaded the wrong copy.

| Changed | What to do |
|---|---|
| `src/vaultlab/**` | Steps 2 to 5, all of them. Then the fresh-context diff review CLAUDE.md requires for a behaviour change — this check does not replace it. |
| `src/vaultlab/analysis/`, `citations/`, `manuscript/` | Steps 2 to 5. These are what the fixed readings cover, so a changed number here is reported with its value. |
| `src/vaultlab/figures/`, `slides/` | Steps 2 to 5, then **render the figure or deck and look at it**. Two real figure bugs in this repo were found only by looking at the image. Note that 216 tests skip here for a missing template; see below. |
| `src/vaultlab/kb/paths.py` | Steps 2 to 5. The readings pin three canonical paths, because AGENTS.md's first invariant is that every output path comes from a helper. |
| New role, recipe, or slash command | Steps 2 to 5, and register it where CLAUDE.md says. The readings list the registered roles and recipes, so a registration you forgot shows up as a reading that did not change. |
| `tests/` only | Step 2. A test you added runs on both sides only once it is committed, so before that it shows up as new. |
| `pyproject.toml` | Step 2, and say which tool versions moved. |
| docs or `.claude/` only | No gate run is needed. Check what you wrote. |

## 2. Run every gate before and after, and compare (45 seconds)

```bash
bash .claude/skills/verify/run_and_compare.sh
```

On each side it runs, in parallel: `pytest -m "not llm and not slow" -n 6`, `ruff check`, `ruff format
--diff`, `mypy src/vaultlab`, and `probe.py`. Then it compares, per test id and per finding:

- **every test** by its own id, so a test that was already failing is reported as a known failure and one
  that passed before and now fails, errors or skips is a failure of this check;
- **the readings** `probe.py` took from the library on fixed inputs — statistics, the citation tier gate,
  the manuscript stage ladder, figure keys, canonical paths, and the role and recipe registries;
- **lint, formatting and type findings**, each without its line and column, so inserting a line above an
  old finding does not make it look new, and only a finding your change added counts.

The full lists go to `everything.txt` in the results folder whenever the printed ones are shortened. The
run includes `tests/test_vaultlab_invariants/`, the always-on CI gate for the four red lines, so you do not
need to run that separately.

On a branch with commits you have already checked, those show up again. For only your uncommitted edits:
`VERIFY_BASE=HEAD bash .claude/skills/verify/run_and_compare.sh`.

It writes only inside a temp folder it prints, hits no LLM API and writes nothing to the KB. When nothing
changed it deletes that folder; when something changed or failed it keeps it and says where. `VERIFY_KEEP=1`
keeps it either way. It never deletes another run's folder.

Read the last line:

- **SAME RESULTS** — every test has the same outcome, every reading is unchanged, no new finding.
- **SOMETHING CHANGED** — go to step 4.
- **FAILED OR INCOMPLETE** — never a pass. A test got worse, a gate CI blocks on got worse, or a step did
  not finish.

## 3. Report the skips, by name

The run prints why tests skipped. On this machine 216 of them skip, nearly all for "Hickey Lab template not
bundled", which means **the slides package is effectively untested here** — `test_self_review`,
`test_layouts_new`, `test_build_from_plan`, `test_animations` and the deck templates never run. `pyarrow`
is missing too, so the parquet path is unchecked. If your change is in `slides/`, say in your report that
its tests did not run, rather than reporting the pass count as if they had.

## 4. Explain each change

- **`reading <name>: <before> -> <after>`** — the library now returns a different value for a fixed input.
  This is the line to take most seriously: the suite did not catch it, so only you can say whether you meant
  it. `two_group_stats.p_value` moving means the statistics vaultlab reports to a scientist moved.
- **`<test> passed before your change and now fails`** — fix the cause. Never the test.
- **`<test> passed before your change and is skipped now`** — a skip is how coverage disappears quietly.
  Both sides ran in the same environment, so your change caused it.
- **`the suite could not collect <module>`** — an import or syntax error. The tests listed as not running
  follow from it; fix this first and the rest will come back.
- **`new lint finding`** or **`ruff would now reformat`** — CI blocks on both. Fix them, do not widen the
  ignore list in `pyproject.toml`.
- **`new type error`** — mypy runs with `continue-on-error` in CI, so this does not block, but a new error in
  code you just wrote is usually a real mistake. The report names every place that finding is now, because
  when a file already had one, the new one could be any of them.
- **`job mypy could not run (exit 2)`** — mypy exits 2 for a bad config *and* for a syntax error in the code
  it is checking, so read your own change first.
- **`<test> was failing before your change and passes now`** — say so; it may be the fix you intended, or a
  test that now passes for the wrong reason.

## 5. Prove the check can still fail

Before you report a pass, show that it would have caught a mistake. Change one line your change touches —
invert a comparison, drop an argument — run step 2 again, confirm it reports the test or the reading, then
put the file back and run step 2 once more.

Put it back from a copy you made first, never with git:

```bash
BACKUP="$(mktemp -d)/selftest-backup"
cp <file> "$BACKUP"        # before you break it
cp "$BACKUP" <file>        # after step 2 reports the change
```

The copy goes to a temp folder, not next to the file: a backup inside the tree is one `git add -A` away
from being committed.

`git checkout -- <file>` would throw away the change you are checking along with the planted one, and
`git stash` is worse here: the stash stack belongs to the repository, not to your worktree, so it is
shared with the main checkout — which usually has another chat's uncommitted work in it — and with every
other worktree. Another chat can pop what you pushed.

A check you have not seen fail is not evidence.

## What passes while the thing is wrong

Three holes are known and reproduced in `probe.py`, so they show up in every run's readings as the values
they currently return. **They are pre-existing product bugs on `main`, not yours to fix on a feature
branch** — vaultlab's own chat is reporting them.

- **A tier-3 citation with no evidence passes the gate.** `citation_gate.tier_3_no_status` reads
  `ok: true, blocked: 0` for a `CitationLink` whose `status` is `None`. The same link at TIER_1 is blocked.
  Red line 1 says every claim traces to a verifiable source, so read a green citation gate as "nothing was
  checked" rather than "everything verified".
- **An empty manuscript climbs the ladder.** `manuscript_stage` reaches `CITATION_TIERED` with
  `n_claims: 0`: with no claims there is nothing to fail on. `REVIEWER_AUDITED` and `SUBMISSION_READY` do
  still block.
- **Figure keys collide.** `figure_key('Fig. 4')` and `figure_key('Fig. 5')` both return `fig`, so deck sync
  cannot tell those two figures apart. `Figure 4` and `fig4.png` both give `4`.

If a reading for one of these changes, you have fixed or broken it. Say which.

## Never run as a check

- Anything marked `llm` or `integration`: those hit a real API and cost money per run. The suite excludes
  `llm` by default; do not add `-m llm` to make a point.
- Anything that writes to the real KB. The readings in `probe.py` use fixed in-memory inputs for this
  reason, and anything added to it must do the same: no network, no LLM, no clock, no randomness.
- `context.user_memory.forget` and `context.meetings.ingest_transcript` without a dry run. Red line 3 is no
  user-data loss, and those two have no `dry_run` parameter yet.

## What this does not cover

One environment, one seed of nothing (the readings are deterministic by construction), no LLM behaviour, no
figure or deck rendering, no clean-VM install. The longer gates are the five workflows in
`.github/workflows/`: `invariants.yml` runs on every push to main, and `test.yml` is manual-only to save
Actions minutes, so **a green run here is not a green CI**. `mypy` is advisory in CI and advisory here.

This check also says nothing about whether your change is right — only that it changed what you think it
changed. For a behaviour change, CLAUDE.md requires a fresh-context reviewer scoped to the diff, and this
does not replace it.

**Before you commit:** every commit needs a `Signed-off-by` trailer matching its author, or `dco.yml` fails
the PR. Use `git commit -s`, or `git commit --amend -s --no-edit` if you forgot.

## Report it in four lines

```
Checked: <what you changed>
Gates: SAME RESULTS | SOMETHING CHANGED (<what, and why you meant it>) | FAILED (<what broke>)
Tests: <n> passed, <n> skipped (<which packages did not run>).
Not checked: figure rendering, LLM behaviour, CI's own run, <anything else you skipped>.
```
