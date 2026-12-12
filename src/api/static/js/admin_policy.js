import {
    aggiornaPolicyRule,
    fetchPolicyMatrix,
    resetPolicyMatrix,
} from './api.js';
import { renderMessage } from './dom.js';
import { haTool } from './session.js';
import { handleAdminError } from './admin_state.js';

let memoriaPolicy = [];

const AUTONOMY_LEVELS = [
    'AUTO_EXECUTE',
    'SINGLE_APPROVAL',
    'DUAL_APPROVAL',
    'DENY',
];

export async function caricaPolicyMatrix() {
    const container = document.getElementById('policy-matrix-container');
    if (!container) return;

    try {
        const res = await fetchPolicyMatrix();
        memoriaPolicy = res.dati || [];
        renderPolicyMatrix();
    } catch (err) {
        if (handleAdminError(err)) return;
        renderMessage(container, `Errore caricamento Policy Matrix: ${err.message}`, 'text-err');
    }
}

export function renderPolicyMatrix() {
    const container = document.getElementById('policy-matrix-container');
    if (!container) return;

    const q = (document.getElementById('filtro_policy')?.value || '').trim().toLowerCase();
    const canEdit = haTool('modifica_policy_matrix');

    const filtrate = memoriaPolicy.filter(
        (r) =>
            r.tool_name.toLowerCase().includes(q) ||
            (r.allowed_agents || []).some((a) => a.toLowerCase().includes(q)) ||
            (r.allowed_departments || []).some((d) => d.toLowerCase().includes(q))
    );

    if (!filtrate.length) {
        renderMessage(container, 'Nessuna regola trovata.');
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