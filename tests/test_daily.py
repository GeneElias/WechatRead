import json
from pathlib import Path
import asyncio
from datetime import datetime, timedelta
from types import SimpleNamespace

import pytest

from weread.daily import read_to_daily_target
from weread.models import Settings
from weread.official import daily_seconds, week_start, StatisticsUnavailable
from weread.store import TZ

NOW = datetime(2026, 12, 1, 15, tzinfo=TZ)
KEY = str(int(NOW.replace(hour=0).timestamp()))


def test_daily_accepts_only_explicit_current_day_seconds():
    body = {'baseTime': week_start(NOW), 'totalReadTime': 1000, 'readTimes': {KEY: 120}}
    assert daily_seconds(body, NOW) == 120
    for changes in ({'readTimes': {}}, {'readTimes': {KEY: True}},
                    {'readTimes': {KEY: '120'}}, {'readTimes': {KEY: -1}},
                    {'readTimes': {KEY: 1001}}, {'baseTime': week_start(NOW)-604800}):
        with pytest.raises(StatisticsUnavailable):
            daily_seconds({**body, **changes}, NOW)


async def scenario(values, slow=False, cross=False, settings=None):
    state = {'time': 0, 'date': NOW, 'reads': []}
    class Stats:
        def __init__(self):
            self.values = iter(values)
            self.last = None
        async def daily(self):
            self.last = next(self.values, self.last)
            if isinstance(self.last, Exception):
                raise self.last
            return self.last
    class Page:
        url = 'https://weread.qq.com/web/reader/test'
        async def goto(self, url, **kwargs):
            return SimpleNamespace(status=200)
    class Browser:
        lock = asyncio.Lock()
        page = Page()
        async def read(self, seconds):
            state['reads'].append(seconds)
            state['time'] += 480 if slow else seconds
            if cross:
                state['date'] += timedelta(days=1)
            return {'elapsed_seconds': seconds, 'requests': {'sent': 1}}
    async def sleep(seconds):
        state['time'] += seconds
    result = await read_to_daily_target(Browser(), settings or Settings(book_url=Page.url), Stats(),
                                       clock=lambda: state['date'], monotonic=lambda: state['time'], sleep=sleep)
    return result, state


def test_two_minutes_is_topped_up_and_not_local_time():
    result, state = asyncio.run(scenario([120, 240, 300]))
    assert state['reads'] == [120, 90]
    assert result['daily']['after_seconds'] == 300
    assert result['reading'] == 'confirmed_by_official'


def test_already_met_does_not_read():
    result, state = asyncio.run(scenario([300]))
    assert state['reads'] == []
    assert result['daily']['status'] == 'confirmed_by_official'


@pytest.mark.parametrize('values,options,status', [
    ([120], {}, 'no_official_progress'),
    ([120, 100], {}, 'unavailable'),
    ([120, 180], {'slow': True}, 'budget_exhausted'),
    ([120, 300], {'cross': True}, 'day_changed'),
    ([StatisticsUnavailable('api_key_unavailable')], {}, 'unavailable'),
])
def test_daily_limits_and_errors_do_not_claim_success(values, options, status):
    result, state = asyncio.run(scenario(values, **options))
    assert result['daily']['status'] == status
    assert result['reading'] == 'pending_verification'


def test_missing_bucket_allows_only_one_initial_minute_then_requires_evidence():
    error = StatisticsUnavailable('daily_bucket_unavailable')
    result, state = asyncio.run(scenario([error, error]))
    assert state['reads'] == [60]
    assert result['daily']['status'] == 'unavailable'
    assert result['daily']['after_seconds'] is None
    assert state['time'] == 100
    assert result['daily']['reason'] == 'daily_bucket_unavailable'


def test_delayed_bucket_rechecks_before_reading_more():
    missing = StatisticsUnavailable('daily_bucket_unavailable')
    result, state = asyncio.run(scenario([missing, missing, missing, 240, 300]))
    assert state['reads'] == [60, 90]
    assert state['time'] == 190
    assert result['reading'] == 'confirmed_by_official'


def test_missing_bucket_cannot_extend_exhausted_budget():
    missing = StatisticsUnavailable('daily_bucket_unavailable')
    result, state = asyncio.run(scenario([120, missing, 300], slow=True))
    assert state['time'] == 480
    assert result['daily']['after_seconds'] == 120
    assert result['reading'] == 'pending_verification'


def test_final_chunk_reserves_time_for_verification():
    result, state = asyncio.run(scenario([0, 10, 20, 30, 300]))
    assert state['reads'] == [120, 120, 120, 110]
    assert result['reading'] == 'confirmed_by_official'


def test_actions_slow_credit_continues_past_eight_minutes_until_confirmed():
    path = Path(__file__).resolve().parents[1] / 'config/actions.json'
    settings = Settings.model_validate(json.loads(path.read_text()))
    assert settings.max_minutes == 20
    result, state = asyncio.run(scenario(
        [0, 30, 60, 90, 120, 150, 180, 210, 240, 270, 300], settings=settings))
    assert 480 < state['time'] < 1200
    assert result['daily']['after_seconds'] == 300
    assert result['reading'] == 'confirmed_by_official'
