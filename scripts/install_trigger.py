#!/usr/bin/env python3
"""Run as root on the target host. Never takes a token on the command line."""
import getpass
import importlib.util
import json
import os
from pathlib import Path
import pwd
import shutil
import subprocess
import sys
from urllib.error import HTTPError

ROOT = Path('/opt/weread')


def command(*args, check=True):
    return subprocess.run(args, check=check)


def failure_message(error):
    if isinstance(error, HTTPError):
        hints = {
            401: 'Token invalid or expired. Create a new token and paste only its value.',
            403: 'Access denied. Select this repository, Actions read/write, and check owner approval or rate limits.',
            404: 'Repository or workflow not visible. Check resource owner and selected repository GeneElias/WechatRead.',
            429: 'GitHub rate limit reached. Retry later.',
        }
        return f'GitHub HTTP {error.code}. ' + hints.get(error.code, 'GitHub request failed; retry after checking service availability.')
    return 'Installation stopped (' + type(error).__name__ + '). Inspect service status before retrying.'


def install():
    if os.geteuid() != 0 or Path(__file__).resolve().parents[1] != ROOT:
        raise RuntimeError('Run as root from /opt/weread/scripts/install_trigger.py')
    # Check credentials first. A missing/invalid token must not tear down the
    # working setup or start repeated dispatch attempts.
    spec = importlib.util.spec_from_file_location('trigger', ROOT/'scripts/github_trigger.py')
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    config_dir = Path('/etc/weread-trigger')
    env_file = config_dir/'trigger.env'
    if env_file.exists():
        raise RuntimeError('Existing trigger config found; preserve it and inspect the installation before rerunning')
    token = getpass.getpass('GitHub token (repository Actions read/write; hidden): ').strip()
    api = module.GitHub('GeneElias/WechatRead', token)
    api.request('/actions/workflows/scheduled-read.yml')
    outcome = module.decision(api, module.datetime.now(module.TZ))
    print('GitHub access verified; current decision:', outcome, flush=True)

    # Only uninstall the exact previous reader unit; never stop an unrelated
    # service which happens to use the same unit name.
    for unit in ('weread.service', 'weread.timer'):
        data = subprocess.run(['systemctl', 'cat', unit], capture_output=True, text=True)
        if data.returncode == 0:
            expected = 'weread.server_runner' if unit.endswith('.service') else 'Unit=weread.service'
            if expected not in data.stdout:
                raise RuntimeError('Unexpected existing unit: ' + unit)
    for unit in ('weread.timer', 'weread.service', 'weread-inspect.service', 'weread-browser-check.service'):
        command('systemctl', 'stop', unit, check=False)
    command('systemctl', 'disable', 'weread.timer', check=False)
    for name in ('weread.service', 'weread.timer'):
        (Path('/etc/systemd/system')/name).unlink(missing_ok=True)

    # These are the dedicated paths created during this migration. Shared
    # Debian packages and unrelated /root uv installations stay untouched.
    for path in (ROOT/'.venv', ROOT/'.data/browsers', Path('/opt/weread-tools'),
                 Path('/opt/weread-python'), Path('/var/lib/weread')):
        if path.is_symlink():
            raise RuntimeError('Refusing to remove a symlink: ' + str(path))
        if path.exists():
            shutil.rmtree(path)
    Path('/etc/weread/weread.env').unlink(missing_ok=True)
    old_dir = Path('/etc/weread')
    if old_dir.exists() and not any(old_dir.iterdir()):
        old_dir.rmdir()
    try:
        previous_user = pwd.getpwnam('weread')
    except KeyError:
        previous_user = None
    if previous_user and previous_user.pw_dir == '/var/lib/weread':
        command('userdel', 'weread')

    try:
        pwd.getpwnam('weread-trigger')
    except KeyError:
        command('useradd', '--system', '--home-dir', '/var/lib/weread-trigger',
                '--shell', '/usr/sbin/nologin', 'weread-trigger')
    command('install', '-d', '-o', 'weread-trigger', '-g', 'weread-trigger', '-m', '700', '/var/lib/weread-trigger')
    config_dir.mkdir(mode=0o700, exist_ok=True)
    fd = os.open(env_file, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
    with os.fdopen(fd, 'w') as output:
        output.write('GITHUB_REPOSITORY=GeneElias/WechatRead\nGH_TOKEN=' + json.dumps(token) + '\n')
    for name in ('weread-trigger.service', 'weread-trigger.timer', 'weread-log-cleanup.service', 'weread-log-cleanup.timer'):
        target = Path('/etc/systemd/system')/name
        shutil.copyfile(ROOT/'deploy/trigger'/name, target)
        target.chmod(0o644)
    journal_config = Path('/etc/systemd/journald@weread-trigger.conf.d')
    journal_config.mkdir(parents=True, exist_ok=True)
    shutil.copyfile(ROOT/'deploy/trigger/journald/retention.conf', journal_config/'retention.conf')
    command('systemctl', 'daemon-reload')
    command('systemd-analyze', 'verify', '/etc/systemd/system/weread-trigger.service',
            '/etc/systemd/system/weread-trigger.timer')
    # The first real check validates the service environment, reads history and
    # dispatches only when needed. Enable the timer only after that succeeds.
    command('systemctl', 'start', 'weread-trigger.service')
    command('systemctl', 'enable', '--now', 'weread-trigger.timer', 'weread-log-cleanup.timer')
    command('systemctl', 'list-timers', 'weread-trigger.timer', '--no-pager')
    command('journalctl', '--namespace=weread-trigger', '-u', 'weread-trigger.service', '-n', '10', '--no-pager')
    print('Trigger installed. Reader runs only on GitHub; no reader secrets are stored here.', flush=True)


if __name__ == '__main__':
    os.umask(0o077)
    try:
        install()
    except Exception as error:
        print(failure_message(error) + ' No credentials printed.', file=sys.stderr)
        raise SystemExit(1)
