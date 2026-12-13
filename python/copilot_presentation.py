"""Presentation-only helpers. Never generate or execute SQL or model-written code."""
from decimal import Decimal, InvalidOperation
import re
import math
from datetime import date


def unit_for(name):
    name = name.lower()
    if name.endswith('_paise'): return 'paise'
    if name.endswith('_inr'): return 'INR'
    if name.endswith('_pct'): return 'percent'
    return None


def numeric(value):
    return isinstance(value, (int, float)) and not isinstance(value, bool) and math.isfinite(value)


def display(value, unit=None):
    if value is None: return 'NULL (undefined)'
    if unit in {'paise', 'INR', 'percent'}:
        try:
            n = Decimal(str(value))
            if n.is_finite():
                if unit == 'paise': return f'₹{n/100:,.2f}'
                if unit == 'INR': return f'₹{n:,.2f}'
                return f'{n:,.2f}%'
        except (InvalidOperation, ValueError):
            pass
    if isinstance(value, int) and not isinstance(value, bool): return f'{value:,}'
    return str(value)


def label(name):
    unit = unit_for(name)
    base = re.sub(r'_(paise|inr|pct)$', '', name, flags=re.I).replace('_',' ').strip().capitalize()
    return base + (' (INR)' if unit in {'paise','INR'} else ' (%)' if unit == 'percent' else '')


def table_data(answer):
    cols = answer.get('columns', []); rows = answer.get('rows', [])
    if len(set(cols)) != len(cols) or any(len(r)!=len(cols) for r in rows): raise ValueError('Invalid result table')
    # Avoid label collisions after currency conversion.
    labels = [label(c) for c in cols]
    if len(set(labels)) != len(labels): labels = cols
    if answer.get('kind') in {'kpi','undefined'} and cols == ['metric_id','value','unit']:
        return labels, [[str(r[0]), display(r[1],r[2]), str(r[2])] for r in rows]
    return labels, [[display(v,unit_for(c)) for c,v in zip(cols,r)] for r in rows]


def date_key(value):
    if not isinstance(value,str): return None
    if not re.fullmatch(r'\d{4}-\d{2}(-\d{2})?', value): return None
    try: return date.fromisoformat(value+'-01' if len(value)==7 else value)
    except ValueError: return None


def chart_spec(outcome):
    """Conservative two-column charts only. No silent dropping, aggregation or sorting of rank ties."""
    a=outcome.get('answer') or {}; cols=a.get('columns',[]); rows=a.get('rows',[])
    if outcome.get('status')!='ok' or a.get('truncated') or not rows: return None
    if len(cols)!=2 or len(rows)<2 or len(rows)>40 or any(len(r)!=2 for r in rows): return None
    if not all(isinstance(r[0],str) and numeric(r[1]) for r in rows): return None
    if len({r[0] for r in rows})!=len(rows): return None
    x=[r[0] for r in rows]; y=[r[1] for r in rows]
    unit=unit_for(cols[1]); vals=[float(Decimal(str(v))/100) if unit=='paise' else v for v in y]
    dates=[date_key(v) for v in x]
    if all(d is not None for d in dates):
        ix=sorted(range(len(x)),key=lambda i:dates[i]); kind='line'
        x=[x[i] for i in ix]; vals=[vals[i] for i in ix]
    elif any(d is not None for d in dates): return None
    else:
        sql=(outcome.get('result') or {}).get('executed_sql') or ''
        ranked=bool(re.search(r'\bORDER\s+BY\b.*?\bDESC\b.*?\bLIMIT\s+\d+',sql,re.I|re.S)) and all(y[i]>=y[i+1] for i in range(len(y)-1))
        kind='ranked' if ranked else 'bar'
    return {'kind':kind,'x':x,'y':vals,'category_label':label(cols[0]),'value_label':label(cols[1]),'unit':unit}


def make_chart(spec):
    import plotly.graph_objects as go
    x,y=spec['x'],spec['y']; kind=spec['kind']; vl=spec['value_label']; cl=spec['category_label']
    if kind=='line':
        fig=go.Figure(go.Scatter(x=x,y=y,mode='lines+markers',line={'color':'#315D40','width':3},marker={'color':'#B68B32'},name=vl))
    elif kind=='ranked':
        fig=go.Figure(go.Bar(x=y,y=x,orientation='h',marker_color='#315D40',name=vl))
        fig.update_yaxes(autorange='reversed',categoryorder='array',categoryarray=x)
    else: fig=go.Figure(go.Bar(x=x,y=y,marker_color='#315D40',name=vl))
    fig.update_layout(template='plotly_white',height=max(320,min(650,24*len(x)+120)) if kind=='ranked' else 350,margin={'l':30,'r':20,'t':25,'b':40},paper_bgcolor='#FFFFFF',plot_bgcolor='#FFFFFF',font={'color':'#233A2D'},showlegend=False,xaxis_title=vl if kind=='ranked' else cl,yaxis_title=cl if kind=='ranked' else vl)
    axis=fig.update_xaxes if kind=='ranked' else fig.update_yaxes
    axis(rangemode='tozero',tickformat=',.2f' if spec['unit'] in {'paise','INR','percent'} else None,ticksuffix='%' if spec['unit']=='percent' else '')
    if kind!='ranked': fig.update_xaxes(type='category',categoryorder='array',categoryarray=x)
    return fig


def next_session_context(prior,outcome):
    if outcome.get('error_code') in {'INVALID_CONTEXT','DATABASE_INTEGRITY','LIFECYCLE_OR_INTEGRITY'}: return None
    if outcome.get('status')=='ok': return outcome.get('context')
    return prior


def safe_outcome(outcome,secret):
    import json
    if secret and (secret in json.dumps(outcome,ensure_ascii=False)):
        return {'status':'error','error_code':'SENSITIVE_OUTPUT','context':None,'result':None,'answer':{'text':'The response was withheld because sensitive material was detected.','kind':'unavailable','rows':[],'columns':[]}}
    return outcome
