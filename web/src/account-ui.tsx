import {useEffect, useRef, useState} from 'react';
import type {FormEvent, ReactNode} from 'react';
import {createRoot} from 'react-dom/client';
import type {Preferences, ProgressDraft} from '../../shared/account';
import type {CatalogTitle, LibraryId, LocalTitle, RemoteId} from '../../shared/catalog';
import {createCatalogClient} from '../../shared/api';
import {accountApi, announceSessionChange, applySettings, catalogueRegion, identity, refreshAccount, signOut, useAccount} from './account-state';
import {continueEntry, libraryHistory, readStorage, remoteContinueEntry, removeContinue, useLibraryRefresh, watchLink} from './viewing-library';
import {clearDeviceDownloadHistory} from './downloads';
import type {Progress} from './viewing-library';

const lists = [
    ['My Library', '/?library=mine'], ['Watchlist', '/?library=watchlist'], ['Continue watching', '/?library=continue'],
    ['Viewing history', '/?library=history'], ['Downloads', '/?library=downloads'], ['Account settings', '/account/settings'],
] as const;
const profileApi = createCatalogClient('', fetch, catalogueRegion);
const safeId = (value: unknown): value is LibraryId => (typeof value === 'number' && Number.isSafeInteger(value) && value > 0) ||
    (typeof value === 'string' && /^(tmdb-(?:movie|tv)|anilist|tvmaze)-[1-9][0-9]{0,9}$/.test(value));
const message = (error: unknown) => error instanceof Error && error.name === 'Error' && error.message !== 'Failed to fetch'
    ? error.message : 'The request could not be completed. Check your connection and try again.';

function nextPath() {
    const next = new URLSearchParams(location.search).get('next');
    if (next?.startsWith('/') && !next.startsWith('//') && (!next.startsWith('/account/') || next === '/account/settings')) {
        const url = new URL(next, location.origin);
        if (url.origin === location.origin) return url.pathname + url.search + url.hash;
    }
    return '/?library=mine';
}
function accountHref(name: string) {
    return '/account/' + name + '?next=' + encodeURIComponent(nextPath());
}

export function ProfileMenu({watch = false}: {watch?: boolean}) {
    const current = useAccount();
    const menu = useRef<HTMLDetailsElement>(null);
    const [issue, setIssue] = useState('');
    const profile = current.session?.profile;
    useEffect(() => {
        const close = (event: PointerEvent) => { if (menu.current?.open && !menu.current.contains(event.target as Node)) menu.current.open = false; };
        document.addEventListener('pointerdown', close);
        return () => document.removeEventListener('pointerdown', close);
    }, []);
    if (!profile) return <a className="nf-profile-signin" href={'/account/signin?next=' + encodeURIComponent(
        location.pathname.startsWith('/account/') ? '/?library=mine' : location.pathname + location.search)}>Sign in</a>;
    const initials = profile.display_name.trim().split(/\s+/).slice(0, 2).map(word => Array.from(word)[0]).join('').toUpperCase();
    return <details ref={menu} className={'nf-profile' + (watch ? ' nf-profile-watch' : '')}
        onKeyDown={event => {
            if (event.key === 'Escape' && menu.current?.open) {
                menu.current.open = false;
                menu.current.querySelector('summary')?.focus();
            }
        }}>
        <summary aria-label="Profile menu"><span className="nf-account-initials" aria-hidden="true">{initials}</span>
            <span className="nf-profile-name">{profile.display_name}</span><span aria-hidden="true">⌄</span></summary>
        <div className="nf-profile-links">
            <strong>{profile.display_name}</strong>
            {lists.map(([label, href]) => <a key={href} href={href}>{label}</a>)}
            <button type="button" onClick={() => void signOut().then(() => location.assign('/'))
                .catch(error => setIssue(message(error)))}>Sign out</button>
            {(issue || current.issue) && <p role="status">{issue || current.issue} <button type="button" onClick={() =>
                void refreshAccount(true)}>Retry sync</button></p>}
        </div>
    </details>;
}

export function mountProfile(container: HTMLElement) { createRoot(container).render(<ProfileMenu />); }

function useForm() {
    const [busy, setBusy] = useState(false);
    const [status, setStatus] = useState('');
    const [failed, setFailed] = useState(false);
    async function run(job: () => Promise<void>) {
        setBusy(true);
        setStatus('');
        setFailed(false);
        try { await job(); }
        catch (error) { setStatus(message(error)); setFailed(true); }
        finally { setBusy(false); }
    }
    return {busy, status, setStatus, failed, run};
}

function Notice({form}: {form: ReturnType<typeof useForm>}) {
    return form.status ? <p className={form.failed ? 'nf-account-error' : 'nf-account-status'} role={form.failed ? 'alert' : 'status'}>{form.status}</p> : null;
}

const submit = (form: ReturnType<typeof useForm>, fn: (values: FormData) => Promise<void>) => (event: FormEvent<HTMLFormElement>) => {
    event.preventDefault();
    const values = new FormData(event.currentTarget);
    void form.run(() => fn(values));
};
const value = (form: FormData, key: string) => String(form.get(key) ?? '');

function Field({label, name, kind = 'text', autoComplete, min, max = 128}: {
    label: string; name: string; kind?: string; autoComplete?: string; min?: number; max?: number;
}) {
    return <label>{label}<input name={name} type={kind} autoComplete={autoComplete} minLength={min} maxLength={max} required /></label>;
}

function Shell({title, detail, children}: {title: string; detail?: string; children: ReactNode}) {
    return <section className="nf-account-shell">
        <div className="nf-account-form"><h1>{title}</h1>{detail && <p className="nf-account-note">{detail}</p>}{children}</div>
        <div className="nf-account-art"><img src="/media/open/spring.png" alt="" /><span>Spring · Blender Studio</span></div>
    </section>;
}

function deviceLibrary() {
    return {saved: readStorage<unknown[]>('nightframe.watchlist', []), played: readStorage<Record<string, Progress>>('nightframe.progress.v1', {})};
}

async function importGuest() {
    const {saved, played} = deviceLibrary();
    const rows = Object.values(played ?? {}).filter(entry => entry && safeId(entry.titleId)).slice(0, 300);
    let catalogue: LocalTitle[] = [];
    if (rows.some(entry => typeof entry.titleId === 'number' && entry.episodeId != null && entry.number == null)) {
        const response = await fetch('/api/catalog');
        if (!response.ok) throw new Error('The device catalogue could not be read. Try again.');
        catalogue = (await response.json()).titles;
    }
    const progress: (ProgressDraft & {watched_at: number})[] = rows.flatMap(row => {
        const season = row.season;
        const episode = row.number ?? (row.episodeId == null ? null : typeof row.titleId === 'number'
            ? catalogue.find(title => title.id === row.titleId)?.episodes.find(ep => ep.id === row.episodeId)?.number
            : row.episodeId % 100000);
        if (row.episodeId != null && (season == null || episode == null)) return [];
        return [{identifier: identity(row.titleId), season, episode: episode ?? null, position: row.position,
            duration: row.duration, completed: row.completed, watched_at: row.watchedAt}];
    });
    await accountApi.merge(Array.isArray(saved) ? saved.filter(safeId).slice(0, 500).map(identity) : [], progress);
}

function Login({registration}: {registration: boolean}) {
    const form = useForm();
    const [merge, setMerge] = useState(false);
    const title = registration ? 'Create your account' : 'Sign in';
    async function authenticate(values: FormData) {
        const credentials = {email: value(values, 'email'), password: value(values, 'password')};
        if (registration) await accountApi.register({...credentials, display_name: value(values, 'display_name')});
        else await accountApi.login(credentials);
        announceSessionChange();
        const {saved, played} = deviceLibrary();
        if ((Array.isArray(saved) && saved.some(safeId)) || Object.keys(played ?? {}).length) {
            setMerge(true);
            void refreshAccount(true);
        } else location.replace(nextPath());
    }
    if (merge) return <Shell title="Bring your library with you" detail="Import saved titles and viewing progress from this browser. Existing account activity takes priority.">
        <div className="nf-account-actions"><button type="button" className="nf-action nf-primary" disabled={form.busy}
            onClick={() => void form.run(async () => { await importGuest(); location.replace(nextPath()); })}>Import this browser’s library</button>
            <a className="nf-action nf-secondary" href={nextPath()}>Keep separate</a></div><Notice form={form} />
    </Shell>;
    return <Shell title={title} detail={registration ? 'Save your watchlist and pick up where you left off on another device.' : 'Pick up where you left off.'}>
        <form onSubmit={submit(form, authenticate)}>
            {registration && <Field label="Display name" name="display_name" autoComplete="nickname" max={60} />}
            <Field label="Email address" name="email" kind="email" autoComplete="username" max={254} />
            <Field label="Password" name="password" kind="password" min={registration ? 12 : undefined}
                autoComplete={registration ? 'new-password' : 'current-password'} />
            {registration && <p className="nf-account-note">Use at least 12 characters.</p>}
            <Notice form={form} />
            <button type="submit" className="nf-action nf-primary" disabled={form.busy}>{form.busy ? 'Please wait…' : title}</button>
        </form>
        <div className="nf-account-links">
            {!registration && <a href="/account/recover">Forgot password?</a>}
            <a href={accountHref(registration ? 'signin' : 'register')}>{registration ? 'Sign in instead' : 'Create an account'}</a>
            <a href="/">Browse as a guest</a>
        </div>
    </Shell>;
}

function Recovery({mode}: {mode: 'recover' | 'reset' | 'verify'}) {
    const form = useForm();
    const current = useAccount();
    const [token] = useState(() => new URLSearchParams(location.hash.slice(1)).get('token') ?? '');
    const [finished, finish] = useState(false);
    useEffect(() => { if (location.hash) history.replaceState(null, '', location.pathname + location.search); }, []);
    const mail = current.session?.mail_mode;
    const title = mode === 'reset' ? 'Choose a new password' : mode === 'verify' ? 'Verify your email' : 'Recover your password';
    function go(values: FormData) {
        if (mode === 'recover') return accountApi.recover(value(values, 'email'));
        if (mode === 'verify') return accountApi.verify(token);
        return accountApi.reset(token, value(values, 'password'));
    }
    return <Shell title={title}>
        {mode === 'recover' && mail === 'disabled' && <p className="nf-account-note">Email delivery is disabled on this instance.</p>}
        {mode === 'recover' && mail === 'outbox' && <p className="nf-account-note">Development mail goes to the local outbox.</p>}
        {mode !== 'recover' && !token && <p role="alert">Open the private link from your message.</p>}
        {!finished && (mode === 'recover' ? mail !== 'disabled' : Boolean(token)) && <form onSubmit={submit(form, async values => {
            await go(values);
            if (mode === 'reset') announceSessionChange();
            finish(true);
            form.setStatus(mode === 'verify' ? 'Email verified.' : mode === 'reset' ? 'Password changed. Sign in again.'
                : mail === 'outbox' ? 'If the address is verified, check the development outbox.' :
                    'If this address is verified, a recovery link has been requested.');
        })}>
            {mode === 'recover' && <Field label="Email address" name="email" kind="email" autoComplete="username" max={254} />}
            {mode === 'reset' && <Field label="New password" name="password" kind="password" autoComplete="new-password" min={12} />}
            <button type="submit" className="nf-action nf-primary" disabled={form.busy}>
                {mode === 'recover' ? 'Request recovery link' : mode === 'reset' ? 'Reset password' : 'Verify email'}</button>
        </form>}
        <Notice form={form} />
        <div className="nf-account-links"><a href={mode === 'verify' ? '/account/settings' : '/account/signin'}>
            {mode === 'verify' ? 'Open account settings' : 'Back to sign in'}</a></div>
    </Shell>;
}

function Settings() {
    const current = useAccount();
    const profile = current.session?.profile;
    const prefs = current.library?.preferences;
    const settings = useForm();
    const password = useForm();
    const deleteForm = useForm();
    const verify = useForm();
    if (!profile) return <Shell title="Account settings"><a className="nf-action nf-primary"
        href="/account/signin?next=/account/settings">Sign in</a>{current.issue && <p role="status">{current.issue}</p>}</Shell>;
    const mail = current.session?.mail_mode;
    return <section className="container nf-account-settings">
        <div className="nf-account-settings-header"><h1>Account settings</h1><p>{profile.email} · {profile.email_verified ? 'Verified email' : 'Email awaiting verification'}</p></div>
        {!profile.email_verified && mail !== 'disabled' && <div className="nf-account-verify"><button className="nf-action nf-secondary" type="button"
            disabled={verify.busy} onClick={() => void verify.run(async () => {
                await accountApi.requestVerification();
                verify.setStatus(mail === 'outbox' ? 'Check the local development outbox.' : 'Verification link requested.');
            })}>Request verification link</button><Notice form={verify} /></div>}
        {!profile.email_verified && mail === 'disabled' && <p className="nf-account-note">Email verification and recovery require a configured mail service.</p>}
        {prefs && <form className="nf-account-settings-form" key={profile.id} onSubmit={submit(settings, async values => {
            const next: Preferences = {auto_next: values.has('auto_next'), subtitle: value(values, 'subtitle').toLowerCase(),
                audio: value(values, 'audio').toLowerCase(), quality: Number(value(values, 'quality')), region: value(values, 'region').trim().toUpperCase()};
            const saved = await accountApi.saveSettings(value(values, 'display_name'), next);
            applySettings(saved.profile, saved.preferences);
            settings.setStatus('Account settings saved.');
        })}>
            <h2>Profile and playback</h2>
            <label>Display name<input name="display_name" autoComplete="nickname" maxLength={60} defaultValue={profile.display_name} required /></label>
            <label className="nf-account-check"><input type="checkbox" name="auto_next" defaultChecked={prefs.auto_next} /> Play the next episode automatically</label>
            <div className="nf-account-field-grid">
                <label>Preferred subtitle language<input name="subtitle" maxLength={28} defaultValue={prefs.subtitle} required /></label>
                <label>Preferred audio language<input name="audio" maxLength={28} defaultValue={prefs.audio} required /></label>
                <label>Preferred video quality<select name="quality" aria-label="Preferred video quality" defaultValue={prefs.quality}>
                    {[0, 360, 480, 720, 1080, 1440, 2160].map(height => <option value={height} key={height}>{height ? height + 'p' : 'Auto'}</option>)}
                </select></label>
                <label>Catalogue region<input name="region" maxLength={2} pattern="[A-Za-z]{2}" autoComplete="country"
                    defaultValue={prefs.region} placeholder="Server default" /></label>
            </div>
            <p className="nf-account-note">Use language codes such as en or pt-br, off for subtitles, and original for audio. Region uses a country code such as NG.</p>
            <Notice form={settings} />
            <button className="nf-action nf-primary" type="submit" disabled={settings.busy}>Save settings</button>
        </form>}
        {!prefs && <button className="nf-action nf-secondary" type="button" onClick={() => void refreshAccount(true)}>Retry sync</button>}
        <details className="nf-account-panel"><summary>Change password</summary>
            <form onSubmit={submit(password, async values => {
                await accountApi.changePassword(value(values, 'password'), value(values, 'new_password'));
                announceSessionChange();
                password.setStatus('Password changed. Other sessions have ended.');
            })}>
                <Field label="Current password" name="password" kind="password" autoComplete="current-password" />
                <Field label="New password" name="new_password" kind="password" autoComplete="new-password" min={12} />
                <Notice form={password} /><button type="submit" className="nf-action nf-primary" disabled={password.busy}>Update password</button>
            </form></details>
        <details className="nf-account-panel"><summary>Delete account</summary>
            <p>This permanently deletes your account library, settings, and sessions.</p>
            <form onSubmit={submit(deleteForm, async values => {
                await accountApi.delete(value(values, 'password'));
                clearDeviceDownloadHistory(profile.device_key);
                announceSessionChange();
                location.replace('/');
            })}>
                <Field label="Current password" name="password" kind="password" autoComplete="current-password" />
                <label className="nf-account-check"><input type="checkbox" required /> I want to permanently delete my account</label>
                <Notice form={deleteForm} /><button type="submit" className="nf-action nf-secondary" disabled={deleteForm.busy}>Permanently delete account</button>
            </form></details>
    </section>;
}

export function mountAccount(container: HTMLElement, page: string) {
    document.body.classList.add('nf-account-page');
    document.title = (page === 'settings' ? 'Account settings' : 'Account') + ' — Nightframe';
    createRoot(container).render(page === 'settings' ? <Settings /> : page === 'signin' || page === 'register'
        ? <Login registration={page === 'register'} /> : <Recovery mode={page === 'reset' || page === 'verify' ? page : 'recover'} />);
}

function Continue({titles, mine}: {titles: LocalTitle[]; mine: boolean}) {
    useLibraryRefresh();
    const current = useAccount();
    const [remote, setRemote] = useState<CatalogTitle[]>([]);
    const [error, setError] = useState('');
    const ids = libraryHistory().flatMap(entry => entry && typeof entry === 'object' && 'id' in entry
        && safeId(entry.id) && typeof entry.id === 'string' ? [entry.id] : []).slice(0, 16).join(',');
    useEffect(() => {
        const cancel = new AbortController();
        Promise.allSettled(ids.split(',').filter(Boolean).map(id => profileApi.title(id as RemoteId, cancel.signal))).then(items => {
            if (!cancel.signal.aborted) setRemote(items.flatMap(result => result.status === 'fulfilled' ? [result.value] : []));
        });
        return () => cancel.abort();
    }, [ids]);
    const rows = [...titles.flatMap(title => {
        const item = continueEntry(title);
        return item ? [{title, entry: item.entry, episode: item.episode?.name, href: watchLink(title.id, item.episode?.id)}] : [];
    }), ...remote.flatMap(title => {
        const item = 'provider' in title ? remoteContinueEntry(title) : undefined;
        return item ? [{title, entry: item.entry, episode: item.episode, href: item.href}] : [];
    })].sort((a, b) => b.entry.watchedAt - a.entry.watchedAt);
    return <section className="container catalog nf-account-continue">
        <h1>{mine ? 'My Library' : 'Continue watching'}</h1>
        <nav aria-label="Library">{lists.slice(1, 5).map(([label, href]) => <a className="nf-action nf-secondary" key={href} href={href}>{label}</a>)}</nav>
        {mine && <h2>Continue watching</h2>}
        {!current.session?.profile && <p className="nf-account-note"><a href="/account/signin">Sign in</a> to sync your library across devices.</p>}
        {(error || current.issue) && <p role="status">{error || current.issue}</p>}
        {!rows.length && <p className="notice">Play a title to resume it here.</p>}
        <ul>{rows.map(({title, entry, episode, href}) => <li key={title.id}>
            {title.poster_url && <img src={title.poster_url} alt="" loading="lazy" onError={event => { event.currentTarget.hidden = true; }} />}
            <div><h2>{title.name}</h2>{episode && <p>{episode}</p>}
                <progress value={entry.position} max={entry.duration} aria-label={'Viewing progress for ' + title.name} />
                <div className="nf-account-actions"><a className="nf-action nf-primary" href={href}>Resume</a>
                    <button type="button" className="nf-action nf-secondary" aria-label="Remove from Continue watching"
                        onClick={() => void removeContinue(entry).catch(problem => setError(message(problem)))}>Remove</button></div></div>
        </li>)}</ul>
    </section>;
}

export function mountContinue(container: HTMLElement, data: {titles: LocalTitle[]}, mine: boolean) {
    createRoot(container).render(<Continue titles={data.titles} mine={mine} />);
}
