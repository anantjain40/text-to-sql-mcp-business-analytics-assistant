"""Project 16: offline, read-only business investigations; no model calls."""
import csv
import hashlib
import json
import sqlite3
from collections import defaultdict
from contextlib import closing
from decimal import Decimal, ROUND_HALF_UP
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
FIELDS = ('all_orders','completed_orders','cancelled_orders','returned_orders','gross_sales_paise','discount_amount_paise','net_sales_paise','total_cost_paise','gross_profit_paise','loss_making_orders','loss_amount_paise')
GROUPS = {
    'overall': ("'All'", lambda r: 'All'),
    'region': ('f.region', lambda r: r['region']),
    'category': ('p.product_category', lambda r: r['product_category']),
    'product': ('f.product_id', lambda r: r['product_id']),
    'segment': ('c.customer_segment', lambda r: r['customer_segment']),
    'channel': ('f.sales_channel', lambda r: r['sales_channel']),
    'discount': ('f.discount_pct', lambda r: r['discount_pct']),
    'month': ('substr(f.order_date,1,7)', lambda r: r['order_date'][:7]),
    'quarter': ("substr(f.order_date,1,4)||'-Q'||((CAST(substr(f.order_date,6,2) AS INTEGER)-1)/3+1)", lambda r: r['order_date'][:4]+'-Q'+str((int(r['order_date'][5:7])-1)//3+1)),
    'region_category': ("f.region||' / '||p.product_category", lambda r: r['region']+' / '+r['product_category']),
    'region_discount': ("f.region||' / '||f.discount_pct", lambda r: r['region']+' / '+r['discount_pct']),
    'comparable_ytd': ('substr(f.order_date,1,4)', lambda r: r['order_date'][:4]),
}
JOIN = ' FROM fact_orders f JOIN dim_customers c ON c.customer_id=f.customer_id JOIN dim_products p ON p.product_id=f.product_id '
SUMS = "COUNT(*), SUM(f.order_status='Completed'), SUM(f.order_status='Cancelled'), SUM(f.order_status='Returned'), " + ', '.join(f"SUM(CASE WHEN f.order_status='Completed' THEN f.{k} ELSE 0 END)" for k in FIELDS[4:9]) + ", SUM(CASE WHEN f.order_status='Completed' AND f.gross_profit_paise<0 THEN 1 ELSE 0 END), SUM(CASE WHEN f.order_status='Completed' AND f.gross_profit_paise<0 THEN -f.gross_profit_paise ELSE 0 END)"

def sha(p): return hashlib.sha256(p.read_bytes()).hexdigest()
def ratio(n,d): return str((Decimal(n)*100/Decimal(d)).quantize(Decimal('0.01'),rounding=ROUND_HALF_UP)) if d else None

def read_source(source):
    with source.open(encoding='utf-8',newline='') as f: return list(csv.DictReader(f))

def contributions(r):
    s=r['order_status']; done=s=='Completed'
    money=[int(Decimal(r[k.removesuffix('_paise')+'_inr'])*100) if done else 0 for k in FIELDS[4:9]]
    profit=money[-1]
    return (1,int(done),int(s=='Cancelled'),int(s=='Returned'),*money,int(done and profit<0),max(0,-profit))

def analyze(source,db):
    rows=read_source(source); checks={}; groups={}; queries={}
    with closing(sqlite3.connect(db.resolve().as_uri()+'?mode=ro',uri=True)) as conn:
        conn.execute('PRAGMA query_only=ON')
        checks['Read-only SQLite connection']=conn.execute('PRAGMA query_only').fetchone()==(1,)
        for name,(expr,key) in GROUPS.items():
            where=" WHERE substr(f.order_date,6,2)<='11'" if name=='comparable_ytd' else ''
            sql=f'SELECT {expr}, {SUMS}'+JOIN+where+f' GROUP BY {expr} ORDER BY {expr}'
            actual={str(x[0]):tuple(x[1:]) for x in conn.execute(sql)}
            independent=defaultdict(lambda:[0]*len(FIELDS))
            for r in rows:
                if name=='comparable_ytd' and r['order_date'][5:7]>'11': continue
                a=independent[str(key(r))]
                for i,v in enumerate(contributions(r)): a[i]+=v
            checks[name+' SQL equals independent CSV']=actual=={k:tuple(v) for k,v in independent.items()}
            groups[name]=[];queries[name]=sql
            for k,v in actual.items():
                d=dict(zip(FIELDS,v))
                groups[name].append({'group':k,**d,'gross_margin_pct':ratio(d['gross_profit_paise'],d['net_sales_paise']),'weighted_discount_rate_pct':ratio(d['discount_amount_paise'],d['gross_sales_paise']),'loss_making_rate_pct':ratio(d['loss_making_orders'],d['completed_orders']),'cancellation_rate_pct':ratio(d['cancelled_orders'],d['all_orders']),'return_rate_pct':ratio(d['returned_orders'],d['completed_orders']+d['returned_orders'])})
    base=groups['overall'][0]
    checks['Canonical completed totals']=tuple(base[k] for k in ('all_orders','completed_orders','net_sales_paise','gross_profit_paise','loss_making_orders'))==(12000,10812,11945062053,2183809046,1075)
    checks['All complete breakdown totals reconcile']=all(all(sum(r[k] for r in g)==base[k] for k in FIELDS) for n,g in groups.items() if n!='comparable_ytd')
    checks['Gross sales less discount and cost reconcile']=all(r['gross_sales_paise']-r['discount_amount_paise']==r['net_sales_paise'] and r['net_sales_paise']-r['total_cost_paise']==r['gross_profit_paise'] for g in groups.values() for r in g)
    checks['Monthly and quarter coverage']=len(groups['month'])==23 and len(groups['quarter'])==8
    ytd=groups['comparable_ytd']; checks['Comparable YTD reference']=len(ytd)==2 and [r['net_sales_paise'] for r in ytd]==[5110017779,6213017775]
    return groups,queries,checks

def main():
    from evaluate_heldout import verified
    manifest,_,freeze_hash=verified()
    cfg=manifest['state']['configuration']; db=ROOT/'database/business_analytics.db'; source=ROOT/'data/business_sales.csv'
    before={p:sha(p) for p in (source,db)}
    for p,h in before.items():
        if h!=cfg['artifacts'][p.relative_to(ROOT).as_posix()]: raise ValueError('Frozen input mismatch')
    groups,queries,checks=analyze(source,db)
    _,_,after_freeze=verified()
    checks['Frozen configuration and input bytes unchanged']=after_freeze==freeze_hash and all(sha(p)==h for p,h in before.items())
    for k,v in checks.items(): print(f'{k:<58} | {"PASS" if v else "FAIL"}')
    if not all(checks.values()): raise SystemExit('Investigation QA failed; no report written.')
    out=ROOT/'output'; report={'status':'PASS','passed':sum(checks.values()),'total':len(checks),'checks':checks,'freeze_sha256':freeze_hash,'database_sha256':before[db],'source_sha256':before[source],'currency_storage':'integer paise','scope':'Synthetic observed transactions; completed-only financial amounts; 2026-Q4 is partial through November. Comparable YTD excludes December in both years.','breakdowns':groups,'reference_sql':queries,'gemini_requests':0}
    path=out/'business_investigation_report.json'; temp=path.with_suffix('.tmp'); temp.write_text(json.dumps(report,indent=2,allow_nan=False),encoding='utf-8');temp.replace(path)
    print('\n===== BUSINESS INVESTIGATION SUMMARY =====')
    for name in ('region','category','channel','discount','quarter','comparable_ytd'):
        print('\n'+name.upper())
        for r in groups[name]: print(f"{r['group']:<22} Sales INR {Decimal(r['net_sales_paise'])/100:>14,.2f} | Profit INR {Decimal(r['gross_profit_paise'])/100:>12,.2f} | Margin {r['gross_margin_pct']}% | Loss orders {r['loss_making_orders']}/{r['completed_orders']}")
    print(f'\nBUSINESS INVESTIGATION QA: {sum(checks.values())}/{len(checks)} PASS');print('Report:',path);print('Gemini requests: 0')

if __name__=='__main__': main()
