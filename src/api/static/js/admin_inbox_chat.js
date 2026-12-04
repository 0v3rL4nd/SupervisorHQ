import { apiFetch } from './api.js';
import { haTool } from './capabilities_ui.js';
import { handleAdminError } from './admin_state.js';

const CHAT_SESSION_ID = 'default';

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
                        window.dispatchEvent(new CustomEvent('shq:refresh-ops'));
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
                if (haTool('approva_invio_email')) td4.append(bOk);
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

/* --- CHAT INTERNA PERSISTENTE & COLLABORAZIONE MULTI-AGENTE --- */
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
        box.innerHTML = '';

        if (!messaggi.length) {
            const empty = document.createElement('p');
            empty.className = 'table-empty';
            empty.textContent = 'Nessun messaggio in cronologia. Fai una domanda per attivare gli agenti.';
            box.appendChild(empty);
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
        box.innerHTML = `<p class="text-err">Errore caricamento cronologia chat: ${err.message}</p>`;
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