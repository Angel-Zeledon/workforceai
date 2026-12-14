# Batch L8 report (writer): MLOps and responsible ML

Branch feat/studio-v2-wl8. 8 lessons, status: complete, 800-1180 words each: mlops/{deployment,monitoring,drift,retraining,reproducibility}, responsible-ml/{fairness,privacy,model-documentation}.
New diagrams (components/diagrams): DeploymentVersions, MonitoringLayers, PsiShift, RetrainLoop, VersionChain, FairnessGroups, PrivacyLayers, ModelCardSheet (labels as props).

Verification: no build (per brief) and `npm run catalogs` could not run (no node_modules in worktree). Replaced by a Python self-check: frontmatter status, 3 quiz answers, H2 order, no TODO/brief, banned words, diagram tags exist, prerequisites/docs slugs exist. All pass. KaTeX/MDX validity NOT built: controller should build once (cases environment in retraining, tables containing <M/> in drift).
Worked-example numbers computed with Python (PSI 0.1458, fairness table, seed table on breast cancer n=114, retrain margins, p50/p95).

## Code-vs-docs discrepancies
- Drift dashboard UI text (monitoring.json dashboard.about) says reports compare with training data and a feature is drifted above 0.1 / medium >0.25; the engine (drift_monitor.py) uses a pinned reference of first live predictions (training data only as fallback) and a default alert PSI threshold of 0.2. Overall drift_score buckets (api/drift.py bucket_status) are 0.10/0.25/0.40. Lessons follow the engine.
- i18n has deployment tab keys (drift, retraining, batch, predictions) but DeploymentDetail.tsx only has Overview, Test (tester + Batch predict), Monitor (drift thresholds, reports, Scheduled retraining), Versions. Lessons use the real tabs.
- Monitoring alert rules live on Deployments > Health tab (/monitoring redirects there); the spec calls it "Monitor tab" only.
- Models deploy dialog marks api-key and public auth as "(V2)" while deploy-from-pipeline dialog offers them; backend supports all three.
- Cohort metrics (Validation tab) return weighted precision/recall/F1 (weighted recall equals accuracy), so no selection rate or class TPR; fairness lesson says to compute those from downloaded predictions. Model card tab is diagnostics; "Export model card" is client-generated Markdown (metrics, params, pipeline), no intended-use fields.
- Retrain promotion and rollback both reset deployment live_since, restarting the drift reference.

## Skipped / notes
- Spanish files untouched. Lesson tryIt steps for privacy (project private check) are phrased as "ask your admin" because no project-privacy UI was verified.
