"""Call the deterministic parts of vaultlab on fixed inputs and print what they returned, as JSON.

Usage: python probe.py > readings.json

run_and_compare.sh runs this on the commit you branched from and on your working files and compares every
value, because the suite does not pin these. A worked example: changing Welch's t-test to Student's in
``analysis.stats.compare_two_groups`` leaves all 2,207 tests passing, and changes the p-value this probe
reports.

Rules for anything added here: no network, no LLM, no KB writes, no randomness, no clock, no file system
outside a temp folder. A reading that is not reproducible is worse than no reading, because it makes the
check cry wolf until someone stops believing it.
"""

import json
import traceback

import pandas as pd


def two_group_stats():
    """The verification statistic in analysis/stats.py: deliberately unequal variances and group sizes."""
    from vaultlab.analysis.stats import compare_two_groups
    frame = pd.DataFrame({
        'arm': ['treated'] * 6 + ['control'] * 8,
        'value': [12.0, 14.5, 13.25, 19.0, 11.75, 15.5, 9.0, 9.25, 8.75, 9.5, 9.1, 8.9, 9.4, 9.2],
    })
    return compare_two_groups(frame, group_col='arm', value_col='value',
                              group_a='treated', group_b='control')


def frame_summary():
    """What run_pipeline reports about a table: dtypes, missingness and the describe() numbers."""
    from vaultlab.analysis.pipeline import summarize_dataframe
    frame = pd.DataFrame({
        'group': ['a', 'b', 'a', 'b', None],
        'score': [1.5, 2.25, None, 4.0, 5.5],
        'count': [1, 2, 3, 4, 5],
    })
    return summarize_dataframe(frame)


def citation_gate():
    """The tier gate. The TIER_3 row is vaultlab's own known hole: no evidence, and it still passes."""
    from vaultlab.manuscript.citation_gate import run_citation_gate
    from vaultlab.manuscript.claim_ledger import CitationLink, CitationTier, ClaimLedger
    readings = {}
    for name, tier in (('tier_3_no_status', CitationTier.TIER_3), ('tier_1_no_status', CitationTier.TIER_1)):
        ledger = ClaimLedger()
        ledger.citation_links.append(CitationLink(claim_id='c1', citation_key='smith2020', tier=tier, status=None))
        report = run_citation_gate(ledger=ledger)
        readings[name] = {'ok': bool(getattr(report, 'ok', None)),
                          'blocked': len(getattr(report, 'blocked', []) or [])}
    return readings


def manuscript_stage():
    """How far a manuscript with no claims in it gets up the stage ladder.

    Note what is left out: the report also carries a timestamp, which would differ on every run and make
    this check cry wolf. Only the judgement is read, never the clock.
    """
    from vaultlab.manuscript import assess_manuscript
    state = assess_manuscript('# Methods\n\nThe cells were counted.\n')
    return {
        'current_stage': str(getattr(state.current_stage, 'name', state.current_stage)),
        'n_claims': state.n_claims,
        'n_blocked_citations': state.n_blocked_citations,
        'gates': {str(getattr(gate.stage, 'name', gate.stage)):
                  {'passed': bool(gate.passed), 'blockers': sorted(str(b)[:70] for b in (gate.blockers or []))}
                  for gate in state.gates},
    }


def figure_keys():
    """Deck sync's figure matching. 'Fig. 4' and 'Fig. 5' both key to 'fig' today."""
    from vaultlab.manuscript.deck_sync import figure_key
    return {label: figure_key(label) for label in
            ('Fig. 4', 'Fig. 5', 'Figure 4', 'fig4.png', 'Supplementary Figure 2', 'figure_10b')}


def canonical_paths():
    """AGENTS.md's first invariant: every output path comes from a helper, not from string building."""
    from pathlib import Path
    from vaultlab.kb import paths
    root = Path('/kb')
    return {
        'summary': paths.summary_path(root, '10.1038/s41586-020-2493-4').as_posix(),
        'evidence': paths.evidence_path(root, 'demo-project', 'methods').as_posix(),
        'article_stub': paths.article_stub_path(root, '10.1038/s41586-020-2493-4').as_posix(),
    }


def registries():
    """A role or a recipe that silently stops being registered is a feature that silently disappears."""
    from vaultlab.roles import list_roles
    from vaultlab.figures import recipes
    return {
        'roles': sorted(str(getattr(role, 'identifier', role)) for role in list_roles()),
        'recipes': sorted(name for name in dir(recipes) if not name.startswith('_')),
    }


READINGS = {
    'two_group_stats': two_group_stats,
    'frame_summary': frame_summary,
    'citation_gate': citation_gate,
    'manuscript_stage': manuscript_stage,
    'figure_keys': figure_keys,
    'canonical_paths': canonical_paths,
    'registries': registries,
}


def main():
    out = {}
    for name, reading in READINGS.items():
        try:
            out[name] = reading()
        except Exception as error:   # a reading that cannot run is reported, never skipped
            out[name] = {'PROBE FAILED': f'{type(error).__name__}: {error}',
                         'where': traceback.format_exc(limit=2).splitlines()[-2].strip()[:120]}
    print(json.dumps(out, indent=1, sort_keys=True, default=repr))


if __name__ == '__main__':
    main()
