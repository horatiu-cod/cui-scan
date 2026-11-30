"""Teste pentru indexarea SQLite ONRC, istoric sedii, administratori conectati si BPI."""

import io
from pathlib import Path

from cui_scan.clients.onrc import OnrcStore, parse_bpi_upload


def test_onrc_multi_snapshot_seat_history_and_related_firms(tmp_path: Path) -> None:
    store = OnrcStore(db_path=tmp_path / "onrc_test.db")

    stare_1 = io.StringIO("COD_INMATRICULARE^COD\nJ40/100/2020^1048\nJ40/200/2021^1070\n")
    firme_1 = io.StringIO(
        "DENUMIRE^CUI^COD_INMATRICULARE^DATA_INMATRICULARE^EUID^FORMA_JURIDICA^ADR_TARA^ADR_JUDET^ADR_LOCALITATE^ADR_DEN_STRADA^ADR_NR_STRADA^ADR_BLOC^ADR_SCARA^ADR_ETAJ^ADR_APARTAMENT^ADR_COD_POSTAL^ADR_SECTOR^ADR_COMPLETARE^WEB^TARA_FIRMA_MAMA\n"
        "FIRMA PRINCIPALA SRL^111111^J40/100/2020^10/01/2020^ROONRC.J40/100/2020^SRL^România^Bucureşti^Bucureşti Sectorul 1^Str. Veche^1^^^^^^^^^\n"
        "FIRMA CONECTATA SRL^222222^J40/200/2021^15/03/2021^ROONRC.J40/200/2021^SRL^România^Bucureşti^Bucureşti Sectorul 2^Str. Alta^2^^^^^^^^^\n"
    )
    reps_1 = io.StringIO(
        "COD_INMATRICULARE^PERSOANA_IMPUTERNICITA^CALITATE^DATA_NASTERE^LOCALITATE_NASTERE^JUDET_NASTERE^TARA_NASTERE^LOCALITATE^JUDET^TARA\n"
        "J40/100/2020^POPESCU ION^administrator^12/04/1980^Bucuresti^Bucuresti^România^Bucureşti^Bucureşti^România\n"
        "J40/200/2021^POPESCU ION^administrator^12/04/1980^Bucuresti^Bucuresti^România^Bucureşti^Bucureşti^România\n"
    )

    store.import_snapshot_from_streams(
        dataset_name="firme-01-09-2026",
        snapshot_date="2026-09-01",
        stare_lines=stare_1,
        firme_lines=firme_1,
        rep_lines=reps_1,
    )

    # Al doilea snapshot in care FIRMA PRINCIPALA SRL isi schimba sediul social
    stare_2 = io.StringIO("COD_INMATRICULARE^COD\nJ40/100/2020^1048\nJ40/200/2021^1070\n")
    firme_2 = io.StringIO(
        "DENUMIRE^CUI^COD_INMATRICULARE^DATA_INMATRICULARE^EUID^FORMA_JURIDICA^ADR_TARA^ADR_JUDET^ADR_LOCALITATE^ADR_DEN_STRADA^ADR_NR_STRADA^ADR_BLOC^ADR_SCARA^ADR_ETAJ^ADR_APARTAMENT^ADR_COD_POSTAL^ADR_SECTOR^ADR_COMPLETARE^WEB^TARA_FIRMA_MAMA\n"
        "FIRMA PRINCIPALA SRL^111111^J40/100/2020^10/01/2020^ROONRC.J40/100/2020^SRL^România^Bucureşti^Bucureşti Sectorul 3^Bd. Unirii^50^^^^^^^^^\n"
        "FIRMA CONECTATA SRL^222222^J40/200/2021^15/03/2021^ROONRC.J40/200/2021^SRL^România^Bucureşti^Bucureşti Sectorul 2^Str. Alta^2^^^^^^^^^\n"
    )
    reps_2 = io.StringIO(
        "COD_INMATRICULARE^PERSOANA_IMPUTERNICITA^CALITATE^DATA_NASTERE^LOCALITATE_NASTERE^JUDET_NASTERE^TARA_NASTERE^LOCALITATE^JUDET^TARA\n"
        "J40/100/2020^POPESCU ION^administrator^12/04/1980^Bucuresti^Bucuresti^România^Bucureşti^Bucureşti^România\n"
        "J40/200/2021^POPESCU ION^administrator^12/04/1980^Bucuresti^Bucuresti^România^Bucureşti^Bucureşti^România\n"
    )

    store.import_snapshot_from_streams(
        dataset_name="firme-04-11-2026",
        snapshot_date="2026-11-04",
        stare_lines=stare_2,
        firme_lines=firme_2,
        rep_lines=reps_2,
    )

    data = store.lookup_company(111111)
    assert data.available is True
    assert data.euid == "ROONRC.J40/100/2020"
    assert data.stare_text == "funcțiune"
    assert len(data.istoric_sedii) == 2
    assert "Str. Veche" in data.istoric_sedii[0].adresa
    assert "Bd. Unirii" in data.istoric_sedii[1].adresa

    assert len(data.reprezentanti) == 1
    rep = data.reprezentanti[0]
    assert rep.alte_firme_count == 1
    assert rep.alte_firme[0].cui == "222222"
    assert rep.alte_firme[0].potrivire == "exact_dob"
    assert rep.alte_firme[0].este_insolventa_sau_radiata is True


def test_bpi_csv_import_and_lookup(tmp_path: Path) -> None:
    store = OnrcStore(db_path=tmp_path / "onrc_bpi.db")
    csv_bytes = (
        "cui;denumire;numar_dosar;instanta;numar_buletin;data_buletin;tip_act\n"
        "555555;TEST FALIMENT SRL;777/3/2026;Tribunalul Bucuresti;19001/2026;2026-11-15;Notificare deschidere procedura\n"
    ).encode("utf-8")

    notices = parse_bpi_upload("bpi_export.csv", csv_bytes)
    assert len(notices) == 1
    assert store.add_bpi_notices(notices) == 1

    loaded = store.get_bpi_notices(555555)
    assert len(loaded) == 1
    assert loaded[0].numar_dosar == "777/3/2026"
    assert loaded[0].numar_buletin == "19001/2026"
