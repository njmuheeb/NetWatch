# NetWatch - Troubleshooting Guide

Use the troubleshooting assistant to separate name resolution, host
reachability, and TCP service availability. Findings are explanations of
observations, not a definitive root cause.

## Installation and runtime problems

| Symptom | What to check |
| --- | --- |
| `python` or `python3` is missing | Check the interpreter version and use the platform setup in the [README](../README.md#installation). Activate the venv or run its Python by path. |
| PowerShell blocks `Activate.ps1` | Run `.\.venv\Scripts\python.exe` directly. No execution-policy change is needed. |
| `No module named netwatch` or no `netwatch` command | Install from the checkout with the same venv interpreter: `python -m pip install -e .`. `python -m netwatch --help` checks the module without relying on the console command being on `PATH`. |
| Install or import dependencies fail | In that venv, run `python -m pip --version` and `python -m pip check`. Install `.[dev]` for tests; `openpyxl` is installed with the app for XLSX. |
| `PROBE_ERROR` appears | Read the error in the activity log or report. Check that the OS `ping` utility is present and permitted, then try `ping 127.0.0.1` (Windows) or `ping -n -c 2 127.0.0.1` (Linux). An execution failure is not evidence of device downtime. |
| Configuration reports an invalid value | Correct the named setting in the active JSON, `.env`, or process environment. Counts and intervals must be positive integers; timeouts and thresholds must be finite. |
| Interface details are missing | Windows inventory parses `ipconfig /all`; localized labels can be unavailable. Linux uses `ip` from iproute2 and local route/resolver files where applicable. |
| Monitoring starts with no targets | Check `--list-devices`, the active `NETWATCH_DATA_DIR`, and whether the intended entry is enabled. Repair a damaged device file from a private backup before trying to write to it. |
| Monitoring or an export cannot write | Verify the configured data and report paths are writable directories, not files. Use a private directory you own; don't loosen permissions on shared directories. |
| `Device store changed on disk` | Another operation changed the inventory after this process loaded it. Restart NetWatch to reload the latest file before writing or resuming the monitor. |
| Report has no connectivity, ports, or findings rows | Check whether you used `--no-live`. It intentionally skips device diagnostics. Test live reports only with approved enabled entries. |

## How to trigger a diagnosis

```bash
# interactive
python -m netwatch          # menu option 5

# one-shot
python -m netwatch --troubleshoot 127.0.0.1
```

For a single target NetWatch performs, in order:

1. **Name resolution.** For a hostname, resolve IPv4 and use the first address.
   For a non-loopback IPv4 literal, attempt an informational reverse lookup
   instead. `127.0.0.1` skips PTR.
2. **ICMP ping.** Send three echo requests by default, using the monitoring
   ping count setting.
3. **TCP checks on ports 80 and 443.** Attempt these only after an ICMP reply.
   No HTTP request or TLS handshake is sent.
4. **Rule evaluation.** Return findings in severity order with suggested next
   steps. Suggested commands are not run automatically.

Run this only on an authorized target. If the expected service is not a web
port, use the standalone TCP check with a specific `--port` instead.

## The decision logic

The engine is pure logic in `src/netwatch/troubleshooting/engine.py`. It
receives a `DiagnosticContext` (DNS result, ping result, port results) and
returns a list of `Finding` objects sorted by severity.

### Rule 1 - DNS resolution failure
**Trigger:** hostname target, `dns_resolved == False`.

**Meaning:** the machine could not translate the hostname to an IP.
Classic causes: DNS server unreachable/misconfigured, typo in the name,
record does not exist, or the resolver itself is down.

**Severity:** CRITICAL. No further checks are possible for hostnames.

### Rule 2 - Host does not answer ICMP
**Trigger:** DNS resolves (or target is an IP) and a completed, interpretable
ping result has no replies.

**Meaning:** the device is offline, disconnected, on a different subnet,
**or** a firewall/ACL silently drops ICMP. This is a classic false
positive source - a host that blocks ICMP looks "offline" to ping.

**Severity:** WARNING.

**Key suggestion:** verify with a TCP test (e.g. port 80/443) before
concluding the device is down.

An execution failure instead produces a separate diagnostic about the local
probe. Check the utility, OS permission, or reported error first. Monitoring
excludes those errors from uptime and displays unavailable values if no valid
sample has been collected.

### Rule 3 - High / critical latency
**Trigger:** host answers ping with average latency at or above a threshold
(default 150 ms warning, 400 ms critical).

**Meaning:** congestion, Wi-Fi issues, long-distance routing, saturated
uplink, or a failing path.

**Severity:** WARNING / CRITICAL.

### Rule 4 - Packet loss
**Trigger:** host answers but with packet loss > 0%.

**Meaning:** unstable link - faulty cable, Wi-Fi interference, switch
port errors, or WAN provider issues.

**Severity:** WARNING.

### Rule 5 - HTTPS (443) not available on a reachable host
**Trigger:** host answers ping but TCP/443 is closed.

**Meaning:** the web service is stopped, bound to the wrong interface, or
blocked by the host firewall.

**Severity:** WARNING. If 443 times out instead of being refused, the
finding is INFO (firewall likely filtering).

### Rule 6 - HTTP open but HTTPS closed
**Trigger:** port 80 open, port 443 closed.

**Meaning:** the server may be serving plain HTTP only, or TLS is
misconfigured.

**Severity:** WARNING.

### Rule 7 - Host up, no common service reachable
**Trigger:** host answers ping but none of the checked ports are open.

**Meaning:** the device may be a network appliance without exposed
services, or firewall rules restrict the checked ports.

**Severity:** INFO.

## Reading the output

In the [loopback demo](screenshots/05-troubleshooting.png), ICMP succeeded
while TCP/443 refused the connection. The assistant flags the missing HTTPS
listener without declaring the computer down. That is expected for a local
machine with no HTTPS service configured.

Findings show a severity (`CRITICAL`, `WARNING`, or `INFO`), the triggering
observation, and possible next steps. They also appear in live reports. The
dashboard status is calculated separately: a port warning does not change
an ICMP-based monitoring result to `OFFLINE`.

## Interpreting the ICMP "false negative"

NetWatch deliberately separates *ICMP reachability* from *service
availability*:

| Ping | Port 80 | Port 443 | Likely meaning |
|---|---|---|---|
| Replies | `OPEN` | `OPEN` | Both TCP listeners accept connections; verify HTTP and TLS separately. |
| Replies | `OPEN` | `CLOSED` | Port 80 is reachable and 443 refused the connection; check the expected listener and binding. |
| Replies | `CLOSED` | `CLOSED` | Host responds to ICMP, but neither port accepts a connection. |
| Replies | `TIMEOUT` | `TIMEOUT` | Host responds to ICMP, but the TCP attempts did not complete; check filtering and the path. |
| No replies | Not checked | Not checked | Host may be down, unreachable, or blocking ICMP. |
| Probe execution error | Not checked | Not checked | No reachability measurement; inspect the local error. |

When ICMP is blocked, test the expected and authorized TCP port separately.
A TCP timeout is not proof of filtering, and an open port is not proof of
service health. Correlate the result with the service configuration or logs
before making a change.

## Extending the engine

Add a new rule as a small function inside `evaluate()` in
`src/netwatch/troubleshooting/engine.py`:

1. Read the relevant fields from `context`,
2. append a `Finding(severity=..., title=..., detail=..., suggestions=[...])`,
3. add a unit test in `tests/test_troubleshooting.py`.

The `Finding` dataclass is JSON-serialisable, so new rules automatically
flow into reports and the console viewer.
