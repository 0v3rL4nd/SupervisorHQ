import { apiFetch, apiFetchStream } from './api.js';
import { el, renderMarkdownSafe, renderMessage, showToast } from './dom.js';

const CLIENT_CHAT_SESSION_ID = 'default';
const CLIENT_EMAIL_STORAGE_KEY = 'shq_client_email';
let catalogRequestId = 0;
let clientChatMode = 'auto';
let verifiedPortalEmail = null;
let pendingOtpEmail = null;

function aggiornaStatoOtpUI() {
    const badge = document.getElementById('portal_otp_badge');
    const btnLogout = document.getElementById('btn_logout_portal_otp');
    const otpBox = document.getElementById('portal_otp_box');
    const lookupEl = document.getElementById('client_lookup_email');
    const currentEmail = (lookupEl?.value || '').trim().toLowerCase();
    const isMatch = Boolean(verifiedPortalEmail) && (!currentEmail || currentEmail === verifiedPortalEmail);

    if (badge) {
        if (isMatch) {
            badge.className = 'badge badge-ok';
            badge.textContent = `✓ Verificata: ${verifiedPortalEmail}`;
        } else {
            badge.className = 'badge badge-warn';
            badge.textContent = '🔒 Email non verificata';
        }
    }
    if (btnLogout) {
        btnLogout.classList.toggle('hidden', !verifiedPortalEmail);
    }
    if (otpBox && isMatch) {
        otpBox.classList.add('hidden');
    }
}

async function ripristinaSessionePortaleOtp() {
    try {
        const res = await apiFetch('/api/v1/portale/auth/session');
        if (res.verified && res.email) {
            verifiedPortalEmail = String(res.email).toLowerCase();
            sincronizzaEmailCampi(verifiedPortalEmail);
            aggiornaStatoOtpUI();
            await Promise.allSettled([
                cercaTicketCliente(verifiedPortalEmail, { silent: true }),
                caricaStoricoChatCliente(),
            ]);
        } else {
            verifiedPortalEmail = null;
            aggiornaStatoOtpUI();
        }
    } catch {
        verifiedPortalEmail = null;
        aggiornaStatoOtpUI();
    }
}

async function richiediOtpPortale(emailOverride = null) {
    const lookupEl = document.getElementById('client_lookup_email');
    const chatEmailEl = document.getElementById('client_chat_email');
    const btn = document.getElementById('btn_request_portal_otp');
    const otpBox = document.getElementById('portal_otp_box');
    const otpHint = document.getElementById('portal_otp_hint');
    const otpInput = document.getElementById('portal_otp_code');

    const email = (emailOverride || lookupEl?.value || chatEmailEl?.value || '').trim().toLowerCase();
    if (!email || !email.includes('@')) {
        showToast('Inserisci prima un indirizzo email valido.', 'warn');
        lookupEl?.focus();
        return;
    }
    sincronizzaEmailCampi(email, { forceLookup: true });
    pendingOtpEmail = email;

    if (btn) {
        btn.disabled = true;
        btn.textContent = 'Invio...';
    }
    try {
        const res = await apiFetch('/api/v1/portale/auth/request-otp', {
            method: 'POST',
            body: JSON.stringify({ email }),
        });
        if (otpBox) otpBox.classList.remove('hidden');
        if (otpHint) {
            otpHint.textContent = res.dev_otp
                ? `Codice OTP (ambiente locale): ${res.dev_otp} — inseriscilo sotto per verificare l'email.`
                : `Abbiamo inviato un codice OTP a 6 cifre a ${email}. Inseriscilo sotto entro 10 minuti.`;
        }
        if (otpInput) {
            otpInput.value = res.dev_otp || '';
            otpInput.focus();
        }
        showToast(res.dev_otp ? `OTP generato: ${res.dev_otp}` : `Codice OTP inviato a ${email}`, 'ok');
    } catch (err) {
        showToast(`Errore invio OTP: ${err.message}`, 'err');
    } finally {
        if (btn) {
            btn.disabled = false;
            btn.textContent = 'Invia OTP';
        }
    }
}

async function verificaOtpPortale() {
    const lookupEl = document.getElementById('client_lookup_email');
    const chatEmailEl = document.getElementById('client_chat_email');
    const otpInput = document.getElementById('portal_otp_code');
    const btn = document.getElementById('btn_verify_portal_otp');

    const email = (lookupEl?.value || pendingOtpEmail || chatEmailEl?.value || '').trim().toLowerCase();
    const code = (otpInput?.value || '').replace(/[\s-]+/g, '');
    if (!email || !code) {
        showToast('Inserisci email e codice OTP a 6 cifre.', 'warn');
        return;
    }

    if (btn) {
        btn.disabled = true;
        btn.textContent = 'Verifica...';
    }
    try {
        const res = await apiFetch('/api/v1/portale/auth/verify-otp', {
            method: 'POST',
            body: JSON.stringify({ email, code }),
        });
        verifiedPortalEmail = res.email || email;
        pendingOtpEmail = null;
        if (otpInput) otpInput.value = '';
        sincronizzaEmailCampi(verifiedPortalEmail, { forceLookup: true, forceChat: true });
        aggiornaStatoOtpUI();
        showToast(`Email ${verifiedPortalEmail} verificata con successo!`, 'ok');
        await Promise.allSettled([
            cercaTicketCliente(verifiedPortalEmail, { silent: true }),
            caricaStoricoChatCliente(),
        ]);
    } catch (err) {
        showToast(`Verifica OTP fallita: ${err.message}`, 'err');
    } finally {
        if (btn) {
            btn.disabled = false;
            btn.textContent = 'Conferma OTP';
        }
    }
}

async function disconnettiSessionePortaleOtp() {
    try {
        await apiFetch('/api/v1/portale/auth/logout', { method: 'POST' });
    } catch {
        // Ignore
    }
    verifiedPortalEmail = null;
    aggiornaStatoOtpUI();
    const container = document.getElementById('client_tickets_list');
    const kpiRow = document.getElementById('client_tickets_kpi');
    kpiRow?.classList.add('hidden');
    if (container) {
        renderMessage(container, 'Sessione email chiusa. Verifica una nuova email tramite OTP.');
    }
    showToast('Sessione portale clienti chiusa.', 'info');
}

function impostaModalitaChatCliente(mode) {
    if (!['auto', 'colloquiale', 'operativa'].includes(mode)) return;
    clientChatMode = mode;
    document.querySelectorAll('#client_chat_mode .mode-btn').forEach((btn) => {
        btn.classList.toggle('active', btn.dataset.mode === mode);
    });
}

function salvaEmailCliente(email) {
    const clean = (email || '').trim();
    if (!clean) return;
    try {
        sessionStorage.setItem(CLIENT_EMAIL_STORAGE_KEY, clean);
    } catch {
        // Ignore storage quota / privacy mode restrictions
    }
}

function sincronizzaEmailCampi(email, { forceLookup = false, forceChat = false } = {}) {
    const clean = (email || '').trim();
    if (!clean) return;
    salvaEmailCliente(clean);
    const chatEmail = document.getElementById('client_chat_email');
    const lookupEmail = document.getElementById('client_lookup_email');
    if (chatEmail && (forceChat || !chatEmail.value.trim())) chatEmail.value = clean;
    if (lookupEmail && (forceLookup || !lookupEmail.value.trim())) lookupEmail.value = clean;
}

function renderMessaggioBenvenutoChat(box) {
    if (!box) return;
    box.replaceChildren();
    renderMessaggioChatCliente(box, {
        ruolo: 'assistant',
        testo:
            'Ciao! Sono l\'Assistente AI di **SupervisorHQ**.\n' +
            'Inserisci la tua email aziendale per chiacchierare liberamente in modalità *Colloquiale*, fare domande sul catalogo, allegare un documento o uno screenshot, oppure avviare una pratica operativa (preventivo, supporto tecnico, demo).',
    });
}

function aggiornaChipAllegatoCliente() {
    const fileEl = document.getElementById('client_chat_file');
    const chipBar = document.getElementById('client_chat_file_chip');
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
            aggiornaChipAllegatoCliente();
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

export async function caricaCatalogoClienti() {
    const grid = document.getElementById('grid_soluzioni_client');
    if (!grid) return;

    const reqId = ++catalogRequestId;
    renderMessage(grid, 'Caricamento catalogo...', 'text-muted');

    try {
        const res = await apiFetch('/api/v1/soluzioni');
        if (reqId !== catalogRequestId) return;

        const lista = res.dati || [];
        grid.replaceChildren();

        if (!lista.length) {
            renderMessage(grid, 'Nessuna soluzione disponibile al momento.');
            return;
        }

        lista.forEach((s) => {
            const card = el(
                'div',
                { className: 'solution-card' },
                el(
                    'div',
                    { className: 'solution-top' },
                    el('span', { className: 'solution-icon', textContent: s.icona || '🚀' }),
                    el('span', { className: 'badge role-badge', textContent: s.prezzo || 'Su misura' })
                ),
                el('h3', { textContent: s.titolo }),
                el('p', { className: 'text-muted small-text', textContent: s.descrizione }),
                el('button', {
                    type: 'button',
                    className: 'btn btn-sm btn-primary',
                    textContent: 'Richiedi questa soluzione',
                    onClick: () => {
                        precompilaRichiestaCliente(
                            s.prompt_precompilato || `Vorrei informazioni su: ${s.titolo}`
                        );
                    },
                })
            );
            grid.appendChild(card);
        });
    } catch (err) {
        if (reqId !== catalogRequestId) return;
        renderMessage(grid, `Errore caricamento catalogo: ${err.message}`, 'text-err');
    }
}

export function precompilaRichiestaCliente(testo) {
    const inputEl = document.getElementById('client_chat_input');
    const emailEl = document.getElementById('client_chat_email');
    const card = document.getElementById('client_chat_card');

    if (inputEl) {
        inputEl.value = testo;
    }

    if (card) {
        card.scrollIntoView({ behavior: 'smooth', block: 'center' });
        card.classList.remove('card-pulse');
        void card.offsetWidth;
        card.classList.add('card-pulse');
    }

    if (emailEl && !emailEl.value.trim()) {
        emailEl.focus();
        showToast('Richiesta precompilata! Inserisci la tua email per inviarla.', 'info');
    } else if (inputEl) {
        inputEl.focus();
        const len = inputEl.value.length;
        inputEl.setSelectionRange(len, len);
        showToast('Richiesta precompilata nella chat AI.', 'ok');
    }
}

function appendClientHitlNote(wrap, azioneProposta, azioniDocumento = null) {
    const lista = Array.isArray(azioniDocumento) && azioniDocumento.length
        ? azioniDocumento
        : (azioneProposta && azioneProposta.tipo ? [azioneProposta] : []);
    if (!lista.length) return;

    lista.forEach((act) => {
        if (!act || !act.tipo) return;
        const autoExec = Boolean(act.eseguita_automaticamente || act.stato === 'ESEGUITA');
        const rischioLiv = act.rischio?.livello || '';
        const badgeText = autoExec
            ? `✅ ${act.tipo} eseguita automaticamente${act.codice_riferimento ? ` (${act.codice_riferimento})` : ''}`
            : `⏳ ${act.tipo} in verifica dal team (HITL #${act.azione_id || '-'}${rischioLiv ? ` · Rischio ${rischioLiv}` : ''})`;

        const verifiche = Array.isArray(act.verifiche) ? act.verifiche.filter(Boolean) : [];
        const box = el(
            'div',
            { className: `msg-hitl-box ${autoExec ? 'msg-hitl-ok' : ''}`.trim() },
            el('span', {
                className: `badge ${autoExec ? 'badge-ok' : 'badge-warn'}`,
                textContent: badgeText,
            }),
            el('p', {
                className: 'msg-hitl-desc text-muted',
                textContent: act.esito || act.descrizione || '',
            })
        );
        if (verifiche.length) {
            box.appendChild(
                el('div', {
                    className: 'small-text text-muted',
                    textContent: `🛡️ Verifiche: ${verifiche.join(' · ')}`,
                })
            );
        }
        wrap.appendChild(box);
    });
}

/* --- CHAT MULTI-MODALE CLIENTI (STREAMING + COLLOQUIALE) --- */
function renderMessaggioChatCliente(
    box,
    { ruolo, testo, allegato = null, azioneProposta = null, modalita = null, timestamp = '' }
) {
    const isUser = ruolo === 'user';
    const wrap = el('div', { className: `msg ${isUser ? 'msg-user' : 'msg-ai'}` });

    const head = el(
        'div',
        { className: 'msg-head' },
        el('strong', { className: 'small-text', textContent: isUser ? 'Tu' : 'Assistente SupervisorHQ' }),
        el('span', {
            className: 'small-text text-muted',
            textContent: timestamp ? timestamp.slice(0, 16).replace('T', ' ') : '',
        })
    );
    wrap.appendChild(head);

    if (allegato) {
        wrap.appendChild(
            el('div', { className: 'msg-att-row' }, el('span', { className: 'badge role-badge', textContent: `📎 ${allegato}` }))
        );
    }

    const body = el('div', { className: isUser ? 'msg-body' : 'msg-body msg-markdown' });
    if (isUser) {
        body.textContent = testo || '';
    } else {
        renderMarkdownSafe(body, testo || '');
    }
    wrap.appendChild(body);

    if (!isUser) {
        appendClientHitlNote(wrap, azioneProposta);
        if (modalita) {
            wrap.appendChild(
                el(
                    'div',
                    { className: 'msg-meta-row' },
                    el('span', {
                        className: `badge ${modalita === 'colloquiale' ? 'badge-ok' : 'role-badge'}`,
                        textContent: modalita === 'colloquiale' ? '💬 Colloquiale' : '🤖 Operativa',
                    })
                )
            );
        }
    }

    box.appendChild(wrap);
    box.scrollTop = box.scrollHeight;
    return wrap;
}

function creaBollaStreamingCliente(box) {
    const statusPill = el('div', { className: 'msg-status-pill', textContent: '⏳ Elaborazione richiesta...' });
    const body = el('div', { className: 'msg-body msg-markdown' });
    const cursor = el('span', { className: 'stream-cursor', ariaHidden: 'true' });
    const timeEl = el('span', { className: 'small-text text-muted', textContent: '' });

    const wrap = el(
        'div',
        { className: 'msg msg-ai msg-streaming' },
        el(
            'div',
            { className: 'msg-head' },
            el('strong', { className: 'small-text', textContent: 'Assistente SupervisorHQ' }),
            timeEl
        ),
        statusPill,
        body
    );

    box.appendChild(wrap);
    box.scrollTop = box.scrollHeight;
    return { wrap, statusPill, body, cursor, timeEl };
}

export async function caricaStoricoChatCliente() {
    const emailEl = document.getElementById('client_chat_email');
    const box = document.getElementById('client_chat_box');
    const email = (emailEl?.value || '').trim();
    if (!box || !email || !email.includes('@')) return;

    sincronizzaEmailCampi(email, { forceLookup: true });
    pendingOtpEmail = email;
    if (!verifiedPortalEmail || verifiedPortalEmail !== email.toLowerCase()) {
        return;
    }

    try {
        const res = await apiFetch(
            `/api/v1/portale/chat/storico?email=${encodeURIComponent(email)}&session_id=${encodeURIComponent(CLIENT_CHAT_SESSION_ID)}`
        );
        const lista = res.dati || [];
        if (!lista.length) {
            renderMessaggioBenvenutoChat(box);
            return;
        }
        box.replaceChildren();
        lista.forEach((m) => {
            renderMessaggioChatCliente(box, {
                ruolo: m.ruolo_msg,
                testo: m.contenuto,
                allegato: m.allegato_nome || null,
                azioneProposta: m.azione_proposta || null,
                timestamp: m.created_at || '',
            });
        });
    } catch (err) {
        renderMessage(box, `Errore caricamento storico chat: ${err.message}`, 'text-err small-text');
    }
}

export async function inviaChatCliente() {
    const emailEl = document.getElementById('client_chat_email');
    const inputEl = document.getElementById('client_chat_input');
    const fileEl = document.getElementById('client_chat_file');
    const btn = document.getElementById('btn_send_client_chat');
    const box = document.getElementById('client_chat_box');
    if (!box) return;

    const email = (emailEl?.value || '').trim();
    const domanda = (inputEl?.value || '').trim();
    const fileAllegato = fileEl?.files?.length ? fileEl.files[0] : null;

    if (!email || !email.includes('@')) {
        showToast('Inserisci un indirizzo email valido prima di inviare.', 'warn');
        emailEl?.focus();
        return;
    }
    if (!domanda && !fileAllegato) {
        showToast('Scrivi una domanda o allega un file/immagine.', 'warn');
        inputEl?.focus();
        return;
    }

    sincronizzaEmailCampi(email, { forceLookup: true });
    pendingOtpEmail = email;

    const emptyMsg = box.querySelector('.table-empty');
    if (emptyMsg) emptyMsg.remove();

    if (inputEl) {
        inputEl.value = '';
        inputEl.disabled = true;
    }
    if (fileEl) {
        fileEl.value = '';
        fileEl.disabled = true;
    }
    aggiornaChipAllegatoCliente();

    if (btn) {
        btn.disabled = true;
        btn.textContent = 'Streaming...';
    }

    const nowStr = new Date().toISOString().slice(0, 16).replace('T', ' ');
    renderMessaggioChatCliente(box, {
        ruolo: 'user',
        testo: domanda || `Analisi allegato: ${fileAllegato.name}`,
        allegato: fileAllegato ? fileAllegato.name : null,
        timestamp: nowStr,
    });

    const live = creaBollaStreamingCliente(box);
    let streamedText = '';

    try {
        const formData = new FormData();
        formData.append('email', email);
        formData.append('domanda', domanda);
        formData.append('session_id', CLIENT_CHAT_SESSION_ID);
        formData.append('modalita', clientChatMode);
        if (fileAllegato) {
            formData.append('file', fileAllegato);
        }

        const finalData = await apiFetchStream(
            '/api/v1/portale/chat/stream',
            { method: 'POST', body: formData },
            false,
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
        live.wrap.classList.remove('msg-streaming');

        const res = finalData || { risposta: streamedText };
        live.timeEl.textContent = new Date().toISOString().slice(0, 16).replace('T', ' ');
        renderMarkdownSafe(live.body, res.risposta || streamedText || 'Richiesta elaborata.');

        appendClientHitlNote(live.wrap, res.azione_proposta || null, res.azioni_documento || null);
        if (res.modalita) {
            live.wrap.appendChild(
                el(
                    'div',
                    { className: 'msg-meta-row' },
                    el('span', {
                        className: `badge ${res.modalita === 'colloquiale' ? 'badge-ok' : 'role-badge'}`,
                        textContent: res.modalita === 'colloquiale' ? '💬 Colloquiale' : '🤖 Operativa',
                    })
                )
            );
        }

        const azioniRes = Array.isArray(res.azioni_documento) && res.azioni_documento.length
            ? res.azioni_documento
            : (res.azione_proposta?.tipo ? [res.azione_proposta] : []);
        if (azioniRes.length) {
            const nAuto = azioniRes.filter((a) => a.eseguita_automaticamente || a.stato === 'ESEGUITA').length;
            const nHitl = azioniRes.length - nAuto;
            if (nAuto && nHitl) {
                showToast(`${nAuto} azione/i eseguita/e e ${nHitl} inviata/e in verifica HITL.`, 'ok');
            } else if (nAuto) {
                showToast(`Richiesta svolta automaticamente (${azioniRes[0].codice_riferimento || azioniRes[0].tipo})!`, 'ok');
            } else {
                showToast(`Pratica ${azioniRes[0].tipo} inoltrata al team per verifica HITL!`, 'info');
            }
            cercaTicketCliente(email, { silent: true });
        }
        box.scrollTop = box.scrollHeight;
    } catch (err) {
        live.wrap.remove();
        renderMessaggioChatCliente(box, {
            ruolo: 'assistant',
            testo: `⚠️ ${err.message}`,
        });
    } finally {
        if (inputEl) {
            inputEl.disabled = false;
            inputEl.focus();
        }
        if (fileEl) {
            fileEl.disabled = false;
        }
        if (btn) {
            btn.disabled = false;
            btn.textContent = 'Invia';
        }
    }
}

export async function cercaTicketCliente(emailOverride = null, { silent = false } = {}) {
    const input = document.getElementById('client_lookup_email');
    const container = document.getElementById('client_tickets_list');
    const kpiRow = document.getElementById('client_tickets_kpi');
    if (!container) return;

    const email = (emailOverride || input?.value || '').trim();
    if (!email || !email.includes('@')) {
        if (!silent) {
            showToast('Inserisci un indirizzo email valido per cercare i ticket.', 'warn');
            input?.focus();
        }
        return;
    }

    sincronizzaEmailCampi(email, { forceLookup: true });
    pendingOtpEmail = email;
    if (!verifiedPortalEmail || verifiedPortalEmail !== email.toLowerCase()) {
        if (!silent) {
            showToast('Per proteggere i tuoi dati, verifica prima la tua email con un codice OTP.', 'info');
            await richiediOtpPortale(email);
        }
        return;
    }
    renderMessage(container, 'Ricerca ticket in corso...', 'text-muted small-text');
    kpiRow?.classList.add('hidden');

    try {
        const res = await apiFetch(`/api/v1/portale/ticket?email=${encodeURIComponent(email)}`);
        const lista = res.dati || [];
        container.replaceChildren();

        if (!lista.length) {
            renderMessage(container, 'Nessun ticket trovato per questa email.');
            return;
        }

        const nAperti = lista.filter((t) => (t.stato || '').toUpperCase() === 'APERTO').length;
        const nLav = lista.filter((t) => (t.stato || '').toUpperCase() === 'IN_LAVORAZIONE').length;
        const nChiusi = lista.filter((t) => (t.stato || '').toUpperCase() === 'CHIUSO').length;
        if (kpiRow) {
            kpiRow.replaceChildren(
                el('div', { className: 'client-kpi-pill' }, el('strong', { className: 'text-err', textContent: nAperti }), el('span', { textContent: 'Aperti' })),
                el('div', { className: 'client-kpi-pill' }, el('strong', { className: 'text-warn', textContent: nLav }), el('span', { textContent: 'In lavorazione' })),
                el('div', { className: 'client-kpi-pill' }, el('strong', { className: 'text-ok', textContent: nChiusi }), el('span', { textContent: 'Risolti' }))
            );
            kpiRow.classList.remove('hidden');
        }

        lista.forEach((t) => {
            const stato = (t.stato || 'APERTO').toUpperCase();
            const cls = stato === 'CHIUSO' ? 'badge-ok' : (stato === 'IN_LAVORAZIONE' ? 'badge-warn' : 'badge-err');

            const s1 = stato === 'APERTO' ? 'active' : 'done';
            const s2 = stato === 'IN_LAVORAZIONE' ? 'active' : (stato === 'CHIUSO' ? 'done' : '');
            const s3 = stato === 'CHIUSO' ? 'done' : '';

            const item = el(
                'div',
                { className: 'client-ticket-item' },
                el(
                    'div',
                    { className: 'bento-top' },
                    el('strong', { textContent: t.codice_ticket || 'TICKET' }),
                    el('span', { className: `badge ${cls}`, textContent: stato.replace('_', ' ') })
                ),
                el('p', { className: 'small-text', textContent: t.problema || '-' }),
                el(
                    'div',
                    { className: 'ticket-stepper' },
                    el('div', { className: `step-item ${s1}`.trim(), textContent: '1. Ricevuto' }),
                    el('div', { className: `step-item ${s2}`.trim(), textContent: '2. In Lavorazione' }),
                    el('div', { className: `step-item ${s3}`.trim(), textContent: '3. Risolto' })
                ),
                el('span', {
                    className: 'text-muted small-text',
                    textContent: `Priorità: ${t.priorita || 'MEDIA'} · ${t.data_creazione || ''}`,
                })
            );
            container.appendChild(item);
        });
    } catch (err) {
        if (String(err.message || '').toLowerCase().includes('otp')) {
            verifiedPortalEmail = null;
            aggiornaStatoOtpUI();
        }
        renderMessage(container, `Errore ricerca ticket: ${err.message}`, 'text-err small-text');
    }
}

export function inizializzaEventiClient() {
    const chatBox = document.getElementById('client_chat_box');
    renderMessaggioBenvenutoChat(chatBox);

    try {
        const savedEmail = sessionStorage.getItem(CLIENT_EMAIL_STORAGE_KEY);
        if (savedEmail) {
            sincronizzaEmailCampi(savedEmail);
        }
    } catch {
        // Ignore storage restrictions
    }

    document.querySelectorAll('#client_chat_mode .mode-btn').forEach((btn) => {
        btn.addEventListener('click', () => {
            impostaModalitaChatCliente(btn.dataset.mode || 'auto');
        });
    });

    document.querySelectorAll('.quick-action-btn').forEach((btn) => {
        btn.addEventListener('click', () => {
            precompilaRichiestaCliente(btn.dataset.quick || '');
        });
    });

    document.getElementById('btn_pulisci_client_chat')?.addEventListener('click', () => {
        const inputEl = document.getElementById('client_chat_input');
        const fileEl = document.getElementById('client_chat_file');
        if (inputEl) inputEl.value = '';
        if (fileEl) fileEl.value = '';
        aggiornaChipAllegatoCliente();
        renderMessaggioBenvenutoChat(chatBox);
        showToast('Finestra chat pulita.', 'info');
    });

    document.getElementById('client_chat_file')?.addEventListener('change', () => {
        aggiornaChipAllegatoCliente();
        const file = document.getElementById('client_chat_file')?.files?.[0];
        if (file) {
            showToast(`Allegato pronto: ${file.name}`, 'info');
        }
    });

    document.getElementById('btn_cerca_ticket_cliente')?.addEventListener('click', () => {
        cercaTicketCliente();
    });

    document.getElementById('btn_request_portal_otp')?.addEventListener('click', () => {
        richiediOtpPortale();
    });

    document.getElementById('btn_verify_portal_otp')?.addEventListener('click', () => {
        verificaOtpPortale();
    });

    document.getElementById('portal_otp_code')?.addEventListener('keydown', (e) => {
        if (e.key === 'Enter') {
            e.preventDefault();
            verificaOtpPortale();
        }
    });

    document.getElementById('btn_logout_portal_otp')?.addEventListener('click', () => {
        disconnettiSessionePortaleOtp();
    });

    document.getElementById('client_lookup_email')?.addEventListener('input', () => {
        aggiornaStatoOtpUI();
    });

    document.getElementById('client_lookup_email')?.addEventListener('keydown', (e) => {
        if (e.key === 'Enter') {
            e.preventDefault();
            cercaTicketCliente();
        }
    });

    ripristinaSessionePortaleOtp();

    document.getElementById('client_chat_email')?.addEventListener('change', () => {
        caricaStoricoChatCliente();
    });

    document.getElementById('btn_send_client_chat')?.addEventListener('click', () => {
        inviaChatCliente();
    });

    document.getElementById('client_chat_input')?.addEventListener('keydown', (e) => {
        if (e.key === 'Enter' && !e.shiftKey) {
            e.preventDefault();
            inviaChatCliente();
        }
    });
}
