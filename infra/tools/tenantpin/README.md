# tenantpin — Go AST fact emitter

`tenantpin` reads Go source files and writes one JSON document of per-function
facts. It is the `go/parser` + `go/ast` front-end for the tenant-pin guard: the
Python rules keep deciding policy, and this command only reports what the
syntax says.

It is stdlib-only, lives in the root module, adds no dependency, and is **not
wired into `dev-tool.sh`, CI, or the Python guard**. Nothing consumes its output
yet.

A static guard, including this one, does not prove tenant isolation; it only
reports the shapes someone thought to look for.

## Usage

```bash
go run ./infra/tools/tenantpin packages/directive/store.go
go run ./infra/tools/tenantpin a.go b.go
cat a.go | go run ./infra/tools/tenantpin -
go run ./infra/tools/tenantpin -version   # prints the factsVersion integer
```

`-` reads from stdin. Output is indented JSON written only after every input
has parsed. Exit codes: `0` success, `1` read or parse failure, `2` usage or
flag error.

Argument positions follow `database/sql`: `Exec`, `Query`, and `QueryRow` take
SQL as the first argument; the `*Context` forms take it as the second.

## Document

```json
{
  "version": 1,
  "facts": [
    {
      "file": "packages/directive/store.go",
      "line": 41,
      "name": "Load",
      "receiver": "*PostgresStore",
      "exported": true,
      "params": [
        "context.Context",
        "uuid.UUID",
        "uuid.UUID"
      ],
      "takesSqlTx": false,
      "span": {
        "startLine": 41,
        "endLine": 71
      },
      "stringLiterals": [
        {
          "text": "PostgresStore.Load",
          "line": 42,
          "argTo": ""
        },
        {
          "text": "postgresql",
          "line": 44,
          "argTo": ""
        },
        {
          "text": "db.table",
          "line": 45,
          "argTo": ""
        },
        {
          "text": "ibex_core.directives",
          "line": 45,
          "argTo": ""
        },
        {
          "text": "SELECT",
          "line": 46,
          "argTo": ""
        },
        {
          "text": "directive: begin org=%s agent=%s: %w",
          "line": 54,
          "argTo": ""
        },
        {
          "text": "directive: set rls org=%s agent=%s: %w",
          "line": 60,
          "argTo": ""
        },
        {
          "text": "directive: commit org=%s agent=%s: %w",
          "line": 68,
          "argTo": ""
        }
      ],
      "calls": [
        {
          "name": "Start",
          "selector": true
        },
        {
          "name": "WithAttributes",
          "selector": true
        },
        {
          "name": "String",
          "selector": true
        },
        {
          "name": "String",
          "selector": true
        },
        {
          "name": "String",
          "selector": true
        },
        {
          "name": "End",
          "selector": true
        },
        {
          "name": "BeginTx",
          "selector": true
        },
        {
          "name": "recordStoreErr",
          "selector": false
        },
        {
          "name": "Errorf",
          "selector": true
        },
        {
          "name": "setOrgRLS",
          "selector": false
        },
        {
          "name": "recordStoreErr",
          "selector": false
        },
        {
          "name": "Errorf",
          "selector": true
        },
        {
          "name": "queryResolved",
          "selector": false
        },
        {
          "name": "recordStoreErr",
          "selector": false
        },
        {
          "name": "Commit",
          "selector": true
        },
        {
          "name": "recordStoreErr",
          "selector": false
        },
        {
          "name": "Errorf",
          "selector": true
        }
      ],
      "hasRolePin": true,
      "hasGucWrite": false,
      "dynamicSql": false
    }
  ]
}
```

## Facts

| Field | Meaning |
|---|---|
| `file` | Input path exactly as given; `-` for stdin. |
| `line` | Line of the `func` keyword. |
| `name` | Declaration name; methods keep their bare name. Every function literal uses `<func literal>`. |
| `receiver` | Receiver type as printed by `go/printer`, e.g. `*Store`; `""` for plain functions and literals. |
| `exported` | `ast.IsExported(name)`; always `false` for literals. |
| `params` | One entry per parameter, as printed types; grouped names repeat the type (`a, b int` → `["int","int"]`). |
| `takesSqlTx` | A parameter type ends in `Tx` after stripping pointer, slice, package qualifier, and type arguments (`*sql.Tx`, `pgx.Tx`, `[]*sql.Tx`). |
| `span.startLine`, `span.endLine` | Lines of the declaration start and closing brace. |
| `stringLiterals` | Interpreted and raw strings in the unit's own body, unquoted. |
| `stringLiterals[].argTo` | `""` unless the literal is the SQL argument of an `Exec*`/`Query*` call. |
| `calls` | Every call in the unit's own body: `name` is the function or method name, `selector` is true for `x.y(...)`. |
| `hasRolePin` | A literal passed as the SQL argument of an `Exec*`/`Query*` call matches the exact `SET LOCAL ROLE ibex_app` statement as its first statement (case-insensitive, leading SQL comments stripped, a `;`-separated suffix is ignored), or the unit calls `PinOrg`, `setOrgRLS`, or `setOrgScope`. A message, log line, or comment that merely names the pin does not match. |
| `hasGucWrite` | A literal passed as the SQL argument of an `Exec*`/`Query*` call matches, case-insensitively and after leading whitespace, SQL comments, and leading empty-statement semicolons: an unqualified `set_config` or schema-qualified `pg_catalog.set_config` call whose first argument is `'app.current_org_id'` or `$$app.current_org_id$$`; a `SET` statement with optional `LOCAL`/`SESSION` assigning `app.current_org_id` or `"app.current_org_id"` a quoted or `$N` bind value; or a bounded statement containing one of those writes. Allowed statement starters are `SELECT`, `WITH ... AS (`, `VALUES (`, `INSERT` (with `INTO` and a target before `VALUES`/`SELECT`/`WITH`/`TABLE`), `UPDATE` (with a target, `SET`, and an assignment `=`), `DELETE` (with `FROM`, a target, and a clause), and `EXPLAIN` (with optional `ANALYZE`/`ANALYSE`/`VERBOSE` followed by a nested starter). Leading grouping `(` is allowed only before an allowed query starter, not before a bare call or a statement separator; matching closing parentheses are not required. Write calls that appear only inside SQL comments, single-quoted strings, E-strings, dollar-quoted strings, or double-quoted identifiers are ignored; literals carrying Go format verbs or `{}`, and prose that merely mentions a write, do not match. |
| `dynamicSql` | An `Exec*`/`Query*` call whose SQL argument is neither a string literal nor a bare identifier (concatenation, a call such as `fmt.Sprintf`, a selector, a missing argument). |

A function literal nested inside another function is its own fact. The outer
fact excludes the nested body, so no literal or call is counted twice.

## Fail-closed rules

- A parse error exits non-zero and prints `<file>:<line>:<col>: <reason>` to
  stderr. No JSON is written at all, not even for inputs that parsed before the
  failure.
- An unreadable path exits non-zero with the path on stderr; it is never
  skipped and never treated as success.
- Unknown flags and a missing path list exit `2`.
- `-version` prints only `factsVersion`, so a consumer can detect a schema
  change.

There is no `|| true` anywhere in the tool. If the guard later runs this
command, a non-zero exit must be treated as a guard failure, not as "no facts".

## Relationship to the Python guard

This emitter is a syntax front-end, not a full mirror of the Python guard's
policy. It intentionally keeps a narrower GUC-write starter list and does not
implement the Python guard's tail validation or semicolon-separated
later-statement grammars. In particular, the Python guard also recognizes
`CREATE ... AS SELECT`, `COPY (SELECT ...)`, `PREPARE ... AS SELECT`, and
`DECLARE ... CURSOR FOR SELECT` starters, requires balanced leading grouping
parentheses, treats simple Go format markers inside SQL-quoted values as SQL
text, and validates later forms such as scoped `RESET LOCAL`/`RESET SESSION`,
`SET TIME ZONE INTERVAL`, unqualified `SET ... TO`, parenthesized `EXPLAIN`
options, multi-target `ANALYZE`, and `INSERT ... ON CONFLICT DO UPDATE ... WHERE`.
Those rules are documented in `infra/scripts/check-tenant-pin.py`; update this
tool only if a consumer needs those facts.
