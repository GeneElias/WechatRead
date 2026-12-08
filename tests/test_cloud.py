import asyncio
import json

import pytest
from cryptography.fernet import Fernet, InvalidToken

from weread.browser import Browser, LoginRequired
from weread.cloud import decrypt_state, encrypt_state, load_settings, load_state, restore, run


def test_remote_first_login_without_manual_export(tmp_path, monkeypatch, capsys):
    import httpx
    from weread.cloud import session_key
    from weread.feishu import Feishu
    from test_feishu import LINK, WEBHOOK, qr_png
    import base64

    for name in ("WEREAD_SESSION_KEY", "WEREAD_INITIAL_STATE", "WEREAD_BOOK_URL"):
        monkeypatch.delenv(name, raising=False)
    monkeypatch.setenv("FEISHU_WEBHOOK_URL", WEBHOOK)
    monkeypatch.setenv("WEREAD_REMOTE_LOGIN", "true")
    config = tmp_path / "config.json"
    config.write_text("{}")
    received, browsers = [], []

    class RemoteFixture(Browser):
        async def open(self):
            if self.context:
                return
            await super().open()
            browsers.append(self)
            image = base64.b64encode(qr_png(LINK)).decode()
            async def route(request):
                body = '<a href="/web/reader/test">book</a>' if "/web/shelf" in request.request.url else f'<img class="qr" src="data:image/png;base64,{image}">'
                await request.fulfill(content_type="text/html",body=body)
            await self.context.route("https://weread.qq.com/**",route)

        async def authenticated(self):
            return await self.saved_session()

        async def run(self, settings):
            assert settings.book_url == "https://weread.qq.com/web/reader/test"
            return {"reading":"pending_verification","checkin":"not_configured","elapsed_seconds":300}

    async def handle(request):
        body = json.loads(request.content)
        received.append(body)
        if "扫码登录" in body["card"]["header"]["title"]["content"]:
            await browsers[-1].context.add_cookies([{"name":"wr_skey","value":"remote-fixture-private","domain":"weread.qq.com","path":"/","secure":True}])
        return httpx.Response(200,json={"code":0})

    bot = Feishu(WEBHOOK, transport=httpx.MockTransport(handle))
    monkeypatch.setattr(Feishu,"from_environment",lambda:bot)
    assert asyncio.run(run(config,tmp_path/"data",tmp_path/"reports",RemoteFixture)) == 0
    assert len(received) == 2  # QR followed by execution result.
    assert decrypt_state((tmp_path/"data/session.enc").read_text(),session_key())["cookies"]
    assert asyncio.run(run(config,tmp_path/"data",tmp_path/"reports",RemoteFixture)) == 0
    assert len(received) == 3  # Second run reuses login, sends only the result.
    for file in (tmp_path/"reports").iterdir():
        text = file.read_text()
        assert LINK not in text and WEBHOOK not in text and "remote-fixture-private" not in text
    assert LINK not in capsys.readouterr().out


def test_authenticated_encryption_and_fallback(tmp_path, monkeypatch):
    key = Fernet.generate_key().decode()
    state = {"cookies": [], "origins": []}
    encrypted = encrypt_state(state, key)
    assert decrypt_state(encrypted, key) == state
    with pytest.raises(InvalidToken):
        decrypt_state(encrypted, Fernet.generate_key())
    monkeypatch.setenv("WEREAD_INITIAL_STATE", encrypted)
    cache = tmp_path / "session.enc"
    assert load_state(cache, key) == state
    cache.write_text("corrupt-cache")
    assert load_state(cache, key) == state
    cache.write_text(encrypt_state({"cookies": [{"name":"updated"}]}, key))
    assert load_state(cache, key)["cookies"][0]["name"] == "updated"


def test_settings_and_missing_secrets(tmp_path, monkeypatch):
    config = tmp_path / "config.json"
    config.write_text('{}')
    monkeypatch.setenv("WEREAD_BOOK_URL", "https://weread.qq.com/web/reader/test")
    assert load_settings(config).target_minutes == 5
    monkeypatch.delenv("WEREAD_SESSION_KEY", raising=False)
    assert asyncio.run(run(config, tmp_path / "data", tmp_path / "reports")) == 1
    result = json.loads((tmp_path / "reports/result.json").read_text())
    assert result["status"] == "failed"
    assert result["reading"] == "pending_verification"


def test_cloud_browser_restore_and_results(tmp_path, monkeypatch):
    key = Fernet.generate_key().decode()
    state = {"cookies":[{"name":"wr_skey","value":"fixture-secret","domain":"weread.qq.com","path":"/","secure":True}], "origins":[{"origin":"https://weread.qq.com", "localStorage":[{"name":"fixture","value":"restored"}]}]}
    monkeypatch.setenv("WEREAD_SESSION_KEY", key)
    monkeypatch.setenv("WEREAD_INITIAL_STATE", encrypt_state(state, key))
    config = tmp_path / "config.json"
    config.write_text(json.dumps({"book_url":"https://weread.qq.com/web/reader/test"}))

    class FixtureBrowser(Browser):
        async def run(self, settings):
            async def route(request):
                await request.fulfill(content_type="text/html", body="<p>fixture</p>")
            await self.context.route("https://weread.qq.com/**", route)
            await self.page.goto(settings.book_url)
            assert await self.page.evaluate("localStorage.getItem('fixture')") == "restored"
            await self.page.evaluate("localStorage.setItem('fixture','renewed')")
            await self.page.reload()
            assert await self.page.evaluate("localStorage.getItem('fixture')") == "renewed"
            assert await self.saved_session()
            return {"reading":"pending_verification","checkin":"not_configured","elapsed_seconds":300}

    assert asyncio.run(run(config, tmp_path / "data", tmp_path / "reports", FixtureBrowser)) == 0
    cached = decrypt_state((tmp_path / "data/session.enc").read_text(), key)
    assert cached["origins"][0]["localStorage"][0]["value"] == "renewed"
    for file in (tmp_path / "reports").iterdir():
        assert "fixture-secret" not in file.read_text()
        assert key not in file.read_text()
    result = json.loads((tmp_path / "reports/result.json").read_text())
    assert result["status"] == "executed"
    assert result["reading"] == "pending_verification"

    class Expired(FixtureBrowser):
        async def run(self, settings):
            raise LoginRequired()
    assert asyncio.run(run(config, tmp_path / "data", tmp_path / "reports", Expired)) == 1
    assert json.loads((tmp_path / "reports/result.json").read_text())["status"] == "needs_login"


def test_inspection_reads_statistics_without_reading_or_leaking_secrets(tmp_path, monkeypatch):
    from weread.official import StatisticsUnavailable
    from weread.features import OfficialStatistics
    key = Fernet.generate_key().decode()
    monkeypatch.setenv('WEREAD_SESSION_KEY', key)
    monkeypatch.setenv('WEREAD_INITIAL_STATE', encrypt_state({'cookies': [], 'origins': []}, key))
    monkeypatch.delenv('FEISHU_WEBHOOK_URL', raising=False)
    monkeypatch.delenv('WEREAD_REMOTE_LOGIN', raising=False)
    config = tmp_path / 'config.json'
    config.write_text(json.dumps({'book_url': 'https://weread.qq.com/web/reader/test',
                                 'weekly_enabled': True, 'rewards_enabled': True}))
    class InspectionBrowser(Browser):
        async def open(self):
            if self.context:
                return
            await super().open()
            async def route(request):
                await request.fulfill(content_type='text/html', body='<p>fixture</p>')
            await self.context.route('https://weread.qq.com/**', route)
        async def run(self, settings):
            raise AssertionError('inspection must never read')
    async def missing_key(self):
        raise StatisticsUnavailable('api_key_unavailable')
    monkeypatch.setattr(OfficialStatistics, 'weekly', missing_key)
    assert asyncio.run(run(config, tmp_path/'data', tmp_path/'reports', InspectionBrowser, inspect_only=True)) == 1
    result = json.loads((tmp_path/'reports/result.json').read_text())
    assert result['mode'] == 'feature_inspection'
    assert result['weekly']['reason'] == 'api_key_unavailable'
    assert result['rewards']['claimed'] == 0
    assert result['status'] == 'partial'
    assert 'requests' not in result
    async def confirmed(self):
        return 18001
    monkeypatch.setattr(OfficialStatistics, 'weekly', confirmed)
    assert asyncio.run(run(config, tmp_path/'data', tmp_path/'reports', InspectionBrowser, inspect_only=True)) == 0
    result = json.loads((tmp_path/'reports/result.json').read_text())
    assert result['weekly']['status'] == 'observed'
    assert result['weekly']['after_seconds'] == 18001
    for file in (tmp_path/'reports').iterdir():
        assert key not in file.read_text()


@pytest.mark.parametrize('expires_again', [False, True])
def test_daily_login_recovery_is_bounded(tmp_path, monkeypatch, expires_again):
    from weread import cloud
    monkeypatch.setenv('WEREAD_REMOTE_LOGIN', 'true')
    monkeypatch.setenv('WEREAD_SESSION_KEY', Fernet.generate_key().decode())
    monkeypatch.delenv('FEISHU_WEBHOOK_URL', raising=False)
    config = tmp_path / 'config.json'
    config.write_text(json.dumps({'book_url': 'https://weread.qq.com/web/reader/test'}))
    calls = {'login': 0, 'read': 0}
    async def restore(browser, state):
        pass
    async def login(browser, notifier):
        calls['login'] += 1
    class Fixture:
        def __init__(self, data_dir):
            pass
        async def run(self, settings):
            calls['read'] += 1
            if calls['read'] == 1 or expires_again:
                raise LoginRequired()
            return {'reading': 'pending_verification', 'elapsed_seconds': 360}
        async def saved_session(self):
            return False
        async def close(self):
            pass
    monkeypatch.setattr(cloud, 'restore', restore)
    monkeypatch.setattr(cloud, 'ensure_login', login)
    code = asyncio.run(run(config, tmp_path/'data', tmp_path/'reports', Fixture))
    assert code == (1 if expires_again else 0)
    assert calls == {'login': 2, 'read': 2}
    result = json.loads((tmp_path/'reports/result.json').read_text())
    assert result['status'] == ('needs_login' if expires_again else 'executed')


@pytest.mark.parametrize('verified', [False, True])
def test_cloud_requires_official_daily_goal_when_enabled(tmp_path, monkeypatch, verified):
    from weread import cloud
    monkeypatch.setenv('WEREAD_SESSION_KEY', Fernet.generate_key().decode())
    monkeypatch.setenv('WEREAD_REMOTE_LOGIN', 'true')
    monkeypatch.delenv('FEISHU_WEBHOOK_URL', raising=False)
    config = tmp_path/'config.json'
    config.write_text(json.dumps({'book_url': 'https://weread.qq.com/web/reader/test',
                                  'official_daily_enabled': True}))
    async def restore(browser, state):
        pass
    async def login(browser, notifier):
        pass
    async def daily(browser, settings):
        return {'reading': 'confirmed_by_official' if verified else 'pending_verification',
                'daily': {'status': 'confirmed_by_official' if verified else 'budget_exhausted',
                          'after_seconds': 300 if verified else 120, 'target_seconds': 300}}
    class Fixture:
        def __init__(self, data_dir):
            pass
        async def run(self, settings):
            pytest.fail('unverified legacy reader must not be used')
        async def saved_session(self):
            return False
        async def close(self):
            pass
    monkeypatch.setattr(cloud, 'restore', restore)
    monkeypatch.setattr(cloud, 'ensure_login', login)
    monkeypatch.setattr(cloud, 'read_to_daily_target', daily)
    code = asyncio.run(run(config, tmp_path/'data', tmp_path/'reports', Fixture))
    assert code == (0 if verified else 1)
    result = json.loads((tmp_path/'reports/result.json').read_text())
    assert result['status'] == ('executed' if verified else 'partial')


def test_weekly_rollover_does_not_run_next_days_daily_reading(tmp_path, monkeypatch):
    from datetime import datetime, timedelta
    from weread import cloud
    from weread.store import TZ
    saturday = datetime(2026, 12, 5, 21, tzinfo=TZ)
    class Clock(datetime):
        @classmethod
        def now(cls, tz=None):
            return (saturday+timedelta(days=1)).astimezone(tz or TZ)
    monkeypatch.setattr(cloud, 'datetime', Clock)
    monkeypatch.setattr(cloud, 'now', lambda: saturday.isoformat())
    monkeypatch.setenv('WEREAD_SESSION_KEY', Fernet.generate_key().decode())
    monkeypatch.setenv('WEREAD_REMOTE_LOGIN', 'true')
    monkeypatch.delenv('FEISHU_WEBHOOK_URL', raising=False)
    config = tmp_path/'config.json'
    config.write_text(json.dumps({'book_url': 'https://weread.qq.com/web/reader/test',
                                  'official_daily_enabled': True, 'weekly_enabled': True}))
    async def noop(*args):
        pass
    async def weekly(*args, **kwargs):
        return {'weekly': {'status': 'day_changed', 'after_seconds': 9000}}
    async def forbidden(*args):
        pytest.fail('must not execute Sunday reading after Saturday catch-up')
    class Fixture:
        def __init__(self, path):
            pass
        async def saved_session(self):
            return False
        async def close(self):
            pass
    monkeypatch.setattr(cloud, 'restore', noop)
    monkeypatch.setattr(cloud, 'ensure_login', noop)
    monkeypatch.setattr(cloud, 'check_weekly', weekly)
    monkeypatch.setattr(cloud, 'read_to_daily_target', forbidden)
    assert asyncio.run(run(config, tmp_path/'data', tmp_path/'reports', Fixture)) == 1
    result = json.loads((tmp_path/'reports/result.json').read_text())
    assert result['weekly']['after_seconds'] == 9000
    assert result['daily']['status'] == 'day_changed'
