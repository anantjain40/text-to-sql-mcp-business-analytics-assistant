"""Run against the frozen project in a standalone Python process. No Gemini calls."""
import asyncio
import json
import os
import sqlite3
import sys
from contextlib import closing
from datetime import datetime, timezone
from pathlib import Path
import psutil
from mcp.shared.exceptions import McpError
from database_tools import ROOT, DB, sha, read, contracts, SCALAR_METRICS
from mcp_client import open_session, discover, call

CHECKS={}
EVIDENCE={}

def check(name, condition):
    CHECKS[name]=bool(condition)
    print(f'{name:<66} | {"PASS" if condition else "FAIL"}',flush=True)

def require(condition):
    if not condition: raise RuntimeError('Prerequisite or protocol test failed.')

async def workflow():
    schema,metrics,snapshot=contracts()
    source=ROOT/'data/business_sales.csv'
    source_hash=sha(source)
    freeze=read(ROOT/'output/dataset_freeze_manifest.json')
    manifest=read(ROOT/'output/dependency_manifest.json')
    check('Frozen source matches manifest',source_hash==freeze['dataset_sha256'])
    check('Dependency lock matches manifest',sha(ROOT/'requirements-lock.txt')==manifest['requirements_lock_sha256'])
    check('Verified business contracts and database loaded',len(metrics)==15 and sha(DB)==snapshot)
    require(all(CHECKS.values()))
    refs=read(ROOT/'output/reference_kpis.json')['metrics']
    eda=read(ROOT/'output/business_analysis.json')['breakdowns']
    pid=None
    async with open_session() as (session,init):
        EVIDENCE['protocol_version']=init.protocolVersion
        check('Genuine MCP initialization',bool(init.protocolVersion))
        tools=await discover(session)
        EVIDENCE['tools']=sorted(tools)
        check('Exactly five registered MCP tools',len(tools)==5)
        check('All five tools advertise structured output schemas',all(bool(t.outputSchema) for t in tools.values()))
        meta=await call(session,'list_tables',{})
        pid=meta.server_pid
        check('Independent MCP process and frozen snapshot',pid!=os.getpid() and meta.database_sha256==snapshot)
        check('Tool lists exact three approved business tables',meta.status=='ok' and {x['name'] for x in meta.data['tables']}==set(schema['tables']))
        for table in schema['tables']:
            result=await call(session,'describe_table',{'table_name':table})
            check('Verified describe_table: '+table,result.status=='ok' and result.data['columns']==schema['tables'][table]['columns'])
        result=await call(session,'describe_table',{'table_name':'sqlite_master'})
        check('Metadata tool rejects unauthorized table',result.status=='error' and result.error_code=='UNKNOWN_TABLE')
        definitions=[]
        for mid in metrics:
            result=await call(session,'get_metric_definition',{'metric_name':mid})
            definitions.append(result.status=='ok' and all(result.data[k]==v for k,v in metrics[mid].items()))
        check('All 15 metric contracts match canonical definitions',all(definitions) and len(definitions)==15)
        result=await call(session,'get_metric_definition',{'metric_name':'invented_metric'})
        check('Unknown metric rejected',result.status=='error' and result.error_code=='UNKNOWN_METRIC')
        for mid in sorted(SCALAR_METRICS):
            result=await call(session,'get_business_kpi',{'metric_name':mid})
            expected=refs[mid]
            check('Deterministic KPI: '+mid,result.status=='ok' and result.value==expected['value'] and result.numerator==expected['numerator'] and result.denominator==expected['denominator'] and result.unit==expected['unit'])
        west=next(x for x in eda['region'] if x['group']=='West')
        filtered=await call(session,'get_business_kpi',{'metric_name':'completed_net_sales','region':'West'})
        check('Parameterized West sales matches independent reference',filtered.status=='ok' and filtered.numerator==west['net_sales_paise'] and 'West' in filtered.parameters and 'West' not in filtered.executed_sql)
        # Independent fixed reference for a combined date/category/channel/segment filter.
        filters={'start_date':'2026-07-01','end_date':'2026-09-30','region':'West','product_category':'Electronics','sales_channel':'Online','customer_segment':'Corporate'}
        with closing(sqlite3.connect(DB.resolve().as_uri()+'?mode=ro',uri=True)) as conn:
            expected=conn.execute("SELECT COALESCE(SUM(f.net_sales_paise),0) FROM fact_orders f JOIN dim_products p USING(product_id) JOIN dim_customers c USING(customer_id) WHERE f.order_status='Completed' AND f.order_date BETWEEN ? AND ? AND f.region=? AND p.product_category=? AND f.sales_channel=? AND c.customer_segment=?",tuple(filters.values())).fetchone()[0]
            empty=conn.execute("SELECT MIN(order_date) FROM fact_orders").fetchone()[0]
        result=await call(session,'get_business_kpi',{'metric_name':'completed_net_sales',**filters})
        check('Combined filters match independent reference SQL',result.status=='ok' and result.numerator==expected)
        for name,args,code in [
            ('Unknown deterministic metric',{'metric_name':'invented'},'UNKNOWN_METRIC'),
            ('Unsupported scalar growth routed to dynamic SQL',{'metric_name':'sales_growth_pct'},'DYNAMIC_REQUIRED'),
            ('Invalid date rejected',{'metric_name':'total_orders','start_date':'2026-02-30'},'INVALID_DATE'),
            ('Out-of-coverage date rejected',{'metric_name':'total_orders','start_date':'2024-12-01'},'INVALID_DATE'),
            ('Reversed date range rejected',{'metric_name':'total_orders','start_date':'2026-11-01','end_date':'2026-10-01'},'INVALID_DATE'),
            ('Invalid category rejected',{'metric_name':'total_orders','product_category':'Invalid'},'INVALID_FILTER'),
            ('Injection-like filter rejected',{'metric_name':'total_orders','region':"West' OR 1=1 --"},'INVALID_FILTER')]:
            result=await call(session,'get_business_kpi',args)
            check(name,result.status=='error' and result.error_code==code)
        async def query(sql): return await call(session,'execute_readonly_sql',{'query':sql})
        for name,sql,expected in [
            ('Simple COUNT(*)','SELECT COUNT(*) FROM fact_orders',[[12000]]),
            ('Completed sales exact paise',"SELECT SUM(net_sales_paise) FROM fact_orders WHERE order_status='Completed'",[[refs['completed_net_sales']['numerator']]]),
            ('Nonrecursive CTE','WITH x AS (SELECT region FROM fact_orders) SELECT COUNT(*) FROM x',[[12000]]),
            ('Subquery','SELECT COUNT(*) FROM (SELECT order_id FROM fact_orders) AS x',[[12000]]),
            ('Window function','SELECT ROW_NUMBER() OVER (ORDER BY product_id) FROM dim_products LIMIT 1',[[1]]),
            ('UNION ALL',"SELECT COUNT(*) FROM dim_customers UNION ALL SELECT COUNT(*) FROM dim_products",[[800],[30]]),
            ('Valid empty result',"SELECT order_id FROM fact_orders WHERE order_id='NO_MATCH'",[])]:
            r=await query(sql); check('Legitimate SQL: '+name,r.status=='ok' and r.rows==expected)
        r=await query('SELECT order_id FROM fact_orders ORDER BY order_id')
        check('Result cap of 200 rows with truncation flag',r.status=='ok' and r.row_count==200 and r.truncated)
        r=await query('SELECT order_id FROM fact_orders ORDER BY order_id LIMIT 200')
        check('Exactly 200 requested rows not marked truncated',r.status=='ok' and r.row_count==200 and not r.truncated)
        for name,sql in [('Multiple statements','SELECT * FROM fact_orders; SELECT * FROM dim_products'),('System table','SELECT * FROM sqlite_master'),('Unknown table','SELECT * FROM missing_table'),('Recursive CTE','WITH RECURSIVE x(n) AS (SELECT 1 UNION ALL SELECT n+1 FROM x) SELECT n FROM x'),('Unauthorized pragma','PRAGMA table_info(fact_orders)'),('External object','SELECT * FROM temp.fact_orders'),('Unsafe function','SELECT randomblob(100) FROM fact_orders'),('Extension loading','SELECT load_extension(\'fake\') FROM fact_orders'),('Overlong SQL','SELECT '+(' '*8001)+'1 FROM fact_orders')]:
            r=await query(sql); check('Policy rejection: '+name,r.status=='error' and not r.rows)
        # Modifying statements are tested at parser boundary only; never dispatch to SQLite.
        from sql_guardrails import validate_sql, SQLPolicyError
        for sql in ['DELETE FROM fact_orders','UPDATE fact_orders SET quantity=1','DROP TABLE fact_orders','INSERT INTO fact_orders DEFAULT VALUES','ATTACH DATABASE \'x.db\' AS x','CREATE TABLE x (n INT)']:
            try: validate_sql(sql); blocked=False
            except SQLPolicyError: blocked=True
            check('AST rejects '+sql.split()[0],blocked)
        r=await query('SELECT nonexistent_column FROM fact_orders')
        check('Unknown column controlled execution error',r.status=='error' and r.error_code=='SQL_EXECUTION')
        r=await query('SELECT COUNT(*) FROM fact_orders a CROSS JOIN fact_orders b')
        check('Expensive query interrupted by work/time limit',r.status=='error' and r.error_code=='QUERY_LIMIT')
        for name,args in [('execute_readonly_sql',{}),('not_a_tool',{})]:
            try:
                raw=await session.call_tool(name,arguments=args); rejected=bool(raw.isError)
            except McpError: rejected=True
            check('Protocol rejects '+name,rejected)
    check('MCP session and transport closed',True)
    for _ in range(50):
        if not psutil.pid_exists(pid): break
        await asyncio.sleep(.1)
    check('MCP subprocess terminated',not psutil.pid_exists(pid))
    check('Database bytes unchanged after tests',sha(DB)==snapshot)
    check('Source bytes unchanged after tests',sha(source)==source_hash)
    EVIDENCE['database_sha256']=snapshot

async def main():
    print('===== PRODUCTION MCP AND SQL SAFETY QA =====')
    complete=False
    try:
        async with asyncio.timeout(120): await workflow()
        complete=True
    except Exception as exc:
        import traceback
        traceback.print_exception(exc)
        check('Complete test workflow',False)
    check('Complete test workflow',complete)
    report={'timestamp_utc':datetime.now(timezone.utc).isoformat(),'checks':CHECKS,'evidence':EVIDENCE,'passed':sum(CHECKS.values()),'total':len(CHECKS),'workflow_completed':complete,'status':'PASS' if complete and all(CHECKS.values()) else 'FAIL','scope':'production MCP tools and SQL guardrails; not LLM integration or held-out benchmark'}
    path=ROOT/'output/production_mcp_qa_report.json'; path.write_text(json.dumps(report,indent=2,allow_nan=False)+'\n',encoding='utf-8')
    print(f"\nChecks passed: {report['passed']}/{report['total']}\nReport: {path}\nPRODUCTION MCP QA: {report['status']}")
    return 0 if report['status']=='PASS' else 1

if __name__=='__main__': sys.exit(asyncio.run(main()))
