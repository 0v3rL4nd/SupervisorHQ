/**
 * Admin in-memory domain state, KPI updates, capability module checks, and error handling.
 */

import { el } from './dom.js';
import { haModulo, notifySessionExpired } from './session.js';

export const adminState = {
    ticket: [],
    fatture: [],
    verbali: [],
    documenti: [],
};

export function pulisciStatoAdminInMemoria() {
    adminState.ticket = [];
    adminState.fatture = [];
    adminState.verbali = [];
    adminState.documenti = [];
}

export function isUnauthorizedError(err) {
    return err?.message === 'UNAUTHORIZED';
}

export function handleAdminError(err, fallbackFn = null) {
    if (isUnauthorizedError(err)) {
        pulisciStatoAdminInMemoria();
        notifySessionExpired();
        return true;
    }
    if (typeof fallbackFn === 'function') {
        fallbackFn(err);
    }
    return false;
}

export function isModuloAbilitato(modName) {
    return haModulo(modName);
}

export function aggiornaKPI() {
    // 1. Tickets + SVG Donut
    const aperti = adminState.ticket.filter(t => (t.stato || '').toUpperCase() === 'APERTO').length;
    const inLav = adminState.ticket.filter(t => (t.stato || '').toUpperCase() === 'IN_LAVORAZIONE').length;
    const chiusi = adminState.ticket.filter(t => (t.stato || '').toUpperCase() === 'CHIUSO').length;
    const totTk = aperti + inLav + chiusi;

    const elTk = document.getElementById('kpi_ticket_aperti');
    const elTkSub = document.getElementById('kpi_ticket_sub');
    const elTkChiusi = document.getElementById('kpi_ticket_chiusi_sub');
    if (elTk) elTk.textContent = aperti;
    if (elTkSub) elTkSub.textContent = `${inLav} in lavorazione`;
    if (elTkChiusi) elTkChiusi.textContent = `${chiusi} chiusi`;

    if (totTk > 0) {
        const pChiusi = (chiusi / totTk) * 100;
        const pLav = (inLav / totTk) * 100;
        const pAperti = (aperti / totTk) * 100;
        const cChiusi = document.getElementById('donut_tk_chiusi');
        const cLav = document.getElementById('donut_tk_lav');
        const cAperti = document.getElementById('donut_tk_aperti');
        if (cChiusi) {
            cChiusi.setAttribute('stroke-dasharray', `${pChiusi} ${100 - pChiusi}`);
            cChiusi.setAttribute('stroke-dashoffset', '0');
        }
        if (cLav) {
            cLav.setAttribute('stroke-dasharray', `${pLav} ${100 - pLav}`);
            cLav.setAttribute('stroke-dashoffset', `${-pChiusi}`);
        }
        if (cAperti) {
            cAperti.setAttribute('stroke-dasharray', `${pAperti} ${100 - pAperti}`);
            cAperti.setAttribute('stroke-dashoffset', `${-(pChiusi + pLav)}`);
        }
    }

    // 2. Invoices + Cash-flow Progress Bar
    const daPagare = adminState.fatture.filter(f => (f.stato || '').toUpperCase() !== 'PAGATA');
    const pagate = adminState.fatture.filter(f => (f.stato || '').toUpperCase() === 'PAGATA');
    const residuo = daPagare.reduce((acc, f) => acc + Number(f.importo || 0), 0);
    const incassato = pagate.reduce((acc, f) => acc + Number(f.importo || 0), 0);
    const totImporto = residuo + incassato;
    const pct = totImporto > 0 ? Math.round((incassato / totImporto) * 100) : 0;

    const elRes = document.getElementById('kpi_fatture_residuo');
    const elInc = document.getElementById('kpi_totale_incassato');
    const elPag = document.getElementById('kpi_fatture_pagate');
    const elPct = document.getElementById('kpi_fatture_pct');
    const elBar = document.getElementById('bar_fatture_incasso');
    if (elInc) elInc.textContent = `€ ${incassato.toFixed(2)}`;
    if (elPag) elPag.textContent = `${pagate.length} saldate`;
    if (elRes) {
        elRes.replaceChildren(
            document.createTextNode(`€ ${residuo.toFixed(2)} residui (`),
            el('strong', { id: 'kpi_fatture_aperte', textContent: daPagare.length }),
            document.createTextNode(')')
        );
    }
    if (elPct) elPct.textContent = `${pct}%`;
    if (elBar) elBar.style.width = `${pct}%`;

    // 3. Pending HITL Queue
    const pendingHitl = adminState.verbali.reduce(
        (acc, v) => acc + (v.azioni || []).filter(a => ['DA_CONFERMARE', 'CONFLITTO', 'ATTENZIONE'].includes(a.stato)).length,
        0
    );
    const elHitl = document.getElementById('kpi_hitl_pending');
    if (elHitl) elHitl.textContent = pendingHitl;
}