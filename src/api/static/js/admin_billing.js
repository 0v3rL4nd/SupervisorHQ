/**
 * Billing & invoices management module (active USCITA and passive ENTRATA invoices).
 */

import { apiFetch } from './api.js';
import { renderEmptyRow, renderErrorRow } from './dom.js';
import { haTool } from './session.js';
import { adminState, aggiornaKPI, handleAdminError } from './admin_state.js';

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
    if (!tbody) return;
    const filtroEl = document.getElementById('filtro_fatture_direzione');
    const filtroDir = (filtroEl?.value || 'TUTTE').toUpperCase();
    tbody.replaceChildren();

    try {
        const query = filtroDir !== 'TUTTE' ? `?direzione=${encodeURIComponent(filtroDir)}` : '';
        const res = await apiFetch(`/api/v1/amministrazione/fatture${query}`, {}, true);
        let lista = res.dati || [];

        if (filtroDir === 'USCITA' || filtroDir === 'ENTRATA') {
            lista = lista.filter(f => (f.direzione || 'USCITA').toUpperCase() === filtroDir);
        }

        adminState.fatture = lista;

        if (!lista.length) {
            const label = filtroDir !== 'TUTTE' ? ` ${filtroDir.toLowerCase()}` : '';
            renderEmptyRow(tbody, 7, `Nessuna fattura${label} registrata.`);
            aggiornaKPI();
            return;
        }

        adminState.fatture.forEach(f => {
            const tr = document.createElement('tr');
            const pagata = (f.stato || '').toUpperCase() === 'PAGATA';
            const direzione = (f.direzione || 'USCITA').toUpperCase();
            const richiedente = f.email_cliente || f.creato_da || '-';
            const descrizione = f.descrizione || '-';

            const td1 = document.createElement('td');
            td1.textContent = f.numero_fattura;

            const tdDir = document.createElement('td');
            const bDir = document.createElement('span');
            bDir.className = `badge ${direzione === 'ENTRATA' ? 'badge-warn' : 'badge-ok'}`;
            bDir.textContent = direzione;
            tdDir.appendChild(bDir);

            const tdReq = document.createElement('td');
            tdReq.textContent = richiedente;
            const tdDesc = document.createElement('td');
            tdDesc.textContent = descrizione;
            const td2 = document.createElement('td');
            td2.textContent = `€ ${Number(f.importo).toFixed(2)}`;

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
                            body: JSON.stringify({ numero_fattura: f.numero_fattura, importo_pagato: String(f.importo) }),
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
                            }),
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
        renderErrorRow(tbody, 7, `Errore caricamento fatture: ${e.message}`);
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
            }),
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
