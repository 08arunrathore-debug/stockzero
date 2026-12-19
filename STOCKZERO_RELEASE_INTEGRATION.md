# Combined release candidate

The separate phase branches overlap in the CLI, UI, forecasting interface and Excel exporter. This branch, `feat/release-validation`, provides a single resolved candidate based on updated main `e4c2d2b` (which already contains PR #1). It preserves the remaining phase changes and their original evidence without merging main or closing the individual draft PRs.

## What was reconciled

- All five additional CLI commands coexist: supplier-history, supplier-reliability, explain-plan, pilot-readiness and uncertainty-report. Experimental forecast method choices remain available.
- The UI retains widget-owned configuration, requested/actual method identity, experimental method explanations and the synthetic workbook download.
- The forecast interface retains both method identity and causal demand diagnostics.
- The exporter retains requested/actual metadata and shared immutable styles/currency formats.
- All eight requested reports are present together in this checkout. Earlier acceptance records remain historical; this candidate adds its own acceptance evidence.

Two new integration tests execute the combined command handlers and check hand-calculated outcomes, customer-readiness limits and refusal to publish an explanation for a tampered plan. The expected complete suite count is 390, including the original 353 tests and 37 additions. Executed results are recorded in the adjacent evidence and final ledger rather than inferred from this expected count.

[Phase heads](validation/release_integration/phase_heads.json) identify the inputs. [Source identity](validation/release_integration/source_identity.json) proves that all 45 production Python files match the previously accepted combined browser, native LibreOffice and 22-workbook regression source. This avoids treating a Git parent change as a new accuracy experiment. The aggregate adds integration tests and documentation, not a forecast-model promotion.

## Review and merge paths

The individual PRs retain useful phase-sized review history. This combined candidate is an **alternative integration path**. Choose either the combined candidate or sequential phase integration; do not blindly merge both. If the combined candidate is accepted and merged, review the remaining original PRs for closure as superseded. No such merge or closure is performed automatically.

Before merging this candidate, require successful CI on its actual head commit and check for new upstream changes. Any subsequent source change requires appropriate renewed checks. Customer pilot sign-off, calibrated tail guarantees, native Windows Excel/macOS GUI and assistive-technology acceptance remain pending as documented in [the final ledger](STOCKZERO_FINAL_COMPLETION_REPORT.md).

## Local preview

Run the existing application from this checkout and select “Phase 2 import and planning.” The combined local preview uses port 8504. The synthetic example is for testing and must not populate real customer history. No purchase is sent automatically.

The branch excludes virtual environments, checkpoints, raw datasets, runtime stores and generated customer workbooks. Historical synthetic aggregate evidence remains committed for review.

## Executed candidate validation

The [clean pinned-environment suite](validation/release_integration/clean_tests.json) passed 390 tests in 113.620 seconds, with no failures/errors/skips. Pip consistency, compilation and AST checks passed. [Draft PR #11](https://github.com/08arunrathore-debug/stockzero/pull/11) is the combined review path. Head-specific remote CI must pass before any authorized merge; independent phase CI does not substitute for this check.

The restarted permanent candidate additionally passed the [real browser flow](validation/release_integration/browser.json), including actual adaptive identity in displayed/backend/exported results and all nine state/width checks. Preview health returned ok at http://127.0.0.1:8504/.


## Advanced expansion update — 18 December 2026

The original release evidence above is historical. New advanced implementation and remaining acceptance gates are tracked in [the advanced report](STOCKZERO_ADVANCED_IMPLEMENTATION.md) and [requirement matrix](STOCKZERO_ADVANCED_REQUIREMENTS.md). Do not interpret the prior completion estimate as acceptance of the new scope, genuine customer outcomes or all-platform CI.
