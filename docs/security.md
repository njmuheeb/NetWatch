# NetWatch - Security Review

Run NetWatch only against devices and services you own or have permission to
test. The application validates target syntax, not authorization. A reachable
address or public service is not permission to check unrelated TCP ports.

## Probe scope

| Operation | Network behavior |
| --- | --- |
| Connectivity check | Resolves a hostname to IPv4 or attempts reverse DNS for an IPv4 literal, then pings one address. Lookups use the OS resolver. |
| TCP service check | Connects to one explicit host on ten common ports by default. A valid custom list replaces the defaults. A successful connection may read a short banner. |
| Troubleshooting | Runs DNS and ICMP checks, then tries TCP/80 and TCP/443 only if a ping reply arrives. It does not send application requests or authenticate. |
| Monitoring | Sends periodic ICMP requests to enabled entries in the device store. There is no subnet discovery or host sweep. |
| Reporting | Live mode runs troubleshooting for every enabled device. `--no-live` skips those device checks, but both modes collect local inventory. |

Inventory collection reads local OS configuration; it does not probe listed
gateways or DNS servers. If no primary IPv4 interface is selected on Windows,
the collector can use a UDP socket to select a source route without sending an
application payload. `--no-live` is not a privacy or offline mode.

## Application safeguards

- Target validation accepts IPv4 addresses or hostnames, not URLs, CIDR blocks,
  or command strings. TCP port values are restricted to `1..65535`.
- NetWatch invokes the system `ping` with an argument list, not through a
  shell. The ping helper caps request counts; monitoring uses a bounded worker
  pool, and TCP connects and banner reads have timeouts.
- Device-state JSON is replaced atomically. Reports are written as independent
  files with timestamp-based names; a failed export may leave partial output.
- The HTML renderer escapes display text but does not anonymize it. XLSX
  stores leading `=` strings as text. CSV quoting alone is not spreadsheet
  formula protection; treat untrusted exported cells as data.
- Diagnostics and HTML rendering need no hosted accounts or API keys. The
  installed package uses `openpyxl` for XLSX; `pytest` is a test dependency.

## Private artifacts

| Default path | What can be sensitive |
| --- | --- |
| `data/devices.json` | Device names, targets, IDs, descriptions, and monitoring history |
| `logs/netwatch.log`, `logs/netwatch_activity.csv` | Target names or addresses, operation results, errors, and local paths |
| `reports/netwatch_report_*` | Host and interface inventory, device details, measurements, and sometimes service banners |
| Pytest temporary directories | Integration-test exports, including local inventory from the report smoke test |

Git ignores default runtime artifacts and `.env`/`.env.local`, not every custom
output directory or `netwatch.json`. An ignore rule does not remove already
tracked data and does not protect pasted output, CI artifacts, or screenshots.
Use separate private paths for a demo with `NETWATCH_DATA_DIR`,
`NETWATCH_LOG_DIR`, and `NETWATCH_REPORT_DIR`; check for bare keys in a root
`.env` that could override those variables.

## Publishing checklist

1. Keep the raw source files private. Make a new copy with hostnames, adapter
   names, MACs, local IPv4/IPv6 addresses and derived ranges, gateway and DNS
   details, usernames and paths, and sensitive labels or banners removed.
2. Capture only the redacted output. Keep the address bar, terminal working
   directory, unrelated tabs, accounts, and desktop notifications out of frame.
3. Review the rendered pixels and any image metadata before sharing. If sharing
   an HTML copy, inspect its source and title as well. Do not include the raw
   JSON, CSV, workbook, device store, or logs alongside it.

See [the capture notes](screenshots.md) for how these steps were applied to the
portfolio demo.
