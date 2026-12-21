"""The packages step: old UI packages, styles and fonts go when nothing uses them; anything still used stays."""
import json
import os
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

PROJECT = Path(__file__).resolve().parent.parent
os.environ.setdefault("POD_HOME", tempfile.mkdtemp(prefix="pod-packages-"))
sys.path.insert(0, str(PROJECT))

from pod.agents import packages  # noqa: E402

ANGULAR = {"projects": {"app": {"architect": {"build": {"options": {"styles": [
    "node_modules/@angular/material/prebuilt-themes/indigo-pink.css", "src/styles.scss", "node_modules/@solifi/platform-ui-lib/styles.css"]}}}}}}


def make(markup="<pui-lib-button>Save</pui-lib-button>", code="export class A {}", styles="@use '@angular/material' as mat;\nbody { margin: 0; }\n"):
    app = Path(tempfile.mkdtemp(prefix="pod-app-"))
    (app / "src/app").mkdir(parents=True)
    (app / "package.json").write_text(json.dumps({"dependencies": {"@angular/core": "^20", "@angular/material": "^20", "@angular/cdk": "^20",
                                                                     "material-icons": "^1"}}), encoding="utf-8")
    (app / "angular.json").write_text(json.dumps(ANGULAR), encoding="utf-8")
    (app / "src/index.html").write_text('<head><link href="https://fonts.googleapis.com/icon?family=Material+Icons" rel="stylesheet">\n<title>x</title></head>', encoding="utf-8")
    (app / "src/styles.scss").write_text(styles, encoding="utf-8")
    (app / "src/app/a.component.html").write_text(markup, encoding="utf-8")
    (app / "src/app/a.component.ts").write_text(code, encoding="utf-8")
    return app


class Packages(unittest.TestCase):
    def run_step(self, app):
        with mock.patch.dict(os.environ, {"POD_FAKE_BUILD": "1"}):
            return packages.run(app, app / "p.log")

    def test_everything_unused_goes(self):
        app = make()
        result = self.run_step(app)
        self.assertEqual(sorted(result["replaced"]), ["@angular/cdk", "@angular/material", "material-icons"])
        deps = json.loads((app / "package.json").read_text())["dependencies"]
        self.assertEqual(list(deps), ["@angular/core"])
        self.assertNotIn("indigo-pink", (app / "angular.json").read_text())
        self.assertIn("platform-ui-lib", (app / "angular.json").read_text())      # the library's styles stay
        self.assertNotIn("@angular/material", (app / "src/styles.scss").read_text())
        self.assertIn("margin: 0", (app / "src/styles.scss").read_text())          # other style rules stay
        self.assertNotIn("Material+Icons", (app / "src/index.html").read_text())
        self.assertIn("<title>x</title>", (app / "src/index.html").read_text())

    def test_a_package_still_used_is_kept_with_the_reason(self):
        app = make(markup='<mat-form-field><input matInput></mat-form-field>',
                   code="import { MatInputModule } from '@angular/material/input';\nexport class A {}")
        result = self.run_step(app)
        self.assertNotIn("@angular/material", result["replaced"])
        self.assertNotIn("@angular/cdk", result["replaced"])  # material needs it
        self.assertTrue(any("@angular/material" in k["reason"] and k["file"].startswith("src/app/a.component") for k in result["skipped"]))
        self.assertIn("@angular/material", (app / "package.json").read_text())
        self.assertIn("indigo-pink", (app / "angular.json").read_text())           # its theme stays too
        self.assertNotIn("Material+Icons", (app / "src/index.html").read_text())      # no icon is drawn: the font goes anyway

    def test_the_icon_font_stays_while_an_icon_is_drawn(self):
        app = make(markup="<mat-icon>home</mat-icon>")
        self.run_step(app)
        self.assertIn("Material+Icons", (app / "src/index.html").read_text())

    def test_theme_code_in_the_styles_counts_as_use(self):
        app = make(styles="@use '@angular/material' as mat;\nhtml { @include mat.core(); }\n")
        result = self.run_step(app)
        self.assertNotIn("@angular/material", result["replaced"])

    def test_cdk_stays_when_its_features_are_used(self):
        app = make(code="import { DragDropModule } from '@angular/cdk/drag-drop';\nexport class A {}")
        result = self.run_step(app)
        self.assertIn("@angular/material", result["replaced"])
        self.assertNotIn("@angular/cdk", result["replaced"])

    def test_an_app_without_legacy_packages_has_nothing_to_do(self):
        app = make()
        (app / "package.json").write_text('{"dependencies": {"@angular/core": "^20"}}', encoding="utf-8")
        self.assertEqual(packages.installed(app), [])


if __name__ == "__main__":
    unittest.main()
