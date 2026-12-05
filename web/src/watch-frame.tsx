import {useRef, useState} from 'react';
import type {WatchTitle} from '../../shared/catalog';
import {FrameImage} from './episode-browser';
import {SynopsisPreview} from './synopsis';
import {ProfileMenu} from './account-ui';

const icons = {
    home: 'm3 10 9-7 9 7v10h-6v-7H9v7H3z', search: 'M21 21l-4.5-4.5M18 10.5a7.5 7.5 0 1 1-15 0 7.5 7.5 0 0 1 15 0Z',
    grid: 'M3 3h7v7H3zm11 0h7v7h-7zM3 14h7v7H3zm11 0h7v7h-7z',
    movie: 'M3 4h18v16H3zM7 4v16m10-16v16M3 9h4m-4 6h4m10-6h4m-4 6h4',
    series: 'M3 5h18v12H3zM9 21h6m-3-4v4', anime: 'm12 2 2.6 7.5L22 12l-7.4 2.5L12 22l-2.6-7.5L2 12l7.4-2.5Z',
    cartoon: 'M12 21a9 9 0 1 0 0-18 9 9 0 0 0 0 18ZM8 14a5 5 0 0 0 8 0M9 9h.01M15 9h.01',
    schedule: 'M3 6h18v15H3zM8 3v6m8-6v6M3 11h18m-13 5h2m4 0h2',
    watchlist: 'M6 3h12v18l-6-4-6 4z', history: 'M3 12a9 9 0 1 1 2.3 6M3 5v7h7m2-6v6l4 2',
    download: 'M12 3v12m-5-5 5 5 5-5M4 16v4h16v-4',
    collapse: 'm13 6-6 6 6 6m5-12-6 6 6 6', expand: 'm6 6 6 6-6 6m5-12 6 6-6 6',
    menu: 'M4 6h16M4 12h16M4 18h16', list: 'M8 6h12M8 12h12M8 18h12M4 6h.01M4 12h.01M4 18h.01',
    share: 'M12 16V3m-5 5 5-5 5 5M5 12H3v9h18v-9h-2', previous: 'm15 5-7 7 7 7', next: 'm9 5 7 7-7 7',
} as const;

export function WatchIcon({name}: {name: keyof typeof icons}) {
    return <svg viewBox="0 0 24 24" aria-hidden="true" fill="none" stroke="currentColor"
        strokeWidth="1.65" strokeLinecap="round" strokeLinejoin="round"><path d={icons[name]} /></svg>;
}

const navigation = [
    ['Home', '/', 'home'], ['Search', '/#quick-q', 'search'], ['Browse', '/#catalogue', 'grid'],
    ['Movies', '/?kind=movie', 'movie'], ['Series', '/?kind=tv', 'series'], ['Anime', '/?kind=anime', 'anime'],
    ['Cartoons', '/?kind=cartoon', 'cartoon'], ['Schedule', '/?schedule=tv', 'schedule'],
    ['Watchlist', '/?library=watchlist', 'watchlist'], ['History', '/?library=history', 'history'],
    ['Downloads', '/?library=downloads', 'download'],
] as const;

export function WatchNavigation({collapsed, toggle, mobileOpen, close, category}: {
    collapsed: boolean; toggle: () => void; mobileOpen: boolean; close: () => void; category: string;
}) {
    return <aside className="nf-watch-sidebar" id="watch-navigation" data-mobile-open={mobileOpen}
        onKeyDown={event => { if (event.key === 'Escape' && mobileOpen) close(); }}>
        <a href="/" className="nf-wordmark" aria-label="Nightframe home">
            <span className="nf-mark" aria-hidden="true" /><span className="nf-watch-nav-text">NIGHTFRAME</span></a>
        <nav aria-label="Nightframe">
            {navigation.map(([name, href, icon]) => <a key={name} href={href} title={name} aria-label={name}
                data-active={name === category || (name === 'Series' && category === 'TV Shows') || undefined}>
                <WatchIcon name={icon} /><span className="nf-watch-nav-text">{name}</span></a>)}
        </nav>
        <div className="nf-watch-profile"><ProfileMenu watch /></div>
        <button className="nf-watch-collapse" type="button" aria-label={collapsed ? 'Expand navigation' : 'Collapse navigation'}
            title={collapsed ? 'Expand navigation' : 'Collapse navigation'} aria-expanded={!collapsed} onClick={toggle}>
            <WatchIcon name={collapsed ? 'expand' : 'collapse'} /><span className="nf-watch-nav-text">Collapse</span>
        </button>
    </aside>;
}

export function WatchInformation({title, runtime, episodic}: {title: WatchTitle; runtime: number; episodic: boolean}) {
    const meta = [title.year, Number.isFinite(runtime) && runtime ? Math.max(1, Math.round(runtime / 60)) + ' min' : '',
        title.rating > 0 ? '★ ' + title.rating.toFixed(1) : ''].filter(Boolean).join(' · ');
    return <section className="nf-watch-information" aria-label={episodic ? 'Series information' : 'Movie information'}>
        <div className="nf-watch-info-heading">
            <div className="nf-watch-poster"><FrameImage src={title.poster_url} /></div>
            <div>
                <div className="nf-meta">{title.category}</div>
                <h2>{title.name}</h2>
                <p className="nf-meta">{meta}</p>
                {title.genres.length > 0 && <p className="nf-watch-genres">{title.genres.map(genre => genre.name).join(' · ')}</p>}
            </div>
        </div>
        <SynopsisPreview item={title} name={title.name} className="nf-watch-synopsis" />
        <a className="nf-watch-info-link" href={'/title/' + title.id}>More info</a>
    </section>;
}

export function WatchShare({name}: {name: string}) {
    const dialog = useRef<HTMLDialogElement>(null);
    const field = useRef<HTMLInputElement>(null);
    const [copied, setCopied] = useState(false);
    async function share() {
        const url = location.href;
        setCopied(false);
        try {
            if (matchMedia('(pointer: coarse)').matches && typeof navigator.share === 'function') {
                await navigator.share({title: name, url});
                return;
            }
            await navigator.clipboard.writeText(url);
            setCopied(true);
        } catch (error) {
            if (error instanceof DOMException && error.name === 'AbortError') return;
            if (field.current) field.current.value = url;
            dialog.current?.showModal();
            field.current?.select();
        }
    }
    return <>
        <button type="button" className="nf-action nf-secondary nf-watch-share" onClick={() => void share()}>
            <WatchIcon name="share" /> {copied ? 'Link copied' : 'Share'}</button>
        <span className="sr-only" role="status">{copied ? 'Link copied' : ''}</span>
        <dialog ref={dialog} className="nf-share-dialog" aria-label="Share this title">
            <form method="dialog"><label>Share link<input ref={field} type="url" readOnly /></label>
                <button type="submit" className="nf-action nf-secondary">Close</button></form>
        </dialog>
    </>;
}
