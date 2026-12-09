Story backlog for the plan in docs/plans/2026-12-09-atom-feed-posse-party.md.

# S1: Keep feed readers' RSS exactly as it is today

Plan: docs/plans/2026-12-09-atom-feed-posse-party.md, step 1.

As the blog's author, I need the five RSS customisations pinned by tests, so that the feed refactor and the Atom work cannot change what feed readers get without a test failing.

Why: "No test checks the five customisations above, so nothing guards against regressions today" (What I found); "RSS ... must stay byte-identical through the refactor (steps 1–2), and its five customisations must stay covered by tests" (Handoff notes, Non-regression).

Out of scope:
- Changing any template or `hugo.toml`: this story adds tests only, and every new test passes on the current `rss.xml`.
- Atom, POSSE Party, partials (stories 2 onwards).
- The scratchpad byte snapshot from plan step 1: it is the check story 2 and story 3 run against their parent commit, so it lives in their acceptance.

Acceptance:

```gherkin
Scenario: a post with a subtitle is titled "title — subtitle"
  Given the published blog post "Using multiple versions of Python on Snap CI" with subtitle "Why just play with one snake?"
  When the site is built
  Then its item in /feed.xml has <title> "Using multiple versions of Python on Snap CI — Why just play with one snake?"
  And its <link> is "https://bjorn.now/blog/2015/10/27/testing-against-many-versions-of-python-on-snap-ci/?utm_medium=feed"
  And its <guid> is "https://bjorn.now/blog/2015/10/27/testing-against-many-versions-of-python-on-snap-ci/"

Scenario: a scrap has no title and its text as description
  Given the published scrap at /scrap/2026-03-19t100042/
  When the site is built
  Then its item in /feed.xml has no <title> element
  And its <description> starts with "I didn’t really realize just how big 5mm is"
  And its <content:encoded> holds the post's rendered HTML, starting "<p>I didn&rsquo;t really realize"

Scenario: a post with images announces them and carries them as plain <img>
  Given a published TIL with front matter images "/img/a.jpg" alt "First" and "/img/b.jpg" alt "Second"
  When the site is built
  Then its item's <description> starts with "[2 images, see full post] "
  And its <content:encoded> starts with <img src="https://bjorn.now/img/a.jpg" alt="First"><img src="https://bjorn.now/img/b.jpg" alt="Second"> followed by the post's rendered HTML

Scenario: a post with one image uses the singular
  Given a published TIL with front matter images "/img/a.jpg" alt "First"
  When the site is built
  Then its item's <description> starts with "[1 image, see full post] "

Scenario: home and section feeds hold only main sections
  Given a published page tagged "feed-fixture" in a section not in params.mainSections
  When the site is built
  Then /feed.xml has no item for that page
  And /blog/feed.xml has items only under https://bjorn.now/blog/

Scenario: a tag feed holds every page with the tag
  Given a published page tagged "feed-fixture" in a section not in params.mainSections
  When the site is built
  Then /tags/feed-fixture/feed.xml has an item whose <guid> is that page's permalink
```

- Every item in /feed.xml has a <link> ending in "?utm_medium=feed" and a <guid> equal to that link without the query.
- /feed.xml has an item for every published regular page in params.mainSections (no limit).

Black-box: all of the above; the rules live in a Hugo template, so the built site is the only layer.

Depends on: none.

Notes:
- No published post has `images` front matter and no tag holds a page outside mainSections today, so the image and tag-feed scenarios run on test-only content; the subtitle and scrap scenarios use real posts. Test image paths need not exist: the feed copies `src` as given.
- Existing feed tests and the `hugo_site` fixture are in tests/test_rss_feeds.py and tests/conftest.py; run with `script/test`.
- Test-only content lives in `tests/fixtures/content/` and is built by a second session fixture: the real theme and `hugo.toml` plus a test-only config (`--config hugo.toml,tests/fixtures/feeds.toml`) with `--contentDir tests/fixtures/content`, so tests control dates, sections and tags; the existing `hugo_site` build stays untouched. Stories 3 and 4a to 4c reuse it.

# S2: Share the feed's page choice, summary, content and links through partials

Plan: docs/plans/2026-12-09-atom-feed-posse-party.md, step 2.

Structural: moves `themes/sanitarium/layouts/_default/rss.xml`'s page selection, summary, content and link into partials with no change in output; story 3 (Atom) needs them.

Why: "Both templates will share partials, and a snapshot test will pin the RSS output so it can't regress" (Summary); `partials/feed/content.html` "replaces the inline block that CLAUDE.md says must stay in sync with `image-slideshow.html`" (Steps, step 2).

Out of scope:
- Any change to RSS output, including whitespace.
- The Atom template and `hugo.toml` (story 3).
- CLAUDE.md (story 6).

Acceptance:
- `themes/sanitarium/layouts/partials/feed/pages.html` returns the pages a feed lists: params.mainSections for home and section, every page for a tag.
- `partials/feed/summary.html` renders the image notice and the plain-text summary.
- `partials/feed/content.html` renders the slideshow `<img>`s followed by `.Content`.
- `partials/feed/link.html` renders the permalink with `?utm_medium=<medium>` for a medium it is given.
- `rss.xml` uses these four partials and keeps no inline copy of their logic.
- The comment at the top of `partials/image-slideshow.html` names `partials/feed/content.html` as the file to keep in sync, not `rss.xml`.
- /feed.xml, /blog/feed.xml and /tags/how-to/feed.xml built from this commit are byte-identical to those built from its parent commit.
- Every test, story 1's included, passes unchanged.

Black-box: none added; story 1's tests and the byte comparison cover it.

Depends on: S1.

Notes:
- The byte comparison is a one-off check run by the implementer (build parent and this commit into the scratchpad, `cmp` the three files), reported in the hand-off, not committed (plan step 1).
- `partial` returns a value only through `return`; `pages.html` returning a slice is the usual Hugo pattern.

# S3: Serve the recent posts as an unlisted Atom feed for POSSE Party

Plan: docs/plans/2026-12-09-atom-feed-posse-party.md, step 3.

As the blog's author, I need the latest posts at https://bjorn.now/atom.xml with the same identity and text as the RSS feed, so that POSSE Party, which reads Atom only, can crosspost them.

Why: "Add a home-only `/atom.xml` that renders the same content as `/feed.xml`" (Summary); "POSSE Party reads **Atom only**" (What I found); "Limit to the latest 20 entries. POSSE Party only needs recent posts" (step 3); "Unlisted, used only by POSSE Party" (step 3; Handoff notes, Status).

Out of scope:
- `<posse:post>` blocks and the `xmlns:posse` namespace (story 4a).
- Atom for sections and tags (plan, Out of scope / later).
- Any change to RSS output: scraps keep having no `<title>` in RSS.

Acceptance:

```gherkin
Scenario: every titled entry has the same identity and title as its RSS item
  Given the published site content
  When the site is built
  Then each <entry> in /atom.xml has an <id> equal to the <guid> of an item in /feed.xml
  And each entry whose RSS item has a <title> has that same <title>
  And its <link rel="alternate"> href equals that item's <link>

Scenario: every entry carries the same summary and content as its RSS item
  Given the published site content
  When the site is built
  Then each <entry>'s <summary type="text"> equals the <description> of the RSS item with the same id
  And its <content type="html"> equals that item's <content:encoded>

Scenario: a scrap's entry is titled with its whole text
  Given a published scrap, among the 20 newest, whose body is "A *short* scrap about feeds, with no title of its own and no truncation either."
  When the site is built
  Then its <entry> has <title> "A short scrap about feeds, with no title of its own and no truncation either."

Scenario: only the 20 newest main-section posts are in the feed
  Given more than 20 published posts in params.mainSections
  When the site is built
  Then /atom.xml has exactly 20 <entry> elements
  And their <id>s, in order, are the <guid>s of the first 20 items of /feed.xml

Scenario: no page links to the Atom feed
  When the site is built
  Then no HTML file in the build contains "atom.xml"
```

- A post with no title has as its Atom <title> its whole rendered content as plain text (`plainify`, surrounding whitespace trimmed), never truncated.
- The <feed> has <title>bjorn.now</title>, <id>https://bjorn.now/</id>, <link rel="self" href="https://bjorn.now/atom.xml"/>, <author><name>björn</name></author>, and <updated> equal to the newest Lastmod among its entries.
- Every entry has <published> = the post's PublishDate and <updated> = its Lastmod, both RFC 3339.
- Every entry has <author><name>björn</name></author> and one <category term="…"> per tag of the post.
- Each <category>'s term is the tag as written in the post's front matter.
- /atom.xml parses as XML with root <feed xmlns="http://www.w3.org/2005/Atom"> holding every element RFC 4287 requires at feed and entry level; this is a structural check in the tests, with no new dependency.
- /feed.xml, /blog/feed.xml and /tags/how-to/feed.xml built from this commit are byte-identical to those built from its parent commit.

Black-box: all of the above; the rules live in a Hugo template, so the built site is the only layer.

Constraints:
- The Atom template takes page choice, title, summary, content and link from the story 2 partials and repeats none of their logic.

Depends on: S2 (uses `partials/feed/*`).

Notes:
- `hugo.toml` changes per plan step 3: `[mediaTypes."application/atom+xml"] suffixes=["xml"]`, `[outputFormats.Atom] baseName="atom", rel="alternate"`, `home = ["HTML","RSS","Atom"]`; template `themes/sanitarium/layouts/home.atom.xml`.
- "The 20 newest" is the first 20 items in RSS order (Hugo's default: weight, then date newest first).
- The newest 20 posts change as posts are published, so tests compare Atom with RSS from the same build rather than naming posts; the scrap scenario runs on the test-only build from story 1's notes (`tests/fixtures/content/`).
- `partials/head/feeds.html` and `partials/footer.html` look up the "RSS" output format by name, so adding Atom should leave them alone; the last scenario checks it.
- The RSS byte comparison is the one-off check from plan step 1, run by the implementer against the parent commit and reported, not committed.
- A scrap's whole-text Atom <title> overrides plan step 3's "scraps have no title, same as RSS" (plan:76), by the user's ruling: "searls reposts the scraps equivalent as the title so when you follow them in a feed they repeat, so I feel that's fair as a way to be standards compliant".

# S4a: Tell POSSE Party how to post each entry, by section

Plan: docs/plans/2026-12-09-atom-feed-posse-party.md, step 4 (layers 1 and 2).

As the blog's author, I need every Atom entry to carry a `<posse:post>` block built from site-wide and per-section defaults, so that POSSE Party posts each section to Mastodon and Bluesky the way n8n does today without per-post work.

Why: "Each Atom entry gets a `<posse:post>` JSON block built from per-section defaults, plus optional front matter overrides" (Summary); "Control: section defaults + front matter overrides" (Decisions).

Out of scope:
- Front matter `syndicate:` and `posse:` (story 4b).
- The cutover date (story 4c).
- `media`, Instagram, Telegram (plan, Out of scope / later).
- The Bluesky scrap `attach_link: false` proposal (pending with the user; see below).

Acceptance:

```gherkin
Scenario: a blog post gets the base defaults
  Given a published blog post at "https://bjorn.now/blog/2026/12/11/example/" among the 20 newest
  When the site is built
  Then its <entry> in /atom.xml has one <posse:post format="json"> whose CDATA parses as JSON equal to:
    """
    {"format_string": "{{content}}", "truncate": true, "append_url": true, "append_url_spacer": "\n",
     "platform_overrides": {
       "mastodon": {"url": "https://bjorn.now/blog/2026/12/11/example/?utm_medium=mastodon"},
       "bsky": {"url": "https://bjorn.now/blog/2026/12/11/example/?utm_medium=bsky", "attach_link": true}}}
    """

Scenario: a scrap gets the scrap section defaults on top of the base
  Given a published scrap at "https://bjorn.now/scrap/2026-12-11t120000/" among the 20 newest
  When the site is built
  Then its <posse:post> JSON equals the blog post's with that scrap's URLs in platform_overrides
  And "append_url" is false
  And "append_url_if_truncated" is true
```

- The <feed> root of /atom.xml declares xmlns:posse="https://posseparty.com/2024/Feed".
- Every <entry> in /atom.xml has exactly one <posse:post format="json"> and its CDATA parses as JSON.
- The base values live in `hugo.toml` under `[params.posse]` and the scrap values under `[params.posse.sections.scrap]`; the template holds no literal default.
- /feed.xml, /blog/feed.xml and /tags/how-to/feed.xml are byte-identical to the parent commit's.

Black-box: the blog-post scenario; the scrap scenario and checks are on the same built feed.

Depends on: S3.

Constraints:
- The merge is in `partials/feed/posse.html`, output with `jsonify` inside CDATA, as plan step 4 says.

Notes:
- Field meanings and the `{{content}}` placeholder: https://github.com/searlsco/posse_party/blob/main/docs/feed.md and docs/format-string.md.
- The URLs in the scenarios stand for whichever test posts the fixture build uses (story 1 notes, `tests/fixtures/content/`).

## Open decisions for the user

8. Pending with the user: `attach_link: false` for scraps on bsky (plan, Known differences) versus step 4's scrap layer, which lists only `append_url` and `append_url_if_truncated`. Not built here; if the user adds it, it is one more key under `[params.posse.sections.scrap]` and one more Then on the scrap scenario.

# S4b: Let one post opt out of, or tweak, its crossposting

Plan: docs/plans/2026-12-09-atom-feed-posse-party.md, step 4 (layer 3).

As the blog's author, I need front matter on a post to stop or change how it is crossposted, so that a one-off post can differ from its section's defaults.

Why: "Control: section defaults + front matter overrides" (Decisions); "`posse: {…}` is deep-merged last for one-off overrides" (step 4).

Out of scope:
- The cutover date (story 4c), which wins over everything here.
- Archetypes: "Archetypes stay unchanged, since the overrides are opt-in" (step 4).
- CLAUDE.md: every CLAUDE.md edit is in story 6.

Acceptance:

```gherkin
Scenario: syndicate false stops a post being crossposted
  Given a published blog post with front matter "syndicate: false" among the 20 newest
  When the site is built
  Then its <posse:post> JSON has "syndicate": false
  And every other key equals the blog defaults from story 4a

Scenario: a posse override for one platform is deep-merged
  Given a published blog post with front matter "posse: {platform_overrides: {bsky: {syndicate: false}}}"
  When the site is built
  Then its <posse:post> JSON has platform_overrides.bsky equal to {"url": "<post URL>?utm_medium=bsky", "attach_link": true, "syndicate": false}
  And platform_overrides.mastodon equals the blog default

Scenario: a posse override wins over the section default
  Given a published scrap with front matter "posse: {append_url: true}"
  When the site is built
  Then its <posse:post> JSON has "append_url": true
  And "append_url_if_truncated" is true

Scenario: a post without overrides gets the defaults only
  Given a published blog post with neither "syndicate" nor "posse" in its front matter
  When the site is built
  Then its <posse:post> JSON has no "syndicate" key

Scenario: syndicate true is passed through as written
  Given a published blog post with front matter "syndicate: true"
  When the site is built
  Then its <posse:post> JSON has "syndicate": true

Scenario: a posse override wins over the syndicate key
  Given a published blog post with front matter "syndicate: false" and "posse: {syndicate: true}"
  When the site is built
  Then its <posse:post> JSON has "syndicate": true
```

Black-box: all six, on the test-only build (story 1 notes).

Depends on: S4a (edits `partials/feed/posse.html`); serial with S4c, which edits the same partial.

Notes:
- Hugo's `merge` deep-merges maps; front matter keys arrive lower-cased.

# S4c: Never crosspost posts published before the cutover

Plan: docs/plans/2026-12-09-atom-feed-posse-party.md, step 4 (layer 4).

As the blog's author, I need every entry published before `params.posse.since` marked not to syndicate, so that POSSE Party's first import cannot repost the backlog.

Why: "Old posts are protected from being reposted by a cutover date" (Summary); "Entries published before it always get `syndicate: false`, so the first import can't repost the backlog" (step 4).

Out of scope:
- Choosing the real date: the human sets it at deploy (plan step 5.1).
- Editing or reposting on `<updated>` changes (plan, Known differences, Edits).

Acceptance:

```gherkin
Background:
  Given params.posse.since is "2026-12-10T00:00:00Z"

Scenario Outline: the cutover decides syndication by publish date
  Given a published blog post with PublishDate <published> and no front matter overrides
  When the site is built
  Then its <posse:post> JSON <result>

  Examples:
    | published                 | result                      |
    | 2026-12-09T23:59:59Z      | has "syndicate": false      |
    | 2026-12-10T00:00:00Z      | has no "syndicate" key      |
    | 2026-12-11T09:00:00+01:00 | has no "syndicate" key      |

Scenario: the cutover wins over a post's own override
  Given a published blog post with PublishDate 2026-12-09T12:00:00Z
  And front matter "posse: {syndicate: true, platform_overrides: {bsky: {syndicate: true}}}"
  When the site is built
  Then its <posse:post> JSON has "syndicate": false
  And platform_overrides.bsky has "syndicate": false
  And platform_overrides.mastodon has "syndicate": false

Scenario: with no cutover set nothing is syndicated
  Given params.posse.since is not set
  And a published blog post with PublishDate 2026-12-11T09:00:00Z
  When the site is built
  Then its <posse:post> JSON has "syndicate": false
  And platform_overrides.bsky has "syndicate": false
  And platform_overrides.mastodon has "syndicate": false
```

- tests/fixtures/feeds.toml sets `since = "2026-12-10T00:00:00Z"` under `[params.posse]`.
- Every fixture post used by the S4a and S4b scenarios is published after 2026-12-10T00:00:00Z, so those scenarios hold with the cutover in place.
- The no-cutover scenario runs on a separate fixture build whose config has no `since`.
- Every test from S1 to S4b passes unchanged.

Black-box: the 2026-12-09T23:59:59Z row and the no-cutover scenario; the other rows and the override scenario on the same fixture build.

Depends on: S4b (same partial; the override scenario needs `posse:` merging).

Notes:
- `hugo.toml` sets timeZone = "UTC", so a bare date is midnight UTC.
- The fixture build sets `since` in its own test config, so the committed `hugo.toml` value does not decide the tests.
- Plan step 5 (manual, the human) depends on this story: it sets the real `since` and deploys.
- This story commits no `since` value; until the human sets one, every entry has "syndicate": false.
- "Before" is strictly before: a post published exactly at `since` syndicates. `since` is written as an RFC 3339 timestamp with an offset, e.g. "2026-12-10T00:00:00Z"; a bare date is still accepted as a fallback and means 00:00 UTC.
- The cutover is applied last and also sets "syndicate": false in the mastodon and bsky overrides, because POSSE Party ranks `platform_overrides[platform]` above the entry.

# S6: Tell the next author how feeds and crossposting are controlled

Plan: docs/plans/2026-12-09-atom-feed-posse-party.md, step 6.

As the blog's author, I need CLAUDE.md to describe the feed partials and the crossposting controls, so that a later session finds the sync target and the crossposting switches without reading the templates.

Why: "So a later session finds the sync target and the crossposting switches without reading the templates." (the user, confirming step 6's why; the plan gives none). All CLAUDE.md edits for this plan, step 4's front matter keys included, are in this story.

Out of scope:
- Any template, config or test change.
- Archetypes (unchanged, plan step 4).
- The manual cutover checklist (plan step 5).

Acceptance:
- CLAUDE.md names the four feed partials under `themes/sanitarium/layouts/partials/feed/` and says /feed.xml and /atom.xml both use them.
- CLAUDE.md's Image Slideshows section names `partials/image-slideshow.html` and `partials/feed/content.html` as the files to keep in sync, and no longer `_default/rss.xml`.
- CLAUDE.md documents front matter `syndicate: false` (stop crossposting a post) and `posse: {…}` (deep-merged last, with the `platform_overrides: {bsky: {syndicate: false}}` example).
- CLAUDE.md names `themes/sanitarium/layouts/partials/feed/posse.html` as where the crossposting JSON is built.
- CLAUDE.md documents `params.posse.since` as an RFC 3339 timestamp with an offset (example `since = "2026-12-10T00:00:00Z"`): posts published before it are never crossposted.
- CLAUDE.md says /atom.xml is unlisted and used only by POSSE Party.

Black-box: none; each item is observed in the file.

Depends on: S2, S4b, S4c.

Constraints:
- Text follows CLAUDE.md's existing terse bullet style; nothing else in CLAUDE.md changes.
