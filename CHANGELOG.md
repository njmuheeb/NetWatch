# Changelog

## 1.0.0

NetWatch combines local IPv4 inventory, DNS and ICMP diagnostics, targeted TCP
checks, manual device monitoring, and HTML, JSON, CSV, and XLSX reporting.

- Separate local probe execution failures from measured ICMP downtime. Missing
  measurements stay unavailable, and legacy check history is preserved.
- Reject malformed numeric IPv4 inputs before DNS, enforce one CLI action per
  invocation, and report invalid runtime settings before creating directories.
- Keep recent activity readable when a log contains invalid text. Include probe
  errors and their context in local output and report exports.
- Prevent stale local inventory writers from overwriting edits. Select the
  IPv4 gateway from dual-stack Windows network inventory.
- Document the measurement model and release procedure, add contribution and
  security guidance, and verify on Windows and Linux.
