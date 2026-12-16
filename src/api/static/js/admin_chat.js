/**
 * Persistent internal AI chat with real-time SSE streaming, colloquial/operational mode switch,
 * Vision/document attachments, hybrid RAG clickable citations, peer badges, and dual-approval HITL.
 */

import { apiDownload, apiFetch, apiFetchStream } from './api.js';
import { el, renderMarkdownSafe, renderMessage, showToast } from './dom.js';
import { handleAdminError } from './admin_state.js';

const CHAT_SESSION_ID = 'default';
let adminChatMode = 'auto';

export function impostaModalitaChatAdmin(mode) {
    if (!['auto', 'colloquiale', 'operativa'].includes(mode)) return;
    adminChatMode = mode;
    document.querySelectorAll('#admin_chat_mode .mode-btn').forEach((btn) => {
        btn.classList.toggle('active', btn.dataset.mode === mode);
    });
}

export function aggiornaChipAllegatoAdmin() {
    const fileEl = document.getElementById('chat_file_input');
    const chipBar = document.getElementById('chat_file_chip');
    if (!chipBar) return;

    const file = fileEl?.files?.[0];
    if (!file) {
        chipBar.replaceChildren();
        chipBar.classList.add('hidden');
        return;
    }

    const sizeKb = Math.max(1, Math.round(file.size / 1024));
    const btnRemove = el('button', {
        type: 'button',
        className: 'file-chip-remove',
        title: 'Rimuovi allegato',
        ariaLabel: 'Rimuovi allegato',
        textContent: '×',
        onClick: () => {
            if (fileEl) fileEl.value = '';
            aggiornaChipAllegatoAdmin();
        },
    });

    const isImg = (file.type || '').startsWith('image/');
    const thumb = isImg ? el('img', { className: 'file-chip-thumb', alt: file.name }) : null;
    if (thumb) {
        const url = URL.createObjectURL(file);
        thumb.src = url;
        thumb.onload = () => URL.revokeObjectURL(url);
    }

    const chip = el(
        'span',
        { className: 'file-chip' },
        thumb,
        `${isImg ? '🖼️' : '📎'} ${file.name} (${sizeKb} KB)`,
        btnRemove
    );
    chipBar.replaceChildren(chip);
    chipBar.classList.remove('hidden');
}

async function confermaAzionePropostaChat(azioneProposta, btnEl, containerEl) {
    const azioneId = azioneProposta.azione_id;
    let body = {};

    if (azioneProposta.rischio?.richiede_doppia_conferma) {
        const motivi = (azioneProposta.rischio.motivi || []).join('\n- ');
        const motivo = prompt(
            `AZIONE AD ALTO RISCHIO\n- ${motivi}\n\nInserisci un breve motivo (min. 5 caratteri) per confermare il commit:`
        );
        if (motivo === null) return;
        if (motivo.trim().length < 5) {
            showToast('Conferma annullata: inserisci un motivo di almeno 5 caratteri.', 'warn');
            return;
        }
        body = { conferma_critica: true, motivo_conferma: motivo.trim() };
    }

    btnEl.disabled = true;
    btnEl.textContent = 'Esecuzione HITL...';
    try {
        const res = await apiFetch(
            `/api/v1/amministrazione/chat/azioni/${azioneId}/conferma`,
            { method: 'POST', body: JSON.stringify(body) },
            true
        );
        btnEl.remove();
        containerEl.appendChild(
            el('span', {
                className: 'badge badge-ok',
                textContent: `✅ Eseguita: ${res.dati?.esito || 'Operazione completata'}`,
            })
        );
        showToast('Azione HITL eseguita con successo!', 'ok');
        window.dispatchEvent(new CustomEvent('shq:refresh-after-hitl'));
    } catch (err) {
        if (handleAdminError(err)) return;
        btnEl.disabled = false;
        btnEl.textContent = 'Riprova Conferma HITL';
        showToast(`Errore azione HITL: ${err.message}`, 'err');
    }
}

function appendCitazioniRow(msgWrap, citazioni = []) {
    if (!Array.isArray(citazioni) || !citazioni.length) return;
    const row = el(
        'div',
        { className: 'citations-row' },
        el('span', { className: 'citations-label', textContent: '📚 Fonti KB:' })
    );
    citazioni.forEach((cit) => {
        const btn = el('button', {
            type: 'button',
            className: 'citation-pill',
            title: `${cit.titolo || cit.nome_file} (${cit.classification || 'INTERNO'})\n${cit.estratto || ''}`,
            textContent: `${cit.nome_file} · #${(cit.chunk_index ?? 0) + 1}`,
            onClick: async () => {
                try {
                    await apiDownload(
                        `/api/v1/amministrazione/documenti/${encodeURIComponent(cit.nome_file)}/download`,
                        cit.nome_file,
                        true
                    );
                } catch (err) {
                    if (handleAdminError(err)) return;
                    showToast(`Download fonte non disponibile: ${err.message}`, 'warn');
                }
            },
        });
        row.appendChild(btn);
    });
    msgWrap.appendChild(row);
}

function appendHitlBox(msgWrap, azioneProposta) {
    if (!azioneProposta || !azioneProposta.azione_id) return;
    const riskLvl = azioneProposta.rischio?.livello || 'MEDIO';
    const isDual = Boolean(azioneProposta.rischio?.richiede_doppia_conferma);
    const actionsRow = el('div', { className: 'toolbar-inline' });
    const btnConfirm = el('button', {
        type: 'button',
        className: `btn btn-sm ${isDual ? 'btn-danger' : 'btn-primary'}`,
        textContent: isDual ? '🔐 Doppia Conferma & Esegui (HITL)' : 'Conferma ed Esegui (HITL)',
        onClick: () => confermaAzionePropostaChat(azioneProposta, btnConfirm, actionsRow),
    });
    actionsRow.appendChild(btnConfirm);

    const hitlBox = el(
        'div',
        { className: 'msg-hitl-box' },
        el(
            'div',
            { className: 'msg-hitl-head' },
            el('strong', { className: 'small-text', textContent: `⚡ Azione Proposta (${azioneProposta.tipo || 'OPERATIVA'})` }),
            el('span', {
                className: `badge ${riskLvl === 'ALTO' ? 'badge-err' : 'badge-warn'}`,
                textContent: `Rischio ${riskLvl}`,
            })
        ),
        el('p', { className: 'msg-hitl-desc', textContent: azioneProposta.descrizione || '' }),
        actionsRow
    );
    msgWrap.appendChild(hitlBox);
}

async function applicaConfigPropostaDaChat(configProposta, btnEl, containerEl) {
    const isDual = Boolean(configProposta.dual_approval_required);
    let body = {
        content: configProposta.normalized_yaml,
        format: 'yaml',
        conferma_critica: false,
        motivo_conferma: null,
    };

    if (isDual) {
        const motivo = prompt(
            'CONFIG-AS-CODE CRITICA (DUAL_APPROVAL)\n'
            + 'La modifica tocca Policy Matrix o utenti Admin.\n'
            + 'Inserisci una motivazione dettagliata (min. 15 caratteri) per applicare con snapshot di rollback:'
        );
        if (motivo === null) return;
        if (motivo.trim().length < 15) {
            showToast('Conferma annullata: inserisci una motivazione di almeno 15 caratteri.', 'warn');
            return;
        }
        body.conferma_critica = true;
        body.motivo_conferma = motivo.trim();
    }

    btnEl.disabled = true;
    btnEl.textContent = 'Applicazione Config...';
    try {
        const res = await apiFetch(
            '/api/v1/amministrazione/config/import',
            { method: 'POST', body: JSON.stringify(body) },
            true
        );
        btnEl.remove();
        const snapId = res.dati?.snapshot_id ?? '—';
        containerEl.appendChild(
            el('span', {
                className: 'badge badge-ok',
                textContent: `✅ Configurazione applicata (Snapshot rollback #${snapId})`,
            })
        );
        showToast(`Configurazione applicata! Snapshot #${snapId} salvato.`, 'ok');
        window.dispatchEvent(new CustomEvent('shq:refresh-config'));
    } catch (err) {
        if (handleAdminError(err)) return;
        btnEl.disabled = false;
        btnEl.textContent = isDual ? '🔐 Riprova Doppia Conferma & Applica' : 'Riprova Applica Config';
        showToast(`Errore Config-as-Code: ${err.message}`, 'err');
    }
}

function appendConfigPropostaBox(msgWrap, configProposta) {
    if (!configProposta || !configProposta.normalized_yaml) return;
    const isDual = Boolean(configProposta.dual_approval_required);
    const sections = (configProposta.touched_sections || []).join(', ') || 'config';
    const actionsRow = el('div', { className: 'toolbar-inline' });
    const btnApply = el('button', {
        type: 'button',
        className: `btn btn-sm ${isDual ? 'btn-danger' : 'btn-primary'}`,
        textContent: isDual
            ? '🔐 Doppia Conferma & Applica Config'
            : '✅ Applica Configurazione (con Snapshot)',
        onClick: () => applicaConfigPropostaDaChat(configProposta, btnApply, actionsRow),
    });
    actionsRow.appendChild(btnApply);

    const cfgBox = el(
        'div',
        { className: 'msg-hitl-box' },
        el(
            'div',
            { className: 'msg-hitl-head' },
            el('strong', { className: 'small-text', textContent: `⚙️ Config-as-Code (${sections})` }),
            el('span', {
                className: `badge ${isDual ? 'badge-err' : 'badge-ok'}`,
                textContent: isDual ? 'DUAL APPROVAL' : 'SNAPSHOT PRONTO',
            })
        ),
        el('p', {
            className: 'msg-hitl-desc',
            textContent: `Origine interpretata: ${configProposta.detected_mode || 'auto'}. Validazione RBAC e Security Floor superata.`,
        }),
        actionsRow
    );
    msgWrap.appendChild(cfgBox);
}

function appendMetaRow(msgWrap, { modalita = null, agenti = [], iterazioniPeer = 0, crmUsato = false, latencyMs = null }) {
    if (!modalita && !agenti.length && iterazioniPeer <= 0 && !crmUsato && latencyMs === null) return;
    const metaRow = el('div', { className: 'msg-meta-row' });

    if (modalita) {
        metaRow.appendChild(
            el('span', {
                className: `badge ${modalita === 'colloquiale' ? 'badge-ok' : 'role-badge'}`,
                textContent: modalita === 'colloquiale' ? '💬 Colloquiale' : '🤖 Operativa',
            })
        );
    }
    agenti.forEach((ag) => {
        metaRow.appendChild(el('span', { className: 'badge role-badge', textContent: `🤖 ${ag}` }));
    });
    if (iterazioniPeer > 0) {
        metaRow.appendChild(el('span', { className: 'badge badge-warn', textContent: `🤝 ${iterazioniPeer} consulto peer` }));
    }
    if (crmUsato) {
        metaRow.appendChild(el('span', { className: 'badge badge-ok', textContent: '📇 Contesto CRM' }));
    }
    if (latencyMs !== null && latencyMs !== undefined) {
        metaRow.appendChild(el('span', { className: 'badge', textContent: `⚡ ${latencyMs} ms` }));
    }
    msgWrap.appendChild(metaRow);
}

function renderSingoloMessaggioChat(
    box,
    {
        ruolo,
        testo,
        modalita = null,
        agenti = [],
        iterazioniPeer = 0,
        crmUsato = false,
        latencyMs = null,
        timestamp = '',
        azioneProposta = null,
        allegatoLetto = null,
        citazioni = [],
    }
) {
    const isUser = ruolo === 'user';
    const msgWrap = el('div', { className: `msg ${isUser ? 'msg-user' : 'msg-ai'}` });

    const header = el(
        'div',
        { className: 'msg-head' },
        el('strong', { className: 'small-text', textContent: isUser ? 'Tu' : 'SupervisorHQ · Assistente AI' }),
        el('span', {
            className: 'small-text text-muted',
            textContent: timestamp ? timestamp.slice(0, 16).replace('T', ' ') : '',
        })
    );
    msgWrap.appendChild(header);

    if (allegatoLetto) {
        msgWrap.appendChild(
            el('div', { className: 'msg-att-row' }, el('span', { className: 'badge role-badge', textContent: `📎 Allegato: ${allegatoLetto}` }))
        );
    }

    const body = el('div', { className: isUser ? 'msg-body' : 'msg-body msg-markdown' });
    if (isUser) {
        body.textContent = testo || '';
    } else {
        renderMarkdownSafe(body, testo || '');
    }
    msgWrap.appendChild(body);

    if (!isUser) {
        appendCitazioniRow(msgWrap, citazioni);
        appendHitlBox(msgWrap, azioneProposta);
        appendMetaRow(msgWrap, { modalita, agenti, iterazioniPeer, crmUsato, latencyMs });
    }

    box.appendChild(msgWrap);
    box.scrollTop = box.scrollHeight;
    return msgWrap;
}

function creaBollaStreamingAdmin(box) {
    const statusPill = el('div', { className: 'msg-status-pill', textContent: '⏳ Connessione agli agenti AI...' });
    const body = el('div', { className: 'msg-body msg-markdown' });
    const cursor = el('span', { className: 'stream-cursor', ariaHidden: 'true' });
    const timeEl = el('span', { className: 'small-text text-muted', textContent: '' });

    const msgWrap = el(
        'div',
        { className: 'msg msg-ai msg-streaming' },
        el(
            'div',
            { className: 'msg-head' },
            el('strong', { className: 'small-text', textContent: 'SupervisorHQ · Assistente AI' }),
            timeEl
        ),
        statusPill,
        body
    );

    box.appendChild(msgWrap);
    box.scrollTop = box.scrollHeight;
    return { msgWrap, statusPill, body, cursor, timeEl };
}

export async function caricaStoricoChatInterna() {
    const box = document.getElementById('chat_box');
    if (!box) return;

    try {
        const res = await apiFetch(
            `/api/v1/amministrazione/chat/storico?session_id=${encodeURIComponent(CHAT_SESSION_ID)}&limite=40`,
            {},
            true
        );
        const messaggi = res.dati || [];
        box.replaceChildren();

        if (!messaggi.length) {
            renderMessage(
                box,
                'Nessun messaggio in cronologia. Chiacchiera liberamente, usa uno spunto rapido o allega un documento/immagine per attivare gli agenti.',
                'table-empty'
            );
            return;
        }

        messaggi.forEach((m) => {
            renderSingoloMessaggioChat(box, {
                ruolo: m.ruolo_msg,
                testo: m.contenuto,
                agenti: m.agenti_coinvolti || [],
                latencyMs: m.latency_ms,
                timestamp: m.created_at || '',
            });
        });
    } catch (err) {
        if (handleAdminError(err)) return;
        renderMessage(box, `Errore caricamento cronologia chat: ${err.message}`, 'text-err');
    }
}

export async function inviaChatInterna(testoOverride = null, modeOverride = null) {
    const input = document.getElementById('chat_input');
    const fileInput = document.getElementById('chat_file_input');
    const btn = document.getElementById('btn_send_chat');
    const box = document.getElementById('chat_box');
    if (!box) return;

    const domanda = (testoOverride ?? input?.value ?? '').trim();
    const fileAllegato = !testoOverride && fileInput?.files?.length ? fileInput.files[0] : null;
    if (!domanda && !fileAllegato) return;

    const modalita = modeOverride || adminChatMode || 'auto';

    const emptyMsg = box.querySelector('.table-empty');
    if (emptyMsg) emptyMsg.remove();

    if (!testoOverride && input) input.value = '';
    if (fileInput) fileInput.value = '';
    aggiornaChipAllegatoAdmin();

    if (input) input.disabled = true;
    if (fileInput) fileInput.disabled = true;
    if (btn) {
        btn.disabled = true;
        btn.textContent = 'Streaming...';
    }

    const nowStr = new Date().toISOString().slice(0, 16).replace('T', ' ');
    renderSingoloMessaggioChat(box, {
        ruolo: 'user',
        testo: domanda || `Analisi allegato: ${fileAllegato.name}`,
        allegatoLetto: fileAllegato ? fileAllegato.name : null,
        timestamp: nowStr,
    });

    const live = creaBollaStreamingAdmin(box);
    let streamedText = '';

    try {
        const formData = new FormData();
        formData.append('domanda', domanda);
        formData.append('session_id', CHAT_SESSION_ID);
        formData.append('modalita', modalita);
        if (fileAllegato) {
            formData.append('file', fileAllegato);
        }

        const finalData = await apiFetchStream(
            '/api/v1/amministrazione/chat/stream',
            { method: 'POST', body: formData },
            true,
            {
                onStatus: (st) => {
                    live.statusPill.textContent = st.label || 'Elaborazione...';
                    box.scrollTop = box.scrollHeight;
                },
                onToken: (delta) => {
                    if (!streamedText) {
                        live.statusPill.classList.add('hidden');
                    }
                    streamedText += delta;
                    renderMarkdownSafe(live.body, streamedText);
                    live.body.appendChild(live.cursor);
                    box.scrollTop = box.scrollHeight;
                },
            }
        );

        live.statusPill.remove();
        live.cursor.remove();
        live.msgWrap.classList.remove('msg-streaming');

        const res = finalData || { risposta: streamedText };
        live.timeEl.textContent = new Date().toISOString().slice(0, 16).replace('T', ' ');
        renderMarkdownSafe(live.body, res.risposta || streamedText || 'Nessuna risposta generata.');

        if (res.allegato_letto) {
            live.msgWrap.insertBefore(
                el('div', { className: 'msg-att-row' }, el('span', { className: 'badge role-badge', textContent: `📎 Allegato letto: ${res.allegato_letto}` })),
                live.body
            );
        }
        appendCitazioniRow(live.msgWrap, res.citazioni || []);
        appendHitlBox(live.msgWrap, res.azione_proposta || null);
        appendConfigPropostaBox(live.msgWrap, res.config_proposta || null);
        appendMetaRow(live.msgWrap, {
            modalita: res.modalita || modalita,
            agenti: res.agenti_coinvolti || [],
            iterazioniPeer: res.iterazioni_peer || 0,
            crmUsato: Boolean(res.contesto_crm_usato),
            latencyMs: res.latency_ms ?? null,
        });
        box.scrollTop = box.scrollHeight;
    } catch (e) {
        live.msgWrap.remove();
        if (handleAdminError(e)) return;
        renderSingoloMessaggioChat(box, {
            ruolo: 'assistant',
            testo: `⚠️ Operazione interrotta: ${e.message}`,
        });
    } finally {
        if (input) {
            input.disabled = false;
            input.focus();
        }
        if (fileInput) {
            fileInput.disabled = false;
        }
        if (btn) {
            btn.disabled = false;
            btn.textContent = 'Invia';
        }
    }
}
