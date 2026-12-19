# Changelog

The format follows [Keep a Changelog](https://keepachangelog.com/en/1.1.0/),
and the project uses [semantic versioning](https://semver.org/).

## [Unreleased]
### Added
- **Cite button**: in the formatting bar, as Word's Zotero button. It searches the Zotero library on the
  person's computer (the Trellis plugin 0.2.0, on Zotero's own web server at 127.0.0.1:23119), puts
  "(Smith et al. 2024)" at the cursor (`span.cite` with `data-cite`, kept by the server, also in steps), and
  keeps a **References** box at the foot of the page: each paper once, in the order first cited, in the
  person's Zotero style, read only, gone with the last citation. A citation is one piece in the text; clicked,
  it lights up its references. Safari, which lets no secure page reach the computer, says so.
- **Citations in add-on entries** (the Zotero plugin sends them): `citations`, each a reference as the
  person's reference manager formats it, its CSL-JSON, a link and their notes. They are listed in the entry,
  the printed DOI becomes a link, notes become a quote, and the CSL-JSON is kept beside them as
  `references.json`. An entry's "How this was made" page is no longer offered as a place for another entry.
### Added
- **Add-ons add to the notebook**: a program on someone's own computer, connected to their account on the
  suite's dashboard (Add-ons), can put an entry at the end of a day or one of their pages
  (`POST /api/addons/entries`, app/addons.py). The first is the Trellis Cam desktop app. An entry is a section
  headed *From Trellis Cam (add-on)* with its figures, its video preview, where the full data is kept (the
  path and the computer it is on: the data stays there), its data files, and a *How this was made* page
  under it with the program, the command, the settings and the code, so the figure can be made again. The
  day's history says what came from which add-on. An add-on reaches only `/api/addons/…`: it can list the
  titles of pages it may add to (`/api/addons/targets`) and add, never read a page. Video previews are held
  to 25 MB (`ADDON_MAX_VIDEO_MB`).
- **Videos play in the page**: an MP4 or WebM attached to a page plays where it sits in the text, and is
  served in parts (Range requests), as Safari needs. In a PDF or Word export it is listed with the page's files.
- **RSpace sync**: a notebook and its owner's own RSpace account kept in step, both ways (⋯ › RSpace sync…).
  Pages become documents in folders like the notebook's, under one folder "Trellis"; documents become pages
  in folders like RSpace's, under one page "RSpace"; photos and files go to and from RSpace's Gallery. A
  change on one side is a new version on the other; a change on both is a conflict the page shows, to keep
  Trellis's or RSpace's. A page with active tables, ticked steps, protocols or links to plasmids and stocks
  is written to RSpace with its numbers worked out, and a change made to it there is never taken over on
  its own; likewise an RSpace form, sketch or chemical structure is never written over from here. Nothing
  is deleted on either side on the other's say-so: a document deleted in RSpace holds its page, and a page
  deleted here leaves its document until its owner chooses (RSpace's API cannot bring a document back). A
  signed document is never written to. The connection is the person's own, made through Lab Stocks (which
  needs the version that keeps RSpace connections); a lab's connection is never used for a notebook. Run
  end to end against a local RSpace 2.29.1 (`tests/test_rspace_live.py`), not yet against a hosted one.
  New settings: `RSPACE_HOSTS`, `RSPACE_INTERVAL`, `RSPACE_HOURLY`, `RSPACE_DAILY`, `RSPACE_SYNC`. See the
  README, under RSpace.
- **RSpace sync, nothing here twice.** A lab moving from eLabJournal to RSpace has much in RSpace that is in
  Trellis already. Everything in RSpace still comes in, but a document that is a page already here (it names
  its page in its "Trellis page: …" line, or has the same title and the same words, capitals, spacing and
  formatting aside) is linked to that page instead of copied, with nothing changed on either side. One that
  only may be (the title of exactly one of your pages, or of a library protocol you can edit, such as one
  imported from eLab, but other words; or several pages or documents that fit) is held: listed in RSpace
  sync… as "may already be here", naming the page, to say **Same page — link them** (a conflict then decides
  whose text is kept; nothing is written over on its own) or **Different — bring it in**. Linking comes before
  bringing in within a round; a page a held document may be is not sent to RSpace as a second document
  meanwhile; a deleted page or document is never one of the two. What is held and decided is kept in a new
  table, `rspace_held`. A library protocol is never linked (the library is not kept in step): saying it is
  the same leaves the document out. A document with the title of a page written here that already has its
  document (sent earlier; the same note then reached RSpace again, from eLab say) is not brought in by itself
  either: with the same words it is left in RSpace only and counted, with other words it is held, to say "It
  is the same — leave it in RSpace only" or "Different — bring it in". A page that came in from RSpace does
  not hold back another RSpace document of its title. Before this, such a document became a second page under "RSpace" and
  the page a second document under "Trellis".
- **RSpace sync** is reached from the left-hand side (under Today) and from an empty notebook, not only from
  a page's ⋯ menu.
- A conflict shows the page and its document side by side, what differs marked, with who changed each last
  and when, above **Keep Trellis's** / **Keep RSpace's**.
- The RSpace sync dialog says what it is doing (checking the key, saving, then how far the round is: documents
  checked, linked, brought in, pages sent), with its buttons quiet meanwhile and errors left where they
  happened; the conflict and "may already be here" buttons answer at once too. The status counts what was
  linked to pages already here, brought in, and is waiting for you to say.
- What a person is waiting for (their folders, the two sides of a conflict) no longer queues behind a round's
  three seconds between requests; no more than five requests are made in any fifteen seconds, as before, and
  it counts toward the same hourly and daily allowance.

### Fixed
- RSpace's answer to a refused request is said in a plain sentence (its `errors`, else its `message`), on the
  badge, the page, and in the dialog: never its JSON.
- The RSpace sync and eLabJournal dialogs' buttons, waits and errors are styled like the rest of the notebook
  (`btn-group`, `spin` and `alert-error` had no styles).

## [0.53.0] - 2026-12-15
### Fixed
- **A relation to a protocol puts the protocol on the page**: adding a `~usesProtocol` (or any other) relation
  to a protocol under + label now also places a copy of the protocol on the page, with its steps and tables to
  fill in and its waste disposal joined to the page's, as Add: Protocol… does. Before, only the relation was
  added. A protocol already on the page is not copied a second time. Naming the relation usesProtocol offers the protocol library to choose from, favourites first.
- **Adding to a protocol on a page**: Add something below this block, beside a box inside a protocol (or a task,
  or a MoClo reaction) on a page, puts the new text, table, steps or photo inside it, just below that box. Before,
  it went into the page outside the protocol, at the wrong place, and the protocol box showed the whole page until
  it was opened again. Attach…, Seed…, Stock… and Plasmid… used from there now add a box of their own where you
  chose, instead of joining the last text of the page.

## [0.52.0] - 2026-12-14
### Fixed
- **LibreOffice and RTF files open in the notebook**: an OpenDocument text, spreadsheet or presentation (.odt,
  .ods, .odp and their templates) or an RTF file is shown as a PDF in the notebook's viewer, as Word,
  PowerPoint and Excel files are, instead of only downloading. Ones attached before open too.

## [0.51.0] - 2026-12-14
### Added
- **Mark up a PDF**: draw, highlight, point with arrows, frame and write on an attached PDF, a page at a
  time, with the photo editor's tools (Mark up in the PDF's viewer, or the pencil under Attachments). The
  marks are drawn into a copy of the PDF as shapes and text, not as a picture, so the PDF's own text stays
  sharp and searchable; the copy keeps its marks to change later, and the original is kept as it was.

## [0.50.0] - 2026-12-13
### Added
- **Keyboard shortcuts to move between the tools**, for a macropad or the keyboard: Ctrl+Shift+1 to
  Ctrl+Shift+9 open the suite's tools in the order of the icons in the top bar, Ctrl+Shift+0 the suite's front
  page (Control+Shift on a Mac). They work while typing too; each icon's tip shows its shortcut.

## [0.49.0] - 2026-12-13
### Added
- **Copy any block.** Every block has Copy in its margin, not only tables: text, steps, a protocol or MoClo
  reaction put into the page, a gel photo, a to-do list. Pasted into the text of this or another page it comes back
  as the same block, where the cursor is, with nothing ticked; its photos get copies of their own on that page, so
  it does not depend on the page it came from. Pasted into Word or an email it comes as what it shows.

### Fixed
- A picture in text was saved with its "Open the full picture" tip; the tip is shown, not kept.

## [0.48.0] - 2026-12-12
### Added
- **Choose the column that tells repeats apart.** Combine repeats can now group rows by a column as well as by
  the value along the bottom: choose Genotype, and in a growth curve each hour's wt rows become one point and its
  mutant rows another, each genotype a line (or set of bars) of its own, in its own colour and named in the
  legend. The R code does the same, from the table's column.

### Fixed
- A fitted line's equation and its R² ran together under the chart ("… × x R² = 0.998"); a comma now parts them.

## [0.47.0] - 2026-12-12
### Added
- **Charts work things out, in R.** A chart can now combine repeats (rows with the same value along the bottom
  become their mean, with error bars of their SD or SE), take error bars from another column, fit a straight
  line through each column's values (its equation and R² under the chart) and use a log scale on either axis.
  A line fitted on a log scale is fitted through the logarithms, so steady growth is straight.
- **Each chart's R code, on a page of its own.** Charts are worked out and drawn by R with ggplot2, from a
  script holding the table's values. Under the page with the table, each chart has an "R code" page (R code
  under the chart opens it) with that script, as it ran, and what it printed: the means, the fitted lines.
  It is made again whenever the chart or its table changes, cannot be changed itself, and goes with its chart.
  Copied into R or RStudio, the script draws the same chart.
- **Charts' data and code for RStudio.** The script reads the table as a data frame from a CSV file (a row per
  row of the table, a column per column, named so R can use them: data$OD600), as you would write it yourself.
  For R, under a chart, and Download for R, on its R code page, give a ZIP of that CSV and chart.R: unzipped
  and run in RStudio, it draws the same chart and prints the same numbers. The R code page shows the data
  frame too.
- **Standard curves in a table.** SLOPE, INTERCEPT, RSQ and FORECAST (FORECAST.LINEAR) fit a straight line as
  Excel does, so a Bradford curve's unknowns can be read off in the table: =FORECAST(B7, A1:A6, B1:B6).

### Changed
- Charts are drawn by R (ggplot2) instead of the notebook's own drawing code, in the page, the PNG and SVG
  downloads and the PDF and Word exports alike. Hovering a point or bar still shows its value. The image now
  includes R, which makes it about 300 MB larger.

### Fixed
- Copy table now copies the table's charts too; before, a table pasted elsewhere arrived without them.

## [0.46.0] - 2026-12-12
### Changed
- **The suite's icons everywhere, not typed symbols.** Every button and mark that showed a typed symbol (✕, ＋, ⤓, ↗,
  ★, ⋯, ⋮⋮, ▾, the photo markup tools, the 3D viewer's buttons and the rest) shows Trellis Tools' own drawn icon
  instead, and the help page shows the same ones. Buttons that delete show the bin, those that close a close
  icon. On the dark text-formatting bar the icons are white, as its letters are.

## [0.45.1] - 2026-12-12
### Fixed
- Two of 0.45.0's tests asked for the notebook's API under /notebook, as only a server mounted there has it,
  so its release stopped before an image was built. 0.45.1 is 0.45.0 as it was meant to be: charts of a
  table, in colours of your own or your lab's.

## [0.45.0] - 2026-12-12 (tagged, not built)
### Added
- **Charts of a table.** Chart, under a table, draws a line, scatter or bar chart from its columns, up
  to four a table and eight columns a chart. It is drawn from the table and changes with it: scaled columns
  plot their amounts for the reactions set, cells still to fill in are left out, and moving or removing a
  column takes the chart with it. Ctrl+Z undoes a chart's changes as it does the table's.
- **A chart's colours can be changed.** In Chart (or Change…), each plotted column has a colour to click
  and choose another; the refresh button puts the usual one back. A colour stays with its column when columns move, and shows
  in the PNG, SVG, PDF and Word exports too.
- **Colour sets for charts, from ColorBrewer.** The chart editor offers the usual colours and ColorBrewer's
  sets: distinct ones (Dark2, Set1, Set2, Paired) for things of different kinds, light-to-dark ones (Blues,
  Greens, Reds, Purples, YlGnBu, YlOrRd) for things in an order, and diverging ones (RdBu, PuOr, BrBG) for
  things either side of a control. Ordered sets spread their shades over the columns plotted, leaving out
  those too pale to see on white. Choosing a set clears colours chosen column by column.
- **Colour sets of your own.** In the chart editor, Yours › New set makes a set of 2 to 8 colours,
  starting from the chart's, to name and keep for other charts; the pencil changes one and the bin removes it. A person
  keeps up to 24. A chart given one keeps a copy of its colours, so it looks the same to everyone and in
  exports, and stays as it is if the set changes later.
- **Colour sets shared within a lab.** A set of your own can be shared with your lab (Share with my lab
  as you make it, or the people button under it later). Everyone in a lab with you finds it under "Shared in your
  lab", with your name on it; only you can change or remove it. Someone in no lab is not offered sharing.
- **A table's charts can be exported.** Under each chart, PNG saves it as a picture (twice its size on
  screen, for slides and e-mail) and SVG as a drawing that stays sharp at any size (for papers and posters),
  for anyone who can see the page. A page exported as a PDF or a Word document has each table's charts under it.
- **The chart tools use the suite's icons.** Downloads, changing, removing, sharing and colour sets show
  Trellis Tools' own drawn icons, with a new chart icon, rather than emoji and typed symbols.

## [0.44.0] - 2026-12-11
### Added
- **Protocols come over from eLabJournal.** In the protocol library, "Import protocols from eLabJournal…"
  lists the protocols your lab's eLabJournal holds, by category and searchable, to tick and import. It uses
  the connection the lab already made in Lab Stocks (Connect to eLabJournal), and only ever reads from eLab.
  Each protocol lands in your lab's library under "eLabJournal" › its eLab category. A short step becomes an
  item to tick off, a longer one a heading with its text and tables. eLab's variables show at their first
  choice, with a table of them all at the end. A link to another eLab protocol becomes a link to it here once
  that one is imported too. Pictures link to the protocol in eLab, because an API token cannot fetch them.
  Importing a protocol again brings it up to date in place, and its history keeps the earlier version.
- **Notes come over from other programs, with their folders kept.** "Import notes here…" on a page takes
  Markdown, HTML and text files, and Evernote exports (.enex). That covers Apple Notes, Obsidian, Bear,
  Joplin and the like, once exported. You can upload loose files, a .zip, or a whole folder at once.
  Folders become folder pages with their notes under them. Pictures and files a note refers to are attached
  to its page and shown where they were, and tables become the notebook's tables. Everything lands in one new
  folder under the page you chose, so deleting that folder undoes an import that went wrong.

### Changed
- **The "Add:" bar under a page adds straight after the box you are working in.** The last box you clicked
  or typed into is highlighted, and the bar says "Add below the highlighted box:". With no box highlighted,
  it adds at the foot of the page as before.

## [0.43.0] - 2026-12-11
### Changed
- **An administrator of the suite no longer sees everyone's work.** The administrator's job is accounts:
  creating them, resetting passwords and putting people in labs. In the notebook an administrator is now
  like anyone else: they see their own notebook, what is shared with them, and in each lab they belong to
  exactly what their role there gives (member, lab lead or lab admin). An administrator in no lab sees only
  their own work. They no longer read, list, search, export, change, delete or restore other people's
  notebooks, pages, protocols, projects or deleted pages, and the editor's plasmids offered for links follow
  the same rule. The sidebar no longer offers an administrator "All notebooks", nor the Deleted list
  "everything deleted from any notebook".
- **The protocols supplied with the notebook** (those every lab has) are now changed by a lab admin of any lab,
  instead of by an administrator.
- **A project whose owner has left is looked after by their lab admin.** A project belongs to no lab, so
  once whoever set it up has left, a lab admin of a lab they were in can open it, rename it, invite people
  to it, take people off it and delete it, and finds it under Projects. A lab admin of another lab cannot,
  nor an administrator, nor anyone while the owner is still here.

## [0.42.1] - 2026-12-10

### Fixed
- **A column's formula fills down, as in Excel.** It is written for the first row and each row uses its
  own cells: a Total column of `=SUM(A1:B1)` adds up row 2's cells in row 2, and so on, and changes as
  they change. It used to add up row 1 in every row. A `$` keeps a reference where it is (`=A1/$A$1`).
  A formula typed into a cell of its own still means exactly what it says, as in Excel.
- The cells are worked out again as a column's formula is typed under ⚙ Columns, not only when the
  table is next drawn.

## [0.42.0] - 2026-12-10

### Added
- **Tables take Excel's formulas.** Written as in Excel or LibreOffice Calc: `=SUM(A1:D1)` adds up a
  row's cells, `A:C` is whole columns and `2:3` whole rows, `$A$1` reads as A1, `"text"` goes in quotes,
  `&` joins text and `5%` is 0.05. The functions are Excel's: SUM, PRODUCT, MIN, MAX, AVERAGE, MEDIAN,
  COUNT, COUNTA, COUNTBLANK, COUNTIF, SUMIF, AVERAGEIF, SUMPRODUCT, STDEV (.S/.P), VAR (.S/.P), ROUND,
  ROUNDUP, ROUNDDOWN, TRUNC, INT, MOD, ABS, SQRT, POWER, EXP, LN, LOG, LOG10, PI, IF, IFERROR, AND, OR,
  NOT and CONCAT. IF and IFERROR work out only the branch taken, so `=IF(B1=0,0,A1/B1)` is 0, not an
  error. ROUND rounds halves away from zero, as Excel does. A column's own formula can still name a
  column alone (`=B*C`) for the same row. Exports work the formulas out the same way.
- **Pick out cells and copy them.** Drag across cells, shift-click, click a column's letter for the
  column, a row's number (new, at the left) for the row, or the corner for the whole table; Ctrl+C
  copies what the cells show, ready for Excel, Word or another table. Delete empties them.
- **Copy table** copies a whole table. Pasted into the text of another day or experiment, it comes back
  as the same table, with its columns, units, formulas and scaling, and with nothing ticked; pasted
  into Excel or Word, it is the cells it shows.
- **Move a column** with ◀ ▶ under ⚙ Columns. Its cells go with it, and every formula in the table is
  rewritten to mean the same cells. A ticked column keeps who ticked each row and when.

### Changed
- `-2^2` is 4 and `2^3^2` is 64, as in Excel. A comparison of text with text no longer fails.

## [0.41.0] - 2026-12-04

### Added
- **Add something where you are, not only at the foot of the page.** Every block's gutter gains a
  ＋ beside its ↑ ↓ ✕: it opens "Add below this block", and what you pick lands at that point,
  focused and ready to type.

  Until now the Add bar only ever appended to the foot of the page, so a paragraph wanted between
  two tables of a protocol started at the bottom and had to be walked up with ↑ — a click past
  every block in between, which is most of them on a protocol built from the template.

  It is the SAME bar, shown in a dialog with a position to insert at, so everything is available
  at every point — table, steps, gel photo, protocol, MoClo reaction, a seed or stock or plasmid —
  and not just text. Writing a second list of what can be added would have left two definitions of
  what a table is, free to drift apart.

## [0.40.2] - 2026-11-29

### Fixed
- **Escape closes a dialog, and what you type goes into it.** No dialog answered Escape, and focus
  stayed behind in the page when one opened, so what was typed with a dialog open went into the note
  underneath it. Focus now moves into a dialog, goes round inside it with Tab, and goes back to where
  it was when the dialog closes; a dialog that puts you in its own search box keeps you there.
- **A tick in a table can be hit anywhere in its cell.** Only the 13px box answered, and clicking
  beside it did nothing, which at the bench, on a tablet or in gloves is easy to miss. The box is a
  little larger too, and a screen reader names it by its column and row.
- Every way to add something to a page, and the page's History, now says what it does when you hover
  over it, as the buttons beside them already did; the title box says what it is when it is empty.

## [0.40.1] - 2026-11-29

### Changed
- **The A on the formatting bar is drawn in the colour it will put on**, instead of showing that
  colour as a line underneath it. The swatches in its ▾ menu already worked that way, so the
  button and the menu now read alike, and the letter is bold to make the colour easier to see.

## [0.40.0] - 2026-11-29

### Added
- **Ctrl+Z steps back through a whole table, cell to cell.** The browser's own undo keeps to the one
  cell you are in and forgets it the moment you leave, so an edit made in the cell before could not
  be taken back. Each table now keeps what it has been — up to 200 steps — and Ctrl+Z (Ctrl+Y or
  Ctrl+Shift+Z forward) walks them, putting the caret back where the change was. Typing on in a cell
  is one step until you pause or move, as the browser counts it; who ticked a tick and when is the
  server's stamp, not a change of yours to step over.
- **A column can be set to the width you want.** Drag the edge of a heading. Left alone a column
  still takes the width its contents ask for; once set it stays, and the width is kept with the
  column. The grip holds the pointer for the whole drag, so the edge follows it even outside the
  table or the window and letting go is never missed.
- **A column heading takes the formatting a cell does** — bold, italic, underlined, a marker, a
  letter colour — so a heading can read UV-A with the A underlined. It keeps that formatting in the
  Word and PDF exports and is still found by search.
- **A task can start the same day the one it waits for ends.** For work that carries straight on.
  Waiting now reads as a choice — the same day it ends, the day after, or later — instead of a bare
  number of days whose 0 meant "the next day".

### Fixed
- **The marker pen works in a table cell and in a step.** A colour chosen with nothing selected
  changed only the toolbar: there was no selection to mark and what was typed next was never marked,
  so in a table the marker appeared not to work at all. Typing with the marker on now marks what is
  typed, in a one-line box as in text, and choosing a second colour starts a fresh stretch in it
  rather than carrying the old colour on.
- **A marker colour shows the colour it is.** Blue, green and pink marks in table cells and in step
  text were all drawn yellow: the cell and step rules outranked the colour's own.
- **The A on the bar is visible when it is off**, instead of a dark glyph on the dark toolbar, and
  its black "ordinary colour" takes a colour off again rather than setting black.
- **Clicking out of a cell and back in keeps that cell's undo.** Every table change rewrote every
  cell, which threw away what the browser holds for Ctrl+Z inside it. A cell is only rewritten when
  its contents have actually changed.

## [0.39.0] - 2026-11-25

### Added
- **3D models and scans open in the notebook.** A GLB, glTF, USDZ or PLY model, or a Gaussian
  splat (3DGS: PLY, SPZ, SPLAT, KSPLAT, SOG), opens in a 3D viewer over the page: drag to turn it,
  right-drag to move it, scroll to zoom, and stand a scan up that came in lying down or upside down.
  three.js and Spark draw it, kept with the notebook, so nothing is fetched from the internet.
- **A video of a model turning round**, from the view on the screen: choose the size (HD, square,
  upright, 4K), the length and how far it turns, and it is saved as an MP4, every frame drawn in
  turn (WebCodecs), however slow the computer. A picture of the view saves as a PNG.
- **A USDZ becomes a GLB**, saved or attached to the page beside it, with its textures.
  tests/test_usdz_to_glb.py checks the conversion in a real browser on a scan (it needs Playwright).
- **Search only your own notebook**: "Only my notebook" under the search box leaves out the
  protocol library and the pages others share with you. It is remembered on each computer.

## [0.38.2] - 2026-11-25

### Changed
- **The formatting bar sits on the row of the tabs** (Notebook, Protocols, Meetings, Projects), at
  its right: always in the same place and over none of the text. It is greyed out when no text is
  being written in, and shows on a page only, not on the Meetings or Projects tab.

## [0.38.1] - 2026-11-25

### Fixed
- **The formatting bar no longer covers the lines above the one being written.** It sits just above
  the text box; in a long box whose top is off the screen, just below the line being written on.

## [0.38.0] - 2026-11-25

### Added
- **Everyone's own minutes and notes on a meeting's page.** Under each point of the agenda (a
  project's task on it too) and under Notes, each person writes in a box of their own, with their
  name on it, beside everyone else's. Nobody writes over anyone else: the server keeps each box as
  its writer saved it. Others' writing comes in on its own every quarter of a minute, and the Word
  and PDF exports name whose minutes are whose.
- **Saves made at once are put together.** On a meeting's page, a save that crosses someone
  else's no longer asks "Changed since you opened it": what each changed (attendance ticks, action
  items, agenda points, minutes) is merged, and the question is only asked when both changed the
  very same thing.
- **A meeting at any hour.** The Meetings tab's week runs from 00:00 to 24:00, opened at the hours
  of that week's meetings (at least 08:00 to 18:00), and a meeting may end at 24:00.

### Changed
- Pages made by 0.36.0 and 0.37.0 lose their empty shared box under each point, and an empty
  shared Notes box becomes everyone's own; boxes already written in stay as they are.

## [0.37.0] - 2026-11-25

### Added
- **Drag over the time on the Meetings tab to set up a meeting**, as in Booking: in steps of a
  quarter of an hour, an hour if only clicked. The new meeting's form opens with that day and time.
- **A calendar for a meeting's dates.** Clicking the first date (or the last date) of a meeting
  brings up the browser's calendar; a day can still be typed as dd-mm-yyyy.

### Fixed
- **The Meetings tab shows a meeting as soon as it is set up**, changed or ended, in the week of a
  new meeting's first date; before, only the sidebar was brought up to date.
- **One ＋ Agenda point per meeting page.** With a project's task straight after the Agenda heading,
  a second button showed under the heading; tasks on the agenda now count as part of it.

## [0.36.0] - 2026-11-25

### Added
- **Minutes under each agenda point.** On a meeting's page each point of the agenda (one per line
  of the meeting's agenda) is a section of its own, with a box under it for the minutes: what was
  said and decided on that point. The general Notes stay as they were. A new **＋ Agenda point**
  under the last point (and **Agenda point** in the bar at the foot of the page) adds one during
  the meeting. Pages already made keep their layout; one nobody has written on is made again the
  next time the meeting is saved.

### Changed
- **A task's priority goes None → Low → Medium → High → None** when its marker is clicked, on a
  meeting's action items and the week's to-do list alike, and lists are grouped high, medium, low,
  then the tasks with no priority at the bottom.

## [0.35.1] - 2026-11-24

### Fixed
- **The black formatting bar no longer goes missing.** Moving from one text box straight into
  another, the first one's leaving hid the bar the second had just shown, and clicking in the
  second again did not bring it back: only clicking outside and in again did. Each box now hides
  only its own bar. And the bar sits just above the line being written on, following the caret,
  instead of above the top of the box: in a long box, clicked far down, the top could be off the
  screen, so the bar seemed not to come at all. Found by the lab on 24-11-2026.

## [0.35.0] - 2026-11-24

### Added
- **A meeting's action item onto your week's to-do list.** **→ My to-do** beside an action item
  puts it on your to-do list of this week (made if there is none yet), with its priority and a
  link back to the meeting it came from. The meeting's page says whose to-do lists it is on, with
  a ✓ once ticked there. The meeting's page itself is not changed, so nobody writing on it during
  the meeting has their save clash.

## [0.34.0] - 2026-11-24

### Added
- **Tag a task with @.** Type @ anywhere you write - text, the week's to-do list, a meeting's
  action items, a table cell - and choose **A task of a project** to tag one of your projects'
  tasks. The tag opens the task's page, and the line it was tagged in shows there under
  **Talked about**, beside the meetings it was put on the agenda of.

### Changed
- **The @ window is easier to read.** What @ links to - a plasmid, a stock, seeds, a genome track,
  a page or protocol, a task - is a grid of tiles of one size, each saying where it lives, where
  six buttons were squeezed into one row and their words broke over several lines.

## [0.33.0] - 2026-11-24

### Added
- **Meetings, once or repeating, with a page under the day for everyone invited.** Press
  **Meetings** under **Today** (or **＋ Meeting** on a day page) to set one up: a title, the first
  date, the time, where, an agenda, and how often it repeats: once, every week, every two or four
  weeks, or monthly on the same weekday (the second Tuesday, the last Friday), until a last date or
  for good. Invite anyone with an account in Trellis Tools, whatever their lab. Each date gets a page, made for this week and next as
  soon as anyone involved opens the notebook, like the week's to-do list. The page sits under the
  day of the organiser and of everyone invited, and is shared with them, so all of them write on
  the same page. It holds the agenda, an attendance list (ticked by whom and when), notes, and
  action items that can tag plasmids, stocks, seed lots, tracks and pages with @. Everyone invited
  takes notes on the page; only the organiser changes the meeting itself.
  Changing a meeting reaches its pages from today on: one nobody has written on is made again, and
  one already written on keeps its notes and gets the new title and the people added or taken off.
  Deleting one date's page skips that date, and ending the meeting stops it after today.
- **A repeating meeting's open action items go on to its next meeting.** From the day after a
  meeting, its action items not ticked off appear on the next meeting's page, marked with the
  meeting they came from, and stay on the earlier page marked as carried (as the to-do list moves a
  task on to next week). Items added to the earlier page later follow too, and one still open at
  the next meeting is carried on again. Not on the meeting's own day, so nothing changes under the
  people writing on its page.
- **A Meetings tab: your week of meetings on a schedule.** A column per day and a time grid, as in
  the Booking tool, with the weeks before and after a click away. Meetings at the same time stand
  side by side; a date skipped shows struck through. Click one to open its page; a page for a week
  further ahead than next is made when it is opened.
- **Projects: work packages, tasks and subtasks, what waits for what, and a Gantt chart.** A new
  **Projects** tab. A project has members (anyone in Trellis Tools, invited by whoever set it up),
  who all add and change its work packages and tasks. A task has a start, a length in days, the
  people working on it, and may wait for other tasks: it starts the day after the last of them
  finishes, plus a lag. Change when a task finishes, or tick it done earlier or later than planned,
  and everything waiting for it moves, and a message says what moved; a loop is refused. A task
  with subtasks spans them, and its subtasks wait for what it waits for. A Gantt chart of work
  packages, tasks and subtasks, with arrows for what waits for what and a line for today, is
  drawn at the top of the project.
  Each task is also a page, for its description and notes, with @ links to protocols, stocks,
  seeds and plasmids, attachments and a history.
- **The Gantt chart exports as a PDF, a PNG or an SVG.** The PDF puts the chart on a landscape
  page (A3 for a long project) followed by a table of every task: its dates, length, what it waits
  for, who works on it and when it was done. The PNG is a picture at twice the size on screen, for
  slides; the SVG a drawing for papers and posters. Each carries the project's name and the date.
- **Tasks on meeting agendas and notebook pages.** On a meeting's page, **Agenda item…** puts a
  task or work package of your projects on the agenda (**Task…** on any day or page of your
  notebook). What is written under it is kept with it: the task's page lists, under **Talked
  about**, every meeting and page it was put on, with the date and what was said.

## [0.32.0] - 2026-11-23

### Changed
- **A file attached to a page can be 50 MB, where it was 25 MB.** A photograph straight off a
  microscope or a phone often passes 25 MB, and had to be shrunk before it would go on the day's
  page. One upload as a whole now carries 128 MB, so several such photos still go up together.

## [0.31.0] - 2026-11-21

### Changed
- **The supplied MoClo protocol follows the lab's SOP, and supplied protocols are kept up to date.**
  The MoClo Golden Gate protocol in the library now matches the MoClo Library Tool: 10X rCutSmart
  buffer, 1 µL of T4 ligase (400 units), 1 µL of enzyme (20 units), a 1:3 vector-to-insert ratio
  (40 fmol vector, 120 fmol each insert), and the cycling program of 37 °C 20 s, 30 cycles of
  37 °C 5 min / 16 °C 5 min, then 37 °C 10 min, 50 °C 5 min, 80 °C 5 min and a 12 °C hold.
  Until now a protocol supplied with the notebook was written once and never looked at again, so a
  change here reached only new installations. A supplied protocol is now brought up to date when the
  one here changes — but only while the lab has not touched its copy. The moment someone edits it,
  that copy is theirs and is left alone, and the update waits for the labs that have not. The change
  is an ordinary new version, so the protocol's history still shows what it said before.
- **Copying notes into another page keeps their formatting and their links.** A paste used to be
  reduced to its words and its web links, so a note copied from one page into another arrived as a
  wall of plain text: paragraphs, headings, lists, bold, italic, colours and markers all gone, and
  the links to plasmids, notes, stocks, seed lots and tracks with them. A paste now keeps everything
  the notebook itself writes, including those links, whether it comes from another page, a web page,
  an email or Word. Anything outside that — scripts, styles, fonts and colours from elsewhere,
  pictures from the web — is still dropped, and a table copied from a spreadsheet still becomes a
  table. An address pasted onto selected text still links that text rather than replacing it.
- **Steps and table cells take the same formatting as text.** Bold, italic, underline,
  strike-through, colours, markers and links can now be used in a step and in a table cell, with the
  same formatting bar; before, both were plain text and anything applied to them was lost on saving.
  Formatting is not part of what a cell says, so the arithmetic, the number columns and the formulas
  read straight through it: a bold `2` is still 2, and a formula still works out however it looks.
  A step and a cell stay one line, so a paste of several paragraphs joins up into one. Steps written
  before this read exactly as they did. The Word and PDF exports show the formatting too, and search
  still finds the words inside it.

## [0.30.0] - 2026-11-19

### Changed
- **People are shown by their display names.** The name someone set on the suite's dashboard (or an
  administrator or lab admin set for them) now shows wherever the notebook named them by username: a notebook's
  title ("Ana Silva's notebook"), the list of the lab's notebooks, the signed-in name at the top, who saved or
  ticked something, who it is shared with, bookings, attachments, protocols, search, and PDF and Word exports.
  Someone without a display name is still shown by their username.

## [0.29.0] - 2026-11-19

### Changed
- **Lab admins no longer read each other's notebooks.** Someone who is lab admin of any lab is now closed to
  the other lab admins as well as to lab leads, unless they share a page or their notebook; a lab admin still
  reads the notebooks of their lab's members and lab leads.
- **A lab admin who has left** is open again only to the leads and lab admins of the lab they were lab admin
  of, not of labs they were only a member of.

## [0.28.0] - 2026-11-18

### Added
- **Priorities on the week's to-do list.** Each task is **High**, **Medium**, normal or **Low**: click the marker
  at its left to change it (normal → medium → high → low → normal). The list keeps high tasks first, then medium,
  normal and low, in traffic-light colours (high red, medium yellow, low green). Within a level, put tasks in order by dragging
  the handle (⋮⋮) or with Alt+↑ / Alt+↓; a task dragged or stepped among another level's tasks takes that level.
  Enter starts a task of the same level. A task moved on to next week keeps its priority and lands last of its
  level there. PDF and Word exports mark high, medium and low tasks.

## [0.27.0] - 2026-11-17

### Added
- **A waste disposal box at the foot of a page.** Linking a chemical from Lab Stocks (with @, **Stock…** or in a
  table) adds a line to it: the chemical and how and where to get rid of it, as Lab Stocks has it. Each chemical
  is listed once, and the box can be edited. A protocol brings its box along when it is used on a page.
- **Links in table cells.** @ in a text or fill-in cell links a plasmid, seed, stock, track or page, shown as a
  link while the cell is not being changed; exports show its label.

## [0.26.1] - 2026-11-12

### Fixed
- **A to-do list's block buttons no longer cover its first task.** The list leaves room above it for the
  block's ↑ ↓ ✕, which sat on top of the first task's **→ Next week**.

## [0.26.0] - 2026-11-12

### Added
- **A week's to-do list.** On a day page, **＋ Week's to-do** makes one list for that week (Monday to Sunday), a
  page of its own shown under every day page of the week, and under any started later. A task is a line of text
  in which `@` tags a plasmid, stock, seed lot, track or page, as in any text; ticked by whom and when. **→ Next
  week** moves a task still to do on to next week's list: it stays on this week's, marked as moved, and is on next
  week's as soon as that list is made, saying where it came from. **Bring back** undoes it while it is not ticked
  there. Deleting a day takes the list only when no other day of the week shows it. Lists print in PDF and Word
  exports.

### Changed
- **Start today** is now **Today**.

## [0.25.0] - 2026-11-11

### Added
- **Links to genome tracks.** Type `@` and choose *A genome track* to link a page to a track in the Genome Browser,
  found by its name, experiment or genome. The link opens the track's genome with it on, and goes into PDF and Word
  exports as a link there.
- **Which pages link to a record.** `GET /api/mentions?type=track&id=…` lists the pages linking to a track (or a
  plasmid, seed or stock) that the asker may open: the Genome Browser shows them under a track's Details.

## [0.24.0] - 2026-11-08

### Demo
- **The teaching demo sees only the demo's.** Someone in the suite's demo sees the demo's notebooks and protocols and the protocols supplied with the notebook; not a protocol a real lab or an administrator gave every lab, nor anything a real lab or person shares with them. Their share forms list only the demo's labs and people.

## [0.23.1] - 2026-11-07

### Fixed
- **Pasted bullet points became a table.** Word, web pages and emails copy a list as each bullet, a tab,
  then the item, and any pasted text with a tab in it was taken for spreadsheet cells. A paste whose
  tabs only follow list markers (`•`, `o`, `▪`, `-`, `*`, `1.`, `a)`, `ii.`…) is now a list: a bulleted or
  numbered one, nested where Word's markers or the indentation say so, with the lines around it kept as
  text and web addresses in it made links. Spreadsheet cells, and a copy whose HTML is a table, are
  still pasted as a table.

## [0.23.0] - 2026-11-07

### Added
- **Web links.**
  - **🔗** in the formatting bar, or **Ctrl+K** while writing, adds a link to the selected text,
    or changes or removes the one already there. It takes `https://…`, `www.…`, a bare domain or
    an email address.
  - **Pasting keeps links.** Copied from a web page, an email or another page, links stay links
    (styles and scripts are still dropped). An address pasted on its own becomes a link, or links
    the selected text, and addresses in pasted text are linked.
  - Links open in a new tab when clicked, as before.
- **"1. " starts a numbered list**, as "- " starts a bulleted one. The *1.* button does the same.

### Changed
- **Who sees whose notebook follows the lab roles**, unless something is shared:
  - a **lab admin** sees every notebook in their lab, lab leads' and other lab admins' too;
  - a **lab lead** sees every one but a lab admin's (so now other lab leads' as well);
  - a **member** sees only their own.

  Lab admins are told apart from lab leads by the suite's `lab_admin` flag, which the notebook now
  reads. Someone who has left is open to their lab's leads again, as before.
- Ctrl+K in a page's text makes a link. Elsewhere it still jumps to search.

### Fixed
- **Lines typed with Enter could run together when saved.** In text not already in a paragraph,
  the browser starts a new line as a `<div>`, which the server does not keep, so the lines were
  joined. New lines are now paragraphs, and a `<div>` line is saved as one.

## [0.22.0] - 2026-11-05

### Fixed
- **The formatting bar was out of reach in a long section.** It was placed once, just above the top of
  the text, so in a section taller than the window it sat above the screen as soon as you scrolled down
  to write - and headings and bullets could not be used there at all. It now stays in sight while you
  write, below the page's own bar, and follows the section as it scrolls.

### Changed
- **A lab admin's notebook is their own.** Leading a lab opens the notebooks of its members, which is
  what leading it is for, but it opened the notebooks of the lab's other lab admins too, each being a
  member of the lab. One lab admin no longer reads another's notebook, and such a notebook is no longer
  listed for them or shareable by them.
- An **administrator of the suite** still reads every notebook, as before.
- A lab admin **who has left** is read by the lab's remaining ones again, as anyone archived is, so that
  their work stays reachable rather than needing a restore from backup.

## [0.21.2] - 2026-11-05

### Changed
- The Plasmid Editor is now called the **Sequence Editor**. Every mention and link here follows the new
  name. Nothing else changes: the tool is at the same address, and records and links are untouched.

## [0.21.1] - 2026-11-05

### Added
- **A line begun with "- " becomes a bulleted list.** Type a dash and a space at the start of a line, and the
  next character typed turns the line into a list item, the dash taken away. A dash in the middle of a line,
  or in a list, table cell or code, is left as it is.

### Fixed
- **Another day is typed as dd-mm-yyyy.** The box beside **Start today** was the browser's own date box, which
  follows the browser's language and so often asked for yyyy-mm-dd or mm/dd/yyyy. It now takes the day as
  dd-mm-yyyy (2-11-2026 and 02/11/2026 too) and Enter opens or starts it; the calendar button beside it picks a
  day as before. A day that does not exist, or a year that is not four figures, is refused with a message.

## [0.21.0] - 2026-11-04

### Added
- **Steps can be moved.** Drag the ⋮⋮ at the left of a step to where it should go (a line shows where it
  lands), or press Alt+↑ / Alt+↓ in it. A step keeps its tick when it moves. Until now a step could only be
  added at the bottom.
- **A protocol can be added to any page, as a page of its own.** One **＋ Add to page…** button on a protocol
  (and in the library list) replaces **Use today**. It offers **Add to today** first, then the pages and days
  you may add to, newest first. The protocol becomes a new page named for it under the one chosen, holding the
  protocol as it is now with fresh ticks, its version recorded and listed under the protocol's *Used on*,
  instead of being added to the end of the day's own content. `POST /api/protocols/<id>/use` does it
  (`parent_id`, or today's page when left out).

### Fixed
- The buttons at the top of a protocol (or any page) ran out of room in a narrower window and were squeezed,
  their names breaking over two lines, so they no longer lined up with the page. They now keep their shape
  and move to a second row when there is no room.
- **A year, month or day can be deleted**, for one started by a typo (a year typed as 6, or 6202). It goes to
  Deleted with the days under it, and can be brought back. A day, month or year with a booking on it is kept
  until the booking is cancelled in Booking, because the notebook would only make its page again.
- `GET /api/search` takes `editable=1`, to list only the pages the person may change.

### Changed
- A deleted day, month or year comes back only if there is no page for the same date by now. A new one made
  since would stand beside it; delete the new one first, or copy over what is needed.

## [0.20.0] - 2026-10-31

### Added
- Every page's top bar now links to **all** the suite's tools, not a few: a row of them beside the tool's own
  name, the one you are on marked, names shown where there is room and icons alone when it is narrow. The list
  is the suite's own (`/tools.json`), so a tool added there appears here too; on its own, outside the suite,
  nothing is added.
- The bar is in two rows: the suite's on top — its tools, the dashboard, help, about and who is signed in —
  and this tool's own pages on the row under it, as the MoClo tool and Lab Stocks already read. A page with no
  pages of its own keeps a single row.
- The pages no longer assume whose lab is running the suite: "the Gardiner Lab" and "the lab's own server"
  are now "your lab" and "your own server", so they read correctly wherever it is deployed.

### Fixed
- The bar's "Trellis Tools" link pointed back at the tool itself instead of the suite's own page.

## [0.19.0] - 2026-10-30

### Added
- A **Help** page, *How to use the Lab Notebook*: how the notebook is arranged, writing a day, formatting,
  tables, steps, gel photos, attachments, links to plasmids, stocks and seeds, protocols, labels, sharing,
  history and export, and putting mistakes right. Linked from the top bar and from the welcome panel.
- **About** says much more: what the notebook holds, how it is arranged, how it fits with the other tools,
  who sees what, and what is kept.
- A page with notes under it shows them below its own content, as Trilium does: a card for each, with the
  start of its text, its first picture, how many notes are under it, and who saved it when; a click opens it. A
  note with no text of its own (a day whose work is in pages under it, a month, a year) shows what is under it
  instead: their titles, newest first, and the first picture among them.
- Attached documents open in the notebook itself: a photo, PDF, Word, PowerPoint or Excel file or text file,
  clicked in Attachments or in the text, is shown over the page (an office file as its PDF), with ‹ › (or the
  arrow keys) to go through the note's others, ⤓ to download the original and ↗ to open it in a tab of its own;
  Esc closes it. Ctrl- or ⌘-click still opens a new tab, and other files still download.

## [0.18.0] - 2026-10-30

### Added
- Tables paste in from Excel, Google Sheets, LibreOffice, Word or a web page. Pasted into text, they become a table
  where they were pasted (the text splits around it); a first row of names names the columns, and columns of
  numbers are number columns, so formulas work on them. Pasted into a table's cell, the cells fill the table from
  there, right and down, adding rows and columns as needed; in a tick-off column, TRUE, yes or x ticks. A table
  holds up to 500 rows and 40 columns, and a paste says when it left some out.
- A table's column names are changed where they are: click a name in the header and type. Their kind, unit and
  formula are still set under ⚙ Columns.
- More in the text's formatting bar: strike-through; colours for letters (red, orange, green, blue, purple, grey);
  a marker to highlight text (yellow, green, blue, pink), switched on and off like a pen: on, what is typed is
  highlighted; off, typing is plain, even next to or inside highlighted text; with text selected it highlights it,
  or takes the highlight off when it is all highlighted already. Its ⌀ No highlight takes the highlight off the
  selection, or off the whole highlighted stretch the cursor is in. Colours can be taken off again. A colour or
  highlight chosen for selected text applies to all of it, whatever its parts had (other colours, other
  highlights, none). And three
  headings instead of one, told apart by more than size: Heading 1 a serif title, Heading 2 bold and underlined,
  Heading 3 small grey capitals. All of it comes along in PDF and Word exports.

### Changed
- Dates are written day-first, as in Europe: 30-10-2026, and 30-10-2026 16:40 on the 24-hour clock, on pages, in
  their history, ticks and attachments, and in PDF and Word exports. Day pages are named 30-10-2026 Thursday and
  months October 2026; those already made under the old names (2026-10-30 Thursday, 2026-10 October) are renamed
  when the notebook starts, unless someone renamed them. The tree still lists them newest first, by their date.
  Stored dates stay as they were (2026-10-30).

### Fixed
- A long step, and a long title of the steps, wrap onto more lines, their box growing to show all of it; they
  used to run on out of sight in a one-line box. Each stays one paragraph: Enter does not break it, and pasted
  lines join up.

## [0.17.0] - 2026-10-26

### Added
- Word, PowerPoint and Excel files on a note open in the browser, without downloading: old and new
  formats (.doc, .docx, .ppt, .pptx, .xls, .xlsx), OpenDocument, RTF and CSV are turned into a PDF by the suite's
  converter (`CONVERTER_URL`) the first time they are opened, and the PDF is kept for the next time. Text files
  (notes, FASTA, GenBank) open as plain text. The original still downloads. Without a converter, office files
  download as before.

## [0.16.1] - 2026-10-26

### Added
- Tab in text works as in a word processor: it puts in a tab (Shift+Tab takes it back), and in a
  list it moves the item in a level (Shift+Tab moves it out). Tabs are kept in the PDF and Word
  exports.

## [0.16.0] - 2026-10-23

### Changed
- **Trellis Tools' look**: the header every module shares (Trellis Tools, then this module's icon and name,
  its tabs, the person and Log out), and the suite's palette - green for what you do, brown for structure,
  on warm paper-white - from static/trellis/trellis.css, copied in from the suite (design/sync.sh). Links to plasmids,
  stocks and seeds take the colour of the module they open; the Bookings box Booking's plum.
- Trellis Tools' small icons instead of emoji: page types, what other tools put into a day, links to plasmids,
  stocks and seeds, attachments, sharing and the tools of a page. Exports say "Attachment:" where they had 📎;
  what people wrote in their pages is left as it is.

## [0.15.1] - 2026-10-23

### Changed
- The suite it runs in is called Trellis Tools, as its About page and exports now say.

## [0.15.0] - 2026-10-23

### Changed
- Someone who has left (archived in the suite) keeps their notebook for their lab's leads, marked
  "(left)"; they are no longer offered to share with, and their bookings ahead are not shown.

## [0.14.0] - 2026-10-23

### Added
- **Bookings on the day.** A day's page shows the bookings in the Booking tool of whoever the notebook
  belongs to - those they made and those they are tagged in - with the time, the room or equipment,
  what for and who else. Live while the day is today or ahead (a booking moved or cancelled there moves
  or goes here); kept as they stood once the day is over. Under each, what was done with the time,
  written on the day. Today's page also lists the bookings coming up. Printed at the top of the day in
  PDF and Word exports. Needs the Booking tool's database (BOOKING_DATABASE_PATH, read-only).
- **A booking gives its day a page.** On opening the notebook, every day someone has a booking on (made
  or tagged in, from a month back to three months ahead) gets its page, if it had none. A page made this
  way stays if the booking is cancelled.

## [0.13.0] - 2026-10-23

### Added
- **Figures from the other tools go into a day.** Besides a virtual digest: from the Plasmid Editor,
  a plasmid map, a cloning product, a PCR, a designed primer pair and a sequencing read; from the
  MoClo Library Tool, a part, a plasmid and a cassette. Each comes with its pictures (several at a time) and
  what they show, and says on its heading, and in exports, where it came from.

## [0.12.0] - 2026-10-23

### Added
- **Virtual digests from the Plasmid Editor.** A digest's virtual gel and fragments, sent from the
  editor (📓 Add to notebook), go at the end of a day's page - started if needed - as a section: the
  gel as a gel photo with its wells numbered and named, and a table of the fragments with a column to
  tick off the bands seen on the real gel. Kept in the day's history as an import.

## [0.11.0] - 2026-10-23

### Added
- **Pages shared to work on together.** A lab member can share a page (or a day) - and everything
  under it - with people or labs of their chair group (👥 Share, on the page). Those it is shared with
  find it under "Shared with me", change it and the pages under it, and add pages under them; what
  they add stays in the owner's notebook, and the history keeps who changed what. They can also show
  it under a page of their own (⋯ › Show also under another page), as in Trilium: one page in both
  notebooks, so a change shows in both. Only the owner shares it on or deletes the shared page itself;
  a share reaches only the owner's own pages under it, never someone else's page shown there. The
  page says whom it is shared with, or who shared it. Without chair groups, a page is shared within
  the owner's lab(s).
- An open page is looked at again every 20 seconds and shown afresh when someone else saved it - not
  while it is being changed here.

### Changed
- A page or protocol shown in more than one place lists the places this person may see, and how many
  others there are; deleting a page no longer takes someone else's page shown under it along.

## [0.10.2] - 2026-10-20

### Added
- Links to Lab Stocks' plant material (GL-M-0001), found with the other stocks.

## [0.10.1] - 2026-10-19

### Added
- Links to Lab Stocks' chemicals (`GL-C-0003`), from `@` and the 🧫 Stock… button, as to its
  glycerol stocks and primers; they open the chemical's page, with its safety data sheet.
- Links to Lab Stocks' antibodies (`GL-A-0005`) in the same way.

## [0.10.0] - 2026-10-19

### Changed
- People can be in several labs: they see the protocols of all their labs and what is shared with
  any of them, and lead the labs they lead (reading their members' notebooks, changing their
  protocols). A new protocol belongs to its author's first lab.
- Plasmids to link follow the Plasmid Editor: always the owner's labs', every lab's once public.

## [0.9.0] - 2026-10-16

### Added
- **Number plants (or colonies, seedlings…) on a photo**, with the ① Number tool in the markup
  window. Click each one: it gets the next number, in the order clicked, and a row in a table beside
  the photo for a label and a note. Click a number to take it away; the rest renumber.
  - Saved, the photo becomes a numbered photo where it was in the page: the photo with its numbers,
    and the table beside it, like a gel's. Its labels can be changed in the page, and more spots
    numbered (✚ Number spots).
  - The numbers are not drawn into the photo, so numbering alone makes no marked-up copy; drawing
    does, as before. Exports draw the numbers on, with the table beside.
  - On a gel, ✏️ Mark up opens its lanes in the same window, numbered by rows as before.

## [0.8.0] - 2026-10-16

### Added
- **Mark up photos**: draw and write on a photo in the page.
  - Click a photo in the text (✏️ Mark up), or ✏️ beside it under Attachments, or ✏️ Mark up on a gel.
  - Tools: freehand pen, highlighter, arrows, lines, boxes, ellipses and text, in six colours and three
    sizes, a rubber that takes away a whole mark, Undo and Redo (Ctrl+Z, Ctrl+Y). Works with a mouse,
    a pen or a finger.
  - **The original photo is never changed.** The marked-up picture is a new attachment that takes its
    place in the page, and the original stays under Attachments. The marks are kept, so opening the
    picture again brings them back to change; saving again replaces the marked-up picture, not the
    original. Earlier versions of the page still show the picture as it was.

## [0.7.1] - 2026-10-16

### Fixed
- **Gels with more than one row of wells** (a comb at the top and more further down) were numbered
  left to right across all of them, mixing the rows. Lanes are now numbered row by row, top to
  bottom, and each row left to right. The table shows where each new row starts.

## [0.7.0] - 2026-10-16

### Added
- **Gel photos with their wells marked** (▥ Gel photo… in the Add bar). Choose a photo on the page or
  upload one, then click each well that was loaded.
  - Each click puts a number on the photo, and a row in a table beside it for the sample and a note.
  - Lanes are numbered row by row, top to bottom, each row left to right, whatever order they are
    clicked in.
  - Click a number to take it away; Mark wells adds more later.
  - Pointing at a lane's row lights up its number on the photo, and the other way round.
  - Exports show the photo with its numbers drawn on, and the lanes beside it. Sample names are
    found by search.

## [0.6.0] - 2026-10-16

### Added
- **Export** to PDF or Word, from any level of the tree: a page, a day, a month, a folder, a protocol,
  a whole notebook or the library, with everything under it (or the page alone).
  - PDF: a cover, contents with page numbers, and each page with who wrote it and when.
    - Photos are where they are in the text.
    - An attached PDF's pages are put in where it is attached.
    - Other files are embedded in the PDF; CSV, text and sequence files are printed too.
    - Tables show their worked-out numbers, ticks who made them and when.
  - Word (.docx), to edit: photos and an attached PDF's pages as pictures, and other files in a zip
    beside the document, linked from it.
  - Exports run in the background with their progress shown, and are kept for an hour.
- **Sharing notebooks.** A lab lead (or an administrator) can share a notebook of their lab with
  another lab or a person, who can then read, search and export it, under "Shared with me". It stays
  shared until the share is retracted.
- **Sharing protocols** with other labs, by whoever may change the protocol, until retracted.

### Changed
- **Protocols belong to their author's lab** and are seen by that lab only, unless shared. Protocols
  written before keep their author's lab. The protocols supplied with the notebook stay every lab's.
- The image includes Pango and fonts, for the PDFs.

## [0.5.0] - 2026-10-16

### Added
- **Links to Lab Stocks.** `@` in a page (or 🧫 Stock… in the Add bar) links a glycerol stock or
  primer. The link opens it in Lab Stocks, which lists the notebook pages that mention each stock.

## [0.4.1] - 2026-10-15

### Fixed
- Links to the Seed Bank open the right page for codes that start with a lab code (GL-S-0042), as
  well as older ones (S-0042).

## [0.4.0] - 2026-10-15

### Added
- **Links to the Seed Bank.** Type `@` in a page, or use 🌱 Seed… in the Add bar, to link a seed
  lot, plant or line from your lab's seed bank. The link opens it there, and the seed bank lists the
  notebook pages that mention each record.

## [0.3.0] - 2026-10-15

### Added
- **Photos and attachments**, as in Trilium, on pages and protocols.
  - Any kind of file: Word, PowerPoint, Excel, PDF, CSV, GenBank and SnapGene, archives, anything.
  - Add them with **📎 Attach…**, by pasting a screenshot into text, or by dropping files onto it.
  - PDFs open in the browser's own viewer. Office files download with their real type, so they open
    in Word, PowerPoint or Excel. Each kind of file has its own icon.
  - Photos show in the text; other files become download links. Every note lists its attachments.
  - The files are kept in the notebook's database, so the suite's backup includes them.
  - Who sees and adds them follows the note.
  - Only PNG, JPEG, GIF, WebP and BMP photos show in pages, and only real PDFs open in the viewer
    (checked by their contents). SVG, HTML and other files a browser could run as a page download as
    plain files, so nothing attached can run in the notebook.
  - Files are limited to 25 MB each.
  - A copy of a note gets its own copies of the attachments.
  - Removing one leaves the note's earlier versions intact.

## [0.2.0] - 2026-10-15

### Added
- **🗑 Deleted**, at the bottom of the sidebar. It lists deleted pages and protocols with where they
  were, who deleted them and when; View shows one, and Restore brings it back.
  - A restore brings back what was deleted with it, to its old place, or to the top when that place
    is deleted too.
  - Owners restore their own pages; a protocol's author, their lab lead or an admin restores it;
    administrators can restore anything.

## [0.1.1] - 2026-10-15

### Fixed
- The suite's backup could not copy the notebook's database, and so failed altogether: the notebook
  kept it in SQLite's WAL mode, which cannot be read from the backup's read-only mount. It now uses
  the ordinary journal, as the other tools do, and switches an existing database over when it starts.

## [0.1.0] - 2026-10-15

The first release: a digital lab notebook for the Gardiner Lab suite, designed
after Trilium Notes.

### Added
- **Notebooks and days.** Each person's own notebook, with "Start today" (or any date) filing a
  day page under its year and month.
- **Notes in a tree.** Notes are kept apart from their places in the tree, so a note can sit in
  several places. A ＋ beside each note adds a page under it, as in Trilium. Notes can be dragged,
  or moved with "Move to…".
- **Search.** The box at the top of the sidebar (Ctrl+K or /) searches titles and everything written
  in pages and protocols: text, table cells and steps. Matches are highlighted in context.
  `#label` or `#label=value` finds notes by their labels.
- **Protocols tab.** The library has a tab of its own, with search, folders, who wrote each protocol
  and how often it has been used, and "Use today" to put a protocol into today's page.
- **How to write a protocol (start here).** A protocol in the library that teaches by example.
  Each example is a working template:
  - a master mix that scales with the number of reactions;
  - a scaled column (LB plates);
  - a dilution calculator with formulas and a total row;
  - a run record with fill-in and tick-off cells;
  - a step list;
  - a formula cheat sheet.
- **Make a copy** (⋯ menu) of any protocol or page, as your own to change. Ticks are not copied.
- **Favourite protocols.** Star a protocol to list it in your sidebar. Favourites come first when
  you add a protocol to a page.
- **Protocol library.** Shared by everyone. A protocol is changed by its author, their lab's lead
  or an administrator. It is put into a day as the version used, and the protocol shows the days
  that used it.
- **Active tables.**
  - Scaling by the number of reactions.
  - Column and cell formulas, with A1 references, ranges and SUM/MIN/MAX/AVERAGE/ROUND/ABS/IF.
  - Fill-in cells.
  - Tick-off cells and steps, stamped with who and when by the server.
- **From MoClo.** The MoClo Golden Gate protocol in the library. Saved MoClo assemblies go into a
  page as reaction tables that work out DNA volumes from concentrations, as MoClo does.
- **Plasmid links.** `@` or the Plasmid button links plasmids from the Plasmid Editor's library,
  and clicking one opens it in the editor.
- **Labels and relations, links and backlinks.**
- **History.** A revision for every change, edits close together kept as one, any version
  restorable. A save from an out-of-date window is held back.
- **Access.** Lab leads read their lab's notebooks and administrators read all of them. Text is
  cleaned on the server, so no page can carry scripts to its readers.
