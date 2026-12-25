"""Judge two runs of the gates made by run_and_compare.sh: <out>/base (before) against <out>/new (after).

Usage: python compare_runs.py <out>. The last line printed is the verdict.

Every test is compared by its own id, so a test that was already failing on the commit you branched from
is reported as a known failure rather than as your fault, and a test that passed before and fails, errors
or skips now is a failure of this check. Lint, format and type findings are compared the same way, because
this repo carries a failing test and many lint, formatting and type findings on origin/main already: only
what your change adds to them is yours. A finding is compared without its line and column, so inserting a
line above an old one does not make it look new; the line numbers are printed for you to read.
"""

import json
import os
from collections import Counter
import re
import sys
import traceback
import xml.etree.ElementTree as ElementTree

# Deliberately fail-closed: if a log prints one of these the verdict becomes FAILED OR INCOMPLETE until
# someone reads it. Do not soften it to quieten a known failure.
SWALLOWED = r'INTERNALERROR|Interrupted: |error: unrecognized arguments|ImportError while loading conftest'
# What each job is allowed to exit with. Findings are not crashes: ruff and mypy exit 1 when they find
# something and 2 when they could not run (a bad config, a missing file), and pytest exits 1 for test
# failures but 2 to 5 for interrupted, internal error, usage error or no tests collected. Anything outside
# this is a problem, or a gate that crashed on both sides would read as "nothing changed".
ALLOWED_EXITS = {'code': {0}, 'probe': {0}, 'tests': {0, 1}, 'ruff': {0, 1}, 'format': {0, 1}, 'mypy': {0, 1}}
JOBS = tuple(ALLOWED_EXITS)



def recorded_exit(log):
    """The exit code the job wrote down, or None when it wrote none.

    A log truncated mid-write ("JOB EXIT " with no number) must not raise: a judge that cannot judge
    has to say so, never return a verdict.
    """
    tail = log.rsplit('JOB EXIT ', 1)[1].split() if 'JOB EXIT ' in log else []
    return int(tail[0]) if tail and tail[0].lstrip('-').isdigit() else None

def read(path):
    try:
        with open(path, encoding='utf-8', errors='replace') as handle:
            return handle.read()
    except OSError:
        return ''


def outcomes(folder):
    """Every test id in the report, with what happened to it and why it was skipped."""
    path = f'{folder}/tests.xml'
    if not os.path.exists(path):
        raise FileNotFoundError(f'{path} was never written: the suite did not run')
    found = {}
    for case in ElementTree.parse(path).getroot().iter('testcase'):
        kinds = {}
        for child in case:
            message = child.get('message') or ''
            if message in ('', 'collection failure') and (child.text or '').strip():
                message = (child.text or '').strip().splitlines()[-1]   # the real error, not "collection failure"
            kinds[child.tag] = message
        for kind in ('error', 'failure', 'skipped'):
            if kind in kinds:
                found[f"{case.get('classname')}::{case.get('name')}"] = (kind, kinds[kind][:140])
                break
        else:
            found[f"{case.get('classname')}::{case.get('name')}"] = ('passed', '')
    if not found:
        raise ValueError(f'{path} holds no tests at all')
    return found


def findings(folder, job, pattern):
    """Lint or type findings as a Counter, keyed without line and column.

    Two findings of the same rule in the same file are two entries, so a second one still shows up as new.
    The value keeps one real line, with its numbers, to print for the reader.
    """
    counted = Counter()
    places = {}
    for line in read(f'{folder}/{job}.log').splitlines():
        line = line.strip().replace('\\', '/')
        if re.match(pattern, line):
            line = re.sub(r'^.*?(?=src/|tests/)', '', line)   # drop the temp-folder prefix
            key = re.sub(r'^(\S+?):\d+(:\d+)?:', r'\1:', line)   # path:line:col: rule -> path: rule
            counted[key] += 1
            spot = re.match(r'^\S+?:(\d+(:\d+)?):', line)
            places.setdefault(key, []).append(spot[1] if spot else line)
    return counted, places


def readings(folder):
    """What probe.py returned on this side, flattened to one entry per value it printed."""
    text = read(f'{folder}/probe.log').split('JOB EXIT')[0].strip()
    if not text:
        raise ValueError(f'{folder}/probe.log is empty: the probe never ran')
    flat = {}

    def walk(value, path):
        if isinstance(value, dict):
            for key in value:
                walk(value[key], f'{path}.{key}' if path else str(key))
        elif isinstance(value, list):
            flat[path] = json.dumps(value)   # order matters in these lists, so compare them whole
        else:
            flat[path] = value

    walk(json.loads(text), '')
    return flat


def same_value(left, right):
    """Equal, or two floats within one part in a trillion. Anything else printed is a real change."""
    if isinstance(left, float) and isinstance(right, float):
        return left == right or abs(left - right) <= 1e-12 * max(abs(left), abs(right))
    return left == right


def load_side(folder):
    problems = []
    for job in JOBS:
        log = read(f'{folder}/{job}.log')
        if 'JOB EXIT' not in log:
            problems.append(f'job {job} crashed or did not finish, see {folder}/{job}.log')
        elif re.search(SWALLOWED, log):
            problems.append(f'job {job} could not run: {re.search(f".*(?:{SWALLOWED}).*", log)[0].strip()[:120]}')
        elif recorded_exit(log) is None:
            problems.append(f'job {job} did not record an exit code, see {folder}/{job}.log')
        else:
            code = recorded_exit(log)
            if code not in ALLOWED_EXITS[job]:
                problems.append('the gates ran against the wrong copy of vaultlab, see '
                                f'{folder}/code.log' if job == 'code'
                                else f'job {job} could not run (exit {code}), see {folder}/{job}.log')
    return problems


def main(out):
    problems = [f'BEFORE your change: {p}' for p in load_side(f'{out}/base')]
    problems += [f'after: {p}' for p in load_side(f'{out}/new')]
    changed, known = [], []

    try:
        before, after = (outcomes(f'{out}/{side}') for side in ('base', 'new'))
    except Exception as error:
        print(f'\nProblems:\n  could not compare the suites: {error}')
        print('FAILED OR INCOMPLETE')
        return 2

    # pytest reports a module it could not even import as one entry with no class. That one entry is why
    # every test in the module then looks deleted, so name the cause and count the effect.
    broken = {test.lstrip(':'): why for test, (kind, why) in after.items()
              if kind == 'error' and test.startswith('::')}
    for module, why in sorted(broken.items()):
        problems.append(f'the suite could not collect {module}: {why.splitlines()[0][:100]}')

    for test in sorted(set(before) | set(after)):
        module = next((m for m in broken if test.startswith(f'{m}.')), None)
        if module:
            continue   # counted below, under the collection error that caused it
        was, _ = before.get(test, ('absent', ''))
        now, why = after.get(test, ('absent', ''))
        if was == now:
            if now in ('failure', 'error'):
                known.append(f'{test} was already {now} before your change')
            continue
        if was == 'passed' and now in ('failure', 'error'):
            problems.append(f'{test} passed before your change and now {now}s')
        elif was == 'passed' and now == 'skipped':
            problems.append(f'{test} passed before your change and is skipped now: {why or "no reason given"}')
        elif was == 'passed' and now == 'absent':
            problems.append(f'{test} ran before your change and is gone now. If you renamed it, say so.')
        elif now == 'passed' and was in ('failure', 'error'):
            changed.append(f'{test} was {was} before your change and passes now')
        elif was == 'absent':
            changed.append(f'{test} is new, so there is nothing to compare it with')
        else:
            changed.append(f'{test}: {was} -> {now}{" (" + why + ")" if why else ""}')

    try:
        probe_before, probe_after = (readings(f'{out}/{side}') for side in ('base', 'new'))
        # A reading that cannot run is a problem whatever the before side did. One that failed on both
        # sides is the worst case: it was silent, and it is exactly the reading that would have caught a
        # changed statistic.
        for key in sorted(probe_after):
            if 'PROBE FAILED' in key:
                problems.append(f'the probe could not take a reading: {key} -> {probe_after[key]}'
                                + (' (and it was already failing before your change, so this check has '
                                   'been blind here)' if key in probe_before else ''))
        for key in sorted(set(probe_before) | set(probe_after)):
            was, now = probe_before.get(key, '(absent)'), probe_after.get(key, '(absent)')
            if not same_value(was, now) and 'PROBE FAILED' not in key:
                changed.append(f'reading {key}: {was} -> {now}')
    except Exception as error:   # a probe that could not run is never a pass
        problems.append(f'could not compare the readings: {error}')

    for module in sorted(broken):
        lost = sum(1 for test in before if test.startswith(f'{module}.'))
        if lost:
            problems.append(f'{lost} tests in {module} did not run at all, because of that collection error')

    # The formatter's diagnostic carries path:line:col. Comparing those whole would call every edit above
    # a pre-existing drift point a new failure, so compare the files and how many places each has.
    def unformatted(side):
        """Per file, the lines ruff would add or remove. Hunk headers are left out on purpose: they
        carry line numbers, so an edit above a drift point would otherwise read as new drift."""
        added, removed, path = {}, {}, None
        for line in read(f'{out}/{side}/format.log').splitlines():
            flat = line.replace('\\', '/')
            if flat.startswith('--- '):
                path = re.sub(r'^.*?(?=src/|tests/)', '', flat[4:].strip())
            elif path and flat[:1] in ('+', '-') and not flat.startswith(('+++', '---')):
                (added if flat[0] == '+' else removed).setdefault(path, set()).add(flat[1:])
        # A line that is both added and removed only moved inside a hunk, which is what happens to a
        # comment you insert near one. Only content on one side of the diff is real formatting work.
        return {path: (added.get(path, set()) ^ removed.get(path, set()))
                for path in set(added) | set(removed)
                if added.get(path, set()) ^ removed.get(path, set())}

    was_files, now_files = (unformatted(side) for side in ('base', 'new'))
    for path in sorted(set(now_files) - set(was_files)):
        problems.append(f'ruff would now reformat: {path}')
    for path in sorted(set(was_files) - set(now_files)):
        changed.append(f'ruff would no longer reformat: {path}')
    for path in sorted(set(was_files) & set(now_files)):
        if was_files[path] != now_files[path]:
            grew = len(now_files[path] - was_files[path])
            problems.append(f'ruff would reformat {path} differently than before'
                            + (f', in {grew} new places' if grew else ''))
    if set(was_files) & set(now_files):
        known.append(f'{len(set(was_files) & set(now_files))} files ruff would reformat were already '
                     'there before your change')

    gates = (
        ('ruff', r'^\S+:\d+:\d+:', 'new lint finding', 'lint finding you fixed', 'lint findings'),
        ('mypy', r'^\S+:\d+: (error|note):', 'new type error', 'type error you fixed', 'type errors'),
    )
    for job, pattern, added, removed, plural in gates:
        (was, _), (now, where) = (findings(f'{out}/{side}', job, pattern) for side in ('base', 'new'))
        for key, count in sorted((now - was).items()):
            # ruff check blocks CI, so a new one of those is a failure, not a note.
            # When a file already had this finding, the new one could be any of them: print every place
            # it is now, or the reader opens an old one and sees nothing wrong.
            places = where.get(key, [])
            where_now = (f' at line {places[0]}' if len(places) == 1
                         else f' at lines {", ".join(places)}' if places else '')
            # count is how many this key GAINED, so the total is now[key]; subtracting was[key] again
            # printed nonsense like "-6 new". Test the total, or one new finding beside old ones says
            # nothing at all.
            many = f' ({now[key]} of them now, {count} new)' if now[key] > 1 else ''
            (problems if job == 'ruff' else changed).append(f'{added}: {key}{where_now}{many}')
        for key, count in sorted((was - now).items()):
            changed.append(f'{removed}: {key}' + (f' (x{count})' if count > 1 else ''))
        if now & was:
            known.append(f'{sum((now & was).values())} {plural} were already there before your change')

    counts = {kind: sum(1 for state, _ in after.values() if state == kind)
              for kind in ('passed', 'failure', 'error', 'skipped')}
    skips = sorted({why for state, why in after.values() if state == 'skipped'})
    full = f'{out}/everything.txt'   # judged.txt is a tee of what is printed, so the rest needs its own file
    with open(full, 'w', encoding='utf-8') as handle:
        for title, items in (('Changed', changed), ('Problems', problems), ('Known', known),
                             ('Skip reasons', skips)):
            handle.write(f'== {title} ({len(items)})\n')
            handle.writelines(f'  {item}\n' for item in items)

    print()
    if changed:
        print('Changed:')
        for note in changed[:40]:
            print(f'  {note}')
        if len(changed) > 40:
            print(f'  ... and {len(changed) - 40} more. All of them: {full}')
    else:
        print('Changed: nothing')
    print('Problems: ' + ('none' if not problems else ''))
    for problem in problems:
        print(f'  {problem}')
    if known:
        print('Already true before your change, not caused by it:')
        for note in known:
            print(f'  {note}')
    print(f'Tests after your change: {counts["passed"]} passed, {counts["failure"]} failed, '
          f'{counts["error"]} errored, {counts["skipped"]} skipped')
    if skips:
        print('Why tests skipped (these never ran, here or in CI on this machine):')
        for reason in skips[:12]:
            print(f'  {reason}')
        if len(skips) > 12:
            print(f'  ... and {len(skips) - 12} more reasons. All of them: {full}')
    if problems:
        print('FAILED OR INCOMPLETE')
        return 2
    print('SOMETHING CHANGED' if changed else 'SAME RESULTS')
    return 1 if changed else 0


def judged(*args):
    """main(), with any failure of its own reported as a failure of the check.

    Without this, an exception exits 1, which is the code for "something moved" - a broken judge would
    read as a lesser verdict instead of a greater one.
    """
    try:
        return main(*args)
    except Exception:                      # noqa: BLE001 - whatever it was, this check did not complete
        traceback.print_exc()
        print('FAILED OR INCOMPLETE')
        return 2


if __name__ == '__main__':
    raise SystemExit(judged(*sys.argv[1:2]))
