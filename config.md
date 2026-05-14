# Anki Reviewer JSON Import

`note_type_name`
: Optional note type name. When set, importing is only allowed while reviewing a card with this exact note type.

`required_fields`
: A list of field names that must be present and non-empty in each imported note. Field names must exactly match the active note type.

`copy_current_tags`
: When `true`, the reviewed note's tags are copied into the dialog's editable tag box.
