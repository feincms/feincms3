"""
Page middleware (``feincms3.root.middleware``)
~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~

The guide recommends using a middleware for the feincms3 pages app. This module
offers helpers and utilities to reduce the amount of code you have to write.
The reason why this module is called ``root`` is that the page app's mountpoint
has to be the Python app's mountpoint when using this since the middleware uses
the value of ``request.path_info`` to find a page for the current request.

If you have other requirements you may want to write your own
:ref:`urls-and-views` or investigate if modifying ``request.path_info`` works;
the latter isn't recommended though since it's not officially supported by
Django.

Example code for using this module (e.g. ``app.pages.middleware``):

.. code-block:: python

    from django.shortcuts import render
    from feincms3.root.middleware import add_redirect_handler, create_page_if_404_middleware

    from app.pages.models import Page
    from app.pages.utils import page_context

    # The page handler receives the request and the page.
    # ``add_redirect_handler`` wraps the handler function with support for the
    # RedirectMixin.
    @add_redirect_handler
    def handler(request, page):
        return render(request, page.type.template_name, page_context(request, page=page))

    # This is the middleware which you want to add to ``MIDDLEWARE`` as
    # ``app.pages.middleware.page_if_404_middleware``. The middleware should be
    # added in the last position except if you have a very good reason not to
    # do this.
    page_if_404_middleware = create_page_if_404_middleware(
        # queryset=Page.objects.active() works too (if .active() doesn't use
        # get_language or anything similar)
        queryset=lambda request: Page.objects.active(),

        handler=handler,
    )

Building a preview functionality
--------------------------------

If you wish that editors can view a page which isn't active yet, here's how
to do that. It's basically the same as above except for the fact that the
queryset function depends on the user's permission to view pages. Checking
``request.user.is_staff`` isn't enough, staff users may not have access to
pages in the admin at all.

If you're using feincms3 applications, it may happen that you want to preview
an application site. This doesn't work without overriding the list of apps
passed to :func:`~feincms3.applications.apps_urlconf`. The easier way to check
if the preview should be rendered is to use the fact that most feincms3
application page types won't have ``template_name`` set. Returning a 404 error
in this case is a good alternative to crashing with an ``IsADirectoryError``
because the Django templates backend tries to load the ``templates`` directory
itself instead of a template file.

.. code-block:: python

    def pages(request):
        if request.user.has_perm("pages.view_page"):
            return Page.objects.all()
        return Page.objects.active()

    @add_redirect_handler
    def handler(request, page):
        if not page.type.template_name:
            raise Http404(
                f"The page type {page.type.key!r} doesn't have a template name."
            )
        return render(
            request,
            page.type.template_name,
            page_context(request, page=page),
        )

    page_if_404_middleware = create_page_if_404_middleware(
        queryset=pages,
        handler=handler,
    )
"""

from functools import wraps

from django.conf import settings
from django.http import (
    HttpResponseNotFound,
    HttpResponsePermanentRedirect,
    HttpResponseRedirect,
)
from django.utils.translation import get_supported_language_variant
from django.utils.translation.trans_real import (
    language_code_re,
    parse_accept_lang_header,
)


class UseRootMiddlewareResponse(HttpResponseNotFound):
    """
    Used by feincms3.root.passthru to tell the middleware to do its thing

    You can return this response from your own views as well if some view
    cannot handle a request and you want to allow the root middleware to try
    handling the current request. If you just raise ``Http404`` or return a
    stock ``HttpResponseNotFound`` response the root middleware will do
    nothing.

    As an example, of ``get_object_or_404(Thing, pk=pk)`` you could do the
    following if you want to fall back to the root middleware:

    .. code-block:: python

        from feincms3.root.middleware import UseRootMiddlewareResponse

        def view(request, pk):
            if thing := Thing.objects.filter(pk=pk).first():
                return render(...)
            return UseRootMiddlewareResponse()

    This makes the root middleware check the pages for a match, and still
    return the 404 if no page could be found.
    """


def create_page_if_404_middleware(*, queryset, handler, language_code_redirect=False):
    """
    Create a middleware for handling pages

    This utility is there for your convenience, you do not have to use it. The
    returned middleware already handles returning non-404 responses as-is,
    fetching a page instance from the database and calling a user-defined
    handler on success. It optionally also supports redirecting requests to the
    root of the app to a language-specific landing page.

    Required arguments:

    - ``queryset``: A page queryset or a callable accepting the request and
      returning a page queryset.
    - ``handler``: A callable accepting the request and a page and returning a
      response.

    Optional arguments:

    - ``language_code_redirect`` (``False``): Redirect visitor to the language
      code prefix (e.g. ``/en/``, ``/de-ch/``) if request path equals the
      script prefix (generally ``/``), no active page for ``/`` exists and the
      prefixed version exists. If there is no page for the active language,
      the other languages from the ``Accept-Language`` header are tried in
      order of preference, and finally ``settings.LANGUAGE_CODE``.
    """

    def outer(get_response):
        def inner(request):
            response = get_response(request)
            if response.status_code != 404 or (
                request.resolver_match
                and not isinstance(response, UseRootMiddlewareResponse)
            ):
                # Response is not a 404 OR the 404 comes from a resolved view
                # which also didn't return a UseRootMiddlewareResponse.
                return response
            if "\x00" in request.path_info:
                # NUL bytes cannot occur in a page's path and crash backends
                # such as PostgreSQL if used in a query, so bail out early.
                return response
            qs = queryset(request) if callable(queryset) else queryset._clone()
            if language_code_redirect and request.path_info == "/":
                # Fetch the root page and all redirect candidates at once
                targets = [f"/{code}/" for code in _redirect_language_codes(request)]
                pages = {
                    page.path: page for page in qs.filter(path__in=["/", *targets])
                }
                if page := pages.get("/"):
                    return handler(request, page)
                if target := next((t for t in targets if t in pages), None):
                    # request.path includes the script prefix
                    return HttpResponseRedirect(f"{request.path}{target[1:]}")
                return response
            if page := qs.filter(path=request.path_info).first():
                return handler(request, page)
            if settings.APPEND_SLASH and not request.path_info.endswith("/"):
                target = request.path_info + "/"
                if qs.filter(path=target).exists():
                    return HttpResponsePermanentRedirect(
                        request.get_full_path(force_append_slash=True)
                    )
            return response

        return inner

    return outer


def _redirect_language_codes(request):
    """
    Return the language codes to try for the root redirect, in order

    The active language comes first, followed by the other supported languages
    from the ``Accept-Language`` header and ``settings.LANGUAGE_CODE``.
    """
    codes = [request.LANGUAGE_CODE]
    accept = request.headers.get("accept-language", "")
    for accept_lang, _q in parse_accept_lang_header(accept):
        if accept_lang == "*":
            break
        if not language_code_re.search(accept_lang):
            continue
        try:
            codes.append(get_supported_language_variant(accept_lang))
        except LookupError:
            continue
    codes.append(settings.LANGUAGE_CODE)
    return list(dict.fromkeys(codes))


def add_redirect_handler(handler):
    """
    Wrap the page handler in a redirect mixin handler
    """

    @wraps(handler)
    def inner(request, page):
        if redirect_to := page.get_redirect_url():
            return HttpResponseRedirect(redirect_to)
        return handler(request, page)

    return inner
