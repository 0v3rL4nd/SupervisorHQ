import { apiFetch } from './api.js';

const storicoSessione = [];

export async function caricaCatalogoClienti() {
    const grid = document.getElementById('grid_soluzioni_client');
    if (!grid) return;
    grid.innerHTML = '<p class="text-muted">Caricamento catalogo...</p>';

    try {
        const res = await apiFetch('/api/v1/soluzioni');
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
            top.innerHTML = `
                <span class="solution-icon">${s.icona || '🚀'}</span>
                <span class="badge role-badge">${s.prezzo || 'Su misura'}</span>
            `;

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
                precompilaRichiestaCliente(s.prompt_precompilato || `Vorrei informazioni su: ${s.titolo}`);
            };

            card.append(top, title, desc, btn);
            grid.appendChild(card);
        });
    } catch (err) {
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
        header.innerHTML = `
            <span class="badge badge-ok">${res.status || 'COMPLETATA'}</span>
            <span class="badge role-badge">Reparto: ${res.reparto_lavorazione || 'Autonomo'}</span>
        `;

        const body = document.createElement('div');
        body.className = 'result-body';
        body.textContent = res.risposta_inviata || 'Richiesta presa in carico.';

        esitoEl.append(header, body);

        // Salva nello storico di sessione e aggiorna l'email di lookup ticket
        storicoSessione.unshift({
            ora: new Date().toLocaleTimeString('it-IT', { hour: '2-digit', minute: '2-digit' }),
            reparto: res.reparto_lavorazione || 'Autonomo',
            richiesta: testo_email.slice(0, 90) + (testo_email.length > 90 ? '...' : ''),
        });
        renderStoricoSessione();

        const lookupInput = document.getElementById('client_lookup_email');
        if (lookupInput && !lookupInput.value) {
            lookupInput.value = mittente;
        }
        await cercaTicketCliente(mittente);
    } catch (err) {
        esitoEl.innerHTML = `<span class="badge badge-err">ERRORE</span><div class="result-body text-err">${err.message}</div>`;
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
        row.innerHTML = `
            <span class="text-muted small-text">${item.ora}</span>
            <span class="badge role-badge">${item.reparto}</span>
            <span class="small-text"></span>
        `;
        row.lastElementChild.textContent = item.richiesta;
        list.appendChild(row);
    });
}

export async function cercaTicketCliente(emailOverride = null) {
    const input = document.getElementById('client_lookup_email');
    const container = document.getElementById('client_tickets_list');
    if (!container) return;

    const email = (emailOverride || input?.value || '').trim();
    if (!email) {
        alert('Inserisci la tua email per cercare i ticket.');
        return;
    }

    container.innerHTML = '<p class="text-muted small-text">Ricerca ticket in corso...</p>';
    try {
        const res = await apiFetch(`/api/v1/portale/ticket?email=${encodeURIComponent(email)}`);
        const lista = res.dati || [];
        container.innerHTML = '';

        if (!lista.length) {
            container.innerHTML = '<p class="table-empty">Nessun ticket trovato per questa email.</p>';
            return;
        }

        lista.forEach((t) => {
            const stato = (t.stato || 'APERTO').toUpperCase();
            const cls = stato === 'CHIUSO' ? 'badge-ok' : (stato === 'IN_LAVORAZIONE' ? 'badge-warn' : 'badge-err');

            const item = document.createElement('div');
            item.className = 'client-ticket-item';

            const head = document.createElement('div');
            head.className = 'bento-top';
            head.innerHTML = `
                <strong>${t.codice_ticket || 'TICKET'}</strong>
                <span class="badge ${cls}">${stato.replace('_', ' ')}</span>
            `;

            const prob = document.createElement('p');
            prob.className = 'small-text';
            prob.textContent = t.problema || '-';

            const meta = document.createElement('span');
            meta.className = 'text-muted small-text';
            meta.textContent = `Priorità: ${t.priorita || 'MEDIA'} · ${t.data_creazione || ''}`;

            item.append(head, prob, meta);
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