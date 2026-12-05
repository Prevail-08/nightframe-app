const providerNames = {tmdb: 'TMDB', anilist: 'AniList', tvmaze: 'TVmaze'};
const discoveryLabels = {
    all: 'All catalogs', movie: 'Movies', tv: 'TV shows',
    anime: 'Anime', cartoon: 'Cartoon shows', 'cartoon-movie': 'Animated movies',
};

async function discovery(endpoint, values = {}, signal) {
    const query = new URLSearchParams(Object.entries(values).filter(([, value]) => value !== ''));
    const region = window.NightframeAccount?.region();
    if (region) query.set('region', region);
    const response = await fetch('/api/discovery/' + endpoint + (query.size ? '?' + query : ''), {signal});
    const data = await response.json();
    if (!response.ok) {
        const error = new Error(data.error || 'The catalog provider could not respond.');
        error.issue = data.issue;
        throw error;
    }
    return data;
}

function discoveryError(error) {
    const source = providerNames[error.issue?.provider] || 'The catalog provider';
    const messages = {
        not_configured: 'TMDB needs a local API credential. You can still browse anime, the schedule, and the local library.',
        invalid_credentials: 'TMDB rejected the configured credential. Check the token or API key and restart Nightframe.',
        rate_limited: source + ' is receiving too many requests. Try again shortly.',
        not_found: 'This title could not be found.',
        offline: source + ' is temporarily unavailable. Try again shortly.',
    };
    return messages[error.issue?.code] || error.message || 'The catalog could not be loaded.';
}

function statusLine(message, role = 'status') {
    const line = node('p', 'notice provider-status', message);
    line.setAttribute('role', role);
    return line;
}

function remoteCard(title, landscape = false) {
    const item = link('', titleHref(title), 'card');
    const cover = artwork({...title, poster_url: landscape ? title.backdrop_url || title.poster_url : title.poster_url}, 'card-art');
    if (stored('watchlist').includes(title.id)) {
        const mark = node('span', 'cinema-saved', '✓');
        mark.setAttribute('aria-label', 'In watchlist');
        cover.append(mark);
    }
    const description = [title.release_date?.slice(0, 4), discoveryLabels[title.kind],
        Number.isFinite(title.rating) ? rating(title) : null].filter(Boolean);
    item.append(cover, node('h3', '', title.name), node('p', 'muted', description.join(' · ')));
    return item;
}

function optionSelect(label, options, selected) {
    const field = node('label', 'filter');
    const select = node('select');
    field.append(node('span', '', label), select);
    select.setAttribute('aria-label', label);
    for (const [value, name] of options) select.add(new Option(name, value, false, String(selected) === String(value)));
    return {field, select};
}

function remoteShelf(label, options, discoverOptions = options) {
    const area = node('section', 'catalog-section');
    const heading = node('div', 'section-heading');
    heading.append(node('h2', '', label), link('View all', catalogHref(discoverOptions), 'text-link'));
    const state = statusLine('Loading ' + label.toLowerCase() + '…');
    area.append(heading, state);
    const ready = discovery('feed', options).then(result => {
        if (!result.items.length) {
            state.textContent = 'No titles are available.';
            return [];
        }
        const row = node('div', 'card-grid catalog-shelf');
        row.append(...result.items.slice(0, 8).map(item => remoteCard(item, true)));
        state.replaceWith(row);
        return result.items;
    }).catch(error => {
        state.textContent = discoveryError(error);
        return [];
    });
    return {area, ready};
}

function remoteHome(data) {
    const featured = node('div', 'featured-loading');
    const inner = node('div', 'container catalog discovery-home');
    document.body.classList.add('landing');
    featured.append(statusLine('Loading featured titles…'));
    const sections = [
        ['Trending movies', {kind: 'movie', mode: 'trending'}],
        ['Trending TV shows', {kind: 'tv', mode: 'trending'}],
        ['Popular anime', {kind: 'anime', mode: 'popular'}],
        ['Upcoming movies', {kind: 'movie', mode: 'upcoming'}],
    ].map(([label, options]) => remoteShelf(label, options));
    inner.append(...sections.map(section => section.area));
    const local = node('div', 'section-heading local-entry');
    local.append(node('h2', '', 'Local library'), link('Browse playable titles', catalogHref({library: 'local'}), 'text-link'));
    inner.append(local);
    main.replaceChildren(featured, inner);
    // The spotlight uses real provider entries if available, otherwise clearly labeled local films.
    Promise.all([sections[0].ready, sections[1].ready]).then(([movies, shows]) => {
        featured.classList.remove('featured-loading');
        const pick = [...movies.slice(0, 3), ...shows.slice(0, 1)];
        if (pick.length) featured.replaceChildren(spotlight(pick));
        else if (data.titles.length) {
            const playable = data.titles.filter(title => title.poster_url?.startsWith('/media/films/'));
            if (playable.length) featured.replaceChildren(spotlight(playable.slice(-4).reverse()));
            else {
                featured.replaceChildren();
                document.body.classList.remove('landing');
            }
        }
        else {
            featured.replaceChildren();
            document.body.classList.remove('landing');
        }
    });
}

function pager(area, load, render, emptyMessage) {
    const grid = node('div', 'card-grid discovery-grid');
    const state = statusLine('');
    const more = node('button', 'button secondary pagination', 'Load more');
    more.hidden = true;
    let page = 1;
    let busy = false;
    let next = true;
    const seen = new Set();
    async function fetchPage() {
        if (busy || !next) return;
        busy = true;
        more.hidden = true;
        state.hidden = false;
        state.textContent = page === 1 ? 'Loading…' : 'Loading more…';
        try {
            const result = await load(page);
            for (const item of result.items) {
                if (item.id && seen.has(item.id)) continue;
                if (item.id) seen.add(item.id);
                grid.append(render(item));
            }
            next = result.has_more && page < 100;
            page++;
            state.textContent = grid.childElementCount ? '' : emptyMessage;
            state.hidden = !state.textContent;
            more.textContent = 'Load more';
            more.hidden = !next;
        } catch (error) {
            state.textContent = discoveryError(error);
            more.textContent = 'Retry';
            more.hidden = false;
        } finally {
            busy = false;
        }
    }
    more.addEventListener('click', fetchPage);
    area.append(grid, state, more);
    fetchPage();
}

function discoveryBrowse(kind, query, data) {
    const searching = Boolean(query);
    const playable = params.get('playable') === '1';
    const validKind = Object.hasOwn(discoveryLabels, kind) ? kind : (searching ? 'all' : 'movie');
    const options = [['popular', 'Popular'], ['top', 'Top rated']];
    if (['movie', 'tv'].includes(validKind)) options.unshift(['trending', 'Trending']);
    if (validKind === 'movie') options.push(['upcoming', 'Upcoming']);
    if (validKind === 'anime') options.unshift(['seasonal', 'This season'], ['trending', 'Trending']);
    const requested = params.get('mode');
    const mode = searching ? 'search' : (options.some(([value]) => value === requested) ? requested : options[0][0]);
    const genre = params.get('genre_id') || '';
    const area = node('div', 'container catalog discovery-page');
    const title = searching ? 'Search results for “' + query + '”' : discoveryLabels[validKind];
    area.append(node('h1', '', title));
    const form = node('form', 'filters discovery-filters');
    form.action = '/';
    const kinds = Object.entries(discoveryLabels).filter(([key]) => playable || searching || key !== 'all');
    const type = optionSelect('Content', kinds, validKind);
    type.select.name = 'kind';
    form.append(type.field);
    const addHidden = (name, value) => {
        const input = node('input');
        input.type = 'hidden'; input.name = name; input.value = value;
        form.append(input);
    };
    const state = node('label', 'filter');
    const toggle = node('input');
    toggle.name = 'playable';
    toggle.type = 'checkbox';
    toggle.value = '1';
    toggle.checked = playable;
    state.append(node('span', '', 'Playable only'), toggle);
    form.append(state);
    if (searching) addHidden('q', query);
    if (playable) {
        const tags = optionSelect('Genre', [['', 'All genres'], ...data.genres.map(genre => [String(genre.id), genre.name])],
            params.get('playgenre') || '');
        tags.select.name = 'playgenre';
        form.append(tags.field);
    } else if (!searching) {
        const sorting = optionSelect('List', options, mode);
        sorting.select.name = 'mode';
        form.append(sorting.field);
        if (['popular', 'top', 'seasonal'].includes(mode)) {
            const genres = optionSelect('Genre', [['', 'All genres']], '');
            genres.select.name = 'genre_id';
            form.append(genres.field);
            discovery('genres', {kind: validKind}).then(result => {
                for (const item of result.items) genres.select.add(new Option(item.name, item.id, false, String(item.id) === genre));
            }).catch(() => { genres.field.hidden = true; });
            type.select.addEventListener('change', () => { genres.select.disabled = true; });
            sorting.select.addEventListener('change', () => { genres.select.disabled = true; });
        }
    }
    form.append(node('button', 'button secondary', 'Apply'));
    area.append(form);
    const names = {movie: 'Movies', tv: 'Series', anime: 'Anime', cartoon: 'Cartoons'};
    const animatedMovie = item => item.category === 'Movies' &&
        item.genres.some(genre => genre.name.toLowerCase() === 'animation');
    const matching = data.titles.filter(item => validKind === 'cartoon-movie' ? animatedMovie(item)
        : !names[validKind] || item.category === names[validKind] || validKind === 'cartoon' && animatedMovie(item))
        .filter(item => !playable || !params.get('playgenre') || item.genres.some(genre => String(genre.id) === params.get('playgenre')));
    if (playable) {
        if (matching.length) area.append(section('Playable on Nightframe', matching));
        else area.append(statusLine('There are no verified streams for this selection.'));
        return area;
    }
    if (searching && query.length < 2) area.append(statusLine('Enter at least two characters.'));
    else if (searching && validKind === 'all') {
        for (const [label, kind] of [['Movies and TV', 'all'], ['Anime', 'anime']]) {
            const group = node('section', 'catalog-section');
            group.append(node('h2', '', label));
            pager(group, page => discovery('feed', {kind, mode: 'search', page, q: query}),
                remoteCard, 'No titles match your search.');
            area.append(group);
        }
    } else {
        pager(area, page => discovery('feed', {
            kind: validKind, mode, page, q: query,
            genre: ['popular', 'top', 'seasonal'].includes(mode) ? genre : '',
        }), remoteCard, 'No titles match your selection.');
    }
    const available = matching.filter(item => item.edition && item.availability.stream === 'available');
    if (searching && matching.length) area.append(section('Matching titles in your local library', matching));
    else if (available.length) area.append(section('Playable on Nightframe', available));
    return area;
}

function episodeTime(value) {
    if (!value) return '';
    if (!value.includes('T')) return value;
    const date = new Date(value);
    return Number.isNaN(date.valueOf()) ? '' : date.toLocaleString([], {dateStyle: 'medium', timeStyle: 'short'});
}

function episodeLabel(episode) {
    const position = [episode.season == null ? '' : 'Season ' + episode.season,
        episode.number == null ? '' : 'Episode ' + episode.number].filter(Boolean).join(' · ');
    return [position, episode.name].filter(Boolean).join(' — ') || 'Episode';
}

function upcomingEpisode(episode) {
    const line = node('p', 'airing', [episodeLabel(episode), episodeTime(episode.airs_at)].filter(Boolean).join(' · '));
    if (episode.airs_at?.includes('T')) {
        const delay = new Date(episode.airs_at).valueOf() - Date.now();
        if (delay > 0) {
            const hours = Math.floor(delay / 3600000);
            const mins = Math.floor(delay / 60000) % 60;
            const days = Math.floor(hours / 24);
            const remaining = days ? days + 'd ' + hours % 24 + 'h' : hours ? hours + 'h ' + mins + 'm' : Math.max(1, mins) + 'm';
            line.append(node('span', 'muted', ' · in ' + remaining));
        }
    }
    return line;
}

function schedulePage() {
    const area = node('div', 'container catalog discovery-page');
    const kind = params.get('schedule') === 'anime' ? 'anime' : 'tv';
    const day = params.get('date') || '';
    area.append(node('h1', '', 'Episode schedule'));
    const form = node('form', 'filters discovery-filters');
    form.action = '/';
    const type = optionSelect('Schedule', [['tv', 'TV schedule'], ['anime', 'Anime schedule']], kind);
    type.select.name = 'schedule';
    const dateLabel = node('label', 'filter', 'Date');
    const dateInput = node('input');
    dateInput.type = 'date'; dateInput.name = 'date'; dateInput.value = day;
    dateLabel.append(dateInput);
    form.append(type.field, dateLabel, node('button', 'button secondary', 'Apply'));
    const region = node('p', 'muted');
    area.append(form, region);
    pager(area, async page => {
        const result = await discovery('schedule', {kind, date: day, page});
        if (!dateInput.value) dateInput.value = result.date;
        region.textContent = (kind === 'anime' ? 'AniList · dates in UTC' : 'TVmaze · ' + result.region + ' TV listings')
            + ' · times shown in your local time';
        return result;
    }, entry => {
        const item = node('article', 'schedule-item');
        item.append(link(entry.title.name, titleHref(entry.title), 'text-link'), upcomingEpisode(entry.episode));
        return item;
    }, 'No episodes are listed for this date.');
    return area;
}

function creditsPage() {
    const page = node('div', 'container catalog discovery-page credits-page');
    page.append(node('h1', '', 'Data credits'));
    const tmdb = link('', 'https://www.themoviedb.org/', 'tmdb-credit');
    const logo = node('img');
    logo.src = '/assets/tmdb.svg'; logo.alt = 'TMDB'; logo.width = 112;
    tmdb.append(logo);
    page.append(tmdb, node('p', '', 'This product uses the TMDB API but is not endorsed or certified by TMDB.'));
    const platforms = node('p');
    platforms.append('Regional streaming platform listings are provided by ',
        link('JustWatch', 'https://www.justwatch.com/', 'text-link'), ' via TMDB.');
    page.append(platforms);
    const ani = node('p');
    ani.append('Anime metadata and artwork are provided by ', link('AniList', 'https://anilist.co/', 'text-link'), '.');
    const tv = node('p');
    tv.append('TV schedules and episode data are provided by ', link('TVmaze', 'https://www.tvmaze.com/', 'text-link'),
        ' under ', link('CC BY-SA 4.0', 'https://creativecommons.org/licenses/by-sa/4.0/', 'text-link'), '.');
    page.append(ani, tv);
    page.append(node('h2', '', 'Archival films and television'));
    const archives = node('ul');
    for (const [title, credit, reference] of [
        ['The Flying Ace', 'Richard E. Norman and Norman Studios. Original film in the U.S. public domain.',
            'https://commons.wikimedia.org/wiki/File:The_Flying_Ace_(1926_film).webm'],
        ['Sita Sings the Blues', 'Nina Paley made the feature available under a CC0 dedication.',
            'https://www.sitasingstheblues.com/'],
        ['The Memphis Belle', 'William Wyler and the U.S. Army Air Forces. Courtesy of the National Archives and Records Administration.',
            'https://www.archives.gov/research/motion-pictures/highlights/memphis-belle-a-story-of-a-flying-fortress'],
        ['The Big Picture', 'U.S. Army Audiovisual Center. Courtesy of the National Archives and Records Administration.',
            'https://archive.org/details/gov.archives.arc.2569782'],
    ]) {
        const item = node('li');
        item.append(link(title, reference, 'text-link'), ' — ' + credit);
        archives.append(item);
    }
    page.append(archives);
    page.append(node('h2', '', 'Open films'));
    const films = node('ul');
    for (const [name, creator, project, license, url] of [
        ['Big Buck Bunny', 'Blender Foundation', 'https://peach.blender.org/about/', 'CC BY 3.0', 'by/3.0/'],
        ['Elephants Dream', 'Blender Foundation and Netherlands Media Art Institute', 'https://orange.blender.org/press/', 'CC BY 2.5', 'by/2.5/'],
        ['Sintel', 'Blender Foundation', 'https://durian.blender.org/about/', 'CC BY 3.0', 'by/3.0/'],
        ['Tears of Steel', 'Blender Foundation', 'https://mango.blender.org/about/', 'CC BY 3.0', 'by/3.0/'],
        ['Caminandes: Gran Dillama', 'Blender Institute', 'https://commons.wikimedia.org/wiki/File:Caminandes,_Gran_Dillama_-_Blender_Foundation.webm', 'CC BY-SA 3.0', 'by-sa/3.0/'],
        ['Caminandes: Llamigos', 'Blender Institute', 'https://studio.blender.org/projects/caminandes-3/', 'CC BY 3.0', 'by/3.0/'],
        ['Caminandes: Llama Drama', 'Pablo Vázquez, Beorn Leonard and Francesco Siddi', 'https://commons.wikimedia.org/wiki/File:Caminandes-_Llama_Drama_-_Short_Movie.ogv', 'CC BY 3.0', 'by/3.0/'],
        ['Spring', 'Blender Foundation', 'https://studio.blender.org/projects/spring/pages/about/', 'CC BY 4.0', 'by/4.0/'],
    ]) {
        const credit = node('li');
        credit.append(link(name, project, 'text-link'), ' · ' + creator + ' · ',
            link(license, 'https://creativecommons.org/licenses/' + url, 'text-link'));
        films.append(credit);
    }
    page.append(films, node('p', '', 'Bundled encodes retain the original credits. The Caminandes and Spring artwork uses frames from their films.'));
    return page;
}

function installSearchSuggestions() {
    const field = document.querySelector('#quick-q');
    const form = field.form;
    const dropdown = node('div', 'search-suggestions');
    const list = node('div');
    list.id = 'search-options';
    list.setAttribute('role', 'listbox');
    list.setAttribute('aria-label', 'Title suggestions');
    const status = node('div', 'search-summary');
    status.setAttribute('role', 'status');
    const results = link('See all results', '/', 'all-results');
    results.hidden = true;
    dropdown.append(status, list, results);
    dropdown.hidden = true;
    form.append(dropdown);
    field.setAttribute('role', 'combobox');
    field.setAttribute('aria-controls', list.id);
    field.setAttribute('aria-autocomplete', 'list');
    field.setAttribute('aria-expanded', 'false');
    field.autocomplete = 'off';
    let timer;
    let pending;
    let version = 0;
    let active = -1;
    const reveal = shown => {
        dropdown.hidden = !shown;
        field.setAttribute('aria-expanded', String(shown));
    };
    function select(index, scroll = false) {
        active = index;
        const choices = Array.from(list.children);
        choices.forEach((choice, position) => choice.setAttribute('aria-selected', String(position === index)));
        if (choices[index]) {
            field.setAttribute('aria-activedescendant', choices[index].id);
            if (scroll) choices[index].scrollIntoView({block: 'nearest'});
        } else field.removeAttribute('aria-activedescendant');
    }
    function hide() {
        version++;
        clearTimeout(timer);
        pending?.abort();
        select(-1);
        reveal(false);
    }
    async function remoteSearch(kind, q, providerSignal) {
        return (await discovery('feed', {kind, mode: 'search', q}, providerSignal)).items;
    }
    function renderHit(title, index) {
        const item = link('', titleHref(title), 'search-hit');
        item.id = 'search-option-' + index;
        item.setAttribute('role', 'option');
        item.tabIndex = -1;
        const text = node('span');
        text.append(node('strong', '', title.name),
            node('small', '', [title.category || discoveryLabels[title.kind],
                title.year || title.release_date?.slice(0, 4)].filter(Boolean).join(' · ')));
        item.append(artwork(title, 'search-art'), text);
        item.addEventListener('pointermove', () => select(index));
        return item;
    }
    field.addEventListener('input', () => {
        hide();
        const q = field.value.trim();
        if (q.length < 2) return;
        const attempt = version;
        const animeFirst = params.get('kind') === 'anime';
        list.replaceChildren();
        status.textContent = 'Searching…';
        status.hidden = false;
        results.href = catalogHref({q, kind: animeFirst ? 'anime' : ''});
        results.hidden = false;
        reveal(true);
        timer = setTimeout(async () => {
            pending = new AbortController();
            const signal = pending.signal;
            const outcomes = await Promise.allSettled([
                remoteSearch(animeFirst ? 'anime' : 'all', q, signal),
                remoteSearch(animeFirst ? 'all' : 'anime', q, signal),
                get('/api/catalog?' + new URLSearchParams({q}), signal).then(data => data.titles),
            ]);
            if (version !== attempt) return;
            const seen = new Set();
            const hits = outcomes.flatMap((outcome, index) => outcome.status === 'fulfilled'
                ? outcome.value.slice(0, index === 0 ? 4 : 2) : []).filter(title => {
                if (seen.has(title.id)) return false;
                seen.add(title.id);
                return true;
            });
            list.replaceChildren(...hits.map(renderHit));
            select(-1);
            status.textContent = hits.length ? '' : (outcomes.some(outcome => outcome.status === 'rejected')
                ? 'No matches from the available catalogs.' : 'No matching titles.');
            status.hidden = Boolean(hits.length);
        }, 350);
    });
    form.addEventListener('focusout', event => {
        if (!form.contains(event.relatedTarget)) hide();
    });
    field.addEventListener('keydown', event => {
        if (event.key === 'Escape') { hide(); return; }
        if (dropdown.hidden || !list.children.length) return;
        if (event.key === 'ArrowDown' || event.key === 'ArrowUp') {
            const step = event.key === 'ArrowDown' ? 1 : -1;
            event.preventDefault();
            select((active < 0 && step < 0 ? list.children.length - 1 :
                (active + step + list.children.length) % list.children.length), true);
        } else if (event.key === 'Enter' && active >= 0) {
            event.preventDefault();
            location.assign(list.children[active].href);
        }
    });
    form.addEventListener('submit', hide);
}
