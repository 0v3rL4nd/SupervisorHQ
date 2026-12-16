/**
 * Admin workspace coordinator aggregating domain-specific frontend modules.
 */

import { notifySessionExpired } from './session.js';
import { isModuloAbilitato, isUnauthorizedError, pulisciStatoAdminInMemoria } from './admin_state.js';
import { collegaGoogle, sincronizzaInbox, verificaStatoGoogle } from './admin_inbox.js';
import { caricaStoricoChatInterna, inviaChatInterna } from './admin_chat.js';
import { caricaTicket, renderTicket } from './admin_tickets.js';
import { caricaFatture, creaFattura, inizializzaFattureUI } from './admin_billing.js';
import { caricaCatalogoAdmin, creaSoluzioneAdmin } from './admin_catalog.js';
import {
    caricaDocumenti,
    caricaNuovoDocumento,
    reindicizzaKnowledgeBase,
    renderDocumenti,
} from './admin_documents.js';
import {
    cambiaSottoVistaVerbali,
    caricaFileVerbale,
    caricaVerbali,
    inviaVerbaleTesto,
    renderArchivioVerbali,
    renderAzioniVerbali,
} from './admin_minutes.js';
import { caricaAuditSicurezza, esportaAuditSicurezza } from './admin_security.js';
import { caricaPannelloAdminUtenti, caricaPolicyMatrix } from './capabilities_ui.js';
import { inizializzaPannelliConfigAsCode } from './admin_config.js';

export async function caricaTuttiDatiAdmin() {
    const tasks = [verificaStatoGoogle()];

    if (isModuloAbilitato('ticket')) tasks.push(caricaTicket());
    if (isModuloAbilitato('fatture')) tasks.push(caricaFatture());
    if (isModuloAbilitato('catalogo')) tasks.push(caricaCatalogoAdmin());
    if (isModuloAbilitato('documenti')) tasks.push(caricaDocumenti());
    if (isModuloAbilitato('verbali')) tasks.push(caricaVerbali());
    if (isModuloAbilitato('security_siem')) tasks.push(caricaAuditSicurezza());

    const results = await Promise.allSettled(tasks);

    const rejectedAuth = results.find(
        r => r.status === 'rejected' && isUnauthorizedError(r.reason)
    );
    if (rejectedAuth) {
        pulisciStatoAdminInMemoria();
        notifySessionExpired();
    }
}

window.addEventListener('shq:refresh-ops', async () => {
    await Promise.allSettled([
        isModuloAbilitato('ticket') ? caricaTicket() : Promise.resolve(),
        isModuloAbilitato('fatture') ? caricaFatture() : Promise.resolve(),
    ]);
});

window.addEventListener('shq:refresh-after-hitl', async () => {
    await Promise.allSettled([
        isModuloAbilitato('ticket') ? caricaTicket() : Promise.resolve(),
        isModuloAbilitato('fatture') ? caricaFatture() : Promise.resolve(),
        isModuloAbilitato('security_siem') ? caricaAuditSicurezza() : Promise.resolve(),
    ]);
});

window.addEventListener('shq:refresh-config', async () => {
    await Promise.allSettled([
        isModuloAbilitato('catalogo') ? caricaCatalogoAdmin() : Promise.resolve(),
        isModuloAbilitato('policy_view') ? caricaPolicyMatrix() : Promise.resolve(),
        isModuloAbilitato('users_roles_admin') ? caricaPannelloAdminUtenti() : Promise.resolve(),
        isModuloAbilitato('security_siem') ? caricaAuditSicurezza() : Promise.resolve(),
    ]);
    inizializzaPannelliConfigAsCode();
});

export {
    verificaStatoGoogle,
    collegaGoogle,
    sincronizzaInbox,
    caricaStoricoChatInterna,
    inviaChatInterna,
    caricaTicket,
    renderTicket,
    inizializzaFattureUI,
    caricaFatture,
    creaFattura,
    caricaCatalogoAdmin,
    creaSoluzioneAdmin,
    caricaDocumenti,
    renderDocumenti,
    caricaNuovoDocumento,
    reindicizzaKnowledgeBase,
    caricaVerbali,
    renderArchivioVerbali,
    renderAzioniVerbali,
    cambiaSottoVistaVerbali,
    inviaVerbaleTesto,
    caricaFileVerbale,
    caricaAuditSicurezza,
    esportaAuditSicurezza,
};