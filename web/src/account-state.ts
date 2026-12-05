import {useSyncExternalStore} from 'react';
import {AccountRequestError, createAccountClient} from '../../shared/api';
import type {AccountIdentifier, AccountLibrary, AccountProgress, AccountSession, Preferences, Profile, ProgressDraft, WatchIdentity} from '../../shared/account';
import type {LibraryId} from '../../shared/catalog';

type State = {session?: AccountSession; library?: AccountLibrary; issue?: string};
let state: State = {};
export const accountApi = createAccountClient('', fetch, undefined, () => state.session?.profile?.device_key);
const sessionChange = 'nightframe.account-session-changed';
let revision = 0;
let refresh: Promise<void> | undefined;
let installed = false;
let lastRefresh = 0;
const listeners = new Set<() => void>();
const emit = (next: State) => {
    state = next;
    listeners.forEach(callback => callback());
    window.dispatchEvent(new Event('nightframe:account'));
};
const subscribe = (callback: () => void) => { listeners.add(callback); return () => { listeners.delete(callback); }; };
export const account = () => state;
export const useAccount = () => useSyncExternalStore(subscribe, account);
export const catalogueRegion = () => state.library?.preferences.region;
export const identity = (id: LibraryId): AccountIdentifier => typeof id === 'number' ? `local-${id}` : id;
export function libraryId(value: AccountIdentifier): LibraryId {
    return value.startsWith('local-') ? Number(value.slice(6)) : value as LibraryId;
}
export const keyOf = (entry: WatchIdentity) => [entry.identifier, entry.season ?? '-', entry.episode ?? '-'].join(':');

export async function refreshAccount(force = false) {
    if (refresh) return refresh;
    if (!force && Date.now() - lastRefresh < 3500) return;
    const stamp = revision;
    refresh = (async () => {
        try {
            const session = await accountApi.session();
            if (revision !== stamp) return;
            if (session.profile?.id !== state.session?.profile?.id) {
                writers.clear();
                emit({session});
            }
            const library = session.profile ? await accountApi.library() : undefined;
            if (revision !== stamp) return;
            lastRefresh = Date.now();
            const next = {session, library};
            if (JSON.stringify(state) !== JSON.stringify(next)) emit(next);
        } catch (error) {
            if (revision !== stamp) return;
            if (error instanceof AccountRequestError && error.status === 401) {
                writers.clear();
                emit({session: {profile: null, expires_at: null, mail_mode: state.session?.mail_mode ?? 'disabled'}});
            } else emit({...state, issue: 'Account sync is unavailable. Try again when connected.'});
        } finally {
            refresh = undefined;
        }
    })();
    return refresh;
}

export async function connectAccount() {
    if (!installed) {
        installed = true;
        const update = () => { if (document.visibilityState === 'visible') void refreshAccount(); };
        window.addEventListener('focus', update);
        window.addEventListener('pageshow', update);
        document.addEventListener('visibilitychange', update);
        window.addEventListener('storage', event => {
            if (event.key === sessionChange) void refreshAccount(true);
        });
        window.addEventListener('online', () => { void refreshAccount(true); retryProgress(); retryDownloads(); });
        window.addEventListener('pagehide', retryProgress);
        window.setInterval(() => { update(); if (navigator.onLine) { retryProgress(); retryDownloads(); } }, 20000);
    }
    await refreshAccount(true);
}

export async function signOut() {
    await accountApi.logout();
    revision++;
    writers.clear();
    emit({session: {profile: null, expires_at: null, mail_mode: state.session?.mail_mode ?? 'disabled'}});
    announceSessionChange();
}

export function announceSessionChange() {
    try { localStorage.setItem(sessionChange, crypto.randomUUID()); } catch { /* The browser may deny storage. */ }
}

function updateLibrary(change: Partial<AccountLibrary>, owner: number) {
    if (state.library && state.session?.profile?.id === owner) {
        revision++;
        emit({...state, library: {...state.library, ...change}, issue: undefined});
    }
}

export async function setAccountWatchlist(id: LibraryId, saved: boolean) {
    const owner = state.session?.profile?.id;
    if (!owner) throw new Error('Sign in to change your account watchlist.');
    const result = await accountApi.setWatchlist(identity(id), saved);
    updateLibrary(result, owner);
}

export async function changePreferences(change: Partial<Preferences>) {
    const owner = state.session?.profile?.id;
    if (!owner) return;
    const result = await accountApi.setPreferences(change);
    updateLibrary(result, owner);
}

export function applySettings(profile: Profile, preferences: Preferences) {
    if (state.library && state.session?.profile?.id === profile.id) {
        revision++;
        emit({session: {...state.session, profile}, library: {...state.library, preferences}});
    }
}

type TransferRequest = {request_id: string; source_id: number; subtitle: number | null};
const requests = new Map<string, {owner: number; request: TransferRequest; busy?: boolean}>();
export function recordAccountDownload(request: TransferRequest) {
    const owner = state.session?.profile?.id;
    if (!owner) return;
    requests.set(request.request_id, {owner, request});
    retryDownloads();
}
function retryDownloads() {
    for (const [id, item] of requests) {
        if (item.owner !== state.session?.profile?.id) {
            requests.delete(id);
        } else if (!item.busy) {
            item.busy = true;
            void accountApi.recordDownload(item.request).then(async () => {
                requests.delete(id);
                const result = await accountApi.downloads();
                updateLibrary(result, item.owner);
            }).catch(error => {
                item.busy = false;
                if (error instanceof AccountRequestError && error.status < 500 && error.status !== 429) requests.delete(id);
            });
        }
    }
}

type Task = ProgressDraft & {event_id: string};
type Writer = {owner: number; version: number; pending?: Task; retry?: Task; active?: Task; conflict?: boolean; failures: number; retryAt: number};
const writers = new Map<string, Writer>();
const maxWriters = 20;

function patchProgress(entry: AccountProgress, owner: number) {
    const library = state.library;
    if (!library || state.session?.profile?.id !== owner) return;
    const prior = library.progress.find(row => keyOf(row) === keyOf(entry));
    if (prior && prior.revision > entry.revision) return;
    const progress = [entry, ...library.progress.filter(row => keyOf(row) !== keyOf(entry))]
        .sort((a, b) => b.watched_at - a.watched_at || b.revision - a.revision).slice(0, 300);
    const seen = new Set<AccountIdentifier>();
    const history = progress.filter(row => !seen.has(row.identifier) && Boolean(seen.add(row.identifier)));
    updateLibrary({progress, history, continue_watching: history.filter(row => !row.completed && !row.hidden && row.position >= 1)}, owner);
}

async function send(writer: Writer) {
    const pending = writer.retry ?? writer.pending;
    if (!pending || writer.active || writer.conflict || writer.retryAt > Date.now() ||
        writer.owner !== state.session?.profile?.id) return;
    if (writer.retry) writer.retry = undefined;
    else writer.pending = undefined;
    writer.active = pending;
    try {
        const {entry} = await accountApi.writeProgress({...pending, revision: writer.version});
        writer.version = entry.revision;
        writer.failures = 0;
        writer.retryAt = 0;
        patchProgress(entry, writer.owner);
    } catch (error) {
        if (writer.owner !== state.session?.profile?.id) return;
        if (error instanceof AccountRequestError && error.status === 409) {
            writer.conflict = true;
            writer.pending = undefined;
            if (error.entry) patchProgress(error.entry, writer.owner);
            emit({...state, issue: 'Another device saved newer progress. Reopen the player to resume from that position.'});
        } else if (error instanceof AccountRequestError && error.status === 401) {
            void refreshAccount(true);
        } else if (!(error instanceof AccountRequestError) || error.status >= 500 || error.status === 429) {
            writer.retry = pending;
            writer.retryAt = Date.now() + Math.min(20000, 1500 * 2 ** Math.min(writer.failures++, 4));
            emit({...state, issue: 'Viewing progress could not sync. Nightframe will retry while this page is open.'});
        } else {
            emit({...state, issue: error.message});
        }
    } finally {
        writer.active = undefined;
        if (writer.pending && !writer.conflict && writer.retryAt <= Date.now()) void send(writer);
    }
}

function retryProgress() { for (const writer of writers.values()) void send(writer); }

export function queueProgress(draft: ProgressDraft, startingRevision: number) {
    const owner = state.session?.profile?.id;
    if (!owner || !state.library) return;
    const key = keyOf(draft);
    let writer = writers.get(key);
    if (!writer) {
        if (writers.size >= maxWriters) {
            const free = [...writers.entries()].find(([, w]) => !w.pending && !w.retry && !w.active);
            if (!free) return;
            writers.delete(free[0]);
        }
        writer = {owner, version: startingRevision, failures: 0, retryAt: 0};
        writers.set(key, writer);
    }
    if (writer.conflict) return;
    if (writer.active && writer.active.completed === draft.completed &&
        Math.abs(writer.active.position - draft.position) < .2) return;
    writer.pending = {...draft, event_id: crypto.randomUUID()};
    void send(writer);
}

export const accountBridge = {
    library(name: string): unknown[] | undefined {
        if (!state.session?.profile) return undefined;
        const library = state.library;
        if (name === 'watchlist') return library?.watchlist.map(libraryId) ?? [];
        if (name === 'history') return library?.history.map(row => ({
            id: libraryId(row.identifier), episode: row.episode_id, season: row.season, number: row.episode,
        })) ?? [];
        return undefined;
    },
    signedIn: () => Boolean(state.session?.profile),
    region: catalogueRegion,
    setWatchlist: setAccountWatchlist,
};
