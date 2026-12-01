import {
    aggiornaAssegnazioniUtente,
    fetchUtentiAdmin,
} from "./api.js";

let currentCaps = { modules: [], tools: [], is_admin: false };

export function haTool(toolName) {
    return Boolean(currentCaps.is_admin || (currentCaps.tools || []).includes(toolName));
}

const WIDGET_META = {
    kpi_fatturato: { title: "KPI Fatturato", desc: "Monitoraggio incassi e fatture da saldare" },
    soglia_dual_approval: { title: "Soglia Dual Approval", desc: "Fatture > 1000 € richiedono doppia conferma" },
    ultime_ricevute: { title: "Ultime Ricevute PDF", desc: "Ricevute generate nella sandbox temp_invoices/" },
    pipeline_commerciale: { title: "Pipeline Commerciale", desc: "Richieste preventivi e ordini in corso" },
    preventivi_recenti: { title: "Preventivi Recenti", desc: "Calcoli sconto e listini inviati" },
    top_soluzioni: { title: "Top Soluzioni", desc: "Prodotti più richiesti dal Portale Clienti" },
    ticket_per_priorita: { title: "Ticket per Priorità", desc: "Distribuzione ALTA / MEDIA / BASSA" },
    sla_risoluzione: { title: "SLA Risoluzione", desc: "Stato avanzamento ticket aperti" },
    ticket_assegnati: { title: "Ticket Assegnati", desc: "Coda operativa Assistenza Tecnica" },
    agenda_giornaliera: { title: "Agenda Giornaliera", desc: "Prossimi appuntamenti Google Calendar" },
    email_da_smistare: { title: "Inbox da Smistare", desc: "Bozze HITL in attesa di conferma" },
    azioni_in_attesa: { title: "Azioni Verbali", desc: "Task estratti in stato DA_CONFERMARE / ATTENZIONE" },
    blocchi_firewall: { title: "Semantic Firewall", desc: "Payload malevoli bloccati in ingresso" },
    incidenti_dlp: { title: "Incidenti DLP", desc: "Segreti o dati sensibili redatti in uscita" },
    account_bloccati: { title: "Account Lockout", desc: "Tentativi brute-force bloccati (HTTP 423)" },
    coda_dual_approval: { title: "Coda Operazioni Critiche", desc: "Azioni distruttive in attesa di doppia conferma" },
    panoramica_aziendale: { title: "Panoramica Direzione", desc: "Visibilità completa su tutti i reparti" },
    stato_sicurezza_live: { title: "Postura Sicurezza Live", desc: "Monitoraggio continuo Zero Trust / PEP" },
};

const REPARTI_DISPONIBILI = [
    "Direzione",
    "Amministrazione",
    "Commerciale",
    "Assistenza Tecnica",
    "Segreteria",
    "Sicurezza",
];

/**
 * Mostra/nasconde moduli ([data-module]) e azioni ([data-tool]) in base alle capabilities.
 * Popola i badge multi-ruolo, i widget di reparto e il pannello utenti Admin.
 */
export function applicaCapabilitiesUI(caps) {
    currentCaps = caps || { modules: [], tools: [], is_admin: false, assegnazioni: [], widgets: [] };
    const allowedModules = new Set(currentCaps.modules || []);

    // 1. Filtra moduli (tab, KPI e sezioni)
    document.querySelectorAll("[data-module]").forEach((el) => {
        const mod = el.getAttribute("data-module");
        el.style.display = allowedModules.has(mod) ? "" : "none";
    });

    // 2. Filtra azioni/form granulari (es. gestisci_catalogo, emetti_fattura)
    document.querySelectorAll("[data-tool]").forEach((el) => {
        const tool = el.getAttribute("data-tool");
        el.style.display = haTool(tool) ? "" : "none";
    });

    // 3. Renderizza badge multi-ruolo nell'header
    const badgeContainer = document.getElementById("user-roles-badges");
    if (badgeContainer) {
        const items = (currentCaps.assegnazioni || []).map(
            (a) => `<span class="badge role-badge role-${a.ruolo}">${a.ruolo.toUpperCase()} · ${a.reparto}</span>`
        );
        badgeContainer.innerHTML = items.join(" ");
    }

    // 4. Renderizza widget di reparto
    const widgetGrid = document.getElementById("department-widgets-grid");
    if (widgetGrid) {
        widgetGrid.innerHTML = (currentCaps.widgets || [])
            .map((w) => {
                const meta = WIDGET_META[w] || { title: w, desc: "Widget operativo di reparto" };
                return `
                    <div class="card widget-card">
                        <h4>${meta.title}</h4>
                        <p class="text-muted">${meta.desc}</p>
                    </div>
                `;
            })
            .join("");
    }

    // 5. Carica il pannello utenti se l'utente è admin
    if (allowedModules.has("users_roles_admin")) {
        caricaPannelloAdminUtenti();
    }
}

/**
 * Pannello Admin per gestire utenti e assegnazioni multi-ruolo (ruolo, reparto).
 */
export async function caricaPannelloAdminUtenti() {
    const container = document.getElementById("admin-users-container");
    if (!container) return;

    try {
        const res = await fetchUtentiAdmin();
        const utenti = res.dati || [];

        if (!utenti.length) {
            container.innerHTML = '<p class="table-empty">Nessun dipendente registrato.</p>';
            return;
        }

        container.innerHTML = `
            <table class="data-table">
                <thead>
                    <tr>
                        <th>Utente</th>
                        <th>Nome</th>
                        <th>Assegnazioni (Ruolo · Reparto)</th>
                        <th>Aggiungi Ruolo</th>
                    </tr>
                </thead>
                <tbody>
                    ${utenti
                        .map((u) => {
                            const tags = (u.assegnazioni || [])
                                .map(
                                    (a, idx) => `
                                    <span class="badge role-badge">
                                        ${a.ruolo} ·${a.reparto}
                                        <button type="button" class="btn-remove-role" data-user="${u.username}" data-idx="${idx}" title="Rimuovi ruolo">×</button>
                                    </span>`
                                )
                                .join(" ");

                            return `
                                <tr data-username="${u.username}">
                                    <td><strong>${u.username}</strong></td>
                                    <td>${u.nome_completo || "-"}</td>
                                    <td>${tags}</td>
                                    <td>
                                        <div class="toolbar-inline">
                                            <select class="sel-ruolo select-compact">
                                                <option value="operatore">operatore</option>
                                                <option value="manager">manager</option>
                                                <option value="admin">admin</option>
                                            </select>
                                            <select class="sel-reparto select-compact">
                                                ${REPARTI_DISPONIBILI.map((r) => `<option value="${r}">${r}</option>`).join("")}
                                            </select>
                                            <button type="button" class="btn btn-primary btn-sm btn-add-role" data-user="${u.username}">+ Aggiungi</button>
                                        </div>
                                    </td>
                                </tr>`;
                        })
                        .join("")}
                </tbody>
            </table>
        `;

        const mappaUtenti = Object.fromEntries(utenti.map((u) => [u.username, u.assegnazioni || []]));

        container.querySelectorAll(".btn-add-role").forEach((btn) => {
            btn.addEventListener("click", async () => {
                const uname = btn.dataset.user;
                const row = btn.closest("tr");
                const ruolo = row.querySelector(".sel-ruolo").value;
                const reparto = row.querySelector(".sel-reparto").value;
                const nuove = [...(mappaUtenti[uname] || []), { ruolo, reparto }];
                try {
                    await aggiornaAssegnazioniUtente(uname, nuove);
                    await caricaPannelloAdminUtenti();
                } catch (err) {
                    alert(`Errore aggiornamento ruoli: ${err.message}`);
                }
            });
        });

        container.querySelectorAll(".btn-remove-role").forEach((btn) => {
            btn.addEventListener("click", async () => {
                const uname = btn.dataset.user;
                const idx = Number(btn.dataset.idx);
                const correnti = mappaUtenti[uname] || [];
                if (correnti.length <= 1) {
                    alert("Ogni dipendente deve avere almeno una assegnazione attiva.");
                    return;
                }
                const nuove = correnti.filter((_, i) => i !== idx);
                try {
                    await aggiornaAssegnazioniUtente(uname, nuove);
                    await caricaPannelloAdminUtenti();
                } catch (err) {
                    alert(`Errore rimozione ruolo: ${err.message}`);
                }
            });
        });
    } catch (err) {
        container.innerHTML = `<p class="text-err">Errore caricamento utenti: ${err.message}</p>`;
    }
}