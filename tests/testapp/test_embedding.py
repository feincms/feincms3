from feincms3.embedding import embed


def test_no_handlers():
    """Embed video without handlers"""
    assert embed("stuff") is None


def test_youtube():
    """YouTube video embedding works"""
    assert (
        embed("https://www.youtube.com/watch?v=dQw4w9WgXcQ")
        == """\
<div class="responsive-embed widescreen youtube"><iframe \
src="https://www.youtube.com/embed/dQw4w9WgXcQ?rel=0" frameborder="0" \
allow="autoplay; fullscreen" referrerpolicy="strict-origin-when-cross-origin" \
allowfullscreen=""></iframe></div>"""
    )

    assert (
        embed("https://youtu.be/y7-s5ZvC_2A")
        == """\
<div class="responsive-embed widescreen youtube"><iframe \
src="https://www.youtube.com/embed/y7-s5ZvC_2A?rel=0" frameborder="0" \
allow="autoplay; fullscreen" referrerpolicy="strict-origin-when-cross-origin" \
allowfullscreen=""></iframe></div>"""
    )

    assert embed("https://www.youtube.com/watch?v=4zGnNmncJWg&feature=emb_title")
    assert embed(
        "https://www.youtube.com/watch?v=DYu_bGbZiiQ&list=RDJMOOG7rWTPg&index=7"
    )
    assert embed("https://www.youtube.com/watch/ZumRshfKdtM")
    assert embed("https://www.youtube.com/shorts/ZumRshfKdtM")

    assert (
        embed("https://www.youtube.com/live/ljSZ0xrJjCs")
        == """\
<div class="responsive-embed widescreen youtube"><iframe \
src="https://www.youtube.com/embed/ljSZ0xrJjCs?rel=0" frameborder="0" \
allow="autoplay; fullscreen" referrerpolicy="strict-origin-when-cross-origin" \
allowfullscreen=""></iframe></div>"""
    )


def test_lookalike_hosts_are_not_embedded():
    """URLs on lookalike hosts or with overlong IDs aren't embedded"""
    assert embed("https://fakeyoutube.com/watch?v=dQw4w9WgXcQ") is None
    assert embed("https://youtube.com.evil.example/watch?v=dQw4w9WgXcQ") is None
    assert embed("https://example.com/?next=youtube.com/watch?v=dQw4w9WgXcQ") is None
    assert embed("https://www.youtube.com/watch?v=dQw4w9WgXcQQ") is None
    assert embed("https://youtu.be/dQw4w9WgXcQextra") is None
    assert embed("https://fakevimeo.com/12345") is None
    assert embed("https://vimeo.com/12345abc") is None


def test_vimeo():
    """Vimeo video embedding works"""
    assert (
        embed("https://vimeo.com/455728498")
        == """\
<div class="responsive-embed widescreen vimeo"><iframe \
src="https://player.vimeo.com/video/455728498?dnt=1" frameborder="0" \
allow="autoplay; fullscreen" allowfullscreen=""></iframe></div>"""
    )

    assert embed("https://player.vimeo.com/video/417955670")

    assert (
        embed("https://vimeo.com/12345678/3213124324")
        == """\
<div class="responsive-embed widescreen vimeo"><iframe \
src="https://player.vimeo.com/video/12345678?dnt=1" frameborder="0" \
allow="autoplay; fullscreen" allowfullscreen=""></iframe></div>"""
    )


def test_srf():
    """SRF embedding works and escapes values taken from the query string"""
    assert (
        embed("https://www.srf.ch/play/tv/redirect/detail/abc-123?start=10")
        == """\
<div class="responsive-embed widescreen srfplay"><iframe \
src="//srf.ch/play/embed?urn=urn:srf:video:abc-123&amp;start=10" \
allowfullscreen frameborder="0" name="" \
allow="geolocation *; autoplay; encrypted-media"></iframe></div>"""
    )

    html = embed(
        "https://www.srf.ch/play/tv/redirect/detail/abc-123"
        "?start=10'><script>alert(1)</script>"
    )
    assert "<script>" not in html
    assert "'" not in html.split('src="')[1].split('"')[0]


def test_srf_without_id():
    """SRF URLs without an ID aren't embedded instead of crashing"""
    assert embed("https://www.srf.ch/play/tv/sendung?video_id=123") is None


def test_without_wrapper():
    """wrap=False returns the iframe without the wrapper element"""
    assert (
        embed("https://www.youtube.com/watch?v=dQw4w9WgXcQ", wrap=False)
        == """\
<iframe src="https://www.youtube.com/embed/dQw4w9WgXcQ?rel=0" frameborder="0" \
allow="autoplay; fullscreen" referrerpolicy="strict-origin-when-cross-origin" \
allowfullscreen=""></iframe>"""
    )
    assert (
        embed("https://vimeo.com/455728498", wrap=False)
        == """\
<iframe src="https://player.vimeo.com/video/455728498?dnt=1" frameborder="0" \
allow="autoplay; fullscreen" allowfullscreen=""></iframe>"""
    )
    assert embed(
        "https://www.srf.ch/play/tv/redirect/detail/abc-123", wrap=False
    ).startswith('<iframe src="//srf.ch/play/embed?urn=urn:srf:video:abc-123')


def test_custom_handlers_without_wrap():
    """Custom handlers not knowing about wrap still work with the default"""
    assert embed("x", handlers=[lambda url: f"<a>{url}</a>"]) == "<a>x</a>"
