/**
 * Shared client-side session & capability state (leaf module to prevent circular imports).
 */

import { clearToken } from './api.js';

const EMPTY_CAPS = {
    modules: [],
    tools: [],
    is_admin: false,
    username: '',
    assegnazioni: [],
};

let currentCaps = { ...EMPTY_CAPS };

export function getCurrentCaps() {
    return currentCaps;
}

export function setCurrentCaps(caps) {
    currentCaps = caps ? { ...EMPTY_CAPS, ...caps } : { ...EMPTY_CAPS };
    return currentCaps;
}

export function clearCurrentCaps() {
    currentCaps = { ...EMPTY_CAPS };
}

export function haTool(toolName) {
    return Boolean(currentCaps.is_admin || (currentCaps.tools || []).includes(toolName));
}

export function haModulo(modName) {
    return Boolean(currentCaps.is_admin || (currentCaps.modules || []).includes(modName));
}

export function notifySessionExpired(
    message = 'Sessione scaduta o revocata. Effettua nuovamente il login.'
) {
    clearToken();
    clearCurrentCaps();
    window.dispatchEvent(new CustomEvent('shq:unauthorized', { detail: { message } }));
}
