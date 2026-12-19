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
- **RSpace.** Your notebook and your own RSpace account kept in step, both ways: see below.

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

An entry can carry `citations` instead of, or beside, files (the Zotero plugin sends them): each
`{"html": <the reference as formatted>, "csl": <CSL-JSON>, "url": <DOI or web link>, "note": <HTML>}`.
They are listed in order, the printed link becomes a link, notes become a quote, and their CSL-JSON is
attached as `references-<author>-<year>.json`. At most 50 in one entry.

The **Cite** button in the formatting bar cites papers while writing, as Word's Zotero button does. The page
asks Zotero on the person's own computer, through the Trellis plugin (0.2.0 or later, on Zotero's web server at
`http://127.0.0.1:23119/trellis/…`, which answers only the suite the plugin is connected to); nothing goes
through this app but what is cited. A citation is `<span class="cite" data-cite="1-ABCD2345 …">(Smith et al.
2024)</span>`, and the page keeps a section of source kind `references` at its foot (`App.keepReferences`):
each paper once, in the order first cited. Safari does not let a secure page reach 127.0.0.1, and says so.

## RSpace

Someone who also writes in [RSpace](https://www.researchspace.com/) (ResearchSpace's electronic lab
notebook) can keep their notebook here and their RSpace account in step, in both directions. It is
written from RSpace's published API description and source, and was run end to end against a local
RSpace 2.29.1 (`tests/test_rspace_live.py`). It has not been run against a hosted RSpace, with its rate
limits switched on, or by people using it day to day.

### Connecting

1. Click **RSpace sync…** on the left, under **Today** (or **⋯ › RSpace sync…** on any page of yours).
2. In RSpace, open **My RSpace › My Profile** and, under **Manage API Key**, generate a key. Paste it into
   the dialog with the address of your RSpace, and click **Check the key**.
3. Choose what is synced, and click **Connect and start syncing**.

The connection is yours alone. It is kept by **Lab Stocks**, in the same place as the one for your stocks
and seeds, so connecting once serves all three. A notebook is one person's and an RSpace key is one
person's, so a notebook is only ever synced through its owner's own connection: never a lab's, and never
one set for the whole suite. The key is only sent over https, to the hosts the suite allows
(`RSPACE_HOSTS`).

### What is synced

| | Default | Or |
| --- | --- | --- |
| Notebook to RSpace | your whole notebook | only the pages you choose, each with the pages under it; or nothing |
| RSpace to notebook | your whole Workspace | only the folders and notebooks you choose; or nothing |

- A **page** becomes a **document** in RSpace, in folders that follow the notebook's tree (year, month,
  day, page), all under one folder called **Trellis**. Years, months and empty pages become folders only.
  Its photos and files go to your RSpace Gallery and are shown in the document.
- A **document** becomes a **page**, in folder pages that follow RSpace's folders and notebooks, all under
  one page called **RSpace** in your notebook, with its pictures and files attached. A new page you add
  under one of those is made in that RSpace folder.
- Only your own: pages others share with you are not sent to your RSpace, and documents of others that
  RSpace shows you (shared with you, or your group's if you are its PI) do not come in. The protocol
  library is the lab's and stays out, but a protocol used on a page goes along as part of that page.
- Nothing is made twice. A page and its document are tied by their ids, so a second run updates in place.
  And nothing that is on both sides already becomes two: see below.

### Nothing here twice

A lab moving from eLabJournal to RSpace has much in RSpace that is in Trellis already: a page written
here, a protocol imported from eLab. Everything in RSpace still comes in by default, but before a
document gets a page it is looked for among your own pages that have no document yet.

| The document | What happens |
| --- | --- |
| names its page (the line "Trellis page: …" that Trellis writes, with the page's address), or has the same title and the same words as exactly one page | It is **linked** to that page. No copy is made and nothing is changed on either side; from then on the two are kept in step. |
| has the title of exactly one of your pages, or of a library protocol you can edit (one imported from eLab, say), but other words | It is **held**: not brought in, not linked. RSpace sync… lists it as "may already be here", naming the page. **Same page — link them** ties them, as a conflict to decide (Keep Trellis's / Keep RSpace's), so nothing is written over on its own. **Different — bring it in** gives it a page of its own. |
| fits several pages, or several documents fit one page | Held the same way; you pick which page, or bring it in. |
| has the title of a page written here that already has its document (Trellis sent it earlier, and the same note then reached RSpace another way, from eLab say) | The same words: it is that note, in RSpace twice. It is **left in RSpace only**, and counted ("already here, left in RSpace only"). Other words: **held**, naming the page as "already linked to another document", to say **It is the same — leave it in RSpace only** or **Different — bring it in**. A page has one document, so it is never linked to a second. |

Titles are compared with capitals and spacing aside, words with formatting aside. Linking comes before
bringing in within a round. A page a held document may be is not sent to RSpace as a new document while
it waits, nor is a page with the title of a document not yet looked at. A deleted page or a deleted
document is never one of the two, and a page has one document. A page that itself came in from RSpace
does not hold back another document of its title: two documents of one title that are both RSpace's are
two documents there, and so two pages here. A held document whose page is deleted
since is brought in. The protocol library is not kept in step with anyone's RSpace, so for a protocol
"the same" only leaves the document out, for good. With "RSpace to notebook: nothing" no document comes
in, so none is looked for; a page here that is also in RSpace is then sent as a second document there.

A round runs every two minutes (`RSPACE_INTERVAL`), about twenty seconds after you save, and when you
click **Sync now**. RSpace allows each key 15 requests in 15 seconds, 1,000 an hour and 5,000 a day where
its limits are on, shared with Lab Stocks and the Seed Bank, so the notebook keeps three seconds between
requests and to 350 an hour and 1,600 a day (`RSPACE_HOURLY`, `RSPACE_DAILY`). What you are waiting for in
a dialog (your folders, the two sides of a conflict) goes ahead of a round, within the same five requests
in fifteen seconds and the same hour and day. The first sync of a whole
notebook therefore takes hours: it stops when the hour's allowance is used and carries on by itself, and
the dialog says how many pages are still to go. A page costs one request, and one more for each new photo
or file on it.

### Which way a change goes

Each round compares the page and the document with what they were when last in step.

| What happened | What the sync does |
| --- | --- |
| Only the page changed | The document gets a new version. |
| Only the document changed | The page gets a new version; its History says **From RSpace**. |
| Both changed | A **conflict**. Neither is touched. The page shows the two side by side, what differs marked, with who changed each last and when, and you choose **Keep Trellis's** or **Keep RSpace's**; the other version stays in that side's own history. |
| The page was deleted | Its document **stays** in RSpace and is no longer kept in step. RSpace sync… then lists it, to keep there or to delete there too. A document deleted from here can only be brought back from inside RSpace (its Deleted items), which is why it is never done without you saying so. A page brought back from Deleted here before you chose is in step again. |
| The document was deleted | Nothing is deleted here. The page is **held** and no longer sent; you choose to send it again as a new document, or to delete it yourself. Brought back in RSpace, it is in step again. |
| The document was signed in RSpace | It is locked there. The page shows "signed there"; a later change here is held, not sent. |
| RSpace refuses, or cannot be reached | Shown on the page as **failed**, with the reason, and tried again next round. A refused key stops your rounds until you connect again. |

Every synced page shows a badge with how it stands (in step, waiting, conflict, held, failed), which opens
its document in RSpace.

### What each side cannot hold

A page here can hold more than an RSpace document, and the other way round. The rule, in both directions:
**what one side cannot hold is written out to it, but never written over from it without you saying so.**

- **A plain page** (text, headings, lists, plain tables, pictures, files) is fully two-way. So is every
  page that came from RSpace.
- **A page with Trellis-only content** is sent to RSpace as it reads: active tables with their numbers
  worked out, units and formulas shown; steps and checkboxes with who ticked them and when; protocols
  with their version; @-links as links back to the plasmid, stock, seed or page in Trellis; a numbered
  photo as the photo with its numbers and its table of lanes. Its document says at the top that it is
  kept in Trellis. A change made to that document in RSpace is not taken over: it is a conflict, with the
  reason, for you to decide. Choosing Keep RSpace's then flattens the page to text and plain tables (the
  page as it was stays in its History).
- **A document with RSpace-only content** (a form with several fields, a sketch, a chemical structure,
  an equation, a comment, an annotated image, audio or video, a link to another RSpace document) comes
  in with a line in its place that links to the document; a form's fields become headed sections. A
  change you make to that page here is a conflict rather than being sent, so the sketch is not written
  over. A form with several fields cannot be written from here at all.

What is lost or approximate: a table's chart is not sent (a line says there is one); boxes of text may be
joined into one when a change comes back from RSpace; a picture linked from elsewhere on the web becomes a
link; a page shown in two places is one document, in its first place; moving or renaming a page's parent
does not move its document; labels and RSpace tags are not mapped to each other, and tags set in RSpace
are left as they are; times in a document are in the time zone of the browser you last opened the dialog in.
Everything coming from RSpace goes through the same cleaning as an import: no scripts, no handlers, no
pictures loaded from elsewhere.

### Stopping

**Stop syncing my notebook** in the dialog ends the rounds and leaves every page and document as it is,
on both sides. **Stop syncing this page**, on a page in conflict or failed, does the same for one page.

### Testing against an RSpace of your own

`RSPACE_HOSTS` normally only admits https addresses. Plain http is accepted for this machine itself
(`localhost`, `127.0.0.1`, `::1`) and only when `RSPACE_HOSTS` names that host, so a local RSpace can be
tested against; leave it out in production. The end-to-end test is skipped unless it is given a server:

```
RSPACE_LIVE_URL=http://localhost:8099 RSPACE_LIVE_KEY=<an API key> pytest tests/test_rspace_live.py
```

It works inside one folder, `NBTEST`, of that account and deletes what it made (the files it uploads
stay in the account's Gallery, which the API cannot delete from). `RSPACE_LIVE_OTHER_KEY` (the key of
that person's PI) adds the check that someone else's documents are never taken, and `RSPACE_LIVE_USER`
with `RSPACE_LIVE_PASSWORD` the checks that need RSpace's web pages: a signed document, and one brought
back from Deleted items.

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
| `STOCKS_DATABASE_PATH` | `/stocks/stocks.db` | Lab Stocks' eLabJournal connection, to import protocols with, and people's RSpace connections (read only) |
| `RSPACE_HOSTS` | `researchspace.com` | hosts (with their subdomains) an RSpace connection may point at, comma-separated; https only, except this machine itself when listed |
| `RSPACE_INTERVAL` | `120` | seconds between rounds of the RSpace sync |
| `RSPACE_HOURLY`, `RSPACE_DAILY` | `350`, `1600` | requests the notebook makes with one person's RSpace key in an hour and a day |
| `RSPACE_SYNC` | `1` | `0` turns the rounds off (Sync now still works) |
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
