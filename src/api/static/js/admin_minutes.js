/**
 * Meeting Minutes archive, HITL action queue, and text/file upload module.
 */

import { apiFetch } from './api.js';
import { renderEmptyRow, renderMessage, showToast } from './dom.js';
import { haTool } from './session.js';
import { adminState, aggiornaKPI, handleAdminError } from './admin_state.js';
import { costruisciFormModificaInline, costruisciFormRigeneraAI } from './minutes_action_forms.js';

function classificaOrigineFonte(fonte) {
    const f = String(fonte || '').trim().toUpperCase();
    if (f.startsWith('PORTALE')) return 'PORTALE';
    if (f.startsWith('CHAT')) return 'CHAT';
    return 'VERBALI';
}

function etichettaOrigine(origine) {
    if (origine === 'PORTALE') return '🌐 Portale Clienti';
    if (origine === 'CHAT') return '💬 Chat Interna';
    return '📝 Verbale';
}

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
    tbody.replaceChildren();

    // Only genuine meeting minutes belong in the Verbali archive (Portal & Chat HITL live in Coda HITL)
    const filtrati = adminState.verbali.filter((v) => {
        if (classificaOrigineFonte(v.fonte) !== 'VERBALI') return false;
        return (
            (v.titolo || '').toLowerCase().includes(q) ||
            (v.fonte || '').toLowerCase().includes(q) ||
            (v.username_creatore || '').toLowerCase().includes(q)
        );
    });

    if (!filtrati.length) {
        renderEmptyRow(tbody, 6, 'Nessun verbale in archivio.');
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
            window.dispatchEvent(new CustomEvent('shq:open-hitl', { detail: { verbaleId: v.id } }));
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
    container.replaceChildren();

    const filtroStato = document.getElementById('filtro_azioni_stato')?.value || 'ATTIVE';
    const filtroTipo = document.getElementById('filtro_azioni_tipo')?.value || 'TUTTI';
    const filtroOrigine = document.getElementById('filtro_azioni_origine')?.value || 'TUTTE';
    const sorgente = filtroVerbaleId
        ? adminState.verbali.filter(v => v.id === filtroVerbaleId)
        : adminState.verbali.filter(v => filtroOrigine === 'TUTTE' || classificaOrigineFonte(v.fonte) === filtroOrigine);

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
        const origine = classificaOrigineFonte(v.fonte);
        const origEl = document.createElement('span');
        origEl.className = `badge ${origine === 'PORTALE' ? 'role-badge' : 'badge-warn'}`;
        origEl.textContent = etichettaOrigine(origine);
        const fonteEl = document.createElement('span');
        fonteEl.className = 'badge';
        fonteEl.textContent = v.fonte || 'TESTO';
        leftHead.append(titoloEl, origEl, fonteEl);

        if (filtroVerbaleId) {
            const bReset = document.createElement('button');
            bReset.className = 'btn btn-sm';
            bReset.textContent = 'Mostra tutta la Coda HITL';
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
                        costruisciFormRigeneraAI(regenBox, a, caricaVerbali);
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
                        costruisciFormModificaInline(editBox, a, caricaVerbali);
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
        renderMessage(container, `Errore caricamento verbali: ${err.message}`, 'text-err');
    }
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
            body: JSON.stringify(body),
        }, true);
        await caricaVerbali();
        window.dispatchEvent(new CustomEvent('shq:refresh-after-hitl'));
    } catch (err) {
        if (handleAdminError(err)) return;
        alert(`Errore esecuzione azione: ${err.message}`);
    }
}

let _activeVerbaleJobPoller = null;

function mostraStatoJobVerbale(messaggio, { visible = true, isError = false } = {}) {
    const banner = document.getElementById('verbale_job_status');
    if (!banner) return;
    banner.textContent = messaggio || '';
    banner.classList.toggle('hidden', !visible);
    banner.classList.toggle('text-err', isError);
}

function avviaPollingJobVerbale(jobId, etichetta) {
    if (_activeVerbaleJobPoller) {
        window.clearInterval(_activeVerbaleJobPoller);
        _activeVerbaleJobPoller = null;
    }

    const startedAt = Date.now();
    mostraStatoJobVerbale(
        `⏳ Analisi AI in background per "${etichetta}" (${jobId})… puoi continuare a usare il workspace, ti avviseremo appena le azioni saranno pronte in Coda HITL.`
    );
    showToast(`Verbale inviato in background (${jobId}). Puoi continuare a lavorare!`, 'info');

    _activeVerbaleJobPoller = window.setInterval(async () => {
        try {
            const res = await apiFetch(`/api/v1/amministrazione/jobs/${encodeURIComponent(jobId)}`, {}, true);
            const job = res.dati || {};
            const st = String(job.status || '').toUpperCase();
            const elapsedSec = Math.max(1, Math.round((Date.now() - startedAt) / 1000));

            if (st === 'PENDING' || st === 'RUNNING') {
                mostraStatoJobVerbale(
                    `⏳ Analisi AI in corso per "${etichetta}" (${jobId} · ${elapsedSec}s)… puoi continuare a usare le altre sezioni.`
                );
                return;
            }

            window.clearInterval(_activeVerbaleJobPoller);
            _activeVerbaleJobPoller = null;

            if (st === 'DONE') {
                const nAz = job.result?.azioni_estratte ?? 0;
                const titolo = job.result?.titolo || etichetta;
                mostraStatoJobVerbale(
                    `✅ Verbale "${titolo}" analizzato (${nAz} azioni estratte e inviate in Coda HITL).`
                );
                await caricaVerbali();
                showToast(`Verbale "${titolo}" pronto! ${nAz} azioni in Coda HITL.`, 'ok');
                const tabVerbaliAttivo = !document.getElementById('tab_verbali')?.classList.contains('hidden');
                if (tabVerbaliAttivo) {
                    window.dispatchEvent(new CustomEvent('shq:open-hitl', { detail: { verbaleId: null } }));
                }
            } else {
                const errTxt = job.error_msg || 'Errore durante l\'elaborazione del verbale.';
                mostraStatoJobVerbale(`⚠️ Analisi fallita per "${etichetta}": ${errTxt}`, { isError: true });
                showToast(`Analisi verbale fallita: ${errTxt}`, 'err');
            }
        } catch (err) {
            if (handleAdminError(err)) {
                window.clearInterval(_activeVerbaleJobPoller);
                _activeVerbaleJobPoller = null;
            }
        }
    }, 3000);
}

export async function inviaVerbaleTesto() {
    const textarea = document.getElementById('verbale_testo');
    const btn = document.getElementById('btn_analizza_verbale');
    const testo = textarea.value.trim();
    if (!testo) {
        showToast('Incolla il testo del verbale prima di analizzare.', 'warn');
        return;
    }

    btn.disabled = true;
    btn.textContent = 'Invio in coda...';
    try {
        const res = await apiFetch('/api/v1/amministrazione/verbali/testo?async_mode=true', {
            method: 'POST',
            body: JSON.stringify({ testo }),
        }, true);
        textarea.value = '';
        if (res.status === 'queued' && res.job?.job_id) {
            avviaPollingJobVerbale(res.job.job_id, 'Verbale da testo');
        } else {
            await caricaVerbali();
            window.dispatchEvent(new CustomEvent('shq:open-hitl', { detail: { verbaleId: null } }));
        }
    } catch (err) {
        if (handleAdminError(err)) return;
        showToast(`Errore analisi verbale: ${err.message}`, 'err');
    } finally {
        btn.disabled = false;
        btn.textContent = 'Analizza Verbale con AI';
    }
}

export async function caricaFileVerbale() {
    const input = document.getElementById('verbale_file');
    const btn = document.getElementById('btn_upload_verbale');
    if (!input.files.length) {
        showToast('Seleziona un file PDF, DOCX, TXT o MD.', 'warn');
        return;
    }

    const file = input.files[0];
    const formData = new FormData();
    formData.append('file', file);

    btn.disabled = true;
    btn.textContent = 'Caricamento...';
    try {
        const res = await apiFetch('/api/v1/amministrazione/verbali/upload?async_mode=true', {
            method: 'POST',
            body: formData,
        }, true);
        input.value = '';
        if (res.status === 'queued' && res.job?.job_id) {
            avviaPollingJobVerbale(res.job.job_id, file.name);
        } else {
            await caricaVerbali();
            window.dispatchEvent(new CustomEvent('shq:open-hitl', { detail: { verbaleId: null } }));
        }
    } catch (err) {
        if (handleAdminError(err)) return;
        showToast(`Errore caricamento file: ${err.message}`, 'err');
    } finally {
        btn.disabled = false;
        btn.textContent = 'Carica & Analizza File';
    }
}
