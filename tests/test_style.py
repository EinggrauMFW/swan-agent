"""Tests for the shared figure style system (src/swanagent/style.py)."""
from __future__ import annotations

import json
import re
from pathlib import Path

import pytest
import yaml

from swanagent import style

ROOT = Path(__file__).resolve().parents[1]
BUILTIN_NAMES = ("swan", "journal", "report", "slides", "mono", "forthewave")


def test_builtin_themes_exist_and_pass_checks():
    listed = {t["name"] for t in style.list_themes()}
    for name in BUILTIN_NAMES:
        assert name in listed, f"missing built-in theme {name}"
        res = style.check_theme(name)
        assert res["ok"], f"built-in theme {name} failed check: {res['errors']}"


def test_journal_theme_is_elsevier_spec():
    t = style.load_theme("journal")
    assert t["size_mm"]["1col"] == 90
    assert t["size_mm"]["2col"] == 190
    assert t["font"]["size"] == 8
    assert "pdf" in t["formats"] and "png" in t["formats"]
    assert t["dpi"]["raster"] == 300


def test_forthewave_house_theme_inherits_journal_with_serif():
    t = style.load_theme("forthewave")
    assert "Serif" in t["font"]["family"][0]
    assert t["size_mm"]["1col"] == 90
    assert "pdf" in t["formats"]


def test_check_rejects_jet_and_hsv_and_rdylgn():
    for bad_role, bad_cmap in (("hs", "jet"), ("direction", "hsv"), ("difference", "RdYlGn")):
        res = style.check_theme({"name": "bad", "cmaps": {bad_role: bad_cmap}})
        assert not res["ok"], f"{bad_role}={bad_cmap} should be rejected"
        assert any(bad_cmap.lower() in e.lower() for e in res["errors"])


def test_check_rejects_red_green_pair_and_names_the_pair(tmp_path):
    theme_file = tmp_path / "redgreen.yaml"
    theme_file.write_text(
        yaml.safe_dump({
            "name": "redgreen",
            "base": "swan",
            "series": ["#d62728", "#2ca02c", "#257de0", "#e09f00"],
        }),
        encoding="utf-8",
    )
    res = style.check_theme(theme_file)
    assert not res["ok"]
    joined = "\n".join(res["errors"])
    assert "#d62728" in joined and "#2ca02c" in joined

    with pytest.raises(style.PaletteError) as exc:
        style.use(theme_file)
    assert "#d62728" in str(exc.value) and "#2ca02c" in str(exc.value)


def test_allow_unsafe_palette_override_logged_in_sidecar(tmp_path):
    pytest.importorskip("matplotlib")
    theme_file = tmp_path / "unsafe.yaml"
    theme_file.write_text(
        yaml.safe_dump({
            "name": "unsafe_custom",
            "base": "swan",
            "series": ["#d62728", "#2ca02c", "#257de0", "#e09f00"],
        }),
        encoding="utf-8",
    )
    plt = style.use(theme_file, allow_unsafe=True)
    fig, ax = plt.subplots(figsize=(3, 2))
    ax.plot([0, 1], [0, 1], color=style.series(0))
    saved = style.save(
        fig,
        tmp_path / "fig.png",
        meta={"caption": "Override test", "sources": ["S1: data.json"], "guessed_inputs": ["D50 0.3 mm"]},
        close=True,
    )
    sc = style.read_sidecar(saved)
    assert sc is not None
    assert sc["unsafe_palette"] is True
    assert sc["guessed_inputs"] == ["D50 0.3 mm"]
    assert sc["sources"] == ["S1: data.json"]


def test_theme_resolution_precedence(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    monkeypatch.delenv(style.ENV_STYLE, raising=False)
    assert style.resolve_theme_name() == "swan"

    (tmp_path / "project-context.md").write_text("## 8. Figure style\n- Figure style: report\n", encoding="utf-8")
    assert style.resolve_theme_name() == "report"

    monkeypatch.setenv(style.ENV_STYLE, "slides")
    assert style.resolve_theme_name() == "slides"

    assert style.resolve_theme_name("journal") == "journal"


def test_preview_sheet_renders_all_builtin_themes(tmp_path):
    pytest.importorskip("matplotlib")
    for name in BUILTIN_NAMES:
        out = tmp_path / f"preview_{name}.png"
        saved = style.preview_theme(name, out)
        assert saved.is_file(), f"preview not written for {name}"
        t = style.load_theme(name)
        for fmt in t["formats"]:
            assert (tmp_path / f"preview_{name}.{fmt}").is_file(), f"missing {fmt} for {name}"
        sc = style.read_sidecar(saved)
        assert sc is not None and sc["theme"] == name
        assert sc["caption"]


def test_cli_style_commands(tmp_path, capsys):
    pytest.importorskip("matplotlib")
    from swanagent.cli import main

    assert main(["style", "list"]) == 0
    assert "forthewave" in capsys.readouterr().out

    assert main(["style", "show", "journal"]) == 0
    assert "1col: 90" in capsys.readouterr().out

    assert main(["style", "check", "swan"]) == 0
    assert "PASS" in capsys.readouterr().out

    out = tmp_path / "cli_prev.png"
    assert main(["style", "preview", "swan", "-o", str(out)]) == 0
    assert out.is_file() and out.with_suffix(".json").is_file()


def test_no_hardcoded_style_tokens_outside_style_module():
    """Lint: cmap='...', hex colours, dpi=, and rcParams must live only in style.py."""
    pattern = re.compile(r'savefig\s*\(|rcParams|cmap\s*=\s*["\']|dpi\s*=|#[0-9a-fA-F]{6}')
    allow_files = {"style.py", "render_report.py"}
    offenders: list[str] = []
    for folder in (ROOT / "src" / "swanagent", ROOT / "scripts"):
        for py in sorted(folder.glob("*.py")):
            if py.name in allow_files:
                continue
            for lineno, line in enumerate(py.read_text(encoding="utf-8-sig").splitlines(), 1):
                code = line.split("#", 1)[0]
                if pattern.search(code):
                    offenders.append(f"{py.relative_to(ROOT)}:{lineno}: {line.strip()}")
    assert not offenders, "Hard-coded style tokens found outside style.py:\n" + "\n".join(offenders)


def test_sidecar_never_overwrites_a_data_file_of_the_same_name(tmp_path: Path):
    """stations.json / crest_design.json are results; the figure of the same stem must not replace them."""
    pytest.importorskip("matplotlib")
    import matplotlib.pyplot as plt

    data = tmp_path / "stations.json"
    data.write_text(json.dumps({"stations": [{"name": "S001"}]}), encoding="utf-8")
    for caption in ("first", "second"):          # a second save keeps the same place
        fig, _ = plt.subplots()
        style.save(fig, tmp_path / "stations.png", close=True, meta={"caption": caption})
        assert json.loads(data.read_text(encoding="utf-8")) == {"stations": [{"name": "S001"}]}
        assert style.read_sidecar(tmp_path / "stations.png")["caption"] == caption

    # without a clash the sidecar stays <stem>.json and is refreshed in place
    for caption in ("first", "second"):
        fig, _ = plt.subplots()
        style.save(fig, tmp_path / "map.png", close=True, meta={"caption": caption})
        assert json.loads((tmp_path / "map.json").read_text(encoding="utf-8"))["caption"] == caption
    assert not (tmp_path / "map.figure.json").exists()


def test_read_sidecar_does_not_return_a_data_file(tmp_path: Path):
    (tmp_path / "stations.json").write_text(json.dumps({"stations": []}), encoding="utf-8")
    assert style.read_sidecar(tmp_path / "stations.png") is None
