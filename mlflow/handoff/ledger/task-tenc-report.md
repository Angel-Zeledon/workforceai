# task-tenc report

Branch feat/studio-v2-tenc. Fix: `_native_setup_supervised` now fits the preprocessing pipeline with y (`preprocess_pipeline.fit(X_train, y_train_transformed)`).
For classification the label encoding block moved before preprocessing, so target-aware steps see the encoded 0..k-1 labels the model sees (string labels work). Regression passes raw y.
Training rows only; target is not added to features; y-ignoring steps unaffected.
Later refits (CV folds, finalize, tune, ensembles) do not refit preprocessing: they reuse the pipeline fitted at setup on pre-transformed data, so no further change needed.
Pre-existing: CV folds use features transformed on the whole training set (all steps, not only target_encoding); not changed here.

Tests: engine tests/test_target_encoding_setup.py (clf int + string labels, regression, leakage: encoder global mean == train-only target mean); API replay case target-encoding-string-labels.
Ran: new tests, custom_preprocessing_hook, pipeline_compiler, steps_encoding, session35, feature_names_contract, session37, API trial spec test: all pass. ruff clean.
