/**
 * Admin in-memory domain state, KPI & Balance updates, capability module checks, and error handling.
 */

import { el } from './dom.js';
import { haModulo, notifySessionExpired } from './session.js';

export const adminState = {
    ticket: [],
    fatture: [],
    bilancio: null,
    verbali: [],
    documenti: [],
};

export function pulisciStatoAdminInMemoria() {
    adminState.ticket = [];
    adminState.fatture = [];
    adminState.bilancio = null;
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

export function formatEuro(val, { signed = false } = {}) {
    const num = Number(val || 0);
    const absStr = Math.abs(num).toLocaleString('it-IT', {
        minimumFractionDigits: 2,
        maximumFractionDigits: 2,
    });
    if (signed) {
        if (num > 0) return `+ € ${absStr}`;
        if (num < 0) return `− € ${absStr}`;
    } else if (num < 0) {
        return `− € ${absStr}`;
    }
    return `€ ${absStr}`;
}

function calcolaBilancioLocale(fatture = []) {
    let entrateInc = 0;
    let entrateAp = 0;
    let uscitePag = 0;
    let usciteAp = 0;
    let nAttPag = 0;
    let nAttAp = 0;
    let nPasPag = 0;
    let nPasAp = 0;

    fatture.forEach((f) => {
        const imp = Number(f.importo || 0);
        const pagata = (f.stato || '').toUpperCase() === 'PAGATA';
        const dir = (f.direzione || 'ATTIVA').toUpperCase();
        const isAttiva = dir === 'ATTIVA' || dir === 'ENTRATA';

        if (isAttiva) {
            if (pagata) {
                entrateInc += imp;
                nAttPag += 1;
            } else {
                entrateAp += imp;
                nAttAp += 1;
            }
        } else if (pagata) {
            uscitePag += imp;
            nPasPag += 1;
        } else {
            usciteAp += imp;
            nPasAp += 1;
        }
    });

    const entrateTot = entrateInc + entrateAp;
    const usciteTot = uscitePag + usciteAp;
    return {
        entrate_incassate: entrateInc,
        entrate_da_incassare: entrateAp,
        entrate_totali: entrateTot,
        uscite_pagate: uscitePag,
        uscite_da_pagare: usciteAp,
        uscite_totali: usciteTot,
        saldo_cassa_netto: entrateInc - uscitePag,
        saldo_previsionale: entrateTot - usciteTot,
        tasso_incasso_pct: entrateTot > 0 ? Math.round((entrateInc / entrateTot) * 100) : 0,
        n_attive_pagate: nAttPag,
        n_attive_aperte: nAttAp,
        n_passive_pagate: nPasPag,
        n_passive_aperte: nPasAp,
    };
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

    // 2. Balance & Cash Flow (Entrate Attive vs Uscite Passive)
    const bil = adminState.bilancio || calcolaBilancioLocale(adminState.fatture);
    const saldoNetto = Number(bil.saldo_cassa_netto || 0);
    const saldoPrev = Number(bil.saldo_previsionale || 0);
    const entrateInc = Number(bil.entrate_incassate || 0);
    const entrateAp = Number(bil.entrate_da_incassare || 0);
    const uscitePag = Number(bil.uscite_pagate || 0);
    const usciteAp = Number(bil.uscite_da_pagare || 0);
    const nAperte = Number(bil.n_attive_aperte || 0) + Number(bil.n_passive_aperte || 0);
    const pctIncasso = Number(bil.tasso_incasso_pct || 0);

    // Bento KPI card
    const elSaldo = document.getElementById('kpi_totale_incassato');
    const elPct = document.getElementById('kpi_fatture_pct');
    const elBarIn = document.getElementById('bar_fatture_incasso');
    const elBarOut = document.getElementById('bar_fatture_uscite');
    const elPag = document.getElementById('kpi_fatture_pagate');
    const elRes = document.getElementById('kpi_fatture_residuo');

    if (elSaldo) {
        elSaldo.textContent = formatEuro(saldoNetto, { signed: true });
        elSaldo.className = `kpi-value ${saldoNetto >= 0 ? 'ok' : 'err'}`;
    }
    if (elPct) {
        elPct.textContent = `Incassi ${pctIncasso}%`;
        elPct.className = `badge ${saldoNetto >= 0 ? 'badge-ok' : 'badge-err'}`;
    }

    const totFlussiRealizzati = entrateInc + uscitePag;
    const pIn = totFlussiRealizzati > 0 ? Math.round((entrateInc / totFlussiRealizzati) * 100) : 0;
    const pOut = totFlussiRealizzati > 0 ? 100 - pIn : 0;
    if (elBarIn) elBarIn.style.width = `${pIn}%`;
    if (elBarOut) elBarOut.style.width = `${pOut}%`;

    if (elPag) {
        elPag.textContent = `▲ ${formatEuro(entrateInc, { signed: entrateInc > 0 })}`;
    }
    if (elRes) {
        elRes.replaceChildren(
            document.createTextNode(`▼ ${uscitePag > 0 ? '− ' : ''}${formatEuro(uscitePag)} (`),
            el('strong', { id: 'kpi_fatture_aperte', textContent: nAperte }),
            document.createTextNode(' aperte)')
        );
    }

    // Dedicated 4-card Balance section inside #tab_fatture
    const elBilIn = document.getElementById('bil_entrate_incassate');
    const elBilInAp = document.getElementById('bil_entrate_aperte');
    const elBilOut = document.getElementById('bil_uscite_pagate');
    const elBilOutAp = document.getElementById('bil_uscite_aperte');
    const elBilNet = document.getElementById('bil_saldo_netto');
    const elBilPrev = document.getElementById('bil_saldo_prev');
    const elBilPrevSub = document.getElementById('bil_prev_sub');

    if (elBilIn) elBilIn.textContent = `+ ${formatEuro(entrateInc)}`;
    if (elBilInAp) {
        elBilInAp.textContent = `Da incassare: ${formatEuro(entrateAp)} (${bil.n_attive_aperte || 0} crediti)`;
    }
    if (elBilOut) elBilOut.textContent = `− ${formatEuro(uscitePag)}`;
    if (elBilOutAp) {
        elBilOutAp.textContent = `Da pagare: ${formatEuro(usciteAp)} (${bil.n_passive_aperte || 0} debiti)`;
    }
    if (elBilNet) {
        elBilNet.textContent = formatEuro(saldoNetto, { signed: true });
        elBilNet.className = `bilancio-value ${saldoNetto >= 0 ? 'text-ok' : 'text-err'}`;
    }
    if (elBilPrev) {
        elBilPrev.textContent = formatEuro(saldoPrev, { signed: true });
        elBilPrev.className = `bilancio-value ${saldoPrev >= 0 ? 'text-ok' : 'text-err'}`;
    }
    if (elBilPrevSub) {
        elBilPrevSub.textContent = `Entrate tot. ${formatEuro(bil.entrate_totali)} − Uscite tot. ${formatEuro(bil.uscite_totali)}`;
    }

    // 3. Pending HITL Queue (Bento KPI + Sidebar Badge)
    const pendingHitl = adminState.verbali.reduce(
        (acc, v) => acc + (v.azioni || []).filter(a => ['DA_CONFERMARE', 'CONFLITTO', 'ATTENZIONE'].includes(a.stato)).length,
        0
    );
    const elHitl = document.getElementById('kpi_hitl_pending');
    if (elHitl) elHitl.textContent = pendingHitl;

    const sideBadge = document.getElementById('sidebar_hitl_badge');
    if (sideBadge) {
        sideBadge.textContent = String(pendingHitl);
        sideBadge.classList.toggle('hidden', pendingHitl <= 0);
    }
}
