"""Report generation (JSON / CSV / HTML)."""

from .service import build_report_data, generate_report, write_csv, write_html, write_json
from .templates import render_html

__all__ = ["generate_report", "build_report_data", "render_html", "write_json", "write_csv", "write_html"]
