# NetWatch - Screenshot Notes

The gallery shows NetWatch v1.0.0 on Windows with Python 3.14.11. Terminal
panels frame real command output. The HTML panels show a redacted snapshot
rendered in Chromium. The VS Code capture shows the Explorer and source, not
the operator's personal workspace.

## Capture index

| Capture | Source and observed result |
| --- | --- |
| [01. Interactive menu](screenshots/01-interactive-menu.png) | `python -m netwatch` at the selection prompt. |
| [02. Network information](screenshots/02-network-information.png) | `python -m netwatch --info` with local identifiers redacted. |
| [03. Connectivity test](screenshots/03-connectivity-test.png) | `python -m netwatch --check 127.0.0.1`: 4/4 ICMP replies, 0% loss. Loopback does not require a reverse lookup. |
| [04. Port / service check](screenshots/04-port-service-check.png) | `python -m netwatch --ports 127.0.0.1 --port 8080`: `OPEN` on a temporary loopback TCP listener. The service label comes from the port number. |
| [05. Troubleshooting](screenshots/05-troubleshooting.png) | `python -m netwatch --troubleshoot 127.0.0.1`: ICMP answered; neither checked web port was open. |
| [06. Monitoring results](screenshots/06-monitoring-results.png) | `python -m netwatch --monitor-cycles 2`: two successful cycles for `Local Computer` at `127.0.0.1`. |
| [07. HTML report overview](screenshots/07-report-overview.png) | `python -m netwatch --report`: live HTML snapshot with one online device. The live report check is the third check shown in the device row. |
| [08. HTML network details](screenshots/08-report-network-details.png) | Crop of the report's network and interface sections after redaction. |
| [09. Test results](screenshots/09-test-results.png) | Full `python -m pytest` suite on Windows: 348 passed. |
| [10. Project structure](screenshots/10-project-structure.png) | VS Code Explorer showing packages, tests, and CI, with the result models open. |

## Scope and privacy

The demonstration used a separate device store, logs, and exports outside the
repository. Only the loopback device was added and probed. No gateway or
external host was part of the demonstration.
`python -m netwatch --report --no-live` was also verified to produce HTML,
JSON, XLSX, and four CSV files without live device diagnostics.

Hostnames, MAC addresses, real public and private IP addresses, subnet ranges,
gateway and DNS details, usernames, paths, and account details were removed
or kept out of frame. Adapter names were replaced with neutral labels. Only
loopback appears as a host address; subnet masks, prefix lengths, and actual
measurements remain. Raw runtime files and test artifacts were not published.

## Reproduce the loopback demo

From the project venv, set up separate runtime paths in a new shell. These are
process-specific variables; leave your normal device store and config alone.

**PowerShell**

```powershell
$demo = Join-Path ([IO.Path]::GetTempPath()) ('netwatch-demo-' + [guid]::NewGuid())
$env:NETWATCH_DATA_DIR = Join-Path $demo 'data'
$env:NETWATCH_LOG_DIR = Join-Path $demo 'logs'
$env:NETWATCH_REPORT_DIR = Join-Path $demo 'reports'
$env:NETWATCH_MONITOR_INTERVAL = '1'
```

**Linux shell**

```bash
demo=$(mktemp -d)
export NETWATCH_DATA_DIR="$demo/data"
export NETWATCH_LOG_DIR="$demo/logs"
export NETWATCH_REPORT_DIR="$demo/reports"
export NETWATCH_MONITOR_INTERVAL=1
```

1. Run the menu, `--info`, and `--check 127.0.0.1`. Keep the raw inventory
   private. For the TCP demo, use a service you control bound to `127.0.0.1`
   on TCP/8080, then stop that listener. Without it, `OPEN` is not expected.
2. Follow the [monitoring workflow](../README.md#monitoring-workflow) and
   export both report modes. Check that `--list-devices` shows exactly the
   intended loopback entry before monitoring or generating a live report.
3. Redact the data before making the report screenshots. A `--no-live` export
   still contains host inventory. Exclude terminal paths, browser chrome,
   accounts, and notifications. Review the pixels, metadata, and README links
   using the [publishing checklist](security.md#publishing-checklist).
