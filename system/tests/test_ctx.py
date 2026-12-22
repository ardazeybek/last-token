"""Unit tests for ctx.py: digest content, task-list replay, Turkish decisions, savings. Run: python3 -m unittest discover system/tests"""
import json
import os
import sys
import tempfile
import unittest
import unittest.mock
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
import ctx  # noqa: E402


# ---- transcript builders ----------------------------------------------------------------
def user(text, **kw):
    """A user prompt entry."""
    return {"type": "user", "message": {"role": "user", "content": text}, **kw}


def asst(*blocks, mid="m", usage=None):
    """An assistant entry with content blocks."""
    m = {"id": mid, "role": "assistant", "content": list(blocks)}
    if usage is not None:
        m["usage"] = {"input_tokens": usage, "cache_read_input_tokens": 0, "cache_creation_input_tokens": 0}
    return {"type": "assistant", "message": m}


def tool(tid, name, **inp):
    """A tool_use block."""
    return {"type": "tool_use", "id": tid, "name": name, "input": inp}


def result(tid, text="", err=False):
    """A user entry carrying one tool_result."""
    return {"type": "user", "message": {"role": "user", "content": [
        {"type": "tool_result", "tool_use_id": tid, "content": text, "is_error": err}]}}


def text(t):
    """A text block."""
    return {"type": "text", "text": t}


class Digest(unittest.TestCase):
    """build_summary keeps what the agent needs to carry on."""

    def entries(self):
        return [
            user("fix the reel on the phone and post it"),
            asst(tool("p1", "mcp__ccd_turn__update_plan", items=[
                {"content": "Delete the post", "status": "in_progress"},
                {"content": "Find a trending sound", "status": "pending"},
                {"content": "Post it", "status": "pending"}]), mid="a1"),
            result("p1", "Plan shown"),
            asst(tool("p2", "mcp__ccd_turn__update_plan", advance=True), mid="a2"),
            result("p2", "ok"),
            asst(text("The audio was lost in the draft; rebuilding it from the file."), mid="a3"),
            *[e for i in range(3) for e in (asst(tool(f"b{i}", "Bash", command="adb shell input tap 1 2"), mid=f"t{i}"),
                                             result(f"b{i}", "(Bash completed with no output)"))],
            asst(tool("r1", "Read", file_path="/tmp/tel_s.png"), mid="r"),
            result("r1", ""),
        ]

    def test_digest_has_state_plan_findings_images(self):
        s = ctx.build_summary(Path("/p"), self.entries(), ".ctx/archive/L001-log.md")
        self.assertIn("MIDDLE of the latest request", s)
        self.assertIn("not a new message from the user", s)
        self.assertIn("- [x] Delete the post", s)
        self.assertIn("- [>] Find a trending sound", s)
        self.assertIn("- [ ] Post it", s)
        self.assertIn("The audio was lost in the draft", s)
        self.assertIn("/tmp/tel_s.png", s)
        # Three identical empty taps collapse into one line with a count, without a "result:" line.
        self.assertIn("adb shell input tap 1 2`  (×3)", s)
        self.assertNotIn("result: (Bash completed", s)

    def test_finished_turn_is_not_in_progress(self):
        e = [user("selam"), asst(text("Merhaba!"), mid="x")]
        self.assertFalse(ctx.turn_in_progress(e))
        self.assertNotIn("MIDDLE", ctx.build_summary(Path("/p"), e, "L"))

    def test_plan_done_after_wrap_up_is_hidden(self):
        e = self.entries() + [asst(tool("w", "mcp__ccd_turn__wrap_up", recap="bitti"), mid="w")]
        self.assertTrue(all(it["status"] == "completed" for it in ctx.plan_state(e)))
        self.assertNotIn("Your task list", ctx.build_summary(Path("/p"), e, "L"))

    def test_plan_done_and_start(self):
        plan = ctx.apply_plan_call([], "mcp__ccd_turn__update_plan", {"items": [
            {"content": "a", "status": "in_progress"}, {"content": "b", "status": "pending"}, {"content": "c", "status": "pending"}]})
        plan = ctx.apply_plan_call(plan, "mcp__ccd_turn__update_plan", {"done": [1], "start": 3})
        self.assertEqual([p["status"] for p in plan], ["completed", "pending", "in_progress"])
        plan = ctx.apply_plan_call(plan, "TodoWrite", {"todos": [{"content": "z", "status": "pending"}]})
        self.assertEqual(plan, [{"content": "z", "status": "pending"}])

    def test_recent_actions_not_listed_twice(self):
        s = ctx.build_summary(Path("/p"), self.entries(), "L")
        self.assertNotIn("Earlier tool actions", s)  # everything fits in the verbatim section


class TurkishDecisions(unittest.TestCase):
    """auto_capture copies Turkish decisions too."""

    def test_capture(self):
        with tempfile.TemporaryDirectory() as d:
            root = Path(d)
            (root / ".ctx").mkdir()
            n = ctx.auto_capture(root, [
                "Bundan sonra tüm çıktılar Türkçe olsun. Bugün hava güzel.",
                "Portu 8080 yerine 9090 kullanalım.",
                "Ana rengin adı gece mavisi olsun lütfen."])
            got = (root / ".ctx" / "DECISIONS.md").read_text()
            self.assertEqual(n, 3, got)
            self.assertIn("Bundan sonra", got)
            self.assertIn("9090", got)
            self.assertNotIn("hava güzel", got)
            # Same decision again is not duplicated (Turkish letters count as words).
            self.assertEqual(ctx.auto_capture(root, ["Bundan sonra tüm çıktılar Türkçe olsun."]), 0)

    def test_words_keep_turkish_letters(self):
        self.assertIn("çıktılar", ctx.words("Çıktılar güzel"))

    def test_slug(self):
        self.assertEqual(ctx.slugify("Şarkı seçimi ÇÖZÜLDÜ"), "sarki-secimi-cozuldu")


class Savings(unittest.TestCase):
    """savings() compares with native compaction alone."""

    def write(self, rows):
        f = tempfile.NamedTemporaryFile("w", suffix=".jsonl", delete=False)
        for r in rows:
            f.write(json.dumps(r) + "\n")
        f.close()
        return Path(f.name)

    def boundary(self, pre, post):
        return {"type": "system", "subtype": "compact_boundary", "compactMetadata": {"preTokens": pre, "postTokens": post}}

    def test_no_compaction_no_saving(self):
        tp = self.write([asst(text("a"), mid=str(i), usage=10_000 + i) for i in range(5)])
        r = ctx.savings(tp)
        self.assertEqual((r["saved"], r["requests"], r["compactions"]), (0, 5, 0))

    def test_early_compaction_saves_dropped_tokens_per_request(self):
        rows = [asst(text("a"), mid="1", usage=60_000), self.boundary(60_000, 10_000),
                user("[last-token compaction: x]"), asst(text("b"), mid="2", usage=12_000),
                asst(text("c"), mid="3", usage=14_000)]
        r = ctx.savings(self.write(rows))
        self.assertEqual(r["saved"], 2 * 50_000)
        self.assertEqual((r["compactions"], r["deterministic"]), (1, 1))
        self.assertEqual(r["context"], 14_000)

    def test_native_compaction_is_not_ours(self):
        rows = [asst(text("a"), mid="1", usage=165_000), self.boundary(165_000, 15_000), asst(text("b"), mid="2", usage=20_000)]
        self.assertEqual(ctx.savings(self.write(rows))["saved"], 0)

    def test_counterfactual_caps_at_native_limit(self):
        # 3 early compactions of 60K each; without them context would pass 167K and natively compact.
        rows = []
        for i in range(3):
            rows += [asst(text("x"), mid=f"a{i}", usage=70_000), self.boundary(70_000, 10_000)]
        rows += [asst(text("y"), mid="z", usage=20_000)]
        r = ctx.savings(self.write(rows))
        # a1: +60K. a2: 70K+120K = 190K > 167K → native would compact (a 190K summarizer call), keeps 20K → +20K.
        # z: 20K+60K → +80K. Our 3 compactions used the summarizer (no digest row): −3×70K.
        self.assertEqual(r["saved"], 60_000 + 20_000 + 80_000 + 190_000 - 210_000)


class GlobalMode(unittest.TestCase):
    """global on/off, per-folder store, user-level hooks that step aside in projects."""

    def setUp(self):
        import io
        self.io = io
        self.tmp = tempfile.TemporaryDirectory()
        t = Path(self.tmp.name).resolve()  # macOS: /var -> /private/var
        self.saved = (ctx.LT_HOME, ctx.GLOBAL_FLAG, ctx.STORE, ctx.USER_SETTINGS, ctx.MOD_HOME)
        self.saved_tune, ctx.TUNE_PROJECTS = ctx.TUNE_PROJECTS, Path(tempfile.mkdtemp())
        self.temp_dirs, ctx.TEMP_DIRS = ctx.TEMP_DIRS, ()  # test folders live under /tmp
        ctx.LT_HOME, ctx.GLOBAL_FLAG, ctx.STORE = t / "lt", t / "lt" / "global.json", t / "lt" / "store"
        ctx.USER_SETTINGS, ctx.MOD_HOME = t / "settings.json", t / "lt" / "mod"
        ctx.USER_SETTINGS.write_text(json.dumps({"env": {"KEEP": "1"}, "autoCompactWindow": 300000,
                                                 "hooks": {"SessionStart": [{"hooks": [{"type": "command", "command": "mine.sh"}]}]}}))
        self.plain = t / "home" / "work"
        self.plain.mkdir(parents=True)
        self.proj = t / "proj"
        (self.proj / ".ctx").mkdir(parents=True)
        (self.proj / ".ctx" / "ctx.py").write_text("")

    def tearDown(self):
        ctx.LT_HOME, ctx.GLOBAL_FLAG, ctx.STORE, ctx.USER_SETTINGS, ctx.MOD_HOME = self.saved
        ctx.TUNE_PROJECTS = self.saved_tune
        ctx.TEMP_DIRS = self.temp_dirs
        os.environ.pop("CLAUDE_PROJECT_DIR", None)
        self.tmp.cleanup()

    def run_hook(self, fn, data, *args):
        """Call a hook with JSON on stdin, return its stdout."""
        old_in, old_out = sys.stdin, sys.stdout
        sys.stdin, sys.stdout = self.io.StringIO(json.dumps(data)), self.io.StringIO()
        try:
            fn(list(args))
            return sys.stdout.getvalue()
        finally:
            sys.stdin, sys.stdout = old_in, old_out

    def quiet(self, fn, args):
        """Run a command with stdout swallowed."""
        old = sys.stdout
        sys.stdout = self.io.StringIO()
        try:
            return fn(args)
        finally:
            sys.stdout = old

    def test_on_off_restores_user_settings(self):
        self.quiet(ctx.cmd_global, ["on"])
        self.quiet(ctx.cmd_global, ["on"])  # idempotent
        s = json.loads(ctx.USER_SETTINGS.read_text())
        self.assertEqual(s["autoCompactWindow"], 300000)  # the user's own top-level value is kept
        w = s["modelSettings"]["claude-opus-5-5"]["autoCompactWindow"]; self.assertTrue(ctx.MIN_WORK < w * 0.8 < 400000)
        self.assertEqual(s["env"]["CLAUDE_AUTOCOMPACT_PCT_OVERRIDE"], "80")
        self.assertEqual([len(s["hooks"][e]) for e in ("SessionStart", "PreCompact", "PreToolUse")], [2, 1, 1])
        self.assertTrue(ctx.global_enabled())
        self.quiet(ctx.cmd_global, ["off"])
        s = json.loads(ctx.USER_SETTINGS.read_text())
        self.assertEqual(s, {"env": {"KEEP": "1"}, "autoCompactWindow": 300000,
                             "hooks": {"SessionStart": [{"hooks": [{"type": "command", "command": "mine.sh"}]}]}})
        self.assertFalse(ctx.global_enabled())

    def test_store_and_session_hook(self):
        self.assertEqual(ctx.resolve_root(self.plain), self.plain.resolve())  # off: no store
        self.quiet(ctx.cmd_global, ["on"])
        root = ctx.resolve_root(self.plain)
        self.assertTrue(ctx.is_store(root))
        self.assertEqual(ctx.resolve_root(self.proj / "sub"), self.proj)  # projects keep their own .ctx
        os.environ["CLAUDE_PROJECT_DIR"] = str(self.plain)
        self.quiet(ctx.cmd_decide, ["language: English"])
        out = self.run_hook(ctx.hook_session, {"cwd": str(self.plain)}, "--global")
        self.assertIn("active in this session (global mode)", out)
        self.assertIn("- language: English", out)
        self.assertIn("--at", out)
        self.assertEqual(self.run_hook(ctx.hook_session, {"cwd": str(self.proj)}, "--global"), "")

    def test_session_hook_stays_under_preview_limit(self):
        # Claude Code cuts SessionStart output over 10,000 chars to a 2 KB preview
        self.quiet(ctx.cmd_global, ["on"])
        root = ctx.resolve_root(self.plain)
        for i in range(ctx.MAX_INDEX):
            ctx.add_index_line(root, f"N{i:03}", "title " * 10, ctx.shown(root, f".ctx/archive/N{i:03}-x.md"), "word " * 60)
        out = self.run_hook(ctx.hook_session, {"cwd": str(self.plain)}, "--global")
        self.assertLessEqual(len(out), ctx.GLOBAL_CORE_MAX + 1)
        self.assertIn(f"N{ctx.MAX_INDEX - 1:03}-x.md · ", out)       # newest kept, file name only
        self.assertNotIn(f"archive/N{ctx.MAX_INDEX - 1:03}", out)    # no repeated archive path
        self.assertIn("older entries: `LT recall", out)               # oldest dropped, still findable

    def test_global_guard_steps_aside_in_projects(self):
        self.quiet(ctx.cmd_global, ["on"])
        big = self.proj / "big.txt"
        big.write_text("x\n" * 5000)
        data = {"tool_name": "Read", "tool_input": {"file_path": str(big)}, "cwd": str(self.proj)}
        self.assertEqual(self.run_hook(ctx.hook_guard, data, "--global"), "")   # project hook handles it
        self.assertIn("deny", self.run_hook(ctx.hook_guard, data))              # the project's own hook
        data["cwd"] = str(self.plain)
        self.assertIn("deny", self.run_hook(ctx.hook_guard, data, "--global"))  # outside projects: global guards

    def test_new_model_is_tuned_from_its_family(self):
        old = {"g": [3000.0] * 400, "R": [40000] * 6, "P": [90000] * 6}
        prof = {"claude-opus-5-5": old, "claude-opus-5-6": {"g": [9000.0] * 2, "R": [], "P": []}}
        w = ctx.tune_windows(70_000, profile=prof)
        self.assertEqual(w["claude-opus-5-6"], w["claude-opus-5-5"])          # too few own calls: the older sibling's profile
        prof["claude-opus-5-6"]["g"] = [9000.0] * 60
        self.assertEqual(ctx.tune_windows(70_000, profile=prof)["claude-opus-5-6"], w["claude-opus-5-5"])  # one busy chat is no profile
        prof["claude-opus-5-6"]["g"] = [9000.0] * 400
        self.assertGreater(ctx.tune_windows(70_000, profile=prof)["claude-opus-5-6"], w["claude-opus-5-5"])  # own growth counts
        self.assertIn("claude-opus-6", ctx.tune_windows(70_000, profile={**prof, "claude-opus-6": {"g": [1.0], "R": [], "P": []}}))

    def test_profile_counts_the_lists_that_return_on_the_second_call(self):
        folder = Path(self.tmp.name) / "tune" / "proj"
        folder.mkdir(parents=True)
        (folder / "s.jsonl").write_text("{}\n")
        call = lambda ts, cr, cw, after=False: {"ts": ts, "cr": cr, "cw": cw, "inp": 0, "model": "claude-opus-5-6",
                                                "after_compact": after}
        calls = [call(0, 40_000, 18_000, True), call(9, 58_000, 40_000), call(20, 98_000, 2_000)]
        with unittest.mock.patch.object(ctx, "TUNE_PROJECTS", folder.parent), \
                unittest.mock.patch.object(ctx, "main_calls", lambda f: calls):
            p = ctx.usage_profile()["claude-opus-5-6"]
        self.assertEqual((p["P"], p["R"], p["g"]), ([98_000], [58_000], [2_000]))

    def test_model_windows(self):
        for m in ("claude-opus-5-6", "claude-sonnet-5", "claude-opus-4-8", "claude-haiku-5-5", "claude-opus-6"):
            self.assertEqual(ctx.model_window(m), 1_000_000, m)
        for m in ("claude-haiku-4-5-20251001", "claude-opus-4-6", "claude-sonnet-4-6", "", None):
            self.assertEqual(ctx.model_window(m), 200_000, m)

    def test_health(self):
        self.quiet(ctx.cmd_global, ["on"])
        h = ctx.health(self.plain, None)
        self.assertEqual(h["mode"], "global")
        self.assertTrue(all(c["ok"] for c in h["checks"]), h["checks"])
        self.assertEqual(ctx.health(self.proj, None)["mode"], "project")



class CodeMap(unittest.TestCase):
    """outline / where / uses / map over a small mixed-language project."""

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.root = Path(self.tmp.name).resolve() / "proj"
        (self.root / ".ctx").mkdir(parents=True)
        (self.root / ".ctx" / "INDEX.md").write_text("")
        (self.root / "node_modules").mkdir()
        (self.root / "node_modules" / "x.js").write_text("function vendored() {}\n")
        (self.root / "app.py").write_text("import os\n\nclass Cart:\n    def total(self):\n        return 1\n\n\n"
                                          "def checkout(c):\n    return c.total()\n")
        (self.root / "ui.ts").write_text("import { a } from './a'\nexport function render(x: number) {\n  return x\n}\n"
                                         "export const paint = (y) => render(y)\n")
        (self.root / "bad.py").write_text("def broken(:\n")
        self.env = os.environ.get("CLAUDE_PROJECT_DIR")
        os.environ["CLAUDE_PROJECT_DIR"] = str(self.root)

    def tearDown(self):
        if self.env is None:
            os.environ.pop("CLAUDE_PROJECT_DIR", None)
        else:
            os.environ["CLAUDE_PROJECT_DIR"] = self.env
        self.tmp.cleanup()

    def out(self, fn, *args):
        """Run a command and return (code, stdout)."""
        import contextlib
        import io
        buf = io.StringIO()
        with contextlib.redirect_stdout(buf):
            code = fn(list(args))
        return code, buf.getvalue()

    def test_index_and_queries(self):
        _, files = ctx.code_index()
        self.assertEqual(set(files), {"app.py", "ui.ts", "bad.py"})                  # vendored folder skipped
        self.assertIn("4-5 method Cart.total", self.out(ctx.cmd_outline, str(self.root / "app.py"))[1])
        self.assertIn("ui.ts:2-4 func render", self.out(ctx.cmd_where, "render")[1])
        self.assertIn("app.py:4-5", self.out(ctx.cmd_where, "total")[1])               # Class.method by short name
        uses = self.out(ctx.cmd_uses, "render")[1]
        self.assertIn("ui.ts:5 [paint]", uses)
        self.assertNotIn("ui.ts:2", uses)                                              # definition left out
        self.assertIn("app.py:9 [checkout]", self.out(ctx.cmd_uses, "Cart.total")[1])
        self.assertIn("ui.ts (5): render, paint", self.out(ctx.cmd_map)[1])
        self.assertEqual(self.out(ctx.cmd_where, "nothing_here")[0], 1)

    def test_incremental_refresh(self):
        ctx.code_index()
        (self.root / "app.py").write_text("def fresh():\n    pass\n")
        os.utime(self.root / "app.py", (1, 1))
        _, files = ctx.code_index()
        self.assertEqual([s[0] for s in files["app.py"]["syms"]], ["fresh"])
        (self.root / "ui.ts").unlink()
        self.assertNotIn("ui.ts", ctx.code_index()[1])

    def test_brace_languages(self):
        (self.root / "store.ts").write_text(
            "/* class Fake { } */\nexport class Store<T> {\n  items: T[] = []\n  constructor(a: number) {\n    this.a = a\n  }\n"
            "  async load(id: string): Promise<T> {\n    if (id) { return x }\n    return \"}\"\n  }\n}\n"
            "export const paint = async (y: number): Promise<void> => {\n  y\n}\nexport type Id = string;\n")
        (self.root / "m.go").write_text("package m\ntype Srv struct {\n  a int\n}\nfunc (s *Srv) Run() error {\n"
                                        "  if true {\n    return nil\n  }\n  return nil\n}\n")
        _, files = ctx.code_index()
        got = {s[0]: (s[2], s[3]) for s in files["store.ts"]["syms"]}
        self.assertEqual(got, {"Store": (2, 11), "Store.constructor": (4, 6), "Store.load": (7, 10),
                               "paint": (12, 14), "Id": (15, 15)})           # comment class ignored, "}" in a string ignored
        self.assertEqual([(s[0], s[2], s[3]) for s in files["m.go"]["syms"]], [("Srv", 2, 4), ("Srv.Run", 5, 10)])
        self.assertIn("store.ts:7-10 method Store.load", self.out(ctx.cmd_where, "load")[1])

    def test_git_listing_honours_gitignore(self):
        import subprocess
        if subprocess.run(["git", "init", "-q", str(self.root)], capture_output=True).returncode:
            self.skipTest("no git")
        (self.root / ".gitignore").write_text("gen/\n")
        (self.root / "gen").mkdir()
        (self.root / "gen" / "out.js").write_text("function generated() {}\n")
        files = ctx.code_index()[1]
        self.assertNotIn("gen/out.js", files)
        self.assertIn("app.py", files)                                              # untracked but not ignored

    def test_guard_suggests_outline_for_code_only(self):
        (self.root / "big.py").write_text("x = 1\n" * (ctx.GUARD_LINES + 50))
        (self.root / "big.log").write_text("x\n" * (ctx.GUARD_LINES + 50))
        import contextlib
        import io
        for name, want in (("big.py", True), ("big.log", False)):
            buf = io.StringIO()
            data = json.dumps({"tool_name": "Read", "tool_input": {"file_path": str(self.root / name)}, "cwd": str(self.root)})
            with contextlib.redirect_stdout(buf), unittest.mock.patch("sys.stdin", io.StringIO(data)):
                ctx.hook_guard([])
            self.assertIn("deny", buf.getvalue())
            self.assertEqual("ctx.py show" in buf.getvalue(), want)

    def test_guard_inlines_outline(self):
        (self.root / "big.py").write_text("def first():\n    pass\n" + "x = 1\n" * (ctx.GUARD_LINES + 50) + "def last():\n    pass\n")
        import contextlib
        import io
        buf = io.StringIO()
        data = json.dumps({"tool_name": "Read", "tool_input": {"file_path": str(self.root / "big.py")}, "cwd": str(self.root)})
        with contextlib.redirect_stdout(buf), unittest.mock.patch("sys.stdin", io.StringIO(data)):
            ctx.hook_guard([])
        self.assertIn("1-2 first", buf.getvalue())
        self.assertIn(f"{ctx.GUARD_LINES + 53}-{ctx.GUARD_LINES + 54} last", buf.getvalue())
        with unittest.mock.patch.dict(os.environ, {"CTX_GUARD_OUTLINE": "off"}), contextlib.redirect_stdout(io.StringIO()) as b2, \
                unittest.mock.patch("sys.stdin", io.StringIO(data)):
            ctx.hook_guard([])
        self.assertNotIn("first", b2.getvalue())

    def test_show(self):
        code, out = self.out(ctx.cmd_show, "total")
        self.assertEqual(code, 0)
        self.assertIn("app.py:4-5 method Cart.total", out)
        self.assertIn("    5\t        return 1", out)
        self.assertNotIn("checkout", out)
        self.assertEqual(self.out(ctx.cmd_show, "nope")[0], 1)

if __name__ == "__main__":
    unittest.main()


class NewChatHintTest(unittest.TestCase):
    """new_chat_hint: suggest a fresh chat only once the context is far above a fresh chat's size."""

    def _tp(self, sizes):
        d = Path(tempfile.mkdtemp())
        tp = d / "s.jsonl"
        rows = [{"type": "user", "message": {"role": "user", "content": "next task"}} if s == "P" else
                {"type": "assistant", "message": {"id": f"m{i}", "model": "claude-opus-5-5",
                 "usage": {"input_tokens": 0, "cache_read_input_tokens": s, "cache_creation_input_tokens": 0, "output_tokens": 1}}}
                for i, s in enumerate(sizes)]
        tp.write_text("\n".join(json.dumps(r) for r in rows) + "\n")
        return tp

    def test_small_chat_keeps_going(self):
        self.assertEqual(ctx.new_chat_hint(self._tp([70000, 90000]))["pct"], 0)

    def test_short_tasks_keep_going(self):
        # warm cache: 2 requests re-reading +105K cost less than a fresh chat's start-up write
        self.assertEqual(ctx.new_chat_hint(self._tp(["P", 70000, 120000, "P", 175000, 260000]))["pct"], 0)

    def test_big_chat_long_tasks_suggest_new(self):
        sizes = ["P", 70000] + [80000 + i * 1000 for i in range(29)] + ["P", 400000, 410000]
        self.assertGreater(ctx.new_chat_hint(self._tp(sizes))["pct"], 50)

    def test_moderate_carry_cut_pays(self):
        # in-chat cut writes only a ~5K digest: +40K carried over 15-request tasks already pays back
        sizes = ["P", 70000] + [70000 + i * 2500 for i in range(15)] + ["P", 110000]
        self.assertGreater(ctx.new_chat_hint(self._tp(sizes))["pct"], 10)

    def test_first_task_never_suggests_new(self):
        # reads inside the first task grow the context, but a new chat would need them too
        self.assertEqual(ctx.new_chat_hint(self._tp(["P", 70000, 175000, 260000]))["pct"], 0)

    def test_no_transcript(self):
        self.assertEqual(ctx.new_chat_hint(None)["pct"], 0)


class SessionNote(unittest.TestCase):
    """Stop hook keeps one note + one index line per session."""

    def test_one_line_per_session(self):
        import io
        d = Path(tempfile.mkdtemp()).resolve()
        (d / ".ctx" / "archive").mkdir(parents=True)
        (d / ".ctx" / "INDEX.md").write_text("- N001 · old · x · y\n")
        tp = d / "abc123def.jsonl"
        rows = [user("add login"), asst(tool("t1", "Edit", file_path=str(d / "auth.py"))),
                asst({"type": "text", "text": "done"}), user("now tests")]
        tp.write_text("\n".join(json.dumps(r) for r in rows) + "\n")
        inp = json.dumps({"transcript_path": str(tp), "cwd": str(d)})
        with unittest.mock.patch.object(ctx, "resolve_root", return_value=d):
            for _ in range(2):
                with unittest.mock.patch("sys.stdin", io.StringIO(inp)):
                    self.assertEqual(ctx.hook_stop([]), 0)
        idx = (d / ".ctx" / "INDEX.md").read_text()
        self.assertEqual(idx.count("- Sabc123 ·"), 1)
        self.assertIn("N001", idx)
        note = (d / ".ctx" / "archive" / "Sabc123-session.md").read_text()
        self.assertIn("auth.py", note)
        self.assertIn("now tests", note)
