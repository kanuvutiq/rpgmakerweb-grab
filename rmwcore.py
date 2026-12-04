"""rmwcore.py - archives one forums.rpgmakerweb.com (RPG Maker Forums, a
XenForo-based community running since 2012 -- the "RPG Maker Web" forum
itself traces back to 2000-era precursors) thread or forum thread-listing
page, via plain server-rendered HTML -- no login needed to read.

Why this, why now: on 2026-06-15, the forum's operator announced it will be
permanently deleted on 2026-12-11, explicitly stating in its own Closure FAQ
that "there are currently no plans to provide a public archive or backup of
the current forum" -- no data export, no read-only preservation, attachments
included. ArchiveTeam has indicated it will help once the forum goes
read-only, which may not leave enough runway before deletion; several
independent community crawl efforts exist but are not coordinated or
WARC-based. This project exists to have a real, tested, ArchiveTeam-style
pipeline ready to run at warrior scale before the 2026-12-11 deadline.

Traced live, not guessed:

  GET /threads/<id>/                 redirects (301) to the canonical
                                      slugged URL
                                      (/threads/<slug>.<id>/) -- so a
                                      thread only needs to be identified by
                                      its numeric id, immune to slug
                                      changes/omissions.
  GET /threads/<slug>.<id>/page-<n>   one page of a thread's posts (each a
                                      `message message--post` block: author,
                                      a real ISO-8601 `datetime`, body HTML,
                                      inline attachment images). The highest
                                      `pageNav-page` link gives the real
                                      last page number; a thread with only
                                      one page has no pager at all.
  GET /forums/<slug>.<id>/page-<n>    one page of a forum's thread listing
                                      (same `pageNav-page` convention),
                                      only used by this project as a
                                      fallback/completeness check -- the
                                      real, complete, authoritative thread-id
                                      list comes from the site's own
                                      sitemap.xml (see rpgmakerweb_items.py).
  GET /attachments/<name>.<id>/      an attached file's real bytes,
                                      confirmed live to need no login
                                      (`Content-Disposition: inline`,
                                      real `Content-Type`, HTTP 200)
                                      despite XenForo's own documented
                                      ability to gate attachment downloads
                                      behind registration -- not enabled
                                      here.

A nonexistent thread id returns a real HTTP 404 ("Oops! We ran into some
problems.") -- no "always 200" anti-pattern to work around. `robots.txt`
Disallows everything for every user agent except Googlebot/-image/-mobile;
ArchiveTeam's own long-standing policy (see Obstacles on the wiki) is that
robots.txt does not bind archival preservation crawling the way it binds
commercial/SEO crawlers, so this project does not consult it, the same
convention every project in this warrior family follows.
"""
import html
import http.client
import os
import re
import time
import urllib.error
import urllib.parse
import urllib.request

import warcutil

BASE = "https://forums.rpgmakerweb.com"
_INTERNAL_DOMAINS = ("rpgmakerweb.com",)
_OUTLINK_RE = re.compile(r'https?://[^\s<>"\')\]]+')
UA = ("Mozilla/5.0 (compatible; rpgmakerweb-grab/1.0; "
     "+https://github.com/snavorious/rpgmakerweb-grab)")

NOT_FOUND_TITLE_RE = re.compile(r"<title>Oops! We ran into some problems\.")
MESSAGE_OPEN_RE = re.compile(
    r'<article([^>]*class="message message--post[^"]*"[^>]*)>')
AUTHOR_RE = re.compile(r'data-author="([^"]*)"')
POST_ID_RE = re.compile(r'id="js-post-(\d+)"')
TIME_RE = re.compile(r'<time[^>]*datetime="([^"]*)"[^>]*data-time="(\d+)"')
BBWRAPPER_OPEN_RE = re.compile(r'<div class="bbWrapper">')
ATTACHMENT_URL_RE = re.compile(
    r'(https?://forums\.rpgmakerweb\.com/attachments/[^"\'\s]+)')
TITLE_RE = re.compile(r'<h1 class="p-title-value">(.*?)</h1>', re.DOTALL)
FORUM_BREADCRUMB_RE = re.compile(
    r'<a href="/forums/([A-Za-z0-9_.\-]+)\.(\d+)/"[^>]*itemprop="item"')
PAGE_NAV_LAST_RE = re.compile(
    r'class="pageNav-page [^"]*"><a[^>]*>(\d+)</a>')
THREAD_ROW_RE = re.compile(
    r'<div class="structItem-title">\s*<a href="/threads/[A-Za-z0-9_.\-]*\.(\d+)/"')


def http_get(url, headers=None, retries=4, timeout=60, backoff=3.0):
    """GET returning (status, body_bytes, headers_dict, text, final_url).
    Never raises on a plain HTTP error status -- only on a genuine network
    failure after retries. `final_url` is the post-redirect URL (a thread's
    canonical slugged address, when fetched by numeric id alone)."""
    hdrs = {"User-Agent": UA, "Accept": "text/html"}
    if headers:
        hdrs.update(headers)
    parsed = urllib.parse.urlsplit(url)
    path = parsed.path or "/"
    if parsed.query:
        path += "?" + parsed.query
    request_line = "GET %s HTTP/1.1" % path
    request_headers = ([("Host", parsed.netloc)] + list(hdrs.items())
                       + [("Accept-Encoding", "identity"), ("Connection", "close")])

    last_exc = None
    for attempt in range(retries):
        try:
            req = urllib.request.Request(url, headers=hdrs)
            try:
                resp = urllib.request.urlopen(req, timeout=timeout)
            except urllib.error.HTTPError as exc:
                resp = exc
            with resp:
                body = resp.read()
                status = resp.code if hasattr(resp, "code") else resp.status
                hd = dict(resp.headers)
                reason = getattr(resp, "reason", "") or ""
                lines = ["HTTP/1.1 %s %s" % (status, reason)]
                for k, v in resp.headers.items():
                    lines.append("%s: %s" % (k, v))
                hd["__raw_head__"] = ("\r\n".join(lines) + "\r\n\r\n").encode(
                    "utf-8", "replace")
                hd["__request_line__"] = request_line
                hd["__request_headers__"] = request_headers
                try:
                    hd["__ip__"] = resp.fp.raw._sock.getpeername()[0]
                except Exception:
                    hd["__ip__"] = None
                ctype = hd.get("Content-Type", "")
                text = (body.decode("utf-8", "replace")
                       if "text" in ctype or "html" in ctype or not ctype
                       else None)
                final_url = resp.geturl()
                return status, body, hd, text, final_url
        except (urllib.error.URLError, TimeoutError, OSError,
               http.client.HTTPException) as exc:
            last_exc = exc
            if attempt + 1 < retries:
                time.sleep(backoff * (attempt + 1))
    raise last_exc


def _record(warc, rtype, url, body, hdrs, ctype="text/html; charset=UTF-8"):
    if warc is None:
        return None
    return warc.write_record(rtype, url, body, ctype,
                             http_head=hdrs.get("__raw_head__"),
                             ip=hdrs.get("__ip__"),
                             request_line=hdrs.get("__request_line__"),
                             request_headers=hdrs.get("__request_headers__"))


def fetch_attachment(url, warc=None, log=print, seen_attachments=None):
    """Fetch one attachment's real bytes (confirmed live: no login needed).
    `seen_attachments`, when given, is a dict the caller owns across a
    whole batch: a url already in it gets a WARC `revisit` record instead
    of a second fetch, the same convention this warrior family's
    gaia-grab/tieba-grab/newsmth-grab siblings use for repeated images.

    Deduped by the server's own post-redirect URL, not the url requested:
    a real, confirmed-live XenForo quirk is that the SAME attachment is
    often referenced twice within one post under two different URL forms
    -- the full descriptive-slug form an inline image embeds, and a bare
    `/attachments/<id>/` form a "View attachment" quick-link uses, the
    second of which 301-redirects to the first. Deduping on the requested
    url alone would silently re-download and re-store the identical bytes
    a second time under the first form's url."""
    status, body, hdrs, _text, final_url = http_get(url)
    if seen_attachments is not None and final_url in seen_attachments:
        prior = seen_attachments[final_url]
        if warc and prior:
            warc.write_revisit(url, url, prior["date"], prior["digest"])
        return url if prior else None
    if status != 200:
        if seen_attachments is not None:
            seen_attachments[final_url] = None
        return None
    ctype = hdrs.get("Content-Type", "application/octet-stream")
    date_id = _record(warc, "response", url, body, hdrs, ctype)
    if seen_attachments is not None and date_id:
        seen_attachments[final_url] = {"date": date_id[0],
                                      "digest": warcutil.sha1_digest(body)}
    return url


def extract_outlinks(texts):
    """Same convention as this warrior family's tstorage.info/bowlroll.net/
    deviantart.com siblings: external links found in post content --
    candidates for ArchiveTeam's URLs project (tracker `urls`; NOT the
    unrelated URLTeam project). Collected only; getting them INTO that
    project automatically needs a project-specific backfeed key this
    project doesn't have -- see warcutil.submit_backfeed's docstring and
    pipeline.py's RMW_URLS_BACKFEED_KEY."""
    seen, out = set(), []
    for text in texts:
        if not text:
            continue
        for url in _OUTLINK_RE.findall(text):
            url = url.rstrip(").,;:!?’'\"")
            # A real, confirmed live crash found on this warrior family's
            # newsmth-grab sibling: some real free text produces a
            # URL-shaped substring urlsplit() raises ValueError on
            # ("Invalid IPv6 URL") rather than just finding no hostname.
            # Never let failing to extract one outlink abort the whole
            # archive.
            try:
                host = (urllib.parse.urlsplit(url).hostname or "").lower()
            except ValueError:
                continue
            if not host or any(host == d or host.endswith("." + d)
                              for d in _INTERNAL_DOMAINS):
                continue
            if url not in seen:
                seen.add(url)
                out.append(url)
    return out


def write_outlinks_sidecar(page_url, outlinks, out_dir, name_prefix, warc):
    if not outlinks:
        return
    path = os.path.join(out_dir, name_prefix + ".outlinks.txt")
    with open(path, "w", encoding="utf-8") as fh:
        fh.write("\n".join(outlinks) + "\n")
    if warc:
        body = ("\n".join(outlinks) + "\n").encode("utf-8")
        warc.write_record("resource", page_url + "#outlinks.txt", body,
                          "text/plain")


def _extract_balanced(text, tag, content_start):
    """Returns the inner HTML of a `<tag ...>` whose opening tag's `>` ends
    at `content_start`, scanning for the matching `</tag>` by tracking
    nesting depth. Two real, confirmed-live needs for this: a quoted
    reply's `bbWrapper` nests further `<div>`s (XenForo's own
    `bbCodeBlock-title`/`-content`/`-expandContent` quote markup), and
    every post's own outer `<article class="message message--post">`
    itself contains a SECOND, inner `<article class="message-body ...">`
    -- either way, a plain non-greedy `(.*?)</tag>` stops at the first,
    innermost closing tag, truncating everything real after it (for a
    quote: everything after "SomeUser said:"; for a whole post: most of
    the post's own markup, including its real bbWrapper content)."""
    open_marker = "<" + tag
    close_marker = "</" + tag + ">"
    depth = 1
    pos = content_start
    while depth > 0:
        next_open = text.find(open_marker, pos)
        next_close = text.find(close_marker, pos)
        if next_close == -1:
            return text[content_start:]
        if next_open != -1 and next_open < next_close:
            depth += 1
            pos = next_open + len(open_marker)
        else:
            depth -= 1
            pos = next_close + len(close_marker)
    return text[content_start:pos - len(close_marker)]


def _last_page_number(html_text):
    pages = [int(n) for n in PAGE_NAV_LAST_RE.findall(html_text)]
    return max(pages) if pages else 1


def parse_posts(html_text):
    """Every real post on one thread page: author, a real Unix timestamp,
    and body HTML (tags stripped, entities unescaped) plus any attachment
    URLs it embeds."""
    posts = []
    for m0 in MESSAGE_OPEN_RE.finditer(html_text):
        attrs = m0.group(1)
        block = _extract_balanced(html_text, "article", m0.end())
        m = AUTHOR_RE.search(attrs)
        author = m.group(1) if m else None
        m = POST_ID_RE.search(attrs)
        post_id = m.group(1) if m else None
        m = TIME_RE.search(block)
        timestamp = int(m.group(2)) if m else None
        m = BBWRAPPER_OPEN_RE.search(block)
        if m:
            raw = _extract_balanced(block, "div", m.end())
            content = html.unescape(re.sub(r"<[^>]+>", " ", raw)).strip()
            content = re.sub(r"\s+", " ", content)
        else:
            raw, content = "", ""
        attachments = list(dict.fromkeys(ATTACHMENT_URL_RE.findall(raw)))
        posts.append({
            "id": post_id, "author": author, "timestamp": timestamp,
            "content": content, "attachments": attachments,
        })
    return posts


def archive_thread(thread_id, out_dir=None, warc=None, delay=0.0, log=print,
                   max_pages=2000, seen_attachments=None):
    """Archive one thread: every page of posts, plus every real attachment
    those posts embed. `thread_id` is the bare numeric id -- the slug is
    recovered from the server's own 301 redirect, so a stale/renamed slug
    never matters."""
    if seen_attachments is None:
        seen_attachments = {}
    rec = {"id": thread_id, "status": None, "page_url": None, "title": None,
          "forum": None, "posts": [], "pages_fetched": 0, "total_pages": None,
          "attachment_paths": [], "outlinks": []}

    url = "%s/threads/%s/" % (BASE, thread_id)
    status, body, hdrs, text, final_url = http_get(url)
    _record(warc, "response", url, body, hdrs)
    if status == 404 or (text and NOT_FOUND_TITLE_RE.search(text)):
        rec["status"] = "not_found"
        return rec
    if status != 200:
        rec["status"] = "http_%d" % status
        return rec

    page_url = final_url
    rec["page_url"] = page_url
    m = TITLE_RE.search(text)
    rec["title"] = html.unescape(m.group(1)).strip() if m else None
    m = FORUM_BREADCRUMB_RE.search(text)
    if m:
        rec["forum"] = {"slug": m.group(1), "id": int(m.group(2))}
    log("thread %s: %s" % (thread_id, rec["title"]))

    total_pages = _last_page_number(text)
    rec["total_pages"] = total_pages

    page = 1
    while True:
        rec["posts"].extend(parse_posts(text))
        rec["pages_fetched"] += 1
        if rec["pages_fetched"] >= min(total_pages, max_pages):
            break
        page += 1
        if delay:
            time.sleep(delay)
        page_fetch_url = page_url.rstrip("/") + ("/page-%d" % page)
        status, body, hdrs, text, _final = http_get(page_fetch_url)
        _record(warc, "response", page_fetch_url, body, hdrs)
        if status != 200:
            log("  page %d: http %d, stopping" % (page, status))
            break

    for post in rec["posts"]:
        for att_url in post["attachments"]:
            if delay:
                time.sleep(delay)
            path = fetch_attachment(att_url, warc=warc, log=log,
                                    seen_attachments=seen_attachments)
            if path:
                rec["attachment_paths"].append(path)

    rec["outlinks"] = extract_outlinks(p["content"] for p in rec["posts"])
    if out_dir:
        write_outlinks_sidecar(page_url, rec["outlinks"], out_dir,
                              "thread_%s" % thread_id, warc)

    rec["status"] = ("archived_partial" if rec["pages_fetched"] < total_pages
                     else "archived")
    return rec


def archive_forum_page(forum_id, page, warc=None, delay=0.0, log=print):
    """One page of a forum's thread listing -- a fallback/completeness
    check only; the authoritative thread-id list is the site's own
    sitemap.xml (see rpgmakerweb_items.py). Returns
    (status, thread_ids, total_pages)."""
    url = "%s/forums/%s/" % (BASE, forum_id)
    if page > 1:
        url += "page-%d" % page
    status, body, hdrs, text, _final = http_get(url)
    _record(warc, "response", url, body, hdrs)
    if status != 200:
        return status, [], 1
    ids = list(dict.fromkeys(int(i) for i in THREAD_ROW_RE.findall(text)))
    return status, ids, _last_page_number(text)
