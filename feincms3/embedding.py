"""
Embedding videos and other 3rd party content without oEmbed.
"""

import re
from urllib import parse

from django.utils.html import format_html, mark_safe


__all__ = ("embed", "embed_srf", "embed_vimeo", "embed_youtube")


YOUTUBE_RE = re.compile(
    r"""(?:^|//)(?:[\w-]+\.)*youtu(\.?)be(\.com)?/  # match youtube's domains
        (\#/)? # for mobile urls
        (embed/|shorts/|watch/|live/)?  # match the embed/shorts/watch url syntax
        (v/)?
        (watch\?v=)?  # match the youtube page url
        (ytscreeningroom\?v=)?
        (feeds/api/videos/)?
        (user\S*[^\w\-\s])?
        (?P<code>[\w\-]{11})(?![\w\-])[a-z0-9;:@?&%=+/\$_.-]*  # match and extract
    """,
    re.IGNORECASE | re.VERBOSE,
)
VIMEO_RE = re.compile(
    r"""(?:^|//)(?:[\w-]+\.)*vimeo\.com/(video/)?(channels/(.*/)?)?((.+)/review/)?(?P<code>[0-9]+)(?![0-9A-Za-z])""",
    re.IGNORECASE,
)
SRF_RE = [
    re.compile(r)
    for r in (
        r"(https?:)?\/\/(www\.)?(srf\.ch\/play|tp\.srgssr\.ch\/p)\/(?P<type>radio|tv).*?id=.*",
        r"(https?:)?\/\/(www\.)?(srf\.ch\/play|tp\.srgssr\.ch\/p)\/(?P<type>radio|tv)/redirect/detail/(?P<id>[\w\-]+)",
        r"(https?:)?\/\/(www\.)?(srf\.ch\/play|tp\.srgssr\.ch\/p)\/.*?urn=urn:(?P<business_unit>srf|rtr|rts):(?P<type>.*?):(?P<id>[\w\-]+)",
    )
]


def _wrap(html, provider, wrap):
    if not wrap:
        return html
    return format_html(
        '<div class="responsive-embed widescreen {}">{}</div>', provider, html
    )


def embed_youtube(url, *, wrap=True):
    """
    Return HTML for embedding YouTube videos or ``None``, if argument isn't a
    YouTube link.

    The YouTube ``<iframe>`` is wrapped in a
    ``<div class="responsive-embed widescreen youtube">`` element unless
    ``wrap=False`` is passed.
    """
    match = YOUTUBE_RE.search(url)
    if not match:
        return None
    d = match.groupdict()
    return _wrap(
        mark_safe(
            f'<iframe src="https://www.youtube.com/embed/{d["code"]}?rel=0" '
            f'frameborder="0" allow="autoplay; fullscreen" '
            f'referrerpolicy="strict-origin-when-cross-origin" allowfullscreen="">'
            f"</iframe>"
        ),
        "youtube",
        wrap,
    )


def embed_vimeo(url, *, wrap=True):
    """
    Return HTML for embedding Vimeo videos or ``None``, if argument isn't a
    Vimeo link.

    The Vimeo ``<iframe>`` is wrapped in a
    ``<div class="responsive-embed widescreen vimeo">`` element unless
    ``wrap=False`` is passed.
    """
    match = VIMEO_RE.search(url)
    if not match:
        return None
    d = match.groupdict()
    return _wrap(
        mark_safe(
            f'<iframe src="https://player.vimeo.com/video/{d["code"]}?dnt=1"'
            f' frameborder="0" allow="autoplay; fullscreen" allowfullscreen="">'
            f"</iframe>"
        ),
        "vimeo",
        wrap,
    )


def embed_srf(url, *, wrap=True):
    """
    Return HTML for embedding videos from SRF or ``None``, if argument isn't
    a SRF link.

    The ``<iframe>`` is wrapped in a
    ``<div class="responsive-embed widescreen srfplay">`` element unless
    ``wrap=False`` is passed.
    """
    try:
        match = next(filter(None, (r.search(url) for r in SRF_RE)))
    except StopIteration:
        return None

    d = match.groupdict()
    params = parse.parse_qs(parse.urlparse(url).query)

    id_ = d.get("id") or params.get("id", [""])[0]
    if not id_:
        return None
    type_ = "video" if d["type"] in ("tv", "video") else "audio"
    business_unit = d.get("business_unit", "srf")

    start = p[0] if (p := params.get("start")) else ""
    query = parse.urlencode(
        {"urn": f"urn:{business_unit}:{type_}:{id_}", "start": start}, safe=":"
    )
    return _wrap(
        format_html(
            '<iframe src="//srf.ch/play/embed?{}" '
            'allowfullscreen frameborder="0" name="" '
            'allow="geolocation *; autoplay; encrypted-media"></iframe>',
            query,
        ),
        "srfplay",
        wrap,
    )


_default_handlers = [embed_youtube, embed_vimeo, embed_srf]


def embed(url, *, handlers=_default_handlers, wrap=True):
    """embed(url, *, handlers=[embed_youtube, embed_vimeo, embed_srf], wrap=True)
    Run a selection of embedding handlers and return the first value, or
    ``None`` if URL couldn't be processed by any handler.

    ``wrap=False`` is passed on to the handlers, which then return the
    ``<iframe>`` without the ``<div class="responsive-embed ...">`` wrapper
    so that projects can render their own markup. Custom handlers have to
    accept the ``wrap`` keyword argument to be used with ``wrap=False``.

    You could write your own handler converting the URL argument into a plain
    old anchor element or maybe even
    :func:`feincms3.plugins.external.oembed_html` if you wanted to fall back to
    oEmbed.
    """
    kwargs = {} if wrap else {"wrap": False}
    for handler in handlers:
        html = handler(url, **kwargs)
        if html is not None:
            return html
