"""Validate the saved Project 16 notebook after a user-confirmed Restart & Run All.
No model calls; writes only the notebook QA receipt on success.
"""
import hashlib
import json
import re
from pathlib import Path
from datetime import datetime, timezone
from dotenv import dotenv_values
import evaluate_heldout as held
import evaluate_assistant as ev
import build_executive_report as executive

ROOT = Path(__file__).resolve().parents[1]
OUT = ROOT / 'output'
NOTEBOOK = ROOT / 'notebooks/text_to_sql_mcp_analytics.ipynb'
EXPECTED_SOURCE = '4d7021960ab458ae27ba902aa48477a73dadaeb0ee69e36eae99739ab91a36af'


def source(cell):
    value = cell['source']
    return ''.join(value) if isinstance(value, list) else value


def text_outputs(cell):
    return '\n'.join(''.join(o.get('text', '')) for o in cell.get('outputs', []) if o.get('output_type') == 'stream')


def structural_checks(nb):
    cells = nb['cells']
    code = [c for c in cells if c['cell_type'] == 'code']
    digest = hashlib.sha256(json.dumps([(c['cell_type'], source(c)) for c in cells], ensure_ascii=False, separators=(',', ':')).encode()).hexdigest()
    headings = [source(c).splitlines()[0] for c in cells if c['cell_type'] == 'markdown' and source(c).startswith('## ')]
    syntax_ok = True
    try:
        for i,c in enumerate(code): compile(source(c), f'notebook_cell_{i+1}', 'exec')
    except SyntaxError:
        syntax_ok = False
    last = text_outputs(code[-1]) if code else ''
    match = re.search(r'NOTEBOOK ANALYTICAL QA: (\d+)/(\d+) PASS', last)
    counts = [c.get('execution_count') for c in code]
    checks = {
        'Exact delivered notebook source': digest == EXPECTED_SOURCE,
        'All 34 numbered sections present': len(headings) == 34 and all(h.startswith(f'## {i}. ') for i,h in enumerate(headings,1)),
        'Expected 24 executable and 35 Markdown cells': len(code) == 24 and len(cells) == 59,
        'No blank or duplicate cells': all(source(c).strip() for c in cells) and len({source(c) for c in cells}) == len(cells),
        'All Python cells compile': syntax_ok,
        'Saved execution counts consecutive from fresh kernel': counts == list(range(1,len(code)+1)),
        'No stored execution errors': all(o.get('output_type') != 'error' for c in code for o in c.get('outputs',[])),
        'Final analytical QA receipt present': bool(match and int(match[1]) == int(match[2]) > 0 and 'NOTEBOOK RUN ALL: PASS' in last),
        'Recorded zero generation requests and unchanged artifacts': 'Gemini requests: 0 | Canonical artifacts unchanged' in last,
    }
    return checks, last, digest, (int(match[1]) if match else None)


def main():
    original = NOTEBOOK.read_bytes()
    nb = json.loads(original)
    checks, last, source_hash, analytical_count = structural_checks(nb)
    key = dotenv_values(ROOT / '.env').get('LLM_API_KEY')
    # Never print secret values or notebook contents during screening.
    checks['Configured credential absent from notebook'] = bool(key) and key not in json.dumps(nb, ensure_ascii=False)
    manifest, _, freeze = held.verified()
    checks['Saved run receipt matches current freeze'] = f'Freeze SHA-256: {freeze}' in last
    qa = ev.read(OUT / 'executive_report_qa.json')
    paths = {k: OUT / n for k,n in executive.NAMES.items()}
    hashes = {k: ev.sha(p) for k,p in paths.items()}
    data = {k: ev.read(p) for k,p in paths.items()}
    checks['Executive and analytical evidence verified'] = qa['status']=='PASS' and qa['passed']==qa['total']==21 and qa['source_sha256']==hashes and qa['freeze_sha256']==freeze and all(executive.checks_for(data, hashes, freeze, manifest['state']['configuration']).values()) and all(ev.sha(ROOT / p)==h for p,h in qa['artifact_sha256'].items())
    checks['Notebook bytes unchanged during verifier'] = NOTEBOOK.read_bytes() == original
    for name, ok in checks.items():
        print(f'{name:<70} | {"PASS" if ok else "FAIL"}')
    if not all(checks.values()):
        raise SystemExit('NOTEBOOK SAVED QA: FAIL; no receipt written.')
    report = {'status':'PASS','passed':sum(checks.values()),'total':len(checks),'checks':checks,'notebook_path':NOTEBOOK.relative_to(ROOT).as_posix(),'notebook_sha256':hashlib.sha256(original).hexdigest(),'notebook_source_sha256':source_hash,'freeze_sha256':freeze,'analytical_checks_reported':analytical_count,'code_cells':24,'markdown_cells':35,'sections':34,'verified_at_utc':datetime.now(timezone.utc).isoformat(),'gemini_requests':0,'scope':'Saved notebook verification after user-confirmed Restart & Run All; execution counts and saved receipt are evidence, not independent proof of kernel history.'}
    dest = OUT / 'notebook_qa_report.json'
    ev.save(dest, report)
    print(f'NOTEBOOK SAVED QA: {report["passed"]}/{report["total"]} PASS')
    print('Notebook analytical checks reported:', analytical_count)
    print('Report:', dest)
    print('Gemini requests: 0')

if __name__ == '__main__':
    main()
