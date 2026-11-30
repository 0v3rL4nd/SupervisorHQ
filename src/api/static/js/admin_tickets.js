/**
 * Support tickets management and AI-assisted HITL resolution workflow module.
 */

import { apiFetch } from './api.js';
import { renderEmptyRow } from './dom.js';
import { haTool } from './session.js';
import { adminState, aggiornaKPI, handleAdminError } from './admin_state.js';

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
    tbody.replaceChildren();

    const lista = adminState.ticket.filter(t => filtro === 'TUTTI' || (t.stato || '').toUpperCase() === filtro);
    if (!lista.length) {
        renderEmptyRow(tbody, 6, 'Nessun ticket trovato.');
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
            const nuovaEmail = prompt('Email cliente destinatario:', t.email_cliente || '');
            if (nuovaEmail === null) return;
            const nuovoProblema = prompt('Descrizione problema:', t.problema);
            if (nuovoProblema === null) return;
            const nuovaPrio = prompt('Priorità (BASSA, MEDIA, ALTA, CRITICA):', prio);
            if (nuovaPrio === null) return;
            try {
                await apiFetch(`/api/v1/amministrazione/ticket/${encodeURIComponent(t.codice_ticket)}`, {
                    method: 'PUT',
                    body: JSON.stringify({
                        email_cliente: nuovaEmail.trim() || undefined,
                        problema: nuovoProblema.trim(),
                        priorita: nuovaPrio.trim().toUpperCase(),
                    }),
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
    container.replaceChildren();

    const box = document.createElement('div');
    box.className = 'ticket-draft-stack';

    const diag = document.createElement('div');
    diag.className = 'ticket-diag-box';
    diag.textContent = `DIAGNOSI:\n${bozza.diagnosi || '-'}\n\nPIANO D'AZIONE:\n${bozza.piano_azione || '-'}`;

    const resolvedEmail = (bozza.email_destinatario_risolta || ticket.email_cliente || '').trim();
    if (bozza.email_auto_corretta && resolvedEmail) {
        ticket.email_cliente = resolvedEmail;
    }
    const emailCurr = resolvedEmail.toLowerCase();
    const sembraInterna = !emailCurr.includes('@') || emailCurr.endsWith('@supervisorhq.local') || emailCurr.endsWith('@azienda.it');

    const destWrap = document.createElement('div');
    destWrap.className = 'inline-field';
    const destLbl = document.createElement('label');
    destLbl.className = 'small-text text-muted';
    destLbl.textContent = 'Email destinatario cliente (verifica prima di inviare):';
    const inDest = document.createElement('input');
    inDest.type = 'email';
    inDest.value = resolvedEmail;
    inDest.placeholder = 'es. cliente@azienda-esterna.it';
    destWrap.append(destLbl, inDest);
    if (bozza.email_auto_corretta) {
        const autoNote = document.createElement('div');
        autoNote.className = 'small-text text-ok';
        autoNote.textContent = `✨ Email cliente rilevata e corretta automaticamente dal testo del ticket: ${resolvedEmail}`;
        destWrap.appendChild(autoNote);
    } else if (sembraInterna) {
        const warn = document.createElement('div');
        warn.className = 'small-text text-err';
        warn.textContent = '⚠️ Attenzione: questo indirizzo sembra interno/operatore. Inserisci l\'email reale del cliente prima di inviare.';
        destWrap.appendChild(warn);
    }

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
                        },
                    }),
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
        const destEmail = inDest.value.trim();
        if (!destEmail || !destEmail.includes('@')) {
            return alert('Inserisci un indirizzo email cliente valido prima di inviare.');
        }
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
                        email_destinatario: destEmail,
                    }),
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

    box.append(diag, destWrap, inOgg, inRisp, selStato, inPrompt, btnRow);
    container.appendChild(box);
}

async function aggiornaTicket(codice, stato) {
    try {
        await apiFetch(`/api/v1/amministrazione/ticket/${encodeURIComponent(codice)}/stato`, {
            method: 'PUT',
            body: JSON.stringify({ stato }),
        }, true);
        await caricaTicket();
    } catch (err) {
        if (handleAdminError(err)) return;
        alert(`Errore aggiornamento ticket: ${err.message}`);
    }
}
