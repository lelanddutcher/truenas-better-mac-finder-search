# Better Mac Finder search for TrueNAS SMB shares

**[Project page](https://lelanddutcher.github.io/truenas-better-mac-finder-search/)**

Fast Finder and Spotlight search on TrueNAS SMB shares, **including encrypted datasets**, with no cloud account.

<a href="https://lelanddutcher.github.io/truenas-better-mac-finder-search/#video">

<picture>
  <source media="(prefers-reduced-motion: reduce)" srcset="docs/images/finder-search-loop-still.png">
  <img src="docs/images/finder-search-loop.webp" width="800" alt="Two Finder windows show the same folder, shared twice from a Linux test server with 400,008 files. The word lisbon is typed first in the window without the index, then in the window with it. The second window lists 11 results while the first is still loading.">
</picture>

</a>

On a share with 1.37 million files, finding one file by name took **0.54 seconds** with this index. Finder's normal
method, a walk over every folder, would take **about 18 minutes**.

<picture>
  <source media="(prefers-color-scheme: dark)" srcset="docs/images/speed_dark.png">
  <img alt="Find one file on a 1.37 million-file share: about 18 minutes with a full brute-force walk, 0.54 seconds with the index" src="docs/images/speed_light.png" width="800">
</picture>

**Status: early.** It runs daily on one TrueNAS 25.10 system with 2 million files. It was also tested on a fresh TrueNAS
27.0.1: install, search from a Mac, reboot and uninstall. Other versions are refused. This is an independent project, not affiliated with TrueNAS.

## Install

You need TrueNAS **25.10** or **27.0**, a pool chosen for Apps, and about 3 GB of free memory. Open a shell on the NAS
(System > Shell, or SSH) as root:

```sh
cd /mnt/POOL                    # any pool, best an SSD one; not inside a share you want to search
git clone https://github.com/lelanddutcher/truenas-better-mac-finder-search.git finder-search
cd finder-search
sudo ./finder-search setup      # lists your shares, installs the app, starts indexing. SMB is not touched
sudo ./finder-search doctor     # repeat until it says "Everything is OK"
sudo ./finder-search enable     # switches search on: one SMB restart, connections drop for a few seconds
```

Then, **once on each Mac: eject the share and connect again.** A Mac only asks whether a server can search when it
connects. In Finder, press Command-F and choose the **share's name** as the scope, not "This Mac".

If `git clone` says that running programs is not allowed on that dataset, start the commands with
`sudo python3 finder-search` instead of `sudo ./finder-search`.

To undo everything: `sudo ./finder-search uninstall`. It restores the settings of every share.

| Command | What it does |
|---|---|
| `setup` | Finds your SMB shares, installs or updates the app. Run it again to add or remove shares. `--dry-run` shows the result first. |
| `doctor` | Checks the app, the index against the disk, the share paths and the SMB settings. `--probe` also times a new and a deleted file. Runs every morning, follows a share that moved, and reports problems by e-mail (if set up in TrueNAS) or `--notify`. |
| `enable` / `disable` | Switches search on or off in TrueNAS's SMB service. `enable --dry-run` shows every change. |
| `sync` | Follows a share that moved to another path now, without waiting for the morning. |
| `uninstall` | Switches search off, removes the app and the daily check. |

Options for `setup`:

| Option | What it does |
|---|---|
| `--contents SHARE,SHARE` | Also search **inside** PDF, Word, Excel, PowerPoint, OpenDocument and text files of these shares. Off by default: it reads every such file once and stores its text in the index. |
| `--encrypted-index POOL` | Keep the index on a new encrypted dataset. TrueNAS holds the key and unlocks it at start-up. |
| `--quiet-hours-utc 2-7` | Scan hard disk pools only in these hours. |
| `--notify URL` | Send problems of the daily check to an [ntfy](https://ntfy.sh), Slack or Discord address. The message names the share. |
| `--memory 4g` | Memory for the index, default 2g. |

Hard disk pools: `setup --quiet-hours-utc 2-7` scans them only in those hours. The scan always uses at most half a CPU
core. As a guide, 1.43 million paths took 29 to 49 minutes.

## Before you install: know these

- **File names from encrypted datasets are stored in the index** (and texts, with `--contents`). If the index is not on an
  encrypted dataset, someone with the disks could read them. `setup` warns you; `--encrypted-index POOL` solves it.
- **The index has no password**, because Samba cannot log in to it. It listens only on the NAS itself, but every user or
  container that can reach the NAS's own address 127.0.0.1 can read the names. Mac users only see
  files that they may open: Samba checks each result against their permissions.
- **The indexer is a privileged container** with a read-only view of `/mnt`. Linux allows watching a whole filesystem for
  changes only with that right.
- **`enable` changes the purpose of the shares** to "Legacy share", the only kind that carries an extra setting per share
  in TrueNAS. Everything else about the share stays, and a backup is kept. Time Machine shares cannot be searched.
- **Locking a dataset or exporting a pool** may fail while the app watches it. Stop the app first.

## Why not TrueSearch?

TrueNAS 27 has its own index, TrueSearch. If it covers your data, use it. It
[leaves out encrypted datasets and needs TrueNAS Connect or an Enterprise
licence](https://www.truenas.com/docs/scale/27/shares/smb/addmanagesmbshares/).

<picture>
  <source media="(prefers-color-scheme: dark)" srcset="docs/images/comparison_dark.png">
  <img alt="Comparison of brute force, TrueSearch and this project" src="docs/images/comparison_light.png" width="800">
</picture>

| | Brute force (stock) | TrueSearch (TrueNAS 27) | This project |
|---|---|---|---|
| Encrypted datasets | yes, slowly | no | yes |
| Needs a cloud account or licence | no | yes | no |
| File limit | none | none since 27.0, [says a TrueNAS developer](https://forums.truenas.com/t/this-system-is-not-licensed-to-use-the-truesearch-feature/69367/6); the documentation still lists one | none built in; 2 million tested |
| Search inside files | no | yes | optional, per share |
| Choose which shares | n/a | no, all of them | yes |
| TrueNAS version | any | 27 and later | 25.10 and 27.0 |
| Find one file in 1.37 M files | ~18 min (full walk) | not measured here | 0.54 s |

## What Finder can search

| Finder search | Works |
|---|---|
| A name, or the start of any word in it (`clip` finds `MyTikTokClip.mov`, `cafe` finds `Café`) | yes |
| Kind: folder, movie, image, PDF, audio, ... | yes |
| Size greater or less than | yes |
| Finder tags | yes |
| Text inside PDF, Office and text files | yes, for shares set up with `--contents` |
| Date changed or created, within a period | yes |
| Date "before" or "after" a day | **not yet**, see below |
| Middle of a word (`ikto` finds `TikTok`), 3 letters or more | yes, when no name has a word that starts with it |

- **Dates.** A Mac sends some date searches as a range, which works, and some as a comparison (`>`, `<`, `>=`). Samba does
  not understand the date in a comparison: `>=` finds nothing, and `>` or `<` is ignored, so files of any date appear. A
  fix for Samba is written; TrueNAS would have to include it.
- Finder gets at most 250 results. Folders come first, then short names, then shallow paths.
- While the app updates, a search waits until the index is back, usually well under a minute.

## How it works

<picture>
  <source media="(prefers-color-scheme: dark)" srcset="docs/images/architecture_dark.png">
  <img alt="Mac to Samba Spotlight service to Elasticsearch index, filled by an indexer reading ZFS datasets" src="docs/images/architecture_light.png" width="800">
</picture>

TrueNAS ships Samba with a Spotlight service that is switched off. This project switches it on and gives it an index:

| Part | Role |
|---|---|
| Gateway | A tiny app of its own that Samba talks to. It keeps the connections open while the index restarts, lets only searches through, and repeats an empty name search for the middle of words. |
| Elasticsearch | Holds the index: names, paths, sizes, dates, types, tags and, if you want, texts. |
| Indexer | [fs2es-indexer](https://github.com/Ellerhold/fs2es-indexer) at a pinned commit plus the patches in `indexer/patches`. Scans the shares, then follows every change. SSD and hard disk pools each get their own. |
| `finder-search` | The installer and health check. Uses only TrueNAS's own API (`midclt`) and Python's standard library. |

Samba's search backend and fs2es-indexer existed before. What this project adds:

- **Precise names and useful order.** Out of the box, `photo.jpg` matched every file with "jpg" in its name, and with
  thousands of matches the folder you wanted was often not among the results.
- **An index that stays right.** Upstream, moves between folders left dead entries, new files kept size 0, large copies
  lost events, and one locked dataset could empty the index. `tests/live_updates_test.py` reproduces each of these.
- **Finder's Kind filter.** Samba's table lacks most kinds that Finder sends, and one unknown kind fails the whole search.
- **A reversible switch** in TrueNAS's SMB service, and a health check that says what is wrong and how to fix it.

## Results

Measured on one TrueNAS 25.10 system with five shares (December 2026, before version 0.1.0): 300 random files per share, searched through Samba.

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
- **Freshness** (measured with an earlier build; one probe per run, two runs): a new file is findable in 3.3–3.4 s, a renamed file in 4.4–4.6 s,
  and a deleted file is gone in 1.1 s.
- **First index:** 1.43 million paths on HDD pools took 29 minutes, with the crawler limited to half a core.
- **Mac:** an exact name returns in 0.5–0.9 s. The first page of a broad search arrives in about 1.5 s.
  A full answer (at most 250 results) takes about 2 s on a quiet system.

## Updating

```sh
cd /mnt/POOL/finder-search && sudo git pull && sudo ./finder-search setup
```

After a TrueNAS update, run `doctor`. Coming from 0.1: tags, contents and creation dates appear after the next full scan.

## Development

`tests/setup_test.py`, `tests/gateway_test.py` and `tests/cutover_test.py` run anywhere. `tests/live_updates_test.py` needs Linux, root and Docker; with `--samba-image` it
also asks a real Samba the questions Finder asks. All of them run on every push. `setup --build` builds the image locally.

Reports from other systems are very welcome: open an issue with your TrueNAS version and the output of `doctor`.

**Never** add Samba's `nfs4acl_xattr` module to read TrueNAS data. It judges TrueNAS's permission format invalid and
tries to delete the permissions.

## Licence

GPL-3.0, the same as fs2es-indexer and Samba's mapping table, which this project builds on.
