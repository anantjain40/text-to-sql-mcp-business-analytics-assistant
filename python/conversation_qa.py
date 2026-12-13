"""Development checks for bounded correction, grounding and conversation (not held-out)."""
import asyncio
import json
import sqlite3
import sys
from contextlib import closing
from datetime import datetime,timezone
from assistant import ask,orchestrate,safe_error
from answer_grounding import render_answer,next_context,checked_context
from llm_engine import ROOT
from orchestration_qa import FakeEngine,proposal

CHECKS={}; CASES={}
def check(name,condition):
    CHECKS[name]=bool(condition)
    print(f'{name:<70} | {"PASS" if condition else "FAIL"}',flush=True)
    if not condition: raise AssertionError(name)

SNAP='fixture'
def sql_payload(rows,columns=None,truncated=False):
    return {'status':'ok','database_sha256':SNAP,'executed_sql':'SELECT 1 FROM fact_orders','columns':columns or ['total_paise'],'rows':rows,'row_count':len(rows),'truncated':truncated}
def outcome(p,question='Test business question'):
    return {'status':'ok','question':question,'database_sha256':SNAP,'result':p}
def kpi(value='18.28',unit='percent',metric='gross_margin_pct'):
    return {'status':'ok','database_sha256':SNAP,'metric_id':metric,'value':value,'unit':unit,'numerator':42,'denominator':0 if value is None else 230,'filters':{'region':'West','start_date':'2026-07-01','end_date':'2026-09-30'}}

async def offline():
    bad=proposal('execute_readonly_sql',{'query':'SELECT bad FROM fact_orders'})
    good=proposal('execute_readonly_sql',{'query':'SELECT SUM(net_sales_paise) FROM fact_orders'})
    calls=[]
    async def invoke(name,args):
        calls.append(args)
        if len(calls)==1: return {'status':'error','database_sha256':SNAP,'error_code':'SQL_EXECUTION','message':'no such column: bad'}
        return sql_payload([[300]])
    e=FakeEngine([bad,good]); r=await orchestrate('sales',e,invoke,SNAP,2)
    check('Ordinary unknown-column error corrected exactly once',r['status']=='ok' and r['correction_attempts']==1 and r['tool_calls']==2 and r['result']['rows']==[[300]])
    check('Correction feedback sanitized',len(e.feedbacks)==1 and 'no such column: bad' not in str(e.feedbacks[0][1]))
    async def syntax(name,args): return {'status':'error','database_sha256':SNAP,'error_code':'SQL_SYNTAX','message':'syntax error'}
    e=FakeEngine([bad,good]); r=await orchestrate('sales',e,syntax,SNAP,8)
    check('Second ordinary SQL error stops correction',r['status']=='error' and r['tool_calls']==2 and r['correction_attempts']==1 and len(e.feedbacks)==1)
    r=await orchestrate('sales',FakeEngine([bad]),syntax,SNAP,1)
    check('No correction beyond tool budget',r['status']=='error' and r['tool_calls']==1 and r['correction_attempts']==0)
    r=await orchestrate('sales',FakeEngine([bad,proposal('list_tables',{})]),syntax,SNAP,3)
    check('Correction cannot switch to metadata tool',r['error_code']=='CORRECTION_FAILED' and r['tool_calls']==1)
    for code in ('BLOCKED_SQL','BLOCKED_TABLE','BLOCKED_FUNCTION','QUERY_LIMIT','DATABASE_INTEGRITY'):
        async def blocked(name,args): return {'status':'error','database_sha256':SNAP,'error_code':code}
        e=FakeEngine([bad]); r=await orchestrate('test',e,blocked,SNAP,8)
        check('No retry: '+code,r['error_code']==code and r['tool_calls']==1 and not e.feedbacks)
    a=render_answer(outcome(kpi())); check('Scalar KPI number comes from exact structured value',a['rows']==[['gross_margin_pct','18.28','percent']] and '18.28%' in a['text'])
    a=render_answer(outcome(kpi(None))); check('Undefined KPI distinct from zero',a['kind']=='undefined' and 'NULL' in a['text'])
    a=render_answer(outcome(kpi(0,'orders','total_orders'))); check('Zero KPI remains numerical zero',a['kind']=='kpi' and a['rows'][0][1]==0)
    a=render_answer(outcome(sql_payload([]))); check('Empty SQL result distinct from zero',a['kind']=='empty' and not a['rows'])
    a=render_answer(outcome(sql_payload([[None]]))); check('SQL NULL distinctly rendered',a['kind']=='undefined')
    a=render_answer(outcome(sql_payload([['P001',12345],['P002',2345]],['product_id','profit_paise'],True)))
    check('Truncation, row order and exact paise evidence retained',a['truncated'] and a['rows']==[['P001',12345],['P002',2345]] and 'Results are truncated' in a['text'])
    a=render_answer({'status':'unsupported_or_clarification','error_code':'NO_TOOL_REQUEST','result':None}); check('Unsupported question cannot fabricate result',a['kind']=='unavailable' and not a['rows'])
    ctx=next_context(outcome(kpi(),'Sales in West Q3')); check('Context retains verified filters and metric',ctx['filters']['region']=='West' and ctx['previous_metric']=='gross_margin_pct')
    e=FakeEngine([good]); calls.clear()
    async def success(name,args): return sql_payload([[300]])
    r=await orchestrate('What about the same region?',e,success,SNAP,2,ctx)
    check('Follow-up receives bounded previous context',r['status']=='ok' and 'West' in e.question and 'Current question:' in e.question)
    e=FakeEngine([good]); r=await orchestrate('New question',e,success,SNAP,2,None)
    check('Fresh conversation does not inherit filters',r['status']=='ok' and e.question=='New question')
    e=FakeEngine([good]); r=await orchestrate('New question',e,success,'other',2,ctx)
    check('Context from another snapshot rejected',r['error_code']=='INVALID_CONTEXT' and r['tool_calls']==0)
    check('Failed request does not replace previous context',next_context({'status':'error'},ctx)==ctx)
    ctx2=next_context(outcome(sql_payload([['West',300],['South',200]],['region','sales_paise']),'Rank regions'))
    check('Dynamic result reference stores identifier not financial rows',ctx2['first_returned_identifiers']=={'region':'West'} and 'rows' not in ctx2 and ctx2['returned_rows']==2)

async def live():
    from database_tools import contracts,read,sha,DB
    _,_,snapshot=contracts(); source=ROOT/'data/business_sales.csv'; freeze=read(ROOT/'output/dataset_freeze_manifest.json'); prior=read(ROOT/'output/orchestration_qa_report.json')
    check('Prior live orchestration QA 22/22',prior['status']=='PASS' and prior['passed']==prior['total']==22)
    with closing(sqlite3.connect(DB.resolve().as_uri()+'?mode=ro',uri=True)) as conn:
        net,profit=conn.execute("SELECT SUM(net_sales_paise),SUM(gross_profit_paise) FROM fact_orders WHERE order_status='Completed' AND region='West' AND order_date BETWEEN '2026-07-01' AND '2026-09-30'").fetchone()
        rank=[list(x) for x in conn.execute("SELECT product_id,SUM(gross_profit_paise) AS profit FROM fact_orders WHERE order_status='Completed' AND region='West' GROUP BY product_id ORDER BY profit DESC, product_id LIMIT 5")]
    from mcp_client import open_session,call
    import psutil
    async with open_session() as (session,init):
        meta=await call(session,'list_tables',{})
        async def invoke(name,args): return await call(session,name,args)
        bad=proposal('execute_readonly_sql',{'query':'SELECT nonexistent_column FROM fact_orders'})
        good=proposal('execute_readonly_sql',{'query':"SELECT SUM(net_sales_paise) FROM fact_orders WHERE order_status='Completed' AND region='West' AND order_date BETWEEN '2026-07-01' AND '2026-09-30'"})
        engine=FakeEngine([bad,good])
        corrected=await orchestrate('fixture correction',engine,invoke,snapshot,2)
        check('Scripted correction through genuine MCP: first query fails and second reconciles',corrected['status']=='ok' and corrected['correction_attempts']==1 and corrected['tool_trace'][0]['error_code']=='SQL_EXECUTION' and corrected['result']['rows']==[[net]])
        CASES['scripted_correction']=corrected
    for _ in range(50):
        if not psutil.pid_exists(meta.server_pid): break
        await asyncio.sleep(.1)
    check('Scripted correction session terminated and database unchanged',not psutil.pid_exists(meta.server_pid) and sha(DB)==snapshot)
    from decimal import Decimal,ROUND_HALF_UP
    margin=str((Decimal(profit)*100/Decimal(net)).quantize(Decimal('.01'),rounding=ROUND_HALF_UP))
    expected_filters={'start_date':'2026-07-01','end_date':'2026-09-30','region':'West'}
    async def run(name,question,context=None):
        r=await ask(question,max_calls=3,context=context); CASES[name]=r
        print('\nCASE:',name,'\n',json.dumps(r,ensure_ascii=True,default=str),flush=True)
        check(name+': genuine successful workflow',r['status']=='ok' and r.get('server_terminated') and r.get('database_unchanged') and 1<=r['tool_calls']<=r['llm_requests']<=3)
        return r
    r=await run('initial_sales','What were completed net sales in West from July 1 to September 30, 2026?')
    p=r['result']; check('Initial sales exact result and grounded answer',p['metric_id']=='completed_net_sales' and p['numerator']==net and p['filters']==expected_filters and r['answer']['rows']==[[p['metric_id'],p['value'],p['unit']]])
    check('Context uses actual validated filters',r['context']['filters']==expected_filters)
    follow=await run('followup_margin','What about gross margin for the same region and period?',r['context'])
    p=follow['result']; check('Follow-up inherits filters and reconciles exact ratio',p['metric_id']=='gross_margin_pct' and p['filters']==expected_filters and p['value']==margin and p['numerator']==profit and p['denominator']==net and follow['answer']['rows']==[[p['metric_id'],p['value'],p['unit']]])
    independent=await run('new_ranking','Which five product IDs generated the highest completed gross profit in West across all available dates? Return exactly two columns: product_id and total gross profit in integer paise, ranked descending by profit, then ascending product_id for ties.')
    p=independent['result']; check('New conversation dynamic ranking and answer table reconcile',p.get('rows')==rank and independent['answer']['rows']==rank and not p['truncated'] and independent['tables_used']==['fact_orders'])
    check('Frozen source and database unchanged',sha(source)==freeze['dataset_sha256'] and sha(DB)==snapshot)

async def main():
    offline_only='--offline' in sys.argv; expected=23 if offline_only else 34; error=None
    try:
        await offline()
        if not offline_only: await live()
    except Exception as exc:
        error=safe_error(exc); print('Stopped at first failed check:',json.dumps(error,default=str))
    passed=sum(CHECKS.values()); success=error is None and len(CHECKS)==expected and passed==expected
    report={'status':'PASS' if success else 'FAIL','scope':'offline simulation only' if offline_only else 'Phase 3.10–3.12 development checks; not held-out evaluation','timestamp_utc':datetime.now(timezone.utc).isoformat(),'checks':CHECKS,'passed':passed,'total':expected,'not_run':expected-len(CHECKS),'cases':CASES,'errors':error}
    if not offline_only: (ROOT/'output/conversation_qa_report.json').write_text(json.dumps(report,indent=2,ensure_ascii=True,default=str,allow_nan=False)+'\n',encoding='utf-8')
    print(f'\nChecks passed: {passed}/{expected}\nCONVERSATION QA: {report["status"]}')
    return 0 if success else 1
if __name__=='__main__': sys.exit(asyncio.run(main()))
