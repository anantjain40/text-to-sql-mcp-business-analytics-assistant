"""Project 16: construct and verify the relational SQLite database from the frozen CSV."""
import hashlib
import json
import sqlite3
import sys
import tempfile
from contextlib import closing
from datetime import datetime, timezone
from decimal import Decimal
from pathlib import Path

import pandas as pd

ROOT = Path(__file__).resolve().parents[1]
OUT = ROOT / 'output'
SOURCE = ROOT / 'data/business_sales.csv'
DB = ROOT / 'database/business_analytics.db'
MONEY = ['unit_price', 'unit_cost', 'gross_sales', 'discount_amount', 'net_sales', 'total_cost', 'gross_profit']
FACT = ['order_id','order_date','customer_id','product_id','region','sales_channel','quantity','unit_price_paise','unit_cost_paise','discount_pct','order_status','gross_sales_paise','discount_amount_paise','net_sales_paise','total_cost_paise','gross_profit_paise']
CUSTOMERS = ['customer_id','customer_segment']
PRODUCTS = ['product_id','product_name','product_category']
TABLES = {'dim_customers':CUSTOMERS,'dim_products':PRODUCTS,'fact_orders':FACT}
INDEXES = {'idx_orders_date','idx_orders_customer','idx_orders_product','idx_orders_status_date'}
DDL = '''
CREATE TABLE dim_customers (
 customer_id TEXT PRIMARY KEY NOT NULL,
 customer_segment TEXT NOT NULL CHECK(customer_segment IN ('Retail','Wholesale','Corporate','Small Business'))
) STRICT;
CREATE TABLE dim_products (
 product_id TEXT PRIMARY KEY NOT NULL,
 product_name TEXT NOT NULL UNIQUE,
 product_category TEXT NOT NULL CHECK(product_category IN ('Electronics','Office Supplies','Home and Kitchen','Personal Care','Industrial Supplies'))
) STRICT;
CREATE TABLE fact_orders (
 order_id TEXT PRIMARY KEY NOT NULL,
 order_date TEXT NOT NULL CHECK(length(order_date)=10 AND order_date BETWEEN '2025-01-01' AND '2026-11-30'),
 customer_id TEXT NOT NULL REFERENCES dim_customers(customer_id),
 product_id TEXT NOT NULL REFERENCES dim_products(product_id),
 region TEXT NOT NULL CHECK(region IN ('North','South','East','West','Central')),
 sales_channel TEXT NOT NULL CHECK(sales_channel IN ('Online','Distributor','Direct Sales','Retail Store')),
 quantity INTEGER NOT NULL CHECK(quantity BETWEEN 1 AND 20),
 unit_price_paise INTEGER NOT NULL CHECK(unit_price_paise>=0),
 unit_cost_paise INTEGER NOT NULL CHECK(unit_cost_paise>=0),
 discount_pct INTEGER NOT NULL CHECK(discount_pct IN (0,5,10,15,20,25,30,35)),
 order_status TEXT NOT NULL CHECK(order_status IN ('Completed','Cancelled','Returned')),
 gross_sales_paise INTEGER NOT NULL CHECK(gross_sales_paise=quantity*unit_price_paise),
 discount_amount_paise INTEGER NOT NULL CHECK(discount_amount_paise=(gross_sales_paise*discount_pct+50)/100),
 net_sales_paise INTEGER NOT NULL CHECK(net_sales_paise=gross_sales_paise-discount_amount_paise),
 total_cost_paise INTEGER NOT NULL CHECK(total_cost_paise=quantity*unit_cost_paise),
 gross_profit_paise INTEGER NOT NULL CHECK(gross_profit_paise=net_sales_paise-total_cost_paise)
) STRICT;
CREATE INDEX idx_orders_date ON fact_orders(order_date);
CREATE INDEX idx_orders_customer ON fact_orders(customer_id);
CREATE INDEX idx_orders_product ON fact_orders(product_id);
CREATE INDEX idx_orders_status_date ON fact_orders(order_status,order_date);
'''

def sha(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()

def read_json(path):
    return json.loads(path.read_text(encoding='utf-8'))

def save(path, obj):
    path.write_text(json.dumps(obj, indent=2), encoding='utf-8')

def records(frame, columns):
    return list(frame[columns].itertuples(index=False, name=None))

def main():
    OUT.mkdir(exist_ok=True)
    DB.parent.mkdir(exist_ok=True)
    checks, evidence = {}, {}
    report = OUT / 'database_qa_report.json'
    def check(name, ok):
        checks[name] = bool(ok)
        print(f'{name:<65} | {"PASS" if ok else "FAIL"}')
        if not ok:
            raise ValueError(name)
    def reject(conn, sql, params=(), exc_type=sqlite3.IntegrityError):
        conn.execute('SAVEPOINT qa_rejection')
        try:
            try:
                conn.execute(sql, params)
            except exc_type:
                return True
            return False
        finally:
            conn.execute('ROLLBACK TO qa_rejection')
            conn.execute('RELEASE qa_rejection')
    success = False
    error = None
    try:
        dep = read_json(OUT/'dependency_manifest.json')
        freeze = read_json(OUT/'dataset_freeze_manifest.json')
        audit = read_json(OUT/'data_quality_report.json')
        check('Dependency lock matches frozen manifest', dep['status']=='PASS' and dep['total_dependency_count']==137 and dep['requirements_lock_sha256']==sha(ROOT/'requirements-lock.txt'))
        check('Analytical dataset freeze verified', freeze['status']=='PASS' and freeze['analytical_dataset_frozen'] is True)
        check('Source audit passed and report fingerprint matches', audit['status']=='PASS' and audit['passed']==audit['total'] and all(v['passed'] for v in audit['checks'].values()) and freeze['audit_report_sha256']==sha(OUT/'data_quality_report.json'))
        source_hash = sha(SOURCE)
        check('Frozen source fingerprint matches', source_hash==freeze['dataset_sha256'])
        df = pd.read_csv(SOURCE, dtype=str, keep_default_na=False)
        check('Frozen source dimensions', df.shape==(freeze['rows'],freeze['columns'])==(12000,19))
        check('Customer attributes consistent before deduplication', df.groupby('customer_id').customer_segment.nunique().eq(1).all())
        check('Product attributes consistent before deduplication', df.groupby('product_id')[['product_name','product_category']].nunique().eq(1).all().all())
        for col in MONEY:
            # Exact conversion; source audit already checked two decimal places.
            df[col+'_paise'] = df[col+'_inr'].map(lambda s: int(Decimal(s)*100)).astype('int64')
        df['quantity'] = df.quantity.astype('int64')
        df['discount_pct'] = df.discount_pct.astype('int64')
        cust = df[CUSTOMERS].drop_duplicates().sort_values('customer_id')
        prod = df[PRODUCTS].drop_duplicates().sort_values('product_id')
        fact = df[FACT].sort_values('order_id')
        check('Customer dimension unique keys', len(cust)==800 and cust.customer_id.is_unique)
        check('Product dimension unique keys', len(prod)==30 and prod.product_id.is_unique)
        check('Fact grain and unique order identifiers', len(fact)==12000 and fact.order_id.is_unique)
        check('Source customer references complete', set(fact.customer_id)==set(cust.customer_id))
        check('Source product references complete', set(fact.product_id)==set(prod.product_id))
        # Build and test in a temporary database on the same filesystem.
        with tempfile.TemporaryDirectory(dir=DB.parent) as temp:
            candidate = Path(temp)/'candidate.db'
            with closing(sqlite3.connect(candidate)) as conn:
                conn.execute('PRAGMA foreign_keys=ON')
                check('Foreign key enforcement enabled for builder', conn.execute('PRAGMA foreign_keys').fetchone()==(1,))
                conn.executescript(DDL)
                for name, frame in [('dim_customers',cust),('dim_products',prod),('fact_orders',fact)]:
                    cols = TABLES[name]
                    conn.executemany(f'INSERT INTO {name} ({",".join(cols)}) VALUES ({",".join("?" for _ in cols)})', records(frame,cols))
                conn.commit()
                check('SQLite integrity check', conn.execute('PRAGMA integrity_check').fetchall()==[('ok',)])
                check('SQLite foreign key check', conn.execute('PRAGMA foreign_key_check').fetchall()==[])
                check('Exact three business tables', {r[0] for r in conn.execute("SELECT name FROM sqlite_master WHERE type='table'")}==set(TABLES))
                check('Exact table column definitions', all([r[1] for r in conn.execute(f'PRAGMA table_info({t})')]==cols for t,cols in TABLES.items()))
                check('Primary keys present on all tables', all([r[1] for r in conn.execute(f'PRAGMA table_info({t})') if r[5]]==[cols[0]] for t,cols in TABLES.items()))
                check('Both foreign key relationships declared', {(r[2],r[3],r[4]) for r in conn.execute('PRAGMA foreign_key_list(fact_orders)')}=={('dim_customers','customer_id','customer_id'),('dim_products','product_id','product_id')})
                check('All three tables are STRICT', {r[1] for r in conn.execute('PRAGMA table_list') if r[5]==1}==set(TABLES))
                check('Required indexes exist', INDEXES.issubset({r[1] for r in conn.execute('PRAGMA index_list(fact_orders)')}))
                counts = {t:conn.execute(f'SELECT COUNT(*) FROM {t}').fetchone()[0] for t in TABLES}
                check('All table counts reconcile', counts=={'dim_customers':800,'dim_products':30,'fact_orders':12000})
                check('Customer dimension matches source row for row', conn.execute('SELECT * FROM dim_customers ORDER BY customer_id').fetchall()==records(cust,CUSTOMERS))
                check('Product dimension matches source row for row', conn.execute('SELECT * FROM dim_products ORDER BY product_id').fetchall()==records(prod,PRODUCTS))
                check('Fact table matches source row for row', conn.execute('SELECT * FROM fact_orders ORDER BY order_id').fetchall()==records(fact,FACT))
                joined = conn.execute('SELECT f.*, c.customer_segment, p.product_name, p.product_category FROM fact_orders f JOIN dim_customers c ON c.customer_id=f.customer_id JOIN dim_products p ON p.product_id=f.product_id ORDER BY f.order_id').fetchall()
                check('Join preserves 12000 orders', len(joined)==12000 and len({r[0] for r in joined})==12000)
                check('All joined attributes match frozen CSV', joined==records(df.sort_values('order_id'),FACT+['customer_segment','product_name','product_category']))
                check('Duplicate order rejected', reject(conn,'INSERT INTO fact_orders SELECT * FROM fact_orders LIMIT 1'))
                check('Orphan customer rejected', reject(conn,"UPDATE fact_orders SET customer_id='INVALID' WHERE order_id=(SELECT MIN(order_id) FROM fact_orders)"))
                check('Orphan product rejected', reject(conn,"UPDATE fact_orders SET product_id='INVALID' WHERE order_id=(SELECT MIN(order_id) FROM fact_orders)"))
                check('Invalid quantity rejected', reject(conn,'UPDATE fact_orders SET quantity=0 WHERE order_id=(SELECT MIN(order_id) FROM fact_orders)'))
                check('Incorrect financial identity rejected', reject(conn,'UPDATE fact_orders SET gross_profit_paise=gross_profit_paise+1 WHERE order_id=(SELECT MIN(order_id) FROM fact_orders)'))
                check('Invalid status rejected', reject(conn,"UPDATE fact_orders SET order_status='Invalid' WHERE order_id=(SELECT MIN(order_id) FROM fact_orders)"))
                check('Constraint tests leave records unchanged', conn.execute('SELECT * FROM fact_orders ORDER BY order_id').fetchall()==records(fact,FACT))
                status = dict(conn.execute('SELECT order_status,COUNT(*) FROM fact_orders GROUP BY order_status'))
                pd_status = {str(k):int(v) for k,v in df.order_status.value_counts().items()}
                check('Order status distribution reconciles', status==pd_status==audit['evidence']['status_counts'])
                completed = df[df.order_status=='Completed']
                fields = ['gross_sales','discount_amount','net_sales','total_cost','gross_profit']
                sql_totals = dict(zip([c+'_inr' for c in fields],conn.execute('SELECT '+','.join(f'SUM({c}_paise)' for c in fields)+" FROM fact_orders WHERE order_status='Completed'").fetchone()))
                pd_totals = {c+'_inr':int(completed[c+'_paise'].sum()) for c in fields}
                check('All five completed financial totals reconcile exactly', sql_totals==pd_totals==audit['evidence']['completed_totals_paise'])
                loss = conn.execute("SELECT COUNT(*) FROM fact_orders WHERE order_status='Completed' AND gross_profit_paise<0").fetchone()[0]
                check('Loss-making completed orders preserved', loss==int(completed.gross_profit_paise.lt(0).sum())==audit['evidence']['loss_making_completed_orders'])
                plan = [list(r) for r in conn.execute("EXPLAIN QUERY PLAN SELECT SUM(net_sales_paise) FROM fact_orders WHERE order_status='Completed' AND order_date BETWEEN '2026-01-01' AND '2026-01-31'")]
                check('Status/date query uses intended index', any('idx_orders_status_date' in r[3] for r in plan))
                schema = [list(r) for r in conn.execute("SELECT type,name,tbl_name,sql FROM sqlite_master WHERE sql IS NOT NULL ORDER BY type,name")]
            before = sha(candidate)
            with closing(sqlite3.connect(candidate.resolve().as_uri()+'?mode=ro',uri=True)) as ro:
                ro.execute('PRAGMA query_only=ON')
                check('Read-only connection can query', ro.execute('SELECT COUNT(*) FROM fact_orders').fetchone()==(12000,))
                try:
                    ro.execute('DELETE FROM fact_orders')
                    denied = False
                except sqlite3.OperationalError as exc:
                    denied = 'readonly' in str(exc).lower() or 'read-only' in str(exc).lower()
                check('Read-only connection rejects writes', denied)
            check('Read-only test leaves database bytes unchanged', sha(candidate)==before)
            check('Original source remains unchanged', sha(SOURCE)==source_hash)
            # Never replace an existing database silently. Rebuild must match the same bytes.
            if DB.exists():
                check('Existing database matches verified candidate', sha(DB)==before)
            else:
                candidate.replace(DB)
            check('Published database hash matches verified candidate', sha(DB)==before)
            evidence = {'database_path':'database/business_analytics.db','database_sha256':before,'source_sha256':source_hash,'dataset_freeze_manifest_sha256':sha(OUT/'dataset_freeze_manifest.json'),'table_counts':counts,'status_counts':status,'completed_totals_paise':sql_totals,'loss_making_completed_orders':loss,'join_rows':len(joined),'indexes':sorted(INDEXES),'query_plan':plan,'schema':schema,'currency_storage':'integer paise','sqlite_version':sqlite3.sqlite_version}
        success = True
    except Exception as exc:
        error = f'{type(exc).__name__}: {exc}'
        print('DATABASE QA ERROR:', error)
    save(report,{'timestamp_utc':datetime.now(timezone.utc).isoformat(),'status':'PASS' if success else 'FAIL','checks':checks,'passed':sum(checks.values()),'total':len(checks),'evidence':evidence,'error':error})
    if success:
        print('\n===== DATABASE EVIDENCE =====')
        print(json.dumps({k:v for k,v in evidence.items() if k!='schema'},indent=2))
    print('\n===== DATABASE QA SUMMARY =====')
    print(f'Checks passed: {sum(checks.values())}/{len(checks)}')
    print('Report:',report)
    print('DATABASE QA:', 'PASS' if success else 'FAIL')
    return 0 if success else 1

if __name__=='__main__':
    sys.exit(main())
