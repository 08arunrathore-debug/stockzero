# Desktop validation scope

[CI](.github/workflows/tests.yml) runs the full deterministic suite on Linux, Windows and macOS. No checkpoint is downloaded. Linux additionally opens/resaves a fixture in native LibreOffice and runs dependency advisory checks. All platforms run CLI/worker smoke, strict source checks and monitoring stress assertions. A configured job is not a passing result; the final release evidence records observed remote status.

macOS uses the same upstream Torch version without the Linux/Windows `+cpu` wheel tag. [The preparation script](tools/prepare_ci_requirements.py) changes only that local version tag; it does not relax any other package pin. Installation or test failures fail the job. Neural checkpoint execution is separately measured on Linux and is not certified on other desktops.

POSIX file mode assertions run on POSIX. Windows still runs record persistence, exact content, path rejection and cleanup tests; POSIX `0600` has no equivalent Windows ACL proof. Temporary-root aliases used by macOS are normalized while user-created links below that root remain rejected. Worker-start tests allow a bounded startup period on slower desktops.

[Adversarial fixtures](tests/test_phase2_hardening.py) cover Windows/POSIX archive names, symlink metadata, external relationships, XML entities and aliased unsafe Python execution. [Backup tests](tests/test_phase2_backup.py) cover checksum corruption, extra/unsafe entries, duplicates, failed restore cleanup, bounds, saved-record links and exponent overflow. These tests strengthen specific invariants; they are not exhaustive security certification.

Native Windows Excel/macOS spreadsheet UI, Windows ACL equivalence, full screen-reader/WCAG certification and arbitrary neural scale remain unverified. Linux Streamlit AppTest and native LibreOffice checks do not establish those claims.

## Reproducible Linux browser checks

The optional [browser audit](tools/audit_ui_accessibility.py) uses installed Chromium/Chrome and Streamlit's existing `websockets` dependency; it adds no application dependency or checkpoint. It connects only to a local HTTP app, uses a fresh temporary browser profile, and supplies only the five synthetic repository fixtures. It never attaches to the user's browser profile or uploads customer records. Generated screenshots and detailed logs belong in ignored output.

Run the application in one terminal and the audit in another:

```bash
.venv/bin/streamlit run app.py --server.address 127.0.0.1 --server.port 8503 --server.headless true --browser.gatherUsageStats false
.venv/bin/python tools/audit_ui_accessibility.py --url http://127.0.0.1:8503 --output output/ui-audit/result.json
```

The audit checks actual browser accessible names, the Chrome accessibility tree, real Tab-key focus traversal, exceptions, page/control horizontal overflow and screenshots at 390, 768 and 1280 CSS pixels. The virtualized table is allowed to scroll within its own region; the page and its controls must fit the viewport. This is a bounded responsive/naming/keyboard regression, not a claim that every table cell, contrast state, assistive technology or WCAG criterion has been independently certified.

The integrated browser tool was attempted first but could not attach to this delegated thread. The isolated local Chrome audit is the documented fallback; native desktop claims remain external.

The first full desktop run (`48074971070`, source `daf666b`) passed Linux and exposed Windows defects that the earlier six-test smoke had missed. Corrections use portable Decimal weighted pooling instead of relying on extended `longdouble`, canonicalize both sides of retest-relative paths, permit reopening temporary mock checkpoints, and use an ASCII currency-code fallback only for incompatible console encodings. The hostile backslash ZIP fixture now preserves its intentionally unsafe member name on Windows instead of being sanitized by its constructor. These fixes retain the full suite; failing tests were not removed. [CI evidence](validation/phase2_finish/ci.json) records attempts and actual outcomes separately from local results.

The second run (`48076179756`, source `6cee8bf`) passed Linux and macOS. Windows passed all application tests but retained one hostile-ZIP assertion: the **reader** also normalizes backslashes in `ZipInfo.filename`. Validation now inspects `orig_filename`, before that normalization, and backup restore rejects altered member names. A local fixture explicitly emulates Windows' normalization so this invariant is tested on Linux as well.

The corrected implementation `ca77191` passed [run 48077360029](https://github.com/08arunrathore-debug/stockzero/actions/runs/48077360029): Linux 285 tests in 31.551s, Windows 285 in 42.505s, macOS 285 in 54.927s. All three passed install/pip consistency, compilation, static checks, CLI/worker smoke and monitoring stress; Linux also passed native LibreOffice and the core advisory audit. These executed checks close deterministic desktop validation for the supported scope, while the native GUI/ACL/neural limitations above remain explicit.


## 9 December continuation

Implementation `5a9f1b3cb6340e50655ad7180b3323a54c0e6787` passed [CI run48213231524](https://github.com/08arunrathore-debug/stockzero/actions/runs/48213231524): Linux 331 tests in50.619s, Windows 331 in49.981s, macOS 331 in58.744s. All jobs succeeded, including CLI/worker and monitoring stress. Linux also passed native LibreOffice and core advisory checks (61packages/62queries, NO_INDEXED_MATCHES). [Structured observed evidence](validation/phase2_remaining/ci.json) records every step separately from the earlier release.

Local full regression passed 331 tests in260.812s while independent validation and release workloads ran concurrently. All 22 exposed workbook hashes/quantities/calibration metrics remained unchanged; the native fixture preserved7sheets,12units and INR6. The standalone Chrome157 audit passed all 9 combinations of three states (empty intake, imported intake, reviewed draft) and widths390/768/1280. It exercised real file inputs, source-before-profile upload, import, forecast, absent-commitment confirmation, constrained plan, reviewer notes and the enabled reviewed workbook download. The service-measure selector was present in the reviewed state. [Aggregate evidence](validation/phase2_remaining/summary.json) records the controls, accessibility-tree names and Tab-focus counts.

Browser testing exposed the saved-profile integration bug fixed in this increment. Subsequent audit retries also corrected the developer audit itself: native dropdown opening is required before selecting a React option, collapsed expander content must be excluded from visible-control checks, and DOM file inputs can rerender during uploads. A stopped temporary app caused an explicit connection-refused audit failure; the final audit ran against the restarted local app. Earlier incomplete/failed logs remain in ignored output; they are not represented as passing evidence. The final tool adds no production dependency and never attaches to a user's browser profile.

Native Windows Excel/macOS spreadsheet UI, Windows ACL assurance and full screen-reader/WCAG certification remain unverified.
