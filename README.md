# NetWatch

**Local network diagnostics and device monitoring for IT support.**

NetWatch is a Python command-line toolkit for investigating connectivity issues
on Windows and Linux. It helps a technician separate local configuration
problems, failed name resolution, missing ICMP replies, and unavailable TCP
services. Use it to check a single target, observe a manually maintained device
list, and export a point-in-time report for a support handoff.

The project demonstrates IPv4 subnetting, DNS and reverse DNS, ICMP latency and
loss, TCP reachability, and rule-based diagnosis. Results stay local; no hosted
account or API key is required.

## Features

| Feature | What it shows |
| --- | --- |
| Local network inventory | Interfaces, IPv4 addressing, subnet calculations, gateway, configured DNS, and system information |
| Connectivity test | Name resolution as applicable, ICMP replies, packet loss, and min/avg/max round-trip time |
| TCP service check | Open, refused, or timed-out TCP connections on one explicit host, using common or custom ports |
| Troubleshooting assistant | Severity-ranked findings and next steps based on DNS, ICMP, latency, loss, and conditional TCP/80 and TCP/443 checks |
| Device monitoring | Manually configured devices, periodic ICMP checks, status and latency, and uptime as the share of successful checks |
| Console views | Dashboard, logical device topology, activity history, and configuration summary |
| Reporting | Self-contained HTML, JSON, four CSV tables, and an Excel workbook written with `openpyxl` |

## Screenshots / Demo

These Windows captures show real command output and a rendered live HTML
report. The port check, troubleshooting, and monitoring use loopback; the
public connectivity demo shows ICMP to `8.8.8.8`. Host and network identifiers
were removed before rendering the public copies. See the
[capture notes](docs/screenshots.md) for the commands and scope.

![NetWatch interactive menu at the selection prompt](docs/screenshots/01-interactive-menu.png)

<details>
<summary>Network information, connectivity, TCP service check, and troubleshooting</summary>

![Local network inventory with identifying fields redacted](docs/screenshots/02-network-information.png)

![Public connectivity check showing four ICMP replies and zero loss](docs/screenshots/03-connectivity-test.png)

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

![Pytest summary showing 85 tests passed on Windows with Python 3.14.11](docs/screenshots/09-test-results.png)

![NetWatch packages and test files in the VS Code Explorer](docs/screenshots/10-project-structure.png)

</details>

## Installation

NetWatch declares **Python 3.8+** and uses the system `ping` command. Linux
interface collection uses `ip` where available, with partial local-file
fallbacks. Installation includes `openpyxl` for XLSX export; the diagnostics
and other report formats use the Python standard library.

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

## Usage

Use the virtual environment's interpreter in place of `python` if the
environment isn't active. Keep raw terminal output and generated reports
private. Run checks only against targets and services you are authorized to
test. These examples use loopback, not a subnet or an external service.

```bash
# Interactive menu
python -m netwatch

# Local inventory and single-target diagnostics
python -m netwatch --info
python -m netwatch --check 127.0.0.1
python -m netwatch --ports 127.0.0.1 --port 8080
python -m netwatch --troubleshoot 127.0.0.1
```

Valid `--port` arguments replace the default port list. The example shows an
open result only if a service is listening on loopback TCP/8080. A TCP handshake
does not verify the application protocol, and a missed ping does not by itself
prove the target is down.

## Workflow

1. **Establish a baseline.** Inspect local inventory (`2`) and use a
   single-target connectivity check (`3`) to distinguish resolution from reachability.
2. **Check the expected service.** Use the TCP check (`4`) and the troubleshooting
   assistant (`5`) to narrow the problem and choose the next confirmation step.
3. **Observe an authorized device.** Add it under Device Management (`6`),
   start monitoring (`7`), and review status and activity on the dashboard (`1`).
4. **Export evidence.** Use Generate Report (`A`) and open the HTML file locally.
   Share only a reviewed, redacted copy if the report leaves your environment.

For a bounded local demo, use a fresh device store. Check `--list-devices`
before starting; monitoring and live reports use **every enabled entry**.

```bash
python -m netwatch --add-device "Local Computer" 127.0.0.1 PC
python -m netwatch --list-devices
python -m netwatch --monitor-cycles 2
python -m netwatch --report --no-live
python -m netwatch --report
```

The default monitoring interval is 30 seconds. Reports are written under
`reports/` by default. `--no-live` uses stored device metrics without running
device diagnostics, but still collects local system and interface information.
The live export refreshes report metrics with one additional diagnostic per
enabled device. See [security and privacy](docs/security.md) for the probe
scope, storage paths, and publishing checklist.

## Architecture

| Layer | Responsibilities |
| --- | --- |
| `main.py`, `ui/` | Argument parsing, interactive menu, dashboard, and logical device view |
| `network/` | Target validation, OS interface collection, DNS, system ping, and TCP connections |
| `monitoring/`, `troubleshooting/` | Device persistence, periodic probes, metric aggregation, and pure diagnostic rules |
| `reports/` | Assemble stored or live data and write JSON, CSV, HTML, and XLSX |
| `config/`, `core/`, `models/`, `utils/` | Configuration, activity logging, typed results, and shared file helpers |

The source is in `src/netwatch/`; `tests/` exercises parsers, rules, monitoring,
configuration, and exporters. See the [architecture guide](docs/architecture.md)
for data flow, runtime paths, and configuration precedence, and the
[troubleshooting guide](docs/troubleshooting.md) for interpreting findings.

## Testing

**Verified on Windows with Python 3.14.11: 85 passed.**

```bash
python -m pip install -e ".[dev]"
python -m pytest
```

Tests mock DNS, ping, and device diagnostics where appropriate. The suite also
uses real loopback TCP connections, and a report test collects local network
inventory into temporary files. It does not require a reachable public target.

## Limitations

- Probe targets are IPv4 addresses or hostnames resolved to IPv4. Devices are
  entered manually; the topology view does not discover hosts or physical links.
- Monitoring is ICMP-based, not a guarantee of service availability. Reported
  uptime is a check-success ratio, not continuous elapsed uptime.
- Reports are snapshots, not a historical metrics database. NetWatch does not
  implement SNMP, scheduled service mode, or alert delivery.
- OS commands and their output matter. Localized Windows `ping` or `ipconfig`
  output may not parse as expected.

**License:** [MIT](LICENSE).
