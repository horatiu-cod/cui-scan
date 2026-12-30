# CUI-Scan — Inteligență Corporativă & Due Diligence România

Aplicație web și CLI pentru verificarea completă a firmelor din România după CUI/CIF, agregând surse oficiale într-un profil unitar.

## De ce Python?

1. **Integrare nativă SOAP/XML pentru ECRIS (`portalquery.just.ro`)**: Serviciul oficial al instanțelor judecătorești din România este un endpoint SOAP/XML (`Query.asmx`). Python oferă `lxml` + `httpx` pentru parsare XML sigură (XXE‑safe) și rapidă chiar și la limita de 1.000 de dosare per interogare.
2. **Procesare streaming a datelor deschise ONRC (~1,1 GB CSV)**: ONRC publică lunar pe `data.gov.ro` seturile oficiale `OD_FIRME.CSV` (~696 MB), `OD_REPREZENTANTI_LEGALI.CSV` (~336 MB) și `OD_STARE_FIRMA.CSV` (~92 MB). Python le procesează linie cu linie în memorie constantă (`csv` + `sqlite3` WAL) și le indexează local pentru căutări instantanee (< 5 ms) ale administratorilor și firmelor asociate.
3. **Orchestrare asincronă & calcul financiar (Altman Z’)**: Cu `asyncio` și `httpx.AsyncClient`, aplicația interoghează în paralel API‑ul ANAF v9, toți anii de bilanț ANAF (2020‑prezent) și ECRIS, calculând automat seriile istorice și scorul de risc Altman Z’.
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

### 1. Pull or build the image
```powershell
# Pull the prebuilt image from Docker Hub (used by docker-compose.yml)
docker compose pull

# Or build locally from Dockerfile (multi-stage uv build, non-root user)
docker build -t <your_repo_name>/cui-scan:latest .
```

### 2. Start the stack
```powershell
docker compose up -d
```
- **Nginx Proxy Manager UI** → Because port 81 listens on localhost only, open an SSH tunnel from your own computer:
```bash
ssh -L 8181:127.0.0.1:81 user@your-vps-ip
```
Keep that window open and browse to http://localhost:8181. NPM shows Welcome! and asks you to create your admin account. Use a long, unique password.
- In the NPM UI, create a **Proxy Host** pointing to forward hostname `cui-scan` and port `8000` (both services share the `proxy` bridge network, created automatically by Compose).
- HTTPS can be configured directly in the NPM UI via Let’s Encrypt (certificates stored in `./npm/letsencrypt`).

### 3. Access the application
- Open the domain you configured in NPM → the FastAPI UI appears.
- Health endpoint: `https://<your-domain>/api/health` returns `{"status":"ok","service":"cui-scan"}`.

### 4. Managing the proxy (via UI)
| Action | How‑to |
|--------|--------|
| **Add basic‑auth** | In the NPM dashboard, edit the created host → **Access List** → add a user/password. |
| **Force HTTPS** | Enable the *SSL* tab and check *Force SSL*. |
| **Change the domain** | Edit the host rule in NPM to your real domain; NPM will request a new Let’s Encrypt certificate. |

### 5. Stopping & cleaning up
```powershell
docker compose down --remove-orphans   # stop containers and remove the proxy network
# To also delete persisted certificates:
docker compose down --remove-orphans --volumes
```

### 6. CI/CD (Docker Hub)
The repository includes a GitHub Actions workflow at `.github/workflows/docker-publish.yml` that builds and pushes `[dockerhub_username]/cui-scan` to Docker Hub on pushes to `main`, `v*` tags, or manual dispatch. Configure the `DOCKERHUB_USERNAME` and `DOCKERHUB_TOKEN` repository secrets in GitHub to enable it.

### 7. Securitate (Basic Auth & Rate Limiting)
Aplicația include middleware integrat pentru **HTTP Basic Auth** și **limitare a ratei de cereri (rate limiting)** pe bază de sliding window per IP (pentru prevenirea scraping-ului și a atacurilor brute-force):

- **Basic Auth** este activ automat doar când ambele variabile (`CUI_SCAN_AUTH_USERNAME` și `CUI_SCAN_AUTH_PASSWORD`) sunt setate.
- **Rate Limiting** folosește o cotă generală și una mai strictă pentru `/api/scan/*`, respectă headerele `X-Forwarded-For` / `X-Real-IP` din spatele Nginx Proxy Manager și răspunde cu `429 Too Many Requests` + `Retry-After`.
- Endpoint-ul `/api/health` este exceptat de la autentificare și rate limiting (iar `/static/*` de la rate limiting).

| Variabilă de mediu | Valoare implicită | Descriere |
|--------------------|-------------------|-----------|
| `CUI_SCAN_AUTH_USERNAME` | *(nesetat)* | Utilizator pentru HTTP Basic Auth |
| `CUI_SCAN_AUTH_PASSWORD` | *(nesetat)* | Parolă pentru HTTP Basic Auth |
| `CUI_SCAN_RATE_LIMIT_ENABLED` | `true` | Activează/dezactivează rate limiting |
| `CUI_SCAN_RATE_LIMIT_REQUESTS` | `60` | Cereri generale permise per fereastră / IP |
| `CUI_SCAN_RATE_LIMIT_SCAN_REQUESTS` | `15` | Cereri `/api/scan/*` permise per fereastră / IP |
| `CUI_SCAN_RATE_LIMIT_WINDOW_SECONDS` | `60` | Durata ferestrei de limitare (secunde) |
| `CUI_SCAN_TRUST_PROXY_HEADERS` | `true` | Folosește `X-Forwarded-For` / `X-Real-IP` pentru IP-ul clientului |

Exemplu de activare în `docker-compose.yml`:
```yaml
services:
  cui-scan:
    environment:
      - CUI_SCAN_AUTH_USERNAME=admin
      - CUI_SCAN_AUTH_PASSWORD=schimba-parola
      - CUI_SCAN_RATE_LIMIT_SCAN_REQUESTS=15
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
1. **NPM UI** – Because port 81 listens on localhost only, open an SSH tunnel from your own computer:
```bash
ssh -L 8181:127.0.0.1:81 user@your-vps-ip
```
Keep that window open and browse to http://localhost:8181. NPM shows Welcome! and asks you to create your admin account. Use a long, unique password.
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
