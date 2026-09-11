"""NetWatch command-line entry point.

Run the interactive menu with ``python -m netwatch`` or use one of the
script-style flags below for quick, non-interactive operations:

    python -m netwatch --info
    python -m netwatch --check 8.8.8.8
    python -m netwatch --troubleshoot 192.168.1.1
    python -m netwatch --report --no-live
    python -m netwatch --monitor-cycles 2
"""

from __future__ import annotations

import argparse
import logging
import sys
from typing import List, Optional

from . import __version__
from .config.app_config import load_config
from .core.activity import setup_logging
from .monitoring.store import DeviceStore
from .network.validators import validate_target

logger = logging.getLogger("netwatch.main")


def _build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="netwatch",
        description=(
            "NetWatch - network monitoring & troubleshooting toolkit. "
            "Only probes targets you explicitly provide."
        ),
    )
    parser.add_argument("--version", action="version", version=f"NetWatch {__version__}")
    parser.add_argument(
        "--config", metavar="PATH", default=None, help="path to a netwatch.json config file"
    )
    parser.add_argument("--info", action="store_true", help="show local network information and exit")
    parser.add_argument(
        "--check",
        "--ping",
        metavar="TARGET",
        help="run a connectivity test against one IPv4/hostname and exit",
    )
    parser.add_argument(
        "--ports",
        metavar="TARGET",
        help="check common TCP ports on one IPv4/hostname and exit",
    )
    parser.add_argument(
        "--port",
        metavar="PORT",
        action="append",
        dest="custom_ports",
        help="custom port to include in the --ports check (repeatable)",
    )
    parser.add_argument(
        "--troubleshoot",
        metavar="TARGET",
        help="run the troubleshooting assistant on one target and exit",
    )
    parser.add_argument(
        "--report",
        action="store_true",
        help="generate JSON/CSV/HTML reports for configured devices",
    )
    parser.add_argument(
        "--no-live",
        action="store_true",
        help="with --report: use stored metrics instead of running live checks",
    )
    parser.add_argument(
        "--monitor-cycles",
        metavar="N",
        type=int,
        default=0,
        help="run N monitoring cycles over the configured devices, then exit",
    )
    parser.add_argument(
        "--add-device",
        nargs=3,
        metavar=("NAME", "TARGET", "TYPE"),
        help="add an authorized device (e.g. --add-device Router1 192.168.1.1 Router)",
    )
    parser.add_argument("--list-devices", action="store_true", help="list configured devices and exit")
    parser.add_argument("--remove-device", metavar="NAME", help="remove a device by name")
    parser.add_argument(
        "--no-color", action="store_true", help="disable ANSI colors in terminal output"
    )
    return parser


def main(argv: Optional[List[str]] = None) -> int:
    """Process command-line arguments and run the application."""
    parser = _build_parser()
    args = parser.parse_args(argv)

    config = load_config(config_file=args.config)
    setup_logging(config)

    if args.no_color:
        _disable_color()

    from .ui.app import NetWatchApp

    app = NetWatchApp(config, cli_mode=True)

    # ------------------------------------------------------------------ info
    if args.info:
        app.menu_network_info()
        return 0

    # ------------------------------------------------------------ add device
    if args.add_device:
        name, target, device_type = args.add_device
        from .models.device import DEVICE_TYPES, Device

        valid, reason = validate_target(target)
        if not valid:
            print(f"Invalid target: {reason}")
            return 2
        if device_type not in DEVICE_TYPES:
            print(f"Unknown device type '{device_type}'. Choose from: {', '.join(DEVICE_TYPES)}")
            return 2
        device = Device(name=name, ip=target, device_type=device_type)
        try:
            app.store.add(device)
        except ValueError as exc:
            print(f"Could not add device: {exc}")
            return 2
        print(f"Device added: {name} ({target}) [{device_type}]")
        return 0

    # ------------------------------------------------------- list / remove
    if args.list_devices:
        app._print_device_list()
        return 0

    if args.remove_device:
        removed = False
        for device in app.store.all():
            if device.name.lower() == args.remove_device.lower():
                removed = app.store.remove(device.id)
                break
        if removed:
            print(f"Device removed: {args.remove_device}")
            return 0
        print(f"No device named '{args.remove_device}'.")
        return 1

    # ---------------------------------------------------- single target ops
    target = args.check or args.ports or args.troubleshoot
    if target:
        valid, reason = validate_target(target)
        if not valid:
            print(f"Invalid target: {reason}")
            return 2

    if args.check:
        app.menu_connectivity(target=args.check)
        return 0

    if args.ports:
        custom = " ".join(args.custom_ports) if args.custom_ports else None
        app.menu_ports(target=args.ports, custom_ports=custom)
        return 0

    if args.troubleshoot:
        app.menu_troubleshoot(target=args.troubleshoot)
        return 0

    # ---------------------------------------------------------------- report
    if args.report:
        app.menu_report(run_live=not args.no_live)
        return 0

    # -------------------------------------------------------- monitor cycles
    if args.monitor_cycles > 0:
        return app.run_monitor_cli(cycles=args.monitor_cycles)

    # ---------------------------------------------------------- interactive
    return app.run()


def _disable_color() -> None:
    from .ui import console

    console.set_colors(False)


if __name__ == "__main__":  # pragma: no cover
    sys.exit(main())
