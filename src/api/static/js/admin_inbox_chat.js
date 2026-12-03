import { apiFetch } from './api.js';
import { haTool } from './capabilities_ui.js';
import { handleAdminError } from './admin_state.js';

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

export async function inviaChatInterna(testoOverride = null) {
    const input = document.getElementById('chat_input');
    const domanda = (testoOverride || input.value).trim();
    if (!domanda) return;
    if (!testoOverride) input.value = '';

    const box = document.getElementById('chat_box');
    const uDiv = document.createElement('div'); uDiv.className = 'msg msg-user'; uDiv.textContent = domanda;
    const aDiv = document.createElement('div'); aDiv.className = 'msg msg-ai'; aDiv.textContent = 'Elaborazione in corso...';
    box.append(uDiv, aDiv);
    box.scrollTop = box.scrollHeight;

    try {
        const res = await apiFetch('/api/v1/amministrazione/chat', {
            method: 'POST',
            body: JSON.stringify({ domanda })
        }, true);
        aDiv.textContent = res.risposta;
    } catch (e) {
        if (handleAdminError(e)) {
            aDiv.remove();
            return;
        }
        aDiv.textContent = `Errore: ${e.message}`;
    }
    box.scrollTop = box.scrollHeight;
}