import asyncio
import dis
import inspect
import logging
import sys
import traceback
from functools import wraps
from logging import Logger, Handler
from types import FunctionType
from typing import Any, Callable, Dict, Optional, Set, Tuple, Type, Union
from warnings import warn

from .sanitize import Sensitive, unwrap_sensitive, format_value


class WrapCallback:
    r"""A callback that wraps the function and executes it.

    This class is designed to be used as a mix-in for logging callables,
    such as functions or methods. These are not created manually, instead
    they are created from other log decorators in this package.
    """

    # default execute wrapped function
    def _logveil_executor(self, fn: FunctionType, *args: Any, **kwargs: Any) -> Any:
        __tracebackhide__ = True
        return fn(*args, **kwargs)

    async def _async_logveil_executor(self, fn: FunctionType, *args: Any, **kwargs: Any) -> Any:
        __tracebackhide__ = True
        return await fn(*args, **kwargs)

    def __call__(self, fn: FunctionType) -> Callable[..., Any]:
        if asyncio.iscoroutinefunction(fn):
            @wraps(fn)
            async def logveil_wrapper(*args: Any, **kwargs: Any) -> Any:
                __tracebackhide__ = True
                return await self._async_logveil_executor(fn, *args, **kwargs)
        else:
            @wraps(fn)
            def logveil_wrapper(*args: Any, **kwargs: Any) -> Any:
                __tracebackhide__ = True
                return self._logveil_executor(fn, *args, **kwargs)

        return logveil_wrapper


class LoggingDecorator(WrapCallback):
    r"""A class that implements the protocol for a logging callable.

    This class are responsible for create logging message for the function
    and log it.

    Attributes:
        log_level: The log level to use for logging.
        message: The message format for the log.
        logger: The logger to use for logging.
            If not set, the logger will be created using the module name of the function.
        handler: The handler to use for logging.
        callable_format_variable: The name of the variable to use for the callable.
        args_kwargs: If True, the message will accept {args} {kwargs} format.
        trace_stack: Whether to include the stack trace in the log.
        capture_locals: Capture the locals of the function.
        include_decorator: Whether to include the decorator in the trace log.
        sanitize_params: Set of parameter names to auto-redact in logs.
    """

    # Global default for sanitize_params
    default_sanitize_params: Optional[Set[str]] = None

    # Files to exclude from stack traces (populated by submodules)
    _internal_files: Set[str] = set()

    def __init__(self, log_level: int, message: str, *, logger: Optional[Logger] = None,
                 handler: Optional[Handler] = None, args_kwargs: bool = True,
                 callable_format_variable: str = "callable",
                 trace_stack: bool = False, capture_locals: bool = False,
                 include_decorator: bool = False,
                 sanitize_params: Optional[Set[str]] = None):
        self.log_level = log_level
        self.message = message

        if logger is not None and handler is not None:
            warn("logger and handler are both set, the handler will be ignored")
            handler = None

        self._logger = logger
        self._handler = handler

        self.callable_format_variable = callable_format_variable
        self.include_decorator = include_decorator
        self.trace_stack = trace_stack or capture_locals
        self.capture_locals = capture_locals
        self.args_kwargs = args_kwargs
        self.sanitize_params = sanitize_params if sanitize_params is not None else self.default_sanitize_params

    @staticmethod
    def log(logger: Logger, log_level: int, msg: str) -> None:
        logger.log(log_level, msg)

    def get_logger(self, fn: FunctionType) -> Logger:
        """
        Returns the logger to use for logging.
        if the logger is not set, the logger will be created using the module name of the function.
        and the handler will be added to the logger if any.
        """
        if self._logger is None:
            self._logger = logging.getLogger(fn.__module__)

            if self._handler is not None:
                self._logger.addHandler(self._handler)

        return self._logger

    @classmethod
    def _is_internal_file(cls, filename: str) -> bool:
        return filename in cls._internal_files

    @classmethod
    def get_stack_summary(cls, include_decorator: bool, *args: Any, **kwargs: Any):
        stack = traceback.StackSummary.extract(traceback.walk_stack(None), *args, **kwargs)
        stack.reverse()

        for frame in stack:
            if include_decorator or not cls._is_internal_file(frame.filename):
                yield frame

    @staticmethod
    def bind_param(fn: FunctionType, *args: Any, **kwargs: Any) -> Dict[str, Any]:
        """
        Returns a dictionary with all the `parameter`: `value` in the function.
        """
        callable_signature = inspect.signature(fn)
        bound_arguments = callable_signature.bind(*args, **kwargs)
        bounded_param = {param_name: bound_arguments.arguments.get(param_name, param_object.default) for
                         param_name, param_object in bound_arguments.signature.parameters.items()}

        return bounded_param

    def _sanitize_bound_params(self, bound_params: Dict[str, Any]) -> Dict[str, str]:
        """Format bound params with sanitization applied."""
        result = {}
        for name, value in bound_params.items():
            result[name] = format_value(value, name, self.sanitize_params)
        return result

    def build_msg(self, fn: FunctionType, fn_args: Any, fn_kwargs: Any, **extra: Any) -> str:
        """
        Builds the message log using the message format and the function arguments.
        """
        format_kwargs = extra

        if self.args_kwargs:
            # Sanitize args and kwargs for display
            sanitized_args = tuple(
                format_value(a, sanitize_params=self.sanitize_params) for a in fn_args
            ) if self.sanitize_params or any(isinstance(a, Sensitive) for a in fn_args) else fn_args
            sanitized_kwargs = {
                k: format_value(v, k, self.sanitize_params) for k, v in fn_kwargs.items()
            } if self.sanitize_params or any(isinstance(v, Sensitive) for v in fn_kwargs.values()) else fn_kwargs
            format_kwargs["args"] = sanitized_args
            format_kwargs["kwargs"] = sanitized_kwargs
        else:
            bound = self.bind_param(fn, *fn_args, **fn_kwargs)
            if self.sanitize_params or any(isinstance(v, Sensitive) for v in bound.values()):
                format_kwargs.update(self._sanitize_bound_params(bound))
            else:
                format_kwargs.update(bound)
        return self.message.format(**format_kwargs)

    @staticmethod
    def _unwrap_args(args: tuple, kwargs: dict) -> Tuple[tuple, dict]:
        """Unwrap Sensitive values before passing to the actual function."""
        unwrapped_args = tuple(unwrap_sensitive(a) for a in args)
        unwrapped_kwargs = {k: unwrap_sensitive(v) for k, v in kwargs.items()}
        return unwrapped_args, unwrapped_kwargs

    def _has_sensitive(self, args: tuple, kwargs: dict) -> bool:
        """Check if any args/kwargs contain Sensitive values."""
        return any(isinstance(a, Sensitive) for a in args) or \
               any(isinstance(v, Sensitive) for v in kwargs.values())

    def _collect_sensitive_info(self, fn, args, kwargs):
        """Collect sensitive parameter names and raw sensitive values.

        Returns:
            sensitive_names: dict mapping parameter name -> mask
            sensitive_objects: list of (real_value, mask) for taint analysis
        """
        sensitive_names = {}
        sensitive_objects = []

        try:
            bound = self.bind_param(fn, *args, **kwargs)
        except TypeError:
            bound = {}

        for name, value in bound.items():
            if isinstance(value, Sensitive):
                sensitive_names[name] = value.mask
                sensitive_objects.append((value.real_value, value.mask))

        if self.sanitize_params:
            for name in self.sanitize_params:
                if name in bound:
                    sensitive_names[name] = "***"
                    sensitive_objects.append((unwrap_sensitive(bound[name]), "***"))

        return sensitive_names, sensitive_objects

    @staticmethod
    def _get_bytecode_deps(code):
        """Analyze bytecode to find local variable dependencies.

        Returns {name: set_of_names_it_depends_on}. Conservative: may
        over-approximate dependencies, which is acceptable since the value
        check filters out false positives.
        """
        deps = {}
        current_loads = set()

        for instr in dis.get_instructions(code):
            if instr.opname in ('LOAD_FAST', 'LOAD_FAST_CHECK',
                                'LOAD_FAST_AND_CLEAR',
                                'LOAD_DEREF', 'LOAD_CLOSURE'):
                current_loads.add(instr.argval)
            elif instr.opname in ('STORE_FAST', 'STORE_DEREF'):
                name = instr.argval
                if name not in deps:
                    deps[name] = set()
                deps[name].update(current_loads)
                current_loads = set()

        return deps

    @staticmethod
    def _transitive_closure(deps, seeds):
        """Find all variable names transitively reachable from seeds via deps."""
        result = set(seeds)
        changed = True
        while changed:
            changed = False
            for name, name_deps in deps.items():
                if name not in result and name_deps & result:
                    result.add(name)
                    changed = True
        return result

    @staticmethod
    def _value_holds_secret(val, sensitive_val):
        """Check if val actually holds/contains the sensitive data.

        Only used on variables already identified as being in the dataflow
        from a tainted variable. Checks whether the actual runtime value
        contains the secret content.
        """
        if isinstance(val, Sensitive):
            val = val.real_value
        if val is sensitive_val:
            return True
        if isinstance(val, str) and isinstance(sensitive_val, str):
            return sensitive_val in val
        if isinstance(val, (list, tuple)):
            return any(LoggingDecorator._value_holds_secret(item, sensitive_val) for item in val)
        if isinstance(val, dict):
            return any(LoggingDecorator._value_holds_secret(v, sensitive_val) for v in val.values())
        if isinstance(val, (set, frozenset)):
            return any(LoggingDecorator._value_holds_secret(item, sensitive_val) for item in val)
        return False

    @staticmethod
    def _is_identity_tainted(val, sensitive_val):
        """Check if val holds the sensitive object via identity (`is`).

        Checks the value itself and elements of containers.
        """
        if isinstance(val, Sensitive):
            val = val.real_value
        if val is sensitive_val:
            return True
        if isinstance(val, (list, tuple)):
            return any(
                (item.real_value if isinstance(item, Sensitive) else item) is sensitive_val
                for item in val
            )
        if isinstance(val, dict):
            return any(
                (v.real_value if isinstance(v, Sensitive) else v) is sensitive_val
                for v in val.values()
            )
        if isinstance(val, (set, frozenset)):
            return any(
                (item.real_value if isinstance(item, Sensitive) else item) is sensitive_val
                for item in val
            )
        return False

    @staticmethod
    def _find_tainted_vars(frames_iter, sensitive_objects):
        """Walk actual frame objects and find locals that should be redacted.

        Uses three-layer analysis per frame:
        1. Identity: find locals holding the exact sensitive object (via `is`)
        2. Value propagation: if no identity match, check function parameters
           for secret content — this propagates taint across call boundaries
           when derived values (e.g. f-strings) are passed to other functions
        3. Bytecode dataflow: analyze bytecode to find which other locals were
           derived from tainted variables
        4. Value check: among flow-tainted locals, only redact those whose
           runtime value actually contains the secret data

        Returns dict mapping (filename, funcname, lineno) -> {var_name: mask}.
        """
        tainted = {}
        for frame_obj, lineno in frames_iter:
            var_masks = {}

            # Layer 1: Identity — which locals hold the sensitive object?
            identity_tainted = {}
            for var_name, var_val in frame_obj.f_locals.items():
                for sens_val, mask in sensitive_objects:
                    if LoggingDecorator._is_identity_tainted(var_val, sens_val):
                        identity_tainted[var_name] = mask
                        break

            # All identity-tainted vars are always redacted
            var_masks.update(identity_tainted)

            # Layer 2: Value propagation — if no identity match, check function
            # parameters for secret content. This handles the case where a derived
            # value (e.g. f-string) was passed to another function as a new object.
            if not identity_tainted:
                param_names = set()
                code = frame_obj.f_code
                # Function parameters are the first N local variable names
                for i in range(code.co_argcount + code.co_kwonlyargcount):
                    if i < len(code.co_varnames):
                        param_names.add(code.co_varnames[i])
                # Also handle *args and **kwargs
                if code.co_flags & 0x04:  # CO_VARARGS
                    idx = code.co_argcount + code.co_kwonlyargcount
                    if idx < len(code.co_varnames):
                        param_names.add(code.co_varnames[idx])
                if code.co_flags & 0x08:  # CO_VARKEYWORDS
                    idx = code.co_argcount + code.co_kwonlyargcount
                    if code.co_flags & 0x04:
                        idx += 1
                    if idx < len(code.co_varnames):
                        param_names.add(code.co_varnames[idx])

                for var_name in param_names:
                    if var_name not in frame_obj.f_locals:
                        continue
                    var_val = frame_obj.f_locals[var_name]
                    for sens_val, mask in sensitive_objects:
                        if LoggingDecorator._value_holds_secret(var_val, sens_val):
                            identity_tainted[var_name] = mask
                            var_masks[var_name] = mask
                            break

            if identity_tainted:
                # Layer 3: Bytecode dataflow — which other locals derive from tainted ones?
                try:
                    deps = LoggingDecorator._get_bytecode_deps(frame_obj.f_code)
                    flow_tainted = LoggingDecorator._transitive_closure(deps, identity_tainted.keys())
                except Exception:
                    flow_tainted = set(identity_tainted.keys())

                # Layer 4: Value check — among flow-tainted, only redact if value holds secret
                for var_name in flow_tainted:
                    if var_name in var_masks:
                        continue
                    if var_name not in frame_obj.f_locals:
                        continue
                    var_val = frame_obj.f_locals[var_name]
                    for sens_val, mask in sensitive_objects:
                        if LoggingDecorator._value_holds_secret(var_val, sens_val):
                            var_masks[var_name] = mask
                            break

            if var_masks:
                key = (frame_obj.f_code.co_filename, frame_obj.f_code.co_name, lineno)
                tainted[key] = var_masks
        return tainted

    @staticmethod
    def _sanitize_frame_locals(stack, sensitive_names, tainted_vars):
        """Redact sensitive values in frame locals.

        Uses two strategies:
        - Name-based: any local variable whose name matches a sensitive param is fully masked.
          Works for any type.
        - Taint-based: variables identified by _find_tainted_vars as containing a sensitive
          value (via object identity, equality, or container membership) are fully masked.
        """
        if not sensitive_names and not tainted_vars:
            return
        for frame in stack:
            if not frame.locals:
                continue
            key = (frame.filename, frame.name, frame.lineno)
            frame_tainted = tainted_vars.get(key, {})
            for var_name in list(frame.locals):
                if var_name in sensitive_names:
                    frame.locals[var_name] = repr(sensitive_names[var_name])
                elif var_name in frame_tainted:
                    frame.locals[var_name] = repr(frame_tainted[var_name])


# Register this file as internal
LoggingDecorator._internal_files.add(__file__)
