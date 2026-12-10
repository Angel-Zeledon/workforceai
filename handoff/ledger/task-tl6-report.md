# TL6 report: es translation of L6 lessons

Status: DONE. Branch feat/studio-v2-tl6, worktree .worktrees/sv2-tl6, commit 554838d7. Not pushed, not merged. Site not built.

Pages: 8 (es/ensembles/why-ensembles-work, bagging, boosting, blending-and-stacking; es/unsupervised/clustering, evaluating-clusters, anomaly-detection, dimensionality-reduction).

Checks: headings 6/6 per page vs en; TeX attributes and component tags identical to en; sourceHash stamped via scripts/i18n.mjs stamp; i18n status shows all 8 up to date.

Notes:
- Diagram labels passed as props (existing mechanism; exemplars do the same). No diagram source edited.
- UI labels taken from apps/web es locale (runs.json): Ensamblar, Combinar, Apilar, Iniciar bagging/boosting/combinación/apilamiento, Metamodelo, Método de votación, Gráficos, Ranking, Curva del codo, etc. Pipeline nav written as "Pipeline Studio" per app locale; the two existing exemplars write "Pipelines". Left as is, flag for consistency.
- Algorithm and use-case names kept in English (Customer segmentation, Decision Tree, Isolation Forest), as the exemplars do.
- Numbers untouched, decimal points kept.
- Not verified: rendered layout of translated SVG labels (no build, per brief). Longest labels: EmbeddingComparison notes and IsolationPath outlier label were shortened for width.
