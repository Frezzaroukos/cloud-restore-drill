"""Write fake shop data, so the drill has something to back up and restore."""

import hashlib
import json
import sqlite3
from contextlib import closing
from datetime import UTC, datetime
from pathlib import Path

PRODUCTS = [(1, "Notebook", 350), (2, "Pencil", 80), (3, "Eraser", 60)]
ORDER_COUNT = 1000


def write_sample(out: Path) -> None:
    out.mkdir(parents=True, exist_ok=True)
    write_database(out / "shop.db")
    write_events(out / "events.jsonl")
    write_manifest(out)


def write_database(path: Path) -> None:
    path.unlink(missing_ok=True)
    orders = [(n, n % len(PRODUCTS) + 1, n % 5 + 1) for n in range(1, ORDER_COUNT + 1)]
    # "closing" closes the connection; the second "db" commits the transaction.
    with closing(sqlite3.connect(path)) as db, db:
        db.execute("CREATE TABLE products (id INTEGER PRIMARY KEY, name TEXT, price_cents INTEGER)")
        db.execute(
            "CREATE TABLE orders (id INTEGER PRIMARY KEY, product_id INTEGER, quantity INTEGER)"
        )
        db.executemany("INSERT INTO products VALUES (?, ?, ?)", PRODUCTS)
        db.executemany("INSERT INTO orders VALUES (?, ?, ?)", orders)


def write_events(path: Path) -> None:
    events = [{"event": "order_created", "order_id": n} for n in range(1, ORDER_COUNT + 1)]
    path.write_text("".join(json.dumps(event) + "\n" for event in events))


def write_manifest(folder: Path) -> None:
    """Record the time, and the size and sha256 of every file except the manifest itself."""
    created = datetime.now(UTC).isoformat(timespec="seconds")
    files = {
        path.relative_to(folder).as_posix(): {"size": path.stat().st_size, "sha256": sha256(path)}
        for path in sorted(folder.rglob("*"))
        if path.is_file() and path != folder / "manifest.json"
    }
    text = json.dumps({"created": created, "files": files}, indent=2)
    (folder / "manifest.json").write_text(text + "\n")


def sha256(path: Path) -> str:
    with path.open("rb") as file:
        return hashlib.file_digest(file, "sha256").hexdigest()
