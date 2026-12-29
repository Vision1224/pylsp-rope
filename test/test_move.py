from pathlib import Path
from textwrap import dedent

import pytest
from pylsp import uris

from pylsp_rope import commands, plugin
from pylsp_rope.text import Range


def open_module(workspace, name, source):
    path = Path(workspace.root_path) / name
    path.parent.mkdir(exist_ok=True)
    path.write_text(dedent(source))
    uri = uris.from_fs_path(str(path))
    workspace.put_document(uri, path.read_text())
    return workspace.get_document(uri)


def move_actions(config, workspace, document, line, word, context):
    column = document.lines[line].index(word)
    response = plugin.pylsp_code_actions(
        config=config,
        workspace=workspace,
        document=document,
        range=Range((line, column), (line, column)),
        context=context,
    )
    return [
        action
        for action in response
        if action["command"]["command"] == commands.COMMAND_REFACTOR_MOVE
    ]


def run(config, workspace, arguments):
    plugin.pylsp_execute_command(
        config=config,
        workspace=workspace,
        command=commands.COMMAND_REFACTOR_MOVE,
        arguments=arguments,
    )


def apply_edits(workspace):
    """The new text of each document in the last applyEdit request"""
    changes = workspace._endpoint.request.call_args[0][1]["edit"]["changes"]
    result = {}
    for uri, edits in changes.items():
        document = workspace.get_document(uri)
        source = document.source
        for edit in reversed(edits):
            start = document.offset_at_position(edit["range"]["start"])
            end = document.offset_at_position(edit["range"]["end"])
            source = source[:start] + edit["newText"] + source[end:]
        result[Path(uris.to_fs_path(uri)).name] = source
    return result


def test_move_function_and_update_imports(config, workspace, code_action_context):
    source = open_module(
        workspace,
        "source.py",
        """\
        def helper():
            return 1
        """,
    )
    open_module(workspace, "target.py", "")
    open_module(
        workspace,
        "user.py",
        """\
        from source import helper

        print(helper())
        """,
    )

    actions = move_actions(config, workspace, source, 0, "helper", code_action_context)
    action = next(a for a in actions if a["title"] == "Move to target.py")
    assert action["kind"] == "refactor.move"
    run(config, workspace, action["command"]["arguments"])

    new = apply_edits(workspace)
    assert "def helper" not in new["source.py"]
    assert "def helper():\n    return 1" in new["target.py"]
    assert "import target" in new["user.py"]
    assert "print(target.helper())" in new["user.py"]


@pytest.mark.parametrize(
    "line, word",
    [
        (1, "method"),
        (3, "local"),
    ],
)
def test_move_not_offered_for_nested_names(
    config, workspace, code_action_context, line, word
):
    source = open_module(
        workspace,
        "source.py",
        """\
        class A:
            def method(self):
                pass
            local = 1
        """,
    )
    open_module(workspace, "target.py", "")

    actions = move_actions(config, workspace, source, line, word, code_action_context)

    assert actions == []


def test_move_not_offered_for_an_imported_name(config, workspace, code_action_context):
    open_module(workspace, "source.py", "def helper():\n    pass\n")
    user = open_module(workspace, "user.py", "from source import helper\n")
    open_module(workspace, "target.py", "")

    actions = move_actions(config, workspace, user, 0, "helper", code_action_context)

    assert actions == []


def test_move_not_offered_to_a_module_that_has_the_name(
    config, workspace, code_action_context
):
    source = open_module(workspace, "source.py", "def helper():\n    pass\n")
    open_module(workspace, "target.py", "def helper():\n    return 2\n")

    actions = move_actions(config, workspace, source, 0, "helper", code_action_context)

    assert actions == []


@pytest.mark.parametrize("destination", ["notes.txt", ".ropeproject/hidden.py"])
def test_move_to_a_file_rope_would_not_write_is_refused(config, workspace, destination):
    source = open_module(workspace, "source.py", "def helper():\n    pass\n")
    target = open_module(workspace, destination, "")

    run(
        config,
        workspace,
        [
            {
                "document_uri": source.uri,
                "position": {"line": 0, "character": 4},
                "destination_uri": target.uri,
            }
        ],
    )

    workspace._endpoint.request.assert_not_called()
    message = str(workspace._endpoint.notify.call_args)
    assert "must be another module of the project" in message
