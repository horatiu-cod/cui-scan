import subprocess, time, sys, httpx

# launch uvicorn as a subprocess
proc = subprocess.Popen([
    r".venv\Scripts\uvicorn",
    "src.cui_scan.web.app:app",
    "--host",
    "127.0.0.1",
    "--port",
    "8000",
    "--log-level",
    "error",
])

# give server time to start (retry)
for _ in range(30):
    try:
        r = httpx.get("http://127.0.0.1:8000/api/health", timeout=1.0)
        print(r.json())
        break
    except Exception:
        time.sleep(0.5)
else:
    print("Server did not respond", file=sys.stderr)
    proc.terminate()
    sys.exit(1)

# server responded, shut it down
proc.terminate()
proc.wait()
print("Server stopped")
