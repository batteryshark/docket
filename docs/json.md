# CLI JSON contract, v1

Use the same `DOCKET_HOME` and OS account as the service. Every client command
accepts `--json`. On success, read **one JSON object** from stdout (UTF-8,
newline terminated). Check exit status first. Warnings, including a stopped
service, go to stderr. Exit 2 means argument parsing failed; 1 means the
operation failed or was refused. Treat any nonzero exit or incomplete output
as an error. Diagnostic prose isn't an API. A writer can commit before a
client loses its output: check history before repeating a registration.

`schema_version` is the integer `1` on the **top-level object**. A missing
version denotes older, unversioned output. Reject unsupported versions.
Within v1, fields keep their names, types and meanings. Ignore additional
fields and object key order. New kinds, states, handlers, observation keys
and receipt labels may appear. Preserve unknown values for display; don't
infer success or retry from them. Incompatible changes require a new version.

## Results

- `list --json` → `{"schema_version":1,"running":true,"jobs":[]}`. Jobs
  are ordered by `created`, then `id`. No matches is a successful empty list.
  Default scope is the current directory. Choose one of `--group NAME`,
  `--owner ID` (all groups) or `--all`. `--history` adds `accepted`,
  `closed`, `expired` and `cancelled`. Delivery problems are visible by default.
- `receivers --json` → `{"schema_version":1,"running":true,"receivers":[]}`.
  The last loaded routes, sorted by `name`. Each has string `name`, `handler`
  and `address`, and integer `is_default` (0 or 1). `running` is a boolean
  snapshot of the service lock, not a receiver health check.
- `show`, `watch`, `notes`, `after`, `at`, `every`, `cancel` and `recheck`
  return **one job at the top level** with `schema_version` and `notices`.
  A mutation returns a fresh snapshot; delivery may already have advanced.
  `list` entries omit `notices` and the version.

## Job

Times are Unix seconds (JSON numbers, possibly fractional). IDs are opaque
strings; use the whole ID within the same Docket home. All fields are present.

| Field | Type | Meaning |
| --- | --- | --- |
| `id`, `created` | string, number | Registration ID and creation time |
| `owner` | string or null | Exact `DOCKET_OWNER` at registration, null if unset or predating v1 |
| `group_name` | string | Explicit group or registering working directory |
| `receiver`, `destination` | strings or null | Pinned name and `handler:address`; null only for unbound legacy records |
| `session` | string | Recipient on that route, not necessarily the creator |
| `purpose` | string | Instruction supplied with `--then` |
| `kind` | string | `watch`, `notes`, `after`, `at` or `every` |
| `subject` | string or null | Absolute path for `watch` and `notes`; otherwise null |
| `interval` | integer or null | Delay or check interval in seconds; null for `at` |
| `budget`, `checks` | integers | Maximum steps and steps taken, including misses; not delivery attempts |
| `notify_expiry` | integer | 1 for a final-miss notice, otherwise 0 |
| `observations` | object | Outcome text to integer count; includes filesystem errors |
| `seen` | array of strings | Sorted filenames observed by `notes`; otherwise empty |
| `state` | string | Current [scheduling or delivery state](operations.md#recovery) |
| `due` | number or null | Next service action, including retries or receipt checks; null if none scheduled |
| `problem` | string or null | Current diagnostic for people, including pending receipt information |
| `can_cancel` | boolean | Whether cancellation is allowed at snapshot time |

`notices` is an array ordered by `step`, empty before the first notice.
Each entry has string `id` (stable delivery key), string `job` (registration
ID), integer `step` (one-based), number `created`, string `text` (the exact
outgoing notice), and nullable number `accepted` and nullable string `receipt`.
Both are null until Docket records acceptance. OpenCode evidence is `queue`
or `transcript`; Pi evidence is `saved_exact`. A recurring job can have
accepted notices and still be `waiting`. No receipt proves execution.

## Cleaning up a run

Give every run a unique ID. Export `DOCKET_OWNER` in the environment of the
**registering CLI processes**, including children that can create jobs. A
handoff changes the recipient, not the stored owner. The variable doesn't
filter reads. It is a label, not an authenticated identity.

```sh
export DOCKET_OWNER=campaign-42
docket list --owner "$DOCKET_OWNER" --json
docket show ID --json
docket cancel ID --json
docket list --owner "$DOCKET_OWNER" --history --json
```

Stop new registrations first. Cancel by ID where `can_cancel` is true
(`waiting`, `ready`, `unsupported`). Re-list after any refusal or concurrent
delivery. A recurring job can return to `waiting` when its current notice
is accepted. `sending` and `checking` can still resolve; `failed` and
`uncertain` need inspection. `recheck` on an uncertain recurring job can
restart future occurrences. Cancellation never retracts a notice already
sent. Keep the run's records until the harness has reconciled them.
