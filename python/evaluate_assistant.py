"""Phase 4.2 development-only evaluation with atomic per-case checkpoints.
No reference SQL, expected values, or held-out questions are passed to ask().
Semantic and presentation review remain separate from automated result comparison.
"""
import argparse
import asyncio
import hashlib
import json
import math
import statistics
import time
from datetime import datetime, timezone
from decimal import Decimal, InvalidOperation
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
BENCHMARK = ROOT / 'evaluation/text_to_sql_questions.json'
REPORT = ROOT / 'output/development_evaluation_report.json'
FILES = ['requirements-lock.txt','config/schema_dictionary.json','config/business_metrics.json',
         'database/business_analytics.db','data/business_sales.csv','evaluation/text_to_sql_questions.json',
         'python/assistant.py','python/llm_engine.py','python/answer_grounding.py','python/mcp_client.py',
         'python/mcp_server.py','python/database_tools.py','python/sql_guardrails.py','python/evaluate_assistant.py']
DATA_TOOLS = {'get_business_kpi','execute_readonly_sql'}
MAX_CALLS = 4

def sha(path): return hashlib.sha256(path.read_bytes()).hexdigest()
def read(path): return json.loads(path.read_text(encoding='utf-8-sig'))
def now(): return datetime.now(timezone.utc).isoformat()
def require(ok, message):
    if not ok: raise RuntimeError(message)

def save(path, data):
    path.parent.mkdir(parents=True, exist_ok=True)
    temp = path.with_suffix(path.suffix + '.tmp')
    temp.write_text(json.dumps(data, indent=2, ensure_ascii=True, allow_nan=False)+'\n', encoding='utf-8')
    temp.replace(path)

def fingerprint():
    from dotenv import dotenv_values
    env = dotenv_values(ROOT/'.env')
    require(env.get('LLM_PROVIDER')=='gemini' and env.get('LLM_MODEL')=='gemini-3.5-flash-lite' and bool(env.get('LLM_API_KEY')), 'Verified Gemini configuration required.')
    calls = min(MAX_CALLS, int(env.get('MAX_TOOL_CALLS') or 8))
    require(1<=calls<=MAX_CALLS, 'Invalid configured tool-call budget.')
    return {'provider':'gemini','model':env['LLM_MODEL'],'max_calls':calls,
            'artifacts':{p:sha(ROOT/p) for p in FILES},'generation_settings':'Existing llm_engine.py; fingerprinted; no changes'}

def verify_prerequisites(config):
    b=read(BENCHMARK); p=read(ROOT/'output/benchmark_preparation_report.json')
    dep=read(ROOT/'output/dependency_manifest.json'); conv=read(ROOT/'output/conversation_qa_report.json')
    sem=read(ROOT/'output/semantic_layer_qa_report.json')
    art=config['artifacts']
    require(p['status']=='PASS' and p['passed']==p['total']==45 and p['benchmark_sha256']==art['evaluation/text_to_sql_questions.json'], 'Benchmark QA or hash mismatch.')
    require(b['source_sha256']==p['source_sha256']==art['data/business_sales.csv'] and b['database_sha256']==p['database_sha256']==art['database/business_analytics.db'], 'Frozen source or database changed.')
    require(dep['status']=='PASS' and dep['requirements_lock_sha256']==art['requirements-lock.txt'], 'Dependency lock changed.')
    require(conv['status']=='PASS' and conv['passed']==conv['total']==34, 'Conversation QA prerequisite failed.')
    require(sem['status']=='PASS' and sem['passed']==sem['total']==52 and all(sha(ROOT/path)==digest for path,digest in sem['evidence']['artifact_sha256'].items()), 'Verified semantic artifacts changed.')
    questions=[q for q in b['analytical_questions'] if q['split']=='development']
    require(len(questions)==len({q['question_id'] for q in questions})==12 and all(q['question_id'].startswith('D') for q in questions), 'Development split invalid.')
    return questions

def number(x, allow_string=False):
    if isinstance(x,bool) or not isinstance(x, (int,float,Decimal,str) if allow_string else (int,float,Decimal)): raise ValueError('Not numeric')
    v=Decimal(str(x))
    if not v.is_finite(): raise ValueError('Nonfinite number')
    return v

def equal_cell(actual, expected, unit, allow_string=False):
    if expected is None or actual is None: return actual is None and expected is None
    if isinstance(expected,str): return isinstance(actual,str) and actual==expected
    try:
        a=number(actual, allow_string); b=number(expected)
        if unit in ('paise','orders','units','customers','label') or isinstance(expected,int):
            return a==b and a==a.to_integral_value()
        return abs(a-b)<=Decimal('0.00000001')
    except (ValueError,InvalidOperation,TypeError): return False

def same_rows(actual, expected, units, ordered=True):
    if not isinstance(actual,list) or len(actual)!=len(expected): return False
    if any(not isinstance(r,list) or len(r)!=len(units) for r in actual+expected): return False
    def matches(a,b): return all(equal_cell(x,y,u) for x,y,u in zip(a,b,units))
    if ordered: return all(matches(a,b) for a,b in zip(actual,expected))
    # Exact cardinality/multiplicity; benchmark uses ordered cases, but preserve duplicates here too.
    remaining=list(actual)
    for expected_row in expected:
        match=next((i for i,a in enumerate(remaining) if matches(a,expected_row)),None)
        if match is None: return False
        remaining.pop(match)
    return not remaining

def kpi_rows(q,p):
    if len(q['expected_columns'])!=1 or p.get('metric_id')!=q['metric_id']: return None
    value=p.get('value'); unit=p.get('unit'); expected_unit=q['units'][0]
    if expected_unit=='paise':
        if unit!='INR': return None
        if value is None: return [[None]]
        v=number(value,True)*100
        if v!=v.to_integral_value() or type(p.get('numerator')) is not int or v!=p['numerator']: return None
        return [[int(v)]]
    if unit!=expected_unit: return None
    return [[None if value is None else number(value,True)]]

def filter_match(q,p):
    expected={'start_date':'2025-01-01','end_date':'2026-11-30',**q['expected_filters']}
    return p.get('filters')==expected

def unit_conflict(columns,units):
    for name,unit in zip(columns,units):
        n=name.lower()
        if n.endswith('_paise') and unit!='paise': return True
        if n.endswith('_inr') and unit!='INR': return True
        if n.endswith('_pct') and unit not in ('percent','label'): return True
    return False

def assess(q,r,snapshot):
    p=r.get('result') or {}; a=r.get('answer') or {}; trace=r.get('tool_trace') or []
    data=[t for t in trace if t.get('tool') in DATA_TOOLS]
    lifecycle=(r.get('server_terminated') is True and r.get('database_unchanged') is True
               and r.get('database_sha256')==snapshot and bool(r.get('protocol_version')))
    final=bool(lifecycle and r.get('status')=='ok' and p.get('status')=='ok' and p.get('database_sha256')==snapshot
               and data and data[-1].get('status')=='ok' and p.get('executed_sql'))
    row_ok=False; answer_ok=False; filters_ok=None; issue=None; tool=data[-1]['tool'] if data else None
    if final:
        try:
            if tool=='get_business_kpi':
                actual=kpi_rows(q,p); filters_ok=filter_match(q,p)
                row_ok=actual is not None and same_rows(actual,q['expected_rows'],q['units'])
                answer_ok=(a.get('columns')==['metric_id','value','unit'] and a.get('rows')==[[p['metric_id'],p.get('value'),p['unit']]]
                           and a.get('filters')==p.get('filters') and a.get('kind')==('undefined' if p.get('value') is None else 'kpi') and bool(a.get('text')))
            elif tool=='execute_readonly_sql':
                cols=p.get('columns',[]); rows=p.get('rows',[])
                row_ok=(len(cols)==len(q['units']) and len(set(cols))==len(cols) and not unit_conflict(cols,q['units'])
                        and p.get('truncated') is False and p.get('row_count')==len(rows)
                        and same_rows(rows,q['expected_rows'],q['units'],q['comparison_policy']['row_order']=='ordered'))
                answer_ok=(a.get('columns')==cols and a.get('rows')==rows and a.get('truncated')==p.get('truncated') and bool(a.get('text')))
        except (KeyError,TypeError,ValueError,InvalidOperation): issue='Result contract or numeric representation mismatch'
    # Automated row checks are not a proof of semantic correctness or prose accuracy.
    return {'first_analytical_execution_success':bool(data and data[0].get('status')=='ok'),
            'final_execution_success':final,'result_values_match':bool(row_ok),
            'structured_answer_fidelity':bool(answer_ok),'deterministic_filters_match':filters_ok,
            'preferred_tool_selected':tool==q['preferred_tool'],'actual_tool':tool,
            'semantic_review':None,'numerical_answer_review':None,'end_to_end_correct':None,
            'lifecycle_verified':lifecycle,'comparison_issue':issue}

def summary(records,total):
    n=len(records); scores=[r['assessment'] for r in records]
    def rate(k):
        count=sum(s.get(k) is True for s in scores)
        return {'numerator':count,'denominator':n,'pct':round(100*count/n,2) if n else None}
    timings=[r['elapsed_seconds'] for r in records]
    sorted_t=sorted(timings)
    corrected=[r for r in records if (r['outcome'].get('correction_attempts') or 0)>0]
    return {'planned':total,'attempted':n,'remaining':total-n,
            **{k:rate(k) for k in ('first_analytical_execution_success','final_execution_success','result_values_match','structured_answer_fidelity','preferred_tool_selected')},
            'semantic_review_pending':sum(s['semantic_review'] is None for s in scores),
            'numerical_answer_review_pending':sum(s['numerical_answer_review'] is None for s in scores),
            'end_to_end_accuracy':None,
            'provider_or_workflow_errors':sum(r['outcome'].get('error_code')=='PROVIDER_OR_WORKFLOW_ERROR' for r in records),
            'correction_recovery':{'numerator':sum(r['assessment']['final_execution_success'] for r in corrected),'denominator':len(corrected)},
            'median_elapsed_seconds':round(statistics.median(timings),3) if timings else None,
            'p95_elapsed_seconds_nearest_rank':round(sorted_t[math.ceil(.95*n)-1],3) if n else None,
            'llm_requests_reported':sum(r['outcome'].get('llm_requests',0) or 0 for r in records),
            'latency_note':'P95 is descriptive only for this small development sample; includes measured failed attempts.'}

def offline():
    checks={}
    def check(name,ok):
        checks[name]=bool(ok);print(f'{name:<67} | {"PASS" if ok else "FAIL"}');require(ok,name)
    def q(cols,rows,units,metric='gross_profit',tool='get_business_kpi'):
        return {'expected_columns':cols,'expected_rows':rows,'units':units,'metric_id':metric,'preferred_tool':tool,'expected_filters':{},'comparison_policy':{'row_order':'ordered'}}
    def outcome(p,a,tool='get_business_kpi'):
        return {'status':'ok','database_sha256':'abc','database_unchanged':True,'server_terminated':True,'protocol_version':'test','tool_trace':[{'tool':tool,'status':'ok'}], 'result':{'status':'ok','database_sha256':'abc','executed_sql':'SELECT 1',**p},'answer':a}
    case=q(['gross_profit'],[[12345]],['paise']);filters={'start_date':'2025-01-01','end_date':'2026-11-30'}
    p={'metric_id':'gross_profit','value':'123.45','unit':'INR','numerator':12345,'filters':filters}
    a={'columns':['metric_id','value','unit'],'rows':[['gross_profit','123.45','INR']],'filters':filters,'kind':'kpi','text':'Gross profit: INR 123.45.'}
    r=outcome(p,a);s=assess(case,r,'abc')
    check('Exact KPI INR to paise conversion',s['result_values_match'] and s['structured_answer_fidelity'])
    check('Full coverage filters validated',s['deterministic_filters_match'])
    check('Incorrect monetary numerator rejected',not assess(case,outcome({**p,'numerator':12346},a),'abc')['result_values_match'])
    check('Wrong metric rejected despite equal value',not assess(case,outcome({**p,'metric_id':'completed_net_sales'},a),'abc')['result_values_match'])
    check('Wrong filter detected independently',assess(case,outcome({**p,'filters':{**filters,'region':'West'}},a),'abc')['deterministic_filters_match'] is False)
    check('False numeric answer table detected',not assess(case,outcome(p,{**a,'rows':[['gross_profit','999','INR']]}),'abc')['structured_answer_fidelity'])
    check('NULL is distinct from zero',equal_cell(None,None,'percent') and not equal_cell(0,None,'percent'))
    check('Exact paise comparison rejects fractional and near values',not equal_cell(100.01,100,'paise') and not equal_cell(101,100,'paise'))
    check('Rounded decimal tolerance is bounded',equal_cell(18.280000001,18.28,'percent') and not equal_cell(18.29,18.28,'percent'))
    check('Ordered results enforce ranking',not same_rows([['B',2],['A',1]],[['A',1],['B',2]],['label','paise']))
    check('Unordered comparison preserves duplicate multiplicity',same_rows([[1],[2],[1]],[[2],[1],[1]],['orders'],False) and not same_rows([[1],[2],[2]],[[2],[1],[1]],['orders'],False))
    dc=q(['region','net_sales_paise'],[['West',100]],['label','paise'],tool='execute_readonly_sql')
    dp={'columns':['region','sales_paise'],'rows':[['West',100]],'row_count':1,'truncated':False}
    da={**dp,'text':'West: 100 paise'}
    check('Dynamic result accepts equivalent aliases',assess(dc,outcome(dp,da,'execute_readonly_sql'),'abc')['result_values_match'])
    check('Explicit incompatible currency alias rejected',not assess(dc,outcome({**dp,'columns':['region','sales_inr']},da,'execute_readonly_sql'),'abc')['result_values_match'])
    check('Truncated result cannot pass full comparison',not assess(dc,outcome({**dp,'truncated':True},da,'execute_readonly_sql'),'abc')['result_values_match'])
    check('Unverified lifecycle prevents successful evaluation',not assess(case,{**r,'server_terminated':False},'abc')['final_execution_success'])
    check('Semantic and final narrative review never auto-awarded',s['semantic_review'] is None and s['numerical_answer_review'] is None and s['end_to_end_correct'] is None)
    check('Failed and unfinished cases not silently counted correct',summary([{'assessment':assess(case,{},'abc'),'elapsed_seconds':1,'outcome':{}}],12)['result_values_match']=={'numerator':0,'denominator':1,'pct':0.0})
    print(f'\nOFFLINE EVALUATOR QA: {sum(checks.values())}/{len(checks)} PASS')

async def run(limit,status_only):
    config=fingerprint(); questions=verify_prerequisites(config); snapshot=config['artifacts']['database/business_analytics.db']
    if REPORT.exists():
        report=read(REPORT)
        require(report['configuration']==config,'Existing checkpoint configuration differs. Preserve it before starting a new run; do not mix versions.')
    else:
        report={'version':'1.0','split':'development','configuration':config,'created_at_utc':now(),'records':[]}
    records=report['records']; ids={r['question_id'] for r in records}
    require(len(ids)==len(records) and ids<={q['question_id'] for q in questions},'Checkpoint case IDs invalid.')
    if not status_only:
        from assistant import ask
        for q in [q for q in questions if q['question_id'] not in ids][:limit]:
            print(f"\nCASE {q['question_id']}: {q['question']}",flush=True)
            started=time.perf_counter()
            # Only the natural-language question crosses the assistant interface.
            r=await ask(q['question'],max_calls=config['max_calls'],context=None)
            elapsed=round(time.perf_counter()-started,3)
            require(fingerprint()==config,'Configuration/source/database changed during evaluation; stop without accepting this result.')
            score=assess(q,r,snapshot)
            record={'question_id':q['question_id'],'question':q['question'],'reference':{k:q[k] for k in ('reference_sql','reference_parameters','expected_columns','expected_rows','units','expected_filters','interpretation')},'outcome':r,'assessment':score,'elapsed_seconds':elapsed,'recorded_at_utc':now()}
            records.append(record);report['summary']=summary(records,len(questions));report['status']='AWAITING_REVIEW' if len(records)==len(questions) else 'PARTIAL';save(REPORT,report)
            print('Actual answer:',(r.get('answer') or {}).get('text','Unavailable'),flush=True)
            print('Result values match:',score['result_values_match'],'| Structured answer fidelity:',score['structured_answer_fidelity'],'| Elapsed:',elapsed,'s',flush=True)
            print('Provider request seconds:',r.get('provider_request_seconds'),'| Error:',r.get('error_code'),flush=True)
            print(f'Checkpoint saved: {len(records)}/{len(questions)}',flush=True)
            if r.get('error_code') in {'PROVIDER_OR_WORKFLOW_ERROR','DATABASE_INTEGRITY','LIFECYCLE_OR_INTEGRITY'} or not score['lifecycle_verified']:
                print('Stopped after infrastructure or integrity failure. Inspect evidence before continuing.');break
    print('\n===== DEVELOPMENT EVALUATION SUMMARY =====')
    print(json.dumps(summary(records,len(questions)),indent=2,allow_nan=False))
    print('Report:',REPORT)
    print('Semantic and final numerical narrative review pending. No held-out requests executed.')

def main():
    p=argparse.ArgumentParser(description=__doc__); p.add_argument('--offline',action='store_true');p.add_argument('--status',action='store_true');p.add_argument('--limit',type=int,default=1,help='Maximum NEW development cases in this invocation (1–12).');args=p.parse_args()
    require(1<=args.limit<=12,'Limit must be 1–12.')
    if args.offline: offline()
    else: asyncio.run(run(args.limit,args.status))
if __name__=='__main__': main()
