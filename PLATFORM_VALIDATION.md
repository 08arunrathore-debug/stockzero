# Desktop validation scope

[CI](.github/workflows/tests.yml) runs the full deterministic suite on Linux, Windows and macOS. No checkpoint is downloaded. Linux additionally opens/resaves a fixture in native LibreOffice and runs dependency advisory checks. All platforms run CLI/worker smoke, strict source checks and monitoring stress assertions. A configured job is not a passing result; the final release evidence records observed remote status.

macOS uses the same upstream Torch version without the Linux/Windows `+cpu` wheel tag. [The preparation script](tools/prepare_ci_requirements.py) changes only that local version tag; it does not relax any other package pin. Installation or test failures fail the job. Neural checkpoint execution is separately measured on Linux and is not certified on other desktops.

POSIX file mode assertions run on POSIX. Windows still runs record persistence, exact content, path rejection and cleanup tests; POSIX `0600` has no equivalent Windows ACL proof. Temporary-root aliases used by macOS are normalized while user-created links below that root remain rejected. Worker-start tests allow a bounded startup period on slower desktops.

[Adversarial fixtures](tests/test_phase2_hardening.py) cover Windows/POSIX archive names, symlink metadata, external relationships, XML entities and aliased unsafe Python execution. [Backup tests](tests/test_phase2_backup.py) cover checksum corruption, extra/unsafe entries, duplicates, failed restore cleanup, bounds, saved-record links and exponent overflow. These tests strengthen specific invariants; they are not exhaustive security certification.

Native Windows Excel/macOS spreadsheet UI, Windows ACL equivalence, browser accessibility and arbitrary neural scale remain unverified. Linux Streamlit AppTest and native LibreOffice checks do not establish those claims.

The first full desktop run (`48074971070`, source `daf666b`) passed Linux and exposed Windows defects that the earlier six-test smoke had missed. Corrections use portable Decimal weighted pooling instead of relying on extended `longdouble`, canonicalize both sides of retest-relative paths, permit reopening temporary mock checkpoints, and use an ASCII currency-code fallback only for incompatible console encodings. The hostile backslash ZIP fixture now preserves its intentionally unsafe member name on Windows instead of being sanitized by its constructor. These fixes retain the full suite; failing tests were not removed. [CI evidence](validation/phase2_finish/ci.json) records attempts and actual outcomes separately from local results.
