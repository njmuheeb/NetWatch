# NetWatch - Architecture

This document describes how NetWatch is organised. It is written for
recruiters, maintainers and anyone curious about the design choices.

## High-level design

NetWatch follows a **layered, separation-of-concerns architecture**:

```
┌──────────────────────────────────────────────────────────┐
│                     Presentation layer                    │
│    ui/ (console menu, dashboard, topology, app screens)   │
├──────────────────────────────────────────────────────────┤
│                    Application layer                      │
│   main.py (CLI entry)  ·  reports/  ·  troubleshooting/   │
├──────────────────────────────────────────────────────────┤
│                    Business logic layer                   │
│    monitoring/ (device store, monitoring engine)          │
├──────────────────────────────────────────────────────────┤
│                  Networking / OS layer                    │
│    network/ (validators, DNS, ping, ports, info)          │
├──────────────────────────────────────────────────────────┤
│                   Infrastructure layer                    │
│   config/ · core/ (logging) · models/ · utils/            │
└──────────────────────────────────────────────────────────┘
```

Each layer only depends on the layers beneath it:

* **UI code never talks to the OS directly** - it calls into the
  `network`, `monitoring`, `troubleshooting` and `reports` packages.
* **Business logic never prints to the terminal** - screens are
  rendered by the UI layer.
* **Networking code never trusts user input** - every target passes
  through `network/validators.py` first.
* **Reports and the UI are driven by plain JSON-safe dictionaries**,
  which also makes the report formats trivial to extend.

## Package map

### `netwatch.config`
Configuration resolution with three override layers:

1. built-in defaults (`config/defaults.py`),
2. optional `netwatch.json` config file (`--config`),
3. `NETWATCH_*` environment variables / `.env` file.

`AppConfig` resolves all relative paths against the project root and
creates the `data/`, `logs/` and `reports/` directories at startup.

### `netwatch.core`
* `activity.py` - configures Python `logging` (file + console) and
  provides `ActivityLog`, a thread-safe CSV activity journal used by the
  in-app log viewer.

### `netwatch.models`
Plain dataclasses shared by every layer:

* `Device` - an authorized monitoring target plus its runtime metrics.
* `PingResult`, `PortResult`, `DnsResult` - check outcomes.
* `Finding` - one rule-based troubleshooting observation.

### `netwatch.network`
Everything that touches the OS networking facilities:

| Module | Responsibility |
|---|---|
| `validators.py` | IPv4 / hostname / port validation. Security boundary. |
| `dns_utils.py` | A/AAAA resolution and reverse (PTR) lookups. |
| `ping.py` | Cross-platform ICMP ping via the OS `ping` tool + output parser. |
| `ports.py` | TCP connect checks for well-known services. |
| `info.py` | Interface / gateway / DNS collection (Windows + Linux parsers). |

**Why parse the OS `ping` instead of sending ICMP directly?** Sending raw
ICMP requires administrator/root privileges and platform-specific code.
Invoking the system ping tool works unprivileged on Windows and Linux, and
keeps the project 100% standard-library.

### `netwatch.monitoring`
* `store.py` - `DeviceStore`: thread-safe, validated, JSON-persisted CRUD
  for the list of authorized devices. Writes are atomic.
* `engine.py` - `MonitorEngine`: periodic probing cycles using a bounded
  thread pool, metric updates and status derivation.
* `summary.py` - dashboard aggregates (totals, online/offline counts,
  average latency, recent failures).

### `netwatch.troubleshooting`
* `engine.py` - pure rule engine (`evaluate(context) -> [Finding]`).
  Fully unit-testable because it has zero I/O.
* `assistant.py` - `run_troubleshooting()`: orchestrates DNS + ping + port
  checks for one target and feeds the rule engine.

### `netwatch.reports`
* `service.py` - collects the report data (live or stored) and exports
  JSON, CSV and HTML.
* `templates.py` - self-contained HTML template with embedded CSS. Every
  dynamic value is HTML-escaped.

### `netwatch.ui`
* `console.py` - ANSI colors, safe input prompts, status rendering.
* `dashboard.py` - overview cards + device state table.
* `app.py` - `NetWatchApp`: the interactive menu-driven application.

### `netwatch.main`
Argument parsing and process entry point (`python -m netwatch`).

## Key flows

### Connectivity test (single target)
```
validate target → resolve DNS → reverse lookup → ping → print metrics
```

### Monitoring cycle
```
engine.run_one_cycle()
  └─ ThreadPoolExecutor: probe each enabled device
       └─ probe_device(): ping → record_probe() → derive_status()
  └─ persist store + activity log
```

### Report generation
```
generate_report()
  └─ build_report_data()
       ├─ collect_network_info()            (local facts)
       └─ for each device: run_troubleshooting()  (live checks)
  └─ write JSON / CSV / HTML
```

## Concurrency model

Monitoring uses a single `ThreadPoolExecutor` per cycle with a bounded
number of workers (default 5). Each probe is independent, so a slow or
unreachable device cannot delay the others. The `DeviceStore` uses a
re-entrant lock; all mutations (add/edit/delete/save) are synchronized.

## Cross-platform notes

| Capability | Windows | Linux |
|---|---|---|
| Interface/MAC info | `ipconfig /all` | `ip -o addr/link`, `/sys/class/net`, `/proc` fallback |
| Default gateway | `ipconfig /all` | `ip route` / `/proc/net/route` |
| DNS servers | `ipconfig /all` | `/etc/resolv.conf` |
| Ping | `ping -n -w` | `ping -c -W` |
| ANSI colors | enabled via `SetConsoleMode` | native |

All parsers are pure functions with unit tests, so both platforms are
continuously verified without needing the actual OS.

## Error-handling philosophy

* Every OS call is wrapped; failures degrade to "not available" instead
  of crashing.
* User input is re-validated at every entry point.
* File writes are atomic; corrupt state files load as empty.
* The UI catches unexpected exceptions, logs them, and returns to the
  menu instead of terminating.
