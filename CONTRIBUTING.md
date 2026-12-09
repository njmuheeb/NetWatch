# Contributing

Read [the architecture guide](docs/architecture.md) before changing module
boundaries. Keep patches focused and use test-owned loopback services or mocked
DNS, ICMP, and TCP outcomes. Do not probe external systems from tests.

From a Python virtual environment at the repository root:

```bash
python -m pip install -e ".[dev]"
python -m pip check
python -m compileall -q src tests
python -m pytest
```

Explain the user-facing change and include regression coverage for a defect.
Keep private inventory, logs, and reports out of Git. Remove identifying data
from screenshots before publication. See [the security policy](SECURITY.md).
