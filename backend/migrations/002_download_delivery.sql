ALTER TABLE media_sources ADD COLUMN download_delivery TEXT NOT NULL DEFAULT 'local'
  CHECK(download_delivery IN ('local', 'cors'));
ALTER TABLE media_sources ADD COLUMN download_verification TEXT NOT NULL DEFAULT '';
