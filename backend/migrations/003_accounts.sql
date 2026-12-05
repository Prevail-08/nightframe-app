CREATE TABLE users (
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  device_key TEXT NOT NULL UNIQUE DEFAULT (lower(hex(randomblob(16)))),
  email TEXT NOT NULL UNIQUE,
  display_name TEXT NOT NULL,
  password_hash TEXT NOT NULL,
  verified_at INTEGER,
  created_at INTEGER NOT NULL
);
CREATE TABLE user_sessions (
  token_hash TEXT PRIMARY KEY,
  user_id INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
  mode TEXT NOT NULL CHECK(mode IN ('web','native')),
  expires INTEGER NOT NULL
);
CREATE INDEX user_sessions_owner ON user_sessions(user_id, expires);
CREATE TABLE user_tokens (
  token_hash TEXT PRIMARY KEY,
  user_id INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
  purpose TEXT NOT NULL CHECK(purpose IN ('reset','verify')),
  expires INTEGER NOT NULL,
  UNIQUE(user_id, purpose)
);
CREATE TABLE user_rate_limits (
  bucket TEXT PRIMARY KEY,
  attempts INTEGER NOT NULL,
  expires INTEGER NOT NULL
);
CREATE TABLE user_preferences (
  user_id INTEGER PRIMARY KEY REFERENCES users(id) ON DELETE CASCADE,
  auto_next INTEGER NOT NULL DEFAULT 0,
  subtitle TEXT NOT NULL DEFAULT 'off',
  audio TEXT NOT NULL DEFAULT 'original',
  quality INTEGER NOT NULL DEFAULT 0,
  region TEXT NOT NULL DEFAULT ''
);
CREATE TABLE user_watchlist (
  user_id INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
  identifier TEXT NOT NULL,
  saved INTEGER NOT NULL CHECK(saved IN (0,1)),
  changed_at INTEGER NOT NULL,
  PRIMARY KEY(user_id, identifier)
);
CREATE TABLE user_progress (
  user_id INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
  identifier TEXT NOT NULL,
  season INTEGER NOT NULL,
  episode INTEGER NOT NULL,
  episode_id INTEGER,
  position REAL NOT NULL,
  duration REAL NOT NULL,
  completed INTEGER NOT NULL CHECK(completed IN (0,1)),
  hidden INTEGER NOT NULL DEFAULT 0 CHECK(hidden IN (0,1)),
  watched_at INTEGER NOT NULL,
  revision INTEGER NOT NULL,
  event_id TEXT NOT NULL,
  PRIMARY KEY(user_id, identifier, season, episode)
);
CREATE INDEX user_progress_recent ON user_progress(user_id, watched_at DESC);
CREATE TABLE user_download_requests (
  user_id INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
  request_id TEXT NOT NULL,
  identifier TEXT NOT NULL,
  season INTEGER NOT NULL,
  episode INTEGER NOT NULL,
  source_id INTEGER NOT NULL,
  label TEXT NOT NULL,
  filename TEXT NOT NULL,
  artwork TEXT,
  requested_at INTEGER NOT NULL,
  PRIMARY KEY(user_id, request_id)
);
CREATE INDEX user_downloads_recent ON user_download_requests(user_id, requested_at DESC);
