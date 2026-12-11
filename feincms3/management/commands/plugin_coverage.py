from django.apps import apps
from django.core.management.base import BaseCommand, CommandError
from django.utils.module_loading import import_string

from feincms3.plugin_coverage import (
    Finding,
    content_admins,
    missing_inlines,
    missing_registrations,
    plugin_models,
    superuser_request,
    unknown_registrations,
)


def _label(model):
    return model._meta.label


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
            metavar="DOTTED.PATH[:APP_LABEL.MODEL]",
            help=(
                "Import path of a RegionRenderer instance, e.g."
                " app.renderer.renderer. Can be passed several times. Append"
                " the label of a model, e.g. app.renderer.renderer:app.page, to"
                " only check the content in the admin of this model, e.g. a proxy."
            ),
        )

    def handle(self, *, renderers, verbosity, **options):
        if not renderers and verbosity:
            self.stdout.write("Pass --renderer to check renderer registrations too.\n")
        self.request = superuser_request()
        self.plugins = plugin_models()
        self.admins = content_admins(self.plugins)
        self.problems = []

        for _model, model_admin in self.admins:
            self.report(missing_inlines(model_admin, request=self.request))
        for spec in renderers:
            self.missing_registrations(spec)

        if self.problems:
            raise CommandError(f"Found {len(self.problems)} problem(s).")
        self.stdout.write("No problems found.")

    def report(self, findings, *, always=False):
        for finding in findings:
            self.stdout.write(str(finding))
            # Only fail if content in the database is affected
            if always or finding.rows:
                self.problems.append(finding)

    def missing_registrations(self, spec):
        path, _sep, scope = spec.partition(":")
        renderer = import_string(path)
        self.report(unknown_registrations(renderer, name=path), always=True)

        if scope:
            scope_model = apps.get_model(scope)
            checked = [ma for model, ma in self.admins if model is scope_model]
            if not checked:
                raise CommandError(f"{spec}: {scope} has no admin.")
        else:
            all_plugins = {p for models in self.plugins.values() for p in models}
            registered = {p._meta.concrete_model for p in renderer.plugins(fetch=False)}
            parents = {
                plugin._meta.get_field("parent").related_model
                for plugin in registered & all_plugins
            }
            checked = [
                ma for model, ma in self.admins if model._meta.concrete_model in parents
            ]
            # Content models without admins: Check the concrete plugin models
            with_admin = {model._meta.concrete_model for model, _ma in self.admins}
            self.report(
                Finding(
                    plugin,
                    f"{_label(plugin)}: Not registered with {path}",
                    plugin._default_manager.count(),
                )
                for parent in sorted(parents - with_admin, key=_label)
                for plugin in sorted(self.plugins[parent], key=_label)
                if plugin not in registered
            )

        for model_admin in checked:
            self.report(
                missing_registrations(
                    renderer, model_admin, request=self.request, name=path
                )
            )
