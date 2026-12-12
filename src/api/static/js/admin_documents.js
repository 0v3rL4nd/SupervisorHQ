/**
 * Company documents archive (docs/) and RBAC Knowledge Base indexing module.
 */

import { apiDownload, apiFetch, indicizzaKnowledgeBase } from './api.js';
import { renderEmptyRow, renderErrorRow } from './dom.js';
import { haTool } from './session.js';
import { adminState, handleAdminError } from './admin_state.js';

export function renderDocumenti() {
    const tbody = document.getElementById('tbody_documenti');
    if (!tbody) return;
    const q = (document.getElementById('filtro_documenti')?.value || '').trim().toLowerCase();
    tbody.replaceChildren();

    const filtrati = adminState.documenti.filter(d => (d.nome || '').toLowerCase().includes(q));
    if (!filtrati.length) {
        renderEmptyRow(tbody, 4, "Nessun documento trovato nell'archivio aziendale.");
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
                await apiDownload(
                    `/api/v1/amministrazione/documenti/${encodeURIComponent(d.nome)}/download`,
                    d.nome,
                    true
                );
            } catch (err) {
                if (handleAdminError(err)) return;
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
        renderErrorRow(tbody, 4, `Errore caricamento documenti: ${err.message}`);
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
        await apiFetch(
            '/api/v1/amministrazione/documenti/upload',
            { method: 'POST', body: formData },
            true
        );
        input.value = '';
        if (selLivello) selLivello.value = 'INTERNO';
        if (selReparto) selReparto.value = 'Tutti';
        await caricaDocumenti();
    } catch (err) {
        if (handleAdminError(err)) return;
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
