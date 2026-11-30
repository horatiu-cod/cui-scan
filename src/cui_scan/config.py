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
    bilant_start_year: int = 2014
    host: str = "127.0.0.1"
    port: int = 8000

    anaf_v9_url: str = "https://webservicesp.anaf.ro/api/PlatitorTvaRest/v9/tva"
    anaf_bilant_url: str = "https://webservicesp.anaf.ro/bilant"
    just_soap_url: str = "http://portalquery.just.ro/Query.asmx"
    data_gov_ckan_url: str = "https://data.gov.ro/api/3/action"

    @property
    def db_path(self) -> Path:
        return self.data_dir / "onrc.db"


settings = Settings()
