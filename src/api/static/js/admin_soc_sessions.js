import {
    fetchSicurezzaSessioni,
    revocaSessioneJwt,
    sbloccaAccountLockout,
} from './api.js';
import { renderEmptyRow, renderErrorRow } from './dom.js';
import { haTool } from './session.js';
import { handleAdminError } from './admin_state.js';

export async function caricaSessioniSoc() {
    const tbodySess = document.getElementById('tbody_soc_sessioni');
    const tbodyLock = document.getElementById('tbody_soc_lockouts');
    if (!tbodySess || !tbodyLock) return;

    const canRevoke = haTool('revoca_sessione');
    const canUnlock = haTool('sblocca_account');

    try {
        const res = await fetchSicurezzaSessioni();
        const sessioni = res.sessioni || [];
        const lockouts = res.lockouts || [];

        // 1. Active JWT Sessions Table
        tbodySess.replaceChildren();
        if (!sessioni.length) {
            renderEmptyRow(tbodySess, 5, 'Nessuna sessione attiva registrata.');
        } else {
            sessioni.forEach((s) => {
                const tr = document.createElement('tr');

                const tdUser = document.createElement('td');
                const strong = document.createElement('strong');
                strong.textContent = s.username;
                tdUser.appendChild(strong);
                if (s.is_current) {
                    const curB = document.createElement('span');
                    curB.className = 'badge badge-ok';
                    curB.style.marginLeft = '6px';
                    curB.textContent = 'Sessione corrente';
                    tdUser.appendChild(curB);
                }
                const sub = document.createElement('div');
                sub.className = 'cell-sub';
                sub.textContent = `${s.nome_completo || ''} · ${s.reparto || ''}`;
                tdUser.appendChild(sub);

                const tdIp = document.createElement('td');
                tdIp.textContent = s.ip_address || '-';

                const tdStart = document.createElement('td');
                tdStart.className = 'nowrap';
                tdStart.textContent = s.created_at || '-';

                const tdExp = document.createElement('td');
                tdExp.className = 'nowrap';
                tdExp.textContent = s.expires_at_display || s.expires_at || '-';

                const tdAct = document.createElement('td');
                if (canRevoke && !s.is_current) {
                    const btnRev = document.createElement('button');
                    btnRev.type = 'button';
                    btnRev.className = 'btn btn-danger btn-sm';
                    btnRev.textContent = 'Revoca JWT';
                    btnRev.onclick = async () => {
                        if (!confirm(`Revocare immediatamente la sessione di "${s.username}" (IP ${s.ip_address})?`)) return;
                        try {
                            await revocaSessioneJwt(s.jti);
                            await caricaSessioniSoc();
                        } catch (err) {
                            if (handleAdminError(err)) return;
                            alert(`Errore revoca sessione: ${err.message}`);
                        }
                    };
                    tdAct.appendChild(btnRev);
                } else {
                    tdAct.textContent = s.is_current ? 'Attiva' : 'Sola lettura';
                    tdAct.className = 'text-muted';
                }

                tr.append(tdUser, tdIp, tdStart, tdExp, tdAct);
                tbodySess.appendChild(tr);
            });
        }

        // 2. Account Lockouts Table
        tbodyLock.replaceChildren();
        if (!lockouts.length) {
            renderEmptyRow(tbodyLock, 5, 'Nessun account bloccato o con tentativi sospetti.');
        } else {
            lockouts.forEach((lk) => {
                const tr = document.createElement('tr');

                const tdU = document.createElement('td');
                const stU = document.createElement('strong');
                stU.textContent = lk.username;
                tdU.appendChild(stU);

                const tdAtt = document.createElement('td');
                tdAtt.textContent = `${lk.failed_attempts} / 5`;

                const tdSt = document.createElement('td');
                const b = document.createElement('span');
                b.className = `badge ${lk.is_locked ? 'badge-err' : 'badge-warn'}`;
                b.textContent = lk.is_locked ? `BLOCCATO fino a ${lk.locked_until_display}` : 'Monitorato';
                tdSt.appendChild(b);

                const tdIp = document.createElement('td');
                tdIp.textContent = lk.last_ip || '-';

                const tdAct = document.createElement('td');
                if (canUnlock) {
                    const btnUnl = document.createElement('button');
                    btnUnl.type = 'button';
                    btnUnl.className = 'btn btn-success btn-sm';
                    btnUnl.textContent = 'Sblocca / Azzera';
                    btnUnl.onclick = async () => {
                        try {
                            await sbloccaAccountLockout(lk.username);
                            await caricaSessioniSoc();
                        } catch (err) {
                            if (handleAdminError(err)) return;
                            alert(`Errore sblocco account: ${err.message}`);
                        }
                    };
                    tdAct.appendChild(btnUnl);
                } else {
                    tdAct.textContent = 'Sola lettura';
                    tdAct.className = 'text-muted';
                }

                tr.append(tdU, tdAtt, tdSt, tdIp, tdAct);
                tbodyLock.appendChild(tr);
            });
        }
    } catch (err) {
        if (handleAdminError(err)) return;
        renderErrorRow(tbodySess, 5, `Errore caricamento sessioni SOC: ${err.message}`);
    }
}