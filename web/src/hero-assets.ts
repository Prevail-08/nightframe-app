import type {CatalogTitle, RemoteTitle} from '../../shared/catalog';

export interface PreparedSlide {
    title: CatalogTitle;
    backdrop?: HTMLImageElement;
    logo?: HTMLImageElement;
}

type DetailLoader = (title: RemoteTitle, signal: AbortSignal) => Promise<RemoteTitle>;

function decodeImage(url: string, signal: AbortSignal, priority: 'high' | 'low', alt = '') {
    return new Promise<HTMLImageElement | undefined>(resolve => {
        if (signal.aborted) { resolve(undefined); return; }
        const image = new Image();
        image.alt = alt;
        image.decoding = 'async';
        image.fetchPriority = priority;
        const cancel = () => {
            image.removeAttribute('src');
            finish();
        };
        const finish = (decoded?: HTMLImageElement) => {
            signal.removeEventListener('abort', cancel);
            resolve(decoded);
        };
        signal.addEventListener('abort', cancel, {once: true});
        image.src = url;
        image.decode().then(() => finish(image), () => finish());
    });
}

function imageSize(url: string, mode: 'backdrop' | 'logo') {
    if (!url.startsWith('https://image.tmdb.org/t/p/')) return url;
    const small = window.innerWidth < 740;
    const width = mode === 'logo' ? (small ? 300 : 500) : (small ? 780 : 1280);
    return url.replace(/\/w\d+\//, '/w' + width + '/');
}

async function enrich(title: CatalogTitle, signal: AbortSignal, load: DetailLoader) {
    if (!('provider' in title) || signal.aborted) return title;
    const request = new AbortController();
    const cancel = () => request.abort();
    signal.addEventListener('abort', cancel, {once: true});
    const timer = setTimeout(cancel, 1250);
    try {
        const detail = await load(title, request.signal);
        return detail.id === title.id ? detail : title;
    } catch {
        return title;
    } finally {
        signal.removeEventListener('abort', cancel);
        clearTimeout(timer);
    }
}

export async function prepareSlide(
    base: CatalogTitle, signal: AbortSignal, load: DetailLoader, priority: 'high' | 'low',
): Promise<PreparedSlide> {
    const request = new AbortController();
    const cancel = () => request.abort();
    if (signal.aborted) cancel();
    signal.addEventListener('abort', cancel, {once: true});
    const remote = 'provider' in base;
    const timer = setTimeout(cancel, remote ? 2600 : 1500);
    const art = (remote ? base.backdrop_url : '') || base.poster_url;
    try {
        const backdrop = art ? decodeImage(imageSize(art, 'backdrop'), request.signal, priority) : undefined;
        const title = await enrich(base, request.signal, load);
        const logo = 'provider' in title ? title.logo_url : '';
        const [image, titleLogo] = await Promise.all([
            backdrop,
            logo ? decodeImage(imageSize(logo, 'logo'), request.signal, priority, title.name) : undefined,
        ]);
        if (titleLogo) titleLogo.className = 'cinema-title-logo';
        return {title, backdrop: image, logo: titleLogo};
    } finally {
        clearTimeout(timer);
        signal.removeEventListener('abort', cancel);
    }
}
