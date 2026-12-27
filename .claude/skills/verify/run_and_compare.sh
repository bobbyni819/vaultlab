#!/usr/bin/env bash
# Run every gate CI runs, on the commit your branch started from and on your working files, then compare.
#
# Usage: bash .claude/skills/verify/run_and_compare.sh
# Exit:  0 = every test has the same outcome and no new lint, format or type finding
#        1 = something changed (listed). Read each one and say whether you meant it.
#        2 = a gate got worse, or a step did not finish. Never read this as a pass.
# Hits no LLM API, writes nothing to the KB, and writes only inside a temp folder it prints.

HERE=$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)
stop() { echo "RESULT: FAILED OR INCOMPLETE. $1"; exit 2; }

TOP=$(git -C "$HERE" rev-parse --show-toplevel) && cd "$TOP" || stop "No git checkout around this script."
PY=${VAULTLAB_PYTHON:-$TOP/.venv/Scripts/python.exe}
[ -x "$PY" ] || PY=${VAULTLAB_PYTHON:-$TOP/.venv/bin/python}
"$PY" -c "import pytest, ruff, mypy" 2>/dev/null || stop "No python here with the dev extra. Make one:
  uv venv --python 3.13 .venv && uv pip install -e \".[dev,slides,figures,research,citations]\" --python .venv/Scripts/python.exe
Do not install into Anaconda: that repoints the editable install the other chats share."
# Default: everything your branch adds to origin/main. VERIFY_BASE=HEAD compares only uncommitted edits.
START=${VERIFY_BASE:-$(git merge-base origin/main HEAD)} || stop "No common commit with origin/main."
START=$(git rev-parse --verify "$START^{commit}") || stop "$START is not a commit."
CHANGED=$( { git diff --name-only "$START"; git ls-files --others --exclude-standard; } | sort -u)
CODE=$(echo "$CHANGED" | grep -v '^\.claude/')   # the skill's own files change no gate
[ -n "$CODE" ] || stop "Only .claude/ differs from $START. No gate run is needed; check what you wrote instead."
echo "Checkout: $PWD"
echo "Python:   $PY"
echo "Compared with: $(git log -1 --format='%h %s' "$START")"
echo "origin/main:   $(git log -1 --format='%h, committed %cr' origin/main). Run git fetch if that looks old."
echo "Changed files, yours or not:"; echo "$CHANGED" | sed 's/^/  /' | head -n 30

export PYTHONDONTWRITEBYTECODE=1 MPLBACKEND=Agg PYTHONIOENCODING=utf-8
OUT=$(mktemp -d) || stop "No temp folder."
OUT=$(cygpath -m "$OUT" 2>/dev/null || echo "$OUT")
touch "$OUT/.vaultlab-verify-run"   # marks this folder as ours, so a person sweeping temp can tell
echo "Results: $OUT"
LEFT=$(find "$(dirname "$OUT")" -maxdepth 2 -name .vaultlab-verify-run -mtime +1 2>/dev/null | wc -l)
[ "$LEFT" -gt 0 ] && echo "Note: $LEFT result folders from earlier runs of this check are over a day old." \
  && echo "      List them with: find \"$(dirname "$OUT")\" -maxdepth 2 -name .vaultlab-verify-run -mtime +1" \
  && echo "      They are yours to delete; this script never deletes a folder from another run."
mkdir -p "$OUT/code"
# not a pipe: a failed git archive feeds tar an empty stream, which some tar builds accept
git archive --format=tar -o "$OUT/old.tar" "$START" || stop "Could not export $START."
tar -x -C "$OUT/code" < "$OUT/old.tar" || stop "Could not unpack $START."   # -f C:/... reads as a host name

job() { log=$1; shift; "$@" > "$log" 2>&1; echo "JOB EXIT $?" >> "$log"; }   # no such line = killed

run() {  # $1 = folder holding the code, $2 = folder for the results
  SRC=$(cygpath -w "$1/src" 2>/dev/null || echo "$1/src")   # absolute: a relative one loads the installed copy
  ( mkdir -p "$2" || exit; cd "$1" || exit
    export PYTHONPATH="$SRC"
    job "$2/code.log" "$PY" -c "import os, sys, vaultlab as v; print(v.__file__); raise SystemExit(not os.path.samefile(os.path.dirname(os.path.dirname(v.__file__)), os.environ['PYTHONPATH']))"
    # the suite CI runs. -n 6 halves it to about 22 seconds and gives the same counts as serial.
    job "$2/tests.log" "$PY" -m pytest -m "not llm and not slow" -q -p no:cacheprovider -n 6 \
      --junit-xml="$2/tests.xml" --tb=no -rN &
    # each side gets its own cold cache: a warm .mypy_cache in the checkout and none in the export make
    # mypy report the same code differently, which reads as a finding your change added
    # the probe comes from the skill, the source it reads comes from the tree under test
    job "$2/probe.log" "$PY" "$HERE/probe.py" &
    job "$2/ruff.log" "$PY" -m ruff check --no-cache --output-format=concise src/ tests/ &
    # --diff, not --check: this ruff prints one diagnostic per unformatted file, so --check can only say
    # a file entered or left the list, and 91 files are already on it. The diff shows what would change.
    job "$2/format.log" "$PY" -m ruff format --no-cache --diff src/ tests/ &
    job "$2/mypy.log" "$PY" -m mypy src/vaultlab --no-error-summary --cache-dir "$2/mypy_cache" &
    wait )
}

run "$OUT/code" "$OUT/base" || stop "The gates did not start on $START."
run "$PWD" "$OUT/new" || stop "The gates did not start on your working files."
echo
"$PY" "$HERE/compare_runs.py" "$OUT" | tee "$OUT/judged.txt"
case "$(tail -n 1 "$OUT/judged.txt" | tr -d '\r')" in   # read the verdict, not an exit code a crash could give
  "SAME RESULTS")
    if [ -n "$VERIFY_KEEP" ]; then echo; echo "Kept $OUT because VERIFY_KEEP is set."
    else rm -rf "${OUT:?}" && echo && echo "Removed $OUT: nothing changed, so there is nothing to look at."; fi
    echo "RESULT: SAME RESULTS"; exit 0 ;;
  "SOMETHING CHANGED") echo; echo "RESULT: SOMETHING CHANGED. Explain each one. Kept $OUT to read."; exit 1 ;;
  *) echo; echo "RESULT: FAILED OR INCOMPLETE. This is not a pass. Kept $OUT to read."; exit 2 ;;
esac
