import {useCallback, useEffect, useId, useRef, useState} from 'react';
import type {KeyboardEvent, MouseEventHandler, ReactNode} from 'react';
import type Hls from 'hls.js';
import type {LocalEpisode, PlaybackProtocol, PlaybackResolution, SubtitleTrack, WatchTitle} from '../../shared/catalog';
import {playbackRevision, progressFor, readStorage, saveProgress, storeValue} from './viewing-library';
import {account, changePreferences} from './account-state';

const paths = {
    play: 'M8 5v14l11-7z', pause: 'M8 5v14M16 5v14',
    back: 'M3 11a9 9 0 1 1 2 7M3 5v6h6', forward: 'M21 11a9 9 0 1 0-2 7m2-13v6h-6',
    mute: 'M3 9v6h4l5 4V5L7 9zm13 1 5 4m0-4-5 4',
    sound: 'M3 9v6h4l5 4V5L7 9zm13-1c2 2 2 6 0 8m3-11c4 4 4 10 0 14',
    fullscreen: 'M8 3H3v5m13-5h5v5M3 16v5h5m13-5v5h-5',
    pip: 'M3 4h18v15H3z M11 11h7v5h-7z',
    episodes: 'M3 5h18M3 12h18M3 19h18',
    settings: 'M4 7h16M4 17h16M9 4v6m6 4v6',
    next: 'm5 5 10 7-10 7zm14 0v14', prev: 'm19 5-10 7 10 7zM5 5v14',
} as const;

function Icon({name}: {name: keyof typeof paths}) {
    return <svg viewBox="0 0 24 24" aria-hidden="true" fill={name === 'play' ? 'currentColor' : 'none'}
        stroke="currentColor" strokeWidth="1.7" strokeLinecap="round" strokeLinejoin="round"><path d={paths[name]} /></svg>;
}

type Preferences = {volume: number; muted: boolean; speed: number; subtitle: string; audio?: string};
type AudioTrack = {id: string; label: string; language: string; enabled: boolean};
type AudioTracks = EventTarget & ArrayLike<AudioTrack>;
type ExtendedVideo = HTMLVideoElement & {audioTracks?: AudioTracks; webkitEnterFullscreen?: () => void};
const defaults: Preferences = {volume: 1, muted: false, speed: 1, subtitle: 'off'};
const preferenceKey = 'nightframe.player.v1';
const speeds = [0.5, 0.75, 1, 1.25, 1.5, 2];

function getPreferences() {
    const stored = {...defaults, ...readStorage<Partial<Preferences>>(preferenceKey, {})};
    return {...stored, speed: speeds.includes(stored.speed) ? stored.speed : 1,
        volume: Number.isFinite(stored.volume) ? Math.max(0, Math.min(1, stored.volume)) : 1};
}

export function timeText(seconds: number) {
    const total = Number.isFinite(seconds) ? Math.floor(Math.max(0, seconds)) : 0;
    const hours = Math.floor(total / 3600);
    const minutes = Math.floor(total / 60) % 60;
    const remainder = String(total % 60).padStart(2, '0');
    return hours ? hours + ':' + String(minutes).padStart(2, '0') + ':' + remainder : minutes + ':' + remainder;
}

function languageName(language: string) {
    if (!language || language === 'und') return 'Captions';
    try { return new Intl.DisplayNames(['en'], {type: 'language'}).of(language) ?? language; }
    catch { return language; }
}

export function embedURL(source: string) {
    const url = new URL(source, location.origin);
    return (url.origin === 'https://www.youtube-nocookie.com' && /^\/embed\/[\w-]+$/.test(url.pathname)) ||
        (url.origin === 'https://player.vimeo.com' && /^\/video\/\d+$/.test(url.pathname)) ? url.href : null;
}

export function VideoEmbed({src, label}: {src: string; label: string}) {
    return <iframe className="nf-video-embed" src={src} title={label}
        allow="fullscreen; encrypted-media; picture-in-picture" referrerPolicy="strict-origin-when-cross-origin" allowFullScreen />;
}

export function SettingsOptions<T extends string | number>({label, value, items, change}: {
    label: string; value: T | undefined; items: {value: T; label: string}[]; change: (value: T) => void;
}) {
    const id = useId();
    return <fieldset className="nf-player-options"><legend>{label}</legend>
        <div>{items.map(item => <label key={item.value}>
            <input type="radio" name={id} checked={item.value === value} onChange={() => change(item.value)} />
            <span>{item.label}</span></label>)}</div>
    </fieldset>;
}

export function MediaPlayer({title, episode, source, tracks, autoStart, onEnd, onReplay, autoNext, setAutoNext,
    openEpisodes, previous, next, overlay, onEpisodeLink, onDuration, protocol, sources, sourceId, chooseSource}: {
    title: WatchTitle; episode?: LocalEpisode; source: string; tracks: SubtitleTrack[]; autoStart: boolean;
    onEnd: () => void; onReplay: () => void; autoNext: boolean; setAutoNext: (value: boolean) => void;
    openEpisodes?: () => void; previous?: string; next?: string; overlay?: ReactNode;
    onEpisodeLink?: MouseEventHandler<HTMLAnchorElement>; onDuration?: (duration: number) => void;
    protocol?: PlaybackProtocol;
    sources?: PlaybackResolution['sources']; sourceId?: number; chooseSource?: (id: number) => void;
}) {
    const stage = useRef<HTMLDivElement>(null);
    const video = useRef<ExtendedVideo>(null);
    const settingsButton = useRef<HTMLButtonElement>(null);
    const owner = useRef(account().session?.profile?.device_key);
    const startingRevision = useRef(playbackRevision(title, episode));
    const accountPrefs = useRef(account().library?.preferences);
    const saved = useRef({...getPreferences(), ...(accountPrefs.current ? {subtitle: accountPrefs.current.subtitle, audio: undefined} : {})});
    const [prefs, setPrefs] = useState(saved.current);
    const [time, setTime] = useState(0);
    const [duration, setDuration] = useState(0);
    const [playing, setPlaying] = useState(false);
    const [ready, setReady] = useState(false);
    const [controls, setControls] = useState(true);
    const [settings, setSettings] = useState(false);
    const [buffering, setBuffering] = useState(false);
    const [error, setError] = useState('');
    const [audio, setAudio] = useState<AudioTrack[]>([]);
    const [fullscreen, setFullscreen] = useState(false);
    const [pip, setPip] = useState(false);
    const [interaction, setInteraction] = useState(0);
    const [failedTracks, setFailedTracks] = useState<string[]>([]);
    const started = useRef(false);
    const lastSave = useRef(0);
    const retryAt = useRef<number | undefined>(undefined);
    const didLoad = useRef(false);
    const adaptive = useRef<Hls | null>(null);
    const [quality, setQuality] = useState(-1);
    const [levels, setLevels] = useState<{height: number; bitrate: number}[]>([]);
    const [streamAudio, setStreamAudio] = useState<{name: string; lang?: string}[]>([]);
    const [streamCaptions, setStreamCaptions] = useState<{name: string; lang?: string}[]>([]);
    const [streamAudioIndex, setStreamAudioIndex] = useState(-1);
    const [retryCount, setRetryCount] = useState(0);

    useEffect(() => {
        const media = video.current;
        if (!media || protocol !== 'hls') return;
        let cancelled = false;
        let controller: Hls | undefined;
        let recovery: number | undefined;
        let manifestReady = false;
        let recoveredMedia = false;
        let recoveredNetwork = false;
        function fail() {
            if (cancelled) return;
            setPlaying(false); setBuffering(false); setReady(false);
            setError('The HLS stream could not be loaded. Check your connection or try again.');
        }
        setLevels([]); setQuality(-1); setStreamAudio([]); setStreamCaptions([]); setStreamAudioIndex(-1);
        setBuffering(true);
        didLoad.current = false;
        import('hls.js').then(({default: Engine}) => {
            if (cancelled) return;
            if (!Engine.isSupported()) {
                if (media.canPlayType('application/vnd.apple.mpegurl')) media.src = source;
                else fail();
                return;
            }
            const retryPolicy = {maxNumRetry: 1, retryDelayMs: 500, maxRetryDelayMs: 1000};
            const hls = new Engine({
                enableWorker: false, maxBufferLength: 30,
                manifestLoadPolicy: {default: {maxTimeToFirstByteMs: 4000, maxLoadTimeMs: 8000,
                    timeoutRetry: retryPolicy, errorRetry: retryPolicy}},
            });
            controller = hls;
            adaptive.current = hls;
            hls.on(Engine.Events.MANIFEST_PARSED, () => {
                manifestReady = true;
                setLevels(hls.levels.map(level => ({height: level.height, bitrate: level.bitrate})));
                const target = accountPrefs.current?.quality;
                if (target) {
                    const eligible = hls.levels.map((level, index) => ({height: level.height, index})).filter(level => level.height > 0);
                    eligible.sort((a, b) => Number(a.height > target) - Number(b.height > target)
                        || Math.abs(a.height - target) - Math.abs(b.height - target));
                    if (eligible.length) {
                        hls.startLevel = eligible[0].index;
                        hls.loadLevel = eligible[0].index;
                        setQuality(eligible[0].index);
                    }
                }
            });
            hls.on(Engine.Events.AUDIO_TRACKS_UPDATED, (_, event) => {
                setStreamAudio(event.audioTracks);
                const language = accountPrefs.current?.audio;
                const preferred = event.audioTracks.findIndex(track => language && track.lang?.toLowerCase() === language);
                if (preferred >= 0) hls.audioTrack = preferred;
                setStreamAudioIndex(hls.audioTrack);
            });
            hls.on(Engine.Events.AUDIO_TRACK_SWITCHED, (_, event) => setStreamAudioIndex(event.id));
            hls.on(Engine.Events.SUBTITLE_TRACKS_UPDATED, (_, event) => {
                setStreamCaptions(event.subtitleTracks);
                const pref = saved.current.subtitle;
                const lang = pref.startsWith('hls:') ? pref.slice(4) : pref;
                hls.subtitleTrack = event.subtitleTracks.findIndex(track => track.lang?.toLowerCase() === lang);
            });
            hls.on(Engine.Events.ERROR, (_, error) => {
                if (cancelled || !error.fatal) return;
                if (error.type === Engine.ErrorTypes.NETWORK_ERROR && manifestReady && !recoveredNetwork) {
                    recoveredNetwork = true;
                    setBuffering(true);
                    recovery = window.setTimeout(() => hls.startLoad(media.currentTime), 900);
                } else if (error.type === Engine.ErrorTypes.MEDIA_ERROR && !recoveredMedia) {
                    recoveredMedia = true;
                    hls.recoverMediaError();
                } else fail();
            });
            hls.attachMedia(media);
            hls.loadSource(source);
        }).catch(fail);
        return () => {
            cancelled = true;
            clearTimeout(recovery);
            controller?.destroy();
            adaptive.current = null;
        };
    }, [source, protocol, retryCount]);

    const save = useCallback((completed = false) => {
        if (video.current && started.current) saveProgress(title, episode, video.current,
            completed || video.current.ended, owner.current, startingRevision.current);
    }, [title, episode]);

    useEffect(() => {
        const media = video.current;
        if (!media) return;
        const flush = () => {
            if (started.current) saveProgress(title, episode, media, media.ended, owner.current, startingRevision.current);
        };
        const durationChanged = () => {
            if (Number.isFinite(media.duration)) {
                setDuration(media.duration);
                onDuration?.(media.duration);
            }
        };
        const audioChanged = () => setAudio(Array.from(media.audioTracks ?? []));
        const onFullscreen = () => {
            setFullscreen(document.fullscreenElement === stage.current);
            if (!document.fullscreenElement) screen.orientation?.unlock?.();
        };
        const enterPip = () => setPip(true);
        const leavePip = () => setPip(false);
        window.addEventListener('pagehide', flush);
        document.addEventListener('fullscreenchange', onFullscreen);
        media.addEventListener('durationchange', durationChanged);
        media.audioTracks?.addEventListener('change', audioChanged);
        media.audioTracks?.addEventListener('addtrack', audioChanged);
        media.addEventListener('enterpictureinpicture', enterPip);
        media.addEventListener('leavepictureinpicture', leavePip);
        return () => {
            flush();
            window.removeEventListener('pagehide', flush);
            document.removeEventListener('fullscreenchange', onFullscreen);
            media.removeEventListener('durationchange', durationChanged);
            media.audioTracks?.removeEventListener('change', audioChanged);
            media.audioTracks?.removeEventListener('addtrack', audioChanged);
            media.removeEventListener('enterpictureinpicture', enterPip);
            media.removeEventListener('leavepictureinpicture', leavePip);
        };
    }, [title, episode, onDuration]);

    useEffect(() => {
        if (!playing || settings || overlay || !controls) return;
        const timer = window.setTimeout(() => {
            if (!stage.current?.matches(':focus-visible') && !stage.current?.querySelector(':focus-visible')) setControls(false);
        }, 2600);
        return () => clearTimeout(timer);
    }, [playing, settings, overlay, controls, interaction]);
    function activity() {
        setControls(true);
        setInteraction(value => value + 1);
    }

    function update(nextPrefs: Partial<Preferences>) {
        const current = {...saved.current, ...nextPrefs};
        saved.current = current;
        setPrefs(current);
        if (accountPrefs.current) {
            const {volume, muted, speed} = current;
            storeValue(preferenceKey, {...getPreferences(), volume, muted, speed});
        } else storeValue(preferenceKey, current);
    }

    function saveAccountChoice(change: Parameters<typeof changePreferences>[0]) {
        if (accountPrefs.current) void changePreferences(change).catch(() => setPreferenceNote('Could not sync this preference. Try again.'));
    }
    const [preferenceNote, setPreferenceNote] = useState('');

    function syncMedia() {
        const media = video.current;
        if (!media) return;
        media.volume = saved.current.volume;
        media.muted = saved.current.muted;
        media.playbackRate = saved.current.speed;
        Array.from(media.querySelectorAll('track'), element => element.track).forEach(track => {
            track.mode = track.language.toLowerCase() === saved.current.subtitle.toLowerCase() ? 'showing' : 'disabled';
        });
        const options = Array.from(media.audioTracks ?? []);
        const chosen = options.find(track => track.id === saved.current.audio)
            ?? options.find(track => track.language.toLowerCase() === accountPrefs.current?.audio);
        if (chosen) {
            options.forEach(track => { track.enabled = track.id === chosen.id; });
        }
        setAudio(options);
    }

    async function play() {
        try { await video.current?.play(); }
        catch { setControls(true); }
    }

    function metadata() {
        const media = video.current;
        if (!media) return;
        setReady(true);
        setBuffering(false);
        setError('');
        syncMedia();
        const record = progressFor(title, episode);
        const retried = retryAt.current !== undefined;
        const resume = retryAt.current ?? (record && !record.completed &&
            Math.abs(record.duration - media.duration) <= Math.max(2, media.duration * .02) ? record.position : 0);
        retryAt.current = undefined;
        if (Number.isFinite(media.duration)) {
            setDuration(media.duration);
            if (resume > 0 && resume < media.duration - .5) media.currentTime = resume;
        }
        if ((autoStart || retried) && !didLoad.current) void play();
        didLoad.current = true;
    }

    function seek(value: number) {
        const media = video.current;
        if (media && Number.isFinite(media.duration)) {
            if (media.ended && value < media.duration) onReplay();
            media.currentTime = Math.min(media.duration, Math.max(0, value));
            setTime(media.currentTime);
        }
        activity();
    }

    function skip(delta: number) {
        if (video.current) seek(video.current.currentTime + delta);
    }

    function toggle() {
        if (!video.current || error) return;
        if (video.current.paused) {
            onReplay();
            void play();
        } else video.current.pause();
        activity();
    }

    function mute() {
        const media = video.current;
        if (!media) return;
        media.muted = !media.muted;
        update({muted: media.muted});
    }

    async function full() {
        const media = video.current;
        try {
            if (document.fullscreenElement) await document.exitFullscreen();
            else if (stage.current?.requestFullscreen && document.fullscreenEnabled) {
                await stage.current.requestFullscreen();
                const orientation = screen.orientation as ScreenOrientation & {lock?: (mode: string) => Promise<void>};
                if (matchMedia('(pointer: coarse)').matches) await orientation?.lock?.('landscape').catch(() => {});
            } else media?.webkitEnterFullscreen?.();
        } catch { activity(); }
    }

    async function picture() {
        try {
            if (document.pictureInPictureElement) await document.exitPictureInPicture();
            else await video.current?.requestPictureInPicture();
        } catch { activity(); }
    }

    function retry() {
        const media = video.current;
        if (!media) return;
        retryAt.current = media.currentTime || time;
        setError('');
        setBuffering(true);
        if (protocol === 'hls') {
            setRetryCount(value => value + 1);
            return;
        }
        media.load();
        void play();
    }

    function keys(event: KeyboardEvent) {
        if (event.key === 'Escape' && settings) {
            setSettings(false);
            settingsButton.current?.focus();
            return;
        }
        if ((event.target as HTMLElement).closest('input,select,button,a') || event.altKey || event.ctrlKey || event.metaKey) return;
        const key = event.key.toLowerCase();
        if ([' ', 'k', 'j', 'l', 'arrowleft', 'arrowright', 'f', 'm'].includes(key)) {
            event.preventDefault();
            if (key === ' ' || key === 'k') toggle();
            else if (key === 'j' || key === 'arrowleft') skip(-10);
            else if (key === 'l' || key === 'arrowright') skip(10);
            else if (key === 'f') void full();
            else mute();
        }
    }

    const show = controls || !playing || settings || !!overlay || !!error;
    const showPip = ready && !!video.current?.videoWidth && document.pictureInPictureEnabled &&
        typeof video.current?.requestPictureInPicture === 'function';
    const showFull = document.fullscreenEnabled || typeof video.current?.webkitEnterFullscreen === 'function';
    const captionTracks = tracks.filter(track => !failedTracks.includes(track.url));
    const streamSubtitle = adaptive.current?.subtitleTrack ?? -1;
    const subtitleValue = streamSubtitle >= 0 ? 'hls-index:' + streamSubtitle
        : captionTracks.some(track => track.language === prefs.subtitle) ? prefs.subtitle : 'off';
    return <div className="nf-player" ref={stage} tabIndex={0} aria-label="Video player"
        onPointerMove={activity} onPointerDown={activity} onFocus={activity} onKeyDown={keys}>
        <video ref={video} playsInline preload="metadata" src={protocol === 'hls' ? undefined : source} poster={title.poster_url || undefined}
            onLoadedMetadata={metadata} onCanPlay={() => setBuffering(false)}
            onWaiting={() => setBuffering(true)} onStalled={event => {
                if (event.currentTarget.readyState < HTMLMediaElement.HAVE_FUTURE_DATA) setBuffering(true);
            }}
            onPlaying={() => { started.current = true; setPlaying(true); setBuffering(false); setError(''); }}
            onPause={() => { setPlaying(false); save(); }}
            onSeeked={() => { setBuffering(false); save(); }}
            onTimeUpdate={event => {
                setTime(event.currentTarget.currentTime);
                if (Date.now() - lastSave.current > (account().session?.profile ? 15000 : 3000)) {
                    save();
                    lastSave.current = Date.now();
                }
            }}
            onEnded={() => { setPlaying(false); save(true); onEnd(); }}
            onError={() => {
                setPlaying(false); setBuffering(false); setReady(false);
                setError('The video could not be loaded. Check your connection or try again.');
            }}
            onClick={() => {
                if (!playing) toggle();
                else activity();
            }}>
            {tracks.map(track => <track kind="subtitles" key={track.url} src={track.url}
                srcLang={track.language} label={languageName(track.language)}
                onError={() => setFailedTracks(items => items.includes(track.url) ? items : [...items, track.url])} />)}
        </video>
        {!playing && !error && !overlay && <button className="nf-center-play" type="button" onClick={toggle} aria-label="Play video"><Icon name="play" /></button>}
        {buffering && !error && <span className="nf-buffer" role="status">Buffering…</span>}
        {error && <div className="nf-player-message" role="alert"><p>{error}</p><button type="button"
            className="nf-action nf-primary" onClick={retry}>Retry video</button></div>}
        {overlay}
        <div className={'nf-video-controls' + (show ? '' : ' nf-controls-hidden')} inert={!show}>
            <input className="nf-timeline" aria-label="Playback timeline" type="range" min={0} max={duration || 1}
                step={.1} value={Math.min(time, duration || 1)} disabled={!ready || !duration} onChange={event => seek(Number(event.target.value))} />
            <div className="nf-control-row">
                <div className="nf-control-group">
                    <button type="button" aria-label={playing ? 'Pause' : 'Play'} onClick={toggle}><Icon name={playing ? 'pause' : 'play'} /></button>
                    <button type="button" aria-label="Back 10 seconds" onClick={() => skip(-10)} disabled={!ready}><Icon name="back" /><small>10</small></button>
                    <button type="button" aria-label="Forward 10 seconds" onClick={() => skip(10)} disabled={!ready}><Icon name="forward" /><small>10</small></button>
                    <button type="button" aria-label={prefs.muted ? 'Unmute' : 'Mute'} onClick={mute}><Icon name={prefs.muted ? 'mute' : 'sound'} /></button>
                    <input type="range" className="nf-volume" aria-label="Volume" min={0} max={1} step={.05} value={prefs.muted ? 0 : prefs.volume}
                        onChange={event => {
                            const volume = Number(event.target.value);
                            if (video.current) { video.current.volume = volume; video.current.muted = false; }
                            update({volume, muted: false});
                        }} />
                    <span className="nf-time">{timeText(time)} <span>/</span> {duration ? timeText(duration) : '–:––'}</span>
                </div>
                <div className="nf-control-group">
                    {previous && <a className="nf-desktop-control" href={previous} onClick={onEpisodeLink}
                        aria-label="Previous episode"><Icon name="prev" /></a>}
                    {next && <a className="nf-desktop-control" href={next} onClick={onEpisodeLink}
                        aria-label="Next episode"><Icon name="next" /></a>}
                    {openEpisodes && <button type="button" aria-label="Browse episodes" onClick={openEpisodes}><Icon name="episodes" /></button>}
                    <button ref={settingsButton} type="button" aria-expanded={settings} aria-label="Player settings"
                        onClick={() => setSettings(value => !value)}><Icon name="settings" /></button>
                    {showPip && <button type="button" aria-label={pip ? 'Exit picture in picture' : 'Picture in picture'}
                        onClick={() => void picture()}><Icon name="pip" /></button>}
                    {showFull && <button type="button" aria-label={fullscreen ? 'Exit fullscreen' : 'Fullscreen'}
                        onClick={() => void full()}><Icon name="fullscreen" /></button>}
                </div>
            </div>
            {settings && <div className="nf-player-settings" role="group" aria-label="Playback settings">
                <SettingsOptions label="Playback speed" value={prefs.speed}
                    items={speeds.map(speed => ({value: speed, label: speed === 1 ? 'Normal' : speed + '×'}))}
                    change={speed => { update({speed}); syncMedia(); }} />
                {levels.length > 1 && <SettingsOptions label="Video quality" value={quality}
                    items={[{value: -1, label: 'Auto'}, ...levels.map((level, index) => ({value: index,
                        label: level.height ? `${level.height}p` : 'Rendition ' + (index + 1)}))]}
                    change={index => {
                        if (adaptive.current) adaptive.current.currentLevel = index;
                        setQuality(index);
                        const height = levels[index]?.height ?? 0;
                        if ([0, 360, 480, 720, 1080, 1440, 2160].includes(height)) saveAccountChoice({quality: height});
                    }} />}
                {(captionTracks.length > 0 || streamCaptions.length > 0) && <SettingsOptions label="Subtitles"
                    value={subtitleValue} items={[{value: 'off', label: 'Off'},
                        ...captionTracks.map(track => ({value: track.language, label: languageName(track.language)})),
                        ...streamCaptions.map((track, index) => ({value: 'hls-index:' + index,
                            label: track.name || languageName(track.lang ?? '')}))]}
                    change={value => {
                        const streamIndex = value.startsWith('hls-index:') ? Number(value.slice(10)) : -1;
                        if (adaptive.current) adaptive.current.subtitleTrack = streamIndex;
                        update({subtitle: streamIndex < 0 ? value : 'hls:' + (streamCaptions[streamIndex]?.lang ?? '')});
                        const language = streamIndex < 0 ? value : streamCaptions[streamIndex]?.lang;
                        if (language) saveAccountChoice({subtitle: language.toLowerCase()});
                        syncMedia();
                    }} />}
                {streamAudio.length > 1 ? <SettingsOptions label="Audio track" value={streamAudioIndex}
                    items={streamAudio.map((track, index) => ({value: index, label: track.name || languageName(track.lang ?? '')}))}
                    change={index => {
                        if (adaptive.current) adaptive.current.audioTrack = index;
                        setStreamAudioIndex(index);
                        const language = streamAudio[index]?.lang;
                        if (language) saveAccountChoice({audio: language.toLowerCase()});
                    }} /> : audio.length > 1 && <SettingsOptions label="Audio language" value={audio.find(track => track.enabled)?.id}
                    items={audio.map(track => ({value: track.id, label: track.label || languageName(track.language)}))}
                    change={track => {
                        update({audio: track});
                        syncMedia();
                        const language = audio.find(item => item.id === track)?.language;
                        if (language) saveAccountChoice({audio: language.toLowerCase()});
                    }} />}
                {sources && sources.length > 1 && <SettingsOptions label="Playback source" value={sourceId}
                    items={sources.map(item => ({value: item.id, label: item.label}))}
                    change={id => { save(); chooseSource?.(id); }} />}
                {episode && <label className="nf-toggle"><input type="checkbox" checked={autoNext}
                    onChange={event => setAutoNext(event.target.checked)} /> Auto next</label>}
                {preferenceNote && <p role="status">{preferenceNote}</p>}
            </div>}
        </div>
    </div>;
}
