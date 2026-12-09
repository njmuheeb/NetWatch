"""Genuine XLSX (Excel) report export built with ``openpyxl``.

The workbook is a real Office Open XML document - not a renamed CSV - with
one worksheet per report section (Summary, Devices, Connectivity, Ports,
Findings). Every value comes from the report dictionary produced by
:func:`netwatch.reports.service.build_report_data`; unavailable values are
left blank on data sheets and shown as ``N/A`` on the summary sheet. The
column layout matches the CSV exports exactly, so the formats stay
interchangeable.
"""

from __future__ import annotations

from typing import Any, Dict, List

from openpyxl import Workbook
from openpyxl.cell import Cell
from openpyxl.cell.cell import ILLEGAL_CHARACTERS_RE
from openpyxl.styles import Font, PatternFill
from openpyxl.worksheet.worksheet import Worksheet

from ..models.results import STATE_PROBE_ERROR
from .service import (
    CONNECTIVITY_FIELDS,
    DEVICE_FIELDS,
    FINDING_FIELDS,
    PORT_FIELDS,
)

_HEADER_FILL = PatternFill("solid", fgColor="1E293B")
_HEADER_FONT = Font(bold=True, color="E2E8F0")
_TITLE_FONT = Font(bold=True, size=14)
_SECTION_FONT = Font(bold=True)

_STATUS_FONTS = {
    "ONLINE": Font(bold=True, color="16A34A"),
    "OPEN": Font(bold=True, color="16A34A"),
    "OFFLINE": Font(bold=True, color="DC2626"),
    "CLOSED": Font(bold=True, color="DC2626"),
    "ERROR": Font(bold=True, color="DC2626"),
    "PROBE_ERROR": Font(bold=True, color="D97706"),
    "FAIL": Font(bold=True, color="DC2626"),
    "CRITICAL": Font(bold=True, color="DC2626"),
    "WARNING": Font(bold=True, color="D97706"),
    "TIMEOUT": Font(bold=True, color="D97706"),
}

_MIN_COL_WIDTH = 8
_MAX_COL_WIDTH = 42


def write_xlsx(data: Dict[str, Any], path: str) -> None:
    """Write the report dictionary to a styled Excel workbook at ``path``."""
    workbook = Workbook()
    summary = workbook.active
    summary.title = "Summary"
    _fill_summary(summary, data)

    _fill_table(workbook.create_sheet("Devices"), DEVICE_FIELDS, data.get("devices", []))
    _fill_table(
        workbook.create_sheet("Connectivity"), CONNECTIVITY_FIELDS, data.get("connectivity", [])
    )
    _fill_table(workbook.create_sheet("Ports"), PORT_FIELDS, data.get("ports", []))
    findings = [
        {**row, "suggestions": " | ".join(row.get("suggestions") or [])}
        for row in data.get("findings", [])
    ]
    _fill_table(workbook.create_sheet("Findings"), FINDING_FIELDS, findings)

    workbook.save(path)


def _write_cell(sheet: Worksheet, row: int, column: int, value: Any) -> Cell:
    if isinstance(value, str):
        # Diagnostic messages may contain control characters that XML cannot store.
        value = ILLEGAL_CHARACTERS_RE.sub("", value)
    cell = sheet.cell(row=row, column=column, value=value)
    if isinstance(value, str):
        cell.data_type = "s"
    return cell


def _fill_summary(sheet: Worksheet, data: Dict[str, Any]) -> None:
    """Render the cover sheet: generator info, totals, system/network facts."""
    generator = data.get("generator", {})
    summary = data.get("summary", {})

    sheet["A1"] = "NetWatch - Network Health Report"
    sheet["A1"].font = _TITLE_FONT

    section, row = _summary_block(sheet, 3, "Report")
    for label, value in [
        ("Generated at", generator.get("generated_at")),
        ("NetWatch version", generator.get("version")),
        ("Hostname", data.get("system", {}).get("hostname")),
    ]:
        sheet.cell(row=row, column=1, value=label)
        _write_cell(sheet, row, 2, _na(value))
        row += 1

    section, row = _summary_block(sheet, row + 1, "Device totals")
    for label, value in [
        ("Total devices", summary.get("total_devices")),
        ("Online", summary.get("online")),
        ("Offline", summary.get("offline")),
        ("Warning", summary.get("warning")),
        ("Unknown", summary.get("unknown")),
        ("Probe errors", summary.get(STATE_PROBE_ERROR, 0)),
        ("Average latency (ms)", summary.get("avg_latency_ms")),
    ]:
        sheet.cell(row=row, column=1, value=label)
        _write_cell(sheet, row, 2, _na(value))
        row += 1

    section, row = _summary_block(sheet, row + 1, "Local network")
    primary = data.get("network", {}).get("primary", {}) or {}
    osinfo = data.get("system", {}).get("os", {})
    netmask = primary.get("netmask")
    if netmask and primary.get("prefix"):
        netmask = f"{netmask} (/{primary['prefix']})"
    for label, value in [
        ("Operating system", f"{osinfo.get('system', '')} {osinfo.get('release', '')}".strip() or None),
        ("Local IP", primary.get("ip")),
        ("Subnet mask", netmask),
        ("Network address", primary.get("network")),
        ("Broadcast address", primary.get("broadcast")),
        ("Default gateway", primary.get("gateway")),
        ("MAC address", primary.get("mac")),
        ("Interface", primary.get("interface")),
        ("DNS servers", ", ".join(primary.get("dns_servers") or []) or None),
    ]:
        sheet.cell(row=row, column=1, value=label)
        _write_cell(sheet, row, 2, _na(value))
        row += 1

    sheet.column_dimensions["A"].width = 24
    sheet.column_dimensions["B"].width = 36


def _summary_block(sheet: Worksheet, row: int, title: str) -> tuple:
    cell = sheet.cell(row=row, column=1, value=title)
    cell.font = _SECTION_FONT
    return title, row + 1


def _fill_table(
    sheet: Worksheet, fields: List[str], rows: List[Dict[str, Any]]
) -> None:
    """Render one data section: styled header row plus one row per record."""
    for column, field in enumerate(fields, start=1):
        cell = sheet.cell(row=1, column=column, value=field)
        cell.font = _HEADER_FONT
        cell.fill = _HEADER_FILL
    for row_index, record in enumerate(rows, start=2):
        for column, field in enumerate(fields, start=1):
            value = record.get(field)
            cell = _write_cell(sheet, row_index, column, value)
            if field in ("status", "severity"):
                font = _STATUS_FONTS.get(str(value).upper())
                if font is not None:
                    cell.font = font

    _autosize(sheet, len(fields), len(rows))
    sheet.freeze_panes = "A2"
    if rows:
        sheet.auto_filter.ref = (
            f"A1:{_column_letter(len(fields))}{len(rows) + 1}"
        )


def _autosize(sheet: Worksheet, columns: int, rows: int) -> None:
    for column in range(1, columns + 1):
        width = len(str(sheet.cell(row=1, column=column).value or ""))
        for row in range(2, rows + 2):
            value = sheet.cell(row=row, column=column).value
            if value is not None:
                width = max(width, len(str(value)))
        sheet.column_dimensions[_column_letter(column)].width = min(
            max(width + 2, _MIN_COL_WIDTH), _MAX_COL_WIDTH
        )


def _column_letter(index: int) -> str:
    letters = ""
    while index:
        index, remainder = divmod(index - 1, 26)
        letters = chr(65 + remainder) + letters
    return letters


def _na(value: Any) -> Any:
    return "N/A" if value is None else value
