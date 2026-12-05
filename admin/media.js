(() => {
    const section = document.querySelector('#media-manager');
    const status = document.querySelector('#media-status');
    const search = document.querySelector('#media-search');
    const target = document.querySelector('#media-target');
    const identity = document.querySelector('#media-identity');
    const season = document.querySelector('#media-season');
    const episode = document.querySelector('#media-episode');
    const flat = document.querySelector('#media-flat-number');
    const add = document.querySelector('#media-add');
    const editor = document.querySelector('#media-editor');
    const editorTitle = document.querySelector('#media-editor-title');
    const records = document.querySelector('#media-records');
    let selection;
    let editing;
    let editorTarget;
    let searchRevision = 0;
    let targetRevision = 0;

    async function api(path, method = 'GET', body) {
        const response = await fetch('/api/admin/' + path, {
            method, headers: {'Content-Type': 'application/json', 'X-Nightframe-Action': '1'},
            body: body === undefined ? undefined : JSON.stringify(body),
        });
        const result = await response.json();
        if (!response.ok) throw new Error(result.error || 'The media request failed.');
        return result;
    }

    async function run(task, control) {
        if (control) control.disabled = true;
        status.textContent = '';
        try { await task(); }
        catch (error) { status.textContent = error.message; }
        finally { if (control?.isConnected) control.disabled = false; }
    }

    function option(label, value) { return new Option(label, String(value)); }
    const choice = (label = 'Choose…') => option(label, '');
    const field = name => editor.elements.namedItem(name);
    const show = (id, visible) => { document.querySelector(id).hidden = !visible; };

    function updateAdd() {
        add.disabled = !selection || (selection.episodic && (selection.flat_episode_count != null
            ? !flat.value || !flat.checkValidity() : !episode.value));
    }

    async function readTarget() {
        const revision = ++targetRevision;
        selection = undefined;
        updateAdd();
        const params = new URLSearchParams({identifier: identity.value});
        if (season.value) params.set('season', season.value);
        const result = await api('media-target?' + params);
        if (revision !== targetRevision) return;
        const selectedSeason = season.value;
        selection = result;
        const flatIndex = result.flat_episode_count != null;
        show('#media-season-field', result.episodic && !flatIndex && result.seasons.length > 0);
        show('#media-episode-field', result.episodic && !flatIndex);
        show('#media-flat-field', result.episodic && flatIndex);
        flat.max = result.flat_episode_count ?? '';
        season.replaceChildren(choice(), ...result.seasons.map(row => option(row.name ?? 'Season ' + row.number, row.number)));
        season.value = selectedSeason;
        episode.replaceChildren(choice(), ...result.episodes.filter(row => row.number && row.season != null).map(row =>
            option(`S${row.season} E${row.number} — ${row.name || 'Episode ' + row.number}`, `${row.season}:${row.number}`)));
        updateAdd();
    }

    search.addEventListener('submit', event => {
        event.preventDefault();
        const revision = ++searchRevision;
        targetRevision++;
        target.hidden = true;
        void run(async () => {
            const {items} = await api('media-search?' + new URLSearchParams(new FormData(search)));
            if (revision !== searchRevision) return;
            identity.replaceChildren(choice(), ...items.map(item => option(
                `${item.name}${item.year ? ' (' + item.year + ')' : ''} · ${item.identifier}`, item.identifier)));
            target.hidden = !items.length;
            selection = undefined;
            updateAdd();
            if (!items.length) status.textContent = 'No matching catalogue titles.';
        }, event.submitter);
    });
    identity.addEventListener('change', () => {
        season.value = ''; flat.value = ''; selection = undefined; updateAdd();
        if (identity.value) void run(readTarget);
        else {
            targetRevision++;
            show('#media-season-field', false); show('#media-episode-field', false); show('#media-flat-field', false);
        }
    });
    season.addEventListener('change', () => void run(readTarget));
    episode.addEventListener('change', updateAdd);
    flat.addEventListener('input', updateAdd);

    function openEditor(source) {
        editing = source?.id;
        editorTarget = null;
        if (!source) {
            editorTarget = {identifier: selection.identifier};
            if (selection.episodic) {
                const [s, e] = selection.flat_episode_count != null ? [0, Number(flat.value)] : episode.value.split(':').map(Number);
                Object.assign(editorTarget, {season: s, episode: e});
            }
        }
        editor.reset();
        const metadata = source ? JSON.parse(source.metadata) : null;
        const position = source ?? editorTarget;
        const coordinate = position.season >= 0 ? ` · S${position.season} E${position.episode}` : '';
        editorTitle.textContent = `${source ? 'Edit' : 'Add'} source for ${metadata?.name ?? selection.name}${coordinate}`;
        if (source) {
            for (const name of ['label', 'format', 'location', 'authorization', 'license_url', 'attribution', 'width', 'height', 'expires_at', 'download_delivery']) {
                field(name).value = source[name] ?? '';
            }
            for (const name of ['stream_allowed', 'download_allowed', 'offline_allowed', 'enabled']) field(name).checked = Boolean(source[name]);
            field('regions').value = source.regions.join(', ');
            for (const [name, key] of [['subtitle_tracks', 'url'], ['audio_tracks', 'name']]) {
                field(name).value = source[name].map(track => `${track.language || 'und'} | ${track[key] ?? ''}`).join('\n');
            }
        }
        editor.hidden = false;
        field('label').focus();
    }

    add.addEventListener('click', () => openEditor());
    document.querySelector('#media-cancel').addEventListener('click', () => { editor.hidden = true; });
    editor.addEventListener('submit', event => {
        event.preventDefault();
        void run(async () => {
            const data = Object.fromEntries(new FormData(editor));
            for (const name of ['stream_allowed', 'download_allowed', 'offline_allowed', 'enabled']) data[name] = field(name).checked;
            for (const name of ['width', 'height']) data[name] = data[name] ? Number(data[name]) : null;
            data.expires_at = data.expires_at || null;
            data.regions = data.regions.toUpperCase().split(/[,\s]+/).filter(Boolean);
            for (const [name, key] of [['subtitle_tracks', 'url'], ['audio_tracks', 'name']]) {
                data[name] = data[name].split('\n').filter(line => line.trim()).map(line => {
                    const [language, label] = line.split('|', 2).map(value => value.trim());
                    return {language, [key]: label ?? ''};
                });
            }
            if (editorTarget) Object.assign(data, editorTarget);
            await api(editing ? 'media-sources/' + editing : 'media-sources', editing ? 'PUT' : 'POST', data);
            editor.hidden = true;
            await refresh();
            status.textContent = 'Source saved. Run verification before playback.';
        }, event.submitter);
    });

    function action(label, fn) {
        const button = document.createElement('button');
        button.type = 'button'; button.className = 'button secondary'; button.textContent = label;
        button.addEventListener('click', () => void run(fn, button));
        return button;
    }

    function line(tag, text) { const node = document.createElement(tag); node.textContent = text; return node; }

    async function refresh() {
        const {items} = await api('media-sources');
        records.replaceChildren(...items.map(source => {
            const item = document.createElement('article');
            item.className = 'media-record';
            const meta = JSON.parse(source.metadata);
            const coordinate = source.season >= 0 ? ` · S${source.season} E${source.episode}` : '';
            item.append(line('strong', `${meta.name}${coordinate} · ${source.label}`),
                line('p', `${source.identifier} · ${source.format.toUpperCase()} · ${source.enabled ? source.verification : 'disabled'}` +
                    (source.verified_at ? ` · ${source.verified_at}` : '')));
            if (source.verification_error) item.append(line('p', source.verification_error));
            if (source.protocol === 'progressive') {
                const size = source.size_bytes ? new Intl.NumberFormat().format(source.size_bytes) + ' bytes' : 'size unverified';
                const dimensions = source.height ? `${source.width}×${source.height}` : 'dimensions unspecified';
                item.append(line('p', [dimensions, size, source.download_allowed ? 'Download rights recorded' : 'Streaming only'].join(' · ')));
                if (source.download_verification) item.append(line('p', 'CDN download: ' + source.download_verification));
            }
            if (source.variants.length) item.append(line('p', 'Manifest renditions: ' + source.variants.map(row => row.width + '×' + row.height).join(', ')));
            const controls = document.createElement('div'); controls.className = 'actions';
            controls.append(action('Edit source', () => openEditor(source)), action('Verify source', async () => {
                const embed = source.protocol === 'embed';
                if (embed && !window.confirm('Confirm that you tested this authorized full-length embed in a browser.')) return;
                status.textContent = 'Verifying source…';
                const {source: result} = await api(`media-sources/${source.id}/verify`, 'POST', {confirmed_embed: embed});
                await refresh();
                status.textContent = result.verification === 'verified' ? 'Media verification passed.' : (result.verification_error || result.verification);
            }), action(source.enabled ? 'Disable source' : 'Enable source', async () => {
                await api(`media-sources/${source.id}`, 'PUT', {enabled: !source.enabled}); await refresh();
            }), action('Remove source', async () => {
                if (!window.confirm('Remove this source mapping?')) return;
                await api(`media-sources/${source.id}`, 'DELETE'); await refresh();
            }));
            item.append(controls);
            return item;
        }));
        if (!items.length) records.append(line('p', 'No registered media sources.'));
    }

    section.addEventListener('toggle', () => { if (section.open) void run(refresh); });
})();
