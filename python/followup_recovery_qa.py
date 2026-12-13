"""Focused regression and live follow-up probe; does not replace canonical conversation QA."""
import asyncio
import json
import sqlite3
import sys
from contextlib import closing
from decimal import Decimal, ROUND_HALF_UP
from assistant import ask, orchestrate, safe_error
from answer_grounding import checked_context
from llm_engine import ROOT, ARGUMENTS, declaration_specs
from orchestration_qa import FakeEngine, proposal
from types import SimpleNamespace

CHECKS={}
def check(name,ok):
    CHECKS[name]=bool(ok)
    print(f'{name:<72} | {"PASS" if ok else "FAIL"}',flush=True)
    if not ok: raise AssertionError(name)

async def offline():
    snap='fixture'
    filters={'region':'West','start_date':'2026-07-01','end_date':'2026-09-30'}
    ctx={'database_sha256':snap,'previous_question':'Prior sales','previous_metric':'completed_net_sales','filters':filters}
    bad=proposal('get_business_kpi',{'metric_name':'gross_margin_pct','filters':filters,'start_date':'same period'})
    good=proposal('get_business_kpi',{'metric_name':'gross_margin_pct',**filters})
    calls=[]
    async def invoke(name,args):
        calls.append((name,args)); return {'status':'ok','database_sha256':snap,'value':'16.90'}
    e=FakeEngine([bad,good]); r=await orchestrate('Same region and period?',e,invoke,snap,2,ctx)
    check('Malformed contextual proposal repaired without dispatching bad arguments',r['status']=='ok' and r['argument_repair_attempts']==1 and r['tool_calls']==1 and r['llm_requests']==2 and calls==[('get_business_kpi',good[0]['args'])])
    issues=r['argument_diagnostics'][0]['issues']
    check('Diagnostics expose field and error type, not rejected values',{'field':'start_date','type':'string_too_long'} in issues and {'field':'<unexpected field>','type':'extra_forbidden'} in issues and 'same period' not in json.dumps(issues) and 'West' not in json.dumps(issues))
    check('Provider request timings recorded',len(r['provider_request_seconds'])==2 and all(t>=0 for t in r['provider_request_seconds']))
    calls.clear(); e=FakeEngine([bad,bad]); r=await orchestrate('Follow-up',e,invoke,snap,3,ctx)
    check('Second invalid argument proposal stops without MCP invocation',r['error_code']=='INVALID_TOOL_ARGUMENTS' and r['llm_requests']==2 and r['argument_repair_attempts']==1 and not calls)
    e=FakeEngine([bad,proposal('execute_readonly_sql',{'query':'SELECT 1'})]); r=await orchestrate('Follow-up',e,invoke,snap,3,ctx)
    check('Argument repair cannot switch tools',r['error_code']=='INVALID_TOOL_ARGUMENTS' and not calls)
    e=FakeEngine([bad]); r=await orchestrate('Follow-up',e,invoke,snap,1,ctx)
    check('Argument repair respects request budget',r['error_code']=='INVALID_TOOL_ARGUMENTS' and r['llm_requests']==1 and not e.feedbacks and not calls)
    e=FakeEngine([bad]); r=await orchestrate('New question',e,invoke,snap,3,None)
    check('Fresh request retains original strict rejection behaviour',r['error_code']=='INVALID_TOOL_ARGUMENTS' and r['llm_requests']==1 and not calls)
    e=FakeEngine([proposal('unknown',{})]); r=await orchestrate('Follow-up',e,invoke,snap,3,ctx)
    check('Unknown tool cannot trigger argument repair',r['error_code']=='INVALID_TOOL_ARGUMENTS' and r['llm_requests']==1 and not calls)
    tools={name:SimpleNamespace(inputSchema=model.model_json_schema(),description=name) for name,model in ARGUMENTS.items()}
    spec=next(x for x in declaration_specs(tools) if x['name']=='get_business_kpi')
    check('KPI schema describes literal date and filter fields',all('description' in field for field in spec['parameters_json_schema']['properties'].values()) and 'YYYY-MM-DD' in spec['parameters_json_schema']['properties']['start_date']['description'])

async def live():
    from database_tools import contracts,read,sha,DB
    _,_,snapshot=contracts()
    saved=read(ROOT/'output/conversation_qa_report.json')
    initial=saved['cases']['initial_sales']
    expected={'region':'West','start_date':'2026-07-01','end_date':'2026-09-30'}
    ctx=checked_context(initial['context'],snapshot)
    check('Previous live sales result and verified context reusable',initial['status']=='ok' and initial['database_unchanged'] and initial['server_terminated'] and initial['database_sha256']==snapshot and initial['result']['metric_id']=='completed_net_sales' and initial['result']['filters']==ctx['filters']==expected)
    with closing(sqlite3.connect(DB.resolve().as_uri()+'?mode=ro',uri=True)) as conn:
        net,profit=conn.execute("SELECT SUM(net_sales_paise),SUM(gross_profit_paise) FROM fact_orders WHERE order_status='Completed' AND region=? AND order_date BETWEEN ? AND ?",(expected['region'],expected['start_date'],expected['end_date'])).fetchone()
    check('Saved sales numerator independently reconciles',initial['result']['numerator']==net)
    margin=str((Decimal(profit)*100/Decimal(net)).quantize(Decimal('.01'),rounding=ROUND_HALF_UP))
    r=await ask('What about gross margin for the same region and period?',max_calls=2,context=ctx)
    print('\nFOLLOW-UP EVIDENCE:\n'+json.dumps(r,indent=2,ensure_ascii=True,default=str),flush=True)
    # Always retain the live diagnostic evidence, even if verification fails.
    (ROOT/'output/followup_recovery_evidence.json').write_text(json.dumps(r,indent=2,ensure_ascii=True,default=str)+'\n',encoding='utf-8')
    check('Genuine live follow-up succeeded',r['status']=='ok' and r.get('tool_trace') and r['tool_trace'][-1]['tool']=='get_business_kpi')
    p=r['result']; check('Follow-up metric, filters and exact reference values match',p['metric_id']=='gross_margin_pct' and p['filters']==expected and p['numerator']==profit and p['denominator']==net and p['value']==margin and r['answer']['rows']==[[p['metric_id'],p['value'],p['unit']]])
    check('Live lifecycle, database and request limits verified',r['server_terminated'] and r['database_unchanged'] and sha(DB)==snapshot and 1<=r['tool_calls']<=r['llm_requests']<=2 and r['argument_repair_attempts']<=1)

async def main():
    offline_only='--offline' in sys.argv; target=9 if offline_only else 14
    try:
        await offline()
        if not offline_only: await live()
    except Exception as exc:
        print('Stopped:',json.dumps(safe_error(exc),default=str))
    passed=sum(CHECKS.values()); ok=passed==target and len(CHECKS)==target
    print(f'\nChecks passed: {passed}/{target}\nFOLLOW-UP RECOVERY QA: {"PASS" if ok else "FAIL"}')
    return 0 if ok else 1
if __name__=='__main__': sys.exit(asyncio.run(main()))
