# Lab Notebook

Trellis Tools' digital lab notebook.

- **A notebook for everyone.** "Start today" files a page for the day under its year and month.
  Pages can hold pages (the ＋ beside each note adds one), and a page can sit in two places at once.
- **Search.** Titles and everything written in pages and protocols, from the box at the top
  (Ctrl+K). `#label=value` finds labelled pages.
- **A protocol library**, in a Protocols tab of its own, with folders, search and favourites. Your
  starred protocols are listed in the sidebar.
  - A protocol belongs to its author's lab: the lab sees and uses it, other labs do not.
  - Whoever wrote a protocol and their lab's lead can change it, and share it with other
    labs (👥 Share). A share lasts until it is retracted. The other lab can use, copy and export it, not
    change it.
  - The protocols supplied with the notebook are every lab's; a lab admin of any lab can change them.
  - Every version is kept, and a protocol used on a day keeps the version that was used.
- **A guide to start from.** "How to write a protocol (start here)", first in the library, shows
  every kind of table by example. Make a copy of it to start your own.
- **Active tables.** Volumes scale with the number of reactions, cells can hold Excel formulas (`=B*N`,
  `=SUM(F1:F6)`, `=IF(...)`), cells can be picked out and copied, a whole table copied to another page, columns moved, some cells are filled in on the day, and steps and rows can be ticked off. The
  server records who ticked each one and when.
- **From MoClo.** The MoClo Golden Gate protocol is in the library from the start. Assemblies saved
  in the MoClo Library Tool can be put into a page as reaction tables, with each DNA's volume worked
  out from its concentration.
- **Plasmid links.** Type `@` in a page to link a plasmid from the editor's library. Clicking the link
  opens the plasmid in the Sequence Editor.
- **Who sees what.** Your notebook is yours. Lab leads can read their lab's notebooks. An
  administrator of the suite manages accounts, not notebooks: in the notebook they see their own
  work, what is shared with them, and what their role in their own labs opens to them, as anyone
  does. Only the owner changes a notebook, and those its pages are shared with.
  - **Working together on a page.** Share a page (or a day) with people or labs of your chair group
    (👥 Share, on the page): they open it and the pages under it under "Shared with me", change them
    and add pages under them, and can show it under a page of their own too (⋯ › Show also under
    another page), as in Trilium: one page in both notebooks, so a change shows in both. What they add
    stays in your notebook, the history keeps who changed what, and an open page shows others' saves
    within half a minute. Only you share it on or delete the shared page itself. Without chair groups,
    a page is shared within your own lab(s).
  - A lab lead can share a notebook of their lab with another lab or a person (👥 beside it). They can
    then read, search and export it, under "Shared with me", until the share is retracted.
- **Export.** ⤓ Export, on any page, day, protocol or folder, on a whole notebook, or on the
  library, exports it and everything under it.
  - **PDF**, to keep or send: photos where they are; an attached PDF's pages put in where it is
    attached; other files embedded in the PDF (opened from its paperclip). CSV, text and sequence
    files are printed as well. Tables show their worked-out numbers, and ticks who made them.
  - **Word (.docx)**, to edit: photos and an attached PDF's pages as pictures; other files in a zip
    beside the document, linked from it.
- **Gel photos.** ▥ Gel photo… puts in a gel photo: click the wells you loaded, and each gets a
  number on the photo (row by row, top to bottom, each left to right) and a row beside it to name
  its sample.
  - **Virtual digests** come from the Sequence Editor (📓 Add to notebook, under its virtual gel): the
    gel, its wells numbered and named, and a table of the fragments to tick off against the real gel.
- **Figures from the other tools.** 📓 Add to notebook, in the Sequence Editor (maps, cloning products,
  PCRs, designed primers, sequencing reads) and the MoClo Library Tool (parts, plasmids, cassettes), puts a
  picture and what it shows at the end of a day's page, today's unless another is chosen.
- **Numbered photos.** In the markup window, ① Number numbers plants (or anything) in the order you
  click them, with a table beside the photo to say what each is.
- **Mark up photos.** Click a photo to draw on it: pen, highlighter, arrows, boxes, ellipses and
  text. The original is kept as it is; the marked-up picture takes its place in the page, and its
  marks can be changed later.
- **Photos and files.** Attach them to pages and protocols with 📎 Attach…, or paste or drop them into
  text. Photos show in the page, and the backup includes them.
- **History.** Every change is kept with who made it, and any version can be restored.
- **Importing.** Notes from other programs, and protocols from eLabJournal: see below.

## Importing

### Notes from another program

The notebook takes files you exported yourself. It never connects to another program.

1. Export the notes:
   - **Apple Notes:** export as Markdown or HTML, for example with an app such as Exporter, which keeps
     the folders.
   - **Evernote:** File › Export Notes, which gives a `.enex` file for each notebook.
   - **Obsidian, Bear, Joplin and the like:** their Markdown export, or the folder of notes itself.
2. Open the page the notes should go under, and choose **⋯ › ⤒ Import notes here…**
3. Choose **Choose a folder…** for a whole folder, keeping its folders, or **Choose files or a zip…** for
   loose `.md`, `.html`, `.txt` or `.enex` files, or a `.zip`.

Each note becomes a page and each folder a folder. Pictures and attached files are placed where they
were, and tables become the notebook's tables. Everything goes into one new folder, so deleting that
folder undoes an import you don't want. When the import is done, it opens, and a message says how many
pages, folders and files came in and what was skipped.

The menu item appears only on a page you can add to, not on a day, month or year. One upload can be at
most 128 MB. For anything larger, import it in parts.

### Protocols from eLabJournal

1. A lab admin connects the lab to eLabJournal once, in **Lab Stocks** (Connect to eLabJournal). The
   notebook uses the same connection, so there is nothing to set up here.
2. In the protocol library, open any protocol or folder and choose
   **⋯ › ⤒ Import protocols from eLabJournal…**
3. The dialog lists the lab's eLab protocols by category, with a search box. Tick the ones you want, up
   to 150 at a time, and click **Import**.

Each protocol goes into your lab's library under **eLabJournal › its eLab category**.
- **One-off copy:** a protocol is copied as it is now, and is not kept in step with eLab. The notebook
  only reads from eLab and never writes to it.
- **Updating:** a protocol already in the library is marked in the list. Ticking it again updates that
  copy, and its history keeps the earlier version. This needs the right to change that copy; otherwise
  the protocol is skipped.
- **Steps:** a short step becomes an item to tick off, and a longer one a heading with its text and tables.
- **Variables:** eLab's variables show at their first choice, with a table of all of them at the end.
- **Links:** a link to another eLab protocol becomes a link to it here, once that protocol is imported too.
- **Pictures:** these can't be fetched with the lab's connection, so they link to the protocol in eLab.

Any member of a lab can import into its library.

## Add-ons

Programs on people's own computers can add to their notebook once they are connected on the suite's
dashboard (Add-ons). The suite's sign-in service checks the add-on's token and lets it through to
`/notebook/api/addons/…` alone; this app refuses an add-on anywhere else too (`app/main.py`).

| Route | What it does |
| --- | --- |
| `GET /api/addons/hello` | Who the add-on is connected as |
| `GET /api/addons/targets?q=` | Today, and the titles of pages it may add to (titles only) |
| `POST /api/addons/entries` | Form field `entry` (JSON) and its `file` parts: a section at the end of the page |

An entry carries its title, where it goes, a summary, where the full data is kept (`data`: `path`,
`computer`, `dataset`), what made it (`made_with`: `program`, `version`, `command`, `parameters`,
`made_at`) and its files, each with a role: `figure`, `video` (a preview, at most 25 MB), `data`, `code`,
`log` or `other`. `app/addons.py` describes it in full.

## Running it

The notebook runs inside [Trellis Tools](https://github.com/Gardiner-Lab/gardiner-lab-suite),
behind its proxy at `/notebook/`. Sign-in is the suite's: the proxy says who is signed in, and the
notebook reads who leads which lab from the suite's own database (and who is an administrator from
the suite's account directory, which gives no rights in the notebook). It has no accounts of its own. Don't expose it outside the proxy.

| Setting | Default | |
| --- | --- | --- |
| `NOTEBOOK_DATABASE_PATH` | `/notebook/notebook.db` | the notebook's own data |
| `MOCLO_DATABASE_PATH` | `/moclo/moclo.db` | accounts, and MoClo's saved assemblies (read only) |
| `EDITOR_DATABASE_PATH` | `/editor/plasmid_editor.db` | plasmids to link to (read only) |
| `SUITE_DATABASE_PATH` | `/suite/suite.db` | labs and their leads (read only) |
| `STOCKS_DATABASE_PATH` | `/stocks/stocks.db` | Lab Stocks' eLabJournal connection, to import protocols with (read only) |
| `URL_PREFIX` | `/notebook` | where the proxy mounts it |
| `EDITOR_URL` | `/editor` | where plasmid links open |
| `CONVERTER_URL` | none | the suite's file converter (Gotenberg), to open Word, PowerPoint and Excel files in the browser as PDFs; unset, they download |

## Development

    pip install -r requirements.txt
    pytest -q
    node tests/js/sheet.test.js

## Trilium

The notebook's design follows [Trilium Notes](https://github.com/TriliumNext/Trilium) (TriliumNext):
- notes kept apart from their places in the tree;
- labels and relations;
- revisions;
- journal-style day notes;
- links between notes.

It is a separate program with its own code; see [NOTICE](NOTICE).

## Licence

GNU Affero General Public License v3.0, as Trilium's. See [LICENSE](LICENSE).
