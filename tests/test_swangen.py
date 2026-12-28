"""swangen tests. Set SWAN_REPO to the folder holding the SWAN test-case
tarballs (or their extracted case folders) to run the byte-exact checks."""
import copy
import os
import pathlib
import tempfile
import unittest

import yaml

from swangen import generate, SpecError
from swangen.compare import same_commands

from swanagent.paths import SPEC_DIR as SPECS


def _repo():
    root = pathlib.Path(os.environ.get("SWAN_REPO", "/nonexistent"))
    if any(root.glob("*.tar.gz")):
        from swancheck.cli import extract_reference
        return extract_reference(root, pathlib.Path(tempfile.mkdtemp(prefix="swanref_")))
    return root


REPO = _repo()
CASES = {"a11refr": "refrac/refrac/a11refr.swn",
         **{f"a21sho0{n}": f"shoal/shoal/a21sho0{n}.swn" for n in range(1, 5)},
         "a33curs": "slancur/slancur/a33curs.swn",
         **{f"f31har0{n}": f"haringvliet/haringvliet/f31har0{n}.swn" for n in range(1, 5)},
         "f32har01": "f32harin/f32harin/f32har01.swn"}


def load(name):
    return yaml.safe_load((SPECS / f"{name}.yaml").read_text())


class TestBench(unittest.TestCase):
    def test_triad_methods(self):
        spec = load("f31har01")
        self.assertIn("TRIADS", generate(spec)[0].splitlines())
        spec.pop("layout")
        self.assertIn("TRIAD", generate(spec)[0].splitlines())
        for method in ("LtA", "dcta"):
            spec["physics"]["triad"] = {"method": method}
            self.assertIn(f"TRIAD {method.upper()}", generate(spec)[0].splitlines())
        for bad in ({"method": "unknown"}, {"method": "lta", "trfac": 1}, {}):
            with self.subTest(bad=bad), self.assertRaises(SpecError):
                spec["physics"]["triad"] = bad
                generate(spec)

    def test_byte_exact(self):
        for name, ref in CASES.items():
            path = REPO / ref
            if not path.exists():
                self.skipTest(f"{path} not extracted")
            with self.subTest(name):
                self.assertEqual(generate(load(name))[0], path.read_text())

    def test_layout_is_cosmetic(self):
        for name in CASES:
            spec = load(name)
            plain = {k: v for k, v in spec.items() if k != "layout"}
            # inputs_order moves READINP lines; keep it so line order matches
            if "inputs_order" in spec.get("layout", {}):
                plain["layout"] = {"inputs_order": spec["layout"]["inputs_order"]}
            for o in plain["outputs"]:
                o.pop("layout", None)
            self.assertTrue(same_commands(generate(spec)[0], generate(plain)[0]), name)

    def test_spec_key_order_does_not_change_command_order(self):
        spec = load("a21sho01")
        rev = dict(reversed(list(spec.items())))
        self.assertEqual(generate(spec)[0], generate(rev)[0])


class TestValidation(unittest.TestCase):
    def bad(self, mutate, msg):
        spec = load("a21sho01")
        mutate(spec)
        with self.assertRaisesRegex(SpecError, msg):
            generate(spec)

    def test_yaml_off_trap(self):
        self.bad(lambda s: s["physics"].update({False: ["quadrupl"]}), "physics keys")

    def test_unknown_quantity(self):
        self.bad(lambda s: s["outputs"][0]["requests"][0]["table"]["quantities"].append("HSX"),
                 "quantity")

    def test_long_filename(self):
        self.bad(lambda s: s["inputs"][0]["read"].update(file="x" * 37), "36")

    def test_project_nr_length(self):
        self.bad(lambda s: s["project"].update(nr="A2100"), "4 characters")

    def test_unstructured_needs_readgrid(self):
        self.bad(lambda s: s.update(grid={"type": "unstructured", "spectrum": s["grid"]["spectrum"]}),
                 "READGRID")

    def test_numeric_side_needs_unstructured(self):
        self.bad(lambda s: s["boundary"]["conditions"][0].update(side=1), "unstructured")

    def test_bad_keyword_spelling(self):
        self.bad(lambda s: s.update(layout={"keywords": {"BOUND": "BO"}}), "valid spelling")

    def test_bottom_required(self):
        self.bad(lambda s: s.update(inputs=[]), "bottom")

    def test_drag_option(self):
        self.bad(lambda s: s["physics"].update(gen={"generation": 3, "drag": "xx"}), "drag")

    def test_number_strings_checked(self):
        self.bad(lambda s: s.update(set={"level": "0.3o"}), "number")

    def test_integer_counts(self):
        self.bad(lambda s: s["grid"].update(cells=[20.5, 100]), "integer")


if __name__ == "__main__":
    unittest.main()
