const statusBox = document.querySelector('#status');
const workspace = document.querySelector('#workspace');
const loginPanel = document.querySelector('#sign-in');
const loginForm = document.querySelector('#login');
const logout = document.querySelector('#logout');
const editor = document.querySelector('#editor');
const form = document.querySelector('#title-form');
const editorError = document.querySelector('#editor-error');
const episodeRows = document.querySelector('#episode-rows');
const categorySelect = form.elements.category_id;
let catalog;
let editing;
let working = false;

function el(tag, className, text) {
    const element = document.createElement(tag);
    if (className) element.className = className;
    if (text !== undefined) element.textContent = text;
    return element;
}
function button(text, style, action) {
    const control = el('button', 'button ' + style, text);
    control.type = 'button';
    control.addEventListener('click', action);
    return control;
}
function signedIn(active) {
    workspace.hidden = logout.hidden = !active;
    loginPanel.hidden = active;
    if (!active) closeEditor();
}
async function api(path, method = 'GET', body) {
    const response = await fetch('/api/admin/' + path, {
        method,
        headers: { 'Content-Type': 'application/json', 'X-Nightframe-Action': '1' },
        body: body === undefined ? undefined : JSON.stringify(body),
    });
    const data = await response.json();
    if (response.status === 401) signedIn(false);
    if (!response.ok) {
        const error = new Error(data.error);
        error.status = response.status;
        throw error;
    }
    return data;
}
async function perform(action, messageBox = statusBox) {
    if (working) return;
    working = true;
    messageBox.textContent = '';
    const enabled = Array.from(document.querySelectorAll('button:not(:disabled)'));
    enabled.forEach(control => control.disabled = true);
    try {
        await action();
    } catch (error) {
        if (error.status === 401) statusBox.textContent = error.message;
        else messageBox.textContent = error.message;
    } finally {
        enabled.forEach(control => control.disabled = false);
        working = false;
    }
}
async function refresh(message = '') {
    catalog = await api('titles');
    renderTitles();
    renderTaxonomy('categories', '#category-list');
    renderTaxonomy('genres', '#genre-list');
    if (!editor.hidden) {
        const selected = new FormData(form).getAll('genres').map(Number);
        populateChoices(Number(categorySelect.value), selected);
    }
    signedIn(true);
    statusBox.textContent = message;
}

loginForm.addEventListener('submit', event => {
    event.preventDefault();
    perform(async () => {
        await api('login', 'POST', Object.fromEntries(new FormData(loginForm)));
        loginForm.reset();
        await refresh();
    });
});
logout.addEventListener('click', () => perform(async () => {
    await api('logout', 'POST');
    signedIn(false);
    catalog = undefined;
    statusBox.textContent = 'Signed out.';
}));

function renderTitles() {
    const list = document.querySelector('#title-list');
    list.replaceChildren();
    if (!catalog.titles.length) list.append(el('p', 'muted', 'No titles yet.'));
    for (const title of catalog.titles) {
        const row = el('div', 'admin-row');
        const info = el('div');
        info.append(el('strong', '', title.name), el('p', 'muted', title.category + ' · ' + title.year));
        const actions = el('div', 'actions');
        actions.append(button('Edit', 'secondary', () => openEditor(title)), button('Delete', 'danger', () => {
            if (!confirm('Delete “' + title.name + '” and its episodes?')) return;
            perform(async () => {
                await api('titles/' + title.id, 'DELETE');
                if (editing === title.id) closeEditor();
                await refresh('Title deleted.');
            });
        }));
        row.append(info, actions); list.append(row);
    }
}
function populateChoices(categoryId, genreIds) {
    categorySelect.replaceChildren();
    categorySelect.append(new Option('Choose a category', ''));
    for (const category of catalog.categories) {
        categorySelect.append(new Option(category.name, category.id, false, category.id === categoryId));
    }
    const choices = document.querySelector('#genre-choices');
    choices.replaceChildren();
    for (const genre of catalog.genres) {
        const label = el('label', 'check');
        const input = el('input');
        input.type = 'checkbox'; input.name = 'genres'; input.value = genre.id;
        input.checked = genreIds.includes(genre.id);
        label.append(input, genre.name); choices.append(label);
    }
    updateEpisodeVisibility();
}
function updateEpisodeVisibility() {
    const category = catalog.categories.find(item => item.id === Number(categorySelect.value));
    const visible = Boolean(category?.episodic);
    document.querySelector('#episode-fields').hidden = !visible;
    document.querySelectorAll('#episode-rows input').forEach(input => input.disabled = !visible);
    return visible;
}
function addEpisode(values = {}) {
    const row = document.querySelector('#episode-template').content.firstElementChild.cloneNode(true);
    for (const input of row.querySelectorAll('input')) {
        input.value = values[input.name] ?? '';
    }
    row.querySelector('button').addEventListener('click', () => row.remove());
    episodeRows.append(row);
    return row;
}
function openEditor(title) {
    form.reset(); episodeRows.replaceChildren(); editorError.textContent = '';
    editing = title?.id;
    document.querySelector('#editor-heading').textContent = title ? 'Edit title' : 'Add title';
    for (const key of ['name', 'description', 'year', 'rating', 'poster', 'source']) {
        form.elements[key].value = title?.[key] ?? (key === 'year' ? new Date().getFullYear() : '');
    }
    for (const episode of title?.episodes || []) addEpisode(episode);
    populateChoices(title?.category_id || catalog.categories[0]?.id, title?.genres.map(g => g.id) || []);
    editor.hidden = false;
    editor.scrollIntoView({ block: 'start' });
    document.querySelector('#title-name').focus();
}
function closeEditor() {
    editor.hidden = true;
    editing = undefined;
    form.reset();
    episodeRows.replaceChildren();
}
document.querySelector('#new-title').addEventListener('click', () => openEditor());
document.querySelector('#cancel').addEventListener('click', closeEditor);
categorySelect.addEventListener('change', updateEpisodeVisibility);
document.querySelector('#add-episode').addEventListener('click', () => {
    const last = episodeRows.lastElementChild;
    addEpisode({
        season: last?.querySelector('[name=season]').value || 1,
        number: Number(last?.querySelector('[name=number]').value || 0) + 1,
    }).querySelector('[name=name]').focus();
});
form.addEventListener('submit', event => {
    event.preventDefault();
    const data = new FormData(form);
    const values = {};
    for (const key of ['name', 'description', 'poster', 'source']) values[key] = data.get(key);
    for (const key of ['year', 'rating', 'category_id']) values[key] = Number(data.get(key));
    values.genre_ids = data.getAll('genres').map(Number);
    values.episodes = updateEpisodeVisibility() ? Array.from(episodeRows.children, row => {
        const episode = {};
        for (const input of row.querySelectorAll('input')) {
            episode[input.name] = input.type === 'number' ? Number(input.value) : input.value;
        }
        return episode;
    }) : [];
    perform(async () => {
        await api(editing ? 'titles/' + editing : 'titles', editing ? 'PUT' : 'POST', values);
        closeEditor();
        await refresh('Title saved.');
    }, editorError);
});

function renderTaxonomy(resource, selector) {
    const list = document.querySelector(selector);
    list.replaceChildren();
    const category = resource === 'categories';
    const kind = category ? 'Category' : 'Genre';
    for (const item of [{}, ...catalog[resource]]) {
        const row = el('form', 'tax-form');
        const label = el('label', '', kind + ' name');
        const input = el('input');
        input.required = true; input.maxLength = 60; input.value = item.name || '';
        label.append(input); row.append(label);
        const episodic = el('input');
        if (category) {
            episodic.type = 'checkbox'; episodic.checked = Boolean(item.episodic);
            const check = el('label', 'check');
            check.append(episodic, 'Supports episodes'); row.append(check);
        }
        row.append(el('button', 'button secondary', item.id ? 'Save' : 'Add'));
        if (item.id) row.append(button('Delete', 'danger', () => {
            if (!confirm('Delete “' + item.name + '”?')) return;
            perform(async () => {
                await api(resource + '/' + item.id, 'DELETE');
                await refresh(kind + ' deleted.');
            });
        }));
        row.addEventListener('submit', event => {
            event.preventDefault();
            const payload = { name: input.value };
            if (category) payload.episodic = episodic.checked;
            perform(async () => {
                await api(item.id ? resource + '/' + item.id : resource, item.id ? 'PUT' : 'POST', payload);
                await refresh(kind + ' saved.');
            });
        });
        list.append(row);
    }
}
refresh().catch(error => {
    signedIn(false);
    statusBox.textContent = error.status === 401 ? '' : error.message;
});

