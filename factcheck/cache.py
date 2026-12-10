"""A cache of JSON files on disk (R2): searches, pages and finished checks.

Each entry is one file. Its name is the SHA-256 hash of the entry's key, so
any query, URL or claim gives a safe file name on Windows. The key is also
stored inside the file and compared on load.

A missing, broken or wrong-format file is a cache miss. Any other problem
reading a file, such as one we may not read, raises as usual. A file that
cannot be written gives a warning, and the check goes on.
"""

import hashlib
import json
import os
import tempfile
import warnings
from collections.abc import Sequence
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, TypeVar

from pydantic import BaseModel, ValidationError

from factcheck.config import CACHE_VERSION, PAGE_MAX_CHARS, SEARCH_DEPTH, SEARCH_MAX_RESULTS
from factcheck.reader import PageResult
from factcheck.schemas import CheckResult, StrictModel
from factcheck.search import SearchResult

SEARCHES = "searches"
PAGES = "pages"
CHECKS = "checks"

Entry = TypeVar("Entry", bound=BaseModel)


class SearchEntry(StrictModel):
    key: dict[str, Any]
    results: list[SearchResult]


class PageEntry(StrictModel):
    key: dict[str, Any]
    text: str  # exactly the text the model saw
    truncated: bool


class RunStats(StrictModel):
    """Cost of the uncached run that made a check entry. V3 reports these numbers."""

    seconds: float
    gemini_requests: int
    input_tokens: int
    output_tokens: int
    tavily_searches: int
    tavily_credits: int
    tavily_searches_without_credit_info: int


class CheckEntry(StrictModel):
    key: dict[str, Any]
    created_at: datetime
    run: RunStats
    result: CheckResult


def collapse_spaces(text: str) -> str:
    """Strip the text and turn every run of whitespace into one space."""
    return " ".join(text.split())


def normalize_domains(domains: Sequence[str]) -> list[str]:
    return sorted(domain.strip().lower() for domain in domains)


def fingerprint(parts: dict[str, Any]) -> str:
    """A short hash of everything that can change a finished check."""
    return hash_key(parts)


def hash_key(key: dict[str, Any]) -> str:
    # sort_keys makes the same key always give the same text, and so the same hash.
    text = json.dumps(key, sort_keys=True, ensure_ascii=False)
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def entry_path(cache_dir: Path, kind: str, key: dict[str, Any]) -> Path:
    return cache_dir / kind / f"{hash_key(key)}.json"


def read_entry(path: Path, model: type[Entry]) -> Entry | None:
    """The entry in the file, or None if the file is missing, broken or of the wrong format."""
    try:
        return model.model_validate_json(path.read_text(encoding="utf-8"))
    except FileNotFoundError:
        return None
    # ValidationError covers invalid JSON as well as missing or wrong fields.
    except (UnicodeDecodeError, ValidationError):
        return None


def write_entry(path: Path, entry: BaseModel) -> None:
    """Write to a temporary file in the same folder, then replace the target in one step,
    so a reader never sees a half-written file.

    A failed write (for example a file locked by OneDrive sync) gives a warning
    and is otherwise ignored: the check's result must not be lost because of the cache.
    """
    # Encoded before any file exists, so an encoding bug leaves no file behind.
    data = entry.model_dump_json(indent=2).encode("utf-8")
    temp_name = None
    try:
        path.parent.mkdir(parents=True, exist_ok=True)
        with tempfile.NamedTemporaryFile(dir=path.parent, suffix=".tmp", delete=False) as temp_file:
            temp_name = temp_file.name
            temp_file.write(data)
        os.replace(temp_name, path)
    except OSError as error:
        remove_temp_file(temp_name)
        warnings.warn(f"Could not write the cache file {path}: {error}. The entry was not saved.")


def remove_temp_file(temp_name: str | None) -> None:
    """Remove a half-written temporary file, if one was created."""
    if temp_name is None:
        return
    try:
        os.remove(temp_name)
    except FileNotFoundError:
        pass  # already gone


def source_hash(paths: Sequence[Path]) -> str:
    """SHA-256 of the files' names and text. Line endings become "\\n" first,
    so a checkout on Windows and on another system gives the same hash."""
    digest = hashlib.sha256()
    for path in paths:
        text = path.read_bytes().replace(b"\r\n", b"\n").replace(b"\r", b"\n")
        digest.update(path.name.encode("utf-8") + b"\0")
        digest.update(hashlib.sha256(text).digest())
    return digest.hexdigest()


# --- searches ---


def search_key(query: str, excluded_domains: Sequence[str]) -> dict[str, Any]:
    return {
        "cache_version": CACHE_VERSION,
        "query": collapse_spaces(query),
        "excluded_domains": normalize_domains(excluded_domains),
        "search_depth": SEARCH_DEPTH,
        "max_results": SEARCH_MAX_RESULTS,
    }


def load_search(
    cache_dir: Path, query: str, excluded_domains: Sequence[str]
) -> list[SearchResult] | None:
    key = search_key(query, excluded_domains)
    entry = read_entry(entry_path(cache_dir, SEARCHES, key), SearchEntry)
    if entry is None or entry.key != key:
        return None
    return entry.results


def save_search(
    cache_dir: Path, query: str, excluded_domains: Sequence[str], results: list[SearchResult]
) -> None:
    key = search_key(query, excluded_domains)
    write_entry(entry_path(cache_dir, SEARCHES, key), SearchEntry(key=key, results=results))


# --- pages ---


def page_key(url: str) -> dict[str, Any]:
    # PAGE_MAX_CHARS is in the key: text cut to an old limit must not be reused.
    return {"cache_version": CACHE_VERSION, "url": url.strip(), "page_max_chars": PAGE_MAX_CHARS}


def load_page(cache_dir: Path, url: str) -> PageResult | None:
    key = page_key(url)
    entry = read_entry(entry_path(cache_dir, PAGES, key), PageEntry)
    if entry is None or entry.key != key:
        return None
    return PageResult(url=url.strip(), text=entry.text, truncated=entry.truncated)


def save_page(cache_dir: Path, page: PageResult) -> None:
    """Only a successful read may be saved."""
    if page.error is not None:
        raise ValueError("a failed page read must not be cached")
    key = page_key(page.url)
    entry = PageEntry(key=key, text=page.text, truncated=page.truncated)
    write_entry(entry_path(cache_dir, PAGES, key), entry)


# --- finished checks ---


def check_key(claim: str, check_fingerprint: str) -> dict[str, Any]:
    """Claims that differ only in letter case and spaces share one entry."""
    return {"claim": collapse_spaces(claim).casefold(), "fingerprint": check_fingerprint}


def load_check(cache_dir: Path, claim: str, check_fingerprint: str) -> CheckEntry | None:
    key = check_key(claim, check_fingerprint)
    entry = read_entry(entry_path(cache_dir, CHECKS, key), CheckEntry)
    if entry is None or entry.key != key or entry.result.verdict == "ERROR":
        return None
    return entry


def save_check(
    cache_dir: Path, claim: str, check_fingerprint: str, result: CheckResult, run: RunStats
) -> None:
    """Only a real verdict may be saved: an ERROR must be tried again next time."""
    if result.verdict == "ERROR":
        raise ValueError("an ERROR result must not be cached")
    key = check_key(claim, check_fingerprint)
    entry = CheckEntry(key=key, created_at=datetime.now(timezone.utc), run=run, result=result)
    write_entry(entry_path(cache_dir, CHECKS, key), entry)
