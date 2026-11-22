import threading

import pytest

from experiments.local_api import LocalAPI


@pytest.fixture
def api_server():
    with LocalAPI() as server:
        thread = threading.Thread(target=server.serve_forever, kwargs={"poll_interval": 0.01})
        thread.start()
        try:
            yield server
        finally:
            server.shutdown()
            thread.join()
