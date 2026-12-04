from shady.security import RateLimiter


def test_rate_limit_and_expiry():
    now = [0]
    limiter = RateLimiter(limit=2, window=60, clock=lambda: now[0])
    assert limiter.allow("a")
    assert limiter.allow("a")
    assert not limiter.allow("a")
    now[0] = 60
    assert limiter.allow("a")


def test_client_storage_is_bounded():
    now = [0]
    limiter = RateLimiter(max_clients=1, clock=lambda: now[0])
    assert limiter.allow("a")
    assert not limiter.allow("b")
    now[0] = 60
    assert limiter.allow("b")


def test_http_rate_limits():
    import importlib.util
    from pathlib import Path
    from threading import Thread
    from unittest.mock import Mock
    import requests

    spec = importlib.util.spec_from_file_location("shady_test_server", Path(__file__).resolve().parents[1] / "serve.py")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    api = Mock()
    api.start_session.return_value = None
    api.authorized.side_effect = lambda token: token == "valid"
    api.chat.return_value = (200, {"ok": True})
    server = module.ShadyHTTPServer(("127.0.0.1", 0), module.make_handler(api))
    thread = Thread(target=server.serve_forever, daemon=True)
    thread.start()
    base = f"http://127.0.0.1:{server.server_port}"
    try:
        for _ in range(30):
            assert requests.post(base + "/api/login", timeout=3).status_code == 401
        assert requests.post(base + "/api/login", timeout=3).status_code == 429
        assert api.start_session.call_count == 30
        for _ in range(120):
            assert requests.post(base + "/api/chat", json={}, headers={"Authorization": "Bearer valid"}, timeout=3).status_code == 200
        assert requests.post(base + "/api/chat", json={}, headers={"Authorization": "Bearer valid"}, timeout=3).status_code == 429
        assert api.chat.call_count == 120
        assert requests.post(base + "/api/chat", json={}, timeout=3).status_code == 401
    finally:
        server.shutdown()
        server.server_close()
        thread.join(timeout=3)
