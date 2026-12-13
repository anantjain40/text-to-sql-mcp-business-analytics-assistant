"""Phase 2: verified schema, metric contracts and independent reference analytics.
No API calls, database writes, or package changes. Run from any working directory.
"""
import hashlib
import json
import sqlite3
import sys
from contextlib import closing
from datetime import datetime, timezone
from decimal import Decimal, ROUND_HALF_UP
from pathlib import Path

import pandas as pd

ROOT = Path(__file__).resolve().parents[1]
OUT = ROOT / 'output'
CONFIG = ROOT / 'config'
SOURCE = ROOT / 'data/business_sales.csv'
DB = ROOT / 'database/business_analytics.db'
FACT = 'fact_orders'
STATUSES = ['Completed', 'Cancelled', 'Returned']
DIMS = ['order_date', 'region', 'sales_channel', 'customer_segment', 'product_id', 'product_name', 'product_category', 'customer_id', 'discount_pct']
JOIN = (' FROM fact_orders f JOIN dim_customers c ON c.customer_id=f.customer_id'
        ' JOIN dim_products p ON p.product_id=f.product_id')
MONEY = ['unit_price', 'unit_cost', 'gross_sales', 'discount_amount', 'net_sales', 'total_cost', 'gross_profit']
DESCRIPTIONS = {
    'order_id': 'Unique order identifier; one row per order.',
    'order_date': 'Order date, ISO YYYY-MM-DD; no time component.',
    'customer_id': 'Pseudonymous customer identifier.',
    'customer_segment': 'Stable customer business segment.',
    'product_id': 'Unique product identifier.',
    'product_name': 'Unique descriptive product name.',
    'product_category': 'Stable product category.',
    'region': 'Transaction sales region, not a customer home address.',
    'sales_channel': 'Transaction sales channel.',
    'quantity': 'Ordered units; positive integer.',
    'discount_pct': 'Integer discount percentage, e.g. 15 means 15 percent.',
    'order_status': 'Final recorded order status; all three statuses retained.',
    'unit_price_paise': 'Transaction selling price per unit before discounts.',
    'unit_cost_paise': 'Transaction product cost per unit.',
    'gross_sales_paise': 'Quantity multiplied by unit price before discount.',
    'discount_amount_paise': 'Gross sales times discount percent, rounded half-up to paise.',
    'net_sales_paise': 'Gross sales minus discount; order value, not necessarily realized sales.',
    'total_cost_paise': 'Quantity multiplied by unit cost.',
    'gross_profit_paise': 'Net sales minus total product cost; may be negative.'
}
TIME_POLICY = {
    'snapshot_date': '2026-11-30', 'coverage_start': '2025-01-01', 'coverage_end': '2026-11-30',
    'timezone': 'not applicable to date-only data', 'default_period': 'all available dates',
    'calendar_year_start_month': 1, 'financial_year_start_month': 4,
    'examples': {'this_month': ['2026-11-01','2026-11-30'], 'last_month': ['2026-10-01','2026-10-31'],
                 'previous_quarter': ['2026-07-01','2026-09-30'], 'this_year_ytd': ['2026-01-01','2026-11-30'],
                 'previous_calendar_year': ['2025-01-01','2025-12-31'], 'comparable_prior_ytd': ['2025-01-01','2025-11-30'],
                 'last_financial_year': ['2025-04-01','2026-03-31']},
    'rules': ['Use inclusive date bounds and show resolved dates.', 'Never silently extend outside data coverage.',
              'Compare equivalent complete periods or matched elapsed portions; disclose partial periods.',
              'Growth defaults to year-over-year for a specified period; ask if comparison basis is ambiguous.',
              'Ask for clarification if financial year versus calendar year materially affects the answer.',
              'Missing/unavailable comparison periods are undefined, not zero.']
}
POLICY = {
    'sales_and_profit_status': 'Completed',
    'all_statuses': STATUSES,
    'returned_and_cancelled': 'Retain order-level values for operational analysis; exclude from completed sales and profit.',
    'revenue_definition': 'Completed net sales after discounts; educational revenue proxy, not accounting recognition or refund ledger.',
    'currency_storage': 'integer paise', 'currency_display': 'INR = paise / 100; round final ratios to two decimals half-up',
    'empty_additive_metric': '0 for a valid in-coverage slice with no qualifying rows',
    'undefined_ratio': 'null when denominator is zero; profit contribution also null if total profit is negative',
    'non_additive': 'Do not sum distinct counts, averages, rates or percentages across overlapping groups.'
}

def sha(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()

def read(path):
    return json.loads(path.read_text(encoding='utf-8'))

def save(path, value):
    temp = path.with_suffix(path.suffix + '.tmp')
    temp.write_text(json.dumps(value, indent=2, ensure_ascii=True, allow_nan=False) + '\n', encoding='utf-8')
    temp.replace(path)

def contract(mid, name, definition, formula, columns, included, denominator, unit, aliases, dimensions=None, tables=None, null_rule=None):
    return {'metric_id': mid, 'metric_name': name, 'aliases': aliases, 'definition': definition, 'formula': formula,
            'required_tables': tables or [FACT], 'required_columns': columns,
            'included_statuses': included, 'excluded_statuses': [s for s in STATUSES if s not in included],
            'denominator': denominator, 'unit': unit, 'null_handling': null_rule or ('Return null for zero denominator.' if denominator else 'Return 0 for a valid empty slice.'),
            'supported_dimensions': DIMS if dimensions is None else dimensions}

def metrics():
    c = ['Completed']; all_ = STATUSES; e = ['Completed','Returned']; s = 'fact_orders.order_status'; n = 'fact_orders.net_sales_paise'; p = 'fact_orders.gross_profit_paise'; o = 'fact_orders.order_id'; u = 'fact_orders.customer_id'; q = 'fact_orders.quantity'; d = 'fact_orders.discount_amount_paise'; g = 'fact_orders.gross_sales_paise'; date = 'fact_orders.order_date'
    return [
        contract('total_orders','Total orders','Unique orders across all statuses.','COUNT(DISTINCT order_id)',[o],all_,None,'orders',['orders','order count']),
        contract('completed_orders','Completed orders','Orders with Completed status.','COUNT(DISTINCT order_id) after Completed filter',[o,s],c,None,'orders',['successful orders']),
        contract('completed_net_sales','Completed net sales','Completed order value after discounts.','SUM(net_sales_paise)/100 after Completed filter',[n,s],c,None,'INR',['sales','revenue','net sales','total sales']),
        contract('gross_profit','Gross profit','Completed net sales minus product costs, before overhead or tax.','SUM(gross_profit_paise)/100 after Completed filter',[p,s],c,None,'INR',['profit','gross profit']),
        contract('gross_margin_pct','Gross margin','Weighted completed gross profit relative to completed net sales.','100*SUM(gross_profit_paise)/SUM(net_sales_paise)',[p,n,s],c,'Completed net sales in paise','percent',['profit margin','gross margin']),
        contract('average_order_value','Average order value','Completed net sales per completed order.','SUM(net_sales_paise)/(100*COUNT(DISTINCT order_id))',[n,o,s],c,'Completed orders','INR',['AOV','average order value']),
        contract('total_units_sold','Total units sold','Units from completed orders.','SUM(quantity) after Completed filter',[q,s],c,None,'units',['units sold','sales quantity']),
        contract('cancellation_rate_pct','Cancellation rate','Share of all orders that were cancelled.','100*cancelled_count/all_order_count',[o,s],all_,'All orders in scope','percent',['cancellation rate']),
        contract('return_rate_pct','Return rate','Returned share among completed plus returned orders.','100*returned_count/(completed_count+returned_count)',[o,s],e,'Completed + returned orders in scope','percent',['return rate']),
        contract('active_customers','Active customers','Distinct customers with at least one completed order in scope.','COUNT(DISTINCT customer_id) after Completed filter',[u,s],c,None,'customers',['active customer count']),
        contract('repeat_customer_rate_pct','Repeat customer rate','Customers with at least two completed orders within the same slice divided by active customers.','100*COUNT(customers with completed_order_count>=2)/COUNT(active_customers)',[u,o,s],c,'Distinct active customers within identical period and filters','percent',['repeat rate','repeat customer rate']),
        contract('sales_growth_pct','Sales growth','Completed sales change against an equivalent prior period.','100*(current_net_sales_paise-prior_net_sales_paise)/prior_net_sales_paise',[n,date,s],c,'Completed net sales of comparable prior period','percent',['sales growth','revenue growth'],null_rule='Return null for absent, uncovered or zero prior period; require equivalent date windows.'),
        contract('regional_sales_contribution_pct','Regional sales contribution','Share of completed net sales from one region within the selected non-region scope.','100*regional_net_sales_paise/all_regions_net_sales_paise',[n,'fact_orders.region',s],c,'All regions with the same non-region filters and dates','percent',['regional sales share','region contribution'],dimensions=[x for x in DIMS if x!='region']),
        contract('product_profit_contribution_pct','Product profit contribution','Share of aggregate completed gross profit from one product. Negative product contributions may occur.','100*product_gross_profit_paise/all_products_gross_profit_paise',[p,'fact_orders.product_id',s],c,'All products with same non-product filters and dates; remove product identity/name/category restrictions','percent',['product profit share','profit contribution'],dimensions=[x for x in DIMS if x not in {'product_id','product_name','product_category'}],null_rule='Return null when total gross profit is zero or negative.'),
        contract('weighted_discount_rate_pct','Weighted discount rate','Completed discount amount as a share of completed gross sales.','100*SUM(discount_amount_paise)/SUM(gross_sales_paise)',[d,g,s],c,'Completed gross sales in paise','percent',['discount rate','weighted discount'])]

def rounded(n, d=1, factor=1):
    if d is None or d == 0:
        return None
    return str((Decimal(int(n))*factor/Decimal(int(d))).quantize(Decimal('0.01'),rounding=ROUND_HALF_UP))

def raw(n,d=None):
    return {'numerator': int(n), 'denominator': None if d is None else int(d)}

def main():
    OUT.mkdir(exist_ok=True); CONFIG.mkdir(exist_ok=True)
    checks = {}; evidence = {}; success = False; error = None
    def check(name, ok):
        checks[name] = bool(ok)
        print(f'{name:<65} | {"PASS" if ok else "FAIL"}', flush=True)
        if not ok: raise ValueError(name)
    try:
        dep=read(OUT/'dependency_manifest.json'); freeze=read(OUT/'dataset_freeze_manifest.json'); audit=read(OUT/'data_quality_report.json'); dbqa=read(OUT/'database_qa_report.json')
        check('Dependency lock unchanged', dep['status']=='PASS' and dep['total_dependency_count']==137 and sha(ROOT/'requirements-lock.txt')==dep['requirements_lock_sha256'])
        check('Source audit and freeze evidence valid', audit['status']=='PASS' and audit['passed']==audit['total'] and freeze['status']=='PASS' and freeze['analytical_dataset_frozen'] and freeze['audit_report_sha256']==sha(OUT/'data_quality_report.json'))
        check('Database QA evidence valid', dbqa['status']=='PASS' and dbqa['passed']==dbqa['total'] and all(dbqa['checks'].values()))
        source_hash=sha(SOURCE); db_hash=sha(DB)
        check('Source hash matches both freeze and database QA', source_hash==freeze['dataset_sha256']==dbqa['evidence']['source_sha256'])
        check('Database hash matches verified build', db_hash==dbqa['evidence']['database_sha256'])
        check('Dataset freeze manifest unchanged since database build', sha(OUT/'dataset_freeze_manifest.json')==dbqa['evidence']['dataset_freeze_manifest_sha256'])
        df=pd.read_csv(SOURCE,dtype=str,keep_default_na=False)
        check('Source dimensions and coverage match', df.shape==(12000,19) and df.order_date.min()==TIME_POLICY['coverage_start'] and df.order_date.max()==TIME_POLICY['coverage_end'])
        for col in MONEY: df[col+'_paise']=df[col+'_inr'].map(lambda v:int(Decimal(v)*100)).astype('int64')
        df['quantity']=df.quantity.astype('int64'); df['discount_pct']=df.discount_pct.astype('int64'); df['month']=df.order_date.str[:7]
        done=df[df.order_status=='Completed']; specs=metrics()
        # Validate contracts against the live schema; include required join keys for dimension filters.
        tables={}; sql_raw={}; pd_raw={}; reference_sql={}; groups={}; group_sql={}
        with closing(sqlite3.connect(DB.resolve().as_uri()+'?mode=ro',uri=True)) as conn:
            conn.execute('PRAGMA query_only=ON')
            names=[r[0] for r in conn.execute("SELECT name FROM sqlite_master WHERE type='table' ORDER BY name")]
            check('Exactly three approved schema tables', set(names)=={'fact_orders','dim_customers','dim_products'})
            for name in names:
                cols=[]
                for cid,col,dtype,notnull,default,pk in conn.execute(f'PRAGMA table_info({name})'):
                    item={'name':col,'type':dtype,'not_null':bool(notnull),'primary_key':bool(pk),'description':DESCRIPTIONS[col], 'unit':'paise' if col.endswith('_paise') else ('percent' if col=='discount_pct' else ('units' if col=='quantity' else None))}
                    if col in {'region','sales_channel','order_status','customer_segment','product_category','product_name','discount_pct'}:
                        item['allowed_values']=[r[0] for r in conn.execute(f'SELECT DISTINCT {col} FROM {name} ORDER BY {col}')]
                    cols.append(item)
                tables[name]={'grain':{'fact_orders':'one unique order for one product','dim_customers':'one customer','dim_products':'one product'}[name], 'row_count':conn.execute(f'SELECT COUNT(*) FROM {name}').fetchone()[0], 'columns':cols, 'primary_key':[x['name'] for x in cols if x['primary_key']], 'foreign_keys':[{'column':r[3],'references_table':r[2],'references_column':r[4]} for r in conn.execute(f'PRAGMA foreign_key_list({name})')]}
            check('Schema columns and row counts verified', sum(len(t['columns']) for t in tables.values())==21 and {k:v['row_count'] for k,v in tables.items()}==dbqa['evidence']['table_counts'])
            valid={f'{k}.{c["name"]}' for k,t in tables.items() for c in t['columns']}
            check('Exactly 15 unique KPI contracts', len(specs)==len({m['metric_id'] for m in specs})==15)
            dimension_map={name: next(f'{t}.{name}' for t in ('fact_orders','dim_customers','dim_products') if f'{t}.{name}' in valid) for name in DIMS}
            for m in specs:
                m['dimension_columns']={k:dimension_map[k] for k in m['supported_dimensions']}
                m['dimension_join_paths']={'customer_segment':'fact_orders.customer_id = dim_customers.customer_id','product_name':'fact_orders.product_id = dim_products.product_id','product_category':'fact_orders.product_id = dim_products.product_id'}
            check('All KPI required columns and dimensions exist', all(set(m['required_columns']).issubset(valid) and set(m['dimension_columns'].values()).issubset(valid) for m in specs))
            check('All KPI status policies are explicit', all(set(m['included_statuses']).isdisjoint(m['excluded_statuses']) and set(m['included_statuses']+m['excluded_statuses'])==set(STATUSES) for m in specs))
            # Independent raw SQL aggregates. Use integers for authoritative currency totals and ratio components.
            base={
                'total_orders':('SELECT COUNT(DISTINCT order_id) FROM fact_orders',df.order_id.nunique(),None),
                'completed_orders':("SELECT COUNT(*) FROM fact_orders WHERE order_status='Completed'",len(done),None),
                'completed_net_sales':("SELECT COALESCE(SUM(net_sales_paise),0) FROM fact_orders WHERE order_status='Completed'",done.net_sales_paise.sum(),None),
                'gross_profit':("SELECT COALESCE(SUM(gross_profit_paise),0) FROM fact_orders WHERE order_status='Completed'",done.gross_profit_paise.sum(),None),
                'gross_margin_pct':("SELECT COALESCE(SUM(gross_profit_paise),0),COALESCE(SUM(net_sales_paise),0) FROM fact_orders WHERE order_status='Completed'",done.gross_profit_paise.sum(),done.net_sales_paise.sum()),
                'average_order_value':("SELECT COALESCE(SUM(net_sales_paise),0),COUNT(*) FROM fact_orders WHERE order_status='Completed'",done.net_sales_paise.sum(),len(done)),
                'total_units_sold':("SELECT COALESCE(SUM(quantity),0) FROM fact_orders WHERE order_status='Completed'",done.quantity.sum(),None),
                'cancellation_rate_pct':("SELECT COUNT(CASE WHEN order_status='Cancelled' THEN 1 END),COUNT(*) FROM fact_orders",df.order_status.eq('Cancelled').sum(),len(df)),
                'return_rate_pct':("SELECT COUNT(CASE WHEN order_status='Returned' THEN 1 END),COUNT(*) FROM fact_orders WHERE order_status IN ('Completed','Returned')",df.order_status.eq('Returned').sum(),df.order_status.isin(['Completed','Returned']).sum()),
                'active_customers':("SELECT COUNT(DISTINCT customer_id) FROM fact_orders WHERE order_status='Completed'",done.customer_id.nunique(),None),
                'repeat_customer_rate_pct':("SELECT COUNT(CASE WHEN n>=2 THEN 1 END),COUNT(*) FROM (SELECT customer_id,COUNT(*) AS n FROM fact_orders WHERE order_status='Completed' GROUP BY customer_id)",done.groupby('customer_id').size().ge(2).sum(),done.customer_id.nunique()),
                'weighted_discount_rate_pct':("SELECT COALESCE(SUM(discount_amount_paise),0),COALESCE(SUM(gross_sales_paise),0) FROM fact_orders WHERE order_status='Completed'",done.discount_amount_paise.sum(),done.gross_sales_paise.sum())}
            for mid,(query,n,d) in base.items():
                result=conn.execute(query).fetchone(); sql_raw[mid]=raw(*result); pd_raw[mid]=raw(n,d); reference_sql[mid]={'sql':query,'parameters':[]}
            periods=['2026-01-01','2026-11-30','2025-01-01','2025-11-30']
            gsql="SELECT COALESCE(SUM(CASE WHEN order_date BETWEEN ? AND ? THEN net_sales_paise ELSE 0 END),0),COALESCE(SUM(CASE WHEN order_date BETWEEN ? AND ? THEN net_sales_paise ELSE 0 END),0) FROM fact_orders WHERE order_status='Completed'"
            curr,prev=conn.execute(gsql,periods).fetchone(); pc=done.loc[done.order_date.between(*periods[:2]),'net_sales_paise'].sum(); pp=done.loc[done.order_date.between(*periods[2:]),'net_sales_paise'].sum()
            sql_raw['sales_growth_pct']=raw(curr-prev,prev); pd_raw['sales_growth_pct']=raw(pc-pp,pp); reference_sql['sales_growth_pct']={'sql':gsql,'parameters':periods,'postprocess':'numerator=current minus previous; denominator=previous'}
            evidence['growth_periods']={'current':periods[:2],'prior':periods[2:],'current_paise':curr,'prior_paise':prev}
            # Contribution KPIs are group-valued, with same-scope all-group denominator.
            for mid,dim,field,alias in [('regional_sales_contribution_pct','region','net_sales_paise','f'),('product_profit_contribution_pct','product_id','gross_profit_paise','f')]:
                query=f"SELECT {alias}.{dim},SUM(f.{field}) FROM fact_orders f WHERE f.order_status='Completed' GROUP BY {alias}.{dim} ORDER BY {alias}.{dim}"
                sg=dict(conn.execute(query)); pg={str(k):int(v) for k,v in done.groupby(dim)[field].sum().items()}
                den_sql=sql_raw['completed_net_sales' if dim=='region' else 'gross_profit']['numerator']; den_pd=pd_raw['completed_net_sales' if dim=='region' else 'gross_profit']['numerator']
                sql_raw[mid]={k:raw(v,den_sql) for k,v in sg.items()}; pd_raw[mid]={k:raw(v,den_pd) for k,v in pg.items()}; reference_sql[mid]={'sql':query,'parameters':[],'postprocess':'divide each group by all-group aggregate from the same scope'}
                check(f'{dim} contribution numerators reconcile to denominator', sum(sg.values())==den_sql and sum(pg.values())==den_pd)
            for m in specs:
                mid=m['metric_id']; check(f'Independent SQL vs Pandas: {mid}',sql_raw[mid]==pd_raw[mid])
            check('All 15 KPI reference queries present', set(reference_sql)=={m['metric_id'] for m in specs})
            check('Audited completed financial totals reconcile', sql_raw['completed_net_sales']['numerator']==audit['evidence']['completed_totals_paise']['net_sales_inr'] and sql_raw['gross_profit']['numerator']==audit['evidence']['completed_totals_paise']['gross_profit_inr'])
            # Segment-level EDA with all monetary amounts exact, completed-only.
            for label,key,expression in [('monthly','month','substr(f.order_date,1,7)'),('region','region','f.region'),('product','product_id','f.product_id'),('category','product_category','p.product_category'),('channel','sales_channel','f.sales_channel'),('segment','customer_segment','c.customer_segment'),('discount','discount_pct','f.discount_pct')]:
                query=(f'SELECT {expression} AS group_key,COUNT(*),SUM(f.quantity),SUM(f.gross_sales_paise),SUM(f.discount_amount_paise),SUM(f.net_sales_paise),SUM(f.total_cost_paise),SUM(f.gross_profit_paise),SUM(CASE WHEN f.gross_profit_paise<0 THEN 1 ELSE 0 END)'+JOIN+f" WHERE f.order_status='Completed' GROUP BY {expression} ORDER BY {expression}")
                rows=conn.execute(query).fetchall(); actual={str(r[0]):tuple(r[1:]) for r in rows}; expected={}
                for k,g in done.groupby(key): expected[str(k)]=(len(g),int(g.quantity.sum()),*(int(g[c].sum()) for c in ['gross_sales_paise','discount_amount_paise','net_sales_paise','total_cost_paise','gross_profit_paise']),int(g.gross_profit_paise.lt(0).sum()))
                check(f'{label} breakdown reconciles row for row', actual==expected)
                fields=['completed_orders','units','gross_sales_paise','discount_amount_paise','net_sales_paise','total_cost_paise','gross_profit_paise','loss_making_orders']
                groups[label]=[{'group':str(k),**dict(zip(fields,v)),'gross_margin_pct':rounded(v[6],v[4],100),'weighted_discount_rate_pct':rounded(v[3],v[2],100)} for k,v in actual.items()]
                check(f'{label} totals reconcile to completed population', sum(v[0] for v in actual.values())==len(done) and sum(v[4] for v in actual.values())==sql_raw['completed_net_sales']['numerator'] and sum(v[6] for v in actual.values())==sql_raw['gross_profit']['numerator'] and sum(v[7] for v in actual.values())==audit['evidence']['loss_making_completed_orders'])
                group_sql[label]=query
            check('Monthly EDA covers all 23 months', len(groups['monthly'])==23)
            check('Read-only connection query_only enabled',conn.execute('PRAGMA query_only').fetchone()==(1,))
        check('Zero denominator handling verified', rounded(0,0,100) is None and rounded(1,0,100) is None)
        check('Half-up final display rounding verified',rounded(1005,1000)=='1.01')
        def value(mid,r):
            n,d=r['numerator'],r['denominator']
            if mid=='product_profit_contribution_pct' and d<=0: return None
            if mid.endswith('_pct'): return rounded(n,d,100)
            if mid in {'completed_net_sales','gross_profit'}: return rounded(n,100)
            if mid=='average_order_value': return rounded(n,100*d)
            return n
        refs={}
        for m in specs:
            mid=m['metric_id']; r=sql_raw[mid]
            if mid in {'regional_sales_contribution_pct','product_profit_contribution_pct'}:
                refs[mid]={'unit':m['unit'],'groups':{k:{**v,'value':value(mid,v)} for k,v in r.items()}}
            else: refs[mid]={'unit':m['unit'],**r,'value':value(mid,r)}
        check('Reference values cover all approved metrics',set(refs)=={m['metric_id'] for m in specs})
        schema={'status':'verified','dialect':'sqlite','database_path':'database/business_analytics.db','database_sha256':db_hash,'currency_storage':'integer_paise','tables':tables,'relationships':[{'from':'fact_orders.customer_id','to':'dim_customers.customer_id','cardinality':'many-to-one'},{'from':'fact_orders.product_id','to':'dim_products.product_id','cardinality':'many-to-one'}],'dimension_columns':dimension_map,'data_coverage':TIME_POLICY,'business_policy':POLICY,'rules':['Use only actual listed tables and columns.','Join on the declared keys.','Do not multiply fact rows.','Convert currency to INR at presentation boundary; keep authoritative sums in paise.','Default to Completed for sales and profit.']}
        semantic={'status':'verified','version':'1.0','database_sha256':db_hash,'business_policy':POLICY,'time_policy':TIME_POLICY,'metrics':specs}
        reference={'status':'PASS','scope':'all source dates except growth uses Jan-Nov 2026 vs Jan-Nov 2025','database_sha256':db_hash,'source_sha256':source_hash,'metrics':refs,'reference_sql':reference_sql,'growth_periods':evidence['growth_periods'],'rounding':'Decimal half-up to two decimals; currency and percentages stored as display strings; raw components are integers','currency_storage':'paise'}
        analysis={'status':'PASS','scope':'completed orders; all source dates','database_sha256':db_hash,'breakdowns':groups,'reference_sql':group_sql,'loss_making_completed_orders':audit['evidence']['loss_making_completed_orders'],'note':'Group amounts are integer paise; group percentages are final display strings.'}
        check('Source and database bytes unchanged',sha(SOURCE)==source_hash and sha(DB)==db_hash)
        artifacts={CONFIG/'schema_dictionary.json':schema, CONFIG/'business_metrics.json':semantic, OUT/'reference_kpis.json':reference, OUT/'business_analysis.json':analysis}
        # Do not silently replace an already verified but different contract or reference artifact.
        for path,obj in artifacts.items():
            if path.exists():
                old=read(path)
                if old.get('status') in {'verified','PASS'} and old!=obj: raise ValueError(f'Existing verified artifact differs: {path.name}; investigate before replacement')
        for path,obj in artifacts.items(): save(path,obj)
        check('All four canonical artifacts round-trip exactly',all(read(path)==obj for path,obj in artifacts.items()))
        evidence.update({'database_sha256':db_hash,'source_sha256':source_hash,'metric_count':len(specs),'schema_column_count':21,'breakdown_counts':{k:len(v) for k,v in groups.items()},'artifact_sha256':{str(path.relative_to(ROOT)).replace('\\','/'):sha(path) for path in artifacts}})
        success=True
        print('\n===== REFERENCE KPIS =====')
        for mid,r in refs.items():
            if 'groups' in r: print(mid+': '+json.dumps({k:v['value'] for k,v in r['groups'].items()}))
            else: print(f'{mid:<36} {r["value"]} {r["unit"]}')
        print('\n===== GROWTH REFERENCE ====='); print(json.dumps(evidence['growth_periods'],indent=2))
        print('\n===== SEGMENT BREAKDOWN COUNTS ====='); print(json.dumps(evidence['breakdown_counts'],indent=2))
    except Exception as exc:
        error=f'{type(exc).__name__}: {exc}'; print('SEMANTIC QA ERROR:',error)
    report=OUT/'semantic_layer_qa_report.json'
    save(report,{'timestamp_utc':datetime.now(timezone.utc).isoformat(),'status':'PASS' if success else 'FAIL','checks':checks,'passed':sum(checks.values()),'total':len(checks),'evidence':evidence,'error':error})
    print('\n===== SEMANTIC LAYER QA SUMMARY ====='); print(f'Checks passed: {sum(checks.values())}/{len(checks)}'); print('Report:',report); print('SEMANTIC LAYER QA:', 'PASS' if success else 'FAIL')
    return 0 if success else 1

if __name__=='__main__': sys.exit(main())
