import subprocess, time, sys
import httpx

# Start uvicorn server
proc = subprocess.Popen([
    r".venv\Scripts\uvicorn",
    "src.cui_scan.web.app:app",
    "--host",
    "127.0.0.1",
    "--port",
    "8000",
])

# Wait for server to become ready (simple poll)
for _ in range(20):
    try:
        r = httpx.get("http://127.0.0.1:8000/api/health", timeout=1.0)
        print(r.json())
        break
    except Exception:
        time.sleep(0.5)
else:
    print("Server did not respond", file=sys.stderr)
    sys.exit(1)

# Shut down server
proc.terminate()
proc.wait()
