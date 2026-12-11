"""
Tools for finding plugin content which isn't covered by the inlines of an admin
or by the registrations of a renderer, i.e. content which cannot be edited or
isn't shown

The ``plugin_coverage`` management command uses these tools; projects can use
them for their own checks, e.g. of the content of a subset of the objects in an
admin.

The tools return lists of :class:`Finding` instances. A finding without rows
means that the configuration is incomplete but no content is affected (yet).
"""

from collections import defaultdict
from dataclasses import dataclass

from content_editor.models import PluginBase
from django.apps import apps
from django.contrib.admin import sites
from django.http import HttpRequest


__all__ = [
    "Finding",
    "admin_inlines",
    "content_admins",
    "missing_inlines",
    "missing_registrations",
    "plugin_models",
    "superuser_request",
    "unknown_registrations",
]


@dataclass(frozen=True)
class Finding:
    #: The plugin or inline model concerned
    model: type
    #: A description of the problem
    message: str
    #: The number of rows affected
    rows: int

    def __str__(self):
        rows = f"{self.rows} rows" if self.rows else "no rows"
        return f"{self.message} ({rows})"


class _Superuser:
    """
    Stand-in for a superuser so that admin and inline querysets aren't limited
    by permissions
    """

    pk = id = None
    is_active = is_staff = is_superuser = is_authenticated = True
    is_anonymous = False

    def has_perm(self, perm, obj=None):
        return True

    def has_perms(self, perm_list, obj=None):
        return True

    def has_module_perms(self, app_label):
        return True


def superuser_request():
    """
    Return a GET request of a stand-in superuser for fetching the querysets of
    model admins and inlines
    """
    request = HttpRequest()
    request.method = "GET"
    request.user = _Superuser()
    return request


def plugin_models():
    """
    Return a mapping of content models to their concrete plugin models
    """
    plugins = defaultdict(list)
    for model in apps.get_models():
        if issubclass(model, PluginBase) and not model._meta.proxy:
            plugins[model._meta.get_field("parent").related_model].append(model)
    return plugins


def content_admins(content_models=None):
    """
    Return a list of ``(model, model_admin)`` tuples of the admins on all admin
    sites whose model (or its concrete model, if the model is a proxy) is one
    of the content models, by default all models with plugins
    """
    if content_models is None:
        content_models = plugin_models()
    return sorted(
        (
            (model, model_admin)
            for site in sites.all_sites
            for model, model_admin in site._registry.items()
            if model._meta.concrete_model in content_models
        ),
        key=lambda item: (item[0]._meta.label, item[1].admin_site.name),
    )


def admin_inlines(model_admin):
    """
    Return instances of the plugin inlines of a model admin. Only the static
    ``inlines`` attribute is inspected.
    """
    plugins = _plugins_of(model_admin.model)
    return [
        inline(model_admin.model, model_admin.admin_site)
        for inline in model_admin.inlines
        if inline.model._meta.concrete_model in plugins
    ]


def _plugins_of(model):
    return plugin_models().get(model._meta.concrete_model, [])


def _label(model):
    return model._meta.label


def missing_inlines(model_admin, *, parents=None, request=None):
    """
    Return findings for plugin rows of the content in the model admin which
    aren't shown by any inline of the model admin

    ``parents`` defaults to the queryset of the model admin. Model admins
    without any plugin inlines are skipped since they aren't for editing
    content.
    """
    request = request or superuser_request()
    if parents is None:
        parents = model_admin.get_queryset(request)
    model = model_admin.model
    inlines = admin_inlines(model_admin)
    if not inlines:
        return []

    findings = []
    for plugin in sorted(_plugins_of(model), key=_label):
        rows = plugin._default_manager.filter(parent__in=parents)
        covered = [
            inline.get_queryset(request).values("pk")
            for inline in inlines
            if inline.model._meta.concrete_model is plugin
        ]
        if not covered:
            findings.append(
                Finding(
                    plugin,
                    f"{_label(plugin)}: No inline in the admin of {_label(model)}",
                    rows.count(),
                )
            )
            continue
        for queryset in covered:
            rows = rows.exclude(pk__in=queryset)
        if count := rows.count():
            findings.append(
                Finding(
                    plugin,
                    f"{_label(plugin)}: Rows not covered by the inlines in the"
                    f" admin of {_label(model)}",
                    count,
                )
            )
    return findings


def missing_registrations(
    renderer, model_admin, *, parents=None, request=None, name=None
):
    """
    Return findings for plugin inlines of the model admin whose model isn't
    registered with the renderer

    ``parents`` defaults to the queryset of the model admin. ``name`` is used
    in messages instead of the renderer's ``repr()``.
    """
    request = request or superuser_request()
    if parents is None:
        parents = model_admin.get_queryset(request)
    name = name or repr(renderer)
    registered = renderer.plugins(fetch=False)
    return [
        Finding(
            inline.model,
            f"{_label(inline.model)}: Not registered with {name}"
            f" (admin of {_label(model_admin.model)})",
            inline.get_queryset(request).filter(parent__in=parents).count(),
        )
        for inline in sorted(
            admin_inlines(model_admin), key=lambda inline: _label(inline.model)
        )
        if inline.model not in registered
    ]


def unknown_registrations(renderer, *, name=None):
    """
    Return findings for renderer registrations of models which aren't plugins
    """
    name = name or repr(renderer)
    all_plugins = {p for models in plugin_models().values() for p in models}
    return [
        Finding(plugin, f"{name}: {plugin} is not a plugin model", 0)
        for plugin in renderer.plugins(fetch=False)
        if plugin._meta.concrete_model not in all_plugins
    ]
