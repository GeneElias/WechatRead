"""Saturday Beijing catch-up, verified only by official current-week statistics."""
import asyncio
import json
from datetime import datetime, timedelta
import time

from .browser import LoginRequired
from .official import OfficialStatistics, StatisticsUnavailable
from .store import TZ

TARGET = 5 * 3600
BUDGET = 320 * 60
CHUNK = 2 * 60


async def _attempt(browser, settings, statistics=None, clock=None, monotonic=None, sleep=asyncio.sleep, budget=BUDGET, minimum=None, sunday_date=None):
    clock = clock or (lambda: datetime.now(TZ))
    monotonic = monotonic or time.monotonic
    started = clock().astimezone(TZ)
    result = {'status': 'not_saturday', 'target_seconds': TARGET, 'before_seconds': None,
              'after_seconds': None, 'elapsed_seconds': 0, 'chapter_advances': 0,
              'requests': {'sent': 0, 'accepted': 0, 'rejected': 0}}
    if sunday_date is not None:
        if started.weekday() != 6 or started.date() != sunday_date:
            result['status'] = 'manual_date_mismatch'
            return result
    elif started.weekday() != 5:
        return result
    statistics = statistics or OfficialStatistics(browser)
    began = monotonic()
    result['status'] = 'unavailable'

    def same_day():
        return clock().astimezone(TZ).date() == started.date()

    try:
        async with browser.lock:
            result['failure_phase'] = 'statistics'
            before = await statistics.weekly()
            if minimum is not None and before < minimum:
                raise StatisticsUnavailable('statistics_regressed')
            result.update(before_seconds=before, after_seconds=before)
            book_url = settings.book_url
            stalled = 0
            while True:
                if not same_day():
                    result['status'] = 'day_changed'
                    break
                if result['after_seconds'] >= TARGET:
                    result['status'] = 'confirmed_by_official'
                    break
                remaining_budget = budget - (monotonic() - began)
                if remaining_budget <= 0:
                    result['status'] = 'budget_exhausted'
                    break
                result['failure_phase'] = 'reader'
                if not book_url:
                    book_url = await browser.discover_book()
                    if not same_day():
                        result['status'] = 'day_changed'
                        break
                response = await browser.page.goto(book_url, wait_until='domcontentloaded')
                if (response and response.status >= 400) or '/web/reader/' not in browser.page.url:
                    raise StatisticsUnavailable('reader_unavailable')
                if not same_day():
                    result['status'] = 'day_changed'
                    break
                current = clock().astimezone(TZ)
                midnight = (current + timedelta(days=1)).replace(hour=0, minute=0, second=0, microsecond=0)
                until_midnight = (midnight - current).total_seconds()
                seconds = min(CHUNK, TARGET - result['after_seconds'] + 60, remaining_budget, until_midnight)
                # Bound a stalled reader as well as the nominal requested time.
                async with asyncio.timeout(max(0.01, min(remaining_budget, until_midnight))):
                    reading = await browser.read(seconds)
                result['elapsed_seconds'] += reading['elapsed_seconds']
                result['chapter_advances'] += reading.get('chapter_advances', 0)
                for name in result['requests']:
                    result['requests'][name] += reading.get('requests', {}).get(name, 0)
                result['failure_phase'] = 'statistics'
                previous = result['after_seconds']
                for attempt in range(3):
                    after = await statistics.weekly()
                    if after < previous:
                        raise StatisticsUnavailable('statistics_regressed')
                    result['after_seconds'] = after
                    if after >= TARGET or after > previous:
                        break
                    if attempt < 2:
                        await sleep(20)
                print('::notice title=周目标核验::' + json.dumps({
                    'before_seconds': result['before_seconds'], 'after_seconds': result['after_seconds'],
                    'elapsed_seconds': result['elapsed_seconds'], 'chapter_advances': result['chapter_advances'],
                    'requests': result['requests']}), flush=True)
                stalled = stalled + 1 if result['after_seconds'] == previous else 0
                if stalled >= 3:
                    result.update(status='no_official_progress', reason='no_official_progress')
                    break
    except LoginRequired:
        result.update(status='needs_login', reason='login_required')
    except StatisticsUnavailable as error:
        result.update(status='unavailable', reason=error.reason)
    except Exception:
        # Exception text may contain credential-bearing requests or page data.
        result.update(status='unavailable' if same_day() else 'day_changed', reason='weekly_execution_failed')
    return result


async def catch_up(browser, settings, statistics=None, clock=None, monotonic=None,
                   sleep=asyncio.sleep, recover=None, sunday_date=None):
    """Resume against fresh official statistics, within one shared time budget."""
    clock = clock or (lambda: datetime.now(TZ))
    monotonic = monotonic or time.monotonic
    started = clock().astimezone(TZ)
    began = monotonic()
    combined = None
    retryable = {'weekly_execution_failed', 'statistics_request_failed',
                 'reader_unavailable', 'login_required', 'no_official_progress'}
    for attempt in range(3):
        if attempt:
            if clock().astimezone(TZ).date() != started.date():
                combined['status'] = 'day_changed'
                break
            if monotonic() - began >= BUDGET:
                combined['status'] = 'budget_exhausted'
                break
            combined['recovery_attempts'] = attempt
            try:
                # The previous attempt has released the browser lock.
                remaining = BUDGET - (monotonic() - began)
                midnight = (started + timedelta(days=1)).replace(hour=0, minute=0, second=0, microsecond=0)
                seconds_left = (midnight - clock().astimezone(TZ)).total_seconds()
                async with asyncio.timeout(max(.01, min(remaining, seconds_left))):
                    if recover:
                        await recover()
                    await sleep(20)
            except LoginRequired:
                combined.update(status='needs_login', reason='login_required', failure_phase='login_recovery')
                break
            except Exception:
                combined.update(reason='recovery_failed', failure_phase='login_recovery')
                break
            if clock().astimezone(TZ).date() != started.date():
                combined['status'] = 'day_changed'
                break
            if monotonic() - began >= BUDGET:
                combined['status'] = 'budget_exhausted'
                break
        current = await _attempt(browser, settings, statistics, clock, monotonic, sleep,
                                 budget=BUDGET - (monotonic() - began),
                                 minimum=combined['after_seconds'] if combined else None, sunday_date=sunday_date)
        if combined is None:
            combined = current
        else:
            before = combined['before_seconds']
            after = combined['after_seconds']
            elapsed = combined['elapsed_seconds'] + current['elapsed_seconds']
            chapters = combined['chapter_advances'] + current['chapter_advances']
            counts = {k: combined['requests'][k] + current['requests'][k] for k in current['requests']}
            combined = {**current, 'before_seconds': before if before is not None else current['before_seconds'],
                        'after_seconds': current['after_seconds'] if current['after_seconds'] is not None else after,
                        'elapsed_seconds': elapsed, 'requests': counts, 'chapter_advances': chapters}
        combined['recovery_attempts'] = attempt
        if current.get('reason') not in retryable or (current['status'] == 'needs_login' and recover is None):
            break
    return combined
