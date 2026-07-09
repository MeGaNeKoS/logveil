import warnings

warnings.warn(
    "python-devlog is deprecated and only a compatibility shim. "
    "Please migrate to 'logveil': pip install logveil  "
    "and replace 'from devlog import ...' with 'from logveil import ...'.",
    DeprecationWarning,
    stacklevel=2,
)

from logveil import log_on_start, log_on_end, log_on_error, system_excepthook_overwrite, Sensitive

__all__ = ["log_on_start", "log_on_end", "log_on_error", "system_excepthook_overwrite", "Sensitive"]
