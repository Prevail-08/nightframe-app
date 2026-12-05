const main = document.querySelector('#main');
const path = location.pathname.split('/').filter(Boolean);
const params = new URLSearchParams(location.search);
const remoteId = /^(?:tmdb-(?:movie|tv)|anilist|tvmaze)-[1-9][0-9]{0,9}$/;
const filters = ['q', 'category', 'genre', 'playable'];
const node = (tag, className, content) => {
    const element = document.createElement(tag);
    if (className) element.className = className;
    if (content !== undefined) element.textContent = content;
    return element;
};
const link = (label, href, style) => {
    const element = node('a', style, label);
    element.href = href;
    return element;
};
const catalogHref = (values = {}) => {
    const query = new URLSearchParams(Object.entries(values).filter(([, value]) => value));
    return query.size ? '/?' + query : '/';
};
async function get(pathname, signal) {
    const response = await fetch(pathname, {signal});
    const data = await response.json();
    if (!response.ok) throw new Error(data.error);
    return data;
}
function artwork(title, className, eager = false) {
    const frame = node('div', 'artwork ' + className);
    if (title.poster_url) {
        const image = node('img');
        image.alt = '';
        image.loading = eager ? 'eager' : 'lazy';
        image.decoding = 'async';
        if (eager) image.fetchPriority = 'high';
        image.addEventListener('error', () => image.remove());
        if (title.poster_url.startsWith('https://image.tmdb.org/t/p/')) {
            const width = title.poster_url.includes('/w1280/') ? 1280 : 500;
            const compact = width === 1280 ? 780 : 342;
            image.srcset = title.poster_url.replace('/w' + width + '/', '/w' + compact + '/') + ' ' + compact
                + 'w, ' + title.poster_url + ' ' + width + 'w';
            image.sizes = eager ? '100vw' : '(max-width: 650px) 70vw, 32vw';
        }
        image.src = title.poster_url;
        frame.append(image);
    }
    return frame;
}
const rating = title => '★ ' + title.rating.toFixed(1);
const watchHref = title => '/watch/' + title.id;
const titleHref = title => '/title/' + title.id;
const collections = {watchlist: 'Watchlist', history: 'Viewing history'};
const collection = params.get('library');

function stored(key) {
    const synced = window.NightframeAccount?.library(key);
    if (synced) return synced;
    try {
        const entries = JSON.parse(localStorage.getItem('nightframe.' + key));
        return Array.isArray(entries) ? entries : [];
    } catch {
        return [];
    }
}

function store(key, entries) {
    try {
        localStorage.setItem('nightframe.' + key, JSON.stringify(entries));
        return true;
    } catch {
        return false;
    }
}

function watchlistButton(title) {
    const control = node('button', 'button secondary');
    const update = () => {
        const saved = stored('watchlist').includes(title.id);
        control.textContent = saved ? '✓ In watchlist' : '+ Watchlist';
        control.setAttribute('aria-pressed', String(saved));
    };
    control.addEventListener('click', async () => {
        const entries = stored('watchlist');
        if (window.NightframeAccount?.signedIn()) {
            control.disabled = true;
            try {
                await window.NightframeAccount.setWatchlist(title.id, !entries.includes(title.id));
                update();
            } catch { control.textContent = 'Try saving again'; }
            finally { control.disabled = false; }
            return;
        }
        const next = entries.includes(title.id) ? entries.filter(id => id !== title.id) : [title.id, ...entries];
        if (store('watchlist', next)) update();
        else control.textContent = 'Watchlist unavailable';
    });
    update();
    return control;
}

function card(title, href = titleHref(title)) {
    const anchor = link('', href, 'card');
    const cover = artwork(title, 'card-art');
    if (title.rating > 0) cover.append(node('span', 'rating', rating(title)));
    if (stored('watchlist').includes(title.id)) {
        const mark = node('span', 'cinema-saved', '✓');
        mark.setAttribute('aria-label', 'In watchlist');
        cover.append(mark);
    }
    const sample = title.source === '/media/demo/preview.mp4' ||
        title.episodes.some(episode => episode.source === '/media/demo/preview.mp4');
    anchor.append(cover, node('h3', '', title.name),
        node('p', 'muted', [sample ? 'Demo' : title.year, title.genres[0]?.name || title.category].join('  ·  ')));
    return anchor;
}
function section(label, list, href) {
    const area = node('section', 'catalog-section');
    const heading = node('div', 'section-heading');
    heading.append(node('h2', '', label));
    if (href) heading.append(link('View all', href, 'text-link'));
    const grid = node('div', href ? 'card-grid catalog-shelf' : 'card-grid');
    grid.append(...list.map(title => card(title)));
    area.append(heading, grid);
    if (!list.length) area.append(node('p', 'notice', 'No titles found.'));
    return area;
}
function renderNavigation() {
    const nav = document.querySelector('#categories');
    const kind = params.get('kind');
    const local = collection === 'local' || params.has('category') || params.has('genre');
    const active = path.length ? '' : (local ? 'local' : collection || (params.has('schedule') ? 'schedule' :
        params.get('q') ? '' : (kind === 'cartoon-movie' ? 'cartoon' : kind || 'home')));
    const items = [
        ['Home', 'home', '/'],
        ...[['Movies', 'movie'], ['Series', 'tv'], ['Anime', 'anime'], ['Cartoons', 'cartoon']]
            .map(([label, id]) => [label, id, catalogHref({kind: id})]),
        ['Schedule', 'schedule', catalogHref({schedule: 'tv'})],
    ];
    for (const [label, id, href] of items) {
        const anchor = link(label, href);
        if (active === id) anchor.setAttribute('aria-current', 'page');
        nav.append(anchor);
    }
    const menu = document.querySelector('.nf-library');
    const links = document.querySelector('#library-links');
    for (const [id, label] of [...Object.entries(collections), ['continue', 'Continue watching'], ['downloads', 'Downloads'], ['local', 'Local media']]) {
        const anchor = link(label, catalogHref({library: id}));
        if (active === id) anchor.setAttribute('aria-current', 'page');
        links.append(anchor);
    }
    menu.addEventListener('keydown', event => {
        if (event.key === 'Escape' && menu.open) {
            menu.open = false;
            menu.querySelector('summary').focus();
        }
    });
    document.addEventListener('pointerdown', event => {
        if (menu.open && !menu.contains(event.target)) menu.open = false;
    });
}
function feature(title) {
    const banner = node('section', 'hero');
    const copy = node('div', 'hero-copy');
    const meta = node('div', 'hero-meta');
    const category = title.category || discoveryLabels[title.kind];
    const year = title.year || title.release_date?.slice(0, 4);
    meta.append(node('span', '', category));
    if (year) meta.append(node('span', '', String(year)));
    if (title.rating > 0) meta.append(node('span', 'accent', rating(title)));
    const genres = node('div', 'genres');
    for (const genre of title.genres) {
        genres.append(typeof genre === 'string' ? node('span', 'pill', genre) :
            link(genre.name, catalogHref({genre: genre.id}), 'pill'));
    }
    const actions = node('div', 'actions');
    const playable = !title.provider && title.availability.release !== 'upcoming' && title.availability.stream === 'available';
    if (playable) {
        const episode = title.episodes.find(item => item.id === title.playback_episode_id);
        actions.append(link('▶  Play', watchHref(title) + '?play=1' + (episode ? '&episode=' + episode.id : ''), 'button primary'));
    }
    actions.append(link('More info', titleHref(title), playable ? 'button secondary' : 'button primary'));
    actions.append(watchlistButton(title));
    copy.append(node('h1', '', title.name), meta);
    const synopsis = title.synopsis ?? title.description;
    if (synopsis) copy.append(node('p', 'synopsis nf-synopsis-limit', synopsis));
    copy.append(genres, actions);
    banner.append(artwork({...title, poster_url: title.backdrop_url || title.poster_url}, 'hero-art', true), copy);
    return banner;
}

function spotlight(titles) {
    const area = node('div', 'spotlight');
    const stage = node('div');
    const choices = node('div', 'spotlight-choices');
    choices.setAttribute('aria-label', 'Choose a featured title');
    const controls = titles.map(title => node('button', 'spotlight-choice', title.name));
    const show = index => {
        stage.replaceChildren(feature(titles[index]));
        controls.forEach((control, position) => control.setAttribute('aria-pressed', String(position === index)));
    };
    controls.forEach((control, index) => control.addEventListener('click', () => show(index)));
    choices.append(...controls);
    area.append(stage, choices);
    show(0);
    return area;
}

function library(data) {
    const area = node('div', 'container catalog library');
    area.append(node('h1', '', collections[collection]));
    const byId = new Map(data.titles.map(title => [title.id, title]));
    const history = collection === 'history';
    const entries = stored(collection).map(entry => {
        const title = byId.get(history ? entry?.id : entry);
        return title ? {title, episode: history ? title.episodes.find(e => e.id === entry.episode) : null} : null;
    }).filter(Boolean);
    const remoteEntries = stored(collection).map(entry => history ? entry : {id: entry})
        .filter(entry => typeof entry?.id === 'string' && remoteId.test(entry.id));
    if (!entries.length && !remoteEntries.length) {
        area.append(node('p', 'notice', history ? 'Videos you watch will appear here.' : 'Save a title to find it here.'));
        return area;
    }
    const grid = node('div', 'card-grid');
    grid.append(...entries.map(({title, episode}) => card(title, history
        ? watchHref(title) + '?play=1' + (episode ? '&episode=' + episode.id : '') : undefined)));
    if (entries.length) area.append(grid);
    if (remoteEntries.length) {
        const remote = node('section', 'catalog-section');
        remote.append(node('h2', '', history ? 'Watched from discovery' : 'Saved from discovery'));
        pager(remote, async page => {
            const batch = remoteEntries.slice((page - 1) * 6, page * 6);
            const results = await Promise.allSettled(batch.map(entry => discovery('title/' + entry.id)));
            const items = results.map((result, position) => ({
                id: batch[position].id, entry: batch[position], title: result.status === 'fulfilled' ? result.value : null,
            }));
            return {items, has_more: remoteEntries.length > page * 6};
        }, ({entry, title}) => {
            if (!title) return link('Open title', titleHref(entry), 'text-link');
            const anchor = remoteCard(title);
            if (history && title.playback_url) {
                const query = Number.isInteger(entry.season) && Number.isInteger(entry.number)
                    ? '&season=' + entry.season + '&episode=' + entry.number : '';
                anchor.href = '/watch/' + entry.id + '?play=1' + query;
            }
            return anchor;
        }, 'No discovery titles in this library.');
        area.append(remote);
    }
    return area;
}

function selectFilter(label, name, values) {
    const field = node('label', 'filter');
    field.append(node('span', '', label));
    const select = node('select');
    select.name = name;
    for (const item of [{ id: '', name: 'All ' + label.toLowerCase() }, ...values]) {
        const option = node('option', '', item.name);
        option.value = item.id;
        option.selected = (params.get(name) || '') === String(item.id);
        select.append(option);
    }
    field.append(select);
    return field;
}
function browse(data, filtered) {
    const content = node('div', 'container catalog');
    const heading = node('div', 'browse-heading');
    heading.append(node(filtered || !data.titles.length ? 'h1' : 'h2', '', 'Browse catalog'));
    const form = node('form', 'filters');
    form.action = '/';
    const search = node('input');
    search.type = 'hidden'; search.name = 'q'; search.value = params.get('q') || '';
    const local = node('input');
    local.type = 'hidden'; local.name = 'library'; local.value = 'local';
    form.append(search, local, selectFilter('Categories', 'category', data.categories),
        selectFilter('Genres', 'genre', data.genres), node('button', 'button secondary', 'Apply'));
    if (filtered) form.append(link('Clear', catalogHref({library: 'local'}), 'text-link'));
    heading.append(form);
    if (filtered || !data.titles.length) content.append(heading);
    if (filtered) {
        const name = data.categories.find(c => String(c.id) === params.get('category'))?.name;
        const query = params.get('q')?.trim();
        content.append(section(query ? 'Results for “' + query + '”' : (name || 'Results'),
            [...data.titles].reverse()));
    } else {
        for (const category of data.categories) {
            const matching = data.titles.filter(t => t.category_id === category.id).reverse();
            if (matching.length) content.append(section(category.name, matching.slice(0, 6),
                catalogHref({library: 'local', category: category.id})));
        }
        if (data.titles.length) content.append(heading);
    }
    return content;
}
async function render() {
    const cinema = await import('/ui/cinema.js').catch(() => null);
    if (cinema) {
        window.NightframeAccount = cinema.accountBridge;
        await cinema.connectAccount();
        cinema.mountProfile(document.querySelector('#public-profile'));
    }
    renderNavigation();
    if (typeof installSearchSuggestions === 'function') installSearchSuggestions();
    if (path[0] === 'credits') {
        main.replaceChildren(creditsPage());
        return;
    }
    if (path[0] === 'account' && cinema) {
        cinema.mountAccount(main, path[1]);
        return;
    }
    if (!path.length) {
        if (collection === 'downloads') {
            const {mountDownloads} = await import('/ui/cinema.js');
            document.title = 'Downloads — Nightframe';
            mountDownloads(main);
            return;
        }
        if (collection === 'continue' || collection === 'mine') {
            const data = await get('/api/catalog');
            if (cinema) cinema.mountContinue(main, data, collection === 'mine');
            return;
        }
        const selected = new URLSearchParams();
        for (const key of filters) if (params.get(key)) selected.set(key, params.get(key));
        document.querySelector('#quick-q').value = params.get('q') || '';
        const inLibrary = Object.hasOwn(collections, collection);
        const query = params.get('q')?.trim() || '';
        if (params.has('schedule')) {
            main.replaceChildren(schedulePage());
            return;
        }
        const local = collection === 'local' || params.has('category') || params.has('genre');
        const data = await get('/api/catalog?' + (inLibrary ? '' : selected));
        if (inLibrary) {
            main.replaceChildren(library(data));
            let signature = JSON.stringify(stored(collection));
            window.addEventListener('nightframe:account', () => {
                const next = JSON.stringify(stored(collection));
                if (signature === next) return;
                signature = next;
                main.replaceChildren(library(data));
            });
            return;
        }
        if (local) main.replaceChildren(browse(data, Boolean(selected.size)));
        else if (params.has('kind') || query || params.has('playable')) main.replaceChildren(discoveryBrowse(params.get('kind'), query, data));
        else {
            try {
                if (!cinema) throw new Error('The cinematic home is unavailable.');
                document.body.classList.add('cinema-landing');
                cinema.mountHome(main, data);
            } catch {
                remoteHome(data);
            }
        }
        return;
    }
    const remote = remoteId.test(path[1]);
    const [view, title] = await Promise.all([
        import('/ui/cinema.js'),
        remote && path[0] === 'watch' ? get('/api/playback/' + path[1] + '/watch')
            : remote ? discovery('title/' + path[1]).catch(error => { throw new Error(discoveryError(error)); })
            : get('/api/titles/' + path[1]),
    ]);
    document.title = title.name + ' — Nightframe';
    if (path[0] === 'watch') view.mountWatch(main, title);
    else view.mountTitle(main, title);
}
render().catch(error => main.replaceChildren(node('p', 'notice', error.message),
    link('Back to catalog', '/', 'button secondary recovery')));

