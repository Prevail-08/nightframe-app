# Compact NexStream configuration

The existing version 1 manifest remains supported. Version 2 lets an operator list explicit approved editions once under a shared agreement. No frontend rebuild is needed. Stop the server, back up backend/external_players.py, copy the replacement into backend/, and restart after updating the private manifest. The .env path is unchanged.

Example structure (placeholders, not a real approval):

```json
{
  "version": 2,
  "provider": "nexstream",
  "agreement": {
    "regions": [],
    "expires_at": "",
    "approval_reference": ""
  },
  "titles": []
}
```

Populate the agreement with the actual approved territories, UTC expiry and permission reference. Add each covered movie as an object with identifier (tmdb-movie- followed by its ID), season null and episode null. For TV, use tmdb-tv- followed by its ID and exact numeric season and episode. Empty titles enable nothing. Do not use placeholders as approvals. The original version 1 format remains appropriate for titles covered by different agreements.

The same expiry, territory and exact-edition validation applies. No API key is included. This change does not establish provider permissions or verify live playback.
