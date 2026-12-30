"""End-to-end tests: the real binary against a fake Mattermost. Run: python3 tests/e2e.py"""
import json, os, secrets, subprocess, tempfile, threading, time, unittest
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

BIN = os.path.join(os.path.dirname(__file__), "..", "bin", os.environ.get("MATTERMCP_BIN", "mattermcp"))
# Random, so finding one anywhere is a real leak.
TOKENS = {n: secrets.token_hex(13) for n in ("alice", "helper", "stranger")}
i = lambda c: c * 26
TEAM, ALICE, HELPER, STRANGER = i("t"), i("r"), i("c"), i("b")
IDS = {"alice": ALICE, "helper": HELPER, "stranger": STRANGER}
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
        who = next((n for n, t in TOKENS.items() if self.headers.get("Authorization") == "Bearer " + t), None)
        s.seen.append((self.command, path, body, who))
        if s.watch_ps: s.ps += subprocess.run(["ps", "-axo", "args"], capture_output=True, text=True).stdout
        if not who: return self.reply({}, 401)
        if s.fail_posts and (self.command, path) == ("POST", "/posts"): return self.reply({}, 500)
        if path == "/users/me": return self.reply({"id": IDS[who], "username": who, "is_bot": who != "alice"})
        if path.startswith("/bots/"):
            if not s.can_see_bots: return self.reply({}, 404)
            return self.reply({"owner_id": ALICE if path.endswith(HELPER) else i("e")})
        if path == "/teams/name/team": return self.reply({"id": TEAM})
        if path == f"/users/me/teams/{TEAM}/channels":
            return self.reply([c for c in s.channels if c["id"] in s.joined[who] and not c["delete_at"] and c["team_id"] in (TEAM, "")] + s.flood)
        if path.startswith(f"/teams/{TEAM}/channels/name/"):
            return self.reply(*next(((c, 200) for c in s.channels if c["name"] == path.split("/")[5] and not c["delete_at"]
                                     and c["team_id"] in (TEAM, "") and (c["type"] == "O" or c["id"] in s.joined[who])), ({}, 404)))
        if path.endswith("/members/me"): return self.reply({}, 200 if path.split("/")[2] in s.joined[who] else 404)
        if path.startswith("/channels/") and path.count("/") == 2:
            return self.reply(*next(((c, 200) for c in s.channels if c["id"] == path.split("/")[2]), ({}, 404)))
        if path == "/users/ids": return self.reply([{"id": u, "username": n} for n, u in IDS.items() if u in body])
        posts = {p["id"]: p for p in s.posts}
        if path.startswith("/channels/"):
            c = path.split("/")[2]
            sel = [p for p in s.posts if p["channel_id"] == c]
        elif path.endswith("/thread"):
            sel = [p for p in s.posts if path.split("/")[2] in (p["id"], p["root_id"])]
        elif path.endswith("/posts/search"):
            # Like the real server: in: means any of these, and only the newest matches come back.
            words = body["terms"].split()
            names = [w[3:] for w in words if w.startswith("in:")]
            found = [c["id"] for c in s.channels if c["name"] in names]
            sel = [p for p in s.posts if s.ignore_in or not names or p["channel_id"] in found][-60:]
        elif path.startswith("/posts/"): return self.reply(posts.get(path.split("/")[2], {}))
        elif path == "/posts":
            return self.reply({"id": i("n"), **body}, 201)
        else: return self.reply({}, 404)
        if not path.endswith("/thread"): sel = sel[::-1]  # like the real server: threads start with the root
        self.reply({"order": [p["id"] for p in sel], "posts": {p["id"]: p for p in sel}})

    do_GET = do_POST = handle_any


def channel(id, name, kind, team=TEAM, deleted=0):
    return {"id": id, "name": name, "display_name": name.title() if kind in "OP" else "", "type": kind, "team_id": team, "delete_at": deleted}


def post(id, ch, msg, root=""):
    return {"id": id, "channel_id": ch, "message": msg, "root_id": root, "user_id": ALICE, "create_at": 1767000000000 + int(id[0], 36)}


class E2E(unittest.TestCase):
    def setUp(self):
        self.dir = tempfile.TemporaryDirectory()
        self.srv = ThreadingHTTPServer(("127.0.0.1", 0), Fake)
        self.srv.seen, self.srv.ps, self.srv.fail_posts, self.srv.can_see_bots = [], "", False, True
        self.srv.watch_ps = False
        self.srv.flood, self.srv.ignore_in = [], False
        self.srv.channels = [channel(SANDBOX, "sandbox", "P"), channel(SECRET, "secret", "P"), channel(DM, f"{HELPER}__{ALICE}", "D", "")]
        self.srv.joined = {"alice": {SANDBOX, SECRET, DM}, "helper": {SANDBOX, DM}, "stranger": {SANDBOX}}
        self.srv.posts = [post(P1, SANDBOX, "hello"), post(P2, SANDBOX, "a reply", P1), post(P3, SECRET, "TOPSECRET")]
        threading.Thread(target=self.srv.serve_forever, daemon=True).start()
        self.path = lambda n: os.path.join(self.dir.name, n)
        for n, t in TOKENS.items():
            with open(self.path(n), "w") as f: f.write(t + "\n")

    def ident(self, name, *channels, token=None, **kw):
        return dict(name=name, keychain_service="", token_file=self.path(token or name), post_channels=list(channels), **kw)

    def tearDown(self):
        self.srv.shutdown(); self.srv.server_close(); self.dir.cleanup()

    def policy(self, **kw):
        p = dict(server_url=f"http://127.0.0.1:{self.srv.server_port}", team="team", read_as="alice",
                 identities=[self.ident("alice", SANDBOX), self.ident("helper", SANDBOX)], read_channels=[SANDBOX],
                 max_posts_per_hour=2, audit_log=self.path("audit.jsonl"), allow_http_loopback=True)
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

    def sent(self): return [b for m, p, b, w in self.srv.seen if (m, p) == ("POST", "/posts")]

    def senders(self): return [w for m, p, b, w in self.srv.seen if (m, p) == ("POST", "/posts")]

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
            self.assertEqual({(p["author"], p["thread_id"]) for p in posts}, {("alice", P1)})

    def test_system_messages_are_dropped(self):
        self.policy()
        self.srv.posts.append({**post(i("4"), SANDBOX, "alice joined the channel."), "type": "system_join_channel"})
        self.srv.posts.append({**post(i("5"), SANDBOX, "from a webhook"), "type": "slack_attachment"})
        for r in self.call(("read_channel", {"channel": "sandbox"}), ("search_posts", {"terms": "x"})):
            self.assertEqual([p["message"] for p in json.loads(r[1])["posts"]], ["hello", "a reply", "from a webhook"])

    def test_integration_posts_are_not_shown_as_written_by_their_owner(self):
        self.policy()
        def add(n, props, user=ALICE): self.srv.posts.append({**post(i(n), SANDBOX, n, P1), "user_id": user, "props": props})
        add("4", {"from_webhook": "true", "override_username": "Jenkins"})
        add("5", {"from_plugin": "true"})
        add("6", {"from_oauth_app": "true"})
        add("7", {"from_webhook": True})
        # A member can set these props on their own post, so the real account must still show.
        add("8", {"from_webhook": "true", "override_username": "alice"}, STRANGER)
        # Not from an integration, or from a bot with its own account: the author is right as it is.
        add("9", {"override_username": "Jenkins", "from_webhook": "false"})
        add("a", {"from_bot": "true"}, HELPER)
        want = [("alice", None, None)] * 2 + [
            ("(webhook)", "alice", "Jenkins"), ("(plugin)", "alice", None), ("(OAuth app)", "alice", None),
            ("(webhook)", "alice", None), ("(webhook)", "stranger", "alice"), ("alice", None, None), ("helper", None, None)]
        for r in self.call(("read_channel", {"channel": "sandbox"}), ("read_thread", {"post_id": P1}), ("search_posts", {"terms": "x"})):
            self.assertTrue(r[0], r[1])
            self.assertEqual([(p["author"], p.get("account"), p.get("unverified_name")) for p in json.loads(r[1])["posts"]], want)

    def test_post_is_exact_and_logged(self):
        self.policy()
        r, = self.call(("create_post", {"post_as": "helper", "channel": "sandbox", "message": NASTY, "thread_id": P2}))
        self.assertTrue(r[0], r[1])
        self.assertEqual(self.sent(), [{"channel_id": SANDBOX, "message": NASTY, "root_id": P1}])
        self.assertEqual([e["decision"] for e in self.audit()], ["allowed", "done"])

    def test_failed_post_is_reported(self):
        self.policy(); self.srv.fail_posts = True
        r, = self.call(("create_post", {"post_as": "helper", "channel": "sandbox", "message": "hi"}))
        self.assertFalse(r[0]); self.assertIn("failed", [e["decision"] for e in self.audit()])

    def test_choice_of_account(self):
        self.policy(max_posts_per_hour=9)
        a, b, c = self.call(("list_channels", {}), ("create_post", {"post_as": "alice", "channel": "sandbox", "message": "1"}),
                            ("create_post", {"post_as": "helper", "channel": "sandbox", "message": "2", "thread_id": P1}))
        out = json.loads(a[1])
        self.assertEqual((out["reading_as"], out["channels"][0]["can_post_as"]), ("alice", ["alice", "helper"]))
        self.assertEqual(out["identities"], [{"name": "alice", "bot": False}, {"name": "helper", "bot": True}])
        self.assertEqual([json.loads(x[1])["author"] for x in (b, c)], ["alice", "helper"])
        self.assertEqual(self.senders(), ["alice", "helper"])
        self.assertEqual([e["identity"] for e in self.audit() if e["decision"] == "done"], ["alice", "helper"])
        self.assertEqual({w for m, p, b, w in self.srv.seen if "/thread" in p or p.startswith("/posts/")}, {"alice"})

    def test_old_log_lines_still_count(self):
        self.policy(max_posts_per_hour=1)
        with open(self.path("audit.jsonl"), "w") as f:
            f.write(json.dumps(dict(at=int(time.time()), tool="create_post", decision="allowed", channel="c", detail="")) + "\n")
        r, = self.call(("create_post", {"post_as": "helper", "channel": "sandbox", "message": "x"}))
        self.assertIn("limit", r[1]); self.assertEqual(self.sent(), [])

    # Attacks
    def test_account_must_be_chosen_and_allowed(self):
        self.policy(identities=[self.ident("alice"), self.ident("helper", SANDBOX)])
        m = {"channel": "sandbox", "message": "x"}
        self.refused(("create_post", {**m}), ("create_post", {**m, "post_as": "alice"}),
                     ("create_post", {**m, "post_as": "stranger"}), ("create_post", {**m, "post_as": ""}))
        r, = self.rpc(("tools/list", {}))
        t, = [t for t in r["result"]["tools"] if t["name"] == "create_post"]
        self.assertEqual(t["inputSchema"]["properties"]["post_as"]["enum"], ["helper"])
        self.assertIn("post_as", t["inputSchema"]["required"])

    def test_both_accounts_must_be_in_the_channel(self):
        self.policy(read_channels=["*"], identities=[self.ident("alice", SECRET), self.ident("helper", SECRET, SANDBOX)])
        self.refused(("create_post", {"post_as": "helper", "channel": "secret", "message": "x"}))
        os.remove(self.path("audit.jsonl")); self.srv.joined["alice"] = set()
        self.refused(("create_post", {"post_as": "helper", "channel": "sandbox", "message": "x"}))

    def test_mislabelled_or_borrowed_accounts_stop_startup(self):
        for ids in ([self.ident("alice"), self.ident("helper", SANDBOX, token="alice")],
                    [self.ident("alice"), self.ident("stranger", SANDBOX)]):
            self.policy(identities=ids); self.rpc()
            self.assertEqual((self.out.returncode, self.out.stdout), (1, ""))

    def test_unknown_bot_owner_is_noted(self):
        self.srv.can_see_bots = False; self.policy(); r, = self.call(("list_channels", {}))
        self.assertTrue(r[0]); self.assertIn("could not confirm who owns the bot helper", self.out.stderr)

    def test_post_tool_hidden_by_default(self):
        self.policy(identities=[self.ident("alice"), self.ident("helper")])
        r, = self.rpc(("tools/list", {}))
        self.assertNotIn("create_post", [t["name"] for t in r["result"]["tools"]])
        self.policy(); r, = self.rpc(("tools/list", {}))
        self.assertIn("create_post", [t["name"] for t in r["result"]["tools"]])

    def test_post_refused_when_off(self):
        self.policy(identities=[self.ident("alice"), self.ident("helper")])
        r, = self.rpc(("tools/call", {"name": "create_post", "arguments": {"post_as": "helper", "channel": "sandbox", "message": "x"}}))
        self.assertTrue("error" in r or r["result"].get("isError"), r); self.assertEqual(self.sent(), [])

    def test_out_of_policy(self):
        self.policy(read_channels=[SANDBOX])
        self.refused(("read_channel", {"channel": "secret"}), ("read_thread", {"post_id": P3}),
                     ("create_post", {"post_as": "helper", "channel": "secret", "message": "x"}),
                     ("create_post", {"post_as": "helper", "channel": "sandbox", "message": "x", "thread_id": P3}))

    def test_bad_input(self):
        self.policy()
        self.refused(("read_thread", {"post_id": "../users/me"}), ("create_post", {"post_as": "helper", "channel": "sandbox", "message": "@Channel hi"}),
                     ("create_post", {"post_as": "helper", "channel": "sandbox", "message": "&#64;channel hi"}),
                     ("create_post", {"post_as": "helper", "channel": "sandbox", "message": " "}),
                     ("create_post", {"post_as": "helper", "channel": "sandbox", "message": "x", "force": True}),
                     ("create_post", {"post_as": "helper", "channel": "sandbox", "message": "x", "approved": "alice"}))

    def test_wildcard_excludes_dms_and_never_posts(self):
        self.policy(read_channels=["*"], identities=[self.ident("alice", "*"), self.ident("helper", "*")])
        a, b = self.call(("list_channels", {}), ("create_post", {"post_as": "helper", "channel": "secret", "message": "x"}))
        self.assertEqual([x["name"] for x in json.loads(a[1])["channels"]], ["sandbox", "secret"])
        self.assertFalse(b[0]); self.assertEqual(self.sent(), [])

    def test_flood_of_group_messages(self):
        gm = {"name": "f" * 40, "display_name": "a, b, c", "team_id": "", "delete_at": 0, "header": "🙂" * 1024}
        self.srv.flood = [{**gm, "id": f"{n:026}", "type": "G"} for n in range(1500)]
        self.assertGreater(len(json.dumps(self.srv.flood)), 2 * 4194304)
        calls = [("list_channels", {}), ("read_channel", {"channel": "sandbox"}), ("read_thread", {"post_id": P2}),
                 ("search_posts", {"terms": "x"}), ("create_post", {"post_as": "helper", "channel": "sandbox", "message": "x"})]
        listing = lambda: [p for m, p, b, w in self.srv.seen if p.startswith("/users/me/teams/")]
        for read, names, listings in (([SANDBOX], ["sandbox"], 0), (["*"], ["sandbox", "secret"], 2)):
            self.policy(read_channels=read); self.srv.seen.clear()
            rs = self.call(*calls)
            self.assertEqual([r[0] for r in rs], [True] * 5, rs)
            self.assertEqual([c["name"] for c in json.loads(rs[0][1])["channels"]], names)
            # Only the wildcard needs the list, and only for the tools that span channels.
            self.assertEqual(len(listing()), listings)

    def test_lookups_keep_to_joined_team_channels(self):
        other, old, public = i("o"), i("a"), i("p")
        self.srv.channels += [channel(other, "other", "O", i("z")), channel(old, "old", "O", deleted=1), channel(public, "public", "O")]
        self.srv.joined["alice"] |= {other, old}
        ids = {i("4"): other, i("5"): old, i("6"): public, i("7"): DM}
        self.srv.posts += [post(p, c, "TOPSECRET") for p, c in ids.items()]
        names = ["other", "old", "public", f"{HELPER}__{ALICE}", "../../../users/me", "sandbox/../secret", "sandbox?x=", ""]
        for read in (["*"], [other, old, public, DM]):
            self.policy(read_channels=read); self.srv.seen.clear()
            self.refused(*[("read_channel", {"channel": n}) for n in names], *[("read_thread", {"post_id": p}) for p in ids])
            os.remove(self.path("audit.jsonl"))
            self.assertFalse([p for m, p, b, w in self.srv.seen if ".." in p or "?" in p or p.endswith("/name/")])
            self.assertFalse([p for m, p, b, w in self.srv.seen if p.endswith("/posts") or p.endswith("/thread")])

    def test_a_channel_that_takes_an_allowed_name_is_refused(self):
        for read in ([SANDBOX], ["*"]):
            for still_joined in (True, False):
                self.policy(read_channels=read)
                self.srv.channels = [channel(SANDBOX, "renamed", "P"), channel(SECRET, "sandbox", "P")]
                self.srv.joined = {n: {SECRET} | ({SANDBOX} if still_joined else set()) for n in TOKENS}
                calls = [("create_post", {"post_as": "helper", "channel": "sandbox", "message": "x"})]
                if read != ["*"]: calls += [("read_channel", {"channel": "sandbox"}), ("read_thread", {"post_id": P3}),
                                            ("search_posts", {"terms": "x", "channel": "sandbox"})]
                self.refused(*calls)
                os.remove(self.path("audit.jsonl"))

    def test_a_renamed_channel_stays_allowed(self):
        self.policy(); self.srv.channels = [channel(SANDBOX, "renamed", "P")]
        a, b, c = self.call(("list_channels", {}), ("read_channel", {"channel": "renamed"}),
                            ("create_post", {"post_as": "helper", "channel": "renamed", "message": "x"}))
        self.assertEqual([(x["name"], x["can_post_as"]) for x in json.loads(a[1])["channels"]], [("renamed", ["alice", "helper"])])
        self.assertTrue(b[0] and c[0], (b, c)); self.assertEqual(self.sent()[0]["channel_id"], SANDBOX)

    def searches(self): return [b["terms"] for m, p, b, w in self.srv.seen if p.endswith("/posts/search")]

    def test_hidden_matches_do_not_crowd_out_results(self):
        self.srv.posts += [post(f"{n:026}", DM, "TOPSECRET") for n in range(60)]
        for read, scope in (([SANDBOX], "in:sandbox x"), (["*"], "in:sandbox in:secret x")):
            self.policy(read_channels=read); self.srv.seen.clear()
            r, = self.call(("search_posts", {"terms": "x"}))
            self.assertEqual([p["message"] for p in json.loads(r[1])["posts"]][:2], ["hello", "a reply"])
            self.assertEqual(self.searches(), [scope])
        self.srv.seen.clear(); r, = self.call(("search_posts", {"terms": "x from:", "channel": "sandbox"}))
        self.assertEqual([p["message"] for p in json.loads(r[1])["posts"]], ["hello", "a reply"])
        self.assertEqual(self.searches(), ["in:sandbox x from:"])

    def test_hidden_search_results_are_dropped(self):
        self.policy(); self.srv.ignore_in = True  # as if a name moved to another channel mid-search
        self.srv.posts.append(post(i("4"), DM, "TOPSECRET"))
        r, = self.call(("search_posts", {"terms": "x"}))
        self.assertEqual([p["message"] for p in json.loads(r[1])["posts"]], ["hello", "a reply"])

    def test_search_cannot_leave_the_policy(self):
        self.policy()
        self.refused(*[("search_posts", {"terms": t}) for t in ("in:secret x", "x IN:secret", "x\u00a0in:secret", "channel: secret", '"x"in:secret', "in:sandbox")],
                     ("search_posts", {"terms": "x", "channel": "secret"}), ("search_posts", {"terms": "x", "channel": "sandbox in:secret"}))
        self.assertEqual(self.searches(), [])

    def test_searches_that_cannot_match_are_not_sent(self):
        self.policy()
        rs = self.call(*[("search_posts", {"terms": t}) for t in ("#", "???", "\U0001f44d", "->", "ext:pdf")])
        self.assertEqual([(ok, json.loads(x)["posts"]) for ok, x in rs], [(True, [])] * 5)
        self.srv.joined["alice"] = set(); r, = self.call(("search_posts", {"terms": "x"}))
        self.assertEqual(json.loads(r[1])["posts"], []); self.assertEqual(self.searches(), [])

    def test_limit_survives_restart(self):
        self.policy()
        m = ("create_post", {"post_as": "helper", "channel": "sandbox", "message": "x"})
        self.assertEqual([r[0] for r in self.call(m)] + [r[0] for r in self.call(m, m)], [True, True, False])
        self.assertEqual(len(self.sent()), 2)

    def test_deeply_nested_props_do_not_hide_posts(self):
        self.policy()
        deep = []
        for _ in range(300): deep = [deep]
        self.srv.posts[0]["props"] = {"x": deep}
        self.srv.posts.append({**post(i("4"), DM, "a direct message"), "props": {"x": deep}})
        *reads, reply = self.call(("read_channel", {"channel": "sandbox"}), ("read_thread", {"post_id": P1}),
                                  ("search_posts", {"terms": "x"}),
                                  ("create_post", {"post_as": "helper", "channel": "sandbox", "message": "x", "thread_id": P1}))
        for r in reads:
            self.assertTrue(r[0], r[1])
            self.assertEqual([p["message"] for p in json.loads(r[1])["posts"]], ["hello", "a reply"])
        self.assertTrue(reply[0], reply[1])
        self.assertEqual(self.sent(), [{"channel_id": SANDBOX, "message": "x", "root_id": P1}])

    def test_no_log_no_post(self):
        self.policy(audit_log=self.path("missing/audit.jsonl"))
        r, = self.call(("create_post", {"post_as": "helper", "channel": "sandbox", "message": "x"}))
        self.assertFalse(r[0]); self.assertEqual(self.sent(), [])

    def test_bad_policy_stops_startup(self):
        for kw in ({"max_posts_per_hour": None}, {"extra": 1}, {"server_url": "http://example.com"},
                   {"read_as": "nobody"}, {"read_channels": ["sandbox"]}, {"identities": [self.ident("alice", "sandbox")]}, {"identities": []}, {"identities": [self.ident("alice"), self.ident("alice")]},
                   {"identities": [self.ident("alice", token="nope")]}, {"identities": [self.ident("alice", extra=1)]},
                   {"identities": [{**self.ident("alice"), "keychain_service": "both"}]}):
            self.policy(**kw); self.rpc()
            self.assertEqual((self.out.returncode, self.out.stdout), (1, ""), kw)
        self.assertEqual(self.srv.seen, [])

    def test_loopback_http_needs_opt_in(self):
        for off in (None, False):
            self.policy(allow_http_loopback=off); self.rpc()
            self.assertEqual((self.out.returncode, self.out.stdout), (1, ""), off)
            self.assertIn("server_url must be https://", self.out.stderr)
        self.assertEqual(self.srv.seen, [])
        self.policy(); r, = self.call(("list_channels", {}))
        self.assertTrue(r[0], r[1]); self.assertIn("warning: server_url is plain http", self.out.stderr)

    def test_token_never_leaks(self):
        self.srv.watch_ps = True
        self.policy()
        self.call(("list_channels", {}), ("create_post", {"post_as": "helper", "channel": "sandbox", "message": "x"}))
        self.assertIn("/usr/bin/curl", self.srv.ps)
        with open(self.path("audit.jsonl")) as f: log = f.read()
        for name, text in dict(ps=self.srv.ps, stdout=self.out.stdout, stderr=self.out.stderr, log=log).items():
            for t in TOKENS.values(): self.assertFalse(t in text, "token leaked to " + name)  # don't print the process list


if __name__ == "__main__": unittest.main(verbosity=2)
