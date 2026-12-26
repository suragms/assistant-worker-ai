"""The browser tool never types into a password field, however the field is named."""
import asyncio

import pytest

pytest.importorskip("playwright", reason="needs the optional browser package")
from actions import browser_control  # noqa: E402


class Field:
    def __init__(self, kind):
        self.kind, self.typed = kind, []
        self.first = self

    async def get_attribute(self, name):
        return self.kind if name == "type" else None

    async def count(self):
        return 1

    async def clear(self):
        self.typed.append("")

    async def type(self, text, delay=0):
        self.typed.append(text)


class Page:
    def __init__(self, field):
        self.field = field

    def locator(self, selector):
        return self.field

    get_by_placeholder = get_by_label = get_by_role = lambda self, *a, **k: self.field


def session(field):
    made = browser_control._BrowserSession.__new__(browser_control._BrowserSession)

    async def page():
        return Page(field)

    made._get_page = page
    return made


@pytest.mark.parametrize("call", [lambda s: s.type_text(None, "secret"), lambda s: s.type_text("#p", "secret"),
                                  lambda s: s.smart_type("Password", "secret"),
                                  lambda s: s.fill_form({"#p": "secret"})])
def test_a_password_field_is_left_alone(call):
    field = Field("Password")
    said = asyncio.run(call(session(field)))
    assert field.typed == [] and "password" in said.lower()


def test_an_ordinary_field_is_filled():
    field = Field("text")
    asyncio.run(session(field).smart_type("Name", "Dana"))
    assert field.typed == ["", "Dana"]
