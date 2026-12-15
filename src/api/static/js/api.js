/**
 * Centralized HTTP client helpers:
 * - Uses HttpOnly SameSite=Lax cookies (`credentials: 'same-origin'`) with zero JWTs in localStorage.
 * - Single-flight silent refresh on HTTP 401 via `POST /api/v1/auth/refresh`.
 * - Automatic `Idempotency-Key` header on mutating requests (POST/PUT/DELETE) reused across retries.
 * - Supports JSON, FormData uploads, authenticated binary downloads, and SSE streaming.
 */

const AUTH_HINT_KEY = 'shq_auth_active';

// Clean up any legacy raw JWT left in localStorage from older versions
try {
    localStorage.removeItem('shq_token');
} catch {
    // Ignore storage restrictions
}

let _authActive = false;
try {
    _authActive = sessionStorage.getItem(AUTH_HINT_KEY) === '1';
} catch {
    _authActive = false;
}

export const getToken = () => (_authActive ? 'cookie-session' : '');
export const setToken = (t) => {
    if (t) {
        _authActive = true;
        try {
            sessionStorage.setItem(AUTH_HINT_KEY, '1');
        } catch {
            // Ignore storage restrictions
        }
    }
};
export const clearToken = () => {
    _authActive = false;
    try {
        sessionStorage.removeItem(AUTH_HINT_KEY);
        localStorage.removeItem('shq_token');
    } catch {
        // Ignore storage restrictions
    }
};

function generateIdempotencyKey() {
    if (typeof crypto !== 'undefined' && typeof crypto.randomUUID === 'function') {
        return crypto.randomUUID();
    }
    return `idem-${Date.now()}-${Math.random().toString(36).slice(2, 12)}`;
}

function shouldAttachIdempotencyKey(url, method) {
    const m = (method || 'GET').toUpperCase();
    if (!['POST', 'PUT', 'DELETE'].includes(m)) return false;
    if (
        url.includes('/auth/login') ||
        url.includes('/auth/refresh') ||
        url.includes('/auth/logout') ||
        url.includes('/portale/auth/')
    ) {
        return false;
    }
    return true;
}

function buildHeaders(url, options = {}, idempotencyKey = null) {
    const isFormData = typeof FormData !== 'undefined' && options.body instanceof FormData;
    const headers = {
        ...(isFormData ? {} : { 'Content-Type': 'application/json' }),
        ...(options.headers || {}),
    };
    const method = (options.method || 'GET').toUpperCase();
    if (idempotencyKey && shouldAttachIdempotencyKey(url, method) && !headers['Idempotency-Key']) {
        headers['Idempotency-Key'] = idempotencyKey;
    }
    return headers;
}

let _refreshInFlight = null;

async function trySilentRefresh() {
    if (_refreshInFlight) return _refreshInFlight;
    _refreshInFlight = (async () => {
        try {
            const res = await fetch('/api/v1/auth/refresh', {
                method: 'POST',
                credentials: 'same-origin',
                headers: { 'Content-Type': 'application/json' },
            });
            if (res.ok) {
                setToken('cookie-session');
                return true;
            }
            return false;
        } catch {
            return false;
        } finally {
            _refreshInFlight = null;
        }
    })();
    return _refreshInFlight;
}

export async function checkActiveSession() {
    try {
        let res = await fetch('/api/v1/auth/me', { credentials: 'same-origin' });
        if (res.status === 401) {
            const refreshed = await trySilentRefresh();
            if (refreshed) {
                res = await fetch('/api/v1/auth/me', { credentials: 'same-origin' });
            }
        }
        if (res.ok) {
            setToken('cookie-session');
            return await res.json().catch(() => ({}));
        }
    } catch {
        // Network error
    }
    clearToken();
    return null;
}

export async function apiFetch(url, options = {}, requiresAuth = false) {
    const method = (options.method || 'GET').toUpperCase();
    const idemKey = shouldAttachIdempotencyKey(url, method) ? generateIdempotencyKey() : null;
    const headers = buildHeaders(url, options, idemKey);

    let res = await fetch(url, { ...options, headers, credentials: 'same-origin' });

    if (res.status === 401 && requiresAuth) {
        const refreshed = await trySilentRefresh();
        if (refreshed) {
            res = await fetch(url, { ...options, headers, credentials: 'same-origin' });
        }
    }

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
 * Consume a POST/GET Server-Sent Events (SSE) stream with incremental frame parsing,
 * HttpOnly cookie auth, and silent token refresh on 401.
 */
export async function apiFetchStream(
    url,
    options = {},
    requiresAuth = false,
    { onStatus = null, onToken = null, onFinal = null } = {}
) {
    const headers = buildHeaders(url, options, null);
    headers['Accept'] = 'text/event-stream';

    let res = await fetch(url, { ...options, headers, credentials: 'same-origin' });
    if (res.status === 401 && requiresAuth) {
        const refreshed = await trySilentRefresh();
        if (refreshed) {
            res = await fetch(url, { ...options, headers, credentials: 'same-origin' });
        }
    }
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
    const headers = buildHeaders(url, { headers: {} }, null);
    delete headers['Content-Type'];

    let res = await fetch(url, { headers, credentials: 'same-origin' });
    if (res.status === 401 && requiresAuth) {
        const refreshed = await trySilentRefresh();
        if (refreshed) {
            res = await fetch(url, { headers, credentials: 'same-origin' });
        }
    }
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
