"""S14 memory exception-message convention checker (stdlib AST only).

The implementation lives in the small ``s14_guard`` package.  It scans a
production source root (``services/memory/app``) and rejects exception-message
construction that can interpolate request/upstream content or unknown values.
Only a bounded, explicit grammar is accepted; unknown or ambiguous forms fail
closed.

Documented residuals: dependency-origin exceptions, exception causes and bare
rethrows of external parameters, custom ``__str__`` implementations and ASGI
traceback logging are outside this raise-site convention.  Alias resolution is
bounded to the local/module assignment, import, container and helper shapes
implemented here; arbitrary call-site parameter propagation or dynamic code
construction beyond those checks remains outside the grammar.  The guard trusts
the approved ``app.error_metadata`` module binding for helper calls; the
helpers' runtime validation and loss-of-validation mutation checks live in
``test_error_metadata.py`` rather than in this static checker.  A few
conservative false positives are intentional (for example, a safe local dict
passed as ``HTTPException.detail`` or a mutation-shaped attribute assignment
on a non-exception object).
"""

from __future__ import annotations

from .s14_guard import ScanResult, scan

__all__ = ["ScanResult", "scan"]
