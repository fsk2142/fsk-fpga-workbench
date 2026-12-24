from pathlib import Path
import json
import unittest


ROOT = Path(__file__).resolve().parents[1]


class DeepSeekBundleTest(unittest.TestCase):
    def test_git_repository_has_a_self_contained_native_bundle(self):
        manifest = json.loads((ROOT / "plugin.json").read_text(encoding="utf-8"))
        package = json.loads((ROOT / "package.json").read_text(encoding="utf-8"))
        for field in ("name", "version"):
            self.assertEqual(package[field], manifest[field])

        patch = package["dsh"]["bundle"]["patch"]
        self.assertEqual(package["exports"][patch], patch)
        self.assertIn(patch.removeprefix("./"), package["files"])
        self.assertIn("skills", package["files"])
        self.assertEqual(package["icon"], manifest["logo"])
        self.assertIn(package["icon"], package["files"])
        self.assertEqual(package["exports"]["./icon"], "./" + package["icon"])
        self.assertTrue((ROOT / patch).is_file())
        self.assertTrue((ROOT / package["icon"]).is_file())
        self.assertLessEqual((ROOT / package["icon"]).stat().st_size, 256 * 1024)
        self.assertEqual(len(list((ROOT / "skills").glob("*/SKILL.md"))), 5)
        self.assertNotIn("scripts", package)
        self.assertEqual(package["engines"]["dsh"], ">=0.1.7-rc.1 <0.5.0-0")


if __name__ == "__main__":
    unittest.main()
