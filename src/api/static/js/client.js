import { apiFetch } from './api.js';

const storicoSessione = [];
let catalogRequestId = 0;

export async function caricaCatalogoClienti() {
    const grid = document.getElementById('grid_soluzioni_client');
    if (!grid) return;

    const reqId = ++catalogRequestId;
    grid.innerHTML = '<p class="text-muted">Caricamento catalogo...</p>';

    try {
        const res = await apiFetch('/api/v1/soluzioni');
        if (reqId !== catalogRequestId) return; // Ignora risposte obsolete

        const lista = res.dati || [];
        grid.innerHTML = '';

        if (!lista.length) {
            grid.innerHTML = '<p class="table-empty">Nessuna soluzione disponibile al momento.</p>';
            return;
        }

        lista.forEach((s) => {
            const card = document.createElement('div');
            card.className = 'solution-card';

            const top = document.createElement('div');
            top.className = 'solution-top';

            const iconSpan = document.createElement('span');
            iconSpan.className = 'solution-icon';
            iconSpan.textContent = s.icona || '🚀';

            const priceBadge = document.createElement('span');
            priceBadge.className = 'badge role-badge';
            priceBadge.textContent = s.prezzo || 'Su misura';

            top.append(iconSpan, priceBadge);

            const title = document.createElement('h3');
            title.textContent = s.titolo;

            const desc = document.createElement('p');
            desc.className = 'text-muted small-text';
            desc.textContent = s.descrizione;

            const btn = document.createElement('button');
            btn.type = 'button';
            btn.className = 'btn btn-sm btn-primary';
            btn.textContent = 'Richiedi questa soluzione';
            btn.onclick = () => {
                precompilaRichiestaCliente(
                    s.prompt_precompilato || `Vorrei informazioni su: ${s.titolo}`
                );
            };

            card.append(top, title, desc, btn);
            grid.appendChild(card);
        });
    } catch (err) {
        if (reqId !== catalogRequestId) return;
        grid.innerHTML = `<p class="text-err">Errore caricamento catalogo: ${err.message}</p>`;
    }
}

export function precompilaRichiestaCliente(testo) {
    const area = document.getElementById('client_testo');
    const card = document.getElementById('client_form_card');
    if (area) {
        area.value = testo;
        area.focus();
    }
    card?.scrollIntoView({ behavior: 'smooth', block: 'center' });
}

export async function inviaPraticaCliente() {
    const emailEl = document.getElementById('client_email');
    const testoEl = document.getElementById('client_testo');
    const esitoEl = document.getElementById('client_esito');
    const btn = document.getElementById('btn_invia_pratica');

    const mittente = (emailEl?.value || '').trim();
    const testo_email = (testoEl?.value || '').trim();

    if (!mittente || !testo_email) {
        alert('Inserisci sia la tua email che il testo della richiesta.');
        return;
    }

    btn.disabled = true;
    btn.textContent = 'Elaborazione AI in corso...';
    esitoEl.classList.remove('hidden');
    esitoEl.innerHTML = '<p class="text-muted">Il Supervisore AI sta analizzando e instradando la tua richiesta...</p>';

    try {
        const res = await apiFetch('/api/v1/pratiche/nuova', {
            method: 'POST',
            body: JSON.stringify({ mittente, testo_email }),
        });

        esitoEl.innerHTML = '';
        const header = document.createElement('div');
        header.className = 'result-header';

        const statusBadge = document.createElement('span');
        statusBadge.className = 'badge badge-ok';
        statusBadge.textContent = res.status || 'COMPLETATA';

        const deptBadge = document.createElement('span');
        deptBadge.className = 'badge role-badge';
        deptBadge.textContent = `Reparto: ${res.reparto_lavorazione || 'Autonomo'}`;

        header.append(statusBadge, deptBadge);

        const body = document.createElement('div');
        body.className = 'result-body';
        body.textContent = res.risposta_inviata || 'Richiesta presa in carico.';

        esitoEl.append(header, body);

        storicoSessione.unshift({
            ora: new Date().toLocaleTimeString('it-IT', { hour: '2-digit', minute: '2-digit' }),
            reparto: res.reparto_lavorazione || 'Autonomo',
            richiesta: testo_email.slice(0, 90) + (testo_email.length > 90 ? '...' : ''),
        });
        renderStoricoSessione();

        const lookupInput = document.getElementById('client_lookup_email');
        if (lookupInput && email) {
            lookupInput.value = email;
            document.getElementById('btn_cerca_ticket_cliente')?.click();
        }

        await cercaTicketCliente(mittente);
    } catch (err) {
        esitoEl.innerHTML = '';
        const errBadge = document.createElement('span');
        errBadge.className = 'badge badge-err';
        errBadge.textContent = 'ERRORE';
        const errBody = document.createElement('div');
        errBody.className = 'result-body text-err';
        errBody.textContent = err.message;
        esitoEl.append(errBadge, errBody);
    } finally {
        btn.disabled = false;
        btn.textContent = 'Invia Richiesta';
    }
}

function renderStoricoSessione() {
    const wrap = document.getElementById('client_history_wrap');
    const list = document.getElementById('client_history_list');
    if (!wrap || !list) return;

    wrap.classList.remove('hidden');
    list.innerHTML = '';
    storicoSessione.slice(0, 5).forEach((item) => {
        const row = document.createElement('div');
        row.className = 'history-item';

        const timeSpan = document.createElement('span');
        timeSpan.className = 'text-muted small-text';
        timeSpan.textContent = item.ora;

        const deptSpan = document.createElement('span');
        deptSpan.className = 'badge role-badge';
        deptSpan.textContent = item.reparto;

        const reqSpan = document.createElement('span');
        reqSpan.className = 'small-text';
        reqSpan.textContent = item.richiesta;

        row.append(timeSpan, deptSpan, reqSpan);
        list.appendChild(row);
    });
}

export async function cercaTicketCliente(emailOverride = null) {
    const input = document.getElementById('client_lookup_email');
    const container = document.getElementById('client_tickets_list');
    const kpiRow = document.getElementById('client_tickets_kpi');
    if (!container) return;

    const email = (emailOverride || input?.value || '').trim();
    if (!email) {
        alert('Inserisci la tua email per cercare i ticket.');
        return;
    }

    container.innerHTML = '<p class="text-muted small-text">Ricerca ticket in corso...</p>';
    kpiRow?.classList.add('hidden');

    try {
        const res = await apiFetch(`/api/v1/portale/ticket?email=${encodeURIComponent(email)}`);
        const lista = res.dati || [];
        container.innerHTML = '';

        if (!lista.length) {
            container.innerHTML = '<p class="table-empty">Nessun ticket trovato per questa email.</p>';
            return;
        }

        const nAperti = lista.filter((t) => (t.stato || '').toUpperCase() === 'APERTO').length;
        const nLav = lista.filter((t) => (t.stato || '').toUpperCase() === 'IN_LAVORAZIONE').length;
        const nChiusi = lista.filter((t) => (t.stato || '').toUpperCase() === 'CHIUSO').length;
        if (kpiRow) {
            kpiRow.innerHTML = `
                <div class="client-kpi-pill"><strong class="text-err">${nAperti}</strong><span>Aperti</span></div>
                <div class="client-kpi-pill"><strong class="text-warn">${nLav}</strong><span>In lavorazione</span></div>
                <div class="client-kpi-pill"><strong class="text-ok">${nChiusi}</strong><span>Risolti</span></div>
            `;
            kpiRow.classList.remove('hidden');
        }

        lista.forEach((t) => {
            const stato = (t.stato || 'APERTO').toUpperCase();
            const cls = stato === 'CHIUSO' ? 'badge-ok' : (stato === 'IN_LAVORAZIONE' ? 'badge-warn' : 'badge-err');

            const s1 = stato === 'APERTO' ? 'active' : 'done';
            const s2 = stato === 'IN_LAVORAZIONE' ? 'active' : (stato === 'CHIUSO' ? 'done' : '');
            const s3 = stato === 'CHIUSO' ? 'done' : '';

            const item = document.createElement('div');
            item.className = 'client-ticket-item';

            const head = document.createElement('div');
            head.className = 'bento-top';

            const codeEl = document.createElement('strong');
            codeEl.textContent = t.codice_ticket || 'TICKET';

            const stateEl = document.createElement('span');
            stateEl.className = `badge ${cls}`;
            stateEl.textContent = stato.replace('_', ' ');

            head.append(codeEl, stateEl);

            const prob = document.createElement('p');
            prob.className = 'small-text';
            prob.textContent = t.problema || '-';

            const stepper = document.createElement('div');
            stepper.className = 'ticket-stepper';
            stepper.innerHTML = `
                <div class="step-item ${s1}">1. Ricevuto</div>
                <div class="step-item ${s2}">2. In Lavorazione</div>
                <div class="step-item ${s3}">3. Risolto</div>
            `;

            const meta = document.createElement('span');
            meta.className = 'text-muted small-text';
            meta.textContent = `Priorità: ${t.priorita || 'MEDIA'} · ${t.data_creazione || ''}`;

            item.append(head, prob, stepper, meta);
            container.appendChild(item);
        });
    } catch (err) {
        container.innerHTML = `<p class="text-err small-text">Errore ricerca ticket: ${err.message}</p>`;
    }
}

export function inizializzaEventiClient() {
    document.querySelectorAll('.quick-action-btn').forEach((btn) => {
        btn.addEventListener('click', () => {
            precompilaRichiestaCliente(btn.dataset.quick || '');
        });
    });

    document.getElementById('btn_pulisci_pratica')?.addEventListener('click', () => {
        const t = document.getElementById('client_testo');
        const e = document.getElementById('client_esito');
        if (t) t.value = '';
        if (e) e.classList.add('hidden');
    });

    document.getElementById('btn_cerca_ticket_cliente')?.addEventListener('click', () => {
        cercaTicketCliente();
    });
}