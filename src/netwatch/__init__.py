"""NetWatch - Network Monitoring & Troubleshooting Toolkit.

NetWatch collects local network information, checks explicit targets,
monitors authorized devices, and exports health reports. Diagnostics use
the Python standard library and OS utilities; XLSX export uses openpyxl.

Layout:
    netwatch.config         configuration loading (defaults + JSON + .env)
    netwatch.core           diagnostic logging and activity journal
    netwatch.models         data models (Device, results)
    netwatch.network        info, validation, DNS, ICMP ping, TCP ports
    netwatch.monitoring     device store + periodic monitoring engine
    netwatch.troubleshooting  rule-based troubleshooting engine
    netwatch.reports        JSON / CSV / HTML / XLSX report generation
    netwatch.ui             console interface (dashboard, menus, topology)
    netwatch.main           entry point (``python -m netwatch``)
"""

__title__ = "NetWatch"
__version__ = "1.0.0"
__license__ = "MIT"
__author__ = "NetWatch Contributors"
__description__ = "Network Monitoring & Troubleshooting Toolkit"
