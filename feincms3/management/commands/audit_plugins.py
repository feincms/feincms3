from collections import defaultdict

from content_editor.models import PluginBase
from django.apps import apps
from django.contrib.admin import sites
from django.core.management.base import BaseCommand, CommandError
from django.utils.module_loading import import_string


def registered_inlines():
    """
    Return a mapping of models to the inline models of their admins on all
    admin sites. Only the static ``inlines`` attribute is inspected.
    """
    inlines = defaultdict(set)
    for site in sites.all_sites:
        for model, model_admin in site._registry.items():
            inlines[model].update(inline.model for inline in model_admin.inlines)
    return inlines


def plugin_models():
    """
    Return a mapping of content models to their concrete plugin models
    """
    plugins = defaultdict(list)
    for model in apps.get_models():
        if issubclass(model, PluginBase) and not model._meta.proxy:
            plugins[model._meta.get_field("parent").related_model].append(model)
    return plugins


class Command(BaseCommand):
    help = (
        "Report plugin models without admin inline or renderer registration and"
        " renderer registrations of unknown plugins."
    )

    def add_arguments(self, parser):
        parser.add_argument(
            "--renderer",
            action="append",
            default=[],
            dest="renderers",
            metavar="DOTTED.PATH",
            help=(
                "Import path of a RegionRenderer instance, e.g."
                " app.renderer.renderer. Can be passed several times."
            ),
        )

    def handle(self, *, renderers, verbosity, **options):
        renderers = {path: import_string(path) for path in renderers}
        if not renderers and verbosity:
            self.stdout.write("Pass --renderer to check renderer registrations too.\n")
        plugins = plugin_models()
        inlines = registered_inlines()
        all_plugins = {plugin for models in plugins.values() for plugin in models}
        problems = []

        def report(message, *, rows):
            # Only fail if content in the database is affected
            if rows:
                problems.append(message)
                self.stdout.write(f"{message} ({rows} rows)")
            else:
                self.stdout.write(f"{message} (no rows)")

        # Content models handled by each renderer
        rendered = defaultdict(list)
        for path, renderer in renderers.items():
            registered = renderer.plugins(fetch=False)
            for plugin in registered:
                if plugin not in all_plugins:
                    problems.append(f"{path}: {plugin} is not a concrete plugin model")
                    self.stdout.write(problems[-1])
                    continue
                parent = plugin._meta.get_field("parent").related_model
                if path not in rendered[parent]:
                    rendered[parent].append(path)

        for parent, models in sorted(
            plugins.items(), key=lambda item: item[0]._meta.label
        ):
            for model in sorted(models, key=lambda model: model._meta.label):
                rows = None
                label = model._meta.label
                if parent in inlines and model not in inlines[parent]:
                    rows = model._default_manager.count()
                    report(
                        f"{label}: No inline in the admin of {parent._meta.label}",
                        rows=rows,
                    )
                for path in rendered.get(parent, ()):
                    if model not in renderers[path].plugins(fetch=False):
                        if rows is None:
                            rows = model._default_manager.count()
                        report(f"{label}: Not registered with {path}", rows=rows)

        if problems:
            raise CommandError(f"Found {len(problems)} problem(s).")
        self.stdout.write("No problems found.")
