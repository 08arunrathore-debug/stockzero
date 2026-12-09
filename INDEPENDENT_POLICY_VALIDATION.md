# Independent policy and uncertainty validation

9 December 2026. This protocol adds independent synthetic demand-path replicates and a larger previously unused public cohort. It does not promote neural models, infer missing customer facts, or certify production calibration.

## Frozen before outcomes

The [reproduction script](tools/validate_independent_policy.py) writes an exclusive protocol before generating demand or opening public parquet values. A changed script/configuration cannot replace that protocol. The final reproducer also binds all production-source hashes and package versions, checks them before and after each stage, and rejects mixed implementations. All methods, seeds, costs, constraints, cohort selection and dates are fixed. `--freeze-only` records the protocol without evaluating outcomes; `--profile smoke` is a distinct small test protocol. No calibration is fitted and no method is selected from final outcomes.

The full tail experiment uses 2,048 stable and 256 each seasonal, intermittent, abrupt level-shift, persistent and demand/lead-dependent synthetic replicate histories. Each has 156 observed weeks and one separate four-week final target. Demand histories and future innovations have disjoint seeded streams across replicates; the policy experiment uses another independent stream. Overlapping blocks *inside each forecast* are explicitly not independent. Wilson intervals describe independently generated replicate outcomes within each fixed generator only. At P99, only the stable experiment has at least 20 nominal expected exceedances; other regimes must retain insufficient extreme-tail warnings. This is a sample-size diagnostic, never a coverage guarantee.

The closed-loop experiment compares the production empirical-path policy with a cost-aware four-week mean plus historical residual-block safety stock. Both use the same production forecast API, dated planner, constraints and simulator. Both receive identical initial inventory, pack4, MOQ8, order cap72, capacity96, one-week lead, weekly reviews, holding1/shortage9, price0.1, terminal stock/pipeline credit0.1 and the same0.9 cost-ratio service heuristic. Each policy subsequently sees only its own fulfilled sales and stockout flags. Complete uncensored synthetic demand scores both. The cost-ratio heuristic is not an assertion of multiperiod optimality. Dependent-lead stress changes only an inherited pipeline receipt under a predeclared demand-linked rule; later orders retain fixed lead times.

## Independent public cohort

[FreshRetailNet-50K](https://huggingface.co/datasets/Dingdong-Inc/FreshRetailNet-50K) is a publisher-provided retail dataset under CC-BY-4.0. The already downloaded immutable revision `c374e85` train parquet is required to match SHA-256 `6706832db892bbae4969c19d87e07975d2543d2ba7d7d4756360654785de5a3d` before any values are read. Selection is fixed to distinct store/product pairs at zero-based file-order positions100:200, excluding the exposed first 10, with no outcome or stockout filtering. Final origins75,78,81,84,87 have disjoint three-day target windows. Training expands only through each origin.

Any positive stockout-hour annotation excludes that entire daily label from training and evaluation. Published globally normalized sales use a fixed0.000001 normalized-unit quantum. Binary float artifacts within0.000000000001 original normalized units are removed; genuine finer precision is rejected. These are neither physical purchase units nor latent demand. Public stores/products/calendar shocks remain dependent, so disjoint dates do not justify an IID/binomial interval. No public inventory costs, purchasing performance or savings are manufactured.

The first public preparation stopped before model evaluation because the earlier tenths-only assumption did not represent values such as0.27 and0.77. No rows were dropped or rounded to tenths to make the cohort pass. That failed protocol remains on disk; the representation correction is frozen separately in the `phase2_independent_policy_v2` output directory. Methods, seeds, cohort and dates are unchanged. The synthetic tail outcomes were already observed before this representation-only correction, so their repeat is explicitly a reproducibility check, not a fresh model-promotion experiment.

The [original public adapter](tools/prepare_freshretail_completion.py) preserves its default scale10 for archived first-ten results. A new explicit `--quantity-scale 1000000` option enables the same bounded finer representation and updates product UOM/provenance; the adapter still rejects source precision that the selected scale cannot represent. The seven forecast methods and the normalized-to-physical-unit boundary are unchanged.

The methodology follows chronological evaluation with earlier-only information described in [Forecasting: Principles and Practice](https://otexts.com/fpp3/toolbox.html#time-series-cross-validation). [Xu and Xie’s sequential conformal paper](https://proceedings.mlr.press/v202/xu23r.html) explains why serial dependence needs additional algorithms and assumptions; this harness does not claim its conformal guarantees.

## Reproduce

```bash
.venv/bin/python tools/validate_independent_policy.py --freeze-only
.venv/bin/python tools/validate_independent_policy.py --stage tails
.venv/bin/python tools/validate_independent_policy.py --stage policy
.venv/bin/python tools/validate_independent_policy.py --stage public
.venv/bin/python -m unittest tests.test_independent_policy_validation -v
```

## Observed independent tail results

These are untouched generator streams at their first evaluation, followed by same-settings reproduction after the public representation correction. No forecast formula, seed, count, method or outcome threshold was changed. The95% Wilson intervals are **pointwise** synthetic-replicate intervals, not simultaneous multiple-comparison bounds or customer guarantees. All4,096 versus512 method/replicate outputs per regime share only the two methods' paired ground truth; they are not additional independent observations.

| Regime | Independent H4 targets per method | Empirical P90 coverage | Cost-aware mean4 P90 coverage | Empirical P99 coverage | Nominal P99 expected exceedances |
|---|---:|---:|---:|---:|---:|
| Stable | 2,048 | 0.9062 | 0.8188 | 0.9854 | 20.48 |
| Seasonal | 256 | 0.8555 | 0.0547 | 0.9961 | 2.56 |
| Intermittent | 256 | 0.8828 | 0.8633 | 0.9766 | 2.56 |
| Unannounced level shift | 256 | 0.0000 | 0.0000 | 0.0000 | 2.56 |
| Persistent state | 256 | 0.8828 | 0.8555 | 0.9688 | 2.56 |
| Demand/lead stress generator | 256 | 0.8516 | 0.8320 | 0.9844 | 2.56 |

Stable empirical P90 has Wilson95 interval[0.8929,0.9181]; P99 has[0.9792,0.9897], with30 observed exceedances. The stable experiment now has enough nominal extreme-tail events to reveal undercoverage, rather than mistake a handful of covered labels for calibration. Other regimes still have too little P99 support. Seasonal phase, persistent states and demand shifts remain substantial failure modes. An unannounced twofold change at the final origin has no earlier input signal here; using the future change to select or tune a model would leak the test.

The mean4 baseline uses blocks of **prequential one-step errors**, not independently calibrated fixed-origin multi-step residual vectors. Its poor H4 coverage must remain visible. These paths are a disclosed historical safety-stock baseline, not a validated conditional forecast distribution. No replacement or calibration adjustment is promoted from these outcomes.

## Closed-loop policy comparison

Eight separately seeded16-week paths per regime score both policies on the same complete uncensored demand. Each row below is a regime aggregate; cost is mean assumed USD cost per replicate, using exactly the declared economic/terminal assumptions. It is not observed business savings, and its single-period cost-ratio service heuristic is not an optimal multiperiod policy. All 96 policy ledgers conserve quantities and use earlier-only sales feedback.

| Regime | Empirical fill rate | Mean4 fill rate | Empirical mean assumed cost | Mean4 mean assumed cost |
|---|---:|---:|---:|---:|
| Stable | 0.9894 | 0.9960 | 168.0625 | 171.0625 |
| Seasonal | 0.9981 | 0.9603 | 293.8375 | 337.3250 |
| Intermittent | 0.8438 | 0.8924 | 364.3875 | 473.3125 |
| Unannounced level shift | 0.6739 | 0.7834 | 1099.9250 | 781.5625 |
| Persistent state | 0.9426 | 0.9479 | 521.1875 | 465.6750 |
| Demand/lead stress | 0.9058 | 0.9256 | 640.8750 | 625.7000 |

Empirical has lower mean assumed cost in three regimes and higher cost in three. Lower intermittent cost also comes with lower fill; many zero-demand weeks can conceal poor unit fulfillment in a cycle-service average. The results do not establish universal cost/service dominance or justify changing the default based on these now-exposed outcomes.

## Public chronological results in original normalized units

The frozen100-product cohort contains9,000 daily rows, all at **one store (store1)**, with4,102 days conservatively masked for positive stockout hours. There are834 eligible marginal labels for the four broadly eligible methods and134 complete H3 labels. This is a larger previously unused cohort, not evidence across cities, independent stores or customer inventory systems.

All dimensional raw fields in the ignored public artifact are **integer-quanta units**. Convert MAE, bias, absolute-error totals, WAPE denominator and cumulative pinball to the publisher's original normalized-sales units by multiplying by0.000001. WAPE, coverage and counts are dimensionless. The table and committed aggregate use original normalized units explicitly; raw artifact hashes remain unchanged. Historical reports using a tenths quantum must first apply their own0.1 conversion and still cannot be treated as the same cohort.

| Method | Paired eligible marginal labels | MAE, original normalized units | Paired empirical MAE | Bias, original normalized units | WAPE |
|---|---:|---:|---:|---:|---:|
| Empirical | 834 | 0.470734 | 0.470734 | -0.171131 | 0.323028 |
| Cost-aware mean4 | 834 | 0.437475 | 0.470734 | -0.093486 | 0.300205 |
| Last observation | 834 | 0.499317 | 0.470734 | -0.051163 | 0.342642 |
| SES | 834 | 0.431510 | 0.470734 | -0.170709 | 0.296112 |
| Seasonal | 16 | 0.687500 | 0.619559 | 0.262500 | 0.294906 |
| SBA | 0 | Undefined | Undefined | Undefined | Undefined |
| TSB | 0 | Undefined | Undefined | Undefined | Undefined |

The actual-sales total used by WAPE is1215.35 original normalized units for the 834-label methods and37.3 for seasonal's 16 labels. Seasonal fails eligibility at493 of500 origins; each intermittent method fails all 500 because its interval timing requires a complete uncensored calendar. No censored day was replaced by zero and no failed method was omitted.

| H3 method | Complete targets | P90 coverage | P90 mean pinball, original normalized units | P99 coverage | P99 mean pinball, original normalized units |
|---|---:|---:|---:|---:|---:|
| Empirical | 134 | 0.738806 | 0.415328 | 0.813433 | 0.208784 |
| Mean4 | 134 | 0.805970 | 0.321087 | 0.858209 | 0.209768 |
| Last observation | 134 | 0.686567 | 0.446769 | 0.746269 | 0.301858 |
| SES | 134 | 0.738806 | 0.379445 | 0.813433 | 0.231035 |
| Seasonal | 4 | 0.500000 | 0.420000 | 0.500000 | 0.402000 |

The public data expose substantial undercoverage; SES/mean4 have lower point error than empirical on these paired labels. All scored training endpoints precede their labels. This does not measure latent demand accuracy, physical purchasing units, stockout-detection sensitivity, fill, money savings or independent-tail calibration. No neural model was run or promoted.

## Lineage, reproducibility and remaining limits

The committed [aggregate evidence](validation/phase2_remaining/independent.json) records both protocol hashes, raw result hashes, production core hashes, package versions, explicit unit conversion, every method's exclusion/failure counts, and measured resource use. Raw series, parquet, weights and environments stay excluded from Git.

The initial public run stopped on a representation error; the old protocol and initial tail results are retained. A first complete policy run preceded a text-only projection-basis label edit, so its source hash differs even though its numerical results were not expected to change. Its artifacts are retained separately. Final same-settings reruns freeze the core algorithm file hashes before execution and check them afterward. A script hash alone is not a freeze of imported dependencies. The earlier manual core manifest allowed unrelated reporting/UI edits. The final v3 automatic guard binds all production-source hashes and package versions; edits during a stage now reject that run. Final resource measurements run under concurrent validation load and are not isolated performance benchmarks.

Remaining external acceptance is a genuine customer's confirmed demand/availability definitions, operating costs and supplier history, shadow decisions, reconciliation and sign-off. These experiments complete the missing reproducible comparisons and expose failed calibration/robustness criteria; they do **not** turn those failed criteria into a production guarantee. Model promotion requires a separately designed development/calibration process and another untouched final evaluation.

## Final source-bound reproduction

The original v1 preparation stopped on unsupported source precision. V2 changed only normalized-unit representation before the new public outcomes. The final v3 protocol adds automatic production-source/package binding. Its tail, policy and public numerical outcomes exactly reproduce v2; this repeat is reproducibility evidence after observing those outcomes, not a second untouched holdout. A projection-label-only policy edit during an earlier run was preserved separately and the final policies rerun against the frozen implementation.

The entire final protocol ran in 550.790 seconds with 239.859 MiB peak process RSS under concurrent local validation load. It used statistical baselines and loaded no neural checkpoint. [Machine-readable evidence](validation/phase2_remaining/independent.json) includes protocol, implementation and raw-output hashes. Runtime is not an isolated hardware guarantee.

## Acceptance decision

**NOT PROMOTED.** The independent evaluation work is complete, but uniform calibration, model superiority and real customer policy acceptance are not established. Keep scenario-service warnings and human review. A future model-development experiment needs earlier-only training/calibration, frozen alternatives, and a newly reserved final cohort. Do not retune on these results and describe the same cohort as untouched validation.
