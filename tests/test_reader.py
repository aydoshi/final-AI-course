import httpx
import pytest

from factcheck import reader
from factcheck.config import (
    PAGE_MAX_BYTES,
    PAGE_MAX_CHARS,
    PAGE_MAX_REDIRECTS,
    PAGE_TIMEOUT_SECONDS,
    READER_USER_AGENT,
)
from factcheck.reader import PageResult, create_client, read_page

URL = "https://example.com/tower"
HTML = "text/html; charset=utf-8"

# trafilatura ignores very short texts, so test pages need a realistic paragraph.
PARAGRAPH = "The Eiffel Tower is a wrought-iron lattice tower on the Champ de Mars in Paris. " * 5


def page(*body_parts: str) -> str:
    body = "".join(f"<p>{part}</p>" for part in body_parts)
    return f"<html><head><title>Tower</title></head><body><article>{body}</article></body></html>"


class FakeClock:
    """Replaces reader.monotonic, so tests control time."""

    def __init__(self):
        self.now = 1000.0

    def __call__(self) -> float:
        return self.now


@pytest.fixture(autouse=True)
def clock(monkeypatch) -> FakeClock:
    fake = FakeClock()
    monkeypatch.setattr(reader, "monotonic", fake)
    return fake


class FakeWeb:
    """Stands in for web servers: maps a URL to a prepared response, records requests."""

    def __init__(self, routes: dict):
        self.routes = routes
        self.requests = []

    def handle(self, request: httpx.Request) -> httpx.Response:
        self.requests.append(request)
        answer = self.routes[str(request.url)]
        if isinstance(answer, Exception):
            raise answer
        return answer

    def client(self) -> httpx.Client:
        transport = httpx.MockTransport(self.handle)
        return httpx.Client(transport=transport, headers={"User-Agent": READER_USER_AGENT})


def html_response(text: str, content_type: str = HTML, status: int = 200) -> httpx.Response:
    return httpx.Response(status, headers={"content-type": content_type}, content=text.encode("utf-8"))


def redirect(location: str, status: int = 302) -> httpx.Response:
    return httpx.Response(status, headers={"location": location})


def read(web: FakeWeb, url: str = URL, allowed=None) -> PageResult:
    return read_page(web.client(), url, allowed if allowed is not None else [url])


# --- success ---


def test_reads_page_text():
    web = FakeWeb({URL: html_response(page(PARAGRAPH, "It is 330 metres tall."))})

    result = read(web)

    assert result.error is None
    assert result.url == URL
    assert "330 metres tall" in result.text
    assert result.truncated is False


def test_long_text_is_cut_and_marked():
    long_paragraphs = [f"Paragraph {n}. " + PARAGRAPH for n in range(40)]
    web = FakeWeb({URL: html_response(page(*long_paragraphs))})

    result = read(web)

    assert result.error is None
    assert len(result.text) == PAGE_MAX_CHARS
    assert result.truncated is True


def test_number_inside_table_is_kept():
    table = "<table><tr><th>Year</th><th>Height</th></tr><tr><td>1889</td><td>312 metres</td></tr></table>"
    html = f"<html><body><article><p>{PARAGRAPH}</p>{table}</article></body></html>"
    web = FakeWeb({URL: html_response(html)})

    result = read(web)

    assert "312 metres" in result.text


def test_comments_are_dropped():
    comments = "<div class='comments'><p>" + "Great post, but I think it is 500 metres tall. " * 5 + "</p></div>"
    html = f"<html><body><article><p>{PARAGRAPH}</p></article>{comments}</body></html>"
    web = FakeWeb({URL: html_response(html)})

    result = read(web)

    assert "Eiffel Tower" in result.text
    assert "500 metres" not in result.text


def test_sends_honest_user_agent():
    web = FakeWeb({URL: html_response(page(PARAGRAPH))})

    read(web)

    assert web.requests[0].headers["User-Agent"] == READER_USER_AGENT


def test_create_client_settings():
    client = create_client()

    assert client.headers["User-Agent"] == READER_USER_AGENT
    assert client.follow_redirects is False
    assert client.timeout.read == PAGE_TIMEOUT_SECONDS


# --- encoding ---


def test_non_utf8_page_uses_header_charset():
    html = page(PARAGRAPH, "Café prices start at €5.")
    response = httpx.Response(
        200, headers={"content-type": "text/html; charset=windows-1252"}, content=html.encode("cp1252")
    )
    web = FakeWeb({URL: response})

    result = read(web)

    assert "Café prices start at €5." in result.text


def test_wrong_bytes_for_header_charset_do_not_raise():
    # 0x81 is undefined in windows-1252; errors="replace" keeps the rest of the page.
    content = page(PARAGRAPH).encode("cp1252") + b"<p>bad byte \x81 here</p>"
    response = httpx.Response(200, headers={"content-type": "text/html; charset=windows-1252"}, content=content)
    web = FakeWeb({URL: response})

    result = read(web)

    assert result.error is None
    assert "Eiffel Tower" in result.text


def test_unknown_header_charset_falls_back_to_raw_bytes():
    html = page(PARAGRAPH, "Plain text.")
    response = httpx.Response(
        200, headers={"content-type": "text/html; charset=no-such-charset"}, content=html.encode("utf-8")
    )
    web = FakeWeb({URL: response})

    result = read(web)

    assert result.error is None
    assert "Plain text." in result.text


def test_xhtml_with_xml_encoding_declaration():
    html = (
        '<?xml version="1.0" encoding="windows-1252"?>\n'
        '<html xmlns="http://www.w3.org/1999/xhtml"><head><title>t</title></head><body><article>'
        f"<p>{PARAGRAPH}</p><p>Café prices start at €5.</p></article></body></html>"
    )
    response = httpx.Response(
        200,
        headers={"content-type": "application/xhtml+xml; charset=windows-1252"},
        content=html.encode("cp1252"),
    )
    web = FakeWeb({URL: response})

    result = read(web)

    assert result.error is None
    assert "Café prices start at €5." in result.text


# --- refused URLs ---


def test_url_not_from_search_is_refused_without_request():
    web = FakeWeb({})

    result = read(web, "https://evil.example/page", allowed=[URL])

    assert result.error == reader.REFUSED_NOT_FROM_SEARCH
    assert result.text == ""
    assert web.requests == []


def test_match_ignores_surrounding_spaces():
    web = FakeWeb({URL: html_response(page(PARAGRAPH))})

    result = read(web, f"  {URL} ", allowed=[f"{URL}\n"])

    assert result.error is None
    assert result.url == URL


@pytest.mark.parametrize("similar", [URL + "/", "https://EXAMPLE.com/tower", "http://example.com/tower"])
def test_similar_url_is_refused(similar):
    web = FakeWeb({})

    result = read(web, similar, allowed=[URL])

    assert result.error == reader.REFUSED_NOT_FROM_SEARCH
    assert web.requests == []


def test_non_http_scheme_is_refused_without_request():
    web = FakeWeb({})

    result = read(web, "ftp://example.com/file.html")

    assert result.error == reader.REFUSED_SCHEME
    assert web.requests == []


@pytest.mark.parametrize("bad_url", ["http://[bad", "http://ex\x00ample.com/"])
def test_malformed_url_gives_error_not_exception(bad_url):
    web = FakeWeb({})

    result = read(web, bad_url)

    assert result.error.startswith("Invalid URL")
    assert web.requests == []


# --- HTTP status ---


@pytest.mark.parametrize("status", [401, 403, 429, 451])
def test_blocked_status(status):
    web = FakeWeb({URL: html_response(page(PARAGRAPH), status=status)})

    result = read(web)

    assert result.error.startswith("Blocked")
    assert str(status) in result.error
    assert result.text == ""


@pytest.mark.parametrize("status", [404, 500, 503])
def test_other_http_error(status):
    web = FakeWeb({URL: html_response("<html></html>", status=status)})

    result = read(web)

    assert result.error.startswith(f"HTTP error {status}")


@pytest.mark.parametrize("status", [302, 304])
def test_redirect_status_without_location_is_http_error(status):
    web = FakeWeb({URL: httpx.Response(status)})

    result = read(web)

    assert result.error.startswith(f"HTTP error {status}")
    assert len(web.requests) == 1


@pytest.mark.parametrize("status", [300, 304])
def test_3xx_that_is_not_a_redirect_is_http_error_even_with_location(status):
    web = FakeWeb({URL: redirect("https://example.com/other", status)})

    result = read(web)

    assert result.error.startswith(f"HTTP error {status}")
    assert len(web.requests) == 1


# --- redirects ---


def test_follows_relative_redirect():
    target = "https://example.com/new-tower"
    web = FakeWeb({URL: redirect("/new-tower", 301), target: html_response(page(PARAGRAPH))})

    result = read(web)

    assert result.error is None
    assert "Eiffel Tower" in result.text
    assert result.url == URL  # the URL the agent asked for
    assert [str(request.url) for request in web.requests] == [URL, target]


def test_too_many_redirects():
    routes = {f"https://example.com/{n}": redirect(f"/{n + 1}") for n in range(PAGE_MAX_REDIRECTS + 1)}
    routes[f"https://example.com/{PAGE_MAX_REDIRECTS + 1}"] = html_response(page(PARAGRAPH))
    web = FakeWeb(routes)

    result = read(web, "https://example.com/0")

    assert result.error == reader.TOO_MANY_REDIRECTS
    assert len(web.requests) == PAGE_MAX_REDIRECTS + 1


def test_exactly_max_redirects_is_allowed():
    routes = {f"https://example.com/{n}": redirect(f"/{n + 1}") for n in range(PAGE_MAX_REDIRECTS)}
    routes[f"https://example.com/{PAGE_MAX_REDIRECTS}"] = html_response(page(PARAGRAPH))
    web = FakeWeb(routes)

    result = read(web, "https://example.com/0")

    assert result.error is None


def test_redirect_to_non_http_scheme_is_refused():
    web = FakeWeb({URL: redirect("ftp://example.com/file.html")})

    result = read(web)

    assert result.error == reader.REFUSED_SCHEME
    assert len(web.requests) == 1


def test_redirect_to_malformed_url_gives_error():
    web = FakeWeb({URL: redirect("http://[bad")})

    result = read(web)

    assert result.error is not None
    assert result.error.startswith("Invalid URL")
    assert len(web.requests) == 1


def test_redirect_location_httpx_cannot_parse_gives_error():
    # httpx itself rejects this Location inside send() and raises RemoteProtocolError.
    web = FakeWeb({URL: redirect("http://ex\x7fample.com/")})

    result = read(web)

    assert result.error.startswith("Network error")
    assert "location header" in result.error
    assert len(web.requests) == 1


# --- content type and size ---


@pytest.mark.parametrize("content_type", ["application/pdf", "application/json", ""])
def test_not_html(content_type):
    headers = {"content-type": content_type} if content_type else {}
    web = FakeWeb({URL: httpx.Response(200, headers=headers, content=b"%PDF-1.7")})

    result = read(web)

    assert result.error.startswith("Not an HTML page")


def test_html_content_type_with_upper_case_is_accepted():
    web = FakeWeb({URL: html_response(page(PARAGRAPH), content_type="Text/HTML; charset=UTF-8")})

    assert read(web).error is None


def test_too_large_while_streaming_is_not_parsed(monkeypatch):
    def chunks():
        for _ in range(3):
            yield b"<p>" + b"x" * (PAGE_MAX_BYTES // 2) + b"</p>"

    response = httpx.Response(200, headers={"content-type": HTML}, content=chunks())
    web = FakeWeb({URL: response})
    extract_calls = []
    monkeypatch.setattr(reader, "extract_text", lambda *args: extract_calls.append(args) or "text")

    result = read(web)

    assert result.error == reader.TOO_LARGE
    assert extract_calls == []


def test_too_large_content_length_is_refused_before_reading(monkeypatch):
    def body():
        raise AssertionError("the body must not be read")
        yield b""

    response = httpx.Response(
        200, headers={"content-type": HTML, "content-length": str(PAGE_MAX_BYTES + 1)}, content=body()
    )
    web = FakeWeb({URL: response})

    result = read(web)

    assert result.error == reader.TOO_LARGE


def test_empty_page_has_no_readable_text():
    web = FakeWeb({URL: html_response("<html><body><div></div></body></html>")})

    result = read(web)

    assert result.error == reader.NO_TEXT
    assert result.text == ""


# --- time and network ---


def test_httpx_timeout():
    web = FakeWeb({URL: httpx.ReadTimeout("timed out")})

    result = read(web)

    assert result.error == reader.TIMEOUT_MESSAGE


def test_network_error():
    web = FakeWeb({URL: httpx.ConnectError("connection refused")})

    result = read(web)

    assert result.error.startswith("Network error")
    assert "connection refused" in result.error


def test_deadline_between_chunks(clock):
    def slow_chunks():
        yield page(PARAGRAPH).encode("utf-8")
        clock.now += PAGE_TIMEOUT_SECONDS + 1
        yield b"<p>more</p>"

    web = FakeWeb({URL: httpx.Response(200, headers={"content-type": HTML}, content=slow_chunks())})

    result = read(web)

    assert result.error == reader.TIMEOUT_MESSAGE
    assert result.text == ""


def test_deadline_between_redirects(clock):
    requests = []

    def handle(request: httpx.Request) -> httpx.Response:
        requests.append(request)
        clock.now += PAGE_TIMEOUT_SECONDS + 1  # the first hop uses up all the time
        return redirect("https://example.com/new")

    client = httpx.Client(transport=httpx.MockTransport(handle))

    result = read_page(client, URL, [URL])

    assert result.error == reader.TIMEOUT_MESSAGE
    assert len(requests) == 1


def test_request_timeout_is_not_longer_than_time_left(clock):
    seen_timeouts = []

    def handle(request: httpx.Request) -> httpx.Response:
        seen_timeouts.append(request.extensions["timeout"]["read"])
        if str(request.url) == URL:
            clock.now += 10
            return redirect("https://example.com/new")
        return html_response(page(PARAGRAPH))

    client = httpx.Client(transport=httpx.MockTransport(handle))

    result = read_page(client, URL, [URL])

    assert result.error is None
    assert seen_timeouts == [PAGE_TIMEOUT_SECONDS, PAGE_TIMEOUT_SECONDS - 10]


# --- programming errors are not hidden ---


def test_programming_error_is_not_hidden(monkeypatch):
    def broken(*args):
        raise TypeError("bug in our code")

    monkeypatch.setattr(reader, "extract_text", broken)
    web = FakeWeb({URL: html_response(page(PARAGRAPH))})

    with pytest.raises(TypeError):
        read(web)
