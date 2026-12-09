"""NetWatch command-line entry point.

Run the interactive menu with ``python -m netwatch`` or use one of the
script-style flags below for quick, non-interactive operations:

    python -m netwatch --info
    python -m netwatch --check 127.0.0.1
    python -m netwatch --troubleshoot 127.0.0.1
    python -m netwatch --report --no-live
    python -m netwatch --monitor-cycles 2
"""

from __future__ import annotations

import argparse
import sys
from typing import List, Optional

from . import __version__
from .config.app_config import load_config
from .core.activity import setup_logging
from .network.ports import parse_port_list
from .network.validators import validate_target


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
    actions = parser.add_mutually_exclusive_group()
    actions.add_argument("--info", action="store_true", help="show local network information and exit")
    actions.add_argument(
        "--check",
        "--ping",
        metavar="TARGET",
        help="run a connectivity test against one IPv4/hostname and exit",
    )
    actions.add_argument(
        "--ports",
        metavar="TARGET",
        help="check common TCP ports on one IPv4/hostname and exit",
    )
    parser.add_argument(
        "--port",
        metavar="PORT",
        action="append",
        dest="custom_ports",
        help="replace default ports with these TCP ports (repeatable; spaces or commas accepted)",
    )
    actions.add_argument(
        "--troubleshoot",
        metavar="TARGET",
        help="run the troubleshooting assistant on one target and exit",
    )
    actions.add_argument(
        "--report",
        action="store_true",
        help="generate HTML, JSON, CSV, and XLSX reports for configured devices",
    )
    parser.add_argument(
        "--no-live",
        action="store_true",
        help="with --report: use stored metrics instead of running live checks",
    )
    actions.add_argument(
        "--monitor-cycles",
        metavar="N",
        type=int,
        help="run N monitoring cycles over the configured devices, then exit",
    )
    actions.add_argument(
        "--add-device",
        nargs=3,
        metavar=("NAME", "TARGET", "TYPE"),
        help='add an authorized device (e.g. --add-device "Local Computer" 127.0.0.1 PC)',
    )
    actions.add_argument("--list-devices", action="store_true", help="list configured devices and exit")
    actions.add_argument("--remove-device", metavar="NAME", help="remove a device by name")
    parser.add_argument(
        "--no-color", action="store_true", help="disable ANSI colors in terminal output"
    )
    return parser


def main(argv: Optional[List[str]] = None) -> int:
    """Process command-line arguments and run the application."""
    parser = _build_parser()
    args = parser.parse_args(argv)

    if args.monitor_cycles is not None and args.monitor_cycles < 1:
        print("--monitor-cycles must be a positive integer.", file=sys.stderr)
        return 2
    if args.no_live and not args.report:
        print("--no-live requires --report.", file=sys.stderr)
        return 2
    custom_ports = None
    if args.custom_ports is not None:
        if args.ports is None:
            print("--port requires --ports.", file=sys.stderr)
            return 2
        try:
            custom_ports = [port for text in args.custom_ports for port in parse_port_list(text)]
        except ValueError as exc:
            print(f"Invalid custom port list: {exc}", file=sys.stderr)
            return 2
    added_target = args.add_device[1] if args.add_device else None
    for target in (args.check, args.ports, args.troubleshoot, added_target):
        if target is not None:
            valid, reason = validate_target(target)
            if not valid:
                print(f"Invalid target: {reason}", file=sys.stderr)
                return 2

    try:
        return _run(args, custom_ports)
    except KeyboardInterrupt:
        print("\nCancelled.", file=sys.stderr)
        return 130


def _run(args: argparse.Namespace, custom_ports: Optional[List[int]]) -> int:
    try:
        config = load_config(config_file=args.config)
        setup_logging(config)
    except (ValueError, OSError) as exc:
        print(f"Could not load configuration: {exc}", file=sys.stderr)
        return 2

    if args.no_color:
        _disable_color()

    from .ui.app import NetWatchApp

    cli_mode = any((
        args.info, args.add_device, args.list_devices, args.remove_device is not None,
        args.check, args.ports, args.troubleshoot, args.report, args.monitor_cycles,
    ))
    app = NetWatchApp(config, cli_mode=cli_mode)

    # ------------------------------------------------------------------ info
    if args.info:
        app.menu_network_info()
        return 0

    # ------------------------------------------------------------ add device
    if args.add_device:
        name, target, device_type = args.add_device
        from .models.device import DEVICE_TYPES, Device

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

    if args.remove_device is not None:
        removed = False
        for device in app.store.all():
            if device.name.lower() == args.remove_device.lower():
                try:
                    removed = app.store.remove(device.id)
                except ValueError as exc:
                    print(f"Could not remove device: {exc}", file=sys.stderr)
                    return 1
                break
        if removed:
            print(f"Device removed: {args.remove_device}")
            return 0
        print(f"No device named '{args.remove_device}'.")
        return 1

    # ---------------------------------------------------- single target ops
    if args.check is not None:
        app.menu_connectivity(target=args.check)
        return 0

    if args.ports is not None:
        return 0 if app.menu_ports(target=args.ports, custom_ports=custom_ports) else 2

    if args.troubleshoot is not None:
        app.menu_troubleshoot(target=args.troubleshoot)
        return 0

    # ---------------------------------------------------------------- report
    if args.report:
        return 0 if app.menu_report(run_live=not args.no_live) else 1

    # -------------------------------------------------------- monitor cycles
    if args.monitor_cycles is not None:
        return app.run_monitor_cli(cycles=args.monitor_cycles)

    # ---------------------------------------------------------- interactive
    return app.run()


def _disable_color() -> None:
    from .ui import console

    console.set_colors(False)


if __name__ == "__main__":  # pragma: no cover
    sys.exit(main())
