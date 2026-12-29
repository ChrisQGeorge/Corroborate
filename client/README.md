# Corroborate (local client)

Corroborate is a small program for connecting documents and recording **why** they are connected.
It runs on your own computer and you use it in your web browser.

- A **document** is a pointer to an original source: title, web address, source number, publisher,
  date, notes. The source file itself is never stored or downloaded.
- An **inquiry** is one main question, with **exhibits** (A, B, C ...: a document or another inquiry,
  and the exact part of it), a numbered list of smaller **questions and answers**, and a
  **conclusion**.
- A question with no answer is an **open gap**. An inquiry with a gap is a **hypothesis**, and
  everything that cites it says so.
- A **collection** is the folder where all of this is kept, as small text files.

## Run it

Three things are needed: [uv](https://docs.astral.sh/uv/) (it fetches Python if necessary),
[git](https://git-scm.com/downloads), and an internet connection for the first start. Then, in a
terminal (PowerShell on Windows):

```
uvx --from "git+https://github.com/ChrisQGeorge/Corroborate@client-ai-assisted#subdirectory=client" corroborate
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
| The `uvx` command above | No. `uv.lock` is ignored and indirect dependencies are not pinned |
| Normal install with `pip` | No |

**Checked install:**

```
git clone --branch client-ai-assisted https://github.com/ChrisQGeorge/Corroborate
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
5. Write a **Conclusion**, and if known when and where it happened, then press **Save inquiry**.
   **Each button saves only its own box**, so save one box before typing in another.

Then:

- **Cite one inquiry from another:** when adding an exhibit, choose an inquiry. It stands for that
  inquiry's conclusion. Inquiries cannot cite each other in a circle.
- **Read the label** beside an inquiry: *complete*, *hypothesis* (it has a gap), *rests on
  hypothesis* (something it cites has one), *withdrawn*, *basis withdrawn* (something it cites was
  withdrawn) or *basis missing* (something it cites is not in the collection). *Complete* means
  no gaps and nothing wrong underneath. It does not mean true.
- **Withdraw** an inquiry at the bottom of its editor. Nothing is deleted, and it can be restored.
- **Timeline** lists every inquiry that has a date.
- **Check a file:** on a document, choose your copy of the source, or type its SHA-256, and save.
  The app keeps only the hash. Later, **Check file** says whether a copy matches. A difference means
  only that this is not the same file that was cited.

The editor also shows this rule: do not try to identify a redacted person, who may be a victim.
Being named in a document is not evidence of wrongdoing.

## Sharing and importing

- **One inquiry:** open it and choose **Download export.md** (readable text) or **Download
  export.zip** (that inquiry and everything it rests on).
- **Everything:** **Export all** in the menu.
- **To import a zip:** choose **Import**, pick the file and press **Show what would change**. New
  records are added. For records you already have that differ, you see the differences, and your copy
  stays unless you tick **Replace my copy**. Then press **Import**. "Newer" and "older" are only a
  hint.
- **To review someone's inquiry:** import it, add comments or unanswered questions, and send back its
  `export.zip`. The author may answer, keep or delete each gap.

A zip holds your notes as written. Read what you send.

## What it does not do

- No accounts, approvals, signatures or server. Nothing is shared unless you send a file.
- It does not check that anything is **true**. It checks form: missing exhibits, unused exhibits, no
  conclusion, open gaps, circles.
- It does not store, fetch or download source documents.
- It does not send anything over the network. It listens only on your own computer. Other programs on
  the same computer can still read your collection.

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
| BSD-3-Clause | click, idna, Jinja2, MarkupSafe, starlette, uvicorn, colorama (Windows only) |
| Apache-2.0 | opentelemetry-api, python-multipart |
| PSF-2.0 | typing-extensions |
