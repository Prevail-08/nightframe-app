import {useEffect, useRef, useState} from 'react';
import {createCatalogClient} from '../../shared/api';
import type {CatalogTitle, Episode, LocalEpisode, RemoteTitle, WatchTitle} from '../../shared/catalog';
import {SynopsisPreview} from './synopsis';
import {progressFor, readStorage, remoteWatchLink, storeValue, watchTitleLink} from './viewing-library';

import {catalogueRegion} from './account-state';

const api = createCatalogClient('', fetch, catalogueRegion);
const pageSize = 50;

export function FrameImage({src, fallback, fallbackAlt = '', alt = '', eager = false}: {
    src?: string | null; fallback?: string | null; fallbackAlt?: string; alt?: string; eager?: boolean;
}) {
    const [failed, setFailed] = useState<string[]>([]);
    const image = [src, fallback].find((url): url is string => !!url && !failed.includes(url));
    return image ? <img key={image} src={image} alt={image === fallback ? fallbackAlt : alt}
        loading={eager ? 'eager' : 'lazy'} decoding="async" onError={() => setFailed(values => [...values, image])} /> : null;
}

export function episodeName(episode: Episode) {
    return episode.name || (episode.number == null ? 'Special episode' : 'Episode ' + episode.number);
}

export function episodePosition(episode: Episode) {
    return [episode.season == null || episode.season === 0 ? '' : 'Season ' + episode.season,
        episode.number == null ? '' : 'Episode ' + episode.number].filter(Boolean).join(' · ');
}

function animeIndex(title: RemoteTitle): Episode[] {
    // AniList provides an episode count for completed anime and the next scheduled number for running anime.
    // A numbered entry is a label. IDs, titles, durations and dates remain absent unless supplied.
    const next = title.next_episode;
    const count = title.availability.release === 'completed' ? title.episode_count ?? 0
        : next?.number && title.availability.release === 'airing' ? next.number - 1 : 0;
    const episodes = Array.from({length: Math.max(0, count)}, (_, index): Episode => ({
        id: null, provider: 'anilist', season: null, number: index + 1, name: null,
    }));
    if (next) {
        const position = episodes.findIndex(episode => episode.number === next.number);
        if (position === -1) episodes.push(next);
        else episodes[position] = next;
    }
    return episodes;
}

function mediaSeasonOptions(title: CatalogTitle | WatchTitle) {
    if ('provider' in title) return title.seasons.filter(season => season.number != null);
    const seasons = [...new Set(title.episodes.map(episode => episode.season))].filter((number): number is number => number !== null);
    if (typeof title.id === 'string' && seasons.length === 1 && seasons[0] === 0) return [];
    return seasons.map(number => ({number, name: 'Season ' + number}));
}

function isLocalEpisode(episode: Episode): episode is LocalEpisode {
    return 'source' in episode && 'stream_state' in episode;
}

function dateLabel(value: string) {
    return value.slice(0, 10);
}

function upcoming(episode: Episode) {
    const airs = episode.airs_at;
    if (!airs) return false;
    if (airs.length > 10) return Date.parse(airs) > Date.now();
    const now = new Date();
    const today = [now.getFullYear(), String(now.getMonth() + 1).padStart(2, '0'),
        String(now.getDate()).padStart(2, '0')].join('-');
    return airs > today;
}

function activeRange(title: CatalogTitle | WatchTitle, current?: LocalEpisode) {
    if (!current || 'provider' in title) return 0;
    const index = title.episodes.filter(episode => episode.season === current.season).findIndex(episode => episode.id === current.id);
    return Math.max(0, Math.floor(index / pageSize));
}

export function EpisodeBrowser({title, current, autoNext, setAutoNext, selectEpisode, rail = false}: {
    title: CatalogTitle | WatchTitle; current?: LocalEpisode; autoNext?: boolean; setAutoNext?: (value: boolean) => void;
    selectEpisode?: (id: number) => void; rail?: boolean;
}) {
    const options = mediaSeasonOptions(title);
    const [season, setSeason] = useState<number | undefined>(() => current?.season ??
        options.find(option => option.number === 1)?.number ?? options[0]?.number);
    const [loaded, setLoaded] = useState<Episode[]>([]);
    const [loading, setLoading] = useState(false);
    const [error, setError] = useState(false);
    const [search, setSearch] = useState('');
    const [range, setRange] = useState(() => activeRange(title, current));
    const [layout, setLayout] = useState(() => rail && readStorage<string>('nightframe.episode-layout', '') === 'grid' ? 'grid' : 'list');
    const [, updateProgress] = useState(0);
    const list = useRef<HTMLDivElement>(null);
    const [refresh, retry] = useState(0);

    useEffect(() => {
        if (!('provider' in title) || season === undefined) return;
        const request = new AbortController();
        setLoading(true);
        setError(false);
        api.season(title.id, season, request.signal).then(({items}) => {
            if (!request.signal.aborted) setLoaded(items);
        }).catch(() => {
            if (!request.signal.aborted) { setError(true); setLoaded([]); }
        }).finally(() => { if (!request.signal.aborted) setLoading(false); });
        return () => request.abort();
    }, [title, season, refresh]);

    const entries = !('provider' in title) ? title.episodes.filter(episode => season === undefined || episode.season === season)
        : season !== undefined ? loaded : title.provider === 'anilist' ? animeIndex(title) : title.episodes;
    const term = search.trim().replace(/^episode\s*/i, '').toLowerCase();
    const filtered = term ? entries.filter(episode => String(episode.number) === term ||
        (episode.name ?? '').toLowerCase().includes(term)) : entries;
    const visible = filtered.slice(range * pageSize, (range + 1) * pageSize);
    useEffect(() => { list.current?.scrollTo({top: 0}); }, [range, season, search]);
    useEffect(() => {
        if (!rail) return;
        const update = () => updateProgress(value => value + 1);
        window.addEventListener('nightframe:progress', update);
        return () => window.removeEventListener('nightframe:progress', update);
    }, [rail]);
    useEffect(() => {
        if (!rail || !current) return;
        setSeason(current.season ?? undefined);
        setRange(activeRange(title, current));
        setSearch('');
    }, [rail, title, current]);
    useEffect(() => {
        if (!rail || !current || !list.current) return;
        const selected = list.current.querySelector('[aria-current=true]');
        if (!selected) return;
        const frame = list.current.getBoundingClientRect();
        const row = selected.getBoundingClientRect();
        if (row.top < frame.top || row.bottom > frame.bottom) list.current.scrollTop += row.top - frame.top;
    }, [rail, current, season, range, search, layout]);

    return <section className={'nf-episode-browser' + (rail ? ' nf-episode-rail' : '')} aria-label="Episodes">
        <header className="nf-episode-heading">
            <div><h2>Episodes</h2><p>{title.name}</p></div>
            {setAutoNext && <label className="nf-toggle"><input type="checkbox" checked={autoNext}
                onChange={event => setAutoNext(event.target.checked)} /> Auto next</label>}
        </header>
        {rail && <div className="nf-episode-display">
            {current?.number != null && <span className="nf-episode-current">Episode {current.number}</span>}
            <div role="group" aria-label="Episode layout">
                {(['list', 'grid'] as const).map(mode => <button type="button" key={mode} aria-pressed={layout === mode}
                    onClick={() => { setLayout(mode); storeValue('nightframe.episode-layout', mode); }}>
                    {mode === 'list' ? 'List' : 'Grid'}</button>)}
            </div>
        </div>}
        <div className="nf-episode-filters">
            {!!options.length && <label>Season
                <select aria-label="Season" value={season ?? ''} onChange={event => {
                    setSeason(Number(event.target.value)); setRange(0); setSearch('');
                    if ('provider' in title) { setLoaded([]); setLoading(true); }
                }}>
                    {options.map(option => <option key={option.number} value={option.number}>{option.name ?? 'Season ' + option.number}</option>)}
                </select>
            </label>}
            <label>Find an episode
                <input type="search" aria-label="Find an episode" placeholder="Number or title" value={search}
                    onChange={event => { setSearch(event.target.value); setRange(0); }} />
            </label>
            {filtered.length > pageSize && <label>Episode range
                <select aria-label="Episode range" value={range} onChange={event => setRange(Number(event.target.value))}>
                    {Array.from({length: Math.ceil(filtered.length / pageSize)}, (_, page) => {
                        const first = filtered[page * pageSize]?.number ?? page * pageSize + 1;
                        const last = filtered[Math.min((page + 1) * pageSize, filtered.length) - 1]?.number
                            ?? Math.min((page + 1) * pageSize, filtered.length);
                        return <option key={page} value={page}>{first}–{last}</option>;
                    })}
                </select></label>}
            <span className="nf-episode-count" aria-live="polite">
                {loading ? 'Loading episodes…' : filtered.length + (filtered.length === 1 ? ' episode' : ' episodes')}
            </span>
        </div>
        <div className="nf-episode-list" data-layout={layout} ref={list} aria-busy={loading}>
            {error ? <p role="status">Episodes could not be loaded. <button type="button" className="nf-inline" onClick={() => retry(value => value + 1)}>Retry</button></p>
                : !loading && visible.length === 0 ? <p role="status">{term ? 'No episodes match your search.' : 'No episodes are listed.'}</p> : null}
            {!loading && visible.map(episode => {
                const selected = current && episode.id === current.id;
                const local = !('provider' in title) && isLocalEpisode(episode);
                const progress = local && !('provider' in title) && isLocalEpisode(episode) ? progressFor(title, episode) : undefined;
                const future = upcoming(episode);
                const available = local && isLocalEpisode(episode) && episode.stream_state === 'available' && !future;
                const remoteLink = 'provider' in title && !future && (episode.playback_url ||
                    (episode.number != null && title.playable_episodes?.some(item => item.episode === episode.number && item.season === (episode.season ?? 0))
                        ? remoteWatchLink(title.playback_identifier ?? title.id, episode.season ?? 0, episode.number) : undefined));
                if (rail) {
                    const id = episode.id;
                    const name = episodeName(episode);
                    const content = <>
                        <span className="nf-rail-episode-number">{episode.number ?? '—'}</span>
                        <span className="nf-rail-episode-name">{name}</span>
                        {selected ? <span className="nf-rail-indicator" aria-label="Current episode">▶</span>
                            : future ? <span className="nf-rail-indicator">Upcoming</span> : null}
                    </>;
                    return <article className="nf-rail-episode" key={id ?? 'number-' + episode.number}
                        aria-current={selected ? 'true' : undefined}>
                        {available && id !== null && !selected && selectEpisode ?
                            <button type="button" className="nf-rail-episode-body" aria-label={'Play ' + name}
                                title={name} onClick={() => selectEpisode(id)}>{content}</button> :
                            <div className="nf-rail-episode-body" title={name}>{content}</div>}
                        {progress && <progress aria-label={'Viewing progress for ' + name} value={progress.position} max={progress.duration} />}
                    </article>;
                }
                const artwork = ('provider' in title ? title.backdrop_url : '') || title.poster_url;
                return <article className="nf-episode-row" key={episode.id ?? 'number-' + episode.number}
                    aria-current={selected ? 'true' : undefined}>
                    <span className="nf-episode-number">{episode.number ?? '—'}</span>
                    <div className="nf-episode-thumb">
                        <FrameImage src={episode.still_url} fallback={artwork} fallbackAlt="Series artwork" />
                        {progress && <progress aria-label={'Viewing progress for ' + episodeName(episode)}
                            value={progress.position} max={progress.duration} />}
                    </div>
                    <div className="nf-episode-copy">
                        <h3 title={episodeName(episode)}>{episodeName(episode)}</h3>
                        <p className="nf-meta">{[episode.name || episode.season !== null ? episodePosition(episode) : '',
                            episode.runtime ? episode.runtime + ' min' : '',
                            episode.airs_at ? dateLabel(episode.airs_at) : ''].filter(Boolean).join(' · ')}</p>
                        <SynopsisPreview item={episode} name={episodeName(episode)} className="nf-episode-description" episode />
                    </div>
                    <div className="nf-episode-action">
                        {selected ? <span>Current episode</span> : future ? <span>Upcoming</span> : remoteLink ?
                            <a className="nf-action nf-secondary" href={remoteLink} aria-label={'Play ' + episodeName(episode)}>Play</a>
                            : available && !('provider' in title) && isLocalEpisode(episode) ?
                            <a className="nf-action nf-secondary" href={watchTitleLink(title, episode)}
                                aria-label={'Play ' + episodeName(episode)}>
                                {progress && !progress.completed ? 'Resume' : 'Play'}
                            </a> : progress?.completed ? <span>Watched</span> : null}
                    </div>
                </article>;
            })}
        </div>
    </section>;
}
