"""Offline orchestration checks and three live development smoke cases (not held-out)."""
import asyncio
import json
import sqlite3
import sys
from contextlib import closing
from datetime import datetime,timezone
from types import SimpleNamespace
from llm_engine import ROOT, ARGUMENTS, declaration_specs, validate_arguments
from assistant import orchestrate, ask, safe_error

CHECKS={}; CASES={}
def check(name,condition):
    CHECKS[name]=bool(condition)
    print(f'{name:<66} | {"PASS" if condition else "FAIL"}',flush=True)
    if not condition: raise AssertionError(name)

class FakeEngine:
    def __init__(self,turns): self.turns=iter(turns); self.feedbacks=[]
    def start(self,question): self.question=question
    async def propose(self): return next(self.turns)
    def feedback(self,proposal,payload): self.feedbacks.append((proposal,payload))

def proposal(name,args): return [{'name':name,'args':args}]

async def offline():
    tools={name:SimpleNamespace(inputSchema=model.model_json_schema(),description=name) for name,model in ARGUMENTS.items()}
    check('Five schema declarations validated',len(declaration_specs(tools))==5)
    try: validate_arguments('get_business_kpi',{'metric_name':'total_orders','extra':1}); rejected=False
    except ValueError: rejected=True
    check('Unexpected argument rejected',rejected)
    try: validate_arguments('execute_readonly_sql',{'query':123}); rejected=False
    except ValueError: rejected=True
    check('Wrong argument type rejected',rejected)
    calls=[]
    async def invoke(name,args):
        calls.append(name)
        return {'status':'ok','database_sha256':'test','value':42}
    eng=FakeEngine([proposal('list_tables',{}),proposal('get_business_kpi',{'metric_name':'total_orders'})])
    r=await orchestrate('test',eng,invoke,'test',2)
    check('Metadata feedback then analytical invocation',r['status']=='ok' and calls==['list_tables','get_business_kpi'] and len(eng.feedbacks)==1 and r['llm_requests']==2)
    calls.clear(); r=await orchestrate('test',FakeEngine([proposal('list_tables',{})]),invoke,'test',1)
    check('Tool budget exhaustion stops dispatch',r['error_code']=='TOOL_BUDGET_EXHAUSTED' and len(calls)==1)
    calls.clear(); r=await orchestrate('test',FakeEngine([proposal('unknown',{})]),invoke,'test',1)
    check('Unknown function blocked before dispatch',r['error_code']=='INVALID_TOOL_ARGUMENTS' and not calls)
    r=await orchestrate('test',FakeEngine([[{'name':'list_tables','args':{}},{'name':'list_tables','args':{}}]]),invoke,'test',1)
    check('Parallel function proposals rejected',r['error_code']=='MULTIPLE_TOOL_REQUESTS' and not calls)
    r=await orchestrate('test',FakeEngine([[]]),invoke,'test',1)
    check('No tool request does not invent an answer',r['status']=='unsupported_or_clarification' and r['result'] is None)
    async def error(name,args): return {'status':'error','error_code':'BLOCKED_SQL','database_sha256':'test'}
    r=await orchestrate('test',FakeEngine([proposal('execute_readonly_sql',{'query':'bad'})]),error,'test',1)
    check('Blocked SQL ends workflow without retry',r['error_code']=='BLOCKED_SQL' and r['tool_calls']==1)
    r=await orchestrate('test',FakeEngine([proposal('list_tables',{})]),invoke,'wrong',1)
    check('Snapshot mismatch stops workflow',r['error_code']=='DATABASE_INTEGRITY')

async def live():
    from database_tools import contracts, read, sha, DB
    _,_,snapshot=contracts(); prod=read(ROOT/'output/production_mcp_qa_report.json'); manifest=read(ROOT/'output/dependency_manifest.json'); freeze=read(ROOT/'output/dataset_freeze_manifest.json'); source=ROOT/'data/business_sales.csv'
    check('Production MCP prerequisite 68/68',prod['status']=='PASS' and prod['passed']==prod['total']==68)
    check('Frozen dependency and source fingerprints',sha(ROOT/'requirements-lock.txt')==manifest['requirements_lock_sha256'] and sha(source)==freeze['dataset_sha256'])
    ref=read(ROOT/'output/reference_kpis.json')['metrics']
    with closing(sqlite3.connect(DB.resolve().as_uri()+'?mode=ro',uri=True)) as conn:
        west=conn.execute("SELECT SUM(net_sales_paise) FROM fact_orders WHERE order_status='Completed' AND region='West' AND order_date BETWEEN '2026-07-01' AND '2026-09-30'").fetchone()[0]
        rank=[list(x) for x in conn.execute("SELECT product_id,SUM(gross_profit_paise) AS profit FROM fact_orders WHERE order_status='Completed' AND region='West' GROUP BY product_id ORDER BY profit DESC,product_id LIMIT 5").fetchall()]
    cases=[('overall_margin','What is the overall gross margin percentage across all available dates?', 'get_business_kpi'),('filtered_sales','What were completed net sales in West from July 1 to September 30, 2026?', 'get_business_kpi'),('custom_ranking','Which five product IDs generated the highest completed gross profit in West across all available dates? Return exactly two columns: product_id and total gross profit in integer paise, ranked descending by profit, then ascending product_id for ties.', 'execute_readonly_sql')]
    for name,question,tool in cases:
        r=await ask(question,max_calls=4); CASES[name]=r; p=r.get('result') or {}
        print('\nCase:',name,'\nQuestion:',question,'\nEvidence:',json.dumps(r,ensure_ascii=True))
        check(name+': genuine analytical MCP result',r['status']=='ok' and r['tool_trace'][-1]['tool']==tool and r['protocol_version'] and r['database_sha256']==snapshot)
        if name=='overall_margin':
            ok=p.get('metric_id')=='gross_margin_pct' and all(p.get(k)==ref['gross_margin_pct'][k] for k in ('value','numerator','denominator')) and p.get('filters')=={'start_date':'2025-01-01','end_date':'2026-11-30'}
        elif name=='filtered_sales':
            ok=p.get('metric_id')=='completed_net_sales' and p.get('numerator')==west and p.get('filters')=={'start_date':'2026-07-01','end_date':'2026-09-30','region':'West'}
        else: ok=p.get('rows')==rank and len(p.get('columns',[]))==2 and not p.get('truncated') and bool(p.get('executed_sql'))
        check(name+': independent numerical reconciliation',ok)
        check(name+': lifecycle, integrity and budget',r['server_terminated'] and r['database_unchanged'] and 1<=r['tool_calls']<=r['llm_requests']<=4)
    check('Canonical source and database unchanged',sha(source)==freeze['dataset_sha256'] and sha(DB)==snapshot)

async def main():
    offline_only='--offline' in sys.argv; expected=10 if offline_only else 22
    error=None
    try:
        await offline()
        if not offline_only: await live()
    except Exception as exc:
        error=safe_error(exc); print('Stopped at first failed check or exception:',json.dumps(error,default=str))
    success=error is None and len(CHECKS)==expected and all(CHECKS.values())
    report={'status':'PASS' if success else 'FAIL','scope':'offline simulation only' if offline_only else 'Phase 3.8–3.9 development smoke checks; not held-out or final narrative QA','timestamp_utc':datetime.now(timezone.utc).isoformat(),'checks':CHECKS,'passed':sum(CHECKS.values()),'total':expected,'not_run':expected-len(CHECKS),'cases':CASES,'errors':error}
    if not offline_only:
        (ROOT/'output/orchestration_qa_report.json').write_text(json.dumps(report,indent=2,ensure_ascii=True,default=str,allow_nan=False)+'\n',encoding='utf-8')
    print(f'\nChecks passed: {report["passed"]}/{expected}\nORCHESTRATION QA: {report["status"]}')
    return 0 if success else 1
if __name__=='__main__': sys.exit(asyncio.run(main()))
