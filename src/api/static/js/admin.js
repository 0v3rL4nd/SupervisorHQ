import { gestisciSessioneScaduta } from './main.js';
import { isModuloAbilitato, isUnauthorizedError, pulisciStatoAdminInMemoria } from './admin_state.js';
import { collegaGoogle, inviaChatInterna, sincronizzaInbox, verificaStatoGoogle } from './admin_inbox_chat.js';
import {
    caricaCatalogoAdmin,
    caricaFatture,
    caricaTicket,
    creaFattura,
    creaSoluzioneAdmin,
    renderTicket,
} from './admin_operations.js';
import {
    cambiaSottoVistaVerbali,
    caricaDocumenti,
    caricaFileVerbale,
    caricaNuovoDocumento,
    caricaVerbali,
    inviaVerbaleTesto,
    reindicizzaKnowledgeBase,
    renderArchivioVerbali,
    renderAzioniVerbali,
    renderDocumenti,
} from './admin_docs_verbali.js';
import { caricaAuditSicurezza, esportaAuditSicurezza } from './admin_security.js';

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
        gestisciSessioneScaduta();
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

export {
    verificaStatoGoogle,
    collegaGoogle,
    sincronizzaInbox,
    inviaChatInterna,
    caricaTicket,
    renderTicket,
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