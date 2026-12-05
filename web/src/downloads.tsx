import {useEffect, useRef, useState} from 'react';
import {createRoot} from 'react-dom/client';
import {createPlaybackClient} from '../../shared/api';
import type {DownloadItem, DownloadOptions, DownloadVariant, LibraryId} from '../../shared/catalog';
import {readStorage, storeValue} from './viewing-library';
import {account, libraryId, recordAccountDownload, useAccount} from './account-state';

type Status = 'requested' | 'in progress' | 'completed' | 'failed' | 'cancelled';
type Transfer = {
    id: string; titleId: LibraryId; title: string; filename: string; status: Status;
    bytes: number; total: number | null; artwork: string | null; managed: boolean; updated: number; error?: string;
    owner?: string; accountOnly?: boolean;
};
type FilePicker = (options: {suggestedName: string}) => Promise<FileSystemFileHandle>;
type Coordinate = {season: number; episode: number};
type Choice = {item: DownloadItem; variant: DownloadVariant};
const journalKey = 'nightframe.downloads.v1';
const client = createPlaybackClient();
const active = new Map<string, {controller: AbortController; row: Transfer}>();
const libraryUrl = '/?library=downloads';
const picker = () => (window as Window & {showSaveFilePicker?: FilePicker}).showSaveFilePicker;
const byteFormat = new Intl.NumberFormat(undefined, {maximumFractionDigits: 1});
const statusNames: Record<Status, string> = {
    requested: 'Requested', 'in progress': 'In progress', completed: 'Completed', failed: 'Failed', cancelled: 'Cancelled',
};

function size(bytes: number) {
    if (bytes < 1024) return bytes + ' B';
    const unit = bytes >= 1024 ** 3 ? 3 : bytes >= 1024 ** 2 ? 2 : 1;
    return byteFormat.format(bytes / 1024 ** unit) + ' ' + ['B', 'KiB', 'MiB', 'GiB'][unit];
}

const ownerKey = (owner?: string) => owner ? journalKey + '.account.' + owner : journalKey;

function deviceTransfers(owner?: string) {
    const rows = readStorage<Transfer[]>(ownerKey(owner), []);
    return Array.isArray(rows) ? rows.filter(row => row && typeof row.id === 'string' && Object.hasOwn(statusNames, row.status)) : [];
}

export function clearDeviceDownloadHistory(owner: string) {
    try { localStorage.removeItem(ownerKey(owner)); } catch { /* The browser may deny access to storage. */ }
}

function save(row: Transfer) {
    row.updated = Date.now();
    storeValue(ownerKey(row.owner), [row, ...deviceTransfers(row.owner).filter(entry => entry.id !== row.id)].slice(0, 100));
    window.dispatchEvent(new Event('nightframe:downloads'));
}

function transfer(titleId: LibraryId, item: DownloadItem, filename: string, total: number | null, managed: boolean): Transfer {
    return {id: crypto.randomUUID(), titleId, title: item.episode_name ?? item.name, filename, total, artwork: item.artwork,
        bytes: 0, updated: Date.now(), managed, status: 'requested', owner: account().session?.profile?.device_key};
}

window.addEventListener('pagehide', () => {
    for (const {controller, row} of active.values()) {
        controller.abort();
        row.status = 'cancelled';
        save(row);
    }
});

function useTransfers() {
    const current = useAccount();
    const owner = current.session?.profile?.device_key;
    const [, setVersion] = useState(0);
    useEffect(() => {
        const refresh = () => setVersion(value => value + 1);
        window.addEventListener('nightframe:downloads', refresh);
        window.addEventListener('storage', refresh);
        return () => {
            window.removeEventListener('nightframe:downloads', refresh);
            window.removeEventListener('storage', refresh);
        };
    }, []);
    const device = deviceTransfers(owner);
    const present = new Set(device.map(row => row.id));
    const synced: Transfer[] = (current.library?.downloads ?? []).filter(row => !present.has(row.request_id)).map(row => ({
        id: row.request_id, titleId: libraryId(row.identifier), title: row.label, filename: row.filename,
        bytes: 0, total: null, artwork: row.artwork, managed: false, updated: row.requested_at,
        status: 'requested', accountOnly: true, owner,
    }));
    return [...device, ...synced].sort((a, b) => b.updated - a.updated);
}

async function saveFile(titleId: LibraryId, {item, variant}: Choice, onRequest: (id: string) => void) {
    const choose = picker();
    if (!choose || active.size) return;
    const row = transfer(titleId, item, variant.filename, variant.size_bytes, true);
    const controller = new AbortController();
    active.set(row.id, {controller, row});
    save(row);
    if (row.owner) recordAccountDownload({request_id: row.id, source_id: variant.source_id, subtitle: null});
    onRequest(row.id);
    const heartbeat = window.setInterval(() => save(row), 10000);
    let file: FileSystemWritableFileStream | undefined;
    try {
        const destination = await choose.call(window, {suggestedName: row.filename});
        controller.signal.throwIfAborted();
        const response = await fetch(variant.url, {signal: controller.signal, credentials: 'omit', redirect: 'error'});
        if (!response.ok || !response.body || response.status !== 200) throw new Error('The file is unavailable.');
        file = await destination.createWritable();
        row.status = 'in progress';
        save(row);
        const reader = response.body.getReader();
        let lastUpdate = 0;
        try {
            for (;;) {
                controller.signal.throwIfAborted();
                const chunk = await reader.read();
                if (chunk.done) break;
                await file.write(new Uint8Array(chunk.value));
                row.bytes += chunk.value.byteLength;
                if (row.total !== null && row.bytes > row.total) throw new Error('The file exceeds its verified size.');
                if (performance.now() - lastUpdate > 250) {
                    save(row);
                    lastUpdate = performance.now();
                }
            }
        } finally {
            await reader.cancel().catch(() => {});
        }
        if (!row.bytes || (row.total !== null && row.bytes !== row.total)) throw new Error('The transfer ended before the file was complete.');
        controller.signal.throwIfAborted();
        await file.close();
        file = undefined;
        row.status = 'completed';
    } catch (error) {
        await file?.abort().catch(() => {});
        row.status = controller.signal.aborted || (error instanceof DOMException && error.name === 'AbortError') ? 'cancelled' : 'failed';
        row.error = row.status === 'failed' ? 'The file could not be saved. Check the source or your connection and try again.' : undefined;
    } finally {
        window.clearInterval(heartbeat);
        active.delete(row.id);
        save(row);
    }
}

const itemKey = ({season, episode}: DownloadItem) => `${season ?? 'movie'}:${episode ?? ''}`;
const episodeLabel = (item: DownloadItem) => item.episode == null ? item.name
    : `${item.season === 0 ? '' : 'S' + item.season + ' · '}Episode ${item.episode}${item.episode_name ? ' · ' + item.episode_name : ''}`;
const format = (variant: DownloadVariant) => [variant.height ? variant.height + 'p' : 'Original', variant.format.toUpperCase(),
    variant.size_bytes ? size(variant.size_bytes) : 'Size unavailable', variant.delivery === 'cors' ? 'Direct CDN' : '',
    variant.label.endsWith(' · 60 fps remaster') ? '60 fps remaster' : ''].filter(Boolean).join(' · ');

function Art({src}: {src: string | null}) {
    const [failed, fail] = useState(false);
    return src && !failed ? <img src={src} alt="" onError={() => fail(true)} /> : null;
}

function DownloadDialog({options, close}: {options: DownloadOptions; close: () => void}) {
    const modal = useRef<HTMLDialogElement>(null);
    const items = options.items;
    const episodic = items[0].episode != null;
    const seasons = [...new Set(items.map(item => item.season))];
    const [season, setSeason] = useState(seasons[0]);
    const visible = items.filter(item => item.season === season);
    const [selected, select] = useState<string[]>(items.length === 1 ? [itemKey(items[0])] : []);
    const [variants, setVariants] = useState<Record<string, number>>({});
    const [queue, setQueue] = useState<Choice[]>([]);
    const [requestId, setRequestId] = useState<string>();
    const rows = useTransfers();
    const hasPicker = Boolean(picker());
    const available = (item: DownloadItem) => item.variants.filter(variant => hasPicker || variant.delivery === 'attachment');
    const ready = visible.filter(item => available(item).length);
    function choiceFor(item: DownloadItem, candidates: DownloadVariant[]) {
        return candidates.find(variant => variant.source_id === variants[itemKey(item)])
            ?? candidates.find(variant => variant.delivery === 'attachment') ?? candidates[0];
    }
    const selectedChoices = ready.filter(item => selected.includes(itemKey(item))).map(item => ({
        item, variant: choiceFor(item, available(item)),
    }));
    const current = items[0];
    useEffect(() => { modal.current?.showModal(); }, []);
    function handoff(item: DownloadItem, filename: string, bytes: number | null, source_id: number, subtitle: number | null = null) {
        const row = transfer(options.title_id, item, filename, bytes, false);
        save(row);
        if (row.owner) recordAccountDownload({request_id: row.id, source_id, subtitle});
        setRequestId(row.id);
    }
    function buttons(choice: Choice, advance?: () => void) {
        const {item, variant} = choice;
        return <div className="nf-download-actions">
            {variant.delivery === 'attachment' && <a className="nf-action nf-primary" href={variant.url} download={variant.filename}
                onClick={() => {
                    handoff(item, variant.filename, variant.size_bytes, variant.source_id);
                    if (advance) window.setTimeout(advance, 0);
                }}>Download file</a>}
            {hasPicker && <button type="button" className={'nf-action ' + (variant.delivery === 'cors' ? 'nf-primary' : 'nf-secondary')}
                disabled={active.size > 0} onClick={() => {
                    void saveFile(options.title_id, choice, setRequestId);
                    advance?.();
                }}>Save with progress</button>}
            {variant.subtitles.map(track => <a key={track.url} className="nf-action nf-secondary" href={track.url}
                onClick={() => handoff(item, variant.filename.replace(/\.[^.]+$/, '.' + track.language + '.vtt'), null, variant.source_id,
                    Number(new URL(track.url, location.origin).searchParams.get('subtitle')))}>
                {track.language.toUpperCase()} subtitles</a>)}
        </div>;
    }
    function selector(item: DownloadItem) {
        const key = itemKey(item);
        const candidates = available(item);
        const variant = choiceFor(item, candidates);
        if (!variant) return <p className="nf-meta">This download requires a browser that can save directly to a file.</p>;
        return <fieldset className="nf-download-variants">
            <legend>Video quality</legend>
            {candidates.map(candidate => <label key={candidate.source_id}>
                <input type="radio" name={'quality-' + key} checked={variant.source_id === candidate.source_id}
                    onChange={() => setVariants(previous => ({...previous, [key]: candidate.source_id}))} />
                <span>{format(candidate)}</span></label>)}
            {!!variant.audio_tracks.length && <p className="nf-meta">
                Audio · {variant.audio_tracks.map(track => track.name || track.language).filter(Boolean).join(', ')}
            </p>}
        </fieldset>;
    }
    const latest = rows.find(row => row.id === requestId);
    const working = latest && active.has(latest.id);
    return <dialog ref={modal} className="nf-download-dialog" aria-labelledby="nf-download-title" onClose={close}
        onClick={event => { if (event.target === event.currentTarget) modal.current?.close(); }}>
        <div className="nf-download-shell">
            <header className="nf-download-heading">
                <Art src={current.artwork} />
                <div><h2 id="nf-download-title">{episodic && items.length > 1 ? 'Download episodes' : 'Download'}</h2>
                    <p>{current.name}{episodic && items.length === 1 ? ' · ' + episodeLabel(current) : ''}</p></div>
                <button type="button" aria-label="Close downloads" className="nf-download-close" onClick={() => modal.current?.close()}>×</button>
            </header>
            {queue.length > 0 ? <section className="nf-download-queue">
                <h3>{episodeLabel(queue[0].item)}</h3><p>{format(queue[0].variant)}</p>
                <p className="nf-meta">{queue.length} {queue.length === 1 ? 'file' : 'files'} left. Start each file individually.</p>
                {buttons(queue[0], () => setQueue(previous => previous.slice(1)))}
                <button type="button" className="nf-action nf-secondary" onClick={() => setQueue([])}>Return to selection</button>
            </section> : !episodic || items.length === 1 ? <>
                {selector(current)}
                {selectedChoices[0] && buttons(selectedChoices[0])}
            </> : <>
                {seasons.length > 1 && <label className="nf-download-season">Season<select value={season ?? ''} onChange={event => {
                    setSeason(Number(event.target.value)); select([]);
                }}>{seasons.map(value => <option key={value} value={value ?? ''}>{value === 0 ? 'Original episode order' : 'Season ' + value}</option>)}</select></label>}
                <div className="nf-download-actions">
                    <button type="button" className="nf-action nf-secondary" onClick={() => select(ready.map(itemKey))} disabled={!ready.length}>
                        Select all in season</button>
                    <button type="button" className="nf-action nf-secondary" onClick={() => select([])} disabled={!selected.length}>Clear selection</button>
                </div>
                <ul className="nf-download-episodes">{visible.map(item => {
                    const key = itemKey(item);
                    return <li key={key}>
                        <label><input type="checkbox" checked={selected.includes(key)} disabled={!available(item).length} onChange={event =>
                            select(event.target.checked ? [...selected, key] : selected.filter(value => value !== key))} />
                            {episodeLabel(item)}</label>
                        {selected.includes(key) && selector(item)}
                    </li>;
                })}</ul>
                <button type="button" className="nf-action nf-primary" disabled={!selectedChoices.length}
                    onClick={() => setQueue(selectedChoices)}>Continue with {selectedChoices.length} selected</button>
            </>}
            {latest && <div className="nf-download-result">
                <p role="status">{statusNames[latest.status]}{latest.error ? ' · ' + latest.error : ''}</p>
                {working && latest.status === 'in progress' && <progress aria-label="Download progress"
                    value={latest.total ? latest.bytes : undefined} max={latest.total ?? undefined} />}
                {working && <button type="button" className="nf-action nf-secondary"
                    onClick={() => active.get(latest.id)?.controller.abort()}>Cancel transfer</button>}
            </div>}
            <footer><a href={libraryUrl} target={working ? '_blank' : undefined} rel={working ? 'noopener' : undefined}>Open Downloads</a>
                {working && <span>Keep this tab open while saving.</span>}
            </footer>
        </div>
    </dialog>;
}

export function DownloadButton({id, coordinate, text = 'Download'}: {id: LibraryId; coordinate?: Coordinate; text?: string}) {
    const [options, setOptions] = useState<DownloadOptions>();
    const [open, setOpen] = useState(false);
    const season = coordinate?.season;
    const episode = coordinate?.episode;
    useEffect(() => {
        const request = new AbortController();
        setOptions(undefined);
        setOpen(false);
        client.downloads(id, season != null && episode != null ? {season, episode} : undefined, request.signal)
            .then(value => { if (!request.signal.aborted) setOptions(value); }).catch(() => {});
        return () => request.abort();
    }, [id, season, episode]);
    if (!options?.items.length) return null;
    return <><button type="button" className="nf-action nf-secondary" onClick={() => setOpen(true)}>{text}</button>
        {open && <DownloadDialog options={options} close={() => setOpen(false)} />}</>;
}

function DownloadsLibrary() {
    const rows = useTransfers();
    const current = useAccount();
    return <section className="container catalog nf-download-library">
        <header><h1>Downloads</h1><p>{current.session?.profile ? 'Account requests and this browser’s transfers.' : 'Download requests from this browser.'}</p></header>
        {rows.length === 0 && <p className="notice">Download a film or episode to see it here.</p>}
        <ul>{rows.map(row => {
            const running = active.has(row.id);
            const interrupted = row.managed && !running && Date.now() - row.updated > 120000 &&
                (row.status === 'requested' || row.status === 'in progress');
            return <li key={row.id}>
                <Art src={row.artwork} />
                <div className="nf-download-entry"><h2><a href={'/title/' + row.titleId}>{row.title}</a></h2>
                    <p>{row.filename}</p>
                    <span className="nf-download-status">{statusNames[interrupted ? 'cancelled' : row.status]}</span>
                    {row.accountOnly ? <p>Synced request. Check the device that started the download for its file.</p>
                        : !row.managed && row.status === 'requested' && <p>Check your browser’s downloads for progress and completion.</p>}
                    {interrupted && <p>The browser left before this transfer finished.</p>}
                    {row.error && <p role="status">{row.error}</p>}
                    {!interrupted && row.status === 'in progress' && <div>
                        <progress aria-label={'Progress for ' + row.filename} value={row.total ? row.bytes : undefined} max={row.total ?? undefined} />
                        <p>{size(row.bytes)}{row.total ? ' of ' + size(row.total) : ''}</p>
                    </div>}
                </div>
                {running && <button type="button" className="nf-action nf-secondary" onClick={() => active.get(row.id)?.controller.abort()}>Cancel transfer</button>}
            </li>;
        })}</ul>
    </section>;
}

export function mountDownloads(container: HTMLElement) {
    createRoot(container).render(<DownloadsLibrary />);
}
