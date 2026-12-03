# rpgmakerweb-grab

An ArchiveTeam-style warrior pipeline for
[forums.rpgmakerweb.com](https://forums.rpgmakerweb.com/) (RPG Maker
Forums), a XenForo-based community. Companion seeder: `rpgmakerweb-items`.
This is a new, independent project proposal -- it has not gone through
ArchiveTeam's review process.

## Why this, why now

On 2026-06-15, the forum's operator announced it will be **permanently
deleted on 2026-12-11**. Its own Closure FAQ states plainly: "there are
currently no plans to provide a public archive or backup of the current
forum" -- no data export, no read-only preservation, attachments
included. 14 years of plugin releases, tutorials, and troubleshooting
threads will be gone with no company-provided way back.

Checked directly, not assumed: ArchiveTeam's own wiki/IRC indicates
ArchiveTeam "has agreed to assist in archiving RMW" but "won't begin the
archival process until after the forum goes read-only" -- which, given
the forum is scheduled for outright *deletion* on 2026-12-11 rather than
an indefinite read-only period, may not leave enough runway for an
official effort to run at full scale. Several independent community crawl
efforts are already underway (at least 3 separate bot-crawler projects
per the forum's own "What YOU need to do before the Forum Shuts Down!"
thread, plus a public `imraf/rpgmakerweb-archive` GitHub repo), but none
of them are WARC-based or coordinated with ArchiveTeam's own tooling and
Internet Archive upload path. This project exists to have a real, tested,
ArchiveTeam-style pipeline -- real WARCs, the real tracker/rsync protocol,
the real seesaw-kit warrior appliance -- ready to run at volunteer scale
well before the deadline, independent of whether/when an official
ArchiveTeam project starts.

## Scope

Every thread's full post history (every post across every page, each with
its real author, a real Unix timestamp, body content, and every
attachment it embeds) via plain, public, server-rendered HTML -- no login
needed to read, confirmed live end to end (thread pages, attachment
downloads, and the site's own sitemap are all served HTTP 200 to a plain,
unauthenticated request). `robots.txt` Disallows everything for every
user agent except Googlebot/-image/-mobile; ArchiveTeam's own
long-standing policy (see "Obstacles" on the wiki) is that robots.txt
does not bind archival preservation crawling the way it binds commercial/
SEO crawlers, so this project does not consult it, the same convention
every project in this warrior family follows.

External links found in post content are also collected (`outlinks` --
candidates for ArchiveTeam's **URLs** project, tracker `urls`, IA
collection `archiveteam_urls` -- not the older, unrelated URLTeam project
-- see `rmwcore.extract_outlinks()`). ArchiveTeam's real, official
`*-grab` projects feed these into the URLs project automatically, at
archive time, via a live backfeed API
(`POST https://v1.api.tracker.archiveteam.org/backfeed/legacy/<key>`, confirmed
directly from `deviantart-grab`/`reddit-grab`/`subscene-grab`/
`bufftoon-grab`/`youtube-grab`'s own source) -- this pipeline implements
the identical mechanism (`warcutil.submit_backfeed()`, wired in via
`RMW_URLS_BACKFEED_KEY`), but ships it **off by default**, because `<key>`
is a project-and-queue-specific credential only ArchiveTeam issues once a
project is actually registered, and this one isn't. Without a key,
outlinks fall back to the sidecar/WARC `resource` record they've always
gotten.

## How it works

Traced live against the real site, not guessed:

```
GET /threads/<id>/                   redirects (301) to the canonical
                                      slugged url -- a thread only needs
                                      to be identified by its numeric id
GET /threads/<slug>.<id>/page-<n>    one page of a thread's posts
GET /attachments/<name>.<id>/        an attached file's real bytes, no
                                      login needed despite XenForo's own
                                      documented ability to gate this
```

A nonexistent thread id returns a real HTTP 404 ("Oops! We ran into some
problems.") -- no "always 200" anti-pattern to work around.

**Two real, confirmed-live XenForo quirks this project specifically
guards against** (see `rmwcore.py`'s docstrings for the full detail):

* Every post's own outer `<article class="message message--post">`
  contains a SECOND, inner `<article class="message-body">`, and a quoted
  reply's own content nests further `<div>`s -- a naive non-greedy regex
  match truncates at the first, innermost closing tag either way, losing
  most of a post's real content or everything in a quote after
  "SomeUser said:". This project scans for the real matching close tag by
  tracking nesting depth instead.
* The same attachment is routinely referenced twice within one post,
  under two different URL forms (a full descriptive-slug form an inline
  image embeds, and a bare `/attachments/<id>/` form a "View attachment"
  quick-link uses, which 301-redirects to the first) -- deduped on the
  server's own post-redirect url, not the url requested, so this doesn't
  silently store the identical bytes twice.

Thread ids are not discovered by this pipeline itself -- see
`rpgmakerweb-items`'s README for how the site's own complete, authoritative
`/sitemap.xml` is used instead of a page-by-page forum walk.

### Before you run this: concurrency and IP visibility

Running this exposes your IP to forums.rpgmakerweb.com and to whatever
tracker/rsync target you configure, same as any crawler. Given the real
deadline (2026-12-11) and the real scale (~152,000 threads confirmed live
via the site's own sitemap as of 2026-12-02), running this at real warrior
concurrency across many volunteers is the point -- a single machine will
not finish this corpus alone in the time remaining.

## Setup instructions

### Docker (recommended)

```
docker build -t rpgmakerweb-grab .
docker run rpgmakerweb-grab --concurrent 2 YOURNICKHERE
```

### Without Docker

```
pip install -r requirements.txt
python3 -c "import sysconfig,shutil; p=sysconfig.get_paths()['purelib']; \
  shutil.copy('_py310_compat.py', p); \
  open(p+'/_py310_compat.pth','w').write('import _py310_compat')"
run-pipeline --concurrent 2 pipeline.py YOURNICKHERE
```

### Optional: live outlinks submission to ArchiveTeam's URLs project

Unset by default -- outlinks stay sidecar/WARC-only. If this project is
ever registered with ArchiveTeam and issued its own backfeed key for the
URLs project's queue (see "Scope" above for what that key actually is and
why a real one can't be hardcoded here), set it to turn on live,
per-batch submission:

```
export RMW_URLS_BACKFEED_KEY="urls-the-real-key-archiveteam-issued-this-project"
```

Never set this to another project's real key (e.g. deviantart-grab's own,
visible in its public source) -- that submits this project's discovered
outlinks into a live production queue under someone else's project
identity, without authorization.

## Tests

```
pip install warcio zstandard
python3 tests/test_core.py tests/test_pipeline.py
```

Fully offline (mocked HTML responses, stubbed seesaw).

## Other problems

* **Member profile pages** (`/members/<id>/`) are not archived by this
  project -- the sitemap lists roughly 240,000 of them alongside the
  ~152,000 real threads, but a profile carries far less unique,
  irreplaceable content than a thread (mostly just a join date and post
  count) and was judged out of scope given the real time pressure. A
  future version could add a `profile:<id>` item type using the same
  sitemap-based discovery `rpgmakerweb-items` already does.
* **Forum/category listing pages** are not archived as their own item
  type either (see `rmwcore.archive_forum_page()`, kept only as a
  fallback/completeness check) -- the sitemap-driven `thread:<id>`
  discovery already reaches every real thread without needing to walk a
  forum's own paginated listing first.
* **No real tracker, channel, or project id.** `rpgmakerweb-items`'s
  output is a seed file an ArchiveTeam admin (or any volunteer running
  their own tracker) would need to load into a real tracker queue.

## License

MIT.
