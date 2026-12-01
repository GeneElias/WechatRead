from datetime import datetime, timedelta
from scripts.github_trigger import decision, TZ, MARKER, GitHub

NOW = datetime(2026, 12, 1, 6, tzinfo=TZ)

class API:
    def __init__(self, runs=(), jobs=()):
        self.history, self.details = runs, jobs
    def runs(self, current):
        return self.history
    def jobs(self, run):
        return self.details


def success_jobs(name=MARKER, time='2026-11-30T16:15:00Z', conclusion='success'):
    return [{'conclusion': conclusion, 'steps': [{'name': '执行阅读并核验结果', 'conclusion': 'success', 'started_at': time}, {'name': name, 'conclusion': 'success', 'started_at': time}]}]


def test_missing_and_failed_runs_need_retry():
    assert decision(API(), NOW) == 'run'
    assert decision(API([{'id': 1, 'status': 'completed', 'conclusion': 'failure'}]), NOW) == 'run'


def test_pending_or_running_work_prevents_duplicate():
    for status in ('queued', 'in_progress', 'waiting', 'pending', 'requested'):
        assert decision(API([{'id': 1, 'status': status}]), NOW) == 'active'


def test_current_workflow_does_not_block_itself():
    assert decision(API([{'id': 1, 'status': 'in_progress'}]), NOW, '1') == 'run'


def test_only_actual_success_today_suppresses_dispatch():
    runs = [{'id': 1, 'status': 'completed', 'conclusion': 'success'}]
    assert decision(API(runs, success_jobs()), NOW) == 'done'
    assert decision(API(runs, success_jobs(name='只读核实')), NOW) == 'run'
    assert decision(API(runs, success_jobs(time='2026-11-29T16:15:00Z')), NOW) == 'run'
    assert decision(API(runs, success_jobs(conclusion='failure')), NOW) == 'run'
    assert decision(API(runs, []), NOW) == 'run'


def test_dispatch_is_repository_scoped_and_date_bound():
    api = GitHub('owner/repo', 'fixture')
    calls = []
    api.request = lambda path, payload=None: calls.append((path, payload))
    api.dispatch(NOW.date())
    assert calls == [('/actions/workflows/scheduled-read.yml/dispatches',
                      {'ref': 'main', 'inputs': {'scheduled_date': '2026-12-01'}})]


def test_pagination_follows_all_pages():
    api = GitHub('owner/repo', 'fixture')
    def request(path):
        from urllib.parse import parse_qs, urlsplit
        return {'jobs': list(range(100)) if parse_qs(urlsplit(path).query)['page'] == ['1'] else [100]}
    api.request = request
    assert len(list(api.pages('/jobs', 'jobs'))) == 101


def test_cross_midnight_completion_does_not_suppress_new_day():
    jobs = success_jobs(time='2026-11-30T16:15:00Z')
    jobs[0]['steps'][0]['started_at'] = '2026-11-30T15:55:00Z'
    runs = [{'id': 1, 'status': 'completed', 'conclusion': 'success'}]
    assert decision(API(runs, jobs), NOW) == 'run'
