import { apiFetch, getToken } from '../src/api/static/js/api.js';
import { gestisciSessioneScaduta } from '../src/api/static/js/main.js';

let memoriaVerbali = [];
let selectedId = null;
let activeSubtab = 'azioni';

const COMMIT_LABELS = {
    EMAIL: 'Committa e Invia',
    ACTION_ITEM: 'Committa e Notifica',
    TICKET: 'Committa e Apri Ticket',
    RIUNIONE: 'Committa su Calendar',
    DOCUMENTO: 'Verifica e Analizza',
    CATALOGO: 'Committa su Catalogo',
    FATTURA: 'Committa Fattura',
};

function pulisciStatoVerbaliInMemoria() {
    memoriaVerbali = [];
    selectedId = null;
}

function isUnauthorizedError(err) {
    return err?.message === 'UNAUTHORIZED' || err?.message === 'AUTH_REQUIRED';
}

function handleVerbaliError(err, fallbackFn = null) {
    if (isUnauthorizedError(err)) {
        pulisciStatoVerbaliInMemoria();
        gestisciSessioneScaduta();
        return true;
    }
    if (typeof fallbackFn === 'function') {
        fallbackFn(err);
    }
    return false;
}

document.addEventListener('DOMContentLoaded', () => {
    const wsContainer = document.getElementById('ws_list');
    if (!wsContainer) return;

    if (!getToken()) {
        gestisciSessioneScaduta('Effettua il login dall\'Area Dipendenti per accedere ai Verbali.');
        return;
    }

    document.getElementById('btn_nuovo_verbale')?.addEventListener('click', () => {
        document.getElementById('panel_nuovo')?.classList.toggle('hidden');
    });
    document.getElementById('btn_chiudi_nuovo')?.addEventListener('click', () => {
        document.getElementById('panel_nuovo')?.classList.add('hidden');
    });
    document.getElementById('btn_ws_refresh')?.addEventListener('click', caricaArchivio);
    document.getElementById('ws_search')?.addEventListener('input', renderSidebar);
    document.getElementById('ws_filter')?.addEventListener('change', renderSidebar);
    document.getElementById('btn_ws_analizza')?.addEventListener('click', inviaTesto);
    document.getElementById('btn_ws_upload')?.addEventListener('click', caricaFile);
    document.getElementById('btn_toggle_docs')?.addEventListener('click', () => {
        const panel = document.getElementById('panel_docs');
        if (!panel) return;
        panel.classList.toggle('hidden');
        if (!panel.classList.contains('hidden')) {
            caricaDocumenti();
        }
    });
    document.getElementById('btn_chiudi_docs')?.addEventListener('click', () => {
        document.getElementById('panel_docs')?.classList.add('hidden');
    });
    document.getElementById('btn_doc_upload')?.addEventListener('click', uploadDocumento);

    caricaArchivio();
});

export async function caricaArchivio() {
    try {
        const res = await apiFetch('/api/v1/amministrazione/verbali', {}, true);
        memoriaVerbali = res.dati || [];
        if (selectedId && !memoriaVerbali.some(v => v.id === selectedId)) selectedId = null;
        if (!selectedId && memoriaVerbali.length) selectedId = memoriaVerbali[0].id;
        renderSidebar();
        renderDetail();
    } catch (err) {
        if (handleVerbaliError(err)) return;
        const detailEl = document.getElementById('ws_detail');
        if (detailEl) {
            detailEl.innerHTML = '';
            const p = document.createElement('p');
            p.className = 'text-err';
            p.textContent = `Errore: ${err.message}`;
            detailEl.appendChild(p);
        }
    }
}

function renderSidebar() {
    const listEl = document.getElementById('ws_list');
    if (!listEl) return;

    const q = (document.getElementById('ws_search')?.value || '').trim().toLowerCase();
    const flt = document.getElementById('ws_filter')?.value || 'TUTTI';
    listEl.innerHTML = '';

    const filtrati = memoriaVerbali.filter(v => {
        const matchQ = (v.titolo || '').toLowerCase().includes(q)
            || (v.fonte || '').toLowerCase().includes(q)
            || (v.username_creatore || '').toLowerCase().includes(q);
        const pending = (v.azioni || []).filter(a => ['DA_CONFERMARE', 'CONFLITTO', 'ATTENZIONE', 'ERRORE'].includes(a.stato)).length;
        if (flt === 'SOSPESO' && pending === 0) return false;
        if (flt === 'COMPLETATI' && pending > 0) return false;
        return matchQ;
    });

    if (!filtrati.length) {
        const empty = document.createElement('p');
        empty.className = 'ws-empty-state';
        empty.textContent = 'Nessun verbale trovato.';
        listEl.appendChild(empty);
        return;
    }

    filtrati.forEach(v => {
        const azioni = v.azioni || [];
        const ok = azioni.filter(a => a.stato === 'ESEGUITA').length;
        const pending = azioni.filter(a => a.stato === 'DA_CONFERMARE').length;

        const item = document.createElement('div');
        item.className = `ws-item ${v.id === selectedId ? 'active' : ''}`;
        item.onclick = () => {
            selectedId = v.id;
            renderSidebar();
            renderDetail();
        };

        const top = document.createElement('div');
        top.className = 'ws-item-header';

        const titleEl = document.createElement('strong');
        titleEl.className = 'ws-item-title';
        titleEl.textContent = v.titolo || '';

        const badge = document.createElement('span');
        badge.className = `badge ${pending ? 'badge-warn' : 'badge-ok'}`;
        badge.textContent = `${ok}/${azioni.length}`;

        top.append(titleEl, badge);

        const meta = document.createElement('div');
        meta.className = 'ws-item-meta';
        meta.textContent = `${(v.data_creazione || '').slice(0, 16).replace('T', ' ')} · ${v.fonte || 'TESTO'}`;

        item.append(top, meta);
        listEl.appendChild(item);
    });
}

function renderDetail() {
    const box = document.getElementById('ws_detail');
    if (!box) return;

    const v = memoriaVerbali.find(x => x.id === selectedId);
    box.innerHTML = '';

    if (!v) {
        const empty = document.createElement('p');
        empty.className = 'ws-empty-state';
        empty.textContent = 'Nessun verbale selezionato.';
        box.appendChild(empty);
        return;
    }

    const header = document.createElement('div');
    header.className = 'card-header';

    const titleWrap = document.createElement('div');
    const h2 = document.createElement('h2');
    h2.className = 'ws-detail-title';
    h2.textContent = v.titolo || '';

    const subMeta = document.createElement('div');
    subMeta.className = 'ws-detail-meta';
    subMeta.textContent = `Fonte: ${v.fonte || 'TESTO'} · Caricato da ${v.username_creatore || '-'} il ${(v.data_creazione || '').slice(0, 16).replace('T', ' ')}`;
    titleWrap.append(h2, subMeta);

    const quickLinks = document.createElement('div');
    quickLinks.className = 'quick-links';

    const linkTicket = document.createElement('a');
    linkTicket.href = '/#tab_ticket';
    linkTicket.className = 'btn btn-sm link-btn';
    linkTicket.textContent = 'Ticket';

    const linkInbox = document.createElement('a');
    linkInbox.href = '/#tab_inbox';
    linkInbox.className = 'btn btn-sm link-btn';
    linkInbox.textContent = 'Inbox';

    const btnDel = document.createElement('button');
    btnDel.id = 'btn_del_verbale';
    btnDel.type = 'button';
    btnDel.className = 'btn btn-danger btn-sm';
    btnDel.textContent = 'Elimina Verbale';
    btnDel.onclick = async () => {
        if (!confirm(`Eliminare definitivamente "${v.titolo}" e tutte le sue azioni?`)) return;
        try {
            await apiFetch(`/api/v1/amministrazione/verbali/${v.id}`, { method: 'DELETE' }, true);
            selectedId = null;
            await caricaArchivio();
        } catch (err) {
            if (handleVerbaliError(err)) return;
            alert(`Errore eliminazione verbale: ${err.message}`);
        }
    };

    quickLinks.append(linkTicket, linkInbox, btnDel);
    header.append(titleWrap, quickLinks);

    const riep = document.createElement('p');
    riep.className = 'verbale-summary';
    riep.textContent = v.riepilogo || '';

    const subtabs = document.createElement('div');
    subtabs.className = 'subtabs';

    const tabsSpec = [
        { id: 'azioni', label: `Azioni (${(v.azioni || []).length})` },
        { id: 'testo', label: 'Testo Integrale' },
        { id: 'storico', label: 'Storico Esecuzioni' },
    ];

    tabsSpec.forEach(st => {
        const b = document.createElement('button');
        b.type = 'button';
        b.className = `btn btn-sm ${activeSubtab === st.id ? 'btn-primary' : ''}`;
        b.textContent = st.label;
        b.onclick = () => {
            activeSubtab = st.id;
            renderDetail();
        };
        subtabs.appendChild(b);
    });

    const sub = document.createElement('div');
    sub.id = 'ws_subcontent';

    if (activeSubtab === 'testo') {
        const pre = document.createElement('pre');
        pre.className = 'ws-raw-pre';
        pre.textContent = v.testo_originale || '(Non disponibile)';
        sub.appendChild(pre);
    } else if (activeSubtab === 'storico') {
        renderStorico(sub, v.azioni || []);
    } else {
        renderAzioni(sub, v.azioni || []);
    }

    box.append(header, riep, subtabs, sub);
}

function renderStorico(container, azioni) {
    container.innerHTML = '';
    const eseguite = azioni.filter(a => a.stato !== 'DA_CONFERMARE');
    if (!eseguite.length) {
        const empty = document.createElement('p');
        empty.className = 'text-muted';
        empty.textContent = 'Nessuna azione ancora approvata o rifiutata su questo verbale.';
        container.appendChild(empty);
        return;
    }

    const wrap = document.createElement('div');
    wrap.className = 'table-wrap';

    const table = document.createElement('table');
    const thead = document.createElement('thead');
    const headRow = document.createElement('tr');
    ['Stato', 'Azione', 'Utente', 'Data', 'Esito'].forEach(col => {
        const th = document.createElement('th');
        th.textContent = col;
        headRow.appendChild(th);
    });
    thead.appendChild(headRow);

    const tbody = document.createElement('tbody');
    eseguite.forEach(a => {
        const tr = document.createElement('tr');

        const tdStato = document.createElement('td');
        const badge = document.createElement('span');
        badge.className = `badge ${a.stato === 'ESEGUITA' ? 'badge-ok' : 'badge-err'}`;
        badge.textContent = `${a.tipo} · ${a.stato}`;
        tdStato.appendChild(badge);

        const tdDesc = document.createElement('td');
        tdDesc.textContent = a.descrizione || '';

        const tdUser = document.createElement('td');
        tdUser.textContent = a.eseguito_da || '-';

        const tdDate = document.createElement('td');
        tdDate.className = 'nowrap';
        tdDate.textContent = (a.data_esecuzione || '-').slice(0, 16);

        const tdEsito = document.createElement('td');
        tdEsito.className = 'detail-text';
        tdEsito.textContent = a.esito || '';

        tr.append(tdStato, tdDesc, tdUser, tdDate, tdEsito);
        tbody.appendChild(tr);
    });

    table.append(thead, tbody);
    wrap.appendChild(table);
    container.appendChild(wrap);
}

function renderAzioni(container, azioni) {
    container.innerHTML = '';
    container.className = 'verbale-actions-list';

    if (!azioni.length) {
        const empty = document.createElement('p');
        empty.className = 'text-muted';
        empty.textContent = 'Nessuna azione estratta.';
        container.appendChild(empty);
        return;
    }

    azioni.forEach(a => {
        const p = a.payload || {};
        const card = document.createElement('div');
        card.className = 'action-card';

        const badgeCls = a.stato === 'ESEGUITA'
            ? 'badge-ok'
            : (a.stato === 'DA_CONFERMARE' ? 'badge-warn' : 'badge-err');

        const top = document.createElement('div');
        top.className = 'action-card-top';

        const info = document.createElement('div');
        info.className = 'action-card-info';

        const metaRow = document.createElement('div');
        metaRow.className = 'action-meta-row';

        const agentBadge = document.createElement('span');
        agentBadge.className = 'badge badge-agent';
        agentBadge.textContent = a.agente_competente || 'AGENTE';

        const userBadge = document.createElement('span');
        userBadge.className = 'badge badge-assignee';
        userBadge.textContent = a.assegnatario_username || '-';

        const stateBadge = document.createElement('span');
        stateBadge.className = `badge ${badgeCls}`;
        stateBadge.textContent = `${a.tipo} · ${a.stato}`;

        metaRow.append(agentBadge, userBadge, stateBadge);

        const descStrong = document.createElement('strong');
        descStrong.textContent = a.descrizione || '';

        info.append(metaRow, descStrong);

        const preview = creaAnteprimaAzione(a.tipo, p);
        if (preview) info.appendChild(preview);

        const statusLine = document.createElement('div');
        statusLine.className = 'action-status-msg';
        if (a.esito) statusLine.textContent = `Esito: ${a.esito}`;
        info.appendChild(statusLine);

        const actions = document.createElement('div');
        actions.className = 'action-group';

        const editBox = document.createElement('div');
        editBox.className = 'inline-edit-box hidden';

        if (['DA_CONFERMARE', 'CONFLITTO', 'ATTENZIONE', 'ERRORE'].includes(a.stato)) {
            if (a.tipo === 'RIUNIONE') {
                const bChk = document.createElement('button');
                bChk.type = 'button';
                bChk.className = 'btn btn-sm';
                bChk.textContent = 'Verifica Slot';
                bChk.onclick = async () => {
                    bChk.disabled = true;
                    bChk.textContent = 'Controllo...';
                    try {
                        const chk = await apiFetch(`/api/v1/amministrazione/verbali/azioni/${a.id}/verifica-calendar`, {}, true);
                        statusLine.textContent = chk.dati.messaggio;
                        statusLine.className = `action-status-msg ${chk.dati.libero ? 'text-ok' : 'text-err'}`;
                    } catch (err) {
                        if (handleVerbaliError(err)) return;
                        statusLine.textContent = `Errore: ${err.message}`;
                        statusLine.className = 'action-status-msg text-err';
                    } finally {
                        bChk.disabled = false;
                        bChk.textContent = 'Verifica Slot';
                    }
                };
                actions.appendChild(bChk);
            }

            const bEdit = document.createElement('button');
            bEdit.type = 'button';
            bEdit.className = 'btn btn-sm';
            bEdit.textContent = 'Modifica';
            bEdit.onclick = () => {
                editBox.classList.toggle('hidden');
                if (!editBox.dataset.built) {
                    costruisciFormModifica(editBox, a);
                    editBox.dataset.built = '1';
                }
            };

            const bOk = document.createElement('button');
            bOk.type = 'button';
            bOk.className = 'btn btn-success btn-sm';
            bOk.textContent = COMMIT_LABELS[a.tipo] || 'Conferma & Committa';
            bOk.onclick = () => eseguiAzione(a.id, 'approva');

            const bNo = document.createElement('button');
            bNo.type = 'button';
            bNo.className = 'btn btn-danger btn-sm';
            bNo.textContent = 'Rifiuta';
            bNo.onclick = () => eseguiAzione(a.id, 'rifiuta');

            actions.append(bEdit, bOk, bNo);
        }

        top.append(info, actions);
        card.append(top, editBox);
        container.appendChild(card);
    });
}

function creaAnteprimaAzione(tipo, p) {
    const div = document.createElement('div');
    div.className = 'preview-box';

    if (tipo === 'EMAIL') {
        const allInfo = p.allegato_nome
            ? `\nAllegato: ${p.allegato_nome} ${p.allegato_percorso ? `(OK: ${p.allegato_percorso})` : '(non trovato in locale)'}`
            : '';
        div.textContent = `ANTEPRIMA EMAIL\nA: ${p.destinatario || '(indirizzo mancante — clicca Modifica)'}\nOggetto: ${p.oggetto || '-'}${allInfo}\n\n${p.corpo || ''}`;
        return div;
    }
    if (tipo === 'ACTION_ITEM') {
        div.textContent = `Assegnatario: ${p.responsabile || '-'} (${p.responsabile_email || 'email mancante in rubrica'})\nScadenza: ${p.scadenza || 'non specificata'}`;
        return div;
    }
    if (tipo === 'RIUNIONE') {
        const part = (p.partecipanti_email || []).join(', ') || 'nessuno';
        div.textContent = `Data/Ora: ${p.data_ora_iso || 'da definire'} · Durata: ${p.durata_minuti || 60} min\nInvitati: ${part}`;
        return div;
    }
    if (tipo === 'TICKET') {
        div.textContent = `BOZZA TICKET (in attesa di commit)\nRichiedente: ${p.email_cliente || '-'}\nPriorità: ${p.priorita || 'MEDIA'}\nProblema: ${p.problema || p.descrizione || '-'}`;
        return div;
    }
    if (tipo === 'DOCUMENTO') {
        const statoFile = p.percorso_locale ? `Trovato (${p.percorso_locale})` : 'Non trovato in docs/';
        div.textContent = `VERIFICA DOCUMENTO\nFile: ${p.nome || '-'} · ${statoFile}\nContesto: ${p.contesto || '-'}`;
        return div;
    }
    if (tipo === 'CATALOGO') {
        const idTxt = p.soluzione_id ? ` (ID #${p.soluzione_id})` : '';
        div.textContent = `BOZZA CATALOGO · ${p.azione || 'CREA'}${idTxt}\nTitolo: ${p.titolo || '-'}\nPrezzo: ${p.prezzo || '-'}\nDescrizione: ${p.descrizione || '-'}`;
        return div;
    }
    if (tipo === 'FATTURA') {
        const numTxt = p.numero_fattura ? ` · N° ${p.numero_fattura}` : '';
        const impTxt = p.importo != null ? `€ ${p.importo}` : '-';
        div.textContent = `BOZZA FATTURA · ${p.azione || 'EMETTI'}${numTxt}\nImporto: ${impTxt}${p.stato ? ` · Nuovo stato: ${p.stato}` : ''}`;
        return div;
    }
    return null;
}

function costruisciFormModifica(container, azione) {
    const p = { ...(azione.payload || {}) };
    container.innerHTML = '';

    const campo = (label, val, type = 'text') => {
        const w = document.createElement('div');
        w.className = 'field-group';
        const lbl = document.createElement('label');
        lbl.className = 'field-label';
        lbl.textContent = label;
        const el = type === 'textarea' ? document.createElement('textarea') : document.createElement('input');
        if (type !== 'textarea') el.type = type;
        else el.rows = 3;
        el.value = val ?? '';
        w.append(lbl, el);
        container.appendChild(w);
        return el;
    };

    let raccogli = () => ({ descrizione: azione.descrizione, payload: p });

    if (azione.tipo === 'RIUNIONE') {
        const inT = campo('Titolo riunione', p.titolo || '');
        const inD = campo('Data e ora', (p.data_ora_iso || '').slice(0, 16), 'datetime-local');
        const inM = campo('Durata (min)', p.durata_minuti || 60, 'number');
        const inP = campo('Partecipanti (email separate da virgola)', (p.partecipanti_email || []).join(', '));
        raccogli = () => {
            const iso = inD.value ? `${inD.value}:00` : null;
            return {
                descrizione: `${p.is_rischedulazione ? 'Rischedula' : 'Schedula'}: ${inT.value.trim()} (${iso || 'data da definire'})`,
                payload: {
                    ...p,
                    titolo: inT.value.trim(),
                    data_ora_iso: iso,
                    durata_minuti: parseInt(inM.value, 10) || 60,
                    partecipanti_email: inP.value.split(',').map(s => s.trim()).filter(Boolean),
                },
            };
        };
    } else if (azione.tipo === 'EMAIL') {
        const inDest = campo('Destinatario (email)', p.destinatario || '', 'email');
        const inOgg = campo('Oggetto email', p.oggetto || '');
        const inAll = campo('Allegato locale (nome file, opzionale)', p.allegato_nome || '');
        const inCorpo = campo('Testo email', p.corpo || azione.descrizione, 'textarea');
        raccogli = () => ({
            descrizione: `Invia email a ${inDest.value.trim() || '(mancante)'}: ${inOgg.value.trim()}`,
            payload: {
                ...p,
                destinatario: inDest.value.trim(),
                oggetto: inOgg.value.trim(),
                allegato_nome: inAll.value.trim() || null,
                allegato_percorso: inAll.value.trim() === (p.allegato_nome || '') ? p.allegato_percorso : null,
                corpo: inCorpo.value.trim(),
            },
        });
    } else if (azione.tipo === 'ACTION_ITEM') {
        const inDesc = campo('Descrizione compito', azione.descrizione);
        const inResp = campo('Responsabile (nome)', p.responsabile || '');
        const inEmail = campo('Email responsabile (per notifica)', p.responsabile_email || '', 'email');
        const inScad = campo('Scadenza', p.scadenza || '');
        raccogli = () => ({
            descrizione: inDesc.value.trim(),
            payload: {
                ...p,
                descrizione: inDesc.value.trim(),
                responsabile: inResp.value.trim(),
                responsabile_email: inEmail.value.trim(),
                scadenza: inScad.value.trim(),
            },
        });
    } else if (azione.tipo === 'TICKET') {
        const inEmail = campo('Email richiedente', p.email_cliente || '', 'email');
        const inPrio = campo('Priorità (BASSA, MEDIA, ALTA, CRITICA)', p.priorita || 'MEDIA');
        const inProb = campo('Descrizione problema', p.problema || azione.descrizione, 'textarea');
        raccogli = () => ({
            descrizione: inProb.value.trim(),
            payload: {
                ...p,
                email_cliente: inEmail.value.trim(),
                priorita: (inPrio.value.trim() || 'MEDIA').toUpperCase(),
                problema: inProb.value.trim(),
            },
        });
    } else if (azione.tipo === 'CATALOGO') {
        const inOp = campo('Operazione (CREA, AGGIORNA, ELIMINA)', p.azione || 'CREA');
        const inId = campo('ID soluzione (per AGGIORNA/ELIMINA)', p.soluzione_id ?? '', 'number');
        const inTit = campo('Titolo soluzione', p.titolo || '');
        const inPrz = campo('Prezzo', p.prezzo || '');
        const inIco = campo('Tag / Icona', p.icona || 'CORE');
        const inDesc = campo('Descrizione', p.descrizione || '', 'textarea');
        raccogli = () => {
            const op = (inOp.value.trim() || 'CREA').toUpperCase();
            return {
                descrizione: `${op} soluzione catalogo: ${inTit.value.trim() || `ID #${inId.value}`}`,
                payload: {
                    ...p,
                    azione: op,
                    soluzione_id: inId.value ? parseInt(inId.value, 10) : null,
                    titolo: inTit.value.trim(),
                    prezzo: inPrz.value.trim(),
                    icona: inIco.value.trim() || 'CORE',
                    descrizione: inDesc.value.trim(),
                },
            };
        };
    } else if (azione.tipo === 'FATTURA') {
        const inOp = campo('Operazione (EMETTI, PAGA, AGGIORNA, ELIMINA)', p.azione || 'EMETTI');
        const inNum = campo('Numero fattura (es. F-2026/05)', p.numero_fattura || '');
        const inImp = campo('Importo (€)', p.importo ?? '', 'number');
        const inSt = campo('Stato (DA_PAGARE / PAGATA, solo per AGGIORNA)', p.stato || '');
        raccogli = () => {
            const op = (inOp.value.trim() || 'EMETTI').toUpperCase();
            const imp = inImp.value !== '' ? parseFloat(inImp.value) : null;
            return {
                descrizione: op === 'EMETTI' ? `Emetti nuova fattura (€ ${imp})` : `${op} fattura ${inNum.value.trim()}`,
                payload: {
                    ...p,
                    azione: op,
                    numero_fattura: inNum.value.trim(),
                    importo: imp,
                    stato: inSt.value.trim().toUpperCase() || null,
                },
            };
        };
    } else {
        const inDesc = campo('Descrizione', azione.descrizione);
        raccogli = () => ({ descrizione: inDesc.value.trim(), payload: { ...p, descrizione: inDesc.value.trim() } });
    }

    const inNoteAi = campo(
        'Note / istruzioni per rigenerare con AI (es. "tono più formale", "sposta a giovedì alle 16", "cambia prezzo a 290€")',
        '',
        'textarea'
    );

    const btnRow = document.createElement('div');
    btnRow.className = 'action-group-wrap';

    const btn = document.createElement('button');
    btn.type = 'button';
    btn.className = 'btn btn-primary btn-sm';
    btn.textContent = 'Salva modifiche';
    btn.onclick = async () => {
        try {
            await apiFetch(`/api/v1/amministrazione/verbali/azioni/${azione.id}`, {
                method: 'PUT',
                body: JSON.stringify(raccogli()),
            }, true);
            await caricaArchivio();
        } catch (err) {
            if (handleVerbaliError(err)) return;
            alert(`Errore salvataggio: ${err.message}`);
        }
    };

    const btnRegen = document.createElement('button');
    btnRegen.type = 'button';
    btnRegen.className = 'btn btn-sm';
    btnRegen.textContent = 'Rigenera con AI';
    btnRegen.onclick = async () => {
        const note = inNoteAi.value.trim();
        const datiCorrenti = raccogli();
        const istruzioni = note || `Riscrivi e perfeziona questa bozza partendo dai campi modificati: ${datiCorrenti.descrizione}`;
        btnRegen.disabled = true;
        btnRegen.textContent = 'Rigenerazione...';
        try {
            await apiFetch(`/api/v1/amministrazione/verbali/azioni/${azione.id}/rigenera`, {
                method: 'POST',
                body: JSON.stringify({
                    istruzioni_utente: istruzioni,
                    payload: datiCorrenti.payload,
                }),
            }, true);
            await caricaArchivio();
        } catch (err) {
            if (handleVerbaliError(err)) return;
            alert(`Errore rigenerazione AI: ${err.message}`);
            btnRegen.disabled = false;
            btnRegen.textContent = 'Rigenera con AI';
        }
    };

    btnRow.append(btn, btnRegen);
    container.appendChild(btnRow);
}

async function eseguiAzione(id, op) {
    try {
        await apiFetch(`/api/v1/amministrazione/verbali/azioni/${id}/${op}`, { method: 'POST' }, true);
        await caricaArchivio();
    } catch (err) {
        if (handleVerbaliError(err)) return;
        alert(`Errore: ${err.message}`);
    }
}

async function inviaTesto() {
    const ta = document.getElementById('ws_testo');
    const btn = document.getElementById('btn_ws_analizza');
    if (!ta?.value.trim()) return alert('Incolla il testo del verbale.');
    if (btn) {
        btn.disabled = true;
        btn.textContent = 'Analisi AI...';
    }
    try {
        const res = await apiFetch('/api/v1/amministrazione/verbali/testo', {
            method: 'POST',
            body: JSON.stringify({ testo: ta.value.trim() }),
        }, true);
        ta.value = '';
        selectedId = res.dati?.verbale_id || null;
        document.getElementById('panel_nuovo')?.classList.add('hidden');
        await caricaArchivio();
    } catch (err) {
        if (handleVerbaliError(err)) return;
        alert(`Errore: ${err.message}`);
    } finally {
        if (btn) {
            btn.disabled = false;
            btn.textContent = 'Analizza Verbale';
        }
    }
}

async function caricaFile() {
    const inp = document.getElementById('ws_file');
    const btn = document.getElementById('btn_ws_upload');
    if (!inp?.files?.length) return alert('Seleziona un file PDF, DOCX, TXT o MD.');
    const fd = new FormData();
    fd.append('file', inp.files[0]);
    if (btn) {
        btn.disabled = true;
        btn.textContent = 'Caricamento...';
    }
    try {
        const token = getToken() || '';
        const res = await fetch('/api/v1/amministrazione/verbali/upload', {
            method: 'POST',
            headers: token ? { Authorization: `Bearer ${token}` } : {},
            body: fd,
        });
        if (res.status === 401) {
            handleVerbaliError(new Error('UNAUTHORIZED'));
            return;
        }
        const data = await res.json();
        if (!res.ok) throw new Error(data.detail || 'Errore upload');
        inp.value = '';
        selectedId = data.dati?.verbale_id || null;
        document.getElementById('panel_nuovo')?.classList.add('hidden');
        await caricaArchivio();
    } catch (err) {
        alert(`Errore: ${err.message}`);
    } finally {
        if (btn) {
            btn.disabled = false;
            btn.textContent = 'Carica File';
        }
    }
}

async function caricaDocumenti() {
    const box = document.getElementById('lista_docs');
    if (!box) return;
    box.innerHTML = '';

    const loading = document.createElement('p');
    loading.className = 'text-muted';
    loading.textContent = 'Caricamento...';
    box.appendChild(loading);

    try {
        const res = await apiFetch('/api/v1/amministrazione/documenti', {}, true);
        const files = res.dati || [];
        box.innerHTML = '';

        if (!files.length) {
            const empty = document.createElement('p');
            empty.className = 'text-muted';
            empty.textContent = 'Nessun documento caricato in docs/.';
            box.appendChild(empty);
            return;
        }

        files.forEach(f => {
            const row = document.createElement('div');
            row.className = 'doc-row';

            const labelWrap = document.createElement('span');
            const strong = document.createElement('strong');
            strong.textContent = f.nome || '';
            const sizeSpan = document.createElement('small');
            sizeSpan.className = 'doc-meta';
            sizeSpan.textContent = ` (${f.dimensione_kb} KB)`;
            labelWrap.append(strong, sizeSpan);

            const del = document.createElement('button');
            del.type = 'button';
            del.className = 'btn btn-danger btn-sm';
            del.textContent = 'Elimina';
            del.onclick = async () => {
                if (!confirm(`Eliminare "${f.nome}"?`)) return;
                try {
                    await apiFetch(`/api/v1/amministrazione/documenti/${encodeURIComponent(f.nome)}`, { method: 'DELETE' }, true);
                    await caricaDocumenti();
                } catch (err) {
                    if (handleVerbaliError(err)) return;
                    alert(`Errore eliminazione documento: ${err.message}`);
                }
            };

            row.append(labelWrap, del);
            box.appendChild(row);
        });
    } catch (err) {
        if (handleVerbaliError(err)) return;
        box.innerHTML = '';
        const errEl = document.createElement('p');
        errEl.className = 'text-err';
        errEl.textContent = `Errore: ${err.message}`;
        box.appendChild(errEl);
    }
}

async function uploadDocumento() {
    const inp = document.getElementById('doc_file');
    const btn = document.getElementById('btn_doc_upload');
    if (!inp?.files?.length) return alert('Seleziona un file da caricare.');
    const fd = new FormData();
    fd.append('file', inp.files[0]);
    if (btn) {
        btn.disabled = true;
        btn.textContent = 'Caricamento...';
    }
    try {
        const token = getToken() || '';
        const res = await fetch('/api/v1/amministrazione/documenti/upload', {
            method: 'POST',
            headers: token ? { Authorization: `Bearer ${token}` } : {},
            body: fd,
        });
        if (res.status === 401) {
            handleVerbaliError(new Error('UNAUTHORIZED'));
            return;
        }
        const data = await res.json();
        if (!res.ok) throw new Error(data.detail || 'Errore upload');
        inp.value = '';
        await caricaDocumenti();
    } catch (err) {
        alert(`Errore upload: ${err.message}`);
    } finally {
        if (btn) {
            btn.disabled = false;
            btn.textContent = 'Carica in Archivio';
        }
    }
}