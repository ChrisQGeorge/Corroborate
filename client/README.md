# Corroborate (local client)

Corroborate is a small program for connecting documents and recording **why** they are connected.
It runs on your own computer and you use it in your web browser.

- A **document** is a pointer to an original source: title, web address, source number, publisher,
  date, notes. The source file itself is never stored. The one thing the app can download is a
  cited DOJ file, to take its hash, and only if you allow it (see [DOJ files](#doj-files)).
- An **inquiry** is one main question, with **exhibits** (A, B, C ...: a document or another inquiry,
  and the exact part of it), a numbered list of smaller **questions and answers**, and a
  **conclusion**.
- A question with no answer is an **open gap**. An inquiry with a gap is a **hypothesis**, and
  everything that cites it says so.
- A **collection** is the folder where all of this is kept, as small text files.

## Install it once, then update inside the app

With [uv](#getting-uv) installed, run this once in a terminal (PowerShell on Windows). No git is
needed:

```
uv tool install "https://github.com/ChrisQGeorge/Corroborate/archive/refs/heads/public-ai-assisted.zip#subdirectory=client"
```

Then start the app with `corroborate`. If that is not found, run `uv tool update-shell` and open a
new terminal.

**Updating:** open **Update** in the menu, press **Check for updates**, then **Update and restart**.
Only published releases are offered, never one older than what you have. What you trust is GitHub
and whoever can publish to this repository: releases are not separately signed.

**Alpha versions:** tick **Get alpha version** before checking, and the same buttons install the
newest work in progress, from the branch `client-alpha-build`. It is not a release and may be
broken. Before installing one, the app copies your collection to a new folder beside it and tells
you where. To go back, untick the box, check, and update: you get the newest release, even if its
version number is lower. The first alpha with this button has to be installed by command: the one
above with `client-alpha-build` in place of `public-ai-assisted`, plus `--force`. Until you update it
with the button, the app treats that copy like a release.

The app contacts GitHub only when you press **Check for updates** or **Update and restart**, and uv
then gets the dependencies from PyPI, checked against `uv.lock`.

Each version is installed beside the others in `.corroborate/app` in your home folder, so a failed
update leaves the old one working. Updating does not change your collection or settings. `uv tool
list` keeps showing the version you installed first.

**Uninstalling:** `uv tool uninstall corroborate`, then delete `.corroborate/app`. Do not delete all
of `.corroborate`: your signing key is there.

## Run it

Other ways to run it cannot update themselves. Three things are needed:
[uv](https://docs.astral.sh/uv/) (it fetches Python if necessary),
[git](https://git-scm.com/downloads), and an internet connection for the first start. Then, in a
terminal (PowerShell on Windows):

```
uvx --from "git+https://github.com/ChrisQGeorge/Corroborate@public-ai-assisted#subdirectory=client" corroborate
```

Your browser opens on the app. Keep the terminal open while using it, and press Ctrl+C there to
stop. To look at a finished example first, add `--sample` to the end of the command.

This quick command does **not** check file hashes. See [Installing](#installing) for the way that
does.

### Getting uv

Open a new terminal afterwards so that the `uv` and `uvx` commands are found.

| System | Command |
|---|---|
| Windows (PowerShell) | `powershell -ExecutionPolicy ByPass -c "irm https://astral.sh/uv/install.ps1 \| iex"` |
| macOS | `curl -LsSf https://astral.sh/uv/install.sh \| sh` (or `brew install uv`) |
| Linux | `curl -LsSf https://astral.sh/uv/install.sh \| sh` |

These are the commands from uv's own
[installation page](https://docs.astral.sh/uv/getting-started/installation/), which lists other ways.
The first two run a script from the internet; read that page first if that concerns you.

## Installing

| Way | Are downloads checked against recorded hashes? |
|---|---|
| Checked install (below) | **Yes**, for the app's dependencies, using `uv.lock` |
| `uv tool install` above | The first install: no. Every update made inside the app: yes |
| The `uvx` command above | No. `uv.lock` is ignored and indirect dependencies are not pinned |
| Normal install with `pip` | No |

**Checked install:**

```
git clone --branch public-ai-assisted https://github.com/ChrisQGeorge/Corroborate
cd Corroborate/client
uv sync --locked
uv run --locked corroborate
```

The build tool that packages the app is pinned to one version but is not covered by `uv.lock`.

**Normal install** (needs Python 3.11 or newer), from the cloned `Corroborate` folder:

```
python -m venv .venv
.venv/bin/pip install ./client
.venv/bin/corroborate
```

On Windows write `.venv\Scripts\pip` and `.venv\Scripts\corroborate`.

## Options

| Option | Meaning |
|---|---|
| `--collection FOLDER` | Use this folder. It is created if missing. |
| `--sample` | Open the example. |
| `--port N` | Use port N (1024 to 65535). The default is 8765, or any free one if that is taken. |
| `--no-browser` | Only print the address. |

## Where your work is

In the folder `corroborate-collection` in your home folder (on Windows,
`C:\Users\<you>\corroborate-collection`). The example goes to `corroborate-sample`. The terminal
prints the folder at every start. To back it up or move it, copy the folder. The files can be edited
by hand; [FORMAT.md](FORMAT.md) describes them.

## A first inquiry

1. **Documents** (top menu): fill in a title and press **Add document**. Only the title is required.
2. **Inquiries**: type your main question and press **Start inquiry**. The editor opens.
3. Under **Add an exhibit**, choose a document, describe the exact part (page, region, sentence) and
   press **Add exhibit**.
4. Under **Add a line**, write a question, its answer, and tick the exhibits it uses. Leave the
   answer empty if you do not know it yet: that is an open gap.
5. Write a **Conclusion**, and if known when and where it happened, then press **Save**.
   The editor is one page, and **every button on it saves the whole page**. A link leaves the page
   without saving.

Then:

- **Cite one inquiry from another:** when adding an exhibit, choose an inquiry. It stands for that
  inquiry's conclusion. Inquiries cannot cite each other in a circle.
- **Read the label** beside an inquiry. *Complete* means it has a conclusion, no gaps and nothing
  wrong underneath. It does not mean true. The other labels, the most serious first:
  *withdrawn*; *basis withdrawn* (something it cites was withdrawn); *basis missing* (something it
  cites is not in the collection); *circular* (files edited by hand cite each other in a circle);
  *hypothesis* (it has a gap); *rests on hypothesis* (something it cites has one); *unfinished* (it,
  or something it cites, has no conclusion or uses an exhibit that does not exist).
- **Withdraw** an inquiry at the bottom of its editor. Nothing is deleted, and it can be restored.
- **Delete** a mistake or a test: a document from its page, an inquiry at the bottom of its editor.
  This removes the file for good. A record that an inquiry cites cannot be deleted. Every delete
  button has to be opened first, then confirmed.
- **Timeline** lists every inquiry that has a date.
- **Check a file:** on a document, choose your copy of the source, or type its SHA-256, and save.
  The app keeps only the hash. Later, **Check file** says whether a copy matches. A difference means
  only that this is not the same file that was cited. A file over 20 MB is not accepted: take its
  SHA-256 with another tool and type it in. A recorded hash is only replaced by a different file if
  **Replace the recorded hash** is ticked.

The editor also shows this rule: do not try to identify a redacted person, who may be a victim.
Being named in a document is not evidence of wrongdoing.

**If a save is refused,** the page says why and nothing is written. Use the browser's Back button to
return to what you typed. If it says the page is out of date (the app was restarted, or the record
changed in another tab or on disk), copy what you typed, then reload.

## DOJ files

A source ID such as `EFTA00000333` (EFTA and 8 digits) is a US Department of Justice file number.
Saving a document with one fills in its web address if that box is empty. An address already there
is never changed, so after correcting a number, empty the box and save. This uses a table in the
app, not the network. A file is named by its first page, so the number of a later page
has no file of its own and its address will not work.

**Getting the hash.** When a cited DOJ document has no hash, the app can get the file from
`www.justice.gov`, keep its SHA-256 and discard the file. It asks you once, before the first time:

- DOJ sees your IP address and which file you asked for.
- The request answers DOJ's age check as "yes, 18 or over" for you.

If you say yes, it happens when you save such a document or a new exhibit that cites one, or press
**Get the SHA-256 from justice.gov** on its page. It never happens when the app starts, loads files
or imports a zip. One request is made at a time, at least 10 seconds apart (also across two running
copies and after a restart), over https, without
following redirects or using a proxy. Reload the page to see the result. A recorded hash is never
replaced. Change your answer under **DOJ setting**; it is kept in `.corroborate-settings.toml` in
your home folder, not in the collection. Two small files beside it, ending `.lock` and
`.last-request`, keep requests apart.

**What has been confirmed.** On 2026-12-29 one file in each set below except 11 was found on justice.gov.
That shows the file's number is in that set. It does **not** show where any set begins or ends: the
ranges are unconfirmed, so an address near the edge of a set may be wrong.

| Data set | Range used (unconfirmed) | Confirmed against justice.gov |
|---|---|---|
| 1 | 1 to 3158 | 333 |
| 2 | 3159 to 3857 | 3159 |
| 3 | 3858 to 5586 | 3858 |
| 4 | 5705 to 8320 | 5705 |
| 5 | 8409 to 8528 | 8409 |
| 6 | 8529 to 8998 | 8529 |
| 7 | 9016 to 9664 | 9016 |
| 8 | 9676 to 39023 | 9676 |
| 9 | 39025 to 1262781 | 254398 |
| 10 | 1262782 to 2205654 | 1262782 |
| 11 | 2205655 to 2730264 | **Nothing.** 2205655 was not found (404) |
| 12 | 2730265 to 2858497 | 2730265 |

A number outside these ranges gets no address.

## Sharing and importing

- **One inquiry:** open it and choose **Download export.md** (readable text) or **Download
  export.zip** (that inquiry and everything it rests on).
- **Everything:** **Export all** in the menu.
- **To import a zip:** choose **Import**, pick the file and press **Show what would change**. New
  records are added. For records you already have that differ, you see the differences, and your copy
  stays unless you tick **Replace my copy**. Then press **Import**. "Newer" and "older" are only a
  hint. An empty collection also takes the zip's title, licence and note; otherwise yours stay.
- **To review someone's inquiry:** import it, add comments or unanswered questions, and send back its
  `export.zip`. The author may answer, keep or delete each gap.

A zip holds your notes as written. Read what you send. Do not commit a collection you mean to keep
private to a public repository.

## A read-only website

One command turns a collection into a folder of plain web pages that any web server can host:
inquiries, documents, the timeline, the same labels as the app, and a zip of the collection to
download.

```
corroborate site --collection FOLDER --out SITE
```

Run it the same way as the app (for example `uv run --locked corroborate site ...`).

The site holds **only published inquiries** ([below](#signatures-and-approvals)) and the documents
they cite. `--preview` shows everything instead, reviewed or not, with a warning on every page: it may
accuse someone or name a victim, so **do not publish a preview**.

`site` and `check` read the trust list from `~/.corroborate/trust.toml`, or from `--trust FILE`. A
preview made with a trust list also says why each inquiry would be left out.

`SITE` must be a new or empty folder, or one an earlier run made. A later run replaces the files it
wrote and leaves any other file alone. The files are replaced one at a time, so a visitor during a
run can see a mix of old and new. **If a run fails, the old site may still be there**: take it down
yourself if you were removing something.

The pages have no scripts, forms or cookies and load nothing from other sites, and each one carries a
Content-Security-Policy. Two protections can only come from your web server, so set these headers:

```
Content-Security-Policy: frame-ancestors 'none'
X-Content-Type-Options: nosniff
```

## Signatures and approvals

People have no accounts, names or email here. **A person is a key.** Signatures are Ed25519, made with
the [`cryptography`](https://cryptography.io) library, and are small text files in the collection
(`signatures/`; see [FORMAT.md](FORMAT.md)). They travel with every export and import.

**Once, make your key:**

```
corroborate keygen
```

It asks for a passphrase (8 characters or more), writes the encrypted private key to
`~/.corroborate/key.pem` (or `--key FILE`, which `sign` takes too) and prints your public key. Give the public key to whoever runs a site. Never
give anyone the private key or the passphrase. Neither can be recovered.

**The people who run a site** keep their own list of who may approve, `~/.corroborate/trust.toml`,
outside every collection:

```
format = 1
title = "Name of this site"
licence = "CC0-1.0"

[[key]]
public = "PASTE 64 CHARACTERS HERE"
label = "a private note, never published"
```

**Then**, with signing done in the app (open the inquiry, choose **Reviews and signatures**) or in a
terminal:

1. The author runs `corroborate sign submit INQUIRY_ID --collection FOLDER`, then exports the zip from
   the app and sends it. The id is in the page's address (`inq-...`).
2. A reviewer imports it, reads it and its sources, runs `corroborate sign approve ...` or
   `corroborate sign send-back ...`, then exports and returns it. To add gap lines, **sign the
   send-back first**, then add them.
3. The site runner imports the returned zips and runs `corroborate site`.

`corroborate check --collection FOLDER` says what would be published and why not (exit code 0: all of
it, 1: not all, 2: could not check).

**An inquiry is published when all of this is true:**

- two different keys on the trust list approved the same submission of it, and neither of them ever
  submitted it;
- no key on the trust list sent back this content (saving it again with nothing changed does not
  get past a send-back);
- every inquiry it cites, at any depth, is published too;
- none of its signature files is damaged or unexpected.

An approval covers the exact bytes of the inquiry **and of everything it cites**. Changing any of
them, even only saving again, voids it. Removing a key from the trust list removes its
approvals and its send-backs at the next run of `corroborate site`. A file edited by hand must be
saved once in the app before it can be signed.

### What is not protected

- **One person can make several keys**, and so approve their own work. Only the care of whoever writes
  the trust list guards against that.
- **Nothing shows who wrote a text.** If the real author's submission is left out, the author can
  approve somebody else's copy of it.
- **There is no clock.** Putting an old approved version back makes its approvals count again. A
  send-back that never reaches a site cannot block anything there.
- Any change, including **withdrawing**, takes the inquiry and everything citing it off the site until
  it is approved again. The site cannot say "withdrawn" until that version has two approvals.
- One trusted reviewer can block any inquiry.
- Anyone can submit a copy of your inquiry. Approvers then have to choose a submission
  (`--submission`), and approvals split between two do not add up.
- A changed version, however small the change, needs new approvals but is free of earlier send-backs.
- The download does not carry send-backs, so a site built from it by someone else does not see them.
- Approval means two people looked. It does not mean the inquiry is true.
- A copy of your key file can be attacked by guessing the passphrase (about half a second a
  guess on one processor core, faster on special hardware), so choose a long one. Software
  on your computer that can read what you type can take both. Windows does not apply the private file
  permissions, and Windows has not been tested for this.
- A web page cannot forbid being framed by itself: set the header above on your web server.

## What it does not do

- No accounts, and no server that receives anything. Nothing is shared unless you send a file or put a
  website made from it online.
- It does not check that anything is **true**. It checks form: exhibits that are used but missing,
  unused, or pointing at something not in the collection; no conclusion, here or in a cited inquiry;
  comments on a deleted line; open gaps; circles.
- It does not store source documents.
- It sends nothing over the network except the update check and download described under
  [Install it once](#install-it-once-then-update-inside-the-app), and the request to
  `www.justice.gov` described under
  [DOJ files](#doj-files), and only after you allow it. It listens only on your own computer. Other
  programs on the same computer can still read and change your collection.

## Development

```
cd client
uv run --locked pytest
```

## Licences

- **The app:** [0BSD](LICENSE).
- **The collection data that comes with it** (the example) and data contributed to the project:
  [CC0 1.0](https://creativecommons.org/publicdomain/zero/1.0/).

Anyone may use, change and redistribute both, commercially or not, with or without attribution.
Contributions to the project are given under the same terms. Your own collections are yours; to share
one on the same terms, set `licence = "CC0-1.0"` in its `collection.toml`.

The libraries the app uses keep their own licences:

| Licence | Libraries |
|---|---|
| MIT | annotated-doc, annotated-types, fastapi, h11, pydantic, pydantic-core, tomli-w, typing-inspection, anyio |
| BSD-3-Clause | click, idna, Jinja2, MarkupSafe, pycparser, starlette, uvicorn, colorama (Windows only) |
| Apache-2.0 | bcrypt, opentelemetry-api, python-multipart |
| Apache-2.0 or BSD-3-Clause | cryptography |
| MIT-0 | cffi |
| PSF-2.0 | typing-extensions |
