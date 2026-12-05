"""JSON peer requests and a loopback relay for exercising lost answers."""
import json
from concurrent.futures import ThreadPoolExecutor
from contextlib import closing, contextmanager
from http.client import HTTPConnection, HTTPException, RemoteDisconnected
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from tempfile import TemporaryDirectory
from threading import Event, Lock, Thread
from urllib.parse import urlsplit


def _address(origin):
    url = urlsplit(origin)
    if (url.scheme != "http" or url.hostname != "127.0.0.1" or not url.port
            or url.netloc != f"127.0.0.1:{url.port}" or url.path not in ("", "/")
            or url.query or url.fragment):
        raise ValueError("expected http://127.0.0.1:PORT")
    return url.hostname, url.port


def request_json(origin, method, path, body=None, *, timeout=5):
    data = None if body is None else json.dumps(body, ensure_ascii=False).encode("utf-8")
    with closing(HTTPConnection(*_address(origin), timeout=timeout)) as connection:
        connection.request(method, path, data, {"Content-Type": "application/json"})
        response = connection.getresponse()
        return response.status, json.loads(response.read())


class _ExchangeGate:
    def __init__(self, stage, method, path):
        self.stage, self.method, self.path = stage, method, path
        self.upstream_status = None
        self._arrived = Event()
        self._released = Event()
        self.drop = False

    def wait(self, timeout=5):
        if not self._arrived.wait(timeout):
            raise TimeoutError("matching HTTP exchange did not reach the gate")

    def resume(self, *, drop=False):
        self.drop = drop
        self._released.set()

    def allow(self, status=None):
        self.upstream_status = status
        self._arrived.set()
        return self._released.wait(8) and not self.drop


class _RelayHandler(BaseHTTPRequestHandler):
    def log_request(self, code="-", size="-"):
        pass

    def forward(self):
        gate = self.server.take_gate(self.command, self.path)
        if gate is not None and gate.stage == "before" and not gate.allow():
            self.close_connection = True
            return
        if self.server.offline.is_set() and gate is None:
            self.close_connection = True
            return
        size = int(self.headers.get("Content-Length", "0"))
        body = self.rfile.read(size) if size else None
        headers = {"Content-Type": self.headers.get("Content-Type", "application/json")}
        try:
            with closing(HTTPConnection(*self.server.target, timeout=5)) as connection:
                connection.request(self.command, self.path, body, headers)
                reply = connection.getresponse()
                status, data = reply.status, reply.read()
                content_type = reply.getheader("Content-Type", "application/json")
        except (OSError, HTTPException):
            self.close_connection = True
            return
        if gate is not None and gate.stage == "after" and not gate.allow(status):
            self.close_connection = True
            return
        self.send_response(status)
        self.send_header("Content-Type", content_type)
        self.send_header("Content-Length", str(len(data)))
        self.end_headers()
        self.wfile.write(data)

    do_GET = forward
    do_POST = forward


class _Relay(ThreadingHTTPServer):
    def __init__(self, target):
        self.target = _address(target)
        self.offline = Event()
        self._lock = Lock()
        self._gate = None
        super().__init__(("127.0.0.1", 0), _RelayHandler)

    @property
    def origin(self):
        return f"http://127.0.0.1:{self.server_port}"

    def interrupt(self, stage, method=None, path=None):
        if stage not in ("before", "after"):
            raise ValueError("gate stage must be before or after")
        with self._lock:
            if self._gate is not None:
                raise RuntimeError("an earlier gate has not matched")
            self._gate = _ExchangeGate(stage, method, path)
            return self._gate

    def take_gate(self, method, path):
        with self._lock:
            gate = self._gate
            if gate is None or gate.method not in (None, method) or gate.path not in (None, path):
                return None
            self._gate = None
            return gate


@contextmanager
def loopback_relay(target):
    with _Relay(target) as relay:
        thread = Thread(target=relay.serve_forever, kwargs={"poll_interval": 0.02}, daemon=True)
        thread.start()
        try:
            yield relay
        finally:
            relay.shutdown()
            thread.join()


def seed_errata(client):
    pages = [{"page_key": "front", "width": 6, "height": 3, "cards": [
        {"card_id": "A", "rect": [0, 0, 2, 2]}, {"card_id": "B", "rect": [2, 0, 2, 2]},
    ]}]
    draft = client.send("POST", "/drafts", {"diagram_id": "guide", "pages": pages}, expected=201)
    edition = client.send("POST", "/editions", {
        "diagram_id": "guide", "revision": draft["revision"],
        "changes": [{"op": "add", "card_id": card, "text": "走东门"} for card in ("A", "B")],
    }, expected=201)
    page_id = edition["pages"][0]["page_id"]
    client.send("POST", "/comments", {
        "request_id": "circle-a", "diagram_id": "guide", "page_id": page_id, "rect": [0, 0, 2, 2],
    }, expected=201)
    item, = client.send("GET", "/reviews?request_id=circle-a")["items"]
    item_id = item["item_id"]
    client.send("POST", f"/reviews/{item_id}/resolve", {"conclusion": "出口标示有误"})
    return {
        "page": client.send("GET", f"/pages/{page_id}"),
        "approval": {"approval_id": "apr-a", "item_id": item_id, "page_id": page_id,
                     "base_edition_id": edition["edition_id"], "replacement_text": "走西门"},
        "adoption": {"adoption_id": "use-a", "diagram_id": "guide", "approval_id": "apr-a",
                     "revision": draft["revision"]},
    }


def _check():
    from demo import WorkshopClient, running_workshop

    with TemporaryDirectory(prefix="workshop-errata-") as root:
        folder = Path(root)
        with (running_workshop(folder / "publisher.sqlite3", lambda: 120) as publisher,
              running_workshop(folder / "reviewer.sqlite3", lambda: 120) as reviewer):
            client = WorkshopClient(publisher)
            sample = seed_errata(client)
            assert [card["text"] for card in sample["page"]["cards"]] == ["走东门", "走东门"]
            assert WorkshopClient(reviewer).send("GET", "/editions/guide")["editions"] == []
            target = f"http://127.0.0.1:{publisher.server_port}"
            draft = {"diagram_id": "relay-example", "pages": [
                {"page_key": "front", "width": 3, "height": 2, "cards": []},
            ]}
            with loopback_relay(target) as relay, ThreadPoolExecutor(max_workers=1) as pool:
                def post_draft():
                    return request_json(relay.origin, "POST", "/drafts", draft)

                gate = relay.interrupt("before", "POST", "/drafts")
                future = pool.submit(post_draft)
                try:
                    gate.wait()
                    client.send("GET", "/drafts/relay-example/1", expected=404)
                finally:
                    gate.resume()
                first_status, first = future.result(timeout=8)
                assert first_status == 201 and first["revision"] == 1

                gate = relay.interrupt("after", "POST", "/drafts")
                lost = pool.submit(post_draft)
                try:
                    gate.wait()
                    assert gate.upstream_status == 201
                    committed = client.send("GET", "/drafts/relay-example/2")
                    assert committed["revision"] == 2
                finally:
                    gate.resume(drop=True)
                try:
                    lost.result(timeout=8)
                except RemoteDisconnected:
                    pass
                else:
                    raise AssertionError("relay delivered the suspended response")
            print(json.dumps({"sample": sample, "delivered_revision": first["revision"],
                              "committed_without_reply": committed["revision"]}, ensure_ascii=False))


if __name__ == "__main__":
    _check()
