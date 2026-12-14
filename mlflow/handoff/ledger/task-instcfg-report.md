# Task instcfg report

Branch feat/studio-v2-instcfg (worktree sv2-instcfg). Nothing pushed.

1. Installer config.env: templates/config.env.template (all supported keys commented, grouped), created 0600 by install.sh / upgrade if absent, never overwritten; compose `env_file` (required: false) on migrate/api/worker; min Compose bumped to 2.24 (needed for required:false). `mlflowctl config edit|validate|apply`. validate: unknown keys -> warning + did-you-mean (awk Levenshtein), installer-managed keys warned, int/bool/url/json type checks, legacy PYCARET_ names accepted; apply = validate + `up -d --force-recreate api worker` + readiness. Bundles ship the template. Known-key list = the template itself.
2. MLFLOW_<NAME> aliases: config.apply_env_aliases() (run on config import and in get_settings; MLFLOW_ wins; debug log only; only known setting names, so installer vars like MLFLOW_DOMAIN are untouched). Test also checks the installer template keys are all real settings.
3. Kits/exports: "pycaret-server"/"PyCaret" text replaced by "mlflow"; serving app reads MLFLOW_MONITOR_*/MLFLOW_KIT_DIR with PYCARET_ fallback. Kept: X-PyCaret-Monitor-Key header, pip extras names, pycaret_* keys in MLmodel metadata (functional/wire).
4. Docs: docs/install/README.md and en self-hosting/configuration.mdx updated (MLFLOW_* names, config.env, no "ask your contact"). es untouched. Release note added.

Verification: installer tests 79/0; shellcheck -S style clean; pytest test_config_env_alias, test_config_prod, test_deploy_kits, test_exports pass; ruff clean.
Not run: real install / `mlflowctl config apply` against live containers; compose 2.24 optional env_file on a real host.
