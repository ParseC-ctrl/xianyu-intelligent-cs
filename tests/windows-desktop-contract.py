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
    (project / 'scripts/sync-local-faqs.py').write_text('import os,sys\nfrom pathlib import Path\np=Path(os.environ["MOCK_SYNC_LOG"])\nwith p.open("a") as f: f.write(" ".join(sys.argv[1:])+"\\n")\nif "--configure" in sys.argv: Path(".local/faq-sync.json").write_text("{}")\n')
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
  "diff --quiet") exit "${MOCK_DIFF_EXIT:-0}" ;;
  "diff --cached --quiet") exit "${MOCK_STAGED_EXIT:-0}" ;;
  "clone "*|"-C "*) exec git "$@" ;;
  "fetch "*|"merge-base "*|"merge "*) exit 0 ;;
  *) exit 5 ;;
esac
''')
    git.chmod(0o755)
    server = http.server.HTTPServer(('127.0.0.1', 0), Handler)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    env = dict(os.environ, PATH=str(bins)+os.pathsep+os.environ['PATH'],
               DOCKER_LOG=str(root/'docker.log'), MOCK_VOLUME=str(root/'volume'),
               MOCK_SYNC_LOG=str(root/'sync.log'),
               SAAS_CUSTOMER_WEB_PORT=str(server.server_port),
               ProgramFiles=str(root), LOCALAPPDATA=str(root))
    def run(*args, input_text=None):
        return subprocess.run([PWSH,'-NoProfile','-File',str(project/'Start-DockerDesktop.ps1'),
                               '-NoBrowser','-NoPause',*args], cwd=project, env=env,
                              input=input_text, text=True, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, timeout=30)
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
        (project/'deployment-assets').mkdir()
        (project/'deployment-assets/customer-faq-updates.json').write_text('{"faqs":[]}')
        updated = run('-Update')
        assert updated.returncode == 0, updated.stdout
        assert calls().count(' up -d --build') == 2, calls()
        assert '--configure' in (root/'sync.log').read_text()
        menu = subprocess.run([PWSH,'-NoProfile','-File',str(project/'Start-DockerDesktop.ps1')],
                              cwd=project, env=env, input='2\n\n', text=True,
                              stdout=subprocess.PIPE, stderr=subprocess.STDOUT, timeout=30)
        assert menu.returncode == 0 and '更新代码、重新构建并启动' in menu.stdout, menu.stdout
        assert calls().count(' up -d --build') == 3, calls()
        assert (root/'sync.log').read_text().count('--configure') == 1
        assert '--validate' in (root/'sync.log').read_text()
        # Git uses 1 for a difference and a fatal code for unreadable objects.
        before_up = calls().count(' up ')
        for key, code, expected in [('MOCK_DIFF_EXIT', '1', 'Tracked files have local changes'),
                                    ('MOCK_STAGED_EXIT', '1', 'Staged changes exist'),
                                    ('MOCK_DIFF_EXIT', '128', 'Git 无法读取当前仓库'),
                                    ('MOCK_STAGED_EXIT', '128', 'Git 无法读取当前仓库')]:
            env[key] = code
            failed = run('-Update')
            assert failed.returncode and expected in failed.stdout, failed.stdout
            del env[key]
        assert calls().count(' up ') == before_up

        # Recovery reads the trusted origin into a new repo; use a local origin on this fixture.
        upstream = root / 'upstream'
        subprocess.run(['git','init','--quiet','-b','main',str(upstream)], check=True)
        (upstream / 'config').mkdir()
        (upstream / 'config/blank.example').touch()
        for name in ('Start-DockerDesktop.ps1','Start-DockerDesktop.cmd'):
            shutil.copy(ROOT / name, upstream / name)
        subprocess.run(['git','-C',str(upstream),'add','.'], check=True)
        subprocess.run(['git','-C',str(upstream),'-c','user.name=fixture','-c','user.email=fixture@example.invalid',
                        'commit','--quiet','-m','fixture'], check=True)
        env.update(GIT_CONFIG_COUNT='1', GIT_CONFIG_KEY_0='url.' + upstream.as_uri() + '.insteadOf',
                   GIT_CONFIG_VALUE_0='https://github.com/ParseC-ctrl/xianyu-intelligent-cs.git')
        saved_calls = calls()
        source_only = project / 'local-edit.txt'
        source_only.write_text('local change')
        recovered = run('-Menu', input_text='4\n')
        assert recovered.returncode == 0, recovered.stdout
        target = root / 'XianyuCS/project'
        for name in ('config/customer.env','.local/windows-admin.json','.local/faq-sync.json',
                     'deployment-assets/customer-faq-updates.json'):
            assert (target / name).read_bytes() == (project / name).read_bytes()
        assert source_only.is_file() and not (target / source_only.name).exists() and calls() == saved_calls
        existing = run('-Recover')
        assert existing.returncode and '恢复目录已存在' in existing.stdout, existing.stdout
        assert calls() == saved_calls
        conflict = run('-Start','-Update')
        assert conflict.returncode != 0 and 'Choose either -Start or -Update' in conflict.stdout, conflict.stdout
        calls_before = calls()
        sync_before = (root/'sync.log').read_text()
        (bins/'python.exe').unlink()
        stopped = run('-Stop')
        assert stopped.returncode == 0 and '项目容器已停止' in stopped.stdout, stopped.stdout
        assert calls().count(' stop') == 1 and calls().count(' up ') == calls_before.count(' up '), calls()
        assert (root/'sync.log').read_text() == sync_before
        assert (project/'config/customer.env').exists() and (root/'volume').exists()
        menu_stop = subprocess.run([PWSH,'-NoProfile','-File',str(project/'Start-DockerDesktop.ps1')],
                                   cwd=project, env=env, input='3\n\n', text=True,
                                   stdout=subprocess.PIPE, stderr=subprocess.STDOUT, timeout=30)
        assert menu_stop.returncode == 0 and '停止项目' in menu_stop.stdout, menu_stop.stdout
        assert calls().count(' stop') == 2 and (root/'sync.log').read_text() == sync_before
        invalid = run('-Stop','-Update')
        assert invalid.returncode != 0 and '-Stop cannot be combined' in invalid.stdout, invalid.stdout
        print('Docker Desktop launcher: setup, start, update, stop, FAQ and volume safeguards and recovery into a clean clone passed.')
    finally:
        server.shutdown(); server.server_close()
