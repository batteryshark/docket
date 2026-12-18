# Replaying the demos

Run from the repository root with Docker on Linux:

```sh
docker build -t docket-demo:2.6.3 - < trial/Dockerfile
./demo
./demo --busy
./demo --recovery
./demo --schedules
./demo --storage
./demo --permissions
./demo --receivers
./demo --contract
```

The image build obtains stock OpenCode and Python. The launcher runs each
case in a fresh container, with a read-only checkout, temporary home and
loopback only. A scripted provider requests real shell tools. It doesn't
use a provider account or measure model judgment.

- **Handoff:** compare the second session's `sha256sum` with an independent
  digest after both processes restart. Count provider requests while waiting.
- **Busy:** hold an unrelated turn open and verify the inbox item appears
  after its answer in the transcript.
- **Recovery:** lose a successful reply and count POSTs. Then drop a request
  before forwarding and compare the result with an explicit rejection.
- **Schedules:** exercise final-check success, silent expiry and cancellation,
  review closure, an alarm, a timer and bounded recurrence.
- **Storage:** stop reading CLI output while a check is due. Inject an
  unfamiliar condition and verify it can't trigger a reminder.
- **Permissions:** use a permissive umask, unsafe paths and old SQLite files.
  Check that an unread CLI pipe doesn't prevent restart.
- **Receivers:** run two separate OpenCode homes behind different endpoints,
  one with a temporary HTTPS certificate. Change the default, repoint a
  receiver and verify the notices in both transcripts.
- **Contract:** upgrade a 0.4 job, tag two runs sharing a recipient, then
  use JSON v1 to retire only one run with the service stopped.

## Pi

```sh
docker build -t docket-pi-demo:1.10.0 - < trial/Pi.Dockerfile
./demo --pi
```

This separate image pins Pi and the pi-a2a companion. A real Pi RPC process
uses its shell to register a reminder. Hold the turn open, kill Docket after
admission but before it reads the reply, restart it and compare the receipt
to the saved Pi transcript. Check that the companion saw only one send and
that a later reminder to the stopped process fails.
