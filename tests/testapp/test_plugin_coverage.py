import io

import pytest
from django.contrib import admin
from django.core.management import CommandError, call_command

from feincms3 import plugin_coverage
from feincms3.renderer import RegionRenderer
from testapp import models


renderer = RegionRenderer()
for plugin in (models.RichText, models.Image, models.Snippet, models.External):
    renderer.register(plugin, "")

invalid_renderer = RegionRenderer()
invalid_renderer.register(models.Article, "")


def coverage(*args):
    stdout = io.StringIO()
    call_command("plugin_coverage", *args, stdout=stdout)
    return stdout.getvalue()


@pytest.mark.django_db
def test_plugin_coverage_ok():
    """The testapp's plugins are all registered"""
    output = coverage("--renderer", "testapp.renderer.renderer")
    assert output.strip() == "No problems found."
    assert "Pass --renderer" in coverage()


@pytest.mark.django_db
def test_plugin_coverage_problems(monkeypatch):
    """Missing inlines and renderer registrations are reported"""
    page_admin = admin.site._registry[models.Page]
    monkeypatch.setattr(
        page_admin,
        "inlines",
        [inline for inline in page_admin.inlines if inline.model is not models.Image],
    )
    path = f"{__name__}.renderer"

    # No rows, no failure
    output = coverage("--renderer", path)
    assert "testapp.Image: No inline in the admin of testapp.Page (no rows)" in output
    assert (
        f"testapp.HTML: Not registered with {path} (admin of testapp.Page) (no rows)"
    ) in output
    assert "No problems found." in output

    page = models.Page.objects.create(title="home", slug="home")
    models.Image.objects.create(parent=page, region="main", ordering=10)
    models.HTML.objects.create(parent=page, region="main", ordering=20)
    with pytest.raises(CommandError, match="Found 2 problem"):
        coverage("--renderer", path)


@pytest.mark.django_db
def test_plugin_coverage_unknown_registration():
    """Renderer registrations of models which aren't plugins are reported"""
    with pytest.raises(CommandError, match="Found 1 problem"):
        coverage("--renderer", f"{__name__}.invalid_renderer")


class GermanPage(models.Page):
    class Meta:
        proxy = True
        app_label = "testapp"


class BoldHTML(models.HTML):
    class Meta:
        proxy = True
        app_label = "testapp"


class BoldHTMLInline(admin.StackedInline):
    model = BoldHTML

    def get_queryset(self, request):
        return super().get_queryset(request).filter(html__startswith="<b>")


class GermanPageAdmin(admin.ModelAdmin):
    inlines = [BoldHTMLInline]

    def get_queryset(self, request):
        return super().get_queryset(request).filter(language_code="de")


proxy_renderer = RegionRenderer()
proxy_renderer.register(BoldHTML, "")


@pytest.fixture
def proxy_admin(monkeypatch):
    """An admin site with the admin of a proxy content model only"""
    site = admin.AdminSite(name="proxies")
    site.register(GermanPage, GermanPageAdmin)
    monkeypatch.setattr(admin.sites, "all_sites", [site])
    return site


@pytest.mark.django_db
def test_plugin_coverage_proxies(proxy_admin):
    """Proxy content models and proxy plugins are checked"""
    path = f"{__name__}.proxy_renderer:testapp.germanpage"
    assert "No problems found." in coverage("--renderer", path)

    de = models.Page.objects.create(title="de", slug="de", language_code="de")
    en = models.Page.objects.create(title="en", slug="en", language_code="en")
    # Not in the queryset of GermanPageAdmin
    models.RichText.objects.create(parent=en, region="main", ordering=10)
    models.HTML.objects.create(parent=en, region="main", ordering=20, html="<i>")
    # Covered by BoldHTMLInline and registered with the proxy renderer
    models.HTML.objects.create(parent=de, region="main", ordering=10, html="<b>")
    assert "No problems found." in coverage("--renderer", path)

    models.HTML.objects.create(parent=de, region="main", ordering=20, html="<i>")
    models.RichText.objects.create(parent=de, region="main", ordering=30)
    output = io.StringIO()
    with pytest.raises(CommandError, match="Found 2 problem"):
        call_command("plugin_coverage", "--renderer", path, stdout=output)
    output = output.getvalue()
    assert (
        "testapp.HTML: Rows not covered by the inlines in the admin of"
        " testapp.GermanPage (1 rows)"
    ) in output
    assert (
        "testapp.RichText: No inline in the admin of testapp.GermanPage (1 rows)"
    ) in output

    # The renderer doesn't know the proxy plugin
    output = io.StringIO()
    with pytest.raises(CommandError, match="Found 3 problem"):
        call_command(
            "plugin_coverage",
            "--renderer",
            f"{__name__}.renderer:testapp.germanpage",
            stdout=output,
        )
    assert (
        f"testapp.BoldHTML: Not registered with {__name__}.renderer"
        " (admin of testapp.GermanPage) (1 rows)"
    ) in output.getvalue()


@pytest.mark.django_db
def test_plugin_coverage_unknown_scope(proxy_admin):
    with pytest.raises(CommandError, match="testapp.page has no admin"):
        coverage("--renderer", f"{__name__}.proxy_renderer:testapp.page")


@pytest.mark.django_db
def test_plugin_coverage_skips_admins_without_plugin_inlines(monkeypatch):
    site = admin.AdminSite(name="plain")
    site.register(models.Page)
    monkeypatch.setattr(admin.sites, "all_sites", [site])
    page = models.Page.objects.create(title="home", slug="home")
    models.RichText.objects.create(parent=page, region="main", ordering=10)
    assert coverage().endswith("No problems found.\n")


@pytest.mark.django_db
def test_plugin_coverage_tools(proxy_admin):
    """The tools check a subset of the content of an admin"""
    model_admin = proxy_admin._registry[GermanPage]
    de1 = models.Page.objects.create(title="1", slug="1", language_code="de")
    de2 = models.Page.objects.create(title="2", slug="2", language_code="de")
    models.RichText.objects.create(parent=de1, region="main", ordering=10)
    models.HTML.objects.create(parent=de2, region="main", ordering=10, html="<b>")

    assert [inline.model for inline in plugin_coverage.admin_inlines(model_admin)] == [
        BoldHTML
    ]
    findings = [f for f in plugin_coverage.missing_inlines(model_admin) if f.rows]
    assert [(f.model, f.rows) for f in findings] == [(models.RichText, 1)]
    assert str(findings[0]) == (
        "testapp.RichText: No inline in the admin of testapp.GermanPage (1 rows)"
    )
    parents = models.Page.objects.filter(pk=de2.pk)
    findings = plugin_coverage.missing_inlines(model_admin, parents=parents)
    assert not [f for f in findings if f.rows]

    findings = plugin_coverage.missing_registrations(
        renderer, model_admin, name="renderer"
    )
    assert [(f.model, f.rows) for f in findings] == [(BoldHTML, 1)]
    assert plugin_coverage.missing_registrations(proxy_renderer, model_admin) == []

    assert plugin_coverage.unknown_registrations(renderer) == []
    assert [
        f.model for f in plugin_coverage.unknown_registrations(invalid_renderer)
    ] == [models.Article]
