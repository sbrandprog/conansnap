import pytest

from conansnap.matching import GlobMatcher, RegexMatcher


@pytest.mark.parametrize(
    ("pattern", "path", "expected"),
    [
        ("**/*.md", "README.md", True),
        ("**/*.md", "docs/guide.md", True),
        ("**/*.md", "docs/.hidden.md", True),
        ("**/*.md", "docs/guide.MD", False),
        ("*.md", "README.md", True),
        ("*.md", "docs/README.md", False),
        ("foo/**/bar.txt", "foo/bar.txt", True),
        ("foo/**/bar.txt", "foo/a/b/bar.txt", True),
        ("foo/**", "foo/a/b.txt", True),
        ("**/.configure-state.capture", ".configure-state.capture", True),
        ("**/.configure-state.capture", "a/b/.configure-state.capture", True),
    ],
)
def test_glob_matching_full_relative_paths(
    pattern: str, path: str, expected: bool
) -> None:
    assert GlobMatcher(pattern).matches(path) is expected


def test_glob_character_classes_and_globstar_components() -> None:
    assert not GlobMatcher("a[!x]b").matches("a/b")
    assert GlobMatcher("a[!x]b").matches("azb")
    assert not GlobMatcher("foo**/bar").matches("foobar")
    assert GlobMatcher("foo**/bar").matches("foo/bar")
    assert GlobMatcher("foo**/bar").matches("foox/bar")


def test_invalid_glob_raises_value_error() -> None:
    with pytest.raises(ValueError, match="Invalid glob pattern"):
        GlobMatcher("[z-a]")


def test_windows_separator_normalization(monkeypatch: pytest.MonkeyPatch) -> None:
    import conansnap.matching as matching

    monkeypatch.setattr(matching.os, "sep", "\\")
    assert GlobMatcher("dir\\*.txt").matches("dir/file.txt")
    assert GlobMatcher("dir/*.txt").matches("dir\\file.txt")


def test_regex_matching_uses_full_relative_path() -> None:
    matcher = RegexMatcher(r"(^|/)\.pytest_cache(/|$)")
    assert matcher.matches(".pytest_cache")
    assert matcher.matches("nested/.pytest_cache/file")
    assert not matcher.matches("nested/my.pytest_cache/file")
