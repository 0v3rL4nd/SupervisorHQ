/**
 * Security Mini-SIEM audit log table, live risk bars, and CSV/JSON export module.
 */

import { apiDownload, apiFetch } from './api.js';
import { renderEmptyRow, renderErrorRow } from './dom.js';
import { handleAdminError } from './admin_state.js';

export async function caricaAuditSicurezza() {
    const tbody = document.getElementById('tbody_audit_sicurezza');
    if (!tbody) return;

    try {
        const res = await apiFetch('/api/v1/amministrazione/sicurezza/audit?limite=30', {}, true);
        const kpi = res.kpi || {};
        document.getElementById('kpi_sec_totale').textContent = kpi.totale_eventi ?? 0;
        document.getElementById('kpi_sec_alto').textContent = kpi.rischio_alto ?? 0;
        document.getElementById('kpi_sec_dlp').textContent = kpi.violazioni_dlp ?? 0;

        const totSec = Number(kpi.totale_eventi ?? 0);
        const altoSec = Number(kpi.rischio_alto ?? 0);
        const dlpSec = Number(kpi.violazioni_dlp ?? 0);
        if (totSec > 0) {
            const pAlto = Math.min(100, Math.round((altoSec / totSec) * 100));
            const pDlp = Math.min(100 - pAlto, Math.round((dlpSec / totSec) * 100));
            const pOk = Math.max(0, 100 - pAlto - pDlp);
            const bA = document.getElementById('bar_siem_alto');
            const bD = document.getElementById('bar_siem_dlp');
            const bO = document.getElementById('bar_siem_ok');
            if (bA) bA.style.width = `${pAlto}%`;
            if (bD) bD.style.width = `${pDlp}%`;
            if (bO) bO.style.width = `${pOk}%`;
        }

        const lista = res.dati || [];
        tbody.replaceChildren();
        if (!lista.length) {
            renderEmptyRow(tbody, 5, 'Nessun evento di sicurezza registrato.');
            return;
        }

        lista.forEach(ev => {
            const tr = document.createElement('tr');
            const cls = ev.livello_rischio === 'ALTO' ? 'badge-err' : (ev.livello_rischio === 'MEDIO' ? 'badge-warn' : 'badge-ok');

            const tdTs = document.createElement('td');
            tdTs.className = 'nowrap';
            tdTs.textContent = ev.timestamp;

            const tdMod = document.createElement('td');
            const modBadge = document.createElement('span');
            modBadge.className = 'badge badge-warn';
            modBadge.textContent = ev.modulo || '';
            tdMod.appendChild(modBadge);

            const tdRisk = document.createElement('td');
            const riskBadge = document.createElement('span');
            riskBadge.className = `badge ${cls}`;
            riskBadge.textContent = `${ev.livello_rischio} · ${ev.azione}`;
            tdRisk.appendChild(riskBadge);

            const tdCtx = document.createElement('td');
            tdCtx.textContent = ev.contesto || ev.utente_o_mittente || '-';

            const tdDet = document.createElement('td');
            tdDet.className = 'detail-text';
            tdDet.textContent = ev.dettaglio || '';

            tr.append(tdTs, tdMod, tdRisk, tdCtx, tdDet);
            tbody.appendChild(tr);
        });
    } catch (err) {
        if (handleAdminError(err)) return;
        renderErrorRow(tbody, 5, `Errore audit log: ${err.message}`);
    }
}

export async function esportaAuditSicurezza(formato = 'csv') {
    try {
        await apiDownload(
            `/api/v1/amministrazione/sicurezza/audit/export?formato=${encodeURIComponent(formato)}`,
            `supervisorhq_audit.${formato}`,
            true
        );
    } catch (err) {
        if (handleAdminError(err)) return;
        alert(`Errore esportazione audit (${formato.toUpperCase()}): ${err.message}`);
    }
}