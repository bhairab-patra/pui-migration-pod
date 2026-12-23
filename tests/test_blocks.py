import json
import tempfile
import unittest
from pathlib import Path

from pod import phases
from pod.agents import blocks

HTML = """<section class="hero">
  <h1>Shop</h1>
  <div class="cats">
    <a class="cat" *ngFor="let c of cats" [routerLink]="['/products']" [queryParams]="{category: c.name}" [style.--c]="c.color">
      <pui-lib-icon></pui-lib-icon><span>{{ c.name }}</span>
    </a>
  </div>
  @for (p of promos; track p.id) {
    <div class="promo"><span>{{ p.title }}</span></div>
  }
  <div class="row"><div class="col-6">layout only</div></div>
  <p class="note">plain</p>
</section>
"""
CSS = """.hero { background: #eee; }
.cat { display: flex; border: 1px solid #ccc; border-radius: 12px; padding: 12px; }
.promo { box-shadow: 0 1px 3px #0003; }
.row { display: flex; } .col-6 { width: 50%; }
"""


def app(extra=None) -> Path:
    d = Path(tempfile.mkdtemp())
    (d / "src" / "app").mkdir(parents=True)
    (d / "src" / "app" / "home.html").write_text(HTML, encoding="utf-8")
    (d / "src" / "app" / "home.css").write_text(CSS, encoding="utf-8")
    if extra is not None:
        (d / "pod-migration.json").write_text(json.dumps(extra), encoding="utf-8")
    return d


class Blocks(unittest.TestCase):
    def test_a_styled_repeated_or_clickable_block_is_found_without_any_name(self):
        found = blocks.find(app(), set())
        by_class = {b["class"]: b for b in found}
        self.assertEqual(sorted(by_class), ["cat", "promo"], "tiles and @for rows: yes; the hero, layout and plain text: no")
        self.assertIn("routerLink".lower(), by_class["cat"]["snippet"].lower().replace("[routerlink]", "routerlink"))
        self.assertIn("border", by_class["cat"]["css"]["cat"])
        self.assertTrue(all(b["element"] == "custom-block" and phases.of(b["element"]) == phases.COMPONENTS for b in found))

    def test_what_the_standard_scan_already_counts_is_left_to_it(self):
        self.assertEqual(blocks.find(app(), {("src/app/home.html", 4)}) and [b["class"] for b in blocks.find(app(), {("src/app/home.html", 4)})], ["promo"])

    def test_the_hint_file_keeps_or_forces_a_block(self):
        kept = blocks.find(app({"blocks": [{"match": "a.cat", "keep": True}]}), set())
        self.assertEqual([b["class"] for b in kept], ["promo"])
        forced = blocks.find(app({"blocks": [{"match": ".note", "as": "card"}]}), set())
        note = next(b for b in forced if b["class"] == "note")
        self.assertIn("card", note["replacement"])

    def test_the_agent_is_told_what_each_block_is(self):
        text = blocks.describe(blocks.find(app(), set()))
        self.assertIn("styled like a component: .cat", text)
        self.assertIn("border-radius", text)
        self.assertIn("routerLink", text)

    def test_a_template_written_inside_the_typescript_is_read_too(self):
        d = Path(tempfile.mkdtemp())
        (d / "src").mkdir()
        (d / "src" / "home.ts").write_text(
            "@Component({selector: 'x', template: `\n<a class=\"cat\" *ngFor=\"let c of cats\" href=\"/p\">{{c}}</a>`,\n"
            "  styles: `.cat { border: 1px solid red; }`})\nexport class X {}\n", encoding="utf-8")
        found = blocks.find(d, set())
        self.assertEqual([(b["file"], b["line"], b["class"]) for b in found], [("src/home.ts", 2, "cat")])
        self.assertIn("styled like a component", " ".join(found[0]["why"]), "the styles: string is read, not only an array")


if __name__ == "__main__":
    unittest.main()
