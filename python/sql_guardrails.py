"""Portfolio-scale read-only analytical SQL policy. No LLM or MCP dependencies."""
import json
import math
import sqlite3
import time
from contextlib import closing
from pathlib import Path
from typing import Literal
from pydantic import BaseModel, Field

MAX_SQL_LENGTH = 8000
MAX_ROWS = 200
MAX_RESULT_BYTES = 128_000
MAX_VM_STEPS = 2_000_000
MAX_SECONDS = 3.0
TABLES = {
    'dim_customers': {'customer_id', 'customer_segment'},
    'dim_products': {'product_id', 'product_name', 'product_category'},
    'fact_orders': set('order_id order_date customer_id product_id region sales_channel quantity unit_price_paise unit_cost_paise discount_pct order_status gross_sales_paise discount_amount_paise net_sales_paise total_cost_paise gross_profit_paise'.split())
}
FUNCTIONS = set('sum total count avg min max round abs coalesce ifnull nullif case date datetime strftime julianday unixepoch substr substring length lower upper trim ltrim rtrim instr replace typeof printf format row_number rank dense_rank lag lead first_value last_value ntile percent_rank cume_dist'.split())
# Formatting functions can allocate large strings, so do not expose them.
FUNCTIONS -= {'printf', 'format'}
Cell = int | float | str | None

class SQLResult(BaseModel):
    status: Literal['ok', 'error']
    executed_sql: str | None = None
    columns: list[str] = Field(default_factory=list)
    rows: list[list[Cell]] = Field(default_factory=list)
    row_count: int = 0
    truncated: bool = False
    duration_ms: float = 0.0
    error_code: str | None = None
    message: str | None = None
    database_sha256: str

class SQLPolicyError(ValueError):
    def __init__(self, code, message):
        self.code = code
        super().__init__(message)


def validate_sql(query):
    """Validate AST, but execute original SQL under independent SQLite authorization."""
    import sqlglot
    from sqlglot import exp
    if not isinstance(query, str) or not query.strip() or len(query) > MAX_SQL_LENGTH or '\x00' in query:
        raise SQLPolicyError('INVALID_ARGUMENT', 'SQL must contain 1 to 8000 characters without NUL.')
    try:
        statements = sqlglot.parse(query, read='sqlite')
    except (sqlglot.errors.ParseError, sqlglot.errors.TokenError, RecursionError):
        raise SQLPolicyError('SQL_SYNTAX', 'SQL could not be parsed as SQLite.') from None
    if len(statements) != 1 or statements[0] is None:
        raise SQLPolicyError('BLOCKED_SQL', 'Exactly one SQL statement is allowed.')
    tree = statements[0]
    if not isinstance(tree, (exp.Select, exp.Union, exp.Intersect, exp.Except)):
        raise SQLPolicyError('BLOCKED_SQL', 'Only read-oriented SELECT queries are allowed.')
    nodes = list(tree.walk())
    if len(nodes) > 800:
        raise SQLPolicyError('BLOCKED_SQL', 'SQL expression is too complex.')
    blocked = set('insert update delete drop alter create replace truncate truncatetable attach detach pragma vacuum transaction commit rollback merge command grant revoke copy load execute into lock set use cache uncache'.split())
    # REPLACE as a scalar string function is not the modifying statement.
    for node in nodes:
        if node.key.lower() in blocked and not isinstance(node, exp.Func):
            raise SQLPolicyError('BLOCKED_SQL', 'Unsupported SQL operation.')
        if isinstance(node, exp.With) and node.args.get('recursive'):
            raise SQLPolicyError('BLOCKED_SQL', 'Recursive CTEs are not supported.')
        if isinstance(node, exp.Anonymous) and node.name.lower() not in FUNCTIONS:
            raise SQLPolicyError('BLOCKED_FUNCTION', 'SQL function is outside the allowlist.')
    aliases = {cte.alias_or_name.lower() for cte in tree.find_all(exp.CTE)}
    if aliases & TABLES.keys():
        raise SQLPolicyError('BLOCKED_SQL', 'CTE names cannot shadow approved tables.')
    physical = set()
    for table in tree.find_all(exp.Table):
        name = table.name.lower()
        if table.catalog or (table.db and table.db.lower() != 'main') or not isinstance(table.this, exp.Identifier):
            raise SQLPolicyError('BLOCKED_TABLE', 'Qualified external objects and table-valued functions are not allowed.')
        if name in TABLES:
            physical.add(name)
        elif name not in aliases or table.db:
            raise SQLPolicyError('BLOCKED_TABLE', 'Table is outside the approved schema.')
    if not physical:
        raise SQLPolicyError('BLOCKED_TABLE', 'At least one approved business table is required.')
    return query.strip()


def _execute(db_path, snapshot, sql, parameters=()):
    """Internal executor. Every SQL statement, including trusted templates, is authorized."""
    started = time.monotonic()
    state = {'denied': False, 'budget': False, 'steps': 0}
    def fail(code, message):
        return SQLResult(status='error', error_code=code, message=message,
                         database_sha256=snapshot, duration_ms=round((time.monotonic()-started)*1000, 3))
    def auth(action, a, b, db, source):
        allowed = (action == sqlite3.SQLITE_SELECT or
                   (action == sqlite3.SQLITE_READ and (db == 'main' or (db is None and not b)) and (a or '').lower() in TABLES and
                    (not b or b.lower() in TABLES[a.lower()])) or
                   (action == sqlite3.SQLITE_FUNCTION and (b or '').lower() in FUNCTIONS))
        if not allowed:
            state['denied'] = True
        return sqlite3.SQLITE_OK if allowed else sqlite3.SQLITE_DENY
    def progress():
        state['steps'] += 1000
        state['budget'] = state['steps'] >= MAX_VM_STEPS or time.monotonic()-started >= MAX_SECONDS
        return int(state['budget'])
    try:
        uri = Path(db_path).resolve().as_uri() + '?mode=ro'
        with closing(sqlite3.connect(uri, uri=True, timeout=1.0)) as conn:
            conn.execute('PRAGMA query_only=ON')
            conn.execute('PRAGMA trusted_schema=OFF')
            # Extension loading is disabled by default; explicitly disable when compiled in.
            if hasattr(conn, 'enable_load_extension'):
                conn.enable_load_extension(False)
            conn.setlimit(sqlite3.SQLITE_LIMIT_LENGTH, 1_000_000)
            conn.setlimit(sqlite3.SQLITE_LIMIT_SQL_LENGTH, MAX_SQL_LENGTH * 4)
            conn.setlimit(sqlite3.SQLITE_LIMIT_COLUMN, 64)
            conn.setlimit(sqlite3.SQLITE_LIMIT_COMPOUND_SELECT, 10)
            conn.set_authorizer(auth)
            conn.set_progress_handler(progress, 1000)
            cursor = conn.execute(sql, parameters)
            if cursor.description is None:
                return fail('BLOCKED_SQL', 'No analytical result.')
            columns = [c[0] for c in cursor.description]
            used = len(json.dumps(columns, ensure_ascii=True).encode())
            rows = []
            truncated = False
            for row in cursor:
                if any(not isinstance(v, (int, float, str, type(None))) or (isinstance(v, float) and not math.isfinite(v)) for v in row):
                    return fail('UNSUPPORTED_RESULT', 'Only finite scalar result cells are supported.')
                size = len(json.dumps(row, ensure_ascii=True, allow_nan=False).encode()) + 2
                if len(rows) >= MAX_ROWS or used + size > MAX_RESULT_BYTES:
                    truncated = True
                    break
                rows.append(list(row)); used += size
            return SQLResult(status='ok', executed_sql=sql, columns=columns, rows=rows, row_count=len(rows), truncated=truncated,
                             duration_ms=round((time.monotonic()-started)*1000, 3), database_sha256=snapshot)
    except sqlite3.Error as exc:
        if state['denied']:
            return fail('BLOCKED_SQL', 'SQLite authorization rejected a table, column, function or operation.')
        if state['budget']:
            return fail('QUERY_LIMIT', 'Query exceeded its execution work/time budget.')
        if isinstance(exc, sqlite3.OperationalError) and 'no such column' in str(exc).lower():
            return fail('SQL_EXECUTION', str(exc)[:200])
        return fail('SQL_EXECUTION', 'SQLite could not execute the query under the supported policy.')


def execute_readonly(db_path, snapshot, query):
    try:
        sql = validate_sql(query)
    except SQLPolicyError as exc:
        return SQLResult(status='error', error_code=exc.code, message=str(exc), database_sha256=snapshot)
    return _execute(db_path, snapshot, sql)
