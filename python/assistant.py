"""Bounded application-controlled tool orchestration. Controlled correction, deterministic answers and session-local context."""
import asyncio
import json
import sys
import time
from llm_engine import ROOT, DATA_TOOLS, GeminiEngine, validate_arguments, system_prompt, argument_diagnostics, DYNAMIC_ONLY_METRICS, ARGUMENTS

from answer_grounding import checked_context, question_with_context, render_answer, next_context

async def orchestrate(question,engine,invoke,snapshot,max_calls=8,context=None):
    if not isinstance(question,str) or not question.strip() or len(question)>4000: raise ValueError('Question must contain 1–4000 characters.')
    if type(max_calls) is not int or not 1<=max_calls<=8: raise ValueError('Tool budget must be 1–8.')
    trace=[]; started=time.perf_counter(); requests=0; corrections=0; correction_pending=False
    argument_repair_pending=None; argument_repairs=0; diagnostics=[]; provider_timings=[]
    routing_pending=False; routing_attempts=0
    def finish(status,code=None,result=None):
        return {'status':status,'error_code':code,'question':question,'tool_trace':trace,'result':result,'llm_requests':requests,'tool_calls':len(trace),'latency_seconds':round(time.perf_counter()-started,3),'database_sha256':snapshot,'correction_attempts':corrections,'argument_repair_attempts':argument_repairs,'routing_recovery_attempts':routing_attempts,'argument_diagnostics':diagnostics,'provider_request_seconds':provider_timings}
    try: context=checked_context(context,snapshot)
    except ValueError: return finish('error','INVALID_CONTEXT')
    engine.start(question_with_context(question,context))
    for attempt in range(max_calls):
        requests+=1
        if argument_repair_pending: argument_repairs+=1
        provider_started=time.perf_counter()
        proposals=await engine.propose()
        provider_timings.append(round(time.perf_counter()-provider_started,3))
        if not proposals:
            if routing_pending: return finish('error','ROUTING_FAILED')
            if argument_repair_pending: return finish('error','INVALID_TOOL_ARGUMENTS')
            return finish('error','CORRECTION_FAILED') if correction_pending else finish('unsupported_or_clarification','NO_TOOL_REQUEST')
        if len(proposals)!=1: return finish('error','MULTIPLE_TOOL_REQUESTS')
        proposal=proposals[0]; name=proposal.get('name')
        if routing_pending:
            if name!='execute_readonly_sql': return finish('error','ROUTING_FAILED')
            routing_attempts+=1; routing_pending=False
        if argument_repair_pending:
            repair_tool=argument_repair_pending; argument_repair_pending=None
            if name!=repair_tool: return finish('error','INVALID_TOOL_ARGUMENTS')
        try: args=validate_arguments(name,proposal.get('args'))
        except (ValueError,TypeError) as exc:
            details=argument_diagnostics(name,exc)
            diagnostics.append({'request':requests,'tool':name if isinstance(name,str) and name in ARGUMENTS else '<other>','issues':details})
            if (context is not None and name=='get_business_kpi' and not correction_pending
                and argument_repairs==0 and attempt+1<max_calls):
                argument_repair_pending='get_business_kpi'
                engine.feedback(proposal,{'status':'error','error_code':'INVALID_TOOL_ARGUMENTS','issues':details,'message':'Request the same get_business_kpi tool once with only approved top-level string arguments. For same region or period use literal prior verified filter values; omit unused fields. Do not send a nested filters or context object. No invalid request was executed.'})
                continue
            # Repair only malformed argument structure for the known SQL tool.
            # No raw argument values are copied into feedback or dispatched.
            sql_shape_error=(name=='execute_readonly_sql' and isinstance(proposal.get('args'),dict)
                and bool(details) and all((d['field']=='query' and d['type'] in {'missing','string_type'})
                    or (d['field']=='<unexpected field>' and d['type']=='extra_forbidden') for d in details))
            if sql_shape_error and not correction_pending and argument_repairs==0 and attempt+1<max_calls:
                argument_repair_pending='execute_readonly_sql'
                engine.feedback(proposal,{'status':'error','error_code':'INVALID_TOOL_ARGUMENTS','issues':details,'message':'Request execute_readonly_sql once using exactly one top-level field named query containing a complete SQLite read-only SELECT statement as a string. No other arguments, nested objects, or alternative field names. Use the original question and approved schema. No invalid request was executed. All SQL safeguards remain in force.'})
                continue
            return finish('error','INVALID_TOOL_ARGUMENTS')
        if correction_pending and name!='execute_readonly_sql': return finish('error','CORRECTION_FAILED')
        if correction_pending:
            corrections+=1; correction_pending=False
        tic=time.perf_counter()
        result=await invoke(name,args)
        payload=result.model_dump(mode='json') if hasattr(result,'model_dump') else result
        trace.append({'tool':name,'arguments':args,'status':payload.get('status'),'error_code':payload.get('error_code'),'duration_ms':round((time.perf_counter()-tic)*1000,3)})
        if payload.get('database_sha256')!=snapshot: return finish('error','DATABASE_INTEGRITY')
        if payload.get('status')!='ok':
            code=payload.get('error_code') or 'TOOL_ERROR'
            if (name=='get_business_kpi' and code=='DYNAMIC_REQUIRED'
                and args.get('metric_name') in DYNAMIC_ONLY_METRICS
                and payload.get('metric_id')==args.get('metric_name')
                and routing_attempts==0 and attempt+1<max_calls):
                routing_pending=True
                engine.feedback(proposal,{'status':'error','error_code':'DYNAMIC_REQUIRED','message':'This approved metric requires comparative or grouped read-only SQL. Use execute_readonly_sql once for the original question, using the verified metric contract, requested filters, and literal dates within available coverage. All SQL restrictions remain in force. Do not call get_business_kpi again.'})
                continue
            correctable=(name=='execute_readonly_sql' and (code=='SQL_SYNTAX' or (code=='SQL_EXECUTION' and str(payload.get('message','')).lower().startswith('no such column'))))
            if correctable and corrections==0 and attempt+1<max_calls:
                correction_pending=True
                engine.feedback(proposal,{'status':'error','error_code':code,'message':'The SQL has a syntax or unknown-column error. Generate exactly one corrected read-only SQL query using only the verified schema. All original restrictions remain in force.'})
                continue
            return finish('error',code,payload)
        if name in DATA_TOOLS:
            # No unverified LLM narrative is surfaced; presentation follows lifecycle QA.
            return finish('ok',result=payload)
        engine.feedback(proposal,payload)
    return finish('error','TOOL_BUDGET_EXHAUSTED')

def settings():
    from dotenv import dotenv_values
    config=dotenv_values(ROOT/'.env')
    if config.get('LLM_PROVIDER')!='gemini' or config.get('LLM_MODEL')!='gemini-3.5-flash-lite' or not config.get('LLM_API_KEY'):
        raise ValueError('Verified Gemini configuration is required.')
    return config

async def _ask(question,max_calls=8,context=None):
    from database_tools import contracts, read, sha, DB
    from mcp_client import open_session, discover, call
    import os, psutil
    schema,metrics,snapshot=contracts(); semantic=read(ROOT/'config/business_metrics.json')
    config=settings(); pid=None; workflow_started=time.perf_counter()
    max_calls=min(max_calls,int(config.get('MAX_TOOL_CALLS') or 8))
    async with asyncio.timeout(300):
        async with open_session() as (session,init):
            tools=await discover(session)
            meta=await call(session,'list_tables',{}) # trusted startup check, not a model-dispatched call
            if meta.status!='ok' or meta.database_sha256!=snapshot or meta.server_pid==os.getpid(): raise RuntimeError('Invalid MCP startup evidence.')
            pid=meta.server_pid
            startup_seconds=round(time.perf_counter()-workflow_started,3)
            engine=GeminiEngine(config['LLM_MODEL'],config['LLM_API_KEY'],tools,system_prompt(schema,semantic))
            try:
                async def invoke(name,args): return await call(session,name,args)
                result=await orchestrate(question,engine,invoke,snapshot,max_calls,context)
            finally: engine.close()
        for _ in range(50):
            if not psutil.pid_exists(pid): break
            await asyncio.sleep(.1)
        result['mcp_startup_seconds']=startup_seconds
        result['workflow_elapsed_seconds']=round(time.perf_counter()-workflow_started,3)
        result['server_pid']=pid; result['protocol_version']=init.protocolVersion
        result['server_terminated']=not psutil.pid_exists(pid)
        result['database_unchanged']=sha(DB)==snapshot
        if not result['server_terminated'] or not result['database_unchanged']:
            result['status']='error'; result['error_code']='LIFECYCLE_OR_INTEGRITY'; result['result']=None
        result['answer']=render_answer(result,metrics)
        if result['status']=='ok':
            import sqlglot
            from sqlglot import exp
            from sql_guardrails import TABLES
            sql=result['result']['executed_sql']
            tree=sqlglot.parse_one(sql,read='sqlite')
            result['tables_used']=sorted({t.name.lower() for t in tree.find_all(exp.Table)} & TABLES.keys())
        result['context']=next_context(result,checked_context(context,snapshot)) if result['error_code'] not in {'INVALID_CONTEXT','DATABASE_INTEGRITY','LIFECYCLE_OR_INTEGRITY'} else None
        return result

def safe_error(exc):
    if isinstance(exc,BaseExceptionGroup):
        return [item for child in exc.exceptions for item in safe_error(child)]
    return [{'type':type(exc).__name__,'code':getattr(exc,'code',None)}]

async def ask(question,max_calls=8,context=None):
    try:
        return await _ask(question,max_calls,context)
    except Exception as exc:
        result={'status':'error','error_code':'PROVIDER_OR_WORKFLOW_ERROR','question':question,'result':None,'errors':safe_error(exc),'context':None}
        result['answer']=render_answer(result)
        return result

if __name__=='__main__':
    try:
        question=' '.join(sys.argv[1:]).strip()
        result=asyncio.run(ask(question))
        print(json.dumps(result,indent=2,ensure_ascii=True,allow_nan=False))
        sys.exit(0 if result['status']=='ok' else 1)
    except Exception as exc:
        print(json.dumps({'status':'error','errors':safe_error(exc)},default=str)); sys.exit(1)
