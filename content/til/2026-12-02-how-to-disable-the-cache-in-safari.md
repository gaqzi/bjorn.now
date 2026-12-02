---
authors: ['björn']
date: '2026-12-02T12:44:43+01:00'
lastmod: '2026-12-02T12:44:43+01:00'
location: Sweden
full: true
title: 'How to disable the cache in Safari'
tags: ['how-to', 'macos', 'web-dev']
daily: ['2026-12-02']
series: []
---
To disable cache while developing on Safari:

1. Open the `Web Inspector`
2. Go to the `Network` tab
3. Check the `Disable Caches` checkbox in the top-right corner

This will then be used **only when** the Web Inspector is open, so caching works normally when it's closed.

To force a reload when the Web Inspector is closed, hit `Command-Option-R`.
