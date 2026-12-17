import pytest
import requests

from pricepulse.domain.exceptions import MarketUnreachableError
from pricepulse.providers.http import ProxyRotator, ResilientHttpClient, UserAgentRotator


class FakeResponse:
    def __init__(self, status=200, payload=None, text="{}"):
        self.status_code, self._payload, self.text = status, payload, text

    def json(self):
        if self._payload is None:
            raise ValueError("not json")
        return self._payload


class FakeSession:
    def __init__(self, responses):
        self.responses = list(responses)
        self.calls = []

    def get(self, url, **kwargs):
        self.calls.append(kwargs)
        item = self.responses.pop(0)
        if isinstance(item, Exception):
            raise item
        return item


def client(responses, retries=3):
    return ResilientHttpClient("test", session=FakeSession(responses), max_retries=retries, sleep=lambda s: None,
                               proxies=ProxyRotator(["http://p1:80", "http://p2:80"]))


def test_retries_then_succeeds():
    c = client([FakeResponse(429), requests.ConnectionError(), FakeResponse(200, {"ok": 1})])
    assert c.get_json("https://x") == {"ok": 1}
    agents = {call["headers"]["User-Agent"] for call in c.session.calls}
    proxies = [call["proxies"]["https"] for call in c.session.calls]
    assert len(agents) == 3 and proxies[:2] == ["http://p1:80", "http://p2:80"]


def test_gives_up_after_max_retries():
    with pytest.raises(MarketUnreachableError, match="3 tentative"):
        client([FakeResponse(503)] * 3).get_json("https://x")


def test_captcha_is_detected():
    with pytest.raises(MarketUnreachableError, match="captcha"):
        client([FakeResponse(200, {}, "<html>Robot Check</html>")] * 2, retries=2).get_json("https://x")


def test_client_error_is_not_retried():
    c = client([FakeResponse(404)])
    with pytest.raises(MarketUnreachableError, match="404"):
        c.get_json("https://x")
    assert len(c.session.calls) == 1


def test_non_json_response():
    with pytest.raises(MarketUnreachableError, match="non JSON"):
        client([FakeResponse(200, None, "<html>ok</html>")]).get_json("https://x")


def test_user_agent_rotation_cycles():
    rotator = UserAgentRotator(["a", "b"], seed=1)
    assert {rotator.next(), rotator.next()} == {"a", "b"}
