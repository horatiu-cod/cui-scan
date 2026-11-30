"""Teste pentru clientul ANAF v9 si normalizarea CUI."""

import httpx
import pytest
import respx

from cui_scan.clients.anaf import AnafClient, normalize_cui


def test_normalize_cui_valid_with_ro_prefix() -> None:
    cui, valid = normalize_cui("RO 14399840")
    assert cui == 14399840
    assert valid is True


def test_normalize_cui_invalid_format() -> None:
    with pytest.raises(ValueError):
        normalize_cui("ABC-123")
    with pytest.raises(ValueError):
        normalize_cui("1")


@pytest.mark.asyncio
@respx.mock
async def test_fetch_fiscal_v9_parses_full_profile() -> None:
    respx.post("https://webservicesp.anaf.ro/api/PlatitorTvaRest/v9/tva").mock(
        return_value=httpx.Response(
            200,
            json={
                "found": [
                    {
                        "date_generale": {
                            "data": "2026-11-30",
                            "cui": 14399840,
                            "denumire": "DANTE INTERNATIONAL SA",
                            "adresa": "BUCURESTI, SECTOR 2",
                            "nrRegCom": "J2002000372404",
                            "cod_CAEN": "4754",
                            "stare_inregistrare": "INREGISTRAT",
                            "statusRO_e_Factura": True,
                            "data_inreg_Reg_RO_e_Factura": "2024-01-01",
                        },
                        "inregistrare_scop_Tva": {
                            "scpTVA": True,
                            "perioade_TVA": [
                                {
                                    "data_inceput_ScpTVA": "2002-02-01",
                                    "data_sfarsit_ScpTVA": "",
                                    "data_anul_imp_ScpTVA": "",
                                    "mesaj_ScpTVA": "Platitor TVA",
                                }
                            ],
                        },
                        "inregistrare_RTVAI": {"statusTvaIncasare": False},
                        "stare_inactiv": {"statusInactivi": False, "dataInactivare": ""},
                        "inregistrare_SplitTVA": {"statusSplitTVA": True, "dataInceputSplitTVA": "2018-01-01"},
                    }
                ]
            },
        )
    )

    client = AnafClient()
    res = await client.fetch_fiscal_v9(14399840, target_date="2026-11-30")
    assert res.found is True
    assert res.denumire == "DANTE INTERNATIONAL SA"
    assert res.platitor_tva is True
    assert res.e_factura_inregistrat is True
    assert res.split_tva is True
    assert res.este_inactiv is False
    assert len(res.perioade_tva) == 1
    assert res.perioade_tva[0].data_inceput == "2002-02-01"
