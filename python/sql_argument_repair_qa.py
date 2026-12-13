"""Regression for bounded SQL argument-shape repair. No provider requests."""
import asyncio
import json
from types import SimpleNamespace
from assistant import orchestrate
from llm_engine import ARGUMENTS, declaration_specs
from orchestration_qa import FakeEngine, proposal

async def main():
    checks={}
    def check(name,ok):
        checks[name]=bool(ok)
        print(f'{name:<72} | {"PASS" if ok else "FAIL"}')
        if not ok: raise AssertionError(name)
    snap='fixture'
    bad=proposal('execute_readonly_sql',{'unexpected_private_key':'DO_NOT_LOG'})
    good=proposal('execute_readonly_sql',{'query':'SELECT COUNT(*) FROM fact_orders'})
    async def run(turns,budget=4,code=None):
        calls=[]
        async def invoke(name,args):
            calls.append((name,args))
            return {'status':'error' if code else 'ok','error_code':code,'database_sha256':snap,'message':'no such column: bad' if code=='SQL_EXECUTION' else None}
        engine=FakeEngine(turns)
        result=await orchestrate('Synthetic analytical request',engine,invoke,snap,budget)
        return result,calls,engine
    r,c,e=await run([bad,good])
    check('Missing query plus extra field repaired with one valid dispatch',r['status']=='ok' and r['llm_requests']==2 and r['argument_repair_attempts']==1 and c==[('execute_readonly_sql',good[0]['args'])])
    check('Diagnostics name known SQL tool and hide unexpected keys and values',r['argument_diagnostics'][0]['tool']=='execute_readonly_sql' and 'DO_NOT_LOG' not in json.dumps(r['argument_diagnostics']) and 'unexpected_private_key' not in json.dumps(r['argument_diagnostics']) and 'DO_NOT_LOG' not in json.dumps(e.feedbacks[0][1]))
    r,c,e=await run([bad,bad])
    check('Second invalid proposal stops',r['error_code']=='INVALID_TOOL_ARGUMENTS' and r['llm_requests']==2 and not c)
    r,c,e=await run([bad,proposal('list_tables',{})])
    check('Repair cannot change tools',r['error_code']=='INVALID_TOOL_ARGUMENTS' and not c)
    r,c,e=await run([bad],1)
    check('Repair respects request budget',r['error_code']=='INVALID_TOOL_ARGUMENTS' and not c and not e.feedbacks)
    r,c,e=await run([bad,[]])
    check('No replacement proposal cannot invent a result',r['error_code']=='INVALID_TOOL_ARGUMENTS' and r['result'] is None and not c)
    r,c,e=await run([bad,good],code='BLOCKED_SQL')
    check('Repaired request still subject to SQL policy rejection',r['error_code']=='BLOCKED_SQL' and r['llm_requests']==2 and len(c)==1)
    r,c,e=await run([proposal('execute_readonly_sql',{'query':123}),good])
    check('Wrong query type repaired without dispatching malformed input',r['status']=='ok' and len(c)==1 and r['argument_repair_attempts']==1)
    r,c,e=await run([proposal('execute_readonly_sql',{'query':'x'*8001})])
    check('Oversized query rejected without repair',r['error_code']=='INVALID_TOOL_ARGUMENTS' and not c and not e.feedbacks)
    r,c,e=await run([good,bad],code='SQL_EXECUTION')
    check('SQL correction cannot trigger an additional argument repair',r['error_code']=='INVALID_TOOL_ARGUMENTS' and len(c)==1 and r['argument_repair_attempts']==0)
    r,c,e=await run([proposal('get_business_kpi',{'metric_name':'total_orders','extra':1})])
    check('Fresh invalid scalar KPI remains rejected',r['error_code']=='INVALID_TOOL_ARGUMENTS' and not c and not e.feedbacks)
    tools={n:SimpleNamespace(inputSchema=m.model_json_schema(),description=n) for n,m in ARGUMENTS.items()}
    spec=next(s for s in declaration_specs(tools) if s['name']=='execute_readonly_sql')
    check('Native SQL declaration has exactly one documented required field',set(spec['parameters_json_schema']['properties'])=={'query'} and spec['parameters_json_schema']['required']==['query'] and 'only argument' in spec['parameters_json_schema']['properties']['query']['description'].lower())
    print(f'\nSQL ARGUMENT REPAIR QA: {sum(checks.values())}/{len(checks)} PASS')
if __name__=='__main__': asyncio.run(main())
