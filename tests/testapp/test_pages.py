import re
from types import SimpleNamespace

import pytest
from django.contrib.auth.models import Permission, User
from django.core.checks import Warning
from django.core.exceptions import ValidationError
from django.db import IntegrityError, connection, transaction
from django.test.utils import CaptureQueriesContext, isolate_apps, override_settings
from django.urls import reverse
from pytest_django.asserts import assertContains, assertRedirects

from feincms3 import mixins
from feincms3.mixins import language_matches_parent
from feincms3.pages import AbstractPage
from testapp.admin import PageAdmin
from testapp.models import Article, Category, Entry, Page


def zero_management_form_data(prefix):
    return {
        f"{prefix}-TOTAL_FORMS": 0,
        f"{prefix}-INITIAL_FORMS": 0,
    }


def merge_dicts(*dicts):
    res = {}
    for d in dicts:
        res.update(d)
    return res


@pytest.fixture
def user():
    return User.objects.create_superuser("admin", "admin@test.ch", "blabla")


@pytest.fixture
def client(client, user):
    client.force_login(user)
    return client


@pytest.mark.django_db
def test_modules(client):
    """Admin modules are present, necessary JS too"""
    response = client.get("/admin/")
    assertContains(response, '<a href="/admin/testapp/page/">Pages</a>', 1)

    response = client.get("/admin/testapp/page/")
    assertContains(response, "/static/tree_queries/tree_admin.css", 1)
    assert "/static/content_editor/index.js" not in response.content.decode()

    response = client.get("/admin/testapp/page/add/")
    assertContains(response, "/static/content_editor/index.js", 1)


@pytest.mark.django_db
def test_add_empty_page(client):
    """Add a page without content, test path generation etc"""
    response = client.post(
        "/admin/testapp/page/add/",
        merge_dicts(
            {
                "title": "Home EN",
                "slug": "home-en",
                "path": "/en/",
                "static_path": 1,
                "language_code": "en",
                "is_active": 1,
                "menu": "main",
                "page_type": "standard",
            },
            zero_management_form_data("testapp_richtext_set"),
            zero_management_form_data("testapp_image_set"),
            zero_management_form_data("testapp_snippet_set"),
            zero_management_form_data("testapp_external_set"),
            zero_management_form_data("testapp_html_set"),
        ),
    )

    assertRedirects(response, "/admin/testapp/page/")

    page = Page.objects.get()
    assert page.slug == "home-en"
    assert page.path == "/en/"  # static_path!

    response = client.get(page.get_absolute_url())
    assertContains(response, "<h1>Home EN</h1>", 1)


@pytest.mark.django_db
def test_add_page(client):
    """Add a page with some content and test rich text cleansing"""
    response = client.post(
        "/admin/testapp/page/add/",
        merge_dicts(
            {
                "title": "Home EN",
                "slug": "home-en",
                "path": "/en/",
                "static_path": 1,
                "language_code": "en",
                "is_active": 1,
                "menu": "main",
                "page_type": "standard",
            },
            zero_management_form_data("testapp_richtext_set"),
            zero_management_form_data("testapp_image_set"),
            zero_management_form_data("testapp_snippet_set"),
            zero_management_form_data("testapp_external_set"),
            zero_management_form_data("testapp_html_set"),
            {
                "testapp_richtext_set-0-text": '<span style="font-weight:bold">Hello!</span>',
                "testapp_richtext_set-TOTAL_FORMS": 1,
                "testapp_richtext_set-0-region": "main",
                "testapp_richtext_set-0-ordering": 10,
            },
        ),
    )

    assertRedirects(response, "/admin/testapp/page/")

    page = Page.objects.get()
    assert page.slug == "home-en"
    assert page.path == "/en/"  # static_path!

    response = client.get(page.get_absolute_url())
    assertContains(response, "<h1>Home EN</h1>", 1)
    assertContains(
        response,
        "<strong>Hello!</strong>",
        1,  # HTML cleansing worked.
    )


@pytest.mark.django_db
def test_navigation_and_changelist(client):
    """Test menu template tags and the admin changelist"""
    home_de = Page.objects.create(
        title="home",
        slug="home",
        path="/de/",
        static_path=True,
        language_code="de",
        is_active=True,
        menu="main",
    )
    home_en = Page.objects.create(
        title="home",
        slug="home",
        path="/en/",
        static_path=True,
        language_code="en",
        is_active=True,
        menu="main",
    )

    for slug in ("a", "b", "c", "d"):
        Page.objects.create(
            title=f"{slug}-{home_en.language_code}",
            slug=f"{slug}-{home_en.language_code}",
            static_path=False,
            language_code=home_en.language_code,
            is_active=True,
            menu="main",
            parent_id=home_en.pk,
        )
        sub = Page.objects.create(
            title=f"{slug}-{home_de.language_code}",
            slug=f"{slug}-{home_de.language_code}",
            static_path=False,
            language_code=home_de.language_code,
            is_active=True,
            menu="main",
            parent_id=home_de.pk,
        )

        # Create subpage
        Page.objects.create(
            title="sub",
            slug="sub",
            static_path=False,
            language_code=sub.language_code,
            is_active=True,
            menu="main",
            parent_id=sub.pk,
        )

    # Create inactive page
    Page.objects.create(
        title="inactive",
        slug="inactive",
        static_path=False,
        language_code=home_de.language_code,
        is_active=False,
        menu="main",
        parent_id=home_de.pk,
    )

    response = client.get("/en/a-en/")
    assertContains(response, '<a class="active" href="/en/a-en/">a-en</a>', 1)
    assert "/de/" not in response.content.decode()
    # No subnavigation (main nav has a class)
    assert "<nav>" not in response.content.decode()

    response = client.get("/de/b-de/")
    assertContains(response, '<a class="active" href="/de/b-de/">b-de</a>', 1)
    assert "/en/" not in response.content.decode()

    # 4 Subnavigations
    assertContains(response, "<nav>", 4)

    assert "inactive" not in response.content.decode()

    response = client.get("/de/not-exists/")
    assert response.status_code == 404

    # Changelist and filtering
    assertContains(
        client.get("/admin/testapp/page/"),
        'name="_selected_action"',
        15,  # 15 pages
    )
    assertContains(
        client.get(f"/admin/testapp/page/?ancestor={home_de.pk}"),
        'name="_selected_action"',
        10,  # 10 de
    )
    assertContains(
        client.get(f"/admin/testapp/page/?ancestor={home_en.pk}"),
        'name="_selected_action"',
        5,  # 5 en
    )
    assertContains(
        client.get("/admin/testapp/page/"),
        'href="?ancestor=',
        11,  # 2 root pages, 5 de children, 4 en children
    )
    assertRedirects(
        client.get("/admin/testapp/page/?ancestor=abc", follow=False),
        "/admin/testapp/page/?e=1",
    )


@pytest.fixture
def duplicated_path_setup():
    """Set up a page structure which leads to duplicated paths when
    sub's parent is set to home"""
    home = Page.objects.create(
        title="home", slug="home", path="/en/", static_path=True, language_code="en"
    )
    Page.objects.create(
        parent=home,
        title="sub",
        slug="sub",
        path="/en/sub/page/",
        static_path=True,
        language_code="en",
    )
    sub = Page.objects.create(title="sub", slug="sub")
    Page.objects.create(parent=sub, title="page", slug="page")

    assert sub.get_absolute_url() == "/sub/"
    assert home.get_absolute_url() == "/en/"

    return home, sub


@pytest.mark.django_db
def test_duplicated_path_save(duplicated_path_setup):
    """Saving the model should not handle the database integrity error"""
    home, sub = duplicated_path_setup

    sub.parent = home
    with transaction.atomic(), pytest.raises(IntegrityError):
        sub.save()


@pytest.mark.django_db
def test_duplicated_path_changeform(client, duplicated_path_setup):
    """The change form should not crash but handle the constraint error"""
    home, sub = duplicated_path_setup

    response = client.post(
        f"/admin/testapp/page/{sub.pk}/change/",
        merge_dicts(
            {
                "parent": home.pk,
                "title": "sub",
                "slug": "sub",
                "language_code": "en",
                "page_type": "standard",
            },
            zero_management_form_data("testapp_richtext_set"),
            zero_management_form_data("testapp_image_set"),
            zero_management_form_data("testapp_snippet_set"),
            zero_management_form_data("testapp_external_set"),
            zero_management_form_data("testapp_html_set"),
        ),
    )

    assert response.status_code == 200
    assert re.search(
        r"The page page&#(39|x27);s new path /en/sub/page/ would not be unique.",
        response.content.decode("utf-8"),
    )


@pytest.mark.django_db
def test_path_clash_with_static_subpage_path(client):
    """Test that path clash checks also take some descendants into account"""
    root = Page.objects.create(title="root", slug="root", language_code="en")
    Page.objects.create(parent=root, title="sub2", slug="sub2", language_code="en")

    Page.objects.create(
        parent=root,
        title="sub",
        slug="sub",
        path="/sub2/",
        static_path=True,
        language_code="en",
    )

    response = client.post(
        f"/admin/testapp/page/{root.pk}/change/",
        merge_dicts(
            {
                "parent": "",
                "title": "root-sub",
                "slug": "root-sub",
                "path": "/",
                "static_path": True,
                "language_code": "en",
                "page_type": "standard",
            },
            zero_management_form_data("testapp_richtext_set"),
            zero_management_form_data("testapp_image_set"),
            zero_management_form_data("testapp_snippet_set"),
            zero_management_form_data("testapp_external_set"),
            zero_management_form_data("testapp_html_set"),
        ),
    )

    assert response.status_code == 200
    assert re.search(
        r"The page sub2&#(39|x27);s new path /sub2/ would not be unique.",
        response.content.decode("utf-8"),
    )


@pytest.mark.django_db
def test_path_valid_with_static_subpage_path(client):
    """Test that there are no path clashs when subpage has static path"""
    root = Page.objects.create(title="root", slug="root", language_code="en")
    Page.objects.create(
        parent=root,
        title="sub",
        slug="sub",
        static_path=True,
        path="/sub/",
        language_code="en",
    )

    response = client.post(
        f"/admin/testapp/page/{root.pk}/change/",
        merge_dicts(
            zero_management_form_data("testapp_richtext_set"),
            zero_management_form_data("testapp_image_set"),
            zero_management_form_data("testapp_snippet_set"),
            zero_management_form_data("testapp_external_set"),
            zero_management_form_data("testapp_html_set"),
        ),
    )

    assert response.status_code == 200
    assert not re.search(
        r"The page sub&#(39|x27);s new path /sub/ would not be unique.",
        response.content.decode("utf-8"),
    )


@pytest.mark.django_db
def test_i18n_patterns(client):
    """i18n_patterns in ROOT_URLCONF work even with apps_middleware"""
    assertRedirects(client.get("/i18n/"), "/en/i18n/")
    assertRedirects(client.get("/i18n/", HTTP_ACCEPT_LANGUAGE="de"), "/de/i18n/")

    assertContains(client.get("/en/i18n/"), "en")
    assertContains(client.get("/de/i18n/"), "de")


@pytest.mark.django_db
def test_add_duplicated_path(client):
    """Non-unique paths should also be detected upon direct addition"""
    Page.objects.create(title="main", slug="main")

    response = client.post(
        "/admin/testapp/page/add/",
        merge_dicts(
            {
                "title": "main",
                "slug": "main",
                "language_code": "en",
                "page_type": "standard",
            },
            zero_management_form_data("testapp_richtext_set"),
            zero_management_form_data("testapp_image_set"),
            zero_management_form_data("testapp_snippet_set"),
            zero_management_form_data("testapp_external_set"),
            zero_management_form_data("testapp_html_set"),
        ),
    )
    assert response.status_code == 200
    assert re.search(
        r"The page main&#(39|x27);s new path /main/ would not be unique.",
        response.content.decode("utf-8"),
    )


@pytest.mark.django_db
def test_add_duplicated_path_without_path_field():
    """New pages clash even if the path isn't validated by the form"""
    Page.objects.create(title="main", slug="main")
    page = Page(title="main", slug="main", language_code="en", page_type="standard")
    with pytest.raises(ValidationError) as excinfo:
        page.full_clean(exclude=["path"])
    assert "would not be unique" in str(excinfo.value)

    # Also with a primary key set before saving
    page = Page(
        pk=999, title="main", slug="main", language_code="en", page_type="standard"
    )
    with pytest.raises(ValidationError) as excinfo:
        page.full_clean(exclude=["path"])
    assert "would not be unique" in str(excinfo.value)


@pytest.mark.django_db
def test_non_empty_static_paths(client):
    """Static paths may not be left empty"""
    response = client.post(
        "/admin/testapp/page/add/",
        merge_dicts(
            {
                "title": "main",
                "slug": "main",
                "language_code": "en",
                "page_type": "standard",
                "static_path": True,
                "path": "",
            },
            zero_management_form_data("testapp_richtext_set"),
            zero_management_form_data("testapp_image_set"),
            zero_management_form_data("testapp_snippet_set"),
            zero_management_form_data("testapp_external_set"),
            zero_management_form_data("testapp_html_set"),
        ),
    )
    assertContains(
        response, "Static paths cannot be empty. Did you mean", status_code=200
    )


@pytest.fixture
def prepare_for_move():
    root = Page.objects.create(title="root", slug="root")
    p1 = Page.objects.create(title="p1", slug="p1", parent=root)
    p2 = Page.objects.create(title="p2", slug="p2", parent=root)

    assert [(p.pk, p.parent_id, p.position) for p in Page.objects.all()] == [
        (root.pk, None, 10),
        (p1.pk, root.pk, 10),
        (p2.pk, root.pk, 20),
    ]

    return root, p1, p2


@pytest.mark.django_db
def test_new_location_root(client, prepare_for_move):
    """First child of no parent should move to the root"""
    root, p1, p2 = prepare_for_move

    with pytest.warns(DeprecationWarning, match="MoveForm"):
        response = client.post(
            reverse("admin:testapp_page_move", args=(p1.pk,)),
            {"new_location": "0:first"},
        )
    assertRedirects(response, "/admin/testapp/page/")

    assert [(p.pk, p.parent_id, p.position) for p in Page.objects.all()] == [
        (p1.pk, None, 10),
        (root.pk, None, 20),
        (p2.pk, root.pk, 20),
    ]


@pytest.mark.django_db
def test_new_location_child(client, prepare_for_move):
    """First child of a different page, new siblings are pushed back"""
    root, p1, p2 = prepare_for_move

    with pytest.warns(DeprecationWarning, match="MoveForm"):
        response = client.post(
            reverse("admin:testapp_page_move", args=(p2.pk,)),
            {"new_location": f"{p1.pk}:first"},
        )
    assertRedirects(response, "/admin/testapp/page/")

    assert [(p.pk, p.parent_id, p.position) for p in Page.objects.all()] == [
        (root.pk, None, 10),
        (p1.pk, root.pk, 10),
        (p2.pk, p1.pk, 10),
    ]


@pytest.mark.django_db
def test_reorder_siblings(client, prepare_for_move):
    """Reordering of siblings"""
    root, p1, p2 = prepare_for_move

    p3 = Page.objects.create(title="p3", slug="p3", parent=root)

    with pytest.warns(DeprecationWarning, match="MoveForm"):
        response = client.post(
            reverse("admin:testapp_page_move", args=(p3.pk,)),
            {"new_location": f"{p1.pk}:right"},
        )
    assertRedirects(response, "/admin/testapp/page/")

    assert [(p.pk, p.parent_id, p.position) for p in Page.objects.all()] == [
        (root.pk, None, 10),
        (p1.pk, root.pk, 10),
        (p3.pk, root.pk, 20),
        (p2.pk, root.pk, 30),
    ]


@pytest.mark.django_db
def test_redirects(client):
    """Exercise model and view aspects of redirects"""
    page1 = Page.objects.create(
        title="home",
        slug="home",
        path="/de/",
        static_path=True,
        language_code="de",
        is_active=True,
    )
    page2 = Page.objects.create(
        title="something",
        slug="something",
        path="/something/",
        static_path=True,
        language_code="de",
        is_active=True,
        redirect_to_page=page1,
    )
    page3 = Page.objects.create(
        title="something2",
        slug="something2",
        path="/something2/",
        static_path=True,
        language_code="de",
        is_active=True,
        redirect_to_url="http://example.com/",
    )
    page4 = Page.objects.create(
        title="redirect-does-not-look-like-url",
        slug="redirect-does-not-look-like-url",
        path="/something3/",
        static_path=True,
        language_code="de",
        is_active=True,
        redirect_to_url="looks_like_a_viewname",
    )

    assert page1.get_redirect_url() is None
    assert page2.get_redirect_url() == "/de/"
    assert page3.get_redirect_url() == "http://example.com/"
    assert page4.get_redirect_url() == "looks_like_a_viewname"

    assertRedirects(client.get(page2.get_absolute_url()), page1.get_absolute_url())

    assertRedirects(
        client.get(page3.get_absolute_url(), follow=False),
        "http://example.com/",
        fetch_redirect_response=False,
    )

    assertRedirects(
        client.get(page4.get_absolute_url(), follow=False),
        "/something3/looks_like_a_viewname",
        fetch_redirect_response=False,
    )

    # Everything fine in clean-land
    assert page2.full_clean() is None

    # Both redirects cannot be set at the same time
    with pytest.raises(ValidationError):
        Page(
            title="test",
            slug="test",
            language_code="de",
            redirect_to_page=page1,
            redirect_to_url="nonempty",
        ).full_clean()

    # No chain redirects
    with pytest.raises(ValidationError):
        Page(
            title="test", slug="test", language_code="de", redirect_to_page=page2
        ).full_clean()

    # No redirects to self
    page2.redirect_to_page = page2
    with pytest.raises(ValidationError):
        page2.full_clean()

    # page1 is already the target of a redirect
    page1.redirect_to_url = "http://example.com/"
    with pytest.raises(ValidationError):
        page1.full_clean()


@pytest.mark.django_db
def test_descendant_update(prepare_for_move):
    """Saving pages with descendants updates descendants too"""
    root, p1, p2 = prepare_for_move  # Fetch again, we need tree_* fields

    root, p1, p2 = Page.objects.with_tree_fields()

    p2.static_path = True
    p2.save()

    with CaptureQueriesContext(connection) as ctx:
        # Only update self (and its row in feincms3.redirects)
        root.save()
        assert len(ctx.captured_queries) == 2

    p1.refresh_from_db()
    assert p1.path == "/root/p1/"

    with CaptureQueriesContext(connection) as ctx:
        # Update self, fetch two descendants and save them (and the three
        # rows in feincms3.redirects)
        root.save(save_descendants=True)
        assert len(ctx.captured_queries) == 7

    root.slug = "blaaa"
    with CaptureQueriesContext(connection) as ctx:
        # Update self, fetch two descendants and save them (and the three
        # rows in feincms3.redirects)
        root.save(save_descendants=True)
        assert len(ctx.captured_queries) == 7

    p1.refresh_from_db()
    assert p1.path == "/blaaa/p1/"

    p2.refresh_from_db()
    assert p2.path == "/root/p2/"


@pytest.mark.django_db
def test_move_view_redirect(client):
    """Move view redirects as expected when encountering an invalid PK"""
    # move_view also redirects to index page when encountering invalid
    # object IDs
    response = client.get("/admin/testapp/page/asdf/move/")
    assertRedirects(response, "/admin/")


@pytest.mark.django_db
def test_content_cloning(client):
    """Test that cloning the content works and replaces everything"""
    home_en = Page.objects.create(
        title="home",
        slug="home",
        path="/en/",
        static_path=True,
        language_code="en",
        is_active=True,
        menu="main",
    )

    home_en.testapp_snippet_set.create(
        template_name="snippet.html", ordering=10, region="main"
    )

    home_de = Page.objects.create(
        title="home",
        slug="home",
        path="/de/",
        static_path=True,
        language_code="de",
        is_active=True,
        menu="main",
    )

    home_de.testapp_snippet_set.create(
        template_name="snippet-33.html", ordering=10, region="main"
    )

    response = client.post(
        reverse("admin:testapp_page_clone", args=(home_en.pk,)),
        {"target": home_de.pk, "_set_content": True},
    )
    assertRedirects(response, reverse("admin:testapp_page_change", args=(home_de.pk,)))

    assert list(
        home_de.testapp_snippet_set.values_list("template_name", flat=True)
    ) == ["snippet.html"]


@pytest.mark.django_db
def test_clone_many_to_many(admin_client):
    """Cloning many to many fields works"""
    source = Page.objects.create(
        title="source", slug="source", language_code="en", is_active=True
    )
    target = Page.objects.create(
        title="target", slug="target", language_code="en", is_active=True
    )
    articles = [
        Article.objects.create(title=f"article {i}", category="blog") for i in range(3)
    ]
    source.related_articles.set(articles[:2])
    target.related_articles.set(articles[2:])

    clone_url = reverse("admin:testapp_page_clone", args=(source.pk,))
    response = admin_client.get(clone_url)
    assertContains(response, 'Current: "article 1, article 0"')

    response = admin_client.post(
        clone_url, {"target": target.pk, "set_related_articles": True}
    )
    assertRedirects(response, reverse("admin:testapp_page_change", args=(target.pk,)))
    assert set(target.related_articles.all()) == set(articles[:2])
    # The source is unchanged
    assert set(source.related_articles.all()) == set(articles[:2])


@pytest.mark.django_db
def test_clone_target_restrictions(admin_client, monkeypatch):
    """The target has to be in the admin's queryset and changeable"""
    source = Page.objects.create(
        title="source", slug="source", language_code="en", is_active=True
    )
    target = Page.objects.create(
        title="target", slug="target", language_code="en", is_active=True
    )
    source.testapp_snippet_set.create(
        template_name="snippet.html", ordering=10, region="main"
    )
    clone_url = reverse("admin:testapp_page_clone", args=(source.pk,))
    data = {"target": target.pk, "set_title": True, "_set_content": True}

    get_queryset = PageAdmin.get_queryset
    with monkeypatch.context() as m:
        m.setattr(
            PageAdmin,
            "get_queryset",
            lambda self, request: get_queryset(self, request).exclude(pk=target.pk),
        )
        response = admin_client.post(clone_url, data)
        assertContains(response, "Select a valid choice")

    with monkeypatch.context() as m:
        m.setattr(
            PageAdmin,
            "has_change_permission",
            lambda self, request, obj=None: obj != target,
        )
        response = admin_client.post(clone_url, data)
        assertContains(response, "You do not have permission to change this node.")

    target.refresh_from_db()
    assert target.title == "target"
    assert not target.testapp_snippet_set.exists()


@pytest.mark.django_db
def test_clone_content_permissions(client):
    """Replacing content requires the permissions to view, add and delete it"""
    source = Page.objects.create(
        title="source", slug="source", language_code="en", is_active=True
    )
    target = Page.objects.create(
        title="target", slug="target", language_code="en", is_active=True
    )
    source.testapp_snippet_set.create(
        template_name="snippet.html", ordering=10, region="main"
    )
    target.testapp_richtext_set.create(text="<p>Hello</p>", ordering=10, region="main")

    user = User.objects.create_user("editor", "editor@test.ch", "editor")
    user.is_staff = True
    user.save()

    def clone(*permissions):
        user.user_permissions.set(
            Permission.objects.filter(
                codename__in=["view_page", "change_page", *permissions],
                content_type__app_label="testapp",
            )
        )
        # A fresh instance, the permissions are cached
        client.force_login(User.objects.get(pk=user.pk))
        return client.post(
            reverse("admin:testapp_page_clone", args=(source.pk,)),
            {"target": target.pk, "_set_content": True},
        )

    plugin_permissions = [
        "view_snippet",
        "add_snippet",
        "view_richtext",
        "delete_richtext",
    ]
    for permission in plugin_permissions:
        response = clone(*(p for p in plugin_permissions if p != permission))
        assertContains(
            response, "You do not have permission to replace the following content"
        )
        assert list(target.testapp_richtext_set.values_list("text", flat=True)) == [
            "<p>Hello</p>"
        ]
        assert not target.testapp_snippet_set.exists()

    response = clone(*plugin_permissions)
    assertRedirects(response, reverse("admin:testapp_page_change", args=(target.pk,)))
    assert not target.testapp_richtext_set.exists()
    assert list(target.testapp_snippet_set.values_list("template_name", flat=True)) == [
        "snippet.html"
    ]


def test_default_type_fallback():
    """The PageTypeMixin falls back to the first template"""
    assert Page(page_type="__notexists").type.key == "standard"


def test_get_absolute_url():
    """Page.get_absolute_url with and without paths"""
    assert Page(path="/test/").get_absolute_url() == "/test/"
    assert Page(path="/").get_absolute_url() == "/"


@isolate_apps("testapp")
def test_page_with_missing_ordering():
    """Page subclass without ordering doesn't check out"""

    class Page(AbstractPage):
        class Meta:
            pass

    errors = Page.check()
    expected = [
        Warning(
            "The page subclass isn't ordered by `position`.",
            hint=(
                'Move `AbstractPage` first in the list of classes which your page class inherits or define `ordering = ("position",)` when defining your own `class Meta` on subclassed pages.'
            ),
            obj=Page,
            id="feincms3.W001",
        ),
    ]
    assert errors == expected


@isolate_apps("testapp")
def test_page_with_valid_menu():
    """Using non-identifiers as menu values doesn't work"""

    class Page(AbstractPage, mixins.MenuMixin):
        MENUS = [("", "-"), ("main", "main menu")]

    assert Page.check() == []


@isolate_apps("testapp")
def test_page_with_invalid_menu():
    """Using non-identifiers as menu values doesn't work"""

    class Page(AbstractPage, mixins.MenuMixin):
        MENUS = [("main-menu", "main menu")]

    errors = Page.check()
    assert [error.id for error in errors] == ["feincms3.W005"]


@pytest.mark.django_db
def test_404_language_code_redirect_at_root(client):
    """Root page redirect when a matching page exists"""
    response = client.get("/")
    assert response.status_code == 404

    Page.objects.create(
        title="de",
        slug="de",
        path="/de/",
        static_path=True,
        language_code="de",
        is_active=True,
    )

    response = client.get("/", HTTP_ACCEPT_LANGUAGE="de")
    assertRedirects(response, "/de/")

    response = client.get("/", HTTP_ACCEPT_LANGUAGE="de", SCRIPT_NAME="/prefix")
    assertRedirects(response, "/prefix/de/", fetch_redirect_response=False)

    response = client.get("/", HTTP_ACCEPT_LANGUAGE="en")
    assert response.status_code == 404


@pytest.mark.django_db
def test_404_language_code_redirect_accept_language_fallback(
    client, django_assert_num_queries
):
    """Root redirect falls back to the next accepted language with a page"""
    for code in ["de", "fr"]:
        Page.objects.create(
            title=code,
            slug=code,
            path=f"/{code}/",
            static_path=True,
            language_code=code,
            is_active=True,
        )

    # "en" is active but has no page; the next accepted language is used
    with django_assert_num_queries(2):  # urlconf, pages
        response = client.get("/", HTTP_ACCEPT_LANGUAGE="en-US,en;q=0.9,de;q=0.8")
    assertRedirects(response, "/de/")

    Page.objects.create(
        title="en",
        slug="en",
        path="/en/",
        static_path=True,
        language_code="en",
        is_active=True,
    )
    Page.objects.filter(path__in=["/de/", "/fr/"]).delete()

    # Finally settings.LANGUAGE_CODE is used
    response = client.get("/", HTTP_ACCEPT_LANGUAGE="de,fr;q=0.9")
    assertRedirects(response, "/en/")


@pytest.mark.django_db
def test_404_language_code_redirect_deeper(client):
    """No redirects despite using i18n_patterns"""
    Page.objects.create(
        title="de-home",
        slug="de-home",
        path="/de/home/",
        static_path=True,
        language_code="de",
        is_active=True,
    )

    response = client.get("/home/", HTTP_ACCEPT_LANGUAGE="de")
    assert response.status_code == 404

    response = client.get("/", HTTP_ACCEPT_LANGUAGE="en")
    assert response.status_code == 404


@pytest.mark.django_db
def test_404_for_resolvable_path(client):
    """404s from resolvable paths are not handled by the middleware"""
    Page.objects.create(
        title="test",
        slug="test",
        path="/not-found/",
        static_path=True,
        language_code="en",
        is_active=True,
    )

    # 404 from view is forwarded; middleware only acts on non-resolvable
    # paths
    response = client.get("/not-found/")
    assert response.status_code == 404


@pytest.mark.django_db
def test_404_for_path_with_nul_byte(client, django_assert_num_queries):
    """
    Paths containing NUL bytes do not crash the middleware

    NUL bytes cannot be queried using PostgreSQL (the query would raise
    django.db.utils.DataError: PostgreSQL text fields cannot contain NUL
    (0x00) bytes) but sqlite3, which is used for testing, doesn't have this
    restriction, so this test asserts that the page queryset is never
    filtered by path (only the unrelated apps_urlconf query should run)
    instead of relying on a database error.
    """
    with django_assert_num_queries(1):
        response = client.get("/%00env.local")
    assert response.status_code == 404


@pytest.mark.django_db
def test_404_for_resolvable_app_path(client):
    """404s from resolvable app paths are not handled by the middleware"""
    Page.objects.create(
        title="blog",
        slug="blog",
        path="/blog/",
        static_path=True,
        language_code="en",
        is_active=True,
        page_type="blog",
    )
    Page.objects.create(
        title="test",
        slug="test",
        path="/blog/0/",
        static_path=True,
        language_code="en",
        is_active=True,
    )

    response = client.get("/blog/")
    assertContains(response, "<h1>blog</h1>")

    # Page exists at URL but doesn't override the 404 generated by the blog app
    response = client.get("/blog/0/")
    assert response.status_code == 404

    # Our custom 404 handler handles the 404 response in the apps URLconf
    assertContains(response, "My not found handler", status_code=404)


@pytest.mark.django_db
def test_append_slash(client):
    """Requests without slash are redirected if APPEND_SLASH and target exists"""
    Page.objects.create(
        title="home",
        slug="home",
        path="/home/",
        static_path=True,
        language_code="de",
        is_active=True,
        menu="main",
    )

    with override_settings(APPEND_SLASH=True):
        response = client.get("/home")
        assertRedirects(
            response, "/home/", fetch_redirect_response=False, status_code=301
        )

        response = client.get("/blub")
        assert response.status_code == 404

        # The query string and the script prefix are preserved
        response = client.get("/home?a=1")
        assertRedirects(
            response, "/home/?a=1", fetch_redirect_response=False, status_code=301
        )

        response = client.get("/home", SCRIPT_NAME="/prefix")
        assertRedirects(
            response, "/prefix/home/", fetch_redirect_response=False, status_code=301
        )

    with override_settings(APPEND_SLASH=False):
        response = client.get("/home")
        assert response.status_code == 404


@pytest.mark.django_db
def test_save_descendants_after_reverting_changes():
    """Reverting a change on the same instance still updates descendants"""
    Page.objects.create(title="root", slug="a", page_type="standard")
    root = Page.objects.get()
    child = Page.objects.create(
        title="child", slug="c", parent=root, page_type="standard"
    )

    root.slug = "b"
    root.save()
    child.refresh_from_db()
    assert child.path == "/b/c/"

    root.slug = "a"
    root.save()
    child.refresh_from_db()
    assert child.path == "/a/c/"


@pytest.mark.django_db
def test_pages_in_another_language_s_tree_are_marked(client):
    def page(title, language, parent=None):
        return Page.objects.create(
            title=title, slug=title, parent=parent, language_code=language
        )

    de = page("de", "de")
    en = page("en", "en")
    page("ueber-uns", "de", de)
    stray = page("verirrt", "de", en)  # A German page in the English tree
    page("unterseite", "de", stray)  # Reported once, at the top of the subtree

    response = client.get("/admin/testapp/page/")

    assertContains(response, 'class="tree-rule-violation"', 1)
    assertContains(response, "differs from its parent&#x27;s (en)")


def test_language_matches_parent():
    de, en = SimpleNamespace(language_code="de"), SimpleNamespace(language_code="en")
    assert language_matches_parent(de, []) is None
    assert language_matches_parent(de, [en, de]) is None
    assert language_matches_parent(de, [de, en]) is not None
    assert Page.tree_rules == [language_matches_parent]


@pytest.mark.django_db
def test_path_mixin():
    """PathMixin works for models which aren't AbstractPage subclasses"""
    news = Category.objects.create(slug="news")
    events = Category.objects.create(slug="events")

    root = Entry.objects.create(category=news, slug="2026")
    child = Entry.objects.create(category=news, slug="december", parent=root)
    assert root.path == "/news/2026/"
    assert child.path == "/news/2026/december/"

    # Descendants are updated
    root.slug = "y2026"
    root.is_active = False
    root.save()
    child.refresh_from_db()
    assert child.path == "/news/y2026/december/"
    assert not child.is_active

    # Clashes are detected within the clash candidates only
    entry = Entry(category=news, slug="y2026")
    with pytest.raises(ValidationError) as cm:
        entry.full_clean()
    assert "would not be unique" in str(cm.value)

    Entry(category=events, slug="y2026").full_clean()

    other = Entry.objects.create(category=news, slug="other")
    other.parent = root
    other.slug = "december"
    with pytest.raises(ValidationError):
        other.full_clean()
