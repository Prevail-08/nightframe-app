from datetime import date
from pathlib import PurePosixPath
from urllib.parse import quote, urlsplit


class Invalid(ValueError):
    pass


def fields(value, required):
    if not isinstance(value, dict) or set(value) != set(required.split()):
        raise Invalid("Missing or unexpected fields.")
    return value


def string(value, label, limit, optional=False):
    if not isinstance(value, str) or "\x00" in value:
        raise Invalid(f"{label} must be text.")
    value = value.strip()
    if len(value) > limit or (not optional and not value):
        raise Invalid(f"{label} must contain {'0' if optional else '1'}–{limit} characters.")
    return value


def integer(value, label, low, high):
    if type(value) is not int or not low <= value <= high:
        raise Invalid(f"{label} must be an integer from {low} to {high}.")
    return value


def asset(value, label, optional=False):
    value = string(value, label, 2048, optional)
    if not value:
        return value
    if any(ord(char) < 32 for char in value) or "\\" in value:
        raise Invalid(f"Invalid {label.lower()}.")
    try:
        parts = urlsplit(value)
        if parts.scheme in ("https", "http") and parts.hostname and parts.username is None:
            _ = parts.port
            if not any(char.isspace() for char in value):
                return value
    except ValueError:
        raise Invalid(f"Invalid {label.lower()}.") from None
    path = PurePosixPath(value)
    if (parts.scheme or parts.netloc or ":" in value or path.is_absolute() or not path.parts
            or any(piece in ("", ".", "..") for piece in value.split("/"))):
        raise Invalid(f"Use an HTTP(S) URL or a relative path inside the media folder for {label.lower()}.")
    return value


def asset_url(value):
    return value if not value or urlsplit(value).scheme else "/media/" + quote(value, safe="/")


def record(db, table, key):
    return db.execute(f"SELECT * FROM {table} WHERE id = ?", (key,)).fetchone()


def taxonomy(db):
    return {table: [dict(row) for row in db.execute(f"SELECT * FROM {table} ORDER BY id")]
            for table in ("categories", "genres")}


def titles(db, query="", category=None, genre=None, key=None, admin=False):
    conditions, args = [], []
    if query:
        conditions.append("instr(casefold(t.name || ' ' || t.description), ?) > 0")
        args.append(query.casefold())
    for value, clause in (
        (category, "t.category_id = ?"),
        (genre, "EXISTS (SELECT 1 FROM title_genres tg WHERE tg.title_id=t.id AND tg.genre_id=?)"),
        (key, "t.id = ?"),
    ):
        if value is not None:
            conditions.append(clause)
            args.append(value)
    where = " WHERE " + " AND ".join(conditions) if conditions else ""
    rows = db.execute(
        "SELECT t.*, c.name AS category, c.episodic FROM titles t JOIN categories c ON c.id = t.category_id"
        + where + " ORDER BY t.id", args
    ).fetchall()
    output = []
    for row in rows:
        title = dict(row)
        title["genres"] = [dict(g) for g in db.execute(
            "SELECT g.* FROM genres g JOIN title_genres tg ON g.id=tg.genre_id WHERE tg.title_id=? ORDER BY g.name",
            (row["id"],)
        )]
        title["episodes"] = [dict(e) for e in db.execute(
            "SELECT id, season, number, name, source FROM episodes WHERE title_id=? ORDER BY season, number",
            (row["id"],)
        )]
        title["poster_url"] = asset_url(title["poster"])
        if not admin:
            title.pop("poster")
            title["source"] = asset_url(title["source"])
            for episode in title["episodes"]:
                episode["source"] = asset_url(episode["source"])
        output.append(title)
    return output


def save_title(db, payload, key=None):
    data = fields(payload, "name description year rating category_id poster source genre_ids episodes")
    category_id = integer(data["category_id"], "Category", 1, 2**31-1)
    category = record(db, "categories", category_id)
    if category is None:
        raise Invalid("Choose an existing category.")
    rating = data["rating"]
    if type(rating) not in (int, float) or not 0 <= rating <= 10:
        raise Invalid("Rating must be a number from 0 to 10.")
    genre_ids = data["genre_ids"]
    if not isinstance(genre_ids, list) or len(genre_ids) > 50:
        raise Invalid("Select up to 50 genres.")
    genres = set()
    for genre in genre_ids:
        genre = integer(genre, "Genre", 1, 2**31-1)
        if not record(db, "genres", genre):
            raise Invalid("Choose existing genres.")
        genres.add(genre)
    source = asset(data["source"], "Video source", optional=True)
    episode_data = data["episodes"]
    if not isinstance(episode_data, list) or len(episode_data) > 500:
        raise Invalid("Provide up to 500 episodes.")
    if episode_data and not category["episodic"]:
        raise Invalid("This category does not support episodes.")
    episodes = {}
    for episode in episode_data:
        ep = fields(episode, "season number name source")
        position = (integer(ep["season"], "Season", 1, 999), integer(ep["number"], "Episode", 1, 9999))
        if position in episodes:
            raise Invalid("Season and episode number must be unique within a title.")
        episodes[position] = (string(ep["name"], "Episode name", 160), asset(ep["source"], "Episode source", optional=True))
    values = (
        string(data["name"], "Title", 160),
        string(data["description"], "Description", 5000),
        integer(data["year"], "Release year", 1888, date.today().year + 10),
        rating, category_id, asset(data["poster"], "Poster", True), source,
    )
    if key is None:
        key = db.execute(
            "INSERT INTO titles(name,description,year,rating,category_id,poster,source) VALUES (?,?,?,?,?,?,?)",
            values,
        ).lastrowid
    else:
        db.execute(
            "UPDATE titles SET name=?,description=?,year=?,rating=?,category_id=?,poster=?,source=? WHERE id=?",
            (*values, key),
        )
    db.execute("DELETE FROM title_genres WHERE title_id=?", (key,))
    db.executemany("INSERT INTO title_genres VALUES (?,?)", [(key, genre) for genre in genres])
    for row in db.execute("SELECT season,number FROM episodes WHERE title_id=?", (key,)).fetchall():
        if tuple(row) not in episodes:
            db.execute("DELETE FROM episodes WHERE title_id=? AND season=? AND number=?", (key, *row))
    db.executemany(
        "INSERT INTO episodes(title_id,season,number,name,source) VALUES (?,?,?,?,?) "
        "ON CONFLICT(title_id,season,number) DO UPDATE SET name=excluded.name,source=excluded.source",
        [(key, *position, *details) for position, details in episodes.items()],
    )
    return key

