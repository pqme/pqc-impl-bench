"""Every recipe is a (toml, md) pair, and the doc covers each override."""
from __future__ import annotations

from pathlib import Path
import tomllib
import unittest

RECIPES = Path(__file__).resolve().parents[1] / "recipes"


class RecipeDocPairingTests(unittest.TestCase):
    def recipes(self) -> list[Path]:
        return sorted(RECIPES.rglob("*.toml"))

    def test_every_recipe_has_a_doc_beside_it(self) -> None:
        for toml in self.recipes():
            with self.subTest(recipe=toml.name):
                self.assertTrue(
                    toml.with_suffix(".md").exists(),
                    f"{toml.relative_to(RECIPES)} has no sibling .md",
                )

    def test_every_doc_has_a_recipe_beside_it(self) -> None:
        for doc in sorted(RECIPES.rglob("*.md")):
            if doc.name == "README.md":
                continue
            with self.subTest(doc=doc.name):
                self.assertTrue(
                    doc.with_suffix(".toml").exists(),
                    f"{doc.relative_to(RECIPES)} documents no recipe",
                )

    def test_each_doc_covers_every_override_its_recipe_declares(self) -> None:
        for toml in self.recipes():
            overrides = tomllib.loads(toml.read_text(encoding="utf-8")).get("instances", {})
            if not overrides:
                continue
            doc = toml.with_suffix(".md").read_text(encoding="utf-8")
            for instance_id in overrides:
                with self.subTest(recipe=toml.name, instance_id=instance_id):
                    self.assertIn(
                        instance_id,
                        doc,
                        f"{toml.with_suffix('.md').relative_to(RECIPES)} does not "
                        f"mention {instance_id}",
                    )

    def test_toml_files_carry_values_not_prose(self) -> None:
        """At most one comment line: the pointer at the top."""
        for toml in self.recipes():
            text = toml.read_text(encoding="utf-8")
            # Comment lines inside a multi-line value are shell, not TOML comments.
            spans = []
            for quote in ("'''", '"""'):
                start = 0
                while (open_at := text.find(quote, start)) != -1:
                    close_at = text.find(quote, open_at + 3)
                    if close_at == -1:
                        break
                    spans.append((open_at, close_at))
                    start = close_at + 3
            offset = 0
            comments = 0
            for line in text.splitlines(keepends=True):
                stripped = line.lstrip()
                if stripped.startswith("#") and not any(a < offset < b for a, b in spans):
                    comments += 1
                offset += len(line)
            with self.subTest(recipe=toml.name):
                self.assertLessEqual(
                    comments,
                    1,
                    f"{toml.relative_to(RECIPES)} has {comments} comment lines; "
                    "rationale belongs in its .md",
                )


if __name__ == "__main__":
    unittest.main()
