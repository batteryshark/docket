# Docket

<img src="assets/docket-mark.png" alt="Docket alarm-clock mascot" width="180">

Your agent is waiting for a download. It has the URL, the expected checksum
and a perfectly good reason to come back when the file is ready. Why keep
asking a model if the file exists?

```sh
docket watch release.zip --every 5m --checks 12 --notify-expiry \
  --then 'Compare the SHA-256 with SHA256SUMS before unpacking the release.'
```

Docket checks the file locally. The agent can keep working, go idle or hand
the next step to another session. When the file appears, Docket queues the
instruction and what it observed. A busy session finishes its current turn first.

That example allows twelve filesystem checks and one wake. If the file is
still missing on the last check, `--notify-expiry` tells the session what
Docket saw and that it stopped looking. Leave the flag off for silent expiry.

## Try it without an account

With Docker, from this checkout:

```sh
docker build -t docket-demo:2.6.3 - < trial/Dockerfile
./demo
```

The demo starts two stock OpenCode sessions. One registers a watch and
finishes. The demo kills Docket, stops OpenCode, restarts both and renames
the completed download into place. The other session runs `sha256sum`. The
demo checks the answer against the original bytes.

The provider is scripted. The shell commands, database and inbox are real.
After the image build, the [demos](trial/README.md) run with networking disabled.

Using Pi? The optional [Pi receiver](docs/operations.md#pi) queues notices
for a running, persistent session through `pi-a2a`.

## Run it with OpenCode

You'll need Linux, Python 3.11 or newer, and an existing OpenCode server
and session. The receiver was tested with stock OpenCode 2.6.3. Docket uses
the Python standard library at runtime.

**Upgrading from the earlier HTTP/MCP release?** This is a rewrite with a
different CLI and database. Start with a fresh state directory. See
[switching versions](docs/operations.md#switching-versions) before replacing a running installation.

```sh
git clone https://github.com/batteryshark/docket.git
cd docket
export PATH="$PWD/bin:$PATH"
```

Make `docket` available on the agent's `PATH` too. Alternatively, install
the CLI in a virtual environment with `python -m pip install .`.

1. Give Docket's service process the same `OPENCODE_PASSWORD` as your local
   OpenCode server. Start the foreground service with the server's actual port:

   ```sh
   docket serve --port 63905
   ```

2. In an OpenCode session, ask the agent to run:

   ```sh
   docket after 2m --then 'Check the build log and summarize any errors.'
   ```

   Docket uses the shell's `OPENCODE_SESSION_ID`. To hand off to another
   existing session, add `--to ses_…`. For a second server, configure a
   [named receiver](docs/operations.md#multiple-servers) and add `--via NAME`.

3. From the same directory and OS account, run `docket list`. Use the
   returned ID with `docket show ID` or `docket cancel ID`. To see completed
   work across directories, run `docket list --all --history`.

The CLI writes to a private SQLite database. Docket has no listening port.
**Anything running as your user can schedule instructions for your agents.**
Read the [trust boundaries](SECURITY.md) before connecting a remote server
or sharing a machine.

## Give your agent the skill

Once the CLI and service are set up, point your agent's skill loader at
[`skills/docket/`](skills/docket/) or give it [SKILL.md](skills/docket/SKILL.md)
directly. The file stands alone. It covers choosing a schedule, handing work
to another session and checking a reminder whose reply was lost.

## Disposable runs

Set `DOCKET_OWNER` to a unique run ID when launching workers. When the run
ends, `docket list --owner RUN_ID --json` finds its outstanding work across
directories, groups and recipients. The harness decides what to cancel.
See the [v1 JSON contract and cleanup procedure](docs/json.md).

## What can I count on?

`watch` checks a condition. `every` deliberately requests a model turn each
time. `after` and `at` are one-shot alarms, and `notes` is a bounded
subscription for review notes. See [commands and recovery](docs/operations.md).

Restarting Docket resumes outstanding work from disk. If it loses a reply
while sending a notice, it looks for the original receipt. If it can't
establish what happened, it leaves the job `uncertain` for inspection.
**Acceptance proves intake.** Check the actual result to find out whether
the agent did the job.

## License

[MIT](LICENSE). See [RIGHTS.md](RIGHTS.md) for the scope of the artwork license.
