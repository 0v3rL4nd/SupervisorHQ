import { apiFetch, getToken, indicizzaKnowledgeBase } from './api.js';
import { haTool } from './capabilities_ui.js';
import { adminState, aggiornaKPI, handleAdminError } from './admin_state.js';

/* --- ARCHIVIO DOCUMENTI AZIENDALI (docs/) --- */
export function renderDocumenti() {
    const tbody = document.getElementById('tbody_documenti');
    if (!tbody) return;
    const q = (document.getElementById('filtro_documenti')?.value || '').trim().toLowerCase();
    tbody.innerHTML = '';

    const filtrati = adminState.documenti.filter(d => (d.nome || '').toLowerCase().includes(q));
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
        const livello = (d.livello_riservatezza || 'INTERNO').toUpperCase();
        const reparti = Array.isArray(d.reparti_autorizzati) && d.reparti_autorizzati.length
            ? d.reparti_autorizzati.join(', ')
            : 'Tutti';
        const badgeCls = livello === 'CONFIDENZIALE'
            ? 'badge-err'
            : (livello === 'RISERVATO' ? 'badge-warn' : 'badge-ok');

        const badge = document.createElement('span');
        badge.className = `badge ${badgeCls}`;
        badge.textContent = `🛡️ ${livello}`;

        const subAcl = document.createElement('div');
        subAcl.className = 'cell-sub';
        subAcl.textContent = `Reparti: ${reparti}`;
        tdSec.append(badge, subAcl);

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
        adminState.documenti = res.dati || [];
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

    const selLivello = document.getElementById('doc_acl_level');
    const selReparto = document.getElementById('doc_acl_dept');

    const formData = new FormData();
    formData.append('file', input.files[0]);
    formData.append('livello_riservatezza', selLivello?.value || 'INTERNO');
    formData.append('reparti_autorizzati', selReparto?.value || 'Tutti');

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
        if (selLivello) selLivello.value = 'INTERNO';
        if (selReparto) selReparto.value = 'Tutti';
        await caricaDocumenti();
    } catch (err) {
        alert(`Upload rifiutato: ${err.message}`);
    } finally {
        btn.disabled = false;
        btn.textContent = 'Carica & Verifica File';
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

/* --- VERBALI & HITL --- */
export function cambiaSottoVistaVerbali(subId) {
    const sel = document.getElementById('verbali_subview_select');
    if (sel && sel.value !== subId) sel.value = subId;
    document.querySelectorAll('.verbali-subpage').forEach((el) => {
        el.classList.toggle('hidden', el.id !== subId);
    });
}

export function renderArchivioVerbali() {
    const tbody = document.getElementById('tbody_archivio_verbali');
    if (!tbody) return;
    const q = (document.getElementById('filtro_verbali')?.value || '').trim().toLowerCase();
    tbody.innerHTML = '';

    const filtrati = adminState.verbali.filter(v =>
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
    const sorgente = filtroVerbaleId ? adminState.verbali.filter(v => v.id === filtroVerbaleId) : adminState.verbali;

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
            header.appendChild(leftHead);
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

            if (['DA_CONFERMARE', 'CONFLITTO', 'ATTENZIONE', 'ERRORE'].includes(a.stato)) {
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
        adminState.verbali = res.dati || [];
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
        const inData = creaCampo('Data e ora', (p.data_ora_iso || '').slice(0, 16), 'datetime-local');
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
        window.dispatchEvent(new CustomEvent('shq:refresh-after-hitl'));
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