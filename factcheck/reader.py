"""Download one web page and extract its main text for the agent.

Timing: we check a total deadline before each request and between downloaded
chunks, and each request gets a timeout no longer than the time left. But
client.send() has several steps (connect, TLS, write, reading headers), and
each has its own timeout. DNS lookup has none. So PAGE_TIMEOUT_SECONDS is a
target, not a hard limit: a very slow server can take longer.
"""

import codecs
from collections.abc import Collection
from time import monotonic
from urllib.parse import urljoin, urlparse

import httpx
import trafilatura
from pydantic import BaseModel

from factcheck.config import (
    PAGE_MAX_BYTES,
    PAGE_MAX_CHARS,
    PAGE_MAX_REDIRECTS,
    PAGE_TIMEOUT_SECONDS,
    READER_USER_AGENT,
)

BLOCKED_STATUS_CODES = {401, 403, 429, 451}
REDIRECT_STATUS_CODES = {301, 302, 303, 307, 308}
HTML_TYPES = {"text/html", "application/xhtml+xml"}

REFUSED_NOT_FROM_SEARCH = "Refused: this URL was not returned by search for this claim."
REFUSED_SCHEME = "Refused: only http and https URLs can be opened."
TIMEOUT_MESSAGE = f"Timeout: the page did not load within {PAGE_TIMEOUT_SECONDS} seconds."
TOO_MANY_REDIRECTS = f"Too many redirects (more than {PAGE_MAX_REDIRECTS})."
TOO_LARGE = f"Page too large (over {PAGE_MAX_BYTES:,} bytes); not read."
NO_TEXT = "No readable text found on the page."


class PageError(Exception):
    """A problem with the page itself. read_page turns it into PageResult.error."""

    def __init__(self, message: str):
        self.message = message
        super().__init__(message)


class PageResult(BaseModel):
    url: str  # the URL the agent asked for, not the redirect target
    text: str = ""  # exactly the text the model sees, already cut to PAGE_MAX_CHARS
    truncated: bool = False
    error: str | None = None  # a message for the model; None on success


def create_client() -> httpx.Client:
    # We follow redirects ourselves, to check every hop.
    return httpx.Client(
        headers={"User-Agent": READER_USER_AGENT},
        timeout=PAGE_TIMEOUT_SECONDS,
        follow_redirects=False,
    )


def is_allowed(url: str, allowed_urls: Collection[str]) -> bool:
    """Exact match after stripping spaces."""
    return url.strip() in {allowed.strip() for allowed in allowed_urls}


def check_http_url(url: str) -> None:
    try:
        scheme = urlparse(url).scheme.lower()
    except ValueError as error:  # e.g. "http://[bad"
        raise PageError(f"Invalid URL: {error}.") from error
    if scheme not in ("http", "https"):
        raise PageError(REFUSED_SCHEME)


def time_left(deadline: float) -> float:
    remaining = deadline - monotonic()
    if remaining <= 0:
        raise PageError(TIMEOUT_MESSAGE)
    return remaining


def build_request(client: httpx.Client, url: str, deadline: float) -> httpx.Request:
    timeout = min(PAGE_TIMEOUT_SECONDS, time_left(deadline))
    try:
        return client.build_request("GET", url, timeout=timeout)
    except httpx.InvalidURL as error:  # not a subclass of httpx.HTTPError
        raise PageError(f"Invalid URL: {error}") from error


def send(client: httpx.Client, request: httpx.Request) -> httpx.Response:
    try:
        return client.send(request, stream=True)
    except httpx.TimeoutException as error:
        raise PageError(TIMEOUT_MESSAGE) from error
    except httpx.TransportError as error:
        # Also covers a Location header that httpx cannot parse.
        raise PageError(f"Network error: {error}") from error


def redirect_target(response: httpx.Response, url: str) -> str | None:
    """Check the status code. Return the next URL for a redirect, None for success."""
    code = response.status_code
    if 300 <= code < 400:
        location = response.headers.get("location", "").strip()
        if code not in REDIRECT_STATUS_CODES or not location:
            raise PageError(f"HTTP error {code}: the page could not be loaded.")
        # We read the raw header: httpx would quietly percent-encode a malformed URL.
        try:
            return urljoin(url, location)  # also resolves a relative Location
        except ValueError as error:
            raise PageError(f"Invalid URL in redirect: {error}.") from error
    if code in BLOCKED_STATUS_CODES:
        raise PageError(f"Blocked: the site refused access (HTTP {code}). Try another source.")
    if not 200 <= code < 300:
        raise PageError(f"HTTP error {code}: the page could not be loaded.")
    return None


def is_html(content_type: str) -> bool:
    media_type = content_type.split(";")[0].strip().lower()
    return media_type in HTML_TYPES


def check_content_length(response: httpx.Response) -> None:
    """Refuse early if the server announces a body that is too large."""
    try:
        length = int(response.headers.get("content-length", ""))
    except ValueError:
        return  # missing or invalid; the size check while reading still applies
    if length > PAGE_MAX_BYTES:
        raise PageError(TOO_LARGE)


def read_body(response: httpx.Response, deadline: float) -> bytes:
    content_type = response.headers.get("content-type", "")
    if not is_html(content_type):
        raise PageError(f"Not an HTML page (Content-Type: {content_type or 'missing'}).")
    check_content_length(response)

    chunks = []
    size = 0
    try:
        # iter_bytes gives decompressed data, so the limit also stops compression bombs.
        for chunk in response.iter_bytes():
            size += len(chunk)
            if size > PAGE_MAX_BYTES:
                raise PageError(TOO_LARGE)
            time_left(deadline)
            chunks.append(chunk)
    except httpx.TimeoutException as error:
        raise PageError(TIMEOUT_MESSAGE) from error
    except (httpx.TransportError, httpx.DecodingError) as error:
        raise PageError(f"Network error: {error}") from error
    return b"".join(chunks)


def download(client: httpx.Client, url: str) -> tuple[bytes, str | None]:
    """Follow up to PAGE_MAX_REDIRECTS redirects. Return the body and the header charset."""
    deadline = monotonic() + PAGE_TIMEOUT_SECONDS
    for _ in range(PAGE_MAX_REDIRECTS + 1):
        check_http_url(url)
        request = build_request(client, url, deadline)
        response = send(client, request)
        try:
            next_url = redirect_target(response, url)
            if next_url is None:
                return read_body(response, deadline), response.charset_encoding
        finally:
            response.close()
        url = next_url
    raise PageError(TOO_MANY_REDIRECTS)


def decode_html(body: bytes, charset: str | None) -> str | bytes:
    """Use the charset from the HTTP header if Python knows it.

    Otherwise return the raw bytes: trafilatura then guesses the encoding,
    which can be wrong on short pages.
    """
    if charset is None:
        return body
    try:
        codecs.lookup(charset)
    except LookupError:
        return body
    return body.decode(charset, errors="replace")


def extract_text(body: bytes, charset: str | None) -> str:
    text = trafilatura.extract(
        decode_html(body, charset),
        include_comments=False,
        include_tables=True,
    )
    return (text or "").strip()


def read_page(client: httpx.Client, url: str, allowed_urls: Collection[str]) -> PageResult:
    """Read one page. Page problems give PageResult.error; they never raise."""
    url = url.strip()
    if not is_allowed(url, allowed_urls):
        return PageResult(url=url, error=REFUSED_NOT_FROM_SEARCH)
    try:
        body, charset = download(client, url)
    except PageError as error:
        return PageResult(url=url, error=error.message)

    text = extract_text(body, charset)
    if not text:
        return PageResult(url=url, error=NO_TEXT)
    return PageResult(
        url=url,
        text=text[:PAGE_MAX_CHARS],
        truncated=len(text) > PAGE_MAX_CHARS,
    )
