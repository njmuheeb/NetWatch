"""Local network information collection (cross-platform, stdlib only).

Two strategies are used to keep the toolkit dependency-free:

* **Windows** - ``ipconfig /all`` output is parsed.
* **Linux**   - ``ip -o addr show`` / ``ip -o link show`` / ``ip route``
  (falling back to ``/proc`` files when the ``ip`` tool is absent).

Every parsing function is *pure* (text in, dicts out) so the unit tests can
exercise Windows and Linux outputs without either OS. When a source is not
available (permissions, missing tool, unsupported OS) the collector degrades
gracefully instead of crashing.
"""

from __future__ import annotations

import ipaddress
import logging
import os
import platform
import re
import socket
import subprocess
import sys
from typing import Dict, List, Optional

logger = logging.getLogger("netwatch.network.info")

_WINDOWS = sys.platform.startswith("win")


# ---------------------------------------------------------------------------
# Small data containers
# ---------------------------------------------------------------------------
class NetInfo:
    """Aggregated local network information used by the UI and reports."""

    def __init__(self) -> None:
        self.hostname: str = ""
        self.os: Dict[str, str] = {}
        self.interfaces: List[dict] = []
        self.primary_interface: Optional[dict] = None
        self.local_ip: Optional[str] = None
        self.netmask: Optional[str] = None
        self.prefix: Optional[int] = None
        self.network_address: Optional[str] = None
        self.broadcast: Optional[str] = None
        self.gateway: Optional[str] = None
        self.dns_servers: List[str] = []
        self.mac: Optional[str] = None
        self.collected_at: str = ""

    def to_dict(self) -> dict:
        return {
            "hostname": self.hostname,
            "os": self.os,
            "interfaces": self.interfaces,
            "primary": {
                "interface": self.primary_interface.get("name") if self.primary_interface else None,
                "ip": self.local_ip,
                "netmask": self.netmask,
                "prefix": self.prefix,
                "network": self.network_address,
                "broadcast": self.broadcast,
                "gateway": self.gateway,
                "mac": self.mac,
                "dns_servers": self.dns_servers,
            },
            "collected_at": self.collected_at,
        }


# ---------------------------------------------------------------------------
# Pure parsers (testable without a live OS)
# ---------------------------------------------------------------------------
def compute_ipv4_details(ip: str, netmask: str) -> dict:
    """Compute network address, broadcast and prefix from an IP + netmask."""
    try:
        net = ipaddress.IPv4Network(f"{ip}/{netmask}", strict=False)
        return {
            "address": ip,
            "netmask": str(net.netmask),
            "prefix": net.prefixlen,
            "network": str(net.network_address),
            "broadcast": str(net.broadcast_address),
        }
    except (ValueError, TypeError):
        try:
            addr = ipaddress.IPv4Address(ip)
        except ValueError:
            addr = None
        return {
            "address": ip,
            "netmask": netmask,
            "prefix": None,
            "network": str(addr) if addr else None,
            "broadcast": None,
        }


def _clean_windows_value(value: str) -> str:
    """Remove Windows decorations such as ``(Preferred)`` / ``(Primary)``."""
    cleaned = re.sub(r"\s*\([^)]*\)", "", value).strip()
    return cleaned


def parse_windows_ipconfig(text: str) -> List[dict]:
    """Parse ``ipconfig /all`` output into a list of interface records.

    The dotted ruler used by Windows separates key and value with a colon.
    Keys never contain dots, so we split on the first colon and trim the
    trailing ``. . .`` ruler from the key side. This is simpler and more
    reliable than a single regex for the whole line.
    """
    interfaces: List[dict] = []
    current: Optional[dict] = None
    last_key: Optional[str] = None

    adapter_re = re.compile(r"^\s*(.*?)\s+adapter\s+(.+?):\s*$")

    for raw in text.splitlines():
        line = raw.rstrip()
        match = adapter_re.match(line)
        if match:
            if current is not None:
                interfaces.append(current)
            current = {"name": match.group(2).strip(), "kind": match.group(1).strip(), "fields": {}}
            last_key = None
            continue
        if current is None:
            continue
        if not line.strip():
            continue

        colon = line.find(":")
        key_part = line[:colon] if colon != -1 else ""
        if colon != -1 and key_part.rstrip().endswith("."):
            # Key line: "Key . . . . : value".
            key = re.sub(r"[.\s]+$", "", key_part).strip()
            if key:
                current["fields"].setdefault(key, []).append(line[colon + 1 :].strip())
                last_key = key
            continue
        # Continuation line (bare indented value, e.g. a second DNS server).
        if last_key and line.startswith(" ") and current["fields"].get(last_key):
            current["fields"][last_key][-1] += " " + line.strip()

    if current is not None:
        interfaces.append(current)
    return interfaces


def interfaces_from_windows(records: List[dict]) -> List[dict]:
    """Convert raw ``ipconfig /all`` records into NetWatch interface dicts."""
    result: List[dict] = []
    for record in records:
        fields = record.get("fields", {})
        ipv4 = []
        for raw_ip in fields.get("IPv4 Address", []):
            ip = _clean_windows_value(raw_ip)
            if not ip:
                continue
            mask_raw = fields.get("Subnet Mask", [""])[0]
            mask = _clean_windows_value(mask_raw) or "255.255.255.0"
            details = compute_ipv4_details(ip, mask)
            ipv4.append(details)
        if not ipv4 and not fields.get("Physical Address") and not fields.get("DNS Servers"):
            continue  # skip empty virtual adapters

        mac_raw = (fields.get("Physical Address", [""])[0] or "").replace("-", ":")
        gateways = [_clean_windows_value(g) for g in fields.get("Default Gateway", [])]
        gateways = [g for g in gateways if g and g not in ("0.0.0.0", "::")]
        dns_raw = " ".join(fields.get("DNS Servers", []))
        dns = [d for d in re.split(r"\s+", dns_raw) if d]

        result.append(
            {
                "name": record.get("name", "unknown"),
                "kind": record.get("kind", ""),
                "mac": mac_raw.lower() or None,
                "ipv4": ipv4,
                "gateway": gateways[0] if gateways else None,
                "dns": dns,
                "description": (fields.get("Description", [""])[0] or "").strip(),
            }
        )
    return result


def parse_linux_addrs(text: str) -> Dict[str, List[dict]]:
    """Parse ``ip -o addr show`` output -> {iface: [inet4, inet6 ...]}."""
    interfaces: Dict[str, List[dict]] = {}
    addr_re = re.compile(
        r"^\d+:\s+([A-Za-z0-9@._-]+?):?\s+(inet|inet6)\s+([0-9a-fA-F:.]+)/(\d+)"
    )
    for line in text.splitlines():
        match = addr_re.match(line.strip())
        if not match:
            continue
        name, family, address, prefix = match.groups()
        name = name.split("@")[0]
        record = interfaces.setdefault(name, [])
        if family == "inet":
            details = compute_ipv4_details(address, str(ipaddress.IPv4Network(f"0.0.0.0/{prefix}").netmask))
            details["prefix"] = int(prefix)
            record.append({"family": "inet", **details})
        else:
            record.append({"family": "inet6", "address": address, "prefix": int(prefix)})
    return interfaces


def parse_linux_links(text: str) -> Dict[str, str]:
    """Parse ``ip -o link show`` output -> {iface: mac}."""
    macs: Dict[str, str] = {}
    link_re = re.compile(r"^\d+:\s+([A-Za-z0-9@._-]+?):?\s+<.*?>\s+.*?\blink/ether\s+([0-9a-fA-F:]+)")
    for line in text.splitlines():
        match = link_re.match(line.strip())
        if match:
            name, mac = match.groups()
            macs[name.split("@")[0]] = mac.lower()
    return macs


def parse_linux_routes(text: str) -> Dict[str, str]:
    """Parse ``ip route show default`` output -> {dev: gateway}."""
    routes: Dict[str, str] = {}
    route_re = re.compile(r"^default\s+via\s+([0-9a-fA-F:.]+)\s+dev\s+([A-Za-z0-9@._-]+)")
    for line in text.splitlines():
        match = route_re.match(line.strip())
        if match:
            gateway, dev = match.groups()
            routes[dev.split("@")[0]] = gateway
    return routes


# ---------------------------------------------------------------------------
# Command helpers
# ---------------------------------------------------------------------------
def _run(cmd: List[str], timeout: float = 5.0) -> Optional[str]:
    """Run a command and return its stdout (or None on any failure)."""
    try:
        env = dict(os.environ)
        if not _WINDOWS:
            env["LC_ALL"] = "C"
            env["LANG"] = "C"
        creationflags = subprocess.CREATE_NO_WINDOW if _WINDOWS else 0
        proc = subprocess.run(
            cmd, capture_output=True, text=True, shell=False,
            timeout=timeout, env=env, creationflags=creationflags, check=False,
        )
        return proc.stdout or ""
    except (OSError, subprocess.SubprocessError) as exc:
        logger.debug("Command %s failed: %s", cmd[0], exc)
        return None


def _read_file(path: str) -> Optional[str]:
    try:
        with open(path, "r", encoding="utf-8", errors="replace") as handle:
            return handle.read()
    except OSError:
        return None


# ---------------------------------------------------------------------------
# Platform collection
# ---------------------------------------------------------------------------
def _collect_windows() -> List[dict]:
    raw = _run(["ipconfig", "/all"])
    if raw is None:
        raw = ""
    return interfaces_from_windows(parse_windows_ipconfig(raw))


def _linux_default_gateway(route_text: str) -> Optional[str]:
    for line in route_text.splitlines():
        parts = line.split()
        if parts and parts[0] == "default" and "via" in parts:
            try:
                return parts[parts.index("via") + 1]
            except IndexError:
                return None
    return None


def _collect_linux() -> List[dict]:
    """Collect interfaces on Linux using the ``ip`` tool (fallback: /proc)."""
    addr_text = _run(["ip", "-o", "addr", "show"]) or ""
    link_text = _run(["ip", "-o", "link", "show"]) or ""
    route_text = _run(["ip", "route", "show", "default"]) or ""

    addrs = parse_linux_addrs(addr_text)
    macs = parse_linux_links(link_text)
    routes = parse_linux_routes(route_text)

    interfaces: List[dict] = []
    for name, entries in addrs.items():
        inet4 = [e for e in entries if e["family"] == "inet"]
        inet6 = [e for e in entries if e["family"] == "inet6"]
        if not inet4 and name == "lo":
            continue
        gateway = routes.get(name)
        interfaces.append(
            {
                "name": name,
                "kind": "",
                "mac": macs.get(name),
                "ipv4": inet4,
                "ipv6": [{"address": e["address"], "prefix": e["prefix"]} for e in inet6],
                "gateway": gateway,
                "dns": [],
                "description": "",
            }
        )
    if not interfaces:
        interfaces = _linux_proc_fallback(macs)
    return interfaces


def _linux_proc_fallback(macs: Dict[str, str]) -> List[dict]:
    """Best-effort /proc fallback when the ``ip`` tool is unavailable."""
    interfaces: List[dict] = []
    route_text = _read_file("/proc/net/route") or ""
    gateway = None
    for line in route_text.splitlines()[1:]:
        parts = line.split()
        if len(parts) >= 3 and parts[1] == "00000000":
            # Gateway is a little-endian hex IPv4.
            try:
                gw_hex = parts[2]
                gateway = ".".join(str(int(gw_hex[i : i + 2], 16)) for i in (6, 4, 2, 0))
            except ValueError:
                gateway = None
            break

    for name, mac in macs.items():
        if name == "lo":
            continue
        interfaces.append(
            {
                "name": name,
                "kind": "",
                "mac": mac,
                "ipv4": [],
                "ipv6": [],
                "gateway": gateway,
                "dns": [],
                "description": "",
            }
        )
    return interfaces


def _windows_dns(records: List[dict]) -> List[str]:
    dns: List[str] = []
    for record in records:
        for server in record.get("fields", {}).get("DNS Servers", []):
            for candidate in re.split(r"\s+", server):
                if candidate and candidate not in dns:
                    dns.append(candidate)
    return dns


def _linux_dns() -> List[str]:
    content = _read_file("/etc/resolv.conf") or ""
    servers: List[str] = []
    for line in content.splitlines():
        stripped = line.strip()
        if stripped.startswith("nameserver"):
            parts = stripped.split()
            if len(parts) >= 2 and parts[1] not in servers:
                servers.append(parts[1])
    return servers


def _guess_host_ip() -> Optional[str]:
    """UDP-connect trick to learn the 'default route' source IP (no packets sent)."""
    try:
        sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        sock.settimeout(1)
        try:
            sock.connect(("8.8.8.8", 80))
            return sock.getsockname()[0]
        finally:
            sock.close()
    except OSError:
        return None


def collect_network_info() -> NetInfo:
    """Collect all local network information with graceful degradation."""
    info = NetInfo()
    info.collected_at = _iso_now()
    info.hostname = socket.gethostname() or platform.node() or ""
    info.os = {
        "system": platform.system(),
        "release": platform.release(),
        "version": platform.version(),
        "machine": platform.machine(),
        "processor": platform.processor() or "",
        "python": platform.python_version(),
    }

    if _WINDOWS:
        records = parse_windows_ipconfig(_run(["ipconfig", "/all"]) or "")
        interfaces = interfaces_from_windows(records)
        dns = _windows_dns(records)
    else:
        interfaces = _collect_linux()
        dns = _linux_dns()

    info.interfaces = interfaces
    info.dns_servers = dns

    # Choose the primary interface = the one with a default gateway when
    # present, otherwise the first non-loopback interface with an IPv4.
    with_ipv4 = [i for i in interfaces if i.get("ipv4")]
    primary = next((i for i in with_ipv4 if i.get("gateway")), None)
    if primary is None:
        primary = next((i for i in with_ipv4 if not _is_loopback(i.get("ipv4", [{}])[0].get("address", ""))), None)
    if primary is None and with_ipv4:
        primary = with_ipv4[0]

    info.primary_interface = primary
    if primary and primary.get("ipv4"):
        details = primary["ipv4"][0]
        info.local_ip = details.get("address")
        info.netmask = details.get("netmask")
        info.prefix = details.get("prefix")
        info.network_address = details.get("network")
        info.broadcast = details.get("broadcast")
        info.mac = primary.get("mac")
        if not info.gateway:
            info.gateway = primary.get("gateway")
    elif _WINDOWS:
        # Fall back to the UDP trick for the local IP.
        guessed = _guess_host_ip()
        if guessed:
            info.local_ip = guessed
            mask = "255.255.255.0"
            details = compute_ipv4_details(guessed, mask)
            info.netmask = details["netmask"]
            info.prefix = details["prefix"]
            info.network_address = details["network"]

    if not info.gateway and not _WINDOWS:
        route_text = _read_file("/proc/net/route") or ""
        info.gateway = _linux_proc_fallback_gateway(route_text)

    if not info.dns_servers and info.gateway:
        info.dns_servers = [info.gateway]

    return info


def _linux_proc_fallback_gateway(route_text: str) -> Optional[str]:
    for line in route_text.splitlines()[1:]:
        parts = line.split()
        if len(parts) >= 3 and parts[1] == "00000000":
            try:
                gw_hex = parts[2]
                return ".".join(str(int(gw_hex[i : i + 2], 16)) for i in (6, 4, 2, 0))
            except ValueError:
                return None
    return None


def _is_loopback(address: str) -> bool:
    try:
        return ipaddress.IPv4Address(address).is_loopback
    except ValueError:
        return False


def _iso_now() -> str:
    import datetime

    return datetime.datetime.now().isoformat(timespec="seconds")
