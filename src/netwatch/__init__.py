"""NetWatch - Network Monitoring & Troubleshooting Toolkit.

NetWatch is a practical, dependency-free (Python standard library only)
toolkit for discovering network information, testing connectivity,
checking common TCP services, monitoring authorized devices, and
generating professional network health reports.

Layout:
    netwatch.config         configuration loading (defaults + JSON + .env)
    netwatch.core           application bootstrapping and runtime paths
    netwatch.models         data models (Device, results)
    netwatch.network        info, validation, DNS, ICMP ping, TCP ports
    netwatch.monitoring     device store + periodic monitoring engine
    netwatch.troubleshooting  rule-based troubleshooting engine
    netwatch.reports        JSON / CSV / HTML report generation
    netwatch.ui             console interface (dashboard, menus, topology)
    netwatch.main           entry point (``python -m netwatch``)
"""

__title__ = "NetWatch"
__version__ = "1.0.0"
__license__ = "MIT"
__author__ = "NetWatch Contributors"
__description__ = "Network Monitoring & Troubleshooting Toolkit"
