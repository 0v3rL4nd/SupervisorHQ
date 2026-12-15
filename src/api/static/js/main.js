import { apiFetch, checkActiveSession, getToken, setToken, clearToken, fetchCapabilities } from './api.js';
import { showToast } from './dom.js';
import { clearCurrentCaps } from './session.js';
import {
    caricaCatalogoClienti,
    inizializzaEventiClient,
} from './client.js?v=20261215b';
import {
    applicaCapabilitiesUI,
    caricaPolicyMatrix,
    renderPolicyMatrix,
    ripristinaPolicyDefault,
    caricaSessioniSoc,
} from './capabilities_ui.js';
import {
    aggiornaChipAllegatoAdmin,
    caricaStoricoChatInterna,
    impostaModalitaChatAdmin,
} from './admin_chat.js';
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

function aggiornaStatoNavbar(vistaAttiva = null) {
    const isAuth = Boolean(getToken());
    const btnLogout = document.getElementById('btn_logout');
    const navPill = document.getElementById('nav_user_pill');
    if (btnLogout) btnLogout.classList.toggle('hidden', !isAuth);
    if (navPill && !isAuth) navPill.classList.add('hidden');

    if (vistaAttiva) {
        document.getElementById('btn_vista_clienti')?.classList.toggle('active', vistaAttiva === 'view_client');
        document.getElementById('btn_vista_admin')?.classList.toggle(
            'active',
            vistaAttiva === 'view_admin' || vistaAttiva === 'view_login'
        );
    }
}

export function mostraVista(nome) {
    ['view_client', 'view_login', 'view_admin'].forEach((id) => {
        document.getElementById(id)?.classList.add('hidden');
    });
    document.getElementById(nome)?.classList.remove('hidden');
    aggiornaStatoNavbar(nome);

    if (nome === 'view_login') {
        window.setTimeout(() => document.getElementById('login_user')?.focus(), 40);
    }
}

const SIDEBAR_COLLAPSED_KEY = 'shq_sidebar_collapsed';

function isMobileViewport() {
    return window.matchMedia('(max-width: 960px)').matches;
}

function aggiornaBottoneMenu() {
    const appShell = document.getElementById('view_admin');
    const sidebar = document.getElementById('admin_sidebar');
    const toggle = document.getElementById('btn_mobile_menu');
    if (!toggle) return;

    const isOpen = isMobileViewport()
        ? Boolean(sidebar?.classList.contains('sidebar-open'))
        : !Boolean(appShell?.classList.contains('sidebar-collapsed'));

    toggle.setAttribute('aria-expanded', isOpen ? 'true' : 'false');
    toggle.textContent = isOpen ? '✕ Chiudi Menu' : '☰ Apri Menu';
}

function chiudiMenuMobile() {
    const sidebar = document.getElementById('admin_sidebar');
    sidebar?.classList.remove('sidebar-open');
    aggiornaBottoneMenu();
}

function toggleSidebarMenu() {
    const appShell = document.getElementById('view_admin');
    const sidebar = document.getElementById('admin_sidebar');
    if (isMobileViewport()) {
        sidebar?.classList.toggle('sidebar-open');
    } else if (appShell) {
        const collapsed = appShell.classList.toggle('sidebar-collapsed');
        try {
            localStorage.setItem(SIDEBAR_COLLAPSED_KEY, collapsed ? '1' : '0');
        } catch {
            // Ignore storage restrictions
        }
    }
    aggiornaBottoneMenu();
}

function attivaTab(tabId, { skipRefresh = false } = {}) {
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
    chiudiMenuMobile();

    if (skipRefresh) return;
    if (tabId === 'tab_chat') {
        caricaStoricoChatInterna();
    }
    if (tabId === 'tab_blackboard_crm') {
        caricaBlackboardECrm();
    }
    if (tabId === 'tab_hitl' || tabId === 'tab_verbali') {
        caricaVerbali();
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

async function eseguiLogin(e = null) {
    if (e) e.preventDefault();
    const userInput = document.getElementById('login_user');
    const passInput = document.getElementById('login_pass');
    const btn = document.getElementById('btn_do_login');
    const err = document.getElementById('login_err');

    const username = (userInput?.value || '').trim();
    const password = (passInput?.value || '').trim();
    if (err) err.textContent = '';

    if (!username || !password) {
        if (err) err.textContent = 'Inserisci username e password.';
        return;
    }

    if (btn) {
        btn.disabled = true;
        btn.textContent = 'Accesso in corso...';
    }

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
        if (passInput) passInput.value = '';
        mostraVista('view_admin');
        await caricaWorkspaceDipendente();
        showToast(`Benvenuto, ${res.nome || res.username}!`, 'ok');
    } catch (ex) {
        if (err) err.textContent = ex.message;
    } finally {
        if (btn) {
            btn.disabled = false;
            btn.textContent = 'Accedi al Workspace';
        }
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
        const sidebarUser = document.getElementById('sidebar_user_name');
        if (sidebarUser) sidebarUser.textContent = '—';
        mostraVista('view_client');
        showToast('Sessione chiusa correttamente.', 'info');
    }
}

window.addEventListener('shq:unauthorized', (e) => {
    gestisciSessioneScaduta(e?.detail?.message);
});

document.addEventListener('DOMContentLoaded', async () => {
    applicaTema(localStorage.getItem('shq_theme') || 'dark');

    document.getElementById('btn_theme_toggle')?.addEventListener('click', () => {
        const current = document.documentElement.getAttribute('data-theme') || 'dark';
        applicaTema(current === 'dark' ? 'light' : 'dark');
    });

    caricaCatalogoClienti();
    inizializzaEventiClient();
    inizializzaFattureUI();

    const params = new URLSearchParams(window.location.search);
    if (params.get('google_connected') === '1') {
        window.history.replaceState({}, document.title, window.location.pathname);
        const session = await checkActiveSession();
        if (session) {
            mostraVista('view_admin');
            await caricaWorkspaceDipendente();
            showToast('Account Google collegato con successo!', 'ok');
        } else {
            mostraVista('view_login');
            showToast('Account Google collegato! Accedi per continuare.', 'ok');
        }
    } else {
        mostraVista('view_client');
        checkActiveSession().then((s) => {
            if (s) aggiornaStatoNavbar('view_client');
        });
    }

    const vaiPortaleClienti = () => {
        mostraVista('view_client');
        caricaCatalogoClienti();
    };
    document.getElementById('btn_brand_home')?.addEventListener('click', vaiPortaleClienti);
    document.getElementById('btn_vista_clienti')?.addEventListener('click', vaiPortaleClienti);

    document.getElementById('btn_vista_admin')?.addEventListener('click', async () => {
        const session = await checkActiveSession();
        if (session) {
            mostraVista('view_admin');
            await caricaWorkspaceDipendente();
        } else {
            mostraVista('view_login');
        }
    });

    document.getElementById('btn_logout')?.addEventListener('click', eseguiLogout);
    document.getElementById('login_form')?.addEventListener('submit', eseguiLogin);

    document.getElementById('btn_toggle_pass')?.addEventListener('click', () => {
        const passInput = document.getElementById('login_pass');
        const toggleBtn = document.getElementById('btn_toggle_pass');
        if (!passInput) return;
        const showing = passInput.type === 'text';
        passInput.type = showing ? 'password' : 'text';
        if (toggleBtn) toggleBtn.textContent = showing ? '👁️' : '🙈';
    });

    try {
        if (localStorage.getItem(SIDEBAR_COLLAPSED_KEY) === '1') {
            document.getElementById('view_admin')?.classList.add('sidebar-collapsed');
        }
    } catch {
        // Ignore storage restrictions
    }
    aggiornaBottoneMenu();

    document.getElementById('btn_mobile_menu')?.addEventListener('click', toggleSidebarMenu);
    window.addEventListener('resize', aggiornaBottoneMenu);

    document.getElementById('btn_collega_google')?.addEventListener('click', collegaGoogle);

    document.querySelectorAll('.tab-btn').forEach((btn) => {
        btn.addEventListener('click', () => {
            if (!btn.dataset.tab) return;
            attivaTab(btn.dataset.tab);
        });
    });

    document.querySelectorAll('.bento-clickable[data-jump-tab]').forEach((card) => {
        card.addEventListener('click', () => {
            const targetTab = card.dataset.jumpTab;
            if (!targetTab) return;
            const tabBtn = document.querySelector(`.tab-btn[data-tab="${targetTab}"]`);
            if (tabBtn && tabBtn.style.display !== 'none') {
                attivaTab(targetTab);
            }
        });
    });

    // Quick shortcut from HITL Bento widget -> opens dedicated HITL action queue tab
    document.getElementById('btn_goto_verbali')?.addEventListener('click', (e) => {
        e.stopPropagation();
        attivaTab('tab_hitl');
    });

    window.addEventListener('shq:open-hitl', (e) => {
        const verbaleId = e?.detail?.verbaleId ?? null;
        attivaTab('tab_hitl', { skipRefresh: verbaleId !== null });
        if (verbaleId !== null) {
            const selStato = document.getElementById('filtro_azioni_stato');
            if (selStato) selStato.value = 'TUTTE';
            const selOrigine = document.getElementById('filtro_azioni_origine');
            if (selOrigine) selOrigine.value = 'TUTTE';
        }
        renderAzioniVerbali(verbaleId);
    });

    // Meeting Minutes & dedicated HITL queue filters
    document.getElementById('verbali_subview_select')?.addEventListener('change', (e) => {
        cambiaSottoVistaVerbali(e.target.value);
    });
    document.getElementById('btn_refresh_hitl')?.addEventListener('click', caricaVerbali);
    document.getElementById('filtro_azioni_stato')?.addEventListener('change', () => renderAzioniVerbali());
    document.getElementById('filtro_azioni_tipo')?.addEventListener('change', () => renderAzioniVerbali());
    document.getElementById('filtro_azioni_origine')?.addEventListener('change', () => renderAzioniVerbali());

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
    document.getElementById('chat_file_input')?.addEventListener('change', () => {
        aggiornaChipAllegatoAdmin();
        const file = document.getElementById('chat_file_input')?.files?.[0];
        if (file) showToast(`Allegato pronto: ${file.name}`, 'info');
    });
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

    document.querySelectorAll('#admin_chat_mode .mode-btn').forEach((btn) => {
        btn.addEventListener('click', () => {
            impostaModalitaChatAdmin(btn.dataset.mode || 'auto');
        });
    });

    document.querySelectorAll('.chip-chat').forEach((chip) => {
        chip.addEventListener('click', () => {
            const chipMode = chip.dataset.chipMode || null;
            if (chipMode) impostaModalitaChatAdmin(chipMode);
            inviaChatInterna(chip.dataset.q, chipMode);
        });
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

    document.addEventListener('keydown', (e) => {
        if (e.key === 'Escape') {
            ['verbale_anteprima', 'bb_dettaglio_box', 'crm_dettaglio_box'].forEach((id) => {
                document.getElementById(id)?.classList.add('hidden');
            });
            chiudiMenuMobile();
        }
    });
});
