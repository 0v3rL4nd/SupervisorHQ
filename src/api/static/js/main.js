import { apiFetch, getToken, setToken, clearToken } from './api.js';
import { caricaCatalogoClienti, inviaPraticaCliente } from './client.js';
import {
    caricaTuttiDatiAdmin,
    sincronizzaInbox,
    caricaTicket,
    renderTicket,
    creaFattura,
    creaSoluzioneAdmin,
    inviaChatInterna,
    collegaGoogle,
    caricaVerbali,
    renderArchivioVerbali,
    inviaVerbaleTesto,
    caricaFileVerbale,
    caricaAuditSicurezza,
    esportaAuditSicurezza,
} from './admin.js';

function aggiornaPulsanteLogout() {
    const btnLogout = document.getElementById('btn_logout');
    if (btnLogout) {
        btnLogout.classList.toggle('hidden', !Boolean(getToken()));
    }
}

export function mostraVista(nome) {
    ['view_client', 'view_login', 'view_admin'].forEach((id) => {
        document.getElementById(id)?.classList.add('hidden');
    });
    document.getElementById(nome)?.classList.remove('hidden');
    aggiornaPulsanteLogout();
}

export function gestisciSessioneScaduta(
    messaggio = 'Sessione scaduta o revocata. Effettua nuovamente il login.'
) {
    clearToken();
    mostraVista('view_login');
    const err = document.getElementById('login_err');
    if (err) {
        err.textContent = messaggio;
    }
}

async function eseguiLogin() {
    const username = document.getElementById('login_user').value.trim();
    const password = document.getElementById('login_pass').value.trim();
    const err = document.getElementById('login_err');
    if (err) err.textContent = '';

    try {
        const res = await apiFetch(
            '/api/v1/auth/login',
            {
                method: 'POST',
                body: JSON.stringify({ username, password }),
            },
            false
        );
        setToken(res.access_token);
        mostraVista('view_admin');
        await caricaTuttiDatiAdmin();
    } catch (e) {
        if (err) err.textContent = e.message;
    }
}

async function eseguiLogout() {
    try {
        if (getToken()) {
            await apiFetch('/api/v1/auth/logout', { method: 'POST' }, true);
        }
    } catch {
        // Procede comunque con la pulizia della sessione locale
    } finally {
        clearToken();
        mostraVista('view_client');
    }
}

window.addEventListener('shq:unauthorized', () => {
    gestisciSessioneScaduta();
});

document.addEventListener('DOMContentLoaded', () => {
    mostraVista('view_client');
    caricaCatalogoClienti();

    document.getElementById('btn_vista_clienti')?.addEventListener('click', () => {
        mostraVista('view_client');
        caricaCatalogoClienti();
    });

    document.getElementById('btn_vista_admin')?.addEventListener('click', async () => {
        if (getToken()) {
            mostraVista('view_admin');
            await caricaTuttiDatiAdmin();
        } else {
            mostraVista('view_login');
        }
    });

    document.getElementById('btn_logout')?.addEventListener('click', eseguiLogout);
    document.getElementById('btn_invia_pratica')?.addEventListener('click', inviaPraticaCliente);
    document.getElementById('btn_do_login')?.addEventListener('click', eseguiLogin);
    document.getElementById('btn_collega_google')?.addEventListener('click', collegaGoogle);

    document.querySelectorAll('.tab-btn').forEach((btn) => {
        btn.addEventListener('click', () => {
            if (!btn.dataset.tab) return;
            document.querySelectorAll('.tab-btn').forEach((b) => b.classList.remove('active'));
            document.querySelectorAll('.admin-panel').forEach((p) => p.classList.add('hidden'));
            btn.classList.add('active');
            document.getElementById(btn.dataset.tab)?.classList.remove('hidden');
        });
    });

    document.getElementById('btn_sync_inbox')?.addEventListener('click', sincronizzaInbox);
    document.getElementById('btn_refresh_ticket')?.addEventListener('click', caricaTicket);
    document.getElementById('filtro_ticket')?.addEventListener('change', renderTicket);
    document.getElementById('btn_crea_fattura')?.addEventListener('click', creaFattura);
    document.getElementById('btn_crea_soluzione')?.addEventListener('click', creaSoluzioneAdmin);
    document.getElementById('btn_send_chat')?.addEventListener('click', () => inviaChatInterna());
    document.getElementById('btn_refresh_verbali')?.addEventListener('click', caricaVerbali);
    document.getElementById('btn_analizza_verbale')?.addEventListener('click', inviaVerbaleTesto);
    document.getElementById('btn_upload_verbale')?.addEventListener('click', caricaFileVerbale);
    document.getElementById('filtro_verbali')?.addEventListener('input', renderArchivioVerbali);
    document.getElementById('btn_refresh_audit')?.addEventListener('click', caricaAuditSicurezza);
    document.getElementById('btn_export_audit_csv')?.addEventListener('click', () => esportaAuditSicurezza('csv'));
    document.getElementById('btn_export_audit_json')?.addEventListener('click', () => esportaAuditSicurezza('json'));
    document.getElementById('btn_chiudi_anteprima')?.addEventListener('click', () => {
        document.getElementById('verbale_anteprima')?.classList.add('hidden');
    });

    document.querySelectorAll('.chip-chat').forEach((chip) => {
        chip.addEventListener('click', () => inviaChatInterna(chip.dataset.q));
    });
});
