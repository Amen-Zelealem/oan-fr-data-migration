# gen1-photos-to-garage

Moves the farmer profile (Gen1) farmers' photos to Garage. Gen1 does not keep
the photos as files: Odoo stores each one as binary in its database
(`ir_attachment.db_datas`). This tool reads that binary, writes it back out as
the image file it was (`.jpg`, `.png`, `.webp`, ...), and uploads two files per
farmer to Garage: a small photo for Gen2 and the untouched original (see
"Two files per farmer").

It only reads Gen1 (a read-only connection) and never deletes anything in
Garage.

## Layout

```
photos_to_garage.py         the command: run | export | upload | check
gen1_photos/
  image.py                  what image a stored value holds (format, base64), and shrinking it
  source.py                 export: Gen1's database -> image files + manifest
  garage.py                 Garage: listing, parallel upload, check
  manifest.py               the run folder's files
tests/                      unit tests, and test_local.sh (end to end)
dev/                        local testing only:
  seed_sample_farmers.py    sample farmers with photos in a local farmer profile
  sample-images/            the photos it uses by default
  demo.sh                   seed + run + check + proof, in one command
  prove.py                  independent proof of a run (writes proof.html)
```

## Where Gen1 keeps a photo

`res.partner.image_1920` is an attachment field: the photo is a row in
`ir_attachment` with `res_model = 'res.partner'`, `res_field = 'image_1920'`
and `res_id` the farmer. The rows for `image_1024` down to `image_128` are
copies Odoo resized from it. They are not taken.

| Stored as | Where | What the tool does |
|---|---|---|
| Raw image bytes in the database (`ir_attachment.location=db`, Gen1 prod) | `db_datas` | written to a file as they are |
| Base64 text in the database, with or without a `data:image/...;base64,` prefix | `db_datas` | decoded, then written |
| A file in Odoo's filestore | `store_fname` | read from `--filestore`, then written |

Before writing anything, the tool checks each photo against Odoo's own
`checksum` (SHA-1). The format is taken from the file's first bytes, not from
the stored `mimetype`. That format gives the extension and the `Content-Type`
in Garage. A photo that fails a check is not exported. It is listed in
`issues.csv` as `checksum_mismatch`, `not_an_image`, `empty` or `no_data`.

The farmers are the ones the migration takes (`farmer_profile/source.py`):
registrants that are people and are not archived.

## Two files per farmer

Gen2 keeps one photo per farmer and shows it by scaling the whole file down to
120-160 px, so it expects small photos: its photo widget saves a JPEG of at
most 750 px and 100 KB, and the DCI lookup leaves out any photo over 2 MB.
Gen1's `image_1920` can be 1920 px and any size. So each farmer gets:

| Object | What | Used for |
|---|---|---|
| `<PHOTO_PREFIX><id>.jpg` | the Gen2 photo: JPEG, longest side at most 750 px, at most 100 KB | `record_image_document_id` in the linking step |
| `<ORIGINAL_PREFIX><id>.<ext>` | the Gen1 original, byte for byte | the archive: not shown in Gen2, found through the manifest |

The Gen2 photo is made by scaling the original down in one go (no crop,
so a face that is not centred is not cut off; Gen2's own widget crops to 4:5).
It goes through these steps: apply the EXIF rotation, flatten any transparency
onto white, scale to 750 px at most, save as JPEG at quality 82, and lower the
quality (then the size) until it is at most 100 KB. Every Gen2 photo is encoded
again, even a JPEG that already fits, so it carries no EXIF or XMP data (GPS
position, camera, dates): the Gen2 photo is sent to other systems through DCI.
The original keeps its metadata, in the archive. An image Pillow cannot open (SVG, HEIC, a damaged file) is listed
in `issues.csv` as `cannot_shrink`. Its original is still archived, so nothing is
lost, but the farmer gets no Gen2 photo: its manifest row has an empty
`object_key`, and the linking step leaves `record_image_document_id` empty.

Older photos (replaced before the migration) are only in Gen1's change log. They
belong to the history archive, not here.

## Set up

Python 3.10 or later:

```sh
pip install -r requirements.txt
```

Settings come from the environment. The names match the rest of the repository:

| Name | What |
|---|---|
| `SOURCE_DSN` | Gen1's database, libpq form. Best with a read-only user |
| `GARAGE_ENDPOINT` | e.g. `http://<GARAGE_IP>:3900` |
| `GARAGE_ACCESS_KEY_ID`, `GARAGE_SECRET_ACCESS_KEY` | a Garage key with read and write on the bucket |
| `GARAGE_REGION` | default `us-east-1` (see `minio-to-garage/README.md`, "Region") |
| `GARAGE_BUCKET` | default `documents`, Gen2's documents bucket |
| `PHOTO_PREFIX` | key prefix of the Gen2 photos, default `farmer-profile/photo/` |
| `ORIGINAL_PREFIX` | key prefix of the originals, default `farmer-profile/photo-original/` |

## Use

```sh
python photos_to_garage.py run                          # export + upload every photo
python photos_to_garage.py run --ids 12 40              # only these Odoo partner ids
python photos_to_garage.py run --limit 100              # a first try
python photos_to_garage.py check --run out/photos-<date-time>
```

The two halves can also run on their own, for example to look at the files
before anything goes to Garage:

```sh
python photos_to_garage.py export                       # files + manifest only
python photos_to_garage.py upload --run out/photos-<date-time>
```

`--filestore <Odoo data dir>/filestore/<database>` is only needed for photos
kept in the filestore, not in the database. Without it, such photos are listed
as `no_data`. `--workers` (default 16) sets the number of parallel uploads.

### The run folder

Each `export` or `run` creates `out/photos-<date-time>/` (`--out` or
`REPORT_DIR` to change `out`):

| File | What |
|---|---|
| `photos/<object key>` | the image files, exactly as uploaded: the Gen2 photo and the original |
| `manifest.csv` | one row per photo: Odoo partner id, `farmer_id`, attachment id, `gen2_farmer_id`, `document_id`, the Gen2 photo's object key, content type, size, MD5, SHA-256, where it was stored, whether it was base64, the same for the original (`original_*`), and the Gen2 photo's width and height. `check` covers both files |
| `issues.csv` | the photos not exported, and why; and `cannot_shrink`: the original archived, with no Gen2 photo |
| `upload-<date-time>.csv`, `check-<date-time>.csv` | the result of each upload and check |
| `summary.json` | the counts of each step |

**Disk space and personal data.** `export` and `run` both write every photo to
the run folder before or while it is uploaded: each farmer's original and its
Gen2 photo (at most 100 KB). Before a full run, check that the disk has room for
the total size of the photos in Gen1 plus about 100 KB per farmer, for example:

```sql
SELECT pg_size_pretty(sum(a.file_size)), count(*)
  FROM ir_attachment a JOIN res_partner p ON p.id = a.res_id
 WHERE a.res_model = 'res.partner' AND a.res_field = 'image_1920'
   AND p.is_registrant AND NOT p.is_group AND p.active;
```

The run folder holds every farmer's photo, so it is personal data: run it on a
machine and disk meant for that, give the folder the same access rules as the
databases, and delete `photos/` once `check` has passed (keep `manifest.csv`,
`issues.csv` and the summaries: the linking step and the sign-off use them).

`gen2_farmer_id` is the `internal_record_id` that `migrate.py` gives the
farmer: uuid5 of `farmer-profile/farmer/<odoo id>`. `document_id` is a fixed
id for the photo: uuid5 of `farmer-profile/photo/<odoo id>`. The step that
links the photos in Gen2 uses these two. It adds a `g2p_registry_documents`
row and sets `g2p_register_farmers.record_image_document_id`, the same way
`farmer-registry`'s `docker/db-seed/upload_images.py` does. That step is not
part of this tool.

### Speed

- `run` is one pass: each photo goes from the database to its file and is
  uploaded from memory straight away, in parallel (`--workers`, default 16).
  At most twice that many photos are held in memory at a time.
- The database is read through a server-side cursor, 500 rows at a time.
- What Garage already has comes from one listing (1,000 keys per request),
  not a request per photo.

### Safe to run again

- Object keys are fixed: `<PHOTO_PREFIX><Odoo partner id>.jpg` and `<ORIGINAL_PREFIX><Odoo partner id>.<ext>`.
- The shrunk photo is the same on every run with the same Pillow version. After a Pillow upgrade it may differ by a few bytes: `upload` then reports it as `different`.
- `upload` skips an object that is already in Garage with the same size and
  MD5. A stopped upload just needs to be run again.
- Every upload is sent with `Content-MD5`, so Garage refuses it if a byte
  changed on the way, and the ETag Garage returns is checked against the MD5.
- `upload` never replaces an object that differs. It reports the object as
  `different`. If the photo changed in Gen1 since the last run, export again
  and upload with `--overwrite`.

Exit code: 0 = clean, 1 = issues (see `issues.csv`, or the upload / check
CSV), 2 = setup error.

## Tests

```sh
python -m pytest gen1-photos-to-garage/tests   # unit tests
./gen1-photos-to-garage/tests/test_local.sh     # end to end, Docker: 28 checks
```

`test_local.sh` uses `postgres:16`, `dxflrs/garage:v2.1.0` and
`python:3.12-slim`. It needs no real data, and it removes its containers when
it finishes.

### Trying it on a local farmer profile

With the farmer profile running locally (Odoo on `localhost:8069`, database in
the `fp-db` container) and Docker:

```sh
./dev/demo.sh               # with dev/sample-images
./dev/demo.sh DIR           # with the images in DIR
```

It seeds one sample farmer per image (`dev/seed_sample_farmers.py`), starts a
throwaway Garage, runs `photos_to_garage.py run` and `check`, then
`dev/prove.py`. The proof shares no code with the tool: PostgreSQL hashes each
stored photo itself, every object is downloaded back from Garage, opened as an
image and matched to the original file. The run folder, with `proof.html`,
is copied to `out/`.

The seeder sets `ir_attachment.location=db` first, so the photos are stored in
the database, as in Gen1 prod. The local stack has no ID generator, so it also
gives each farmer a 10-digit `unique_id`; Odoo then computes
`farmer_id = "FR-" + unique_id` itself.
