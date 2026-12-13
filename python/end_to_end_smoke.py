import asyncio
import traceback
import re
import hashlib
import json
import os
import sqlite3
import sys
import tempfile
import time

from contextlib import closing
from datetime import datetime, timezone
from pathlib import Path

import psutil

from dotenv import dotenv_values
from pydantic import BaseModel, ConfigDict, Field

from google import genai
from google.genai import types

from mcp import ClientSession, StdioServerParameters
from mcp.client.stdio import stdio_client

from environment_qa import (
    SmokeSQLResult,
    validate_smoke_sql
)


ROOT = Path(__file__).resolve().parents[1]
OUTPUT = ROOT / "output"

QUESTION = "What are the total sales?"

TOOL_NAME = "execute_readonly_sql"

CASES = {
    "A": [100, 200],
    "B": [175, 325]
}

CHECK_NAMES = [
    "Temporary database created",
    "MCP initialization",
    "MCP tool and schema discovered",
    "Gemini native function call",
    "Tool arguments and SQL validated",
    "Genuine MCP SQL execution",
    "Numerical result independently verified",
    "Gemini final answer grounded",
    "MCP subprocess terminated",
    "Database integrity preserved"
]


# ==========================================
# 1. STRUCTURED TOOL ARGUMENTS
# ==========================================

class SQLArguments(BaseModel):

    model_config = ConfigDict(
        extra="forbid",
        strict=True
    )

    query: str = Field(
        min_length=1,
        max_length=2000
    )


def require(condition, message):

    if not condition:
        raise AssertionError(message)


def nested_error_details(exc):

    secret = (
        dotenv_values(ROOT / ".env").get("LLM_API_KEY")
        or ""
    )

    def redact(text):

        text = str(text)

        if secret:
            text = text.replace(secret, "[REDACTED]")

        text = re.sub(
            r"AIza[A-Za-z0-9_-]{20,}",
            "[REDACTED]",
            text
        )

        text = re.sub(
            r"(?i)([?&]key=)[^&\\s]+",
            r"\\1[REDACTED]",
            text
        )

        return text[:1500]

    details = []

    def visit(error):

        if isinstance(error, BaseExceptionGroup):

            for child in error.exceptions:
                visit(child)

            return

        frames = traceback.extract_tb(
            error.__traceback__
        )

        details.append({
            "type": type(error).__name__,
            "code": getattr(error, "code", None),
            "status": getattr(error, "status", None),
            "message": redact(str(error)),
            "frames": [
                {
                    "file": Path(frame.filename).name,
                    "line": frame.lineno,
                    "function": frame.name
                }
                for frame in frames[-6:]
            ]
        })

    visit(exc)

    return details


def file_hash(path):

    return hashlib.sha256(
        path.read_bytes()
    ).hexdigest()


# ==========================================
# 2. TEMPORARY DATABASE
# ==========================================

def create_database(path, values):

    with closing(sqlite3.connect(path)) as conn:

        conn.execute(
            """
            CREATE TABLE sales (
                product_id INTEGER PRIMARY KEY,
                product TEXT NOT NULL,
                sales INTEGER NOT NULL
            )
            """
        )

        conn.executemany(
            "INSERT INTO sales VALUES (?, ?, ?)",
            [
                (1, "Product A", values[0]),
                (2, "Product B", values[1])
            ]
        )

        conn.commit()

        columns = conn.execute(
            "PRAGMA table_info(sales)"
        ).fetchall()

    schema = "sales (" + ", ".join(
        f"{row[1]} {row[2]}"
        for row in columns
    ) + ")"

    return schema


# ==========================================
# 3. END-TO-END WORKFLOW
# ==========================================

async def run_case(
    case_name,
    values,
    database_path,
    client,
    model
):

    checks = {
        name: "NOT_RUN"
        for name in CHECK_NAMES
    }

    evidence = {
        "case": case_name,
        "question": QUESTION
    }

    stage = None
    started = time.perf_counter()

    def begin(name):

        nonlocal stage

        stage = name

    def passed():

        checks[stage] = "PASS"

        print(f"{stage:<48} | PASS")

    print(f"\n===== TEST CASE {case_name} =====")

    try:

        begin("Temporary database created")

        schema = create_database(
            database_path,
            values
        )

        original_hash = file_hash(database_path)

        expected = sum(values)

        evidence["schema"] = schema
        evidence["expected_result"] = expected

        passed()

        parameters = StdioServerParameters(
            command=sys.executable,
            args=[
                str(ROOT / "python/environment_qa.py"),
                "--server",
                str(database_path)
            ]
        )

        async with stdio_client(parameters) as (
            read,
            write
        ):

            async with ClientSession(
                read,
                write
            ) as session:

                begin("MCP initialization")

                initialization = await session.initialize()

                evidence["protocol_version"] = (
                    initialization.protocolVersion
                )

                passed()

                # --------------------------
                # Discover the genuine tool
                # --------------------------

                begin("MCP tool and schema discovered")

                discovered = await session.list_tools()

                available = {
                    tool.name: tool
                    for tool in discovered.tools
                }

                require(
                    TOOL_NAME in available,
                    "Required tool unavailable"
                )

                mcp_tool = available[TOOL_NAME]

                input_schema = mcp_tool.inputSchema

                require(
                    input_schema["properties"]["query"]["type"]
                    == "string",
                    "Unexpected query parameter type"
                )

                require(
                    "query" in input_schema["required"],
                    "Query parameter must be required"
                )

                evidence["discovered_tools"] = list(
                    available.keys()
                )

                evidence["mcp_input_schema"] = input_schema

                declaration = types.FunctionDeclaration(
                    name=mcp_tool.name,
                    description=mcp_tool.description,
                    parameters_json_schema={
                        "type": "object",
                        "properties": {
                            "query": {
                                "type": "string",
                                "description":
                                    "A single SQLite SELECT query"
                            }
                        },
                        "required": ["query"]
                    }
                )

                gemini_tool = types.Tool(
                    function_declarations=[
                        declaration
                    ]
                )

                passed()

                # --------------------------
                # Native Gemini function call
                # --------------------------

                begin("Gemini native function call")

                system_instruction = (
                    "You are a business analytics assistant. "
                    "Use SQLite syntax. "
                    "Generate one SQL query that answers the "
                    "question using the supplied schema. "
                    "Total sales means the sum of the sales "
                    "column across all records. "
                    "Never invent database values. "
                    "Use the available read-only SQL tool. "
                    "After receiving the actual tool result, "
                    "answer in one plain sentence using this "
                    "format: Total sales are NUMBER."
                )

                user_content = types.Content(
                    role="user",
                    parts=[
                        types.Part.from_text(
                            text=(
                                f"Database schema: {schema}\n"
                                f"Question: {QUESTION}"
                            )
                        )
                    ]
                )

                request_started = time.perf_counter()

                first_response = (
                    await asyncio.to_thread(
                        client.models.generate_content,
                        model=model,
                        contents=[user_content],
                        config=types.GenerateContentConfig(
                            system_instruction=system_instruction,
                            tools=[gemini_tool],
                            automatic_function_calling=(
                                types.AutomaticFunctionCallingConfig(
                                    disable=True
                                )
                            ),
                            tool_config=types.ToolConfig(
                                function_calling_config=(
                                    types.FunctionCallingConfig(
                                        mode="ANY",
                                        allowed_function_names=[
                                            TOOL_NAME
                                        ]
                                    )
                                )
                            ),
                            max_output_tokens=1024
                        )
                    )
                )

                evidence["sql_generation_seconds"] = round(
                    time.perf_counter() - request_started,
                    3
                )

                calls = first_response.function_calls or []

                require(
                    len(calls) == 1,
                    "Exactly one function call required"
                )

                call = calls[0]

                require(
                    call.name == TOOL_NAME,
                    "Unauthorized function request"
                )

                evidence["requested_tool"] = call.name

                passed()

                # --------------------------
                # Validate generated arguments
                # --------------------------

                begin("Tool arguments and SQL validated")

                arguments = SQLArguments.model_validate(
                    call.args or {}
                )

                generated_sql = validate_smoke_sql(
                    arguments.query
                )

                evidence["generated_sql"] = generated_sql

                print("Gemini-generated SQL:")
                print(generated_sql)

                passed()

                # --------------------------
                # Genuine MCP execution
                # --------------------------

                begin("Genuine MCP SQL execution")

                query_started = time.perf_counter()

                result = await session.call_tool(
                    TOOL_NAME,
                    arguments={
                        "query": generated_sql
                    }
                )

                evidence["mcp_roundtrip_seconds"] = round(
                    time.perf_counter() - query_started,
                    3
                )

                require(
                    not result.isError,
                    "MCP returned a tool error"
                )

                payload = SmokeSQLResult.model_validate(
                    result.structuredContent
                )

                require(
                    payload.server_pid != os.getpid(),
                    "Independent MCP process required"
                )

                evidence["server_pid"] = payload.server_pid
                evidence["database_result"] = payload.rows
                evidence["result_columns"] = payload.columns

                print("Actual MCP result:", payload.rows)

                passed()

                # --------------------------
                # Independent numerical QA
                # --------------------------

                begin("Numerical result independently verified")

                require(
                    len(payload.columns) == 1,
                    "Expected one result column"
                )

                require(
                    payload.rows == [[expected]],
                    "Database result differs from reference"
                )

                passed()

                # --------------------------
                # Return tool result to Gemini
                # --------------------------

                begin("Gemini final answer grounded")

                tool_response = types.Part.from_function_response(
                    name=call.name,
                    response={
                        "columns": payload.columns,
                        "rows": payload.rows
                    }
                )

                if getattr(call, "id", None):

                    tool_response.function_response.id = (
                        call.id
                    )

                tool_content = types.Content(
                    role="user",
                    parts=[tool_response]
                )

                # Preserve the original model content,
                # including provider-required metadata.

                history = [
                    user_content,
                    first_response.candidates[0].content,
                    tool_content
                ]

                answer_started = time.perf_counter()

                final_response = (
                    await asyncio.to_thread(
                        client.models.generate_content,
                        model=model,
                        contents=history,
                        config=types.GenerateContentConfig(
                            system_instruction=system_instruction,
                            tools=[gemini_tool],
                            automatic_function_calling=(
                                types.AutomaticFunctionCallingConfig(
                                    disable=True
                                )
                            ),
                            tool_config=types.ToolConfig(
                                function_calling_config=(
                                    types.FunctionCallingConfig(
                                        mode="NONE"
                                    )
                                )
                            ),
                            max_output_tokens=1024
                        )
                    )
                )

                evidence["answer_generation_seconds"] = round(
                    time.perf_counter() - answer_started,
                    3
                )

                require(
                    not final_response.function_calls,
                    "Unexpected additional function call"
                )

                answer = (
                    final_response.text or ""
                ).strip()

                evidence["gemini_answer"] = answer

                verified_answer = (
                    f"Total sales are {expected}."
                )

                require(
                    answer == verified_answer,
                    "Gemini answer failed grounding or format QA"
                )

                print("Gemini answer:", answer)

                passed()

        # --------------------------
        # Subprocess cleanup
        # --------------------------

        begin("MCP subprocess terminated")

        for _ in range(50):

            if not psutil.pid_exists(
                payload.server_pid
            ):
                break

            await asyncio.sleep(0.1)

        require(
            not psutil.pid_exists(
                payload.server_pid
            ),
            "MCP server process remains active"
        )

        passed()

        # --------------------------
        # Database integrity
        # --------------------------

        begin("Database integrity preserved")

        final_hash = file_hash(database_path)

        require(
            original_hash == final_hash,
            "Temporary database was modified"
        )

        evidence["database_sha256_before"] = (
            original_hash
        )

        evidence["database_sha256_after"] = (
            final_hash
        )

        passed()

    except Exception as exc:

        if stage is not None:

            checks[stage] = "FAIL"

        evidence["failed_stage"] = stage
        evidence["error_type"] = type(exc).__name__
        evidence["error_code"] = getattr(
            exc,
            "code",
            None
        )

        print("Failed stage:", stage)
        print("Error type:", type(exc).__name__)
        print("Error code:", evidence["error_code"])

        evidence["nested_errors"] = (
            nested_error_details(exc)
        )

        print("\\n===== UNDERLYING ERROR DETAILS =====")

        print(
            json.dumps(
                evidence["nested_errors"],
                indent=2,
                default=str
            )
        )

    evidence["total_latency_seconds"] = round(
        time.perf_counter() - started,
        3
    )

    success = all(
        status == "PASS"
        for status in checks.values()
    )

    return {
        "checks": checks,
        "evidence": evidence,
        "status": "PASS" if success else "FAIL"
    }


# ==========================================
# 4. CONSOLIDATED QA
# ==========================================

async def main():

    environment_report = json.loads(
        (
            OUTPUT / "environment_qa_report.json"
        ).read_text(encoding="utf-8")
    )

    require(
        environment_report["status"] == "PASS"
        and environment_report["passed"] == 40
        and environment_report["total"] == 40,
        "Environment QA must pass first"
    )

    config = dotenv_values(ROOT / ".env")

    model = config.get("LLM_MODEL")
    api_key = config.get("LLM_API_KEY")

    require(
        bool(api_key) and bool(model),
        "Gemini configuration is incomplete"
    )

    print("===== PROJECT 16: END-TO-END QA =====")

    print("Model:", model)
    print("Environment QA: 40/40 PASS")

    client = genai.Client(
        api_key=api_key,
        vertexai=False,
        http_options=types.HttpOptions(
            timeout=30000,
            retry_options=types.HttpRetryOptions(
                attempts=1
            )
        )
    )

    results = {}

    try:

        with tempfile.TemporaryDirectory() as temp:

            directory = Path(temp)

            for case_name, values in CASES.items():

                results[case_name] = await run_case(
                    case_name=case_name,
                    values=values,
                    database_path=(
                        directory / f"case_{case_name}.db"
                    ),
                    client=client,
                    model=model
                )

                if results[case_name]["status"] != "PASS":

                    print(
                        "Stopping further API calls "
                        "after unsuccessful case."
                    )

                    break

    finally:

        client.close()

    for case_name in CASES:

        if case_name not in results:

            results[case_name] = {
                "checks": {
                    name: "NOT_RUN"
                    for name in CHECK_NAMES
                },
                "evidence": {
                    "case": case_name
                },
                "status": "NOT_RUN"
            }

    total = len(CASES) * len(CHECK_NAMES)

    passed_count = sum(
        status == "PASS"
        for case in results.values()
        for status in case["checks"].values()
    )

    failed_count = sum(
        status == "FAIL"
        for case in results.values()
        for status in case["checks"].values()
    )

    not_run_count = total - passed_count - failed_count

    success = passed_count == total

    report = {
        "timestamp_utc": datetime.now(
            timezone.utc
        ).isoformat(),
        "model": model,
        "transport": "stdio",
        "native_function_calling": True,
        "cases": results,
        "total": total,
        "passed": passed_count,
        "failed": failed_count,
        "not_run": not_run_count,
        "status": "PASS" if success else "FAIL"
    }

    report_path = OUTPUT / "end_to_end_smoke_report.json"

    report_path.write_text(
        json.dumps(
            report,
            indent=2,
            default=str
        ),
        encoding="utf-8"
    )

    print("\n===== FINAL END-TO-END QA =====")

    for case_name, result in results.items():

        print(
            f"\nTEST CASE {case_name}: "
            f"{result['status']}"
        )

        print(
            json.dumps(
                result["evidence"],
                indent=2,
                default=str
            )
        )

    print("\n===== SUMMARY =====")

    print(f"Passed: {passed_count}/{total}")
    print(f"Failed: {failed_count}/{total}")
    print(f"Not executed: {not_run_count}/{total}")

    print(
        "END-TO-END QA:",
        "PASS" if success else "FAIL"
    )

    print("Report:", report_path)

    return 0 if success else 1


if __name__ == "__main__":

    sys.exit(asyncio.run(main()))