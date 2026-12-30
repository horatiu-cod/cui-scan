"""Orchestrator principal pentru scanarea completa a unui CUI."""

from __future__ import annotations

import asyncio
import datetime as dt

from cui_scan.analytics.altman import build_financials_summary
from cui_scan.clients.anaf import AnafClient, normalize_cui
from cui_scan.clients.just_ecris import JustEcrisClient
from cui_scan.clients.onrc import INSOLVENCY_OR_DISSOLUTION_CODES, INSOLVENCY_STRICT_CODES, OnrcStore
from cui_scan.models import (
    AnafFiscalData,
    BpiNotice,
    CompanyReport,
    CourtCasesSummary,
    InsolvencyAlert,
    OnrcData,
)


def build_insolvency_alert(
    *,
    anaf: AnafFiscalData,
    onrc: OnrcData,
    dosare: CourtCasesSummary,
    bpi_notices: list[BpiNotice],
) -> InsolvencyAlert:
    active_debtor_cases = [
        d for d in dosare.dosare if d.rol_insolventa_debitor and d.pare_activa
    ]
    closed_debtor_cases = [
        d for d in dosare.dosare if d.rol_insolventa_debitor and not d.pare_activa
    ]
    creditor_insolvency_cases = [
        d for d in dosare.dosare if d.este_dosar_insolventa and not d.rol_insolventa_debitor
    ]

    onrc_codes = {c.strip() for c in onrc.stare_cod.split(",") if c.strip()}
    onrc_strict = bool(onrc_codes & INSOLVENCY_STRICT_CODES)
    onrc_dissolution = bool(onrc_codes & INSOLVENCY_OR_DISSOLUTION_CODES)
    anaf_radiata = bool(anaf.data_radiere)

    case_numbers = list(
        dict.fromkeys(
            [d.numar for d in active_debtor_cases if d.numar]
            + [b.numar_dosar for b in bpi_notices if b.numar_dosar]
        )
    )

    if active_debtor_cases or bpi_notices or onrc_strict:
        parts: list[str] = []
        if case_numbers:
            parts.append(f"Dosar(e): {', '.join(case_numbers)}")
        if onrc.stare_text and onrc_strict:
            parts.append(f"Stare ONRC: {onrc.stare_text}")
        if bpi_notices:
            parts.append(f"Notificări BPI înregistrate: {len(bpi_notices)}")

        return InsolvencyAlert(
            are_procedura_activa=True,
            nivel_alerta="critical",
            titlu="ALERTĂ: Procedură activă de insolvență / faliment detectată!",
            mesaj=" | ".join(parts) if parts else "Procedură de insolvență/faliment identificată.",
            dosare_active=case_numbers,
            dosare_detalii=active_debtor_cases,
            notificari_bpi=bpi_notices,
            stare_onrc_alerta=onrc.stare_text if onrc_dissolution else "",
            creditor_in_dosare_insolventa=len(creditor_insolvency_cases),
        )

    if onrc_dissolution or anaf_radiata or closed_debtor_cases:
        reasons: list[str] = []
        if onrc_dissolution:
            reasons.append(f"Stare ONRC: {onrc.stare_text}")
        if anaf_radiata:
            reasons.append(f"Radiată ANAF la data {anaf.data_radiere}")
        if closed_debtor_cases:
            nums = ", ".join(d.numar for d in closed_debtor_cases[:3])
            reasons.append(f"Istoric dosar insolvență (posibil închis): {nums}")
        return InsolvencyAlert(
            are_procedura_activa=False,
            nivel_alerta="warning",
            titlu="Atenție: Dizolvare / lichidare / istoric procedură",
            mesaj=" | ".join(reasons),
            dosare_active=[d.numar for d in closed_debtor_cases],
            dosare_detalii=closed_debtor_cases,
            notificari_bpi=bpi_notices,
            stare_onrc_alerta=onrc.stare_text if onrc_dissolution else "",
            creditor_in_dosare_insolventa=len(creditor_insolvency_cases),
        )

    info_msg = "Nu au fost identificate proceduri active de insolvență sau faliment ca debitor în ECRIS sau în starea ONRC."
    if creditor_insolvency_cases:
        info_msg += f" Firma apare doar în calitate de creditor/terț în {len(creditor_insolvency_cases)} dosar(e) de insolvență ale altor entități."

    return InsolvencyAlert(
        are_procedura_activa=False,
        nivel_alerta="info" if creditor_insolvency_cases else "none",
        titlu="Fără proceduri active de insolvență / faliment",
        mesaj=info_msg,
        creditor_in_dosare_insolventa=len(creditor_insolvency_cases),
    )


class CompanyScanner:
    """Orchestreaza interogarea paralela ANAF, Bilant, ONRC, BPI si ECRIS."""

    def __init__(
        self,
        *,
        anaf_client: AnafClient | None = None,
        ecris_client: JustEcrisClient | None = None,
        onrc_store: OnrcStore | None = None,
    ) -> None:
        self.anaf = anaf_client or AnafClient()
        self.ecris = ecris_client or JustEcrisClient()
        self.onrc = onrc_store or OnrcStore()

    async def scan(self, raw_cui: str | int) -> CompanyReport:
        cui_int, checksum_valid = normalize_cui(raw_cui)

        # Pasul 1: ANAF v9 + ANAF Bilant (toti anii) in paralel
        anaf_task = asyncio.create_task(self.anaf.fetch_fiscal_v9(cui_int))
        bilant_task = asyncio.create_task(self.anaf.fetch_all_bilant_years(cui_int))

        anaf_data, bilant_raw = await asyncio.gather(anaf_task, bilant_task)

        # Pasul 2: ONRC SQLite + BPI local (folosind nrRegCom & adresa din ANAF ca fallback)
        onrc_data = self.onrc.lookup_company(
            cui=cui_int,
            nr_reg_com_anaf=anaf_data.nr_reg_com,
            adresa_anaf=anaf_data.adresa,
        )
        bpi_notices = self.onrc.get_bpi_notices(cui_int)
        restante_anaf = self.onrc.get_anaf_restante(cui_int)

        # Pasul 3: Cautare dosare ECRIS dupa denumirea oficiala
        company_name = (
            anaf_data.denumire
            or onrc_data.denumire
            or (str(bilant_raw[-1].get("deni", "")).strip() if bilant_raw else "")
        )
        if company_name:
            dosare_summary = await self.ecris.search_cases(company_name)
        else:
            dosare_summary = CourtCasesSummary(
                total=0,
                error="Denumirea firmei nu este disponibilă pentru căutarea în ECRIS.",
            )

        # Pasul 4: Analiza financiara + Altman Z' si sintetizare alerta insolventa
        financials = build_financials_summary(bilant_raw)
        insolventa = build_insolvency_alert(
            anaf=anaf_data,
            onrc=onrc_data,
            dosare=dosare_summary,
            bpi_notices=bpi_notices,
        )

        return CompanyReport(
            cui=cui_int,
            cui_valid_checksum=checksum_valid,
            generated_at=dt.datetime.now(dt.timezone.utc).isoformat(),
            anaf=anaf_data,
            restante_anaf=restante_anaf,
            onrc=onrc_data,
            insolventa=insolventa,
            dosare=dosare_summary,
            financiar=financials,
        )
