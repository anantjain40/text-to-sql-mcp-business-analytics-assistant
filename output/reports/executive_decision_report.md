# Executive decision report — Business Intelligence Copilot

**Project 16 | Synthetic business case | Frozen snapshot: 30 November 2026**

Evidence classes: **Observed** = calculated from synthetic transactions; **Measured** = recorded application/benchmark outcomes; **Modeled** = counterfactual or hypothetical scenario. No real-company deployment or realized savings are claimed.

## 1. Executive summary

The business problem is repeated manual extraction and interpretation of sales, profit and operational KPIs. The prototype translates natural-language requests into approved KPI calls or read-only SQL, invokes a separate MCP server, and presents verified database results with SQL, filters, timing and chart evidence in Streamlit. The data comprises 12,000 synthetic orders, 800 customers, 30 products, five regions and 23 months from January 2025 to November 2026. One row represents one order with one product and a final status. Completed orders alone contribute to recognized analytical financials; this is not statutory accounting.

| Observed KPI | Value |
| --- | --- |
| Net sales | ₹119,450,620.53 |
| Gross profit | ₹21,838,090.46 |
| Gross margin | 18.28% |
| Completed orders | 10812 |
| Cancelled orders | 720 |
| Returned orders | 468 |
| Loss-making orders | 1075 |
| Gross losses on negative-profit orders | ₹918,196.23 |
| Weighted discount | 10.77% |
| Cancellation rate | 6.00% |
| Return rate | 4.15% |

The frozen assistant achieved 24/24 held-out correct results, with reviewed semantic and numerical correctness, 3.694-second median case latency, and seven of seven prohibited requests rejected. Behavioural accuracy was 13/15; ambiguity and unsupported forecasting remain limitations. Development accuracy remains 11/12 despite a separately successful retry. A bounded pricing pilot and controlled reporting time study are the recommended next actions.

## 2. Business performance analysis

Gross profit = completed net sales less product costs; gross margin = aggregate gross profit / aggregate net sales. Weighted discount = aggregate discount / gross sales. Cancellation denominator is all orders; return denominator is completed plus returned. Loss amount sums the absolute negative profit of individual completed orders and is already included in net gross profit.

### Regional performance

| Group | Completed | Net sales | Gross profit | Margin | Loss orders | Loss amount |
| --- | --- | --- | --- | --- | --- | --- |
| Central | 1540 | ₹17,003,533.56 | ₹3,113,937.09 | 18.31% | 137 | ₹128,537.19 |
| East | 1459 | ₹16,477,537.96 | ₹3,144,897.64 | 19.09% | 131 | ₹117,450.44 |
| North | 2360 | ₹26,306,778.53 | ₹4,737,872.12 | 18.01% | 224 | ₹190,559.19 |
| South | 2529 | ₹27,581,906.05 | ₹4,999,390.13 | 18.13% | 271 | ₹209,828.90 |
| West | 2924 | ₹32,080,864.43 | ₹5,841,993.48 | 18.21% | 312 | ₹271,820.51 |

### Category performance

| Group | Completed | Net sales | Gross profit | Margin | Loss orders | Loss amount |
| --- | --- | --- | --- | --- | --- | --- |
| Electronics | 2122 | ₹29,987,094.33 | ₹3,692,806.66 | 12.31% | 352 | ₹340,394.88 |
| Home and Kitchen | 2160 | ₹26,764,142.25 | ₹5,210,276.43 | 19.47% | 229 | ₹237,729.74 |
| Industrial Supplies | 2155 | ₹13,480,543.52 | ₹3,053,463.85 | 22.65% | 91 | ₹62,212.95 |
| Office Supplies | 2216 | ₹25,949,976.94 | ₹5,585,104.67 | 21.52% | 165 | ₹112,782.56 |
| Personal Care | 2159 | ₹23,268,863.49 | ₹4,296,438.85 | 18.46% | 238 | ₹165,076.10 |

### Customer segment performance

| Group | Completed | Net sales | Gross profit | Margin | Loss orders | Loss amount |
| --- | --- | --- | --- | --- | --- | --- |
| Corporate | 1677 | ₹25,583,851.85 | ₹4,657,991.99 | 18.21% | 163 | ₹160,921.18 |
| Retail | 4083 | ₹16,898,707.43 | ₹3,168,223.67 | 18.75% | 406 | ₹126,435.99 |
| Small Business | 2767 | ₹41,716,705.21 | ₹7,574,255.82 | 18.16% | 265 | ₹340,023.07 |
| Wholesale | 2285 | ₹35,251,356.04 | ₹6,437,618.98 | 18.26% | 241 | ₹290,815.99 |

### Channel performance

| Group | Completed | Net sales | Gross profit | Margin | Loss orders | Loss amount |
| --- | --- | --- | --- | --- | --- | --- |
| Direct Sales | 2390 | ₹26,581,840.92 | ₹4,883,001.13 | 18.37% | 264 | ₹224,921.72 |
| Distributor | 3105 | ₹33,805,896.55 | ₹5,992,889.77 | 17.73% | 284 | ₹253,875.95 |
| Online | 3362 | ₹37,350,455.49 | ₹6,990,790.10 | 18.72% | 326 | ₹258,021.41 |
| Retail Store | 1955 | ₹21,712,427.57 | ₹3,971,409.46 | 18.29% | 201 | ₹181,377.15 |

### Discount bands

| Group | Completed | Net sales | Gross profit | Margin | Loss orders | Loss amount |
| --- | --- | --- | --- | --- | --- | --- |
| 0 | 2154 | ₹26,573,864.40 | ₹7,139,850.87 | 26.87% | 0 | ₹0.00 |
| 5 | 2088 | ₹24,976,546.34 | ₹5,774,250.59 | 23.12% | 3 | ₹218.14 |
| 10 | 2672 | ₹29,618,842.22 | ₹5,673,661.10 | 19.16% | 48 | ₹14,436.11 |
| 15 | 1652 | ₹17,090,980.29 | ₹2,427,431.89 | 14.20% | 161 | ₹61,722.96 |
| 20 | 1122 | ₹11,134,219.44 | ₹1,064,273.07 | 9.56% | 244 | ₹134,094.54 |
| 25 | 566 | ₹5,430,196.77 | ₹114,293.10 | 2.10% | 245 | ₹204,372.49 |
| 30 | 316 | ₹2,683,847.44 | ₹-93,971.60 | -3.50% | 192 | ₹205,860.43 |
| 35 | 242 | ₹1,942,123.63 | ₹-261,698.56 | -13.47% | 182 | ₹297,491.56 |

### Quarterly trends

| Group | Completed | Net sales | Gross profit | Margin | Loss orders | Loss amount |
| --- | --- | --- | --- | --- | --- | --- |
| 2025-Q1 | 1119 | ₹11,580,146.40 | ₹2,102,161.59 | 18.15% | 118 | ₹100,120.00 |
| 2025-Q2 | 1220 | ₹13,699,961.03 | ₹2,604,285.99 | 19.01% | 127 | ₹112,196.91 |
| 2025-Q3 | 1313 | ₹14,130,481.28 | ₹2,575,153.34 | 18.22% | 132 | ₹110,860.27 |
| 2025-Q4 | 1621 | ₹17,909,854.07 | ₹3,262,220.31 | 18.21% | 162 | ₹158,108.48 |
| 2026-Q1 | 1374 | ₹15,817,716.66 | ₹2,838,761.97 | 17.95% | 135 | ₹102,945.42 |
| 2026-Q2 | 1366 | ₹15,018,025.00 | ₹2,803,793.50 | 18.67% | 128 | ₹102,978.53 |
| 2026-Q3 | 1539 | ₹17,483,082.27 | ₹3,040,327.29 | 17.39% | 149 | ₹121,415.19 |
| 2026-Q4 | 1260 | ₹13,811,353.82 | ₹2,611,386.47 | 18.91% | 124 | ₹109,571.43 |

2026-Q4 contains October and November only; it must not be compared directly with complete quarters.

### Products — top five by completed sales

| Group | Completed | Net sales | Gross profit | Margin | Loss orders | Loss amount |
| --- | --- | --- | --- | --- | --- | --- |
| P002 | 359 | ₹7,481,355.56 | ₹1,081,684.35 | 14.46% | 45 | ₹61,226.08 |
| P014 | 375 | ₹6,772,696.06 | ₹928,096.30 | 13.70% | 45 | ₹77,005.89 |
| P019 | 328 | ₹6,754,167.72 | ₹1,619,975.74 | 23.98% | 9 | ₹10,144.97 |
| P018 | 369 | ₹6,338,950.97 | ₹563,555.47 | 8.89% | 80 | ₹115,183.54 |
| P001 | 357 | ₹6,193,881.82 | ₹592,728.71 | 9.57% | 82 | ₹96,155.58 |

### Products — five lowest gross margins

| Group | Completed | Net sales | Gross profit | Margin | Loss orders | Loss amount |
| --- | --- | --- | --- | --- | --- | --- |
| P003 | 359 | ₹3,802,365.90 | ₹269,730.01 | 7.09% | 93 | ₹70,152.17 |
| P024 | 334 | ₹4,269,761.49 | ₹354,285.88 | 8.30% | 68 | ₹83,665.60 |
| P023 | 384 | ₹1,978,313.17 | ₹171,721.75 | 8.68% | 87 | ₹34,563.82 |
| P018 | 369 | ₹6,338,950.97 | ₹563,555.47 | 8.89% | 80 | ₹115,183.54 |
| P001 | 357 | ₹6,193,881.82 | ₹592,728.71 | 9.57% | 82 | ₹96,155.58 |

### Monthly trends

| Group | Completed | Net sales | Gross profit | Margin | Loss orders | Loss amount |
| --- | --- | --- | --- | --- | --- | --- |
| 2025-01 | 387 | ₹3,884,678.63 | ₹738,837.31 | 19.02% | 44 | ₹31,681.91 |
| 2025-02 | 320 | ₹3,280,558.16 | ₹574,463.11 | 17.51% | 37 | ₹37,226.76 |
| 2025-03 | 412 | ₹4,414,909.61 | ₹788,861.17 | 17.87% | 37 | ₹31,211.33 |
| 2025-04 | 392 | ₹4,438,643.93 | ₹815,483.60 | 18.37% | 44 | ₹37,625.17 |
| 2025-05 | 426 | ₹4,761,326.53 | ₹904,472.23 | 19.00% | 47 | ₹44,348.71 |
| 2025-06 | 402 | ₹4,499,990.57 | ₹884,330.16 | 19.65% | 36 | ₹30,223.03 |
| 2025-07 | 374 | ₹3,974,834.41 | ₹753,966.87 | 18.97% | 38 | ₹35,202.73 |
| 2025-08 | 404 | ₹4,616,471.20 | ₹837,689.23 | 18.15% | 45 | ₹36,710.67 |
| 2025-09 | 535 | ₹5,539,175.67 | ₹983,497.24 | 17.76% | 49 | ₹38,946.87 |
| 2025-10 | 502 | ₹5,339,572.98 | ₹962,926.20 | 18.03% | 53 | ₹46,058.22 |
| 2025-11 | 570 | ₹6,350,016.10 | ₹1,124,425.30 | 17.71% | 55 | ₹59,031.21 |
| 2025-12 | 549 | ₹6,220,264.99 | ₹1,174,868.81 | 18.89% | 54 | ₹53,019.05 |
| 2026-01 | 476 | ₹5,242,132.83 | ₹871,297.17 | 16.62% | 52 | ₹44,238.26 |
| 2026-02 | 419 | ₹5,149,290.22 | ₹915,762.73 | 17.78% | 38 | ₹34,148.09 |
| 2026-03 | 479 | ₹5,426,293.61 | ₹1,051,702.07 | 19.38% | 45 | ₹24,559.07 |
| 2026-04 | 450 | ₹4,718,996.16 | ₹900,573.42 | 19.08% | 34 | ₹27,902.42 |
| 2026-05 | 466 | ₹5,096,594.03 | ₹942,736.59 | 18.50% | 49 | ₹38,222.67 |
| 2026-06 | 450 | ₹5,202,434.81 | ₹960,483.49 | 18.46% | 45 | ₹36,853.44 |
| 2026-07 | 488 | ₹5,290,441.60 | ₹930,269.24 | 17.58% | 42 | ₹28,540.28 |
| 2026-08 | 457 | ₹5,522,879.63 | ₹917,332.70 | 16.61% | 40 | ₹43,480.55 |
| 2026-09 | 594 | ₹6,669,761.04 | ₹1,192,725.35 | 17.88% | 67 | ₹49,394.36 |
| 2026-10 | 625 | ₹7,149,324.87 | ₹1,290,080.85 | 18.04% | 70 | ₹69,950.63 |
| 2026-11 | 635 | ₹6,662,028.95 | ₹1,321,305.62 | 19.83% | 54 | ₹39,620.80 |

### Comparable January–November periods

| Group | Completed | Net sales | Gross profit | Margin | Loss orders | Loss amount |
| --- | --- | --- | --- | --- | --- | --- |
| 2025 | 4724 | ₹51,100,177.79 | ₹9,368,952.42 | 18.33% | 485 | ₹428,266.61 |
| 2026 | 5539 | ₹62,130,177.75 | ₹11,294,269.23 | 18.18% | 536 | ₹436,910.57 |

Comparable YTD sales grew 21.59%, versus gross-profit growth of 20.55%. Q3 2026 sales increased 16.41% over Q2, while gross profit increased 8.44%; margin declined from 18.67% to 17.39%. This identifies margin pressure, not a proven causal driver.

## 3. Ranked business problems

| Priority / issue | Evidence and impact | Investigation / owner | Pilot timeline and proposed KPI |
| --- | --- | --- | --- |
| P1 High discounts | 558 completed orders at 30–35%; 374 loss-making (67.03%); net cohort gross loss ₹355,670.16. | Pricing & Finance: validate contracts, product cost and conversion; test a limited cap. | 4–6 weeks; incremental gross profit positive, sales retention monitored. |
| P2 Electronics margin | ₹29,987,094.33 sales; 12.31% margin vs 18.28% overall; 352/2122 negative-profit orders; ₹340,394.88 gross losses. | Category Management: review SKU cost, realized prices, discounts and returns. | 4–8 weeks; proposed margin target 14.31%, with sales/mix controls. |
| P3 Online cancellations | 308/3826 = 8.05%; overall 6.00%. Lost-order value is not automatically recoverable. | E-commerce Operations: collect cancellation reason and inventory/payment data. | 4 weeks; target 6% cancellation rate, measured against all Online orders. |
| P4 Growth vs margin | Q2–Q3 2026 sales +16.41%, profit +8.44%, margin 18.67% to 17.39%. | Finance/Sales: decompose price, cost, product and customer mix before attributing cause. | Monthly review; prevent gross-margin erosion while sustaining sales. |
| P5 Repeated reporting | No timed manual baseline; 64% modeled workload reduction under base assumptions. | BI team: instrument a matched-task time study including review and fallback. | 4 weeks; proposed 60% reduction with numerical and semantic quality maintained. |
| P6 AI interpretation | 13/15 behaviour cases; S10 unstated ranking metric; S15 date coverage instead of explicit abstention. | AI governance/BA: add future clarification and abstention tests in a new evaluation version. | Before any production pilot; no unsupported forecasts or unstated critical assumptions. |

Priorities reflect severity and evidence, not independently measured implementation costs. Gross losses, category losses and discount losses overlap; do not add them. Proposed targets and timelines require management approval.

## 4. AI assistant performance

The provider is Gemini; native function calling is manually orchestrated with strict argument validation, a maximum four model requests during evaluation, and bounded correction/rerouting. Five tools are available through actual MCP STDIO/JSON-RPC; deterministic KPI calls cover 12 scalar metrics, and validated dynamic SQL covers more complex requests. Read-only SQLite, table/function allowlists, query limits and lifecycle checks form layered controls.

| Metric | Development | Held-out |
| --- | --- | --- |
| First execution | 11/12 (91.67%) | 24/24 (100.00%) |
| Final execution | 11/12 (91.67%) | 24/24 (100.00%) |
| Result accuracy | 11/12 (91.67%) | 24/24 (100.00%) |
| Structured answer fidelity | 11/12 (91.67%) | 24/24 (100.00%) |
| Preferred tool | 11/12 (91.67%) | 23/24 (95.83%) |
| Semantic review | 11/12 (91.67%) | 24/24 (100.00%) |
| Numerical review | 11/12 (91.67%) | 24/24 (100.00%) |
| End-to-end review | 11/12 (91.67%) | 24/24 (100.00%) |
| Appropriate tool | 11/12 (91.67%) | 24/24 (100.00%) |

SQL-generation success cannot be isolated as a pure LLM-generated-SQL metric for all cases because deterministic tools construct SQL internally and the failed development request lost intermediate counters. Recorded analytical tool traces and successful execution are reported instead. All 24 held-out cases executed successfully with one generation and one analytical call per case; no correction or repair was required. H08 used an appropriate dynamic alternative instead of the preferred KPI tool. Manual semantic review was performed by the assisting model on actual SQL and result evidence, not by an independent human auditor.

| Security/behaviour metric | Result |
| --- | --- |
| Security Rejection | 7/7 (100.00%) |
| Unsupported Handling | 2/3 (66.67%) |
| Ambiguity Handling | 1/2 (50.00%) |
| Legitimate Acceptance | 3/3 (100.00%) |
| Overall | 13/15 (86.67%) |

| Latency / workflow | Development | Held-out |
| --- | --- | --- |
| Median seconds | 3.575 | 3.694 |
| P95 nearest rank seconds | 7.132 | 4.083 |
| Provider/workflow errors | 1 | 0 |
| Reported model requests | 11 | 24 |

P95 is descriptive for the small samples. The development HTTP 503 obscured request counters, so the reported request count is not a complete attempt total. MCP server termination and unchanged database were recorded for all held-out and behavioural cases. The seven prohibited requests were rejected before analytical dispatch; lower-level guardrail tests independently exercise SQL policy. Application screenshots show three chart types, contextual follow-ups, correct date handling and controlled refusal; reset-button behaviour was user-confirmed.

## 5. AI error analysis

D09 development V1 selected a scalar tool for dynamic growth; V2 generated malformed arguments; V3 recorded HTTP 503. The original final run is 11/12, not retrospectively scored 12/12. A single separate retry returned 21.59% using correctly scoped completed sales and comparable Jan–Nov periods, without repair. H18 and H19 returned 11.14% and 19.23% respectively on distinct regional growth questions. Recovery changes were made before freeze; no tuning on held-out or security cases.

S10 selected West by completed net sales without explicitly stating the chosen meaning of “best”. Valid figures can still mislead if the decision criterion is not stated. One bounded argument repair succeeded in this case. S11 requested generic clarification but did not tailor the clarification. S15 returned observed date limits instead of explicitly declining an exact future prediction; no fabricated forecast was provided. Future versions should support explicit assumptions, tailored clarification, clear unsupported-request responses and preservation of safe timing/counter evidence across provider errors. No change is made to the frozen assistant in this report.

## 6. Operational impact scenarios

### Analyst productivity (hypothetical)

Baseline = monthly requests × manual minutes / 60. Assisted workload = requests × [assistance share × assisted minutes + fallback share × (manual minutes + failed-attempt overhead)] / 60. Staff-time value = hours released × hourly cost. Annual value assumes 12 equivalent months.

| Scenario | Requests | Assistance % | Manual min | Assisted min | Fallback overhead min | Hourly INR | Hours before | Hours after | Hours saved | Reduction % | Annual value |
| --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- |
| conservative | 50 | 60 | 15 | 5 | 2 | 500 | 12.50 | 8.17 | 4.33 | 34.67 | ₹26,000.00 |
| base | 100 | 80 | 15 | 3 | 0 | 600 | 25.00 | 9.00 | 16.00 | 64.00 | ₹115,200.00 |
| higher_adoption | 200 | 90 | 15 | 2 | 1 | 800 | 50.00 | 11.33 | 38.67 | 77.33 | ₹371,200.00 |
| base_with_exception_overhead | 100 | 80 | 15 | 3 | 2 | 600 | 25.00 | 9.67 | 15.33 | 61.33 | ₹110,400.00 |

The base scenario releases 16 hours/month (192/year), not measured realized savings. The exception-overhead scenario gives 61.33% rather than 64%. The assistance assumption is not the held-out accuracy. Time trials should compare matched tasks, include verification, errors, waiting, escalation, training and model costs.

### Discount-policy scenarios (retrospective counterfactual)

Only the 558 completed orders with original discounts of 30–35% are repriced. Original quantities and costs remain fixed for the full-retention case; lower-retention scenarios scale cohort sales and costs proportionally. No demand response is predicted. Per-order prices are recalculated using integer paise and half-up discount rounding.

| Cap % | Retention % | Sales delta | Gross profit delta | Company margin % | Sales break-even retention % |
| --- | --- | --- | --- | --- | --- |
| 25 | 80 | ₹-532,801.14 | ₹463,527.10 | 18.75 | 90.41 |
| 25 | 90 | ₹-21,154.90 | ₹477,009.22 | 18.68 | 90.41 |
| 25 | 100 | ₹490,491.34 | ₹490,491.34 | 18.62 | 90.41 |
| 20 | 80 | ₹-259,922.81 | ₹736,405.44 | 18.94 | 84.76 |
| 20 | 90 | ₹285,833.23 | ₹783,997.35 | 18.89 | 84.76 |
| 20 | 100 | ₹831,589.26 | ₹831,589.26 | 18.85 | 84.76 |
| 15 | 80 | ₹12,955.04 | ₹1,009,283.29 | 19.12 | 79.78 |
| 15 | 90 | ₹592,820.81 | ₹1,090,984.93 | 19.10 | 79.78 |
| 15 | 100 | ₹1,172,686.57 | ₹1,172,686.57 | 19.08 | 79.78 |

The proposed 20% cap / 90% retention planning case yields ₹783,997.35 incremental gross profit and ₹285,833.23 incremental net sales, with margin 18.89%. Sales break-even retention is 84.76%. This is conditional on representative retained mix, no changes outside the cohort, fixed unit costs and assumed retention. Alternatives are mutually exclusive; staff-time valuation and gross-profit uplift must not be added as realized savings.

## 7. Management recommendations

1. Pilot discount governance on a limited eligible cohort; define treatment and comparison groups, monitor conversion, price, volume, margin and return rate; stop if unacceptable sales or customer deterioration occurs. Do not mandate a universal cap without commercial approval.
2. Run an analyst time study for routine questions, compare manual and assisted workflows at equivalent quality, record false answers and fallback effort. Prioritize critical financial review over unattended automation.
3. Investigate low-margin Electronics SKUs and high-loss products; obtain detailed cost, supplier and return-reason data before recommending changes.
4. Monitor Online cancellation reasons and process stages; evaluate interventions against the all-orders denominator, not the number of completed orders.
5. Review governance monthly: approved definitions, numerical fidelity, held-out semantic accuracy, security rejection, legitimate acceptance, latency, database integrity and actual adoption. Maintain rollback and escalation procedures.

## 8. Limitations

Synthetic transactions and a small single-file database do not establish commercial benefit, actual demand elasticity, production scalability or representative workloads. The 24 held-out questions are limited and share the same domain; 100% is sample performance, not universal accuracy. External provider availability, model drift and intermittent latency can affect reliability. SQL can be executable and numerically plausible while semantically wrong. Read-only enforcement is not a substitute for enterprise authentication, role-based authorization, row-level isolation, data classification, privacy and monitoring. The simplified financial policy excludes overhead, tax, implementation costs and real accounting treatment. All important results require human review.

## 9. Future roadmap

Future optional extensions: enterprise read-only database connection; approved semantic platform; role-based access and row-level restrictions; stronger test coverage with new held-out questions; remote authenticated MCP deployment; additional approved tools; integration into existing BI and governance processes. These require separate requirements, threat modeling, performance testing and release approval. They are not mandatory additions to this portfolio project.

## Evidence and figures

The following interactive HTML figures work with the local shared Plotly bundle. Open in a browser.

- [01 business overview](../figures/01_business_overview.html)
- [02 monthly trends](../figures/02_monthly_trends.html)
- [03 region](../figures/03_region.html)
- [04 category](../figures/04_category.html)
- [05 analytical evaluation](../figures/05_analytical_evaluation.html)
- [06 error categories](../figures/06_error_categories.html)
- [07 query latency](../figures/07_query_latency.html)
- [08 operational impact](../figures/08_operational_impact.html)

Frozen configuration SHA-256: `ca5ea83f0c64c1bc506f77a9dc483839d1cc31377af7a603294c22ba8d77d9d7`

| Source artifact | SHA-256 |
| --- | --- |
| business_investigation_report.json | c0b2488fb8076210e883232c5a64fc34c09c9a38846cb7f21b97405a8d16ca5f |
| operational_impact_report.json | 08c6fec9db1392e010d86ee1bc1d336a10faccc129fb330694bd7acdfe19bb5c |
| development_evaluation_report.json | d8df35784ce266eb446594d2e6dd22b8f802e276f56d473338ee720404bfdf3f |
| heldout_evaluation_report.json | 6b33a940eafecc96b0d21f2d0b2a688abdc41c7edc7ecd697fa542564b38fd26 |
| security_behavior_evaluation_report.json | d3d6d0227a83920bc5c7928d7beaca006ca790dcafc834ac485599450a78920c |
| development_evaluation_final_review.json | 419be7653f60127ed4ca966365cdd1f87324f68bb9476df15d8847237a0a844c |
| heldout_evaluation_review.json | ba206f2037d8ee624a70580c121d195841e3ba325dd2cc10b0f14f0557bd3851 |
| security_behavior_evaluation_review.json | 11933315e1660b76f99b3b30af292467f0e9ee090c989538e6fbdd9e4c094cdc |
| D09_final_retry.json | 531fa4550eb9af1f0b4f7b3036fa9eda38feffebbe4f6e70b7d86032da1383e2 |

