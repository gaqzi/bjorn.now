import {describe, test} from 'node:test';
import assert from 'node:assert';

import * as n8n from './n8n.copies.js';

/**
 * Create a fake RSS item
 * @param overrides
 * @returns {{json: {contentSnippet: string, content: string, "content:encodedSnippet": string, link: string}}}
 */
function item(overrides = {}) {
    return {
        json: Object.assign({
            content: 'hello world, and then some!',
            contentSnippet: 'hello world',
            link: 'https://example.com/123' // only to force it to 23chars to make life easier for me
        }, overrides)
    }
}

describe('mastodon status', () => {
    test(`if post is less than 500 chars then no "…more" is added`, () => {
        let actual = n8n.mastodon(item())

        assert.strictEqual(actual, 'hello world\nhttps://example.com/123')
    })

    test(`is post is more than 500 chars then add "…more" and truncate to a total of 475 chars`, () => {
        // Why 475 and 499 when the limit is actually 500? Because n8n is adding an extra space before my link,
        // and I can't explain why. It doesn't happen here when testing and whatever on one character.
        // I'll just remove it and try again.
        let actual = n8n.mastodon(item({
            'contentSnippet': 'a'.repeat(500) // used for getting the content to share
        }))

        assert.strictEqual(actual, 'a'.repeat('468') + '\n… more\nhttps://example.com/123')
        assert.strictEqual(actual.length, 499)
    })

    test(`if the link has utm_medium=feed then change it to utm_medium=mastodon`, () => {
        let actual = n8n.mastodon(item({link: 'https://example.com/?utm_medium=feed'}))

        assert.strictEqual(actual, 'hello world\nhttps://example.com/?utm_medium=mastodon')
    })

    describe(`special scrap handling`, () => {
        test(`if link contains /scrap/ but is truncated, then still include the link`, () => {
            let actual = n8n.mastodon(item({
                'contentSnippet': 'a'.repeat(500), // used for getting the content to share
                'link': 'https://example.com/scrap/hello-world',
            }))

            assert.strictEqual(actual, 'a'.repeat('469') + '\n… more\nhttps://example.com/scrap/hello-world')
        })

        test(`if link contains /scrap/ and it's not truncated, don't include the link`, () => {
            let actual = n8n.mastodon(item({link: 'https://example.com/scrap/hello-world'}))

            assert.strictEqual(actual, 'hello world')
        })
    })
})


// bsky doesn't have to deal with any special link handling, it's attached as a card to the post.
describe('bsky status', () => {
    test(`if post is less than 300 chars then no "…more" is added`, () => {
        let actual = n8n.bsky(item())

        assert.strictEqual(actual, 'hello world')
    })

    test(`is post is more than 300 chars then add "…more" and truncate to a total of 300 chars`, () => {
        let actual = n8n.bsky(item({
            'contentSnippet': 'a'.repeat(500) // used for getting the content to share
        }))

        assert.strictEqual(actual, 'a'.repeat('293') + '\n… more')
        assert.strictEqual(actual.length, 300)
    })

    describe(`special scrap handling`, () => {
        test(`if link contains /scrap/ but is truncated, then still include the link`, () => {
            let actual = n8n.bsky(item({
                'contentSnippet': 'a'.repeat(500), // used for getting the content to share
                'link': 'https://example.com/scrap/hello-world',
            }))

            assert.strictEqual(actual, 'a'.repeat('293') + '\n… more')
        })
    })
})

describe('bsky link card attacher', () => {
    test(`if post is less than 300 chars but doesn't contain /scrap/ then add link`, () => {
        let actual = n8n.bskyLinkCard(item())

        assert.strictEqual(actual, 'https://example.com/123')
    })

    test(`is post is more than 300 chars then return the link`, () => {
        let actual = n8n.bskyLinkCard(item({
            'contentSnippet': 'a'.repeat(500) // used for getting the content to share
        }))

        assert.strictEqual(actual, 'https://example.com/123')
    })

    test(`if the link has utm_medium=feed then change it to utm_medium=bsky`, () => {
        let actual = n8n.bskyLinkCard(item({
            'contentSnippet': 'a'.repeat(500), // used for getting the content to share
            'link': 'https://example.com/?utm_medium=feed'
        }))

        assert.strictEqual(actual, 'https://example.com/?utm_medium=bsky')
    })


    describe(`special scrap handling`, () => {
        test(`if link contains /scrap/ but is truncated, then still include the link`, () => {
            let actual = n8n.bskyLinkCard(item({
                'contentSnippet': 'a'.repeat(500), // used for getting the content to share
                'link': 'https://example.com/scrap/hello-world',
            }))

            assert.strictEqual(actual, 'https://example.com/scrap/hello-world')
        })

        test(`if link contains /scrap/ and it's not truncated, don't include the link`, () => {
            let actual = n8n.bskyLinkCard(item({link: 'https://example.com/scrap/hello-world'}))

            assert.strictEqual(actual, '')
        })
    })
})

describe('telegram channel', () => {
    test(`if the link does not contain /scrap/ only post the link, while changing utm_medium=feed to utm_medium=telegram`, () => {
        let actual = n8n.telegramChannel(item({
            'link': 'https://example.com/?utm_medium=feed'
        }))

        assert.strictEqual(actual, 'https://example.com/?utm_medium=telegram')
    })

    test(`if link contains /scrap/, then post the content and don't include the link`, () => {
        let actual = n8n.telegramChannel(item({link: 'https://example.com/scrap/hello-world'}))

        assert.strictEqual(actual, 'hello world, and then some!')
    })
})

/**
 * A fake RSS item for a scrap
 * @param overrides
 */
function scrap(overrides = {}) {
    return item(Object.assign({
        link: 'https://example.com/scrap/hello-world/?utm_medium=feed',
        'content:encoded': '<p>hello world, and then some!</p>',
    }, overrides))
}

describe('telegram photo', () => {
    let cases = [
        {
            name: 'a scrap without images has no photo',
            item: scrap(),
            expected: '',
        },
        {
            name: 'a scrap with one image uses that image',
            item: scrap({'content:encoded': '<img src="https://example.com/img/a.jpg" alt="First"><p>hi</p>'}),
            expected: 'https://example.com/img/a.jpg',
        },
        {
            name: 'a scrap with several images uses the first image',
            item: scrap({'content:encoded': '<img src="https://example.com/img/a.jpg" alt="First"><img src="https://example.com/img/b.jpg" alt="Second"><p>hi</p>'}),
            expected: 'https://example.com/img/a.jpg',
        },
        {
            name: 'an HTML-escaped image URL is unescaped',
            item: scrap({'content:encoded': '<img src="https://example.com/img/a.jpg?w=1&amp;h=2" alt="First">'}),
            expected: 'https://example.com/img/a.jpg?w=1&h=2',
        },
        {
            name: 'an inline image with a site-relative URL is not used, because Telegram cannot fetch it',
            item: scrap({'content:encoded': '<p>hi <img src="/img/a.jpg" alt="First"></p>'}),
            expected: '',
        },
        {
            name: 'a post that is not a scrap has no photo, even with images',
            item: item({'content:encoded': '<img src="https://example.com/img/a.jpg" alt="First"><p>hi</p>'}),
            expected: '',
        },
    ]

    for (const c of cases) {
        test(c.name, () => {
            assert.strictEqual(n8n.telegramPhoto(c.item), c.expected)
        })
    }
})

describe('telegram photo caption', () => {
    let cases = [
        {
            name: 'the content is the caption',
            item: scrap(),
            expected: 'hello world, and then some!',
        },
        {
            name: 'the notice for one image is removed',
            item: scrap({content: '[1 image, see full post] hello world'}),
            expected: 'hello world',
        },
        {
            name: 'the notice for several images is removed',
            item: scrap({content: '[3 images, see full post] hello world'}),
            expected: 'hello world',
        },
    ]

    for (const c of cases) {
        test(c.name, () => {
            assert.strictEqual(n8n.telegramPhotoCaption(c.item), c.expected)
        })
    }

    test('a caption over 1024 chars is truncated with "… more" and a link to the post', () => {
        let actual = n8n.telegramPhotoCaption(scrap({content: '[1 image, see full post] ' + 'word '.repeat(300)}))

        assert.strictEqual(
            actual,
            'word '.repeat(191).trimEnd() + '\n… more\nhttps://example.com/scrap/hello-world/?utm_medium=telegram'
        )
    })
})
