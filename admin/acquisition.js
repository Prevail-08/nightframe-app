/* global api, el, button, perform, refresh */
(() => {
    const panel = document.querySelector('#acquisition-manager');
    const status = document.querySelector('#acq-status');
    const search = document.querySelector('#acq-discover');
    const filter = document.querySelector('#acq-filter');
    const queue = document.querySelector('#acq-queue');
    const batch = document.querySelector('#acq-batch');
    const workspace = document.querySelector('#acq-review');
    const review = document.querySelector('#acq-review-form');
    const checks = document.querySelector('#acq-verification');
    let selected;
    let page = 1;
    let previewCleanup;
    let taxonomy;
    const pending = new Map();
    const field = name => review.elements.namedItem(name);
    const split = (value, separator) => value.split(separator).map(value => value.trim()).filter(Boolean);
    const endpoint = (id, action = '') => 'acquisition-candidates/' + id + (action ? '/' + action : '');

    function task(action, control) {
        void perform(action, status).finally(() => {
            if (control?.isConnected && control !== batch) control.disabled = false;
            updateBatch();
        });
    }

    function updateBatch() {
        batch.textContent = 'Publish verified batch (' + pending.size + ')';
        batch.disabled = !pending.size;
    }

    async function list() {
        const parameters = new URLSearchParams(new FormData(filter));
        parameters.set('page', page);
        const data = await api('acquisition-candidates?' + parameters);
        queue.replaceChildren(el('p', 'muted', data.total + ' candidates'));
        document.querySelector('#acq-prev').disabled = page === 1;
        document.querySelector('#acq-next').disabled = page * 20 >= data.total;
        for (const item of data.items) {
            const row = el('div', 'admin-row');
            const info = el('div');
            const entry = item.record;
            info.append(el('strong', '', entry.name), el('p', 'muted',
                [entry.provider, entry.external_id, entry.year, entry.runtime ? Math.round(entry.runtime / 60) + ' min' : null,
                    item.status].filter(Boolean).join(' · ')));
            if (item.inspection?.verification_error) info.append(el('p', 'muted', item.inspection.verification_error));
            row.append(info, button('Review', 'secondary', () => task(() => open(item.id))));
            queue.append(row);
        }
    }

    function anchor(label, url) {
        const link = el('a', 'text-link', label);
        link.href = url;
        link.target = '_blank';
        link.rel = 'noopener noreferrer';
        return link;
    }

    async function open(id) {
        previewCleanup?.();
        selected = await api(endpoint(id));
        taxonomy ??= await api('titles');
        const entry = selected.record;
        const saved = selected.review;
        review.reset();
        workspace.hidden = false;
        review.hidden = selected.status === 'published' || selected.status === 'withdrawn';
        document.querySelector('#acq-title').textContent = entry.name;
        const summary = document.querySelector('#acq-summary');
        summary.replaceChildren(anchor('Open provider record', entry.page),
            ...(entry.metadata_origin ? [el('p', 'muted', entry.metadata_origin)] : []),
            el('p', 'muted', [entry.creator, entry.language, entry.year, entry.runtime ? Math.round(entry.runtime / 60) + ' min' : '',
                ...entry.genres].filter(Boolean).join(' · ')),
            el('p', '', entry.rights || 'The provider supplied no rights statement.'));
        if (entry.license_url) summary.append(anchor('Provider licence claim', entry.license_url));
        if (selected.duplicates.length) summary.append(el('p', 'notice', selected.duplicates.map(item =>
            'Possible duplicate #' + item.candidate_id + ' (' + item.reason + ', ' + item.status + ')').join(' · ')));
        if (!entry.sources.length) summary.append(el('p', 'notice', 'This record has no supported direct rendition or official player.'));
        field('source_index').replaceChildren(...entry.sources.map((source, index) => new Option(
            [source.format, source.width && source.height ? source.width + ' × ' + source.height : '',
                source.size_bytes ? (source.size_bytes / 1e6).toFixed(1) + ' MB' : '',
                source.runtime ? Math.round(source.runtime / 60) + ' min' : '', source.url].filter(Boolean).join(' · '), index)));
        field('category_id').replaceChildren(...taxonomy.categories.map(row => new Option(row.name, row.id)));
        field('genre_ids').replaceChildren(...taxonomy.genres.map(row => new Option(row.name, row.id)));
        field('title').value = entry.name;
        field('year').value = entry.year || '';
        field('description').value = entry.description;
        field('artwork').value = entry.artwork;
        field('attribution').value = entry.attribution || entry.creator;
        field('license_url').value = entry.license_url;
        field('minimum_seconds').value = entry.runtime ? Math.max(900, Math.floor(entry.runtime * .97)) : 3600;
        if (saved) {
            const {metadata, source} = saved;
            field('source_index').value = entry.sources.findIndex(option => option.url === source.location);
            for (const [key, value] of Object.entries({
                basis: saved.basis, evidence: saved.evidence.join('\n'), identity_evidence: saved.identity_evidence.join('\n'),
                rights_note: source.authorization.split(' · ')[1] ?? '', conditions: source.authorization.split(' · ').slice(2).join(' · '),
                license_url: source.license_url, attribution: source.attribution, regions: source.regions.join(', '),
                expiry: source.expires_at, target: saved.target, title: metadata.name, year: metadata.year, description: metadata.description,
                artwork: metadata.poster, category_id: metadata.category_id, kind: saved.kind, minimum_seconds: saved.minimum,
                subtitle_tracks: source.subtitle_tracks.map(track => track.language + ' | ' + track.url).join('\n'),
                season: saved.season === -1 ? '' : saved.season, episode: saved.episode === -1 ? '' : saved.episode,
                series: metadata.episodes.length ? metadata.name : '', episode_name: metadata.episodes[0]?.name
            })) field(key).value = value ?? '';
            for (const option of field('genre_ids').options) option.selected = metadata.genre_ids.includes(Number(option.value));
            field('download').checked = source.download_allowed;
            field('offline').checked = source.offline_allowed;
            field('worldwide').checked = !source.regions.length;
            field('verified').checked = true;
        }
        document.querySelector('#acq-match-result').textContent = saved
            ? 'Match: ' + saved.match.level + ' · ' + (saved.target || 'new catalogue entry') : '';
        renderChecks();
        const history = document.querySelector('#acq-history');
        history.replaceChildren(el('h3', '', 'Import history'),
            ...selected.history.map(item => el('p', 'muted', item.created_at + ' · ' + item.event + ' · ' + item.detail)),
            ...selected.registered_sources.map(source => el('p', 'muted', '#' + source.id + ' · ' + source.verification +
                ' · ' + (source.verification_error || source.location))));
    }

    function refreshItem(action, payload) {
        const id = selected.id;
        return api(endpoint(id, action), 'POST', payload).then(async () => {
            pending.delete(id);
            await open(id);
            await list();
        });
    }

    function renderChecks() {
        checks.replaceChildren();
        if (selected.status === 'published') checks.append(button('Recheck published source', 'secondary',
            () => task(() => refreshItem('recheck', {}))));
        if (selected.status === 'pending' && selected.review) checks.append(button('Verify technical source', 'secondary',
            () => task(() => refreshItem('probe', {revision: selected.revision}))));
        const result = selected.inspection;
        if (result) {
            checks.append(el('p', 'muted', [result.verification, result.video_codec, result.dimensions?.join(' × '),
                result.duration ? Math.round(result.duration) + ' s' : '', result.verification_error].filter(Boolean).join(' · ')));
            if (selected.status === 'pending' && ['verified', 'attested'].includes(result.verification)) {
                checks.append(button('Open candidate preview', 'secondary', () => preview(result)));
            }
        }
        if (selected.status === 'pending' || selected.status === 'published') {
            const removal = el('form');
            const label = el('label', '', 'Rejection or withdrawal reason');
            const input = el('input');
            input.required = true;
            input.maxLength = 750;
            const submit = el('button', 'button danger', selected.status === 'published' ? 'Withdraw source' : 'Reject candidate');
            label.append(input);
            removal.append(label, submit);
            removal.addEventListener('submit', event => {
                event.preventDefault();
                task(() => refreshItem('reject', {revision: selected.revision, reason: input.value}), submit);
            });
            checks.append(removal);
        }
    }

    function preview(result) {
        if (checks.querySelector('.acq-preview')) return;
        const container = el('div', 'acq-preview');
        const embedded = selected.review.source.protocol === 'embed';
        const player = el(embedded ? 'iframe' : 'video');
        player.title = 'Candidate playback preview';
        let started = false;
        let seeked = false;
        let chosenTime;
        let releaseHls;
        const manual = el('input');
        manual.type = 'checkbox';
        const manualTime = el('input');
        manualTime.type = 'number';
        manualTime.min = '900';
        manualTime.max = '86400';
        if (embedded) {
            player.allow = 'fullscreen; encrypted-media; picture-in-picture';
            player.referrerPolicy = 'strict-origin-when-cross-origin';
            const confirmation = el('label', '', 'I started and sought through the full work in the official player');
            const runtime = el('label', '', 'Observed full runtime in seconds');
            confirmation.append(manual);
            runtime.append(manualTime);
            container.append(confirmation, runtime);
        } else {
            player.controls = true;
            player.preload = 'metadata';
            player.playsInline = true;
            player.addEventListener('timeupdate', () => {
                if (!player.paused && player.currentTime > .15 && chosenTime === undefined) started = true;
            });
            player.addEventListener('seeked', () => {
                if (started && chosenTime !== undefined && Math.abs(player.currentTime - chosenTime) < 2) seeked = true;
            });
            container.append(button('Test seek to midpoint', 'secondary', () => {
                if (!started || !Number.isFinite(player.duration)) {
                    status.textContent = 'Start playback before testing a midpoint seek.';
                    return;
                }
                chosenTime = player.duration / 2;
                player.currentTime = chosenTime;
            }));
        }
        container.prepend(player);
        checks.append(container);
        if (selected.review.source.protocol === 'hls' && !player.canPlayType('application/vnd.apple.mpegurl')) {
            void import('/ui/cinema.js').then(module => module.previewHls(player, result.preview_url)).then(stop => {
                if (player.isConnected) releaseHls = stop;
                else stop();
            }).catch(error => { status.textContent = error.message; });
        } else player.src = result.preview_url;
        previewCleanup = () => {
            releaseHls?.();
            if (!embedded) { player.pause(); player.removeAttribute('src'); player.load(); }
            container.remove();
        };
        function observation() {
            if (embedded ? !manual.checked || !manualTime.checkValidity() || !Number(manualTime.value)
                : !started || !seeked || !player.videoWidth) throw new Error('Confirm actual playback, runtime and a successful seek first.');
            return {started: true, seeked: true, duration: Math.round(embedded ? Number(manualTime.value) : player.duration),
                width: embedded ? null : player.videoWidth, height: embedded ? null : player.videoHeight};
        }
        container.append(button('Publish verified candidate', 'primary', () => task(async () => {
            await refreshItem('approve', {revision: selected.revision, browser: observation()});
            await refresh();
        })), button('Queue verified candidate for batch', 'secondary', () => task(async () => {
            pending.set(selected.id, {id: selected.id, revision: selected.revision, browser: observation()});
            status.textContent = 'Candidate queued. The batch action checks each review before publishing.';
        })));
    }

    search.addEventListener('submit', event => {
        event.preventDefault();
        task(async () => {
            const values = new FormData(search);
            const result = await api('acquisition-candidates', 'POST',
                {provider: values.get('provider'), query: values.get('query'), exact: values.get('exact') === 'true'});
            await list();
            status.textContent = result.items.length + ' candidates found. ' + result.issues.length + ' records could not be read.';
        });
    });
    filter.addEventListener('submit', event => {
        event.preventDefault();
        page = 1;
        task(list);
    });
    function goPage(amount) {
        page += amount;
        task(list);
    }
    document.querySelector('#acq-prev').addEventListener('click', () => goPage(-1));
    document.querySelector('#acq-next').addEventListener('click', () => goPage(1));
    review.addEventListener('submit', event => {
        event.preventDefault();
        const payload = Object.fromEntries(new FormData(review));
        for (const key of ['source_index', 'year', 'category_id', 'minimum_seconds', 'season', 'episode']) {
            payload[key] = payload[key] === '' ? null : Number(payload[key]);
        }
        for (const key of ['download', 'offline', 'worldwide', 'verified']) payload[key] = field(key).checked;
        payload.subtitle_tracks = split(payload.subtitle_tracks, /\r?\n/).map(line => {
            const [language, url] = split(line, '|');
            return {language, url};
        });
        payload.evidence = split(payload.evidence, /\r?\n/);
        payload.identity_evidence = split(payload.identity_evidence, /\r?\n/);
        payload.regions = split(payload.regions.toUpperCase(), /[\s,]+/);
        payload.genre_ids = [...field('genre_ids').selectedOptions].map(option => Number(option.value));
        payload.revision = selected.revision;
        task(() => refreshItem('review', payload));
    });
    document.querySelector('#acq-match').addEventListener('click', () => task(async () => {
        const info = await api(endpoint(selected.id, 'match'), 'POST', {target: field('target').value,
            season: field('season').value === '' ? null : Number(field('season').value),
            episode: field('episode').value === '' ? null : Number(field('episode').value)});
        document.querySelector('#acq-match-result').textContent =
            [info.title, info.episode, info.level, ...info.signals].filter(Boolean).join(' · ');
    }));
    batch.addEventListener('click', () => task(async () => {
        const result = await api('acquisition-batch', 'POST', {items: [...pending.values()]});
        pending.clear();
        await list();
        await refresh();
        status.textContent = result.items.map(row => '#' + row.id + ' ' + (row.error || 'published')).join(' · ');
    }));
    panel.addEventListener('toggle', () => {
        if (!panel.open) { previewCleanup?.(); return; }
        task(async () => {
            taxonomy = await api('titles');
            document.querySelector('#acq-genres').replaceChildren(...taxonomy.genres.map(row => new Option(row.name)));
            await list();
        });
    });
    document.querySelector('#logout').addEventListener('click', () => { previewCleanup?.(); pending.clear(); });
    updateBatch();
})();
