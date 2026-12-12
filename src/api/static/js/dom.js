/**
 * XSS-safe DOM helper utilities (uses textContent exclusively for dynamic strings).
 */

export function el(tag, attrs = {}, ...children) {
    const node = document.createElement(tag);
    for (const [key, value] of Object.entries(attrs || {})) {
        if (value === undefined || value === null || value === false) continue;
        if (key === 'className') {
            node.className = value;
        } else if (key === 'textContent') {
            node.textContent = String(value);
        } else if (key === 'dataset' && typeof value === 'object') {
            Object.entries(value).forEach(([dk, dv]) => {
                if (dv !== undefined && dv !== null) node.dataset[dk] = String(dv);
            });
        } else if (key === 'style' && typeof value === 'object') {
            Object.assign(node.style, value);
        } else if (key.startsWith('on') && typeof value === 'function') {
            node.addEventListener(key.slice(2).toLowerCase(), value);
        } else if (key in node && key !== 'list' && key !== 'type') {
            node[key] = value;
        } else {
            node.setAttribute(key, value === true ? '' : String(value));
        }
    }
    for (const child of children) {
        if (child === undefined || child === null || child === false) continue;
        node.append(typeof child === 'string' || typeof child === 'number' ? document.createTextNode(String(child)) : child);
    }
    return node;
}

export function clearNode(node) {
    if (node) node.replaceChildren();
}

export function renderEmptyRow(tbody, colspan, message) {
    if (!tbody) return;
    tbody.replaceChildren(
        el('tr', {}, el('td', { colSpan: colspan, className: 'table-empty', textContent: message }))
    );
}

export function renderErrorRow(tbody, colspan, message) {
    if (!tbody) return;
    tbody.replaceChildren(
        el('tr', {}, el('td', { colSpan: colspan, className: 'text-err', textContent: message }))
    );
}

export function renderMessage(container, message, className = 'table-empty') {
    if (!container) return;
    container.replaceChildren(el('p', { className, textContent: message }));
}
