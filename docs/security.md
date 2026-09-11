# NetWatch - Security Review

NetWatch is a **monitoring tool for authorized networks only**. This
document is both a review of the current code and the security contract
the project commits to.

> NetWatch contains NO scanning automation, NO exploitation features,
> NO credential attacks, NO stealth/evasion techniques and NO code that
> attempts to bypass security controls. It only performs checks against
> targets the user explicitly types in or stores in the device list.

## 1. Input validation

All user input that reaches the OS networking layer is validated by
`src/netwatch/network/validators.py`:

* Targets must be a syntactically valid **IPv4 address** or **hostname**.
  URLs, paths, CIDR blocks, IP ranges, whitespace-separated commands and
  shell metacharacters are rejected.
* Ports must be integers in `1..65535`.
* Device names, descriptions and types are length-limited and type-checked
  at the `DeviceStore` layer.
* Every menu entry point re-validates before running a check - there is
  no place where an unvalidated string can reach the OS.

## 2. No arbitrary command execution

* The `ping` tool is invoked with `subprocess.run([...])` using an
  **argument list and `shell=False`** - never a shell string.
* The only variable in the argument list is the validated target; ping
  flags are fixed constants.
* No other subprocess invocations take user-controlled input.

## 3. Explicit, authorized targets only

* Port checks require an explicit host. NetWatch never iterates subnets,
  discovers hosts, or probes ranges.
* Device monitoring only touches entries in the user-managed
  `data/devices.json`.
* There is no port *scanning* in the offensive sense: checks are a
  bounded list of well-known ports (or explicit custom ports) on one host.

## 4. No destructive operations

NetWatch performs read-only operations:

* ICMP echo requests (ping),
* DNS queries,
* single TCP connections (no data is sent beyond a banner read),
* local file reads/writes.

There is no traffic injection, no packet crafting, no DoS behaviour.

## 5. Secrets

* NetWatch has no secrets. No passwords, tokens or API keys exist in the
  codebase.
* `.env.example` documents optional tuning variables only.
* `.gitignore` excludes `.env` and runtime data/logs from version control.
* The config loader has no credentials handling.

## 6. Safe file handling

* Device state and reports are written **atomically** (temp file +
  rename) to prevent corruption (`utils/json_io.py`).
* `safe_filename()` strips anything outside `[A-Za-z0-9._-]` before user
  data is used in file names, preventing path traversal.
* Report HTML **escapes every dynamic value** (`html.escape`) - device
  names or hostnames cannot inject markup or script into reports.
* CSV generation uses the standard `csv` module, which quotes values
  correctly.

## 7. Error messages do not leak secrets

* Errors are sanitized: subprocess errors show only the exception type,
  ping errors are friendly descriptions, DNS errors are categorized
  (NXDOMAIN vs timeout).
* Raw stack traces go to the local log file, not to the terminal.

## 8. Dependencies

* **Zero runtime dependencies** - Python 3.8+ standard library only.
* Development/test dependency: `pytest` only.
* No third-party networking or scraping libraries are imported.

## 9. DoS / resource limits

* Ping counts are capped (1-20 per test).
* Monitoring uses a bounded thread pool (default 5 workers).
* Per-reply and TCP connect timeouts are enforced everywhere.
* Report generation is limited to the devices in the store.

## 10. Confirmed by tests

The following are covered by the automated test suite:

* `validate_target` rejects URLs, paths, CIDR blocks, command separators.
* Port checks only accept `1..65535`.
* HTML reports escape `<script>` injection.
* Atomic writes survive corrupt input files.
* Monitoring only touches store devices.

## Responsibilities of the operator

* Only run NetWatch against networks you are **authorized** to test.
* Keep `data/`, `logs/` and generated reports out of public repositories
  (`.gitignore` handles this by default).
* Review `netwatch.json`/`.env` before committing any custom configuration.
