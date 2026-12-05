import {useEffect, useRef, useState} from 'react';
import type {ReactNode} from 'react';
import type {LocalEpisode, PlaybackSource, WatchTitle} from '../../shared/catalog';
import {account} from './account-state';
import {playbackRevision, progressFor, saveProgress} from './viewing-library';

const vidyOrigin = 'https://www.vidy.st';
const nexstreamOrigin = 'https://api.codespecters.com';
const events = ['play', 'pause', 'timeupdate', 'ended'] as const;
type PlaybackEvent = {event: typeof events[number]; currentTime: number; duration: number};
type ExternalPlayback = {origin: string; url: string; parse?: (raw: unknown) => PlaybackEvent | undefined};
const maxRuntime = 86400;

function vidyEvent(data: unknown): PlaybackEvent | undefined {
    if (typeof data !== 'string' || data.length > 4096) return;
    try {
        const value: unknown = JSON.parse(data);
        if (!value || typeof value !== 'object' || Array.isArray(value)) return;
        const {type, event, currentTime, duration} = value as Record<string, unknown>;
        if ((type !== undefined && type !== 'PLAYER_EVENT') ||
            typeof event !== 'string' || !events.includes(event as PlaybackEvent['event']) ||
            typeof duration !== 'number' || !Number.isFinite(duration) || duration <= 0 || duration > maxRuntime ||
            typeof currentTime !== 'number' || !Number.isFinite(currentTime) || currentTime < 0 || currentTime > duration) return;
        if (event === 'ended' && duration - currentTime > 2) return;
        return {event: event as PlaybackEvent['event'], currentTime, duration};
    } catch { return; }
}

function vidyRoute(title: WatchTitle, episode?: LocalEpisode) {
    const id = String(title.id).match(/^(tmdb-movie|tmdb-tv|anilist)-([1-9][0-9]{0,9})$/);
    if (!id) return;
    if (!episode) {
        if (id[1] === 'tmdb-movie') return '/movie/' + id[2];
        if (id[1] === 'anilist') return '/anime/' + id[2] + '/1';
        return;
    }
    const {season, number} = episode;
    if (season == null || number == null || !Number.isInteger(season) || !Number.isInteger(number) ||
        season < 0 || season > 99999 || number < 1 || number > 99999) return;
    if (id[1] === 'tmdb-tv') return `/tv/${id[2]}/${season}/${number}`;
    if (id[1] === 'anilist' && season === 0) return `/anime/${id[2]}/${number}`;
}

const adapters = {
    vidy: {origin: vidyOrigin, route: vidyRoute, parse: vidyEvent},
    nexstream: {origin: nexstreamOrigin, route(title: WatchTitle, episode?: LocalEpisode) {
        const route = vidyRoute(title, episode);
        if (route?.startsWith('/movie/') || route?.startsWith('/tv/')) return '/embed' + route;
    }, parse: undefined},
};

export function externalPlayback(source: PlaybackSource, title: WatchTitle, episode: LocalEpisode | undefined,
                                 autoStart: boolean): ExternalPlayback | undefined {
    if (source.protocol !== 'embed' || !source.external_player || !Object.hasOwn(adapters, source.external_player)) return;
    const adapter = adapters[source.external_player];
    const route = adapter.route(title, episode);
    if (!route || !source.url.startsWith(adapter.origin + '/')) return;
    const url = new URL(source.url);
    if (url.origin !== adapter.origin || url.pathname !== route || url.hash) return;
    if (source.external_player === 'nexstream') {
        const key = url.searchParams.get('apikey');
        if (!key || !/^[A-Za-z0-9_-]{1,256}$/.test(key) || Array.from(url.searchParams).length !== 1) return;
    } else {
        if (source.url !== adapter.origin + route) return;
        const accent = getComputedStyle(document.documentElement).getPropertyValue('--nf-color-gold').trim();
        url.searchParams.set('color', /^#[\da-f]{6}$/i.test(accent) ? accent.slice(1) : 'E2BD7C');
    }
    const saved = progressFor(title, episode);
    if (saved && !saved.completed && saved.position >= 1 && saved.position < Math.min(saved.duration, maxRuntime)) {
        url.searchParams.set('progress', String(Math.floor(saved.position)));
    }
    if (autoStart && source.external_player === 'vidy') url.searchParams.set('autoplay', 'true');
    // Nightframe owns navigation so progress always belongs to the resolved episode.
    return {origin: adapter.origin, url: url.href, parse: adapter.parse};
}

export function ExternalPlayer({playback, title, episode, label, overlay, onDuration, onFinish, onReplay, retry, alternate}: {
    playback: ExternalPlayback; title: WatchTitle; episode?: LocalEpisode; label: string; overlay?: ReactNode;
    onDuration: (seconds: number) => void; onFinish: () => void; onReplay: () => void;
    retry: () => void; alternate?: () => void;
}) {
    const [initial] = useState(playback);
    const frame = useRef<HTMLIFrameElement>(null);
    const owner = useRef(account().session?.profile?.device_key);
    const revision = useRef(playbackRevision(title, episode));
    const [waiting, setWaiting] = useState(false);
    const callbacks = useRef({onDuration, onFinish, onReplay});
    useEffect(() => { callbacks.current = {onDuration, onFinish, onReplay}; }, [onDuration, onFinish, onReplay]);

    useEffect(() => {
        const parse = initial.parse;
        if (!parse) return;
        let last: PlaybackEvent | undefined;
        let persistedAt = -8000;
        let started = false;
        let playing = false;
        let completed = false;
        let timeout: number;
        const watchActivity = () => {
            window.clearTimeout(timeout);
            timeout = window.setTimeout(() => setWaiting(true), 20000);
        };
        watchActivity();
        const persist = () => {
            if (!started || !last) return;
            saveProgress(title, episode, last, completed, owner.current, revision.current);
            persistedAt = performance.now();
        };
        const receive = (message: MessageEvent) => {
            if (message.origin !== initial.origin || !frame.current || message.source !== frame.current.contentWindow) return;
            const observation = parse(message.data);
            if (!observation || (last && Math.abs(observation.duration - last.duration) > 2)) return;
            if (observation.event === 'play') playing = true;
            if (observation.event === 'pause' || observation.event === 'ended') playing = false;
            if (observation.event === 'play' && completed && observation.currentTime < observation.duration - 2) {
                completed = false;
                callbacks.current.onReplay();
            }
            if (completed || !started && observation.event === 'ended') return;
            if (observation.event === 'play' ||
                observation.event === 'timeupdate' && observation.currentTime !== last?.currentTime) {
                setWaiting(false);
                watchActivity();
            }
            if (!started && playing && observation.event === 'timeupdate' && last &&
                observation.currentTime > Math.max(.25, last.currentTime)) {
                started = true;
                callbacks.current.onDuration(observation.duration);
            }
            last = observation;
            if (!started) return;
            if (observation.event === 'ended') completed = true;
            if (completed || observation.event === 'pause') {
                window.clearTimeout(timeout);
                setWaiting(false);
            }
            if (completed || observation.event === 'pause' || performance.now() - persistedAt >= 8000) persist();
            if (completed) callbacks.current.onFinish();
        };
        window.addEventListener('message', receive);
        window.addEventListener('pagehide', persist);
        return () => {
            window.clearTimeout(timeout);
            window.removeEventListener('message', receive);
            window.removeEventListener('pagehide', persist);
            persist();
        };
    }, [initial, title, episode]);

    const permission = ['fullscreen', 'autoplay', 'encrypted-media'].map(feature => feature + ' ' + initial.origin).join('; ');
    return <>
        <div className="nf-player">
            <iframe className="nf-video-embed" ref={frame} src={initial.url} title={label}
                sandbox="allow-scripts allow-same-origin"
                referrerPolicy={initial.origin === nexstreamOrigin ? 'origin' : 'no-referrer'}
                allow={permission} allowFullScreen onError={() => setWaiting(true)} />
            {overlay}
        </div>
        {waiting && <div className="nf-embed-settings">
            <p role="status">The external player hasn’t reported playback activity. Press Play or try again.</p>
            <div className="cinema-actions">
                <button type="button" className="nf-action nf-secondary" onClick={retry}>Retry video</button>
                {alternate && <button type="button" className="nf-action nf-secondary" onClick={alternate}>Use another source</button>}
            </div>
        </div>}
    </>;
}
