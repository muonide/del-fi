"""Model servers and board presets (del_fi/llm/), against small stand-ins
that speak the servers' own HTTP."""

import json
import threading
import time
import unittest
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

from del_fi.llm.embed import Embedder
from del_fi.llm.engine import OllamaEngine, OpenAIEngine, create_engine, has_model
from del_fi.llm.hardware import Board, choose_model
from del_fi.llm.http import LLMError, base_url

PI5 = Board("Raspberry Pi 5 Model B Rev 1.0", 7.8, 4, "aarch64")
NOWHERE = "http://127.0.0.1:9"       # nothing listens on the discard port


class FakeServer:
    """Replies per path: a JSON object, a list of lines to stream, or (status, body)."""

    def __init__(self, test, replies, pause=0.0):
        self.requests = []
        server = self

        class Handler(BaseHTTPRequestHandler):
            def _reply(self, body=None):
                server.requests.append((self.path, body))
                reply = replies.get(self.path, (404, {"error": "not found"}))
                status, reply = reply if isinstance(reply, tuple) else (200, reply)
                self.send_response(status)
                self.end_headers()
                try:
                    if isinstance(reply, list):
                        for line in reply:
                            self.wfile.write((line + "\n").encode())
                            self.wfile.flush()
                            time.sleep(pause)
                    else:
                        self.wfile.write(json.dumps(reply).encode())
                except OSError:
                    pass         # the client hung up

            def do_GET(self):
                self._reply()

            def do_POST(self):
                self._reply(json.loads(self.rfile.read(int(self.headers["Content-Length"]))))

            def log_message(self, *args):
                pass

        self.http = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        self.http.daemon_threads = True
        self.url = f"http://127.0.0.1:{self.http.server_port}"
        threading.Thread(target=self.http.serve_forever, args=(0.01,), daemon=True).start()
        test.addCleanup(self.http.server_close)
        test.addCleanup(self.http.shutdown)

    def body(self, path):
        return next(b for p, b in reversed(self.requests) if p == path)


def ollama(test, words=("It is ", "0.8 miles."), **kw):
    lines = [json.dumps({"message": {"content": w}}) for w in words]
    lines.append(json.dumps({"done": True, "done_reason": "stop", "prompt_eval_count": 50, "eval_count": 6,
                             "prompt_eval_duration": 5 * 10**8, "eval_duration": 10**9}))
    return FakeServer(test, {
        "/api/tags": {"models": [{"model": "gemma4:e2b"}, {"model": "embeddinggemma:latest"}]},
        "/api/show": {"capabilities": ["completion", "thinking"]},
        "/api/chat": lines,
        "/api/embed": {"embeddings": [[3.0, 4.0]]},
    }, **kw)


def litert(test, words=("It is ", "0.8 miles.")):
    lines = ["data: " + json.dumps({"choices": [{"delta": {"content": w}}]}) for w in words]
    lines += ["data: " + json.dumps({"choices": [{"delta": {}, "finish_reason": "stop"}],
                                     "usage": {"prompt_tokens": 50, "completion_tokens": 6}}), "data: [DONE]"]
    return FakeServer(test, {
        "/v1/models": {"data": [{"id": "gemma-4-E2B-it.litertlm"}]},
        "/v1/chat/completions": lines,
    })


ASK = [{"role": "user", "content": "how long is it?"}]


class TestOllama(unittest.TestCase):
    def test_answer_and_timing(self):
        server = ollama(self)
        engine = OllamaEngine({"ollama_host": server.url}, "gemma4:e2b")
        self.assertTrue(engine.check())
        reply = engine.chat(ASK, 90)
        self.assertEqual(reply.text, "It is 0.8 miles.")
        self.assertEqual((reply.prompt_tokens, reply.output_tokens, reply.prompt_s), (50, 6, 0.5))
        body = server.body("/api/chat")
        self.assertIs(body["think"], False)
        self.assertEqual((body["keep_alive"], body["options"]["num_predict"]), (-1, 90))

    def test_model_not_downloaded(self):
        engine = OllamaEngine({"ollama_host": ollama(self).url}, "gemma3:1b")
        self.assertFalse(engine.check())
        self.assertIn("ollama pull gemma3:1b", engine.problem)

    def test_server_down(self):
        engine = OllamaEngine({"ollama_host": NOWHERE}, "m")
        self.assertFalse(engine.check())
        with self.assertRaises(LLMError) as caught:
            engine.chat(ASK, 90)
        self.assertEqual(caught.exception.kind, "unavailable")

    def test_error_from_the_server(self):
        server = FakeServer(self, {"/api/chat": (500, {"error": "out of memory"})})
        with self.assertRaisesRegex(LLMError, "out of memory"):
            OllamaEngine({"ollama_host": server.url}, "m").chat(ASK, 90)

    def test_too_slow(self):
        server = ollama(self, pause=0.6)
        with self.assertRaises(LLMError) as caught:
            OllamaEngine({"ollama_host": server.url, "model_timeout": 0.1}, "gemma4:e2b").chat(ASK, 90)
        self.assertEqual(caught.exception.kind, "timeout")

    def test_stops_when_it_has_enough(self):
        server = ollama(self, words=["word "] * 50)
        reply = OllamaEngine({"ollama_host": server.url}, "gemma4:e2b").chat(ASK, 90, lambda t: len(t) > 12)
        self.assertLess(len(reply.text), 20)

    def test_thinking_is_dropped(self):
        server = ollama(self, words=["<think>hm", "m</think>", "Yes."])
        self.assertEqual(OllamaEngine({"ollama_host": server.url}, "x").chat(ASK, 9).text, "Yes.")

    def test_model_names(self):
        self.assertTrue(has_model({"gemma3:latest"}, "gemma3"))
        self.assertFalse(has_model({"gemma3:1b"}, "gemma3"))


class TestLiteRT(unittest.TestCase):
    def test_answer_from_whatever_model_is_there(self):
        server = litert(self)
        engine = OpenAIEngine({"litert_host": server.url}, "")
        self.assertTrue(engine.check())
        reply = engine.chat(ASK, 90)
        self.assertEqual((reply.text, reply.prompt_tokens), ("It is 0.8 miles.", 50))
        body = server.body("/v1/chat/completions")
        self.assertEqual((body["model"], body["reasoning_effort"]), ("gemma-4-E2B-it.litertlm", "none"))

    def test_ollama_style_name_finds_its_twin(self):
        engine = OpenAIEngine({"litert_host": litert(self).url}, "gemma4:e2b")
        self.assertTrue(engine.check())
        self.assertEqual(engine.model, "gemma-4-E2B-it.litertlm")

    def test_never_hangs_up(self):
        """LiteRT-LM forgets the conversation when a client does."""
        engine = OpenAIEngine({"litert_host": litert(self, ["word "] * 20).url}, "")
        engine.check()
        self.assertEqual(len(engine.chat(ASK, 90, lambda t: True).text.split()), 20)


class TestChoosing(unittest.TestCase):
    def cfg(self, **kw):
        return {"engine": "auto", "model": "auto", "ollama_host": NOWHERE, "litert_host": NOWHERE, **kw}

    def test_litert_first_then_ollama(self):
        a, b = ollama(self), litert(self)
        self.assertEqual(create_engine(self.cfg(ollama_host=a.url, litert_host=b.url), PI5).name, "litert-lm")
        engine = create_engine(self.cfg(ollama_host=a.url), PI5)
        self.assertEqual((engine.name, engine.model, engine.available), ("ollama", "gemma4:e2b", True))

    def test_no_chat(self):
        for cfg in (self.cfg(model="none"), self.cfg(engine="none")):
            self.assertFalse(create_engine(cfg, PI5).available)

    def test_owner_can_override_the_preset(self):
        pi4 = Board("Raspberry Pi 4 Model B Rev 1.4", 3.7, 4, "aarch64")
        self.assertEqual(create_engine(self.cfg(), pi4).model, "")
        self.assertEqual(create_engine(self.cfg(model="gemma3:1b"), pi4).model, "gemma3:1b")

    def test_presets(self):
        cases = [
            (PI5, "gemma4:e2b", True),
            (Board("Raspberry Pi 5 Model B Rev 1.0", 3.9, 4, "aarch64"), "", True),
            (Board("Raspberry Pi 4 Model B Rev 1.4", 7.6, 4, "aarch64"), "", True),
            (Board("Raspberry Pi Zero 2 W Rev 1.0", 0.4, 4, "aarch64"), "", False),
            (Board("Raspberry Pi 4 Model B Rev 1.4", 7.6, 4, "armv7l"), "", False),
            (Board("Radxa ROCK 5B", 15.5, 8, "aarch64"), "gemma4:e2b", True),
            (Board("ThinkPad", 31.0, 12, "x86_64"), "gemma4:e4b", True),
        ]
        for board, model, search in cases:
            choice = choose_model(board)
            self.assertEqual((choice.model, bool(choice.embedding)), (model, search), board)
            self.assertTrue(choice.reason)

    def test_urls(self):
        self.assertEqual(base_url("localhost", 1), "http://localhost:1")
        self.assertEqual(base_url("http://pi.local:80/", 1), "http://pi.local:80")
        self.assertEqual(base_url("https://box/llm", 1), "https://box/llm")


class TestEmbedder(unittest.TestCase):
    def test_vectors_have_length_one(self):
        server = ollama(self)
        e = Embedder({"embedding_model": "embeddinggemma", "ollama_host": server.url})
        self.assertIsNone(e.query("x"))              # not checked yet
        self.assertTrue(e.check())
        self.assertAlmostEqual(e.query("dogs")[1], 0.8, places=5)
        self.assertIn("query: dogs", server.body("/api/embed")["input"][0])

    def test_failure_turns_meaning_off(self):
        e = Embedder({"embedding_model": "m", "ollama_host": NOWHERE})
        self.assertFalse(e.check())
        e.available = True
        with self.assertLogs("del_fi", "WARNING"):
            self.assertIsNone(e.query("dogs"))
        self.assertFalse(e.available)


if __name__ == "__main__":
    unittest.main()
