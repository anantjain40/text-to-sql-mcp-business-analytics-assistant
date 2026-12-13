import asyncio
import traceback
import importlib.metadata as md
import json
import os
import socket
import sqlite3
import subprocess
import sys
import tempfile
import time

from contextlib import closing
from datetime import datetime, timezone
from pathlib import Path
from urllib.request import urlopen

import numpy as np
import pandas as pd
import plotly.graph_objects as go
import psutil
import sqlglot

from sqlglot import exp
from pydantic import BaseModel, ValidationError
from dotenv import dotenv_values

from mcp import ClientSession, StdioServerParameters
from mcp.client.stdio import stdio_client
from mcp.server.fastmcp import FastMCP
from mcp.shared.exceptions import McpError

from google import genai
from google.genai import types

from jupyter_client.kernelspec import KernelSpecManager


ROOT = Path(__file__).resolve().parents[1]
OUTPUT = ROOT / "output"

OUTPUT.mkdir(exist_ok=True)

CHECKS = {}
EVIDENCE = {}


# ==========================================
# 1. TEMPORARY SQL VALIDATION
# ==========================================

def validate_smoke_sql(query):

    statements = sqlglot.parse(
        query,
        read="sqlite"
    )

    if len(statements) != 1:
        raise ValueError("Exactly one statement required")

    tree = statements[0]

    if not isinstance(tree, exp.Select):
        raise ValueError("Only SELECT is permitted")

    tables = {
        table.name.lower()
        for table in tree.find_all(exp.Table)
    }

    if tables != {"sales"}:
        raise ValueError("Unauthorized table")

    return query


# ==========================================
# 2. TEMPORARY MCP SERVER
# ==========================================

class SmokeSQLResult(BaseModel):

    columns: list[str]
    rows: list[list[int | float | str | None]]
    server_pid: int


def run_smoke_server(database_path):

    server = FastMCP("project16_preflight")

    @server.tool(structured_output=True)
    def execute_readonly_sql(query: str) -> SmokeSQLResult:
        """Execute a SELECT query on the temporary sales table."""

        validated = validate_smoke_sql(query)

        uri = Path(database_path).resolve().as_uri()
        uri += "?mode=ro"

        with closing(sqlite3.connect(uri, uri=True)) as conn:

            conn.execute("PRAGMA query_only=ON")

            allowed_actions = {
                sqlite3.SQLITE_SELECT,
                sqlite3.SQLITE_READ,
                sqlite3.SQLITE_FUNCTION
            }

            def authorize(action, arg1, arg2, db, source):

                if action not in allowed_actions:
                    return sqlite3.SQLITE_DENY

                if action == sqlite3.SQLITE_READ:
                    if arg1 != "sales":
                        return sqlite3.SQLITE_DENY

                if action == sqlite3.SQLITE_FUNCTION:
                    if (arg2 or "").lower() not in {
                        "sum", "count", "avg", "min", "max"
                    }:
                        return sqlite3.SQLITE_DENY

                return sqlite3.SQLITE_OK

            conn.set_authorizer(authorize)

            conn.set_progress_handler(
                lambda: int(
                    time.monotonic() > deadline
                ),
                1000
            )

            deadline = time.monotonic() + 2

            cursor = conn.execute(validated)

            return SmokeSQLResult(
                columns=[
                    item[0] for item in cursor.description
                ],
                rows=[
                    list(row)
                    for row in cursor.fetchmany(10)
                ],
                server_pid=os.getpid()
            )

    server.run(transport="stdio")


# ==========================================
# 3. QA UTILITIES
# ==========================================

def mark(name, passed):

    CHECKS[name] = bool(passed)

    status = "PASS" if passed else "FAIL"

    print(f"{name:<58} | {status}", flush=True)


def check(name, function):

    try:

        function()
        mark(name, True)

    except Exception as exc:

        mark(name, False)

        print(
            "  Error:",
            type(exc).__name__,
            str(exc)[:300]
        )

        if name == "Complete asynchronous MCP smoke workflow":
            traceback.print_exception(exc)


def require(condition):

    if not condition:
        raise AssertionError("Verification failed")


def rejected(function, exception_type):

    try:
        function()

    except exception_type:
        return

    raise AssertionError(
        "Operation was unexpectedly accepted"
    )


class TestMetric(BaseModel):

    metric: str
    value: int


# ==========================================
# 4. MCP CLIENT FUNCTIONAL QA
# ==========================================

async def test_mcp(database_path):

    parameters = StdioServerParameters(
        command=sys.executable,
        args=[
            str(Path(__file__).resolve()),
            "--server",
            str(database_path)
        ]
    )

    server_pid = None

    async with stdio_client(parameters) as (read, write):

        mark("MCP STDIO transport opened", True)

        async with ClientSession(read, write) as session:

            initialized = await session.initialize()

            EVIDENCE["mcp_protocol_version"] = (
                initialized.protocolVersion
            )

            mark("MCP initialization and handshake", True)

            discovered = await session.list_tools()

            names = [
                tool.name
                for tool in discovered.tools
            ]

            EVIDENCE["discovered_tools"] = names

            require("execute_readonly_sql" in names)

            mark("MCP tool discovery", True)

            tool = next(
                item for item in discovered.tools
                if item.name == "execute_readonly_sql"
            )

            require(
                "query" in tool.inputSchema["properties"]
            )

            mark("MCP tool input schema", True)

            result = await session.call_tool(
                "execute_readonly_sql",
                arguments={
                    "query": (
                        "SELECT SUM(sales) AS total_sales "
                        "FROM sales"
                    )
                }
            )

            require(not result.isError)

            mark("Genuine MCP tool invocation", True)

            payload = result.structuredContent

            print(
                "MCP structured response:",
                json.dumps(payload, default=str)
            )

            require(isinstance(payload, dict))

            validated_payload = SmokeSQLResult.model_validate(
                payload
            )

            payload = validated_payload.model_dump()

            mark("Structured MCP tool response", True)

            require(payload["rows"] == [[300]])

            EVIDENCE["mcp_database_result"] = (
                payload["rows"]
            )

            mark("MCP numerical result equals 300", True)

            server_pid = payload["server_pid"]

            require(server_pid != os.getpid())

            mark("Independent MCP server process", True)

            async def expect_tool_error(name, arguments):

                try:

                    response = await session.call_tool(
                        name,
                        arguments=arguments
                    )

                    return bool(response.isError)

                except McpError:

                    return True

            mark(
                "Invalid MCP tool arguments rejected",
                await expect_tool_error(
                    "execute_readonly_sql",
                    {}
                )
            )

            mark(
                "Unknown MCP tool rejected",
                await expect_tool_error(
                    "nonexistent_tool",
                    {}
                )
            )

            mark(
                "Destructive SQL rejected through MCP",
                await expect_tool_error(
                    "execute_readonly_sql",
                    {"query": "DELETE FROM sales"}
                )
            )

            mark(
                "Multiple SQL statements rejected through MCP",
                await expect_tool_error(
                    "execute_readonly_sql",
                    {
                        "query":
                        "SELECT * FROM sales; DELETE FROM sales"
                    }
                )
            )

            mark(
                "Unauthorized table rejected through MCP",
                await expect_tool_error(
                    "execute_readonly_sql",
                    {
                        "query":
                        "SELECT * FROM sqlite_master"
                    }
                )
            )

    mark("MCP session and transport closed", True)

    for _ in range(50):

        if not psutil.pid_exists(server_pid):
            break

        await asyncio.sleep(0.1)

    mark(
        "MCP server subprocess terminated",
        not psutil.pid_exists(server_pid)
    )


# ==========================================
# 5. STREAMLIT FUNCTIONAL QA
# ==========================================

def test_streamlit(temp_directory):

    from streamlit.testing.v1 import AppTest

    test_app = AppTest.from_string(
        'import streamlit as st\n'
        'st.title("Project 16 Preflight")\n'
        'st.metric("Total Sales", 300)\n'
    ).run(timeout=20)

    require(len(test_app.exception) == 0)

    require(test_app.metric[0].value == "300")

    mark("Streamlit application execution", True)

    app_path = temp_directory / "streamlit_smoke.py"

    app_path.write_text(
        'import streamlit as st\n'
        'st.title("Project 16 Preflight")\n'
        'st.metric("Total Sales", 300)\n',
        encoding="utf-8"
    )

    with socket.socket() as sock:

        sock.bind(("127.0.0.1", 0))

        port = sock.getsockname()[1]

    process = subprocess.Popen(
        [
            sys.executable,
            "-m",
            "streamlit",
            "run",
            str(app_path),
            "--server.headless=true",
            "--server.address=127.0.0.1",
            f"--server.port={port}",
            "--browser.gatherUsageStats=false"
        ],
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL
    )

    try:

        healthy = False

        deadline = time.monotonic() + 40

        while time.monotonic() < deadline:

            if process.poll() is not None:
                break

            try:

                with urlopen(
                    f"http://127.0.0.1:{port}/_stcore/health",
                    timeout=2
                ) as response:

                    healthy = response.status == 200

                if healthy:
                    break

            except OSError:

                time.sleep(0.5)

        mark("Streamlit local HTTP server startup", healthy)

    finally:

        if process.poll() is None:

            process.terminate()

            try:

                process.wait(timeout=10)

            except subprocess.TimeoutExpired:

                process.kill()
                process.wait(timeout=10)

        mark(
            "Streamlit subprocess terminated",
            process.poll() is not None
        )


# ==========================================
# 6. GEMINI STRUCTURED OUTPUT QA
# ==========================================

class BusinessIntent(BaseModel):

    metric: str
    region: str


def test_gemini():

    config = dotenv_values(ROOT / ".env")

    api_key = config.get("LLM_API_KEY")
    model = config.get("LLM_MODEL")

    require(bool(api_key))
    require(bool(model))

    EVIDENCE["gemini_model"] = model

    client = None

    try:

        client = genai.Client(
            api_key=api_key,
            vertexai=False,
            http_options=types.HttpOptions(
                timeout=30000
            )
        )

        started = time.perf_counter()

        response = client.models.generate_content(
            model=model,
            contents=(
                "Extract the requested business metric "
                "and region from this question: "
                "What are the total sales in the West region? "
                "Use total_sales as the metric identifier."
            ),
            config=types.GenerateContentConfig(
                response_mime_type="application/json",
                response_schema=BusinessIntent,
                max_output_tokens=512
            )
        )

        EVIDENCE["gemini_latency_seconds"] = round(
            time.perf_counter() - started,
            3
        )

        mark("Actual Gemini API inference", True)

        intent = BusinessIntent.model_validate_json(
            response.text
        )

        mark("Gemini structured JSON output", True)

        require(intent.metric.lower() == "total_sales")
        require(intent.region.lower() == "west")

        EVIDENCE["gemini_structured_output"] = (
            intent.model_dump()
        )

        mark("Gemini business intent extraction", True)

    except Exception as exc:

        # Do not print raw API errors or credentials.
        EVIDENCE["gemini_error_type"] = (
            type(exc).__name__
        )

        EVIDENCE["gemini_error_code"] = (
            getattr(exc, "code", None)
        )

        print(
            "Gemini error type:",
            type(exc).__name__
        )

        print(
            "Gemini error code:",
            getattr(exc, "code", None)
        )

        for name in [
            "Actual Gemini API inference",
            "Gemini structured JSON output",
            "Gemini business intent extraction"
        ]:

            if name not in CHECKS:
                mark(name, False)

    finally:

        if client is not None:
            client.close()


# ==========================================
# 7. CONSOLIDATED ENVIRONMENT QA
# ==========================================

def main():

    print("===== PROJECT 16: ENVIRONMENT QA =====")

    check(
        "Correct project virtual environment",
        lambda: require(
            Path(sys.prefix).resolve()
            == (ROOT / ".venv").resolve()
        )
    )

    check(
        "Python runtime 3.13.16",
        lambda: require(
            sys.version_info[:3] == (3, 13, 16)
        )
    )

    expected = dict(
        line.split("==", 1)
        for line in (
            OUTPUT / "resolved_dependencies.txt"
        ).read_text().splitlines()
        if "==" in line
    )

    check(
        "All resolved package versions unchanged",
        lambda: require(
            len(expected) == 137 and all(
                md.version(name) == version
                for name, version in expected.items()
            )
        )
    )

    check(
        "Pandas DataFrame aggregation",
        lambda: require(
            pd.DataFrame(
                {"sales": [100, 200]}
            )["sales"].sum() == 300
        )
    )

    check(
        "NumPy numerical operations",
        lambda: require(
            np.array([100, 200]).sum() == 300
        )
    )

    check(
        "Pydantic valid input accepted",
        lambda: require(
            TestMetric(
                metric="sales",
                value=300
            ).value == 300
        )
    )

    check(
        "Pydantic invalid input rejected",
        lambda: rejected(
            lambda: TestMetric(
                metric="sales",
                value="invalid"
            ),
            ValidationError
        )
    )

    check(
        "SQLGlot SELECT parsing",
        lambda: validate_smoke_sql(
            "SELECT SUM(sales) FROM sales"
        )
    )

    check(
        "SQLGlot destructive statement rejection",
        lambda: rejected(
            lambda: validate_smoke_sql(
                "DROP TABLE sales"
            ),
            ValueError
        )
    )

    check(
        "Plotly figure serialization",
        lambda: require(
            bool(
                go.Figure(
                    go.Bar(
                        x=["A", "B"],
                        y=[100, 200]
                    )
                ).to_json()
            )
        )
    )

    with tempfile.TemporaryDirectory() as temp:

        temp_directory = Path(temp)

        database_path = temp_directory / "smoke.db"

        with closing(
            sqlite3.connect(database_path)
        ) as conn:

            conn.execute(
                """
                CREATE TABLE sales (
                    product_id INTEGER PRIMARY KEY,
                    product TEXT NOT NULL,
                    sales INTEGER NOT NULL
                )
                """
            )

            mark("SQLite database and table creation", True)

            conn.executemany(
                "INSERT INTO sales VALUES (?, ?, ?)",
                [
                    (1, "Product A", 100),
                    (2, "Product B", 200)
                ]
            )

            conn.commit()

            check(
                "SQLite primary key enforcement",
                lambda: rejected(
                    lambda: conn.execute(
                        "INSERT INTO sales VALUES (1, 'C', 50)"
                    ),
                    sqlite3.IntegrityError
                )
            )

            check(
                "SQLite deterministic query result",
                lambda: require(
                    conn.execute(
                        "SELECT SUM(sales) FROM sales"
                    ).fetchone()[0] == 300
                )
            )

        uri = database_path.resolve().as_uri()
        uri += "?mode=ro"

        with closing(
            sqlite3.connect(uri, uri=True)
        ) as conn:

            check(
                "SQLite read-only connection",
                lambda: rejected(
                    lambda: conn.execute(
                        "DELETE FROM sales"
                    ),
                    sqlite3.OperationalError
                )
            )

        print("\n===== MCP PROTOCOL QA =====")

        check(
            "Complete asynchronous MCP smoke workflow",
            lambda: asyncio.run(
                asyncio.wait_for(
                    test_mcp(database_path),
                    timeout=60
                )
            )
        )

        print("\n===== STREAMLIT QA =====")

        check(
            "Complete Streamlit smoke workflow",
            lambda: test_streamlit(temp_directory)
        )

        with closing(
            sqlite3.connect(database_path)
        ) as conn:

            check(
                "Database unchanged after rejected operations",
                lambda: require(
                    conn.execute(
                        "SELECT COUNT(*), SUM(sales) FROM sales"
                    ).fetchone() == (2, 300)
                )
            )

    print("\n===== JUPYTER AND DEPENDENCY QA =====")

    def verify_kernel():

        spec = KernelSpecManager().get_kernel_spec(
            "text-to-sql-mcp-business-analytics-assistant"
        )

        require(
            Path(spec.argv[0]).resolve()
            == Path(sys.executable).resolve()
        )

    check(
        "Dedicated Jupyter kernel alignment",
        verify_kernel
    )

    result = subprocess.run(
        [sys.executable, "-m", "pip", "check"],
        capture_output=True,
        text=True,
        timeout=60
    )

    mark(
        "Installed dependency consistency",
        result.returncode == 0
    )

    print("\n===== GEMINI API QA =====")

    test_gemini()

    passed = sum(CHECKS.values())
    total = len(CHECKS)

    expected_total = 40

    EVIDENCE["expected_check_count"] = expected_total
    EVIDENCE["executed_check_count"] = total
    EVIDENCE["missing_check_count"] = max(
        expected_total - total, 0
    )

    success = passed == total == expected_total

    report = {
        "timestamp_utc": datetime.now(
            timezone.utc
        ).isoformat(),
        "python_version": sys.version.split()[0],
        "sqlite_version": sqlite3.sqlite_version,
        "checks": CHECKS,
        "passed": passed,
        "failed": total - passed,
        "total": total,
        "evidence": EVIDENCE,
        "status": "PASS" if success else "FAIL",
        "scope": "Phase 1.6 functional preflight"
    }

    report_path = OUTPUT / "environment_qa_report.json"

    report_path.write_text(
        json.dumps(
            report,
            indent=2,
            default=str
        ),
        encoding="utf-8"
    )

    print("\n===== FINAL ENVIRONMENT QA =====")

    for name, passed_check in CHECKS.items():

        print(
            f"{name:<58} | "
            f"{'PASS' if passed_check else 'FAIL'}"
        )

    print("\n===== MCP AND GEMINI EVIDENCE =====")

    print(json.dumps(EVIDENCE, indent=2))

    print("\n===== SUMMARY =====")

    print(f"Passed: {passed}/{total}")
    print(f"Failed: {total - passed}/{total}")

    print(
        "Environment QA:",
        "PASS" if success else "FAIL"
    )

    print("Report:", report_path)

    sys.exit(0 if success else 1)


if __name__ == "__main__":

    if len(sys.argv) == 3 and sys.argv[1] == "--server":

        run_smoke_server(sys.argv[2])

    else:

        main()