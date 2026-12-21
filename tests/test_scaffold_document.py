"""`dox scaffold` emits a playable document, not a legacy slide tree."""

from pathlib import Path
import json
import subprocess
import sys

import pytest

ROOT = Path(__file__).resolve().parents[1]


def run(vault: Path, *arguments: str, command='scaffold') -> subprocess.CompletedProcess:
    return subprocess.run(
        [sys.executable, "-m", "scripts.dox", command, *arguments],
        cwd=ROOT, capture_output=True, text=True,
        env={"DOXAGON_ROOT": str(vault), "PYTHONPATH": f"{ROOT}:{ROOT / 'src'}", "PATH": "/usr/bin:/bin"},
    )


@pytest.fixture
def vault(tmp_path: Path) -> Path:
    """A diegesis that declares its structure the way real ones do."""
    (tmp_path / "knowledge" / "diegeses").mkdir(parents=True)
    (tmp_path / "knowledge" / "doxai").mkdir(parents=True)
    (tmp_path / "knowledge" / "diegeses" / "n-example.md").write_text(
        # Written literally: narrative order is the point of a diegesis, and
        # yaml.safe_dump would sort these keys alphabetically, which no real
        # file does.
        "---\n"
        "id: n-example\n"
        "title: An Example\n"
        "sections:\n"
        "  opening:\n    title: Opening\n    doxai:\n      - d-first\n      - d-second\n"
        "  closing:\n    title: Closing\n    doxai:\n      - d-third\n"
        "---\n\nProse with no [[d-]] links, as most diegeses have.\n"
    )
    for name, belief in [("d-first", "The first belief."), ("d-second", "The second."), ("d-third", "The third.")]:
        (tmp_path / "knowledge" / "doxai" / f"{name}.md").write_text(
            f"---\nid: {name}\nbelief: {belief}\n---\n"
        )
    # The real vault ships `library` as a symlink to `knowledge`, and the
    # CLI resolves diegeses through LIBRARY_DIR. Mirror that here rather
    # than asserting against a layout no vault has.
    (tmp_path / "library").symlink_to(tmp_path / "knowledge")
    return tmp_path


def test_scaffold_emits_a_selectable_document(vault: Path) -> None:
    """The three files the player reads, with cues in diegesis order.

    The previous implementation parsed `##` headings for `[[d-*]]` links and
    wrote a slide directory per section. Most diegeses carry no such links, so
    it failed on them; and a slide tree is not what a migrated project renders.
    """
    out = vault / "projects" / "example" / "outputs" / "document"
    assert run(vault, "example", "--output", str(out)).returncode == 0

    selection = json.loads((out / "presentation.json").read_text())
    notes = json.loads((out / "notes.json").read_text())
    html = (out / selection["document"]).read_text()

    assert selection["schema"] == "doxagon.authored-document/1"
    assert [cue["id"] for cue in notes["cues"]] == ["d-first", "d-second", "d-third"]
    assert notes["edition"] in html and notes["documentId"] in html
    assert html.count('data-cue="') == 3
    assert not (vault / "projects" / "example" / "outputs" / "presentation").exists()


def test_register_without_regenerating(vault):
    assert run(vault, 'example').returncode == 0
    project = vault / 'projects/example'
    config = project / 'config.yaml'
    assert 'name: example' in config.read_text()
    config.unlink()
    document = project / 'outputs/document'
    before = {p: p.read_bytes() for p in document.iterdir()}
    assert run(vault, 'example', '--register-only', '--dry-run').returncode == 0
    assert not config.exists()
    assert run(vault, 'example', '--register-only').returncode == 0
    result = run(vault, 'example', command='context')
    assert result.returncode == 0, result.stderr
    assert all(p.read_bytes() == content for p, content in before.items())
    config.write_text('name: example\ntitle: Custom\n')
    assert run(vault, 'example', '--register-only').returncode == 0
    assert 'Custom' in config.read_text()


def test_named_walk(vault):
    path = vault / 'knowledge/diegeses/n-example.md'
    path.write_text(path.read_text().replace('sections:', 'walks: {short: [closing]}\nsections:'))
    for action in ('show', 'walk'):
        result = run(vault, action, 'example', '--walk', 'short', command='diegesis')
        assert result.returncode == 0, result.stderr
        assert 'd-third' in result.stdout and 'd-first' not in result.stdout


def test_scoped_walk_reports_sources_and_refuses_unscoped_prose(vault):
    path = vault / 'knowledge/diegeses/n-example.md'
    path.write_text(path.read_text().replace('sections:', 'walks: {short: [closing]}\nsections:'))
    belief = vault / 'knowledge/doxai/d-third.md'
    belief.write_text(belief.read_text().replace('belief:', 'evidence: [e-one, {source: e-two}]\nbelief:'))
    for action in ('walk', 'evidence'):
        result = run(vault, action, 'example', '--walk', 'short', command='diegesis')
        assert result.returncode == 0 and 'e-one' in result.stdout and 'e-two' in result.stdout
        assert 'd-first' not in result.stdout
    out = vault / 'result.md'
    result = run(vault, 'walk', 'example', '--walk', 'short', '--format', 'narrative',
                 '-o', str(out), command='diegesis')
    assert result.returncode == 2 and not out.exists()


def test_list_handles_empty_and_invalid_walks(vault):
    folder = vault / 'knowledge/diegeses'
    (folder / 'n-bad.md').write_text('---\nwalks: invalid\n---\n')
    (folder / 'n-empty.md').write_text('---\nwalks:\n---\n')
    result = run(vault, 'list', '-v', command='diegesis')
    assert result.returncode == 0 and 'n-bad' in result.stderr
    assert 'n-empty' in result.stdout and 'd-third' in result.stdout


def test_register_refuses_redirected_config(vault):
    assert run(vault, 'example').returncode == 0
    config = vault / 'projects/example/config.yaml'
    config.unlink()
    target = vault / 'other.yaml'
    config.symlink_to(target)
    assert run(vault, 'example', '--register-only').returncode == 1
    assert not target.exists()


def test_cue_order_follows_the_diegesis_not_the_alphabet(vault: Path) -> None:
    """Narrative order is the diegesis's contribution; sorting would destroy it.

    `closing` precedes `opening` alphabetically, so a loader that sorted keys
    would reverse the argument while still producing a plausible-looking deck.
    """
    out = vault / "out"
    assert run(vault, "example", "--output", str(out)).returncode == 0
    html = (out / "example.html").read_text()
    assert html.index('id="opening"') < html.index('id="closing"')


def test_scaffold_refuses_a_diegesis_with_no_sections(vault: Path) -> None:
    """Silence would leave an empty deck that looks authored."""
    (vault / "knowledge" / "diegeses" / "n-empty.md").write_text("---\nid: n-empty\n---\n\nNothing.\n")
    result = run(vault, "empty", "--output", str(vault / "out"))
    assert result.returncode == 1 and "sections" in result.stderr


def test_scaffold_will_not_silently_replace_an_authored_document(vault: Path) -> None:
    out = vault / "projects" / "example" / "outputs" / "document"
    assert run(vault, "example", "--output", str(out)).returncode == 0
    (out / "example.html").write_text("<!-- hand-authored -->")
    assert run(vault, "example", "--output", str(out)).returncode == 1
    assert (out / "example.html").read_text() == "<!-- hand-authored -->"
    assert run(vault, "example", "--output", str(out), "--force").returncode == 0
    assert (out / "example.html").read_text() != "<!-- hand-authored -->"
