/**
 * Inline edit and AI regeneration form builders for Meeting Minutes HITL actions.
 */

import { apiFetch } from './api.js';
import { handleAdminError } from './admin_state.js';

export function costruisciFormRigeneraAI(container, azione, onReload) {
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
            await onReload();
        } catch (err) {
            if (handleAdminError(err)) return;
            alert(`Errore rigenerazione AI: ${err.message}`);
            btn.disabled = false;
            btn.textContent = '✨ Rigenera Azione';
        }
    };

    container.append(lbl, txt, btn);
}

export function costruisciFormModificaInline(container, azione, onReload) {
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
                },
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
            },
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
            },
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
            },
        });
    } else {
        const inDesc = creaCampo('Descrizione', azione.descrizione);
        raccogli = () => ({
            descrizione: inDesc.value.trim(),
            payload: { ...p, descrizione: inDesc.value.trim() },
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
                body: JSON.stringify(body),
            }, true);
            await onReload();
        } catch (err) {
            if (handleAdminError(err)) return;
            alert(`Errore salvataggio modifiche: ${err.message}`);
        }
    };
    container.appendChild(btnSave);
}
