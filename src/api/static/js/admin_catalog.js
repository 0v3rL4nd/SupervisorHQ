/**
 * Commercial solutions catalog admin CRUD module.
 */

import { apiFetch } from './api.js';
import { renderEmptyRow, renderErrorRow } from './dom.js';
import { haTool } from './session.js';
import { handleAdminError } from './admin_state.js';

export async function caricaCatalogoAdmin() {
    const tbody = document.getElementById('tbody_catalogo');
    if (!tbody) return;
    tbody.replaceChildren();
    try {
        const res = await apiFetch('/api/v1/soluzioni');
        const lista = res.dati || [];

        if (!lista.length) {
            renderEmptyRow(tbody, 3, 'Nessuna soluzione a catalogo.');
            return;
        }

        lista.forEach(s => {
            const tr = document.createElement('tr');
            const td1 = document.createElement('td');
            td1.textContent = `${s.icona ? `${s.icona} · ` : ''}${s.titolo}`;
            const td2 = document.createElement('td');
            td2.textContent = s.prezzo;
            const td3 = document.createElement('td');

            if (haTool('elimina_record')) {
                const del = document.createElement('button');
                del.className = 'btn btn-danger btn-sm';
                del.textContent = 'Elimina';
                del.onclick = async () => {
                    try {
                        await apiFetch(`/api/v1/amministrazione/soluzioni/${s.id}`, { method: 'DELETE' }, true);
                        await caricaCatalogoAdmin();
                    } catch (err) {
                        if (handleAdminError(err)) return;
                        alert(`Errore eliminazione soluzione: ${err.message}`);
                    }
                };
                td3.appendChild(del);
            } else {
                td3.textContent = 'Sola lettura';
                td3.className = 'text-muted';
            }

            tr.append(td1, td2, td3);
            tbody.appendChild(tr);
        });
    } catch (e) {
        renderErrorRow(tbody, 3, `Errore caricamento catalogo: ${e.message}`);
    }
}

export async function creaSoluzioneAdmin() {
    const body = {
        titolo: document.getElementById('sol_titolo').value.trim(),
        prezzo: document.getElementById('sol_prezzo').value.trim(),
        icona: document.getElementById('sol_icona').value.trim() || 'CORE',
        descrizione: document.getElementById('sol_desc').value.trim(),
        prompt_precompilato: document.getElementById('sol_prompt').value.trim(),
    };
    if (!body.titolo || !body.prezzo) return alert('Titolo e prezzo obbligatori.');
    try {
        await apiFetch('/api/v1/amministrazione/soluzioni', {
            method: 'POST',
            body: JSON.stringify(body),
        }, true);
        ['sol_titolo', 'sol_prezzo', 'sol_desc', 'sol_prompt'].forEach(id => {
            const el = document.getElementById(id);
            if (el) el.value = '';
        });
        await caricaCatalogoAdmin();
    } catch (err) {
        if (handleAdminError(err)) return;
        alert(`Errore creazione soluzione: ${err.message}`);
    }
}
