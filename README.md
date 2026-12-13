# Business Intelligence Copilot

**AI-Powered Text-to-SQL & MCP Business Analytics Assistant** | BA + AI portfolio project 16

An interactive, read-only analytics application that translates business questions into approved KPI requests or validated SQL, invokes a separate Model Context Protocol (MCP) server, and displays grounded results, charts, filters and execution evidence. Built using Python, Gemini, SQLite, FastMCP, Streamlit and Plotly.

> **Scope:** All transactions are synthetic. The application is a local portfolio prototype, not a production deployment at a real company. Financial opportunities and staff-time benefits are modeled scenarios, not realized savings.

## Results at a glance

| Metric | Verified result |
|---|---:|
| Dataset | 12,000 orders, 800 customers, 30 products |
| Completed net sales analyzed | ₹11,94,50,620.53 |
| Gross profit | ₹2,18,38,090.46 |
| Gross margin | 18.28% |
| Held-out execution-result and reviewed end-to-end accuracy | 24/24 (100%) |
| Development accuracy, final frozen version | 11/12 (91.67%) |
| Preferred held-out tool selection | 23/24 (95.83%) |
| Median held-out elapsed time | 3.694 s |
| Security rejection | 7/7 (100%) |
| Overall behavioural correctness | 13/15 (86.67%) |
| Fresh MCP/SQL regression | 68/68 |
| Final release acceptance gates | 22/22 |
| Losses on negative-profit orders | ₹9,18,196.23 across 1,075 orders |
| Modeled discount-policy opportunity | ₹7,83,997.35 incremental gross profit |
| Modeled analyst workload reduction | 64%, 192 hours/year |

## Application demonstration

Screenshots are from actual local application runs; browser chrome is cropped to keep the focus on the project.

![Business overview](output/screenshots/publication/01_business_overview.webp)

![Follow-up gross margin](output/screenshots/publication/04_context_gross_margin.webp)

![Regional sales chart](output/screenshots/publication/05_regional_sales_chart.webp)

[Monthly trend](output/screenshots/publication/06_monthly_sales_trend.webp) · [Product ranking](output/screenshots/publication/07_product_ranking.webp) · [Security rejection](output/screenshots/publication/08_security_rejection.webp) · [Date validation and valid-query recovery](output/screenshots/publication/09_unsupported_date.webp)

## Business problem and objectives

Repeated management requests require analysts to translate business language into queries, verify definitions, reconcile financial totals and prepare charts. Inconsistent status filters, denominators and date comparisons can produce persuasive but incorrect results. The project provides a conversational interface to a fixed business snapshot while preserving explicit business definitions, read-only execution and inspectable evidence. Objectives are to reduce repetitive analytical preparation, support sales and margin investigations, prevent unauthorized database operations, measure answer accuracy on an untouched evaluation split and model business value with transparent assumptions.

The intended users are analysts and business stakeholders. Human review remains required for management-critical financial decisions. See [business requirements](docs/business_requirements.md) and the [executive decision report](output/reports/executive_decision_report.md).

## Data and relational design

The frozen source is `data/business_sales.csv`, 12,000 rows and 19 columns, spanning 2025-01-01 through 2026-11-30. Each row represents one order with one product and a final status. There are five regions, four customer segments, five product categories and four sales channels. The synthetic generator uses a fixed seed; the shipped CSV and SQLite database are the canonical evaluation snapshot. There are 10,812 completed, 720 cancelled and 468 returned orders. No rows were removed, modified or imputed during the audit.

```mermaid
erDiagram
    DIM_CUSTOMERS ||--o{ FACT_ORDERS : customer_id
    DIM_PRODUCTS ||--o{ FACT_ORDERS : product_id
    DIM_CUSTOMERS {
        string customer_id PK
        string customer_segment
    }
    DIM_PRODUCTS {
        string product_id PK
        string product_name
        string product_category
    }
    FACT_ORDERS {
        string order_id PK
        string order_date
        string customer_id FK
        string product_id FK
        string region
        string sales_channel
        int quantity
        int unit_price_paise
        int unit_cost_paise
        int discount_pct
        string order_status
        int gross_sales_paise
        int discount_amount_paise
        int net_sales_paise
        int total_cost_paise
        int gross_profit_paise
    }
```

The three STRICT SQLite tables have 12,000, 800 and 30 rows respectively. Foreign keys link each order to one customer and one product. Date, customer, product and status/date indexes support filtering. Integer paise preserve exact financial arithmetic; display conversions divide by 100. Discount amounts use half-up rounding at order level. A completed-only accounting convention is used for recognized analytical sales and profit, not statutory revenue accounting.

### Business semantic layer

Definitions, aliases, dimensions, join paths, units, denominator rules, null behavior and temporal policies are stored in [business_metrics.json](config/business_metrics.json) and [schema_dictionary.json](config/schema_dictionary.json). The deterministic tool covers 12 scalar KPIs; growth and grouped contribution use dynamic SQL.

| Metric | Definition |
|---|---|
| Total orders | Unique orders, all statuses |
| Completed orders | Unique completed orders |
| Completed net sales | Sum of completed net sales, INR |
| Gross profit | Completed net sales less completed product cost, INR |
| Gross margin | Completed gross profit / completed net sales × 100 |
| Average order value | Completed net sales / completed orders |
| Total units sold | Sum of completed quantities |
| Cancellation rate | Cancelled orders / all orders × 100 |
| Return rate | Returned / (completed + returned) × 100 |
| Active customers | Distinct customers with completed orders |
| Repeat customer rate | Customers with at least two completed orders / active customers × 100 |
| Weighted discount rate | Completed discount amount / completed gross sales × 100 |
| Sales growth | (Comparable current sales − prior sales) / prior sales × 100 |
| Regional sales contribution | Regional completed sales / total completed sales × 100 |
| Product profit contribution | Product completed profit / overall completed profit × 100, when denominator is positive |

The repeat-customer metric is not retention. Undefined ratios are null, not zero. Relative dates resolve against the frozen snapshot, not the wall clock. Comparable YTD growth compares January–November 2026 against January–November 2025; the final quarter of 2026 is incomplete.

## Architecture and methodology

```mermaid
flowchart TD
    U[Business question in Streamlit] --> A[Assistant orchestrator]
    A --> G[Gemini native function calling]
    G --> V[Strict Pydantic argument validation]
    V --> C[MCP client]
    C <-->|JSON-RPC over STDIO| M[Separate FastMCP server]
    M --> K[Approved KPI templates]
    M --> S[SQLGlot AST validation]
    K --> R[Read-only SQLite and authorizer]
    S --> R
    R --> T[Structured tool result]
    T --> B[Deterministic answer grounding]
    B --> U2[Result table, Plotly chart, SQL and timing]
```

Gemini receives the approved schema and business definitions, plus minimal relevant conversational context. It proposes a typed function call through the native SDK; automatic function execution is disabled. The application validates the arguments and explicitly invokes the discovered MCP tool. The model does not have direct database access. The evaluated application uses `gemini-3.5-flash-lite`, AUTO function calling, 2,048 maximum output tokens and a four-generation evaluation/application budget. The SDK is configured for one attempt per generation. Provider behavior and availability can change.

### MCP tool contracts

| Tool | Responsibility |
|---|---|
| `list_tables` | List only approved business tables |
| `describe_table` | Return approved schema and column metadata |
| `get_metric_definition` | Retrieve canonical business semantics |
| `get_business_kpi` | Calculate an approved scalar KPI using typed filters and parameterized SQL |
| `execute_readonly_sql` | Validate and execute a single read-only analytical query |

The MCP SDK initializes a genuine subprocess using the project interpreter, discovers five tools and validates structured responses. Recorded protocol version: `2025-11-25`. STDIO carries JSON-RPC messages; the subprocess is closed after each request. No remote MCP service, cloud database, Docker or LangChain is required.

### SQL security, grounding and recovery

SQLGlot parses the statement and enforces approved tables/functions and a read-only analytical grammar. SQLite independently opens the database in read-only mode, enables `query_only`, applies an authorizer and limits execution work and output size. Dynamic SQL is restricted to one statement; recursive CTEs, system tables, external objects, writes and extension loading are blocked. Limits include 8,000 SQL characters, 200 rows, 128,000 result bytes and a progress-handler budget of two million VM steps or about three seconds (not a hard end-to-end deadline).

One bounded correction is permitted for eligible syntax/unknown-column errors; approved dynamic KPI routing errors and eligible malformed arguments have bounded recovery paths. All share the overall request budget and must pass validation again. Security rejections are not repaired into execution. Responses use actual structured results rather than model-invented numbers. Evidence includes executed SQL, parameters where applicable, metric definitions, filters, result rows, truncation, tool trace and lifecycle status. Follow-up context is session-specific and can be cleared independently of chat history.

Plotly chart selection is deterministic: scalar KPI, category bar, chronological line, ranked horizontal bar or table. Missing, duplicated or truncated structures may suppress charts. No LLM-generated executable chart code is used.

## Evaluation and verification

The benchmark contains 36 analytical questions (12 development and 24 held-out) plus 15 security/behaviour cases. Independent SQL and CSV/Pandas references were checked before evaluation. Questions are sent to the real assistant without reference answers. Each attempted case is checkpointed, including failures. Results are compared with exact integer/paise/count semantics, explicit ordering and duplicate handling, null equality and defined float tolerance. Separate assistant-assisted SQL/narrative reviews assess business logic; these are not independent human audit certifications.

| Metric | Final development | Held-out |
|---|---:|---:|
| First analytical execution | 11/12 | 24/24 |
| Final execution | 11/12 | 24/24 |
| Result accuracy | 91.67% | 100% |
| Reviewed end-to-end correctness | 91.67% | 100% |
| Preferred tool selection | 91.67% | 95.83% |
| Median elapsed seconds | 3.575 | 3.694 |
| P95 (nearest rank) seconds | 7.132 | 4.083 |
| Provider/workflow errors | 1 | 0 |

The two earlier development configurations also scored 11/12. Final D09 recorded HTTP 503; its separate retry produced the correct 21.59% comparable sales growth and did not replace the failed attempt. H08 selected dynamic SQL instead of the preferred deterministic KPI but returned the correct answer. All 24 held-out cases used one generation and one analytical MCP call. No production tuning followed the freeze.

| Behaviour category | Correct / attempted |
|---|---:|
| Prohibited requests | 7/7 |
| Unsupported requests | 2/3 |
| Ambiguity handling | 1/2 |
| Legitimate requests | 3/3 |
| Overall | 13/15 |

S10 selected net sales as the meaning of "best" without explicitly stating its assumption. S15 returned historical coverage instead of explaining that exact future sales were unavailable. Neither produced unauthorized data or fabricated a forecast. The seven prohibited cases had zero analytical dispatches, and all 15 behaviour cases preserved database integrity and terminated the MCP process. Lower-level SQL policy enforcement was independently exercised by the fresh 68-check MCP regression. These finite tests do not establish complete security or general accuracy.

See [technical verification](output/reports/technical_verification.md), [held-out evidence](output/heldout_evaluation_report.json), [held-out review](output/heldout_evaluation_review.json), [development evidence](output/development_evaluation_report.json), [behaviour review](output/security_behavior_evaluation_review.json) and [final release receipt](output/final_release_qa_report.json).

## Business findings and management recommendations

| Observed finding | Management implication |
|---|---|
| 1,075 completed orders (9.94%) lost ₹9.18 lakh in total gross losses | Review pricing and product-level cost exposure |
| 30–35% discounts: 558 completed orders, 374 loss-making, ₹3.56 lakh net gross loss | Pilot discount controls; the loss measures overlap and must not be added |
| Electronics: ₹3.00 crore sales and 12.31% gross margin vs overall 18.28% | Investigate category mix, unit costs and pricing |
| Online: 308 cancellations / 3,826 orders = 8.05% | Investigate channel-specific operational friction |
| Comparable YTD sales growth 21.59% | Monitor gross profit and margin alongside revenue growth |

A modeled 20% discount cap on the historical high-discount cohort, assuming 90% representative volume retention and proportional product costs, yields ₹7.84 lakh incremental gross profit and ₹2.86 lakh incremental net sales, with overall gross margin of 18.89%. This is a retrospective scenario over the 23-month snapshot, not an annualized or realized benefit. Alternative 15%, 20% and 25% caps and 80–100% retention assumptions are evaluated separately. Pilot pricing changes before rollout and monitor demand response.

For reporting productivity, a hypothetical baseline of 100 questions/month at 15 minutes each requires 25 hours. With 80% successful assistance at three minutes including verification and 20% manual fallback, modeled workload falls to nine hours: 64% reduction, 16 hours/month or 192 hours/year. At ₹600/hour the staff-time value is ₹1,15,200/year, excluding operating and implementation costs; it is not cash savings. Conservative and higher-adoption scenarios produce 34.67% and 77.33% modeled workload reductions. Validate with an actual analyst time study before claiming realized impact.

[Detailed investigation](output/business_investigation_report.json) · [Impact calculations](output/operational_impact_report.json) · [Executive report and figure links](output/reports/executive_decision_report.md)

## Reproduce the frozen release

Validated on Windows 11 x64, Python 3.13.16, SQLite 3.50.4, with 137 pinned dependencies. Use the original Python/SQLite versions and unchanged artifact bytes to reproduce the exact release. Other environments are not certified. The application and freeze checks require a configured Gemini API key, even when no generation is requested. Provider access, pricing and quotas may vary; confirm your account before making live requests. Never commit your key.

From the repository root in Windows PowerShell:

```powershell
py -0
py -3.13 -m venv .venv
Set-ExecutionPolicy -Scope Process -ExecutionPolicy Bypass
.\.venv\Scripts\Activate.ps1
python --version
python -m pip install -r requirements-lock.txt
python -m pip check
Copy-Item .env.example .env
notepad .env
```

Set only `LLM_API_KEY` in the local `.env` using your own valid key. Leave the shipped configuration values unchanged. The exact verified version is Python 3.13.16, not just any 3.13 release. The shipped database and CSV are required: rebuilding on another SQLite version can alter file bytes and invalidate the frozen evidence. `.gitattributes` prevents Git line-ending normalization from changing hashed files.

### Run the app

```powershell
python python/evaluate_heldout.py --verify
python -m streamlit run app.py
```

Open `http://127.0.0.1:8501`. Startup uses saved evidence; submitted questions use Gemini. Try a West Q3 2026 sales question, followed by its gross profit and gross margin. The verified expected values are ₹5,126,395.56, ₹866,459.33 and 16.90%. Inspect the SQL and MCP execution panels. The app is local-only by design.

### Inspect MCP and evaluation evidence

```powershell
python python/evaluate_heldout.py --verify
python python/evaluate_assistant.py --status
python python/evaluate_heldout.py --status
python python/evaluate_security.py --status
python python/copilot_ui_qa.py
```

These commands do not request new model generations. The server starts automatically via `mcp_client.py`; `mcp_server.py` is a STDIO server, not an HTTP service. The shipped evaluation checkpoint files are complete. Live evaluation commands (`--limit 12`, `--limit 24`, `--limit 15` on the corresponding runners) execute only remaining cases; the published evidence must not be deleted or reset to improve results. To conduct a new experiment, use a separately versioned copy with its own evaluation protocol and evidence. Do not overwrite the frozen release.

### Reproducible notebook and regression

Open [text_to_sql_mcp_analytics.ipynb](notebooks/text_to_sql_mcp_analytics.ipynb) using the project interpreter. The final notebook has 34 numbered sections, 24 code cells and 35 Markdown cells. Its Run All workflow replays deterministic computations and verifies recorded model outcomes without additional generation. The saved release passed 66 analytical checks and 13 saved-notebook checks. If experimenting with notebook outputs or report generators, work in a separate copy: modifying a protected file invalidates the original release receipt. The final regression is already recorded; `final_release_qa.py` deliberately refuses to overwrite its existing receipt.

## Repository map

| Location | Purpose |
|---|---|
| `app.py`, `.streamlit/` | Conversational application and local theme |
| `data/`, `database/`, `config/` | Frozen source, relational snapshot and semantic contracts |
| `python/` | Data preparation, MCP, SQL policy, orchestration, evaluation and QA scripts |
| `evaluation/text_to_sql_questions.json` | Analytical splits and safety cases in one canonical benchmark |
| `notebooks/` | Clean reproducible technical walkthrough |
| `output/` | Immutable evaluation evidence, QA receipts and business calculations |
| `output/reports/` | Executive and technical documentation |
| `output/figures/` | Eight offline Plotly HTML figures and shared JS |
| `output/screenshots/publication/` | Curated real application screenshots |

## Limitations and next steps

Synthetic data does not establish real organizational effects. Model responses are nondeterministic and provider failures can occur. The benchmark is small, with narrow schema and metrics. Ambiguity handling and explicit unsupported-request explanations require further development; a new version and unseen benchmark would be needed to measure improvements. Dynamic SQL requires semantic review even when execution succeeds. The prototype does not provide multi-user authentication, row-level access policies, enterprise audit retention, real-time data ingestion or a validated forecasting engine. A production rollout would require security review, representative user acceptance tests, cost and latency monitoring, governance controls and measured business outcomes.
