from .catalog import save_title

MEDIA_HOST = "https://video.blender.org/object-storage/web_videos/"

# Open movies and artwork from Blender Studio. See README for credits.
DEMO_FILMS = [
    ("Big Buck Bunny", "A gentle rabbit turns the tables on three forest bullies.",
     2008, "bunny", "films/bunny.mp4", ("Comedy", "Adventure")),
    ("Elephants Dream", "Two travelers explore a machine whose logic only one of them seems to understand.",
     2006, "elephants", MEDIA_HOST + "cccc3e60-0291-4ecc-aa56-39b2e2c7d0d5-480.mp4", ("Science fiction", "Mystery")),
    ("Sintel", "A young traveler crosses a harsh landscape in search of the dragon she once rescued.",
     2010, "sintel", MEDIA_HOST + "0eb052d0-fd51-43e6-aa33-ecdbf77a5d40-480.mp4", ("Fantasy", "Adventure")),
    ("Tears of Steel", "In a future Amsterdam, a crew recreates a moment from the past to avert a robot uprising.",
     2012, "tears", MEDIA_HOST + "8533ea43-4271-4a57-9694-e9d0b35e1aa1-480.mp4", ("Science fiction", "Drama")),
]


def seed_films(db):
    category = db.execute("SELECT id FROM categories WHERE name='Movies' AND episodic=0").fetchone()
    if category is None:
        return
    genres = {row["name"]: row["id"] for row in db.execute("SELECT id,name FROM genres")}
    for name, description, year, art, source, labels in DEMO_FILMS:
        if db.execute("SELECT 1 FROM titles WHERE casefold(name)=?", (name.casefold(),)).fetchone():
            continue
        save_title(db, {
            "name": name, "description": description, "year": year, "rating": 0,
            "category_id": category["id"], "poster": f"films/{art}.webp", "source": source,
            "genre_ids": [genres[label] for label in labels if label in genres], "episodes": [],
        })
