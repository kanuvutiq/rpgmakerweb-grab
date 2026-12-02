# Submission notes: rpgmakerweb-grab

## 0. Why this, why now

forums.rpgmakerweb.com, a XenForo community running since 2012 (the wider
RPG Maker Web community predates that), is scheduled for **permanent
deletion on 2026-12-11**. The operator's own Closure FAQ states plainly:
"there are currently no plans to provide a public archive or backup of
the current forum" -- no export, no read-only preservation, attachments
included.

This situation was found by researching ArchiveTeam's own wiki/Deathwatch
material for sites that are endangered, or that ArchiveBot/the existing
warrior fleet has not been able to fully cover. ArchiveTeam's own IRC/wiki
indicates it "has agreed to assist" but "won't begin the archival process
until after the forum goes read-only" -- a reasonable policy in general
(avoids racing a site's own final migration/export work), but one that,
paired with an outright *deletion* date rather than an indefinite
read-only period, may not leave much runway for an official effort to run
at full scale. This project exists so a real, tested, WARC-producing
pipeline is ready to run **before** that runway closes, independent of
when (or whether) an official project starts.

## 1. What this project is, in brief

Two repositories, the same two-stage shape every project in this warrior
family uses:

* `rpgmakerweb-items` (seeder): reads the site's own `/sitemap.xml`
  (a sitemap index over 8 gzip-compressed child sitemaps) and emits every
  real thread id it lists -- confirmed live, **151,920 distinct thread
  ids** as of 2026-12-02. No page-by-page forum walk is needed; the
  sitemap already IS the complete, authoritative list the site's own SEO
  crawling points at.
* `rpgmakerweb-grab` (this repo): consumes `thread:<id>` items and
  archives each thread's full post history (every page, every post's
  author/timestamp/content, every embedded attachment) as a real WARC.

## 2. Two real XenForo structural quirks found and guarded against

Both confirmed live against the real site, both would have silently
corrupted or duplicated real output if unhandled -- see `rmwcore.py`'s
own docstrings for the full detail:

* **Nested `<article>`/`<div>` truncation.** Every post's outer
  `<article class="message message--post">` contains a SECOND, inner
  `<article class="message-body">`, and a quoted reply's own content
  nests further `<div>`s (`bbCodeBlock-title`/`-content`/
  `-expandContent`). A plain non-greedy `(.*?)</article>` or
  `(.*?)</div>` stops at the first, innermost closing tag -- for a whole
  post, that loses almost everything past the opening attribution block;
  for a quote, it loses everything in the reply after "SomeUser said:".
  Fixed with a small nesting-depth-tracking scanner
  (`rmwcore._extract_balanced()`), not a cleverer regex.
* **Double-counted attachments.** The same attachment is often referenced
  twice within one post: once via the full descriptive-slug URL an
  inline image embeds, and once via a bare `/attachments/<id>/` form a
  "View attachment" quick-link uses -- the second 301-redirects to the
  first. Deduping on the requested URL (this warrior family's usual
  convention) would silently fetch and store the identical bytes twice.
  Fixed by deduping on the server's own post-redirect URL instead.

## 3. Test status

```
$ python3 tests/test_core.py      # 7 test functions, all pass
$ python3 tests/test_pipeline.py  # 8 test functions, all pass
```

(`rpgmakerweb-items` has its own `tests/test_items.py`, 4 test functions,
all pass.) All three suites are fully offline (mocked HTML/XML responses,
stubbed seesaw) and pass on a fresh clone.

**Live-verified against the real site, not just unit-tested**:
`rmwcore.archive_thread()` was run directly against several real threads
during development -- a single-page thread (`184055`, "What YOU need to
do before the Forum Shuts Down!") and a 5-page thread (`181888`, "2026
Goals and Progress Thread") both archived completely, with real
attachments fetched and real outlinks correctly separated from the
thread's own internal links; a nonexistent thread id (`999999999`)
correctly returned `not_found` via a real HTTP 404.
`rpgmakerweb_items.py --survey` was run directly against the live
`/sitemap.xml`, confirming the 151,920-thread count cited above.

**The actual, unmodified ArchiveTeam Warrior appliance (`run-warrior3`)
was run against this project, live, end to end** -- the same standard
this warrior family's bowlroll.net/tstorage.info/gaia-grab/tieba-grab/
deviantart.com/piapro.jp/tianya.net/newsmth.net/ogauploader.com siblings'
SUBMISSION.md documents, reusing the exact same mock-tracker/real-rsync-
daemon harness (implementing the real protocol read directly from
`seesaw/tracker.py`). Only those AT-infrastructure endpoints were mocked;
the live forums.rpgmakerweb.com site was left completely untouched.
Three separate runs:

* `thread:184055` (single page, 15 posts) -- registered, archived,
  uploaded a valid WARC via the real rsync daemon under the correct
  naming convention, got a tracker `done` confirmation, in 2.1s.
* `thread:181888` (5 pages, 82 posts, 23 attachments) -- same full
  cycle, 57.6s, an 8.7 MB WARC with 21 real response/request pairs and 7
  correctly-deduped `revisit` records for attachments referenced twice
  under the two different URL forms described above.
* `thread:999999999` (nonexistent) -- correctly raised
  "all 1 sub-item(s) failed; first error: not found / deleted", which
  seesaw correctly treated as a failed item to retry/requeue, never a
  silent false success.

All WARCs confirmed via `warcio`'s own `ArchiveIterator` to carry proper
response/request/revisit record shapes, and the manifest's own
`archiver` field correctly reads `rpgmakerweb-grab/0.1 (warcio/1.8.2)`
from the very first run (no copied-template residue this time -- that
exact bug was what this family's earlier piapro-grab/tianya-grab/
newsmth-grab/ogauploader-grab validation rounds found and fixed in
themselves).

## 4. Still open

* **No real tracker, channel, or project id.** `rpgmakerweb-items`'s
  output is a seed file an ArchiveTeam admin (or any volunteer running
  their own tracker) would need to load into a real tracker queue. Given
  the real deadline, an operator could also just run this pipeline
  directly against their own self-hosted tracker loaded with
  `rpgmakerweb-items`' output, without waiting for an official project id.
* **Member profile pages** are out of scope (see README's "Other
  problems" section) -- a future version could add them using the same
  sitemap-based discovery.
