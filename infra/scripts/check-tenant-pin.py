#!/usr/bin/env python3
"""Fail when a function reaches a tenant table without pinning the tenant role.

The tenancy claim rests on one rule: a transaction that reads or writes tenant
rows must first assume a role that RLS actually applies to. Under the owner
login a missing pin is invisible -- ``SET LOCAL`` outside a transaction is a
silent no-op and the owner bypasses every policy -- so the defect does not
surface until the DSN moves to a capability login. That is exactly how six
stores shipped inert.

S08 sharpened the check from file scope to function scope. The earlier guard
only looked at a file that contained ``set_config('app.current_org_id'`` and
then let one ``pgtenant.PinOrg`` or ``SET LOCAL ROLE`` anywhere in that file
exempt every other line. A sibling function that read a tenant table with no
pin was invisible, and a file whose only pin was ``pgtenant.PinOrg`` (with no
GUC literal) was never scanned at all. This guard now parses every tracked Go
file, walks each function and func literal separately, and asks one question
per function:

* Does it write the org GUC without also pinning a role? (the original rule,
  kept so an unpinned ``set_config`` is still a hard failure). GUC-write
  detection does not require a full pin statement: an aliased call
  (``... AS org_id``) still writes the GUC, so it is still reported.
* Does it reference a tenant table -- ``ibex_core.<ident>`` or
  ``ibex_billing.<ident>``, bare or quoted, after ``FROM`` (including
  ``FROM ONLY``), ``JOIN``, ``UPDATE`` (including ``UPDATE ONLY``),
  ``INSERT INTO``, ``DELETE FROM`` (including ``ONLY``) or ``TRUNCATE [TABLE]
  [ONLY]`` (including comma-separated and parenthesized ``ONLY (name)``
  targets) -- without a pin?

After ``FROM`` or ``JOIN``, a reference immediately followed by ``(`` is a
SECURITY DEFINER call, not a table read, and is out of scope here; the definer
owns the access decision. After ``INSERT INTO``, ``UPDATE`` or ``DELETE FROM`` a
following ``(`` is a column list, so the table is still a tenant write. SQL
comments are ignored while scanning. Quoted schema identifiers preserve case:
``"ibex_core"`` is the tenant schema, while ``"IBEX_CORE"`` is a distinct schema
and is not treated as tenant; unquoted ``IBEX_CORE`` folds to ``ibex_core``.
Quoted identifiers are normalised and the diagnostic prints the canonical
``schema.table`` name. Other table-bearing commands covered include ``MERGE
INTO`` targets and ``USING`` source relations, ``COPY`` targets, ``LOCK TABLE``
target lists, and standalone ``TABLE`` commands plus ``TABLE`` shorthand
sources after ``FROM``, an ``INSERT INTO`` target, ``EXPLAIN``, ``AS``, or
``FOR``.

Package-level func literals, including closures nested in composite-literal
initializers, are scanned as units of their own. A package-level string
const/var is resolved only when a function passes it
directly as the SQL argument of an ``Exec*``/``Query*`` call in the same file.
Anything else -- a const built by a call, declared in another file, or assembled
at runtime -- is not resolved, and its SQL is not seen.

What counts as a pin
--------------------
A function is pinning when its own body contains ``pgtenant.PinOrg``, calls the
package's pin wrapper (``setOrgRLS`` or ``setOrgScope``), or issues both
``SET LOCAL ROLE ibex_app`` and ``set_config('app.current_org_id', ...)``. Only
``ibex_app`` counts: ``SET LOCAL ROLE ibex_service`` (or any other role) is not
a tenant pin, because that role can bypass RLS. Comments and non-SQL string
literals are dropped before matching, so a commented-out pin, or a log line that
merely names a pin symbol, does not count. A string literal counts only when it
is a full pin statement -- the ``SET LOCAL ROLE ibex_app`` and/or
``set_config('app.current_org_id', ...)`` statement, anchored end to end, with no
Go format verb that marks it as prose. That keeps a pin the function builds and
hands to a helper, such as ``LoadOrg``'s statement slice, while rejecting a log
line that names both symbols.

What the exemptions assume (they do not prove a pin)
----------------------------------------------------
Two shapes are exempt, and both are assumptions about the caller. Neither is
evidence in the callee:

* A func literal passed to one of the pinning helpers is assumed to run after
  that helper issued ``SET LOCAL ROLE ibex_app`` and then the GUC. The exempt set is
  ``withTenant``, ``withOrgReadTx``, ``withOrgTx``, ``withClaimTx``, and
  ``settle`` -- each body was read and confirmed to pin. ``withReaderTx`` and
  ``withTx`` do **not** pin (``services/auth/internal/repository/tenant.go:44-50``);
  a literal passed to either is scanned like any other code, not exempted.
* An unexported helper that takes a ``*sql.Tx`` parameter is assumed to receive a
  transaction its caller already pinned. An unexported method/function whose
  parameter or receiver is a same-file struct with a ``*sql.Tx`` field is exempt
  only when its own body references that field through that receiver/parameter
  variable (for example ``s.tx`` or ``in.tx``); a use inside a local or header
  shadow, a variable or field/deref target reassigned in the body, or a unit
  that ignores its own field -- even if it touches another value's ``.tx`` -- is
  scanned.
  Either shape is exempt only when every caller visible in the same file is
  itself pinned, exempt, or a transaction conduit whose own callers are trusted.
  A pass-through that merely carries a transaction cannot launder trust for a
  caller that was already rejected. A helper reached from an
  exported function that does not pin is **not** exempt: that is the
  ``GetAgents`` -> ``getAgents`` delegation the old rule let through. Callers in
  other files are not visible to this parser, so a helper called only from
  another file is treated as having no in-file caller and stays exempt.

Known limits (the guard does not catch these)
---------------------------------------------
The check is same-file and syntactic, so a passing tree is not proof of
correctness. The path/order gaps are asserted in ``test_check_tenant_pin.py`` so
they stay visible; the rest are recorded here:

* Not path- or order-sensitive. A pin that runs *after* the read, or a pin on
  only one branch of a conditional, passes: any pin text in the function body
  satisfies the rule.
* A pin performed by a helper the guard does not recognise is not credited, so
  the function is still treated as unpinned.
* Unqualified table names are not matched because resolving them needs the SQL
  search_path. Qualified ``ibex_core.*`` and ``ibex_billing.*`` references are
  matched bare or quoted (with quoted schema case preserved), including optional
  catalog prefixes, comma-separated ``FROM`` lists, nested SELECTs, ``FROM
  ONLY``, ``UPDATE ONLY``, ``DELETE FROM ONLY``, parenthesized ``ONLY (name)``
  and ``TRUNCATE [TABLE] [ONLY]`` with comma-separated targets.
* Cross-file callers are invisible. A helper called only from another file is
  treated as having no in-file caller.
* A SQL string assembled by concatenation, built by a call, or declared in
  another file is not resolved, so its tenant read is not seen. A multi-name
  package const spec is resolved only when every RHS item is one standalone
  string literal and the name and value counts match; mixed, non-string,
  arity-mismatched, and concatenated forms stay unresolved. Package ``var``
  values are invalidated conservatively when written: any same-file write
  invalidates a multi-name ``var``, while a single-name ``var`` is invalidated
  by an ``init`` write or a write positioned earlier in the source than the
  use (a later-position sibling write keeps the existing position-sensitive
  behavior).
* Shadowing is syntactic: a local binding of a package const hides it only
  inside the binding's scope -- its enclosing brace block, or, for an ``if``,
  ``for``, ``switch``, or type-switch header initialiser, that statement
  including its body (and, for ``if``, any ``else``/``else if`` chain). A short
  declaration's shadow begins at the end of its declaration/RHS rather than at
  ``:=``, so the RHS still resolves a package const. Header body-brace detection
  skips composite-literal, type-conversion, and function-literal braces before
  the real body. An explicit header ``;`` may be followed by a newline,
  parenthesised or operator-continued condition, or a type-switch guard, while a
  body ``}`` followed by ``;`` and a new statement is not a header continuation.
  Header keyword recognition handles ``else if``, labels, ``case``/``default``
  clauses, and a newline between the keyword and the binding. ``select`` has no
  header initialiser, and bindings introduced in its communication clauses are
  not modelled as scoped shadows for package consts (the guard may resolve the
  package const through them). Parameters, named result parameters, and local
  bindings -- including those of an enclosing function visible to a nested func
  literal -- and grouped ``var`` bindings anywhere in the unit/scope disable
  pin/helper-name credit conservatively, while a package-qualified parameter
  type is not a shadow. Simple comma-separated
  local bindings are covered, and local grouped ``var``/``const`` specs share
  the package splitter: raw-string newlines are not boundaries and Go semicolon
  insertion decides each newline, so a continuation line after an operator does
  not become a binding name. A type-switch guard variable declared after an init
  statement (``switch y := 1; readSQL := v.(type)``) is not recognised as a
  header-scoped binding by the general header-scope helpers, so for package
  const/local-name shadowing it falls back to generic local-declaration handling
  instead of the switch statement scope; the struct-tx rebinding check separately
  treats a same-named receiver's guard declaration as a switch-local span so it
  does not reject the receiver. For nested func-literal propagation, a header
  short declaration's shadow span begins at ``:=`` rather than after its RHS
  (pre-existing behavior), so a func literal inside the header RHS can see the
  name as an enclosing local.
* A helper with no in-file caller is trusted, so its caller's pin is never
  checked.
* The caller graph is syntactic. Bare references, selector calls, method
  values that end an expression (assignment, argument, return, composite
  element), and parenthesised selector calls are edges; a selector inside a
  comparison or a longer field chain is not treated as a method value, so a
  helper reached only through an unmodelled expression shape can still have no
  recorded caller and stays exempt.
* The struct-tx exemption is syntactic: every direct ``<var>.<field>`` use must
  be outside local/header shadows and the receiver/parameter variable (or its
  direct ``<var>.<field>``/deref target) must not be reassigned in the body;
  writes to other fields of the wrapper are ignored. Declaration shadows directly
  in a switch/select case clause end at the next ``case``/``default`` keyword or
  the enclosing brace; nested clauses at a deeper brace depth use their own
  enclosing block. A transaction field reached
  through an alias, a promoted path, or another expression is not credited
  (conservative: it may be reported). An unshadowed decoy ``s.tx`` reference
  combined with a query through another wrapper parameter's ``other.tx`` can
  still satisfy the shape heuristic, and a tx-field write through an alias or
  pointer indirection (for example ``p := &s.tx; *p = other.tx`` or
  ``t := s; t.tx = ...``) is not recognised as reassigning the receiver or
  parameter.
* GUC-write detection recognises statements opening with ``SELECT``,
  ``WITH ... AS (``, ``VALUES (``, ``INSERT``, ``UPDATE``, ``DELETE``,
  ``MERGE``, ``EXPLAIN``, ``CREATE [TEMP|TEMPORARY|UNLOGGED] TABLE ... AS
  SELECT``, ``COPY (query) TO ...`` (query bodies may open with
  ``SELECT``/``WITH``/``VALUES``/``TABLE``/``MERGE``/``INSERT INTO``,
  optionally wrapped in up to 16 extra grouping paren pairs), ``PREPARE name
  (types?) AS SELECT``, and ``DECLARE name ... CURSOR FOR SELECT`` (including
  ``EXPLAIN (`` and optional bounded leading ``(`` grouping before a query
  starter for these forms, such as ``CREATE TABLE t AS (SELECT ...)`` and
  ``COPY ((SELECT ...))``),
  a bare ``set_config(`` (optionally ``pg_catalog.``), and standalone ``SET
  [LOCAL | SESSION] app.current_org_id = <value>`` with a bounded single value
  (single-quoted, quoted identifier, ``$N`` bind, signed/number, or bare word
  such as ``error``/``DEFAULT``) and an optional empty/``;``-separated later
  tail. A standalone ``SET`` write accepts no value expression or prose after
  the value; ``E'...'``/``U&'...'`` prefixed values are not matched there.
  Starter
  structure is bounded: ``UPDATE`` requires a target, ``SET``, and an
  assignment with ``=``; ``INSERT`` requires ``INTO`` and a target before
  ``VALUES``/``SELECT``/``WITH``/``TABLE``; ``DELETE`` requires ``FROM`` and a
  target; ``MERGE`` requires ``INTO`` target, ``USING`` source (relation or
  parenthesized query), ``ON`` condition, and one or more ``WHEN [NOT] MATCHED
  [BY TARGET|SOURCE] [AND condition] THEN`` clauses with ``UPDATE SET``
  (optional bounded action ``WHERE`` expression), ``INSERT`` (optional
  columns and ``VALUES``/``DEFAULT VALUES``), ``DELETE`` (optional bounded
  action ``WHERE`` expression), or ``DO NOTHING`` actions, optional
  ``RETURNING``; ``EXPLAIN`` requires a
  nested statement starter after optional
  ``ANALYZE``/``ANALYSE``/``VERBOSE`` or a validated parenthesized option
  list; ``COPY (query)`` requires a closing query paren and a bounded ``TO``
  destination, optional bounded ``WITH (...)`` options or legacy ``WITH CSV
  HEADER``-style words, optional trailing ``;``, and any later ``;``-separated
  statement is validated by the normal later-statement grammar; and the
  ``CREATE``/``PREPARE``/``DECLARE`` forms require their ``AS``/``FOR`` query
  starter before the call and a valid query tail after it. Leading ``;``
  statement separators and grouping parens before a query starter are
  recognised, and a leading ``(`` is not accepted before a bare call or a
  statement separator. All grouping parens in a statement must balance: an
  unclosed ``(SELECT ...`` fragment is not write evidence, while a balanced
  ``((SELECT ...))`` still is. Quoted identifiers for the callable
  (``"set_config"``/``"pg_catalog"`` exact lowercase only, so ``"SET_CONFIG"``
  is a different function) and E-string or ``U&`` string GUC-name literals are
  recognised. For GUC-write evidence, simple Go format verbs and ``{}`` inside
  SQL-quoted strings/identifiers (including ``''`` escapes, E-strings, and
  dollar quotes) are treated as SQL value text, not prose; unquoted format
  verbs/``{}`` still reject the literal. Indexed (``%[1]d``) and dynamic-width
  (``%*d``) Go verbs inside a quoted SQL value are still treated as prose
  conservatively. An unquoted SQL modulo operator may resemble a Go verb when
  a word follows it (for example ``% y``), so such a statement is treated as
  prose; quote the operand or avoid the bare ``%`` in a SQL literal if it must
  be evidence. Pin/role evidence stays strict: any Go format verb or ``{}``
  anywhere in the literal, including inside SQL quotes, denies pin credit.
* Semicolon-separated later statements are validated by bounded full-token
  grammars for ``SELECT``/``WITH ... SELECT``, ``INSERT`` (including
  ``ON CONFLICT DO UPDATE SET ... [WHERE expr]``), ``UPDATE``, ``DELETE``,
  ``VALUES``, ``COPY``, ``TABLE``, ``LOCK``, ``TRUNCATE``, ``SET`` (including
  ``SET TIME ZONE INTERVAL '...' [fields [TO fields]]`` with optional sign and
  bounded YEAR/MONTH/DAY/HOUR/MINUTE/SECOND fields, signed/number/string time
  zones, and unqualified ``SET param TO value``), ``RESET`` (including
  ``RESET LOCAL``/``RESET SESSION`` for known, quoted, or qualified
  parameters), ``CALL``, ``EXECUTE``, ``DEALLOCATE``, ``ANALYZE`` (including
  multi-target lists with optional column lists), ``DO``, ``PREPARE``,
  ``EXPLAIN`` (including validated parenthesized options: boolean options
  accept bare or ``true``/``false``/``on``/``off``/``1``/``0``, ``FORMAT``
  accepts ``text``/``json``/``xml``/``yaml``, ``SERIALIZE`` accepts
  ``text``/``binary``, and options require comma separators), ``MERGE``
  (target, ``USING`` source, ``ON`` condition, ``WHEN`` clauses with ``UPDATE
  SET``/``INSERT``/``DELETE``/``DO NOTHING`` actions including optional
  bounded action ``WHERE`` expressions, optional ``RETURNING``),
  later ``CREATE [GLOBAL|LOCAL] [TEMP|TEMPORARY|UNLOGGED] TABLE ... AS
  <query>`` and ``DECLARE ... CURSOR FOR <query>`` (including grouped
  ``(SELECT ...)``, ``(TABLE ...)``, and ``(VALUES ...)`` queries, bounded
  set-operator chains over those queries, and optional bounded
  ``ORDER BY``/``LIMIT``/``OFFSET``/``FETCH`` tails), and
  transaction commands (including ``START``/``END``/``ABORT``). A GUC-write
  literal opening with ``WITH`` validates bounded data-modifying CTE bodies
  (``INSERT``/``UPDATE``/``DELETE``/``MERGE``) with the same later-statement
  grammar, and wrapper-led ``WITH``/``EXPLAIN``/``PREPARE``/``MERGE`` literals
  are validated as full statements so malformed prose clauses are rejected. A
  wrapper whose main statement is not ``MERGE`` falls back to the bounded
  prefix/suffix write check when the whole-wrapper expression parser cannot
  consume a valid expression (for example ``ARRAY[1]``); if wrapper validation
  exhausts recursion, the literal is indeterminate: write evidence is accepted
  but certified pin credit is denied. ``COPY`` query bodies opening with
  ``MERGE`` are validated by the bounded ``MERGE`` grammar, and ``COPY``
  query bodies opening with ``INSERT INTO`` are validated by the bounded
  later-statement insert grammar (including ``RETURNING``, ``DEFAULT
  VALUES``, parenthesized ``SELECT``/``VALUES`` sources, ``ON CONFLICT [ON
  CONSTRAINT name] [WHERE index_predicate] DO UPDATE|NOTHING``, and up to 16
  extra grouped body-parenthesis pairs).
  ``COPY`` options accept a bounded known option-name set in parenthesized
  form and legacy
  ``WITH CSV HEADER``-style words; unknown option names and invalid ``FORMAT``
  enum values are rejected, while other known value options (``DELIMITER``,
  ``ON_ERROR``, ``LOG_VERBOSITY``, etc.) accept bounded simple value tokens
  (``ON_ERROR`` is FROM-only in PostgreSQL but that restriction is not
  enforced here). Unqualified ``SET ... TO``/``SET ... =`` parameter names
  accept a single identifier except bounded prose and statement keywords
  (``failed``, ``execute``, ``select``, etc.); qualified names, quoted names,
  known runtime parameters, and any bounded single value token (including
  ``error``) are accepted. Forms outside those bounded grammars --
  such as malformed or prose ``MERGE``/CTE/``CREATE``/``DECLARE`` shapes -- are
  treated as non-write evidence rather than matched, and are pinned by the clean
  control fixtures. Wrapped ``MERGE`` statements are supported for ``EXPLAIN``
  (including legacy option words), ``PREPARE ... AS``, and ``WITH ... MERGE``;
  ``MERGE`` remains outside ``CREATE ... AS`` and ``DECLARE ... FOR`` query
  contexts, and ``EXPLAIN``/``PREPARE``-wrapped ``MERGE`` retains the same
  bounded ``WHEN``-clause grammar as standalone ``MERGE``. PostgreSQL 17
  action-level ``WHERE`` clauses on ``MERGE`` UPDATE/DELETE actions use the
  bounded expression parser and remain non-evidence when malformed or prose.
  Grouped query tails followed by ``UNION``/``INTERSECT``/``EXCEPT``
  (optionally ``ALL``/``DISTINCT``) outside one parenthesized group, such as
  ``CREATE TABLE t AS (SELECT 1) UNION SELECT 2``, are accepted for
  ``CREATE``/``PREPARE``/``DECLARE`` queries with bounded set-operator depth
  (16 grouped levels), term count (32 terms), and trailing clauses (8), plus
  optional ``ORDER BY``/``LIMIT <expr>``/``OFFSET <expr> [ROW|ROWS]``/
  ``FETCH [FIRST|NEXT] [<expr>] [PERCENT] ROW|ROWS ONLY|WITH TIES`` tails
  (the numeric operands are bounded expressions such as ``LIMIT 1 + 2`` and
  ``OFFSET 1 + 2 ROWS``). The same bounds apply to root statement set-op
  tails for ``CREATE``/``DECLARE``/``EXPLAIN`` (with a synthetic first term
  counted and closing-paren depth threaded); root ``PREPARE`` keeps its
  legacy set-op tail behavior. Bound exhaustion (depth
  17, 33 terms, more than 8 trailing clauses, deep RHS parens, or parser
  recursion) is indeterminate: write evidence is retained while certified pin
  credit is denied. Malformed chains (consecutive operators, duplicate or
  trailing modifiers, clause keywords before an operator, or non-query DML
  terms) are not write evidence and cannot grant pin credit. Set-op terms in
  ``CREATE``/``PREPARE``/``DECLARE`` accept only ``SELECT``/``WITH``/
  ``VALUES``/``TABLE`` (including parenthesized queries); DML/MERGE/INSERT/
  UPDATE/DELETE terms are rejected there, while single ``PREPARE ... AS
  MERGE``, DML CTE bodies, and ``EXPLAIN`` retain the DML-allowing grammar.
  ``CREATE`` column lists allow bounded nested parentheses scanned iteratively:
  the outer column-list paren counts, 64 total opens are accepted and 65 are
  rejected; malformed or deeper column lists stay non-evidence. Boundary
  fixtures: ``S08_LATER_GRAMMAR_DEEP_UNPINNED`` pins depth 16/32-term valid
  writes plus depth 17, 33-term, 200-paren RHS, and 1200-paren indeterminate
  writes; ``S08_LATER_GRAMMAR_DEEP_CLEAN`` pins the remaining clean deep
  shapes (excess column depth and no-GUC literals);
  ``S08_CREATE_COLUMN_DEPTH_BOUNDARY_UNPINNED``/``_CLEAN`` pin 64/65 opens.
* Additional bounded known-limit shapes, asserted clean by the
  ``GUC_KNOWN_LIMIT_SHAPES_CLEAN`` fixture: a ``COPY``-leading literal whose
  later ``;``-statement contains ``set_config`` (``COPY (SELECT 1) TO STDOUT;
  SELECT set_config(...)``) is not write evidence; ``COPY`` bodies starting
  with ``SELECT``/``WITH``/``VALUES``/``TABLE`` (possibly grouped) fall through
  to the inside-tail validator, while ``INSERT``/``MERGE`` bodies are
  classified structurally up to 16 extra grouping-paren levels and grouped,
  unclassifiable, or over-bound DML bodies are indeterminate (write evidence
  retained, certified pin credit denied) rather than certified; quoted enum
  forms (``EXPLAIN (FORMAT 'json')``, ``COPY ... WITH (FORMAT 'csv')``),
  legacy ``DELIMITER AS ','``, and interval field precision (``INTERVAL '1'
  SECOND(3)``) are not matched. Known prose-noise accepted shape: ``COPY ...
  WITH (DELIMITER failed)`` is accepted as write evidence because known value
  options take a bounded simple value token; ``SET failed = bar`` is rejected
  by the parameter-position prose check. Accepted residuals: ``FETCH FIRST
  <expr> PERCENT ROWS`` accepts any bounded expression before ``PERCENT``
  (including an identifier named ``percent``), though malformed ``PERCENT``
  forms without ``ROWS`` or ``ONLY``/``WITH TIES`` are rejected; ``ON
  CONFLICT ... WHERE`` without a conflict target is accepted even though
  PostgreSQL requires an index predicate target.
* A log or error literal that is exactly a SQL-looking ``set_config`` statement
  is indistinguishable from executed SQL and can be reported as a GUC write;
  likewise a log literal that is exactly a valid pin statement can satisfy a pin.
  Because GUC-write evidence now accepts simple Go format markers inside SQL
  quoted values, a log-only ``SELECT set_config(..., '%s', ...)`` literal can
  report as a GUC write; this is an intended trade-off, while pin/role evidence
  still rejects any format marker anywhere. An inline combined role+GUC literal
  with a bind placeholder is rejected as prose even when passed directly to
  ``ExecContext``; a resolved package const with the same text is trusted only
  because it is known to be a SQL argument.
* The SQL tokenizer is bounded: nested PostgreSQL block comments and
  ``$tag$`` dollar-quoted strings are modelled, ``E'...'`` strings (with
  backslash and doubled-quote escapes) are tokenized as single string tokens
  in the tail grammar too, and a GUC-name argument may be a plain, E-string,
  or ``U&`` string literal, but general non-standard string escape decoding
  such as ``U&'...'`` escapes in table-reference text or
  ``standard_conforming_strings=off`` is not. Ordinary SQL strings/comments
  are opaque.
* The ``TABLE`` shorthand is recognised at statement start, after ``;``,
  ``(``, ``)``, set/CTE operators, ``FROM``, ``EXPLAIN`` (including legacy
  ``ANALYZE``/``ANALYSE``/``VERBOSE`` words and validated option groups),
  ``AS``, ``FOR``, and after an ``INSERT INTO`` target (with optional ``AS``
  alias, column list, or ``OVERRIDING {SYSTEM|USER} VALUE``), including nested
  ``WITH``/``EXPLAIN``/``PREPARE`` INSERT heads; it covers ``SELECT ... FROM
  TABLE``, ``INSERT INTO t TABLE``, ``EXPLAIN ... TABLE``, ``CREATE ... AS
  TABLE``, ``PREPARE ... AS TABLE``, and ``DECLARE ... FOR TABLE``. It still
  requires a plausible SQL statement starter in the same ``;``-separated
  segment, so prose such as ``please select from table ibex_core.agents`` is
  not reported; other non-standard query-introducing contexts remain
  unrecognised.
* Table-reference detection scans every string literal in the function, not
  only SQL-argument literals; any string literal containing a SQL command
  keyword (including ``TABLE``, ``LOCK``, ``COPY``, or ``USING``) and a tenant
  table reference (including prose, or prose that starts with a SQL starter
  word) can be reported as a read. Parenthesized ``TABLE`` sources are covered
  in ``SELECT ... FROM (TABLE ...)``, ``INSERT ... (TABLE ...)``, later
  ``CREATE``/``DECLARE`` grouped query tails, and ``MERGE ... USING (TABLE
  ...)``.
* Python keeps the legacy file-scope substring rule for GUC writes: a comment
  or prose naming the role pin can exempt a writer, and per-function scanning
  does not apply.

The allowlist is the only place a cross-tenant access is asserted by hand. It is
keyed by ``(file, function)``: an entry exempts only the named function, and the
rest of the file is still scanned. The reason names the ``ibex_core`` object the
function reaches and either a SECURITY DEFINER function or an owner-DSN CLI path.

The Go parser, the file selection, the allowlist, and the CLI are here; the
detection rules -- const resolution, the pin/GUC predicates, the exemption
predicates, and the caller-graph helpers -- live in ``tenant_pin_rules.py``.
Package spec parsing lives in ``tenant_pin_specs.py`` with local grouped specs
in ``tenant_pin_grouped.py``; parameter, result, and effective scope helpers
live in ``tenant_pin_scope.py``, local-name propagation and binding checks in
``tenant_pin_locals.py``, and header-binding scope in ``tenant_pin_header.py``.
Struct-tx field/shadow analysis lives in ``tenant_pin_txscope.py`` with the
exemption predicate in ``tenant_pin_txexempt.py``; caller edges live in
``tenant_pin_callgraph.py`` and helper-scope text views in
``tenant_pin_helper_scope.py``. Literal decoding lives in
``tenant_pin_literals.py``, and SQL table-reference tokenizing/parsing lives in
``tenant_pin_sql.py``.

Exit 1 on a violation, 0 otherwise. Stdlib only.
"""

from __future__ import annotations

import re
import shutil
import subprocess  # nosec B404 - fixed argv, no shell, no user input
import sys
from dataclasses import dataclass, field
from pathlib import Path
from typing import NamedTuple

sys.path.insert(0, str(Path(__file__).resolve().parent))
# The parsing surface stays importable from this module: the tests import
# ``lex``, ``_match_pair`` and ``_declarations`` here, and the move did not
# change that entry point. ``_blank`` is re-exported only.
from tenant_pin_lexer import (  # noqa: F401,E402
    _blank,
    _match_pair,
    _nesting_delta,
    lex,
    lex_with_raw_newlines,
)
from tenant_pin_callgraph import _calls_pinned  # noqa: E402
from tenant_pin_consts import _package_consts  # noqa: E402
from tenant_pin_locals import (  # noqa: E402
    _UnitScopeSource,
    _flatten,
    _initialize_unit_scopes,
    _line_of,
)
from tenant_pin_scope import _named_result_names, _unit_scope  # noqa: E402
from tenant_pin_report import (  # noqa: E402
    report_clean as _report_clean,
    report_missing as _report_missing,
    report_violations as _report_violations,
)
from tenant_pin_type_context import (  # noqa: E402
    make_pointer_context,
    pointer_type_declaration as _pointer_type_declaration,
)
from tenant_pin_helper_scope import (  # noqa: E402
    HelperScope,
    helper_scope_nocomment,
    helper_scope_raw_newlines,
    helper_scope_text,
    package_text,
)
from tenant_pin_rules import (  # noqa: E402
    GUC_WRITE,
    ROLE_PIN,
    Unit,
    _caller_graph,
    _decl_names,
    _guc_const_literals,
    _is_allowlisted,
    _own_masked,
    _own_text,
    _pinned_units,
    _shape_exempt,
    _tx_conduit,
    _unit_guc_text,
    _unit_pin_text,
    _unit_problems,
    _unit_read_text,
    _UnitTexts,
)


IDENT = re.compile(r"[^\W\d]\w*")
TYPE_STRUCT = re.compile(r"\btype\s+([^\W\d]\w*)\s+struct\s*\{")
TYPE_WORD = re.compile(r"(?<!\w)(?:interface|struct)\s*$")
# One struct field that holds a transaction: a named field (``tx *sql.Tx``) or
# an embedded ``*sql.Tx``, whose promoted name is ``Tx``.
TX_FIELD = re.compile(r"^(?:(?P<name>[^\W\d]\w*)\s+)?\*sql\.Tx\b")


class AllowlistEntry(NamedTuple):
    """One hand-asserted exception, scoped to a single function."""

    file: str
    function: str
    reason: str
    date: str


# Functions that legitimately reach tenant data without a function-level pin,
# each with the reason it is safe. Keep this list short and justified; it is the
# only way to bypass the guard, so an unexplained entry defeats it. An entry
# exempts exactly one named function: the rest of the file is still scanned, so a
# new unpinned read in a sibling function is caught. Every entry is a
# ``(file, function)`` pair, never a bare file and never a ``with*Tx`` helper.
_PRIVACY_AUDIT_LEDGER = "packages/privacyaudit/ledger.go"
ALLOWED: tuple[AllowlistEntry, ...] = (
    AllowlistEntry(
        file=_PRIVACY_AUDIT_LEDGER,
        function="SetCurrentOrgID",
        reason=(
            "Owner-DSN CLI (infra/scripts/cmd/privacy-audit-verify) sets "
            "app.current_org_id for its ibex_core.privacy_audit_ledger "
            "verification under the owner login; it never serves a tenant "
            "request."
        ),
        date="2026-12-06",
    ),
    AllowlistEntry(
        file=_PRIVACY_AUDIT_LEDGER,
        function="listDistinctOrgs",
        reason=(
            "Reached only from tests today: ResolveOrgs returns before it when a "
            "filter is set, and the owner-DSN CLI's no-filter path calls the "
            "SECURITY DEFINER ibex_core.privacy_audit_list_orgs() instead of this "
            "ibex_core.privacy_audit_ledger read. No service imports the package; "
            "its only production consumer is that owner-DSN CLI."
        ),
        date="2026-12-06",
    ),
    AllowlistEntry(
        file=_PRIVACY_AUDIT_LEDGER,
        function="LoadEntries",
        reason=(
            "Owner-DSN CLI reads ibex_core.privacy_audit_ledger under the owner "
            "login to verify the hash chain; it never serves a tenant request."
        ),
        date="2026-12-06",
    ),
)

# Test code sets the GUC to *simulate* a tenant and asserts on it; it is not a
# production read path and pinning it would test the pin with the pin. Test
# support packages (``relaytest``, ``testutil``) are imported only by tests and
# are skipped for the same reason.
SKIP_SUFFIXES = ("_test.go",)
SKIP_SEGMENTS = (
    "/tests/",
    "/testdata/",
    "/.venv/",
    "/build/",
    "/relaytest/",
    "/testutil/",
)
# Benchmark harnesses run against an owner DSN by design, like the privacy-audit
# CLI: they seed and measure, they do not serve a tenant request.
SKIP_PREFIXES = ("benchmarks/",)


def _is_keyword(text: str, index: int, word: str) -> bool:
    if not text.startswith(word, index):
        return False
    before = text[index - 1] if index > 0 else " "
    after = text[index + len(word)] if index + len(word) < len(text) else " "
    return not (before.isalnum() or before == "_") and not (after.isalnum() or after == "_")


def _skip_space(text: str, index: int, limit: int) -> int:
    while index < limit and text[index].isspace():
        index += 1
    return index


def _skip_group(masked: str, index: int, opening: str, closing: str) -> int:
    """Offset just past the balanced group at ``index``; -1 when unbalanced."""
    end = _match_pair(masked, index, opening, closing)
    if end == -1:
        return -1
    return _skip_space(masked, end + 1, len(masked))


def _skip_optional_group(masked: str, index: int, opening: str, closing: str) -> int:
    """Offset past a group when one opens at ``index``; ``index`` when none does."""
    if index >= len(masked) or masked[index] != opening:
        return index
    return _skip_group(masked, index, opening, closing)


def _parameter_list(receiver: str, params: str) -> str:
    """A declaration's receiver and parameters as one valid parameter list.

    The receiver is carried with the parameters so a method on a transaction-
    carrying wrapper is recognized like one taking a ``*sql.Tx``. Concatenating
    the two parenthesized groups, ``(s *S)(ctx context.Context)``, is not a
    parameter list: only the first outer pair is stripped, so the first item
    spans both groups and every parameter after the receiver is hidden from
    shadow checks. Merging their contents keeps receiver type information
    visible to the transaction predicates.
    """
    if not receiver:
        return params
    items: list[str] = []
    for group in (receiver, params):
        body = group.strip()
        if body.startswith("(") and body.endswith(")"):
            body = body[1:-1]
        if body.strip():
            items.append(body.strip())
    return f"({', '.join(items)})"


def _parse_decl(masked: str, start: int) -> Unit | None:
    """Parse a top-level ``func`` declaration starting at ``start``."""
    index = _skip_space(masked, start + len("func"), len(masked))
    receiver = ""
    if masked[index:index + 1] == "(":
        end = _match_pair(masked, index, "(", ")")
        if end == -1:
            return None
        receiver = masked[index:end + 1]
        index = _skip_space(masked, end + 1, len(masked))
    signature = _parse_signature(masked, index)
    if signature is None:
        return None
    name, params, params_end = signature
    body = _find_body(masked, params_end + 1, len(masked))
    if body is None:
        return None
    # The receiver joins the params so a method on a transaction-carrying
    # wrapper is recognized like a *sql.Tx parameter.
    return Unit(
        name=name,
        kind="decl",
        params=_parameter_list(receiver, params),
        body=body,
        result_names=_named_result_names(masked[params_end + 1:body[0]]),
    )


def _parse_signature(masked: str, index: int) -> tuple[str, str, int] | None:
    """Name, parameter text, and the params' closing offset of a declaration."""
    match = IDENT.match(masked, index)
    if match is None:
        return None
    name = match.group(0)
    if name == "func":
        return None
    index = _skip_space(masked, match.end(), len(masked))
    index = _skip_optional_group(masked, index, "[", "]")
    if index < 0:
        return None
    if index >= len(masked) or masked[index] != "(":
        return None
    params_end = _match_pair(masked, index, "(", ")")
    if params_end == -1:
        return None
    return name, masked[index:params_end + 1], params_end


def _tx_wrapper_types(masked: str) -> dict[str, set[str]]:
    """Same-file struct types with a ``*sql.Tx`` field, mapped to the field name.

    The field name is what a method must reference before it can be assumed to
    use the caller's transaction. A struct that merely carries a tx is not
    evidence that a given method uses it: the method may ignore the field and
    open a fresh, unpinned transaction, so the body is checked separately.
    """
    wrappers: dict[str, set[str]] = {}
    for match in TYPE_STRUCT.finditer(masked):
        start = match.end() - 1
        end = _match_pair(masked, start, "{", "}")
        if end == -1:
            continue
        fields = _tx_field_names(masked[start:end + 1])
        if fields:
            wrappers[match.group(1)] = fields
    return wrappers


def _tx_field_names(struct_body: str) -> set[str]:
    """Names of the ``*sql.Tx`` fields declared inside one struct body."""
    body = struct_body.strip()
    if body.startswith("{"):
        body = body[1:]
    if body.endswith("}"):
        body = body[:-1]
    names: set[str] = set()
    for line in re.split(r"[\n;]", body):
        match = TX_FIELD.match(line.strip())
        if match is not None:
            names.add(match.group("name") or "Tx")
    return names


def _find_body(masked: str, index: int, limit: int) -> tuple[int, int] | None:
    """Span of the body block that opens between ``index`` and ``limit``."""
    body_start = _find_brace(masked, index, limit)
    if body_start == -1:
        return None
    body_end = _match_pair(masked, body_start, "{", "}")
    return (body_start, body_end) if body_end != -1 else None


def _find_brace(masked: str, index: int, limit: int) -> int:
    """Offset of the ``{`` that opens outside every paren and bracket group.

    A ``{`` inside a parameter list or a generic constraint belongs to a type,
    not to the body, so the scan ignores it until both groups close. An inline
    ``interface{...}`` or ``struct{...}`` result type is skipped the same way.
    """
    parens = 0
    brackets = 0
    for cursor in range(index, limit):
        char = masked[cursor]
        parens += _nesting_delta(char, "(", ")")
        brackets += _nesting_delta(char, "[", "]")
        if parens < 0 or brackets < 0:
            return -1
        if char == "{" and _at_top_level(parens, brackets):
            return _brace_or_nested(masked, cursor, limit)
    return -1


def _brace_or_nested(masked: str, cursor: int, limit: int) -> int:
    """The body brace at ``cursor``, or the body found after a type group."""
    if TYPE_WORD.search(masked, 0, cursor) is None:
        return cursor
    end = _skip_group(masked, cursor, "{", "}")
    return _find_brace(masked, end, limit) if end != -1 else -1


def _at_top_level(parens: int, brackets: int) -> bool:
    """True when no paren or bracket group is open."""
    return parens == 0 and brackets == 0


def _space_before(masked: str, index: int) -> int:
    while index >= 0 and masked[index].isspace():
        index -= 1
    return index


def _selector_callee(
    masked: str, name: str
) -> tuple[str, bool] | None:
    declaration = re.search(
        rf"\bfunc\s*\([^)]*\)\s*{re.escape(name)}\s*\(", masked
    )
    if declaration is None:
        return None
    return name, True


def _callee_before(
    masked: str, position: int
) -> tuple[str, bool] | None:
    """Name and selector flag of the call containing ``position``."""
    index = _space_before(masked, position - 1)
    if index < 0 or masked[index] not in "(,":
        return None
    opening = _open_paren_of(masked, index)
    if opening == -1:
        return None
    start = max(0, opening - 120)
    match = re.search(
        r"(?<!\w)([^\W\d]\w*)\s*$", masked[start:opening]
    )
    if match is None:
        return None
    name = match.group(1)
    before = masked[start:start + match.start(1)].rstrip()
    if not before.endswith("."):
        return name, False
    return _selector_callee(masked, name)


def _open_paren_of(masked: str, index: int) -> int:
    """Offset of the ``(`` that opens the argument list closed at ``index``."""
    depth = 0
    for cursor in range(index, -1, -1):
        char = masked[cursor]
        if char == ")":
            depth += 1
        elif char == "(" and depth == 0:
            return cursor
        elif char == "(":
            depth -= 1
    return -1


@dataclass
class _TextView:
    """Masked/nocomment text and the offsets raw-string newlines occupy."""

    masked: str
    nocomment: str | None = None
    raw_newlines: frozenset[int] = field(default_factory=frozenset)

    def pointer_context(self):
        """Build the cached pointer-declaration context for this text."""
        source = self.masked if self.nocomment is None else self.nocomment
        return make_pointer_context(self.masked, source, self.raw_newlines)


def _find_literals(text: _TextView, body: tuple[int, int]) -> list[Unit]:
    """Func literals directly inside ``body`` (nested literals belong to them)."""
    units: list[Unit] = []
    index = body[0] + 1
    while index < body[1]:
        unit = _next_literal(text, index, body[1])
        if unit is None:
            index += 1
            continue
        units.append(unit)
        index = unit.body[1] + 1
    return units


def _next_literal(text: _TextView, index: int, limit: int) -> Unit | None:
    """The func literal whose ``func`` keyword sits at ``index``, if it has a body."""
    masked = text.masked
    if not _is_keyword(masked, index, "func"):
        return None
    if not _is_literal_context(text, index):
        return None
    cursor = _skip_space(masked, index + len("func"), limit)
    if cursor >= limit or masked[cursor] != "(":
        return None
    params_end = _match_pair(masked, cursor, "(", ")")
    if params_end == -1:
        return None
    body = _find_body(masked, params_end + 1, limit)
    if body is None:
        return None
    callee_info = _callee_before(masked, index)
    callee = callee_info[0] if callee_info is not None else None
    return Unit(
        name=None,
        kind="literal",
        params=masked[cursor:params_end + 1],
        body=body,
        callee=callee,
        callee_selector=bool(callee_info and callee_info[1]),
        result_names=_named_result_names(masked[params_end + 1:body[0]]),
    )


# Characters that put a func keyword in expression position. A func keyword
# preceded by an identifier is a function *type* (``var hook func()``), whose
# following block is unrelated code, not its body.
LITERAL_PREFIXES = frozenset("=(,:{;([")
LITERAL_KEYWORDS = frozenset(
    {
        "return", "go", "defer", "case", "if", "for", "switch", "select",
        "else", "range",
    }
)
LITERAL_OPERATOR_SUFFIXES = frozenset(
    ("&&", "||", "==", "!=", "<=", ">=", "!", "<", ">", "+", "-", "/", "%", "*", "&", "^")
)


def _expression_func_prefix(text: _TextView, index: int, before: str) -> bool:
    """True when ``before`` places a ``func`` in expression position."""
    if before[-1] in LITERAL_PREFIXES:
        return True
    if before.endswith("*") and _pointer_type_declaration(
        text.masked, index, before, text.pointer_context()
    ):
        return False
    if any(before.endswith(suffix) for suffix in LITERAL_OPERATOR_SUFFIXES):
        return True
    word = re.search(r"([^\W\d]\w*)$", before)
    if word is None:
        return False
    return word.group(1) in LITERAL_KEYWORDS


def _is_literal_context(text: _TextView, index: int) -> bool:
    """True when the ``func`` at ``index`` is a literal, not a function type."""
    before = text.masked[:index].rstrip()
    if not before:
        return True
    if before.endswith("<-"):
        prefix = before[:-2].rstrip()
        word = re.search(r"([^\W\d]\w*)$", prefix)
        return not (word is not None and word.group(1) == "chan")
    return _expression_func_prefix(text, index, before)


def _package_literals(
    text: _TextView, declarations: list[Unit]
) -> list[Unit]:
    """Package-level func literals, including nested composite-literal ones."""
    chars = list(text.masked)
    context = list(text.nocomment or text.masked)
    for declaration in declarations:
        start, end = declaration.body[0], declaration.body[1] + 1
        _blank(chars, start, end)
        _blank(context, start, end)
    masked = "".join(chars)
    view = _TextView(masked, "".join(context), text.raw_newlines)
    units: list[Unit] = []
    skip_until = 0
    for match in re.finditer(r"(?<!\w)func(?!\w)", masked):
        index = match.start()
        unit = _next_literal(view, index, len(masked)) if index >= skip_until else None
        if unit is not None:
            units.append(unit)
            skip_until = unit.body[1] + 1
    return units


def _attach_children(unit: Unit, text: _TextView) -> None:
    unit.children = _find_literals(text, unit.body)
    for child in unit.children:
        child.enclosing_bodies = (*unit.enclosing_bodies, unit.body)
        child.enclosing_params = (*unit.enclosing_params, unit.params)
        child.enclosing_result_names = (
            unit.enclosing_result_names | unit.result_names
        )
        _attach_children(child, text)


def _declarations(masked: str) -> list[Unit]:
    """Top-level ``func`` declarations; bodies are skipped as they are parsed."""
    units: list[Unit] = []
    depth = 0
    index = 0
    length = len(masked)
    while index < length:
        char = masked[index]
        if char == "{":
            depth += 1
        elif char == "}":
            depth -= 1
        elif _starts_decl(masked, index, depth):
            index = _collect_decl(masked, index, units)
            continue
        index += 1
    return units


def _starts_decl(masked: str, index: int, depth: int) -> bool:
    """True when a top-level ``func`` keyword starts at ``index``."""
    if depth != 0:
        return False
    return _is_keyword(masked, index, "func")


def _collect_decl(masked: str, index: int, units: list[Unit]) -> int:
    """Append the declaration at ``index``; return the offset just past it."""
    unit = _parse_decl(masked, index)
    if unit is None:
        return index + 1
    units.append(unit)
    return unit.body[1] + 1


@dataclass
class _Scan:
    """One file's text and units, plus the facts an exemption decision needs."""

    path: str
    source: str
    masked: str
    nocomment: str
    raw_newlines: frozenset[int]
    consts: dict[str, str]
    tx_wrappers: dict[str, set[str]]
    roots: list[Unit]
    allowed: set[str]
    pinned: dict[int, bool]
    callers: dict[str, list[Unit]]
    trusted: dict[int, bool] = field(default_factory=dict)
    visiting: set[int] = field(default_factory=set)
    package_scope: str | None = None
    package_nocomment: str | None = None

    @classmethod
    def load(cls, path: str, allow: set[str]) -> "_Scan":
        """Read one Go file and collect the facts a scan of it needs.

        ``allow`` is the set of function names the allowlist exempts in this
        file. The caller resolves it from ``ALLOWED``, so the allowlist is read
        at call time and the policy stays in one place.
        """
        with open(path, encoding="utf-8") as handle:
            source = handle.read()
        masked, nocomment, raw_newlines = lex_with_raw_newlines(source)
        consts = _package_consts(masked, nocomment, raw_newlines)
        declarations = _declarations(masked)
        view = _TextView(masked, nocomment, raw_newlines)
        roots = declarations + _package_literals(view, declarations)
        for root in roots:
            _attach_children(root, view)
        scope_source = _UnitScopeSource(
            masked, nocomment, raw_newlines, _own_masked, _own_text
        )
        _initialize_unit_scopes(roots, scope_source)
        units = _flatten(roots)
        return cls(
            path=path,
            source=source,
            masked=masked,
            nocomment=nocomment,
            raw_newlines=raw_newlines,
            consts=consts,
            tx_wrappers=_tx_wrapper_types(masked),
            roots=roots,
            allowed=set(allow),
            pinned=_pinned_units(nocomment, masked, units, consts),
            callers=_caller_graph(masked, units, _decl_names(units)),
        )

    def violations(self) -> list[str]:
        """Every violation in the file, in the order the guard reports them."""
        messages: list[str] = []
        for unit in _scan_order(self.roots):
            if _is_allowlisted(unit, self.allowed):
                continue
            messages.extend(self._describe(unit))
        return messages

    def _describe(self, unit: Unit) -> list[str]:
        """The violation messages for one unit, in the guard's report format."""
        pin_text = _unit_pin_text(self.nocomment, self.masked, unit, self.consts)
        const_guc = _guc_const_literals(
            self.nocomment, self.masked, unit, self.consts
        )
        guc_text = _unit_guc_text(pin_text, self.nocomment, unit, const_guc)
        read_text = _unit_read_text(self.nocomment, self.masked, unit, self.consts)
        prefix = f"{self.path}:{_line_of(self.source, unit.body[0])}: {_label(unit)}"
        problems = _unit_problems(
            _UnitTexts(pin_text, guc_text, read_text),
            self.exempt(unit),
            _unit_scope(unit),
        )
        return [f"{prefix} {problem}" for problem in problems]

    def exempt(self, unit: Unit) -> bool:
        """True when the unit needs no pin of its own (an assumed caller pins)."""
        if _is_allowlisted(unit, self.allowed):
            return True
        body = _own_masked(self.masked, unit)
        scope = self._helper_scope(unit)
        raw_newlines = helper_scope_raw_newlines(
            unit, len(self.masked), self.raw_newlines
        )
        scope_nocomment = helper_scope_nocomment(
            unit, self._package_nocomment(), self.nocomment
        )
        helper_scope = HelperScope(scope, raw_newlines, scope_nocomment)
        if not _shape_exempt(unit, self.tx_wrappers, body, helper_scope):
            return False
        if unit.kind == "literal":
            if unit.callee_selector and not self._callee_pinned(unit.callee):
                return False
            return True
        return self._trusted_by_callers(unit)

    def _helper_scope(self, unit: Unit) -> str:
        """Text whose bindings can shadow a helper name at this call site."""
        return helper_scope_text(unit, self._package_scope(), self.masked)

    def _package_scope(self) -> str:
        """The masked file with every function declaration body blanked."""
        if self.package_scope is None:
            self.package_scope = package_text(self.masked, self.roots)
        return self.package_scope

    def _package_nocomment(self) -> str:
        """The nocomment file with every function declaration body blanked."""
        if self.package_nocomment is None:
            self.package_nocomment = package_text(self.nocomment, self.roots)
        return self.package_nocomment

    def _declarations_named(self, name: str) -> list[Unit]:
        return [
            entry
            for entry in _flatten(self.roots)
            if entry.kind == "decl" and entry.name == name
        ]

    def _pinned_declarations(self) -> list[Unit]:
        return [
            entry
            for entry in _flatten(self.roots)
            if entry.kind == "decl" and self.pinned.get(id(entry), False)
        ]

    def _callee_pinned(self, name: str | None) -> bool:
        if name is None:
            return False
        declarations = self._declarations_named(name)
        if any(self.pinned.get(id(entry), False) for entry in declarations):
            return True
        pinned = self._pinned_declarations()
        return any(
            _calls_pinned(_own_masked(self.masked, entry), pinned)
            for entry in declarations
        )

    def _trusted_by_callers(self, unit: Unit) -> bool:
        """Memoized caller-graph check; a cycle in that graph is not trusted."""
        key = id(unit)
        if key in self.trusted:
            return self.trusted[key]
        if key in self.visiting:
            return False
        self.visiting.add(key)
        trusted = self._all_callers_trusted(unit)
        self.visiting.discard(key)
        self.trusted[key] = trusted
        return trusted

    def _all_callers_trusted(self, unit: Unit) -> bool:
        """True when every in-file caller is itself pinned or exempt."""
        callers = self.callers.get(unit.name or "", [])
        return all(self._caller_trusted(caller, unit) for caller in callers)

    def _caller_trusted(self, caller: Unit, unit: Unit) -> bool:
        """True when ``caller`` already pins the transaction it passes on.

        A transaction conduit launders trust only when its own callers are
        trusted: a conduit reached from an unpinned exported function was
        rejected, and that rejection must reach the callee. A conduit is not
        itself exempt from scanning, so a direct read in its own body is still
        reported.
        """
        if caller is unit:
            return True
        if self.pinned[id(caller)] or self.exempt(caller):
            return True
        return _tx_conduit(caller, self.tx_wrappers) and self._trusted_by_callers(
            caller
        )


def _scan_order(roots: list[Unit]) -> list[Unit]:
    """Units in report order: a depth-first walk that includes every child.

    An allowlisted root stays in the walk so its nested func literals are
    reached; the caller skips only the root's own violations.
    """
    stack = list(roots)
    order: list[Unit] = []
    while stack:
        unit = stack.pop()
        order.append(unit)
        stack.extend(unit.children)
    return order


def _label(unit: Unit) -> str:
    """The function name, or the placeholder a func literal is reported under."""
    return unit.name if unit.name is not None else "<func literal>"


def _allowed_functions(path: str) -> set[str]:
    """Function names the allowlist exempts in ``path``."""
    return {entry.function for entry in ALLOWED if entry.file == path}


def tenant_pin_violations(path: str) -> list[str]:
    """Human-readable violations for one Go file, empty when it is clean.

    The scan lives in ``tenant_pin_rules.py`` (with literal and SQL helpers in
    ``tenant_pin_literals.py`` and ``tenant_pin_sql.py``) and the parser here;
    this wrapper supplies the allowlist, which is authored in this file. An
    allowlisted function is skipped by name; every other function in the same
    file is still scanned. An unexported ``*sql.Tx`` helper is exempt only when
    every caller visible in this file is pinned or exempt.
    """
    return _Scan.load(path, _allowed_functions(path)).violations()


def tracked_go_files() -> list[str]:
    """Every tracked Go file; the rule is per function, not per GUC literal."""
    git = shutil.which("git")
    if git is None:
        sys.exit("check-tenant-pin: git is required to enumerate tracked files")
    # nosemgrep: python.lang.security.audit.dangerous-subprocess-use-audit.dangerous-subprocess-use-audit
    out = subprocess.run(  # nosec B603 B607
        [git, "ls-files", "-z", "--", "*.go"],
        capture_output=True,
        text=True,
        check=False,
    )
    if out.returncode != 0:
        sys.exit(f"check-tenant-pin: git ls-files failed: {out.stderr.strip()}")
    return [path for path in out.stdout.split("\0") if path]


def tracked_guc_python_files() -> list[str]:
    """Python files that write the GUC; Python keeps the legacy file-scope rule."""
    git = shutil.which("git")
    if git is None:
        sys.exit("check-tenant-pin: git is required to enumerate tracked files")
    # nosemgrep: python.lang.security.audit.dangerous-subprocess-use-audit.dangerous-subprocess-use-audit
    out = subprocess.run(  # nosec B603 B607
        [git, "grep", "-l", "-e", "app.current_org_id", "--", "*.py"],
        capture_output=True,
        text=True,
        check=False,
    )
    if out.returncode not in (0, 1):
        sys.exit(f"check-tenant-pin: git grep failed: {out.stderr.strip()}")
    return [line for line in out.stdout.splitlines() if line]


def is_skipped(path: str) -> bool:
    """True when the file is test code, build output, or an owner-DSN harness.

    The allowlist is intentionally not consulted here: an allowlisted file is
    still scanned, and ``tenant_pin_violations`` exempts only the named
    function.
    """
    if path.endswith(SKIP_SUFFIXES):
        return True
    if path.startswith(SKIP_PREFIXES):
        return True
    return any(segment in path for segment in SKIP_SEGMENTS)


def sets_org_guc_without_pin(path: str) -> bool:
    """Legacy file-scope rule for Python: GUC writer with no role pin at all."""
    with open(path, encoding="utf-8") as handle:
        body = handle.read()
    return bool(GUC_WRITE.search(body)) and not ROLE_PIN.search(body)


def _go_violations() -> tuple[list[str], list[str]]:
    """Violations from tracked Go files, and tracked paths with no file.

    ``git ls-files`` still names a file after it is deleted from the working
    tree. A missing path is not skipped: a sparse or broken checkout would then
    hide an unpinned read, so it is returned as a hard failure instead.
    """
    violations: list[str] = []
    missing: list[str] = []
    for path in tracked_go_files():
        if is_skipped(path):
            continue
        if not Path(path).is_file():
            missing.append(path)
            continue
        violations.extend(tenant_pin_violations(path))
    return violations, missing


def _python_violations() -> list[str]:
    """Violations from the legacy file-scope rule that Python files still use."""
    violations: list[str] = []
    for path in tracked_guc_python_files():
        if is_skipped(path):
            continue
        if sets_org_guc_without_pin(path):
            violations.append(
                f"{path}: writes app.current_org_id without pinning a tenant role"
            )
    return violations


def main() -> int:
    go_violations, missing = _go_violations()
    violations = go_violations + _python_violations()
    if missing:
        _report_missing(missing)
    if violations:
        _report_violations(violations)
    if violations or missing:
        return 1
    _report_clean()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
