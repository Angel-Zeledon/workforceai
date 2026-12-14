# POL-X report (PKG-X) - branch feat/studio-v2-polx

Commits (on top of feat/studio-v2):
- 4c3df196 api: UI-language consultations, verdict codes, settings row survives enabled=false (X-1, X-3, X-4 server)
- 9c411d4c web: Accept-Language from client.ts (X-3)
- ff5716c4 web: single LLM query key (useLlmSettings), admin-only form + Dialog confirm, honest status, advisor error state/Escape (X-2, X-5, X-6, X-7, X-11)
- 7e976cc7 web: verdict enum mapping, RiskFlagPills, dark variants, Analyze confirm+Retry, designer hint, copy fix (X-4, X-8, X-9, X-10, X-12)

Items: X-1..X-12 all done (uncommitted work found complete; committed as is, no fixes needed).

Tests: typecheck clean. lint: 2 errors + 1 warning only in untouched files (api/errors.ts, AlgorithmTuning.tsx), pre-existing.
Vitest: LLMSettings, AIAdvisorWidget, DriftAnalysisModal 9/9; DeploymentReviewModal, AnalyzeDatasetModal, ExperimentDesignerModal 13/13.
Not re-run: RunExplainerCard, FailureDebuggerCard, sharedUi/admin/settings i18n tests, server pytest (llm.py).

Leftovers: run the unrun test files above; PipelineAssistantPanel query-key change should be reported to STEPUI.
