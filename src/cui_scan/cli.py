"""Interfata CLI pentru CUI-Scan."""

from __future__ import annotations

import asyncio
from pathlib import Path

import typer
import uvicorn
from rich.console import Console
from rich.panel import Panel
from rich.table import Table

from cui_scan.clients.onrc import (
    OnrcStore,
    download_and_sync_onrc,
    parse_anaf_restante_upload,
    parse_bpi_upload,
)
from cui_scan.config import settings
from cui_scan.services.scanner import CompanyScanner

app = typer.Typer(help="CUI-Scan: analiza ANAF v9, ONRC/RECOM, BPI, ECRIS si Altman Z'.")
console = Console()


@app.command()
def scan(
    cui: str = typer.Argument(..., help="CUI/CIF firma (ex: 14399840 sau RO14399840)"),
    json_out: bool = typer.Option(False, "--json", help="Afiseaza raportul complet in format JSON"),
) -> None:
    """Scaneaza o firma dupa CUI across ANAF, ONRC, BPI si ECRIS."""
    scanner = CompanyScanner()
    try:
        report = asyncio.run(scanner.scan(cui))
    except ValueError as exc:
        console.print(f"[red]Eroare:[/red] {exc}")
        raise typer.Exit(code=1)

    if json_out:
        console.print_json(report.model_dump_json())
        return

    style = "red" if report.insolventa.are_procedura_activa else "green"
    console.print(
        Panel(
            f"[bold]{report.insolventa.titlu}[/bold]\n{report.insolventa.mesaj}",
            title=f"{report.anaf.denumire or report.onrc.denumire or report.cui} (CUI {report.cui})",
            border_style=style,
        )
    )

    t = Table(title="Date Fiscale ANAF v9 & ONRC")
    t.add_column("Indicator", style="cyan")
    t.add_column("Valoare")
    t.add_row("Stare ANAF", "INACTIV" if report.anaf.este_inactiv else "ACTIV")
    t.add_row("Platitor TVA", "DA" if report.anaf.platitor_tva else "NU")
    t.add_row("RO e-Factura", "DA" if report.anaf.e_factura_inregistrat else "NU")
    t.add_row("Split TVA", "DA" if report.anaf.split_tva else "NU")
    if report.restante_anaf.gasit:
        t.add_row("Datorii ANAF (>100k)", f"[red]DA ({report.restante_anaf.total_restante:,.0f} lei)[/red]")
    else:
        t.add_row("Datorii ANAF (>100k)", "Nu figureaza in lista locala")
    t.add_row("Nr. Reg. Com.", report.anaf.nr_reg_com or report.onrc.cod_inmatriculare or "—")
    t.add_row("EUID", report.onrc.euid or "—")
    t.add_row("Stare ONRC", report.onrc.stare_text or "Neindexat")
    t.add_row("Dosare ECRIS", str(report.dosare.total))
    z = report.financiar.ultim_altman.z_prime
    t.add_row(
        "Ultim Scor Altman Z'",
        f"{z:.2f} ({report.financiar.ultim_altman.eticheta_risc})" if z is not None else "—",
    )
    console.print(t)

    if report.onrc.reprezentanti:
        rt = Table(title="Administratori / Imputerniciti ONRC")
        rt.add_column("Nume")
        rt.add_column("Calitate")
        rt.add_column("Alte firme", justify="right")
        for rep in report.onrc.reprezentanti:
            rt.add_row(rep.nume, rep.calitate, str(rep.alte_firme_count))
        console.print(rt)


@app.command("sync-onrc")
def sync_onrc() -> None:
    """Descarca si indexeaza cel mai recent set oficial ONRC de pe data.gov.ro."""
    store = OnrcStore()

    def _cb(stage: str, pct: float, detail: str) -> None:
        console.print(f"[{pct:5.1f}%] ({stage}) {detail}")

    res = asyncio.run(download_and_sync_onrc(store, progress_cb=_cb))
    console.print(f"[green]Gata![/green] Importate {res['firms_count']:,} firme si {res['reps_count']:,} reprezentanti.")


@app.command("import-bpi")
def import_bpi(path: Path = typer.Argument(..., exists=True, help="Fisier BPI (.pdf, .csv, .json, .txt)")) -> None:
    """Importa un extras BPI ONRC in registrul local SQLite."""
    store = OnrcStore()
    notices = parse_bpi_upload(path.name, path.read_bytes())
    count = store.add_bpi_notices(notices)
    console.print(f"[green]Importate {count} notificari BPI din {path.name}.[/green]")


@app.command("import-restante")
def import_restante(
    path: Path = typer.Argument(..., exists=True, help="Fisier lista datorii ANAF (.csv, .json, .pdf, .txt)")
) -> None:
    """Importa lista trimestriala ANAF de obligatii fiscale restante (>100.000 lei)."""
    store = OnrcStore()
    records = parse_anaf_restante_upload(path.name, path.read_bytes())
    count = store.add_anaf_restante(records)
    console.print(f"[green]Importate {count} inregistrari ANAF restante din {path.name}.[/green]")


@app.command()
def serve(
    host: str = typer.Option(settings.host, help="Adresa de ascultare"),
    port: int = typer.Option(settings.port, help="Port HTTP"),
) -> None:
    """Porneste serverul web FastAPI si interfata grafica CUI-Scan."""
    uvicorn.run("cui_scan.web.app:app", host=host, port=port, reload=False)


if __name__ == "__main__":
    app()
