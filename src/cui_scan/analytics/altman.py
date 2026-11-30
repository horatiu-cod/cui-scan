"""Calcul situatii financiare istorice si scor Altman Z' din datele ANAF Bilant."""

from __future__ import annotations

from typing import Any

from cui_scan.models import AltmanComponents, FinancialYear, FinancialsSummary


def compute_altman_z_prime(
    *,
    active_totale: float,
    active_circulante: float,
    datorii: float,
    capitaluri_proprii: float,
    capital_varsat: float,
    profit_brut: float,
    cifra_afaceri: float,
) -> AltmanComponents:
    """Calculeaza scorul Altman Z' (companii private) si Z'' (referinta non-productie)."""
    if active_totale <= 0:
        return AltmanComponents(
            zona_risc="indisponibil",
            eticheta_risc="Active totale zero sau indisponibile",
        )

    # X1 = Working Capital / Total Assets (proxy: Active circulante - Datorii totale)
    x1 = (active_circulante - datorii) / active_totale
    # X2 = Retained Earnings & Reserves / Total Assets (Capitaluri proprii - Capital subscris varsat)
    retained_proxy = capitaluri_proprii - capital_varsat
    x2 = retained_proxy / active_totale
    # X3 = EBIT / Total Assets (proxy din bilantul public ANAF: Profit/Pierdere bruta)
    x3 = profit_brut / active_totale
    # X4 = Book Value of Equity / Total Liabilities
    if datorii > 0:
        x4 = capitaluri_proprii / datorii
    else:
        # Daca nu exista datorii raportate, limitam X4 la o valoare conservatoare pentru stabilitate numerica
        x4 = 10.0 if capitaluri_proprii > 0 else 0.0
    # X5 = Net Sales / Total Assets
    x5 = cifra_afaceri / active_totale

    z_prime = 0.717 * x1 + 0.847 * x2 + 3.107 * x3 + 0.420 * x4 + 0.998 * x5
    z_double_prime = 6.56 * x1 + 3.26 * x2 + 6.72 * x3 + 1.05 * x4

    if z_prime > 2.90:
        zona = "sigura"
        eticheta = "Zonă sigură (risc scăzut pe termen lung)"
    elif z_prime >= 1.23:
        zona = "gri"
        eticheta = "Zonă gri (risc moderat / atenție)"
    else:
        zona = "ridicata"
        eticheta = "Zonă de risc ridicat (semnal de insolvență pe termen lung)"

    return AltmanComponents(
        x1_working_capital_to_assets=round(x1, 4),
        x2_retained_earnings_to_assets=round(x2, 4),
        x3_ebit_to_assets=round(x3, 4),
        x4_equity_to_liabilities=round(x4, 4),
        x5_sales_to_assets=round(x5, 4),
        z_prime=round(z_prime, 3),
        z_double_prime=round(z_double_prime, 3),
        zona_risc=zona,  # type: ignore[arg-type]
        eticheta_risc=eticheta,
    )


def _extract_indicators_map(bilant_raw: dict[str, Any]) -> dict[str, float]:
    out: dict[str, float] = {}
    for item in bilant_raw.get("i") or []:
        code = str(item.get("indicator") or "").strip().upper()
        val = item.get("val_indicator")
        if code and val is not None:
            try:
                out[code] = float(val)
            except (TypeError, ValueError):
                continue
    return out


def parse_bilant_year(bilant_raw: dict[str, Any]) -> FinancialYear:
    an = int(bilant_raw.get("an") or 0)
    ind = _extract_indicators_map(bilant_raw)

    active_imob = ind.get("I1", 0.0)
    active_circ = ind.get("I2", 0.0)
    stocuri = ind.get("I3", 0.0)
    creante = ind.get("I4", 0.0)
    casa_banci = ind.get("I5", 0.0)
    chelt_avans = ind.get("I6", 0.0)
    datorii = ind.get("I7", 0.0)
    provizioane = ind.get("I9", 0.0)
    capitaluri = ind.get("I10", 0.0)
    capital_varsat = ind.get("I11", 0.0)
    cifra_afaceri = ind.get("I13", 0.0)
    venituri_totale = ind.get("I14", 0.0)
    cheltuieli_totale = ind.get("I15", 0.0)
    profit_brut = ind.get("I16", 0.0) - ind.get("I17", 0.0)
    profit_net = ind.get("I18", 0.0) - ind.get("I19", 0.0)
    salariati = int(round(ind.get("I20", 0.0)))

    active_totale = active_imob + active_circ + chelt_avans
    marja = round((profit_net / cifra_afaceri) * 100.0, 2) if cifra_afaceri > 0 else None

    altman = compute_altman_z_prime(
        active_totale=active_totale,
        active_circulante=active_circ,
        datorii=datorii,
        capitaluri_proprii=capitaluri,
        capital_varsat=capital_varsat,
        profit_brut=profit_brut,
        cifra_afaceri=cifra_afaceri,
    )

    return FinancialYear(
        an=an,
        cifra_afaceri=cifra_afaceri,
        venituri_totale=venituri_totale,
        cheltuieli_totale=cheltuieli_totale,
        profit_brut=profit_brut,
        profit_net=profit_net,
        salariati=salariati,
        datorii=datorii,
        active_imobilizate=active_imob,
        active_circulante=active_circ,
        stocuri=stocuri,
        creante=creante,
        casa_banci=casa_banci,
        cheltuieli_avans=chelt_avans,
        capitaluri_proprii=capitaluri,
        capital_varsat=capital_varsat,
        provizioane=provizioane,
        active_totale=active_totale,
        marja_profit_pct=marja,
        altman=altman,
    )


def build_financials_summary(raw_bilant_list: list[dict[str, Any]]) -> FinancialsSummary:
    years = [parse_bilant_year(item) for item in raw_bilant_list]
    years.sort(key=lambda y: y.an)
    latest_altman = years[-1].altman if years else AltmanComponents()
    return FinancialsSummary(
        ani_disponibili=[y.an for y in years],
        istoric=years,
        ultim_altman=latest_altman,
    )
