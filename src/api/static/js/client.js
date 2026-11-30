import { apiFetch } from './api.js';
import { gestisciSessioneScaduta } from './main.js';

let memoriaSoluzioni = [];

function pulisciStatoClientiInMemoria() {
    memoriaSoluzioni = [];
}

function isUnauthorizedError(err) {
    return err?.message === 'UNAUTHORIZED' || err?.message === 'AUTH_REQUIRED';
}

function handleClientError(err, fallbackFn = null) {
    if (isUnauthorizedError(err)) {
        pulisciStatoClientiInMemoria();
        gestisciSessioneScaduta();
        return true;
    }
    if (typeof fallbackFn === 'function') {
        fallbackFn(err);
    }
    return false;
}

export async function caricaCatalogoClienti() {
    const grid = document.getElementById('grid_soluzioni_client');
    if (!grid) return;

    grid.innerHTML = '';

    try {
        const res = await apiFetch('/api/v1/soluzioni', {}, false);
        memoriaSoluzioni = res.dati || [];

        if (!memoriaSoluzioni.length) {
            const empty = document.createElement('p');
            empty.className = 'table-empty';
            empty.textContent = 'Nessuna soluzione disponibile al momento.';
            grid.appendChild(empty);
            return;
        }

        memoriaSoluzioni.forEach(sol => {
            const card = document.createElement('article');
            card.className = 'solution-card';

            const top = document.createElement('div');

            const title = document.createElement('h3');
            title.className = 'solution-card-title';
            title.textContent = sol.icona ? `${sol.icona} · ${sol.titolo}` : sol.titolo;

            const desc = document.createElement('p');
            desc.className = 'solution-card-desc';
            desc.textContent = sol.descrizione || '';

            top.append(title, desc);

            const footer = document.createElement('div');
            footer.className = 'solution-card-footer';

            const price = document.createElement('span');
            price.className = 'solution-price';
            price.textContent = sol.prezzo || '';

            const btnUse = document.createElement('button');
            btnUse.type = 'button';
            btnUse.className = 'btn btn-sm';
            btnUse.textContent = 'Usa richiesta';
            btnUse.onclick = () => {
                const textarea = document.getElementById('client_testo');
                if (textarea && sol.prompt_precompilato) {
                    textarea.value = sol.prompt_precompilato;
                    textarea.focus();
                    textarea.scrollIntoView({ behavior: 'smooth', block: 'nearest' });
                }
            };

            footer.append(price, btnUse);
            card.append(top, footer);
            grid.appendChild(card);
        });
    } catch (err) {
        if (handleClientError(err)) return;
        const errEl = document.createElement('p');
        errEl.className = 'text-err';
        errEl.textContent = `Errore caricamento catalogo: ${err.message}`;
        grid.appendChild(errEl);
    }
}

export async function inviaPraticaCliente() {
    const emailInput = document.getElementById('client_email');
    const testoInput = document.getElementById('client_testo');
    const btn = document.getElementById('btn_invia_pratica');
    const esitoBox = document.getElementById('client_esito');

    const mittente = (emailInput?.value || '').trim();
    const testo_email = (testoInput?.value || '').trim();

    if (!mittente || !testo_email) {
        if (esitoBox) {
            esitoBox.className = 'msg msg-ai client-result-box text-err';
            esitoBox.classList.remove('hidden');
            esitoBox.textContent = 'Inserisci sia la tua email che la descrizione della richiesta.';
        }
        return;
    }

    if (btn) {
        btn.disabled = true;
        btn.textContent = 'Invio in corso...';
    }

    if (esitoBox) {
        esitoBox.className = 'msg msg-ai client-result-box';
        esitoBox.classList.remove('hidden');
        esitoBox.textContent = 'Elaborazione della richiesta in corso...';
    }

    try {
        const res = await apiFetch(
            '/api/v1/pratiche/nuova',
            {
                method: 'POST',
                body: JSON.stringify({ mittente, testo_email }),
            },
            false
        );

        if (esitoBox) {
            esitoBox.innerHTML = '';
            esitoBox.className = 'msg msg-ai client-result-box';

            const meta = document.createElement('div');
            meta.className = 'client-result-meta';
            meta.textContent = `Stato: ${res.status || 'COMPLETATA'} · Reparto: ${res.reparto_lavorazione || 'Autonomo'}`;

            const body = document.createElement('div');
            body.className = 'draft-text';
            body.textContent = res.risposta_inviata || '';

            esitoBox.append(meta, body);
        }

        if (testoInput) testoInput.value = '';
    } catch (err) {
        if (handleClientError(err)) return;
        if (esitoBox) {
            esitoBox.className = 'msg msg-ai client-result-box text-err';
            esitoBox.textContent = `Errore invio richiesta: ${err.message}`;
        }
    } finally {
        if (btn) {
            btn.disabled = false;
            btn.textContent = 'Invia Richiesta';
        }
    }
}