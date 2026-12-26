"""A stand-in for a model provider, for outage tests and drills.

It speaks the OpenAI protocol over real HTTP, so the client library's own
timeouts and retries take part. The last part of the model name says how it behaves:
``ok``, ``error`` (500), ``limited`` (429), ``refuses`` (400), ``hangs``,
``breaks`` (the stream ends in the middle) and ``trickles`` (a word a second).
"""

import json
import threading
import time
from collections import Counter
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

STATUS = {"error": 500, "limited": 429, "refuses": 400}


class FakeProvider:
    def __init__(self, hang_seconds: float = 120):
        self.calls: Counter[str] = Counter()
        self.behaviour: dict[str, str] = {}  # overrides what a model name says
        self.closing = threading.Event()
        provider = self

        class Handler(BaseHTTPRequestHandler):
            def log_message(self, *_): ...

            def do_POST(self):
                body = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
                name = body["model"]
                provider.calls[name] += 1
                mode = provider.behaviour.get(name, name.split("-")[-1])
                try:
                    if mode == "hangs":
                        provider.closing.wait(hang_seconds)
                    elif mode in STATUS:
                        self._json({"error": {"message": mode}}, STATUS[mode])
                    elif "embeddings" in self.path:
                        rows = [
                            {"object": "embedding", "index": i, "embedding": [0.1] * body.get("dimensions", 8)}
                            for i, _ in enumerate(body["input"])
                        ]
                        self._json({"object": "list", "model": name, "data": rows,
                                    "usage": {"prompt_tokens": 5, "total_tokens": 5}})
                    elif body.get("stream"):
                        self._stream(name, mode)
                    else:
                        message = {"role": "assistant", "content": f"answer from {name}"}
                        self._json({"id": "1", "object": "chat.completion", "created": 1, "model": name,
                                    "choices": [{"index": 0, "message": message, "finish_reason": "stop"}],
                                    "usage": {"prompt_tokens": 5, "completion_tokens": 3, "total_tokens": 8}})
                except OSError:
                    pass  # the caller gave up

            def _json(self, value, status=200):
                raw = json.dumps(value).encode()
                self.send_response(status)
                self.send_header("Content-Type", "application/json")
                self.send_header("Content-Length", str(len(raw)))
                self.end_headers()
                self.wfile.write(raw)

            def _stream(self, name, mode):
                self.send_response(200)
                self.send_header("Content-Type", "text/event-stream")
                self.send_header("Transfer-Encoding", "chunked")
                self.end_headers()
                words = ["answer ", "from ", name]
                if mode == "trickles":
                    words = ["word "] * 60
                for word in words:
                    self._event({"choices": [{"index": 0, "delta": {"content": word}, "finish_reason": None}]}, name)
                    if mode == "breaks":
                        self.connection.close()
                        return
                    if mode == "trickles" and provider.closing.wait(1):
                        return
                self._event({"choices": [{"index": 0, "delta": {}, "finish_reason": "stop"}]}, name)
                self._chunk(b"data: [DONE]\n\n")
                self.wfile.write(b"0\r\n\r\n")

            def _event(self, value, name):
                value = {"id": "1", "object": "chat.completion.chunk", "created": 1, "model": name, **value}
                self._chunk(b"data: " + json.dumps(value).encode() + b"\n\n")

            def _chunk(self, raw):
                self.wfile.write(b"%x\r\n%s\r\n" % (len(raw), raw))
                self.wfile.flush()

        self.server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        self.server.daemon_threads = True
        self.url = f"http://127.0.0.1:{self.server.server_port}/v1"

    def __enter__(self):
        threading.Thread(target=self.server.serve_forever, daemon=True).start()
        return self

    def __exit__(self, *_):
        self.closing.set()
        self.server.shutdown()
        self.server.server_close()
