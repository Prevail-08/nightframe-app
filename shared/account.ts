import type {RemoteId} from './catalog';

export type AccountIdentifier = `local-${number}` | RemoteId;
export type MailMode = 'disabled' | 'outbox' | 'smtp';
export interface Profile { id: number; device_key: string; email: string; display_name: string; email_verified: boolean }
export interface AccountSession { profile: Profile | null; expires_at: number | null; mail_mode: MailMode }
export interface Preferences { auto_next: boolean; subtitle: string; audio: string; quality: number; region: string }
export interface WatchIdentity { identifier: AccountIdentifier; season: number | null; episode: number | null }
export interface ProgressDraft extends WatchIdentity { position: number; duration: number; completed: boolean }
export interface AccountProgress extends ProgressDraft { episode_id: number | null; watched_at: number; revision: number; hidden: boolean }
export interface DownloadRequest {
    request_id: string; identifier: AccountIdentifier; season: number; episode: number;
    source_id: number; label: string; filename: string; artwork: string | null; requested_at: number;
}
export interface AccountLibrary {
    watchlist: AccountIdentifier[];
    progress: AccountProgress[];
    history: AccountProgress[];
    continue_watching: AccountProgress[];
    preferences: Preferences;
    downloads: DownloadRequest[];
}
