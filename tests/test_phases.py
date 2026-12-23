import os
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from pod import phases
from pod.agents import llm, setup


class Phases(unittest.TestCase):
    def test_forms_then_components_then_tables_and_dialogs(self):
        for element in ("button", "mat-button", "input:text", "textarea", "mat-select", "mat-checkbox", "mat-radio-group",
                        "mat-datepicker", "p-dropdown", "mat-slide-toggle", "mat-autocomplete"):
            self.assertEqual(phases.of(element), phases.FORMS, element)
        for element in ("mat-card", "mat-tab-group", "mat-menu", "mat-chip", "matTooltip", "mat-spinner", "mat-paginator", "mat-toolbar"):
            self.assertEqual(phases.of(element), phases.COMPONENTS, element)
        for element in ("mat-table", "table", "mat-dialog", "class:modal", "ag-grid-angular", "ngb-modal"):
            self.assertEqual(phases.of(element), phases.DATA, element)


class LightModel(unittest.TestCase):
    def test_routine_work_uses_the_light_model_and_the_rest_the_main_one(self):
        with mock.patch.dict(os.environ, {"LLM_PROVIDER": "anthropic", "POD_MODEL": "main-x"}, clear=False):
            os.environ.pop("POD_MODEL_LIGHT", None)
            self.assertEqual(llm.model(), "main-x")
            self.assertEqual(llm.model(True), "claude-sonnet-5-5")
            os.environ["POD_MODEL_LIGHT"] = "small-y"
            self.assertEqual(llm.model(True), "small-y")


class Library(unittest.TestCase):
    def test_the_bundled_copy_is_used_only_when_asked_for(self):
        app = Path(tempfile.mkdtemp())
        calls = []

        def fake(app_, package, *a, **k):
            calls.append(package)
            if package.startswith("@solifi"):
                raise RuntimeError("npm error code E404\nnpm error 404 GET https://registry.npmjs.org/@solifi%2fplatform-ui-lib")
            return package

        env = {k: v for k, v in os.environ.items() if k != "POD_USE_BUNDLED_LIBRARY"}
        with mock.patch.dict(os.environ, env, clear=True), mock.patch.object(setup, "add_library", fake):
            with self.assertRaises(RuntimeError) as raised:
                setup.add_library_from_registry_first(app, "1.1.0", "vendor/x.tgz", app / "l.log")
            self.assertIn("Configure .npmrc with your GitLab personal access token", str(raised.exception))
            self.assertEqual(calls, ["@solifi/platform-ui-lib@1.1.0"])  # the tarball was never tried
            os.environ["POD_USE_BUNDLED_LIBRARY"] = "1"
            self.assertEqual(setup.add_library_from_registry_first(app, "1.1.0", "vendor/x.tgz", app / "l.log"), "vendor/x.tgz")


if __name__ == "__main__":
    unittest.main()
