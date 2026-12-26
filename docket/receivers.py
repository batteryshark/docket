"""Load trusted handlers once. Clients only see the running service's public routing data."""
import os
import re
import tomllib

from .handlers.opencode import OpenChamber, OpenCode
from .handlers.pi import Pi


HANDLERS = {"opencode": OpenCode, "openchamber": OpenChamber, "pi": Pi}


def load(home, port):
    path = home / "config.toml"
    if port is not None:
        if path.exists():
            raise ValueError(f"remove --port to use {path}")
        kind = "openchamber" if os.getenv("OPENCHAMBER_UI_PASSWORD_FILE") and not os.getenv("OPENCODE_PASSWORD") else "opencode"
        config = {"receivers": {"local": {"handler": kind, "url": f"http://127.0.0.1:{port}"}}}
    else:
        if not path.exists():
            raise ValueError(f"create {path} (see config.example.toml) or use --port for local OpenCode")
        with path.open("rb") as source:
            config = tomllib.load(source)
    entries = config.get("receivers")
    if config.keys() - {"receivers", "default"} or not isinstance(entries, dict) or not entries:
        raise ValueError(f"{path}: expected [receivers.NAME] sections and optional default")
    default = config.get("default", next(iter(entries)) if len(entries) == 1 else None)
    if default is not None and (not isinstance(default, str) or default not in entries):
        raise ValueError(f"{path}: default must name a configured receiver")

    routes = {}
    for name, entry in entries.items():
        if not re.fullmatch(r"[\w-]+", name) or not isinstance(entry, dict):
            raise ValueError(f"{path}: use [receivers.NAME] with a simple name")
        kind = entry.pop("handler", None)
        if not isinstance(kind, str) or kind not in HANDLERS:
            raise ValueError(f"{name}: choose handler from {', '.join(HANDLERS)}")
        try:
            receiver = HANDLERS[kind](**entry)
        except (TypeError, ValueError) as exc:
            raise ValueError(f"{name}: {exc}") from exc
        routes[name] = (kind, receiver)
    return default, routes


def configure(db, default, routes, port):
    active = {}
    with db:
        db.execute("BEGIN IMMEDIATE")
        columns = {r["name"] for r in db.execute("PRAGMA table_info(jobs)")}
        if "owner" not in columns:
            db.execute("ALTER TABLE jobs ADD COLUMN owner TEXT")
        # The original local-only database never stored the server port.
        if "receiver" not in columns:
            if port is None and db.execute("SELECT 1 FROM jobs LIMIT 1").fetchone():
                raise ValueError("old jobs lack a receiver; first start with --port ORIGINAL_PORT "
                                 "before adding config.toml")
            db.execute("ALTER TABLE jobs ADD COLUMN receiver TEXT")
            db.execute("ALTER TABLE jobs ADD COLUMN destination TEXT")
            if port is not None:
                db.execute("UPDATE jobs SET receiver='local', destination=?",
                           ("opencode:" + routes["local"][1].address,))
        # Publish the serving process's snapshot, never credentials, to CLI clients.
        db.execute("DELETE FROM receivers")
        for name, (kind, receiver) in routes.items():
            db.execute("INSERT INTO receivers(name,handler,address,is_default) VALUES(?,?,?,?)",
                       (name, kind, receiver.address, name == default))
            active[name, f"{kind}:{receiver.address}"] = receiver
    return active


def select(db, via, recipient):
    name = via if via is not None else os.getenv("DOCKET_RECEIVER")
    if name is None:
        row = db.execute("SELECT * FROM receivers WHERE is_default").fetchone()
    else:
        row = db.execute("SELECT * FROM receivers WHERE name=?", (name,)).fetchone()
    if not row:
        raise ValueError("choose --via NAME from docket receivers")
    kind = row["handler"]
    if kind not in HANDLERS:
        raise ValueError(f"this CLI has no {kind} handler; use the service's version")
    return row["name"], kind + ":" + row["address"], HANDLERS[kind].target(recipient)
