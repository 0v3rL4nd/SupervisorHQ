/**
 * Admin employee directory, role/department assignments, and user lifecycle panel (XSS-safe DOM rendering).
 */

import {
    aggiornaAssegnazioniUtente,
    creaUtenteAdmin,
    eliminaUtenteAdmin,
    fetchUtentiAdmin,
} from './api.js';
import { el, renderMessage } from './dom.js';
import { getCurrentCaps } from './session.js';
import { handleAdminError } from './admin_state.js';

const REPARTI_DISPONIBILI = [
    'Direzione',
    'Amministrazione',
    'Commerciale',
    'Assistenza Tecnica',
    'Segreteria',
    'Sicurezza',
];

const RUOLI_DISPONIBILI = ['operatore', 'manager', 'admin'];

function buildSelect(options, className, id = null) {
    const select = el('select', { className, ...(id ? { id } : {}) });
    options.forEach((opt) => {
        select.appendChild(el('option', { value: opt, textContent: opt }));
    });
    return select;
}

function buildCreateUserSection(onReload) {
    const inUser = el('input', {
        type: 'text',
        id: 'new_emp_user',
        placeholder: 'Username (es. luca.neri)',
        className: 'input-compact',
    });
    const inName = el('input', {
        type: 'text',
        id: 'new_emp_name',
        placeholder: 'Nome completo (es. Luca Neri)',
    });
    const inPass = el('input', {
        type: 'password',
        id: 'new_emp_pass',
        placeholder: 'Password (min. 8 car.)',
        className: 'input-compact',
    });
    const selRole = buildSelect(RUOLI_DISPONIBILI, 'select-compact', 'new_emp_role');
    const selDept = buildSelect(REPARTI_DISPONIBILI, 'select-compact', 'new_emp_dept');

    const btnCreate = el('button', {
        type: 'button',
        id: 'btn_create_emp',
        className: 'btn btn-primary btn-sm btn-shrink',
        textContent: '+ Crea Utente',
        onClick: async () => {
            const username = inUser.value.trim();
            const nome_completo = inName.value.trim();
            const password = inPass.value.trim();
            const ruolo = selRole.value;
            const reparto = selDept.value;

            if (!username || !password) {
                alert('Inserisci username e password (almeno 8 caratteri).');
                return;
            }
            try {
                await creaUtenteAdmin({ username, nome_completo, password, ruolo, reparto });
                await onReload();
            } catch (err) {
                if (handleAdminError(err)) return;
                alert(`Errore creazione utente: ${err.message}`);
            }
        },
    });

    return el(
        'div',
        { className: 'upload-zone', style: { marginBottom: '18px' } },
        el('h3', { className: 'small-heading', textContent: 'Crea Nuovo Dipendente' }),
        el('div', { className: 'form-row', style: { marginBottom: '0' } }, inUser, inName, inPass, selRole, selDept, btnCreate)
    );
}

export async function caricaPannelloAdminUtenti() {
    const container = document.getElementById('admin-users-container');
    if (!container) return;

    const currentCaps = getCurrentCaps();

    try {
        const res = await fetchUtentiAdmin();
        const utenti = res.dati || [];
        const createSection = buildCreateUserSection(caricaPannelloAdminUtenti);

        if (!utenti.length) {
            container.replaceChildren(
                createSection,
                el('p', { className: 'table-empty', textContent: 'Nessun dipendente registrato.' })
            );
            return;
        }

        const thead = el(
            'thead',
            {},
            el(
                'tr',
                {},
                el('th', { textContent: 'Utente' }),
                el('th', { textContent: 'Nome' }),
                el('th', { textContent: 'Assegnazioni (Ruolo · Reparto)' }),
                el('th', { textContent: 'Aggiungi Ruolo' }),
                el('th', { textContent: 'Account' })
            )
        );

        const tbody = el('tbody');
        utenti.forEach((u) => {
            const uname = u.username || '';
            const assegnazioni = u.assegnazioni || [];
            const isSelf = uname.toLowerCase() === (currentCaps.username || '').toLowerCase();

            const tdUser = el('td', {}, el('strong', { textContent: uname }));
            const tdName = el('td', { textContent: u.nome_completo || '-' });

            const tdTags = el('td');
            assegnazioni.forEach((a, idx) => {
                const btnRemove = el('button', {
                    type: 'button',
                    className: 'btn-remove-role',
                    title: 'Rimuovi ruolo',
                    textContent: '×',
                    onClick: async () => {
                        if (assegnazioni.length <= 1) {
                            alert('Ogni dipendente deve avere almeno una assegnazione attiva.');
                            return;
                        }
                        const nuove = assegnazioni.filter((_, i) => i !== idx);
                        try {
                            await aggiornaAssegnazioniUtente(uname, nuove);
                            await caricaPannelloAdminUtenti();
                        } catch (err) {
                            if (handleAdminError(err)) return;
                            alert(`Errore rimozione ruolo: ${err.message}`);
                        }
                    },
                });
                const badge = el(
                    'span',
                    { className: 'badge role-badge' },
                    `${a.ruolo} · ${a.reparto} `,
                    btnRemove
                );
                tdTags.append(badge, document.createTextNode(' '));
            });

            const selRuolo = buildSelect(RUOLI_DISPONIBILI, 'sel-ruolo select-compact');
            const selReparto = buildSelect(REPARTI_DISPONIBILI, 'sel-reparto select-compact');
            const btnAdd = el('button', {
                type: 'button',
                className: 'btn btn-primary btn-sm btn-add-role',
                textContent: '+ Aggiungi',
                onClick: async () => {
                    const nuove = [...assegnazioni, { ruolo: selRuolo.value, reparto: selReparto.value }];
                    try {
                        await aggiornaAssegnazioniUtente(uname, nuove);
                        await caricaPannelloAdminUtenti();
                    } catch (err) {
                        if (handleAdminError(err)) return;
                        alert(`Errore aggiornamento ruoli: ${err.message}`);
                    }
                },
            });
            const tdAdd = el('td', {}, el('div', { className: 'toolbar-inline' }, selRuolo, selReparto, btnAdd));

            const tdAccount = el('td');
            if (isSelf) {
                tdAccount.appendChild(el('span', { className: 'text-muted small-text', textContent: 'Account attivo' }));
            } else {
                tdAccount.appendChild(
                    el('button', {
                        type: 'button',
                        className: 'btn btn-danger btn-sm btn-del-user',
                        textContent: 'Elimina',
                        onClick: async () => {
                            if (!confirm(`Eliminare definitivamente l'account "${uname}" e revocare le sue sessioni?`)) return;
                            try {
                                await eliminaUtenteAdmin(uname);
                                await caricaPannelloAdminUtenti();
                            } catch (err) {
                                if (handleAdminError(err)) return;
                                alert(`Errore eliminazione utente: ${err.message}`);
                            }
                        },
                    })
                );
            }

            tbody.appendChild(
                el('tr', { dataset: { username: uname } }, tdUser, tdName, tdTags, tdAdd, tdAccount)
            );
        });

        const table = el('table', { className: 'data-table' }, thead, tbody);
        container.replaceChildren(createSection, table);
    } catch (err) {
        if (handleAdminError(err)) return;
        renderMessage(container, `Errore caricamento utenti: ${err.message}`, 'text-err');
    }
}