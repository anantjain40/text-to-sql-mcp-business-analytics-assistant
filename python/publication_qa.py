"""Read-only publication screening. Writes an ignored local manifest, never commits or pushes."""
from pathlib import Path, PurePosixPath
from datetime import datetime, timezone
import argparse
import hashlib
import json
import re
from dotenv import dotenv_values

ROOT = Path(__file__).resolve().parents[1]
OUT = ROOT / 'output'
RECEIPT = OUT / 'publication_qa_report.json'
FINAL = OUT / 'final_release_qa_report.json'
FREEZE = OUT / 'evaluation_configuration_freeze.json'
ROOT_FILES = ('README.md', '.gitignore', '.gitattributes', '.env.example', 'requirements.txt', 'requirements-lock.txt', 'app.py', '.streamlit/config.toml', 'docs/business_requirements.md', 'output/reports/technical_verification.md', 'output/final_release_qa_report.json')
SCRIPTS = ('environment_qa', 'generate_data', 'audit_dataset', 'build_database', 'build_semantic_layer', 'database_tools', 'sql_guardrails', 'mcp_server', 'mcp_client', 'llm_engine', 'assistant', 'answer_grounding', 'production_mcp_qa', 'orchestration_qa', 'conversation_qa', 'followup_recovery_qa', 'dynamic_routing_qa', 'sql_argument_repair_qa', 'build_evaluation_benchmark', 'evaluate_assistant', 'evaluate_heldout', 'evaluate_security', 'copilot_presentation', 'copilot_ui_qa', 'business_investigation', 'operational_impact', 'build_executive_report', 'verify_clean_notebook', 'final_release_qa', 'publication_qa', 'end_to_end_smoke')
SCREENSHOTS = ('01_business_overview', '02_scalar_kpi', '03_context_gross_profit', '04_context_gross_margin', '05_regional_sales_chart', '06_monthly_sales_trend', '07_product_ranking', '08_security_rejection', '09_unsupported_date', '10_overall_margin')
CREDENTIAL_PATTERNS = (rb'AIza[0-9A-Za-z_-]{35}', rb'gh[pousr]_[A-Za-z0-9]{30,}', rb'github_pat_[A-Za-z0-9_]{35,}', rb'-----BEGIN (?:RSA |EC |OPENSSH |DSA )?PRIVATE KEY-----', rb'AKIA[0-9A-Z]{16}')
# The scanner's own regex source intentionally contains no complete credential.


def read(path):
    return json.loads(path.read_text(encoding='utf-8-sig'))


def sha(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def require(condition, message):
    if not condition:
        raise RuntimeError(message)


def safe_rel(name):
    if not isinstance(name, str) or '\\' in name or ':' in name:
        return False
    p = PurePosixPath(name)
    parts = p.parts
    if not parts or p.is_absolute() or p.as_posix() != name or '..' in parts:
        return False
    if any(x.lower() in {'.git', '.venv', 'venv', '__pycache__', '.vscode', '.ipynb_checkpoints', 'debug', 'raw_llm_responses', 'private'} for x in parts):
        return False
    if any(x.lower().startswith('.env') and x != '.env.example' for x in parts):
        return False
    if any(re.search(r'interview|before_recovery|credential|secret|backup|\.bak$|\.log$|\.tmp$', x, re.I) for x in parts):
        return False
    return True


def protected_path(name):
    p = PurePosixPath(name)
    return safe_rel(name) and (name in {'requirements-lock.txt','data/business_sales.csv','database/business_analytics.db','notebooks/text_to_sql_mcp_analytics.ipynb'} or (p.parts[0] in {'config','evaluation','python'} and p.suffix in {'.json','.py'}) or (p.parts[0]=='output' and p.suffix in {'.json','.md','.html','.js'}))


def credentials_found(data, key):
    return bool(key and key in data) or any(re.search(p, data) for p in CREDENTIAL_PATTERNS)


def candidate_paths(protected):
    require(all(protected_path(p) for p in protected), 'Unexpected or private protected path; inspect the final release manifest locally.')
    names = set(protected) | set(ROOT_FILES) | {'python/'+p+'.py' for p in SCRIPTS} | {'output/screenshots/publication/'+p+'.webp' for p in SCREENSHOTS}
    require(all(safe_rel(p) for p in names), 'Unsafe publication path.')
    return sorted(names)


def local_path(rel):
    path = ROOT / rel
    require(path.is_file() and path.resolve().is_relative_to(ROOT.resolve()) and not any(p.is_symlink() for p in [path, *path.parents] if p != ROOT and p.is_relative_to(ROOT)), 'Missing or unsafe release file: '+rel)
    return path


def doc_links_ok(path, candidates):
    # Check local Markdown link targets (README and technical document only).
    for target in re.findall(r'\]\(([^)]+)\)', path.read_text(encoding='utf-8')):
        if target.startswith(('https://','http://','#')):
            continue
        dest = (path.parent / target.split('#',1)[0]).resolve()
        if not dest.is_relative_to(ROOT.resolve()) or dest.relative_to(ROOT.resolve()).as_posix() not in candidates:
            return False
    return True


def offline():
    tests = {
        'Normal release paths accepted': safe_rel('python/assistant.py') and safe_rel('.env.example'),
        'Private and traversal paths rejected': all(not safe_rel(x) for x in ['.env','.env.local','../secret.txt','output/debug/raw.json','docs/interview_guide.md','output/end_to_end_smoke_before_recovery.py.bak','C:/x','a\\b','/etc/passwd']),
        'Protected file types constrained': protected_path('output/reports/executive_decision_report.md') and not protected_path('output/private/file.json') and not protected_path('output/raw.log'),
        'Actual configured secret detected': credentials_found(b'prefix sample-test-secret suffix', b'sample-test-secret'),
        'Credential pattern detection': credentials_found(b'AIza'+b'Z'*35,b''),
        'Ordinary source unaffected': not credentials_found(b'LLM_API_KEY=\n# placeholder',b'sample-test-secret'),
        'Candidate names deduplicated': len(candidate_paths({'requirements-lock.txt':'test'}))==len(set(candidate_paths({'requirements-lock.txt':'test'}))),
    }
    for name,ok in tests.items():
        print(name,'|','PASS' if ok else 'FAIL')
    require(all(tests.values()),'Offline screening test failed')
    print(f'OFFLINE PUBLICATION QA: {len(tests)}/{len(tests)} PASS')


def audit(verify_only=False):
    checks={}
    def check(name,ok):
        checks[name]=bool(ok)
        print(f'{name:<67} | {"PASS" if ok else "FAIL"}',flush=True)
        require(ok,name)
    import evaluate_heldout as held
    manifest, _, freeze = held.verified()
    report = read(FINAL)
    check('Final release receipt and freeze match', report['status']=='PASS' and report['passed']==report['total']==22 and len(report['checks'])==22 and all(report['checks'].values()) and report['freeze_sha256']==freeze)
    protected=report['protected_artifact_sha256']
    check('All protected release bytes match', bool(protected) and all(protected_path(n) and sha(local_path(n))==h for n,h in protected.items()))
    names=candidate_paths(protected)
    paths={n:local_path(n) for n in names}
    check('All publication files present and constrained', len(paths)==len(names))
    env=dotenv_values(ROOT/'.env'); example=dotenv_values(ROOT/'.env.example')
    key=env.get('LLM_API_KEY')
    rt=manifest['state']['runtime']; cfg=manifest['state']['configuration']
    expected={'LLM_PROVIDER':cfg['provider'],'LLM_MODEL':cfg['model'],'DATABASE_PATH':rt['database_path'],'MAX_QUERY_ROWS':rt['max_query_rows'],'MAX_TOOL_CALLS':rt['max_tool_calls']}
    check('Public environment template matches frozen settings', bool(key) and set(example)==set(expected)|{'LLM_API_KEY'} and example.get('LLM_API_KEY')=='' and all(example.get(k)==v for k,v in expected.items()))
    flagged=[n for n,p in paths.items() if credentials_found(p.read_bytes(),key.encode())]
    if flagged: print('Screening requires local inspection of these filenames only:', *flagged,sep='\n')
    check('No configured key or recognized credential pattern in candidates', not flagged)
    check('README and technical evidence links resolve', all(doc_links_ok(ROOT/n,set(names)) for n in ('README.md','output/reports/technical_verification.md')))
    check('Byte-preserving Git attributes present', '* -text' in (ROOT/'.gitattributes').read_text(encoding='utf-8').splitlines())
    ignore=(ROOT/'.gitignore').read_text(encoding='utf-8').splitlines()
    check('Local secret and temporary-file ignore rules present', all(x in ignore for x in ('.env','.env.*','!.env.example','.venv/','*.bak','output/raw_llm_responses/','docs/*interview*','output/publication_qa_report.json')))
    check('Publication screenshots and figures present', all(paths['output/screenshots/publication/'+p+'.webp'].read_bytes()[:4]==b'RIFF' for p in SCREENSHOTS) and len([p for p in names if p.startswith('output/figures/') and p.endswith('.html')])==8 and 'output/figures/plotly.min.js' in paths)
    check('All publication files below 50 MiB', all(p.stat().st_size<50*1024**2 for p in paths.values()))
    entries={n:{'sha256':sha(p),'bytes':p.stat().st_size} for n,p in paths.items()}
    check('Frozen configuration remains verified', held.verified()[2]==freeze and all(sha(local_path(n))==h for n,h in protected.items()))
    if verify_only:
        previous=read(RECEIPT)
        require(previous['status']=='PASS' and previous['freeze_sha256']==freeze and previous['files']==entries,'Publication file set changed after audit; inspect before staging.')
        print('PUBLICATION MANIFEST VERIFIED')
        return
    # No staging, deletion, rewriting of evidence or network operations.
    receipt={'status':'PASS','passed':sum(checks.values()),'total':len(checks),'checks':checks,'freeze_sha256':freeze,'verified_at_utc':datetime.now(timezone.utc).isoformat(),'files':entries,'file_count':len(entries),'total_bytes':sum(v['bytes'] for v in entries.values()),'scope':'Explicit candidate list, configured-key and common token pattern screening only; manual review of screenshots, local paths and Git history is still required. No commit or push.'}
    temp=RECEIPT.with_suffix('.tmp');temp.write_text(json.dumps(receipt,indent=2)+'\n',encoding='utf-8');temp.replace(RECEIPT)
    print(f'PUBLICATION QA: {receipt["passed"]}/{receipt["total"]} PASS')
    print('Publication candidates:',receipt['file_count'])
    print('Publication size MiB:',round(receipt['total_bytes']/1024**2,2))
    print('Report:',RECEIPT)
    print('Gemini requests: 0 | No Git staging or deletion performed')


if __name__=='__main__':
    p=argparse.ArgumentParser(description=__doc__);g=p.add_mutually_exclusive_group(required=True);g.add_argument('--offline',action='store_true');g.add_argument('--audit',action='store_true');g.add_argument('--verify',action='store_true');a=p.parse_args()
    if a.offline: offline()
    else: audit(a.verify)
