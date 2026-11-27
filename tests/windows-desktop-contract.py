#!/usr/bin/env python3
"""Offline PowerShell launcher checks with fake Docker and a local HTTP server."""
import http.server
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import threading

ROOT = Path(__file__).resolve().parents[1]
PWSH = os.environ.get('PWSH') or shutil.which('pwsh')
if not PWSH:
    raise SystemExit('PowerShell is required for the launcher contract (set PWSH).')

class Handler(http.server.BaseHTTPRequestHandler):
    def do_GET(self):
        self.send_response(200); self.end_headers(); self.wfile.write(b'{}')
    def log_message(self, *_):
        pass

with tempfile.TemporaryDirectory() as temp:
    root = Path(temp)
    project = root / 'project'; project.mkdir()
    (project / 'scripts').mkdir(); (project / 'config').mkdir()
    for name in ('Start-DockerDesktop.ps1', 'compose.customer.yml', 'compose.desktop.yml'):
        shutil.copy(ROOT / name, project / name)
    shutil.copy(ROOT / 'scripts/setup-customer.py', project / 'scripts/setup-customer.py')
    (project / 'scripts/windows-initialize.py').write_text('from pathlib import Path\nPath(".local/windows-admin.json").write_text("{}")\n')
    (project / 'scripts/sync-local-faqs.py').write_text('print("fake local sync")\n')
    bins = root / 'bin'; bins.mkdir()
    (bins / 'python.exe').symlink_to(sys.executable)
    docker = bins / 'docker.exe'
    docker.write_text('''#!/bin/sh
printf '%s\\n' "$*" >> "$DOCKER_LOG"
case "$*" in
  "context inspect desktop-linux") exit 0 ;;
  *" info --format "*) echo linux; exit 0 ;;
  *" volume inspect "*) test -f "$MOCK_VOLUME"; exit $? ;;
  *" compose "*) exit 0 ;;
  *) exit 5 ;;
esac
''')
    docker.chmod(0o755)
    git = bins / 'git.exe'
    git.write_text('''#!/bin/sh
case "$*" in
  "rev-parse --show-toplevel") pwd ;;
  "symbolic-ref --quiet --short HEAD") echo main ;;
  "remote get-url origin") echo https://github.com/ParseC-ctrl/xianyu-intelligent-cs.git ;;
  "diff --quiet"|"diff --cached --quiet"|"fetch "*|"merge-base "*|"merge "*) exit 0 ;;
  *) exit 5 ;;
esac
''')
    git.chmod(0o755)
    server = http.server.HTTPServer(('127.0.0.1', 0), Handler)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    env = dict(os.environ, PATH=str(bins)+os.pathsep+os.environ['PATH'],
               DOCKER_LOG=str(root/'docker.log'), MOCK_VOLUME=str(root/'volume'),
               SAAS_CUSTOMER_WEB_PORT=str(server.server_port),
               ProgramFiles=str(root), LOCALAPPDATA=str(root))
    def run(*args):
        return subprocess.run([PWSH,'-NoProfile','-File',str(project/'Start-DockerDesktop.ps1'),
                               '-NoBrowser','-NoPause',*args], cwd=project, env=env,
                              text=True, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, timeout=30)
    def calls():
        return (root/'docker.log').read_text() if (root/'docker.log').exists() else ''
    try:
        missing = run()
        assert missing.returncode != 0 and 'No existing data volume' in missing.stdout, missing.stdout
        assert not (project/'config/customer.env').exists()
        assert ' up ' not in calls()
        fresh = run('-Initialize','-Build')
        assert fresh.returncode == 0, fresh.stdout
        assert (project/'config/customer.env').exists() and (project/'.local/windows-admin.json').exists()
        assert ' up -d --build' in calls(), calls()
        (root/'volume').touch()
        (project/'config/customer.env').unlink()
        before = calls()
        missing_key = run('-Initialize')
        assert missing_key.returncode != 0 and 'config/customer.env is missing' in missing_key.stdout, missing_key.stdout
        assert not (project/'config/customer.env').exists()
        assert calls().count(' up ') == before.count(' up ')
        (project/'config/customer.env').write_text('SAAS_CUSTOMER_WEB_PORT=4173\nSAAS_AI_MASTER_KEY=fixture\n')
        updated = run('-Update')
        assert updated.returncode == 0, updated.stdout
        assert calls().count(' up -d --build') == 2, calls()
        print('Docker Desktop launcher: setup, update and existing-volume key safeguards passed (mocked Docker/Git).')
    finally:
        server.shutdown(); server.server_close()
