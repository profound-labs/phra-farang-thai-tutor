"""Tests for the Conversation types tab's handlers."""

from __future__ import annotations

import pytest

from phra_farang_thai_tutor import prompts
from phra_farang_thai_tutor.ui.conversation_types import (
    BUILTIN_MARK,
    ConversationTypeHandlers,
)


@pytest.fixture
def handlers(storage):
    storage.seed_builtin_types(prompts.builtin_conversation_types())
    return ConversationTypeHandlers(storage)


def test_builtins_are_listed_first_and_marked(handlers):
    handlers.save(None, "Aaa mine", "", "scene")

    labels = [label for label, _ in handlers.choices()]

    assert labels[0].startswith(BUILTIN_MARK)
    assert labels[-1] == "Aaa mine"


def test_create_update_delete(handlers):
    type_id, info, error = handlers.save(None, " Kuti repairs ", "d", "You are the {partner}.")
    assert info and not error

    form = handlers.form_for(type_id)
    assert (form.name, form.description, form.is_builtin) == ("Kuti repairs", "d", False)

    assert handlers.save(type_id, "Repairs", "d2", "New scene")[2] == ""
    assert handlers.form_for(type_id).prompt == "New scene"

    assert handlers.delete(type_id)[1] == ""
    assert handlers.form_for(type_id).name == ""
    assert handlers.delete(type_id)[1]


@pytest.mark.parametrize("name, prompt", [("", "scene"), ("Name", "  ")])
def test_name_and_prompt_are_required(handlers, name, prompt):
    before = len(handlers.choices())

    type_id, info, error = handlers.save(None, name, "", prompt)

    assert type_id is None and not info and error
    assert len(handlers.choices()) == before


def test_duplicate_name_is_reported(handlers):
    handlers.save(None, "Mine", "", "scene")

    assert "already exists" in handlers.save(None, "Mine", "", "scene")[2]


def test_builtins_cannot_be_changed_or_deleted_but_can_be_copied(handlers):
    builtin_id = handlers.choices()[0][1]
    original = handlers.form_for(builtin_id)

    assert handlers.save(builtin_id, "X", "", "scene")[2]
    assert handlers.delete(builtin_id)[1]

    first, _, _ = handlers.copy(builtin_id)
    second, _, _ = handlers.copy(builtin_id)
    copy = handlers.form_for(first)
    assert copy.name == f"{original.name} (copy)"
    assert copy.prompt == original.prompt and not copy.is_builtin
    assert handlers.form_for(second).name == f"{original.name} (copy 2)"
    assert handlers.copy(None)[2]
