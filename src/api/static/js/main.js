import { apiFetch, getToken, setToken, clearToken, fetchCapabilities } from './api.js';
import { clearCurrentCaps } from './session.js';
import {
    caricaCatalogoClienti,
    inviaPraticaCliente,
    inizializzaEventiClient,
} from './client.js';
import {
    applicaCapabilitiesUI,
    caricaPolicyMatrix,
    renderPolicyMatrix,
    ripristinaPolicyDefault,
    caricaSessioniSoc,
} from './capabilities_ui.js';
import { caricaStoricoChatInterna } from './admin_chat.js';
import {
    caricaTuttiDatiAdmin,
    sincronizzaInbox,
    caricaTicket,
    renderTicket,
    inizializzaFattureUI,
    creaFattura,
    creaSoluzioneAdmin,
    caricaDocumenti,
    renderDocumenti,
    caricaNuovoDocumento,
    inviaChatInterna,
    collegaGoogle,
    caricaVerbali,
    renderArchivioVerbali,
    renderAzioniVerbali,
    cambiaSottoVistaVerbali,
    inviaVerbaleTesto,
    caricaFileVerbale,
    caricaAuditSicurezza,
    esportaAuditSicurezza,
    reindicizzaKnowledgeBase,
} from './admin.js';

import {
    caricaBlackboardECrm,
    caricaBlackboard,
    renderBlackboard,
    caricaCrmClienti,
    renderCrmClienti,
    salvaClienteCrm,
} from './admin_blackboard_crm.js';

/* --- TEMA DARK / LIGHT --- */
function applicaTema(tema) {
    document.documentElement.setAttribute('data-theme', tema);
    localStorage.setItem('shq_theme', tema);
    const btn = document.getElementById('btn_theme_toggle');
    if (btn) {
        btn.textContent = tema === 'dark' ? '☀️ Chiaro' : '🌙 Scuro';
    }
}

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

function attivaTab(tabId) {
    let titolo = '';
    document.querySelectorAll('.tab-btn').forEach((b) => {
        const isTarget = b.dataset.tab === tabId;
        b.classList.toggle('active', isTarget);
        if (isTarget && b.dataset.title) {
            titolo = b.dataset.title;
        }
    });
    document.querySelectorAll('.admin-panel').forEach((p) => {
        p.classList.toggle('hidden', p.id !== tabId);
    });
    const titleEl = document.getElementById('active_section_title');
    if (titleEl && titolo) {
        titleEl.textContent = titolo;
    }
    if (tabId === 'tab_chat') {
        caricaStoricoChatInterna();
    }
    if (tabId === 'tab_blackboard_crm') {
        caricaBlackboardECrm();
    }
}

async function caricaWorkspaceDipendente() {
    try {
        const resCaps = await fetchCapabilities();
        if (resCaps?.dati) {
            applicaCapabilitiesUI(resCaps.dati);
        }
    } catch (e) {
        console.warn('Impossibile caricare capabilities:', e);
    }

    const primoTabVisibile = Array.from(document.querySelectorAll('.tab-btn[data-tab]')).find(
        (btn) => btn.style.display !== 'none'
    );
    if (primoTabVisibile?.dataset.tab) {
        attivaTab(primoTabVisibile.dataset.tab);
    }

    await caricaTuttiDatiAdmin();
}

export function gestisciSessioneScaduta(
    messaggio = 'Sessione scaduta o revocata. Effettua nuovamente il login.'
) {
    clearToken();
    clearCurrentCaps();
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
        await caricaWorkspaceDipendente();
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
        // Proceed with local cleanup even if backend logout fails
    } finally {
        clearToken();
        clearCurrentCaps();
        mostraVista('view_client');
    }
}

window.addEventListener('shq:unauthorized', (e) => {
    gestisciSessioneScaduta(e?.detail?.message);
});

document.addEventListener('DOMContentLoaded', () => {
    applicaTema(localStorage.getItem('shq_theme') || 'dark');

    document.getElementById('btn_theme_toggle')?.addEventListener('click', () => {
        const current = document.documentElement.getAttribute('data-theme') || 'dark';
        applicaTema(current === 'dark' ? 'light' : 'dark');
    });

    mostraVista('view_client');
    caricaCatalogoClienti();
    inizializzaEventiClient();
    inizializzaFattureUI();

    document.getElementById('btn_vista_clienti')?.addEventListener('click', () => {
        mostraVista('view_client');
        caricaCatalogoClienti();
    });

    document.getElementById('btn_vista_admin')?.addEventListener('click', async () => {
        if (getToken()) {
            mostraVista('view_admin');
            await caricaWorkspaceDipendente();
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
            attivaTab(btn.dataset.tab);
        });
    });

    // Quick shortcut from HITL Bento widget -> opens HITL action queue
    document.getElementById('btn_goto_verbali')?.addEventListener('click', () => {
        attivaTab('tab_verbali');
        cambiaSottoVistaVerbali('sub_verbali_coda');
    });

    // Meeting Minutes & HITL subview selectors
    document.getElementById('verbali_subview_select')?.addEventListener('change', (e) => {
        cambiaSottoVistaVerbali(e.target.value);
    });
    document.getElementById('filtro_azioni_stato')?.addEventListener('change', () => renderAzioniVerbali());
    document.getElementById('filtro_azioni_tipo')?.addEventListener('change', () => renderAzioniVerbali());

    // Company Documents Archive
    document.getElementById('btn_refresh_documenti')?.addEventListener('click', caricaDocumenti);
    document.getElementById('btn_upload_documento')?.addEventListener('click', caricaNuovoDocumento);
    document.getElementById('filtro_documenti')?.addEventListener('input', renderDocumenti);

    document.getElementById('btn_sync_inbox')?.addEventListener('click', sincronizzaInbox);
    document.getElementById('btn_refresh_ticket')?.addEventListener('click', caricaTicket);
    document.getElementById('filtro_ticket')?.addEventListener('change', renderTicket);
    document.getElementById('btn_crea_fattura')?.addEventListener('click', creaFattura);
    document.getElementById('btn_crea_soluzione')?.addEventListener('click', creaSoluzioneAdmin);
    document.getElementById('btn_send_chat')?.addEventListener('click', () => inviaChatInterna());
    document.getElementById('btn_refresh_chat_storico')?.addEventListener('click', caricaStoricoChatInterna);
    document.getElementById('chat_input')?.addEventListener('keydown', (e) => {
        if (e.key === 'Enter' && !e.shiftKey) {
            e.preventDefault();
            inviaChatInterna();
        }
    });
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

    // SOC: Sessioni JWT, Lockout & Policy Matrix
    document.getElementById('btn_refresh_sessioni_soc')?.addEventListener('click', caricaSessioniSoc);
    document.getElementById('filtro_policy')?.addEventListener('input', renderPolicyMatrix);
    document.getElementById('btn_refresh_policy')?.addEventListener('click', caricaPolicyMatrix);
    document.getElementById('btn_reset_policy')?.addEventListener('click', ripristinaPolicyDefault);

    document.getElementById('btn_reindex_kb')?.addEventListener('click', reindicizzaKnowledgeBase);

    document.getElementById('btn_refresh_blackboard')?.addEventListener('click', caricaBlackboard);
    document.getElementById('filtro_blackboard')?.addEventListener('input', renderBlackboard);
    document.getElementById('btn_chiudi_bb_dettaglio')?.addEventListener('click', () => {
        document.getElementById('bb_dettaglio_box')?.classList.add('hidden');
    });
    document.getElementById('btn_refresh_crm')?.addEventListener('click', caricaCrmClienti);
    document.getElementById('filtro_crm')?.addEventListener('input', renderCrmClienti);
    document.getElementById('btn_salva_crm')?.addEventListener('click', salvaClienteCrm);
    document.getElementById('btn_chiudi_crm_dettaglio')?.addEventListener('click', () => {
        document.getElementById('crm_dettaglio_box')?.classList.add('hidden');
    });
});