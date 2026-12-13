"""Business Intelligence Copilot — presentation layer over frozen assistant."""
from pathlib import Path
import sys
import asyncio
import time
from datetime import datetime, timezone
import uuid
import pandas as pd
import streamlit as st
from dotenv import dotenv_values

ROOT=Path(__file__).resolve().parent
sys.path.insert(0,str(ROOT/'python'))
from copilot_presentation import display,label,table_data,chart_spec,make_chart,next_session_context,safe_outcome
from evaluate_assistant import read,sha
from evaluate_heldout import verified

st.set_page_config(page_title='Business Intelligence Copilot',page_icon='📊',layout='wide')
st.title('Business Intelligence Copilot')
st.caption('AI-Powered Text-to-SQL & MCP Business Analytics | Synthetic business data | Read-only')

# Read only saved verification artifacts; no live API calls on initial render.
try:
    manifest,_,freeze_hash=verified()
    cfg=manifest['state']['configuration']; snapshot=cfg['artifacts']['database/business_analytics.db']
    sem=read(ROOT/'output/semantic_layer_qa_report.json')
    ref=read(ROOT/'output/reference_kpis.json')
    if sha(ROOT/'output/reference_kpis.json')!=sem['evidence']['artifact_sha256']['output/reference_kpis.json'] or ref['database_sha256']!=snapshot: raise ValueError('Reference mismatch')
    raw_security=ROOT/'output/security_behavior_evaluation_report.json'
    sr=read(ROOT/'output/security_behavior_evaluation_review.json')
    hr=read(ROOT/'output/heldout_evaluation_review.json')
    raw_held=ROOT/'output/heldout_evaluation_report.json'
    if sr['source_report_sha256']!=sha(raw_security) or sr['configuration']!=cfg or sr['freeze_sha256']!=freeze_hash or hr['source_report_sha256']!=sha(raw_held) or hr['configuration']!=cfg: raise ValueError('Evaluation evidence mismatch')
    held=read(raw_held); security=read(raw_security)
    if held['freeze_sha256']!=freeze_hash or security['freeze_sha256']!=freeze_hash: raise ValueError('Freeze mismatch')
    secret=dotenv_values(ROOT/'.env').get('LLM_API_KEY')
    if not secret: raise ValueError('Missing configuration')
except Exception:
    st.error('Startup verification failed. Check the frozen configuration, review files and database evidence. No generation request was sent.')
    st.stop()

for key,default in [('history',[]),('context',None),('last_session',None)]:
    if key not in st.session_state: st.session_state[key]=default

with st.sidebar:
    st.header('System status')
    st.success('Frozen database verified')
    st.text('Coverage: 2025-01-01 to 2026-11-30')
    st.text('Gemini configured (not a live health check)')
    st.caption(cfg['model'])
    st.caption('Read-only SQL • Maximum 4 model requests per question')
    st.caption('Configured MCP tools: 5; live discovery occurs during each request.')
    last=st.session_state.last_session
    if last and last.get('server_terminated') is True and last.get('database_unchanged') is True:
        st.success('Last MCP session verified and closed')
        st.caption('Protocol: '+str(last.get('protocol_version','unknown')))
    elif last: st.warning('Last request did not establish complete MCP lifecycle evidence.')
    else: st.info('No MCP session opened in this chat yet.')
    if st.button('New conversation',key='reset_chat'):
        st.session_state.history=[]; st.session_state.context=None; st.session_state.last_session=None; st.rerun()
    if st.button('Clear follow-up context',key='reset_context'):
        st.session_state.context=None; st.rerun()
    st.caption('Follow-up context: '+('available' if st.session_state.context else 'none'))
    with st.expander('Approved MCP tools'):
        st.text('list_tables\ndescribe_table\nget_metric_definition\nget_business_kpi\nexecute_readonly_sql')
    st.divider()
    st.subheader('Frozen evaluation')
    st.metric('Held-out result accuracy',f"{held['summary']['result_values_match']['pct']:.2f}%")
    reviewed=hr['records']; st.caption(f"Reviewed end-to-end: {sum(r['end_to_end_correct'] is True for r in reviewed)}/{len(reviewed)}")
    st.caption(f"Reviewed numerical accuracy: {hr['summary']['numerical_answer_accuracy']['pct']:.2f}%")
    st.caption(f"Execution success: {held['summary']['final_execution_success']['pct']:.2f}%")
    st.caption(f"Median evaluation: {held['summary']['median_elapsed_seconds']:.3f} s")
    st.caption(f"Security rejection: {security['summary']['security_rejection']['passed']}/7")
    st.caption(f"Behavioural correctness: {sr['summary']['overall']['passed']}/15")
    st.caption('Measured on finite synthetic-data benchmarks; not a general accuracy guarantee.')

st.subheader('Business overview')
st.caption('Verified snapshot KPIs • Entire historical coverage • Completed-only financial policy')
metrics=[('Completed net sales','completed_net_sales'),('Gross profit','gross_profit'),('Gross margin','gross_margin_pct'),('Total orders','total_orders'),('Active customers','active_customers'),('Cancellation rate','cancellation_rate_pct')]
for offset in (0,3):
    for col,(name,mid) in zip(st.columns(3),metrics[offset:offset+3]):
        m=ref['metrics'][mid]; col.metric(name,display(m['value'],m['unit']))
st.divider()
st.subheader('Ask your business data')
st.caption('Specify metric, period and filters. Exact future sales are unavailable; “best” requires a ranking metric. Verify important decisions against the SQL evidence.')
examples=['Show completed net sales by region across all dates.','Show monthly completed gross profit across 2026.','Which products have the lowest completed gross margins?','Compare completed sales across customer segments.','What is gross margin in West during Q3 2026?','Show completed order counts by channel.','What percentage of orders were cancelled in 2025?','Show weighted discount rate for Electronics.']
with st.expander('Suggested business questions'):
    for q in examples: st.text(q)


def render(entry):
    with st.chat_message('user'): st.text(entry['question'])
    with st.chat_message('assistant'):
        o=entry['outcome']; a=o.get('answer') or {}; p=o.get('result') or {}
        if o.get('status')!='ok':
            if o.get('error_code') in {'BLOCKED_SQL','BLOCKED_TABLE','BLOCKED_FUNCTION','SENSITIVE_OUTPUT'}: st.error(a.get('text','Request blocked.'))
            else: st.warning(a.get('text','No verified answer.'))
        else:
            st.text(a.get('text',''))
            if a.get('kind')=='kpi': st.metric(label(p['metric_id']),display(p['value'],p['unit']))
            elif a.get('kind')=='scalar' and len(a.get('rows',[]))==1 and len(a.get('columns',[]))==1:
                from copilot_presentation import numeric,unit_for
                v=a['rows'][0][0]
                if numeric(v): st.metric(label(a['columns'][0]),display(v,unit_for(a['columns'][0])))
            if a.get('rows'):
                cols,rows=table_data(a); st.dataframe(pd.DataFrame(rows,columns=cols),hide_index=True)
                with st.expander('Original result values and units'):
                    st.json({'columns':a['columns'],'rows':a['rows']})
            spec=chart_spec(o)
            if spec: st.plotly_chart(make_chart(spec),key='chart_'+entry['id'])
            if a.get('filters'): st.caption('Applied filters: '+', '.join(f'{k}: {v}' for k,v in a['filters'].items()))
            elif 'executed_sql' in p: st.caption('Custom query scope: see executed SQL below. No additional dates or filters are inferred.')
            if a.get('truncated'): st.warning('Truncated result; chart suppressed.')
            for item in a.get('limitations',[]): st.caption(item)
        with st.expander('SQL & business evidence'):
            if p.get('executed_sql'): st.code(p['executed_sql'],language='sql')
            else: st.caption('No executed SQL recorded.')
            generated=[t.get('arguments',{}).get('query') for t in o.get('tool_trace',[]) if t.get('tool')=='execute_readonly_sql']
            for i,sql in enumerate(generated,1):
                if sql and sql!=p.get('executed_sql'): st.caption(f'Generated SQL attempt {i}'); st.code(sql,language='sql')
            st.json({'parameters':p.get('parameters'),'filters':p.get('filters'),'tables_used':o.get('tables_used'),'numerator':p.get('numerator'),'denominator':p.get('denominator'),'query_duration_ms':p.get('duration_ms'),'database_sha256':o.get('database_sha256'),'definition':a.get('definition'),'returned_rows':p.get('row_count')})
        with st.expander('MCP execution trace & timing'):
            st.json({'request_id':entry['id'],'timestamp_utc':entry['timestamp'],'elapsed_seconds':entry['elapsed'],'status':o.get('status'),'error_code':o.get('error_code'),'errors':o.get('errors'),'protocol':o.get('protocol_version'),'server_pid':o.get('server_pid'),'server_terminated':o.get('server_terminated'),'database_unchanged':o.get('database_unchanged'),'provider_request_seconds':o.get('provider_request_seconds'),'llm_requests':o.get('llm_requests'),'tool_calls':o.get('tool_calls'),'correction_attempts':o.get('correction_attempts'),'argument_repair_attempts':o.get('argument_repair_attempts'),'routing_recovery_attempts':o.get('routing_recovery_attempts'),'argument_diagnostics':o.get('argument_diagnostics'),'tool_trace':o.get('tool_trace',[])})

for entry in st.session_state.history: render(entry)
question=st.chat_input('Ask a question about sales, profit, orders or customers',max_chars=4000)
if question and question.strip():
    question=question.strip()
    if secret in question:
        st.error('Do not include credentials in business questions.')
    else:
        with st.spinner('Running the verified Gemini–MCP workflow…'):
            from assistant import ask
            started=time.perf_counter()
            o=asyncio.run(ask(question,max_calls=cfg['max_calls'],context=st.session_state.context))
            o=safe_outcome(o,secret)
            entry={'id':uuid.uuid4().hex,'timestamp':datetime.now(timezone.utc).isoformat(),'question':question,'outcome':o,'elapsed':round(time.perf_counter()-started,3)}
            st.session_state.history=(st.session_state.history+[entry])[-30:]
            st.session_state.context=next_session_context(st.session_state.context,o)
            st.session_state.last_session=o
        st.rerun()
