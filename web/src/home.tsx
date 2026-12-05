import {useEffect, useId, useRef, useState} from 'react';
import type {KeyboardEvent} from 'react';
import {createRoot} from 'react-dom/client';
import {CatalogError, createCatalogClient} from '../../shared/api';
import type {CatalogTitle, FeedQuery, LibraryId, LocalTitle, RemoteId, RemoteTitle} from '../../shared/catalog';
import {CinematicCarousel, PreparedImage} from './carousel';
import {CatalogCollections, CollectionRail, LandscapeCard} from './home-collections';
import {synopsisText} from './synopsis';
import {catalogueRegion} from './account-state';
import {continueEntry, libraryHistory, playableAction, remoteContinueEntry, savedTitles, setSavedTitle, useLibraryRefresh, watchLink} from './viewing-library';
export {mountTitle, mountWatch} from './viewing';
export {mountDownloads} from './downloads';
export {connectAccount, accountBridge} from './account-state';
export {mountAccount, mountProfile, mountContinue} from './account-ui';

type FeedState = {items: RemoteTitle[]; pending: boolean; message?: string};

const api = createCatalogClient('', fetch, catalogueRegion);
const labels = {movie: 'Movie', tv: 'Series', anime: 'Anime', cartoon: 'Animation'};
const emptyFeed: FeedState = {items: [], pending: true};
const browse = (query: object) => '/?' + new URLSearchParams(Object.entries(query));
const details = (id: LibraryId) => '/title/' + id;
const isRemote = (title: CatalogTitle): title is RemoteTitle => 'provider' in title;
const typeLabel = (title: CatalogTitle) => isRemote(title) ? labels[title.kind] : title.category;
const year = (title: CatalogTitle) => isRemote(title) ? title.release_date?.slice(0, 4) : title.year;
const loadFeaturedDetail = (title: RemoteTitle, signal: AbortSignal) => api.title(title.id, signal);

function validRemoteId(value: unknown): value is RemoteId {
    return typeof value === 'string' && /^(tmdb-(?:movie|tv)|anilist|tvmaze)-[1-9][0-9]{0,9}$/.test(value);
}

function providerMessage(error: unknown) {
    if (error instanceof CatalogError) {
        if (error.issue?.code === 'not_configured') return 'Add your local TMDB credential to load this row.';
        if (error.issue?.code === 'invalid_credentials') return 'TMDB rejected the configured credential.';
        if (error.issue?.code === 'rate_limited') return 'The provider is temporarily rate limited.';
    }
    return 'This row is temporarily unavailable.';
}

function useFeed(query: FeedQuery, enabled = true) {
    const [state, setState] = useState<FeedState>(emptyFeed);
    useEffect(() => {
        if (!enabled) return;
        const request = new AbortController();
        const timeout = setTimeout(() => {
            request.abort();
            setState({items: [], pending: false, message: 'This row is temporarily unavailable.'});
        }, 8000);
        api.feed(query, request.signal).then(page => {
            setState({items: page.items, pending: false});
        }).catch(error => {
            if (!request.signal.aborted) setState({items: [], pending: false, message: providerMessage(error)});
        }).finally(() => clearTimeout(timeout));
        return () => {
            clearTimeout(timeout);
            request.abort();
        };
    }, [enabled, query]);
    return state;
}

function useTitle(title: CatalogTitle) {
    const initial = title;
    const key = isRemote(title) ? title.id : null;
    const [loaded, setLoaded] = useState<RemoteTitle>();
    useEffect(() => {
        if (!key) return;
        const request = new AbortController();
        api.title(key, request.signal).then(setLoaded).catch(() => {});
        return () => request.abort();
    }, [key]);
    return loaded?.id === initial.id ? loaded : initial;
}

function Artwork({source, mode, eager = false}: {source?: string | null; mode: 'backdrop' | 'poster'; eager?: boolean}) {
    const [failed, setFailed] = useState<string>();
    const resizing = source?.startsWith('https://image.tmdb.org/t/p/');
    const sizes = mode === 'poster' ? [185, 342, 500] : [780, 1280];
    return <div className={'cinema-art ' + mode}>
        {source && failed !== source ? <img alt="" src={source} loading={eager ? 'eager' : 'lazy'}
            fetchPriority={eager ? 'high' : 'auto'} decoding="async" onError={() => setFailed(source)}
            srcSet={resizing ? sizes.map(size => source.replace(/\/w\d+\//, '/w' + size + '/') + ' ' + size + 'w').join(', ') : undefined}
            sizes={mode === 'poster' ? '(max-width: 600px) 32vw, 185px' : eager ? '100vw' : '(max-width: 650px) 100vw, 60vw'} />
            : mode === 'poster' ? <span>Artwork unavailable</span> : null}
    </div>;
}

function titleImage(title: CatalogTitle, backdrop: boolean) {
    return isRemote(title) && backdrop ? title.backdrop_url || title.poster_url : title.poster_url;
}

function TitleName({title}: {title: CatalogTitle}) {
    const [failed, setFailed] = useState<string>();
    const logo = isRemote(title) ? title.logo_url : null;
    return <>
        {logo && failed !== logo
            ? <img className="cinema-title-logo" src={logo} alt={title.name} onError={() => setFailed(logo)} />
            : title.name}
    </>;
}

function MediaCard({title, href, saved}: {title: CatalogTitle; href?: string; saved: boolean}) {
    return <a className="cinema-card" href={href ?? details(title.id)}>
        <Artwork source={titleImage(title, false)} mode="poster" />
        {saved && <span className="cinema-saved" aria-label="In watchlist" title="In watchlist">✓</span>}
        <h3>{title.name}</h3>
        <p>{[year(title), typeLabel(title), title.rating && title.rating > 0 ? '★ ' + title.rating.toFixed(1) : null]
            .filter(Boolean).join(' · ')}</p>
    </a>;
}

function Actions({title, saved, toggle, trailer}: {
    title: CatalogTitle; saved: boolean; toggle: (id: LibraryId) => void; trailer: (title: RemoteTitle) => void;
}) {
    const action = playableAction(title);
    const trailerPrimary = isRemote(title) && title.availability.release === 'upcoming' && title.trailer_url;
    return <div className="cinema-actions">
        {action && <a className="nf-action nf-primary" href={action.href}>▶&nbsp; {action.label}</a>}
        {trailerPrimary && <button className="nf-action nf-primary" onClick={() => trailer(title)}>▶&nbsp; Watch trailer</button>}
        <a className={'nf-action ' + (action || trailerPrimary ? 'nf-secondary' : 'nf-primary')}
            href={details(title.id)}>More info</a>
        <button className="nf-action nf-save" aria-pressed={saved} onClick={() => toggle(title.id)}>
            {saved ? '✓ Saved' : '+ Watchlist'}
        </button>
    </div>;
}

function Hero({items, saved, toggle, trailer, suspended}: {
    items: CatalogTitle[]; saved: LibraryId[]; toggle: (id: LibraryId) => void; trailer: (title: RemoteTitle) => void;
    suspended: boolean;
}) {
    return <CinematicCarousel items={items} loadDetail={loadFeaturedDetail} suspended={suspended} renderContent={({title, logo}) => {
        const genres = title.genres.map(value => typeof value === 'string' ? value : value.name);
        const synopsis = synopsisText(title);
        return <div className="cinema-hero-copy">
            <h1>{logo ? <PreparedImage image={logo} /> : title.name}</h1>
            <p className="cinema-meta">{[year(title), typeLabel(title), ...genres.slice(0, 2)].filter(Boolean).join(' · ')}</p>
            {synopsis && <p className="cinema-synopsis nf-synopsis-limit">{synopsis}</p>}
            <Actions title={title} saved={saved.includes(title.id)} toggle={toggle} trailer={trailer} />
        </div>;
    }} />;
}

function RankingHeading({label, source}: {label: string; source: string}) {
    const tooltipId = useId();
    const container = useRef<HTMLDivElement>(null);
    const [visible, setVisible] = useState(false);

    useEffect(() => {
        if (!visible) return;
        const dismissOnEscape = (event: globalThis.KeyboardEvent) => {
            if (event.key === 'Escape') setVisible(false);
        };
        const dismissOutside = (event: PointerEvent) => {
            if (!container.current?.contains(event.target as Node)) setVisible(false);
        };
        document.addEventListener('keydown', dismissOnEscape);
        document.addEventListener('pointerdown', dismissOutside);
        return () => {
            document.removeEventListener('keydown', dismissOnEscape);
            document.removeEventListener('pointerdown', dismissOutside);
        };
    }, [visible]);

    return <div className="ranking-heading" ref={container}
        onPointerLeave={event => {
            if (event.pointerType === 'mouse' && !event.currentTarget.contains(document.activeElement)) setVisible(false);
        }}>
        <h2>Top 10 {label} on Nightframe</h2>
        <button type="button" className="ranking-source-button" aria-label="Ranking data source" aria-describedby={tooltipId}
            onFocus={() => setVisible(true)} onBlur={() => setVisible(false)}
            onPointerEnter={event => { if (event.pointerType === 'mouse') setVisible(true); }}
            onClick={() => setVisible(true)}>
            <span aria-hidden="true">i</span>
        </button>
        <div className="ranking-source-tooltip" id={tooltipId} role="tooltip" hidden={!visible}>
            These rankings use {source} and are independent of Nightframe viewing activity.
        </div>
    </div>;
}

function Ranking({items, label, source, href, saved, toggle, trailer}: {
    items: RemoteTitle[]; label: string; source: string; href: string; saved: LibraryId[];
    toggle: (id: LibraryId) => void; trailer: (title: RemoteTitle) => void;
}) {
    const [selected, setSelected] = useState(0);
    const region = useRef<HTMLDivElement>(null);
    const title = useTitle(items[selected] ?? items[0]);
    const synopsis = synopsisText(title);
    function keys(event: KeyboardEvent<HTMLDivElement>) {
        if (!['ArrowLeft', 'ArrowRight', 'Home', 'End'].includes(event.key)) return;
        const current = Array.from(region.current?.querySelectorAll('button') ?? []);
        const from = current.indexOf(event.target as HTMLButtonElement);
        if (from < 0) return;
        event.preventDefault();
        const next = event.key === 'Home' ? 0 : event.key === 'End' ? items.length - 1 :
            (from + (event.key === 'ArrowLeft' ? -1 : 1) + items.length) % items.length;
        setSelected(next);
        current[next]?.focus();
    }
    return <section className="cinema-section cinema-ranking">
        <div className="cinema-section-heading">
            <RankingHeading label={label} source={source} /><a href={href}>View all</a>
        </div>
        <div className="cinema-rank-layout">
            <div className="cinema-rank-stage" key={title.id}>
                <Artwork source={titleImage(title, true)} mode="backdrop" />
                <div className="cinema-rank-copy">
                    <p className="cinema-meta">{String(selected + 1).padStart(2, '0')} · {typeLabel(title)}</p>
                    <h3><TitleName title={title} /></h3>
                    {isRemote(title) && title.cast.length > 0 && <p className="cinema-cast">
                        {title.cast.slice(0, 3).map(person => person.name).join(', ')}
                    </p>}
                    {synopsis && <p className="cinema-synopsis nf-synopsis-limit">{synopsis}</p>}
                    <Actions title={title} saved={saved.includes(title.id)} toggle={toggle} trailer={trailer} />
                </div>
            </div>
            <div className="cinema-rank-strip" ref={region} aria-label="Ranked titles" onKeyDown={keys}>
                {items.map((item, index) => <button type="button" className="cinema-rank-choice" key={item.id}
                    aria-pressed={index === selected} onClick={() => setSelected(index)}>
                    <Artwork source={titleImage(item, false)} mode="poster" />
                    <span className="cinema-rank-index">{String(index + 1).padStart(2, '0')}</span>
                    <span>{item.name}</span>
                </button>)}
            </div>
        </div>
    </section>;
}

function PersonalShelves({titles, saved}: {titles: LocalTitle[]; saved: LibraryId[]}) {
    const [remote, setRemote] = useState<RemoteTitle[]>([]);
    const [watchedRemote, setWatchedRemote] = useState<RemoteTitle[]>([]);
    const savedRemoteIds = saved.filter(validRemoteId).slice(0, 5).join(',');
    const watchedIds = libraryHistory().flatMap(entry => entry && typeof entry === 'object' && 'id' in entry && validRemoteId(entry.id)
        ? [entry.id] : []).slice(0, 8).join(',');
    useEffect(() => {
        const request = new AbortController();
        Promise.allSettled(savedRemoteIds.split(',').filter(Boolean).map(id => api.title(id as RemoteId, request.signal))).then(results => {
            if (!request.signal.aborted) setRemote(results.flatMap(result => result.status === 'fulfilled' ? [result.value] : []));
        });
        return () => request.abort();
    }, [savedRemoteIds]);
    useEffect(() => {
        const request = new AbortController();
        const ids = watchedIds.split(',').filter(Boolean) as RemoteId[];
        Promise.allSettled(ids.map(id => api.title(id, request.signal))).then(results => {
            if (!request.signal.aborted) setWatchedRemote(results.flatMap(result => result.status === 'fulfilled' ? [result.value] : []));
        });
        return () => request.abort();
    }, [watchedIds]);
    const recent = titles.flatMap(title => continueEntry(title) ?? [])
        .sort((a, b) => b.entry.watchedAt - a.entry.watchedAt).slice(0, 8);
    const watching = [...recent.map(({title, episode, entry}) => ({title: title as CatalogTitle, entry,
        href: watchLink(title.id, episode?.id), episode: episode?.name ?? undefined})),
    ...watchedRemote.flatMap(title => {
        const entry = remoteContinueEntry(title);
        return entry ? [{title, ...entry}] : [];
    })].sort((a, b) => b.entry.watchedAt - a.entry.watchedAt).slice(0, 8);
    const seen = new Set<LibraryId>();
    const watchlist = [...remote, ...titles].filter(title => {
        if (!saved.includes(title.id) || seen.has(title.id)) return false;
        seen.add(title.id);
        return true;
    }).slice(0, 8);
    return <>
        {watching.length > 0 && <section className="cinema-section nf-collection-section"><div className="cinema-section-heading">
            <h2>Continue watching</h2><a href={browse({library: 'continue'})}>View all</a></div>
            <CollectionRail label="Continue watching">{watching.map(({title, episode, entry, href}) =>
                <LandscapeCard title={title} key={title.id} href={href}
                    saved={saved.includes(title.id)} progress={entry} episode={episode} />)}</CollectionRail>
        </section>}
        {watchlist.length > 0 && <section className="cinema-section"><div className="cinema-section-heading">
            <h2>Watchlist</h2><a href={browse({library: 'watchlist'})}>View watchlist</a></div>
            <div className="cinema-shelf">{watchlist.map(title => <MediaCard key={title.id} title={title} saved />)}</div>
        </section>}
    </>;
}

const trendingMovies = {kind: 'movie', mode: 'trending'} as const;
const trendingSeries = {kind: 'tv', mode: 'trending'} as const;
const popularAnime = {kind: 'anime', mode: 'popular'} as const;

function Home({titles}: {titles: LocalTitle[]}) {
    useLibraryRefresh();
    const movies = useFeed(trendingMovies);
    const series = useFeed(trendingSeries);
    const anime = useFeed(popularAnime);
    const dialog = useRef<HTMLDialogElement>(null);
    const [selectedTrailer, setTrailer] = useState<RemoteTitle | null>(null);
    const saved = savedTitles();
    const [saveError, setSaveError] = useState('');
    const saving = useRef(new Set<LibraryId>());
    function toggle(id: LibraryId) {
        if (saving.current.has(id)) return;
        saving.current.add(id);
        void setSavedTitle(id, !saved.includes(id)).then(() => setSaveError(''))
            .catch(() => setSaveError('Watchlist could not sync. Try again.')).finally(() => saving.current.delete(id));
    }
    function openTrailer(title: RemoteTitle) {
        setTrailer(title);
        dialog.current?.showModal();
    }
    const nowPlaying = titles.filter(title => title.availability.stream === 'available' && title.poster_url &&
        (title.portfolio_release || /^\/media\/(films|open)\//.test(title.poster_url)))
        .sort((a, b) => (a.edition?.order ?? 4) - (b.edition?.order ?? 4));
    const primary = [...movies.items.slice(0, 3), ...series.items.slice(0, 2)];
    const secondary = primary.length ? primary : anime.items.filter(title => title.backdrop_url).slice(0, 3);
    const featured = [...nowPlaying.slice(0, 2), ...secondary];
    const ranked = (movies.items.length ? movies.items : anime.items).slice(0, 10);
    return <>
        {featured.length > 0 ?
            <Hero items={featured} saved={saved} toggle={toggle} trailer={openTrailer} suspended={Boolean(selectedTrailer)} /> :
            <section className="cinema-intro"><h1>Discover</h1><p role="status">
                {movies.pending || series.pending || anime.pending ? 'Browse titles while discovery loads.'
                    : 'Featured titles are currently unavailable.'}</p>
                <a href={browse({library: 'local'})}>Open your local library</a></section>}
        {saveError && <p className="notice" role="status">{saveError}</p>}
        <div className="cinema-content" id="catalogue">
            {!!nowPlaying.length && <section className="cinema-section nf-collection-section" aria-labelledby="watch-now">
                <div className="cinema-section-heading"><h2 id="watch-now">Watch Now</h2></div>
                <CollectionRail label="Watch Now">{nowPlaying.map(title =>
                    <LandscapeCard key={title.id} title={title} href={playableAction(title)?.href}
                        saved={saved.includes(title.id)} showEdition />)}</CollectionRail>
            </section>}
            {ranked.length > 0 && <Ranking key={ranked[0].id} items={ranked} saved={saved} toggle={toggle} trailer={openTrailer}
                label={movies.items.length ? 'Trending Movies' : 'Popular Anime'}
                source={movies.items.length ? 'TMDB’s weekly trending data' : 'AniList’s popularity data'}
                href={browse(movies.items.length ? trendingMovies : popularAnime)} />}
            <PersonalShelves titles={titles} saved={saved} />
            <CatalogCollections movies={movies} series={series} saved={saved} />
            <div className="cinema-bottom-links">
                <a href={browse({schedule: 'tv'})}>Episode schedules</a>
                <a href={browse({library: 'local'})}>Local media</a>
            </div>
        </div>
        <dialog className="cinema-trailer" ref={dialog} aria-labelledby="trailer-heading" onClose={() => setTrailer(null)}>
            <div><h2 id="trailer-heading">{selectedTrailer?.name} trailer</h2>
                <button className="nf-action nf-secondary" onClick={() => dialog.current?.close()}>Close</button></div>
            {selectedTrailer?.trailer_url && <iframe src={selectedTrailer.trailer_url} title={selectedTrailer.name + ' trailer'}
                referrerPolicy="strict-origin-when-cross-origin" allow="fullscreen; encrypted-media; picture-in-picture" allowFullScreen />}
        </dialog>
    </>;
}

export function mountHome(container: HTMLElement, data: {titles: LocalTitle[]}) {
    createRoot(container).render(<Home titles={data.titles} />);
}



export async function previewHls(video: HTMLVideoElement, source: string) {
    const {default: Hls} = await import("hls.js");
    if (!Hls.isSupported()) throw new Error("This browser cannot preview HLS.");
    const hls = new Hls();
    hls.loadSource(source);
    hls.attachMedia(video);
    return () => hls.destroy();
}

