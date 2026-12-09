# NetWatch

**Local network diagnostics and device monitoring for IT support.**

[![Python 3.8+](https://img.shields.io/badge/Python-3.8%2B-3776AB)](pyproject.toml)
[![MIT License](https://img.shields.io/badge/License-MIT-2f855a)](LICENSE)
[![Tests on main](https://github.com/njmuheeb/NetWatch/actions/workflows/tests.yml/badge.svg?branch=main)](https://github.com/njmuheeb/NetWatch/actions/workflows/tests.yml?query=branch%3Amain)

When a service stops responding, one ping cannot tell you whether the local
configuration, name resolution, network path, or TCP listener is at fault.
NetWatch gives a technician a consistent way to collect that evidence, track
changes on a known device list, and hand off a point-in-time report.

**Version 1.0.0** | [GitHub Releases](https://github.com/njmuheeb/NetWatch/releases) |
[Changelog](CHANGELOG.md) | [Verification report](FINAL_VERIFICATION_REPORT.md)

[Demo gallery](#screenshots--demo) | [Quick start](#quick-start) |
[Architecture](#architecture) | [Verification](#testing-and-verification)

## Project Objectives

- Use IPv4 addressing, subnetting, gateways, and DNS to establish a baseline.
- Keep ICMP reachability, packet loss, and TCP service reachability distinct.
- Turn observations into troubleshooting steps, monitoring history, and a local
  support report without automatic discovery, credentials, or a hosted service.

## Key Features

| Feature | What it shows |
| --- | --- |
| Local network inventory | Interfaces, IPv4 addressing, subnet calculations, gateway, configured DNS, and system information |
| Connectivity test | Name resolution as applicable, ICMP replies, packet loss, and min/avg/max round-trip time |
| TCP service check | Open, refused, or timed-out TCP connections on one explicit host, using common or custom ports |
| Troubleshooting assistant | Severity-ranked findings and next steps based on DNS, ICMP, latency, loss, and conditional TCP/80 and TCP/443 checks |
| Device monitoring | Manually configured targets, periodic ICMP measurements, explicit probe errors, and success ratios based only on measured checks |
| Console views | Dashboard, logical device topology, activity history, and configuration summary |
| Reporting | Self-contained HTML, JSON, four CSV tables, and an Excel workbook written with `openpyxl` |

## Screenshots / Demo

These captures show actual Windows command output and a live HTML report for
`Local Computer` at `127.0.0.1`. All demo probes stayed on loopback. Host and
network identifiers were removed from the public copies. See the
[capture notes](docs/screenshots.md) for results, scope, and reproduction steps.

![NetWatch interactive menu at the selection prompt](docs/screenshots/01-interactive-menu.png)

<details>
<summary>Network information, connectivity, TCP service check, and troubleshooting</summary>

![Local network inventory with identifying fields redacted](docs/screenshots/02-network-information.png)

![Loopback connectivity check showing four ICMP replies and zero loss](docs/screenshots/03-connectivity-test.png)

![TCP port 8080 open on the temporary loopback listener](docs/screenshots/04-port-service-check.png)

![Troubleshooting findings separating ICMP reachability from TCP service availability](docs/screenshots/05-troubleshooting.png)

</details>

<details>
<summary>Monitoring session and live HTML report</summary>

![Two monitoring cycles for Local Computer and the console dashboard](docs/screenshots/06-monitoring-results.png)

![Live HTML report overview showing one online device and its connectivity results](docs/screenshots/07-report-overview.png)

![HTML network and interface details with identifying values redacted](docs/screenshots/08-report-network-details.png)

</details>

<details>
<summary>Test results and VS Code project structure</summary>

![Pytest summary: 348 passed on Windows with Python 3.14.11](docs/screenshots/09-test-results.png)

![NetWatch packages and test files in the VS Code Explorer](docs/screenshots/10-project-structure.png)

</details>

## Installation

Use Git, a Python virtual environment, a recent `pip`, and the system `ping`
command. NetWatch declares **Python 3.8+**; use a currently maintained Python
release for day-to-day work. On Linux, install your distribution's `ping` and
`ip` tools for connectivity and full interface inventory. No elevation is
needed for the project install.

```bash
git clone https://github.com/njmuheeb/NetWatch.git
cd NetWatch
```

### Windows PowerShell

```powershell
python -m venv .venv
.\.venv\Scripts\python.exe -m pip install -e .
.\.venv\Scripts\python.exe -m netwatch
```

### Linux

```bash
python3 -m venv .venv
.venv/bin/python -m pip install -e .
.venv/bin/python -m netwatch
```

## Quick Start

Use the virtual environment's interpreter in place of `python` if it isn't on
your `PATH`. Start with `--help`, inspect local network settings with `--info`,
and try loopback before checking an authorized device. Keep raw output private.

```bash
python -m netwatch --help
python -m netwatch --info
python -m netwatch --check 127.0.0.1
```

## CLI Usage

`python -m netwatch` opens the menu. The installed `netwatch` command runs the
same entry point. Use `--help` for the full list of supported arguments.

| Command | Purpose |
| --- | --- |
| `python -m netwatch --ports 127.0.0.1 --port 8080` | Check only TCP/8080. `OPEN` requires a local listener. |
| `python -m netwatch --troubleshoot 127.0.0.1` | Check ICMP, then TCP/80 and TCP/443 if ICMP replies arrive. |
| `python -m netwatch --list-devices` | Verify the active inventory before monitoring. |
| `python -m netwatch --report --no-live` | Export stored device metrics without live device diagnostics. |

Explicit `--port` values replace the normal defaults. Invalid explicit ports
are rejected instead of falling back to broader checks. Provide one action per
invocation; `--no-live` modifies only `--report`. Literal IPv4 addresses must be
in standard dotted-decimal form. Invalid numeric input is rejected before DNS.

## Troubleshooting Workflow

1. **Establish a baseline.** Inspect local inventory (`2`) and use a
   single-target connectivity check (`3`) to distinguish resolution from reachability.
2. **Check the expected service.** Use the TCP check (`4`) and the troubleshooting
   assistant (`5`) to narrow the problem and choose the next confirmation step.
3. **Confirm the finding.** An open TCP port is not proof that the application
   protocol works. A missed ICMP reply does not establish that a host is down.
   Compare the findings with service configuration or local logs before acting.

See the [troubleshooting guide](docs/troubleshooting.md) for setup and common
failure cases.

## Monitoring Workflow

Use a [fresh runtime directory](docs/screenshots.md#reproduce-the-loopback-demo)
for a demo, and confirm `--list-devices` contains only the intended entries.
Monitoring and live reports use **every enabled entry**.

```bash
python -m netwatch --add-device "Local Computer" 127.0.0.1 PC
python -m netwatch --list-devices
python -m netwatch --monitor-cycles 2
```

The menu equivalents are Device Management (`6`) and Start Monitoring (`7`).
The default monitoring interval is 30 seconds. Use Dashboard (`1`) to review
statuses, loss, and recent activity. Use `--config PATH` for JSON settings and
see [configuration sources](docs/architecture.md#netwatchconfig) for profile
and runtime path precedence.

**Uptime** is the percentage of measured checks that received at least one
reply. A completed check with no replies counts as `OFFLINE`; it does not
prove the device itself is down. A local execution failure such as a missing
`ping` or permission denial is `PROBE_ERROR`. It is logged but does not count
as downtime, change the last measured packet loss, or enter the uptime ratio.
Uptime and loss are shown as unavailable where no measurement exists. Existing
historical checks are not reclassified.

## Report Generation

Run `python -m netwatch --report` or choose Generate Report (`A`) in the menu.
The default destination is `reports/`; open the HTML file locally. The live
mode adds one troubleshooting pass per enabled device to the snapshot. With
`--no-live`, no device probes run, but the report still includes local inventory.
Reports show probe-error context separately from measured availability. In
particular, a missing result is not exported as a measured 0% loss or 100% uptime.

| Format | Use |
| --- | --- |
| HTML | Read a self-contained summary, inventory, and available check details. |
| JSON | Parse the complete structured snapshot. |
| CSV | Import separate devices, connectivity, ports, and findings tables. |
| XLSX | View the same evidence alongside a formatted summary in a workbook. |

## Architecture

Python's standard library handles DNS, ICMP via the OS `ping` tool, TCP
connections, configuration, and the core exports. `openpyxl` produces XLSX;
`pytest` exercises the application and GitHub Actions runs the test matrix.

| Layer | Responsibilities |
| --- | --- |
| `main.py`, `ui/` | Argument parsing, interactive menu, dashboard, and logical device view |
| `network/` | Target validation, OS interface collection, DNS, system ping, and TCP connections |
| `monitoring/`, `troubleshooting/` | Device persistence, periodic probes, metric aggregation, and pure diagnostic rules |
| `reports/` | Assemble stored or live data and write JSON, CSV, HTML, and XLSX |
| `config/`, `core/`, `models/`, `utils/` | Configuration, activity logging, typed results, and shared file helpers |

```text
.github/workflows/   Automated test workflow
docs/                Operator guides and screenshot gallery
src/netwatch/        Application and report exporters
tests/               Regression and unit tests
pyproject.toml       Package, entry points, and test configuration
```

The [architecture guide](docs/architecture.md) covers data flow, runtime paths,
and configuration precedence.

## Testing and Verification

**Verified on Windows with Python 3.14.11: 348 tests passed.**

```bash
python -m pip install -e ".[dev]"
python -m pytest
```

The tests exercise Windows and Linux parser fixtures, CLI input, device
persistence, monitoring, and report safety without requiring a public target
or real host inventory. The [test workflow](.github/workflows/tests.yml) runs
dependency, compilation, CLI, and test checks on Windows and Linux.

## Security and Privacy

NetWatch accepts one explicit target or a manually managed device list. Target
validation is not authorization. Use it only against systems you own or have
permission to test. Reports, device state, and logs can contain private
infrastructure data even when no live checks run. See the
[security guide](docs/security.md) before sharing any output and the
[disclosure policy](SECURITY.md) for security reports.

## Limitations

- Probe targets are IPv4 addresses or hostnames resolved to IPv4. Devices are
  entered manually; the topology view does not discover hosts or physical links.
- Monitoring is ICMP-based, not a guarantee of service availability. Reported
  uptime is a check-success ratio, not continuous elapsed uptime.
- Reports are snapshots, not a historical metrics database. NetWatch does not
  implement SNMP, scheduled service mode, or alert delivery.
- OS commands and their output matter. Localized Windows `ping` or `ipconfig`
  output may not parse as expected. Uninterpretable ping output is not a
  measured availability result.

## Future Enhancements

Possible extensions, not implemented today: historical latency trends,
notifications on state changes, and IPv6 probe support.

## License and Attribution

[NetWatch Contributors](https://github.com/njmuheeb/NetWatch/graphs/contributors)
maintain the project under the [MIT License](LICENSE).
