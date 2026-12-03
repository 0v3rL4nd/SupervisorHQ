import { apiFetch, getToken, indicizzaKnowledgeBase } from './api.js';
import { gestisciSessioneScaduta } from './main.js';
import { haTool } from './capabilities_ui.js';

let memoriaTicket = [];
let memoriaFatture = [];
let memoriaVerbali = [];
let memoriaDocumenti = [];

function pulisciStatoAdminInMemoria() {
    memoriaTicket = [];
    memoriaFatture = [];
    memoriaVerbali = [];
    memoriaDocumenti = [];
}

function isUnauthorizedError(err) {
    return err?.message === 'UNAUTHORIZED';
}

function handleAdminError(err, fallbackFn = null) {
    if (isUnauthorizedError(err)) {
        pulisciStatoAdminInMemoria();
        gestisciSessioneScaduta();
        return true;
    }
    if (typeof fallbackFn === 'function') {
        fallbackFn(err);
    }
    return false;
}

function aggiornaKPI() {
    // 1. Ticket + Donut SVG
    const aperti = memoriaTicket.filter(t => (t.stato || '').toUpperCase() === 'APERTO').length;
    const inLav = memoriaTicket.filter(t => (t.stato || '').toUpperCase() === 'IN_LAVORAZIONE').length;
    const chiusi = memoriaTicket.filter(t => (t.stato || '').toUpperCase() === 'CHIUSO').length;
    const totTk = aperti + inLav + chiusi;

    const elTk = document.getElementById('kpi_ticket_aperti');
    const elTkSub = document.getElementById('kpi_ticket_sub');
    const elTkChiusi = document.getElementById('kpi_ticket_chiusi_sub');
    if (elTk) elTk.textContent = aperti;
    if (elTkSub) elTkSub.textContent = `${inLav} in lavorazione`;
    if (elTkChiusi) elTkChiusi.textContent = `${chiusi} chiusi`;

    if (totTk > 0) {
        const pChiusi = (chiusi / totTk) * 100;
        const pLav = (inLav / totTk) * 100;
        const pAperti = (aperti / totTk) * 100;
        const cChiusi = document.getElementById('donut_tk_chiusi');
        const cLav = document.getElementById('donut_tk_lav');
        const cAperti = document.getElementById('donut_tk_aperti');
        if (cChiusi) { cChiusi.setAttribute('stroke-dasharray', `${pChiusi} ${100 - pChiusi}`); cChiusi.setAttribute('stroke-dashoffset', '0'); }
        if (cLav) { cLav.setAttribute('stroke-dasharray', `${pLav} ${100 - pLav}`); cLav.setAttribute('stroke-dashoffset', `${-pChiusi}`); }
        if (cAperti) { cAperti.setAttribute('stroke-dasharray', `${pAperti} ${100 - pAperti}`); cAperti.setAttribute('stroke-dashoffset', `${-(pChiusi + pLav)}`); }
    }

    // 2. Fatture + Barra Progresso Flusso di Cassa
    const daPagare = memoriaFatture.filter(f => (f.stato || '').toUpperCase() !== 'PAGATA');
    const pagate = memoriaFatture.filter(f => (f.stato || '').toUpperCase() === 'PAGATA');
    const residuo = daPagare.reduce((acc, f) => acc + Number(f.importo || 0), 0);
    const incassato = pagate.reduce((acc, f) => acc + Number(f.importo || 0), 0);
    const totImporto = residuo + incassato;
    const pct = totImporto > 0 ? Math.round((incassato / totImporto) * 100) : 0;

    const elRes = document.getElementById('kpi_fatture_residuo');
    const elInc = document.getElementById('kpi_totale_incassato');
    const elPag = document.getElementById('kpi_fatture_pagate');
    const elPct = document.getElementById('kpi_fatture_pct');
    const elBar = document.getElementById('bar_fatture_incasso');
    if (elInc) elInc.textContent = `€ ${incassato.toFixed(2)}`;
    if (elPag) elPag.textContent = `${pagate.length} saldate`;
    if (elRes) elRes.innerHTML = `€ ${residuo.toFixed(2)} residui (<strong id="kpi_fatture_aperte">${daPagare.length}</strong>)`;
    if (elPct) elPct.textContent = `${pct}%`;
    if (elBar) elBar.style.width = `${pct}%`;

    // 3. Coda Approvazioni HITL (azioni verbali in stato attivo)
    const pendingHitl = memoriaVerbali.reduce(
        (acc, v) => acc + (v.azioni || []).filter(a => ['DA_CONFERMARE', 'CONFLITTO', 'ATTENZIONE'].includes(a.stato)).length,
        0
    );
    const elHitl = document.getElementById('kpi_hitl_pending');
    if (elHitl) elHitl.textContent = pendingHitl;
}

/* --- ACCOUNT GOOGLE MULTI-UTENTE --- */
export async function verificaStatoGoogle() {
    const badge = document.getElementById('google_status_badge');
    const emailEl = document.getElementById('google_status_email');
    const btn = document.getElementById('btn_collega_google');
    if (!badge || !btn) return;

    try {
        const res = await apiFetch('/api/v1/auth/google/status', {}, true);
        if (res.collegato) {
            badge.className = 'badge badge-ok';
            badge.textContent = 'Google Collegato';
            emailEl.textContent = res.email_aziendale || '';
            btn.textContent = 'Ricollega Google';
        } else {
            badge.className = 'badge badge-err';
            badge.textContent = 'Google Non Collegato';
            emailEl.textContent = 'Collega il tuo account Gmail/Calendar per sincronizzare inbox e agenda.';
            btn.textContent = 'Collega Account Google';
        }
    } catch (err) {
        if (handleAdminError(err)) return;
        badge.className = 'badge badge-warn';
        badge.textContent = 'Stato Google non disponibile';
    }
}

export async function collegaGoogle() {
    try {
        const res = await apiFetch('/api/v1/auth/google/connect', {}, true);
        if (res.auth_url) {
            window.location.href = res.auth_url;
        }
    } catch (err) {
        if (handleAdminError(err)) return;
        alert(`Impossibile avviare il collegamento Google: ${err.message}`);
    }
}

function isModuloAbilitato(modName) {
    const el = document.querySelector(`[data-module="${modName}"]`);
    return Boolean(el && el.style.display !== 'none');
}

export async function caricaTuttiDatiAdmin() {
    const tasks = [verificaStatoGoogle()];

    if (isModuloAbilitato('ticket')) tasks.push(caricaTicket());
    if (isModuloAbilitato('fatture')) tasks.push(caricaFatture());
    if (isModuloAbilitato('catalogo')) tasks.push(caricaCatalogoAdmin());
    if (isModuloAbilitato('documenti')) tasks.push(caricaDocumenti());
    if (isModuloAbilitato('verbali')) tasks.push(caricaVerbali());
    if (isModuloAbilitato('security_siem')) tasks.push(caricaAuditSicurezza());

    const results = await Promise.allSettled(tasks);

    const rejectedAuth = results.find(
        r => r.status === 'rejected' && isUnauthorizedError(r.reason)
    );
    if (rejectedAuth) {
        pulisciStatoAdminInMemoria();
        gestisciSessioneScaduta();
    }
}

/* --- INBOX (HUMAN-IN-THE-LOOP) --- */
export async function sincronizzaInbox() {
    const tbody = document.getElementById('tbody_inbox');
    const btn = document.getElementById('btn_sync_inbox');
    btn.disabled = true;
    btn.textContent = 'Sincronizzazione...';
    tbody.innerHTML = '<tr><td colspan="4" class="table-empty">Lettura email e preparazione bozze AI in corso...</td></tr>';

    try {
        const res = await apiFetch('/api/v1/amministrazione/inbox', {}, true);
        tbody.innerHTML = '';
        const lista = res.dati || [];

        if (!lista.length) {
            tbody.innerHTML = '<tr><td colspan="4" class="table-empty">Nessuna email trovata.</td></tr>';
            return;
        }

        lista.forEach(e => {
            const tr = document.createElement('tr');
            const stato = (e.stato_ai || 'SOLO_VISIONE').toUpperCase();

            const td1 = document.createElement('td');
            const strong = document.createElement('strong');
            strong.textContent = e.oggetto || '(Senza oggetto)';
            const sub = document.createElement('div');
            sub.className = 'cell-sub';
            sub.textContent = e.mittente;
            td1.append(strong, sub);

            const td2 = document.createElement('td');
            const badge = document.createElement('span');
            const badgeCls = stato === 'ELABORATA'
                ? 'badge-ok'
                : (stato === 'RIFIUTATA' || stato === 'ERRORE' ? 'badge-err' : 'badge-warn');
            badge.className = `badge ${badgeCls}`;
            badge.textContent = `${stato} · ${e.reparto_ai || 'Autonomo'}`;
            td2.appendChild(badge);

            const td3 = document.createElement('td');
            td3.className = 'cell-draft';
            const txtDiv = document.createElement('div');
            txtDiv.className = 'draft-text';
            txtDiv.textContent = e.risposta_ai || '';

            const editArea = document.createElement('textarea');
            editArea.className = 'draft-edit-area hidden';
            editArea.rows = 5;
            editArea.value = e.risposta_ai || '';

            const bRegen = document.createElement('button');
            bRegen.className = 'btn btn-sm btn-top-gap hidden';
            bRegen.textContent = 'Rigenera con AI';
            bRegen.onclick = async () => {
                const note = editArea.value.trim();
                if (!note) return alert('Scrivi almeno una nota o istruzione da cui rigenerare la risposta.');
                bRegen.disabled = true;
                bRegen.textContent = 'Rigenerazione...';
                try {
                    const r = await apiFetch(`/api/v1/amministrazione/inbox/${encodeURIComponent(e.id)}/rigenera`, {
                        method: 'POST',
                        body: JSON.stringify({
                            mittente: e.mittente,
                            oggetto: e.oggetto || '',
                            testo_email: e.testo || '',
                            istruzioni_utente: note
                        })
                    }, true);
                    editArea.value = r.risposta_ai;
                    txtDiv.textContent = r.risposta_ai;
                    e.risposta_ai = r.risposta_ai;
                } catch (err) {
                    if (handleAdminError(err)) return;
                    alert(`Errore rigenerazione: ${err.message}`);
                } finally {
                    bRegen.disabled = false;
                    bRegen.textContent = 'Rigenera con AI';
                }
            };

            td3.append(txtDiv, editArea, bRegen);

            const td4 = document.createElement('td');
            td4.className = 'action-group';

            if (stato === 'DA_CONFERMARE' || stato === 'ERRORE') {
                const bEdit = document.createElement('button');
                bEdit.className = 'btn btn-sm';
                bEdit.textContent = 'Modifica';

                const bOk = document.createElement('button');
                bOk.className = 'btn btn-success btn-sm';
                bOk.textContent = 'Approva & Esegui';

                bEdit.onclick = () => {
                    const nascosta = editArea.classList.toggle('hidden');
                    bRegen.classList.toggle('hidden', nascosta);
                    txtDiv.classList.toggle('hidden', !nascosta);
                    bEdit.textContent = nascosta ? 'Modifica' : 'Anteprima';
                    bOk.textContent = nascosta ? 'Approva & Esegui' : 'Invia Modificata';
                };

                bOk.onclick = async () => {
                    bOk.disabled = true;
                    bOk.textContent = 'Invio...';
                    const isModificata = !editArea.classList.contains('hidden');
                    try {
                        await apiFetch(`/api/v1/amministrazione/inbox/${encodeURIComponent(e.id)}/approva`, {
                            method: 'POST',
                            body: JSON.stringify({
                                mittente: e.mittente,
                                oggetto: e.oggetto || '',
                                testo_email: e.testo || '',
                                risposta_modificata: isModificata ? editArea.value.trim() : null
                            })
                        }, true);
                        await sincronizzaInbox();
                        await Promise.allSettled([
                            isModuloAbilitato('ticket') ? caricaTicket() : Promise.resolve(),
                            isModuloAbilitato('fatture') ? caricaFatture() : Promise.resolve()
                        ]);
                    } catch (err) {
                        if (handleAdminError(err)) return;
                        alert(`Errore esecuzione email: ${err.message}`);
                        bOk.disabled = false;
                        bOk.textContent = isModificata ? 'Invia Modificata' : 'Approva & Esegui';
                    }
                };

                const bNo = document.createElement('button');
                bNo.className = 'btn btn-danger btn-sm';
                bNo.textContent = 'Rifiuta';
                bNo.onclick = async () => {
                    try {
                        await apiFetch(`/api/v1/amministrazione/inbox/${encodeURIComponent(e.id)}/rifiuta`, {
                            method: 'POST'
                        }, true);
                        await sincronizzaInbox();
                    } catch (err) {
                        if (handleAdminError(err)) return;
                        alert(`Errore rifiuto email: ${err.message}`);
                    }
                };

                td4.append(bEdit);
                if (haTool('approva_invio_email')) {
                    td4.append(bOk);
                }
                td4.append(bNo);
            }

            if (haTool('elimina_record')) {
                const del = document.createElement('button');
                del.className = 'btn btn-danger btn-sm';
                del.textContent = 'Cestina';
                del.onclick = async () => {
                    if (!confirm(`Spostare nel cestino "${e.oggetto || 'questa email'}"?`)) return;
                    try {
                        await apiFetch(`/api/v1/amministrazione/inbox/${encodeURIComponent(e.id)}`, { method: 'DELETE' }, true);
                        tr.remove();
                    } catch (err) {
                        if (handleAdminError(err)) return;
                        alert(`Errore eliminazione email: ${err.message}`);
                    }
                };
                td4.appendChild(del);
            }

            if (!td4.children.length) {
                td4.textContent = 'Sola lettura';
                td4.className = 'text-muted';
            }

            tr.append(td1, td2, td3, td4);
            tbody.appendChild(tr);
        });
    } catch (err) {
        if (handleAdminError(err)) return;
        tbody.innerHTML = `<tr><td colspan="4" class="text-err">Errore: ${err.message}</td></tr>`;
    } finally {
        btn.disabled = false;
        btn.textContent = 'Sincronizza Gmail';
    }
}

/* --- TICKET --- */
export async function caricaTicket() {
    try {
        const res = await apiFetch('/api/v1/amministrazione/ticket', {}, true);
        memoriaTicket = res.dati || [];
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

    const lista = memoriaTicket.filter(t => filtro === 'TUTTI' || (t.stato || '').toUpperCase() === filtro);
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
        bEdit.title = 'Modifica ticket';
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
            bDel.title = 'Elimina ticket';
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
    inOgg.placeholder = 'Oggetto email al cliente';

    const inRisp = document.createElement('textarea');
    inRisp.rows = 5;
    inRisp.value = bozza.risposta_cliente || '';
    inRisp.placeholder = 'Testo risposta email al cliente...';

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
    inPrompt.placeholder = 'Istruzioni per rigenerare con AI (es. "chiedi i log di errore e lascia in lavorazione")...';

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
    if (haTool('approva_risoluzione_ticket')) {
        btnRow.append(bCommit);
    }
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
export async function caricaFatture() {
    const tbody = document.getElementById('tbody_fatture');
    tbody.innerHTML = '';
    try {
        const res = await apiFetch('/api/v1/amministrazione/fatture', {}, true);
        memoriaFatture = res.dati || [];

        if (!memoriaFatture.length) {
            tbody.innerHTML = '<tr><td colspan="4" class="table-empty">Nessuna fattura registrata.</td></tr>';
            aggiornaKPI();
            return;
        }

        memoriaFatture.forEach(f => {
            const tr = document.createElement('tr');
            const pagata = (f.stato || '').toUpperCase() === 'PAGATA';
            const td1 = document.createElement('td'); td1.textContent = f.numero_fattura;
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
                btn.textContent = 'Pagata';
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
                bEdit.title = 'Modifica fattura';
                bEdit.onclick = async () => {
                    const nuovoImp = prompt(`Nuovo importo (€) per ${f.numero_fattura}:`, f.importo);
                    if (nuovoImp === null) return;
                    const nuovoStato = prompt('Stato (DA_PAGARE / PAGATA):', f.stato);
                    if (nuovoStato === null) return;
                    try {
                        await apiFetch(`/api/v1/amministrazione/fatture/${encodeURIComponent(f.numero_fattura)}`, {
                            method: 'PUT',
                            body: JSON.stringify({ importo: parseFloat(nuovoImp), stato: nuovoStato.trim().toUpperCase() })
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
                bDel.title = 'Elimina fattura';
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

            tr.append(td1, td2, td3, td4);
            tbody.appendChild(tr);
        });

        aggiornaKPI();
    } catch (e) {
        if (handleAdminError(e)) return;
        console.error('Errore caricaFatture:', e);
        tbody.innerHTML = `<tr><td colspan="4" class="text-err">Errore caricamento fatture: ${e.message}</td></tr>`;
    }
}

export async function creaFattura() {
    const val = parseFloat(document.getElementById('nuova_fattura_importo').value);
    if (!val || val <= 0) return alert('Inserisci un importo valido.');
    try {
        await apiFetch('/api/v1/amministrazione/fatture/nuova', {
            method: 'POST',
            body: JSON.stringify({ importo: val })
        }, true);
        document.getElementById('nuova_fattura_importo').value = '';
        await caricaFatture();
    } catch (err) {
        if (handleAdminError(err)) return;
        alert(`Errore emissione fattura: ${err.message}`);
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
        console.error('Errore caricaCatalogoAdmin:', e);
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

/* --- ARCHIVIO DOCUMENTI AZIENDALI (docs/) --- */
export function renderDocumenti() {
    const tbody = document.getElementById('tbody_documenti');
    if (!tbody) return;
    const q = (document.getElementById('filtro_documenti')?.value || '').trim().toLowerCase();
    tbody.innerHTML = '';

    const filtrati = memoriaDocumenti.filter(d => (d.nome || '').toLowerCase().includes(q));
    if (!filtrati.length) {
        tbody.innerHTML = '<tr><td colspan="4" class="table-empty">Nessun documento trovato nell\'archivio aziendale.</td></tr>';
        return;
    }

    filtrati.forEach(d => {
        const tr = document.createElement('tr');

        const tdNome = document.createElement('td');
        const strong = document.createElement('strong');
        strong.textContent = d.nome;
        tdNome.appendChild(strong);

        const tdDim = document.createElement('td');
        tdDim.textContent = `${d.dimensione_kb} KB`;

        const tdSec = document.createElement('td');
        const badge = document.createElement('span');
        badge.className = 'badge badge-ok';
        badge.textContent = '🛡️ Verificato · KB';
        tdSec.appendChild(badge);

        const tdAz = document.createElement('td');
        tdAz.className = 'action-group';

        const bDown = document.createElement('button');
        bDown.className = 'btn btn-sm';
        bDown.textContent = 'Scarica';
        bDown.onclick = async () => {
            try {
                const token = getToken() || '';
                const res = await fetch(`/api/v1/amministrazione/documenti/${encodeURIComponent(d.nome)}/download`, {
                    headers: token ? { Authorization: `Bearer ${token}` } : {}
                });
                if (res.status === 401) {
                    handleAdminError(new Error('UNAUTHORIZED'));
                    return;
                }
                if (!res.ok) {
                    const err = await res.json().catch(() => ({}));
                    throw new Error(err.detail || `Errore HTTP ${res.status}`);
                }
                const blob = await res.blob();
                const url = URL.createObjectURL(blob);
                const a = document.createElement('a');
                a.href = url;
                a.download = d.nome;
                document.body.appendChild(a);
                a.click();
                a.remove();
                URL.revokeObjectURL(url);
            } catch (err) {
                alert(`Errore download documento: ${err.message}`);
            }
        };
        tdAz.appendChild(bDown);

        if (haTool('elimina_record')) {
            const bDel = document.createElement('button');
            bDel.className = 'btn btn-danger btn-sm';
            bDel.textContent = 'Elimina';
            bDel.onclick = async () => {
                if (!confirm(`Eliminare definitivamente "${d.nome}" dall'archivio aziendale?`)) return;
                try {
                    await apiFetch(`/api/v1/amministrazione/documenti/${encodeURIComponent(d.nome)}`, { method: 'DELETE' }, true);
                    await caricaDocumenti();
                } catch (err) {
                    if (handleAdminError(err)) return;
                    alert(`Errore eliminazione documento: ${err.message}`);
                }
            };
            tdAz.appendChild(bDel);
        }

        tr.append(tdNome, tdDim, tdSec, tdAz);
        tbody.appendChild(tr);
    });
}

export async function caricaDocumenti() {
    const tbody = document.getElementById('tbody_documenti');
    if (!tbody) return;
    try {
        const res = await apiFetch('/api/v1/amministrazione/documenti', {}, true);
        memoriaDocumenti = res.dati || [];
        renderDocumenti();
    } catch (err) {
        if (handleAdminError(err)) return;
        tbody.innerHTML = `<tr><td colspan="4" class="text-err">Errore caricamento documenti: ${err.message}</td></tr>`;
    }
}

export async function caricaNuovoDocumento() {
    const input = document.getElementById('doc_file_input');
    const btn = document.getElementById('btn_upload_documento');
    if (!input || !input.files.length) return alert('Seleziona un file PDF, DOCX, TXT, MD o CSV.');

    const formData = new FormData();
    formData.append('file', input.files[0]);

    btn.disabled = true;
    btn.textContent = 'Verifica & Upload...';
    try {
        const token = getToken() || '';
        const res = await fetch('/api/v1/amministrazione/documenti/upload', {
            method: 'POST',
            headers: token ? { Authorization: `Bearer ${token}` } : {},
            body: formData
        });
        if (res.status === 401) {
            handleAdminError(new Error('UNAUTHORIZED'));
            return;
        }
        const data = await res.json().catch(() => ({}));
        if (!res.ok) throw new Error(data.detail || `Errore HTTP ${res.status}`);
        input.value = '';
        await caricaDocumenti();
    } catch (err) {
        alert(`Upload rifiutato: ${err.message}`);
    } finally {
        btn.disabled = false;
        btn.textContent = 'Carica & Verifica File';
    }
}

/* --- CHAT INTERNA AI --- */
export async function inviaChatInterna(testoOverride = null) {
    const input = document.getElementById('chat_input');
    const domanda = (testoOverride || input.value).trim();
    if (!domanda) return;
    if (!testoOverride) input.value = '';

    const box = document.getElementById('chat_box');
    const uDiv = document.createElement('div'); uDiv.className = 'msg msg-user'; uDiv.textContent = domanda;
    const aDiv = document.createElement('div'); aDiv.className = 'msg msg-ai'; aDiv.textContent = 'Elaborazione in corso...';
    box.append(uDiv, aDiv);
    box.scrollTop = box.scrollHeight;

    try {
        const res = await apiFetch('/api/v1/amministrazione/chat', {
            method: 'POST',
            body: JSON.stringify({ domanda })
        }, true);
        aDiv.textContent = res.risposta;
    } catch (e) {
        if (handleAdminError(e)) {
            aDiv.remove();
            return;
        }
        aDiv.textContent = `Errore: ${e.message}`;
    }
    box.scrollTop = box.scrollHeight;
}

/* --- VERBALI DI RIUNIONE (SOTTO-PAGINE & TOOL COMPLETI) --- */
export function cambiaSottoVistaVerbali(subId) {
    const sel = document.getElementById('verbali_subview_select');
    if (sel && sel.value !== subId) {
        sel.value = subId;
    }
    document.querySelectorAll('.verbali-subpage').forEach((el) => {
        el.classList.toggle('hidden', el.id !== subId);
    });
}

export function renderArchivioVerbali() {
    const tbody = document.getElementById('tbody_archivio_verbali');
    if (!tbody) return;
    const q = (document.getElementById('filtro_verbali')?.value || '').trim().toLowerCase();
    tbody.innerHTML = '';

    const filtrati = memoriaVerbali.filter(v =>
        (v.titolo || '').toLowerCase().includes(q) ||
        (v.fonte || '').toLowerCase().includes(q) ||
        (v.username_creatore || '').toLowerCase().includes(q)
    );

    if (!filtrati.length) {
        tbody.innerHTML = '<tr><td colspan="6" class="table-empty">Nessun verbale in archivio.</td></tr>';
        return;
    }

    filtrati.forEach(v => {
        const tr = document.createElement('tr');
        const azioni = v.azioni || [];
        const eseguite = azioni.filter(a => a.stato === 'ESEGUITA').length;

        const tdData = document.createElement('td');
        tdData.textContent = (v.data_creazione || '').slice(0, 16).replace('T', ' ');

        const tdTitolo = document.createElement('td');
        const strongTitolo = document.createElement('strong');
        strongTitolo.textContent = v.titolo || '';
        tdTitolo.appendChild(strongTitolo);

        const tdFonte = document.createElement('td');
        const badgeFonte = document.createElement('span');
        badgeFonte.className = 'badge badge-warn';
        badgeFonte.textContent = v.fonte || 'TESTO';
        tdFonte.appendChild(badgeFonte);

        const tdAutore = document.createElement('td');
        tdAutore.textContent = v.username_creatore || '-';

        const tdAzioni = document.createElement('td');
        tdAzioni.textContent = `${eseguite}/${azioni.length} eseguite`;

        const tdGest = document.createElement('td');
        tdGest.className = 'action-group';

        const bView = document.createElement('button');
        bView.className = 'btn btn-sm';
        bView.textContent = 'Leggi';
        bView.onclick = () => {
            const box = document.getElementById('verbale_anteprima');
            document.getElementById('anteprima_titolo').textContent = `${v.titolo} (${v.fonte})`;
            const riepEl = document.getElementById('anteprima_riepilogo');
            if (riepEl) {
                riepEl.textContent = v.riepilogo ? `Riepilogo AI: ${v.riepilogo}` : '';
                riepEl.classList.toggle('hidden', !v.riepilogo);
            }
            document.getElementById('anteprima_testo').textContent = v.testo_originale || '(Testo non disponibile)';
            box.classList.remove('hidden');
            box.scrollIntoView({ behavior: 'smooth', block: 'nearest' });
        };

        const bGoAz = document.createElement('button');
        bGoAz.className = 'btn btn-primary btn-sm';
        bGoAz.textContent = `Azioni (${azioni.length})`;
        bGoAz.onclick = () => {
            const selStato = document.getElementById('filtro_azioni_stato');
            if (selStato) selStato.value = 'TUTTE';
            renderAzioniVerbali(v.id);
            cambiaSottoVistaVerbali('sub_verbali_coda');
        };

        tdGest.append(bView, bGoAz);

        if (haTool('elimina_record')) {
            const bDel = document.createElement('button');
            bDel.className = 'btn btn-danger btn-sm';
            bDel.textContent = 'Elimina';
            bDel.title = 'Elimina verbale';
            bDel.onclick = async () => {
                if (!confirm(`Eliminare il verbale "${v.titolo}" e tutte le sue azioni?`)) return;
                try {
                    await apiFetch(`/api/v1/amministrazione/verbali/${v.id}`, { method: 'DELETE' }, true);
                    document.getElementById('verbale_anteprima')?.classList.add('hidden');
                    await caricaVerbali();
                } catch (err) {
                    if (handleAdminError(err)) return;
                    alert(`Errore eliminazione verbale: ${err.message}`);
                }
            };
            tdGest.appendChild(bDel);
        }

        tr.append(tdData, tdTitolo, tdFonte, tdAutore, tdAzioni, tdGest);
        tbody.appendChild(tr);
    });
}

export function renderAzioniVerbali(filtroVerbaleId = null) {
    const container = document.getElementById('lista_verbali');
    if (!container) return;
    container.innerHTML = '';

    const filtroStato = document.getElementById('filtro_azioni_stato')?.value || 'ATTIVE';
    const filtroTipo = document.getElementById('filtro_azioni_tipo')?.value || 'TUTTI';

    const sorgente = filtroVerbaleId
        ? memoriaVerbali.filter(v => v.id === filtroVerbaleId)
        : memoriaVerbali;

    let carteRenderizzate = 0;

    sorgente.forEach(v => {
        const azioniFiltrate = (v.azioni || []).filter(a => {
            const st = (a.stato || '').toUpperCase();
            const tp = (a.tipo || '').toUpperCase();
            const matchStato =
                filtroStato === 'TUTTE' ||
                (filtroStato === 'ATTIVE' && ['DA_CONFERMARE', 'CONFLITTO', 'ATTENZIONE', 'ERRORE'].includes(st)) ||
                st === filtroStato;
            const matchTipo = filtroTipo === 'TUTTI' || tp === filtroTipo;
            return matchStato && matchTipo;
        });

        if (!azioniFiltrate.length) return;
        carteRenderizzate++;

        const card = document.createElement('div');
        card.className = 'verbale-card';

        const header = document.createElement('div');
        header.className = 'card-header';
        const leftHead = document.createElement('div');
        leftHead.className = 'toolbar-inline';
        const titoloEl = document.createElement('strong');
        titoloEl.textContent = v.titolo || '';
        const fonteEl = document.createElement('span');
        fonteEl.className = 'badge badge-warn';
        fonteEl.textContent = v.fonte || 'TESTO';
        leftHead.append(titoloEl, fonteEl);

        if (filtroVerbaleId) {
            const bReset = document.createElement('button');
            bReset.className = 'btn btn-sm';
            bReset.textContent = 'Mostra tutti i verbali';
            bReset.onclick = () => renderAzioniVerbali(null);
            header.append(leftHead, bReset);
        } else {
            header.append(leftHead);
        }

        const riep = document.createElement('p');
        riep.className = 'text-muted small-text';
        riep.style.marginBottom = '10px';
        riep.textContent = v.riepilogo || '';

        const ul = document.createElement('div');
        ul.className = 'verbale-actions-list';

        azioniFiltrate.forEach(a => {
            const wrapper = document.createElement('div');
            wrapper.className = 'verbale-action-item';

            const row = document.createElement('div');
            row.className = 'verbale-action-row';

            const info = document.createElement('div');
            info.style.flex = '1';

            const badgesRow = document.createElement('div');
            badgesRow.className = 'toolbar-inline';
            badgesRow.style.marginBottom = '6px';

            const badgeCls = a.stato === 'ESEGUITA' ? 'badge-ok' : (a.stato === 'DA_CONFERMARE' ? 'badge-warn' : 'badge-err');
            const r = a.rischio || { livello: 'BASSO', motivi: [] };
            const riskCls = r.livello === 'ALTO' ? 'badge-err' : (r.livello === 'MEDIO' ? 'badge-warn' : 'badge-ok');

            const riskBadge = document.createElement('span');
            riskBadge.className = `badge ${riskCls}`;
            riskBadge.title = (r.motivi || []).join(' ');
            riskBadge.textContent = `RISCHIO ${r.livello}`;

            const stateBadge = document.createElement('span');
            stateBadge.className = `badge ${badgeCls}`;
            stateBadge.textContent = `${a.tipo} · ${a.stato}`;

            badgesRow.append(riskBadge, stateBadge);

            if (a.agente_competente) {
                const agBadge = document.createElement('span');
                agBadge.className = 'badge role-badge';
                agBadge.textContent = `Agente: ${a.agente_competente}`;
                badgesRow.appendChild(agBadge);
            }

            if (a.assegnatario_username) {
                const assBadge = document.createElement('span');
                assBadge.className = 'badge';
                assBadge.textContent = `Assegnato: ${a.assegnatario_username}`;
                badgesRow.appendChild(assBadge);
            }

            const descDiv = document.createElement('div');
            descDiv.textContent = a.descrizione || '';

            const statusLine = document.createElement('div');
            statusLine.className = 'small-text text-muted';
            statusLine.style.marginTop = '4px';
            if (a.esito) statusLine.textContent = `Esito: ${a.esito}`;

            info.append(badgesRow, descDiv, statusLine);

            const actions = document.createElement('div');
            actions.className = 'action-group';

            const editBox = document.createElement('div');
            editBox.className = 'inline-edit-box hidden';

            const regenBox = document.createElement('div');
            regenBox.className = 'inline-edit-box hidden';

            const modificabile = ['DA_CONFERMARE', 'CONFLITTO', 'ATTENZIONE', 'ERRORE'].includes(a.stato);
            if (modificabile) {
                if (a.tipo === 'RIUNIONE') {
                    const bCheck = document.createElement('button');
                    bCheck.className = 'btn btn-sm';
                    bCheck.textContent = 'Verifica Slot';
                    bCheck.onclick = async () => {
                        bCheck.disabled = true;
                        bCheck.textContent = 'Controllo...';
                        try {
                            const chk = await apiFetch(`/api/v1/amministrazione/verbali/azioni/${a.id}/verifica-calendar`, {}, true);
                            statusLine.textContent = chk.dati.messaggio;
                            statusLine.className = `small-text ${chk.dati.libero ? 'text-ok' : 'text-err'}`;
                        } catch (err) {
                            if (handleAdminError(err)) return;
                            statusLine.textContent = `Errore verifica: ${err.message}`;
                            statusLine.className = 'small-text text-err';
                        } finally {
                            bCheck.disabled = false;
                            bCheck.textContent = 'Verifica Slot';
                        }
                    };
                    actions.appendChild(bCheck);
                }

                const bAiRegen = document.createElement('button');
                bAiRegen.className = 'btn btn-sm';
                bAiRegen.textContent = '✨ Rigenera AI';
                bAiRegen.onclick = () => {
                    editBox.classList.add('hidden');
                    regenBox.classList.toggle('hidden');
                    if (!regenBox.dataset.built) {
                        costruisciFormRigeneraAI(regenBox, a);
                        regenBox.dataset.built = '1';
                    }
                };

                const bEdit = document.createElement('button');
                bEdit.className = 'btn btn-sm';
                bEdit.textContent = 'Modifica';
                bEdit.onclick = () => {
                    regenBox.classList.add('hidden');
                    editBox.classList.toggle('hidden');
                    if (!editBox.dataset.built) {
                        costruisciFormModificaInline(editBox, a);
                        editBox.dataset.built = '1';
                    }
                };

                const bOk = document.createElement('button');
                bOk.className = 'btn btn-success btn-sm';
                bOk.textContent = a.tipo === 'EMAIL' ? 'Approva e Invia' : 'Approva';
                bOk.onclick = () => gestisciAzioneVerbale(a, 'approva');

                const bNo = document.createElement('button');
                bNo.className = 'btn btn-danger btn-sm';
                bNo.textContent = 'Rifiuta';
                bNo.onclick = () => gestisciAzioneVerbale(a.id, 'rifiuta');

                actions.append(bAiRegen, bEdit, bOk, bNo);
            }

            row.append(info, actions);
            wrapper.append(row, regenBox, editBox);
            ul.appendChild(wrapper);
        });

        card.append(header, riep, ul);
        container.appendChild(card);
    });

    if (!carteRenderizzate) {
        const empty = document.createElement('p');
        empty.className = 'table-empty';
        empty.textContent = 'Nessuna azione trovata per i filtri selezionati.';
        container.appendChild(empty);
    }
}

export async function caricaVerbali() {
    const container = document.getElementById('lista_verbali');
    if (!container) return;

    try {
        const res = await apiFetch('/api/v1/amministrazione/verbali', {}, true);
        memoriaVerbali = res.dati || [];
        aggiornaKPI();
        renderArchivioVerbali();
        renderAzioniVerbali();
    } catch (err) {
        if (handleAdminError(err)) return;
        container.innerHTML = `<p class="text-err">Errore caricamento verbali: ${err.message}</p>`;
    }
}

function costruisciFormRigeneraAI(container, azione) {
    container.innerHTML = '';
    const lbl = document.createElement('label');
    lbl.className = 'small-text text-muted';
    lbl.textContent = 'Istruzioni per l\'AI (es. "Posticipa a domani alle 15:30", "Rendi il tono più formale"):';

    const txt = document.createElement('textarea');
    txt.rows = 2;
    txt.placeholder = 'Scrivi come vuoi modificare o ricalcolare questa azione...';

    const btn = document.createElement('button');
    btn.className = 'btn btn-primary btn-sm btn-shrink';
    btn.textContent = '✨ Rigenera Azione';
    btn.onclick = async () => {
        const note = txt.value.trim();
        if (!note) return alert('Inserisci almeno un\'istruzione per l\'AI.');
        btn.disabled = true;
        btn.textContent = 'Rigenerazione...';
        try {
            await apiFetch(`/api/v1/amministrazione/verbali/azioni/${azione.id}/rigenera`, {
                method: 'POST',
                body: JSON.stringify({
                    istruzioni_utente: note,
                    payload: azione.payload || {},
                }),
            }, true);
            await caricaVerbali();
        } catch (err) {
            if (handleAdminError(err)) return;
            alert(`Errore rigenerazione AI: ${err.message}`);
            btn.disabled = false;
            btn.textContent = '✨ Rigenera Azione';
        }
    };

    container.append(lbl, txt, btn);
}

function costruisciFormModificaInline(container, azione) {
    const p = { ...(azione.payload || {}) };
    container.innerHTML = '';

    const creaCampo = (label, value, type = 'text') => {
        const wrap = document.createElement('div');
        wrap.className = 'field-group';
        const lbl = document.createElement('label');
        lbl.className = 'small-text text-muted';
        lbl.textContent = label;
        const el = type === 'textarea' ? document.createElement('textarea') : document.createElement('input');
        if (type !== 'textarea') el.type = type;
        else el.rows = 3;
        el.value = value ?? '';
        wrap.append(lbl, el);
        container.appendChild(wrap);
        return el;
    };

    let raccogli = () => ({ descrizione: azione.descrizione, payload: p });

    if (azione.tipo === 'RIUNIONE') {
        const inTitolo = creaCampo('Titolo riunione', p.titolo || '');
        const isoVal = (p.data_ora_iso || '').slice(0, 16);
        const inData = creaCampo('Data e ora', isoVal, 'datetime-local');
        const inDurata = creaCampo('Durata (minuti)', p.durata_minuti || 60, 'number');
        const inPart = creaCampo('Partecipanti (email separate da virgola)', (p.partecipanti_email || []).join(', '));

        raccogli = () => {
            const nuovaIso = inData.value ? `${inData.value}:00` : null;
            const emails = inPart.value.split(',').map(s => s.trim()).filter(Boolean);
            return {
                descrizione: `${p.is_rischedulazione ? 'Rischedula' : 'Schedula'}: ${inTitolo.value.trim()} (${nuovaIso || 'data da definire'})`,
                payload: {
                    ...p,
                    titolo: inTitolo.value.trim(),
                    data_ora_iso: nuovaIso,
                    durata_minuti: parseInt(inDurata.value, 10) || 60,
                    partecipanti_email: emails,
                }
            };
        };
    } else if (azione.tipo === 'EMAIL') {
        const inDest = creaCampo('Destinatario (email)', p.destinatario || '', 'email');
        const inOgg = creaCampo('Oggetto email', p.oggetto || '');
        const inCorpo = creaCampo('Testo email', p.corpo || azione.descrizione, 'textarea');

        raccogli = () => ({
            descrizione: `Invia email a ${inDest.value.trim() || '(mancante)'}: ${inOgg.value.trim()}`,
            payload: {
                ...p,
                destinatario: inDest.value.trim(),
                oggetto: inOgg.value.trim(),
                corpo: inCorpo.value.trim(),
            }
        });
    } else if (azione.tipo === 'TICKET') {
        const inCliente = creaCampo('Email cliente', p.email_cliente || p.cliente || '', 'email');
        const inProb = creaCampo('Descrizione problema', p.problema || azione.descrizione, 'textarea');
        const inPrio = creaCampo('Priorità (BASSA, MEDIA, ALTA, CRITICA)', p.priorita || 'MEDIA');

        raccogli = () => ({
            descrizione: `Apri ticket per ${inCliente.value.trim()}: ${inProb.value.trim().slice(0, 70)}`,
            payload: {
                ...p,
                email_cliente: inCliente.value.trim(),
                problema: inProb.value.trim(),
                priorita: inPrio.value.trim().toUpperCase() || 'MEDIA',
            }
        });
    } else if (azione.tipo === 'FATTURA') {
        const inImp = creaCampo('Importo (€)', p.importo ?? 0, 'number');
        const inDesc = creaCampo('Causale / Descrizione', azione.descrizione);

        raccogli = () => ({
            descrizione: inDesc.value.trim(),
            payload: {
                ...p,
                importo: parseFloat(inImp.value) || 0,
                descrizione: inDesc.value.trim(),
            }
        });
    } else {
        const inDesc = creaCampo('Descrizione', azione.descrizione);
        raccogli = () => ({
            descrizione: inDesc.value.trim(),
            payload: { ...p, descrizione: inDesc.value.trim() }
        });
    }

    const btnSave = document.createElement('button');
    btnSave.className = 'btn btn-primary btn-sm btn-shrink';
    btnSave.textContent = 'Salva modifiche';
    btnSave.onclick = async () => {
        try {
            const body = raccogli();
            await apiFetch(`/api/v1/amministrazione/verbali/azioni/${azione.id}`, {
                method: 'PUT',
                body: JSON.stringify(body)
            }, true);
            await caricaVerbali();
        } catch (err) {
            if (handleAdminError(err)) return;
            alert(`Errore salvataggio modifiche: ${err.message}`);
        }
    };
    container.appendChild(btnSave);
}

async function gestisciAzioneVerbale(azioneObj, azione) {
    const azioneId = typeof azioneObj === 'object' ? azioneObj.id : azioneObj;
    let body = {};

    if (azione === 'approva' && typeof azioneObj === 'object' && azioneObj.rischio?.richiede_doppia_conferma) {
        const motivi = (azioneObj.rischio.motivi || []).join('\n- ');
        const motivo = prompt(
            `AZIONE AD ALTO RISCHIO\n- ${motivi}\n\nInserisci un breve motivo (min. 5 caratteri) per confermare il commit:`
        );
        if (motivo === null) return;
        if (motivo.trim().length < 5) {
            return alert('Conferma annullata: inserisci un motivo di almeno 5 caratteri.');
        }
        body = { conferma_critica: true, motivo_conferma: motivo.trim() };
    }

    try {
        await apiFetch(`/api/v1/amministrazione/verbali/azioni/${azioneId}/${azione}`, {
            method: 'POST',
            body: JSON.stringify(body)
        }, true);
        await caricaVerbali();
        if (isModuloAbilitato('ticket')) await caricaTicket();
        if (isModuloAbilitato('fatture')) await caricaFatture();
        if (isModuloAbilitato('security_siem')) await caricaAuditSicurezza();
    } catch (err) {
        if (handleAdminError(err)) return;
        alert(`Errore esecuzione azione: ${err.message}`);
    }
}

export async function inviaVerbaleTesto() {
    const textarea = document.getElementById('verbale_testo');
    const btn = document.getElementById('btn_analizza_verbale');
    const testo = textarea.value.trim();
    if (!testo) return alert('Incolla il testo del verbale prima di analizzare.');

    btn.disabled = true;
    btn.textContent = 'Analisi AI in corso...';
    try {
        await apiFetch('/api/v1/amministrazione/verbali/testo', {
            method: 'POST',
            body: JSON.stringify({ testo })
        }, true);
        textarea.value = '';
        await caricaVerbali();
        cambiaSottoVistaVerbali('sub_verbali_coda');
    } catch (err) {
        if (handleAdminError(err)) return;
        alert(`Errore analisi verbale: ${err.message}`);
    } finally {
        btn.disabled = false;
        btn.textContent = 'Analizza Verbale con AI';
    }
}

export async function caricaFileVerbale() {
    const input = document.getElementById('verbale_file');
    const btn = document.getElementById('btn_upload_verbale');
    if (!input.files.length) return alert('Seleziona un file PDF, DOCX, TXT o MD.');

    const formData = new FormData();
    formData.append('file', input.files[0]);

    btn.disabled = true;
    btn.textContent = 'Caricamento...';
    try {
        const token = getToken() || '';
        const res = await fetch('/api/v1/amministrazione/verbali/upload', {
            method: 'POST',
            headers: token ? { Authorization: `Bearer ${token}` } : {},
            body: formData
        });
        if (res.status === 401) {
            handleAdminError(new Error('UNAUTHORIZED'));
            return;
        }
        const data = await res.json();
        if (!res.ok) throw new Error(data.detail || 'Errore upload');
        input.value = '';
        await caricaVerbali();
        cambiaSottoVistaVerbali('sub_verbali_coda');
    } catch (err) {
        alert(`Errore caricamento file: ${err.message}`);
    } finally {
        btn.disabled = false;
        btn.textContent = 'Carica & Analizza File';
    }
}

/* --- SICUREZZA & AUDIT LOG --- */
export async function caricaAuditSicurezza() {
    const tbody = document.getElementById('tbody_audit_sicurezza');
    if (!tbody) return;

    try {
        const res = await apiFetch('/api/v1/amministrazione/sicurezza/audit?limite=30', {}, true);
        const kpi = res.kpi || {};
        document.getElementById('kpi_sec_totale').textContent = kpi.totale_eventi ?? 0;
        document.getElementById('kpi_sec_alto').textContent = kpi.rischio_alto ?? 0;
        document.getElementById('kpi_sec_dlp').textContent = kpi.violazioni_dlp ?? 0;

        const totSec = Number(kpi.totale_eventi ?? 0);
        const altoSec = Number(kpi.rischio_alto ?? 0);
        const dlpSec = Number(kpi.violazioni_dlp ?? 0);
        if (totSec > 0) {
            const pAlto = Math.min(100, Math.round((altoSec / totSec) * 100));
            const pDlp = Math.min(100 - pAlto, Math.round((dlpSec / totSec) * 100));
            const pOk = Math.max(0, 100 - pAlto - pDlp);
            const bA = document.getElementById('bar_siem_alto');
            const bD = document.getElementById('bar_siem_dlp');
            const bO = document.getElementById('bar_siem_ok');
            if (bA) bA.style.width = `${pAlto}%`;
            if (bD) bD.style.width = `${pDlp}%`;
            if (bO) bO.style.width = `${pOk}%`;
        }

        const lista = res.dati || [];
        tbody.innerHTML = '';
        if (!lista.length) {
            tbody.innerHTML = '<tr><td colspan="5" class="table-empty">Nessun evento di sicurezza registrato.</td></tr>';
            return;
        }

        lista.forEach(ev => {
            const tr = document.createElement('tr');
            const cls = ev.livello_rischio === 'ALTO' ? 'badge-err' : (ev.livello_rischio === 'MEDIO' ? 'badge-warn' : 'badge-ok');

            const tdTs = document.createElement('td');
            tdTs.className = 'nowrap';
            tdTs.textContent = ev.timestamp;

            const tdMod = document.createElement('td');
            const modBadge = document.createElement('span');
            modBadge.className = 'badge badge-warn';
            modBadge.textContent = ev.modulo || '';
            tdMod.appendChild(modBadge);

            const tdRisk = document.createElement('td');
            const riskBadge = document.createElement('span');
            riskBadge.className = `badge ${cls}`;
            riskBadge.textContent = `${ev.livello_rischio} · ${ev.azione}`;
            tdRisk.appendChild(riskBadge);

            const tdCtx = document.createElement('td');
            tdCtx.textContent = ev.contesto || ev.utente_o_mittente || '-';

            const tdDet = document.createElement('td');
            tdDet.className = 'detail-text';
            tdDet.textContent = ev.dettaglio || '';

            tr.append(tdTs, tdMod, tdRisk, tdCtx, tdDet);
            tbody.appendChild(tr);
        });
    } catch (err) {
        if (handleAdminError(err)) return;
        tbody.innerHTML = `<tr><td colspan="5" class="text-err">Errore audit log: ${err.message}</td></tr>`;
    }
}

export async function esportaAuditSicurezza(formato = 'csv') {
    try {
        const token = getToken() || '';
        const res = await fetch(`/api/v1/amministrazione/sicurezza/audit/export?formato=${encodeURIComponent(formato)}`, {
            headers: token ? { Authorization: `Bearer ${token}` } : {}
        });
        if (res.status === 401) {
            handleAdminError(new Error('UNAUTHORIZED'));
            return;
        }
        if (!res.ok) {
            const err = await res.json().catch(() => ({}));
            throw new Error(err.detail || `Errore HTTP ${res.status}`);
        }

        const blob = await res.blob();
        const url = URL.createObjectURL(blob);
        const a = document.createElement('a');
        a.href = url;
        a.download = `supervisorhq_audit.${formato}`;
        document.body.appendChild(a);
        a.click();
        a.remove();
        URL.revokeObjectURL(url);
    } catch (err) {
        alert(`Errore esportazione audit (${formato.toUpperCase()}): ${err.message}`);
    }
}

export async function reindicizzaKnowledgeBase() {
    const btn = document.getElementById('btn_reindex_kb');
    if (btn) {
        btn.disabled = true;
        btn.textContent = 'Indicizzazione...';
    }
    try {
        const res = await indicizzaKnowledgeBase();
        alert(res.messaggio || 'Knowledge Base re-indicizzata con successo.');
        await caricaDocumenti();
    } catch (err) {
        if (handleAdminError(err)) return;
        alert(`Errore indicizzazione KB: ${err.message}`);
    } finally {
        if (btn) {
            btn.disabled = false;
            btn.textContent = '🔄 Re-indicizza KB';
        }
    }
}