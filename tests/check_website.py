"""Check the files and links that make up the static Pages site."""

from html.parser import HTMLParser
from pathlib import Path
from urllib.parse import unquote, urljoin, urlsplit


REPO = Path(__file__).resolve().parents[1]
PAGES = REPO / "docs"
PUBLISHED_URL = "https://jsmith505.github.io/Portfolio/"
PROJECT_LINK_PREFIX = "/jsmith505/Portfolio/tree/main/"


class Page(HTMLParser):
    def __init__(self):
        super().__init__()
        self.ids = set()
        self.references = []

    def handle_starttag(self, tag, attrs):
        attributes = dict(attrs)
        if "id" in attributes:
            identifier = attributes["id"]
            if not identifier or identifier in self.ids:
                raise ValueError(f"Empty or duplicate id: {identifier!r}")
            self.ids.add(identifier)
        for attribute in ("href", "src"):
            if attribute in attributes:
                self.references.append(attributes[attribute])


def check_site():
    page = Page()
    page.feed((PAGES / "index.html").read_text(encoding="utf-8"))
    page.close()
    origin = urlsplit(PUBLISHED_URL)
    local_files = set()
    for reference in page.references:
        if not reference:
            raise ValueError("A link or asset reference is empty.")
        target = urlsplit(urljoin(PUBLISHED_URL, reference))
        if target.scheme != "https" or not target.hostname or target.username or target.password:
            raise ValueError(f"Expected an HTTPS or local reference: {reference}")

        if target.netloc == origin.netloc:
            if not target.path.startswith(origin.path):
                raise ValueError(f"Reference is outside the published Pages directory: {reference}")
            relative = unquote(target.path.removeprefix(origin.path)) or "index.html"
            file = (PAGES / relative).resolve()
            if not file.is_relative_to(PAGES) or not file.is_file() or not file.stat().st_size:
                raise ValueError(f"Missing or empty Pages file: {reference}")
            if relative == "index.html" and target.fragment and unquote(target.fragment) not in page.ids:
                raise ValueError(f"Missing on-page anchor: {reference}")
            local_files.add(relative)

        if target.netloc == "github.com" and target.path.startswith(PROJECT_LINK_PREFIX):
            relative = unquote(target.path.removeprefix(PROJECT_LINK_PREFIX))
            project = (REPO / relative).resolve()
            if not project.is_relative_to(REPO / "projects") or not project.is_dir():
                raise ValueError(f"GitHub link has no corresponding project directory: {reference}")

    required_assets = {"styles.css", "favicon.png", "justin-smith-resume.pdf"}
    if missing := required_assets - local_files:
        raise ValueError(f"Unlinked Pages assets: {', '.join(sorted(missing))}")
    for filename, signature in (
        ("favicon.png", b"\x89PNG\r\n\x1a\n"),
        ("justin-smith-resume.pdf", b"%PDF-"),
    ):
        with (PAGES / filename).open("rb") as asset:
            if asset.read(len(signature)) != signature:
                raise ValueError(f"Unexpected file format: {filename}")
    print(f"Website smoke check passed ({len(page.references)} links and asset references).")


if __name__ == "__main__":
    check_site()
