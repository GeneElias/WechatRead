#!/usr/bin/env python3
"""Dependency-free GitHub scheduler; works on Python 3.11+ and holds no reader secrets."""
import argparse
from datetime import datetime, timedelta, timezone
import fcntl
import json
import os
from pathlib import Path
import re
import sys
from urllib.parse import urlencode
from urllib.request import Request, urlopen

TZ = timezone(timedelta(hours=8))
WORKFLOWS = ('scheduled-read.yml', 'daily-read.yml', 'feishu-login-test.yml')
ACTIVE = {'queued', 'in_progress', 'waiting', 'pending', 'requested'}
MARKER = '官方今日阅读目标已核实'
WEEKLY_MARKER = '周六官方五小时目标已核实'


def cycle_date(current):
    """A scheduling cycle starts at 09:00 Beijing."""
    return (current.astimezone(TZ) - timedelta(hours=9)).date()


def timestamp_cycle(value):
    return cycle_date(datetime.fromisoformat(value.replace('Z', '+00:00')))


class GitHub:
    def __init__(self, repository, token):
        if not re.fullmatch(r'[A-Za-z0-9_.-]+/[A-Za-z0-9_.-]+', repository):
            raise ValueError('Invalid repository')
        self.base = 'https://api.github.com/repos/' + repository
        self.token = token

    def request(self, path, payload=None):
        request = Request(self.base + path, data=json.dumps(payload).encode() if payload is not None else None,
                          headers={'Authorization': 'Bearer ' + self.token,
                                   'Accept': 'application/vnd.github+json',
                                   'X-GitHub-Api-Version': '2022-11-28',
                                   'Content-Type': 'application/json', 'User-Agent': 'weread-scheduler'})
        with urlopen(request, timeout=30) as response:
            body = response.read()
            return json.loads(body) if body else None

    def pages(self, path, key, query=None):
        for page in range(1, 101):
            params = {**(query or {}), 'per_page': 100, 'page': page}
            rows = self.request(path + '?' + urlencode(params))[key]
            yield from rows
            if len(rows) < 100:
                return
        raise RuntimeError('History pagination limit reached')

    def runs(self, current):
        # Account tasks have a 350-minute bound; include previous dates so a
        # task crossing midnight still blocks overlapping execution.
        since = (current - timedelta(days=2)).astimezone(timezone.utc).isoformat()
        runs = {}
        for workflow in WORKFLOWS:
            for run in self.pages('/actions/workflows/' + workflow + '/runs', 'workflow_runs',
                                  {'branch': 'main', 'created': '>=' + since}):
                runs[run['id']] = run
        return list(runs.values())

    def jobs(self, run):
        return list(self.pages(f"/actions/runs/{int(run['id'])}/attempts/{int(run.get('run_attempt', 1))}/jobs", 'jobs'))

    def dispatch(self, day):
        self.request('/actions/workflows/scheduled-read.yml/dispatches',
                     {'ref': 'main', 'inputs': {'scheduled_date': day.isoformat()}})


def decision(api, current, ignore_run=None):
    runs = [r for r in api.runs(current) if str(r['id']) != str(ignore_run)]
    if any(r['status'] in ACTIVE for r in runs):
        return 'active'
    for run in runs:
        if run.get('conclusion') != 'success':
            continue
        # Actual successful reading, never a gate-only or inspection run.
        for job in api.jobs(run):
            if job.get('conclusion') != 'success':
                continue
            steps = job.get('steps', [])
            if not any(s.get('name') == '执行阅读并核验结果' and s.get('conclusion') == 'success'
                       and timestamp_cycle(s['started_at']) == cycle_date(current) for s in steps):
                continue
            if current.astimezone(TZ).weekday() == 5 and not any(
                    s.get('name') == WEEKLY_MARKER and s.get('conclusion') == 'success'
                    and timestamp_cycle(s['started_at']) == cycle_date(current) for s in steps):
                continue
            for step in steps:
                if (step.get('name') == MARKER and step.get('conclusion') == 'success'
                        and timestamp_cycle(step['started_at']) == cycle_date(current)):
                    return 'done'
    return 'run'


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument('--check-only', action='store_true')
    parser.add_argument('--dry-run', action='store_true')
    parser.add_argument('--date')
    args = parser.parse_args()
    current = datetime.now(TZ)
    day = cycle_date(current)
    if args.date and args.date != day.isoformat():
        outcome = 'stale_date'
    else:
        token = os.environ.get('GH_TOKEN', '').strip()
        if not token:
            raise ValueError('Missing GH_TOKEN')
        api = GitHub(os.environ.get('GITHUB_REPOSITORY', 'GeneElias/WechatRead'), token)
        outcome = decision(api, current, os.environ.get('GITHUB_RUN_ID'))
        if outcome == 'run' and not args.check_only and not args.dry_run:
            api.dispatch(day)
            outcome = 'dispatched'
    print(json.dumps({'date': day.isoformat(), 'decision': outcome}), flush=True)
    if args.check_only:
        with open(os.environ['GITHUB_OUTPUT'], 'a') as output:
            output.write('should_run=' + ('true' if outcome == 'run' else 'false') + '\n')
    return 0


if __name__ == '__main__':
    try:
        # GitHub checks serialize via workflow concurrency. Server calls use a
        # local process lock; token and raw HTTP exceptions are never logged.
        if '--check-only' in sys.argv:
            code = main()
        else:
            lock_path = Path('/var/lib/weread-trigger/trigger.lock')
            lock_path.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
            with lock_path.open('a') as lock:
                try:
                    fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
                except BlockingIOError:
                    print('Another scheduler check is active.', flush=True)
                    raise SystemExit(0)
                code = main()
        raise SystemExit(code)
    except Exception as error:
        print('Scheduler failed (' + type(error).__name__ + '); no success assumed. Check token, permissions and connectivity.', file=sys.stderr)
        raise SystemExit(1)
