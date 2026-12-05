import {useEffect, useState} from 'react';
import type {AccountProgress} from '../../shared/account';
import type {CatalogTitle, LibraryId, LocalEpisode, LocalTitle, RemoteId, RemoteTitle, WatchTitle} from '../../shared/catalog';
import {account, accountApi, accountBridge, identity, libraryId, queueProgress, refreshAccount, setAccountWatchlist} from './account-state';

export function readStorage<T>(key: string, fallback: T): T {
    try {
        return (JSON.parse(localStorage.getItem(key) ?? 'null') as T | null) ?? fallback;
    } catch { return fallback; }
}

export function storeValue(key: string, value: unknown) {
    try { localStorage.setItem(key, JSON.stringify(value)); return true; }
    catch { return false; }
}

export type Progress = {
    titleId: LibraryId;
    episodeId: number | null;
    season: number | null;
    number?: number | null;
    position: number;
    duration: number;
    watchedAt: number;
    completed: boolean;
    sourceKey: string;
    hidden?: boolean;
};

const progressKey = 'nightframe.progress.v1';
const playbackKey = (title: WatchTitle, episode?: LocalEpisode) => title.id + ':' + (episode?.id ?? 'movie');
function fingerprint(title: WatchTitle, episode?: LocalEpisode) {
    const input = title.year + ':' + (episode ? episode.source : title.source);
    let hash = 2166136261;
    for (const character of input) hash = Math.imul(hash ^ (character.codePointAt(0) ?? 0), 16777619);
    return (hash >>> 0).toString(36);
}

function fromAccount(entry: AccountProgress): Progress {
    return {titleId: libraryId(entry.identifier), episodeId: entry.episode_id, season: entry.season, number: entry.episode,
        position: entry.position, duration: entry.duration, watchedAt: entry.watched_at, completed: entry.completed,
        sourceKey: '', hidden: entry.hidden};
}

export function progressEntries() {
    const current = account();
    if (current.session?.profile) return Object.fromEntries((current.library?.progress ?? []).map(entry => {
        const normalized = fromAccount(entry);
        return [normalized.titleId + ':' + (normalized.episodeId ?? 'movie'), normalized];
    }));
    return readStorage<Record<string, Progress>>(progressKey, {});
}

export function progressFor(title: WatchTitle, episode?: LocalEpisode) {
    const entry = progressEntries()[playbackKey(title, episode)];
    const managed = episode ? episode.managed_source : title.managed_source;
    if (entry && (account().session?.profile || managed || entry.sourceKey === fingerprint(title, episode)) && Number.isFinite(entry.position)
        && Number.isFinite(entry.duration) && entry.duration > 0 && entry.position >= 0
        && entry.position <= entry.duration && Number.isFinite(entry.watchedAt)) return entry;
    return undefined;
}

export function playbackRevision(title: WatchTitle, episode?: LocalEpisode) {
    return account().library?.progress.find(row => row.identifier === identity(title.id)
        && row.season === (episode?.season ?? null) && row.episode === (episode?.number ?? null))?.revision ?? 0;
}

export function saveProgress(title: WatchTitle, episode: LocalEpisode | undefined,
                             video: Pick<HTMLVideoElement, 'currentTime' | 'duration'>, completed = false,
                             owner?: string, startingRevision = 0) {
    if (!Number.isFinite(video.duration) || video.duration <= 0 || !Number.isFinite(video.currentTime)
        || (!completed && video.currentTime < 1) || owner !== account().session?.profile?.device_key) return;
    if (account().session?.profile) {
        if (episode && (episode.season == null || episode.number == null)) return;
        queueProgress({identifier: identity(title.id), season: episode?.season ?? null, episode: episode?.number ?? null,
            position: completed ? video.duration : Math.min(video.currentTime, video.duration), duration: video.duration, completed}, startingRevision);
        return;
    }
    const key = playbackKey(title, episode);
    const all = readStorage<Record<string, Progress>>(progressKey, {});
    all[key] = {
        titleId: title.id, episodeId: episode?.id ?? null, season: episode?.season ?? null, number: episode?.number ?? null,
        position: completed ? video.duration : Math.min(video.currentTime, video.duration),
        duration: video.duration, watchedAt: Date.now(), completed, sourceKey: fingerprint(title, episode), hidden: all[key]?.hidden,
    };
    const saved = storeValue(progressKey, Object.fromEntries(Object.entries(all)
        .filter(([, entry]) => entry && Number.isFinite(entry.watchedAt))
        .sort((a, b) => b[1].watchedAt - a[1].watchedAt).slice(0, 300)));
    const history = readStorage<unknown[]>('nightframe.history', []);
    const earlier = Array.isArray(history) ? history.filter(entry =>
        entry && typeof entry === 'object' && (!('id' in entry) || entry.id !== title.id)) : [];
    storeValue('nightframe.history', [{id: title.id, episode: episode?.id, season: episode?.season, number: episode?.number}, ...earlier].slice(0, 50));
    if (saved) window.dispatchEvent(new Event('nightframe:progress'));
}

export function continueEntry(title: LocalTitle) {
    if (title.availability.release === 'upcoming') return undefined;
    const episodes = title.episodes.length ? title.episodes.filter(episode => episode.stream_state === 'available')
        : title.availability.stream === 'available' ? [undefined] : [];
    const latest = episodes.flatMap(episode => {
        const entry = progressFor(title, episode);
        return entry ? [{title, episode, entry}] : [];
    }).sort((a, b) => b.entry.watchedAt - a.entry.watchedAt)[0];
    return latest && !latest.entry.completed && !latest.entry.hidden && latest.entry.position >= 1 ? latest : undefined;
}

export function watchLink(id: number, episode?: number | null) {
    const query = new URLSearchParams({play: '1'});
    if (episode != null) query.set('episode', String(episode));
    return '/watch/' + id + '?' + query;
}

export function remoteWatchLink(id: RemoteId, season?: number, episode?: number) {
    const query = new URLSearchParams({play: '1'});
    if (season !== undefined && episode !== undefined) {
        query.set('season', String(season));
        query.set('episode', String(episode));
    }
    return '/watch/' + id + '?' + query;
}

export function watchTitleLink(title: WatchTitle, episode?: LocalEpisode) {
    return typeof title.id === 'number' ? watchLink(title.id, episode?.id)
        : remoteWatchLink(title.id, episode?.season ?? undefined, episode?.number ?? undefined);
}

export function remoteContinueEntry(title: RemoteTitle) {
    if (!title.playback_url) return undefined;
    const id = title.playback_identifier ?? title.id;
    const entries = progressEntries();
    const episodes = title.playable_episodes ?? [];
    const latest = (episodes.length ? episodes.map(({season, episode}) => ({entry: entries[id + ':' + (season * 100000 + episode)],
        href: remoteWatchLink(id, season, episode)})) : [{entry: entries[id + ':movie'], href: remoteWatchLink(id)}])
        .filter(({entry}) => entry && Number.isFinite(entry.watchedAt) && Number.isFinite(entry.duration) &&
            Number.isFinite(entry.position) && entry.position < entry.duration)
        .sort((a, b) => b.entry.watchedAt - a.entry.watchedAt)[0];
    if (!latest || latest.entry.completed || latest.entry.hidden || latest.entry.position < 1) return undefined;
    const episode = latest.entry.number != null ? title.episodes.find(item =>
        item.number === latest.entry.number && (item.season ?? 0) === latest.entry.season)?.name ?? `Episode ${latest.entry.number}` : undefined;
    return {...latest, episode};
}

export function playableAction(title: CatalogTitle) {
    if (title.availability.release === 'upcoming' || title.availability.stream !== 'available') {
        return undefined;
    }
    if ('provider' in title) {
        const progress = remoteContinueEntry(title);
        return title.playback_url ? {href: progress?.href ?? title.playback_url,
            label: progress ? 'Continue watching' : 'Play'} : undefined;
    }
    const progress = continueEntry(title);
    return {
        href: watchLink(title.id, progress?.episode?.id ?? title.playback_episode_id),
        label: progress ? 'Continue watching' : 'Play',
    };
}

export function useLibraryRefresh() {
    const [, refresh] = useState(0);
    useEffect(() => {
        const update = () => refresh(value => value + 1);
        window.addEventListener('pageshow', update);
        window.addEventListener('storage', update);
        window.addEventListener('nightframe:account', update);
        return () => {
            window.removeEventListener('pageshow', update);
            window.removeEventListener('storage', update);
            window.removeEventListener('nightframe:account', update);
        };
    }, []);
}

export function savedTitles() {
    const saved = accountBridge.library('watchlist') ?? readStorage<LibraryId[]>('nightframe.watchlist', []);
    return Array.isArray(saved) ? saved as LibraryId[] : [];
}

export function libraryHistory() {
    const saved = accountBridge.library('history') ?? readStorage<unknown[]>('nightframe.history', []);
    return Array.isArray(saved) ? saved : [];
}

export async function setSavedTitle(id: LibraryId, saved: boolean) {
    if (account().session?.profile) await setAccountWatchlist(id, saved);
    else {
        const current = savedTitles().filter(item => item !== id);
        if (!storeValue('nightframe.watchlist', saved ? [id, ...current] : current)) throw new Error('Watchlist could not be saved.');
        window.dispatchEvent(new Event('nightframe:account'));
    }
}

export async function removeContinue(entry: Progress) {
    if (account().session?.profile) {
        await accountApi.hideProgress({identifier: identity(entry.titleId), season: entry.season, episode: entry.number ?? null});
        await refreshAccount(true);
    } else {
        const rows = readStorage<Record<string, Progress>>(progressKey, {});
        const key = entry.titleId + ':' + (entry.episodeId ?? 'movie');
        if (rows[key]) {
            rows[key].hidden = true;
            if (!storeValue(progressKey, rows)) throw new Error('Could not save this change.');
            window.dispatchEvent(new Event('nightframe:account'));
        }
    }
}
