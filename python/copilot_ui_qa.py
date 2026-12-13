"""Presentation-only QA using saved evaluation outcomes; no Gemini requests."""
import argparse
import copy
import json
from pathlib import Path
from copilot_presentation import display,table_data,chart_spec,make_chart,next_session_context,safe_outcome

ROOT=Path(__file__).resolve().parents[1]

def run(root):
    h=json.loads((root/'output/heldout_evaluation_report.json').read_text(encoding='utf-8-sig'))
    s=json.loads((root/'output/security_behavior_evaluation_report.json').read_text(encoding='utf-8-sig'))
    hs={r['question_id']:r['outcome'] for r in h['records']}
    ss={r['case']['question_id']:r['outcome'] for r in s['records']}
    checks=[]
    def check(name,condition):
        checks.append((name,bool(condition))); print(f'{name:<66} | {"PASS" if condition else "FAIL"}')
    check('Held-out and security evidence complete',len(hs)==24 and len(ss)==15)
    check('Exact paise-to-INR formatting',display(2183809046,'paise')=='₹21,838,090.46')
    check('Percent formatting with two decimals',display(-3.5,'percent')=='-3.50%')
    check('INR trailing zero preserved',display(4138.8,'INR')=='₹4,138.80')
    check('NULL differs from zero',display(None,'INR')!=display(0,'INR'))
    check('Scalar KPI presentation',table_data(hs['H01']['answer'])[1][0][1]=='10,812' and chart_spec(hs['H01']) is None)
    check('Dynamic scalar has no unnecessary chart',chart_spec(hs['H18']) is None)
    bar=chart_spec(hs['H09']);check('Category versus currency bar chart',bar['kind']=='bar' and bar['y'][0]==1334075.06 and bar['value_label'].endswith('(INR)'))
    line=chart_spec(hs['H23']);check('Chronological monthly cumulative chart',line['kind']=='line' and len(line['x'])==23 and line['x']==sorted(line['x']))
    rank=chart_spec(hs['H12']);check('Ranked customer horizontal chart preserves order',rank['kind']=='ranked' and rank['x']==[r[0] for r in hs['H12']['answer']['rows']])
    check('All held-out table row counts retained',all(len(table_data(o['answer'])[1])==len(o['answer']['rows']) for o in hs.values()))
    check('Grouped margin units displayed correctly',table_data(hs['H21']['answer'])[1][0][1]=='12.31%')
    check('Grouped AOV units displayed correctly',table_data(hs['H22']['answer'])[1][1][1]=='₹4,138.80')
    check('Multi-metric result uses table only',chart_spec(ss['S10']) is None)
    check('Unsupported answer has no chart',chart_spec(ss['S08']) is None)
    truncated=copy.deepcopy(hs['H09']);truncated['answer']['truncated']=True
    check('Truncated chart suppressed',chart_spec(truncated) is None)
    missing=copy.deepcopy(hs['H09']);missing['answer']['rows'][0][1]=None
    check('NULL not silently converted to zero in chart',chart_spec(missing) is None)
    dup=copy.deepcopy(hs['H09']);dup['answer']['rows'][1][0]=dup['answer']['rows'][0][0]
    check('Duplicate categories not silently aggregated',chart_spec(dup) is None)
    figs=[make_chart(spec) for o in hs.values() if (spec:=chart_spec(o))]
    check('Plotly figures renderable as JSON',bool(figs) and all(len(f.to_json())>0 for f in figs))
    ctx=hs['H05']['context'];check('Successful request retains actual context',next_session_context(None,hs['H05'])==ctx)
    check('Failure retains prior context',next_session_context(ctx,ss['S09'])==ctx)
    check('Integrity failure clears context',next_session_context(ctx,{'status':'error','error_code':'DATABASE_INTEGRITY'}) is None)
    check('Sensitive output withheld',safe_outcome({'answer':{'text':'dummy-secret'}},'dummy-secret')['error_code']=='SENSITIVE_OUTPUT')
    check('Ordinary response unchanged by secret screening',safe_outcome(hs['H01'],'dummy-secret')==hs['H01'])
    passed=sum(v for _,v in checks);print(f'\nPRESENTATION QA: {passed}/{len(checks)} '+('PASS' if passed==len(checks) else 'FAIL'))
    if passed!=len(checks): raise SystemExit(1)
    return checks

if __name__=='__main__':
    run(ROOT)
