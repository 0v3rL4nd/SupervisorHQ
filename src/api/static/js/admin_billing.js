/**
 * Billing, invoices & company balance management module:
 * - ATTIVA  = Active customer invoice -> Cash INFLOW (+ / Entrata)
 * - PASSIVA = Passive supplier invoice -> Cash OUTFLOW (- / Uscita)
 */

import { apiFetch } from './api.js';
import { el, renderEmptyRow, renderErrorRow, showToast } from './dom.js';
import { haTool } from './session.js';
import { adminState, aggiornaKPI, formatEuro, handleAdminError } from './admin_state.js';

export function inizializzaFattureUI() {
    ['filtro_fatture_direzione', 'filtro_fatture_stato'].forEach((id) => {
        const filterEl = document.getElementById(id);
        if (filterEl && !filterEl.dataset.boundChange) {
            filterEl.dataset.boundChange = '1';
            filterEl.addEventListener('change', () => caricaFatture());
        }
    });
}

function buildInlineEditRow(fattura, editRowEl) {
    const isAttiva = (fattura.direzione || 'ATTIVA').toUpperCase() === 'ATTIVA';

    const selDir = el(
        'select',
        { className: 'select-compact', ariaLabel: 'Tipo fattura' },
        el('option', { value: 'ATTIVA', textContent: '▲ Entrata (+) · Attiva (Cliente)', selected: isAttiva }),
        el('option', { value: 'PASSIVA', textContent: '▼ Uscita (−) · Passiva (Fornitore)', selected: !isAttiva })
    );
    const inImp = el('input', {
        type: 'number',
        step: '0.01',
        min: '0.01',
        value: Number(fattura.importo || 0).toFixed(2),
        className: 'input-compact input-short',
        placeholder: 'Importo €',
    });
    const selStato = el(
        'select',
        { className: 'select-compact', ariaLabel: 'Stato pagamento' },
        el('option', { value: 'DA_PAGARE', textContent: 'Aperta (Da incassare / pagare)', selected: (fattura.stato || '').toUpperCase() !== 'PAGATA' }),
        el('option', { value: 'PAGATA', textContent: 'Saldata / Incassata', selected: (fattura.stato || '').toUpperCase() === 'PAGATA' })
    );
    const inReq = el('input', {
        type: 'text',
        value: fattura.email_cliente || fattura.creato_da || '',
        placeholder: 'Cliente / Fornitore o Email',
    });
    const inDesc = el('input', {
        type: 'text',
        value: fattura.descrizione || '',
        placeholder: 'Descrizione / Causale',
    });

    const btnSave = el('button', {
        type: 'button',
        className: 'btn btn-primary btn-sm',
        textContent: 'Salva modifiche',
        onClick: async () => {
            const importoNum = parseFloat(inImp.value);
            if (!importoNum || importoNum <= 0) {
                showToast('Inserisci un importo valido maggiore di zero.', 'warn');
                return;
            }
            btnSave.disabled = true;
            btnSave.textContent = 'Salvataggio...';
            try {
                await apiFetch(`/api/v1/amministrazione/fatture/${encodeURIComponent(fattura.numero_fattura)}`, {
                    method: 'PUT',
                    body: JSON.stringify({
                        direzione: selDir.value,
                        importo: importoNum,
                        stato: selStato.value,
                        email_cliente: inReq.value.trim() || null,
                        descrizione: inDesc.value.trim() || null,
                    }),
                }, true);
                showToast(`Fattura ${fattura.numero_fattura} aggiornata.`, 'ok');
                await caricaFatture();
            } catch (err) {
                if (handleAdminError(err)) return;
                showToast(`Errore modifica fattura: ${err.message}`, 'err');
                btnSave.disabled = false;
                btnSave.textContent = 'Salva modifiche';
            }
        },
    });

    const btnCancel = el('button', {
        type: 'button',
        className: 'btn btn-sm',
        textContent: 'Annulla',
        onClick: () => editRowEl.classList.add('hidden'),
    });

    return el(
        'div',
        { className: 'invoice-edit-grid' },
        el('div', { className: 'form-row' }, selDir, inImp, selStato, inReq),
        el('div', { className: 'form-row form-row-last' }, inDesc, btnSave, btnCancel)
    );
}

export async function caricaFatture() {
    const tbody = document.getElementById('tbody_fatture');
    if (!tbody) return;

    const filtroDir = (document.getElementById('filtro_fatture_direzione')?.value || 'TUTTE').toUpperCase();
    const filtroStato = (document.getElementById('filtro_fatture_stato')?.value || 'TUTTI').toUpperCase();
    tbody.replaceChildren();

    try {
        const params = new URLSearchParams();
        if (filtroDir !== 'TUTTE') params.set('direzione', filtroDir);
        if (filtroStato !== 'TUTTI') params.set('stato', filtroStato);
        const query = params.toString() ? `?${params.toString()}` : '';

        const res = await apiFetch(`/api/v1/amministrazione/fatture${query}`, {}, true);
        const lista = res.dati || [];

        adminState.fatture = lista;
        if (res.bilancio) {
            adminState.bilancio = res.bilancio;
        }

        if (!lista.length) {
            renderEmptyRow(tbody, 7, 'Nessuna fattura trovata per i filtri selezionati.');
            aggiornaKPI();
            return;
        }

        lista.forEach((f) => {
            const tr = document.createElement('tr');
            const pagata = (f.stato || '').toUpperCase() === 'PAGATA';
            const dir = (f.direzione || 'ATTIVA').toUpperCase();
            const isAttiva = dir === 'ATTIVA' || dir === 'ENTRATA';
            const controparte = f.email_cliente || f.creato_da || '-';
            const descrizione = f.descrizione || '-';
            const importoNum = Number(f.importo || 0);

            const tdNum = el(
                'td',
                {},
                el('strong', { textContent: f.numero_fattura }),
                f.data_emissione ? el('div', { className: 'cell-sub', textContent: f.data_emissione }) : null
            );

            const tdDir = el(
                'td',
                {},
                el('span', {
                    className: `badge ${isAttiva ? 'badge-ok' : 'badge-err'}`,
                    textContent: isAttiva ? '▲ ENTRATA · Attiva' : '▼ USCITA · Passiva',
                })
            );

            const tdReq = el('td', { textContent: controparte });
            const tdDesc = el('td', { textContent: descrizione });

            const tdImp = el(
                'td',
                { className: `nowrap ${isAttiva ? 'amount-pos' : 'amount-neg'}` },
                `${isAttiva ? '+' : '−'} ${formatEuro(importoNum)}`
            );

            const statoLabel = isAttiva
                ? (pagata ? 'INCASSATA' : 'DA INCASSARE')
                : (pagata ? 'PAGATA' : 'DA PAGARE');
            const tdStato = el(
                'td',
                {},
                el('span', {
                    className: `badge ${pagata ? 'badge-ok' : 'badge-warn'}`,
                    textContent: statoLabel,
                })
            );

            const tdAz = el('td', { className: 'action-group' });

            const trEdit = el('tr', { className: 'hidden' });
            const tdEdit = el('td', { colSpan: 7, className: 'ticket-draft-cell' });
            trEdit.appendChild(tdEdit);

            if (!pagata && haTool('registra_pagamento')) {
                const btnSettle = el('button', {
                    type: 'button',
                    className: 'btn btn-success btn-sm',
                    textContent: isAttiva ? 'Segna Incassata' : 'Segna Pagata',
                    onClick: async () => {
                        btnSettle.disabled = true;
                        try {
                            await apiFetch('/api/v1/amministrazione/fatture/paga', {
                                method: 'POST',
                                body: JSON.stringify({
                                    numero_fattura: f.numero_fattura,
                                    importo_pagato: String(importoNum),
                                }),
                            }, true);
                            showToast(
                                isAttiva
                                    ? `Incasso registrato per ${f.numero_fattura} (+${formatEuro(importoNum)})`
                                    : `Pagamento registrato per ${f.numero_fattura} (−${formatEuro(importoNum)})`,
                                'ok'
                            );
                            await caricaFatture();
                        } catch (err) {
                            if (handleAdminError(err)) return;
                            showToast(`Errore registrazione saldo: ${err.message}`, 'err');
                            btnSettle.disabled = false;
                        }
                    },
                });
                tdAz.appendChild(btnSettle);
            }

            if (haTool('aggiorna_fattura')) {
                const bEdit = el('button', {
                    type: 'button',
                    className: 'btn btn-sm',
                    textContent: 'Modifica',
                    onClick: () => {
                        const willOpen = trEdit.classList.toggle('hidden');
                        if (!willOpen) {
                            tdEdit.replaceChildren(buildInlineEditRow(f, trEdit));
                        }
                    },
                });
                tdAz.appendChild(bEdit);
            }

            if (haTool('elimina_record')) {
                const bDel = el('button', {
                    type: 'button',
                    className: 'btn btn-danger btn-sm',
                    textContent: 'Elimina',
                    onClick: async () => {
                        if (!confirm(`Eliminare definitivamente la fattura ${f.numero_fattura}?`)) return;
                        try {
                            await apiFetch(`/api/v1/amministrazione/fatture/${encodeURIComponent(f.numero_fattura)}`, { method: 'DELETE' }, true);
                            showToast(`Fattura ${f.numero_fattura} eliminata.`, 'info');
                            await caricaFatture();
                        } catch (err) {
                            if (handleAdminError(err)) return;
                            showToast(`Errore eliminazione fattura: ${err.message}`, 'err');
                        }
                    },
                });
                tdAz.appendChild(bDel);
            }

            if (!tdAz.children.length) {
                tdAz.textContent = 'Sola lettura';
                tdAz.className = 'text-muted';
            }

            tr.append(tdNum, tdDir, tdReq, tdDesc, tdImp, tdStato, tdAz);
            tbody.append(tr, trEdit);
        });

        aggiornaKPI();
    } catch (e) {
        if (handleAdminError(e)) return;
        renderErrorRow(tbody, 7, `Errore caricamento fatture: ${e.message}`);
    }
}

export async function creaFattura() {
    const val = parseFloat(document.getElementById('nuova_fattura_importo')?.value || '');
    const direzione = (document.getElementById('nuova_fattura_direzione')?.value || 'ATTIVA').toUpperCase();
    const emailCliente = (document.getElementById('nuova_fattura_richiedente')?.value || '').trim() || null;
    const descrizione = (document.getElementById('nuova_fattura_desc')?.value || '').trim() || null;

    if (!val || val <= 0) {
        showToast('Inserisci un importo valido maggiore di zero.', 'warn');
        return;
    }

    try {
        const res = await apiFetch('/api/v1/amministrazione/fatture/nuova', {
            method: 'POST',
            body: JSON.stringify({
                importo: val,
                direzione,
                email_cliente: emailCliente,
                descrizione,
            }),
        }, true);
        ['nuova_fattura_importo', 'nuova_fattura_richiedente', 'nuova_fattura_desc'].forEach((id) => {
            const input = document.getElementById(id);
            if (input) input.value = '';
        });
        showToast(
            direzione === 'ATTIVA'
                ? `Fattura attiva ${res.numero_fattura || ''} registrata (Entrata +${formatEuro(val)}).`
                : `Fattura passiva ${res.numero_fattura || ''} registrata (Uscita −${formatEuro(val)}).`,
            'ok'
        );
        await caricaFatture();
    } catch (err) {
        if (handleAdminError(err)) return;
        showToast(`Errore registrazione fattura: ${err.message}`, 'err');
    }
}
