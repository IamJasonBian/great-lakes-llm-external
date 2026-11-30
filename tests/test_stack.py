"""End-to-end tests of dispatch.py + claude_wrapper.py against emulated upstreams.

Runs the real dispatcher and wrapper as processes on free ports, with tests/fake_mlx.py in place
of mlx_lm.server and tests/fake_claude.py in place of the `claude` CLI. No GPU, model or Claude
login needed. Run: python3 -m unittest discover tests
"""
import base64
import http.client
import json
import os
import socket
import subprocess
import sys
import tempfile
import time
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
ORNITH = "ornith-ai/Ornith-1.5-35B-A3B-MLX-4bit"


def free_port():
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


def wait_up(port):
    for _ in range(100):
        try:
            socket.create_connection(("127.0.0.1", port), timeout=0.1).close()
            return
        except OSError:
            time.sleep(0.05)
    raise RuntimeError(f"nothing listening on {port}")


def post(port, body):
    c = http.client.HTTPConnection("127.0.0.1", port, timeout=30)
    c.request("POST", "/v1/chat/completions", body=json.dumps(body), headers={"Content-Type": "application/json"})
    r = c.getresponse()
    return r.status, json.loads(r.read())


def image(seed):
    return {"type": "image_url", "image_url": {"url": "data:image/png;base64," + base64.b64encode(seed.encode()).decode()}}


class Stack(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.tmp = tempfile.TemporaryDirectory()
        t = cls.tmp.name
        cls.mode, cls.calls, cls.wrapper_log = (os.path.join(t, n) for n in ("mode", "calls", "wrapper.log"))
        cls.mlx, cls.claude, cls.dispatch = free_port(), free_port(), free_port()
        env = dict(os.environ, PORT=str(cls.claude), CLAUDE_BIN=os.path.join(ROOT, "tests", "fake_claude.py"),
                   CLAUDE_WORKDIR=t, FAKE_CLAUDE_MODE_FILE=cls.mode, FAKE_CLAUDE_CALLS=cls.calls)
        cls.log = log = open(cls.wrapper_log, "w")
        cls.procs = [
            subprocess.Popen([sys.executable, os.path.join(ROOT, "tests", "fake_mlx.py"), str(cls.mlx)]),
            subprocess.Popen([sys.executable, os.path.join(ROOT, "studio", "claude", "claude_wrapper.py")], env=env, stdout=log, stderr=log),
            subprocess.Popen([sys.executable, os.path.join(ROOT, "studio", "dispatch", "dispatch.py")],
                             env=dict(os.environ, PORT=str(cls.dispatch), MLX_PORT=str(cls.mlx), CLAUDE_PORT=str(cls.claude)),
                             stdout=subprocess.DEVNULL),
        ]
        for port in (cls.mlx, cls.claude, cls.dispatch):
            wait_up(port)

    @classmethod
    def tearDownClass(cls):
        for p in cls.procs:
            p.kill()
            p.wait()
        cls.log.close()
        cls.tmp.cleanup()

    def setUp(self):
        self.set_mode("ok")

    def set_mode(self, mode):
        with open(self.mode, "w") as f:
            f.write(mode)

    def claude_calls(self):
        if not os.path.exists(self.calls):
            return []
        with open(self.calls) as f:
            return f.read().split()

    def ornith(self, *parts):
        status, out = post(self.dispatch, {"model": ORNITH, "messages": [
            {"role": "user", "content": [{"type": "text", "text": "what is this?"}, *parts]}]})
        self.assertEqual(status, 200, out)
        return json.loads(out["choices"][0]["message"]["content"])  # what fake_mlx received

    def test_fake_mlx_rejects_images_like_the_real_server(self):
        status, out = post(self.mlx, {"model": ORNITH, "messages": [{"role": "user", "content": [image("raw")]}]})
        self.assertEqual((status, out), (404, {"error": "Only 'text' content type is supported."}))

    def test_image_reaches_ornith_as_description(self):
        seen = self.ornith(image("describe-me"))
        self.assertEqual(seen, [{"role": "user", "content": "what is this?\n[image: a red square]"}])
        self.assertIn("1", self.claude_calls())  # the wrapper passed the image block to claude

    def test_repeated_image_is_described_once(self):
        before = len(self.claude_calls())
        self.ornith(image("cached"))
        self.ornith(image("cached"))
        self.assertEqual(len(self.claude_calls()), before + 1)

    def test_only_recent_images_are_described(self):
        before = len(self.claude_calls())
        seen = self.ornith(*(image(f"many-{i}") for i in range(7)))
        self.assertEqual(len(self.claude_calls()), before + 5)
        self.assertEqual(seen[0]["content"].count("[image omitted: earlier in conversation]"), 2)

    def test_exhausted_claude_budget_still_answers_with_a_note(self):
        self.set_mode("limit")
        seen = self.ornith(image("over-budget"))
        self.assertIn("[image omitted: You've hit your 5-hour limit", seen[0]["content"])
        self.set_mode("ok")  # failures are not cached: the next try describes it
        self.assertIn("[image: a red square]", self.ornith(image("over-budget"))[0]["content"])

    def test_exhausted_claude_budget_is_429_and_logged(self):
        self.set_mode("limit")
        status, out = post(self.dispatch, {"model": "claude-code/haiku", "messages": [{"role": "user", "content": "title?"}]})
        self.assertEqual(status, 429)
        self.assertEqual(out["error"]["type"], "rate_limit_exceeded")
        time.sleep(0.2)
        with open(self.wrapper_log) as f:
            self.assertIn("claude error model=claude-code/haiku: You've hit your 5-hour limit", f.read())


if __name__ == "__main__":
    unittest.main()
