# NetWatch - Troubleshooting Guide

This document explains the rule-based troubleshooting engine: how it
decides what is wrong, what each finding means, and what the suggested
next steps are. It is written so an entry-level engineer can use it as a
real-world decision aid.

## How to trigger a diagnosis

```bash
# interactive
python -m netwatch          # menu option 5

# one-shot
python -m netwatch --troubleshoot 192.168.1.1
python -m netwatch --troubleshoot router.local
```

For a single target NetWatch performs, in order:

1. **DNS resolution** (hostnames only),
2. **ICMP ping** (3 requests by default),
3. **TCP checks on ports 80 and 443** (only when the host answers ping),
4. rule evaluation.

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
**Trigger:** DNS resolves (or target is an IP) but ping got no replies.

**Meaning:** the device is offline, disconnected, on a different subnet,
**or** a firewall/ACL silently drops ICMP. This is a classic false
positive source - a host that blocks ICMP looks "offline" to ping.

**Severity:** WARNING.

**Key suggestion:** verify with a TCP test (e.g. port 80/443) before
concluding the device is down.

### Rule 3 - High / critical latency
**Trigger:** host answers ping with average latency above thresholds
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

Each finding is rendered as:

```
  WARNING  HTTPS (port 443) service may be unavailable
  The host answers ICMP but TCP port 443 is closed (connection refused).
    - The web service may be stopped or crashed - check the application/service status.
    - Confirm the HTTPS server is bound to the correct interface/IP.
    - Check the host firewall: it may not allow inbound TCP/443.
    - Verify a reverse proxy / load balancer in front of the server is running.
```

Findings also appear in generated reports (JSON/CSV/HTML) with the same
severity labels: `CRITICAL`, `WARNING`, `INFO`.

## Interpreting the ICMP "false negative"

NetWatch deliberately separates *ICMP reachability* from *service
availability*:

| Ping | Port 80 | Port 443 | Likely meaning |
|---|---|---|---|
| ONLINE | OPEN | OPEN | Healthy web server |
| ONLINE | OPEN | CLOSED | Web server without TLS |
| ONLINE | CLOSED | CLOSED | Host up, service not running / not exposed |
| ONLINE | TIMEOUT | TIMEOUT | Host up, firewall filters these ports |
| OFFLINE | (not checked) | (not checked) | Host down, ICMP blocked, or unreachable |

## Extending the engine

Add a new rule as a small function inside `evaluate()` in
`src/netwatch/troubleshooting/engine.py`:

1. Read the relevant fields from `context`,
2. append a `Finding(severity=..., title=..., detail=..., suggestions=[...])`,
3. add a unit test in `tests/test_troubleshooting.py`.

The `Finding` dataclass is JSON-serialisable, so new rules automatically
flow into reports and the console viewer.
