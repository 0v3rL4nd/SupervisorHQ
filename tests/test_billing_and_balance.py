"""Unit and API tests for unified ATTIVA/PASSIVA invoice management and company balance calculations."""

from __future__ import annotations

import sqlite3

import pytest
from fastapi.testclient import TestClient

from src.api.server import app
from src.core.db.schema import ensure_fatture_table
from src.core.security import crea_token
from src.tools import billing_tools as bt


def test_direction_normalization_and_prefixes(isolated_db):
    f_in = bt.emetti_nuova_fattura(1000.0, email_cliente="cliente@acme.it", direzione="ATTIVA", descrizione="Licenze")
    f_out = bt.emetti_nuova_fattura(400.0, email_cliente="fornitore@cloud.it", direzione="PASSIVA", descrizione="Server")
    f_in_alias = bt.emetti_nuova_fattura(200.0, direzione="ENTRATA")
    f_out_alias = bt.emetti_nuova_fattura(150.0, direzione="USCITA")

    assert f_in["direzione"] == "ATTIVA"
    assert f_in["flusso_cassa"] == "ENTRATA"
    assert f_in["numero_fattura"].startswith("FA-")

    assert f_out["direzione"] == "PASSIVA"
    assert f_out["flusso_cassa"] == "USCITA"
    assert f_out["numero_fattura"].startswith("FP-")

    assert f_in_alias["direzione"] == "ATTIVA"
    assert f_out_alias["direzione"] == "PASSIVA"


def test_legacy_db_migration_preserves_meaning(tmp_path):
    db_file = tmp_path / "legacy_fatture.db"
    conn = sqlite3.connect(str(db_file))
    conn.execute(
        """
        CREATE TABLE fatture (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            numero_fattura TEXT UNIQUE NOT NULL,
            importo REAL NOT NULL,
            stato TEXT NOT NULL DEFAULT 'DA_PAGARE',
            direzione TEXT NOT NULL DEFAULT 'USCITA'
        )
        """
    )
    conn.execute("INSERT INTO fatture (numero_fattura, importo, stato, direzione) VALUES ('FA-2026/001', 1200, 'PAGATA', 'USCITA')")
    conn.execute("INSERT INTO fatture (numero_fattura, importo, stato, direzione) VALUES ('FP-2026/001', 350, 'PAGATA', 'ENTRATA')")
    conn.commit()

    ensure_fatture_table(conn)
    conn.commit()
    rows = {r[0]: r[1] for r in conn.execute("SELECT numero_fattura, direzione FROM fatture").fetchall()}
    conn.close()

    assert rows["FA-2026/001"] == "ATTIVA"
    assert rows["FP-2026/001"] == "PASSIVA"


def test_balance_calculation_separates_inflows_and_outflows(isolated_db):
    # Active (Entrate +): 1000 paid, 500 unpaid
    fa1 = bt.emetti_nuova_fattura(1000.0, email_cliente="c1@test.it", direzione="ATTIVA")
    bt.emetti_nuova_fattura(500.0, email_cliente="c2@test.it", direzione="ATTIVA")
    bt.registra_pagamento_fattura(fa1["numero_fattura"], 1000.0)

    # Passive (Uscite -): 1200 paid, 200 unpaid
    fp1 = bt.emetti_nuova_fattura(1200.0, email_cliente="f1@forn.it", direzione="PASSIVA")
    bt.emetti_nuova_fattura(200.0, email_cliente="f2@forn.it", direzione="PASSIVA")
    bt.registra_pagamento_fattura(fp1["numero_fattura"], 1200.0)

    bil = bt.calcola_bilancio_fatture()
    assert bil["entrate_incassate"] == pytest.approx(1000.0)
    assert bil["entrate_da_incassare"] == pytest.approx(500.0)
    assert bil["entrate_totali"] == pytest.approx(1500.0)
    assert bil["uscite_pagate"] == pytest.approx(1200.0)
    assert bil["uscite_da_pagare"] == pytest.approx(200.0)
    assert bil["uscite_totali"] == pytest.approx(1400.0)

    # Realized cash balance is negative (-200), projected balance is positive (+100)
    assert bil["saldo_cassa_netto"] == pytest.approx(-200.0)
    assert bil["saldo_previsionale"] == pytest.approx(100.0)
    assert bil["tasso_incasso_pct"] == 67
    assert bil["n_attive_pagate"] == 1
    assert bil["n_attive_aperte"] == 1
    assert bil["n_passive_pagate"] == 1
    assert bil["n_passive_aperte"] == 1


def test_billing_api_filters_preserve_global_balance_and_support_edit(isolated_db):
    token = crea_token("elena.conti", "manager", ip_address="127.0.0.1")
    headers = {"Authorization": f"Bearer {token}"}

    with TestClient(app) as client:
        r1 = client.post(
            "/api/v1/amministrazione/fatture/nuova",
            headers=headers,
            json={"importo": 800.0, "direzione": "ATTIVA", "email_cliente": "cli@test.it", "descrizione": "Consulenza"},
        )
        assert r1.status_code == 200
        num_in = r1.json()["numero_fattura"]

        r2 = client.post(
            "/api/v1/amministrazione/fatture/nuova",
            headers=headers,
            json={"importo": 300.0, "direzione": "PASSIVA", "email_cliente": "host@cloud.it", "descrizione": "Hosting"},
        )
        assert r2.status_code == 200
        num_out = r2.json()["numero_fattura"]

        # Settle active invoice
        assert client.post(
            "/api/v1/amministrazione/fatture/paga",
            headers=headers,
            json={"numero_fattura": num_in, "importo_pagato": "800"},
        ).status_code == 200

        # Filtering by PASSIVA returns only passive row, but global `bilancio` includes BOTH!
        r_filtered = client.get("/api/v1/amministrazione/fatture?direzione=PASSIVA", headers=headers)
        assert r_filtered.status_code == 200
        body = r_filtered.json()
        assert len(body["dati"]) == 1
        assert body["dati"][0]["numero_fattura"] == num_out
        assert body["dati"][0]["importo_firmato"] == pytest.approx(-300.0)
        assert body["bilancio"]["entrate_incassate"] == pytest.approx(800.0)
        assert body["bilancio"]["uscite_da_pagare"] == pytest.approx(300.0)
        assert body["bilancio"]["saldo_cassa_netto"] == pytest.approx(800.0)
        assert body["bilancio"]["saldo_previsionale"] == pytest.approx(500.0)

        # Dedicated /bilancio endpoint
        r_bil = client.get("/api/v1/amministrazione/bilancio", headers=headers)
        assert r_bil.status_code == 200
        assert r_bil.json()["dati"]["saldo_previsionale"] == pytest.approx(500.0)

        # Edit description + direction + status via PUT
        r_put = client.put(
            f"/api/v1/amministrazione/fatture/{num_out}",
            headers=headers,
            json={"importo": 250.0, "stato": "PAGATA", "direzione": "PASSIVA", "descrizione": "Hosting rinnovato"},
        )
        assert r_put.status_code == 200

        r_after = client.get("/api/v1/amministrazione/bilancio", headers=headers)
        assert r_after.json()["dati"]["saldo_cassa_netto"] == pytest.approx(550.0)
