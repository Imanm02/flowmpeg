import json
from pathlib import Path

import pytest

from flowmpeg.ui.application import UiApplication
from flowmpeg.ui.files import create_directory
from flowmpeg.ui.schema import UiSchema
from flowmpeg.ui.session import UiSession

UNSAFE_FOLDER_NAMES = (
    "C:",
    "C:exports",
    "d:exports",
    "Z:exports",
    "C:/exports",
    "C:\\exports",
    "\\exports",
    "\\\\server\\share\\exports",
    "//server/share/exports",
    "\\\\?\\C:\\exports",
    "\\\\.\\C:\\exports",
    "/exports",
)


@pytest.mark.parametrize("name", UNSAFE_FOLDER_NAMES)
def test_ui_rejects_qualified_folder_names_before_accessing_parent(name: str) -> None:
    with pytest.raises(ValueError, match="plain path component"):
        create_directory("unused-parent-that-does-not-exist", name)


@pytest.mark.parametrize("name", UNSAFE_FOLDER_NAMES)
def test_ui_directory_api_rejects_qualified_folder_names(
    tmp_path: Path, name: str
) -> None:
    application = UiApplication(UiSchema(1, (), ()), UiSession("test-token"))
    try:
        response = application.handle(
            "POST",
            "/api/directories",
            headers={"X-Flowmpeg-Token": "test-token"},
            body=json.dumps({"parent": str(tmp_path), "name": name}).encode(),
        )

        assert response.status == 400
        data = json.loads(response.body)
        assert data["error"] == "folder-request"
        assert "plain path component" in data["message"]
        assert list(tmp_path.iterdir()) == []
    finally:
        application.close()


def test_ui_folder_names_keep_non_ascii_and_dotted_components(tmp_path: Path) -> None:
    name = "Exports.caf\u00e9.2026"

    created = Path(create_directory(str(tmp_path), name))

    assert created.parent == tmp_path.resolve()
    assert created.name == name
    assert created.is_dir()
