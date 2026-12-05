import {useCallback, useEffect, useLayoutEffect, useRef, useState} from 'react';
import type {KeyboardEvent, PointerEvent, ReactNode} from 'react';
import type {CatalogTitle, RemoteTitle} from '../../shared/catalog';
import {prepareSlide} from './hero-assets';
import type {PreparedSlide} from './hero-assets';

const slideshowInterval = 7000;
const slideDuration = 850;
const slideEasing = 'cubic-bezier(0.22, 0.72, 0.26, 1)';
const motion = '(prefers-reduced-motion: reduce)';

type Intent = {step: -1 | 1; automatic?: boolean} | {index: number};
type IndexedSlide = PreparedSlide & {index: number};
type Move = {next: IndexedSlide; direction: -1 | 1};

export function HeroLoading() {
    return <section className="cinema-hero cinema-hero-loading" aria-label="Featured titles" aria-busy="true">
        <div className="cinema-hero-scene">
            <p className="cinema-hero-status" role="status">Loading featured titles…</p>
        </div>
    </section>;
}

export function PreparedImage({image, className}: {image: HTMLImageElement; className?: string}) {
    // Mount the already-decoded node. A new img would have to resolve the source and decode again.
    return <span className={className} ref={element => {
        if (element && image.parentNode !== element) element.replaceChildren(image);
    }} />;
}

export function CinematicCarousel({items, loadDetail, renderContent, suspended}: {
    items: CatalogTitle[];
    loadDetail: (title: RemoteTitle, signal: AbortSignal) => Promise<RemoteTitle>;
    renderContent: (slide: PreparedSlide) => ReactNode;
    suspended: boolean;
}) {
    const [playlist, setPlaylist] = useState(items);
    const slides = useRef(playlist);
    const [unavailable, setUnavailable] = useState(false);
    const [active, setActive] = useState<IndexedSlide>();
    const [move, setMove] = useState<Move>();
    const [busy, setBusy] = useState(false);
    const [restart, setRestart] = useState(0);
    const [playing, setPlaying] = useState(() => !matchMedia(motion).matches);
    const [reduced, setReduced] = useState(() => matchMedia(motion).matches);
    const [focused, setFocused] = useState(false);
    const [hovered, setHovered] = useState(false);
    const [dragging, setDragging] = useState(false);
    const [visible, setVisible] = useState(() => !document.hidden);
    const outgoing = useRef<HTMLElement>(null);
    const incoming = useRef<HTMLElement>(null);
    const viewport = useRef<HTMLDivElement>(null);
    const index = useRef(0);
    const gate = useRef(false);
    const queued = useRef<Intent | null>(null);
    const controller = useRef<AbortController | null>(null);
    const waiting = useRef(new Map<number, Promise<IndexedSlide>>());
    const pointer = useRef<{id: number; x: number; y: number} | null>(null);
    const canAuto = playing && !reduced && visible && !focused && !hovered && !dragging && !suspended;
    const allowed = useRef(canAuto);
    const length = playlist.length;

    useLayoutEffect(() => { allowed.current = canAuto; }, [canAuto]);
    useLayoutEffect(() => { slides.current = playlist; }, [playlist]);

    useEffect(() => {
        setPlaylist(previous => {
            const ids = new Set(previous.map(item => item.id));
            const arriving = items.filter(item => !ids.has(item.id));
            return arriving.length ? [...previous, ...arriving] : previous;
        });
    }, [items]);

    const prepare = useCallback((target: number, priority: 'high' | 'low') => {
        const existing = waiting.current.get(target);
        if (existing) return existing;
        const signal = controller.current?.signal;
        if (!signal) return undefined;
        const promise = prepareSlide(slides.current[target], signal, loadDetail, priority).then(slide => {
            if (!slide.backdrop && !signal.aborted) waiting.current.delete(target);
            return {...slide, index: target};
        });
        waiting.current.set(target, promise);
        return promise;
    }, [loadDetail]);

    useEffect(() => {
        const lifetime = new AbortController();
        controller.current = lifetime;
        waiting.current.clear();
        return () => {
            lifetime.abort();
            controller.current = null;
            waiting.current.clear();
        };
    }, []);

    useEffect(() => {
        if (active) return;
        let relevant = true;
        // Give the first two compositions one shared wait. Later arrivals can recover an empty carousel.
        const initial = (unavailable && length > 2 ? [2, 3] : [0, 1])
            .filter(number => number < length).map(number => prepare(number, 'high'));
        void (async () => {
            for (const candidate of initial) {
                const slide = await candidate;
                if (!relevant) return;
                if (!slide?.backdrop) continue;
                index.current = slide.index;
                setActive(slide);
                return;
            }
            setUnavailable(true);
        })();
        return () => { relevant = false; };
    }, [active, length, prepare, unavailable]);

    useEffect(() => {
        const preference = matchMedia(motion);
        const handleMotion = () => {
            setReduced(preference.matches);
            if (preference.matches) setPlaying(false);
        };
        const handleVisibility = () => setVisible(!document.hidden);
        preference.addEventListener('change', handleMotion);
        document.addEventListener('visibilitychange', handleVisibility);
        return () => {
            preference.removeEventListener('change', handleMotion);
            document.removeEventListener('visibilitychange', handleVisibility);
        };
    }, []);

    useEffect(() => {
        if (active && length > 1) void prepare((active.index + 1) % length, 'low');
    }, [active, length, prepare]);

    const navigate = useCallback((intent: Intent) => {
        if (length < 2) return;
        if (gate.current) {
            if (!('automatic' in intent && intent.automatic)) queued.current = intent;
            return;
        }
        const previous = index.current;
        const target = 'index' in intent ? intent.index : (previous + intent.step + length) % length;
        if (target === previous) { setRestart(value => value + 1); return; }
        const distance = (target - previous + length) % length;
        const direction = 'step' in intent ? intent.step : distance <= length / 2 ? 1 : -1;
        const signal = controller.current?.signal;
        if (!signal) return;
        const automatic = 'automatic' in intent && intent.automatic;
        gate.current = true;
        setBusy(true);
        void (async () => {
            let next = await prepare(target, 'high');
            for (let offset = 1; automatic && !next?.backdrop && offset < length - 1 && allowed.current && !signal.aborted; offset++) {
                next = await prepare((target + offset) % length, 'high');
            }
            if (signal.aborted) return;
            if (!next?.backdrop || (automatic && !allowed.current)) {
                gate.current = false;
                setBusy(false);
                return;
            }
            // Focus remains on the controls when navigation removes a focused link from a slide.
            if (outgoing.current?.contains(document.activeElement)) {
                viewport.current?.parentElement?.querySelector<HTMLElement>('[data-carousel-next]')?.focus();
            }
            setMove({next, direction});
        })();
    }, [length, prepare]);

    useEffect(() => {
        if (busy || !active || !queued.current) return;
        const intent = queued.current;
        queued.current = null;
        navigate(intent);
    }, [active, busy, navigate]);

    const running = Boolean(active && canAuto && !busy && length > 1);
    useEffect(() => {
        if (!running) return;
        const timer = setTimeout(() => navigate({step: 1, automatic: true}), slideshowInterval);
        return () => clearTimeout(timer);
    }, [active, navigate, restart, running]);

    useLayoutEffect(() => {
        if (!move) return;
        let canceled = false;
        const finish = () => {
            if (canceled) return;
            index.current = move.next.index;
            setActive(move.next);
            setMove(undefined);
            gate.current = false;
            setBusy(false);
        };
        if (reduced || !incoming.current || !outgoing.current) {
            finish();
            return;
        }
        const options = {duration: slideDuration, easing: slideEasing, fill: 'forwards'} as const;
        const translate = (percent: number) => 'translate3d(' + percent + '%, 0, 0)';
        const leave = outgoing.current.animate([
            {transform: translate(0)}, {transform: translate(-100 * move.direction)},
        ], options);
        const enter = incoming.current.animate([
            {transform: translate(100 * move.direction)}, {transform: translate(0)},
        ], options);
        enter.finished.then(finish, () => {});
        return () => {
            canceled = true;
            leave.cancel();
            enter.cancel();
        };
    }, [move, reduced]);

    function keys(event: KeyboardEvent) {
        if (event.altKey || event.ctrlKey || event.metaKey || !['ArrowLeft', 'ArrowRight'].includes(event.key)) return;
        event.preventDefault();
        navigate({step: event.key === 'ArrowLeft' ? -1 : 1});
    }

    function startSwipe(event: PointerEvent) {
        if (event.pointerType === 'mouse' || !event.isPrimary ||
            (event.target as HTMLElement).closest('a,button')) return;
        pointer.current = {id: event.pointerId, x: event.clientX, y: event.clientY};
        setDragging(true);
    }

    function stopSwipe(event: PointerEvent, canceled = false) {
        const start = pointer.current;
        if (!start || start.id !== event.pointerId) return;
        pointer.current = null;
        setDragging(false);
        const x = event.clientX - start.x;
        const y = event.clientY - start.y;
        if (!canceled && Math.abs(x) >= 45 && Math.abs(x) > Math.abs(y) * 1.25) navigate({step: x < 0 ? 1 : -1});
    }

    if (!active) return unavailable ? <section className="cinema-intro"><h1>Discover</h1>
        <p>Featured artwork is temporarily unavailable.</p><a href="/?library=local">Open your local library</a>
    </section> : <HeroLoading />;
    const displayed = move ? [active, move.next] : [active];
    return <section className="cinema-hero" aria-label="Featured titles" aria-roledescription="carousel"
        data-hero-state={move ? 'sliding' : busy ? 'preparing' : 'ready'} onKeyDown={keys}>
        <div className="cinema-hero-viewport" ref={viewport}
            onFocusCapture={() => setFocused(true)}
            onBlurCapture={event => { if (!event.currentTarget.contains(event.relatedTarget)) setFocused(false); }}
            onPointerEnter={event => { if (event.pointerType === 'mouse') setHovered(true); }}
            onPointerLeave={event => { if (event.pointerType === 'mouse') setHovered(false); }}
            onPointerDown={startSwipe} onPointerUp={event => stopSwipe(event)}
            onPointerCancel={event => stopSwipe(event, true)}>
            {displayed.map((slide, position) => <article
                key={slide.title.id} className="cinema-hero-scene" ref={position === 0 ? outgoing : incoming}
                data-hero-id={slide.title.id} data-slide-phase={position === 0 ? 'active' : 'incoming'}
                data-direction={move?.direction} aria-hidden={position !== 0 || undefined} inert={position !== 0}>
                {slide.backdrop && <PreparedImage image={slide.backdrop} className="cinema-art backdrop" />}
                {renderContent(slide)}
            </article>)}
        </div>
        <p className="sr-only" aria-live={running ? 'off' : 'polite'}>{active.title.name}, {active.index + 1} of {length}</p>
        {length > 1 && <div className="cinema-hero-controls" aria-label="Carousel controls">
            <button className="nf-icon-button" onClick={() => navigate({step: -1})} aria-label="Previous featured title">‹</button>
            <div className="cinema-progress" aria-label="Go to featured title">
                {playlist.map((item, number) => <button key={item.id} type="button" onClick={() => navigate({index: number})}
                    aria-label={'Show ' + item.name} aria-current={number === active.index ? 'true' : undefined}>
                    <span key={number === active.index ? restart : 0} className={number === active.index && running ? 'running' : ''} />
                </button>)}
            </div>
            <button className="nf-icon-button" data-carousel-next onClick={() => navigate({step: 1})}
                aria-label="Next featured title">›</button>
            <button className="nf-icon-button playback-toggle" onClick={() => setPlaying(value => !value)}
                aria-label={playing && !reduced ? 'Pause carousel' : 'Start carousel'} disabled={reduced}>
                {playing && !reduced ? 'Ⅱ' : '▶'}
            </button>
        </div>}
    </section>;
}

