"""Project 16 step 4.10: transparent scenario modelling, no LLM calls or writes to source data."""
from decimal import Decimal, ROUND_HALF_UP
from pathlib import Path
import csv
import json
import sqlite3
from contextlib import closing
import statistics
import hashlib

ROOT = Path(__file__).resolve().parents[1]
D = Decimal

def sha(path): return hashlib.sha256(path.read_bytes()).hexdigest()
def read(path): return json.loads(path.read_text(encoding='utf-8-sig'))
def rounded(x): return str(D(x).quantize(D('0.01'), rounding=ROUND_HALF_UP))
def money(paise): return rounded(D(paise)/100)
def pct(n,d): return rounded(D(n)*100/D(d)) if d else None
def require(ok, message):
    if not ok: raise RuntimeError(message)

def workload(volume, rate, manual, verify, exception, cost):
    require(volume>0 and 0<=rate<=100 and manual>0 and min(verify,exception,cost)>=0,'Invalid scenario inputs')
    n=D(volume); a=n*D(rate)/100; f=n-a
    baseline=n*D(manual)/60
    assisted=(a*D(verify)+f*(D(manual)+D(exception)))/60
    saved=baseline-assisted
    return {'monthly_questions':volume,'assistance_rate_pct':rate,'manual_minutes':manual,'verification_minutes':verify,'failed_attempt_overhead_minutes':exception,'hourly_cost_inr':cost,'expected_assisted_questions':rounded(a),'expected_manual_fallback_questions':rounded(f),'baseline_hours':rounded(baseline),'assisted_hours':rounded(assisted),'hours_saved_monthly':rounded(saved),'workload_reduction_pct':pct(saved,baseline),'monthly_staff_time_value_inr':rounded(saved*cost),'annual_staff_time_value_inr':rounded(saved*cost*12)}

def price_totals(source,cap):
    # Reprice only historically completed orders originally discounted 30% or 35%.
    result=[0]*6
    with source.open(encoding='utf-8',newline='') as f:
        for r in csv.DictReader(f):
            if r['order_status']!='Completed' or int(r['discount_pct'])<30: continue
            gross,net,cost=(int(D(r[k])*100) for k in ('gross_sales_inr','net_sales_inr','total_cost_inr'))
            new_net=gross-(gross*cap+50)//100
            for i,v in enumerate((1,net,cost,new_net,net<cost,new_net<cost)): result[i]+=v
    return tuple(result)

def sql_totals(db,cap):
    with closing(sqlite3.connect(db.resolve().as_uri()+'?mode=ro',uri=True)) as c:
        c.execute('PRAGMA query_only=ON')
        return c.execute("""WITH cohort AS (SELECT net_sales_paise AS old_net,total_cost_paise AS cost,gross_sales_paise-(gross_sales_paise*?+50)/100 AS new_net FROM fact_orders WHERE order_status='Completed' AND discount_pct>=30) SELECT COUNT(*),SUM(old_net),SUM(cost),SUM(new_net),SUM(old_net<cost),SUM(new_net<cost) FROM cohort""",(cap,)).fetchone()

def calculate(investigation,heldout,source,db):
    checks={}; b=investigation['breakdowns']; base=b['overall'][0]; bands=[r for r in b['discount'] if int(r['group'])>=30]
    records=heldout['records']; times=[r['elapsed_seconds'] for r in records]
    checks['Investigation QA complete']=investigation['status']=='PASS' and investigation['passed']==investigation['total']==19 and len(investigation['checks'])==19 and all(investigation['checks'].values())
    checks['Held-out evidence complete']=len(records)==24 and [r['question_id'] for r in records]==[f'H{i:02}' for i in range(1,25)] and all(r['assessment']['result_values_match'] and r['assessment']['structured_answer_fidelity'] and r['assessment']['lifecycle_verified'] for r in records)
    checks['Evidence configuration consistent']=investigation['freeze_sha256']==heldout['freeze_sha256'] and investigation['source_sha256']==heldout['configuration']['artifacts']['data/business_sales.csv'] and investigation['database_sha256']==heldout['configuration']['artifacts']['database/business_analytics.db']
    checks['Source CSV matches frozen fingerprint']=sha(source)==investigation['source_sha256']
    checks['Measured held-out median reconciles']=round(statistics.median(times),3)==heldout['summary']['median_elapsed_seconds']
    scenarios={name:workload(*args) for name,args in {'conservative':(50,60,15,5,2,500),'base':(100,80,15,3,0,600),'higher_adoption':(200,90,15,2,1,800),'base_with_exception_overhead':(100,80,15,3,2,600)}.items()}
    checks['Base workload reproduces documented assumptions']=(scenarios['base']['baseline_hours'],scenarios['base']['assisted_hours'],scenarios['base']['hours_saved_monthly'],scenarios['base']['monthly_staff_time_value_inr'])==('25.00','9.00','16.00','9600.00')
    checks['Zero adoption with zero overhead saves nothing']=workload(100,0,15,3,0,600)['hours_saved_monthly']=='0.00'
    checks['No time advantage saves nothing']=workload(100,100,15,15,0,600)['hours_saved_monthly']=='0.00'
    checks['Exception overhead reduces benefit']=D(scenarios['base_with_exception_overhead']['hours_saved_monthly'])<D(scenarios['base']['hours_saved_monthly'])
    inputs=[100,80,15,3,0,600]; sensitivity=[]
    for idx,field,values in [(0,'monthly_questions',[50,100,200]),(1,'assistance_rate_pct',[50,65,80,90]),(3,'verification_minutes',[2,3,5,8]),(4,'failed_attempt_overhead_minutes',[0,2,5]),(5,'hourly_cost_inr',[400,600,1000])]:
        for v in values:
            args=inputs.copy();args[idx]=v;sensitivity.append({'varied_input':field,'input_value':v,**workload(*args)})
    checks['One-factor sensitivity complete']=len(sensitivity)==17
    pricing=[]
    for cap in (25,20,15):
        vals=price_totals(source,cap); n,old,cost,new,loss_old,loss_new=vals
        checks[f'Cap {cap}% SQL equals independent CSV']=vals==sql_totals(db,cap)
        checks[f'Cap {cap}% observed cohort reconciles']=(n,old,cost,loss_old)==tuple(sum(r[k] for r in bands) for k in ('completed_orders','net_sales_paise','total_cost_paise','loss_making_orders'))
        for retention in (80,90,100):
            share=D(retention)/100
            # Expected proportional retention of the repriced cohort; no order-level demand prediction.
            expected_net=D(new)*share; expected_cost=D(cost)*share
            delta_sales=expected_net-old; delta_profit=expected_net-expected_cost-(old-cost)
            revised_net=D(base['net_sales_paise'])+delta_sales; revised_profit=D(base['gross_profit_paise'])+delta_profit
            pricing.append({'discount_cap_pct':cap,'assumed_cohort_retention_pct':retention,'observed_cohort_orders':n,'observed_cohort_net_sales_inr':money(old),'observed_cohort_gross_profit_inr':money(old-cost),'repriced_cohort_net_sales_inr':money(expected_net),'repriced_cohort_gross_profit_inr':money(expected_net-expected_cost),'net_sales_change_inr':money(delta_sales),'gross_profit_change_inr':money(delta_profit),'company_scenario_net_sales_inr':money(revised_net),'company_scenario_gross_profit_inr':money(revised_profit),'company_scenario_margin_pct':pct(revised_profit,revised_net),'cohort_loss_orders_before':loss_old,'cohort_loss_orders_if_all_retained':loss_new,'net_sales_break_even_retention_pct':pct(old,new)})
    full=[r for r in pricing if r['assumed_cohort_retention_pct']==100]
    checks['Repricing reduces losses monotonically']=all(a['cohort_loss_orders_if_all_retained']>=z['cohort_loss_orders_if_all_retained'] for a,z in zip(full,full[1:]))
    checks['Full-retention incremental sales equal gross profit']=all(r['net_sales_change_inr']==r['gross_profit_change_inr'] for r in full)
    checks['Pricing scenario coverage']=len(pricing)==9
    observed={'orders':base['all_orders'],'completed_orders':base['completed_orders'],'net_sales_inr':money(base['net_sales_paise']),'gross_profit_inr':money(base['gross_profit_paise']),'loss_making_orders':base['loss_making_orders'],'loss_making_order_gross_loss_inr':money(base['loss_amount_paise']),'high_discount_net_gross_loss_inr':money(-sum(r['gross_profit_paise'] for r in bands)),'heldout_accuracy_pct':heldout['summary']['result_values_match']['pct'],'heldout_median_seconds':heldout['summary']['median_elapsed_seconds'],'heldout_p95_seconds':heldout['summary']['p95_elapsed_seconds_nearest_rank']}
    return {'observed':observed,'workload_scenarios':scenarios,'one_factor_sensitivity':sensitivity,'discount_repricing_scenarios':pricing,'assumptions':['Workload volume, success rate, human verification, fallback overhead and hourly cost are hypothetical. Verification time includes assisted turnaround; baseline is not timed. Annual value assumes 12 equivalent months; excludes implementation and operating cost.','Repricing is a retrospective counterfactual on completed orders with original discounts >=30%. Per-order half-up rounding in integer paise. Retention scales repriced cohort revenue and product cost proportionally, assumes representative mix, unchanged unit costs and no changes outside cohort. Not a demand forecast or realized savings.','Do not combine overlapping financial opportunities or add staff-time value to gross-profit uplift. No actual organizational rollout measured.'],'risks':['Incorrect answers can mislead financial reporting and decisions; verify SQL, scope, metric and result before action.','Pricing changes may reduce conversion, alter mix or require contractual approval; validate with controlled pilot.','Provider availability and ambiguous or unsupported requests require manual fallback.']},checks

def main():
    from evaluate_heldout import verified
    manifest,_,freeze=verified(); cfg=manifest['state']['configuration']
    out=ROOT/'output'; paths={'investigation':out/'business_investigation_report.json','heldout':out/'heldout_evaluation_report.json','source':ROOT/'data/business_sales.csv','database':ROOT/'database/business_analytics.db','heldout_review':out/'heldout_evaluation_review.json'}
    before={k:sha(p) for k,p in paths.items()}
    i,h,review=(read(paths[k]) for k in ('investigation','heldout','heldout_review'))
    require(i['freeze_sha256']==h['freeze_sha256']==freeze and h['configuration']==cfg,'Freeze mismatch')
    require(before['source']==cfg['artifacts']['data/business_sales.csv'] and before['database']==cfg['artifacts']['database/business_analytics.db'],'Input hash mismatch')
    require(review['source_report_sha256']==before['heldout'] and review['configuration']==cfg and review['summary']['end_to_end_accuracy']['numerator']==24,'Held-out review mismatch')
    results,checks=calculate(i,h,paths['source'],paths['database'])
    checks['Local frozen configuration and all input bytes unchanged']=verified()[2]==freeze and all(sha(paths[k])==v for k,v in before.items())
    for name,ok in checks.items(): print(f'{name:<64} | {"PASS" if ok else "FAIL"}')
    require(all(checks.values()),'Scenario QA failed; no new report saved')
    report={'status':'PASS','passed':sum(checks.values()),'total':len(checks),'checks':checks,'freeze_sha256':freeze,'input_sha256':before,'gemini_requests':0,**results}
    dest=out/'operational_impact_report.json'; tmp=dest.with_suffix('.tmp'); tmp.write_text(json.dumps(report,indent=2,allow_nan=False)+'\n',encoding='utf-8');tmp.replace(dest)
    print('\nWORKLOAD SCENARIOS (hypothetical)')
    for name,r in results['workload_scenarios'].items(): print(name, '| Hours saved/month:',r['hours_saved_monthly'],'| Reduction:',r['workload_reduction_pct'],'% | INR/month:',r['monthly_staff_time_value_inr'])
    print('\nDISCOUNT SCENARIOS (counterfactual, not realized)')
    for r in results['discount_repricing_scenarios']: print('Cap',r['discount_cap_pct'],'% | Retention',r['assumed_cohort_retention_pct'],'% | Gross profit delta INR',r['gross_profit_change_inr'],'| Sales delta INR',r['net_sales_change_inr'],'| Margin',r['company_scenario_margin_pct'],'%')
    print(f'\nOPERATIONAL IMPACT QA: {sum(checks.values())}/{len(checks)} PASS'); print('Report:',dest);print('Gemini requests: 0')

if __name__=='__main__': main()
