"""Unit tests for the networking layer.

Everything here runs offline: ping output parsing, validators, DNS, TCP
and local inventory are tested with synthetic data and mock runners.
"""

import socket
import subprocess
from types import SimpleNamespace
from unittest.mock import Mock

import pytest

from netwatch.models.results import RESULT_ERROR, RESULT_OFFLINE, RESULT_WARNING, PortResult
from netwatch.network import dns_utils, info, ping as ping_module, ports, validators
from netwatch.network.info import (
    compute_ipv4_details,
    interfaces_from_windows,
    parse_linux_addrs,
    parse_linux_links,
    parse_linux_routes,
    parse_windows_ipconfig,
)
from netwatch.network.ping import parse_ping_output, ping


# ---------------------------------------------------------------------------
# Validators
# ---------------------------------------------------------------------------
class TestValidators:
    def test_valid_ipv4(self):
        assert validators.validate_ipv4("192.168.1.1")
        assert validators.validate_ipv4("0.0.0.0")
        assert validators.validate_ipv4("255.255.255.255")

    def test_invalid_ipv4(self):
        assert not validators.validate_ipv4("999.1.1.1")
        assert not validators.validate_ipv4("192.168.1")
        assert not validators.validate_ipv4("192.168.1.1.1")
        assert not validators.validate_ipv4("hello")
        assert not validators.validate_ipv4("")
        assert not validators.validate_ipv4(None)

    def test_valid_hostnames(self):
        for host in ("localhost", "router", "core-switch-01", "www.example.com",
                     "mail.server.local", "HOST-2.Example.COM", "router.",
                     "  4.01.ops.example.\t", "router.23", "edge.0x1.test"):
            assert validators.validate_hostname(host), host
            assert validators.classify_target(host) == "hostname", host

    def test_invalid_hostnames(self):
        for host in ("-bad.com", "bad-.com", "has space.com", "under_score.local",
                     "a" * 64 + ".com", "..", ""):
            assert not validators.validate_hostname(host), host

    def test_classify_target(self):
        assert validators.classify_target(" \t10.0.0.1 ") == "ipv4"
        assert validators.classify_target("example.com") == "hostname"
        assert validators.classify_target("not a target") == "invalid"
        assert validators.classify_target("") == "invalid"

    @pytest.mark.parametrize("target", [
        "192.0.2", "192.0.2.1.4", "192.0.2.256", "192.0.02.1", "192.0.2.01",
        "192..2.1", "192.0.2.1.", "192.0.2.1..", "127", "0x7f.0.0.1",
    ])
    def test_malformed_ipv4_is_not_a_hostname(self, target):
        assert not validators.validate_ipv4(target)
        assert not validators.validate_hostname(target)
        assert validators.classify_target(target) == "invalid"

    def test_validate_target_rejects_dangerous_input(self):
        # URLs, paths, CIDR blocks, command separators and metacharacters must
        # never be accepted (they are never passed to a shell, but rejecting
        # them early keeps the toolkit honest and safe).
        for bad in ("http://example.com", "example.com/path", "10.0.0.0/24",
                    "& whoami", "ping 8.8.8.8", "x; rm -rf /", "192.168.1.1;ls",
                    "10.0.0.1..10.0.0.5", "evil..com", "router.test..",
                    "10.0.0.1-10.0.0.5", "10.0.0.1-5", "::1", "router.test:443",
                    "router.test|invalid", "router.\ntest", "router.\x00test", "router.\u202etest"):
            ok, _ = validators.validate_target(bad)
            assert not ok, bad

    def test_validate_target_accepts_clean(self):
        assert validators.validate_target("10.1.2.3")[0]
        assert validators.validate_target("server-01.lan")[0]

    def test_validate_port(self):
        assert validators.validate_port("443") == 443
        assert validators.validate_port("1") == 1
        assert validators.validate_port("65535") == 65535
        assert validators.validate_port("0") is None
        assert validators.validate_port("65536") is None
        assert validators.validate_port("abc") is None

    def test_sanitize_target(self):
        assert validators.sanitize_target("  8.8.8.8  ") == "8.8.8.8"
        assert validators.sanitize_target("exa<mple>.com") == "example.com"


# ---------------------------------------------------------------------------
# Ping output parsing (Windows + Linux sample output)
# ---------------------------------------------------------------------------
WIN_ONLINE = """\
Pinging 192.168.1.1 with 32 bytes of data:
Reply from 192.168.1.1: bytes=32 time=1ms TTL=64
Reply from 192.168.1.1: bytes=32 time=2ms TTL=64
Reply from 192.168.1.1: bytes=32 time=1ms TTL=64
Reply from 192.168.1.1: bytes=32 time=3ms TTL=64

Ping statistics for 192.168.1.1:
    Packets: Sent = 4, Received = 4, Lost = 0 (0% loss),
Approximate round trip times in milli-seconds:
    Minimum = 1ms, Maximum = 3ms, Average = 2ms
"""

WIN_PARTIAL = """\
Pinging 10.0.0.9 with 32 bytes of data:
Reply from 10.0.0.9: bytes=32 time=5ms TTL=64
Request timed out.
Reply from 10.0.0.9: bytes=32 time=6ms TTL=64
Request timed out.

Ping statistics for 10.0.0.9:
    Packets: Sent = 4, Received = 2, Lost = 2 (50% loss),
Approximate round trip times in milli-seconds:
    Minimum = 5ms, Maximum = 6ms, Average = 5ms
"""

WIN_OFFLINE = """\
Pinging 10.0.0.99 with 32 bytes of data:
Request timed out.
Request timed out.
Request timed out.
Request timed out.

Ping statistics for 10.0.0.99:
    Packets: Sent = 4, Received = 0, Lost = 4 (100% loss),
"""

WIN_UNREACHABLE = """\
Pinging 10.0.0.99 with 32 bytes of data:
Reply from 192.168.1.1: Destination host unreachable.
Reply from 192.168.1.1: Destination host unreachable.

Ping statistics for 10.0.0.99:
    Packets: Sent = 4, Received = 4, Lost = 0 (0% loss),
"""

LINUX_ONLINE = """\
PING example.com (93.184.216.34) 56(84) bytes of data.
64 bytes from 93.184.216.34 (93.184.216.34): icmp_seq=1 ttl=56 time=11.2 ms
64 bytes from 93.184.216.34 (93.184.216.34): icmp_seq=2 ttl=56 time=10.8 ms

--- example.com ping statistics ---
2 packets transmitted, 2 received, 0% packet loss, time 1001ms
rtt min/avg/max/mdev = 10.800/11.000/11.200/0.200 ms
"""

LINUX_OFFLINE = """\
PING 192.0.2.99 (192.0.2.99) 56(84) bytes of data.

--- 192.0.2.99 ping statistics ---
4 packets transmitted, 0 received, 100% packet loss, time 3063ms
"""

LINUX_UNREACHABLE = """\
PING 192.0.2.99 (192.0.2.99) 56(84) bytes of data.
From 192.0.2.1 icmp_seq=1 Destination Host Unreachable
From 192.0.2.1 icmp_seq=2 Destination Host Unreachable

--- 192.0.2.99 ping statistics ---
2 packets transmitted, 0 received, +2 errors, 100% packet loss, time 1001ms
"""


class TestPingParser:
    def test_windows_online(self):
        parsed = parse_ping_output(WIN_ONLINE, platform_hint="win")
        assert parsed is not None
        assert parsed.sent == 4
        assert parsed.received == 4
        assert parsed.loss_pct == 0.0
        assert parsed.min_ms == 1
        assert parsed.avg_ms == 2
        assert parsed.max_ms == 3

    def test_windows_partial_loss(self):
        parsed = parse_ping_output(WIN_PARTIAL, platform_hint="win")
        assert parsed.sent == 4
        assert parsed.received == 2
        assert parsed.loss_pct == 50.0

    def test_windows_offline(self):
        parsed = parse_ping_output(WIN_OFFLINE, platform_hint="win")
        assert parsed is not None
        assert parsed.received == 0
        assert parsed.loss_pct == 100.0

    def test_windows_unreachable_marker_forces_offline(self):
        parsed = parse_ping_output(WIN_UNREACHABLE, platform_hint="win")
        assert parsed.received == 0  # destination host unreachable counts as failure

    def test_linux_online(self):
        parsed = parse_ping_output(LINUX_ONLINE, platform_hint="posix")
        assert parsed is not None
        assert parsed.sent == 2
        assert parsed.received == 2
        assert parsed.loss_pct == 0.0
        assert parsed.avg_ms == pytest.approx(11.0, abs=0.01)
        assert parsed.min_ms == pytest.approx(10.8, abs=0.01)

    @pytest.mark.parametrize("output", ["", "Unknown output", "Benchmark time=1.2ms", "icmp_seq=1"])
    def test_unrecognized_output_does_not_provide_measurements(self, output):
        assert parse_ping_output(output, platform_hint="win") is None

    def test_fallback_counts_one_posix_reply_once(self):
        parsed = parse_ping_output(
            "64 bytes from 192.0.2.1: icmp_seq=1 ttl=64 time=1.2 ms", platform_hint="posix",
        )
        assert parsed is not None
        assert (parsed.sent, parsed.received, parsed.loss_pct, parsed.avg_ms) == (1, 1, 0.0, 1.2)


class TestPingFunction:
    def _run(self, stdout, returncode=0, stderr=""):
        proc = SimpleNamespace(returncode=returncode, stdout=stdout, stderr=stderr)
        return lambda command: proc

    @pytest.mark.parametrize("windows, output, count, avg, flags", [
        (True, WIN_ONLINE, 4, 2, ["-n", "4", "-w", "2000"]),
        (False, LINUX_ONLINE, 2, 11.0, ["-n", "-c", "2", "-W", "2"]),
    ])
    def test_ping_online(self, monkeypatch, windows, output, count, avg, flags):
        monkeypatch.setattr(ping_module, "_WINDOWS", windows)
        executor = Mock(side_effect=self._run(output))
        result = ping(" 192.168.1.1 ", count=count, executor=executor)
        assert result.ok
        assert result.status == "ONLINE"
        assert result.sent == result.received == count
        assert result.avg_ms == avg
        executor.assert_called_once_with(["ping", *flags, "192.168.1.1"])

    @pytest.mark.parametrize("windows, output, returncode, sent", [
        (True, WIN_OFFLINE, 1, 4),
        (True, WIN_UNREACHABLE, 0, 4),
        (False, LINUX_OFFLINE, 1, 4),
        (False, LINUX_UNREACHABLE, 1, 2),
    ])
    def test_ping_offline(self, monkeypatch, windows, output, returncode, sent):
        monkeypatch.setattr(ping_module, "_WINDOWS", windows)
        result = ping("192.0.2.99", count=sent, executor=self._run(output, returncode))
        assert not result.ok
        assert (result.status, result.sent, result.received, result.packet_loss_pct) == (
            RESULT_OFFLINE, sent, 0, 100.0,
        )

    @pytest.mark.parametrize("nonreply, summary", [
        ("Request timed out.", "Received = 2, Lost = 2 (50% loss)"),
        ("Reply from 192.0.2.1: Destination host unreachable.", "Received = 4, Lost = 0 (0% loss)"),
    ])
    def test_windows_mixed_nonreply_keeps_real_submillisecond_replies(self, monkeypatch, nonreply, summary):
        monkeypatch.setattr(ping_module, "_WINDOWS", True)
        output = WIN_PARTIAL.replace("time=5ms", "time<1ms").replace("time=6ms", "time<1ms")
        output = output.replace("Request timed out.", nonreply).replace("Received = 2, Lost = 2 (50% loss)", summary)
        output = output.replace("Minimum = 5ms, Maximum = 6ms, Average = 5ms", "Minimum = 0ms, Maximum = 0ms, Average = 0ms")
        result = ping("10.0.0.9", executor=self._run(output))
        assert (result.status, result.sent, result.received, result.packet_loss_pct) == (RESULT_WARNING, 4, 2, 50.0)
        assert result.latencies_ms == [1.0, 1.0]

    @pytest.mark.parametrize("failure, expected", [
        (FileNotFoundError("ping"), "not found"),
        (PermissionError("ping"), "permission denied"),
        (OSError("could not start"), "could not run ping"),
        (RuntimeError("runner failed"), "could not run ping"),
        (subprocess.TimeoutExpired(["ping"], 60, output=WIN_ONLINE), "timed out before completion"),
    ])
    def test_ping_process_failures_are_not_measurements(self, failure, expected):
        result = ping("10.0.0.1", executor=Mock(side_effect=failure))
        assert (result.status, result.sent, result.received, result.packet_loss_pct) == (RESULT_ERROR, 0, 0, None)
        assert result.avg_ms is None and result.latencies_ms == []
        assert expected in result.error

    @pytest.mark.parametrize("windows, stdout, returncode, stderr, expected", [
        (True, WIN_OFFLINE.replace("Request timed out.", "General failure."), 1, "", "local transmit"),
        (True, WIN_ONLINE, 0, "PING: transmit failed. Error code 1231.", "local transmit"),
        (True, "Ping request could not find host absent.test.", 1, "", "resolve the target"),
        (False, LINUX_OFFLINE, 1, "ping: sendmsg: Network is unreachable", "local transmit"),
        (False, LINUX_OFFLINE, 1, "connect: Network is unreachable", "local transmit"),
        (False, LINUX_OFFLINE, 2, "", "exit code 2"),
        (False, LINUX_ONLINE, -9, "", "exit code -9"),
        (False, LINUX_ONLINE, None, "", "process exit status"),
        (False, "Unrecognized text time=1ms", 0, "", "usable ICMP measurement"),
        (False, "Unrecognized text", 1, "", "usable ICMP measurement"),
        (True, "", 0, "", "usable ICMP measurement"),
    ])
    def test_ping_output_without_reliable_measurements(self, monkeypatch, windows, stdout, returncode, stderr, expected):
        monkeypatch.setattr(ping_module, "_WINDOWS", windows)
        result = ping("192.0.2.99", executor=self._run(stdout, returncode, stderr))
        assert not result.ok
        assert (result.status, result.sent, result.received, result.packet_loss_pct) == (RESULT_ERROR, 0, 0, None)
        assert result.avg_ms is None and result.latencies_ms == []
        assert expected in result.error

    @pytest.mark.parametrize("target", ["", "not a hostname", "-invalid", "192.0.2.01", "router.test.."])
    def test_invalid_target_does_not_launch_ping(self, target):
        executor = Mock(side_effect=AssertionError("unexpected ping invocation"))
        result = ping(target, executor=executor)
        assert (result.status, result.sent, result.received, result.packet_loss_pct) == (RESULT_ERROR, 0, 0, None)
        assert "valid IPv4 address or hostname" in result.error
        executor.assert_not_called()


# ---------------------------------------------------------------------------
# DNS helpers (socket mocked)
# ---------------------------------------------------------------------------
class TestDns:
    def test_resolve_hostname_success(self, monkeypatch):
        infos = [
            (socket.AF_INET, socket.SOCK_STREAM, 6, "", ("192.0.2.42", 0)),
            (socket.AF_INET, socket.SOCK_STREAM, 6, "", ("192.0.2.42", 0)),  # duplicate
        ]
        resolver = Mock(return_value=infos)
        monkeypatch.setattr(socket, "getaddrinfo", resolver)
        set_timeout = Mock(side_effect=AssertionError("DNS must not change the default socket timeout"))
        monkeypatch.setattr(socket, "setdefaulttimeout", set_timeout)
        result = dns_utils.resolve_hostname(" \tCore.42.example. ")
        assert result.resolved
        assert result.addresses == ["192.0.2.42"]
        assert result.target == "Core.42.example."
        resolver.assert_called_once_with("Core.42.example.", None, socket.AF_INET, socket.SOCK_STREAM)
        set_timeout.assert_not_called()

    def test_resolve_hostname_failure(self, monkeypatch):
        def fail(*a, **k):
            raise socket.gaierror(-2, "Name or service not known")

        monkeypatch.setattr(socket, "getaddrinfo", fail)
        result = dns_utils.resolve_hostname("no-such-host.invalid")
        assert not result.resolved
        assert "resolved" in result.error.lower()

    @pytest.mark.parametrize("resolve", [dns_utils.resolve_to_ip, dns_utils.resolve_hostname])
    def test_ipv4_passthrough(self, monkeypatch, resolve):
        def fail(*a, **k):
            raise AssertionError("IP literals must not hit the resolver")

        monkeypatch.setattr(socket, "getaddrinfo", fail)
        result = resolve(" 192.168.1.1 \t")
        assert result.resolved
        assert result.addresses == ["192.168.1.1"]

    @pytest.mark.parametrize("resolve", [dns_utils.resolve_to_ip, dns_utils.resolve_hostname])
    def test_invalid_targets_never_hit_resolver(self, monkeypatch, resolve):
        resolver = Mock(side_effect=AssertionError("unexpected DNS query"))
        monkeypatch.setattr(socket, "getaddrinfo", resolver)
        for target in ("192.0.2.01", "192.0.2", "192.0.2.256", "router.test..", "router.\x00test", "node|invalid", None):
            result = resolve(target)
            assert not result.resolved and result.addresses == [], target
            assert "valid IPv4 address or hostname" in result.error, target
        resolver.assert_not_called()

    def test_reverse_lookup_failure_is_none(self, monkeypatch):
        def fail(*a, **k):
            raise socket.herror("not found")

        monkeypatch.setattr(socket, "gethostbyaddr", fail)
        assert dns_utils.reverse_lookup("192.168.1.1") is None

    def test_reverse_lookup_success(self, monkeypatch):
        monkeypatch.setattr(socket, "gethostbyaddr", lambda *a, **k: ("router.local", [], []))
        assert dns_utils.reverse_lookup("192.168.1.1") == "router.local"

    @pytest.mark.parametrize("address", [
        "127.0.0.1", " 127.22.33.44 ", "::1", "::ffff:127.0.0.1", "host.test",
        "192.0.2.01", "fe80::1%invalid|scope",
    ])
    def test_reverse_lookup_skips_loopback_and_non_literals(self, monkeypatch, address):
        resolver = Mock(side_effect=AssertionError("unexpected reverse resolution"))
        monkeypatch.setattr(socket, "gethostbyaddr", resolver)
        assert dns_utils.reverse_lookup(address) is None
        resolver.assert_not_called()


# ---------------------------------------------------------------------------
# Port checking (mocked TCP)
# ---------------------------------------------------------------------------
class TestPorts:
    class _FakeSocket:
        """Simulates a TCP socket for deterministic connect outcomes."""

        def __init__(self, connect_error=None, connect_timeout=False):
            self._connect_error = connect_error
            self._connect_timeout = connect_timeout
            self.connect_address = None
            self._timeout = None

        def settimeout(self, value):
            self._timeout = value

        def connect(self, addr):
            self.connect_address = addr
            if self._connect_timeout:
                raise socket.timeout("timed out")
            if self._connect_error is not None:
                raise self._connect_error

        def recv(self, size):
            raise socket.timeout  # no banner in tests

        def close(self):
            pass

    def test_open_port(self, monkeypatch):
        sock = self._FakeSocket()
        monkeypatch.setattr(socket, "socket", Mock(return_value=sock))
        result = ports.check_port(" 127.0.0.1 \t", 8080, timeout_sec=2)
        assert result.status == "open"
        assert sock.connect_address == ("127.0.0.1", 8080)

    def test_closed_port(self, monkeypatch):
        refused = OSError(socket.errno.ECONNREFUSED, "Connection refused")
        monkeypatch.setattr(
            socket, "socket",
            lambda *a, **k: self._FakeSocket(connect_error=refused),
        )
        result = ports.check_port("127.0.0.1", 443, timeout_sec=2)
        assert result.status == "closed"

    def test_timeout_port(self, monkeypatch):
        monkeypatch.setattr(
            socket, "socket",
            lambda *a, **k: self._FakeSocket(connect_timeout=True),
        )
        result = ports.check_port("127.0.0.1", 443, timeout_sec=2)
        assert result.status == "timeout"

    def test_service_name_known(self):
        assert ports.service_name(443) == "HTTPS"
        assert ports.service_name(22) == "SSH"
        assert ports.service_name(3389) == "RDP"

    def test_default_ports(self):
        listed = ports.default_ports()
        assert 22 in listed and 443 in listed and 3389 in listed

    def test_check_ports_returns_list(self, monkeypatch):
        refused = OSError(socket.errno.ECONNREFUSED, "Connection refused")
        sockets = [self._FakeSocket(), self._FakeSocket(connect_error=refused)]
        monkeypatch.setattr(socket, "socket", Mock(side_effect=sockets))
        results = ports.check_ports(" 127.0.0.1 ", [8080, 443], timeout_sec=2)
        assert [(result.port, result.status) for result in results] == [(8080, "open"), (443, "closed")]
        assert [sock.connect_address for sock in sockets] == [("127.0.0.1", 8080), ("127.0.0.1", 443)]

    @pytest.mark.parametrize("target", ["192.0.2.01", "192.0.2", "router.test..", "router.\x00test"])
    def test_invalid_target_never_connects(self, monkeypatch, target):
        connect = Mock(side_effect=AssertionError("unexpected TCP probe"))
        monkeypatch.setattr(ports, "_connect", connect)
        result = ports.check_port(target, 443)
        assert result.service == "invalid"
        assert "valid IPv4 address or hostname" in result.detail
        assert ports.check_ports(target, [443]) == []
        connect.assert_not_called()

    @pytest.mark.parametrize("port_list", [[], [443, 0], [True], ["443"], [65536]])
    def test_invalid_api_port_list_probes_nothing(self, monkeypatch, port_list):
        connect = Mock(side_effect=AssertionError("unexpected TCP probe"))
        monkeypatch.setattr(ports, "_connect", connect)
        assert ports.check_ports("127.0.0.1", port_list) == []
        connect.assert_not_called()

    def test_omitted_api_port_list_uses_defaults(self, monkeypatch):
        connect = Mock(side_effect=lambda host, port, timeout: PortResult(host=host, port=port))
        monkeypatch.setattr(ports, "_connect", connect)
        assert [r.port for r in ports.check_ports("127.0.0.1")] == ports.default_ports()


# ---------------------------------------------------------------------------
# Interface parsers (pure, offline)
# ---------------------------------------------------------------------------
IPCONFIG_SAMPLE = """\
Windows IP Configuration

   Host Name . . . . . . . . . . . . : my-pc

Ethernet adapter Ethernet0:

   Media State . . . . . . . . . . . : Media disconnected
   Physical Address. . . . . . . . . : 00-15-5D-01-02-03

Wireless LAN adapter Wi-Fi:

   Description . . . . . . . . . . . : WLAN Adapter
   Physical Address. . . . . . . . . : A0-47-D7-2C-E9-30
   IPv4 Address. . . . . . . . . . . : 192.168.1.42(Preferred)
   Subnet Mask . . . . . . . . . . . : 255.255.255.0
   Default Gateway . . . . . . . . . : 192.168.1.1
   DNS Servers . . . . . . . . . . . : 192.168.1.1
                                       8.8.8.8
"""

LINUX_ADDRS = """\
1: lo    inet 127.0.0.1/8 scope host lo
2: eth0    inet 10.0.0.5/24 brd 10.0.0.255 scope global dynamic eth0
2: eth0    inet6 fe80::215:5dff:fe01:203/64 scope link
"""

LINUX_LINKS = """\
2: eth0: <BROADCAST,MULTICAST,UP,LOWER_UP> mtu 1500 qdisc fq_codel state UP mode DEFAULT group default qlen 1000\\    link/ether 00:15:5d:01:02:03 brd ff:ff:ff:ff:ff:ff
"""

LINUX_ROUTES = """\
default via 10.0.0.1 dev eth0 proto dhcp metric 100
"""


class TestInterfaceParsers:
    def test_parse_windows_ipconfig(self):
        records = parse_windows_ipconfig(IPCONFIG_SAMPLE)
        assert len(records) == 2
        wifi = next(r for r in records if r["name"] == "Wi-Fi")
        assert wifi["fields"]["IPv4 Address"] == ["192.168.1.42(Preferred)"]
        assert wifi["fields"]["DNS Servers"] == ["192.168.1.1 8.8.8.8"]

    def test_interfaces_from_windows(self):
        records = parse_windows_ipconfig(IPCONFIG_SAMPLE)
        interfaces = interfaces_from_windows(records)
        assert len(interfaces) == 2
        wifi = next(i for i in interfaces if i["name"] == "Wi-Fi")
        assert wifi["mac"] == "a0:47:d7:2c:e9:30"
        assert wifi["ipv4"][0]["address"] == "192.168.1.42"
        assert wifi["ipv4"][0]["prefix"] == 24
        assert wifi["gateway"] == "192.168.1.1"
        assert wifi["dns"] == ["192.168.1.1", "8.8.8.8"]

    def test_parse_linux(self):
        addrs = parse_linux_addrs(LINUX_ADDRS)
        assert addrs["eth0"][0]["address"] == "10.0.0.5"
        assert addrs["eth0"][0]["prefix"] == 24
        links = parse_linux_links(LINUX_LINKS)
        assert links["eth0"] == "00:15:5d:01:02:03"
        routes = parse_linux_routes(LINUX_ROUTES)
        assert routes["eth0"] == "10.0.0.1"

    def test_compute_ipv4_details(self):
        details = compute_ipv4_details("192.168.1.42", "255.255.255.0")
        assert details["prefix"] == 24
        assert details["network"] == "192.168.1.0"
        assert details["broadcast"] == "192.168.1.255"

    def test_compute_ipv4_details_invalid(self):
        details = compute_ipv4_details("not-an-ip", "255.255.255.0")
        assert details["prefix"] is None

    @pytest.mark.parametrize("command_output, address, gateway", [
        (None, None, None),
        (
            "Ethernet adapter Test:\n"
            "   IPv4 Address. . . : 192.0.2.42(Preferred)\n"
            "   Default Gateway . : 192.0.2.1\n",
            "192.0.2.42", "192.0.2.1",
        ),
    ])
    def test_windows_inventory_never_guesses_unknown_fields(self, monkeypatch, command_output, address, gateway):
        run = Mock(return_value=command_output)
        monkeypatch.setattr(info, "_WINDOWS", True)
        monkeypatch.setattr(info, "_run", run)
        monkeypatch.setattr(info, "platform", SimpleNamespace(**{
            key: lambda: "synthetic" for key in ("system", "release", "version", "machine", "processor", "python_version")
        }))
        monkeypatch.setattr(socket, "gethostname", lambda: "fixture-host")
        network_call = Mock(side_effect=AssertionError("inventory must not open sockets or resolve addresses"))
        for name in ("socket", "getaddrinfo", "gethostbyaddr"):
            monkeypatch.setattr(socket, name, network_call)

        gathered = info.collect_network_info()

        run.assert_called_once_with(["ipconfig", "/all"])
        network_call.assert_not_called()
        assert gathered.local_ip == address
        assert gathered.gateway == gateway
        assert gathered.dns_servers == []
        assert (gathered.netmask, gathered.prefix, gathered.network_address, gathered.broadcast) == (None,) * 4

    def test_inventory_ignores_stdout_from_failed_command(self, monkeypatch):
        monkeypatch.setattr(info, "_WINDOWS", False)
        process = SimpleNamespace(stdout=IPCONFIG_SAMPLE, returncode=1)
        monkeypatch.setattr(info.subprocess, "run", Mock(return_value=process))
        assert info._run(["ipconfig", "/all"]) is None
