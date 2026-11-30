"""Client asincron pentru API-ul oficial ANAF v9 (PlatitorTvaRest) si ANAF Bilant."""

from __future__ import annotations

import asyncio
import datetime as dt
import re
from typing import Any

import httpx

from cui_scan.config import settings
from cui_scan.models import AnafFiscalData, TvaPeriod

_CUI_WEIGHTS = [7, 5, 3, 2, 1, 7, 5, 3, 2]


def normalize_cui(raw: str | int) -> tuple[int, bool]:
    """Curata prefixul RO/spatiile si valideaza CUI-ul + cifra de control (modulo 11)."""
    text = str(raw).strip().upper()
    text = re.sub(r"^RO\s*", "", text)
    text = re.sub(r"[\s.-]", "", text)
    if not re.fullmatch(r"\d{2,10}", text):
        raise ValueError(f"CUI invalid: '{raw}'. Introduceti 2-10 cifre (cu sau fara prefix RO).")

    cui_int = int(text)
    if cui_int <= 0:
        raise ValueError(f"CUI invalid: '{raw}'.")

    # Verificare cifra de control CUI (algoritm ANAF 753217532)
    digits = [int(ch) for ch in text]
    control = digits[-1]
    body = digits[:-1]
    if len(body) > len(_CUI_WEIGHTS):
        checksum_valid = False
    else:
        padded = [0] * (len(_CUI_WEIGHTS) - len(body)) + body
        total = sum(d * w for d, w in zip(padded, _CUI_WEIGHTS)) * 10
        remainder = total % 11
        expected = 0 if remainder == 10 else remainder
        checksum_valid = control == expected

    return cui_int, checksum_valid


def _clean_str(val: Any) -> str:
    if val is None:
        return ""
    return str(val).strip()


def _clean_dict_str(obj: Any) -> dict[str, str]:
    if not isinstance(obj, dict):
        return {}
    return {str(k): _clean_str(v) for k, v in obj.items() if _clean_str(v)}


class AnafClient:
    """Client HTTP pentru API-ul public ANAF v9 si serviciul ANAF Bilant."""

    def __init__(self, client: httpx.AsyncClient | None = None) -> None:
        self._external_client = client

    async def _get_client(self) -> tuple[httpx.AsyncClient, bool]:
        if self._external_client is not None:
            return self._external_client, False
        return httpx.AsyncClient(timeout=settings.http_timeout, follow_redirects=True), True

    async def fetch_fiscal_v9(self, cui: int, target_date: str | None = None) -> AnafFiscalData:
        query_date = target_date or dt.date.today().isoformat()
        payload = [{"cui": cui, "data": query_date}]

        client, should_close = await self._get_client()
        try:
            resp = await client.post(
                settings.anaf_v9_url,
                json=payload,
                headers={"Content-Type": "application/json", "Accept": "application/json"},
            )
            resp.raise_for_status()
            data = resp.json()
        except httpx.HTTPError as exc:
            return AnafFiscalData(
                found=False,
                cui=cui,
                data_interogare=query_date,
                error=f"Eroare comunicare API ANAF v9: {exc}",
            )
        except ValueError as exc:
            return AnafFiscalData(
                found=False,
                cui=cui,
                data_interogare=query_date,
                error=f"Raspuns JSON invalid de la ANAF v9: {exc}",
            )
        finally:
            if should_close:
                await client.aclose()

        found_list = data.get("found") or []
        if not found_list:
            return AnafFiscalData(
                found=False,
                cui=cui,
                data_interogare=query_date,
                error="CUI-ul nu a fost gasit in baza de date ANAF.",
            )

        rec = found_list[0]
        dg = rec.get("date_generale") or {}
        tva = rec.get("inregistrare_scop_Tva") or {}
        rtvai = rec.get("inregistrare_RTVAI") or {}
        inactiv = rec.get("stare_inactiv") or {}
        split = rec.get("inregistrare_SplitTVA") or {}

        perioade: list[TvaPeriod] = []
        for p in tva.get("perioade_TVA") or []:
            perioade.append(
                TvaPeriod(
                    data_inceput=_clean_str(p.get("data_inceput_ScpTVA")),
                    data_sfarsit=_clean_str(p.get("data_sfarsit_ScpTVA")),
                    data_anul_imp=_clean_str(p.get("data_anul_imp_ScpTVA")),
                    mesaj=_clean_str(p.get("mesaj_ScpTVA")),
                )
            )

        return AnafFiscalData(
            found=True,
            cui=int(dg.get("cui") or cui),
            data_interogare=_clean_str(dg.get("data")) or query_date,
            denumire=_clean_str(dg.get("denumire")),
            nr_reg_com=_clean_str(dg.get("nrRegCom")),
            cod_caen=_clean_str(dg.get("cod_CAEN")),
            stare_inregistrare=_clean_str(dg.get("stare_inregistrare")),
            data_inregistrare=_clean_str(dg.get("data_inregistrare")),
            forma_juridica=_clean_str(dg.get("forma_juridica")),
            forma_organizare=_clean_str(dg.get("forma_organizare")),
            forma_de_proprietate=_clean_str(dg.get("forma_de_proprietate")),
            organ_fiscal_competent=_clean_str(dg.get("organFiscalCompetent")),
            adresa=_clean_str(dg.get("adresa")),
            adresa_sediu_social=_clean_dict_str(rec.get("adresa_sediu_social")),
            adresa_domiciliu_fiscal=_clean_dict_str(rec.get("adresa_domiciliu_fiscal")),
            telefon=_clean_str(dg.get("telefon")),
            iban=_clean_str(dg.get("iban")),
            este_inactiv=bool(inactiv.get("statusInactivi", False)),
            data_inactivare=_clean_str(inactiv.get("dataInactivare")),
            data_reactivare=_clean_str(inactiv.get("dataReactivare")),
            data_publicare_inactiv=_clean_str(inactiv.get("dataPublicare")),
            data_radiere=_clean_str(inactiv.get("dataRadiere")),
            platitor_tva=bool(tva.get("scpTVA", False)),
            perioade_tva=perioade,
            tva_la_incasare=bool(rtvai.get("statusTvaIncasare", False)),
            data_inceput_tva_incasare=_clean_str(rtvai.get("dataInceputTvaInc")),
            data_sfarsit_tva_incasare=_clean_str(rtvai.get("dataSfarsitTvaInc")),
            split_tva=bool(split.get("statusSplitTVA", False)),
            data_inceput_split_tva=_clean_str(split.get("dataInceputSplitTVA")),
            data_anulare_split_tva=_clean_str(split.get("dataAnulareSplitTVA")),
            e_factura_inregistrat=bool(dg.get("statusRO_e_Factura", False)),
            data_inreg_e_factura=_clean_str(dg.get("data_inreg_Reg_RO_e_Factura")),
        )

    async def fetch_bilant_year(
        self,
        client: httpx.AsyncClient,
        cui: int,
        year: int,
        sem: asyncio.Semaphore,
    ) -> dict[str, Any] | None:
        async with sem:
            for attempt in range(2):
                try:
                    resp = await client.get(
                        settings.anaf_bilant_url,
                        params={"an": year, "cui": cui},
                    )
                    if resp.status_code == 429 or resp.status_code >= 500:
                        if attempt == 0:
                            await asyncio.sleep(0.5)
                            continue
                        return None
                    if resp.status_code != 200 or not resp.text.strip():
                        return None
                    data = resp.json()
                    if isinstance(data, dict) and data.get("i"):
                        return data
                    return None
                except (httpx.HTTPError, ValueError):
                    if attempt == 0:
                        await asyncio.sleep(0.3)
                        continue
                    return None
        return None

    async def fetch_all_bilant_years(
        self,
        cui: int,
        start_year: int | None = None,
        end_year: int | None = None,
    ) -> list[dict[str, Any]]:
        s_year = start_year or settings.bilant_start_year
        e_year = end_year or dt.date.today().year
        years = list(range(s_year, e_year + 1))

        sem = asyncio.Semaphore(4)
        client, should_close = await self._get_client()
        try:
            tasks = [self.fetch_bilant_year(client, cui, y, sem) for y in years]
            results = await asyncio.gather(*tasks)
        finally:
            if should_close:
                await client.aclose()

        valid = [r for r in results if r is not None]
        valid.sort(key=lambda item: int(item.get("an", 0)))
        return valid
