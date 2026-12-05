import {useCallback, useEffect, useRef, useState} from 'react';
import type {MouseEvent} from 'react';
import {createRoot} from 'react-dom/client';
import {createPlaybackClient} from '../../shared/api';
import type {CatalogTitle, LocalTitle, PlaybackProtocol, PlaybackResolution, WatchTitle} from '../../shared/catalog';
import {DownloadButton} from './downloads';
import {EpisodeBrowser, FrameImage, episodeName, episodePosition} from './episode-browser';
import {MediaPlayer, SettingsOptions, VideoEmbed, embedURL} from './media-player';
import {SynopsisPreview} from './synopsis';
import {WatchIcon, WatchInformation, WatchNavigation, WatchShare} from './watch-frame';
import {playableAction, progressFor, readStorage, savedTitles, setSavedTitle, storeValue, useLibraryRefresh, watchTitleLink} from './viewing-library';
import {catalogueRegion, changePreferences, useAccount} from './account-state';
import {externalPlayback, ExternalPlayer} from './external-player';

const detailsLink = (id: CatalogTitle['id']) => '/title/' + id;
const providers = {tmdb: 'TMDB', anilist: 'AniList', tvmaze: 'TVmaze'};
const types = {movie: 'Movie', tv: 'Series', anime: 'Anime', cartoon: 'Animation'};
const autoNextKey = 'nightframe.auto-next.v1';
const playbackClient = createPlaybackClient();
const playbackErrors = {
    temporary: 'The media host is temporarily unavailable.', expired: 'The registered media source has expired.',
    restricted: 'Playback is restricted in the configured region.', unsupported: 'This browser cannot play the registered source.',
    missing: 'The registered media is missing.', invalid: 'The registered media failed verification.',
    pending: 'The source is awaiting verification.', unavailable: 'No playable video is configured for this title.',
};

function TitleName({title}: {title: CatalogTitle}) {
    const [failed, setFailed] = useState(false);
    return <h1>{'provider' in title && title.logo_url && !failed ? <img className="nf-view-title-logo"
        src={title.logo_url} alt={title.name} onError={() => setFailed(true)} /> : title.name}</h1>;
}

function Watchlist({title}: {title: Pick<CatalogTitle, 'id'>}) {
    useLibraryRefresh();
    const saved = savedTitles().includes(title.id);
    const [failed, setFailed] = useState(false);
    const [busy, setBusy] = useState(false);
    async function toggle() {
        setBusy(true);
        setFailed(false);
        try { await setSavedTitle(title.id, !saved); }
        catch { setFailed(true); }
        finally { setBusy(false); }
    }
    return <><button type="button" className="nf-action nf-secondary" aria-pressed={saved} disabled={busy} onClick={() => void toggle()}>
        {saved ? '✓ Saved' : '+ Watchlist'}</button>
        {failed && <span className="nf-meta" role="status">Watchlist could not be saved.</span>}</>;
}

function useRelated(title: CatalogTitle | WatchTitle) {
    const remote = 'provider' in title;
    const [local, setLocal] = useState<LocalTitle[]>([]);
    useEffect(() => {
        if (remote) return;
        const request = new AbortController();
        fetch('/api/catalog', {signal: request.signal}).then(response => response.ok ? response.json() : null)
            .then((data: {titles: LocalTitle[]} | null) => {
                if (!data || request.signal.aborted) return;
                const genres = new Set(title.genres.map(genre => genre.id));
                const options = data.titles.filter(candidate =>
                    String(candidate.id) !== String(title.id).replace(/^local-/, '') &&
                    candidate.poster_url && !candidate.poster_url.startsWith('/media/demo/'))
                    .map(candidate => ({candidate, shared: candidate.genres.filter(genre => genres.has(genre.id)).length}))
                    .filter(({candidate, shared}) => shared || candidate.category === title.category)
                    .sort((a, b) => b.shared - a.shared ||
                        Number(b.candidate.availability.stream === 'available') - Number(a.candidate.availability.stream === 'available'));
                setLocal(options.slice(0, 10).map(({candidate}) => candidate));
            }).catch(() => {});
        return () => request.abort();
    }, [remote, title]);
    return (remote ? title.recommendations : local).filter(item =>
        item.poster_url && !item.poster_url.startsWith('/media/demo/'));
}

function Related({items}: {items: CatalogTitle[]}) {
    const [failed, setFailed] = useState<string[]>([]);
    const visible = items.filter(item => item.poster_url && !failed.includes(item.poster_url));
    if (!visible.length) return null;
    return <section id="similar" className="nf-view-section">
        <h2>More like this</h2>
        <div className="nf-related">
            {visible.slice(0, 12).map(title => <a key={title.id} href={detailsLink(title.id)}>
                <div className="nf-related-art"><img src={title.poster_url ?? ''} alt="" loading="lazy"
                    onError={() => setFailed(previous => [...previous, title.poster_url!])} /></div><h3>{title.name}</h3>
            </a>)}
        </div>
    </section>;
}

function RegionalListings({id}: {id: string}) {
    const [listing, setListing] = useState<{region: string; listing: string; providers: string[]}>();
    useEffect(() => {
        const request = new AbortController();
        const region = catalogueRegion();
        fetch('/api/discovery/watch-options/' + id + (region ? '?' + new URLSearchParams({region}) : ''),
            {signal: request.signal})
            .then(response => response.ok ? response.json() : null)
            .then(result => { if (result?.listing && result.providers?.length) setListing(result); })
            .catch(() => {});
        return () => request.abort();
    }, [id]);
    return listing ? <p className="nf-meta">Listings in {listing.region} · {listing.providers.join(', ')} ·{' '}
        <a className="text-link" href={listing.listing}>Check providers on TMDB</a> · JustWatch</p> : null;
}

function Details({title}: {title: CatalogTitle}) {
    useLibraryRefresh();
    const remote = 'provider' in title;
    const genres = title.genres.map(genre => typeof genre === 'string' ? genre : genre.name);
    const year = remote ? title.release_date?.slice(0, 4) : title.year;
    const related = useRelated(title);
    const episodes = title.episodes.length > 0 || (remote && (title.seasons.length > 0 ||
        (title.kind === 'anime' && title.media_format !== 'MOVIE' && (title.episode_count !== null || title.next_episode !== null))));
    const action = playableAction(title);
    const backdrop = remote ? title.backdrop_url || title.poster_url : title.poster_url;
    const trailer = remote ? title.trailer_url : null;
    const dialog = useRef<HTMLDialogElement>(null);
    const [trailerOpen, setTrailerOpen] = useState(false);
    const [activeSection, setActiveSection] = useState('');
    const recordedDuration = remote ? undefined : title.edition?.runtime_seconds ?? progressFor(title)?.duration;
    const runtime = remote ? title.runtime : recordedDuration ? Math.max(1, Math.round(recordedDuration / 60)) : null;
    const hasCredits = remote && (title.cast.length > 0 || title.crew.length > 0);
    const sections = [
        ...(episodes ? [['episodes', 'Episodes']] : []),
        ...(trailer ? [['trailers', 'Trailers']] : []),
        ...(related.length ? [['similar', 'More like this']] : []),
        ...(hasCredits ? [['details', 'Details']] : []),
    ];
    function playTrailer() {
        setTrailerOpen(true);
        dialog.current?.showModal();
    }
    return <>
        <section className="nf-detail-hero">
            <div className="nf-detail-backdrop"><FrameImage src={backdrop} fallback={title.poster_url} eager /></div>
            <div className="nf-detail-content">
                <div className="nf-detail-poster-art"><FrameImage src={title.poster_url} eager /></div>
                <div className="nf-detail-copy">
                    <TitleName title={title} />
                    <p className="nf-detail-meta">
                        {[year, remote ? types[title.kind] : title.category, runtime ? runtime + ' min' : '',
                            remote ? title.age_rating : '', title.rating && title.rating > 0 ? '★ ' + title.rating.toFixed(1) : '']
                            .filter(Boolean).map((value, index) => <span key={index}>{value}</span>)}
                    </p>
                    {!!genres.length && <p className="nf-detail-genres">{genres.join(' · ')}</p>}
                    <SynopsisPreview item={title} name={title.name} className="nf-detail-summary" />
                    <div className="cinema-actions">
                        {action && <a className="nf-action nf-primary" href={action.href}><span aria-hidden="true">▶</span> {action.label}</a>}
                        {trailer && <button type="button" className={'nf-action ' + (!action && title.availability.release === 'upcoming'
                            ? 'nf-primary' : 'nf-secondary')} onClick={playTrailer}>Watch trailer</button>}
                        <Watchlist title={title} />
                        <DownloadButton id={remote ? title.playback_identifier ?? title.id : title.id}
                            text={episodes ? 'Download episodes' : 'Download'} />
                    </div>
                    {!action && title.availability.release !== 'upcoming' &&
                        <><p className="nf-meta">Full-length playback unavailable</p>
                        {remote && title.provider === 'tmdb' && <RegionalListings id={title.id} />}</>}
                    {title.availability.release === 'upcoming' && <p className="nf-meta">
                        {remote && title.release_date ? 'Expected ' + title.release_date : 'Coming soon'}
                    </p>}
                </div>
            </div>
        </section>
        <div className="nf-view-content">
            {!!sections.length && <nav className="nf-view-tabs" aria-label="On this title">
                {sections.map(([id, label]) => <a href={'#' + id} key={id} aria-current={activeSection === id ? 'location' : undefined}
                    onClick={() => setActiveSection(id)}>{label}</a>)}
            </nav>}
            {episodes && <section id="episodes" className="nf-view-section"><EpisodeBrowser title={title} /></section>}
            {trailer && <section id="trailers" className="nf-view-section nf-trailers"><h2>Trailers</h2>
                <button type="button" className="nf-trailer-card" onClick={playTrailer}>
                    <FrameImage src={backdrop} /><span>▶&nbsp; Official trailer</span>
                </button>
            </section>}
            <Related items={related} />
            {hasCredits && <section id="details" className="nf-view-section">
                <h2>Details</h2>
                <div className="nf-credits-grid">
                    {!!title.cast.length && <div><h3>Cast</h3><ul>{title.cast.map((member, i) =>
                        <li key={i}>{member.name}{member.role ? <small>{member.role}</small> : null}</li>)}</ul></div>}
                    {!!title.crew.length && <div><h3>Crew</h3><ul>{title.crew.map((member, i) =>
                        <li key={i}>{member.name}{member.role ? <small>{member.role}</small> : null}</li>)}</ul></div>}
                </div>
            </section>}
            {remote && <div className="nf-detail-source"><a href={title.attribution_url}>Title data from {providers[title.provider]}</a>
                {title.episode_attribution_url && <a href={title.episode_attribution_url}>Episode data from TVmaze</a>}</div>}
        </div>
        <dialog className="cinema-trailer" ref={dialog} aria-label={title.name + ' trailer'} onClose={() => setTrailerOpen(false)}>
            <div><h2>Trailer</h2><button type="button" className="nf-action nf-secondary" onClick={() => dialog.current?.close()}>Close</button></div>
            {trailerOpen && trailer && <VideoEmbed src={trailer} label={title.name + ' trailer'} />}
        </dialog>
    </>;
}

function Watch({title}: {title: WatchTitle}) {
    const account = useAccount();
    const qualityPreference = useRef(account.library?.preferences.quality ?? 0);
    const [query, setQuery] = useState(() => new URLSearchParams(location.search));
    const id = query.get('episode');
    const season = query.get('season');
    const remote = typeof title.id === 'string';
    const episodic = title.episodes.length > 0;
    const episode = id === null ? title.episodes.find(item => item.id === title.playback_episode_id) ?? title.episodes[0]
        : title.episodes.find(item => remote ? String(item.season) === season && String(item.number) === id : String(item.id) === id);
    const related = useRelated(title);
    const invalid = (id !== null || remote && season !== null) && !episode;
    const legacySource = !invalid && title.availability.release !== 'upcoming' &&
        (episode ? episode.stream_state !== 'unavailable' : title.availability.stream !== 'unavailable')
        ? episode?.source || title.source : '';
    const managed = !invalid && (remote || Boolean(episode ? episode.managed_source : title.managed_source));
    const [attempt, setAttempt] = useState(0);
    const [selectedSource, selectSource] = useState<number>();
    const resolutionKey = `${title.id}:${episode?.id ?? 'movie'}:${attempt}:${selectedSource ?? ''}`;
    const [loaded, setLoaded] = useState<{key: string; value?: PlaybackResolution}>();
    const active = loaded?.key === resolutionKey ? loaded : undefined;
    const resolvedSource = active?.value?.source;
    const source = managed ? resolvedSource?.url ?? '' : legacySource;
    const embedded = source ? embedURL(source) : null;
    const external = resolvedSource && externalPlayback(resolvedSource, title, episode, query.get('play') === '1');
    const unsupportedEmbed = resolvedSource?.protocol === 'embed' && !external && !embedded;
    const alternative = active?.value?.sources?.find(item => item.id !== resolvedSource?.id);
    useEffect(() => {
        if (!managed) return;
        const request = new AbortController();
        const video = document.createElement('video');
        const protocols: PlaybackProtocol[] = ['progressive', 'embed'];
        if (window.MediaSource || 'ManagedMediaSource' in window || video.canPlayType('application/vnd.apple.mpegurl')) protocols.push('hls');
        const coordinate = episode?.number != null && episode.season != null ? {season: episode.season, episode: episode.number} : undefined;
        playbackClient.resolve(title.id, coordinate, protocols, undefined, request.signal, selectedSource, qualityPreference.current)
            .then(value => { if (!request.signal.aborted) setLoaded({key: resolutionKey, value}); })
            .catch(() => { if (!request.signal.aborted) setLoaded({key: resolutionKey}); });
        return () => request.abort();
    }, [managed, title.id, episode, selectedSource, resolutionKey]);
    const index = episode ? title.episodes.findIndex(item => item.id === episode.id) : -1;
    const preceding = index > 0 ? title.episodes[index - 1] : undefined;
    const following = index >= 0 ? title.episodes[index + 1] : undefined;
    const adjacent = (a: typeof episode, b: typeof episode) => !remote || !!(a && b && (
        a.season === b.season && a.number != null && b.number === a.number + 1 ||
        a.season != null && b.season === a.season + 1 && b.number === 1));
    const previous = preceding?.stream_state === 'available' && adjacent(preceding, episode) ? watchTitleLink(title, preceding) : undefined;
    const next = following?.stream_state === 'available' && adjacent(episode, following) ? watchTitleLink(title, following) : undefined;
    const panel = useRef<HTMLElement>(null);
    const mobileToggle = useRef<HTMLButtonElement>(null);
    const [guestAutoNext, setAutoNext] = useState(() => readStorage<boolean>(autoNextKey, false) === true);
    const autoNext = account.session?.profile ? account.library?.preferences.auto_next ?? false : guestAutoNext;
    const [preferenceError, setPreferenceError] = useState('');
    const [collapsed, setCollapsed] = useState(() => readStorage<boolean>('nightframe.watch-sidebar-collapsed', false) === true);
    const [mobileOpen, setMobileOpen] = useState(false);
    const [panelOpen, setPanelOpen] = useState(true);
    const [runtime, setRuntime] = useState(() => progressFor(title, episode)?.duration ?? 0);
    const [countdown, setCountdown] = useState<number | null>(null);
    const [ended, setEnded] = useState(false);
    const [canceled, setCanceled] = useState(false);

    const replay = useCallback(() => {
        setCountdown(null);
        setEnded(false);
        setCanceled(false);
    }, []);
    const readLocation = useCallback(() => {
        setQuery(new URLSearchParams(location.search));
        selectSource(undefined);
        setRuntime(0);
        replay();
    }, [replay]);
    useEffect(() => {
        window.addEventListener('popstate', readLocation);
        return () => window.removeEventListener('popstate', readLocation);
    }, [readLocation]);
    const navigate = useCallback((href: string) => {
        history.pushState(null, '', href);
        readLocation();
    }, [readLocation]);
    useEffect(() => {
        if (countdown === null || !next || !autoNext) return;
        const timer = window.setTimeout(() => {
            if (countdown <= 1) navigate(next);
            else setCountdown(countdown - 1);
        }, 1000);
        return () => clearTimeout(timer);
    }, [countdown, next, autoNext, navigate]);

    function onEpisodeLink(event: MouseEvent<HTMLAnchorElement>) {
        if (event.button || event.altKey || event.ctrlKey || event.metaKey || event.shiftKey) return;
        event.preventDefault();
        navigate(event.currentTarget.href);
    }

    function changeAuto(value: boolean) {
        setPreferenceError('');
        if (account.session?.profile) void changePreferences({auto_next: value})
            .catch(() => setPreferenceError('Could not sync auto next. Try again.'));
        else {
            setAutoNext(value);
            storeValue(autoNextKey, value);
        }
        if (!value) setCountdown(null);
    }

    function revealPanel() {
        setPanelOpen(true);
        if (document.fullscreenElement) void document.exitFullscreen().catch(() => {});
        requestAnimationFrame(() => {
            panel.current?.focus({preventScroll: true});
            panel.current?.scrollIntoView({block: 'nearest'});
        });
    }

    function finish() {
        setEnded(true);
        setCanceled(false);
        if (next && autoNext) setCountdown(5);
    }

    const nextOverlay = countdown !== null && next ? <div className="nf-next-overlay" role="status">
        <p>Next episode in {countdown}s</p>
        <strong>{following && episodeName(following)}</strong>
        <div><a className="nf-action nf-primary" href={next} onClick={onEpisodeLink}>Play next</a>
            <button className="nf-action nf-secondary" type="button" onClick={() => {
                setCountdown(null); setCanceled(true);
            }}>Cancel</button></div>
    </div> : null;

    function closeNavigation() { setMobileOpen(false); mobileToggle.current?.focus(); }

    return <div className="nf-watch nf-watch-page" data-collapsed={collapsed} data-panel-open={panelOpen}>
        <WatchNavigation category={title.category} collapsed={collapsed} mobileOpen={mobileOpen} close={closeNavigation}
            toggle={() => { setCollapsed(!collapsed); storeValue('nightframe.watch-sidebar-collapsed', !collapsed); }} />
        <div className="nf-watch-content nf-watch-main">
            <header className="nf-watch-titlebar">
                <button type="button" ref={mobileToggle} className="nf-watch-menu" aria-label="Nightframe navigation"
                    aria-expanded={mobileOpen} aria-controls="watch-navigation" onClick={() => setMobileOpen(!mobileOpen)}>
                    <WatchIcon name="menu" /></button>
                <a href={detailsLink(title.id)} className="nf-watch-back" aria-label="Back to title">
                    <WatchIcon name="previous" /></a>
                <span>{title.name}</span>
                <button type="button" className="nf-watch-panel-toggle" aria-controls="watch-side" aria-expanded={panelOpen}
                    onClick={() => setPanelOpen(!panelOpen)}>
                    <WatchIcon name="list" /><span>{episodic ? 'Episodes' : 'Details'}</span></button>
            </header>
            {external ? <ExternalPlayer key={resolutionKey} playback={external} title={title} episode={episode}
                label={episode ? episodeName(episode) : title.name} overlay={nextOverlay} onDuration={setRuntime}
                onFinish={finish} onReplay={replay} retry={() => setAttempt(value => value + 1)}
                alternate={alternative ? () => selectSource(alternative.id) : undefined} />
                : source && embedded ? <VideoEmbed src={embedded} label={episode ? episodeName(episode) : title.name} />
                : source && !unsupportedEmbed ? <MediaPlayer key={`${episode?.id ?? title.id}:${resolvedSource?.id ?? 'legacy'}`} title={title} episode={episode} source={source}
                    protocol={resolvedSource?.protocol} tracks={resolvedSource?.subtitle_tracks ?? episode?.subtitle_tracks ?? title.subtitle_tracks ?? []}
                    autoStart={query.get('play') === '1'} onEnd={finish} onReplay={replay}
                    openEpisodes={episodic ? revealPanel : undefined} previous={previous} next={next}
                    onEpisodeLink={onEpisodeLink} onDuration={setRuntime}
                    sources={active?.value?.sources} sourceId={resolvedSource?.id} chooseSource={selectSource}
                    autoNext={autoNext} setAutoNext={changeAuto} overlay={nextOverlay} />
                : <div className="nf-no-source" role="status">
                    {invalid ? 'Episode not found.' : unsupportedEmbed ? 'This external player is unavailable.' : managed && !active ? 'Loading video…'
                        : active?.value && active.value.status !== 'ready' ? playbackErrors[active.value.status]
                        : managed ? 'The playback request could not be completed.' : playbackErrors.unavailable}
                    {managed && active && <button type="button" className="nf-action nf-secondary"
                        onClick={() => { selectSource(undefined); setAttempt(value => value + 1); }}>Retry video</button>}
                    {unsupportedEmbed && alternative && <button type="button" className="nf-action nf-secondary"
                        onClick={() => selectSource(alternative.id)}>Use another source</button>}
                </div>}
            <section className="nf-watch-context" aria-label="Now watching">
                <div className="nf-watch-context-meta"><p className="nf-meta">{episode ? episodePosition(episode) : title.category}</p>
                    {episodic && <span className="nf-meta">{title.episodes.length} episodes</span>}
                </div>
                <div className="nf-watch-current-row">
                    {previous && <a className="nf-action nf-secondary nf-watch-step" href={previous} onClick={onEpisodeLink}
                        aria-label="Previous episode" title="Previous episode"><WatchIcon name="previous" /></a>}
                    <div className="nf-watch-now">
                        <h1>{episode ? episodeName(episode) : title.name}</h1>
                        <div className="cinema-actions"><Watchlist title={title} /><WatchShare key={episode?.id ?? title.id} name={episode?.name ?? title.name} />
                            {!invalid && <DownloadButton id={title.id} coordinate={episode?.season != null && episode.number != null
                                ? {season: episode.season, episode: episode.number} : undefined} />}</div>
                    </div>
                    {next && <a className="nf-action nf-secondary nf-watch-step" href={next} onClick={onEpisodeLink}
                        aria-label="Next episode" title="Next episode"><WatchIcon name="next" /></a>}
                </div>
                {episodic && source && !embedded && <label className="nf-toggle nf-watch-autonext">
                    <input type="checkbox" checked={autoNext} onChange={event => changeAuto(event.target.checked)} /> Auto next
                </label>}
            </section>
            {ended && countdown === null && <p className="nf-end-note" role="status">{canceled ? 'Auto next cancelled.'
                : next ? 'Episode complete.' : following ? 'The next episode has no playable source.'
                    : episode ? 'End of the listed episodes.' : 'Film complete.'}</p>}
            {(preferenceError || account.issue) && <p className="nf-meta" role="status">{preferenceError || account.issue}</p>}
            {(embedded || external) && <><p className="nf-meta">{external ? 'Playback progress is saved by Nightframe after the video starts.'
                : 'This provider’s player manages its own controls and playback progress.'}</p>
                {!!active?.value?.sources && active.value.sources.length > 1 && <details className="nf-embed-settings">
                    <summary>Playback settings</summary><SettingsOptions label="Playback source" value={resolvedSource?.id}
                        items={active.value.sources.map(item => ({value: item.id, label: item.label}))} change={selectSource} />
                </details>}</>}
            {resolvedSource?.attribution && <p className="nf-meta">{resolvedSource.attribution}
                {resolvedSource.license_url && <> · <a href={resolvedSource.license_url}>License</a></>}</p>}
        </div>
        <aside className="nf-watch-side" ref={panel} tabIndex={-1} id="watch-side" hidden={!panelOpen}
            aria-label={episodic ? 'Episode browser and series information' : 'Title information'}>
            {episodic && <EpisodeBrowser title={title} current={episode} rail
                selectEpisode={episodeId => {
                    const selected = title.episodes.find(item => item.id === episodeId);
                    if (selected) navigate(watchTitleLink(title, selected));
                }} />}
            <WatchInformation title={title} episodic={episodic} runtime={episodic ? 0 : runtime} />
        </aside>
        {related.length > 0 && <div className="nf-watch-related"><Related items={related} /></div>}
    </div>;
}

export function mountTitle(container: HTMLElement, title: CatalogTitle) {
    createRoot(container).render(<Details title={title} />);
}

export function mountWatch(container: HTMLElement, title: WatchTitle) {
    document.body.classList.add('nf-watching');
    createRoot(container).render(<Watch title={title} />);
}
