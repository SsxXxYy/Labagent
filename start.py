"""LabAgent launcher — starts backend + frontend, opens browser, one-key stop."""
import os
import sys
import time
import urllib.request
import webbrowser

os.chdir(os.path.dirname(os.path.abspath(__file__)))

print("=== LabAgent ===\n")

# Start backend
print("Starting backend ...")
os.system(f'start /min cmd /c "{sys.executable} Script/server.py"')

# Start frontend
print("Starting frontend ...")
os.system('start /min cmd /c "cd WebUI & npm run dev"')

# Wait for backend to be ready
print("Waiting for backend ...", end="", flush=True)
for _ in range(30):
    try:
        urllib.request.urlopen("http://localhost:8000/health", timeout=1)
        print(" ready!")
        break
    except Exception:
        print(".", end="", flush=True)
        time.sleep(1)
else:
    print(" timeout")

print("Opening browser ...")
webbrowser.open("http://localhost:5173")

print(f"\nBackend : http://localhost:8000")
print(f"Frontend: http://localhost:5173")
print("\nPress Enter to stop all servers ...")
input()

print("Stopping servers ...")
os.system('for /f "tokens=5" %a in (\'netstat -ano ^| findstr ":8000 " ^| findstr "LISTENING"\') do taskkill /f /t /pid %a >nul 2>&1')
os.system('for /f "tokens=5" %a in (\'netstat -ano ^| findstr ":5173 " ^| findstr "LISTENING"\') do taskkill /f /t /pid %a >nul 2>&1')
print("All servers stopped.")
