import { apiFetch } from './api.js';
import { handleAdminError } from './admin_state.js';

let cacheBlackboard = [];
let cacheCrm = [];

/* --- BLACKBOARD COLLABORATIVA --- */
export function renderBlackboard() {
    const tbody = document.getElementById('tbody_blackboard');
    if (!tbody) return;
    const q = (document.getElementById('filtro_blackboard')?.value || '').trim().toLowerCase();
    tbody.innerHTML = '';

    const filtrati = cacheBlackboard.filter((t) => {
        const chainStr = (t.delegation_chain || []).join(' ').toLowerCase();
        return (
            (t.task_id || '').toLowerCase().includes(q) ||
            (t.richiedente || '').toLowerCase().includes(q) ||
            chainStr.includes(q)
        );
    });

    if (!filtrati.length) {
        tbody.innerHTML = '<tr><td colspan="6" class="table-empty">Nessun task collaborativo registrato nella Blackboard.</td></tr>';
        return;
    }

    filtrati.forEach((t) => {
        const tr = document.createElement('tr');

        const tdId = document.createElement('td');
        const strongId = document.createElement('strong');
        strongId.textContent = t.task_id;
        tdId.appendChild(strongId);

        const tdUser = document.createElement('td');
        tdUser.textContent = t.richiedente || '-';

        const tdChain = document.createElement('td');
        tdChain.className = 'toolbar-inline';
        tdChain.style.flexWrap = 'wrap';
        tdChain.style.gap = '4px';
        (t.delegation_chain || []).forEach((ag) => {
            const b = document.createElement('span');
            b.className = ag === 'SUPERVISOR' ? 'badge' : 'badge role-badge';
            b.textContent = ag;
            tdChain.appendChild(b);
        });

        const tdIter = document.createElement('td');
        const bIter = document.createElement('span');
        bIter.className = t.iterazioni > 0 ? 'badge badge-warn' : 'badge';
        bIter.textContent = `${t.iterazioni || 0} peer`;
        tdIter.appendChild(bIter);

        const tdDate = document.createElement('td');
        tdDate.textContent = (t.updated_at || '').slice(0, 16).replace('T', ' ');

        const tdAz = document.createElement('td');
        const bView = document.createElement('button');
        bView.className = 'btn btn-sm';
        bView.textContent = 'Ispeziona';
        bView.onclick = () => mostraDettaglioBlackboard(t);
        tdAz.appendChild(bView);

        tr.append(tdId, tdUser, tdChain, tdIter, tdDate, tdAz);
        tbody.appendChild(tr);
    });
}

function mostraDettaglioBlackboard(task) {
    const box = document.getElementById('bb_dettaglio_box');
    const title = document.getElementById('bb_dettaglio_titolo');
    const body = document.getElementById('bb_dettaglio_contenuto');
    if (!box || !title || !body) return;

    title.textContent = `${task.task_id} · Catena: ${(task.delegation_chain || []).join(' → ')}`;
    body.innerHTML = '';

    const contributi = task.contributi || {};
    const agenti = Object.keys(contributi);
    if (!agenti.length) {
        const p = document.createElement('p');
        p.className = 'text-muted small-text';
        p.textContent = 'Nessun contributo dettagliato salvato.';
        body.appendChild(p);
    } else {
        agenti.forEach((ag) => {
            (contributi[ag] || []).forEach((item) => {
                const card = document.createElement('div');
                card.className = 'verbale-action-item';

                const head = document.createElement('div');
                head.className = 'toolbar-inline';
                head.style.marginBottom = '6px';

                const bAg = document.createElement('span');
                bAg.className = 'badge role-badge';
                bAg.textContent = `🤖 ${ag}`;

                const bStep = document.createElement('span');
                bStep.className = 'badge';
                bStep.textContent = `Iterazione ${item.iterazione ?? 0}`;

                head.append(bAg, bStep);

                const txt = document.createElement('div');
                txt.style.whiteSpace = 'pre-wrap';
                txt.textContent = item.esito || '';

                card.append(head, txt);
                body.appendChild(card);
            });
        });
    }

    box.classList.remove('hidden');
    box.scrollIntoView({ behavior: 'smooth', block: 'nearest' });
}

export async function caricaBlackboard() {
    const tbody = document.getElementById('tbody_blackboard');
    if (!tbody) return;
    try {
        const res = await apiFetch('/api/v1/amministrazione/collaborazione/storico?limite=40', {}, true);
        cacheBlackboard = res.dati || [];
        renderBlackboard();
    } catch (err) {
        if (handleAdminError(err)) return;
        tbody.innerHTML = `<tr><td colspan="6" class="text-err">Errore caricamento Blackboard: ${err.message}</td></tr>`;
    }
}

/* --- CRM CLIENTI UNIFICATO --- */
export function renderCrmClienti() {
    const tbody = document.getElementById('tbody_crm_clienti');
    if (!tbody) return;
    const q = (document.getElementById('filtro_crm')?.value || '').trim().toLowerCase();
    tbody.innerHTML = '';

    const filtrati = cacheCrm.filter((c) =>
        (c.email_cliente || '').toLowerCase().includes(q) ||
        (c.ragione_sociale || '').toLowerCase().includes(q) ||
        (c.tier_cliente || '').toLowerCase().includes(q)
    );

    if (!filtrati.length) {
        tbody.innerHTML = '<tr><td colspan="5" class="table-empty">Nessun cliente registrato nel CRM.</td></tr>';
        return;
    }

    filtrati.forEach((c) => {
        const tr = document.createElement('tr');

        const tdCli = document.createElement('td');
        const strong = document.createElement('strong');
        strong.textContent = c.ragione_sociale && c.ragione_sociale !== '-' ? c.ragione_sociale : c.email_cliente;
        const sub = document.createElement('div');
        sub.className = 'cell-sub';
        sub.textContent = c.email_cliente;
        tdCli.append(strong, sub);

        const tdTier = document.createElement('td');
        const tier = (c.tier_cliente || 'STANDARD').toUpperCase();
        const bTier = document.createElement('span');
        bTier.className = `badge ${tier === 'ENTERPRISE' ? 'badge-ok' : (tier === 'PRO' ? 'badge-warn' : '')}`;
        bTier.textContent = tier;
        tdTier.appendChild(bTier);

        const tdStat = document.createElement('td');
        tdStat.textContent = `🛠️ ${c.ticket_count || 0} ticket · 💰 ${c.fatture_count || 0} fatture`;

        const tdDate = document.createElement('td');
        tdDate.textContent = (c.ultimo_contatto || '-').slice(0, 16).replace('T', ' ');

        const tdAz = document.createElement('td');
        const bScheda = document.createElement('button');
        bScheda.className = 'btn btn-sm';
        bScheda.textContent = 'Scheda 360°';
        bScheda.onclick = async () => {
            try {
                const res = await apiFetch(`/api/v1/amministrazione/crm/clienti/${encodeURIComponent(c.email_cliente)}`, {}, true);
                const dati = res.dati || {};
                const prof = dati.profilo || {};
                const tks = (dati.ticket_recenti || []).map(t => `- [${t.codice_ticket}] ${t.stato}: ${t.problema}`).join('\n') || 'Nessun ticket';
                const fats = (dati.fatture_recenti || []).map(f => `- [${f.numero_fattura}] € ${f.importo} (${f.stato})`).join('\n') || 'Nessuna fattura';

                const box = document.getElementById('crm_dettaglio_box');
                document.getElementById('crm_dettaglio_titolo').textContent =
                    `Scheda 360° · ${prof.ragione_sociale || prof.email_cliente} (${prof.tier_cliente || 'STANDARD'})`;
                document.getElementById('crm_dettaglio_note').textContent =
                    `NOTE STORICHE:\n${prof.note_storiche || '(Nessuna nota)'}\n\n` +
                    `ULTIMI TICKET:\n${tks}\n\n` +
                    `ULTIME FATTURE:\n${fats}`;
                box.classList.remove('hidden');
                box.scrollIntoView({ behavior: 'smooth', block: 'nearest' });
            } catch (err) {
                if (handleAdminError(err)) return;
                alert(`Errore lettura scheda CRM: ${err.message}`);
            }
        };
        tdAz.appendChild(bScheda);

        tr.append(tdCli, tdTier, tdStat, tdDate, tdAz);
        tbody.appendChild(tr);
    });
}

export async function caricaCrmClienti() {
    const tbody = document.getElementById('tbody_crm_clienti');
    if (!tbody) return;
    try {
        const res = await apiFetch('/api/v1/amministrazione/crm/clienti?limite=100', {}, true);
        cacheCrm = res.dati || [];
        renderCrmClienti();
    } catch (err) {
        if (handleAdminError(err)) return;
        tbody.innerHTML = `<tr><td colspan="5" class="text-err">Errore caricamento CRM: ${err.message}</td></tr>`;
    }
}

export async function salvaClienteCrm() {
    const emailEl = document.getElementById('crm_email');
    const rsEl = document.getElementById('crm_ragione_sociale');
    const tierEl = document.getElementById('crm_tier');
    const notaEl = document.getElementById('crm_nota');
    const btn = document.getElementById('btn_salva_crm');

    const email = (emailEl?.value || '').trim();
    if (!email || !email.includes('@')) return alert('Inserisci un indirizzo email cliente valido.');

    if (btn) {
        btn.disabled = true;
        btn.textContent = 'Salvataggio...';
    }
    try {
        await apiFetch('/api/v1/amministrazione/crm/clienti', {
            method: 'POST',
            body: JSON.stringify({
                email_cliente: email,
                ragione_sociale: (rsEl?.value || '').trim() || null,
                tier_cliente: tierEl?.value || 'STANDARD',
                nota_aggiuntiva: (notaEl?.value || '').trim() || null,
            }),
        }, true);
        if (emailEl) emailEl.value = '';
        if (rsEl) rsEl.value = '';
        if (notaEl) notaEl.value = '';
        await caricaCrmClienti();
    } catch (err) {
        if (handleAdminError(err)) return;
        alert(`Errore salvataggio CRM: ${err.message}`);
    } finally {
        if (btn) {
            btn.disabled = false;
            btn.textContent = '+ Salva Scheda CRM';
        }
    }
}

export async function caricaBlackboardECrm() {
    await Promise.all([caricaBlackboard(), caricaCrmClienti()]);
}