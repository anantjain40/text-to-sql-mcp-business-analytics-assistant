"""Project 16: source audit and analytical freeze. No source modifications."""
import csv
import hashlib
import json
from datetime import datetime, timezone
from pathlib import Path

import pandas as pd

ROOT = Path(__file__).resolve().parents[1]
OUTPUT = ROOT / 'output'
SOURCE = ROOT / 'data/business_sales.csv'
GENERATOR = ROOT / 'python/generate_data.py'
COLUMNS = '''order_id order_date customer_id customer_segment
product_id product_name product_category region sales_channel quantity
unit_price_inr unit_cost_inr discount_pct order_status gross_sales_inr
discount_amount_inr net_sales_inr total_cost_inr gross_profit_inr'''.split()
MONEY = [c for c in COLUMNS if c.endswith('_inr')]
CATEGORIES = {
    'region': {'North', 'South', 'East', 'West', 'Central'},
    'customer_segment': {'Retail', 'Wholesale', 'Corporate', 'Small Business'},
    'product_category': {'Electronics', 'Office Supplies', 'Home and Kitchen', 'Personal Care', 'Industrial Supplies'},
    'sales_channel': {'Online', 'Distributor', 'Direct Sales', 'Retail Store'},
    'order_status': {'Completed', 'Cancelled', 'Returned'},
}
EXPECTED_HASH = 'd764953b41ea65d9e0ede20af07d180514368f2df4bf6b1d221d04bda51c6cc8'


def sha(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def save(path, value):
    path.write_text(json.dumps(value, indent=2), encoding='utf-8')


def audit():
    checks = {}
    evidence = {}
    def check(name, ok, failures=None):
        checks[name] = {'passed': bool(ok)}
        if failures is not None:
            checks[name]['violations'] = int(failures)
        print(f'{name:<60} | {"PASS" if ok else "FAIL"}')
    def valid(name, mask):
        n = int((~mask).sum())
        check(name, n == 0, n)
    def gate():
        if not all(c['passed'] for c in checks.values()):
            raise ValueError('Audit gate failed; no analytical freeze created.')
    stamp = datetime.now(timezone.utc).isoformat()
    report_path = OUTPUT / 'data_quality_report.json'
    freeze_path = OUTPUT / 'dataset_freeze_manifest.json'
    OUTPUT.mkdir(exist_ok=True)
    frozen = False
    error = None
    try:
        prep = json.loads((OUTPUT / 'dataset_preparation_report.json').read_text(encoding='utf-8'))
        dependency = json.loads((OUTPUT / 'dependency_manifest.json').read_text(encoding='utf-8'))
        source_hash = sha(SOURCE)
        evidence['source_sha256'] = source_hash
        check('Phase 1 dependency freeze verified', dependency['status'] == 'PASS' and dependency['total_dependency_count'] == 137 and dependency['requirements_lock_sha256'] == sha(ROOT / 'requirements-lock.txt'))
        check('Phase 1 dataset preparation verified', prep['status'] == 'PASS' and prep['passed'] == prep['total'] == 19)
        check('Original source fingerprint matches', source_hash == prep['dataset_sha256'] == EXPECTED_HASH)
        check('Generator fingerprint matches', sha(GENERATOR) == prep['generator_sha256'])
        gate()
        with SOURCE.open(encoding='utf-8', newline='') as f:
            reader = csv.reader(f, strict=True)
            header = next(reader)
            raw_rows = list(reader)
        check('Exact CSV header and column order', header == COLUMNS)
        check('All records have 19 fields', all(len(row) == 19 for row in raw_rows))
        check('Expected row count', len(raw_rows) == 12000)
        gate()
        df = pd.DataFrame(raw_rows, columns=header, dtype=str)
        blank = df.apply(lambda col: col.str.strip().eq(''))
        check('No missing or blank values', not blank.any().any(), blank.sum().sum())
        whitespace = df.apply(lambda col: col.ne(col.str.strip()))
        check('No leading or trailing whitespace', not whitespace.any().any(), whitespace.sum().sum())
        check('No duplicate complete rows', not df.duplicated().any(), df.duplicated().sum())
        check('Unique order IDs', df.order_id.is_unique, df.order_id.duplicated().sum())
        check('Exact order identifier domain', set(df.order_id) == {f'O{i:06d}' for i in range(1, 12001)})
        check('Exact customer identifier domain', set(df.customer_id) == {f'C{i:04d}' for i in range(1, 801)})
        check('Exact product identifier domain', set(df.product_id) == {f'P{i:03d}' for i in range(1, 31)})
        for col, allowed in CATEGORIES.items():
            check(f'{col}: expected category domain', set(df[col]) == allowed)
        check('Customer ID maps to one segment', df.groupby('customer_id').customer_segment.nunique().eq(1).all())
        check('Product ID maps to one name', df.groupby('product_id').product_name.nunique().eq(1).all())
        check('Product ID maps to one category', df.groupby('product_id').product_category.nunique().eq(1).all())
        check('Product names map to unique IDs', df.groupby('product_name').product_id.nunique().eq(1).all())
        valid('ISO date format', df.order_date.str.fullmatch(r'\d{4}-\d{2}-\d{2}'))
        dates = pd.to_datetime(df.order_date, format='%Y-%m-%d', errors='coerce')
        valid('Valid calendar dates', dates.notna())
        valid('All dates within source coverage', dates.between('2025-01-01', '2026-11-30'))
        check('Exact start and end date', df.order_date.min() == '2025-01-01' and df.order_date.max() == '2026-11-30')
        check('All 23 calendar months represented', dates.dt.to_period('M').nunique() == 23)
        valid('Quantity is an integer', df.quantity.str.fullmatch(r'\d{1,2}'))
        valid('Discount is an integer percentage', df.discount_pct.str.fullmatch(r'\d{1,2}'))
        for col in MONEY:
            valid(f'{col}: exact two-decimal currency', df[col].str.fullmatch(r'-?\d{1,9}\.\d{2}'))
        gate()
        quantity = df.quantity.astype('int64')
        discount = df.discount_pct.astype('int64')
        retail = df.customer_segment.eq('Retail')
        valid('Quantity obeys segment-specific generator range', (retail & quantity.between(1, 5)) | (~retail & quantity.between(2, 20)))
        valid('Discount obeys approved generator values', discount.isin([0, 5, 10, 15, 20, 25, 30, 35]))
        paise = {col: df[col].str.replace('.', '', regex=False).astype('int64') for col in MONEY}
        for col in MONEY:
            if col != 'gross_profit_inr':
                valid(f'{col}: nonnegative', paise[col].ge(0))
        gross = paise['gross_sales_inr']
        disc = paise['discount_amount_inr']
        net = paise['net_sales_inr']
        cost = paise['total_cost_inr']
        profit = paise['gross_profit_inr']
        valid('Gross sales = quantity x unit price', gross.eq(quantity * paise['unit_price_inr']))
        valid('Discount = gross x percent, half-up to paise', disc.eq((gross * discount + 50) // 100))
        valid('Net sales = gross minus discount', net.eq(gross - disc))
        valid('Total cost = quantity x unit cost', cost.eq(quantity * paise['unit_cost_inr']))
        valid('Gross profit = net sales minus cost', profit.eq(net - cost))
        valid('Discount amount does not exceed gross sales', disc.le(gross))
        status_counts = {str(k): int(v) for k, v in df.order_status.value_counts().items()}
        check('Order status totals reconcile to Phase 1', status_counts == prep['distributions']['order_status'])
        check('All categorical distributions reconcile to Phase 1', all({str(k): int(v) for k, v in df[col].value_counts().items()} == prep['distributions'][col] for col in CATEGORIES))
        completed = df.order_status.eq('Completed')
        loss = completed & profit.lt(0)
        check('Loss-making completed orders are retained', loss.any())
        check('Source bytes remain unchanged', sha(SOURCE) == source_hash)
        gate()
        evidence.update({
            'rows': len(df), 'columns': len(df.columns),
            'unique_customers': int(df.customer_id.nunique()),
            'unique_products': int(df.product_id.nunique()),
            'start_date': df.order_date.min(), 'end_date': df.order_date.max(),
            'status_counts': status_counts,
            'loss_making_completed_orders': int(loss.sum()),
            'completed_totals_paise': {col: int(values[completed].sum()) for col, values in paise.items() if col in ['gross_sales_inr','discount_amount_inr','net_sales_inr','total_cost_inr','gross_profit_inr']},
            'numeric_ranges_paise': {col: {'min': int(values.min()), 'max': int(values.max())} for col, values in paise.items()},
            'quantity_range': [int(quantity.min()), int(quantity.max())],
            'discount_pct_range': [int(discount.min()), int(discount.max())],
            'rows_removed': 0, 'rows_modified': 0, 'values_imputed': 0,
        })
        if freeze_path.exists():
            prior = json.loads(freeze_path.read_text(encoding='utf-8'))
            check('Existing analytical freeze matches source', prior.get('dataset_sha256') == source_hash)
            gate()
        frozen = True
    except Exception as exc:
        error = f'{type(exc).__name__}: {exc}'
        print('AUDIT ERROR:', error)
    report = {'timestamp_utc': stamp, 'status': 'PASS' if frozen else 'FAIL', 'checks': checks, 'passed': sum(c['passed'] for c in checks.values()), 'total': len(checks), 'evidence': evidence, 'error': error}
    save(report_path, report)
    if not frozen:
        print('ANALYTICAL DATASET FREEZE: NOT AUTHORIZED')
        return 1
    manifest = {'status': 'PASS', 'analytical_dataset_frozen': True, 'frozen_at_utc': stamp, 'source_type': 'synthetic', 'dataset_path': 'data/business_sales.csv', 'dataset_sha256': source_hash, 'generator_sha256': sha(GENERATOR), 'audit_report_sha256': sha(report_path), 'rows': len(df), 'columns': len(df.columns), 'start_date': evidence['start_date'], 'end_date': evidence['end_date'], 'rows_removed': 0, 'rows_modified': 0, 'values_imputed': 0, 'currency_storage': 'integer paise in derived database', 'discount_rounding': 'half-up to nearest paise', 'status_policy': 'Completed orders only for realized analytical sales and gross profit; cancelled and returned order values retained as order attributes, not recognized revenue.'}
    save(freeze_path, manifest)
    print('\n===== AUDIT AND FREEZE SUMMARY =====')
    print(f'Checks passed: {report["passed"]}/{report["total"]}')
    print('Rows:', len(df), '| Columns:', len(df.columns))
    print('Rows removed: 0 | Rows modified: 0 | Values imputed: 0')
    print('Loss-making completed orders:', evidence['loss_making_completed_orders'])
    print('Completed monetary totals (integer paise):')
    print(json.dumps(evidence['completed_totals_paise'], indent=2))
    print('SHA-256:', source_hash)
    print('Data quality report:', report_path)
    print('Dataset freeze manifest:', freeze_path)
    print('ANALYTICAL DATASET FREEZE: PASS')
    return 0


if __name__ == '__main__':
    raise SystemExit(audit())
