# Better Mac Finder search for TrueNAS SMB shares

Fast Finder and Spotlight search on TrueNAS SMB shares, **including encrypted datasets**, with no cloud
account.

On a share with 1.37 million files, finding one file by name took **0.54 seconds** with this index.
Finder's normal method, a walk over every folder, would take **about 18 minutes**.

<picture>
  <source media="(prefers-color-scheme: dark)" srcset="docs/images/speed_dark.png">
  <img alt="Find one file on a 1.37 million-file share: about 18 minutes with a full brute-force walk, 0.54 seconds with the index" src="docs/images/speed_light.png" width="800">
</picture>

## The problem

A Mac can search an SMB share in two ways:

- **Brute force.** Finder walks every folder over the network and reads each file's details. On a big share
  this takes minutes. This is what you get on TrueNAS today.
- **Server search.** The Mac sends the query to the server's Spotlight service. The server answers from an
  index in under a second.

TrueNAS ships Samba with the Spotlight service compiled in, but switched off. TrueNAS 27 adds its own index,
TrueSearch. TrueSearch skips encrypted datasets and needs a TrueNAS Connect account or an Enterprise licence.
Most home-lab and studio NAS users keep most of their data in encrypted datasets.

<picture>
  <source media="(prefers-color-scheme: dark)" srcset="docs/images/comparison_dark.png">
  <img alt="Comparison of brute force, TrueSearch and this project" src="docs/images/comparison_light.png" width="800">
</picture>

| | Brute force (stock) | TrueSearch (TrueNAS 27) | This project |
|---|---|---|---|
| Encrypted datasets | yes, slowly | no, skipped | yes |
| Needs a cloud account or licence | no | yes | no |
| TrueNAS version | any | 27 and later | tested on 25.10 |
| Find one file in 1.37 M files | ~18 min (full walk) | not measured here | 0.54 s |
| New files findable after | always current (slow) | not tested | 1–5 s |

## How it works

<picture>
  <source media="(prefers-color-scheme: dark)" srcset="docs/images/architecture_dark.png">
  <img alt="Mac to Samba Spotlight service to Elasticsearch index, filled by an indexer reading ZFS datasets; a read-only test Samba for checking before switching" src="docs/images/architecture_light.png" width="800">
</picture>

```
Mac (Finder / Spotlight)
   │  SMB
TrueNAS Samba ── Spotlight service (mdssvc, switched on by cut-over)
   │  HTTP, NAS loopback only
Elasticsearch index  ◄── indexer: full crawl + live updates (fanotify)
                               ▲ reads datasets while they are unlocked (encryption does not matter)
                          ZFS datasets
```

All parts run as one TrueNAS custom app (`compose.yaml`):

| Container | Role |
|---|---|
| `elasticsearch` | Holds the index (9.4.10, single node). Reachable only from the NAS itself, because Samba cannot log in to it. |
| `indexer-fast`, `indexer-heavy` | [fs2es-indexer](https://github.com/Ellerhold/fs2es-indexer) (GPL-3.0) at a pinned commit, plus the patches in `indexer/patches`. Indexes names, paths and dates. Watches changes with fanotify. The heavy indexer does its first crawl only in a time window, niced and capped at half a CPU core. |
| `samba-test` | A **read-only** Samba on its own LAN address, with search switched on. You prove everything here before you touch TrueNAS's own Samba. |

Every share is mounted at its real NAS path in every container. So the same index serves the test server and,
after cut-over, TrueNAS's own Samba, with no re-index.

## What this adds to the existing pieces

Samba's Elasticsearch backend and fs2es-indexer already exist. Out of the box they gave poor results on a real
NAS. This project fixes the following:

- **Precise names.** Samba sends a file name as a `query_string` query, which ORs the words together. So
  `photo.jpg` matched every file containing "jpg", every search hit the result cap, and each took 8 seconds.
  The index here stores each name as one whole token and as its parts. An exact name now matches only itself,
  and Finder's "starts with" typing still matches words, including CamelCase parts (`Clip` finds
  `MyTikTokClip.mov`) and accented letters (`cafe` finds `Café`).
- **Indexer patches** (`indexer/patches`):
  1. One bad document no longer stops the whole run.
  2. Names that are not valid UTF-8 are indexed (with U+FFFD) instead of failing. One real share had 33,000 of them.
  3. The daemon can skip its start-up crawl, so a heavy pool is not crawled twice.
  4. A locked encrypted dataset looks empty. The indexer now skips the run instead of deleting that dataset's
     whole index.
  5. The settings check no longer compares `"true"` with `True`. Upstream, that false mismatch deletes and
     rebuilds the index on every start.
- **Ranking.** Elasticsearch scores every "starts with" match the same, so with thousands of matches (a search
  for `HYPERLAPSE` matched 29,000 entries) the first page was arbitrary and the folders you wanted were missing.
  Each entry now records whether it is a folder, its name length and its folder depth, and the index is stored
  sorted by them. Equal matches come back folders first, short names first, shallow paths first. On a test
  share the exact-name folder moved to the top for every term tried (`clip*`: folders in the first 50 went from
  2 to 50).
- **Finder filters.** Each entry also gets a size and a file type from its extension (camera raw and pro video
  formats included). Samba's built-in "Kind" table lacks most kinds Finder sends (`public.movie`,
  `public.image`, `public.folder`, `com.adobe.pdf`, ...) and an unknown kind fails the whole query;
  `tools/make_kind_mappings.py` writes an extended table.
- **Names.** Emoji count as word breaks, numbers split from letters (`pro` finds `iPhone15Pro`), and a "chunks"
  sub-field keeps whole words such as `YourFavBull488` searchable from the Finder search bar.
- **One index per indexer** (`files-fast`, `files-heavy`). Samba reads `files-*`. Two indexers cannot share
  one index, because each deletes documents its own crawl did not see.
- **A test suite** that proves it works before you switch it on. It also measures your tuning.

## Results

Measured on a TrueNAS 25.10 system with five shares: 300 random files per share, searched through Samba.

<picture>
  <source media="(prefers-color-scheme: dark)" srcset="docs/images/results_dark.png">
  <img alt="Test results: exact-name recall 100%, word-prefix recall 99.3-100%, coverage 100% SSD and 99.99% HDD, freshness 1-5 s" src="docs/images/results_light.png" width="800">
</picture>

| Share | Files | Encrypted | Exact-name recall | Word-prefix recall |
|---|---|---|---|---|
| A | 533,262 | no | 100% | 100% |
| B | 1,018 | no | 100% | 100% |
| C | 1,371,929 | yes | 100% | 100% |
| D | 28,808 | yes | 100% | 100% |
| E | 32,773 | yes | 100% | 99.3% |

- **Index coverage:** 100% on the SSD shares and 99.99% on the HDD shares. The differences were files that
  changed while the check ran.
- **Freshness** (one probe per run, two runs): a new file is findable in 3.3–3.4 s, a renamed file in 4.4–4.6 s,
  and a deleted file is gone in 1.1 s.
- **First index:** 1.43 million paths on HDD pools took 29 minutes, with the crawler limited to half a core.
- **Mac:** an exact name returns in 0.5–0.9 s. The first page of a broad search arrives in about 1.5 s.
  A full 1,000-result answer takes about 8 s, because Samba sends results in pages of 50.

## Requirements

- TrueNAS SCALE with Samba built with Spotlight support. Check with `smbd -b | grep SPOTLIGHT`, which must
  show `WITH_SPOTLIGHT` and `HAVE_SPOTLIGHT_BACKEND_ES`. Tested on 25.10 (Samba 4.22).
- About 4 GB of RAM for Elasticsearch, and about 250 bytes of index per file on fast storage.
- One free LAN address for the test Samba.

## Install

1. **Make a dataset** for the app, for example `POOL/Apps/finder-search`. Inside it, create `es` (owned by
   uid 1000), `config`, `secrets`, `state-heavy` and `reports`.
2. **Build the two images** on the NAS:
   ```sh
   docker build -t local/finder-search-indexer:es9 indexer
   docker build -t local/finder-search-samba:4.22 samba
   ```
3. **Config:** copy `config/*.json` into `FS_HOME/config`. Copy `config/indexer-fast.yml.example` and
   `indexer-heavy.yml.example` there without the `.example` suffix, and list your share paths in them.
4. **Test account:** write `FS_HOME/secrets/samba-test.env` containing `SMB_USER=` and `SMB_PASS=`, mode 600.
5. **Compose:** edit the volume and `SHARES` lists in `compose.yaml`. For `docker compose`, copy `.env.example`
   to `.env` and fill it in. For a TrueNAS custom app, paste the YAML and replace the `${...}` values directly,
   because the custom-app installer does not read a `.env` file.
6. **Start the heavy crawl** inside its window, or at once with `touch FS_HOME/state-heavy/go`. Its start and
   end times are logged to `state-heavy/crawl.log`.

## Prove it works (before cut-over)

On the NAS:

```sh
FS_HOME=/mnt/POOL/Apps/finder-search python3 tests/fsearch_check.py \
  --share share-a:/mnt/fastpool/share-a --config $FS_HOME/config/indexer-fast.yml --samples 300 --write
```

This checks coverage (disk against index), freshness (a probe file: create, rename, delete; only with
`--write`) and Samba answers (exact-name and Finder-style prefix queries through `mdsearch`). It writes a JSON
and a Markdown report. On HDD pools, add `--no-coverage` to sample from the index without walking the disks.

On a Mac, mount the **test** share and run:

```sh
mdutil -s /path/to/mount        # must say "Server search enabled."
python3 tests/mac_check.py --report <report.json> --mount /path/to/mount --out mac.json
```

Notes from testing:

- `mdsearch` stops after about 50 results and adds about 1 s of its own. Judge counts and speed with `mdfind`
  on a Mac.
- Samba checks every hit against the **searching user's** permissions, so people only see files they can open.
  Test as the uid of a real user (`TEST_SMB_UID`, `TEST_SMB_GIDS`).
- The test Samba is stock Debian Samba. It cannot read TrueNAS's NFSv4 ACLs, so it tests NFSv4 shares (`:nfs4`)
  as a uid-0 test account. TrueNAS's own Samba evaluates those ACLs correctly.
- **Never** add Samba's `nfs4acl_xattr` module to read TrueNAS data. It judges TrueNAS's ACL format invalid and
  tries to delete the ACLs. Here it was blocked only because the test mounts are read-only.

## Cut-over

`cutover/cutover.py` switches search on in TrueNAS's own Samba, for the shares you name only:

```sh
export SHARES="share-a share-b" FS_HOME=/mnt/POOL/Apps/finder-search
python3 cutover/cutover.py plan      # shows every change, writes nothing
python3 cutover/cutover.py apply     # backup, per-share setting, then ONE SMB service restart
python3 cutover/cutover.py verify    # run again after every TrueNAS update
python3 cutover/cutover.py rollback  # restores the backup (one more SMB restart)
```

- **Per share:** TrueNAS 25.10 allows extra Samba settings only on shares with the `LEGACY_SHARE` purpose. The
  tool switches the named shares to that purpose with `spotlight = yes`, keeping every other setting. TrueNAS's
  own config generator shows the only other differences are two explicit Samba defaults. Multiprotocol shares
  keep their oplock settings.
- **Global:** the Spotlight service is switched on and pointed at the index.
- **Downtime:** one SMB service restart. Connected Macs drop their mounts for a few seconds and reconnect.
- Shares you do not name keep search off. Their file access is unchanged.

On the Mac, Finder searches a share only when the search scope is the share's name, not "This Mac".

## What Finder can search

Tested with the Mac's own Spotlight against Samba 4.22:

| Finder search | Works |
|---|---|
| Typing a name or part of a word in the search bar | yes |
| "Name matches" an exact name | yes |
| Kind (Movie, Image, Folder, PDF, Audio, ...) | yes, with the extended kind table |
| Size greater / less than | yes |
| Date ("modified since ...") | **no**: the Mac sends `>=`, and Samba's query parser only knows `>`, `<`, `=` and `InRange`. Needs a Samba fix. |
| File contents | no: names, paths, types, sizes and dates only |

Finder searches the share only when the search scope is the share's name, not "This Mac". Samba answers one
search at a time per connection, 50 results per round trip, and checks the searching user's permission on each
result, so lower `elasticsearch:max results` (250 here) keeps answers quick.

## Changing the index layout

Build the new layout into a new index (`fsidx-...-v2`), check it, then point the name Samba reads at it with one
atomic Elasticsearch alias action (remove the old index, add the alias). Searches never see an empty index.
`tests/rank_check.py OLD NEW /share/path term...` compares the first page of both.

## Licence

GPL-3.0, the same as fs2es-indexer, which this project builds on and patches.
