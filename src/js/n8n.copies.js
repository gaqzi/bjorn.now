/**
 *
 * @param item { json: { contentSnippet: string, 'content:encodedSnippet': string, link: string } }
 * @returns {string}
 */
//<EXTRACT:mastodon>
let mastodon = (item) => {
    let msgLength = 500-23-2, // the default mastodon post size is 500, -23 chars for the link, and -1 char for newline, and -1 for an extra space I can't account for
        truncateIndicator = '\n… more';

    let wordTruncate = (str, n, indicator) => {
        if (indicator === undefined) indicator = '…';
        if(str.length <= n) return str.trimEnd();

        n -= indicator.length;
        if(str[n] === ' ') return str.substring(0, n).trimEnd();

        let ret = str.substring(0, n).trimEnd(),
            i = ret.lastIndexOf(' ');

        // when there are no spaces at all, just cut in the middle of the text.
        if (i === -1) return ret.substring(0, n);

        return ret.substring(0, i).trimEnd();
    }

    let msg = wordTruncate(item.json.contentSnippet, msgLength, truncateIndicator),
        isTruncated = msg !== item.json.contentSnippet,
        retMsg = isTruncated ? msg + truncateIndicator : msg,
        link = item.json.link;

    // Don't link to scraps when it's all contained in the post.
    if(!isTruncated && link.includes('/scrap/')) {
        return msg;
    }

    return retMsg + `\n${item.json.link.replace('utm_medium=feed', 'utm_medium=mastodon')}`
}
//</EXTRACT:mastodon>

//<EXTRACT:bsky>
let bsky = (item) => {
    let msgLength = 300, // length of a bsky post
        truncateIndicator = '\n… more';

    let wordTruncate = (str, n, indicator) => {
        if (indicator === undefined) indicator = '…';
        if(str.length <= n) return str.trimEnd();

        n -= indicator.length;
        if(str[n] === ' ') return str.substring(0, n).trimEnd();

        let ret = str.substring(0, n).trimEnd(),
            i = ret.lastIndexOf(' ');

        // when there's no spaces at all, just cut in the middle of the text.
        if (i === -1) return ret.substring(0, n);

        return ret.substring(0, i).trimEnd();
    }

    let msg = wordTruncate(item.json.contentSnippet, msgLength, truncateIndicator),
        isTruncated = msg !== item.json.contentSnippet;

    return isTruncated ? msg + truncateIndicator : msg;
}
//</EXTRACT:bsky>

//<EXTRACT:bskyLinkCard>
let bskyLinkCard = (item) => {
    let isTruncated = item.json.contentSnippet.length > 300;

    return !isTruncated && item.json.link.includes('/scrap/') ? '' : item.json.link.replace('utm_medium=feed', 'utm_medium=bsky');
}
//</EXTRACT:bskyLinkCard>

//<EXTRACT:telegramChannel>
let telegramChannel = (item) => {
    let isScrap = item.json.link.includes('/scrap/');

    return isScrap ? item.json.content : item.json.link.replace('utm_medium=feed', 'utm_medium=telegram');
}
//</EXTRACT:telegramChannel>

//<EXTRACT:telegramPhoto>
let telegramPhoto = (item) => {
    if (!item.json.link.includes('/scrap/')) return '';

    // The feed puts front matter images first in content:encoded as <img src="…"> with absolute URLs.
    // Inline Markdown images have site-relative URLs that Telegram can't fetch, so they're skipped.
    let match = (item.json['content:encoded'] || '').match(/<img src="(https?:\/\/[^"]+)"/);

    return match ? match[1].replaceAll('&amp;', '&') : '';
}
//</EXTRACT:telegramPhoto>

//<EXTRACT:telegramPhotoCaption>
let telegramPhotoCaption = (item) => {
    let msgLength = 1024, // Telegram's max caption length
        link = item.json.link.replace('utm_medium=feed', 'utm_medium=telegram'),
        truncateIndicator = '\n… more\n' + link;

    let wordTruncate = (str, n) => {
        if(str.length <= n) return str.trimEnd();
        if(str[n] === ' ') return str.substring(0, n).trimEnd();

        let ret = str.substring(0, n).trimEnd(),
            i = ret.lastIndexOf(' ');

        // when there are no spaces at all, just cut in the middle of the text.
        if (i === -1) return ret;

        return ret.substring(0, i).trimEnd();
    }

    // The feed's description starts with "[N image(s), see full post] ", which the photo replaces
    let caption = item.json.content.replace(/^\[\d+ images?, see full post\] /, '').trimEnd();

    if (caption.length <= msgLength) return caption;

    return wordTruncate(caption, msgLength - truncateIndicator.length) + truncateIndicator;
}
//</EXTRACT:telegramPhotoCaption>

module.exports = {
    bsky,
    bskyLinkCard,
    mastodon,
    telegramChannel,
    telegramPhoto,
    telegramPhotoCaption,
}
