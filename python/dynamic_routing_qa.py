"""Offline regression for bounded dynamic-only KPI rerouting. No provider calls."""
import asyncio
from types import SimpleNamespace
from assistant import orchestrate
from llm_engine import ARGUMENTS, DYNAMIC_ONLY_METRICS, SCALAR_METRIC_IDS, declaration_specs
from orchestration_qa import FakeEngine, proposal

checks = {}
def check(name, ok):
    checks[name] = bool(ok)
    print(f'{name:<75} | {"PASS" if ok else "FAIL"}', flush=True)
    if not ok: raise AssertionError(name)

async def main():
    snapshot = 'fixture'
    sql = proposal('execute_readonly_sql', {'query':'SELECT COUNT(*) FROM fact_orders'})
    async def run(metric, turns, budget=4, first_code='DYNAMIC_REQUIRED', sql_code=None, bad_snapshot=False, mismatch=False):
        calls=[]
        async def invoke(name,args):
            calls.append(name)
            if name=='get_business_kpi':
                return {'status':'error','error_code':first_code,'metric_id':('other' if mismatch else metric),'database_sha256':('wrong' if bad_snapshot else snapshot)}
            return {'status':'error' if sql_code else 'ok','error_code':sql_code,'database_sha256':snapshot,'message':'no such column: bad' if sql_code=='SQL_EXECUTION' else None}
        e=FakeEngine([proposal('get_business_kpi',{'metric_name':metric}),*turns])
        r=await orchestrate('Synthetic routing regression question',e,invoke,snapshot,budget)
        return r,calls,e
    for metric in sorted(DYNAMIC_ONLY_METRICS):
        r,c,e=await run(metric,[sql])
        check('Approved dynamic-only reroute: '+metric,r['status']=='ok' and c==['get_business_kpi','execute_readonly_sql'] and r['llm_requests']==2 and r['routing_recovery_attempts']==1 and r['correction_attempts']==0 and e.feedbacks[0][1]['error_code']=='DYNAMIC_REQUIRED')
    m='sales_growth_pct'
    r,c,e=await run(m,[],1)
    check('No reroute beyond request budget',r['error_code']=='DYNAMIC_REQUIRED' and c==['get_business_kpi'] and not e.feedbacks)
    r,c,e=await run(m,[proposal('get_business_kpi',{'metric_name':m})])
    check('Repeated unsupported KPI proposal blocked before dispatch',r['error_code']=='ROUTING_FAILED' and c==['get_business_kpi'])
    r,c,e=await run(m,[proposal('list_tables',{})])
    check('Rerouting cannot switch to metadata tool',r['error_code']=='ROUTING_FAILED' and c==['get_business_kpi'])
    r,c,e=await run(m,[[]])
    check('Absent rerouting proposal does not invent a result',r['error_code']=='ROUTING_FAILED' and r['result'] is None)
    r,c,e=await run('unknown_metric',[])
    check('Unapproved metric cannot trigger rerouting',r['error_code']=='DYNAMIC_REQUIRED' and not e.feedbacks)
    r,c,e=await run(m,[],mismatch=True)
    check('Mismatched tool metric cannot trigger rerouting',r['error_code']=='DYNAMIC_REQUIRED' and not e.feedbacks)
    r,c,e=await run(m,[],bad_snapshot=True)
    check('Snapshot mismatch stops before rerouting',r['error_code']=='DATABASE_INTEGRITY' and not e.feedbacks)
    r,c,e=await run(m,[],first_code='INVALID_FILTER')
    check('Invalid filter cannot trigger rerouting',r['error_code']=='INVALID_FILTER' and not e.feedbacks)
    r,c,e=await run(m,[sql],sql_code='BLOCKED_SQL')
    check('SQL safety rejection stops rerouting workflow',r['error_code']=='BLOCKED_SQL' and len(c)==2 and r['llm_requests']==2)
    r,c,e=await run(m,[sql,sql],sql_code='SQL_EXECUTION')
    check('Ordinary SQL correction remains bounded after reroute',r['error_code']=='SQL_EXECUTION' and len(c)==3 and r['routing_recovery_attempts']==1 and r['correction_attempts']==1)
    tools={name:SimpleNamespace(inputSchema=model.model_json_schema(),description=name) for name,model in ARGUMENTS.items()}
    spec={x['name']:x for x in declaration_specs(tools)}
    check('Tool descriptions distinguish 12 scalar and 3 dynamic metrics',len(SCALAR_METRIC_IDS)==12 and all(m in spec['get_business_kpi']['description'] for m in SCALAR_METRIC_IDS) and all(m in spec['execute_readonly_sql']['description'] for m in DYNAMIC_ONLY_METRICS))
    print(f'\nDYNAMIC ROUTING QA: {sum(checks.values())}/{len(checks)} PASS')
if __name__=='__main__': asyncio.run(main())
