"""Default configuration values used when no config file or .env is present."""

# ---------------------------------------------------------------------------
# Global thresholds used by connectivity checks, monitoring and the
# troubleshooting engine. Every value here is overrideable via
# ``netwatch.json`` or the ``.env`` file.
# ---------------------------------------------------------------------------

DEFAULT_CONFIG = {
    "app": {
        "name": "NetWatch",
        "version": "1.0.0",
        "log_level": "INFO",
    },
    "paths": {
        # Relative paths are resolved against the project root directory.
        "data_dir": "data",
        "log_dir": "logs",
        "report_dir": "reports",
        "devices_file": "devices.json",
    },
    "network": {
        # ICMP echo-request count and per-reply timeout used by ping tests.
        "ping_count": 4,
        "ping_timeout_ms": 2000,
        # Seconds to wait for a TCP connect when checking a port.
        "tcp_timeout_sec": 3,
        # Seconds to wait for a service banner after a successful connect.
        "banner_timeout_sec": 1,
        # Most common TCP ports checked by default.
        "default_ports": [22, 23, 25, 53, 80, 110, 143, 443, 445, 3389],
    },
    "monitoring": {
        # Seconds between monitoring cycles.
        "interval_sec": 30,
        # Ping count used during a monitoring cycle (kept small for speed).
        "ping_count": 3,
        # How many devices are checked in parallel per cycle.
        "max_workers": 5,
        # Latency (ms) above which a device moves to a WARNING state.
        "latency_warn_ms": 150,
        # Packet-loss percentage at/above which a device moves to WARNING.
        "packet_loss_warn_pct": 20.0,
        # How many probe results are retained per device (ring buffer).
        "history_size": 60,
        # Persist the device store to disk every N cycles.
        "save_every_cycles": 5,
    },
    "troubleshooting": {
        # Average latency (ms) considered "high" / a possible quality problem.
        "high_latency_ms": 150,
        # Average latency (ms) considered "critical".
        "critical_latency_ms": 400,
        # Any packet loss above 0% triggers an instability finding.
    },
    "report": {
        "auto_port_targets": True,
        "port_targets_limit": 5,
    },
}

# TCP port number -> well-known service name (RFC 6335 registered ports).
SERVICES = {
    20: "FTP-Data",
    21: "FTP",
    22: "SSH",
    23: "Telnet",
    25: "SMTP",
    53: "DNS",
    67: "DHCP-Server",
    68: "DHCP-Client",
    69: "TFTP",
    80: "HTTP",
    110: "POP3",
    123: "NTP",
    135: "RPC",
    137: "NetBIOS-NS",
    138: "NetBIOS-DGM",
    139: "NetBIOS-SSN",
    143: "IMAP",
    161: "SNMP",
    179: "BGP",
    389: "LDAP",
    443: "HTTPS",
    445: "SMB",
    465: "SMTPS",
    514: "Syslog",
    587: "SMTP-Submission",
    636: "LDAPS",
    853: "DoT",
    990: "FTPS",
    993: "IMAPS",
    995: "POP3S",
    1433: "MSSQL",
    1521: "Oracle-DB",
    2049: "NFS",
    2375: "Docker",
    2376: "Docker-TLS",
    3306: "MySQL",
    3389: "RDP",
    5432: "PostgreSQL",
    5900: "VNC",
    5985: "WinRM",
    5986: "WinRM-HTTPS",
    6379: "Redis",
    8080: "HTTP-Alt",
    8443: "HTTPS-Alt",
    9000: "App",
    9200: "Elasticsearch",
    27017: "MongoDB",
}
