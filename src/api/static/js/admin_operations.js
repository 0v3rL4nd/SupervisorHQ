import { apiFetch } from './api.js';
import { haTool } from './capabilities_ui.js';
import { adminState, aggiornaKPI, handleAdminError } from './admin_state.js';

/* --- TICKET --- */
export async function caricaTicket() {
    try {
        const res = await apiFetch('/api/v1/amministrazione/ticket', {}, true);
        adminState.ticket = res.dati || [];
        renderTicket();
        aggiornaKPI();
    } catch (err) {
        if (handleAdminError(err)) return;
    }
}

export function renderTicket() {
    const tbody = document.getElementById('tbody_ticket');
    const filtro = document.getElementById('filtro_ticket').value;
    tbody.innerHTML = '';

    const lista = adminState.ticket.filter(t => filtro === 'TUTTI' || (t.stato || '').toUpperCase() === filtro);
    if (!lista.length) {
        tbody.innerHTML = '<tr><td colspan="6" class="table-empty">Nessun ticket trovato.</td></tr>';
        return;
    }

    lista.forEach(t => {
        const tr = document.createElement('tr');
        const stato = (t.stato || 'APERTO').toUpperCase();
        const prio = (t.priorita || 'MEDIA').toUpperCase();

        [t.codice_ticket, t.email_cliente, t.problema].forEach(val => {
            const td = document.createElement('td');
            td.textContent = val;
            tr.appendChild(td);
        });

        const tdPrio = document.createElement('td');
        const bPrio = document.createElement('span');
        bPrio.className = `badge ${prio === 'CRITICA' || prio === 'ALTA' ? 'badge-err' : 'badge-warn'}`;
        bPrio.textContent = prio;
        tdPrio.appendChild(bPrio);

        const tdStato = document.createElement('td');
        const bStato = document.createElement('span');
        bStato.className = `badge ${stato === 'CHIUSO' ? 'badge-ok' : stato === 'IN_LAVORAZIONE' ? 'badge-warn' : 'badge-err'}`;
        bStato.textContent = stato.replace('_', ' ');
        tdStato.appendChild(bStato);

        const tdAz = document.createElement('td');
        tdAz.className = 'action-group';

        const trAi = document.createElement('tr');
        trAi.className = 'hidden';
        const tdAi = document.createElement('td');
        tdAi.colSpan = 6;
        tdAi.className = 'ticket-draft-cell';
        trAi.appendChild(tdAi);

        if (stato === 'APERTO') {
            const b1 = document.createElement('button');
            b1.className = 'btn btn-sm';
            b1.textContent = 'Prendi';
            b1.onclick = () => aggiornaTicket(t.codice_ticket, 'IN_LAVORAZIONE');
            tdAz.appendChild(b1);
        }

        if (stato !== 'CHIUSO') {
            const bAi = document.createElement('button');
            bAi.className = 'btn btn-primary btn-sm';
            bAi.textContent = 'Risolvi AI';
            bAi.onclick = async () => {
                bAi.disabled = true;
                bAi.textContent = 'Analisi...';
                try {
                    const res = await apiFetch(
                        `/api/v1/amministrazione/ticket/${encodeURIComponent(t.codice_ticket)}/proponi-risoluzione`,
                        { method: 'POST' },
                        true
                    );
                    renderBozzaTicket(tdAi, trAi, t, res.dati);
                    trAi.classList.remove('hidden');
                } catch (err) {
                    if (handleAdminError(err)) return;
                    alert(`Errore agente supporto: ${err.message}`);
                } finally {
                    bAi.disabled = false;
                    bAi.textContent = 'Risolvi AI';
                }
            };
            tdAz.appendChild(bAi);

            const b2 = document.createElement('button');
            b2.className = 'btn btn-success btn-sm';
            b2.textContent = 'Chiudi';
            b2.onclick = () => aggiornaTicket(t.codice_ticket, 'CHIUSO');
            tdAz.appendChild(b2);
        }

        const bEdit = document.createElement('button');
        bEdit.className = 'btn btn-sm';
        bEdit.textContent = 'Modifica';
        bEdit.onclick = async () => {
            const nuovoProblema = prompt('Descrizione problema:', t.problema);
            if (nuovoProblema === null) return;
            const nuovaPrio = prompt('Priorità (BASSA, MEDIA, ALTA, CRITICA):', prio);
            if (nuovaPrio === null) return;
            try {
                await apiFetch(`/api/v1/amministrazione/ticket/${encodeURIComponent(t.codice_ticket)}`, {
                    method: 'PUT',
                    body: JSON.stringify({ problema: nuovoProblema.trim(), priorita: nuovaPrio.trim().toUpperCase() })
                }, true);
                await caricaTicket();
            } catch (err) {
                if (handleAdminError(err)) return;
                alert(`Errore modifica ticket: ${err.message}`);
            }
        };
        tdAz.appendChild(bEdit);

        if (haTool('elimina_record')) {
            const bDel = document.createElement('button');
            bDel.className = 'btn btn-danger btn-sm';
            bDel.textContent = 'Elimina';
            bDel.onclick = async () => {
                if (!confirm(`Eliminare definitivamente il ticket ${t.codice_ticket}?`)) return;
                try {
                    await apiFetch(`/api/v1/amministrazione/ticket/${encodeURIComponent(t.codice_ticket)}`, { method: 'DELETE' }, true);
                    await caricaTicket();
                } catch (err) {
                    if (handleAdminError(err)) return;
                    alert(`Errore eliminazione ticket: ${err.message}`);
                }
            };
            tdAz.appendChild(bDel);
        }

        tr.append(tdPrio, tdStato, tdAz);
        tbody.append(tr, trAi);
    });
}

function renderBozzaTicket(container, rowEl, ticket, bozza) {
    container.innerHTML = '';

    const box = document.createElement('div');
    box.className = 'ticket-draft-stack';

    const diag = document.createElement('div');
    diag.className = 'ticket-diag-box';
    diag.textContent = `DIAGNOSI:\n${bozza.diagnosi || '-'}\n\nPIANO D'AZIONE:\n${bozza.piano_azione || '-'}`;

    const inOgg = document.createElement('input');
    inOgg.type = 'text';
    inOgg.value = bozza.oggetto_email || `[${ticket.codice_ticket}] Aggiornamento assistenza`;

    const inRisp = document.createElement('textarea');
    inRisp.rows = 5;
    inRisp.value = bozza.risposta_cliente || '';

    const selStato = document.createElement('select');
    ['IN_LAVORAZIONE', 'CHIUSO'].forEach(s => {
        const opt = document.createElement('option');
        opt.value = s;
        opt.textContent = `Stato dopo commit: ${s.replace('_', ' ')}`;
        if (s === (bozza.stato_suggerito || 'IN_LAVORAZIONE')) opt.selected = true;
        selStato.appendChild(opt);
    });

    const inPrompt = document.createElement('textarea');
    inPrompt.rows = 2;
    inPrompt.placeholder = 'Istruzioni per rigenerare con AI...';

    const btnRow = document.createElement('div');
    btnRow.className = 'action-group-wrap';

    const bRegen = document.createElement('button');
    bRegen.className = 'btn btn-sm';
    bRegen.textContent = 'Rigenera con AI';
    bRegen.onclick = async () => {
        const note = inPrompt.value.trim();
        if (!note) return alert('Scrivi almeno una nota o istruzione per rigenerare.');
        bRegen.disabled = true;
        bRegen.textContent = 'Rigenerazione...';
        try {
            const res = await apiFetch(
                `/api/v1/amministrazione/ticket/${encodeURIComponent(ticket.codice_ticket)}/rigenera-risoluzione`,
                {
                    method: 'POST',
                    body: JSON.stringify({
                        istruzioni_utente: note,
                        bozza_corrente: {
                            diagnosi: bozza.diagnosi,
                            piano_azione: bozza.piano_azione,
                            oggetto_email: inOgg.value.trim(),
                            risposta_cliente: inRisp.value.trim(),
                            stato_suggerito: selStato.value,
                        }
                    })
                },
                true
            );
            renderBozzaTicket(container, rowEl, ticket, res.dati);
        } catch (err) {
            if (handleAdminError(err)) return;
            alert(`Errore rigenerazione: ${err.message}`);
            bRegen.disabled = false;
            bRegen.textContent = 'Rigenera con AI';
        }
    };

    const bCommit = document.createElement('button');
    bCommit.className = 'btn btn-success btn-sm';
    bCommit.textContent = 'Committa & Invia al Cliente';
    bCommit.onclick = async () => {
        bCommit.disabled = true;
        bCommit.textContent = 'Invio...';
        try {
            await apiFetch(
                `/api/v1/amministrazione/ticket/${encodeURIComponent(ticket.codice_ticket)}/committa-risoluzione`,
                {
                    method: 'POST',
                    body: JSON.stringify({
                        oggetto_email: inOgg.value.trim(),
                        risposta_cliente: inRisp.value.trim(),
                        nuovo_stato: selStato.value,
                        invia_email_cliente: true,
                    })
                },
                true
            );
            await caricaTicket();
        } catch (err) {
            if (handleAdminError(err)) return;
            alert(`Errore commit ticket: ${err.message}`);
            bCommit.disabled = false;
            bCommit.textContent = 'Committa & Invia al Cliente';
        }
    };

    const bClose = document.createElement('button');
    bClose.className = 'btn btn-danger btn-sm';
    bClose.textContent = 'Chiudi bozza';
    bClose.onclick = () => rowEl.classList.add('hidden');

    btnRow.append(bRegen);
    if (haTool('approva_risoluzione_ticket')) btnRow.append(bCommit);
    btnRow.append(bClose);

    box.append(diag, inOgg, inRisp, selStato, inPrompt, btnRow);
    container.appendChild(box);
}

async function aggiornaTicket(codice, stato) {
    try {
        await apiFetch(`/api/v1/amministrazione/ticket/${encodeURIComponent(codice)}/stato`, {
            method: 'PUT',
            body: JSON.stringify({ stato })
        }, true);
        await caricaTicket();
    } catch (err) {
        if (handleAdminError(err)) return;
        alert(`Errore aggiornamento ticket: ${err.message}`);
    }
}

/* --- FATTURE --- */
export function inizializzaFattureUI() {
    const filtroEl = document.getElementById('filtro_fatture_direzione');
    if (filtroEl && !filtroEl.dataset.boundChange) {
        filtroEl.dataset.boundChange = '1';
        filtroEl.addEventListener('change', () => {
            caricaFatture();
        });
    }
}

export async function caricaFatture() {
    const tbody = document.getElementById('tbody_fatture');
    const filtroEl = document.getElementById('filtro_fatture_direzione');
    const filtroDir = (filtroEl?.value || 'TUTTE').toUpperCase();
    tbody.innerHTML = '';

    try {
        const query = filtroDir !== 'TUTTE' ? `?direzione=${encodeURIComponent(filtroDir)}` : '';
        const res = await apiFetch(`/api/v1/amministrazione/fatture${query}`, {}, true);
        let lista = res.dati || [];

        if (filtroDir === 'USCITA' || filtroDir === 'ENTRATA') {
            lista = lista.filter(f => (f.direzione || 'USCITA').toUpperCase() === filtroDir);
        }

        adminState.fatture = lista;

        if (!lista.length) {
            tbody.innerHTML = `<tr><td colspan="7" class="table-empty">Nessuna fattura ${filtroDir !== 'TUTTE' ? filtroDir.toLowerCase() : ''} registrata.</td></tr>`;
            aggiornaKPI();
            return;
        }

        if (!adminState.fatture.length) {
            tbody.innerHTML = '<tr><td colspan="7" class="table-empty">Nessuna fattura registrata.</td></tr>';
            aggiornaKPI();
            return;
        }

        adminState.fatture.forEach(f => {
            const tr = document.createElement('tr');
            const pagata = (f.stato || '').toUpperCase() === 'PAGATA';
            const direzione = (f.direzione || 'USCITA').toUpperCase();
            const richiedente = f.email_cliente || f.creato_da || '-';
            const descrizione = f.descrizione || '-';

            const td1 = document.createElement('td'); td1.textContent = f.numero_fattura;

            const tdDir = document.createElement('td');
            const bDir = document.createElement('span');
            bDir.className = `badge ${direzione === 'ENTRATA' ? 'badge-warn' : 'badge-ok'}`;
            bDir.textContent = direzione;
            tdDir.appendChild(bDir);

            const tdReq = document.createElement('td'); tdReq.textContent = richiedente;
            const tdDesc = document.createElement('td'); tdDesc.textContent = descrizione;
            const td2 = document.createElement('td'); td2.textContent = `€ ${Number(f.importo).toFixed(2)}`;

            const td3 = document.createElement('td');
            const b = document.createElement('span');
            b.className = `badge ${pagata ? 'badge-ok' : 'badge-err'}`;
            b.textContent = f.stato;
            td3.appendChild(b);

            const td4 = document.createElement('td');
            td4.className = 'action-group';

            if (!pagata && haTool('registra_pagamento')) {
                const btn = document.createElement('button');
                btn.className = 'btn btn-success btn-sm';
                btn.textContent = direzione === 'ENTRATA' ? 'Salda' : 'Incassata';
                btn.onclick = async () => {
                    try {
                        await apiFetch('/api/v1/amministrazione/fatture/paga', {
                            method: 'POST',
                            body: JSON.stringify({ numero_fattura: f.numero_fattura, importo_pagato: String(f.importo) })
                        }, true);
                        await caricaFatture();
                    } catch (err) {
                        if (handleAdminError(err)) return;
                        alert(`Errore registrazione pagamento: ${err.message}`);
                    }
                };
                td4.appendChild(btn);
            }

            if (haTool('aggiorna_fattura')) {
                const bEdit = document.createElement('button');
                bEdit.className = 'btn btn-sm';
                bEdit.textContent = 'Modifica';
                bEdit.onclick = async () => {
                    const nuovoImp = prompt(`Nuovo importo (€) per ${f.numero_fattura}:`, f.importo);
                    if (nuovoImp === null) return;
                    const nuovoStato = prompt('Stato (DA_PAGARE / PAGATA):', f.stato);
                    if (nuovoStato === null) return;
                    const nuovoReq = prompt('Richiedente / Email:', f.email_cliente || f.creato_da || '');
                    if (nuovoReq === null) return;
                    try {
                        await apiFetch(`/api/v1/amministrazione/fatture/${encodeURIComponent(f.numero_fattura)}`, {
                            method: 'PUT',
                            body: JSON.stringify({
                                importo: parseFloat(nuovoImp),
                                stato: nuovoStato.trim().toUpperCase(),
                                email_cliente: nuovoReq.trim() || null,
                            })
                        }, true);
                        await caricaFatture();
                    } catch (err) {
                        if (handleAdminError(err)) return;
                        alert(`Errore modifica fattura: ${err.message}`);
                    }
                };
                td4.appendChild(bEdit);
            }

            if (haTool('elimina_record')) {
                const bDel = document.createElement('button');
                bDel.className = 'btn btn-danger btn-sm';
                bDel.textContent = 'Elimina';
                bDel.onclick = async () => {
                    if (!confirm(`Eliminare definitivamente la fattura ${f.numero_fattura}?`)) return;
                    try {
                        await apiFetch(`/api/v1/amministrazione/fatture/${encodeURIComponent(f.numero_fattura)}`, { method: 'DELETE' }, true);
                        await caricaFatture();
                    } catch (err) {
                        if (handleAdminError(err)) return;
                        alert(`Errore eliminazione fattura: ${err.message}`);
                    }
                };
                td4.appendChild(bDel);
            }

            if (!td4.children.length) {
                td4.textContent = 'Sola lettura';
                td4.className = 'text-muted';
            }

            tr.append(td1, tdDir, tdReq, tdDesc, td2, td3, td4);
            tbody.appendChild(tr);
        });

        aggiornaKPI();
    } catch (e) {
        if (handleAdminError(e)) return;
        tbody.innerHTML = `<tr><td colspan="7" class="text-err">Errore caricamento fatture: ${e.message}</td></tr>`;
    }
}

export async function creaFattura() {
    const val = parseFloat(document.getElementById('nuova_fattura_importo').value);
    const direzione = (document.getElementById('nuova_fattura_direzione')?.value || 'USCITA').toUpperCase();
    const emailCliente = (document.getElementById('nuova_fattura_richiedente')?.value || '').trim() || null;
    const descrizione = (document.getElementById('nuova_fattura_desc')?.value || '').trim() || null;

    if (!val || val <= 0) return alert('Inserisci un importo valido.');
    try {
        await apiFetch('/api/v1/amministrazione/fatture/nuova', {
            method: 'POST',
            body: JSON.stringify({
                importo: val,
                direzione,
                email_cliente: emailCliente,
                descrizione,
            })
        }, true);
        ['nuova_fattura_importo', 'nuova_fattura_richiedente', 'nuova_fattura_desc'].forEach(id => {
            const el = document.getElementById(id);
            if (el) el.value = '';
        });
        await caricaFatture();
    } catch (err) {
        if (handleAdminError(err)) return;
        alert(`Errore registrazione fattura: ${err.message}`);
    }
}

/* --- CATALOGO --- */
export async function caricaCatalogoAdmin() {
    const tbody = document.getElementById('tbody_catalogo');
    tbody.innerHTML = '';
    try {
        const res = await apiFetch('/api/v1/soluzioni');
        const lista = res.dati || [];

        if (!lista.length) {
            tbody.innerHTML = '<tr><td colspan="3" class="table-empty">Nessuna soluzione a catalogo.</td></tr>';
            return;
        }

        lista.forEach(s => {
            const tr = document.createElement('tr');
            const td1 = document.createElement('td'); td1.textContent = `${s.icona ? `${s.icona} · ` : ''}${s.titolo}`;
            const td2 = document.createElement('td'); td2.textContent = s.prezzo;
            const td3 = document.createElement('td');

            if (haTool('elimina_record')) {
                const del = document.createElement('button');
                del.className = 'btn btn-danger btn-sm';
                del.textContent = 'Elimina';
                del.onclick = async () => {
                    try {
                        await apiFetch(`/api/v1/amministrazione/soluzioni/${s.id}`, { method: 'DELETE' }, true);
                        await caricaCatalogoAdmin();
                    } catch (err) {
                        if (handleAdminError(err)) return;
                        alert(`Errore eliminazione soluzione: ${err.message}`);
                    }
                };
                td3.appendChild(del);
            } else {
                td3.textContent = 'Sola lettura';
                td3.className = 'text-muted';
            }

            tr.append(td1, td2, td3);
            tbody.appendChild(tr);
        });
    } catch (e) {
        tbody.innerHTML = `<tr><td colspan="3" class="text-err">Errore caricamento catalogo: ${e.message}</td></tr>`;
    }
}

export async function creaSoluzioneAdmin() {
    const body = {
        titolo: document.getElementById('sol_titolo').value.trim(),
        prezzo: document.getElementById('sol_prezzo').value.trim(),
        icona: document.getElementById('sol_icona').value.trim() || 'CORE',
        descrizione: document.getElementById('sol_desc').value.trim(),
        prompt_precompilato: document.getElementById('sol_prompt').value.trim()
    };
    if (!body.titolo || !body.prezzo) return alert('Titolo e prezzo obbligatori.');
    try {
        await apiFetch('/api/v1/amministrazione/soluzioni', {
            method: 'POST',
            body: JSON.stringify(body)
        }, true);
        ['sol_titolo', 'sol_prezzo', 'sol_desc', 'sol_prompt'].forEach(id => document.getElementById(id).value = '');
        await caricaCatalogoAdmin();
    } catch (err) {
        if (handleAdminError(err)) return;
        alert(`Errore creazione soluzione: ${err.message}`);
    }
}