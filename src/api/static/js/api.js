/**
 * Centralized HTTP client helpers (JSON, FormData uploads, and authenticated binary downloads).
 */

export const getToken = () => localStorage.getItem('shq_token') || '';
export const setToken = (t) => {
    if (t) {
        localStorage.setItem('shq_token', t);
    }
};
export const clearToken = () => localStorage.removeItem('shq_token');

function buildHeaders(options = {}, requiresAuth = false) {
    const isFormData = typeof FormData !== 'undefined' && options.body instanceof FormData;
    const headers = {
        ...(isFormData ? {} : { 'Content-Type': 'application/json' }),
        ...(options.headers || {}),
    };

    if (requiresAuth) {
        const token = getToken();
        if (!token) {
            throw new Error('AUTH_REQUIRED');
        }
        headers['Authorization'] = `Bearer ${token}`;
    }
    return headers;
}

export async function apiFetch(url, options = {}, requiresAuth = false) {
    const headers = buildHeaders(options, requiresAuth);
    const res = await fetch(url, { ...options, headers });

    if (res.status === 401 && requiresAuth) {
        clearToken();
        window.dispatchEvent(new CustomEvent('shq:unauthorized'));
        throw new Error('UNAUTHORIZED');
    }

    const data = await res.json().catch(() => ({}));
    if (!res.ok) {
        throw new Error(data.detail || `Errore HTTP ${res.status}`);
    }
    return data;
}

/**
 * Consume a POST/GET Server-Sent Events (SSE) stream with incremental frame parsing.
 * Invokes `onStatus`, `onToken`, `onFinal`, and throws on HTTP or SSE error events.
 */
export async function apiFetchStream(
    url,
    options = {},
    requiresAuth = false,
    { onStatus = null, onToken = null, onFinal = null } = {}
) {
    const headers = buildHeaders(options, requiresAuth);
    headers['Accept'] = 'text/event-stream';

    const res = await fetch(url, { ...options, headers });
    if (res.status === 401 && requiresAuth) {
        clearToken();
        window.dispatchEvent(new CustomEvent('shq:unauthorized'));
        throw new Error('UNAUTHORIZED');
    }
    if (!res.ok) {
        const err = await res.json().catch(() => ({}));
        throw new Error(err.detail || `Errore HTTP ${res.status}`);
    }
    if (!res.body) {
        throw new Error('Streaming non supportato dal browser.');
    }

    const reader = res.body.getReader();
    const decoder = new TextDecoder('utf-8');
    let buffer = '';
    let finalPayload = null;

    const dispatchFrame = (rawFrame) => {
        const lines = rawFrame.split(/\r?\n/);
        let eventName = 'message';
        const dataLines = [];
        for (const line of lines) {
            if (line.startsWith('event:')) {
                eventName = line.slice(6).trim();
            } else if (line.startsWith('data:')) {
                dataLines.push(line.slice(5).trim());
            }
        }
        if (!dataLines.length) return;
        let payload;
        try {
            payload = JSON.parse(dataLines.join('\n'));
        } catch {
            return;
        }
        if (eventName === 'status' && typeof onStatus === 'function') {
            onStatus(payload);
        } else if (eventName === 'token' && typeof onToken === 'function') {
            onToken(payload.delta || '');
        } else if (eventName === 'final') {
            finalPayload = payload;
            if (typeof onFinal === 'function') onFinal(payload);
        } else if (eventName === 'error') {
            if (payload.status === 401 && requiresAuth) {
                clearToken();
                window.dispatchEvent(new CustomEvent('shq:unauthorized'));
                throw new Error('UNAUTHORIZED');
            }
            throw new Error(payload.detail || 'Errore durante lo streaming AI.');
        }
    };

    while (true) {
        const { done, value } = await reader.read();
        if (done) break;
        buffer += decoder.decode(value, { stream: true });
        const parts = buffer.split(/\r?\n\r?\n/);
        buffer = parts.pop() || '';
        for (const part of parts) {
            if (part.trim()) dispatchFrame(part);
        }
    }
    if (buffer.trim()) {
        dispatchFrame(buffer);
    }
    return finalPayload;
}

export async function apiDownload(url, fallbackFilename, requiresAuth = true) {
    const headers = buildHeaders({ headers: {} }, requiresAuth);
    delete headers['Content-Type'];

    const res = await fetch(url, { headers });
    if (res.status === 401 && requiresAuth) {
        clearToken();
        window.dispatchEvent(new CustomEvent('shq:unauthorized'));
        throw new Error('UNAUTHORIZED');
    }
    if (!res.ok) {
        const err = await res.json().catch(() => ({}));
        throw new Error(err.detail || `Errore HTTP ${res.status}`);
    }

    const blob = await res.blob();
    const objectUrl = URL.createObjectURL(blob);
    const link = document.createElement('a');
    link.href = objectUrl;
    link.download = fallbackFilename;
    document.body.appendChild(link);
    link.click();
    link.remove();
    URL.revokeObjectURL(objectUrl);
}

export async function fetchCapabilities() {
    return apiFetch('/api/v1/auth/capabilities', {}, true);
}

export async function fetchAuditSicurezza(limite = 50) {
    return apiFetch(`/api/v1/amministrazione/sicurezza/audit?limite=${limite}`, {}, true);
}

export async function fetchUtentiAdmin() {
    return apiFetch('/api/v1/amministrazione/utenti', {}, true);
}

export async function aggiornaAssegnazioniUtente(username, assegnazioni) {
    return apiFetch(
        `/api/v1/amministrazione/utenti/${encodeURIComponent(username)}/assegnazioni`,
        {
            method: 'PUT',
            body: JSON.stringify({ assegnazioni }),
        },
        true
    );
}

export async function fetchPolicyMatrix() {
    return apiFetch('/api/v1/amministrazione/policy', {}, true);
}

export async function aggiornaPolicyRule(toolName, payload) {
    return apiFetch(
        `/api/v1/amministrazione/policy/${encodeURIComponent(toolName)}`,
        {
            method: 'PUT',
            body: JSON.stringify(payload),
        },
        true
    );
}

export async function resetPolicyMatrix() {
    return apiFetch('/api/v1/amministrazione/policy/reset', { method: 'POST' }, true);
}

export async function fetchSicurezzaSessioni() {
    return apiFetch('/api/v1/amministrazione/sicurezza/sessioni', {}, true);
}

export async function revocaSessioneJwt(jti) {
    return apiFetch(
        `/api/v1/amministrazione/sicurezza/sessioni/${encodeURIComponent(jti)}/revoca`,
        { method: 'POST' },
        true
    );
}

export async function sbloccaAccountLockout(username) {
    return apiFetch(
        `/api/v1/amministrazione/sicurezza/lockout/${encodeURIComponent(username)}/sblocca`,
        { method: 'POST' },
        true
    );
}

export async function creaUtenteAdmin(payload) {
    return apiFetch(
        '/api/v1/amministrazione/utenti',
        {
            method: 'POST',
            body: JSON.stringify(payload),
        },
        true
    );
}

export async function eliminaUtenteAdmin(username) {
    return apiFetch(
        `/api/v1/amministrazione/utenti/${encodeURIComponent(username)}`,
        { method: 'DELETE' },
        true
    );
}

export async function indicizzaKnowledgeBase() {
    return apiFetch('/api/v1/amministrazione/documenti/indicizza', { method: 'POST' }, true);
}