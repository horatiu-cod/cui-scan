"""Teste pentru calculele financiare si scorul Altman Z'."""

from cui_scan.analytics.altman import build_financials_summary, compute_altman_z_prime


def test_altman_safe_grey_and_distress_zones() -> None:
    safe = compute_altman_z_prime(
        active_totale=1000,
        active_circulante=700,
        datorii=200,
        capitaluri_proprii=800,
        capital_varsat=100,
        profit_brut=200,
        cifra_afaceri=1500,
    )
    assert safe.z_prime is not None and safe.z_prime > 2.90
    assert safe.zona_risc == "sigura"

    distress = compute_altman_z_prime(
        active_totale=1000,
        active_circulante=200,
        datorii=950,
        capitaluri_proprii=50,
        capital_varsat=100,
        profit_brut=-150,
        cifra_afaceri=300,
    )
    assert distress.z_prime is not None and distress.z_prime < 1.23
    assert distress.zona_risc == "ridicata"


def test_build_financials_summary_with_loss_year() -> None:
    raw = [
        {
            "an": 2024,
            "i": [
                {"indicator": "I1", "val_indicator": 2770685187},
                {"indicator": "I2", "val_indicator": 2203441152},
                {"indicator": "I6", "val_indicator": 37058141},
                {"indicator": "I7", "val_indicator": 2316131718},
                {"indicator": "I10", "val_indicator": 2390301600},
                {"indicator": "I11", "val_indicator": 1566421},
                {"indicator": "I13", "val_indicator": 8992961799},
                {"indicator": "I16", "val_indicator": 0},
                {"indicator": "I17", "val_indicator": 117487351},
                {"indicator": "I18", "val_indicator": 0},
                {"indicator": "I19", "val_indicator": 191463916},
                {"indicator": "I20", "val_indicator": 3191},
            ],
        }
    ]
    summary = build_financials_summary(raw)
    assert summary.ani_disponibili == [2024]
    y = summary.istoric[0]
    assert y.profit_net == -191463916
    assert y.salariati == 3191
    assert y.altman.z_prime is not None
    assert 1.23 <= y.altman.z_prime <= 2.90
    assert y.altman.zona_risc == "gri"
