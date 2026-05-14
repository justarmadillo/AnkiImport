from __future__ import annotations

import json
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from typing import Any, Dict, List, Optional

from aqt import mw
from aqt.qt import (
    QAction,
    QApplication,
    QAbstractItemView,
    QBrush,
    QColor,
    QDialog,
    QGridLayout,
    QGroupBox,
    QHBoxLayout,
    QHeaderView,
    QLabel,
    QLineEdit,
    QPlainTextEdit,
    QPushButton,
    QSizePolicy,
    QTableWidget,
    QTableWidgetItem,
    QVBoxLayout,
    Qt,
    QKeySequence,
)
from aqt.utils import showInfo, showWarning, tooltip

try:
    from aqt import gui_hooks
except Exception:
    gui_hooks = None

try:
    from aqt.utils import qconnect
except Exception:

    def qconnect(signal: Any, func: Any) -> None:
        signal.connect(func)

try:
    from anki.notes import NoteFieldsCheckResult
except Exception:
    NoteFieldsCheckResult = None


ACTION_TEXT = "Import JSON Cards from Review"
ACTION_OBJECT_NAME = "anki_reviewer_json_import_action"
DEFAULT_SHORTCUT = "Ctrl+Shift+J"

DEFAULT_CONFIG = {
    "note_type_name": "",
    "required_fields": [],
    "copy_current_tags": True,
}

WARNING_COLOR = QColor("#fff3bf")
ERROR_COLOR = QColor("#ffd6d6")
NORMAL_COLOR = QColor("#ffffff")

_MENU_ACTION: Optional[QAction] = None


@dataclass
class ReviewImportContext:
    deck_id: int
    deck_name: str
    note_type: Dict[str, Any]
    note_type_name: str
    field_names: List[str]
    required_fields: List[str]
    initial_tags: str


@dataclass
class ParsedRow:
    values: Dict[str, str]
    permanent_errors: List[str]
    invalid_type_fields: List[str]


def _qt_user_role() -> Any:
    return getattr(getattr(Qt, "ItemDataRole", Qt), "UserRole")


def _qt_item_enabled() -> Any:
    return getattr(getattr(Qt, "ItemFlag", Qt), "ItemIsEnabled")


def _qt_item_selectable() -> Any:
    return getattr(getattr(Qt, "ItemFlag", Qt), "ItemIsSelectable")


def _qt_resize_stretch() -> Any:
    return getattr(getattr(QHeaderView, "ResizeMode", QHeaderView), "Stretch")


def _qt_resize_contents() -> Any:
    return getattr(getattr(QHeaderView, "ResizeMode", QHeaderView), "ResizeToContents")


def _qt_resize_interactive() -> Any:
    return getattr(getattr(QHeaderView, "ResizeMode", QHeaderView), "Interactive")


def _qt_size_expanding() -> Any:
    return getattr(getattr(QSizePolicy, "Policy", QSizePolicy), "Expanding")


def _qt_select_rows() -> Any:
    return getattr(getattr(QAbstractItemView, "SelectionBehavior", QAbstractItemView), "SelectRows")


def _qt_extended_selection() -> Any:
    return getattr(getattr(QAbstractItemView, "SelectionMode", QAbstractItemView), "ExtendedSelection")


def _qt_scroll_per_pixel() -> Any:
    return getattr(getattr(QAbstractItemView, "ScrollMode", QAbstractItemView), "ScrollPerPixel")


def _config() -> Dict[str, Any]:
    try:
        raw = mw.addonManager.getConfig(__name__) or {}
    except Exception:
        raw = {}
    if not isinstance(raw, Mapping):
        raw = {}

    config = dict(DEFAULT_CONFIG)
    config.update(raw)

    note_type_name = config.get("note_type_name") or ""
    config["note_type_name"] = str(note_type_name).strip()

    required = config.get("required_fields") or []
    if isinstance(required, str):
        required = [field.strip() for field in required.split(",") if field.strip()]
    elif isinstance(required, Sequence):
        required = [str(field).strip() for field in required if str(field).strip()]
    else:
        required = []
    config["required_fields"] = required

    config["copy_current_tags"] = _bool_config(config.get("copy_current_tags"), True)
    return config


def _bool_config(value: Any, default: bool) -> bool:
    if isinstance(value, bool):
        return value
    if value is None:
        return default
    if isinstance(value, str):
        normalized = value.strip().lower()
        if normalized in {"1", "true", "yes", "on"}:
            return True
        if normalized in {"0", "false", "no", "off"}:
            return False
        return default
    if isinstance(value, (int, float)):
        return bool(value)
    return default


def _deck_name(deck_id: int) -> str:
    try:
        deck = mw.col.decks.get(deck_id)
        if deck and deck.get("name"):
            return deck["name"]
    except Exception:
        pass

    try:
        return mw.col.decks.name(deck_id)
    except Exception:
        return str(deck_id)


def _field_names(note_type: Dict[str, Any]) -> List[str]:
    try:
        return list(mw.col.models.field_names(note_type))
    except Exception:
        return [field["name"] for field in note_type.get("flds", [])]


def _note_tags_as_text(note: Any) -> str:
    try:
        return note.string_tags()
    except Exception:
        try:
            return mw.col.tags.join(note.tags)
        except Exception:
            return " ".join(note.tags)


def _set_note_tags_from_text(note: Any, tags_text: str, col: Optional[Any] = None) -> None:
    try:
        note.set_tags_from_str(tags_text)
    except Exception:
        collection = col or getattr(mw, "col", None)
        try:
            note.tags = collection.tags.split(tags_text)
        except Exception:
            note.tags = [tag for tag in tags_text.split() if tag]


def _current_review_context() -> Optional[ReviewImportContext]:
    if not getattr(mw, "col", None):
        showInfo("Import JSON Cards is only available after an Anki profile is open.")
        return None

    reviewer = getattr(mw, "reviewer", None)
    card = getattr(reviewer, "card", None)

    if getattr(mw, "state", None) != "review" or card is None:
        showInfo("Import JSON Cards is only available while an active review card is shown.")
        return None

    try:
        note = card.note()
        note_type = note.note_type()
    except Exception as exc:
        showWarning(f"Could not read the active review note: {exc}")
        return None

    if not note_type:
        showWarning("Could not read the note type for the active review card.")
        return None

    config = _config()
    note_type_name = note_type.get("name", "")
    configured_name = config["note_type_name"]
    if configured_name and configured_name != note_type_name:
        showWarning(
            "Import JSON Cards is configured for note type "
            f"'{configured_name}', but the active review card uses '{note_type_name}'."
        )
        return None

    field_names = _field_names(note_type)
    if not field_names:
        showWarning(f"The active note type '{note_type_name}' has no fields to import into.")
        return None

    required_fields = config["required_fields"]
    unknown_required = [field for field in required_fields if field not in field_names]
    if unknown_required:
        showWarning(
            "The add-on config lists required fields that do not exist on "
            f"'{note_type_name}': {', '.join(unknown_required)}."
        )
        return None

    try:
        deck_id = int(card.current_deck_id())
    except Exception:
        raw_deck_id = getattr(card, "odid", 0) or getattr(card, "did", 0) or 0
        try:
            deck_id = int(raw_deck_id)
        except (TypeError, ValueError):
            deck_id = 0

    if deck_id <= 0:
        showWarning("Could not determine the target deck for the active review card.")
        return None

    tags = _note_tags_as_text(note) if config["copy_current_tags"] else ""

    return ReviewImportContext(
        deck_id=deck_id,
        deck_name=_deck_name(deck_id),
        note_type=note_type,
        note_type_name=note_type_name,
        field_names=field_names,
        required_fields=required_fields,
        initial_tags=tags,
    )


def _field_check_message(result: Any) -> Optional[str]:
    if result in (None, 0):
        return None

    if NoteFieldsCheckResult is not None:
        enum_messages = {
            "NORMAL": None,
            "EMPTY": "Anki rejected the note: the first field is empty.",
            "DUPLICATE": "Duplicate first field for this note type.",
            "MISSING_CLOZE": "Cloze note has no cloze deletion.",
            "NOTETYPE_NOT_CLOZE": "Cloze markup is present outside a cloze note type.",
            "FIELD_NOT_CLOZE": "Cloze markup is present outside a cloze field.",
        }
        for enum_name, message in enum_messages.items():
            enum_value = getattr(NoteFieldsCheckResult, enum_name, None)
            if enum_value is not None and result == enum_value:
                return message

    if result == 1:
        return "Anki rejected the note: the first field is empty."
    if result == 2:
        return "Duplicate first field for this note type."
    if result == 3:
        return "Cloze note has no cloze deletion."
    if result == 4:
        return "Cloze markup is present outside a cloze note type."
    if result == 5:
        return "Cloze markup is present outside a cloze field."

    return f"Anki rejected the note with validation state {result}."


class JsonImportDialog(QDialog):
    def __init__(self, context: ReviewImportContext) -> None:
        super().__init__(mw)
        self.context = context
        self._updating_table = False

        self.setWindowTitle(ACTION_TEXT)
        self.resize(1100, 760)
        self._build_ui()
        self._populate_reference()

    def _build_ui(self) -> None:
        root = QVBoxLayout(self)

        context_group = QGroupBox("Review Context")
        context_layout = QGridLayout(context_group)
        context_layout.addWidget(QLabel("Deck"), 0, 0)
        context_layout.addWidget(QLabel(self.context.deck_name), 0, 1)
        context_layout.addWidget(QLabel("Note Type"), 1, 0)
        context_layout.addWidget(QLabel(self.context.note_type_name), 1, 1)
        context_layout.addWidget(QLabel("Tags"), 2, 0)
        self.tags_input = QLineEdit(self.context.initial_tags)
        qconnect(self.tags_input.textChanged, self._on_tags_changed)
        context_layout.addWidget(self.tags_input, 2, 1)
        root.addWidget(context_group)

        reference_group = QGroupBox("JSON Reference")
        reference_layout = QGridLayout(reference_group)
        reference_layout.addWidget(QLabel("Available Fields"), 0, 0)
        self.all_fields_label = QLabel()
        self.all_fields_label.setWordWrap(True)
        reference_layout.addWidget(self.all_fields_label, 0, 1)
        reference_layout.addWidget(QLabel("Required Fields"), 1, 0)
        self.required_fields_label = QLabel()
        self.required_fields_label.setWordWrap(True)
        reference_layout.addWidget(self.required_fields_label, 1, 1)

        template_buttons = QHBoxLayout()
        self.copy_required_button = QPushButton("Copy Required JSON Template")
        self.copy_full_button = QPushButton("Copy Full JSON Template")
        qconnect(self.copy_required_button.clicked, self.copy_required_template)
        qconnect(self.copy_full_button.clicked, self.copy_full_template)
        template_buttons.addWidget(self.copy_required_button)
        template_buttons.addWidget(self.copy_full_button)
        template_buttons.addStretch(1)
        reference_layout.addLayout(template_buttons, 2, 0, 1, 2)
        root.addWidget(reference_group)

        self.json_edit = QPlainTextEdit()
        self.json_edit.setPlaceholderText(
            '[\n'
            '  {\n'
            '    "Field Name": "Value"\n'
            '  }\n'
            ']'
        )
        self.json_edit.setMinimumHeight(150)
        root.addWidget(self.json_edit)

        preview_row = QHBoxLayout()
        self.preview_button = QPushButton("Preview")
        qconnect(self.preview_button.clicked, self.preview_json)
        preview_row.addWidget(self.preview_button)
        preview_row.addStretch(1)
        root.addLayout(preview_row)

        self.table = QTableWidget(0, len(self.context.field_names) + 2)
        headers = list(self.context.field_names) + ["Warnings", ""]
        self.table.setHorizontalHeaderLabels(headers)
        self.table.setSizePolicy(_qt_size_expanding(), _qt_size_expanding())
        self.table.setWordWrap(False)
        self.table.setSelectionBehavior(_qt_select_rows())
        self.table.setSelectionMode(_qt_extended_selection())
        self.table.setHorizontalScrollMode(_qt_scroll_per_pixel())
        qconnect(self.table.cellChanged, self._on_cell_changed)

        header = self.table.horizontalHeader()
        header.setStretchLastSection(False)
        header.setMinimumSectionSize(90)
        header.setDefaultSectionSize(180)
        for idx in range(len(self.context.field_names)):
            header.setSectionResizeMode(idx, _qt_resize_interactive())
            self.table.setColumnWidth(idx, 220)
        header.setSectionResizeMode(len(self.context.field_names), _qt_resize_interactive())
        self.table.setColumnWidth(len(self.context.field_names), 260)
        header.setSectionResizeMode(len(self.context.field_names) + 1, _qt_resize_contents())
        root.addWidget(self.table, 1)

        actions = QHBoxLayout()
        self.validate_button = QPushButton("Validate")
        self.delete_selected_button = QPushButton("Delete Selected Rows")
        self.add_button = QPushButton("Add Valid Cards")
        close_button = QPushButton("Close")
        qconnect(self.validate_button.clicked, lambda: self.validate_table(show_summary=True))
        qconnect(self.delete_selected_button.clicked, self.delete_selected_rows)
        qconnect(self.add_button.clicked, self.add_valid_cards)
        qconnect(close_button.clicked, self.close)
        actions.addStretch(1)
        actions.addWidget(self.validate_button)
        actions.addWidget(self.delete_selected_button)
        actions.addWidget(self.add_button)
        actions.addWidget(close_button)
        root.addLayout(actions)

    def _populate_reference(self) -> None:
        self.all_fields_label.setText(", ".join(self.context.field_names))
        if self.context.required_fields:
            self.required_fields_label.setText(", ".join(self.context.required_fields))
        else:
            self.required_fields_label.setText("None configured")

    def copy_required_template(self) -> None:
        self._copy_template(self.context.required_fields)

    def copy_full_template(self) -> None:
        self._copy_template(self.context.field_names)

    def _copy_template(self, fields: Sequence[str]) -> None:
        template = [{field: "" for field in fields}]
        QApplication.clipboard().setText(json.dumps(template, indent=2, ensure_ascii=False))
        tooltip("JSON template copied.")

    def preview_json(self) -> None:
        try:
            parsed_rows = self._parse_json(self.json_edit.toPlainText())
        except ValueError as exc:
            showWarning(str(exc))
            return

        self._updating_table = True
        try:
            self.table.setRowCount(0)
            for parsed in parsed_rows:
                self._append_row(parsed)
        finally:
            self._updating_table = False

        self.validate_table(show_summary=False)

    def _parse_json(self, text: str) -> List[ParsedRow]:
        if not text.strip():
            raise ValueError("Paste a top-level JSON array before previewing.")

        try:
            data = json.loads(text)
        except json.JSONDecodeError as exc:
            raise ValueError(f"Malformed JSON: {exc.msg} at line {exc.lineno}, column {exc.colno}.")

        if not isinstance(data, list):
            raise ValueError("Expected a top-level JSON array.")

        rows: List[ParsedRow] = []
        known_fields = set(self.context.field_names)
        for index, item in enumerate(data, start=1):
            values = {field: "" for field in self.context.field_names}
            permanent_errors: List[str] = []
            invalid_type_fields: List[str] = []

            if not isinstance(item, dict):
                permanent_errors.append(f"Row {index} is not a JSON object.")
                rows.append(ParsedRow(values, permanent_errors, invalid_type_fields))
                continue

            unknown_keys = sorted(str(key) for key in item.keys() if key not in known_fields)
            if unknown_keys:
                permanent_errors.append(f"Unknown field(s): {', '.join(unknown_keys)}.")

            for field in self.context.field_names:
                if field not in item:
                    continue
                value = item[field]
                if isinstance(value, str):
                    values[field] = value
                else:
                    invalid_type_fields.append(field)
                    values[field] = json.dumps(value, ensure_ascii=False)

            rows.append(ParsedRow(values, permanent_errors, invalid_type_fields))

        return rows

    def _append_row(self, parsed: ParsedRow) -> None:
        row = self.table.rowCount()
        self.table.insertRow(row)

        for col, field in enumerate(self.context.field_names):
            value = parsed.values.get(field, "")
            item = QTableWidgetItem(value)
            item.setToolTip(value)
            item.setData(_qt_user_role(), field in parsed.invalid_type_fields)
            self.table.setItem(row, col, item)

        warnings_col = self._warnings_col()
        warning_item = QTableWidgetItem("")
        warning_item.setToolTip("")
        warning_item.setFlags(_qt_item_enabled() | _qt_item_selectable())
        warning_item.setData(_qt_user_role(), list(parsed.permanent_errors))
        self.table.setItem(row, warnings_col, warning_item)

        delete_button = QPushButton("Delete")
        qconnect(
            delete_button.clicked,
            lambda _checked=False, button=delete_button: self._delete_button_row(button),
        )
        self.table.setCellWidget(row, self._delete_col(), delete_button)

    def _warnings_col(self) -> int:
        return len(self.context.field_names)

    def _delete_col(self) -> int:
        return len(self.context.field_names) + 1

    def _delete_button_row(self, button: QPushButton) -> None:
        for row in range(self.table.rowCount()):
            if self.table.cellWidget(row, self._delete_col()) is button:
                self.table.removeRow(row)
                self.validate_table(show_summary=False)
                return

    def delete_selected_rows(self) -> None:
        selected_rows = set()
        selection_model = self.table.selectionModel()
        if selection_model is not None:
            selected_rows.update(index.row() for index in selection_model.selectedRows())
        selected_rows.update(index.row() for index in self.table.selectedIndexes())

        if not selected_rows:
            showWarning("Select one or more rows to delete.")
            return

        for row in sorted(selected_rows, reverse=True):
            self.table.removeRow(row)
        self.validate_table(show_summary=False)

    def _on_cell_changed(self, row: int, col: int) -> None:
        if self._updating_table:
            return
        if 0 <= col < len(self.context.field_names):
            item = self.table.item(row, col)
            if item:
                item.setToolTip(item.text())
                if item.data(_qt_user_role()):
                    item.setData(_qt_user_role(), False)
            self._clear_add_failed_error(row)
        self.validate_table(show_summary=False)

    def _on_tags_changed(self, _text: str) -> None:
        if self._updating_table:
            return
        for row in range(self.table.rowCount()):
            self._clear_add_failed_error(row)
        self.validate_table(show_summary=False)

    def _clear_add_failed_error(self, row: int) -> None:
        warning_item = self.table.item(row, self._warnings_col())
        if not warning_item:
            return
        errors = [
            error
            for error in self._row_permanent_errors(row)
            if not error.startswith("Add failed:")
        ]
        warning_item.setData(_qt_user_role(), errors)

    def _row_values(self, row: int) -> Dict[str, str]:
        values: Dict[str, str] = {}
        for col, field in enumerate(self.context.field_names):
            item = self.table.item(row, col)
            values[field] = item.text() if item else ""
        return values

    def _row_permanent_errors(self, row: int) -> List[str]:
        item = self.table.item(row, self._warnings_col())
        if not item:
            return []
        errors = item.data(_qt_user_role())
        return list(errors or [])

    def _base_row_errors(self, row: int) -> List[str]:
        values = self._row_values(row)
        errors = self._row_permanent_errors(row)

        for field in self.context.required_fields:
            if not values.get(field, "").strip():
                errors.append(f"Required field '{field}' is empty.")

        for col, field in enumerate(self.context.field_names):
            item = self.table.item(row, col)
            if item and item.data(_qt_user_role()):
                errors.append(f"Field '{field}' was not a JSON string; edit the cell to confirm text.")

        note_error = self._anki_validation_error(values)
        if note_error:
            errors.append(note_error)

        return errors

    def _anki_validation_error(self, values: Dict[str, str]) -> Optional[str]:
        try:
            note = self._new_note(values)
            check = getattr(note, "fields_check", None) or getattr(note, "dupeOrEmpty", None)
            if check is None:
                return None
            return _field_check_message(check())
        except Exception as exc:
            return f"Anki validation failed: {exc}"

    def _new_note(self, values: Dict[str, str]) -> Any:
        note = mw.col.new_note(self.context.note_type)
        for field in self.context.field_names:
            note[field] = values.get(field, "")
        _set_note_tags_from_text(note, self.tags_input.text(), mw.col)
        return note

    def validate_table(self, show_summary: bool = False) -> Dict[int, List[str]]:
        row_errors: Dict[int, List[str]] = {}
        base_errors_by_row: Dict[int, List[str]] = {}
        first_field_values: Dict[str, int] = {}
        first_field = self.context.field_names[0] if self.context.field_names else ""

        for row in range(self.table.rowCount()):
            errors = self._base_row_errors(row)
            base_errors_by_row[row] = list(errors)
            row_errors[row] = list(errors)

        for row in range(self.table.rowCount()):
            if base_errors_by_row.get(row):
                continue
            if first_field:
                first_value = self._row_values(row).get(first_field, "").strip()
                if first_value:
                    if first_value in first_field_values:
                        original_row = first_field_values[first_value]
                        row_errors[row].append("Duplicate first field within this preview.")
                        row_errors.setdefault(original_row, []).append(
                            "Duplicate first field within this preview."
                        )
                    else:
                        first_field_values[first_value] = row

        for row in range(self.table.rowCount()):
            self._apply_row_errors(row, row_errors.get(row, []))

        if show_summary:
            valid = sum(1 for row in range(self.table.rowCount()) if not row_errors.get(row))
            invalid = self.table.rowCount() - valid
            showInfo(f"Validation complete. Valid rows: {valid}. Invalid rows: {invalid}.")

        return row_errors

    def _apply_row_errors(self, row: int, errors: Sequence[str]) -> None:
        warning_item = self.table.item(row, self._warnings_col())
        if warning_item:
            warning_text = "\n".join(errors)
            warning_item.setText(warning_text)
            warning_item.setToolTip(warning_text)

        color = ERROR_COLOR if errors else NORMAL_COLOR
        if errors and all("Duplicate first field within this preview." in error for error in errors):
            color = WARNING_COLOR

        brush = QBrush(color)
        for col in range(self.table.columnCount() - 1):
            item = self.table.item(row, col)
            if item:
                item.setBackground(brush)

    def add_valid_cards(self) -> None:
        row_errors = self.validate_table(show_summary=False)
        valid_rows = [
            (row, self._row_values(row))
            for row in range(self.table.rowCount())
            if not row_errors.get(row)
        ]

        if not valid_rows:
            showWarning("There are no valid rows to add.")
            return

        added_rows: List[int] = []
        failed_rows: Dict[int, str] = {}
        checkpoint_created = False

        for row, values in valid_rows:
            try:
                note = self._new_note(values)
                validation_error = self._anki_validation_error(values)
                if validation_error:
                    failed_rows[row] = validation_error
                    continue

                if not checkpoint_created:
                    try:
                        mw.checkpoint(ACTION_TEXT)
                    except Exception:
                        pass
                    checkpoint_created = True

                mw.col.add_note(note, self.context.deck_id)
                added_rows.append(row)
            except Exception as exc:
                failed_rows[row] = str(exc)

        for row, error in failed_rows.items():
            item = self.table.item(row, self._warnings_col())
            if item:
                permanent = self._row_permanent_errors(row)
                permanent.append(f"Add failed: {error}")
                item.setData(_qt_user_role(), permanent)

        for row in sorted(added_rows, reverse=True):
            self.table.removeRow(row)

        skipped = (self.table.rowCount() + len(added_rows)) - len(valid_rows) + len(failed_rows)

        if added_rows:
            self._refresh_anki_ui()

        self.validate_table(show_summary=False)
        showInfo(f"Added {len(added_rows)} note(s). Skipped {skipped} row(s).")

    def _refresh_anki_ui(self) -> None:
        try:
            mw.reset()
        except Exception:
            try:
                mw.requireReset()
            except Exception:
                pass


def open_import_dialog() -> None:
    context = _current_review_context()
    if not context:
        return

    dialog = JsonImportDialog(context)
    if hasattr(dialog, "exec"):
        dialog.exec()
    else:
        dialog.exec_()


def _install_action() -> None:
    global _MENU_ACTION
    if _MENU_ACTION is not None:
        return
    if not getattr(mw, "form", None) or not getattr(mw.form, "menuTools", None):
        return

    for existing_action in mw.form.menuTools.actions():
        if existing_action.objectName() == ACTION_OBJECT_NAME:
            _MENU_ACTION = existing_action
            return

    action = QAction(ACTION_TEXT, mw)
    action.setObjectName(ACTION_OBJECT_NAME)
    action.setShortcut(QKeySequence(DEFAULT_SHORTCUT))
    qconnect(action.triggered, open_import_dialog)
    mw.form.menuTools.addAction(action)
    _MENU_ACTION = action


_install_action()
if _MENU_ACTION is None and gui_hooks is not None and hasattr(gui_hooks, "profile_did_open"):
    gui_hooks.profile_did_open.append(_install_action)
