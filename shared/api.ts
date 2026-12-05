import type {DownloadOptions, Episode, FeedQuery, LibraryId, Page, PlaybackProtocol, PlaybackResolution, ProviderIssue, RemoteId, RemoteTitle, WatchPlatform, WatchTitle} from './catalog';
import type {AccountIdentifier, AccountLibrary, AccountProgress, AccountSession, MailMode, Preferences, Profile, ProgressDraft, WatchIdentity} from './account';

export class AccountRequestError extends Error {
    constructor(readonly status: number, message: string, readonly entry?: AccountProgress | null) { super(message); }
}

export function createAccountClient(base = '', transport: typeof fetch = fetch, bearer?: () => string | undefined,
                                    browserOwner?: () => string | undefined) {
    async function read<T>(path: string, method = 'GET', body?: object, keepalive = false) {
        const token = bearer?.();
        const owner = token ? undefined : browserOwner?.();
        const response = await transport(base.replace(/\/$/, '') + '/api/account/' + path, {
            method, keepalive, credentials: token ? 'omit' : 'same-origin',
            headers: {...(token ? {Authorization: 'Bearer ' + token} : {}),
                ...(owner ? {'X-Nightframe-Owner': owner} : {}),
                ...(body ? {'Content-Type': 'application/json', 'X-Nightframe-Account': '1'} : {})},
            body: body ? JSON.stringify(body) : undefined,
            signal: !keepalive && typeof AbortSignal.timeout === 'function' ? AbortSignal.timeout(7000) : undefined,
        });
        const data = await response.json();
        if (!response.ok) throw new AccountRequestError(response.status, data.error ?? 'Account request failed.', data.entry);
        return data as T;
    }
    type CredentialSession = {profile: Profile; expires_at: number};
    return {
        session: () => read<AccountSession>('session'),
        config: () => read<{mail_mode: MailMode}>('config'),
        register: (form: {email: string; display_name: string; password: string}) => read<CredentialSession>('register', 'POST', form),
        login: (form: {email: string; password: string}) => read<CredentialSession>('login', 'POST', form),
        nativeLogin: (form: {email: string; password: string}) =>
            read<CredentialSession & {access_token: string}>('native/session', 'POST', form),
        logout: () => read<{ok: true}>('logout', 'POST', {}),
        recover: (email: string) => read<{ok: true}>('recover', 'POST', {email}),
        reset: (token: string, password: string) => read<{ok: true}>('reset', 'POST', {token, password}),
        verify: (token: string) => read<{ok: true}>('verify', 'POST', {token}),
        requestVerification: () => read<{ok: true}>('verify-email', 'POST', {}),
        changePassword: (password: string, new_password: string) =>
            read<CredentialSession & {access_token?: string}>('password', 'POST', {password, new_password}),
        delete: (password: string) => read<{ok: true}>('delete', 'POST', {password}),
        profile: () => read<{profile: Profile}>('profile'),
        changeProfile: (display_name: string) => read<{profile: Profile}>('profile', 'PUT', {display_name}),
        saveSettings: (display_name: string, preferences: Preferences) =>
            read<{profile: Profile; preferences: Preferences}>('settings', 'PUT', {display_name, preferences}),
        library: () => read<AccountLibrary>('library'),
        watchlist: () => read<Pick<AccountLibrary, 'watchlist'>>('watchlist'),
        setWatchlist: (identifier: AccountIdentifier, saved: boolean) =>
            read<Pick<AccountLibrary, 'watchlist'>>('watchlist', 'PUT', {identifier, saved}),
        progress: () => read<Pick<AccountLibrary, 'progress'>>('progress'),
        writeProgress: (draft: ProgressDraft & {revision: number; event_id: string}) =>
            read<{entry: AccountProgress}>('progress', 'PUT', draft, true),
        history: () => read<Pick<AccountLibrary, 'history'>>('history'),
        continueWatching: () => read<Pick<AccountLibrary, 'continue_watching'>>('continue'),
        hideProgress: (identity: WatchIdentity, hidden = true) => read<{ok: true}>('continue', 'PUT', {...identity, hidden}),
        preferences: () => read<{preferences: Preferences}>('preferences'),
        setPreferences: (patch: Partial<Preferences>) => read<{preferences: Preferences}>('preferences', 'PUT', patch),
        downloads: () => read<Pick<AccountLibrary, 'downloads'>>('downloads'),
        recordDownload: (request: {request_id: string; source_id: number; subtitle: number | null}) =>
            read<{ok: true}>('downloads', 'POST', request, true),
        merge: (watchlist: AccountIdentifier[], progress: (ProgressDraft & {watched_at: number})[]) =>
            read<{watchlist: number; progress: number; skipped: number}>('merge', 'POST', {watchlist, progress}),
    };
}

export class CatalogError extends Error {
    constructor(readonly status: number, readonly issue?: ProviderIssue) {
        super(issue?.code ?? 'request_failed');
        this.name = 'CatalogError';
    }
}

export function createPlaybackClient(base = '', transport: typeof fetch = fetch) {
    async function read<T>(path: string, signal?: AbortSignal) {
        const response = await transport(base.replace(/\/$/, '') + '/api/playback/' + path, {signal});
        if (!response.ok) throw new CatalogError(response.status);
        return response.json() as Promise<T>;
    }
    return {
        resolve(id: LibraryId, coordinate?: {season: number; episode: number}, protocols?: PlaybackProtocol[], exclude?: number,
                signal?: AbortSignal, source?: number, quality?: number) {
            const query = new URLSearchParams();
            if (coordinate) {
                query.set('season', String(coordinate.season));
                query.set('episode', String(coordinate.episode));
            }
            if (protocols?.length) query.set('protocols', protocols.join(','));
            if (exclude !== undefined) query.set('exclude', String(exclude));
            if (source !== undefined) query.set('source', String(source));
            if (quality) query.set('quality', String(quality));
            return read<PlaybackResolution>(id + (query.size ? '?' + query : ''), signal);
        },
        watch: (id: RemoteId, signal?: AbortSignal) => read<WatchTitle>(id + '/watch', signal),
        downloads: (id: LibraryId, coordinate?: {season: number; episode: number}, signal?: AbortSignal) => {
            const query = coordinate ? '?' + new URLSearchParams({season: String(coordinate.season), episode: String(coordinate.episode)}) : '';
            return read<DownloadOptions>(id + '/downloads' + query, signal);
        },
    };
}

export function createCatalogClient(base = '', transport: typeof fetch = fetch, region?: () => string | undefined) {
    async function read<T>(path: string, options: Record<string, string | number | undefined> = {}, signal?: AbortSignal) {
        const query = new URLSearchParams();
        for (const [key, value] of Object.entries(options)) {
            if (value !== undefined && value !== '') query.set(key, String(value));
        }
        const preferred = region?.();
        if (preferred) query.set('region', preferred);
        const encoded = query.toString();
        const response = await transport(base.replace(/\/$/, '') + '/api/discovery/' + path
            + (encoded ? '?' + encoded : ''), {signal});
        if (!response.ok) {
            const payload = await response.json().catch(() => null) as {issue?: ProviderIssue} | null;
            throw new CatalogError(response.status, payload?.issue);
        }
        return response.json() as Promise<T>;
    }

    return {
        feed: (options: FeedQuery, signal?: AbortSignal) => read<Page<RemoteTitle>>('feed', {...options}, signal),
        collection: (name: 'current-tv' | 'recent' | 'platform', platform?: string, signal?: AbortSignal) =>
            read<Page<RemoteTitle>>('collection', {name, platform}, signal),
        platforms: (signal?: AbortSignal) => read<{items: WatchPlatform[]; region: string}>('platforms', {}, signal),
        genres: (signal?: AbortSignal) => read<{items: {id: number; name: string}[]}>('genres', {kind: 'movie'}, signal),
        title: (id: RemoteId, signal?: AbortSignal) => read<RemoteTitle>('title/' + id, {}, signal),
        season: (id: RemoteId, number: number, signal?: AbortSignal) =>
            read<{items: Episode[]}>('title/' + id + '/season/' + number, {}, signal),
        schedule: (kind: 'tv' | 'anime', date?: string, page?: number, signal?: AbortSignal) =>
            read<Page<{title: RemoteTitle; episode: Episode}> & {date: string; region: string}>(
                'schedule', {kind, date, page}, signal),
    };
}

