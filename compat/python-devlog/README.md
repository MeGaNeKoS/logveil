python-devlog
=============

> ⚠️ **Deprecated.** This package has been renamed to [`logveil`](https://pypi.org/project/logveil/).
> This package is now a thin compatibility shim that re-exports everything from `logveil`.
> It will emit a `DeprecationWarning` on import.

## Migration

```bash
pip install logveil
```

```python
# Before
from devlog import log_on_start, log_on_end, log_on_error

# After
from logveil import log_on_start, log_on_end, log_on_error
```

All APIs are identical — only the package and import name changes.

## Why the rename?

`python-devlog` has been renamed to `logveil` to better reflect its purpose as a logging veil/mask for your code.
See the [logveil repository](https://github.com/MeGaNeKoS/logveil) for full documentation.
