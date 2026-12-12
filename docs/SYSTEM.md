# Current system

This is the developer reference for the implemented application, not a design
proposal or delivery history. User workflows and startup are in [README](../README.md),
future scope in [TODO](../TODO.md), and working rules in [AGENTS](../AGENTS.md).
The product serves one researcher on a trusted local network without accounts.
Development and local verification use macOS; actual Linux verification is still
deferred until website integration. No register acquisition, HTR, LLM processing,
GEDCOM/JSON exchange, PDF tree export or cross-tree merge is implemented.

## Runtime and code map

Python 3.12+, `uv`, Flask, server-rendered Jinja templates and browser JavaScript
form the application. The `matricula web` CLI runs Waitress. SQLite stores data;
normalized media files live beside the database. There is no frontend build,
external model call, authentication service or separate worker service.

| Owner | Responsibility |
| --- | --- |
| `src/matricula_pipeline/cli.py` | Host, port and data-directory arguments; Waitress startup. |
| `web/app.py` | Application factory, configuration, core person/event/tree routes. |
| `db.py`, `models.py`, `dates.py` | SQLite storage, additive initialization, typed records and partial dates. |
| `family.py`, `web/family_views.py` | Family links, marriages, sources/citations, graph data and relative defaults. |
| `tree_style.py` | Fixed 24-emblem/eight-color palette and validation. |
| `normalization.py` | Content validation and local image/document/audio/video conversion. |
| `media_jobs.py` | Bounded conversion workers, cancellation, work locks and abandoned-input cleanup. |
| `media.py`, `web/media_views.py` | Material ownership, associations, file versions, trash/purge and profile crops. |
| `recovery.py`, `web/recovery_views.py` | Deletion effects, scoped undo, generation checks and recovery routes. |
| `archives.py`, `restore_diff.py` | ZIP export/validation/replacement and human-readable difference projection. |
| `web/templates/`, `web/static/` | Slovenian UI; `tree.js`, `forms.js`, `media.js`, `recovery.js` own browser interactions. |
| `tests/` | HTTP/SQLite/file acceptance tests and real encoded media fixtures. |

Use the code and tests to confirm an invariant before changing it. The canonical
meaning store `.forge/domain-knowledge.json` also distinguishes accepted future
intent from current behavior; a claim is not a substitute for execution evidence.
Use Forge knowledge read/preview/apply/readback for semantic changes, not direct
JSON edits. Documentation reorganization does not change domain meaning.

## Storage and ownership

The default database is `data/matricula.db`; `--data-dir` overrides
`RODOVNIK_DATA_DIR`. The database directory contains:

```text
matricula.db
media/
  <tree-id>/       retained normalized files
  cache/          regenerable profile previews
  .work/          temporary conversion input and work locks
  .restore/       staged restore previews and temporary outgoing-version exports
```

Database initialization preserves existing trees and people while adding schema
and profile fields. Existing trees default to the green tree emblem. Legacy
missing sex is preserved until edited, never guessed. Tree IDs are not reused
after deletion. Tree names are unique after Unicode normalization, case folding
and whitespace normalization; appearance changes do not affect identity.

Genealogical identities and references are tree-scoped. The main records are
`trees`, `people`, `person_standard`, `person_details`, `person_events`,
`marriages`, `family_links`, `sources`, `citations`, `media_items`, `media_links`
and `profile_photos`. Related bookkeeping supports generation changes, upload
jobs, deleted trees and committed file purges. Numeric IDs alone do not identify
a person across trees. Never resolve a reference without its owning tree.

Use repository connections and coordinated edit transactions, not ad hoc SQLite
writes. A context-local connection lets nested repository calls participate in
the request writer transaction. Conditional comparisons and writes share the
transaction; failures roll back rather than emit successful change receipts.

## Genealogical data contracts

- A person has a given name and/or surname, required binary sex for new/edited
  profiles, standard occupation/residence, optional display name and name variants,
  description and repeated label/value details. Additional pairs do not overwrite
  another pair just because the label matches.
- Birth and death are personal events; marriage is a union record. Baptism is a
  source-book kind supporting birth, not an event. Event places and marriage place
  are standard fields. Additional historical details and provenance stay available.
- Partial dates preserve year/month/day and exact/about/before/after/range meaning.
  Unknown components are not inferred. Range bounds are distinct; UI hiding a
  divorce date for No does not silently erase previously stored data.
- Multiple marriages and divorce are supported. New marriages require two people;
  deleting a partner retains a union with one remaining partner. Empty unions go.
- Parent/care links distinguish biological, adoptive, foster and guardian roles.
  Marriage is not required for parenthood. Self-links and ancestry cycles are
  rejected; recovery cannot overwrite an occupied parental relationship slot.
- A source retains book kind, parish, book, page, URL and relative crop reference
  when supplied. Citations link evidence to people, events, unions and fields.
  Missing provenance is not fabricated. Files and EXIF metadata are not automatic
  genealogical facts.

Initial person/events/relative links are atomic creations. Existing-field autosave
uses expected/current/proposed comparisons; conflicting edits offer a friendly
form for choosing or reconciling values. Date equality compares meaning rather
than JSON key ordering. This conflict workflow is separate from direct undo.

Relative defaults are suggestions: child surname from father, new father surname
from child, and a unique time-appropriate spouse as the other parent. Marriage
windows use wedding, earliest known spouse death and an earlier known divorce.
Ambiguous/unsupported intervals require manual choice; subsequent suggestions
preserve explicit parent and surname overrides.

## Tree workspace

The graph has pan, zoom, fit and generation depth; it renders at most 250 people.
The side workspace edits the selected person or union, moving below the graph on
phones. View mode hides forms and empty data. Hover previews require a desktop
mouse/fine pointer and disappear during dragging. People sorting preserves search
and puts unknown dates last. Zoom thresholds and user controls are in README;
profile images are circular, retained photos/videos have rounded corners.

Confirmed in-tree form changes refresh workspace fragments in the same document.
Navigation to the collection uses actual navigation. Ordinary navigation/reload
is a boundary for ephemeral undo, not a way to persist an editing session.

## Media lifecycle

Only JPEG, PNG, PDF, MP3 and MP4 are retained. The researcher explicitly chose no
separate original archive: HEIC/HEIF and MOV inputs exist only during processing,
and are removed after success, failure, cancellation or abandoned-work cleanup.
Keep this contract when adding formats; retaining an original is a product change.

Validation examines actual content/codecs, not just filenames. Already compatible
final files are preserved without unnecessary encoding. Images honor orientation;
HEIF becomes JPEG quality 92, or PNG for transparency. Video uses MP4/H.264 CRF 20,
`medium`, YUV420p and AAC 192 kb/s when audio exists. Audio-only content becomes
MP3 192 kb/s. PDF uses the local parser. Multi-image/high-bit/HDR HEIF, HDR video
and unsupported multiple streams fail visibly rather than silently losing content.

Defaults: 512 MiB input, 7200 seconds, 80 million image pixels, two workers and
four admitted queued/processing jobs. External conversion is limited to 600
seconds. FFmpeg and FFprobe must be on PATH. The byte and duration limits have
`RODOVNIK_MAX_UPLOAD_BYTES` and `RODOVNIK_MAX_MEDIA_SECONDS` overrides.

Publication rechecks owning tree, generation and valid targets. A stale job cannot
publish into a restored/deleted tree. Replacement compares the file version,
retains the old working file on failure and invalidates obsolete crops on success.
Work locks prevent another process cleaning a live conversion. Orphan cleanup
removes unreferenced retained files; committed purge intent resumes after restart.

Unlinking retains a file. Trash retains its local data until explicit emptying,
which is irreversible and scoped to one tree. Profile selection is one current
image/crop per person: integer pixel bounds in the oriented final image, exclusive
x2/y2, an in-bounds square. Thumbnail and full-size crops are derived views, not
new archival originals. Trash/unlink deactivates the current selection without
replacing it; restoring an older photo never overrides a newer profile choice.

## Undo and deletion

The browser keeps at most ten successful editing/deletion receipts in page memory.
No local/session storage, durable server edit journal or redo is used. Person
creation is excluded. Each receipt contains only the inverse scope, with
person/event context; replacement file bytes needed by undo may live in the receipt.
Ctrl/Cmd+Z opens the compact arbitrary-order list; direct Undo restores the recorded
old value and consumes only that entry. Deleted people show populated prior data,
not a comparison with an absent record. There is no merge/conflict editor in undo.

Person deletion removes dependent events, links, citations and profile selection,
while preserving relatives and files; unions with another partner survive.
Restoration is atomic, cannot recreate missing relatives and blocks occupied
identities/relationship slots with manual-removal guidance. Structural validation
still applies. Unrelated missing media binaries do not block text/person/link
recovery; file existence is required only when the inverse restores a material
record/path or reactivates material. Archive validation always requires its files.

Ctrl/Cmd+S waits for an active form save; only confirmed success flashes green.
Failure, validation and unresolved autosave conflicts must never signal success.

## Backup and restore

ZIP format `rodovnik-tree`, version 1, contains a manifest, selected-tree tables,
relative normalized files and SHA-256 hashes. Tree appearance is included as
metadata. Export and display comparison use the same nonmutating trash projection:
trash binaries, metadata, material links, profile selections and source crop paths
pointing at trash are excluded. Other trees, cache, temporary inputs and undo are
not exported. Older supported archives containing trash remain readable.

Missing active binaries warn rather than abort export. Their metadata and dependent
references are retained in manifest `unavailable` plus
`MANJKAJOCE-DATOTEKE.txt`, outside active restore tables. These records are not
activated on restore. The remaining archive stays valid. Ordinary downloads use
`kopija-rodovnika_<sanitized-name>_<YYYY-MM-DD_HH-MM>.zip`; outgoing versions add
`_povozena-verzija` before `.zip`. Both use Europe/Ljubljana time, without seconds.
The browser respects the server filename, including Unicode, through an encoded
response header rather than assigning its own tree-ID filename.

Restore stages and validates files/records in a temporary database first. Preview
shows compact grouped differences: additions green, removals red, changes yellow
with two frames and an arrow. Ten groups appear initially with expansion. Both
comparison sides ignore trash; file content hashes avoid path-remapping-only
differences. The expected-state digest still covers the full actual snapshot.

Confirmation rechecks tree ownership, digest and generation under the writer
transaction, exports the available outgoing state before replacement, stages new
files and replaces references atomically. Export/validation/stale-preview failure
prevents replacement; old files are removed only after commit. Cleanup failure
after commit must not misreport a successful restore as an uncommitted failure.

The target keeps its ID, current name and appearance. Generation changes cancel
old jobs and reject old writes; open views expire their undo and require reload.
Other trees remain unchanged. The outgoing ZIP downloads automatically and has a
retry link; it is temporary server staging, not a permanent archive. Restore
cannot itself be undone. Cancel removes uncommitted previews but not a committed
outgoing export; abandoned restore folders older than a day are cleaned at startup.
Archive validation enforces member paths, hashes, format, references and size limits.

## Verification boundaries

Run the four checks in AGENTS for code changes. Tests use isolated temporary
SQLite/media stores, real HTTP flows and encoded synthetic HEIF/AV/PDF fixtures.
Browser verification should also use a temporary `--data-dir`, never the user's
collection. Cover desktop and narrow mobile layouts when changing interaction;
FFmpeg/FFprobe are required for media tests. Do not equate synthetic codec cases
with all camera formats, graph fixtures with unbounded performance, or macOS
verification with Linux verification. Keep pending Linux/deployment decisions in
TODO, not in a completed-task handoff or a permanent per-run test diary.
