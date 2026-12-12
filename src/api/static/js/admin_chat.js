/**
 * Persistent internal AI chat and multi-agent collaborative orchestrator module.
 */

import { apiFetch } from './api.js';
import { renderMessage } from './dom.js';
import { handleAdminError } from './admin_state.js';

const CHAT_SESSION_ID = 'default';

function renderSingoloMessaggioChat(
    box,
    { ruolo, testo, agenti = [], iterazioniPeer = 0, crmUsato = false, latencyMs = null, timestamp = '' }
) {
    const isUser = ruolo === 'user';
    const msgWrap = document.createElement('div');
    msgWrap.className = `msg ${isUser ? 'msg-user' : 'msg-ai'}`;
    msgWrap.style.marginBottom = '12px';
    msgWrap.style.padding = '10px 14px';
    msgWrap.style.borderRadius = '10px';
    msgWrap.style.background = isUser ? 'rgba(124, 58, 237, 0.16)' : 'rgba(255, 255, 255, 0.04)';
    msgWrap.style.border = '1px solid rgba(148, 163, 184, 0.18)';

    const header = document.createElement('div');
    header.className = 'toolbar-inline';
    header.style.justifyContent = 'space-between';
    header.style.marginBottom = '6px';

    const sender = document.createElement('strong');
    sender.className = 'small-text';
    sender.textContent = isUser ? 'Tu' : 'SupervisorHQ · Orchestratore';

    const timeEl = document.createElement('span');
    timeEl.className = 'small-text text-muted';
    timeEl.textContent = timestamp ? timestamp.slice(0, 16).replace('T', ' ') : '';

    header.append(sender, timeEl);
    msgWrap.appendChild(header);

    const body = document.createElement('div');
    body.style.whiteSpace = 'pre-wrap';
    body.style.lineHeight = '1.5';
    body.textContent = testo || '';
    msgWrap.appendChild(body);

    if (!isUser && (agenti.length || iterazioniPeer > 0 || crmUsato || latencyMs !== null)) {
        const metaRow = document.createElement('div');
        metaRow.className = 'toolbar-inline';
        metaRow.style.marginTop = '8px';
        metaRow.style.flexWrap = 'wrap';
        metaRow.style.gap = '6px';

        agenti.forEach((ag) => {
            const b = document.createElement('span');
            b.className = 'badge role-badge';
            b.textContent = `🤖 ${ag}`;
            metaRow.appendChild(b);
        });

        if (iterazioniPeer > 0) {
            const bPeer = document.createElement('span');
            bPeer.className = 'badge badge-warn';
            bPeer.textContent = `🤝 ${iterazioniPeer} consulto peer`;
            metaRow.appendChild(bPeer);
        }

        if (crmUsato) {
            const bCrm = document.createElement('span');
            bCrm.className = 'badge badge-ok';
            bCrm.textContent = '📇 Contesto CRM';
            metaRow.appendChild(bCrm);
        }

        if (latencyMs !== null && latencyMs !== undefined) {
            const bLat = document.createElement('span');
            bLat.className = 'badge';
            bLat.textContent = `⚡ ${latencyMs} ms`;
            metaRow.appendChild(bLat);
        }

        msgWrap.appendChild(metaRow);
    }

    box.appendChild(msgWrap);
    box.scrollTop = box.scrollHeight;
    return msgWrap;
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
            renderMessage(box, 'Nessun messaggio in cronologia. Fai una domanda per attivare gli agenti.', 'table-empty');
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

export async function inviaChatInterna(testoOverride = null) {
    const input = document.getElementById('chat_input');
    const btn = document.getElementById('btn_send_chat');
    const box = document.getElementById('chat_box');
    if (!box) return;

    const domanda = (testoOverride ?? input?.value ?? '').trim();
    if (!domanda) return;

    const emptyMsg = box.querySelector('.table-empty');
    if (emptyMsg) emptyMsg.remove();

    if (!testoOverride && input) input.value = '';
    if (input) input.disabled = true;
    if (btn) {
        btn.disabled = true;
        btn.textContent = 'Elaborazione...';
    }

    const nowStr = new Date().toISOString().slice(0, 16).replace('T', ' ');
    renderSingoloMessaggioChat(box, {
        ruolo: 'user',
        testo: domanda,
        timestamp: nowStr,
    });

    const loadingBubble = renderSingoloMessaggioChat(box, {
        ruolo: 'assistant',
        testo: '⏳ Pianificazione task e consultazione agenti specialistici in corso...',
    });

    try {
        const res = await apiFetch(
            '/api/v1/amministrazione/collaborazione/esegui',
            {
                method: 'POST',
                body: JSON.stringify({
                    domanda,
                    session_id: CHAT_SESSION_ID,
                }),
            },
            true
        );

        loadingBubble.remove();
        renderSingoloMessaggioChat(box, {
            ruolo: 'assistant',
            testo: res.risposta || 'Nessuna risposta generata.',
            agenti: res.agenti_coinvolti || [],
            iterazioniPeer: res.iterazioni_peer || 0,
            crmUsato: Boolean(res.contesto_crm_usato),
            latencyMs: res.latency_ms,
            timestamp: new Date().toISOString().slice(0, 16).replace('T', ' '),
        });
    } catch (e) {
        loadingBubble.remove();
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
        if (btn) {
            btn.disabled = false;
            btn.textContent = 'Invia';
        }
    }
}
