CREATE TABLE acquisition_candidates (
    id INTEGER PRIMARY KEY,
    provider TEXT NOT NULL,
    external_id TEXT NOT NULL,
    record TEXT NOT NULL,
    status TEXT NOT NULL DEFAULT 'pending',
    revision INTEGER NOT NULL DEFAULT 0,
    review TEXT,
    inspection TEXT,
    location TEXT,
    discovered_at TEXT NOT NULL,
    updated_at TEXT NOT NULL,
    UNIQUE (provider, external_id)
);
CREATE TABLE acquisition_sources (
    candidate_id INTEGER NOT NULL REFERENCES acquisition_candidates(id),
    source_id INTEGER NOT NULL REFERENCES media_sources(id) ON DELETE CASCADE,
    PRIMARY KEY (candidate_id, source_id)
);
CREATE TABLE acquisition_events (
    id INTEGER PRIMARY KEY,
    candidate_id INTEGER NOT NULL REFERENCES acquisition_candidates(id),
    event TEXT NOT NULL,
    detail TEXT NOT NULL,
    created_at TEXT NOT NULL
);
CREATE INDEX acquisition_events_by_candidate ON acquisition_events(candidate_id, id);
