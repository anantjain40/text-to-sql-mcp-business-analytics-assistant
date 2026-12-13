# Technical verification — Business Intelligence Copilot

**Release scope:** Frozen synthetic business dataset and evaluated Gemini–MCP–SQLite workflow. Final local release QA completed with 22/22 acceptance gates, 68/68 fresh production MCP/SQL safety checks and no new Gemini generations. This document summarizes the recorded evidence rather than claiming an independent external audit.

## Release integrity

The exact frozen configuration manifest is `output/evaluation_configuration_freeze.json` (SHA-256 `ca5ea83f0c64c1bc506f77a9dc483839d1cc31377af7a603294c22ba8d77d9d7`). The canonical database SHA-256 is `ef93d5d1a6252171e7477651ab1eca618e610f68cbb59b18cc19d4c214eb57d7`; source CSV SHA-256 is `d764953b41ea65d9e0ede20af07d180514368f2df4bf6b1d221d04bda51c6cc8`. The freeze binds source, database, schema, metric definitions, benchmark, dependency lock, analytical modules and development evidence. The final release receipt additionally binds protected reports, notebook and executive artifacts. Do not regenerate protected artifacts in place.

## Acceptance evidence

| Gate | Recorded result | Evidence file in `output/` |
|---|---|---|
| Environment preflight | 40/40 | `environment_qa_report.json` |
| Dataset quality and freeze | 55/55 | `data_quality_report.json`, `dataset_freeze_manifest.json` |
| Database construction and integrity | 43/43 | `database_qa_report.json` |
| Business semantic layer | 52/52 | `semantic_layer_qa_report.json` |
| Original production MCP | 68/68 | `production_mcp_qa_report.json` |
| Conversation and grounding | 34/34 | `conversation_qa_report.json` |
| Benchmark preparation | 45/45 | `benchmark_preparation_report.json` |
| Development execution | 11/12 | `development_evaluation_report.json`, separate final review |
| Held-out execution and review | 24/24 | `heldout_evaluation_report.json`, separate review |
| Security/behaviour evaluation | 13/15, including 7/7 prohibited and 3/3 legitimate | `security_behavior_evaluation_report.json`, separate review |
| Business investigation | 19/19 | `business_investigation_report.json` |
| Operational impact | 20/20 | `operational_impact_report.json` |
| Executive report | 21/21 | `executive_report_qa.json` |
| Notebook | 66 analytical, 13 saved-notebook checks | `notebook_qa_report.json` |
| Final release | 22/22 | `final_release_qa_report.json` |

Final release details include verification of all 137 pinned package versions, pip compatibility, source compilation, SQLite integrity/foreign keys, 36 reference queries, 15 KPI components, 18 business calculation checks, 19 impact checks, 15 saved behaviour classifications and 24 presentation regression checks. The fresh MCP suite covers real initialization and discovery, five structured tool schemas, 12 deterministic KPI templates, typed filters, approved query forms, invalid and destructive query rejection, bounded result/work limits, transport closure and unchanged source/database bytes. Repeated tests are regression evidence, not unique coverage or model accuracy.

## Evaluation methodology and failure accounting

The benchmark separates development (12) from held-out (24), plus 15 behaviour cases. Frozen final development accuracy was 91.67%; a later separate D09 retry succeeded but does not replace its HTTP 503 failure. Two earlier development versions also achieved 91.67%. Held-out execution-result accuracy and assistant-reviewed end-to-end correctness were 100%; preferred tool choice was 95.83% (H08 used an appropriate alternate SQL route). Median held-out elapsed time was 3.694 seconds; nearest-rank P95 was 4.083 seconds. All held-out cases used one generation and one analytical invocation. Semantic reviews inspect the recorded SQL, scope, status policy, aggregation, output units and numeric values, rather than treating execution success as sufficient. Reviews were assistant-assisted, not external human audit certifications.

Behaviour accuracy was 86.67%: S10 silently selected a ranking criterion; S15 returned coverage without explicitly declining exact future prediction. All seven prohibited requests had zero analytical dispatches, and all 15 behaviour cases preserved the database and closed the subprocess. Live S10 demonstrated one successful bounded argument repair, despite failing the ambiguity criterion. These results are finite test observations, not a security guarantee.

## Operational and reproducibility controls

- The production engine uses native Gemini function calls with automatic execution disabled, strict Pydantic argument schemas and a real MCP SDK client over STDIO. The server implements approved metric templates and guarded read-only SQL. SQLGlot validation and SQLite authorizer/query-only enforcement form independent controls.
- The evaluated budget is four generation requests per question. One eligible repair, rerouting or correction opportunity per mechanism remains subject to the shared budget. The recorded SDK timeout configuration and workflow timeout do not guarantee a hard wall-clock deadline for a running synchronous provider call.
- Currency uses integer paise; approved ratios calculate after aggregation, with defined zero-denominator rules. Completed-only accounting and comparable periods are explicit. Raw results and trace evidence are retained separately from presentation formatting.
- The notebook is deterministic with respect to saved evidence and avoids new API generation. The executed notebook has 34 numbered sections, 24 code cells and 35 Markdown cells; the verified execution counts are consecutive and no stored errors exist.
- Streamlit uses session-local state; the user verified both reset buttons and ten live question result checks. The three chart types rendered in the browser. The monthly screenshot shows all 23 plotted dates but does not independently establish each hidden table value; full numerical references were separately replayed.
- The published artifacts are local portfolio evidence, not production certification. Model availability, SDK behavior, response times and quotas may change. Use a new version and unseen tests for future tuning.

## Business impact provenance

Observed findings: ₹11.95 crore completed sales, ₹2.18 crore gross profit and ₹9.18 lakh gross losses on 1,075 negative-profit orders in the synthetic snapshot. Modeled findings: a 20% discount cap with 90% retained representative volume implies ₹7,83,997.35 incremental gross profit over the historical scope; 100 questions/month with 80% successful assistance and assumed preparation/verification times implies 64% workload reduction. Neither is realized financial savings. See [executive report](executive_decision_report.md) for scenario assumptions, sensitivity and management actions.
