import { caricaPannelloAdminUtenti } from "./admin_users.js";
import {
    caricaPolicyMatrix,
    renderPolicyMatrix,
    ripristinaPolicyDefault,
} from "./admin_policy.js";
import { caricaSessioniSoc } from "./admin_soc_sessions.js";

let currentCaps = { modules: [], tools: [], is_admin: false, username: "", assegnazioni: [] };

export function getCurrentCaps() {
    return currentCaps;
}

export function haTool(toolName) {
    return Boolean(currentCaps.is_admin || (currentCaps.tools || []).includes(toolName));
}

export function applicaCapabilitiesUI(caps) {
    currentCaps = caps || { modules: [], tools: [], is_admin: false, username: "", assegnazioni: [] };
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

export {
    caricaPannelloAdminUtenti,
    caricaPolicyMatrix,
    renderPolicyMatrix,
    ripristinaPolicyDefault,
    caricaSessioniSoc,
};