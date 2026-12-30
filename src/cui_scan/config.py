"""Configuratia aplicatiei CUI-Scan."""

from pathlib import Path
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_prefix="CUI_SCAN_",
        env_file=".env",
        extra="ignore",
    )

    data_dir: Path = Path("./data")
    http_timeout: float = 20.0
    bilant_start_year: int = 2020
    host: str = "127.0.0.1"
    port: int = 8000

    anaf_v9_url: str = "https://webservicesp.anaf.ro/api/PlatitorTvaRest/v9/tva"
    anaf_bilant_url: str = "https://webservicesp.anaf.ro/bilant"
    anaf_restante_url: str = "https://www.anaf.ro/restante/"
    just_soap_url: str = "http://portalquery.just.ro/Query.asmx"
    data_gov_ckan_url: str = "https://data.gov.ro/api/3/action"

    # Autentificare HTTP Basic (activa doar cand ambele valori sunt setate)
    auth_username: str | None = None
    auth_password: str | None = None

    # Limitare rata de cereri (sliding window per IP)
    rate_limit_enabled: bool = True
    rate_limit_requests: int = 60
    rate_limit_scan_requests: int = 15
    rate_limit_window_seconds: int = 360
    trust_proxy_headers: bool = True

    @property
    def db_path(self) -> Path:
        return self.data_dir / "onrc.db"


settings = Settings()
