/**
 * Department-scoped Config-as-Code UI module:
 * Hydrates contextual panels inside Catalogo (Commerciale), Policy Matrix (Sicurezza Manager),
 * and Utenti & Ruoli (Admin), supporting YAML/JSON/plain-text files, natural-language text,
 * remote HTTPS sync, live security preview, and transactional SQLite rollback snapshots.
 */

import { apiFetch } from './api.js';
import { el, showToast } from './dom.js';
import { handleAdminError } from './admin_state.js';

const SECTION_META = {
    catalogo: {
        title: '⚙️ Config-as-Code · Catalogo Soluzioni',
        badge: 'Reparto Commerciale / Admin',
        placeholder:
            "Scrivi in testo semplice (es. Aggiungi al catalogo 'Audit Cloud' a € 1.200: controllo sicurezza cloud) oppure incolla YAML/JSON...",
        needsDualByDefault: false,
    },
    policy_rules: {
        title: '⚙️ Config-as-Code · Policy Matrix (PDP)',
        badge: 'Manager Sicurezza / Admin · DUAL APPROVAL',
        placeholder:
            'Scrivi in testo semplice (es. Imposta soglia invoice_create_or_update a 1500 euro con SINGLE_APPROVAL) oppure incolla YAML/JSON...',
        needsDualByDefault: true,
    },
    utenti: {
        title: '⚙️ Config-as-Code · Utenti & Ruoli',
        badge: 'Solo Admin · DUAL APPROVAL su Admin',
        placeholder:
            'Scrivi in testo semplice (es. Promuovi mario.rossi a manager Commerciale) oppure incolla YAML/JSON...',
        needsDualByDefault: true,
    },
};

function renderFeedback(box, { ok, title, detail, yamlText = null }) {
    box.classList.remove('hidden');
    const nodes = [
        el(
            'div',
            { className: 'toolbar-inline spacing-bottom-xs' },
            el('span', {
                className: `badge ${ok ? 'badge-ok' : 'badge-err'}`,
                textContent: ok ? '✅ VERIFICATO / APPLICATO' : '🛡️ BLOCCATO / ERRORE',
            }),
            el('strong', { className: 'small-text', textContent: title })
        ),
        el('p', { className: 'small-text', textContent: detail }),
    ];
    if (yamlText) {
        nodes.push(el('pre', { className: 'preview-content', textContent: yamlText }));
    }
    box.replaceChildren(...nodes);
}

async function caricaSnapshotsSezione(section, tbody) {
    if (!tbody) return;
    try {
        const res = await apiFetch(
            `/api/v1/amministrazione/config/snapshots?section=${encodeURIComponent(section)}&limite=8`,
            {},
            true
        );
        const snaps = res.dati || [];
        tbody.replaceChildren();
        if (!snaps.length) {
            tbody.appendChild(
                el(
                    'tr',
                    {},
                    el('td', {
                        colSpan: 5,
                        className: 'table-empty',
                        textContent: 'Nessuno snapshot salvato per questa sezione.',
                    })
                )
            );
            return;
        }
        snaps.forEach((s) => {
            const btnRollback = el('button', {
                type: 'button',
                className: 'btn btn-danger btn-sm',
                textContent: '↩️ Rollback',
                onClick: async () => {
                    const motivo = prompt(
                        `ROLLBACK SNAPSHOT #${s.id} (DUAL_APPROVAL)\n`
                        + `${s.summary}\n\n`
                        + 'Inserisci motivazione del ripristino (min. 15 caratteri):'
                    );
                    if (motivo === null) return;
                    if (motivo.trim().length < 15) {
                        showToast('Rollback annullato: motivazione troppo corta (min. 15 caratteri).', 'warn');
                        return;
                    }
                    try {
                        await apiFetch(
                            `/api/v1/amministrazione/config/snapshots/${s.id}/rollback`,
                            {
                                method: 'POST',
                                body: JSON.stringify({
                                    conferma_critica: true,
                                    motivo_conferma: motivo.trim(),
                                }),
                            },
                            true
                        );
                        showToast(`Rollback allo snapshot #${s.id} completato!`, 'ok');
                        window.dispatchEvent(new CustomEvent('shq:refresh-config'));
                    } catch (err) {
                        if (handleAdminError(err)) return;
                        showToast(`Rollback bloccato: ${err.message}`, 'err');
                    }
                },
            });

            tbody.appendChild(
                el(
                    'tr',
                    {},
                    el('td', { textContent: `#${s.id}` }),
                    el('td', { textContent: s.created_at || '—' }),
                    el('td', { textContent: s.created_by || '—' }),
                    el('td', { textContent: s.summary || s.source || '—' }),
                    el('td', {}, btnRollback)
                )
            );
        });
    } catch {
        tbody.replaceChildren(
            el(
                'tr',
                {},
                el('td', {
                    colSpan: 5,
                    className: 'table-empty',
                    textContent: 'Snapshot non disponibili per il profilo corrente.',
                })
            )
        );
    }
}

function buildPanelDOM(panelEl, section) {
    if (panelEl.dataset.hydrated === '1') return;
    panelEl.dataset.hydrated = '1';

    const meta = SECTION_META[section] || SECTION_META.catalogo;

    const fileInput = el('input', {
        type: 'file',
        accept: '.yaml,.yml,.json,.txt,.md,.csv,.conf,.cfg,.ini,text/plain',
    });
    const textArea = el('textarea', {
        rows: 5,
        placeholder: meta.placeholder,
    });
    const remoteInput = el('input', {
        type: 'url',
        placeholder: 'https://config.azienda.it/config.yaml (HTTPS + DNS allowlist anti-SSRF)',
    });
    const chkDual = el('input', { type: 'checkbox' });
    const reasonInput = el('input', {
        type: 'text',
        placeholder: 'Motivazione DUAL_APPROVAL (min. 15 caratteri per policy_rules o utenti admin)',
    });
    const dualRow = el(
        'div',
        { className: `form-row ${meta.needsDualByDefault ? '' : 'hidden'}` },
        el(
            'label',
            { className: 'toolbar-inline small-text' },
            chkDual,
            ' Conferma critica (DUAL_APPROVAL)'
        ),
        reasonInput
    );
    const feedbackBox = el('div', { className: 'summary-callout hidden spacing-top-sm' });
    const snapTbody = el('tbody', {});

    const btnExport = el('button', {
        type: 'button',
        className: 'btn btn-sm',
        textContent: '⬇️ Esporta YAML',
        onClick: async () => {
            try {
                const res = await apiFetch(
                    `/api/v1/amministrazione/config/export?section=${encodeURIComponent(section)}&fmt=yaml`,
                    {},
                    true
                );
                textArea.value = res.yaml || '';
                showToast(`Configurazione '${section}' esportata nell'editor.`, 'ok');
            } catch (err) {
                if (handleAdminError(err)) return;
                showToast(`Export negato: ${err.message}`, 'err');
            }
        },
    });

    const btnPreview = el('button', {
        type: 'button',
        className: 'btn btn-sm',
        textContent: '🔍 Anteprima & Verifica Sicurezza',
        onClick: async () => {
            const file = fileInput.files?.[0] || null;
            const rawText = (textArea.value || '').trim();
            if (!file && !rawText) {
                showToast('Carica un file o inserisci un testo/YAML da verificare.', 'warn');
                return;
            }
            try {
                let res;
                if (file) {
                    const fd = new FormData();
                    fd.append('file', file);
                    fd.append('target_section', section);
                    res = await apiFetch('/api/v1/amministrazione/config/preview-file', { method: 'POST', body: fd }, true);
                } else {
                    res = await apiFetch(
                        '/api/v1/amministrazione/config/preview',
                        {
                            method: 'POST',
                            body: JSON.stringify({ content: rawText, format: 'auto', target_section: section }),
                        },
                        true
                    );
                }
                const d = res.dati || {};
                if (d.dual_approval_required) {
                    dualRow.classList.remove('hidden');
                }
                renderFeedback(feedbackBox, {
                    ok: true,
                    title: `Modalità: ${d.detected_mode || 'auto'} · DUAL_APPROVAL: ${d.dual_approval_required ? 'SI' : 'NO'}`,
                    detail: `Diff rilevato: ${JSON.stringify(d.diff || {})}`,
                    yamlText: d.normalized_yaml || '',
                });
            } catch (err) {
                if (handleAdminError(err)) return;
                renderFeedback(feedbackBox, {
                    ok: false,
                    title: 'Verifica sicurezza / schema fallita',
                    detail: err.message,
                });
            }
        },
    });

    const btnApply = el('button', {
        type: 'button',
        className: 'btn btn-primary btn-sm',
        textContent: '🚀 Applica Configurazione',
        onClick: async () => {
            const file = fileInput.files?.[0] || null;
            const rawText = (textArea.value || '').trim();
            if (!file && !rawText) {
                showToast('Carica un file o scrivi una configurazione prima di applicare.', 'warn');
                return;
            }
            try {
                let res;
                if (file) {
                    const fd = new FormData();
                    fd.append('file', file);
                    fd.append('target_section', section);
                    fd.append('conferma_critica', chkDual.checked ? 'true' : 'false');
                    if (reasonInput.value.trim()) {
                        fd.append('motivo_conferma', reasonInput.value.trim());
                    }
                    res = await apiFetch('/api/v1/amministrazione/config/import-file', { method: 'POST', body: fd }, true);
                } else {
                    res = await apiFetch(
                        '/api/v1/amministrazione/config/import',
                        {
                            method: 'POST',
                            body: JSON.stringify({
                                content: rawText,
                                format: 'auto',
                                target_section: section,
                                conferma_critica: chkDual.checked,
                                motivo_conferma: reasonInput.value.trim() || null,
                            }),
                        },
                        true
                    );
                }
                const d = res.dati || {};
                renderFeedback(feedbackBox, {
                    ok: true,
                    title: `Applicata (Snapshot rollback #${d.snapshot_id ?? '—'} · modalità ${d.detected_mode || 'auto'})`,
                    detail: `Elementi aggiornati: ${JSON.stringify(d.applied || {})}`,
                });
                fileInput.value = '';
                showToast(`Configurazione '${section}' applicata!`, 'ok');
                window.dispatchEvent(new CustomEvent('shq:refresh-config'));
            } catch (err) {
                if (handleAdminError(err)) return;
                if (String(err.message || '').includes('DUAL_APPROVAL')) {
                    dualRow.classList.remove('hidden');
                }
                renderFeedback(feedbackBox, {
                    ok: false,
                    title: 'Applicazione bloccata dal backend',
                    detail: err.message,
                });
                showToast(`Configurazione bloccata: ${err.message}`, 'err');
            }
        },
    });

    const btnSyncRemote = el('button', {
        type: 'button',
        className: 'btn btn-sm btn-shrink',
        textContent: '🌐 Sync Remoto',
        onClick: async () => {
            const url = (remoteInput.value || '').trim();
            if (!url) {
                showToast('Inserisci un URL HTTPS in allowlist.', 'warn');
                return;
            }
            try {
                const res = await apiFetch(
                    '/api/v1/amministrazione/config/sync-remote',
                    {
                        method: 'POST',
                        body: JSON.stringify({
                            url,
                            format: 'auto',
                            target_section: section,
                            conferma_critica: chkDual.checked,
                            motivo_conferma: reasonInput.value.trim() || null,
                        }),
                    },
                    true
                );
                const d = res.dati || {};
                renderFeedback(feedbackBox, {
                    ok: true,
                    title: `Sync remoto completato (Snapshot #${d.snapshot_id ?? '—'})`,
                    detail: `Aggiornati: ${JSON.stringify(d.applied || {})}`,
                });
                showToast('Sincronizzazione remota completata!', 'ok');
                window.dispatchEvent(new CustomEvent('shq:refresh-config'));
            } catch (err) {
                if (handleAdminError(err)) return;
                renderFeedback(feedbackBox, {
                    ok: false,
                    title: 'Sync remoto bloccato (Anti-SSRF / Policy)',
                    detail: err.message,
                });
                showToast(`Sync remoto bloccato: ${err.message}`, 'err');
            }
        },
    });

    const btnRefreshSnaps = el('button', {
        type: 'button',
        className: 'btn btn-sm',
        textContent: '🔄 Snapshot',
        onClick: () => caricaSnapshotsSezione(section, snapTbody),
    });

    const snapDetails = el(
        'details',
        { className: 'faq-item spacing-top-sm' },
        el('summary', { textContent: '📜 Cronologia Snapshot SQLite & Rollback' }),
        el(
            'div',
            { className: 'table-wrap spacing-top-xs' },
            el(
                'table',
                {},
                el(
                    'thead',
                    {},
                    el(
                        'tr',
                        {},
                        el('th', { textContent: 'ID' }),
                        el('th', { textContent: 'Data' }),
                        el('th', { textContent: 'Autore' }),
                        el('th', { textContent: 'Riepilogo' }),
                        el('th', { textContent: 'Azione' })
                    )
                ),
                snapTbody
            )
        )
    );

    panelEl.replaceChildren(
        el(
            'div',
            { className: 'card-header' },
            el(
                'div',
                {},
                el('h3', { className: 'small-heading', textContent: meta.title }),
                el('span', { className: 'badge role-badge', textContent: meta.badge })
            ),
            el('div', { className: 'toolbar-inline' }, btnExport, btnRefreshSnaps)
        ),
        el(
            'p',
            {
                className: 'text-muted small-text spacing-bottom-xs',
                textContent:
                    'Carica un file YAML, JSON o qualunque file di testo (.txt, .md, .conf), oppure scrivi le modifiche in linguaggio naturale. Tutti i controlli (SafeLoader, Pydantic extra=forbid, Semantic Firewall, Scope Reparto, Security Floor, PEP) sono attivi.',
            }
        ),
        el(
            'div',
            { className: 'form-row' },
            fileInput,
            btnPreview,
            btnApply
        ),
        el('div', { className: 'form-row' }, textArea),
        dualRow,
        el('div', { className: 'form-row form-row-last' }, remoteInput, btnSyncRemote),
        feedbackBox,
        snapDetails
    );

    panelEl._reloadSnapshots = () => caricaSnapshotsSezione(section, snapTbody);
}

export function inizializzaPannelliConfigAsCode() {
    document.querySelectorAll('.config-as-code-panel[data-config-section]').forEach((panelEl) => {
        const section = panelEl.getAttribute('data-config-section');
        if (!section) return;
        buildPanelDOM(panelEl, section);
        if (panelEl.style.display !== 'none' && typeof panelEl._reloadSnapshots === 'function') {
            panelEl._reloadSnapshots();
        }
    });
}
