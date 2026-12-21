"""The API process should run on uvicorn's fast event loop and HTTP parser, not the pure-Python fallbacks."""

from uvicorn.config import Config


def test_uvicorn_picks_the_fast_event_loop_and_http_parser():
    config = Config("backend.app.main:app", log_config=None)  # keep uvicorn from reconfiguring logging for other tests
    config.load()
    assert "httptools" in config.http_protocol_class.__module__
    loop = config.get_loop_factory()()
    try:
        assert "uvloop" in type(loop).__module__
    finally:
        loop.close()
