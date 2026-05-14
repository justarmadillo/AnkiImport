# Anki Reviewer JSON Import

Desktop Anki add-on for adding JSON flashcards while reviewing. It uses Anki's internal Python APIs, adds notes to the reviewed card's home deck, and does not use CSV or AnkiConnect.

## Use

1. Start reviewing a card in Anki.
2. Choose **Tools > Import JSON Cards from Review** or press `Ctrl+Shift+J`.
3. Paste a top-level JSON array whose object keys exactly match the active note type's field names.
4. Click **Preview**, edit or delete bad rows, then click **Add Valid Cards**.

Tags are copied from the reviewed note by default and can be edited globally before adding. JSON `Tags` keys are ignored as unknown fields in v1.

## Example

```json
[
  {
    "Question": "What is active recall?",
    "Answer": "Retrieving information from memory instead of rereading.",
    "Extra": "It is stronger than passive rereading."
  }
]
```

## Config

```json
{
  "note_type_name": "",
  "required_fields": [],
  "copy_current_tags": true
}
```

Set `note_type_name` to restrict imports to one note type. Set `required_fields` to fields that must be present and non-empty.

## Test Checklist

- Import valid JSON while reviewing and confirm notes land in the reviewed card's deck.
- Confirm filtered deck reviews add notes to the original deck.
- Confirm copied tags appear and can be edited.
- Confirm missing configured required fields block rows.
- Confirm optional omitted fields are filled as empty.
- Confirm unknown JSON keys create row errors.
- Confirm malformed JSON creates a parse error and adds nothing.
- Confirm duplicate or invalid Anki notes are warned and skipped.
- Confirm HTML and Anki markup are preserved in field values.
- Confirm opening outside reviewer shows a clear no-active-card message.
- Confirm configured note-type mismatch blocks import clearly.
