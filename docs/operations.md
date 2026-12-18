# Running Docket

## Switching versions

**From 0.4:** stop the service and update the service and CLI together.
Start `docket serve` with the same home and routes. It adds a nullable owner
to existing jobs; their schedules and destinations stay in place.

**From the earlier HTTP/MCP release:** this edition replaces the HTTP service, MCP server and panel with
a CLI and a foreground process sharing a local database. It doesn't install
a system service. The supported target is Linux.

Use the earlier release to inspect outstanding work before switching. Resolve
any ambiguous deliveries there. Use a new `DOCKET_HOME` and recreate only
work that still needs attention, without leaving the same job active in both
services. Docket doesn't import the earlier `items` database. Keep the old
database and any SQLite sidecars together.

## Multiple servers

For a single trusted local OpenCode server, use `docket serve --port PORT`
with `OPENCODE_PASSWORD` in the service environment. For named receivers,
start from [config.example.toml](../config.example.toml). For a new setup:

```sh
export DOCKET_HOME="$HOME/.local/state/docket"
mkdir -m 700 -p "$DOCKET_HOME"
install -m 600 config.example.toml "$DOCKET_HOME/config.toml"
```

Edit the copy before starting Docket. For example:

```toml
default = "local"

[receivers.local]
handler = "opencode"
url = "http://127.0.0.1:63905"

[receivers.lab]
handler = "opencode"
url = "https://code.example.org"
password_env = "LAB_OPENCODE_PASSWORD"
```

Set the named password variables for the service. `password_env` defaults
to `OPENCODE_PASSWORD`. Use server origins without paths, query parameters
or embedded credentials. See [network trust](../SECURITY.md#network-boundary).
Run `docket serve` without `--port`. Restart it to reload changes.
`docket receivers` shows the last loaded names and addresses.

```sh
docket watch release.zip --every 5m --checks 12 --via lab --to ses_example \
  --then 'Verify the checksum using the shared release directory.'
```

`--via` selects a server. Without it, the CLI uses `DOCKET_RECEIVER`, then
the configured default or sole receiver. With several and no default, choose
one explicitly. `--to` selects an existing session on that server. The
current session ID normally belongs to the requesting server. Supply the
destination ID when crossing servers.

The CLI and service still run on the Docket host. Docket sends observations,
not files. The lab session needs its own way to reach `release.zip`.

## Pi

Use a persistent local Pi session running the
[pi-a2a extension](https://github.com/batteryshark/pi-a2a/tree/166ccec5b75a7da9ac72d39c3614ab2dd819c5df).
The [offline demo](../trial/README.md#pi) uses Pi 1.10.0, Node.js 24 and
pi-a2a 0.2.0 at that revision. Only this receiver needs Node on the service
`PATH`. The service and Pi must share a Linux account, PID namespace and
private mailbox. Set `PI_A2A_STATE` for Pi to the same absolute directory
as `mailbox`. For example, with the companion checked out at `/opt/pi-a2a`:

```sh
export PI_A2A_STATE="$HOME/.local/state/pi-a2a"
pi -e /opt/pi-a2a
```

In `DOCKET_HOME/config.toml`, substitute your actual paths:

```toml
[receivers.gym]
handler = "pi"
companion = "/opt/pi-a2a/cli.mjs"
mailbox = "/home/example/.local/state/pi-a2a"
```

Start `docket serve` without `--port`. In Pi's shell, run
`docket after 5m --via gym --then 'Check the score.'` The CLI uses
`PI_SESSION_ID`. From another session, add `--to pi/SESSION_ID`. Registration
pins the mailbox and target; it doesn't reserve the process or start Pi.
Use a live persistent recipient when the notice comes due. A stopped or
nonpersistent target can reject the notice, ending the schedule.

Docket sends one queued, no-reply notice via the companion's machine v1
protocol (`caller=docket`, `id` from `show`). The complete notice, including
the header and observation, must fit 32,768 UTF-8 bytes. Admission alone
doesn't count. While Pi is busy, Docket checks status about every ten seconds
for up to five minutes from notice creation. Only `consumed` with
`saved_exact` proves intake. Missing proof can leave `uncertain` even if
Pi later saves the message. Use `docket recheck ID` to look again by the
original key. Keep the mailbox and transcript available for recovery.

For short-lived workers, follow the companion's registry limits (128 sessions
including offline entries at the tested revision). Prefer a persistent recipient
for a long series of campaigns. Cancelling Docket jobs doesn't prune Pi's registry.

## Choosing a schedule

```sh
docket after 15m --then 'Check whether the retry finished.'
docket at 2030-01-02T15:00Z --then 'Prepare the deployment summary.'
docket every 20m --times 3 --group upkeep --then 'Review the build queue.'
docket watch release.zip --every 20m --checks 5 --notify-expiry \
  --then 'Compare the release checksum with SHA256SUMS.'
docket notes review --every 1m --checks 120 --then 'Route new review questions.'
```

Durations use `s`, `m`, `h` or `d`. `at` requires a future ISO 8601
timestamp with `Z` or an explicit UTC offset. Include the purpose and next
step in `--then`. They may be all the recipient remembers.

**Watch.** The first check runs after one interval. A nonempty regular
file matches, including one that was already there. Have the producer rename
a completed download into a fresh final path. File size doesn't prove
integrity. A match on the fifth check wins. On a final miss, `--notify-expiry`
sends one summary including errors. Otherwise the watch expires silently.
Downtime doesn't consume checks, so five checks 20 minutes apart can take
longer than 100 minutes.

**Recurring reminder.** `every` sends a notice each interval even when
nothing changed. The next interval starts at acceptance. A busy recipient
can accumulate queued messages. An overdue schedule resumes with one
occurrence instead of replaying every missed interval.

**Review notes.** Use a new directory per review. Publish each note atomically
under a distinct, immutable `*.md` name. Each check batches previously unseen
names into one notice, including pre-existing notes on the first check.
Reusing a name won't signal an edit. A `CLOSED` entry ends the review
silently and takes precedence over unseen names. The check limit bounds an
abandoned review. A new subscription starts with no remembered names.

## Inspect and cancel

```sh
docket list                   # current working directory
docket list --group upkeep    # a named group instead
docket list --owner run-42    # all groups tagged at creation with DOCKET_OWNER=run-42
docket list --all             # all groups, including delivery problems
docket list --all --history   # also accepted, expired, closed and cancelled
docket show ID                # observations, recipient, notices and receipts
docket cancel ID              # stop future checks or a still-unsent notice
docket recheck ID             # look for an uncertain receipt without resending
```

Use the full registration ID. Client commands support [JSON v1](json.md). If you lose
the registration output, check history first. Repeating a registration
creates another job.

## Recovery

One service holds a directory lock. You can inspect or cancel jobs with the
service stopped. Restart it against the same current database and receivers.
The service handles due work serially. Slow filesystems or a stalled receiver
can delay unrelated jobs.

- `waiting` means a check or reminder is scheduled. `ready` means the exact
  notice is saved. A successful cancellation prevents future sends.
- `sending` is committed before contacting the receiver. Cancellation is refused from
  this point because the message may have arrived. A connection failure
  before sending permits a retry.
- `checking` means looking for a receipt. After an interrupted send, Docket
  checks the OpenCode inbox and transcript for the saved ID and text, or
  asks the Pi companion for status by the original notice key.
  If a receiver is missing or its address changed, restore its original
  configuration and restart Docket.
- `accepted` means OpenCode took the message or Pi saved it. A queued item may still need
  a later turn after a receiver restart. Check the session and actual work.
- `failed` means explicit rejection. Check the session ID and credentials.
  `uncertain` means Docket couldn't verify the outcome. Inspect the original
  session and effects before making another request. `recheck` only looks
  up the existing notice. A matching receipt allows a recurring schedule
  to continue.
- `expired` is a silent final miss; `closed` ends a notes subscription;
  `cancelled` stops future work. `unsupported` parks an unfamiliar schedule
  without sending. Cancel it before recreating it with compatible software.

An old backup may list jobs that have since fired or been cancelled.
Use SQLite's backup facility for a consistent copy. Inspect it separately
with `DOCKET_HOME=/absolute/copy docket list --all --history` and `show`.
Reconcile with the recipient and current results before recreating any work.
Never start a second scheduler on the snapshot.
