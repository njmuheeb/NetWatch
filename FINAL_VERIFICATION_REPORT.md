# NetWatch Final Verification

- **Version:** `1.0.0`
- **Repository:** [njmuheeb/NetWatch](https://github.com/njmuheeb/NetWatch)
- **Production branch:** `main`

NetWatch is an IPv4 troubleshooting and monitoring CLI for IT support. It
inspects local configuration, checks explicitly authorized targets, monitors
manually entered devices, and produces local HTML, JSON, CSV, and XLSX reports.
It does not discover devices automatically.

## Implementation

- A completed ICMP check with no replies can be `OFFLINE`. A missing utility,
  permission error, failed subprocess, or uninterpretable result instead
  produces `PROBE_ERROR`. Error context is logged and reported separately; it
  cannot add measured uptime, downtime, or loss. When there are no measured
  checks, console and HTML show unavailable values, JSON uses `null`, and the
  spreadsheet exports leave measurement cells empty. Existing recorded checks
  are not reclassified.
- IPv4 validates in canonical dotted-decimal form across the CLI, DNS,
  diagnostics, and saved targets. Valid DNS names remain supported. Conflicting
  CLI actions, an orphan `--no-live`, and invalid runtime settings are rejected.
- The JSON device store refuses stale writes on local filesystems. The activity
  viewer tolerates damaged UTF-8, Windows inventory selects a valid IPv4 gateway,
  and live reports retain probe error details without changing the stored history.

## Verification

The Windows baseline was **237 passed**. Windows 10 with CPython **3.14.11**
collected and passed **348 tests** with no failures, skips, or warnings.
Editable install, `pip check`, `compileall`, Ruff correctness lint, scoped
formatting, and Git whitespace checks passed. No static type checker is
configured. A separately built wheel included the license and entry point
and started successfully outside the checkout.

| Candidate CI environment | Interpreter | Result |
| --- | --- | --- |
| Windows | CPython 3.14.10 | 348 passed |
| Ubuntu | CPython 3.14.10 | 348 passed |
| Ubuntu 22.04 | CPython 3.8.18 | 348 passed |

The [candidate workflow run](https://github.com/njmuheeb/NetWatch/actions/runs/48310566696)
passed installation, dependency, syntax, installed CLI, and test checks in all
three jobs. The final PR checks are linked below. Live Windows smoke tests used
loopback ICMP, a temporary TCP listener, persisted monitoring, and parsed live
and no-live exports. A controlled missing-utility run showed `PROBE_ERROR`
and zero measured checks in monitoring and all report formats. The Linux
verification used the hosted CI environments and controlled network fixtures.

## Security and Dependencies

- Reviewed target validation, subprocess arguments and timeouts, atomic writes
  and local locking, report escaping, and private runtime paths. Publication
  and history scans flagged no credential patterns in the reviewed artifacts.
  Older network examples remain in history; the current gallery is redacted.
- `pip-audit` reported no known vulnerabilities in the resolved Windows release
  environment. The application itself was reviewed as editable source, not
  audited as a PyPI dependency. The same `openpyxl` and `et-xmlfile` versions
  resolved in CI; neither had a known advisory in this audit.
- The isolated Python 3.8 compatibility job resolved pip 25.0.1 and pytest
  8.3.5, which have known advisories: six distinct pip advisories and one pytest
  advisory (`PYSEC-2026-1845`). Patched versions of those tools require Python
  3.10 or newer. The legacy test job has read-only permissions, no persisted
  checkout credentials, and a runner-local pytest temp directory. This is a
  tooling limitation, not a claim that Python 3.8 is secure for production.
  Use maintained Python and patched development tools for normal work.

This was a source, dependency, and publication review, not a penetration test.
Logs, local inventory, and raw reports require private storage and redaction
before sharing. Reports are not encrypted or a single atomic bundle. Monitoring
is IPv4 and ICMP based; it does not prove application health or support
distributed inventory writers.

## Documentation and Changes

The [README](README.md), [changelog](CHANGELOG.md), [architecture guide](docs/architecture.md),
[troubleshooting guide](docs/troubleshooting.md), and [capture notes](docs/screenshots.md)
document installation, measured availability, diagnostics, and release
evidence. [SECURITY.md](SECURITY.md), [CONTRIBUTING.md](CONTRIBUTING.md), and
the GitHub issue and PR templates describe safe contributions. All ten gallery
PNGs and README references were checked; the monitoring, report, and test
captures were refreshed from genuine output.

The exact [changed-file list](https://github.com/njmuheeb/NetWatch/pull/2/files)
covers the CLI entry point, configuration, logging, models, network,
monitoring, troubleshooting, reports, UI, regression suites, packaging,
workflow, and documentation. The existing MIT license is unchanged.

The verified [GitHub About](https://github.com/njmuheeb/NetWatch) description is:

> Python CLI for IPv4 diagnostics, TCP service checks, device monitoring, and local reports.

Topics: `network-monitoring`, `network-troubleshooting`, `network-diagnostics`,
`it-support`, `python`, `cli`, `ccna`, and `tcp-ip`.

## Acceptance Checklist

- [x] Verified existing behavior, regression tests, and Windows/Linux CI coverage.
- [x] Separated probe errors from downtime and preserved historical samples.
- [x] Corrected shared IPv4 validation and confirmed reliability defects.
- [x] Reviewed security, dependencies, ignore rules, and published artifacts.
- [x] Verified installation, version, documentation, and GitHub metadata.
- [x] Created the final pull request and verified candidate CI.

The release candidate passed the checks above. The merge, exact post-merge
workflow, stable publication, and local synchronization are later delivery
gates. The following records are authoritative for publication rather than
claiming those events before this report is committed:

| Delivery gate | Evidence |
| --- | --- |
| Final checks, approval rules, and merge into `main` | [PR #2](https://github.com/njmuheeb/NetWatch/pull/2) |
| Post-merge CI on `main` | [Main push workflow runs](https://github.com/njmuheeb/NetWatch/actions/workflows/tests.yml?query=branch%3Amain+event%3Apush) |
| Stable release and exact post-merge run | [NetWatch v1.0.0](https://github.com/njmuheeb/NetWatch/releases/tag/v1.0.0) |
