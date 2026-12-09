# Plan: Atom feed + POSSE Party crossposting

**Summary.** Add a home-only `/atom.xml` that renders the same content as
`/feed.xml`. Both templates will share partials, and a snapshot test will pin
the RSS output so it can't regress. Each Atom entry gets a `<posse:post>` JSON
block built from per-section defaults, plus optional front matter overrides.
POSSE Party then takes over Mastodon and Bluesky from n8n. n8n keeps Telegram.
Old posts are protected from being reposted by a cutover date.

## What I found

- POSSE Party reads **Atom only**. Per-entry settings go in
  `<posse:post format="json"><![CDATA[{...}]]></posse:post>`, under the
  namespace `xmlns:posse="https://posseparty.com/2024/Feed"`.
  - Precedence: platform defaults < account settings < entry < `platform_overrides[platform]`.
  - Relevant fields: `syndicate`, `format_string`, `truncate`, `append_url`,
    `append_url_if_truncated`, `append_url_spacer`, `attach_link` (bsky),
    `url`, `media`.
  - Platform tags: `mastodon` and `bsky`. There is no Telegram tag.
  - If `id` is not given, it comes from the Atom `<id>`.
- `themes/sanitarium/layouts/_default/rss.xml` customises the feed in five ways:
  1. home and section feeds include only `mainSections`; tag feeds include every page;
  2. title + subtitle come from `title-with-subtitle.html`;
  3. links end in `?utm_medium=feed`;
  4. `<description>` = "[N images, see full post] " + plain-text summary;
  5. `<content:encoded>` = slideshow `<img>`s + `.Content`.
  - There is no item limit, so every post is in the feed.
- Today n8n (`src/n8n/bjorn.now-feed-distribution.json`) polls `/feed.xml`
  every minute:
  - **Mastodon:** full plain text, word-truncated to about 475 chars with
    `\n… more`, then a link ending in `utm_medium=mastodon`. Untruncated
    scraps get no link.
  - **Bluesky:** text word-truncated to 300 with `\n… more`, and a website
    card linking with `utm_medium=bsky` (no card for untruncated scraps).
  - **Telegram:** scraps post their content; everything else posts the link
    with `utm_medium=telegram`.
- `tests/test_rss_feeds.py` checks only feed links and basic structure. No
  test checks the five customisations above, so nothing guards against
  regressions today.

## Decisions (from you)

- Atom scope: home feed only (`/atom.xml`).
- Telegram stays on n8n for now (you may add Telegram to POSSE Party later).
- Platforms: Mastodon + Bluesky. Photo posts and Instagram come later, so the
  design leaves room for `media` but does not build it.
- Control: section defaults + front matter overrides.

## Steps (one commit each)

### 1. Pin the current RSS output (test first)
- Add tests that check the five customisations on real built feeds: a post
  with a subtitle, a post with `images`, a scrap, and a tag feed (all pages,
  not just mainSections).
- Also save a byte snapshot of `public/feed.xml`, one section feed and one
  tag feed in the scratchpad. Steps 2–3 must reproduce them byte for byte.
  This is a one-off check, not committed.

### 2. Extract shared feed partials (no behaviour change)
- `partials/feed/pages.html`: picks the pages (mainSections for home/section, all for tags).
- `partials/feed/summary.html`: image notice + plain-text summary.
- `partials/feed/content.html`: slideshow `<img>`s + `.Content`. This
  replaces the inline block that CLAUDE.md says must stay in sync with
  `image-slideshow.html`.
- `partials/feed/link.html`: permalink + `?utm_medium=<medium>`.
- `rss.xml` uses these partials. Its output must diff empty against the
  step 1 snapshot.

### 3. Add `/atom.xml`
- `hugo.toml`:
  - `[mediaTypes."application/atom+xml"] suffixes=["xml"]`
  - `[outputFormats.Atom] baseName="atom", rel="alternate"`
  - `home = ["HTML","RSS","Atom"]`
- `themes/sanitarium/layouts/home.atom.xml`, using the same partials:
  - `<id>` = permalink, the same value as the RSS `<guid>`, so identity stays stable
  - `<title>` = title-with-subtitle; scraps have no title, same as RSS
  - `<link rel="alternate" href="…?utm_medium=feed">`
  - `<published>` = PublishDate, `<updated>` = Lastmod
  - `<author><name>`, and a `<category term>` for each tag
  - `<summary type="text">` and `<content type="html">`
- Limit to the latest 20 entries. POSSE Party only needs recent posts.
  Readers who want everything have RSS, which stays unlimited.
- Unlisted, used only by POSSE Party: no `<link rel="alternate">` in
  `<head>` and no footer link. (Hugo's sitemap doesn't list feeds, so
  nothing to change there.)
- Tests: valid Atom, entry ids match RSS guids for the same posts, and
  titles, summaries and content match RSS. Also check that no page links to
  `atom.xml`.

### 4. Add `<posse:post>` with section defaults + overrides
- `partials/feed/posse.html` builds a dict, merges it, and outputs
  `jsonify` inside CDATA. Layers, lowest first:
  1. **base** (from `params.posse` in `hugo.toml`):
     `format_string: "{{content}}"`, `truncate: true`, `append_url: true`,
     `append_url_spacer: "\n"`, and `platform_overrides` with
     `url` = `…?utm_medium=mastodon` or `…?utm_medium=bsky`, and
     `bsky.attach_link: true`.
  2. **section** (`params.posse.sections.<section>`). Scrap:
     `append_url: false`, `append_url_if_truncated: true`.
  3. **front matter**: `syndicate: false` stops crossposting for that post;
     `posse: {…}` is deep-merged last for one-off overrides (for example
     `posse: {platform_overrides: {bsky: {syndicate: false}}}`).
  4. **cutover guard**: `params.posse.since = "<deploy date>"`. Entries
     published before it always get `syndicate: false`, so the first import
     can't repost the backlog.
- Tests: the JSON parses, scrap vs. blog defaults, `syndicate: false`
  is honoured, the `posse:` override wins, pre-cutover entries are not
  syndicated, and `xmlns:posse` is declared on `<feed>`.
- Front matter keys go into CLAUDE.md. Archetypes stay unchanged, since the
  overrides are opt-in.

### 5. Cut over posting
1. Deploy with `since` set to the deploy date.
2. Set up POSSE Party: add the feed `https://bjorn.now/atom.xml` and the
   Mastodon (hachyderm.io) and Bluesky accounts.
3. In the same session, remove the Mastodon and Bluesky nodes from
   `src/n8n/bjorn.now-feed-distribution.json` and push them with
   `src/n8n/create-update`. Telegram stays on the RSS trigger.
4. Publish a test scrap, then a short TIL, and compare the result against
   today's posts.

### 6. Docs
- In CLAUDE.md: the feed partials (including the slideshow "keep in sync"
  note, which now points to `partials/feed/content.html`), the
  `syndicate` / `posse:` front matter, and `params.posse.since`.

## Known differences from n8n (to check in step 5)

- **Truncation marker.** n8n appends `\n… more`. POSSE Party truncates its
  own way. I'll check after the test post and add `append_url_label` or a
  section `format_string` tweak if the result looks off.
- **Bluesky scraps.** Today untruncated scraps get no link card. POSSE
  Party has no `attach_link_if_truncated`. Proposal: `attach_link: false`
  for scraps on bsky. Truncated scraps then get a plain URL instead of a
  card, which is fine.
- **Edits.** The docs don't say whether POSSE Party edits or reposts when
  `<updated>` changes. I'll confirm before relying on lastmod bumps.
  `script/update-post-timestamps --updated` already changes `lastmod`.

## Out of scope / later

- Photo posts and Instagram: map front matter `images` to `media` (with
  `alt`), and add an `instagram` override. The step 4 layering already
  allows this.
- Telegram in POSSE Party (your upstream work). When it lands, remove the
  n8n workflow.
- Atom for sections and tags.

## Handoff notes (for the majordomo session)

- **Status:** plan reviewed and approved by the human on 2026-12-09, with
  one change: `/atom.xml` is unlisted (no `<head>` or footer link) and only
  POSSE Party uses it. Nothing is implemented yet.
- **Sources:** the POSSE Party feed spec at
  https://github.com/searlsco/posse_party/blob/main/docs/feed.md and its
  `{{placeholder}}` syntax at
  https://github.com/searlsco/posse_party/blob/main/docs/format-string.md.
- **For dispatch:** steps 1–4 and 6 are code and can be dispatched. Step 5
  (deploy, POSSE Party account setup, pushing the n8n workflow, test posts)
  needs the human; it is a checklist for them, not a story.
- **Non-regression:** RSS (`feed.xml` at home, section and tag level) must
  stay byte-identical through the refactor (steps 1–2), and its five
  customisations must stay covered by tests.
- **Repo rules:** see CLAUDE.md. Run tests with `script/test`. The
  uncommitted changes to `.tool-versions`, `script/bootstrap` and
  `script/sync-hugo-version` are the human's work in progress: leave them
  out of commits.
