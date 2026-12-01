import asyncio
from datetime import datetime, timedelta
import fcntl
import json
from pathlib import Path

import pytest

from weread.server_runner import scheduled_run
from weread.store import TZ

NOW = datetime(2026, 12, 1, 0, tzinfo=TZ)


def test_success_suppresses_later_checks_on_same_day(tmp_path):
    calls = []
    async def execute(config, data, reports):
        calls.append(True)
        reports.mkdir(parents=True)
        (reports/'result.json').write_text(json.dumps({'mode': 'daily', 'status': 'executed'}))
        return 0
    for hour in (0, 6, 12, 18):
        assert asyncio.run(scheduled_run(tmp_path, execute, lambda: NOW+timedelta(hours=hour))) == 0
    assert len(calls) == 1
    assert asyncio.run(scheduled_run(tmp_path, execute, lambda: NOW+timedelta(days=1))) == 0
    assert len(calls) == 2


def test_failed_run_is_retried_and_state_is_reused(tmp_path):
    calls = []
    async def execute(config, data, reports):
        calls.append(data)
        return 1
    for hour in (0, 6):
        assert asyncio.run(scheduled_run(tmp_path, execute, lambda: NOW+timedelta(hours=hour))) == 1
    assert calls == [tmp_path/'cloud', tmp_path/'cloud']
    assert not list(tmp_path.rglob('*.success.json'))


def test_process_lock_prevents_duplicate_execution(tmp_path):
    (tmp_path/'scheduler').mkdir()
    async def execute(*args):
        pytest.fail('another task holds the lock')
    with (tmp_path/'scheduler/runner.lock').open('a') as lock:
        fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        assert asyncio.run(scheduled_run(tmp_path, execute, lambda: NOW)) == 0


def test_cross_midnight_run_does_not_mark_next_day_done(tmp_path):
    times = iter([NOW, NOW+timedelta(days=1)])
    async def execute(config, data, reports):
        reports.mkdir(parents=True)
        (reports/'result.json').write_text(json.dumps({'mode': 'daily', 'status': 'executed'}))
        return 0
    assert asyncio.run(scheduled_run(tmp_path, execute, lambda: next(times))) == 0
    assert not list(tmp_path.rglob('*.success.json'))


def test_partial_result_cannot_suppress_retry(tmp_path):
    async def execute(config, data, reports):
        reports.mkdir(parents=True)
        (reports/'result.json').write_text(json.dumps({'mode': 'daily', 'status': 'partial'}))
        return 0
    with pytest.raises(ValueError):
        asyncio.run(scheduled_run(tmp_path, execute, lambda: NOW))
    assert not list(tmp_path.rglob('*.success.json'))
