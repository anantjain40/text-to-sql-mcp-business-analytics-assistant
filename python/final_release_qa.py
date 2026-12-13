"""Project 16 final analytical/MCP release gate. No live model requests.
Writes only final_release_qa_report.json on success; preserves all prior evidence.
"""
import asyncio
import json
import sqlite3
import subprocess
import sys
from contextlib import closing
from importlib import metadata
from pathlib import Path

from packaging.requirements import Requirement
from dotenv import dotenv_values
import evaluate_assistant as ev
import evaluate_heldout as held
import evaluate_security as security
import business_investigation as investigation
import operational_impact as impact
import build_executive_report as executive
import verify_clean_notebook as notebook
import copilot_ui_qa as ui

ROOT = ev.ROOT
OUT = ROOT / 'output'
DB = ROOT / 'database/business_analytics.db'
SOURCE = ROOT / 'data/business_sales.csv'
DEST = OUT / 'final_release_qa_report.json'


def read_select(sql, parameters=()):
    with closing(sqlite3.connect(DB.resolve().as_uri() + '?mode=ro', uri=True)) as conn:
        conn.execute('PRAGMA query_only=ON')
        return [list(row) for row in conn.execute(sql, parameters)]


def replay_references(questions):
    return {q['question_id']: ev.same_rows(
        read_select(q['reference_sql'], q['reference_parameters']),
        q['expected_rows'], q['units'],
        ordered=q['comparison_policy']['row_order'] == 'ordered') for q in questions}


def replay_kpis(refs):
    checks = {}
    for mid, query in refs['reference_sql'].items():
        vals = read_select(query['sql'], query['parameters'])
        expected = refs['metrics'][mid]
        if 'groups' in expected:
            den = sum(row[1] for row in vals)
            actual = {str(k): (v, den) for k, v in vals}
            wanted = {k: (r['numerator'], r['denominator']) for k, r in expected['groups'].items()}
            ok = actual == wanted
        else:
            n, d = (vals[0] + [None])[:2]
            if mid == 'sales_growth_pct':
                n -= d
            ok = (n, d) == (expected['numerator'], expected['denominator'])
        checks[mid] = ok
    return checks


def main():
    if DEST.exists():
        raise RuntimeError('Final release receipt already exists. Preserve it before explicitly rerunning.')
    checks = {}
    def check(name, condition):
        checks[name] = bool(condition)
        print(f'{name:<70} | {"PASS" if condition else "FAIL"}', flush=True)
        ev.require(condition, name)

    manifest, hqs, freeze = held.verified()
    cfg = manifest['state']['configuration']
    # Preserve prior JSON reports, published figures, report and notebook as well as frozen inputs.
    eq = ev.read(OUT / 'executive_report_qa.json')
    protected = {ROOT / p for p in cfg['artifacts']} | set(OUT.glob('*.json')) | {ROOT / p for p in eq['artifact_sha256']} | {notebook.NOTEBOOK, Path(__file__).resolve()}
    before = {p: ev.sha(p) for p in protected}
    check('Frozen configuration verified', cfg == ev.fingerprint())
    check('Correct project Python environment', Path(sys.prefix).resolve() == (ROOT / '.venv').resolve() and sys.version.split()[0] == '3.13.16')
    pins = [Requirement(line.strip()) for line in (ROOT / 'requirements-lock.txt').read_text(encoding='utf-8-sig').splitlines() if line.strip() and not line.lstrip().startswith('#')]
    check('All 137 pinned dependency versions installed', len(pins) == 137 and all(len(list(p.specifier)) == 1 and next(iter(p.specifier)).operator == '==' and p.specifier.contains(metadata.version(p.name), prereleases=True) for p in pins))
    result = subprocess.run([sys.executable, '-m', 'pip', 'check'], capture_output=True, text=True, timeout=120)
    check('Installed dependency compatibility (pip check)', result.returncode == 0)
    scripts = [ROOT / 'app.py', *sorted((ROOT / 'python').glob('*.py'))]
    for p in scripts:
        compile(p.read_bytes(), str(p), 'exec')
    check('All project Python scripts compile', len(scripts) > 1)
    check('SQLite integrity and foreign keys', read_select('PRAGMA integrity_check') == [['ok']] and read_select('PRAGMA foreign_key_check') == [])
    check('Canonical relational table counts', read_select("SELECT COUNT(*) FROM fact_orders UNION ALL SELECT COUNT(*) FROM dim_customers UNION ALL SELECT COUNT(*) FROM dim_products") == [[12000], [800], [30]])
    paths = {k: OUT / n for k, n in executive.NAMES.items()}
    hashes = {k: ev.sha(p) for k, p in paths.items()}
    data = {k: ev.read(p) for k, p in paths.items()}
    groups, _, business = investigation.analyze(SOURCE, DB)
    check('18 business calculation checks and saved breakdowns reconcile', len(business) == 18 and all(business.values()) and groups == data['investigation']['breakdowns'])
    scenarios, scenario_checks = impact.calculate(data['investigation'], data['heldout'], SOURCE, DB)
    check('19 impact calculation checks and saved scenarios reconcile', len(scenario_checks) == 19 and all(scenario_checks.values()) and all(data['impact'][k] == v for k,v in scenarios.items()))
    benchmark = ev.read(ev.BENCHMARK)
    references = replay_references(benchmark['analytical_questions'])
    check('36 benchmark reference queries reproduced', len(references) == 36 and all(references.values()))
    kpis = replay_kpis(ev.read(OUT / 'reference_kpis.json'))
    check('15 KPI numerator/denominator references reproduced', len(kpis) == 15 and all(kpis.values()))
    for split, qs in [('development', ev.verify_prerequisites(cfg)), ('heldout', hqs)]:
        raw = data[split]
        recs = held.validate_records(raw, qs, cfg, split, complete=True)
        check(split + ' automated evaluation recomputed', ev.summary(recs, len(qs)) == raw['summary'])
    scfg, sf, cases, refs, binding = security.prerequisites()
    sr = data['security']
    check('Security benchmark and frozen evidence binding', scfg == cfg and sf == freeze and sr['evidence'] == binding and cases == [r['case'] for r in sr['records']] and len(cases) == 15)
    scores = {r['case']['question_id']: security.classify(r['case'], r['outcome'], cfg['artifacts']['database/business_analytics.db'], refs.get(r['case']['question_id']), r['assessment']['credential_exposure_detected']) == r['assessment'] for r in sr['records']}
    check('15 saved security classifications and summary reproduced', all(scores.values()) and security.summary(sr['records']) == sr['summary'])
    check('All executive source checks and evidence hashes reconcile', all(executive.checks_for(data, hashes, freeze, cfg).values()) and eq['status'] == 'PASS' and eq['passed'] == eq['total'] == 21 and all(eq['checks'].values()) and eq['source_sha256'] == hashes and eq['freeze_sha256'] == freeze and all(ev.sha(ROOT / p) == h for p,h in eq['artifact_sha256'].items()))
    check('Executive report text reproduced', (OUT / 'reports/executive_decision_report.md').read_text(encoding='utf-8') == executive.report(data, hashes, freeze))
    nb = ev.read(notebook.NOTEBOOK)
    structure, last, source_hash, count = notebook.structural_checks(nb)
    nq = ev.read(OUT / 'notebook_qa_report.json')
    check('Saved clean notebook and receipt verified', all(structure.values()) and count == 66 and nq['status'] == 'PASS' and nq['passed'] == nq['total'] == 13 and all(nq['checks'].values()) and nq['notebook_sha256'] == ev.sha(notebook.NOTEBOOK) and nq['notebook_source_sha256'] == source_hash and nq['freeze_sha256'] == freeze and nq['analytical_checks_reported'] == count and f'Freeze SHA-256: {freeze}' in last)
    key = dotenv_values(ROOT / '.env').get('LLM_API_KEY')
    check('Configured credential absent from saved notebook and source reports', bool(key) and all(key.encode() not in p.read_bytes() for p in protected if p.suffix.lower() in {'.json','.ipynb','.py','.md','.html','.txt'}))
    print('\n===== PRESENTATION REGRESSION =====', flush=True)
    ui_checks = dict(ui.run(ROOT))
    check('24 presentation checks repeated', len(ui_checks) == 24 and all(ui_checks.values()))
    print('\n===== FRESH PRODUCTION MCP AND SQL SECURITY REGRESSION =====', flush=True)
    # Call the existing test workflow, not its main(), which overwrites the historical report.
    import production_mcp_qa as mcpqa
    mcpqa.CHECKS.clear(); mcpqa.EVIDENCE.clear()
    async def run_mcp():
        async with asyncio.timeout(120):
            await mcpqa.workflow()
    asyncio.run(run_mcp())
    mcpqa.check('Complete test workflow', True)
    check('68 fresh MCP and SQL safety checks passed', len(mcpqa.CHECKS) == 68 and all(mcpqa.CHECKS.values()) and mcpqa.EVIDENCE['database_sha256'] == cfg['artifacts']['database/business_analytics.db'])
    check('All prior protected artifacts unchanged', held.verified()[2] == freeze and all(ev.sha(p) == h for p,h in before.items()))
    report = {'status':'PASS','passed':sum(checks.values()),'total':len(checks),'checks':checks,'freeze_sha256':freeze,'verified_at_utc':ev.now(),'gemini_requests':0,'protected_artifact_sha256':{p.relative_to(ROOT).as_posix():h for p,h in sorted(before.items())},'suite_details':{'reference_queries':references,'kpi_components':kpis,'business_replay':business,'impact_replay':scenario_checks,'security_classifications':scores,'presentation':ui_checks,'production_mcp':dict(mcpqa.CHECKS),'mcp_evidence':dict(mcpqa.EVIDENCE)},'scope':'Final deterministic release regression; fresh MCP communication and SQL policy tests; historical LLM outcomes re-scored without new model calls. Repeated tests are not unique coverage.'}
    ev.save(DEST,report)
    print(f'\nFINAL RELEASE QA: {report["passed"]}/{report["total"]} PASS')
    print('Fresh MCP and SQL safety QA: 68/68 PASS')
    print('Presentation regression: 24/24 PASS')
    print('Reference replay: 36/36 | KPI components: 15/15')
    print('Gemini requests: 0 | Protected artifacts unchanged')
    print('Report:', DEST)

if __name__ == '__main__':
    main()
