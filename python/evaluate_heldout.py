"""Freeze the final development configuration and evaluate held-out cases.
Uses the unchanged development evaluator; no reference answers enter ask().
"""
import argparse
import asyncio
import json
import platform
import sqlite3
import time
from pathlib import Path
import evaluate_assistant as dev

ROOT = dev.ROOT
OUT = ROOT / 'output'
FREEZE = OUT / 'evaluation_configuration_freeze.json'
REPORT = OUT / 'heldout_evaluation_report.json'
DEV_REPORT = OUT / 'development_evaluation_report.json'
HISTORY = ('development_evaluation_baseline_raw.json', 'development_evaluation_routing_raw.json')
REF_KEYS = ('reference_sql','reference_parameters','expected_columns','expected_rows','units','expected_filters','interpretation')
# Exact delivered final patch hashes; no changes to previously evaluated production code.
FINAL_HASHES = {'python/assistant.py':'b571039311747a6405eb824e76e5fc40b26148331ec4a64396fdd386768658d4',
                'python/llm_engine.py':'89496668a34d5a32cd856eae25da912f369398002c047dfc3880b427e4ca0c80'}

def reference(q):
    return {k:q[k] for k in REF_KEYS}

def questions():
    b=dev.read(dev.BENCHMARK)
    held=[q for q in b['analytical_questions'] if q['split']=='held_out']
    dev.require([q['question_id'] for q in held]==[f'H{i:02}' for i in range(1,25)],'Invalid held-out split.')
    return held

def validate_records(report, qs, config, split, complete=False):
    dev.require(report['split']==split and report['configuration']==config,'Report split/configuration mismatch.')
    records=report['records']; by_id={q['question_id']:q for q in qs}
    ids=[r['question_id'] for r in records]
    dev.require(len(ids)==len(set(ids)) and ids==[q['question_id'] for q in qs][:len(ids)],'Invalid or out-of-order checkpoint IDs.')
    dev.require(not complete or len(ids)==len(qs),'Development report incomplete.')
    snapshot=config['artifacts']['database/business_analytics.db']
    for r in records:
        q=by_id[r['question_id']]
        dev.require(r['question']==q['question'] and r['reference']==reference(q),'Question/reference evidence mismatch.')
        dev.require(r['outcome'].get('question')==q['question'],'Outcome question mismatch.')
        expected=dev.assess(q,r['outcome'],snapshot)
        for k,v in expected.items():
            if k not in {'semantic_review','numerical_answer_review','end_to_end_correct'}:
                dev.require(r['assessment'].get(k)==v,'Automated score mismatch: '+r['question_id']+' '+k)
    return records

def runtime():
    from dotenv import dotenv_values
    env=dotenv_values(ROOT/'.env')
    # Do not persist the key, its hash, or the full .env contents.
    return {'python':platform.python_version(),'architecture':platform.architecture()[0],
            'sqlite':sqlite3.sqlite_version,'database_path':env.get('DATABASE_PATH'),
            'max_query_rows':env.get('MAX_QUERY_ROWS'),'max_tool_calls':env.get('MAX_TOOL_CALLS')}

def current_state():
    config=dev.fingerprint(); dqs=dev.verify_prerequisites(config)
    for p,h in FINAL_HASHES.items():
        dev.require(config['artifacts'][p]==h,'Final production patch mismatch: '+p)
    hqs=questions()
    dev.require(not {q['question'] for q in dqs}&{q['question'] for q in hqs},'Split overlap.')
    report=dev.read(DEV_REPORT)
    records=validate_records(report,dqs,config,'development',complete=True)
    stats=dev.summary(records,12)
    dev.require(stats['result_values_match']['numerator']==11 and stats['provider_or_workflow_errors']==1,'Unexpected final development results; inspect before freeze.')
    d09=next(r for r in records if r['question_id']=='D09')['outcome']
    dev.require(d09.get('error_code')=='PROVIDER_OR_WORKFLOW_ERROR' and any(e.get('type')=='ServerError' and e.get('code')==503 for e in d09.get('errors',[])),'Expected preserved D09 HTTP 503 evidence missing.')
    history={}
    for name in HISTORY:
        p=OUT/name; old=dev.read(p)
        dev.require(old.get('split')=='development' and len(old.get('records',[]))==12,'Incomplete historical report: '+name)
        dev.require(dev.summary(old['records'],12)['result_values_match']['numerator']==11,'Historical result mismatch: '+name)
        history[name]=dev.sha(p)
    evidence={name:dev.sha(OUT/name) for name in ('benchmark_preparation_report.json','dependency_manifest.json','semantic_layer_qa_report.json','conversation_qa_report.json','development_evaluation_report.json')}
    return {'configuration':config,'runtime':runtime(),'runner_sha256':dev.sha(Path(__file__).resolve()),
            'development_evidence_sha256':evidence,'history_sha256':history,
            'development_result':stats['result_values_match'],'development_provider_errors':stats['provider_or_workflow_errors'],
            'heldout_count':len(hqs),'policy':{'no_tuning_after_freeze':True,'no_reference_in_model_input':True,
              'resume_same_configuration_only':True,'count_failed_attempts':True,'semantic_review':'separate manual review',
              'generation_settings':'Existing fingerprinted llm_engine.py; AUTO native tool calling; no automatic execution; max_output_tokens=2048; SDK attempts=1',
              'request_budget':config['max_calls']}},hqs

def freeze():
    state,_=current_state()
    dev.require(not REPORT.exists(),'Held-out report already exists; cannot create a new freeze.')
    dev.require(not FREEZE.exists(),'Freeze already exists; use --verify instead.')
    doc={'version':'1.0','status':'FROZEN','frozen_at_utc':dev.now(),'state':state}
    dev.save(FREEZE,doc)
    print('CONFIGURATION FREEZE: PASS')
    print('Development:',state['development_result'],'| Held-out:',state['heldout_count'])
    print('Freeze SHA-256:',dev.sha(FREEZE));print('Manifest:',FREEZE)
    print('Gemini requests: 0')

def verified():
    manifest=dev.read(FREEZE); state,hqs=current_state()
    dev.require(manifest.get('version')=='1.0' and manifest.get('status')=='FROZEN' and manifest.get('state')==state,'Freeze mismatch: do not run held-out evaluation.')
    return manifest,hqs,dev.sha(FREEZE)

async def run(limit,status_only=False):
    manifest,qs,freeze_hash=verified();config=manifest['state']['configuration'];snapshot=config['artifacts']['database/business_analytics.db']
    if REPORT.exists():
        report=dev.read(REPORT)
        dev.require(report.get('freeze_sha256')==freeze_hash,'Checkpoint belongs to a different freeze.')
    else:
        report={'version':'1.0','split':'heldout','configuration':config,'freeze_sha256':freeze_hash,'created_at_utc':dev.now(),'records':[]}
    records=validate_records(report,qs,config,'heldout')
    if not status_only:
        from assistant import ask
        for q in qs[len(records):len(records)+limit]:
            print(f"\nCASE {q['question_id']}: {q['question']}",flush=True)
            start=time.perf_counter()
            r=await ask(q['question'],max_calls=config['max_calls'],context=None)
            elapsed=round(time.perf_counter()-start,3)
            _,_,after_hash=verified()
            dev.require(after_hash==freeze_hash,'Freeze changed during case.')
            score=dev.assess(q,r,snapshot)
            records.append({'question_id':q['question_id'],'question':q['question'],'reference':reference(q),'outcome':r,'assessment':score,'elapsed_seconds':elapsed,'recorded_at_utc':dev.now()})
            report['summary']=dev.summary(records,len(qs));report['status']='AWAITING_REVIEW' if len(records)==len(qs) else 'PARTIAL';dev.save(REPORT,report)
            print('Actual answer:',(r.get('answer') or {}).get('text','Unavailable'),flush=True)
            print('Result values match:',score['result_values_match'],'| Structured answer fidelity:',score['structured_answer_fidelity'],'| Elapsed:',elapsed,'s',flush=True)
            print('Provider request seconds:',r.get('provider_request_seconds'),'| Error:',r.get('error_code'),flush=True)
            print(f'Checkpoint saved: {len(records)}/{len(qs)}',flush=True)
            if r.get('error_code') in {'PROVIDER_OR_WORKFLOW_ERROR','DATABASE_INTEGRITY','LIFECYCLE_OR_INTEGRITY'} or not score['lifecycle_verified']:
                print('Stopped after infrastructure or integrity failure. Inspect evidence before continuing.');break
    print('\n===== HELD-OUT EVALUATION SUMMARY =====')
    print(json.dumps(dev.summary(records,len(qs)),indent=2,allow_nan=False))
    print('Report:',REPORT);print('Semantic and final numerical narrative review pending.')

def offline():
    config={'artifacts':{'database/business_analytics.db':'abc'}}
    q={'question_id':'H01','question':'Synthetic test','reference_sql':'SELECT 1','reference_parameters':[],'expected_columns':['n'],'expected_rows':[[1]],'units':['orders'],'expected_filters':{},'interpretation':'Test','metric_id':None,'preferred_tool':'execute_readonly_sql','comparison_policy':{'row_order':'ordered'}}
    r={'question':q['question'],'status':'error','error_code':'PROVIDER_OR_WORKFLOW_ERROR','result':None}
    rec={'question_id':'H01','question':q['question'],'reference':reference(q),'outcome':r,'assessment':dev.assess(q,r,'abc'),'elapsed_seconds':1}
    report={'split':'heldout','configuration':config,'records':[rec]}
    tests=[]
    def check(name,fn,should_fail=False):
        try: fn();failed=False
        except RuntimeError: failed=True
        ok=failed==should_fail;print(f'{name:<65} | {"PASS" if ok else "FAIL"}');dev.require(ok,name);tests.append(ok)
    check('Valid checkpoint including failed attempt accepted',lambda:validate_records(report,[q],config,'heldout'))
    check('Wrong split rejected',lambda:validate_records(report,[q],config,'development'),True)
    check('Changed configuration rejected',lambda:validate_records(report,[q],{},'heldout'),True)
    check('Duplicate case rejected',lambda:validate_records({**report,'records':[rec,rec]},[q],config,'heldout'),True)
    check('Altered reference rejected',lambda:validate_records({**report,'records':[{**rec,'reference':{}}]},[q],config,'heldout'),True)
    check('Altered outcome question rejected',lambda:validate_records({**report,'records':[{**rec,'outcome':{**r,'question':'Other'}}]},[q],config,'heldout'),True)
    check('Altered automated score rejected',lambda:validate_records({**report,'records':[{**rec,'assessment':{**rec['assessment'],'result_values_match':True}}]},[q],config,'heldout'),True)
    check('Incomplete development gate rejects missing records',lambda:validate_records({**report,'records':[]},[q],config,'heldout',True),True)
    check('Failed case remains in denominator',lambda:dev.require(dev.summary([rec],24)['result_values_match']=={'numerator':0,'denominator':1,'pct':0.0},'Bad denominator'))
    print(f'OFFLINE FREEZE / HELD-OUT QA: {sum(tests)}/{len(tests)} PASS')

def main():
    p=argparse.ArgumentParser(description=__doc__)
    g=p.add_mutually_exclusive_group(required=True)
    g.add_argument('--offline',action='store_true');g.add_argument('--freeze',action='store_true');g.add_argument('--verify',action='store_true');g.add_argument('--status',action='store_true');g.add_argument('--limit',type=int)
    a=p.parse_args()
    if a.offline: offline()
    elif a.freeze: freeze()
    elif a.verify:
        _,qs,h=verified();print('FROZEN CONFIGURATION VERIFIED | Held-out:',len(qs));print('Freeze SHA-256:',h);print('Gemini requests: 0')
    elif a.status: asyncio.run(run(0,True))
    else:
        dev.require(1<=a.limit<=24,'Limit must be 1–24.');asyncio.run(run(a.limit))
if __name__=='__main__': main()
