# NetWatch - Architecture

NetWatch separates network I/O, monitoring state, diagnostic rules, and
presentation. The interactive menu and CLI flags use the same operations.

## High-level design

```mermaid
flowchart TD
    Main["main.py: CLI entry point"] --> Config["config/: settings and runtime paths"]
    Main --> UI["ui/: menu and one-shot operations"]
    UI --> Network["network/: local inventory, DNS, ICMP, TCP"]
    UI --> Monitor["monitoring/: device store and probe cycles"]
    UI --> Troubleshoot["troubleshooting/: diagnostics and rules"]
    UI --> Report["reports/: snapshot and exporters"]
    Monitor --> Network
    Monitor --> Store["Device store JSON"]
    Monitor --> Log["core/: activity log"]
    Troubleshoot --> Network
    Report --> Monitor
    Report --> Troubleshoot
    Report --> Network
    Report --> Formats["HTML, JSON, CSV, XLSX"]
```

The I/O routines return typed results from `models/`. The UI renders those
results, the troubleshooting engine evaluates a diagnostic context without I/O,
and the report service converts the snapshot into a shared export structure.

## Package map

### `netwatch.config`
`AppConfig` applies defaults, JSON, `.env`, and then `NETWATCH_*` process
variables. The most specific source wins. `.env` accepts the prefixed keys
from `.env.example` and existing bare keys; a prefixed key wins when both
appear in the same file. An explicit `--config` that cannot be parsed or
read fails startup instead of silently using a fallback.
Consumed numeric settings and directory paths are validated before NetWatch
creates runtime directories or starts probes.

Relative runtime paths resolve against the source checkout root, or against the
current working directory for an installed wheel outside the checkout. They
do not resolve relative to the JSON file. Set `NETWATCH_DATA_DIR`,
`NETWATCH_LOG_DIR`, and `NETWATCH_REPORT_DIR` to absolute directories for a
demo. An explicit root and injected environment mapping isolate tests from
the caller's working directory and configured runtime paths.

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
* `store.py` - `DeviceStore`: thread-safe validated CRUD for approved targets.
  JSON writes are atomic. Invalid records do not become probe targets; a damaged
  inventory stays read-only until repaired and reloaded.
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
Argument parsing and process entry point for both `python -m netwatch` and
the installed `netwatch` command. Interactive prompts cancel on closed input;
bounded monitor runs accept only a positive cycle count.

## Key flows

### Connectivity test (single target)
```text
validate -> resolve hostname to IPv4 or accept literal address
         -> optionally attempt PTR for a non-loopback literal -> ping -> print metrics
```

### Monitoring cycle
```text
MonitorEngine.run()
    -> run_one_cycle(): ping each enabled device in a worker pool
    -> measured result: record loss, latency, success/failure counts, and status
    -> execution error: retain error context without recording a sample
    -> append activity, render the cycle, and save the store
```

Uptime is successful measured checks divided by all measured checks. An
execution error changes the displayed status to `PROBE_ERROR`, but does not
change measured counters, the last measured check, or packet-loss statistics.
With no measured results, uptime is unavailable. The device record keeps a
bounded measurement history and the latest probe error separately; earlier
stored measurements are not inferred or reclassified.

### Report generation
```text
generate_report()
    -> collect local system and interface inventory
    -> live: run troubleshooting once per enabled device, refresh snapshot metrics
    -> no-live: use persisted metrics, omit live evidence and findings
    -> write reports for local use; open the HTML separately in a browser
```

Live diagnostics update a copy of each enabled device for the report without
changing the monitor's in-memory or persisted device metrics.
Both report modes contain potentially identifying data. For default output
paths and instructions on what to redact, see [security](security.md).

## Concurrency model

Monitoring uses a single `ThreadPoolExecutor` per cycle with a bounded
number of workers (default 5). Probes can run in parallel, but a cycle must
finish before the next begins. The `DeviceStore` uses a re-entrant lock for
state operations and atomically replaces its JSON file. On a local disk,
NetWatch also locks writes across processes and rejects saves from a stale
snapshot. Reload or restart after an external inventory change. This is not a
multi-writer database or distributed lock. Live report diagnostics are sequential.

## Cross-platform notes

| Capability | Windows | Linux |
|---|---|---|
| Interface/MAC info | `ipconfig /all` | `ip -o addr` and `ip -o link` |
| Default gateway | `ipconfig /all` | `ip route` / `/proc/net/route` |
| DNS servers | `ipconfig /all` | `/etc/resolv.conf` |
| Ping | `ping -n -w` | `ping -n -c -W` |
| ANSI colors | enabled via `SetConsoleMode` | native |

Parser tests exercise Windows and Linux output formats on either operating
system. The [test workflow](../.github/workflows/tests.yml) validates the
suite on both platforms; the gallery's live demos were captured on Windows.

## Error-handling philosophy

* Missing or unsupported network data can appear as unavailable fields;
  check failures are represented in diagnostic results and logs.
* Device-state JSON writes are atomic. A damaged store may load as empty or
  show only valid entries, but writes are blocked and failed changes reported.
  Reports are independent file writes, not an atomic bundle.
* The interactive menu catches action errors, logs them, and returns control
  to the operator.
