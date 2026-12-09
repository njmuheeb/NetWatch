# NetWatch - Architecture

NetWatch separates network I/O, monitoring state, diagnostic rules, and
presentation. The interactive menu and CLI flags use the same operations.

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

The I/O routines return typed results from `models/`. The UI renders those
results, the troubleshooting engine evaluates a diagnostic context without I/O,
and the report service converts the snapshot into a shared export structure.

## Package map

### `netwatch.config`
`AppConfig` starts with built-in defaults, then merges `netwatch.json` or
the JSON passed to `--config`. Recognized settings from process variables
such as `NETWATCH_MONITOR_INTERVAL` override JSON. For a root `.env` file,
the parser uses bare names such as `MONITOR_INTERVAL`; when both are present,
the bare dotenv value wins over the corresponding process variable. The
prefixed examples in `.env.example` are process variable names.

Relative runtime paths resolve against the inferred application root, not the
directory of the JSON file. Startup creates the configured data, log, and report
directories. Use absolute runtime paths to keep a demo or test run separate
from normal state, and check for conflicting `.env` values.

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
| `validators.py` | Syntax validation for IPv4 addresses, hostnames, and TCP ports. |
| `dns_utils.py` | IPv4 hostname resolution and reverse (PTR) lookups through the OS resolver. |
| `ping.py` | Cross-platform ICMP ping via the OS `ping` tool + output parser. |
| `ports.py` | TCP connect checks for well-known services. |
| `info.py` | Interface / gateway / DNS collection (Windows + Linux parsers). |

**Why parse the OS `ping` instead of sending ICMP directly?** Sending raw
ICMP requires administrator/root privileges and platform-specific code.
Invoking the system tool avoids implementing a raw ICMP socket and keeps the
networking code within the standard library. Availability and permissions
depend on the operating system's `ping` installation.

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
* `service.py` - collects local inventory and device metrics, then writes
  JSON, HTML, and four CSV tables (devices, connectivity, ports, and findings).
* `templates.py` - self-contained HTML renderer with embedded CSS and escaped
  display text. Escaping does not anonymize the data.
* `xlsx.py` - formats the snapshot as an Excel workbook using `openpyxl`.

### `netwatch.ui`
* `console.py` - ANSI colors, safe input prompts, status rendering.
* `dashboard.py` - overview cards + device state table.
* `app.py` - `NetWatchApp`: the interactive menu-driven application.

### `netwatch.main`
Argument parsing and process entry point (`python -m netwatch`).

## Key flows

### Connectivity test (single target)
```text
validate -> resolve hostname to IPv4 or accept literal address
         -> attempt PTR lookup for a literal -> ping -> print metrics
```

### Monitoring cycle
```text
MonitorEngine.run()
    -> run_one_cycle(): ping each enabled device in a worker pool
    -> record loss, latency, success/failure counts, and status
    -> append activity, render the cycle, and save the store
```

Uptime is the percentage of successful probes. The persisted device record
contains counters and a bounded recent history, not a historical database.

### Report generation
```text
generate_report()
    -> collect local system and interface inventory
    -> live: run troubleshooting once per enabled device, refresh snapshot metrics
    -> no-live: use persisted metrics, omit live evidence and findings
    -> write reports for local use; open the HTML separately in a browser
```

The live diagnostic can add a check to the metrics displayed in the report;
the report service does not save those refreshed metrics to the device store.
Both report modes contain potentially identifying data. For default output
paths and instructions on what to redact, see [security](security.md).

## Concurrency model

Monitoring uses a single `ThreadPoolExecutor` per cycle with a bounded
number of workers (default 5). Probes can run in parallel, but a cycle must
finish before the next begins. The `DeviceStore` uses a re-entrant lock for
state operations and atomically replaces its JSON file. Live report
diagnostics are sequential.

## Cross-platform notes

| Capability | Windows | Linux |
|---|---|---|
| Interface/MAC info | `ipconfig /all` | `ip -o addr/link`, `/sys/class/net`, `/proc` fallback |
| Default gateway | `ipconfig /all` | `ip route` / `/proc/net/route` |
| DNS servers | `ipconfig /all` | `/etc/resolv.conf` |
| Ping | `ping -n -w` | `ping -c -W` |
| ANSI colors | enabled via `SetConsoleMode` | native |

Parser tests exercise Windows and Linux output formats. The full-suite
verification in the [README](../README.md) covers Windows; it does not imply
that both operating systems were exercised end to end.

## Error-handling philosophy

* Missing or unsupported network data can appear as unavailable fields;
  check failures are represented in diagnostic results and logs.
* Device-state JSON writes are atomic, and a corrupt store can load as empty.
  Reports are independent file writes, not an atomic bundle.
* The interactive menu catches action errors, logs them, and returns control
  to the operator.
