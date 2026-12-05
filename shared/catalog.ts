/** Same-origin web and future native clients consume the same Python JSON contract. */
export type Provider = 'tmdb' | 'anilist' | 'tvmaze';
export type ContentKind = 'movie' | 'tv' | 'anime' | 'cartoon';
export type RemoteId = `${'tmdb-movie' | 'tmdb-tv' | 'anilist' | 'tvmaze'}-${number}`;
export type LibraryId = number | RemoteId;
export type ReleaseState = 'upcoming' | 'released' | 'airing' | 'completed' | 'unknown';
export type SourceState = 'available' | 'unavailable' | 'unknown';

export interface MediaAvailability {
    release: ReleaseState;
    trailer: boolean;
    stream: SourceState;
    download: SourceState;
}

export interface Description {
    description?: string;
    synopsis?: string | null;
    description_notes?: string[];
}

export interface Episode extends Description {
    id: number | null;
    season: number | null;
    number: number | null;
    name: string | null;
    airs_at?: string | null;
    runtime?: number | null;
    provider?: Provider;
    still_url?: string | null;
    playback_url?: string;
}

export interface PersonCredit {
    name: string;
    role: string | null;
}

export interface Availability {
    trailer_url: string | null;
    stream_available: boolean;
    download_available: boolean;
}

export interface ReleaseEvent {
    kind: 'new_episode' | 'new_season' | 'recently_released' | 'coming_soon';
    date: string;
    season?: number | null;
    episode?: number | null;
}

export interface WatchPlatform {
    key: string;
    name: string;
    logo_url: string | null;
}

export interface RemoteTitle extends Availability, Description {
    id: RemoteId;
    provider: Provider;
    provider_ids: Record<string, string | number>;
    kind: ContentKind;
    name: string;
    alternative_titles: string[];
    description: string;
    genres: string[];
    genre_ids?: number[];
    release_event?: ReleaseEvent | null;
    poster_url: string | null;
    backdrop_url: string | null;
    logo_url?: string | null;
    age_rating?: string | null;
    release_date: string | null;
    rating: number | null;
    runtime: number | null;
    status: string | null;
    episode_count: number | null;
    media_format?: string | null;
    next_episode: Episode | null;
    episodes: Episode[];
    seasons: {number: number; name: string | null; episode_count: number | null; airs_at: string | null}[];
    attribution_url: string;
    episode_attribution_url: string | null;
    cast: PersonCredit[];
    crew: PersonCredit[];
    recommendations: RemoteTitle[];
    availability: MediaAvailability;
    playback_url?: string;
    playback_identifier?: RemoteId;
    playable_episodes?: {season: number; episode: number}[];
}

export interface SubtitleTrack {
    language: string;
    url: string;
}

export interface LocalEpisode extends Episode {
    id: number;
    source: string;
    stream_state: SourceState;
    subtitle_tracks?: SubtitleTrack[];
    managed_source?: boolean;
}

export interface LocalTitle extends Description {
    id: number;
    name: string;
    category: string;
    description: string;
    year: number;
    rating: number;
    genres: {id: number; name: string}[];
    poster_url: string;
    source: string;
    episodes: LocalEpisode[];
    subtitle_tracks?: SubtitleTrack[];
    availability: MediaAvailability;
    playback_episode_id: number | null;
    managed_source?: boolean;
    portfolio_release?: boolean;
    edition?: {label: string; runtime_seconds: number | null; order: number};
}

export type CatalogTitle = RemoteTitle | LocalTitle;
export type WatchTitle = Omit<LocalTitle, 'id'> & {id: LibraryId};
export type PlaybackProtocol = 'progressive' | 'hls' | 'embed';
export interface PlaybackSource {
    id: number;
    label: string;
    protocol: PlaybackProtocol;
    format: string;
    mime: string;
    url: string;
    external_player?: 'vidy' | 'nexstream';
    width?: number | null;
    height?: number | null;
    size_bytes?: number | null;
    expires_at: string | null;
    download_allowed: boolean;
    offline_allowed: boolean;
    attribution?: string;
    license_url?: string;
    variants: {width: number; height: number; bandwidth: number | null}[];
    audio_tracks: {name: string | null; language: string | null}[];
    subtitle_tracks: SubtitleTrack[];
}
export interface PlaybackResolution {
    identifier: string;
    season: number | null;
    episode: number | null;
    region: string;
    status: 'ready' | 'temporary' | 'expired' | 'restricted' | 'unsupported' | 'missing' | 'invalid' | 'pending' | 'unavailable';
    source: PlaybackSource | null;
    alternatives: number;
    sources?: Pick<PlaybackSource, 'id' | 'label' | 'height' | 'protocol'>[];
}

export interface DownloadVariant {
    source_id: number;
    label: string;
    format: 'mp4' | 'webm';
    mime: string;
    width: number | null;
    height: number | null;
    size_bytes: number | null;
    expires_at: string | null;
    download_allowed: boolean;
    offline_allowed: boolean;
    filename: string;
    delivery: 'attachment' | 'cors';
    url: string;
    audio_tracks: PlaybackSource['audio_tracks'];
    subtitles: SubtitleTrack[];
}

export interface DownloadItem {
    season: number | null;
    episode: number | null;
    name: string;
    year: number | null;
    episode_name: string | null;
    artwork: string | null;
    variants: DownloadVariant[];
}

export interface DownloadOptions {
    identifier: string;
    title_id: LibraryId;
    items: DownloadItem[];
}

export interface Page<T> {
    items: T[];
    has_more: boolean;
}
export type FeedKind = ContentKind | 'cartoon-movie' | 'all';
export type FeedMode = 'trending' | 'popular' | 'top' | 'upcoming' | 'seasonal' | 'search';

export interface FeedQuery {
    kind: FeedKind;
    mode: FeedMode;
    page?: number;
    q?: string;
    genre?: string;
}

export type ProviderIssue = {
    provider?: Provider;
    code: 'not_configured' | 'invalid_credentials' | 'rate_limited' | 'offline' | 'not_found' | 'invalid_response';
    retry_after?: number;
};

