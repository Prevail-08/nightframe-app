import hashlib
import secrets
import sqlite3
from contextlib import closing
from pathlib import Path

from .demo import seed_films

ROOT = Path(__file__).resolve().parents[1]


def connect(path):
    db = sqlite3.connect(path)
    db.row_factory = sqlite3.Row
    db.execute("PRAGMA foreign_keys = ON")
    db.create_function("casefold", 1, str.casefold)
    return db


def password_hash(password, salt=None):
    salt = salt or secrets.token_hex(16)
    digest = hashlib.scrypt(password.encode(), salt=bytes.fromhex(salt), n=2**14, r=8, p=1)
    return f"{salt}.{digest.hex()}"


def initialize(path, with_demo):
    with closing(connect(path)) as db, db:
        db.executescript(Path(__file__).with_name("schema.sql").read_text(encoding="utf-8"))
        db.execute("BEGIN IMMEDIATE")
        for migration in sorted(Path(__file__).with_name("migrations").glob("*.sql")):
            marker = "migration:" + migration.stem
            if not db.execute("SELECT 1 FROM settings WHERE name=?", (marker,)).fetchone():
                for statement in migration.read_text(encoding="utf-8").split(";"):
                    if statement.strip():
                        db.execute(statement)
                db.execute("INSERT INTO settings VALUES (?)", (marker,))
        if not db.execute("SELECT 1 FROM settings WHERE name='initialized'").fetchone():
            db.executemany("INSERT INTO categories(name,episodic) VALUES (?,?)",
                           [("Movies", 0), ("Series", 1), ("Anime", 1), ("Cartoons", 1)])
            db.executemany("INSERT INTO genres(name) VALUES (?)",
                           [(g,) for g in ("Science fiction", "Adventure", "Mystery", "Drama", "Fantasy", "Comedy")])
            db.execute("INSERT INTO settings VALUES ('initialized')")
            if with_demo:
                seed_films(db)
            db.execute("INSERT INTO settings VALUES ('open-films-initialized')")
        elif not db.execute("SELECT 1 FROM settings WHERE name='open-films-initialized'").fetchone():
            if with_demo and db.execute("SELECT 1 FROM titles WHERE poster LIKE 'demo/scene-%.jpg'").fetchone():
                seed_films(db)
            db.execute("INSERT INTO settings VALUES ('open-films-initialized')")

