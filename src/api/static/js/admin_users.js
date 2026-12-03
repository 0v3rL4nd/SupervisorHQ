import {
    aggiornaAssegnazioniUtente,
    creaUtenteAdmin,
    eliminaUtenteAdmin,
    fetchUtentiAdmin,
} from "./api.js";
import { getCurrentCaps } from "./capabilities_ui.js";

const REPARTI_DISPONIBILI = [
    "Direzione",
    "Amministrazione",
    "Commerciale",
    "Assistenza Tecnica",
    "Segreteria",
    "Sicurezza",
];

export async function caricaPannelloAdminUtenti() {
    const container = document.getElementById("admin-users-container");
    if (!container) return;

    const currentCaps = getCurrentCaps();

    try {
        const res = await fetchUtentiAdmin();
        const utenti = res.dati || [];

        const formHtml = `
            <div class="upload-zone" style="margin-bottom: 18px;">
                <h3 class="small-heading">Crea Nuovo Dipendente</h3>
                <div class="form-row" style="margin-bottom: 0;">
                    <input type="text" id="new_emp_user" placeholder="Username (es. luca.neri)" class="input-compact">
                    <input type="text" id="new_emp_name" placeholder="Nome completo (es. Luca Neri)">
                    <input type="password" id="new_emp_pass" placeholder="Password (min. 8 car.)" class="input-compact">
                    <select id="new_emp_role" class="select-compact">
                        <option value="operatore">operatore</option>
                        <option value="manager">manager</option>
                        <option value="admin">admin</option>
                    </select>
                    <select id="new_emp_dept" class="select-compact">
                        ${REPARTI_DISPONIBILI.map((r) => `<option value="${r}">${r}</option>`).join("")}
                    </select>
                    <button type="button" id="btn_create_emp" class="btn btn-primary btn-sm btn-shrink">+ Crea Utente</button>
                </div>
            </div>
        `;

        const tableHtml = !utenti.length
            ? '<p class="table-empty">Nessun dipendente registrato.</p>'
            : `
            <table class="data-table">
                <thead>
                    <tr>
                        <th>Utente</th>
                        <th>Nome</th>
                        <th>Assegnazioni (Ruolo · Reparto)</th>
                        <th>Aggiungi Ruolo</th>
                        <th>Account</th>
                    </tr>
                </thead>
                <tbody>
                    ${utenti
                        .map((u) => {
                            const isSelf = (u.username || "").toLowerCase() === (currentCaps.username || "").toLowerCase();
                            const tags = (u.assegnazioni || [])
                                .map(
                                    (a, idx) => `
                                    <span class="badge role-badge">
                                        ${a.ruolo} · ${a.reparto}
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
                                    <td>
                                        ${
                                            isSelf
                                                ? '<span class="text-muted small-text">Account attivo</span>'
                                                : `<button type="button" class="btn btn-danger btn-sm btn-del-user" data-user="${u.username}">Elimina</button>`
                                        }
                                    </td>
                                </tr>`;
                        })
                        .join("")}
                </tbody>
            </table>
        `;

        container.innerHTML = formHtml + tableHtml;

        document.getElementById("btn_create_emp")?.addEventListener("click", async () => {
            const username = document.getElementById("new_emp_user").value.trim();
            const nome_completo = document.getElementById("new_emp_name").value.trim();
            const password = document.getElementById("new_emp_pass").value.trim();
            const ruolo = document.getElementById("new_emp_role").value;
            const reparto = document.getElementById("new_emp_dept").value;

            if (!username || !password) {
                alert("Inserisci username e password (almeno 8 caratteri).");
                return;
            }
            try {
                await creaUtenteAdmin({ username, nome_completo, password, ruolo, reparto });
                await caricaPannelloAdminUtenti();
            } catch (err) {
                alert(`Errore creazione utente: ${err.message}`);
            }
        });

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

        container.querySelectorAll(".btn-del-user").forEach((btn) => {
            btn.addEventListener("click", async () => {
                const uname = btn.dataset.user;
                if (!confirm(`Eliminare definitivamente l'account "${uname}" e revocare le sue sessioni?`)) return;
                try {
                    await eliminaUtenteAdmin(uname);
                    await caricaPannelloAdminUtenti();
                } catch (err) {
                    alert(`Errore eliminazione utente: ${err.message}`);
                }
            });
        });
    } catch (err) {
        container.innerHTML = `<p class="text-err">Errore caricamento utenti: ${err.message}</p>`;
    }
}