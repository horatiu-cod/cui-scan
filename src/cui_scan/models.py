"""Modele de date Pydantic pentru analiza CUI-Scan."""

from __future__ import annotations

from typing import Literal
from pydantic import BaseModel, Field


class TvaPeriod(BaseModel):
    data_inceput: str = ""
    data_sfarsit: str = ""
    data_anul_imp: str = ""
    mesaj: str = ""


class AnafFiscalData(BaseModel):
    found: bool = False
    cui: int
    data_interogare: str = ""
    denumire: str = ""
    nr_reg_com: str = ""
    cod_caen: str = ""
    stare_inregistrare: str = ""
    data_inregistrare: str = ""
    forma_juridica: str = ""
    forma_organizare: str = ""
    forma_de_proprietate: str = ""
    organ_fiscal_competent: str = ""
    adresa: str = ""
    adresa_sediu_social: dict[str, str] = Field(default_factory=dict)
    adresa_domiciliu_fiscal: dict[str, str] = Field(default_factory=dict)
    telefon: str = ""
    iban: str = ""

    # Stare activitate
    este_inactiv: bool = False
    data_inactivare: str = ""
    data_reactivare: str = ""
    data_publicare_inactiv: str = ""
    data_radiere: str = ""

    # TVA & Split TVA & TVA la incasare & e-Factura
    platitor_tva: bool = False
    perioade_tva: list[TvaPeriod] = Field(default_factory=list)
    tva_la_incasare: bool = False
    data_inceput_tva_incasare: str = ""
    data_sfarsit_tva_incasare: str = ""
    split_tva: bool = False
    data_inceput_split_tva: str = ""
    data_anulare_split_tva: str = ""
    e_factura_inregistrat: bool = False
    data_inreg_e_factura: str = ""

    error: str | None = None


class OnrcRepresentative(BaseModel):
    nume: str
    calitate: str = ""
    data_nastere: str = ""
    localitate_nastere: str = ""
    judet_nastere: str = ""
    tara_nastere: str = ""
    localitate: str = ""
    judet: str = ""
    tara: str = ""
    person_key: str = ""
    alte_firme_count: int = 0
    alte_firme: list["RelatedCompany"] = Field(default_factory=list)


class RelatedCompany(BaseModel):
    cui: str = ""
    cod_inmatriculare: str = ""
    denumire: str = ""
    euid: str = ""
    calitate: str = ""
    stare_cod: str = ""
    stare_text: str = ""
    este_insolventa_sau_radiata: bool = False
    potrivire: Literal["exact_dob", "name_location", "name_only"] = "name_only"


class SeatHistoryEntry(BaseModel):
    adresa: str
    judet: str = ""
    localitate: str = ""
    first_seen: str = ""
    last_seen: str = ""
    sursa: str = "ONRC"


class OnrcData(BaseModel):
    available: bool = False
    source: str = "Neindexat"
    snapshot_date: str = ""
    cui: str = ""
    denumire: str = ""
    cod_inmatriculare: str = ""
    data_inmatriculare: str = ""
    euid: str = ""
    euid_estimat: bool = False
    forma_juridica: str = ""
    adresa_curenta: str = ""
    stare_cod: str = ""
    stare_text: str = ""
    web: str = ""
    reprezentanti: list[OnrcRepresentative] = Field(default_factory=list)
    istoric_sedii: list[SeatHistoryEntry] = Field(default_factory=list)
    caen_autorizate: list[str] = Field(default_factory=list)
    note: str | None = None


class CourtParty(BaseModel):
    nume: str
    calitate: str = ""


class CourtHearing(BaseModel):
    complet: str = ""
    data: str = ""
    ora: str = ""
    solutie: str = ""
    solutie_sumar: str = ""
    data_pronuntare: str = ""
    document_sedinta: str = ""


class CourtAppeal(BaseModel):
    data_declarare: str = ""
    parte_declaratoare: str = ""
    tip_cale_atac: str = ""


class CourtCase(BaseModel):
    numar: str
    institutie: str = ""
    departament: str = ""
    obiect: str = ""
    categorie_caz: str = ""
    stadiu_procesual: str = ""
    data: str = ""
    data_modificare: str = ""
    calitate_firma: str = ""
    rol_insolventa_debitor: bool = False
    este_dosar_insolventa: bool = False
    pare_activa: bool = False
    parti: list[CourtParty] = Field(default_factory=list)
    sedinte: list[CourtHearing] = Field(default_factory=list)
    cai_atac: list[CourtAppeal] = Field(default_factory=list)


class BpiNotice(BaseModel):
    cui: str = ""
    denumire: str = ""
    numar_dosar: str = ""
    instanta: str = ""
    numar_buletin: str = ""
    data_buletin: str = ""
    tip_act: str = ""
    stadiu: str = ""
    sursa: str = "BPI ONRC"


class InsolvencyAlert(BaseModel):
    are_procedura_activa: bool = False
    nivel_alerta: Literal["none", "info", "warning", "critical"] = "none"
    titlu: str = "Fără proceduri active de insolvență/faliment"
    mesaj: str = ""
    dosare_active: list[str] = Field(default_factory=list)
    dosare_detalii: list[CourtCase] = Field(default_factory=list)
    notificari_bpi: list[BpiNotice] = Field(default_factory=list)
    stare_onrc_alerta: str = ""
    creditor_in_dosare_insolventa: int = 0
    bpi_portal_status: str = (
        "Verificat prin ECRIS (portal.just.ro), stare ONRC și registrul local BPI. "
        "Pentru actele integrale BPI ONRC este necesară autentificarea pe myportal.onrc.ro sau importul unui extras BPI."
    )


class CourtCasesSummary(BaseModel):
    total: int = 0
    cautat_dupa: str = ""
    limita_ecris_atinsa: bool = False
    dosare: list[CourtCase] = Field(default_factory=list)
    error: str | None = None


class AltmanComponents(BaseModel):
    x1_working_capital_to_assets: float | None = None
    x2_retained_earnings_to_assets: float | None = None
    x3_ebit_to_assets: float | None = None
    x4_equity_to_liabilities: float | None = None
    x5_sales_to_assets: float | None = None
    z_prime: float | None = None
    z_double_prime: float | None = None
    zona_risc: Literal["sigura", "gri", "ridicata", "indisponibil"] = "indisponibil"
    eticheta_risc: str = "Date insuficiente"


class FinancialYear(BaseModel):
    an: int
    cifra_afaceri: float = 0.0
    venituri_totale: float = 0.0
    cheltuieli_totale: float = 0.0
    profit_brut: float = 0.0
    profit_net: float = 0.0
    salariati: int = 0
    datorii: float = 0.0
    active_imobilizate: float = 0.0
    active_circulante: float = 0.0
    stocuri: float = 0.0
    creante: float = 0.0
    casa_banci: float = 0.0
    cheltuieli_avans: float = 0.0
    capitaluri_proprii: float = 0.0
    capital_varsat: float = 0.0
    provizioane: float = 0.0
    active_totale: float = 0.0
    marja_profit_pct: float | None = None
    altman: AltmanComponents = Field(default_factory=AltmanComponents)


class FinancialsSummary(BaseModel):
    ani_disponibili: list[int] = Field(default_factory=list)
    istoric: list[FinancialYear] = Field(default_factory=list)
    ultim_altman: AltmanComponents = Field(default_factory=AltmanComponents)
    note_metodologice: str = (
        "Scorul Altman Z' (model pentru companii private: Z' = 0.717·X1 + 0.847·X2 + 3.107·X3 + 0.420·X4 + 0.998·X5) "
        "folosește indicatorii publici ANAF Bilanț: Active totale = Active imobilizate + Active circulante + Cheltuieli în avans; "
        "Capital de lucru estimat = Active circulante - Datorii totale (indicatorul public ANAF I7 agregă datoriile pe termen scurt și lung); "
        "Rezultat reportat/rezerve estimat = Capitaluri proprii - Capital subscris vărsat; EBIT estimat = Profit/Pierdere brută."
    )


class AnafRestanteRecord(BaseModel):
    cui: str = ""
    denumire: str = ""
    categorie: str = ""
    data_publicare: str = ""
    buget_stat: float = 0.0
    buget_asig_sociale: float = 0.0
    buget_somaj: float = 0.0
    buget_sanatate: float = 0.0
    total_restante: float = 0.0
    observatii: str = ""
    sursa: str = "ANAF (anaf.ro/restante)"


class AnafRestanteSummary(BaseModel):
    gasit: bool = False
    total_restante: float = 0.0
    data_ultima_actualizare: str = ""
    inregistrari: list[AnafRestanteRecord] = Field(default_factory=list)
    portal_url: str = "https://www.anaf.ro/restante/"
    status_mesaj: str = (
        "Nu apare în lista trimestrială ANAF importată local. "
        "Lipsa din listă nu garantează datorii zero (ANAF publică trimestrial doar restanțele >100.000 lei)."
    )


class CompanyReport(BaseModel):
    cui: int
    cui_valid_checksum: bool = True
    generated_at: str
    anaf: AnafFiscalData
    restante_anaf: AnafRestanteSummary = Field(default_factory=AnafRestanteSummary)
    onrc: OnrcData
    insolventa: InsolvencyAlert
    dosare: CourtCasesSummary
    financiar: FinancialsSummary


class OnrcSyncStatus(BaseModel):
    indexed: bool = False
    db_path: str = ""
    latest_snapshot_date: str = ""
    dataset_name: str = ""
    firms_count: int = 0
    representatives_count: int = 0
    seat_history_count: int = 0
    bpi_notices_count: int = 0
    anaf_restante_count: int = 0
    sync_running: bool = False
    sync_stage: str = ""
    sync_progress_pct: float = 0.0
    sync_detail: str = ""
    sync_error: str | None = None
