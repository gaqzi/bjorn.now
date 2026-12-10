# bjorn.now

## Banner fonts

The OG banners are screenshots taken by `script/genscreenshots.py`, which
the pre-commit hook runs for staged content. They're designed around fonts
that ship with macOS: Avenir for titles, Charter for text and Menlo for
code.

Linux doesn't have these fonts, and without them Chromium renders the
banners in fallback fonts that look nothing alike. So the generator checks
the fonts it rendered with, and when they're wrong it leaves the banner out
of date and warns rather than writing it.

To render the same banners on Linux, copy the fonts over from the Mac:

1. On the Mac: `script/banner-fonts export ~/banner-fonts`
2. Copy `~/banner-fonts` to the Linux machine
3. On Linux: `script/banner-fonts install ~/banner-fonts`, which installs
   them into `~/.local/share/fonts/blog-banner` and checks them

`script/banner-fonts check` shows which fonts Chromium uses, on either
machine. The fonts are licensed with macOS: keep them on your own machines
and out of the repo.
