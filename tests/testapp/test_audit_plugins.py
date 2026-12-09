import io

import pytest
from django.contrib import admin
from django.core.management import CommandError, call_command

from feincms3.renderer import RegionRenderer
from testapp import models


renderer = RegionRenderer()
for plugin in (models.RichText, models.Image, models.Snippet, models.External):
    renderer.register(plugin, "")

invalid_renderer = RegionRenderer()
invalid_renderer.register(models.Article, "")


def audit(*args):
    stdout = io.StringIO()
    call_command("audit_plugins", *args, stdout=stdout)
    return stdout.getvalue()


@pytest.mark.django_db
def test_audit_plugins_ok():
    """The testapp's plugins are all registered"""
    output = audit("--renderer", "testapp.renderer.renderer")
    assert output.strip() == "No problems found."
    assert "Pass --renderer" in audit()


@pytest.mark.django_db
def test_audit_plugins_problems(monkeypatch):
    """Missing inlines and renderer registrations are reported"""
    page_admin = admin.site._registry[models.Page]
    monkeypatch.setattr(
        page_admin,
        "inlines",
        [inline for inline in page_admin.inlines if inline.model is not models.Image],
    )
    path = f"{__name__}.renderer"

    # No rows, no failure
    output = audit("--renderer", path)
    assert "testapp.Image: No inline in the admin of testapp.Page (no rows)" in output
    assert f"testapp.HTML: Not registered with {path} (no rows)" in output
    assert "No problems found." in output

    page = models.Page.objects.create(title="home", slug="home")
    models.Image.objects.create(parent=page, region="main", ordering=10)
    models.HTML.objects.create(parent=page, region="main", ordering=20)
    with pytest.raises(CommandError, match="Found 2 problem"):
        audit("--renderer", path)


@pytest.mark.django_db
def test_audit_plugins_unknown_registration():
    """Renderer registrations of models which aren't plugins are reported"""
    with pytest.raises(CommandError, match="Found 1 problem"):
        audit("--renderer", f"{__name__}.invalid_renderer")
