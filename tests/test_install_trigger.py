from urllib.error import HTTPError

import pytest

from scripts.install_trigger import failure_message


@pytest.mark.parametrize('status', [401, 403, 404, 429, 500])
def test_install_error_reports_status_without_credentials(status):
    error = HTTPError('https://example.invalid/private-token', status, 'private-message',
                      {'Authorization': 'Bearer private-token'}, None)
    message = failure_message(error)
    assert str(status) in message
    assert 'private' not in message
    assert 'Bearer' not in message


def test_other_errors_are_redacted():
    assert 'private-token' not in failure_message(ValueError('private-token'))
