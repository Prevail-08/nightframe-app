import {useCallback, useEffect, useRef, useState} from 'react';
import type {ReactNode} from 'react';
import {CatalogError, createCatalogClient} from '../../shared/api';
import type {CatalogTitle, LibraryId, RemoteTitle} from '../../shared/catalog';
import {FrameImage} from './episode-browser';

import {catalogueRegion} from './account-state';

const api = createCatalogClient('', fetch, catalogueRegion);
const kinds = {movie: 'Movie', tv: 'Series', anime: 'Anime', cartoon: 'Animation'};
const releaseLabels = {new_episode: 'New episode', new_season: 'New season',
    recently_released: 'Recently released', coming_soon: 'Coming soon'};
const emptyTitles: RemoteTitle[] = [];
const dateFormat = new Intl.DateTimeFormat('en', {month: 'short', day: 'numeric', timeZone: 'UTC'});

function dateLabel(value?: string | null) {
    const date = value && /^\d{4}-\d{2}-\d{2}$/.test(value) ? new Date(value) : null;
    return date && Number.isFinite(date.getTime()) ? dateFormat.format(date) : '';
}

function runtimeLabel(seconds: number | null) {
    return seconds ? Math.floor(seconds / 60) + 'm ' + (seconds % 60) + 's' : '';
}

export function LandscapeCard({title, saved, href, progress, episode, showEdition}: {
    title: CatalogTitle; saved?: boolean; href?: string; progress?: {position: number; duration: number}; episode?: string; showEdition?: boolean;
}) {
    const remote = 'provider' in title;
    const event = remote ? title.release_event : null;
    const release = dateLabel(event?.date ?? (remote && title.availability.release === 'upcoming' ? title.release_date : null));
    const badge = event ? releaseLabels[event.kind] : release ? releaseLabels.coming_soon : null;
    const position = event?.season ? 'S' + event.season + (event.episode ? ' E' + event.episode : '') : '';
    const edition = !remote && showEdition ? title.edition : undefined;
    const kind = edition?.label ?? (remote ? kinds[title.kind] : title.category);
    const runtime = edition ? runtimeLabel(edition.runtime_seconds) : '';
    const year = remote ? title.release_date?.slice(0, 4) : title.year;
    const backdrop = remote ? title.backdrop_url : null;
    return <a className="nf-collection-card" href={href ?? '/title/' + title.id}>
        <div className={'nf-collection-image' + (backdrop ? '' : ' nf-portrait-fallback')}>
            <FrameImage src={backdrop} fallback={title.poster_url} eager={Boolean(showEdition)} />
            {remote && title.logo_url && <span className="nf-collection-logo"><FrameImage src={title.logo_url} /></span>}
            {badge && <span className="nf-release-badge">{badge}</span>}
            {saved && <span className="cinema-saved" aria-label="In watchlist">✓</span>}
            {progress && <progress aria-label={'Viewing progress for ' + title.name} value={progress.position} max={progress.duration} />}
        </div>
        <h3>{title.name}</h3>
        <p>{[title.rating && title.rating > 0 ? '★ ' + title.rating.toFixed(1) : '', year, kind, runtime, position, release, episode]
            .filter(Boolean).join(' · ')}</p>
    </a>;
}

export function CollectionRail({label, children}: {label: string; children: ReactNode}) {
    const rail = useRef<HTMLDivElement>(null);
    const [edges, setEdges] = useState({start: true, end: true});
    const update = useCallback(() => {
        const track = rail.current;
        if (!track) return;
        const start = track.scrollLeft <= 6;
        const end = track.scrollLeft + track.clientWidth >= track.scrollWidth - 3;
        setEdges(previous => previous.start === start && previous.end === end ? previous : {start, end});
    }, []);
    useEffect(() => {
        const track = rail.current;
        if (!track) return;
        const observer = new ResizeObserver(update);
        observer.observe(track);
        update();
        return () => observer.disconnect();
    }, [children, update]);
    function move(direction: number) {
        const track = rail.current;
        if (!track) return;
        const step = track.clientWidth * .91;
        track.scrollBy({left: direction * step, behavior: matchMedia('(prefers-reduced-motion: reduce)').matches ? 'instant' : 'smooth'});
    }
    return <div className="nf-collection-rail" data-start={edges.start} data-end={edges.end}>
        <div className="nf-collection-track" role="group" aria-label={label} ref={rail} onScroll={update}
            onKeyDown={event => {
                if (event.key !== 'ArrowLeft' && event.key !== 'ArrowRight') return;
                const links = [...event.currentTarget.querySelectorAll('a')];
                const direction = event.key === 'ArrowLeft' ? -1 : 1;
                const next = links[links.indexOf(event.target as HTMLAnchorElement) + direction];
                if (next) { event.preventDefault(); next.focus(); }
            }}>{children}</div>
        <button type="button" className="nf-rail-arrow nf-rail-prev" aria-label={'Previous in ' + label}
            disabled={edges.start} onClick={() => move(-1)}>‹</button>
        <button type="button" className="nf-rail-arrow nf-rail-next" aria-label={'Next in ' + label}
            disabled={edges.end} onClick={() => move(1)}>›</button>
    </div>;
}

function useNearScreen() {
    const node = useRef<HTMLElement>(null);
    const [ready, setReady] = useState(false);
    useEffect(() => {
        const element = node.current;
        if (!element) return;
        const observer = new IntersectionObserver(([entry]) => {
            if (entry.isIntersecting) { setReady(true); observer.disconnect(); }
        }, {rootMargin: '450px'});
        observer.observe(element);
        return () => observer.disconnect();
    }, []);
    return [node, ready] as const;
}

function note(error: unknown) {
    if (error instanceof CatalogError && error.issue?.code === 'not_configured') return 'Add a TMDB credential to load this collection.';
    if (error instanceof CatalogError && error.issue?.code === 'rate_limited') return 'The provider is temporarily rate limited.';
    return 'This collection is temporarily unavailable.';
}

function useResource<T>(ready: boolean, load: (signal: AbortSignal) => Promise<T>) {
    const [state, setState] = useState<{data?: T; error?: string}>({});
    useEffect(() => {
        if (!ready) return;
        const request = new AbortController();
        setState({});
        load(request.signal).then(data => {
            if (!request.signal.aborted) setState({data});
        }).catch(error => {
            if (!request.signal.aborted) setState({error: note(error)});
        });
        return () => request.abort();
    }, [ready, load]);
    return state;
}

type RowState = {items: RemoteTitle[]; pending: boolean; message?: string};

function ShelfContent({label, state, saved}: {label: string; state: RowState; saved: LibraryId[]}) {
    return state.items.length ? <CollectionRail label={label}>
        {state.items.slice(0, 16).map(item => <LandscapeCard key={item.id} title={item} saved={saved.includes(item.id)} />)}
    </CollectionRail> : <p className="cinema-state" role="status">
        {state.pending ? 'Loading…' : state.message ?? 'No matching titles in this collection.'}</p>;
}

const loadCurrent = (signal: AbortSignal) => api.collection('current-tv', undefined, signal);
const loadRecent = (signal: AbortSignal) => api.collection('recent', undefined, signal);
const loadAnime = (signal: AbortSignal) => api.feed({kind: 'anime', mode: 'trending'}, signal);
const loadTop = (signal: AbortSignal) => api.feed({kind: 'movie', mode: 'top'}, signal);

function DeferredCollection({label, load, href, saved}: {label: string; load: typeof loadRecent; href?: string; saved: LibraryId[]}) {
    const [marker, ready] = useNearScreen();
    const {data, error} = useResource(ready, load);
    return <section className="cinema-section nf-collection-section" ref={marker}>
        <div className="cinema-section-heading"><h2>{label}</h2>{href && <a href={href}>View all</a>}</div>
        <ShelfContent label={label} state={{items: data?.items ?? emptyTitles, pending: !data && !error, message: error}} saved={saved} />
    </section>;
}

function PlatformShelf({platform, label, saved}: {platform: string; label: string; saved: LibraryId[]}) {
    const load = useCallback((signal: AbortSignal) => api.collection('platform', platform, signal), [platform]);
    const {data, error} = useResource(true, load);
    return <ShelfContent label={label} saved={saved} state={{items: data?.items ?? emptyTitles,
        pending: !data && !error, message: error}} />;
}

function PlatformCollection({saved}: {saved: LibraryId[]}) {
    const label = 'Browse by Streaming Platform';
    const [marker, ready] = useNearScreen();
    const platforms = useResource(ready, api.platforms);
    const [selected, select] = useState('');
    const key = selected || platforms.data?.items[0]?.key;
    const region = platforms.data?.region;
    return <section className="cinema-section nf-collection-section" ref={marker}>
        <div className="cinema-section-heading"><h2>{label}</h2>{region && <span className="nf-platform-region">{region}</span>}</div>
        {platforms.data && <div className="nf-platform-options" role="group" aria-label="Streaming platforms">
            {platforms.data.items.map(platform => <button type="button" key={platform.key} aria-pressed={key === platform.key}
                onClick={() => select(platform.key)}><FrameImage src={platform.logo_url} /><span>{platform.name}</span></button>)}
        </div>}
        {key ? <PlatformShelf key={key} platform={key} label={label} saved={saved} /> :
            <ShelfContent label={label} saved={saved} state={{items: emptyTitles, pending: !platforms.data && !platforms.error,
                message: platforms.error ?? 'No supported platforms in this region.'}} />}
        {region && <p className="nf-platform-credit">Regional subscription listings provided by <a href="https://www.justwatch.com/">JustWatch</a> via TMDB.</p>}
    </section>;
}

function Genres({trending}: {trending: RemoteTitle[]}) {
    const [marker, ready] = useNearScreen();
    const {data, error} = useResource(ready, api.genres);
    const ids = trending.flatMap(title => title.genre_ids ?? []);
    const counts = new Map<number, number>();
    for (const id of ids) counts.set(id, (counts.get(id) ?? 0) + 1);
    const common = [28, 35, 18, 878, 53, 16];
    const genres = [...(data?.items ?? [])]
        .filter(genre => counts.has(genre.id) || common.includes(genre.id))
        .sort((a, b) => (counts.get(b.id) ?? 0) - (counts.get(a.id) ?? 0)).slice(0, 8);
    const used = new Set<string>();
    return <section className="cinema-section nf-collection-section nf-genres" ref={marker}>
        <div className="cinema-section-heading"><h2>Popular Genres</h2><a href="/?kind=movie">View all</a></div>
        {genres.length ? <CollectionRail label="Popular Genres">{genres.map(genre => {
            const art = trending.find(title => title.genre_ids?.includes(genre.id) && title.backdrop_url && !used.has(title.id));
            if (art) used.add(art.id);
            return <a className="nf-genre-card" key={genre.id} href={'/?kind=movie&mode=popular&genre_id=' + genre.id}>
                <FrameImage src={art?.backdrop_url} /><span>{genre.name}</span>
            </a>;
        })}</CollectionRail> : <p className="cinema-state" role="status">{error ?? (data ? 'No genres listed.' : 'Loading…')}</p>}
    </section>;
}

export function CatalogCollections({movies, series, saved}: {movies: RowState; series: RowState; saved: LibraryId[]}) {
    const [marker, ready] = useNearScreen();
    const current = useResource(ready, loadCurrent);
    const featured = new Set(current.data?.items.map(title => title.id) ?? []);
    const tv = series.items.filter(title => !featured.has(title.id)).slice(0, 10);
    const weekly = [...tv.slice(0, 5), ...movies.items.slice(10, 16), ...tv.slice(5)];
    return <>
        <section className="cinema-section nf-collection-section" ref={marker}>
            <div className="cinema-section-heading"><h2>Current &amp; Upcoming TV Shows</h2><a href="/?schedule=tv">Schedule</a></div>
            <ShelfContent label="Current & Upcoming TV Shows" saved={saved}
                state={{items: current.data?.items ?? emptyTitles, pending: !current.data && !current.error, message: current.error}} />
        </section>
        <section className="cinema-section nf-collection-section">
            <div className="cinema-section-heading"><h2>Trending This Week</h2><a href="/?kind=tv&mode=trending">View all</a></div>
            <ShelfContent label="Trending This Week" saved={saved} state={{items: weekly, pending: series.pending || movies.pending,
                message: series.message ?? movies.message}} />
        </section>
        <PlatformCollection saved={saved} />
        <DeferredCollection label="Recently Released" load={loadRecent} saved={saved} />
        <DeferredCollection label="Trending Anime" load={loadAnime} href="/?kind=anime&mode=trending" saved={saved} />
        <DeferredCollection label="Top Rated" load={loadTop} href="/?kind=movie&mode=top" saved={saved} />
        <Genres trending={movies.items} />
    </>;
}
