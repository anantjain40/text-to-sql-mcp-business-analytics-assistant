"""Reusable actual MCP session over STDIO, no nested event loop."""
import sys
from contextlib import asynccontextmanager
from pathlib import Path
from mcp import ClientSession, StdioServerParameters
from mcp.client.stdio import stdio_client
from database_tools import MetadataResult, KPIResult
from sql_guardrails import SQLResult

MODELS={'list_tables':MetadataResult,'describe_table':MetadataResult,'get_metric_definition':MetadataResult,'get_business_kpi':KPIResult,'execute_readonly_sql':SQLResult}

@asynccontextmanager
async def open_session():
    params=StdioServerParameters(command=sys.executable,args=[str(Path(__file__).resolve().with_name('mcp_server.py'))])
    async with stdio_client(params) as (read,write):
        async with ClientSession(read,write) as session:
            init=await session.initialize()
            yield session, init

async def discover(session):
    result=await session.list_tools()
    tools={t.name:t for t in result.tools}
    if set(tools)!=set(MODELS): raise RuntimeError('Unexpected MCP tool inventory.')
    return tools

async def call(session,name,arguments):
    if name not in MODELS: raise ValueError('Unknown tool.')
    result=await session.call_tool(name,arguments=arguments)
    if result.isError: raise ValueError('MCP rejected the invocation.')
    return MODELS[name].model_validate(result.structuredContent)
