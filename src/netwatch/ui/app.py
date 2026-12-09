"""The interactive NetWatch console application.

Kept deliberately separate from ``main.py`` (argument parsing / process
entry) and from the business logic modules so each layer stays testable.
All network operations in this file are invoked with values that have been
validated by ``netwatch.network.validators``.
"""

from __future__ import annotations

import logging
import os
from typing import List, Optional, Union

from .. import __version__
from ..config.app_config import AppConfig
from ..config.defaults import SERVICES
from ..core.activity import ActivityLog
from ..models.device import DEVICE_TYPES, Device
from ..models.results import RESULT_ERROR, STATE_PROBE_ERROR, PingResult
from ..monitoring.engine import MonitorEngine, probe_device
from ..monitoring.store import DeviceStore
from ..network import dns_utils, info, ports, validators
from ..reports.service import generate_report
from .console import (
    ask, ask_yes_no, colored_status, format_latency_ms, format_percent, format_probe_error, hline, style,
)
from .console import _CYAN, _GREEN, _RED, _YELLOW  # noqa: PLC2701 (shared ANSI palette)
from .dashboard import print_dashboard

logger = logging.getLogger("netwatch.ui.app")

W = 92  # nominal content width for printed lines


class NetWatchApp:
    """Main interactive application controller."""

    def __init__(self, config: AppConfig, cli_mode: bool = False) -> None:
        self.config = config
        self._cli_mode = cli_mode
        self.activity = ActivityLog().open(
            os.path.join(config.log_dir, "netwatch_activity.csv")
        )
        self.store = DeviceStore.load(config.devices_path)

    # ------------------------------------------------------------------ menu
    def run(self) -> int:
        """Run the main menu loop until the user exits."""
        banner = self._banner()
        options = [
            ("1", "Dashboard", self.menu_dashboard),
            ("2", "Network information", self.menu_network_info),
            ("3", "Connectivity test (ping)", self.menu_connectivity),
            ("4", "Port / service check", self.menu_ports),
            ("5", "Troubleshoot a target", self.menu_troubleshoot),
            ("6", "Device management", self.menu_devices),
            ("7", "Start monitoring", self.menu_monitor),
            ("8", "Topology / device view", self.menu_topology),
            ("9", "View logs", self.menu_logs),
            ("A", "Generate report", self.menu_report),
            ("C", "Configuration summary", self.menu_config),
            ("0", "Exit", None),
        ]
        try:
            while True:
                print(banner)
                print(style("  Main menu", bold=True))
                for key, label, _action in options:
                    print(f"   {style(key, color=_CYAN, bold=True)}) {label}")
                print()
                choice = ask("Select an option", hint="type the number/letter and press Enter")
                if not choice:
                    continue
                choice = choice.lower()
                if choice in ("0", "q", "quit", "exit"):
                    print(style("Goodbye. Stay safe on the network!", _CYAN))
                    return 0
                for key, _label, action in options:
                    if choice == key.lower() and action is not None:
                        try:
                            action()
                        except EOFError:
                            raise
                        except Exception as exc:
                            logger.exception("Menu action failed")
                            print(style(f"  Unexpected error: {exc}", _RED))
                        input("\n  Press Enter to continue...")
                        break
        except EOFError:
            print()
            return 0
        except KeyboardInterrupt:
            print(style("\n  Cancelled.", _YELLOW))
            return 130

    def _banner(self) -> str:
        name = style("NetWatch", color="\x1b[36m", bold=True)
        sub = style(f"Network Monitoring & Troubleshooting Toolkit  v{__version__}", dim=True)
        return (
            "\n"
            + style("  " + hline("-", W), dim=True)
            + f"\n   {name}\n   {sub}\n"
            + style("  " + hline("-", W), dim=True)
        )

    # ------------------------------------------------------------- dashboard
    def menu_dashboard(self) -> None:
        print_dashboard(self.store, activity_path=self.activity.path)

    # ----------------------------------------------------------- net info
    def menu_network_info(self) -> None:
        print(style("  Local network information", bold=True))
        print(hline("-", W))
        gathered = info.collect_network_info()
        rows = [
            ("Hostname", gathered.hostname),
            ("Operating system", f"{gathered.os.get('system','')} {gathered.os.get('release','')}".strip()),
            ("Machine", gathered.os.get("machine", "")),
            ("Python", gathered.os.get("python", "")),
            ("Local IP address", gathered.local_ip or "-"),
            ("Subnet mask", gathered.netmask or "-"),
            ("Network address", gathered.network_address or "-"),
            ("Broadcast address", gathered.broadcast or "-"),
            ("Default gateway", gathered.gateway or "-"),
            ("MAC address", gathered.mac or "-"),
            ("DNS servers", ", ".join(gathered.dns_servers) or "-"),
        ]
        for key, value in rows:
            print(f"  {style(key + ':', bold=True):<24} {value}")
        print()
        if not gathered.interfaces:
            print(style("  (Interface listing unavailable on this system)", _YELLOW))
        for iface in gathered.interfaces:
            ipv4 = ", ".join(
                f"{i['address']}/{i['prefix']}" if i.get("prefix") is not None else i["address"]
                for i in iface.get("ipv4", [])
            )
            mac = iface.get("mac") or "-"
            gw = f"  gw={iface.get('gateway')}" if iface.get("gateway") else ""
            print(
                f"  {style(iface.get('name','?'), bold=True):<20} {mac:<20} "
                f"{ipv4 or '-':<20}{gw}"
            )
        print()
        if gathered.local_ip:
            details = _summarize_subnet(gathered.local_ip, gathered.netmask)
            if details:
                print(style("  Subnet summary (host calculations)", bold=True))
                for key, value in details:
                    print(f"  {style(key + ':', bold=True):<24} {value}")

    # ---------------------------------------------------------- connectivity
    def menu_connectivity(self, target: Optional[str] = None) -> None:
        print(style("  Connectivity test (ICMP ping + DNS)", bold=True))
        print(hline("-", W))
        if target is None:
            target = ask(
                "Enter IP address or hostname",
                hint="example: 8.8.8.8, 192.168.1.1 or www.example.com",
            )
        if not target:
            return
        valid, reason = validators.validate_target(target)
        if not valid:
            print(style(f"  {reason}", _RED))
            return
        count = int(self.config.get("network", "ping_count", default=4))
        self._run_ping_report(target, count=count)
        if not self._cli_mode:
            run_more = ask_yes_no("Run a quick troubleshooting check on this target?", default=False)
            if run_more:
                self._print_troubleshooting(target)

    def _run_ping_report(self, target: str, count: int = 4) -> Optional[PingResult]:
        kind = validators.classify_target(target)
        print(f"\n  Target : {style(target, bold=True)}  ({kind})")
        # DNS stage
        dns = dns_utils.resolve_to_ip(target)
        if not dns.resolved:
            print(style(f"  DNS resolution FAILED - {dns.error}", _RED))
            self.activity.record(target, "dns-resolve", "FAIL", dns.error)
            return None
        print(f"  DNS    : {', '.join(dns.addresses)}")
        self.activity.record(target, "dns-resolve", "OK", "")

        probe_ip = dns.addresses[0]
        # Reverse lookup (informational).
        reverse = None
        if kind == "ipv4":
            reverse = dns_utils.reverse_lookup(probe_ip)
            if reverse:
                print(f"  PTR    : {reverse}")

        # Ping stage.
        print(f"  Pinging {probe_ip} with {count} requests...\n")
        result = _safe_ping(probe_ip, count=count)
        activity_status = STATE_PROBE_ERROR.upper() if result.status == RESULT_ERROR else result.status
        self.activity.record(target, "ping", activity_status, result.error)
        print(f"  Result : {colored_status(result.status)}")
        _print_ping_metrics(result)
        return result

    # ------------------------------------------------------------- ports
    def menu_ports(
        self, target: Optional[str] = None, custom_ports: Optional[Union[str, List[int]]] = None,
    ) -> bool:
        print(style("  TCP port / service check", bold=True))
        print(hline("-", W))
        print(style(
            "  Checks a small set of common services. Only the host you enter is probed.", dim=True
        ))
        if target is None:
            target = ask("Enter IP address or hostname to check")
        if not target:
            return False
        valid, reason = validators.validate_target(target)
        if not valid:
            print(style(f"  {reason}", _RED))
            return False
        default_ports = self.config.get("network", "default_ports", default=ports.DEFAULT_PORT_LIST)
        defaults_valid = ports.is_valid_port_list(default_ports)
        if custom_ports is None and defaults_valid:
            print("  Default services: " + ", ".join(f"{p}/{SERVICES.get(p, '?')}" for p in default_ports))
        if custom_ports is None and not self._cli_mode:
            custom_ports = ask(
                "Use custom ports? (leave empty for defaults, or e.g. 80 443 8080)",
                hint="space- or comma-separated TCP ports",
            )
        if custom_ports is None:
            if not defaults_valid:
                print(style("  Configured default ports must be a nonempty list of valid TCP ports.", _RED))
                return False
            port_list = default_ports
        else:
            try:
                port_list = ports.parse_port_list(custom_ports) if isinstance(custom_ports, str) else custom_ports
            except ValueError:
                port_list = []
            if not ports.is_valid_port_list(port_list):
                print(style("  Invalid custom port list: enter TCP port numbers from 1 to 65535.", _RED))
                return False

        timeout = float(self.config.get("network", "tcp_timeout_sec", default=3.0))
        probe_ip = _resolve_for_probe(target)
        if probe_ip is None:
            print(style("  DNS resolution failed - cannot check ports.", _RED))
            return False
        print(f"\n  Checking {style(target, bold=True)} ({probe_ip}) ...\n")
        results = ports.check_ports(probe_ip, port_list, timeout_sec=timeout)
        print(_port_table(results))
        for result in results:
            self.activity.record(target, f"port-{result.port}", result.status.upper(), result.detail)
        opened = [r for r in results if r.status == "open"]
        if not opened:
            print(style("  No open services found among the checked ports.", _YELLOW))
        return True

    # --------------------------------------------------------- troubleshooting
    def menu_troubleshoot(self, target: Optional[str] = None) -> None:
        print(style("  Troubleshooting assistant", bold=True))
        print(hline("-", W))
        if target is None:
            target = ask("Enter IP address or hostname to diagnose")
        if not target:
            return
        valid, reason = validators.validate_target(target)
        if not valid:
            print(style(f"  {reason}", _RED))
            return
        self._print_troubleshooting(target)

    def _print_troubleshooting(self, target: str) -> None:
        from ..troubleshooting.assistant import run_troubleshooting

        print(style("\n  Running diagnostics (DNS, ping, web-port checks)...", dim=True))
        try:
            outcome = run_troubleshooting(target, self.config, activity=self.activity)
        except Exception as exc:
            logger.exception("Troubleshooting run failed for %s", target)
            print(style(f"  Diagnostics failed: {exc}", _RED))
            return
        context = outcome["context"]
        print(hline("-", W))
        print(f"  Diagnostic summary for {style(target, bold=True)}")
        if context.resolved_addresses:
            print(f"  Resolves to : {', '.join(context.resolved_addresses)}")
        if context.reverse_name:
            print(f"  Reverse name: {context.reverse_name}")
        probe_error = context.ping is not None and context.ping.status == RESULT_ERROR
        if context.ping is not None:
            print(f"  ICMP result : {colored_status(context.ping.status)}")
            _print_ping_metrics(context.ping, indent="  ")
        findings = outcome["findings"]
        print(hline("-", W))
        if not findings and not probe_error:
            print(style("  No problems detected for this target.", _GREEN))
        for finding in findings:
            print(f"\n  {colored_status(finding.severity)}  {style(finding.title, bold=True)}")
            if finding.detail:
                print(style(f"  {finding.detail}", dim=True))
            for suggestion in finding.suggestions:
                print(f"    - {suggestion}")

    # ------------------------------------------------------------ device mgmt
    def menu_devices(self) -> None:
        while True:
            print()
            print(style("  Device management", bold=True))
            print(style("  " + hline("-", 40), dim=True))
            count = self.store.count()
            print(f"  {count} device(s) configured ({len(self.store.enabled())} enabled)")
            print("   1) List devices")
            print("   2) Add device")
            print("   3) Edit device")
            print("   4) Delete device")
            print("   5) Test a device now")
            print("   0) Back")
            choice = ask("Select an option")
            if not choice:
                return
            choice = choice.strip()
            if choice == "0":
                return
            if choice == "1":
                self._print_device_list()
            elif choice == "2":
                self._add_device()
            elif choice == "3":
                self._edit_device()
            elif choice == "4":
                self._delete_device()
            elif choice == "5":
                self._test_device()

    def _print_device_list(self) -> None:
        devices = self.store.all()
        if not devices:
            print(style("  No devices configured yet.", _YELLOW))
            return
        print()
        print(hline("-", W))
        print(
            f"  {style('#', bold=True):<4} {style('Name', bold=True):<20} "
            f"{style('Target', bold=True):<22} {style('Type', bold=True):<12} "
            f"{style('Status', bold=True):<13} {style('Uptime', bold=True):>8} {style('Last measured', bold=True):<20}"
        )
        print(hline("-", W))
        for index, device in enumerate(devices, start=1):
            uptime = format_percent(device.uptime_pct)
            last = device.last_check or "N/A"
            print(
                f"  {index:<4} {device.name[:19]:<20} {device.ip[:21]:<22} "
                f"{device.device_type[:11]:<12} {colored_status(device.last_status):<13} "
                f"{uptime:>8} {last[:19]:<20}"
            )
            if device.last_status == STATE_PROBE_ERROR or device.last_probe_error or device.last_probe_error_at:
                detail = format_probe_error(device.last_probe_error, device.last_probe_error_at)
                print(style(f"      Last probe error: {detail}", _YELLOW))
        print(hline("-", W))

    def _add_device(self) -> None:
        print(style("\n  Add a device (authorized monitoring target)", bold=True))
        name = ask("Device name", hint="e.g. Core Switch 1", required=True)
        if not name:
            return
        target = None
        while target is None:
            raw = ask("IP address or hostname", required=True, hint="IPv4 or hostname")
            if not raw:
                return
            valid, reason = validators.validate_target(raw)
            if not valid:
                print(style(f"  {reason}", _RED))
                continue
            target = raw.strip()
        print("  Device types:")
        for index, dtype in enumerate(DEVICE_TYPES, start=1):
            print(f"    {index}) {dtype}")
        choice = ask("Select device type", default="8")
        try:
            idx = int(choice) - 1
            device_type = DEVICE_TYPES[idx] if 0 <= idx < len(DEVICE_TYPES) else "Other"
        except (TypeError, ValueError):
            device_type = "Other"
        description = ask("Description (optional)", hint="what is this device used for?")
        device = Device(
            name=name,
            ip=target,
            device_type=device_type,
            description=(description or ""),
        )
        try:
            self.store.add(device)
        except ValueError as exc:
            print(style(f"  Could not add device: {exc}", _RED))
            return
        self.activity.record(device.name, "add-device", "OK", "")
        print(style("  Device added.", _GREEN))

    def _pick_device(self, prompt: str) -> Optional[Device]:
        devices = self.store.all()
        if not devices:
            print(style("  No devices configured.", _YELLOW))
            return None
        self._print_device_list()
        choice = ask(prompt, hint="enter the number from the list above")
        if not choice:
            return None
        try:
            index = int(choice) - 1
            if 0 <= index < len(devices):
                return devices[index]
        except ValueError:
            pass
        print(style("  Invalid selection.", _RED))
        return None

    def _edit_device(self) -> None:
        device = self._pick_device("Device number to edit")
        if not device:
            return
        print(style(f"\n  Editing {device.name} ({device.ip}) - leave empty to keep current", dim=True))
        name = ask("Name", default=device.name)
        target = ask("IP address or hostname", default=device.ip)
        if target:
            valid, reason = validators.validate_target(target)
            if not valid:
                print(style(f"  {reason}", _RED))
                return
        print("  Device types: " + ", ".join(f"{i + 1}:{t}" for i, t in enumerate(DEVICE_TYPES)))
        dtype = ask("Device type", default=str(DEVICE_TYPES.index(device.device_type) + 1))
        try:
            idx = int(dtype) - 1
            device_type = DEVICE_TYPES[idx] if 0 <= idx < len(DEVICE_TYPES) else device.device_type
        except (TypeError, ValueError):
            device_type = device.device_type
        description = ask("Description", default=device.description or "")
        toggle = ask_yes_no(f"Enable monitoring for this device? (current: {device.enabled})", default=device.enabled)
        try:
            self.store.update(
                device.id,
                name=(name or device.name),
                ip=(target or device.ip),
                description=(description or ""),
                device_type=device_type,
                enabled=toggle,
            )
        except ValueError as exc:
            print(style(f"  Could not update device: {exc}", _RED))
            return
        self.activity.record(device.name, "edit-device", "OK", "")
        print(style("  Device updated.", _GREEN))

    def _delete_device(self) -> None:
        device = self._pick_device("Device number to delete")
        if not device:
            return
        if not ask_yes_no(f"Delete {device.name} ({device.ip})?", default=False):
            return
        try:
            removed = self.store.remove(device.id)
        except ValueError as exc:
            print(style(f"  Could not remove device: {exc}", _RED))
            return
        if removed:
            self.activity.record(device.name, "delete-device", "OK", "")
            print(style("  Device removed.", _GREEN))
        else:
            print(style("  Device not found.", _RED))

    def _test_device(self) -> None:
        device = self._pick_device("Device number to test")
        if not device:
            return
        print(style(f"\n  Testing {device.name} ({device.ip})...", bold=True))
        count = int(self.config.get("monitoring", "ping_count", default=3))
        try:
            result = probe_device(
                device,
                ping_count=count,
                latency_warn_ms=float(self.config.get("monitoring", "latency_warn_ms", default=150)),
                loss_warn_pct=float(self.config.get("monitoring", "packet_loss_warn_pct", default=20)),
                activity=self.activity,
            )
        except Exception as exc:
            print(style(f"  Probe failed: {exc}", _RED))
            return
        try:
            self.store.save()
        except ValueError as exc:
            print(style(f"  Could not save device results: {exc}", _RED))
        probe_error = result.status == RESULT_ERROR
        print(f"  Status : {colored_status(STATE_PROBE_ERROR if probe_error else result.status)}")
        _print_ping_metrics(result, checked_at=device.last_probe_error_at if probe_error else None)
        if probe_error and device.last_check:
            print(
                f"  Last measured ({device.last_check}): latency {format_latency_ms(device.last_latency_ms)}, "
                f"loss {format_percent(device.last_packet_loss_pct)}, uptime {format_percent(device.uptime_pct)}"
            )

    # ------------------------------------------------------------ monitoring
    def menu_monitor(self) -> None:
        enabled = [d for d in self.store.all() if d.enabled]
        if not enabled:
            print(style("  No enabled devices to monitor. Add devices first.", _YELLOW))
            print(style("  Tip: option 6 -> Device management -> Add device", dim=True))
            return
        interval = int(self.config.get("monitoring", "interval_sec", default=30))
        print(style("\n  Monitoring session", bold=True))
        print()
        cycles = ask(
            "Run how many cycles? (empty = run until Ctrl+C)",
            hint=f"interval is {interval}s per cycle",
        )
        cycles_int = None
        if cycles is not None:
            try:
                cycles_int = int(cycles)
            except ValueError:
                cycles_int = 0
            if cycles_int < 1:
                print(style("  The cycle count must be a positive integer.", _RED))
                return
        print(style(
            f"  Probing {len(enabled)} device(s) every {interval} seconds. "
            "Press Ctrl+C to stop.", dim=True
        ))
        engine = MonitorEngine(
            self.store,
            interval_sec=interval,
            ping_count=int(self.config.get("monitoring", "ping_count", default=3)),
            max_workers=int(self.config.get("monitoring", "max_workers", default=5)),
            latency_warn_ms=float(self.config.get("monitoring", "latency_warn_ms", default=150)),
            loss_warn_pct=float(self.config.get("monitoring", "packet_loss_warn_pct", default=20)),
            activity=self.activity,
        )
        try:
            engine.run(cycles=cycles_int, on_cycle=self._monitor_callback)
        except KeyboardInterrupt:
            engine.stop()
            raise
        except ValueError as exc:
            print(style(f"  Monitoring stopped: {exc}", _RED))
            return
        self._monitor_summary()

    def _monitor_callback(self, cycle: int, _results: List[PingResult]) -> None:
        devices = [d for d in self.store.all() if d.enabled]
        print(hline("-", W))
        print(style(f"  Cycle #{cycle}  {_now_clock()}", bold=True))
        for device in devices:
            probe_error = device.last_status == STATE_PROBE_ERROR
            latency = format_latency_ms(device.last_latency_ms)
            loss = format_percent(device.last_packet_loss_pct)
            uptime = format_percent(device.uptime_pct)
            measured = "last measured: " if probe_error else ""
            print(
                f"   {colored_status(device.last_status)}  {style(device.name, bold=True):<18} "
                f"{device.ip:<16} {measured}latency {latency:>9}  loss {loss:>7}  uptime {uptime:>7}"
            )
            if probe_error:
                detail = format_probe_error(device.last_probe_error, device.last_probe_error_at)
                print(style(f"      Last probe error: {detail}", _YELLOW))

    def _monitor_summary(self) -> None:
        print()
        print(style("  Monitoring session finished.", bold=True))
        print_dashboard(self.store, activity_path=self.activity.path)

    def run_monitor_cli(self, cycles: int = 1) -> int:
        """Run a fixed number of monitoring cycles (non-interactive / CI use)."""
        if type(cycles) is not int or cycles < 1:
            print(style("  The cycle count must be a positive integer.", _RED))
            return 2
        enabled = [d for d in self.store.all() if d.enabled]
        if not enabled:
            print(style("  No enabled devices to monitor.", _YELLOW))
            return 1
        print(
            style(
                f"  Probing {len(enabled)} device(s), {cycles} cycle(s)...", bold=True
            )
        )
        engine = MonitorEngine(
            self.store,
            interval_sec=max(1, int(self.config.get("monitoring", "interval_sec", default=5))),
            ping_count=int(self.config.get("monitoring", "ping_count", default=3)),
            max_workers=int(self.config.get("monitoring", "max_workers", default=5)),
            latency_warn_ms=float(self.config.get("monitoring", "latency_warn_ms", default=150)),
            loss_warn_pct=float(self.config.get("monitoring", "packet_loss_warn_pct", default=20)),
            activity=self.activity,
        )
        try:
            completed = engine.run(cycles=cycles, on_cycle=self._monitor_callback)
        except KeyboardInterrupt:
            engine.stop()
            raise
        except ValueError as exc:
            print(style(f"  Monitoring stopped: {exc}", _RED))
            return 1
        self._monitor_summary()
        return 0 if completed == cycles else 2

    # -------------------------------------------------------------- topology
    def menu_topology(self) -> None:
        print(style("  Topology / device view", bold=True))
        print(hline("-", W))
        print(style(
            "  Simplified logical view: your authorized devices attached to the "
            "local network/gateway.", dim=True,
        ))
        print(style(
            "  NetWatch does not discover the physical wiring - add devices to "
            "describe your network.", dim=True,
        ))
        print()
        net = info.collect_network_info()
        core_label = net.gateway or net.local_ip or "Local Network"
        print(f"  {style('[ Core ]', color=_CYAN, bold=True)} {core_label}")
        print()
        devices = [d for d in self.store.all() if d.enabled]
        if not devices:
            print(style("  No monitored devices to display.", _YELLOW))
            return
        # Build a two-column topology view for compactness.
        top_row = "        |         |        "
        print(f"  {top_row}")
        for index in range(0, len(devices), 2):
            left = devices[index]
            right = devices[index + 1] if index + 1 < len(devices) else None
            print(f"  {self._node(left)}        {self._node(right) if right else ''}")
        print()
        states = ["ONLINE", "OFFLINE", "WARNING", "UNKNOWN"]
        if any(device.last_status == STATE_PROBE_ERROR for device in devices):
            states.append(STATE_PROBE_ERROR)
        print("  Legend: " + "  ".join(colored_status(state) for state in states))
        print()

    def _node(self, device: Device) -> str:
        icon = {
            "Router": "[ R ]",
            "Switch": "[SW ]",
            "Server": "[SVR]",
            "PC": "[ PC]",
            "Printer": "[PRN]",
            "Access Point": "[ AP]",
            "Firewall": "[FW ]",
            "Other": "[DEV]",
        }.get(device.device_type, "[DEV]")
        latency = f"{device.last_latency_ms:.0f}ms" if device.last_latency_ms is not None else "N/A"
        box = f"{icon} {device.name} ({device.ip})"
        if device.last_status == STATE_PROBE_ERROR:
            return f"{box} {colored_status(STATE_PROBE_ERROR)} (last measured latency: {latency})"
        state = str(device.last_status).upper()
        colour = {"ONLINE": "\x1b[32m", "OFFLINE": "\x1b[31m", "WARNING": "\x1b[33m"}.get(
            state, "\x1b[2m"
        )
        return style(f"{box} {latency}", color=colour)

    # ------------------------------------------------------------------ logs
    def menu_logs(self) -> None:
        print(style("  Application logs", bold=True))
        print(hline("-", W))
        print(style("  Recent activity (device checks / operations):", bold=True))
        rows = self.activity.read(limit=25)
        if not rows:
            print(style("  No activity recorded yet.", _YELLOW))
        else:
            for row in rows:
                ts = str(row.get("timestamp", ""))
                print(
                    f"  {style(ts, dim=True):<20} {str(row.get('device',''))[:20]:<20} "
                    f"{str(row.get('operation',''))[:18]:<18} "
                    f"{colored_status(str(row.get('result','')).upper()):<12} "
                    f"{style(str(row.get('error','')), _YELLOW)}"
                )
        print()
        diag_path = self.config.log_file
        print(style("  Recent diagnostic log lines:", bold=True))
        if os.path.isfile(diag_path):
            for line in _tail(diag_path, 15):
                print(f"  {style(line.rstrip(), dim=True)}")
        else:
            print(style("  (no diagnostic log file yet)", _YELLOW))

    # --------------------------------------------------------------- reports
    def menu_report(self, run_live: Optional[bool] = None) -> bool:
        print(style("  Generate network health report", bold=True))
        print(hline("-", W))
        if run_live is None:
            run_live = ask_yes_no(
                "Run live connectivity checks first? (slower, more accurate)",
                default=True,
            )
        count = self.store.count()
        if run_live and count > 8:
            print(style(
                f"  Note: live checks over {count} devices can take a while - "
                "each is a DNS + ping + port probe.", _YELLOW,
            ))
        print("  Generating report...")
        try:
            paths = generate_report(
                self.config,
                self.store,
                activity=self.activity,
                run_live=run_live,
            ) or {}
        except Exception as exc:
            logger.exception("Report generation failed")
            print(style(f"  Report generation failed: {exc}", _RED))
            return False
        csv_paths = paths.get("csv")
        written = [path for path in csv_paths if path] if isinstance(csv_paths, list) else []
        written.extend(paths[key] for key in ("json", "html", "xlsx") if paths.get(key))
        if not written:
            print(style("  Report generation failed: no outputs were written.", _RED))
            return False
        print(style("  Report written to:", _GREEN))
        for path in written:
            print(f"    {path}")
        print(style(
            "  Tip: open the .html file in a browser for a styled dashboard view.",
            dim=True,
        ))
        return True

    # ---------------------------------------------------------------- config
    def menu_config(self) -> None:
        print(style("  Effective configuration", bold=True))
        print(hline("-", W))
        rows = [
            ("Config file", self.config.config_file or "(defaults)"),
            ("Project root", self.config.root_dir),
            ("Data directory", self.config.data_dir),
            ("Log directory", self.config.log_dir),
            ("Report directory", self.config.report_dir),
            ("Device store", self.config.devices_path),
            ("Log level", self.config.log_level),
            ("Ping count (tests)", self.config.get("network", "ping_count")),
            ("TCP timeout (s)", self.config.get("network", "tcp_timeout_sec")),
            ("Monitor interval (s)", self.config.get("monitoring", "interval_sec")),
            ("Latency warning (ms)", self.config.get("monitoring", "latency_warn_ms")),
            ("Loss warning (%)", self.config.get("monitoring", "packet_loss_warn_pct")),
        ]
        for key, value in rows:
            print(f"  {style(key + ':', bold=True):<26} {value}")
        print()


# ---------------------------------------------------------------------------
# Small helpers shared by the app screens
# ---------------------------------------------------------------------------
def _safe_ping(target: str, count: int) -> PingResult:
    """Run a ping and log a warning instead of raising."""
    try:
        from ..network.ping import ping

        return ping(target, count=count)
    except Exception as exc:  # pragma: no cover - defensive
        logger.exception("Ping failed unexpectedly")
        return PingResult(target=target, status=RESULT_ERROR, packet_loss_pct=None, error=str(exc))


def _resolve_for_probe(target: str) -> Optional[str]:
    dns = dns_utils.resolve_to_ip(target)
    if dns.resolved and dns.addresses:
        return dns.addresses[0]
    return None


def _print_ping_metrics(
    result: PingResult, indent: str = "  ", *, checked_at: Optional[str] = None,
) -> None:
    if result.status == RESULT_ERROR:
        print(f"{indent}Metrics   : N/A (probe not measured)")
        print(f"{indent}Error     : {format_probe_error(result.error, checked_at)}")
        return
    replies = f"{result.received}/{result.sent} replies" if result.sent else "N/A"
    print(f"{indent}Packets   : {replies}")
    print(f"{indent}Loss      : {format_percent(result.packet_loss_pct)}")
    print(
        f"{indent}latency (ms) : min={_fmt_ms(result.min_ms)}  "
        f"avg={_fmt_ms(result.avg_ms)}  max={_fmt_ms(result.max_ms)}"
    )
    if result.error and not result.ok:
        print(f"{indent}Error     : {format_probe_error(result.error)}")


def _fmt_ms(value: Optional[float]) -> str:
    return "N/A" if value is None else f"{value:.1f}"


def _summarize_subnet(ip: str, netmask: Optional[str]) -> List[tuple]:
    """Compute usable-host details for the local subnet (educational output)."""
    try:
        import ipaddress

        network = ipaddress.IPv4Network(f"{ip}/{netmask}", strict=False)
        reserved_per_end = int(network.prefixlen < 31)
        first = network.network_address + reserved_per_end
        last = network.broadcast_address - reserved_per_end
        total = network.num_addresses
        usable = total - 2 * reserved_per_end
        return [
            ("Subnet (CIDR)", f"{network.network_address}/{network.prefixlen}"),
            ("Usable host range", f"{first} - {last}"),
            ("Total addresses", str(total)),
            ("Usable host addresses", str(usable)),
            ("Address class", str(_class_of(ip))),
        ]
    except ValueError:
        return []


def _class_of(ip: str) -> str:
    first = int(ip.split(".")[0])
    if 1 <= first <= 126:
        return "A"
    if 128 <= first <= 191:
        return "B"
    if 192 <= first <= 223:
        return "C"
    if 224 <= first <= 239:
        return "D (multicast)"
    if 240 <= first <= 254:
        return "E (reserved)"
    return "-"


def _tail(path: str, lines: int = 15) -> List[str]:
    """Return the last ``lines`` of a text file (works for big files too)."""
    try:
        with open(path, "r", encoding="utf-8", errors="replace") as handle:
            data = handle.readlines()
        return data[-lines:]
    except OSError:
        return []


def _now_clock() -> str:
    import datetime

    return datetime.datetime.now().strftime("%H:%M:%S")


def _port_table(results: List) -> str:
    """Render port check results into aligned text rows."""
    header = f"  {'PORT':<6} {'SERVICE':<16} {'STATE':<12} {'DETAIL/BANNER'}"
    out = [header, style("  " + hline("-", W - 2), dim=True)]
    for result in results:
        detail = "".join(c for c in (result.banner or result.detail or "") if c.isprintable())
        out.append(
            f"  {str(result.port):<6} {result.service[:15]:<16} "
            f"{colored_status(result.status.upper()):<12} {detail[:70]}"
        )
    out.append(style("  " + hline("-", W - 2), dim=True))
    return "\n".join(out)
