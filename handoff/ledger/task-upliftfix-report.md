# task-upliftfix report (BA-P6) - branch feat/studio-v2-upliftfix (worktree sv2-upliftfix)

Submitted upliftfix-py1 (test_uplift.py, test_error_codes.py) and upliftfix-ci1 (ALL); awaiting controller. Nothing run locally.

## BA-P6 -> changes
- Profit math (engine.economics): now uses the uplift curve over ALL k treated: profit = k*[(ut-uc)*value - ut*redemption_cost - contact_cost]. 50/50 example (1000 people, 6% vs 3%, 40 margin, 1 contact) = +200 (was -400). Commit a3ce5e55.
- New optional `cost_per_redemption` (yes/no outcomes only; ignored for numeric): charged on all treated buyers incl. would-have-bought-anyway. `value_per_outcome` keeps its meaning (renamed "margin" in copy). Backwards compatible.
- Interval: economics returns best_interval / contact_all_interval (95% on extra outcomes and profit, from the two-group SE); UI shows "likely range". average_effect.min_detectable_effect added.
- Control share: MIN_ARM_SHARE 10% -> 3% (refusal); WARN_ARM_SHARE 5% -> warning `small_control_group` (with rows needed to detect the observed effect at 80% power) or `small_control_group_basic` when no observed effect. MIN_GROUP_ROWS (100) and MIN_EVENTS kept as the absolute floors. limits now includes warn_arm_share.
- Persuadables threshold (audit item 4): binary now max(0.002, 10% of mean outcome rate) instead of absolute 0.02.
- UI (UpliftPanel, types), en+es runs.json and errors.json, en+es docs uplift.mdx (formula, worked example, codes table, API table). Commit fb3aa19f.
- Tests (test_uplift.py): 50/50 worked example, discount redemption example (+600 / -150), interval vs SE, power, 95/5-style API run with warning (4%) and none at 5%, lopsided refusal now at 2.5%.

## Open questions
- Redemption cost for numeric outcomes is ignored (no per-purchase notion); confirm.
- Minimum absolute control (audit suggested 300-1000 rows) not adopted; kept 100 rows hard floor + warning. Owner call.
- Power warning sizes rows for the observed effect (80% power, alpha 5%); ok as a heuristic.

## Update: py1 failure
upliftfix-py1: test_accepts_a_95_5_test_with_a_power_warning failed with None <= float. Cause: when the best point is "act on nobody" (k=0, likely with a null effect) the interval was None. Fix: interval at k=0 is exactly 0 (zero-width); other uncomputable cases stay None, which the UI already hides (range line only renders when both bounds are present), and the test tolerates None. ast.parse ok. Resubmitted as upliftfix-py2 (test_uplift.py, test_error_codes.py); ci1 unchanged (no web change). Awaiting controller.
