import {
    aggiornaAssegnazioniUtente,
    aggiornaPolicyRule,
    fetchPolicyMatrix,
    fetchSicurezzaSessioni,
    fetchUtentiAdmin,
    resetPolicyMatrix,
    revocaSessioneJwt,
    sbloccaAccountLockout,
} from "./api.js";

let currentCaps = { modules: [], tools: [], is_admin: false };
let memoriaPolicy = [];

export function haTool(toolName) {
    return Boolean(currentCaps.is_admin || (currentCaps.tools || []).includes(toolName));
}

const REPARTI_DISPONIBILI = [
    "Direzione",
    "Amministrazione",
    "Commerciale",
    "Assistenza Tecnica",
    "Segreteria",
    "Sicurezza",
];

const AUTONOMY_LEVELS = [
    "AUTO_EXECUTE",
    "SINGLE_APPROVAL",
    "DUAL_APPROVAL",
    "DENY",
];

export function applicaCapabilitiesUI(caps) {
    currentCaps = caps || { modules: [], tools: [], is_admin: false, assegnazioni: [] };
    const allowedModules = new Set(currentCaps.modules || []);

    document.querySelectorAll("[data-module]").forEach((el) => {
        const mod = el.getAttribute("data-module");
        el.style.display = allowedModules.has(mod) ? "" : "none";
    });

    document.querySelectorAll("[data-tool]").forEach((el) => {
        const tool = el.getAttribute("data-tool");
        el.style.display = haTool(tool) ? "" : "none";
    });

    const badgeContainer = document.getElementById("user-roles-badges");
    if (badgeContainer) {
        const items = (currentCaps.assegnazioni || []).map(
            (a) => `<span class="badge role-badge role-${a.ruolo}">${a.ruolo.toUpperCase()} · ${a.reparto}</span>`
        );
        badgeContainer.innerHTML = items.join(" ");
    }

    if (allowedModules.has("users_roles_admin")) {
        caricaPannelloAdminUtenti();
    }
    if (allowedModules.has("policy_view")) {
        caricaPolicyMatrix();
    }
    if (allowedModules.has("security_sessions")) {
        caricaSessioniSoc();
    }
}

export async function caricaPannelloAdminUtenti() {
    const container = document.getElementById("admin-users-container");
    if (!container) return;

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

export async function caricaPolicyMatrix() {
    const container = document.getElementById("policy-matrix-container");
    if (!container) return;

    try {
        const res = await fetchPolicyMatrix();
        memoriaPolicy = res.dati || [];
        renderPolicyMatrix();
    } catch (err) {
        container.innerHTML = `<p class="text-err">Errore caricamento Policy Matrix: ${err.message}</p>`;
    }
}

export function renderPolicyMatrix() {
    const container = document.getElementById("policy-matrix-container");
    if (!container) return;

    const q = (document.getElementById("filtro_policy")?.value || "").trim().toLowerCase();
    const canEdit = haTool("modifica_policy_matrix");

    const filtrate = memoriaPolicy.filter(
        (r) =>
            r.tool_name.toLowerCase().includes(q) ||
            (r.allowed_agents || []).some((a) => a.toLowerCase().includes(q)) ||
            (r.allowed_departments || []).some((d) => d.toLowerCase().includes(q))
    );

    if (!filtrate.length) {
        container.innerHTML = '<p class="table-empty">Nessuna regola trovata.</p>';
        return;
    }

    const table = document.createElement("table");
    table.innerHTML = `
        <thead>
            <tr>
                <th>Tool</th>
                <th>Ruoli Ammessi</th>
                <th>Reparti (vuoto = tutti)</th>
                <th>Agenti Autorizzati</th>
                <th>Autonomia PEP</th>
                <th>Soglia €</th>
                ${canEdit ? "<th>Azioni</th>" : ""}
            </tr>
        </thead>
    `;

    const tbody = document.createElement("tbody");

    filtrate.forEach((rule) => {
        const tr = document.createElement("tr");

        const tdTool = document.createElement("td");
        const code = document.createElement("strong");
        code.textContent = rule.tool_name;
        tdTool.appendChild(code);
        if (rule.updated_by) {
            const sub = document.createElement("div");
            sub.className = "cell-sub";
            sub.textContent = `Agg: ${rule.updated_by}`;
            tdTool.appendChild(sub);
        }

        const tdRoles = document.createElement("td");
        const roleChecks = {};
        if (canEdit) {
            const wrap = document.createElement("div");
            wrap.className = "toolbar-inline";
            ["admin", "manager", "operatore"].forEach((rk) => {
                const lbl = document.createElement("label");
                lbl.className = "small-text";
                lbl.style.display = "inline-flex";
                lbl.style.alignItems = "center";
                lbl.style.gap = "4px";
                lbl.style.cursor = "pointer";
                const cb = document.createElement("input");
                cb.type = "checkbox";
                cb.style.width = "auto";
                cb.checked = (rule.allowed_roles || []).includes(rk);
                roleChecks[rk] = cb;
                lbl.append(cb, document.createTextNode(rk));
                wrap.appendChild(lbl);
            });
            tdRoles.appendChild(wrap);
        } else {
            (rule.allowed_roles || []).forEach((rk) => {
                const sp = document.createElement("span");
                sp.className = "badge role-badge";
                sp.style.marginRight = "4px";
                sp.textContent = rk;
                tdRoles.appendChild(sp);
            });
        }

        const tdDepts = document.createElement("td");
        let inDepts = null;
        if (canEdit) {
            inDepts = document.createElement("input");
            inDepts.type = "text";
            inDepts.className = "input-compact";
            inDepts.placeholder = "Tutti i reparti";
            inDepts.value = rule.allowed_departments ? rule.allowed_departments.join(", ") : "";
            tdDepts.appendChild(inDepts);
        } else {
            tdDepts.textContent = rule.allowed_departments ? rule.allowed_departments.join(", ") : "Tutti i reparti";
        }

        const tdAgents = document.createElement("td");
        let inAgents = null;
        if (canEdit) {
            inAgents = document.createElement("input");
            inAgents.type = "text";
            inAgents.className = "input-compact";
            inAgents.value = (rule.allowed_agents || []).join(", ");
            tdAgents.appendChild(inAgents);
        } else {
            tdAgents.textContent = (rule.allowed_agents || []).join(", ");
        }

        const tdAuto = document.createElement("td");
        let selAuto = null;
        if (canEdit) {
            selAuto = document.createElement("select");
            selAuto.className = "select-compact";
            AUTONOMY_LEVELS.forEach((lvl) => {
                const opt = document.createElement("option");
                opt.value = lvl;
                opt.textContent = lvl;
                if (lvl === rule.base_autonomy) opt.selected = true;
                selAuto.appendChild(opt);
            });
            tdAuto.appendChild(selAuto);
        } else {
            const cls =
                rule.base_autonomy === "AUTO_EXECUTE"
                    ? "badge-ok"
                    : rule.base_autonomy === "SINGLE_APPROVAL"
                    ? "badge-warn"
                    : "badge-err";
            const b = document.createElement("span");
            b.className = `badge ${cls}`;
            b.textContent = rule.base_autonomy;
            tdAuto.appendChild(b);
        }

        const tdMax = document.createElement("td");
        let inMax = null;
        if (canEdit) {
            inMax = document.createElement("input");
            inMax.type = "number";
            inMax.step = "50";
            inMax.className = "input-short";
            inMax.placeholder = "-";
            inMax.value = rule.max_auto_amount ?? "";
            tdMax.appendChild(inMax);
        } else {
            tdMax.textContent = rule.max_auto_amount != null ? `€ ${rule.max_auto_amount}` : "-";
        }

        tr.append(tdTool, tdRoles, tdDepts, tdAgents, tdAuto, tdMax);

        if (canEdit) {
            const tdAct = document.createElement("td");
            const btnSave = document.createElement("button");
            btnSave.type = "button";
            btnSave.className = "btn btn-primary btn-sm";
            btnSave.textContent = "Salva";
            btnSave.onclick = async () => {
                const roles = Object.entries(roleChecks)
                    .filter(([, cb]) => cb.checked)
                    .map(([rk]) => rk);
                if (!roles.length) {
                    alert("Seleziona almeno un ruolo.");
                    return;
                }
                const agents = inAgents.value
                    .split(",")
                    .map((s) => s.trim())
                    .filter(Boolean);
                const deptsRaw = inDepts.value
                    .split(",")
                    .map((s) => s.trim())
                    .filter(Boolean);
                const maxVal = inMax.value.trim() !== "" ? parseFloat(inMax.value) : null;

                btnSave.disabled = true;
                btnSave.textContent = "...";
                try {
                    const res = await aggiornaPolicyRule(rule.tool_name, {
                        allowed_roles: roles,
                        allowed_agents: agents,
                        allowed_departments: deptsRaw.length ? deptsRaw : null,
                        base_autonomy: selAuto.value,
                        max_auto_amount: maxVal,
                    });
                    memoriaPolicy = res.dati || memoriaPolicy;
                    renderPolicyMatrix();
                } catch (err) {
                    alert(`Errore salvataggio policy: ${err.message}`);
                    btnSave.disabled = false;
                    btnSave.textContent = "Salva";
                }
            };
            tdAct.appendChild(btnSave);
            tr.appendChild(tdAct);
        }

        tbody.appendChild(tr);
    });

    table.appendChild(tbody);
    container.innerHTML = "";
    container.appendChild(table);
}

export async function ripristinaPolicyDefault() {
    if (!confirm("Ripristinare tutte le regole della Policy Matrix ai valori di fabbrica?")) return;
    try {
        const res = await resetPolicyMatrix();
        memoriaPolicy = res.dati || [];
        renderPolicyMatrix();
    } catch (err) {
        alert(`Errore ripristino policy: ${err.message}`);
    }
}

/**
 * Pannello SOC: Sessioni JWT Attive & Account in Lockout (Blocco 3).
 */
export async function caricaSessioniSoc() {
    const tbodySess = document.getElementById("tbody_soc_sessioni");
    const tbodyLock = document.getElementById("tbody_soc_lockouts");
    if (!tbodySess || !tbodyLock) return;

    const canRevoke = haTool("revoca_sessione");
    const canUnlock = haTool("sblocca_account");

    try {
        const res = await fetchSicurezzaSessioni();
        const sessioni = res.sessioni || [];
        const lockouts = res.lockouts || [];

        // 1. Tabella Sessioni Attive
        tbodySess.innerHTML = "";
        if (!sessioni.length) {
            tbodySess.innerHTML = '<tr><td colspan="5" class="table-empty">Nessuna sessione attiva registrata.</td></tr>';
        } else {
            sessioni.forEach((s) => {
                const tr = document.createElement("tr");

                const tdUser = document.createElement("td");
                const strong = document.createElement("strong");
                strong.textContent = s.username;
                tdUser.appendChild(strong);
                if (s.is_current) {
                    const curB = document.createElement("span");
                    curB.className = "badge badge-ok";
                    curB.style.marginLeft = "6px";
                    curB.textContent = "Sessione corrente";
                    tdUser.appendChild(curB);
                }
                const sub = document.createElement("div");
                sub.className = "cell-sub";
                sub.textContent = `${s.nome_completo || ""} · ${s.reparto || ""}`;
                tdUser.appendChild(sub);

                const tdIp = document.createElement("td");
                tdIp.textContent = s.ip_address || "-";

                const tdStart = document.createElement("td");
                tdStart.className = "nowrap";
                tdStart.textContent = s.created_at || "-";

                const tdExp = document.createElement("td");
                tdExp.className = "nowrap";
                tdExp.textContent = s.expires_at_display || s.expires_at || "-";

                const tdAct = document.createElement("td");
                if (canRevoke && !s.is_current) {
                    const btnRev = document.createElement("button");
                    btnRev.type = "button";
                    btnRev.className = "btn btn-danger btn-sm";
                    btnRev.textContent = "Revoca JWT";
                    btnRev.onclick = async () => {
                        if (!confirm(`Revocare immediatamente la sessione di "${s.username}" (IP ${s.ip_address})?`)) return;
                        try {
                            await revocaSessioneJwt(s.jti);
                            await caricaSessioniSoc();
                        } catch (err) {
                            alert(`Errore revoca sessione: ${err.message}`);
                        }
                    };
                    tdAct.appendChild(btnRev);
                } else {
                    tdAct.textContent = s.is_current ? "Attiva" : "Sola lettura";
                    tdAct.className = "text-muted";
                }

                tr.append(tdUser, tdIp, tdStart, tdExp, tdAct);
                tbodySess.appendChild(tr);
            });
        }

        // 2. Tabella Account in Lockout
        tbodyLock.innerHTML = "";
        if (!lockouts.length) {
            tbodyLock.innerHTML = '<tr><td colspan="5" class="table-empty">Nessun account bloccato o con tentativi sospetti.</td></tr>';
        } else {
            lockouts.forEach((lk) => {
                const tr = document.createElement("tr");

                const tdU = document.createElement("td");
                const stU = document.createElement("strong");
                stU.textContent = lk.username;
                tdU.appendChild(stU);

                const tdAtt = document.createElement("td");
                tdAtt.textContent = `${lk.failed_attempts} / 5`;

                const tdSt = document.createElement("td");
                const b = document.createElement("span");
                b.className = `badge ${lk.is_locked ? "badge-err" : "badge-warn"}`;
                b.textContent = lk.is_locked ? `BLOCCATO fino a ${lk.locked_until_display}` : "Monitorato";
                tdSt.appendChild(b);

                const tdIp = document.createElement("td");
                tdIp.textContent = lk.last_ip || "-";

                const tdAct = document.createElement("td");
                if (canUnlock) {
                    const btnUnl = document.createElement("button");
                    btnUnl.type = "button";
                    btnUnl.className = "btn btn-success btn-sm";
                    btnUnl.textContent = "Sblocca / Azzera";
                    btnUnl.onclick = async () => {
                        try {
                            await sbloccaAccountLockout(lk.username);
                            await caricaSessioniSoc();
                        } catch (err) {
                            alert(`Errore sblocco account: ${err.message}`);
                        }
                    };
                    tdAct.appendChild(btnUnl);
                } else {
                    tdAct.textContent = "Sola lettura";
                    tdAct.className = "text-muted";
                }

                tr.append(tdU, tdAtt, tdSt, tdIp, tdAct);
                tbodyLock.appendChild(tr);
            });
        }
    } catch (err) {
        tbodySess.innerHTML = `<tr><td colspan="5" class="text-err">Errore caricamento sessioni SOC: ${err.message}</td></tr>`;
    }
}