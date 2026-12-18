"""Clean up a retired run using only public CLI results, with Docket stopped."""
import os
import sqlite3
import subprocess

from limits import cli


def replay(started, service):
    os.environ["OPENCODE_SESSION_ID"] = "ses_requester"
    with started(service, b"Docket running"):
        old = cli("after", "1d", "--then", "Unowned job.")
    # Recreate a 0.4 database, including a job without provenance.
    db = sqlite3.connect("docket/docket.db")
    with db:
        db.execute("ALTER TABLE jobs DROP COLUMN owner")
    db.close()
    assert not cli("list", "--owner", "run:1")["jobs"]
    assert cli("show", old["id"])["owner"] is None
    with started(service, b"Docket running"):
        assert cli("show", old["id"])["owner"] is None
        routes = cli("receivers")
        assert routes["schema_version"] == 1 and routes["running"] is True
        local, = routes["receivers"]
        assert local == {"name": "local", "handler": "opencode",
                         "address": "http://127.0.0.1:63905", "is_default": 1}
        os.environ["DOCKET_OWNER"] = "run:1"
        watch = cli("watch", "score", "--checks", "3", "--then", "Read scores.")
        handed = cli("every", "1h", "--times", "2", "--group", "shared", "--to", "ses_other",
                     "--then", "Review scores.")
        os.environ["DOCKET_OWNER"] = "run:10"
        other = cli("after", "1h", "--group", "shared", "--to", "ses_other", "--then", "Other run.")
        assert handed["schema_version"] == 1 and handed["owner"] == "run:1"
        assert handed["session"] == "ses_other" and handed["can_cancel"] is True
        assert {j["id"] for j in cli("list", "--group", "shared")["jobs"]} == {handed["id"], other["id"]}

    run = ("list", "--owner", "run:1")
    inventory = cli(*run)
    assert inventory["schema_version"] == 1 and inventory["running"] is False
    assert [j["id"] for j in inventory["jobs"]] == [watch["id"], handed["id"]]
    for job in inventory["jobs"]:
        full = cli("show", job["id"])
        assert full == {"schema_version": 1, **job, "notices": []}
        assert job["can_cancel"] is True
        result = cli("cancel", job["id"])
        assert result["state"] == "cancelled" and result["can_cancel"] is False
        stale = subprocess.run(["docket", "cancel", job["id"], "--json"], capture_output=True)
        assert stale.returncode == 1 and not stale.stdout and stale.stderr
    assert not cli(*run)["jobs"]
    assert len(cli(*run, "--history")["jobs"]) == 2
    assert {j["id"] for j in cli("list", "--all")["jobs"]} == {other["id"], old["id"]}
    print("JSON v1: retired one owner across groups and handoff; preserved the other run and 0.4 job.")
