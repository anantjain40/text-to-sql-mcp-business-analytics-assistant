# Business Requirements Document — Business Intelligence Copilot
**Version:** 0.1 | **Status:** proposed | **Business:** fictional B2B distribution and retail company

**Problem:** Management depends on analysts and static reports for recurring sales, profit, customer and operational questions; delays and inconsistent metric definitions impede decisions.

**Objective:** Enable authorized business users to ask English questions and obtain accurate, reproducible, database-backed answers, supporting tables, SQL and suitable charts.

**Stakeholders:** Operations, Finance and Sales Managers; Business/Data Analysts; BI Developer; DBA; AI Solutions Engineer.

| ID | Requirement |
|---|---|
| BR-01 | One synthetic CSV, 12,000 unique single-product orders, 23 months; validate and freeze source. |
| BR-02 | SQLite fact orders and customer/product dimensions with PK/FK constraints and reconciled totals. |
| BR-03 | Support sales, margin, rankings, regional and customer trends, discounts, cancellations, returns and time comparisons; clarify ambiguous questions. |
| BR-04 | Genuine official SDK MCP server/client over STDIO; discover and invoke five approved tools. |
| BR-05 | Document 12–15 approved KPI definitions, denominators, time policy and simplified status treatment. |
| BR-06 | Generate dynamic SQLite SQL using one verified zero-cost LLM; validate tool arguments, enforce read-only access, allowlists and limits; reject unsafe requests. |
| BR-07 | Streamlit chat with bounded context, verified numbers, result tables, appropriate charts, SQL and actual MCP trace. |
| BR-08 | Development and held-out benchmark, independent ground truth, security/behavioral tests and latency; report failures honestly. |

**Success criteria:** Verified environment and dependency lock; source/database reconciled; genuine MCP handshake, discovery and invocation; actual LLM-generated SQL and grounded answer; all mandatory safety and integrity checks pass; measure held-out accuracy without claiming perfection; reproducible notebook, executive report and GitHub publication. Quantify potential reporting time savings using transparent scenario assumptions, not claimed realized gains.

**Constraints/limitations:** ₹0 technology budget, five phases, no GPU or external database server. Synthetic data, simplified accounting (returns separately reported), limited supported analytics, human verification for decisions, provider quotas, no production deployment or unrestricted database access.
