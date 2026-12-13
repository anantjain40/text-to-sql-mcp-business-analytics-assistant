"""Five explicitly registered MCP tools; stdout is reserved for the protocol."""
from mcp.server.fastmcp import FastMCP
import database_tools as db
from database_tools import MetadataResult, KPIResult
from sql_guardrails import SQLResult

server=FastMCP('business_intelligence_copilot')

@server.tool(structured_output=True)
def list_tables() -> MetadataResult:
    """List approved business tables, grain, relationships, coverage and business policy."""
    return db.list_tables()

@server.tool(structured_output=True)
def describe_table(table_name: str) -> MetadataResult:
    """Return verified schema, columns, keys, units and allowed categorical values."""
    return db.describe_table(table_name)

@server.tool(structured_output=True)
def get_metric_definition(metric_name: str) -> MetadataResult:
    """Retrieve one approved metric contract by its exact metric identifier."""
    return db.get_metric_definition(metric_name)

@server.tool(structured_output=True)
def get_business_kpi(metric_name: str, start_date: str | None=None, end_date: str | None=None, region: str | None=None, product_category: str | None=None, sales_channel: str | None=None, customer_segment: str | None=None) -> KPIResult:
    """Calculate one of 12 scalar approved KPIs using fixed parameterized SQL. Growth and contribution require dynamic SQL. Dates are inclusive ISO YYYY-MM-DD. Omitted filters mean all available values."""
    return db.get_business_kpi(metric_name,start_date,end_date,region,product_category,sales_channel,customer_segment)

@server.tool(structured_output=True)
def execute_readonly_sql(query: str) -> SQLResult:
    """Execute one validated SQLite analytical SELECT, including supported nonrecursive CTEs. Returns at most 200 rows and explicit truncation/error status. Currency columns are integer paise unless SQL converts them."""
    return db.query_database(query)

if __name__=='__main__':
    db.contracts() # Fail closed before serving requests if frozen inputs changed.
    server.run(transport='stdio')
