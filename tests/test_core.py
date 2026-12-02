#!/usr/bin/env python3
"""Unit tests for rmwcore.py (no network needed)."""
import os
import sys
import tempfile

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), os.pardir))
import rmwcore
import warcutil
from warcutil import WarcWriter

# Trimmed but structurally real HTML, matching what forums.rpgmakerweb.com's
# own XenForo pages actually render -- see rmwcore.py's module docstring
# for where this was confirmed live. Each post is its own outer
# `<article class="message message--post">`, which itself nests a SECOND,
# inner `<article class="message-body ...">` -- a real, confirmed-live
# structure this fixture reproduces deliberately, since a naive
# non-greedy `(.*?)</article>` would truncate at that inner article's own
# close tag.
FAKE_THREAD_PAGE_1 = (
    '<html><head><title>RPG Maker Forums</title></head><body>'
    '<h1 class="p-title-value">Test Thread Title</h1>'
    '<div class="p-breadcrumbs"><a href="/forums/general-discussion.16/" '
    'itemprop="item">General Discussion</a></div>'
    '<article class="message message--post js-post is-first  "\n'
    '\tdata-author="TestUser"\n'
    '\tdata-content="post-1001"\n'
    '\tid="js-post-1001">\n'
    '<div class="message-inner"><div class="message-cell message-cell--main">'
    '<div class="message-attribution-main"><a><time class="u-dt" '
    'datetime="2026-01-01T00:00:00+0900" data-time="1735689600" '
    'itemprop="datePublished">Jan 1, 2026</time></a></div>'
    '<article class="message-body js-selectToQuote">'
    '<div class="bbWrapper">Hi everyone, this is the OP.<br />'
    '<div class="bbCodeBlock bbCodeBlock--quote">'
    '<div class="bbCodeBlock-title">SomeoneElse said:</div>'
    '<div class="bbCodeBlock-content">quoted text here</div>'
    '</div>'
    'And this real sentence comes AFTER the nested quote divs -- a plain '
    'non-greedy match would have truncated before this.</div>'
    '</article></div></div></article>'
    '<article class="message message--post js-post  "\n'
    '\tdata-author="ReplyGuy"\n'
    '\tdata-content="post-1002"\n'
    '\tid="js-post-1002">\n'
    '<div class="message-inner"><div class="message-cell message-cell--main">'
    '<div class="message-attribution-main"><a><time class="u-dt" '
    'datetime="2026-01-01T01:00:00+0900" data-time="1735693200" '
    'itemprop="datePublished">Jan 1, 2026</time></a></div>'
    '<article class="message-body js-selectToQuote">'
    '<div class="bbWrapper">First reply, with an attachment: '
    '<div class="bbImageWrapper js-lbImage" title="x.png" '
    'data-src="https://forums.rpgmakerweb.com/attachments/x-png.5001/">'
    '<img src="https://forums.rpgmakerweb.com/attachments/x-png.5001/" '
    'class="bbImage" alt="x.png"></div></div>'
    '</article></div></div></article>'
    '<div class="block-outer--after"><div class="pageNav">'
    '<ul class="pageNav-main"><li class="pageNav-page pageNav-page--current ">'
    '<a>1</a></li><li class="pageNav-page "><a href="page-2">2</a></li>'
    '</ul></div></div>'
    '</body></html>'
)

FAKE_THREAD_PAGE_2 = (
    '<html><head><title>RPG Maker Forums</title></head><body>'
    '<h1 class="p-title-value">Test Thread Title</h1>'
    '<article class="message message--post js-post  "\n'
    '\tdata-author="ThirdUser"\n'
    '\tdata-content="post-1003"\n'
    '\tid="js-post-1003">\n'
    '<div class="message-inner"><div class="message-cell message-cell--main">'
    '<div class="message-attribution-main"><a><time class="u-dt" '
    'datetime="2026-01-01T02:00:00+0900" data-time="1735696800" '
    'itemprop="datePublished">Jan 1, 2026</time></a></div>'
    '<article class="message-body js-selectToQuote">'
    '<div class="bbWrapper">Second page reply. See https://example.com/real-link '
    'and also https://forums.rpgmakerweb.com/threads/other-thread.42/ '
    '(internal, not an outlink).</div>'
    '</article></div></div></article>'
    '</body></html>'
)

FAKE_NOT_FOUND_PAGE = (
    '<html><head><title>Oops! We ran into some problems. | RPG Maker '
    'Forums</title></head><body></body></html>'
)

FAKE_ATTACHMENT_BYTES = b"\x89PNG\r\n\x1a\n-fake-png-bytes"


def _fake_response(status, body, extra_headers=None):
    if isinstance(body, str):
        body = body.encode("utf-8")
    hdrs = {"__raw_head__": b"HTTP/1.1 %d X\r\n\r\n" % status,
           "__request_line__": "GET / HTTP/1.1",
           "__request_headers__": [("Host", "forums.rpgmakerweb.com")],
           "__ip__": "127.0.0.1"}
    if extra_headers:
        hdrs.update(extra_headers)
    return status, body, hdrs


def test_parse_posts_survives_nested_article_and_nested_quote_divs():
    """A real, confirmed-live XenForo structure: each post's outer
    `<article class="message message--post">` nests a SECOND, inner
    `<article class="message-body">`, and a quoted reply's own `bbWrapper`
    nests further `<div>`s -- either way, parsing must not stop at the
    first, innermost closing tag."""
    posts = rmwcore.parse_posts(FAKE_THREAD_PAGE_1)
    assert len(posts) == 2
    assert posts[0]["id"] == "1001"
    assert posts[0]["author"] == "TestUser"
    assert posts[0]["timestamp"] == 1735689600
    assert "AFTER the nested quote divs" in posts[0]["content"]
    assert posts[1]["author"] == "ReplyGuy"
    assert posts[1]["attachments"] == [
        "https://forums.rpgmakerweb.com/attachments/x-png.5001/"]
    print("test_core: parse_posts reads every post's real author/timestamp/"
          "content/attachments, surviving nested <article>s and a quote's "
          "own nested <div>s without truncating")


def test_last_page_number():
    assert rmwcore._last_page_number(FAKE_THREAD_PAGE_1) == 2
    assert rmwcore._last_page_number(FAKE_THREAD_PAGE_2) == 1
    print("test_core: _last_page_number reads the real last pageNav-page, "
          "or 1 when a thread has no pager at all")


def test_archive_thread_paginates_and_fetches_attachment():
    calls = []

    def fake_http_get(url, **kw):
        calls.append(url)
        if url == "https://forums.rpgmakerweb.com/threads/555/":
            return (200, FAKE_THREAD_PAGE_1.encode("utf-8"), {},
                    FAKE_THREAD_PAGE_1,
                    "https://forums.rpgmakerweb.com/threads/test-thread.555/")
        if url == "https://forums.rpgmakerweb.com/threads/test-thread.555/page-2":
            return (200, FAKE_THREAD_PAGE_2.encode("utf-8"), {},
                    FAKE_THREAD_PAGE_2,
                    "https://forums.rpgmakerweb.com/threads/test-thread.555/page-2")
        if url == "https://forums.rpgmakerweb.com/attachments/x-png.5001/":
            return (200, FAKE_ATTACHMENT_BYTES,
                    {"Content-Type": "image/png"}, None, url)
        raise AssertionError("unexpected request: %s" % url)

    real = rmwcore.http_get
    rmwcore.http_get = fake_http_get
    tmp = tempfile.mkdtemp()
    try:
        rec = rmwcore.archive_thread("555", out_dir=tmp, warc=None, delay=0,
                                     log=lambda *_: None)
    finally:
        rmwcore.http_get = real
    assert rec["status"] == "archived"
    assert rec["title"] == "Test Thread Title"
    assert rec["forum"] == {"slug": "general-discussion", "id": 16}
    assert rec["pages_fetched"] == 2
    assert rec["total_pages"] == 2
    assert len(rec["posts"]) == 3
    assert rec["attachment_paths"] == [
        "https://forums.rpgmakerweb.com/attachments/x-png.5001/"]
    assert rec["outlinks"] == ["https://example.com/real-link"]
    print("test_core: archive_thread paginates through every real page, "
          "fetches embedded attachments, and collects outlinks while "
          "excluding the thread's own internal links")


def test_archive_thread_not_found():
    def fake_http_get(url, **kw):
        return (404, FAKE_NOT_FOUND_PAGE.encode("utf-8"), {},
                FAKE_NOT_FOUND_PAGE, url)

    real = rmwcore.http_get
    rmwcore.http_get = fake_http_get
    try:
        rec = rmwcore.archive_thread("999999999", warc=None,
                                     log=lambda *_: None)
    finally:
        rmwcore.http_get = real
    assert rec["status"] == "not_found"
    print("test_core: archive_thread recognizes a real HTTP 404 as "
          "not_found")


def test_fetch_attachment_dedupes_across_two_url_forms():
    """A real, confirmed-live XenForo quirk: the same attachment is often
    referenced within one post under two different URL forms -- a full
    descriptive-slug form, and a bare `/attachments/<id>/` form that
    301-redirects to the first. Deduping on the requested url alone would
    silently re-download and re-store the identical bytes twice."""
    calls = []

    def fake_http_get(url, **kw):
        calls.append(url)
        final = "https://forums.rpgmakerweb.com/attachments/x-png.5001/"
        status, body, hdrs = _fake_response(
            200, FAKE_ATTACHMENT_BYTES, {"Content-Type": "image/png"})
        return status, body, hdrs, None, final

    tmp = tempfile.mkdtemp()
    warc = WarcWriter(os.path.join(tmp, "dedup.warc.gz"), compress="gzip")
    real = rmwcore.http_get
    rmwcore.http_get = fake_http_get
    seen = {}
    try:
        p1 = rmwcore.fetch_attachment(
            "https://forums.rpgmakerweb.com/attachments/x-png.5001/",
            warc=warc, seen_attachments=seen)
        p2 = rmwcore.fetch_attachment(
            "https://forums.rpgmakerweb.com/attachments/5001/",
            warc=warc, seen_attachments=seen)
    finally:
        rmwcore.http_get = real
        warc.close()
    assert p1 and p2
    assert len(calls) == 2   # both requested over the network...
    assert len(seen) == 1    # ...but only one real entry is kept
    print("test_core: fetch_attachment dedupes on the server's own "
          "post-redirect url, not the url requested, so the same "
          "attachment referenced two different ways isn't stored twice")


def test_extract_outlinks_survives_an_unparseable_url_shaped_string():
    """A real, confirmed live crash found on this warrior family's
    newsmth-grab sibling: urlsplit() can raise ValueError ('Invalid IPv6
    URL') on some real URL-shaped text instead of just finding no
    hostname. One bad match must not swallow the good match right after
    it either."""
    outlinks = rmwcore.extract_outlinks([
        "bad http://example.com·[FROM: 1.2.3.4] but good "
        "https://real.example/x",
    ])
    assert outlinks == ["https://real.example/x"]
    print("test_core: extract_outlinks skips an unparseable URL-shaped "
          "string instead of crashing, and still finds the good link "
          "after it")


def test_warc_output_shape():
    tmp = tempfile.mkdtemp()
    warc_path = os.path.join(tmp, "test.warc.gz")
    warc = WarcWriter(warc_path, compress="gzip")

    def fake_http_get(url, **kw):
        if url == "https://forums.rpgmakerweb.com/threads/555/":
            status, body, hdrs = _fake_response(200, FAKE_THREAD_PAGE_1)
            return (status, body, hdrs, FAKE_THREAD_PAGE_1,
                    "https://forums.rpgmakerweb.com/threads/test-thread.555/")
        if url == "https://forums.rpgmakerweb.com/threads/test-thread.555/page-2":
            status, body, hdrs = _fake_response(200, FAKE_THREAD_PAGE_2)
            return (status, body, hdrs, FAKE_THREAD_PAGE_2,
                    "https://forums.rpgmakerweb.com/threads/test-thread.555/page-2")
        if url == "https://forums.rpgmakerweb.com/attachments/x-png.5001/":
            status, body, hdrs = _fake_response(
                200, FAKE_ATTACHMENT_BYTES, {"Content-Type": "image/png"})
            return status, body, hdrs, None, url
        raise AssertionError("unexpected request: %s" % url)

    real = rmwcore.http_get
    rmwcore.http_get = fake_http_get
    try:
        rmwcore.archive_thread("555", out_dir=tmp, warc=warc, delay=0,
                               log=lambda *_: None)
    finally:
        rmwcore.http_get = real
        warc.close()

    import re as _re
    records = list(warcutil.read_records(warc_path))
    types_ = [_re.search(r"WARC-Type:\s*(\S+)", r[0]).group(1)
             for r in records]
    # page 1, page 2, the one embedded attachment, and the outlinks sidecar.
    assert types_ == (["warcinfo"] + ["response", "request"] * 3
                      + ["resource"]), types_
    print("test_core: archive_thread's real HTTP transactions (thread "
          "page, embedded attachment) are written as proper WARC "
          "response/request pairs")


def main():
    test_parse_posts_survives_nested_article_and_nested_quote_divs()
    test_last_page_number()
    test_archive_thread_paginates_and_fetches_attachment()
    test_archive_thread_not_found()
    test_fetch_attachment_dedupes_across_two_url_forms()
    test_extract_outlinks_survives_an_unparseable_url_shaped_string()
    test_warc_output_shape()
    print("test_core: all assertions passed")


if __name__ == "__main__":
    main()
