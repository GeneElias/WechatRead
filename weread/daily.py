"""Read only the official current-day deficit, within a shared runtime budget."""
import asyncio
from datetime import datetime
import time

from .browser import LoginRequired
from .official import OfficialStatistics, StatisticsUnavailable
from .store import TZ


async def read_to_daily_target(browser, settings, statistics=None, clock=None,
                               monotonic=None, sleep=asyncio.sleep):
    clock = clock or (lambda: datetime.now(TZ))
    monotonic = monotonic or time.monotonic
    day = clock().astimezone(TZ).date()
    target = settings.target_minutes * 60
    started = monotonic()
    daily = {'status': 'unavailable', 'date': day.isoformat(), 'target_seconds': target,
             'before_seconds': None, 'after_seconds': None}
    result = {'daily': daily, 'reading': 'pending_verification', 'checkin': 'not_configured',
              'elapsed_seconds': 0, 'requests': {'sent': 0, 'accepted': 0, 'rejected': 0}}
    statistics = statistics or OfficialStatistics(browser)
    try:
        async with browser.lock:
            daily['failure_phase'] = 'statistics'
            try:
                before = await statistics.daily()
            except StatisticsUnavailable as error:
                if error.reason != 'daily_bucket_unavailable':
                    raise
                # Missing is not zero. Allow one bounded initial minute to
                # populate a new day's bucket, then require official evidence.
                before = None
            daily.update(before_seconds=before, after_seconds=before)
            stalled = 0
            while True:
                if clock().astimezone(TZ).date() != day:
                    daily['status'] = 'day_changed'
                    break
                if daily['after_seconds'] is not None and daily['after_seconds'] >= target:
                    daily['status'] = 'confirmed_by_official'
                    result['reading'] = 'confirmed_by_official'
                    break
                remaining = settings.max_minutes * 60 - (monotonic() - started)
                if remaining <= 10:
                    daily['status'] = 'budget_exhausted'
                    break
                daily['failure_phase'] = 'reader'
                response = await browser.page.goto(settings.book_url, wait_until='domcontentloaded')
                if (response and response.status >= 400) or '/web/reader/' not in browser.page.url:
                    raise StatisticsUnavailable('reader_unavailable')
                current = clock().astimezone(TZ)
                midnight_seconds = 86400 - (current.hour * 3600 + current.minute * 60 + current.second + current.microsecond / 1e6)
                remaining = settings.max_minutes * 60 - (monotonic() - started)
                if current.date() != day or remaining <= 0:
                    continue
                needed = 60 if daily['after_seconds'] is None else target - daily['after_seconds'] + 30
                # Leave room for browser cleanup and the final statistics request.
                window = min(remaining, midnight_seconds)
                if window <= 10:
                    daily['status'] = 'budget_exhausted'
                    break
                seconds = min(120, needed, window - 10)
                try:
                    async with asyncio.timeout(window - 5):
                        reading = await browser.read(seconds)
                except TimeoutError:
                    daily.update(status='unavailable', reason='reader_timeout')
                    break
                result['elapsed_seconds'] += reading['elapsed_seconds']
                for key in result['requests']:
                    result['requests'][key] += reading.get('requests', {}).get(key, 0)
                daily['failure_phase'] = 'statistics'
                previous = daily['after_seconds']
                if clock().astimezone(TZ).date() != day:
                    daily['status'] = 'day_changed'
                    break
                for attempt in range(3):
                    if clock().astimezone(TZ).date() != day:
                        break
                    try:
                        after = await statistics.daily()
                    except StatisticsUnavailable as error:
                        # A new day's entry may appear after the read request.
                        # Poll only, without starting another unverified read.
                        if error.reason != 'daily_bucket_unavailable' or attempt == 2:
                            raise
                        remaining = settings.max_minutes * 60 - (monotonic() - started)
                        if remaining <= 20:
                            raise
                    else:
                        if previous is not None and after < previous:
                            raise StatisticsUnavailable('statistics_regressed')
                        daily['after_seconds'] = after
                        if previous is None or after > previous or after >= target:
                            break
                        remaining = settings.max_minutes * 60 - (monotonic() - started)
                    if attempt == 2 or remaining <= 0:
                        break
                    await sleep(min(20, remaining))
                stalled = stalled + 1 if daily['after_seconds'] == previous else 0
                if stalled >= 2:
                    daily['status'] = 'no_official_progress'
                    break
    except StatisticsUnavailable as error:
        daily.update(status='unavailable', reason=error.reason)
    except LoginRequired:
        raise
    except Exception:
        daily.update(status='unavailable', reason='daily_execution_failed')
    # Login loss is recovered by the cloud runner; other failures preserve
    # the latest official snapshot without exposing raw exception text.
    return result
