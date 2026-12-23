"""Tracking of AI calls, and changing the model without breaking a migration. No network: the SDK client is replaced."""
import json
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
os.environ.setdefault("POD_HOME", tempfile.mkdtemp(prefix="pod-test-home-"))  # never the real runs folder

from pod import model_check, shell, store  # noqa: E402
from pod.agents import llm, models, parity, trace  # noqa: E402

ROOT = Path(__file__).resolve().parent.parent
CATALOG = json.loads((ROOT / "catalog" / "1.1.0.json").read_text(encoding="utf-8"))
SONNET = "global.anthropic.claude-sonnet-4-6"
BEDROCK = {"LLM_PROVIDER": "bedrock", "ANTHROPIC_MODEL": SONNET, "AWS_REGION": "us-west-2", "AWS_ACCESS_KEY_ID": "x",
           "AWS_SECRET_ACCESS_KEY": "x", "POD_MODEL_LIGHT": ""}
CLAUDE = {"LLM_PROVIDER": "anthropic", "ANTHROPIC_API_KEY": "x", "ANTHROPIC_MODEL": "", "POD_MODEL_LIGHT": ""}


class Refused400(Exception):
    status_code = 400


class Service:
    """Stands in for the Claude service: answers in turn, or refuses settings the model does not know."""

    def __init__(self, *answers, refuses=()):
        self.answers, self.refuses, self.requests = list(answers), refuses, []
        self.messages = SimpleNamespace(stream=self.stream)
        self.beta = SimpleNamespace(messages=SimpleNamespace(stream=self.stream))

    def stream(self, **request):
        self.requests.append(request)
        for setting, message in self.refuses:
            if setting(request):
                raise Refused400(message)
        answer = self.answers.pop(0)
        if isinstance(answer, Exception):
            raise answer
        text = answer if isinstance(answer, str) else json.dumps(answer)
        usage = SimpleNamespace(input_tokens=1000, output_tokens=200, cache_read_input_tokens=0, cache_creation_input_tokens=0)
        parsed = llm._parse(text)
        message = SimpleNamespace(content=[SimpleNamespace(type="text", text=text)], stop_reason="end_turn", usage=usage, parsed_output=parsed)
        stream = mock.MagicMock()
        stream.__enter__.return_value.get_final_message.return_value = message
        return stream


class Base(unittest.TestCase):
    env = BEDROCK

    def setUp(self):
        models._learned.clear()
        llm._no_light.clear()
        self.app = Path(tempfile.mkdtemp(prefix="pod-app-"))
        self.control = shell.Control()
        self.control.run_id = "r-" + self.id().rsplit(".", 1)[-1][:40]
        store.write_json(store.RUNS / self.control.run_id / "state.json", {"runId": self.control.run_id, "steps": {}})
        token = shell.CURRENT.set(self.control)
        self.addCleanup(lambda: shell.CURRENT.reset(token))
        env = mock.patch.dict(os.environ, self.env)
        env.start()
        self.addCleanup(env.stop)

    def file(self, name, text):
        (self.app / name).write_bytes(text if isinstance(text, bytes) else text.encode("utf-8"))

    def read(self, name):
        return (self.app / name).read_bytes().decode("utf-8")

    def serve(self, *answers, **options):
        import anthropic
        service = Service(*answers, **options)
        for name in ("Anthropic", "AnthropicBedrock"):
            patch = mock.patch.object(anthropic, name, return_value=service)
            patch.start()
            self.addCleanup(patch.stop)
        return service

    def calls(self):
        return trace.calls(self.control.run_id)


class Tracking(Base):
    def test_every_call_is_on_disk_with_prompt_answer_outcome_and_verdict(self):
        self.file("a.html", '<button>Go</button><p>password = "hunter2hunter2"</p>')
        self.serve({"changes": [{"path": "a.html", "find": "<button>Go</button>", "replace": "<pui-lib-button>Go</pui-lib-button>"}], "notes": []})
        trace.STEP.set("migrate-a")
        self.addCleanup(trace.STEP.set, None)
        llm.repair(self.app, ["a.html"], "boom in a.html", CATALOG)
        call, = self.calls()
        self.assertEqual((call["step"], call["model"], call["outcome"], call["effort"]), ("migrate-a", SONNET, "applied", "medium"))
        self.assertEqual(call["tokens"]["input"], 1000)
        self.assertEqual(call["prompts"], llm.PROMPTS, "which wording of the prompts this was")
        self.assertIsNone(call["cost"], "Bedrock prices are not known, so none is made up")
        prompt = trace.text(self.control.run_id, 1, "prompt")
        self.assertIn("boom in a.html", prompt)
        self.assertNotIn("hunter2", prompt)
        self.assertIn("pui-lib-button", trace.text(self.control.run_id, 1, "answer"))
        trace.verdict(self.control.run_id, "migrate-a", False, "NG8001")
        trace.verdict(self.control.run_id, "migrate-a", True)
        call, = self.calls()
        self.assertEqual((call["verdict"], call["why"]), ("failed", "NG8001"), "the first check after an answer is what counts")
        row, = trace.summary(self.control.run_id)["models"]
        self.assertEqual((row["calls"], row["used"], row["failed"], row["wasted"]), (1, 1, 1, 1))

    def test_a_failed_call_is_recorded_with_its_reason(self):
        self.file("a.html", "<p>x</p>")
        self.serve(ValueError("service is down"))
        with self.assertRaises(ValueError):
            llm.repair(self.app, ["a.html"], "x", CATALOG)
        self.assertEqual((self.calls()[0]["outcome"], self.calls()[0]["reason"]), ("failed", "service is down"))

    def test_the_texts_can_be_turned_off_and_a_price_can_be_given(self):
        self.file("a.html", "<p>x</p>")
        self.serve({"notes": []})
        with mock.patch.dict(os.environ, {"POD_AI_TRACE": "0", "POD_AI_PRICES": "claude-sonnet-4-6:3/15"}):
            llm.repair(self.app, ["a.html"], "x", CATALOG)
        self.assertIsNone(trace.text(self.control.run_id, 1, "prompt"))
        self.assertEqual(self.calls()[0]["cost"], round((1000 * 3 + 200 * 15) / 1e6, 4))
        self.assertEqual(self.calls()[0]["outcome"], "nothing to change")

    def test_stop_ends_an_answer_that_is_being_written(self):
        self.file("a.html", "<p>x</p>")
        service = self.serve({"notes": []})
        real = service.stream

        def stream(**request):
            out = real(**request)
            out.__enter__.return_value.__iter__.side_effect = lambda: iter([1, 2])
            self.control.cancelled = True
            return out
        service.messages.stream = stream
        with self.assertRaises(shell.Cancelled):
            llm.repair(self.app, ["a.html"], "x", CATALOG)
        self.assertEqual(self.calls()[0]["outcome"], "stopped")


class ChangingTheModel(Base):
    def test_names_are_understood_on_every_provider(self):
        for name, want in {SONNET: ("sonnet", 4, 6), "claude-opus-5-5": ("opus", 5, 5), "us.anthropic.claude-opus-4-1-20250805-v1:0": ("opus", 4, 1),
                           "anthropic.claude-sonnet-4-20250514-v1:0": ("sonnet", 4, 0), "claude-3-5-sonnet-20241022": ("sonnet", 3, 5),
                           "claude-haiku-4-5-20251001": ("haiku", 4, 5), "claude-opus-5": ("opus", 5, 0),
                           "arn:aws:bedrock:us-west-2:1:application-inference-profile/abc": None}.items():
            self.assertEqual(models.family(name), want, name)

    def test_each_model_gets_the_request_it_takes(self):
        def request(model, provider):
            return models.settings(model, provider, "low", 16000), models.features(model, provider)
        for model in (SONNET, "claude-opus-5-5", "claude-sonnet-5-5", "claude-haiku-5-5", "claude-something-new"):
            self.assertEqual(request(model, "bedrock")[0], {"thinking": {"type": "adaptive"}, "output_config": {"effort": "low"}}, model)
        for model in ("claude-haiku-4-5", "claude-sonnet-4-5"):
            self.assertEqual(request(model, "bedrock")[0], {"thinking": {"type": "enabled", "budget_tokens": 2000}}, model)
        self.assertTrue(request("claude-opus-5-5", "anthropic")[1]["fallback"])
        self.assertFalse(request("claude-opus-5-5", "bedrock")[1]["fallback"])
        self.assertFalse(request("claude-sonnet-4-6", "anthropic")[1]["fallback"])

    def test_a_setting_the_model_does_not_know_is_left_out_and_remembered(self):
        self.file("a.html", "<p>x</p>")
        service = self.serve({"notes": ["ok"]}, {"notes": ["ok"]}, refuses=[
            (lambda r: "output_config" in r, "output_config.effort: Extra inputs are not permitted"),
            (lambda r: r.get("thinking", {}).get("type") == "adaptive", "adaptive thinking is not supported on this model")])
        with mock.patch.dict(os.environ, {"ANTHROPIC_MODEL": "arn:aws:bedrock:x:application-inference-profile/abc"}):
            self.assertEqual(llm.repair(self.app, ["a.html"], "x", CATALOG), ["ok"])
            llm.repair(self.app, ["a.html"], "x", CATALOG)
        self.assertEqual(len(service.requests), 4, "two refusals the first time, none the second")
        self.assertEqual(service.requests[-1]["thinking"]["type"], "enabled")
        self.assertEqual(len(self.calls()), 2, "a refused shape is not counted as a call")

    def test_the_same_answer_gives_the_same_files_whatever_the_model_writes_around_it(self):
        answer = {"changes": [{"path": "a.html", "find": "<b>1</b>", "replace": "<i>1</i>"}], "notes": ["n"]}
        plain = json.dumps(answer)
        for text in (plain, f"Here you go:\n```json\n{plain}\n```\nDone {{ok}}", f"The template uses {{{{ x }}}}. {plain}", f'{{"plan": 1}}\n{plain}'):
            self.file("a.html", "<b>1</b>")
            self.serve(text)
            llm.repair(self.app, ["a.html"], "x", CATALOG)
            self.assertEqual(self.read("a.html"), "<i>1</i>", text)

    def test_a_model_that_is_not_available_says_so_clearly(self):
        self.file("a.html", "<p>x</p>")
        error = Refused400("The provided model identifier is invalid.")
        self.serve(error)
        with self.assertRaises(RuntimeError) as raised:
            llm.repair(self.app, ["a.html"], "x", CATALOG)
        self.assertIn(SONNET, str(raised.exception))
        self.assertIn("model-check", str(raised.exception))

    def test_a_missing_light_model_is_replaced_by_the_main_one_and_not_tried_again(self):
        self.file("a.html", "<p>x</p>")
        service = self.serve(Refused400("The provided model identifier is invalid."), {"notes": []}, {"notes": []})
        with mock.patch.dict(os.environ, {"POD_MODEL_LIGHT": "claude-tiny-9"}):
            for _ in range(2):
                llm._ask("t", self.app, ["a.html"], CATALOG, light=True)
        self.assertEqual([r["model"] for r in service.requests], ["claude-tiny-9", SONNET, SONNET])

    def test_a_dropped_connection_is_tried_once_more(self):
        import httpx
        self.file("a.html", "<p>x</p>")
        service = self.serve(httpx.RemoteProtocolError("peer closed connection"), {"notes": ["ok"]})
        self.assertEqual(llm.repair(self.app, ["a.html"], "x", CATALOG), ["ok"])
        self.assertEqual(len(service.requests), 2)

    def test_settings_in_env_file_reach_the_pod(self):
        home = Path(tempfile.mkdtemp())
        (home / "pod").mkdir()
        (home / "pod" / "__init__.py").write_text((ROOT / "pod" / "__init__.py").read_text(encoding="utf-8"), encoding="utf-8")
        (home / ".env").write_text("POD_MODEL=claude-opus-5-5   # the big one\nPOD_AI_TOKEN_BUDGET=5\n# POD_MODEL_LIGHT=x\nPOD_FAKE_BUILD=1\nPATHX=1\n", encoding="utf-8")
        env = {k: v for k, v in os.environ.items() if not k.startswith("POD_")}
        out = subprocess.run([sys.executable, "-c", "import os, pod; print({k: v for k, v in os.environ.items() if k.startswith(('POD_', 'PATHX'))})"],
                             cwd=home, env=env, capture_output=True, text=True).stdout
        self.assertEqual(eval(out), {"POD_MODEL": "claude-opus-5-5", "POD_AI_TOKEN_BUDGET": "5"})


class OnTheClaudeApi(Base):
    env = CLAUDE

    def test_the_request_of_a_current_and_of_an_older_model(self):
        self.file("a.html", "<p>x</p>")
        for model, beta in (("claude-opus-5-5", True), ("claude-sonnet-4-6", False)):
            service = self.serve({"notes": ["ok"]})
            with mock.patch.dict(os.environ, {"POD_MODEL": model}):
                self.assertEqual(llm.repair(self.app, ["a.html"], "x", CATALOG), ["ok"])
            self.assertEqual("fallbacks" in service.requests[0], beta, model)
            self.assertIs(service.requests[0]["output_format"], llm.Edits)
        self.assertGreater(self.calls()[0]["cost"], 0)


class Answers(Base):
    def test_a_snippet_with_other_indentation_still_fits(self):
        self.file("a.html", "<div>\r\n    <label\r\n      >Total: <b>{{ x }}</b></label>\r\n</div>\r\n")
        edits = llm.Edits(notes=[], changes=[llm.Change(path="a.html", find="  <label\n  >Total: <b>{{ x }}</b></label>", replace="  <p>{{ x }}</p>")])
        self.assertEqual(llm._apply(self.app, ["a.html"], edits), ["a.html"])
        self.assertEqual(self.read("a.html"), "<div>\r\n    <p>{{ x }}</p>\r\n</div>\r\n", "line endings and indentation stay")

    def test_a_snippet_that_occurs_twice_is_never_guessed(self):
        self.file("a.html", "<button>Save</button>\n<button>Save</button>")
        edits = llm.Edits(notes=[], changes=[llm.Change(path="a.html", find="<button>Save</button>", replace="x")])
        self.assertEqual(llm._apply(self.app, ["a.html"], edits), [])

    def test_only_the_changes_that_did_not_fit_are_asked_for_again(self):
        self.file("a.html", "<b>1</b><b>2</b><u>3</u><u>3</u>")
        service = self.serve({"changes": [{"path": "a.html", "find": "<b>1</b>", "replace": "<i>1</i>"},
                                          {"path": "a.html", "find": "<u>3</u>", "replace": "<i>3</i>"}], "notes": []},
                             {"changes": [{"path": "a.html", "find": "<b>2</b><u>3</u>", "replace": "<b>2</b><i>3</i>"}], "notes": []})
        llm.repair(self.app, ["a.html"], "x", CATALOG)
        self.assertEqual(self.read("a.html"), "<i>1</i><b>2</b><i>3</i><u>3</u>")
        self.assertEqual(len(service.requests), 2)
        second = service.requests[1]["messages"][0]["content"]
        self.assertLess(len(second[0]["text"]), 200, "the catalog is not needed to copy a snippet")
        self.assertEqual([c["outcome"] for c in self.calls()], ["applied", "applied"])

    def test_an_answer_that_leaves_code_out_is_refused(self):
        self.file("a.ts", "export class A { a() {} b() {} }")
        for text in ("export class A { a() {}\n // ... rest of the class\n}", "export class A {\n /* existing methods stay the same */ }"):
            edits = llm.Edits(notes=[], files=[llm.FileEdit(path="a.ts", content=text)])
            self.assertEqual(llm._apply(self.app, ["a.ts"], edits), [], text)
        self.file("b.ts", "// ... odd but already there\nconst a = [...b]; // spread the rest of it\n")
        edits = llm.Edits(notes=[], changes=[llm.Change(path="b.ts", find="const a", replace="const c")])
        self.assertEqual(llm._apply(self.app, ["b.ts"], edits), ["b.ts"])

    def test_a_whole_file_keeps_its_byte_order_mark_and_line_endings(self):
        self.file("a.html", b"\xef\xbb\xbf<p>1</p>\r\n<p>2</p>\r\n")
        llm._apply(self.app, ["a.html"], llm.Edits(notes=[], files=[llm.FileEdit(path="a.html", content="<p>1</p>\n<p>3</p>\n")]))
        self.assertEqual((self.app / "a.html").read_bytes(), b"\xef\xbb\xbf<p>1</p>\r\n<p>3</p>\r\n")

    def test_a_file_in_an_unknown_encoding_is_left_alone(self):
        self.file("a.html", "<p>café</p>".encode("utf-16"))
        self.file("b.html", "<p>x</p>")
        service = self.serve({"notes": []})
        llm.repair(self.app, ["a.html", "b.html"], "x", CATALOG)
        self.assertNotIn("a.html\">", str(service.requests[0]["messages"]))


class FewerTokens(Base):
    def test_only_the_rules_these_files_need_are_sent(self):
        self.file("a.html", "<button (click)='x()'>Go</button>")
        plain = llm._rules(self.app, ["a.html"], [{"element": "button"}])
        self.assertNotIn("mat-table", plain)
        self.assertNotIn("Bootstrap", plain)
        self.assertIn("Never invent an input", plain)
        self.file("b.html", "<table mat-table></table><div class='card'></div><mat-icon>x</mat-icon>")
        full = llm._rules(self.app, ["b.html"], [{"element": "mat-table"}, {"element": "mat-dialog"}])
        self.assertEqual(full, "".join(llm.RULES.values()), "and all of them, in order, when they are needed")

    def test_a_repair_gets_the_components_it_is_about_with_their_types(self):
        self.file("a.html", '<pui-lib-data-table [columns]="c"></pui-lib-data-table>')
        self.assertEqual(llm._library_in(self.app, ["a.html"], "", CATALOG), ["pui-lib-data-table"])
        self.assertIsNone(llm._library_in(self.app, ["a.html"], "<pui-lib-grid> is not known", CATALOG), "a real one has to be found: whole catalog")
        head = llm._shapes(CATALOG, llm._compact(CATALOG, ["pui-lib-data-table"]), ["pui-lib-data-table"])
        self.assertIn("<types>", head)

    def test_an_invented_element_is_seen_before_a_build(self):
        self.file("a.html", "<pui-lib-superbutton></pui-lib-superbutton><pui-lib-button></pui-lib-button>")
        self.assertEqual(llm.invented(self.app, ["a.html"], CATALOG), ["pui-lib-superbutton"])


class Parity(unittest.TestCase):
    def test_removing_the_icon_font_from_index_html_is_not_lost_navigation(self):
        before = '<html><head><link href="https://fonts.googleapis.com/icon?family=Material+Icons" rel="stylesheet"></head><body><a href="/help">Help</a></body></html>'
        def compare(after):
            return parity.compare(["src/index.html"], {"src/index.html": before}.get, {"src/index.html": after}.get, CATALOG)
        self.assertTrue(compare(before.replace(before[before.index("<link"):before.index("</head>")], ""))["ok"])
        self.assertFalse(compare(before.replace('<a href="/help">Help</a>', ""))["ok"], "a real link still counts")

    def test_a_table_with_a_totals_row_is_right_to_stay(self):
        app = Path(tempfile.mkdtemp())
        for key in ("keep", "table"):
            for kind, text in model_check.CASES[key][1].items():
                (app / f"{key}.{kind}").write_text(text, encoding="utf-8")
        self.assertTrue(parity.must_stay(app, ["keep.html", "keep.ts"], CATALOG, "table"))
        self.assertEqual(parity.must_stay(app, ["table.html", "table.ts"], CATALOG, "table"), [])


class ModelCheck(Base):
    GOOD = {"changes": [
        {"path": "src/app/form.html", "find": '<input id="name" type="text"', "replace": '<pui-lib-input id="name"'}], "notes": []}

    def test_answers_are_judged_like_a_real_migration(self):
        before = {f"src/app/form.{k}": v for k, v in model_check.CASES["form"][1].items()}
        for path, text in before.items():
            (self.app / path).parent.mkdir(parents=True, exist_ok=True)
            self.file(path, text)
        self.assertIn("nothing was changed", model_check.judge(self.app, before, ["button"], False, CATALOG))
        self.file("src/app/form.html", '<pui-lib-button [colour]="1" (buttonClick)="save()" [class.a]="b"></pui-lib-button><pui-lib-made-up></pui-lib-made-up>')
        problems = "\n".join(model_check.judge(self.app, before, [], False, CATALOG))
        for text in ("colour on <pui-lib-button>", "<pui-lib-made-up> is not in the library", "lost: clearAll()"):
            self.assertIn(text, problems)
        self.assertNotIn("class.a", problems)

    def test_a_run_reports_every_case_and_keeps_the_history(self):
        self.serve(*[{"notes": []}] * 12)
        with mock.patch.object(model_check.indexer, "latest", lambda: CATALOG):
            result = model_check.run()
        self.assertEqual({c["case"]: c["ok"] for c in result["cases"]}, {
            "Form with validation": False, "Tiles built by hand": True, "Table with sorting and an action": False,
            "Table that must stay (totals row)": True}, result["cases"])
        self.assertEqual(result["model"], SONNET)
        self.assertEqual(result["calls"], 4)
        self.assertEqual(store.read_json(model_check.HISTORY)[-1]["run"], result["run"])


if __name__ == "__main__":
    unittest.main()
