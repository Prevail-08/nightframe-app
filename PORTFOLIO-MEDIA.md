# Portfolio media

**Watch Now** lists the verified full films and episodes currently available to the installation. Commercial titles returned by TMDB, AniList, and TVmaze are catalogue entries. Their trailers, when available, are identified separately from complete streams.

| Work | Authorized edition and provenance |
| --- | --- |
| The Flying Ace (1926) | Richard E. Norman and Norman Studios. Original silent feature with U.S. public-domain status. [Full archival video and image](https://commons.wikimedia.org/wiki/File:The_Flying_Ace_(1926_film).webm) |
| Sita Sings the Blues (2008) | Nina Paley's original animated feature and CC0 dedication of the rights she controls. [Creator's release](https://www.sitasingstheblues.com/), [archival file and image](https://commons.wikimedia.org/wiki/File:Sita_Sings_the_Blues.webm) |
| The Memphis Belle: A Story of a Flying Fortress (1944) | Original U.S. Army Air Forces and Office of War Information documentary directed by William Wyler. U.S. public domain. [National Archives record](https://www.archives.gov/research/motion-pictures/highlights/memphis-belle-a-story-of-a-flying-fortress), [archival media](https://commons.wikimedia.org/wiki/File:The_Memphis_Belle_-_A_Story_of_a_Flying_Fortress.webm) |
| The Big Picture — Special Forces (1962) | U.S. Army Audiovisual Center documentary television program, archive episode 547, U.S. public domain. Listed in Nightframe as a selected program under one archive group. [National Archives copy](https://archive.org/details/gov.archives.arc.2569782), [archival media](https://commons.wikimedia.org/wiki/File:Big_Picture_-_Special_Forces.webm) |

The archival files document the status of these editions. Other restorations, added soundtracks, and independent third-party rights can differ. US public-domain entries should be used where the displayed editions can lawfully be distributed. The region setting is a catalogue configuration. It provides no geographic access controls.

## Artwork

The *Sita Sings the Blues* card uses a frame at 46:35 from the [creator archive’s higher-resolution encode](https://archive.org/details/Sita_Sings_the_Blues). *The Big Picture* uses a 1:36 still from the bundled National Archives copy. The optional Flying Ace and Memphis Belle listings use stills from the referenced Commons archive records. The images are shipped with the frontend and served from Nightframe's own origin.

## Installation

Run `python app.py install-portfolio-media` from the repository. It runs the existing verifier and registers playable renditions under their local title or episode ID. Rerun after a temporary CDN error. Quality and download controls depend on the verified renditions. The home collection is generated from currently playable records.

The companion `nightframe-portfolio-media.zip` includes an offline-installable copy of the complete *Sita Sings the Blues* in `media/portfolio/sita-feature.mp4`. It is the 320 × 176 MP4 from [the creator's archive item](https://archive.org/details/Sita_Sings_the_Blues), with an observed running time of 81:31. Its SHA-1 matches the archive metadata (`cd09e965666c4d4de186b632b85c30136c401048`). It also includes *The Big Picture: Special Forces* at 320 × 240 with a running time of 28:37 and archive SHA-1 `f7a209ee99c2996052b1664ea7f7765e4cc7941b`. Extract both release ZIPs into the same parent directory so the asset paths land under `nightframe/media/portfolio/`. Run `python app.py install-portfolio-media --local-only` to register those files without upstream requests.

You can also supply authorized full files in `media/portfolio` using the expected names. For instance, `flying-ace-480.webm` represents the reviewed 480p public-domain release. See `backend/portfolio.py` for filenames. If re-encoding an authorized edition, retain the credits and use its real encoded height. The verifier checks the coded dimensions and confirms that the runtime meets the archive edition's minimum. Browser playback and seek checks are recorded in the portfolio report.

The original Blender open films remain available with the project media pack. Their complete running times are shorter than those of the new archival feature films. No commercial streaming subscriptions are included.
