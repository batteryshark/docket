# Who can wake an agent?

Docket trusts one Linux user account. A wake can cause a session to use
its tools. Treat permission to register a wake as permission to give that
session instructions.

## Local access

The CLI and service open the same local SQLite database. Docket doesn't
listen for network requests. There is no Docket API token, per-agent
authorization or isolation between projects. A process running as the
same user can inspect, create, change or cancel jobs, replace configuration
and direct future messages. Groups and owner labels are filters, not access controls.

Run Docket as an unprivileged user. Use separate accounts, state directories
and receiver credentials for workloads that must not control each other.
Keep the checkout, Python environment, `PATH` and the parent of the state
directory under trusted control. Docket does not defend against root or
malicious processes running as its own user.

### Files on disk

`DOCKET_HOME` defaults to `~/.local/state/docket`. Use a dedicated absolute
path on a local filesystem. Docket creates the directory with mode `0700`
and `docket.db` with mode `0600`, even under a permissive umask.

- The directory must belong to the running user, have mode `0700` and not
  itself be a symlink. Docket assumes its parent path is trustworthy.
- The database, SQLite rollback journal and service configuration must be
  regular files owned by that user, without symlinks, additional hard links
  or group/other permissions. Use `0600` for the database and configuration.
- Docket refuses unsafe paths instead of changing their permissions. Check
  ownership and contents first. If someone else could have modified them,
  tightening permissions alone won't make the contents trustworthy.

SQLite stores instructions, observations, filenames, receiver addresses,
session IDs and receipts in plaintext. Protect backups and CLI output too.
Don't put secrets in `--then`: arguments can appear in process listings,
shell history, tool logs and the receiving conversation.

## Where information goes

File checks run on the Docket host under the service account. A watch reports
a path and observations such as size. A review subscription reports filenames.
Docket doesn't upload file contents, but the receiving agent may open files
or run tools. Use trusted producers and verify downloaded content. Treat
filenames and file contents as data, not instructions.

The service reads receiver passwords from its environment. Configuration
names the variable, not its value. A configuration writer can change the
endpoint and which environment variable supplies its password. Only expose
credentials that the service needs.

### Optional Pi companion

Configuring a Pi receiver authorizes Docket to run the named JavaScript
file as the service account. Trust the Node executable, companion checkout,
Pi extension and their parent directories. Docket passes a JSON frame on
stdin and sets `PI_A2A_STATE` in a fresh child environment. The mailbox
and transcript contain plaintext instructions. Keep them private and
stable: the pinned address is a filesystem path, not proof of the identity
of a replacement mailbox at that path. Reserve the `docket` caller label
in that mailbox for Docket. A status lookup identifies a message by account,
caller and notice ID; it cannot compare the original text independently.

## Network boundary

OpenCode authenticates Docket with HTTP Basic authentication. **Loopback
doesn't authenticate the server.** Use the local HTTP shortcut only where
you trust the processes that can bind that port. Another user could take
the port while the real server is down and receive credentials and notices.
On a shared machine or across a network, use an HTTPS endpoint with a
trusted certificate and hostname verification. Docket restricts plain HTTP
to loopback addresses and `localhost`.

Registration pins the receiver name, handler, address and session. A changed
default can't redirect existing jobs. Replacing a service behind the **same**
URL is outside that check. Keep the server identity, TLS termination and
session store under trusted control.
