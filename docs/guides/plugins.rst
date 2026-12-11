.. _plugins:

Writing plugins
===============

Plugins for a given model extend an abstract base class created by
django-content-editor's ``create_plugin_base`` function. A minimal
example follows here:

.. code-block:: python

    from content_editor import Region, create_plugin_base

    class Article(models.Model):
        regions = [Region(...)]
        title = models.CharField(...)

    ArticlePlugin = create_plugin_base(Article)

    class Text(ArticlePlugin):
        text = models.TextField()

    class Download(ArticlePlugin):
        download = models.FileField(upload_to="downloads/")
        caption = models.CharField(blank=True, max_length=200)

The ``create_plugin_base`` creates an abstract model with the following
fields and methods in the example above:

- ``parent``: A foreign key to ``Article``.
- ``region``: A char field ready for holding the region's key it belongs
  to.
- ``ordering``: An integer field which orders the list of content
  elements. The value of the ordering field should be treated as opaque
  in that you should not depend on exact values and gaps in the ordering
  field values.
- ``get_queryset``: A classmethod without arguments which is used to
  fetch a queryset of plugin instances. If you have a plugin with a
  foreign key (not to ``parent`` but to other instances) it would
  probably be a really good idea to override this classmethod with one
  that adds a ``select_related()`` call.

.. admonition:: Historical note

   FeinCMS 1's ``create_content_type`` method could not be avoided
   because it added the dynamically created (concrete!) model to a few
   lists for bookkeeping.

   By contrast using ``create_plugin_base`` is not strictly necessary.
   However, django-content-editor and by extension feincms3 assume a few
   properties which you'd have to replicate by hand such as
   the model fields, the ``related_name`` pattern etc.


Plugin coverage
~~~~~~~~~~~~~~~

Each plugin needs an inline in the admin of its content model and a
registration with the renderer, otherwise its content cannot be edited or isn't
shown. The ``plugin_coverage`` management command reports plugin rows which
aren't covered by any inline of the admins of their content model (on any
admin site), inline models which aren't registered with the renderers passed
using ``--renderer``, and renderer registrations of models which aren't
plugins:

.. code-block:: shell

    ./manage.py plugin_coverage --renderer app.pages.renderers.renderer

Proxies are supported: Each admin is checked with the content returned by its
``get_queryset()`` method, and plugin rows are covered by the querysets of the
inlines, e.g. inlines of proxy plugins which filter by type. Admins without any
plugin inline are skipped. Append the label of a model to only check a renderer
against the content in the admin of this model, e.g. when each proxy of a
content model has its own renderer:

.. code-block:: shell

    ./manage.py plugin_coverage \
        --renderer app.books.renderers.history_renderer:books.historybook \
        --renderer app.books.renderers.maths_renderer:books.mathsbook

Problems without rows are only listed; problems with rows make the command
fail, so it can be run in CI. Only the static ``inlines`` attribute of model
admins is inspected, inlines added in ``get_inlines()`` aren't found. The
querysets are fetched using a request of a stand-in superuser.

The command uses the tools in :mod:`feincms3.plugin_coverage`, which projects
can use for their own checks, e.g. of the content of a subset of the objects in
an admin:

.. code-block:: python

    from feincms3.plugin_coverage import missing_inlines, missing_registrations

    model_admin = admin.site._registry[HistoryBook]
    parents = HistoryBook.objects.filter(edition=2027)
    for finding in [
        *missing_inlines(model_admin, parents=parents),
        *missing_registrations(history_renderer, model_admin, parents=parents),
    ]:
        if finding.rows:
            print(finding)


.. _richtext-prose-editor:

Rich text
~~~~~~~~~

The bundled :mod:`feincms3.plugins.richtext` module is deprecated: Its
``text`` field is the deprecated
:class:`~feincms3.inline_ckeditor.InlineCKEditorField` which uses CKEditor 4,
which has reached its end of life. The field hasn't been replaced because
other editors only accept a stricter subset of HTML, which wouldn't be
backwards compatible with existing content.

Define your own rich text plugin using `django-prose-editor
<https://github.com/matthiask/django-prose-editor>`__ instead. Install it
with ``pip install django-prose-editor[sanitize]`` and add
``"django_prose_editor"`` to ``INSTALLED_APPS``. The editor only offers the
configured extensions, and ``sanitize=True`` removes all HTML which these
extensions do not produce:

.. code-block:: python

    from django.utils.translation import gettext_lazy as _
    from django_prose_editor.fields import ProseEditorField

    class RichText(PagePlugin):
        text = ProseEditorField(
            _("text"),
            extensions={
                "Bold": True,
                "Italic": True,
                "Heading": {"levels": [2, 3]},
                "BulletList": True,
                "OrderedList": True,
                "ListItem": True,
                "Link": True,
            },
            sanitize=True,
        )

        def __str__(self):
            return self.get_text_excerpt()

``ProseEditorField`` adds the ``get_text_excerpt()`` method. The admin inline
and the renderer are one-liners too:

.. code-block:: python

    # admin.py
    from content_editor.admin import ContentEditorInline

    inlines = [
        ContentEditorInline.create(models.RichText, icon="notes"),
        ...
    ]

    # renderer.py
    from django.utils.html import mark_safe

    renderer.register(models.RichText, lambda plugin, context: mark_safe(plugin.text))

Existing content containing HTML which the configured extensions don't
support loses that markup when it is edited and saved the next time. See
:ref:`upgrading` for switching an existing project.
