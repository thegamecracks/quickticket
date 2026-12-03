"""Jinja templates for server-rendered content such as ticket emails.

The environment loads templates from this package so installed distributions can
find them, autoescapes ``.j2`` files, and renders asynchronously for use from
async code.

"""

# https://jinja.palletsprojects.com/en/stable/api/#basics
# https://jinja.palletsprojects.com/en/stable/templates/
from jinja2 import Environment, PackageLoader, Template, select_autoescape

__all__ = (
    "env",
    "get_template",
)

env = Environment(
    loader=PackageLoader(package_name="quickticket", package_path="templates"),
    autoescape=select_autoescape(enabled_extensions=(".j2",)),
    enable_async=True,
)


def get_template(name: str) -> Template:
    """Resolve a Jinja template.

    ::

        template = get_template("email/tickets/receipt.html.j2")
        print(template.render(the="variables", go="here"))

    """
    return env.get_template(name)
