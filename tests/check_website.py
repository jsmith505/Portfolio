"""Verify both Pages documents, GitHub project targets, and the source download."""

from html.parser import HTMLParser
from pathlib import Path
from urllib.parse import unquote, urljoin, urlsplit
from zipfile import ZipFile


REPO = Path(__file__).resolve().parents[1]
PAGES = REPO / "docs"
PROJECT = REPO / "projects/change-rehearsal"
URL = "https://jsmith505.github.io/Portfolio/"
GITHUB_ROOT = "https://github.com/jsmith505/Portfolio/"
PAGES_FILES = {
    ".nojekyll", "index.html", "styles.css", "justin-smith-resume.pdf",
    "work/change-rehearsal.html", "work/change-rehearsal-source.zip",
}
PROJECT_FILES = {"README.md", "rehearsal.py", "demo.py", "test_rehearsal.py", "evidence/demo-report.json"}
GITHUB_TARGETS = {
    "tree/main/projects/change-rehearsal": PROJECT,
    "blob/main/projects/change-rehearsal/README.md": PROJECT / "README.md",
    "blob/main/projects/change-rehearsal/evidence/demo-report.json": PROJECT / "evidence/demo-report.json",
}


class Page(HTMLParser):
    def __init__(self):
        super().__init__()
        self.ids = set()
        self.refs = []

    def handle_starttag(self, tag, attributes):
        values = dict(attributes)
        identifier = values.get("id")
        if "id" in values:
            if not identifier or identifier in self.ids:
                raise ValueError(f"Empty or duplicate ID: {identifier!r}")
            self.ids.add(identifier)
        if tag == "meta" and values.get("name", "").lower() in ("robots", "googlebot"):
            if "noindex" in values.get("content", "").lower():
                raise ValueError("Page disables search indexing")
        self.refs.extend(values[key] for key in ("href", "src") if key in values)


def check_site():
    actual = {path.relative_to(PAGES).as_posix() for path in PAGES.rglob("*") if path.is_file()}
    if actual != PAGES_FILES:
        raise ValueError(f"Unexpected Pages inventory: {actual ^ PAGES_FILES}")
    pages = {}
    for name in sorted(actual):
        if name.endswith(".html"):
            page = Page()
            page.feed((PAGES / name).read_text(encoding="utf-8"))
            page.close()
            pages[name] = page
    internal, source = set(), set()
    for filename, page in pages.items():
        for link in page.refs:
            if link == "data:,":
                continue
            if not link:
                raise ValueError(f"Empty link in {filename}")
            address = urljoin(URL + filename, link)
            target = urlsplit(address)
            if target.scheme != "https" or not target.hostname or target.username or target.password:
                raise ValueError(f"Expected HTTPS: {link}")
            if target.hostname == urlsplit(URL).hostname:
                if not target.path.startswith("/Portfolio/"):
                    raise ValueError(f"Link escapes Pages: {link}")
                name = unquote(target.path.removeprefix("/Portfolio/")) or "index.html"
                if name not in actual:
                    raise ValueError(f"Missing Pages file: {link}")
                if target.fragment and (name not in pages or unquote(target.fragment) not in pages[name].ids):
                    raise ValueError(f"Missing anchor: {link}")
                internal.add(name)
            if address.startswith(GITHUB_ROOT):
                key = address.removeprefix(GITHUB_ROOT)
                if key not in GITHUB_TARGETS or not GITHUB_TARGETS[key].exists():
                    raise ValueError(f"Unexpected source link: {link}")
                source.add(key)
    if source != set(GITHUB_TARGETS) or internal != PAGES_FILES - {".nojekyll"}:
        raise ValueError("Expected project or Pages links are missing")
    if not (PAGES / "justin-smith-resume.pdf").read_bytes().startswith(b"%PDF-"):
        raise ValueError("Résumé is not a PDF")
    with ZipFile(PAGES / "work/change-rehearsal-source.zip") as archive:
        if sorted(archive.namelist()) != sorted(PROJECT_FILES) or archive.testzip() is not None:
            raise ValueError("Unexpected or corrupt source archive")
        for name in PROJECT_FILES:
            if archive.read(name) != (PROJECT / name).read_bytes():
                raise ValueError(f"ZIP does not match the repository source: {name}")
    print(f"Website smoke check passed ({len(pages)} pages, {len(source)} GitHub project links, and source ZIP).")


if __name__ == "__main__":
    check_site()
