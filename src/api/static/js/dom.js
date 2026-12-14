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

function appendInlineMarkdown(parent, text) {
    const pattern = /(`[^`\n]+`|\*\*[^*\n]+\*\*|\*[^*\n]+\*)/g;
    let lastIdx = 0;
    let match;
    while ((match = pattern.exec(text)) !== null) {
        if (match.index > lastIdx) {
            parent.appendChild(document.createTextNode(text.slice(lastIdx, match.index)));
        }
        const token = match[0];
        if (token.startsWith('`') && token.endsWith('`')) {
            parent.appendChild(el('code', { className: 'md-inline-code', textContent: token.slice(1, -1) }));
        } else if (token.startsWith('**') && token.endsWith('**')) {
            parent.appendChild(el('strong', { textContent: token.slice(2, -2) }));
        } else if (token.startsWith('*') && token.endsWith('*')) {
            parent.appendChild(el('em', { textContent: token.slice(1, -1) }));
        } else {
            parent.appendChild(document.createTextNode(token));
        }
        lastIdx = pattern.lastIndex;
    }
    if (lastIdx < text.length) {
        parent.appendChild(document.createTextNode(text.slice(lastIdx)));
    }
}

/**
 * XSS-safe Markdown renderer constructing real DOM nodes without `innerHTML`.
 * Supports headings, bold, italic, inline code, fenced code blocks, lists, and tables.
 */
export function renderMarkdownSafe(container, rawText) {
    if (!container) return;
    const text = String(rawText || '');
    container.replaceChildren();
    if (!text) return;

    const lines = text.replace(/\r\n/g, '\n').split('\n');
    let i = 0;

    while (i < lines.length) {
        const line = lines[i];

        // Fenced code block
        if (line.trim().startsWith('```')) {
            const codeLines = [];
            i += 1;
            while (i < lines.length && !lines[i].trim().startsWith('```')) {
                codeLines.push(lines[i]);
                i += 1;
            }
            if (i < lines.length) i += 1;
            container.appendChild(
                el('pre', { className: 'md-code-block' }, el('code', { textContent: codeLines.join('\n') }))
            );
            continue;
        }

        // Blank line
        if (!line.trim()) {
            i += 1;
            continue;
        }

        // Headings (#, ##, ###)
        const hMatch = line.match(/^(#{1,3})\s+(.+)$/);
        if (hMatch) {
            const level = Math.min(4, hMatch[1].length + 2);
            const heading = el(`h${level}`, { className: 'md-heading' });
            appendInlineMarkdown(heading, hMatch[2].trim());
            container.appendChild(heading);
            i += 1;
            continue;
        }

        // Markdown table
        if (
            line.includes('|') &&
            i + 1 < lines.length &&
            /^\s*\|?[\s:-]+\|[\s|:-]*$/.test(lines[i + 1])
        ) {
            const parseRow = (r) =>
                r
                    .trim()
                    .replace(/^\||\|$/g, '')
                    .split('|')
                    .map((c) => c.trim());

            const headers = parseRow(line);
            const theadRow = el('tr');
            headers.forEach((h) => {
                const th = el('th');
                appendInlineMarkdown(th, h);
                theadRow.appendChild(th);
            });
            const tbody = el('tbody');
            i += 2;
            while (i < lines.length && lines[i].includes('|') && lines[i].trim()) {
                const tr = el('tr');
                parseRow(lines[i]).forEach((cell) => {
                    const td = el('td');
                    appendInlineMarkdown(td, cell);
                    tr.appendChild(td);
                });
                tbody.appendChild(tr);
                i += 1;
            }
            container.appendChild(
                el('div', { className: 'table-wrap md-table-wrap' }, el('table', { className: 'md-table' }, el('thead', {}, theadRow), tbody))
            );
            continue;
        }

        // Unordered list
        if (/^\s*[-*•]\s+/.test(line)) {
            const ul = el('ul', { className: 'md-list' });
            while (i < lines.length && /^\s*[-*•]\s+/.test(lines[i])) {
                const li = el('li');
                appendInlineMarkdown(li, lines[i].replace(/^\s*[-*•]\s+/, ''));
                ul.appendChild(li);
                i += 1;
            }
            container.appendChild(ul);
            continue;
        }

        // Ordered list
        if (/^\s*\d+\.\s+/.test(line)) {
            const ol = el('ol', { className: 'md-list' });
            while (i < lines.length && /^\s*\d+\.\s+/.test(lines[i])) {
                const li = el('li');
                appendInlineMarkdown(li, lines[i].replace(/^\s*\d+\.\s+/, ''));
                ol.appendChild(li);
                i += 1;
            }
            container.appendChild(ol);
            continue;
        }

        // Regular paragraph (group contiguous non-structural lines)
        const paraLines = [];
        while (
            i < lines.length &&
            lines[i].trim() &&
            !lines[i].trim().startsWith('```') &&
            !/^(#{1,3})\s+/.test(lines[i]) &&
            !/^\s*[-*•]\s+/.test(lines[i]) &&
            !/^\s*\d+\.\s+/.test(lines[i])
        ) {
            paraLines.push(lines[i]);
            i += 1;
        }
        const p = el('p', { className: 'md-p' });
        paraLines.forEach((pl, idx) => {
            if (idx > 0) p.appendChild(document.createElement('br'));
            appendInlineMarkdown(p, pl);
        });
        container.appendChild(p);
    }
}

export function showToast(message, type = 'info', durationMs = 3500) {
    const container = document.getElementById('toast_container');
    if (!container || !message) return;

    const icons = { ok: '✓', warn: '⚠', err: '✕', info: 'ℹ' };
    const toast = el(
        'div',
        { className: `toast toast-${type}`, role: 'status' },
        el('span', { className: 'toast-icon', textContent: icons[type] || icons.info }),
        el('span', { className: 'toast-text', textContent: String(message) })
    );
    container.appendChild(toast);

    requestAnimationFrame(() => toast.classList.add('toast-visible'));
    window.setTimeout(() => {
        toast.classList.remove('toast-visible');
        window.setTimeout(() => toast.remove(), 250);
    }, durationMs);
}
