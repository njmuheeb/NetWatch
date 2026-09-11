# NetWatch

**Network Monitoring & Troubleshooting Toolkit** — a dependency-free,
cross-platform (Windows + Linux) Python application that discovers local
network information, tests connectivity, checks common services, monitors
authorized devices, applies rule-based troubleshooting, and generates
professional health reports.

![Python](https://img.shields.io/badge/Python-3.8%2B-blue)
![Platform](https://img.shields.io/badge/Platform-Windows%20%7C%20Linux-lightgrey)
![Dependencies](https://img.shields.io/badge/Runtime%20Dependencies-0-green)
![License](https://img.shields.io/badge/License-MIT-yellow)

---

## Overview

NetWatch is a practical network monitoring application built for the
day-to-day tasks of entry-level **Network Engineers**, **Network
Technicians**, **IT Support** and **SOC / Infrastructure** teams:

* See your own machine's network identity (IP, subnet, gateway, DNS,
  interfaces, MAC, OS).
* Test any host you care about with **ping**, **DNS** and **port
  checks**, with clear `ONLINE / OFFLINE / WARNING` results.
* Maintain a list of authorized devices and **monitor them over time**
  (status, latency, packet loss, uptime).
* Run a **rule-based troubleshooting assistant** that explains what is
  wrong and what to do next.
* Export everything to **JSON / CSV / HTML / Excel (XLSX)** reports you can
  attach to a ticket or present to a team.

Everything runs **locally**, uses **no paid services or API keys**, and needs
just one lightweight dependency (`openpyxl`, for the Excel report).

## Problem Statement

Junior network roles are expected to answer questions like:
*"Why is the printer offline? Is the router responding? Is our web
server actually serving HTTPS? Why is the connection to the file server
so slow?"*

Doing this manually means juggling `ipconfig`, `ping`, `nslookup`,
`netstat`, port checks and notes — then writing a report. NetWatch wraps
all of those fundamentals into one tool that *explains its reasoning*:
it shows you the numbers, interprets them with explicit rules, and gives
practical next steps. It is designed to demonstrate that you understand
TCP/IP fundamentals, not to replace enterprise monitoring platforms.

## Features

| # | Feature | What it does |
|---|---|---|
| 1 | Network information | Local IP, subnet, gateway, DNS, interfaces, MAC, hostname, OS details |
| 2 | Connectivity testing | Ping with packet-loss %, min/avg/max latency, DNS resolution, reverse DNS |
| 3 | Port / service checking | 22 SSH, 23 Telnet, 25 SMTP, 53 DNS, 80 HTTP, 110 POP3, 143 IMAP, 443 HTTPS, 445 SMB, 3389 RDP + custom ports |
| 4 | Device management | Add / edit / delete / test authorized devices with name, IP, type, description |
| 5 | Network monitoring | Periodic checks tracking status, latency, failures, and uptime % |
| 6 | Troubleshooting engine | Rule-based diagnosis with actionable suggestions |
| 7 | Topology / device view | Simple logical view of your network |
| 8 | Logging | Timestamped activity log with device / operation / result / error |
| 9 | Report generation | JSON, CSV, styled HTML and native Excel (XLSX) exports |
| 10 | Configuration | `netwatch.json` + `.env` + environment variables, no secrets |
| 11 | Dashboard | Totals, online/offline/warning counts, average latency, recent failures |
| 12 | Error handling | Graceful degradation on every platform/network failure |

## Screenshots / Demo

```
  NetWatch
  Network Monitoring & Troubleshooting Toolkit  v1.0.0
  --------------------------------------------------------------------------------------------

  Main menu
   1) Dashboard
   2) Network information
   3) Connectivity test (ping)
   4) Port / service check
   5) Troubleshoot a target
   6) Device management
   7) Start monitoring
   8) Topology / device view
   9) View logs
   A) Generate report
   C) Configuration summary
   0) Exit
```

Connectivity test output:

```
  Target : 192.0.2.1  (ipv4)
  DNS    : 192.0.2.1
  Pinging 192.0.2.1 with 4 requests...

  Result : ONLINE
  Packets   : 4/4 replies
  Loss      : 0.0%
  latency (ms) : min=1.0  avg=2.0  max=4.0
```

Troubleshooting output:

```
  CRITICAL  DNS resolution failed
  The hostname 'bad-host.invalid' could not be resolved to an IP address (NXDOMAIN).
    - Check the DNS server configured on this machine.
    - Try nslookup <hostname> / dig +short <hostname> to confirm the resolver answer.
    - ...
```

Reports: generate a styled, self-contained HTML file you can open in any
browser (see **Example Output** below).

## Architecture

```
ui/ ─────────── console menu, dashboard, topology
main.py ─────── CLI entry point
reports/ ────── JSON / CSV / HTML / XLSX exporters
troubleshooting/  rule engine + diagnostics orchestrator
monitoring/ ── device store + periodic monitoring engine
network/ ───── validators, DNS, ping, ports, interface info
config/ core/ models/ utils/   infrastructure + shared types
```

* Strict separation of UI, business logic, networking and reporting.
* Pure parsing/rule functions with no I/O — fully unit-testable offline.
* Detailed walkthrough: [`docs/architecture.md`](docs/architecture.md).

## Technologies Used

* **Python 3.8+** (tested on 3.14) — standard library at its core
  (`socket`, `ipaddress`, `subprocess`, `threading`, `concurrent.futures`,
  `logging`, `csv`, `json`, `platform`, `argparse`) plus one small runtime
  dependency, [`openpyxl`](https://pypi.org/project/openpyxl/), used only for
  the Excel (`.xlsx`) report export.
* Concepts demonstrated: **TCP/IP**, **IPv4**, **subnetting**, **DNS /
  reverse DNS**, **ICMP**, **TCP ports**, **latency**, **packet loss**,
  **network monitoring**, **troubleshooting**, **logging**, **thread
  pools**, **cross-platform automation** (Windows `ipconfig`/`ping`,
  Linux `ip`/`ping`), **Git/GitHub**.
* Testing: **pytest** (dev-only dependency).

## Installation

Requires **Python 3.8+** on Windows or Linux. No third-party runtime
packages.

```bash
git clone https://github.com/yourusername/NetWatch.git
cd NetWatch
python -m venv .venv
# activate:
#   Windows: .venv\Scripts\activate
#   Linux:   source .venv/bin/activate

# install the package (optional but recommended)
pip install -e .

# or run directly without installing (from the project root):
#   Windows PowerShell:
$env:PYTHONPATH = "src"
#   Linux/macOS:
export PYTHONPATH=src
```

## Windows Setup

```powershell
cd NetWatch
py -m venv .venv
.venv\Scripts\Activate.ps1
pip install -e .
netwatch --info
```

> If you see `Activate.ps1 cannot be loaded`, run PowerShell as
> administrator once:
> `Set-ExecutionPolicy -ExecutionPolicy RemoteSigned -Scope CurrentUser`

## Linux Setup

```bash
cd NetWatch
python3 -m venv .venv
source .venv/bin/activate
pip install -e .
netwatch --info
```

> `ping` requires the OS `ping` tool (present on virtually every
> distribution). No root/sudo privileges are needed.

## Usage

```bash
# Interactive menu
python -m netwatch

# Show local network information and exit
python -m netwatch --info

# Connectivity test (ping + DNS + reverse DNS)
python -m netwatch --check 8.8.8.8
python -m netwatch --check server.local

# Port / service check on one host (add custom ports with --port)
python -m netwatch --ports 192.168.1.1
python -m netwatch --ports 192.168.1.1 --port 8080 --port 8443

# Troubleshooting assistant
python -m netwatch --troubleshoot 192.168.1.1

# Manage the device list from the CLI
python -m netwatch --add-device "Core Switch" 192.168.1.2 Switch
python -m netwatch --list-devices
python -m netwatch --remove-device "Core Switch"

# Run N monitoring cycles, then exit (great for CI/demo)
python -m netwatch --monitor-cycles 2

# Generate reports (JSON + CSV + HTML + XLSX) with live checks
python -m netwatch --report

# Generate reports from stored metrics only (offline)
python -m netwatch --report --no-live
```

## Network Monitoring Workflow

1. **Add devices** (menu 6): give each device a name, IP/hostname, type
   (Router / Switch / Server / PC / Printer / Access Point / Firewall)
   and a description.
2. **Start monitoring** (menu 7): NetWatch probes every enabled device
   on an interval (default 30 s) and prints a live status table.
3. Each probe updates **status**, **latency**, **packet loss**, **uptime
   %**, last success/failure timestamps and consecutive failures.
4. Check the **Dashboard** (menu 1) for a summary: total/online/offline/
   warning devices, average latency and recent failures.
5. Export a **report** (menu A) to capture the current state.

Monitoring is strictly limited to your own device list — NetWatch never
discovers or probes arbitrary hosts.

## Troubleshooting Logic

The assistant runs **DNS → ping → web-port checks** for one target and
applies explicit rules:

| Situation | Finding |
|---|---|
| DNS fails (hostname) | Possible DNS problem → check resolver, `nslookup`, spelling |
| DNS OK, ping fails | Offline / ICMP blocked / firewall — verify with a TCP test |
| Ping OK, 443 closed | HTTPS service may be unavailable |
| Latency ≥ 150 ms | Possible congestion, routing or Wi-Fi quality issue |
| Latency ≥ 400 ms | Critical latency — run traceroute, check link saturation |
| Packet loss > 0% | Unstable connection — cables, Wi-Fi interference, WAN |
| HTTP open, HTTPS closed | Server may be serving plain HTTP only |

Each finding includes practical next steps. Full details:
[`docs/troubleshooting.md`](docs/troubleshooting.md).

## Security Considerations

* **No arbitrary command execution**: ping is invoked with argument
  lists, `shell=False`. Targets are validated (IPv4/hostname only) before
  reaching the OS.
* **Authorized targets only**: port checks require an explicit host; the
  monitor only probes your device list. No scanning, exploitation,
  evasion, or credential tools are included.
* **No secrets**: zero API keys, no passwords. `.env` is optional tuning
  and git-ignored.
* **Safe files**: atomic writes, sanitized file names, HTML-escaped
  reports.
* Full review: [`docs/security.md`](docs/security.md).

## Testing

```bash
pip install pytest
python -m pytest tests -v
```

78 tests covering:

* IP / hostname / port validation (including malicious input)
* ping output parsing (Windows + Linux sample output)
* DNS helpers (mocked socket)
* port states (open / closed / timeout)
* interface parsers (Windows `ipconfig`, Linux `ip`)
* device store CRUD, validation and persistence
* monitoring metrics, status transitions and engine cycles (mocked ping)
* troubleshooting rules (all decision branches)
* report generation (JSON/CSV/HTML/XLSX) and HTML escaping
* configuration precedence (defaults / JSON / .env / environment)

No real network is required for the test suite — networking is mocked.

## Example Output

Sample of a generated HTML report (structure; your numbers will differ):

```
NetWatch — Network Health Report
Generated 2026-09-07T18:06:07 · NetWatch v1.0.0 · host Example-Host

[3 devices] [2 online] [1 offline] [0 warning] [avg latency 5.5 ms]

System information
  Hostname: Example-Host · OS: Windows 11 · Machine: AMD64
Network information
  IP 192.0.2.10 /24 · Gateway 192.0.2.1 · DNS 192.0.2.53

Monitored devices
  ONLINE   Gateway       192.0.2.1   Router    uptime 80%  avg 6.0 ms
  ONLINE   Localhost     192.0.2.10        PC        uptime 80%  avg 0.0 ms
  OFFLINE  Unreachable   198.51.100.10   Server    uptime 0%

Connectivity results (live) · Port check results · Troubleshooting findings
```

Files written per run:

```
reports/netwatch_report_<timestamp>.json
reports/netwatch_report_<timestamp>.html
reports/netwatch_report_<timestamp>.xlsx
reports/netwatch_report_<timestamp>_{devices,connectivity,ports,findings}.csv
```

## Project Structure

```
NetWatch/
├── README.md
├── LICENSE
├── .gitignore
├── .env.example
├── requirements.txt
├── pyproject.toml
├── src/netwatch/
│   ├── __init__.py        (package metadata)
│   ├── __main__.py        (python -m netwatch)
│   ├── main.py            (CLI entry point)
│   ├── config/            (defaults, JSON/.env loading)
│   ├── core/              (logging, activity log)
│   ├── models/            (Device, PingResult, Finding, ...)
│   ├── network/           (validators, DNS, ping, ports, info)
│   ├── monitoring/        (device store, engine, dashboard stats)
│   ├── troubleshooting/   (rule engine + assistant)
│   ├── reports/           (JSON/CSV/HTML/XLSX generation)
│   ├── ui/                (console menu, dashboard, topology)
│   └── utils/             (safe JSON I/O, formatting)
├── tests/                 (85 unit tests, offline)
│   ├── test_network.py
│   ├── test_monitoring.py
│   ├── test_troubleshooting.py
│   ├── test_reports.py
│   └── test_config.py
├── docs/                  (architecture, troubleshooting, security)
├── data/                  (git-ignored device store)
├── logs/                  (git-ignored logs, .gitkeep only)
└── reports/               (git-ignored exports, .gitkeep only)
```

## Limitations

* **ICMP-based monitoring only** — a host that blocks ICMP will be
  reported offline (the troubleshooting guide explains how to interpret
  this).
* **No auto-discovery / topology discovery** — devices must be added
  manually; the topology view is a logical representation.
* **Simplified monitoring** — one probe (ping) per device per cycle;
  no SNMP, no agent metrics, no historical database.
* **Single-host port checks** — no multi-host sweep features (by design).
* **English OS output required** for ping/`ipconfig` parsing (Linux
  forces `LC_ALL=C`; localized Windows output may not parse).
* **IPv4-first** — IPv6 targets are not supported.
* Reports are point-in-time snapshots, not trend analysis.

## Future Improvements

* SQLite-backed metrics history with latency/loss trend charts.
* Optional SMTP/email notifications on device state changes.
* SNMP polling for devices that expose read-only MIBs.
* IPv6 support in validation, DNS and interface collection.
* Web UI dashboard (HTML report rendering is already in place).
* Configurable scheduled monitoring with daemon/service mode.
* Integration with Nmap only for **explicit, authorized** single-target
  checks (opt-in).

## Author

Built as a portfolio project for entry-level network engineering roles.
Covers TCP/IP fundamentals, DNS, ICMP, TCP services, monitoring,
troubleshooting, Python automation, logging and security-conscious
design. Contributions, feedback and star-forks are welcome.

---

**License:** MIT — see [`LICENSE`](LICENSE).
