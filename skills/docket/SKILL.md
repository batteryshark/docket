---
name: docket
description: Wake this or another agent session with instructions on a schedule or when a watched condition is met. Docket handles timers, recurring reminders and file watches without agent polling.
---

Register once, report the job ID and recipient, then move on. Docket does the
waiting. Don't sleep, poll, or rearm between checks.

Choose one command. Make `--then` useful even if the recipient has no prior
context: name the work, where to find it, and the next action.

```sh
docket watch release.zip --every 5m --checks 12 --then 'Verify release.zip against SHA256SUMS before unpacking.'
docket after 15m --then 'Check build.log and summarize any errors.'
docket at 2030-01-02T15:00Z --then 'Send the deployment summary.'
docket every 1h --times 3 --then 'Report build progress from build.log.'
docket notes review --every 2m --checks 30 --then 'Answer new review questions.'
```

- `watch` wakes once for a nonempty file, even an existing one. Watch the
  final path. Add `--notify-expiry` for a final miss; otherwise expiry is silent.
- `every` wakes on each interval even without changes. `notes` reports new
  `*.md` filenames until `CLOSED` or the check limit.
- Default to the current session. For handoff, use `docket receivers` and
  `--via NAME --to ses_…` or `--via NAME --to pi/ID`. Pi must be running.

Lost the ID? Check `docket list --all --history` before registering again.
Inspect with `docket show ID`; stop unsent work with `docket cancel ID`.
For `uncertain`, `docket recheck ID` looks for a receipt without resending.
`accepted` confirms intake, not completion. Verify the actual result.
