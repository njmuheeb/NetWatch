# NetWatch - Screenshot Notes

The gallery was captured from NetWatch v1.0.0 on Windows with Python 3.14.11.
The terminal panels render actual command output in a consistent frame. The
HTML panels come from the browser rendering of a redacted copy of a live
report. The VS Code image shows the Explorer and source from a copy of tracked
project files, not a mock editor or the operator's personal workspace.

## Capture index

| Capture | Source and observed result |
| --- | --- |
| [01. Interactive menu](screenshots/01-interactive-menu.png) | `python -m netwatch` at the selection prompt. |
| [02. Network information](screenshots/02-network-information.png) | `python -m netwatch --info` with local identifiers redacted. |
| [03. Connectivity test](screenshots/03-connectivity-test.png) | `python -m netwatch --check 8.8.8.8`: 4/4 ICMP replies, 0% loss. Reverse DNS was informational and its name was removed. |
| [04. Port / service check](screenshots/04-port-service-check.png) | `python -m netwatch --ports 127.0.0.1 --port 8080`: `OPEN` on a temporary loopback TCP listener. The service label comes from the port number. |
| [05. Troubleshooting](screenshots/05-troubleshooting.png) | `python -m netwatch --troubleshoot 127.0.0.1`: ICMP answered; neither checked web port was open. |
| [06. Monitoring results](screenshots/06-monitoring-results.png) | `python -m netwatch --monitor-cycles 2`: two successful cycles for `Local Computer` at `127.0.0.1`. |
| [07. HTML report overview](screenshots/07-report-overview.png) | `python -m netwatch --report`: live HTML snapshot with one online device. The live report check is the third check shown in the device row. |
| [08. HTML network details](screenshots/08-report-network-details.png) | Crop of the report's network and interface sections after redaction. |
| [09. Test results](screenshots/09-test-results.png) | Full `python -m pytest` suite: 85 passed. |
| [10. Project structure](screenshots/10-project-structure.png) | VS Code Explorer showing packages and tests, with the result models open. |

## Scope and privacy

The demonstration used a separate device store, logs, and exports outside the
repository. Only the loopback device was added; no gateway was added or probed.
The public target was used for the connectivity check only, not for the TCP
check or troubleshooting assistant. The OS resolver handles name lookups.
`python -m netwatch --report --no-live` was also verified to produce HTML,
JSON, XLSX, and four CSV files without live device diagnostics.

Hostnames and reverse lookup results, MAC addresses, local addresses and
subnet ranges, gateway and DNS values, and identifying paths were removed
or kept out of frame. Adapter names were replaced with neutral labels.
Only the loopback target and the explicitly checked public address are
displayed as host IPs. Subnet masks, prefix lengths, and measured results
remain as context. Raw reports, logs, and temporary test artifacts are not
included in the gallery.

## Recapturing safely

1. Use a fresh private runtime store, confirm the device list, and limit demo
   probes to the loopback device and services you control. The port screenshot
   needs a temporary listener bound to loopback; without it, `OPEN` is not an
   expected result.
2. Follow the [README workflow](../README.md#workflow), export locally, and
   make a redacted copy before opening the report for capture. A `--no-live`
   export can still contain private host and network information.
3. Keep terminal paths, browser chrome, accounts, and notifications out of
   frame. Check the pixels, metadata, and README links before publishing.
   See [security and privacy](security.md) for the full checklist.
