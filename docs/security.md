# NetWatch - Security Review

Run NetWatch only against devices and services you own or have permission to
test. The application validates target syntax, not authorization. A reachable
address or public service is not permission to check unrelated TCP ports.

## Probe scope

| Operation | Network behavior |
| --- | --- |
| Connectivity check | Resolves a hostname to IPv4 or attempts reverse DNS for a non-loopback IPv4 literal, then pings one address. Loopback uses no PTR lookup. Other lookups use the OS resolver. |
| TCP service check | Connects to one explicit host on ten common ports by default. A valid custom list replaces the defaults; invalid explicit lists are rejected. A successful connection may read a short banner. |
| Troubleshooting | Runs DNS and ICMP checks, then tries TCP/80 and TCP/443 only if a ping reply arrives. It does not send application requests or authenticate. |
| Monitoring | Sends periodic ICMP requests to enabled entries in the device store. There is no subnet discovery or host sweep. |
| Reporting | Live mode runs troubleshooting for every enabled device. `--no-live` skips those device checks, but both modes collect local inventory. |

Inventory collection reads local OS configuration. It does not probe listed
gateways or DNS servers or select a route to a public endpoint. A report with
`--no-live` still contains that inventory and is not anonymized.

## Application safeguards

- Target validation accepts canonical IPv4 addresses or hostnames, not URLs,
  CIDR blocks, or command strings. Malformed numeric addresses are rejected
  instead of sent to the resolver. TCP port values are restricted to `1..65535`.
- NetWatch invokes the system `ping` with an argument list, not through a
  shell. The ping helper caps request counts; monitoring uses a bounded worker
  pool, and TCP connects and banner reads have timeouts.
- Device and report filenames are single components. Configurable directory
  roots are intentional; point them only at directories you control.
- Device JSON is replaced atomically. Damaged inventories are not overwritten
  and a failed CRUD write is reported rather than advertised as saved. A local
  write lock and revision check protect against stale NetWatch writers.
- HTML escapes displayed report values. XLSX stores leading `=` strings as
  text; CSV prefixes spreadsheet-like or control-leading text cells with an
  apostrophe. JSON retains the original value. These safeguards do not
  anonymize output or guarantee safe interpretation by every spreadsheet
  import tool.
- Diagnostics and HTML rendering need no hosted accounts or API keys. The
  installed package uses `openpyxl` for XLSX; `pytest` is a test dependency.

## Private artifacts

| Default path | What can be sensitive |
| --- | --- |
| `data/devices.json` | Device names, targets, IDs, descriptions, and monitoring history |
| `logs/netwatch.log`, `logs/netwatch_activity.csv` | Target names or addresses, operation results, errors, and local paths |
| `reports/netwatch_report_*` | Host and interface inventory, device details, measurements, probe errors, and sometimes service banners |
| Pytest temporary directories | Device and report fixtures; the suite uses synthetic inventory |

Git ignores default runtime paths, `.env` variants, and the root
`netwatch.json`. It cannot cover arbitrary custom output directories, already
tracked files, pasted output, or screenshots. Use private paths for a demo with
`NETWATCH_DATA_DIR`, `NETWATCH_LOG_DIR`, and `NETWATCH_REPORT_DIR`.
The activity CSV is an internal journal, not a spreadsheet report. Do not
treat its unredacted cells as safe public data.

## Known limits

The device store, logs, and reports are local files, not encrypted storage.
Reports are independent files, not an atomic bundle; a failed export may leave
partial output. A port check does not authenticate a service. An operator must
vet targets, protect runtime directories and exports, and check findings before
taking action. This is a source and publication review, not a penetration test.
The Python 3.8 CI job is an isolated compatibility check. Some fixed versions
of its development tools require newer Python; use a maintained interpreter
and current tooling for regular development.

## Publishing checklist

1. Keep the raw source files private. Make a new copy with hostnames, adapter
   names, MACs, real IP addresses and derived ranges, gateway and DNS details,
   usernames, personal paths, account details, and sensitive banners removed.
2. Capture only the redacted output. Keep the address bar, terminal working
   directory, unrelated tabs, accounts, and desktop notifications out of frame.
3. Review the rendered pixels and any image metadata before sharing. If sharing
   an HTML copy, inspect its source and title as well. Do not include the raw
   JSON, CSV, workbook, device store, or logs alongside it.

See [the capture notes](screenshots.md) for how these steps were applied to the
portfolio demo.
