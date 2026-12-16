/**
 * Capability-driven UI visibility, sidebar group auto-hiding, and SOC/Admin panel bootstrap.
 */

import { el } from './dom.js';
import { getCurrentCaps, haTool, setCurrentCaps } from './session.js';
import { caricaPannelloAdminUtenti } from './admin_users.js';
import {
    caricaPolicyMatrix,
    renderPolicyMatrix,
    ripristinaPolicyDefault,
} from './admin_policy.js';
import { caricaSessioniSoc } from './admin_soc_sessions.js';
import { inizializzaPannelliConfigAsCode } from './admin_config.js';

export function applicaCapabilitiesUI(caps) {
    const currentCaps = setCurrentCaps(caps);
    const allowedModules = new Set(currentCaps.modules || []);

    document.querySelectorAll('[data-module]').forEach((node) => {
        const mod = node.getAttribute('data-module');
        node.style.display = currentCaps.is_admin || allowedModules.has(mod) ? '' : 'none';
    });

    document.querySelectorAll('.sidebar-group').forEach((group) => {
        const moduleButtons = Array.from(group.querySelectorAll('.tab-btn[data-module]'));
        if (!moduleButtons.length) return;
        const anyVisible = moduleButtons.some((btn) => btn.style.display !== 'none');
        group.style.display = anyVisible ? '' : 'none';
    });

    document.querySelectorAll('[data-tool]').forEach((node) => {
        const tool = node.getAttribute('data-tool');
        node.style.display = haTool(tool) ? '' : 'none';
    });

    const userNameEl = document.getElementById('sidebar_user_name');
    if (userNameEl) {
        userNameEl.textContent = currentCaps.username || '—';
    }
    const navPill = document.getElementById('nav_user_pill');
    if (navPill) {
        if (currentCaps.username) {
            navPill.textContent = `👤 ${currentCaps.username}`;
            navPill.classList.remove('hidden');
        } else {
            navPill.classList.add('hidden');
        }
    }

    const badgeContainer = document.getElementById('user-roles-badges');
    if (badgeContainer) {
        const badges = (currentCaps.assegnazioni || []).map((a) => {
            const roleSafe = String(a.ruolo || '').toLowerCase().replace(/[^a-z0-9_-]/g, '');
            return el('span', {
                className: `badge role-badge role-${roleSafe}`,
                textContent: `${String(a.ruolo || '').toUpperCase()} · ${a.reparto || ''}`,
            });
        });
        badgeContainer.replaceChildren(...badges);
    }

    const chatScopeBadge = document.getElementById('chat_scope_badge');
    if (chatScopeBadge) {
        if (currentCaps.is_admin) {
            chatScopeBadge.textContent = '🎯 Ambito: Globale (Admin)';
        } else {
            const reparti = (currentCaps.reparti_attivi || []).filter(Boolean);
            const scopeLabel = reparti.length ? reparti.join(', ') : (currentCaps.reparto_primario || 'Base');
            chatScopeBadge.textContent = `🎯 Ambito: ${scopeLabel}`;
        }
    }

    if (currentCaps.is_admin || allowedModules.has('users_roles_admin')) {
        caricaPannelloAdminUtenti();
    }
    if (currentCaps.is_admin || allowedModules.has('policy_view')) {
        caricaPolicyMatrix();
    }
    if (currentCaps.is_admin || allowedModules.has('security_sessions')) {
        caricaSessioniSoc();
    }
    inizializzaPannelliConfigAsCode();
}

export {
    getCurrentCaps,
    haTool,
    caricaPannelloAdminUtenti,
    caricaPolicyMatrix,
    renderPolicyMatrix,
    ripristinaPolicyDefault,
    caricaSessioniSoc,
};