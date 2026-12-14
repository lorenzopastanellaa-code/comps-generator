"""The app must not run new code against modules loaded before a deploy (comps/freshness.py, D-064)."""

import os
import sys
import types

from comps import freshness


def write(path, text="x = 1\n", mtime=None):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text)
    if mtime is not None:
        os.utime(path, (mtime, mtime))


def test_stamp_is_the_newest_python_file_of_the_project(tmp_path):
    write(tmp_path / "app.py", mtime=1_000)
    write(tmp_path / "comps" / "a.py", mtime=3_000)
    write(tmp_path / "comps" / "ui" / "b.py", mtime=2_000)
    write(tmp_path / "comps" / "notes.txt", mtime=9_000)      # not code: ignored
    write(tmp_path / "other" / "c.py", mtime=9_000)           # outside the package: ignored
    assert freshness.code_stamp(tmp_path) == 3_000
    assert freshness.code_stamp(tmp_path / "missing") == 0.0


def test_first_look_is_never_a_change_and_an_edit_is(tmp_path):
    state = "_test_runtime_first_look"
    sys.modules.pop(state, None)
    write(tmp_path / "app.py", mtime=1_000)
    write(tmp_path / "comps" / "a.py", mtime=1_000)
    try:
        assert freshness.code_changed(tmp_path, state) is False      # nothing older in memory
        assert freshness.code_changed(tmp_path, state) is False      # same files, same answer
        write(tmp_path / "comps" / "a.py", "x = 2\n", mtime=2_000)   # a deploy pulls a new version
        assert freshness.code_changed(tmp_path, state) is True
        assert freshness.code_changed(tmp_path, state) is False      # reported once, then remembered
        write(tmp_path / "comps" / "new.py", mtime=2_500)            # a new module counts too
        assert freshness.code_changed(tmp_path, state) is True
    finally:
        sys.modules.pop(state, None)


def test_drop_forgets_the_package_and_nothing_else():
    names = ["fakeproj", "fakeproj.a", "fakeproj.ui.b", "fakeproject", "other.fakeproj"]
    for n in names:
        sys.modules[n] = types.ModuleType(n)
    try:
        dropped = freshness.drop_project_modules("fakeproj")
        assert sorted(dropped) == ["fakeproj", "fakeproj.a", "fakeproj.ui.b"]
        assert "fakeproj.a" not in sys.modules
        assert "fakeproject" in sys.modules and "other.fakeproj" in sys.modules   # only the package itself
    finally:
        for n in names:
            sys.modules.pop(n, None)


def test_dropped_module_is_read_from_disk_again(tmp_path, monkeypatch):
    """The whole point: after a drop, an import sees the new file, not the copy in memory."""
    write(tmp_path / "fakepkg" / "__init__.py", "")
    write(tmp_path / "fakepkg" / "rules.py", "LIMIT = 1\n", mtime=1_000)
    monkeypatch.syspath_prepend(str(tmp_path))
    monkeypatch.setattr(sys, "dont_write_bytecode", True)
    try:
        import fakepkg.rules as old
        assert old.LIMIT == 1
        write(tmp_path / "fakepkg" / "rules.py", "LIMIT = 2\nNEW_NAME = True\n", mtime=2_000)
        import fakepkg.rules as still_old
        assert still_old.LIMIT == 1 and not hasattr(still_old, "NEW_NAME")   # the bug this module prevents
        freshness.drop_project_modules("fakepkg")
        import fakepkg.rules as new
        assert new.LIMIT == 2 and new.NEW_NAME is True
    finally:
        freshness.drop_project_modules("fakepkg")


def test_app_checks_freshness_before_it_imports_the_project():
    """The check only helps if it runs first: guard the order in app.py."""
    src = (freshness.Path(__file__).resolve().parents[1] / "app.py").read_text()
    assert src.index("freshness.code_changed(ROOT)") < src.index("import comps.pipeline as pipeline")
    assert "except ImportError" in src and "freshness.drop_project_modules()" in src
