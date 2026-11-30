# CUI-Scan — Inteligență Corporativă & Due Diligence România

Aplicație web și CLI pentru verificarea completă a firmelor din România după CUI/CIF, agregând surse oficiale într-un profil unitar.

## De ce Python (și nu JavaScript)?

1. **Integrare nativă SOAP/XML pentru ECRIS (`portalquery.just.ro`)**: Serviciul oficial al instanțelor judecătorești din România este un endpoint SOAP/XML (`Query.asmx`). Python oferă `lxml` + `httpx` pentru parsare XML sigură (XXE‑safe) și rapidă chiar și la limita de 1.000 de dosare per interogare.
2. **Procesare streaming a datelor deschise ONRC (~1,1 GB CSV)**: ONRC publică lunar pe `data.gov.ro` seturile oficiale `OD_FIRME.CSV` (~696 MB), `OD_REPREZENTANTI_LEGALI.CSV` (~336 MB) și `OD_STARE_FIRMA.CSV` (~92 MB). Python le procesează linie cu linie în memorie constantă (`csv` + `sqlite3` WAL) și le indexează local pentru căutări instantanee (< 5 ms) ale administratorilor și firmelor asociate.
3. **Orchestrare asincronă & calcul financiar (Altman Z’)**: Cu `asyncio` și `httpx.AsyncClient`, aplicația interoghează în paralel API‑ul ANAF v9, toți anii de bilanț ANAF (2014‑prezent) și ECRIS, calculând automat seriile istorice și scorul de risc Altman Z’.
4. **Interfață web modernă fără build‑step Node.js**: Backend‑ul **FastAPI** servește direct interfața interactivă cu grafice **Chart.js** (și se potrivește mediului curent unde Python 3.14 + `uv` sunt instalate nativ, fără dependență de Node.js).

## Funcționalități

- **Date fiscale ANAF în timp real** (API v9 `PlatitorTvaRest/v9/tva`) – stare activitate, plătitor TVA, RO e‑Factură, Split TVA, TVA la încasare, perioade TVA și domiciliul fiscal.
- **Date oficiale ONRC / RECOM** – administratori și împuterniciți, EUID european, stare înregistrare, istoric sedii.
- **Insolvență și faliment** – detectare automată a dosarelor de tip Faliment / insolvență în care firma apare ca Debitor, corelată cu starea ONRC și notificările BPI.
- **Dosare în instanță (`portal.just.ro` / ECRIS)** – listă completă cu filtrare și vizualizare părți, ședințe, soluții și căi de atac.
- **Situații financiare istorice & Scor Altman Z’** – cifră de afaceri, profit net, salariaţi, datorii, capitaluri proprii pe toţi anii disponibili, grafice interactive și calcul Altman Z’ + Z’’.
- **Alte firme ale aceluiași administrator** – identifică rapid în câte alte firme apare acelaşi administrator/împuternicit.

## Instalare și pornire rapidă

```powershell
uv sync --extra dev
uv run cui-scan serve
```
Deschideți în browser: `http://127.0.0.1:8000`

### Comenzi CLI utile

```powershell
# Scanare rapidă din terminal
uv run cui-scan scan 14399840

# Descărcare și indexare locală ONRC Open Data (data.gov.ro)
uv run cui-scan sync-onrc

# Import extras BPI ONRC (PDF / CSV / JSON)
uv run cui-scan import-bpi extras_bpi.pdf
```

## Docker & Nginx Proxy Manager

The project can be containerised and served behind **Nginx Proxy Manager (NPM)** – a friendly UI for managing reverse‑proxy, TLS certificates (Let’s Encrypt), and basic‑auth.

### Prerequisites
- Docker Engine >= 20.10 (or Docker Desktop).
- Docker Compose v2 (bundled with recent Docker installations).
- (Optional) An external domain pointing to your host IP, or you can use the default `cui-scan.localhost`.

### 1. Build the image
```powershell
# From the project root
docker compose build
```
This creates a multi‑stage image (≈30 MB) with a virtual‑env already populated.

### 2. Start the stack
```powershell
# Export any corporate proxy if required
# $env:HTTP_PROXY="http://proxy.mycorp.com:3128"
# $env:HTTPS_PROXY="http://proxy.mycorp.com:3128"

docker compose up -d
```
- **Nginx Proxy Manager UI** → `http://localhost:81` (default credentials: `admin@example.com` / `changeme`).
- The UI will automatically create a proxy host for `cui-scan.localhost` (or the domain you set in `docker-compose.yml`).
- HTTPS is obtained automatically via Let’s Encrypt (certificates stored in `./npm/letsencrypt`).

### 3. Access the application
- Open `https://cui-scan.localhost` (or your custom domain) → the FastAPI UI appears.
- Health endpoint: `https://cui-scan.localhost/api/health` returns `{"status":"ok","service":"cui-scan"}`.

### 4. Managing the proxy (via UI)
| Action | How‑to |
|--------|--------|
| **Add basic‑auth** | In the NPM dashboard, edit the created host → **Access List** → add a user/password. |
| **Force HTTPS** | Enable the *SSL* tab and check *Force SSL*. |
| **Change the domain** | Edit the host rule (`cui-scan.localhost`) to your real domain; NPM will request a new Let’s Encrypt certificate. |

### 5. Stopping & cleaning up
```powershell
docker compose down --remove-orphans   # stop containers
# To also delete persisted certificates:
# docker compose down --remove-orphans --volumes
```

### 6. Advanced configuration (optional)
- Environment variables for outbound proxies (`HTTP_PROXY`, `HTTPS_PROXY`) are already passed through.
- To customise FastAPI settings edit `src/cui_scan/web/app.py` and rebuild.
- For CI/CD pipelines you can push the built image to a registry:
```bash
docker tag cui-scan:latest myregistry.com/cui-scan:latest
docker push myregistry.com/cui-scan:latest
```
---
*The Docker and NPM files (`Dockerfile`, `docker-compose.yml`) are now part of the repository.*

## Deploy to a VPS (Docker + Nginx Proxy Manager)

Deploying **CUI‑Scan** to a remote Linux VPS is straightforward thanks to the Docker and NPM setup. Below is a typical workflow that works on popular cloud providers (DigitalOcean, Hetzner, Linode, AWS EC2, etc.).

### 1. Prepare the VPS
1. **Create a server** – a modest VM (2 vCPU, 4 GB RAM) is enough for the API and the SQLite DB.
2. **Install Docker & Docker‑Compose** (official scripts):
```bash
# Update packages
sudo apt update && sudo apt upgrade -y

# Install Docker Engine
curl -fsSL https://get.docker.com | sh
sudo usermod -aG docker $USER   # log out/in after this

# Install Docker Compose (v2 plugin)
sudo apt-get install -y docker-compose-plugin
```
3. **Open firewall ports** (ufw is common on Ubuntu):
```bash
sudo ufw allow OpenSSH
sudo ufw allow 80/tcp   # HTTP for NPM
sudo ufw allow 443/tcp  # HTTPS for NPM & your domain
sudo ufw allow 81/tcp   # NPM UI (optional)
sudo ufw enable
```

### 2. Transfer the project files
You can either **clone the repository** directly on the server or **copy a built archive**.
#### Option A – Git clone (recommended)
```bash
git clone https://github.com/your-org/cui-scan.git
cd cui-scan
```
#### Option B – Archive upload
```bash
# From your local machine (PowerShell)
Compress-Archive -Path .\\cui-scan -DestinationPath cui-scan.zip
scp cui-scan.zip user@your-vps:/home/user/
ssh user@your-vps "unzip cui-scan.zip && rm cui-scan.zip && cd cui-scan"
```

### 3. Adjust configuration (optional)
- **Domain name** – edit `docker-compose.yml` and change the `VIRTUAL_HOST` and `LETSENCRYPT_HOST` environment variables to your real domain (e.g., `mycompany.com`).
- **Email for Let’s Encrypt** – set `LETSENCRYPT_EMAIL` to a valid address.
- **Proxy for outbound calls** – if the VPS sits behind a corporate proxy, add `HTTP_PROXY`/`HTTPS_PROXY` values under the `environment:` block of the `cui-scan` service.
- **Persistent data** – optionally mount a volume for the SQLite DB so it survives image updates:
```yaml
services:
  cui-scan:
    volumes:
      - ./data:/app/data   # create a ./data folder on the VPS
```

### 4. Build and launch the stack
```bash
# Build the multi‑stage image
sudo docker compose build

# Start everything in detached mode
sudo docker compose up -d
```
Docker will pull the NPM image, build the CUI‑Scan image, and start both containers.

### 5. Verify the deployment
1. **NPM UI** – open `http://your-vps-ip:81` in a browser, log in with the default credentials (`admin@example.com` / `changeme`). Change the admin password immediately.
2. **Proxy host** – NPM should have automatically created a host entry for the domain you set. Enable **Force SSL** in the SSL tab.
3. **Check the API** – once the SSL certificate is issued, run:
```bash
curl -k https://cui-scan.yourdomain.com/api/health
# Expected output: {"status":"ok","service":"cui-scan"}
```
4. **Open the UI** – navigate to `https://cui-scan.yourdomain.com` and you should see the FastAPI front‑end.

### 6. Updating the application
```bash
# Pull latest code
git pull origin main
# Re‑build the image
sudo docker compose build
# Restart containers
sudo docker compose up -d --force-recreate
```
The SQLite DB stored in `./data` (if you used the volume) remains untouched.

### 7. Back‑up & restore
- **Database backup** – the SQLite file lives at `./data/onrc.db`. Backup with:
```bash
tar czf backup-$(date +%F).tar.gz data/
```
- **Docker volumes** – you can snapshot the `letsencrypt` volume to keep TLS certificates.

### 8. Security hardening (optional but recommended)
- Change NPM default passwords and enable 2‑FA if supported.
- Restrict UI access – allow `81/tcp` only from your IP or configure an IP‑allowlist.
- Enable Fail2Ban on SSH and Docker services.
- Regularly update images:
```bash
sudo docker compose pull
sudo docker compose up -d --force-recreate
```
---
**That’s it!** Your CUI‑Scan instance is now running on a remote VPS behind a fully‑featured reverse proxy with automatic HTTPS.
