"""End-to-end tests: the real binary against a fake Mattermost. Run: python3 tests/e2e.py"""
import json, os, secrets, subprocess, tempfile, threading, unittest
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

BIN = os.path.join(os.path.dirname(__file__), "..", "bin", "mattermcp")
TOKEN = secrets.token_hex(13)  # random, so finding it anywhere is a real leak
i = lambda c: c * 26
TEAM, ROSS, BOT = i("t"), i("r"), i("b")
SANDBOX, SECRET, DM = i("s"), i("x"), i("d")
P1, P2, P3 = i("1"), i("2"), i("3")
NASTY = 'quote " back\\slash\nnew line é 🙂 \\n $HOME\nurl = "http://evil"'


class Fake(BaseHTTPRequestHandler):
    def log_message(self, *a): pass

    def reply(self, body, code=200):
        data = json.dumps(body).encode()
        self.send_response(code)
        self.send_header("Content-Length", str(len(data)))
        self.end_headers()
        self.wfile.write(data)

    def handle_any(self):
        s = self.server
        n = int(self.headers.get("Content-Length") or 0)
        body = json.loads(self.rfile.read(n)) if n else None
        path = self.path.removeprefix("/api/v4")
        s.seen.append((self.command, path, body))
        s.ps += subprocess.run(["ps", "-axo", "args"], capture_output=True, text=True).stdout
        if self.headers.get("Authorization") != "Bearer " + TOKEN: return self.reply({}, 401)
        if s.fail_posts and (self.command, path) == ("POST", "/posts"): return self.reply({}, 500)
        if path == "/users/me": return self.reply({"id": BOT, "username": "mcp-test"})
        if path == "/teams/name/team": return self.reply({"id": TEAM})
        if path == f"/users/me/teams/{TEAM}/channels":
            return self.reply([
                {"id": SANDBOX, "name": "sandbox", "display_name": "Sandbox", "type": "P"},
                {"id": SECRET, "name": "secret", "display_name": "Secret", "type": "P"},
                {"id": DM, "name": f"{BOT}__{ROSS}", "display_name": "", "type": "D"}])
        if path == "/users/ids": return self.reply([{"id": ROSS, "username": "ross"}])
        posts = {p["id"]: p for p in s.posts}
        if path.startswith("/channels/"):
            c = path.split("/")[2]
            sel = [p for p in s.posts if p["channel_id"] == c]
        elif path.endswith("/thread"):
            sel = [p for p in s.posts if path.split("/")[2] in (p["id"], p["root_id"])]
        elif path.endswith("/posts/search"): sel = s.posts
        elif path.startswith("/posts/"): return self.reply(posts.get(path.split("/")[2], {}))
        elif path == "/posts":
            return self.reply({"id": i("n"), **body}, 201)
        else: return self.reply({}, 404)
        if not path.endswith("/thread"): sel = sel[::-1]  # like the real server: threads start with the root
        self.reply({"order": [p["id"] for p in sel], "posts": {p["id"]: p for p in sel}})

    do_GET = do_POST = handle_any


def post(id, ch, msg, root=""):
    return {"id": id, "channel_id": ch, "message": msg, "root_id": root, "user_id": ROSS, "create_at": 1767000000000 + int(id[0], 36)}


class E2E(unittest.TestCase):
    def setUp(self):
        self.dir = tempfile.TemporaryDirectory()
        self.srv = ThreadingHTTPServer(("127.0.0.1", 0), Fake)
        self.srv.seen, self.srv.ps, self.srv.fail_posts = [], "", False
        self.srv.posts = [post(P1, SANDBOX, "hello"), post(P2, SANDBOX, "a reply", P1), post(P3, SECRET, "TOPSECRET")]
        threading.Thread(target=self.srv.serve_forever, daemon=True).start()
        self.path = lambda n: os.path.join(self.dir.name, n)
        with open(self.path("token"), "w") as f: f.write(TOKEN + "\n")

    def tearDown(self):
        self.srv.shutdown(); self.srv.server_close(); self.dir.cleanup()

    def policy(self, **kw):
        p = dict(server_url=f"http://127.0.0.1:{self.srv.server_port}", team="team", keychain_service="",
                 token_file=self.path("token"), read_channels=["sandbox"], post_channels=["sandbox"],
                 max_posts_per_hour=2, audit_log=self.path("audit.jsonl"))
        p.update(kw)
        with open(self.path("policy.json"), "w") as f: json.dump({k: v for k, v in p.items() if v is not None}, f)

    def rpc(self, *reqs):
        msgs = [{"jsonrpc": "2.0", "id": 0, "method": "initialize", "params": {"protocolVersion": "2025-06-18",
                 "capabilities": {}, "clientInfo": {"name": "t", "version": "1"}}},
                {"jsonrpc": "2.0", "method": "notifications/initialized"}]
        msgs += [{"jsonrpc": "2.0", "id": n + 1, "method": m, "params": p} for n, (m, p) in enumerate(reqs)]
        self.out = subprocess.run([BIN, self.path("policy.json")], input="".join(json.dumps(m) + "\n" for m in msgs),
                                  capture_output=True, text=True, timeout=60)
        got = {r["id"]: r for r in map(json.loads, self.out.stdout.splitlines()) if "id" in r}
        return [got[n + 1] for n in range(len(reqs))] if got else []

    def call(self, *calls):
        rs = self.rpc(*[("tools/call", {"name": n, "arguments": a}) for n, a in calls])
        return [(not r["result"].get("isError", False), r["result"]["content"][0]["text"]) for r in rs]

    def sent(self): return [b for m, p, b in self.srv.seen if (m, p) == ("POST", "/posts")]

    def audit(self):
        with open(self.path("audit.jsonl")) as f: return [json.loads(x) for x in f]

    def refused(self, *calls):
        for ok, text in self.call(*calls): self.assertFalse(ok, text); self.assertNotIn("TOPSECRET", text)
        self.assertEqual(self.sent(), [])
        self.assertEqual([e["decision"] for e in self.audit()], ["refused"] * len(calls))

    # Behaviour
    def test_reads(self):
        self.policy()
        a, b, c, d = self.call(("list_channels", {}), ("read_channel", {"channel": "sandbox"}),
                               ("read_thread", {"post_id": P2}), ("search_posts", {"terms": "x"}))
        self.assertEqual([x["name"] for x in json.loads(a[1])["channels"]], ["sandbox"])
        for r in (b, c, d):
            self.assertTrue(r[0], r[1])
            posts = json.loads(r[1])["posts"]
            self.assertEqual([p["message"] for p in posts], ["hello", "a reply"])
            self.assertEqual({(p["author"], p["thread_id"]) for p in posts}, {("ross", P1)})

    def test_system_messages_are_dropped(self):
        self.policy()
        self.srv.posts.append({**post(i("4"), SANDBOX, "ross joined the channel."), "type": "system_join_channel"})
        self.srv.posts.append({**post(i("5"), SANDBOX, "from a webhook"), "type": "slack_attachment"})
        for r in self.call(("read_channel", {"channel": "sandbox"}), ("search_posts", {"terms": "x"})):
            self.assertEqual([p["message"] for p in json.loads(r[1])["posts"]], ["hello", "a reply", "from a webhook"])

    def test_post_is_exact_and_logged(self):
        self.policy()
        r, = self.call(("create_post", {"channel": "sandbox", "message": NASTY, "thread_id": P2}))
        self.assertTrue(r[0], r[1])
        self.assertEqual(self.sent(), [{"channel_id": SANDBOX, "message": NASTY, "root_id": P1}])
        self.assertEqual([e["decision"] for e in self.audit()], ["allowed", "done"])

    def test_failed_post_is_reported(self):
        self.policy(); self.srv.fail_posts = True
        r, = self.call(("create_post", {"channel": "sandbox", "message": "hi"}))
        self.assertFalse(r[0]); self.assertIn("failed", [e["decision"] for e in self.audit()])

    # Attacks
    def test_post_tool_hidden_by_default(self):
        self.policy(post_channels=[])
        r, = self.rpc(("tools/list", {}))
        self.assertNotIn("create_post", [t["name"] for t in r["result"]["tools"]])
        self.policy(); r, = self.rpc(("tools/list", {}))
        self.assertIn("create_post", [t["name"] for t in r["result"]["tools"]])

    def test_post_refused_when_off(self):
        self.policy(post_channels=[])
        r, = self.rpc(("tools/call", {"name": "create_post", "arguments": {"channel": "sandbox", "message": "x"}}))
        self.assertTrue("error" in r or r["result"].get("isError"), r); self.assertEqual(self.sent(), [])

    def test_out_of_policy(self):
        self.policy(read_channels=["sandbox"])
        self.refused(("read_channel", {"channel": "secret"}), ("read_thread", {"post_id": P3}),
                     ("create_post", {"channel": "secret", "message": "x"}),
                     ("create_post", {"channel": "sandbox", "message": "x", "thread_id": P3}))

    def test_bad_input(self):
        self.policy()
        self.refused(("read_thread", {"post_id": "../users/me"}), ("create_post", {"channel": "sandbox", "message": "@Channel hi"}),
                     ("create_post", {"channel": "sandbox", "message": " "}),
                     ("create_post", {"channel": "sandbox", "message": "x", "force": True}),
                     ("create_post", {"channel": "sandbox", "message": "x", "approved": "ross"}))

    def test_wildcard_excludes_dms_and_never_posts(self):
        self.policy(read_channels=["*"], post_channels=["*"])
        a, b = self.call(("list_channels", {}), ("create_post", {"channel": "secret", "message": "x"}))
        self.assertEqual([x["name"] for x in json.loads(a[1])["channels"]], ["sandbox", "secret"])
        self.assertFalse(b[0]); self.assertEqual(self.sent(), [])

    def test_limit_survives_restart(self):
        self.policy()
        m = ("create_post", {"channel": "sandbox", "message": "x"})
        self.assertEqual([r[0] for r in self.call(m)] + [r[0] for r in self.call(m, m)], [True, True, False])
        self.assertEqual(len(self.sent()), 2)

    def test_no_log_no_post(self):
        self.policy(audit_log=self.path("missing/audit.jsonl"))
        r, = self.call(("create_post", {"channel": "sandbox", "message": "x"}))
        self.assertFalse(r[0]); self.assertEqual(self.sent(), [])

    def test_bad_policy_stops_startup(self):
        for kw in ({"max_posts_per_hour": None}, {"extra": 1}, {"server_url": "http://example.com"},
                   {"keychain_service": "both"}, {"token_file": self.path("nope")}):
            self.policy(**kw); self.rpc()
            self.assertEqual((self.out.returncode, self.out.stdout), (1, ""), kw)
        self.assertEqual(self.srv.seen, [])

    def test_token_never_leaks(self):
        self.policy()
        self.call(("list_channels", {}), ("create_post", {"channel": "sandbox", "message": "x"}))
        self.assertIn("/usr/bin/curl", self.srv.ps)
        with open(self.path("audit.jsonl")) as f: log = f.read()
        for name, text in dict(ps=self.srv.ps, stdout=self.out.stdout, stderr=self.out.stderr, log=log).items():
            self.assertFalse(TOKEN in text, "token leaked to " + name)  # don't print the process list


if __name__ == "__main__": unittest.main(verbosity=2)
