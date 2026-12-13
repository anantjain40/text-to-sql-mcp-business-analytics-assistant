"""Canonical schema access and deterministic KPI tools."""
import hashlib
import json
import os
from datetime import date
from decimal import Decimal, ROUND_HALF_UP
from functools import lru_cache
from pathlib import Path
from typing import Any, Literal
from pydantic import BaseModel
from sql_guardrails import TABLES, SQLResult, _execute, execute_readonly

ROOT = Path(__file__).resolve().parents[1]
DB = ROOT / 'database/business_analytics.db'
SCALAR_METRICS = {'total_orders','completed_orders','completed_net_sales','gross_profit','gross_margin_pct','average_order_value','total_units_sold','cancellation_rate_pct','return_rate_pct','active_customers','repeat_customer_rate_pct','weighted_discount_rate_pct'}
JOIN = ' FROM fact_orders f JOIN dim_customers c ON c.customer_id=f.customer_id JOIN dim_products p ON p.product_id=f.product_id'
FILTERS = {'region':('f.region','fact_orders','region'), 'product_category':('p.product_category','dim_products','product_category'), 'sales_channel':('f.sales_channel','fact_orders','sales_channel'), 'customer_segment':('c.customer_segment','dim_customers','customer_segment')}

class MetadataResult(BaseModel):
    status: Literal['ok','error']
    data: dict[str, Any] | None = None
    error_code: str | None = None
    message: str | None = None
    database_sha256: str
    server_pid: int

class KPIResult(BaseModel):
    status: Literal['ok','error']
    metric_id: str
    value: str | int | None = None
    unit: str | None = None
    numerator: int | None = None
    denominator: int | None = None
    filters: dict[str, str] | None = None
    executed_sql: str | None = None
    parameters: list[str] | None = None
    error_code: str | None = None
    message: str | None = None
    database_sha256: str


def sha(path): return hashlib.sha256(path.read_bytes()).hexdigest()
def read(path): return json.loads(path.read_text(encoding='utf-8'))

@lru_cache(maxsize=1)
def contracts():
    report = read(ROOT/'output/semantic_layer_qa_report.json')
    db_report = read(ROOT/'output/database_qa_report.json')
    if report['status'] != 'PASS' or report['passed'] != report['total'] or db_report['status'] != 'PASS':
        raise RuntimeError('Canonical Phase 2 QA evidence is not passing.')
    snapshot = db_report['evidence']['database_sha256']
    if sha(DB) != snapshot or report['evidence']['database_sha256'] != snapshot:
        raise RuntimeError('Database fingerprint mismatch.')
    for filename in ('config/schema_dictionary.json','config/business_metrics.json'):
        if sha(ROOT/filename) != report['evidence']['artifact_sha256'][filename]:
            raise RuntimeError('Configuration fingerprint mismatch.')
    schema = read(ROOT/'config/schema_dictionary.json'); semantic = read(ROOT/'config/business_metrics.json')
    if schema['database_sha256'] != snapshot or semantic['database_sha256'] != snapshot:
        raise RuntimeError('Configuration database mismatch.')
    if {k:{x['name'] for x in v['columns']} for k,v in schema['tables'].items()} != TABLES:
        raise RuntimeError('Approved SQL policy differs from verified schema.')
    metrics = {m['metric_id']:m for m in semantic['metrics']}
    if len(metrics)!=15 or not SCALAR_METRICS <= metrics.keys():
        raise RuntimeError('Approved metric contract mismatch.')
    return schema, metrics, snapshot


def metadata(data=None, code=None, message=None):
    return MetadataResult(status='error' if code else 'ok',data=data,error_code=code,message=message,database_sha256=contracts()[2],server_pid=os.getpid())


def list_tables():
    schema, _, _ = contracts()
    return metadata({'tables':[{ 'name':n, 'grain':v['grain'], 'row_count':v['row_count']} for n,v in schema['tables'].items()], 'relationships':schema['relationships'], 'data_coverage':schema['data_coverage'], 'business_policy':schema['business_policy']})


def describe_table(table_name):
    schema, _, _ = contracts()
    if table_name not in schema['tables']:
        return metadata(code='UNKNOWN_TABLE', message='Choose an approved business table.')
    return metadata({'table_name':table_name, **schema['tables'][table_name], 'data_coverage':schema['data_coverage']})


def get_metric_definition(metric_name):
    _, metrics, _ = contracts()
    if metric_name not in metrics:
        return metadata(code='UNKNOWN_METRIC',message='Choose an approved metric identifier.')
    return metadata({**metrics[metric_name], 'deterministic_supported':metric_name in SCALAR_METRICS})


def query_database(query):
    _, _, snapshot=contracts()
    if sha(DB)!=snapshot:
        return SQLResult(status='error',error_code='DATABASE_INTEGRITY',message='Database changed after verification.',database_sha256=snapshot)
    return execute_readonly(DB,snapshot,query)


def get_business_kpi(metric_name, start_date=None, end_date=None, region=None, product_category=None, sales_channel=None, customer_segment=None):
    schema, metrics, snapshot = contracts()
    def error(code,message):
        return KPIResult(status='error',metric_id=metric_name,error_code=code,message=message,database_sha256=snapshot)
    if metric_name not in metrics: return error('UNKNOWN_METRIC','Choose an approved metric identifier.')
    if metric_name not in SCALAR_METRICS: return error('DYNAMIC_REQUIRED','Use schema-grounded SQL for comparative growth or contribution metrics.')
    if sha(DB)!=snapshot: return error('DATABASE_INTEGRITY','Database changed after verification.')
    coverage=schema['data_coverage']
    start=start_date if start_date is not None else coverage['coverage_start']
    end=end_date if end_date is not None else coverage['coverage_end']
    try:
        if date.fromisoformat(start).isoformat()!=start or date.fromisoformat(end).isoformat()!=end: raise ValueError()
    except (TypeError,ValueError): return error('INVALID_DATE','Use ISO YYYY-MM-DD dates.')
    if not coverage['coverage_start']<=start<=end<=coverage['coverage_end']:
        return error('INVALID_DATE','Date range must be ordered and within available coverage.')
    filters={'start_date':start,'end_date':end}; params=[start,end]
    predicates=['f.order_date BETWEEN ? AND ?']
    for name,value in {'region':region,'product_category':product_category,'sales_channel':sales_channel,'customer_segment':customer_segment}.items():
        if value is None: continue
        expression, table, col = FILTERS[name]
        allowed = next(c['allowed_values'] for c in schema['tables'][table]['columns'] if c['name']==col)
        if value not in allowed: return error('INVALID_FILTER',f'Invalid {name}; use approved categorical values.')
        predicates.append(expression+' = ?'); params.append(value); filters[name]=value
    where=' WHERE '+' AND '.join(predicates)
    complete="f.order_status='Completed'"
    cc=f'COALESCE(SUM(CASE WHEN {complete} THEN 1 ELSE 0 END),0)'
    returned="COALESCE(SUM(CASE WHEN f.order_status='Returned' THEN 1 ELSE 0 END),0)"
    cancelled="COALESCE(SUM(CASE WHEN f.order_status='Cancelled' THEN 1 ELSE 0 END),0)"
    def total(col): return f'COALESCE(SUM(CASE WHEN {complete} THEN f.{col} ELSE 0 END),0)'
    net=total('net_sales_paise'); profit=total('gross_profit_paise')
    exprs={'total_orders':('COUNT(*)','NULL'),'completed_orders':(cc,'NULL'),'completed_net_sales':(net,'NULL'),'gross_profit':(profit,'NULL'), 'gross_margin_pct':(profit,net),'average_order_value':(net,cc),'total_units_sold':(total('quantity'),'NULL'),'cancellation_rate_pct':(cancelled,'COUNT(*)'),'return_rate_pct':(returned,f'({cc}+{returned})'),'active_customers':(f'COUNT(DISTINCT CASE WHEN {complete} THEN f.customer_id END)','NULL'),'weighted_discount_rate_pct':(total('discount_amount_paise'),total('gross_sales_paise'))}
    if metric_name=='repeat_customer_rate_pct':
        sql='SELECT COALESCE(SUM(CASE WHEN n>=2 THEN 1 ELSE 0 END),0), COUNT(*) FROM (SELECT f.customer_id,COUNT(*) AS n'+JOIN+where+' AND '+complete+' GROUP BY f.customer_id)'
    else:
        n,d=exprs[metric_name]; sql='SELECT '+n+', '+d+JOIN+where
    result=_execute(DB,snapshot,sql,tuple(params)) # fixed templates, never LLM SQL
    if result.status!='ok': return error(result.error_code,result.message)
    n,d=result.rows[0]; unit=metrics[metric_name]['unit']; value=None
    if metric_name.endswith('_pct'):
        if d: value=str((Decimal(n)*100/Decimal(d)).quantize(Decimal('.01'),rounding=ROUND_HALF_UP))
    elif metric_name=='average_order_value':
        if d: value=str((Decimal(n)/(100*Decimal(d))).quantize(Decimal('.01'),rounding=ROUND_HALF_UP))
    elif unit=='INR': value=str((Decimal(n)/100).quantize(Decimal('.01'),rounding=ROUND_HALF_UP))
    else: value=n
    return KPIResult(status='ok',metric_id=metric_name,value=value,unit=unit,numerator=n,denominator=d,filters=filters,executed_sql=sql,parameters=params,database_sha256=snapshot)
