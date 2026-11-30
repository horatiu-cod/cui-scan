import threading, time, sys
import httpx
from uvicorn import Config, Server
from cui_scan.web.app import app

def start_server():
    config = Config(app=app, host="127.0.0.1", port=8000, log_level="error")
    server = Server(config)
    # run until shutdown
    server.run()

# launch server in a daemon thread so it exits when main thread ends
thread = threading.Thread(target=start_server, daemon=True)
thread.start()

# wait for server to be ready
for _ in range(20):
    try:
        resp = httpx.get("http://127.0.0.1:8000/api/health", timeout=1.0)
        print(resp.json())
        break
    except Exception:
        time.sleep(0.5)
else:
    print("Server did not respond", file=sys.stderr)
    sys.exit(1)

# give some time before exiting to ensure clean shutdown
time.sleep(0.5)
# exiting main thread will stop daemon thread
sys.exit(0)
