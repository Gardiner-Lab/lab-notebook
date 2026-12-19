"""The notebook's JSON API, under /api."""

import json
from datetime import date
from functools import wraps

from urllib.parse import quote

from flask import Blueprint, Response, jsonify, request, send_file

from app import addons, attachments, chart, content, elab, exporting, importing, meetings, notes, palettes, people, projects, rspace, sources, todos, viewer

api = Blueprint('api', __name__)


def signed_in(view):
    @wraps(view)
    def wrapper(*args, **kwargs):
        person = people.current()
        if person is None:
            return jsonify({'error': 'Sign in through the lab suite first'}), 401
        try:
            return view(person, *args, **kwargs)
        except notes.Forbidden as exc:
            return jsonify({'error': str(exc)}), 403
        except (notes.NotFound, LookupError) as exc:
            return jsonify({'error': str(exc).strip("'")}), 404
        except notes.Stale as exc:
            return jsonify({'error': str(exc), 'stale': True, 'note': exc.note}), 409
        except ValueError as exc:
            return jsonify({'error': str(exc)}), 400
    return wrapper


def _body() -> dict:
    data = request.get_json(silent=True)
    return data if isinstance(data, dict) else {}


@api.get('/me')
@signed_in
def me(person):
    notebook = notes.notebook_root(person.username)
    # Each day they have a booking on gets its page, before the notebook is shown.
    notes.pages_for_bookings(person)
    # And this week's and next week's meetings they organise or are invited to (app/meetings.py).
    meetings.pages_for(person)
    return jsonify({'person': person.to_dict(),
                    # How people are shown: username -> display name, for those who set one.
                    'names': people.display_names(),
                    'notebook': notebook,
                    # A lab lead shares their notebook; anyone exports it.
                    'can_share_notebook': person.is_lab_lead,
                    'library': notes.library_root(),
                    'others': notes.notebooks(person),
                    # Pages others share with them to work on together.
                    'shared_pages': notes.shared_pages(person)})


@api.get('/notes/<note_id>')
@signed_in
def get_note(person, note_id):
    return jsonify({'note': notes.get(person, note_id)})


@api.put('/notes/<note_id>/bookings/<booking_id>')
@signed_in
def booking_note(person, note_id, booking_id):
    """What was done with a booking on this day."""
    notes.write_booking_note(person, note_id, booking_id, str(_body().get('text') or ''))
    return jsonify({'ok': True})


@api.post('/notes/<day_id>/todo')
@signed_in
def week_todo(person, day_id):
    """The to-do list of this day's week: made if there is none, under every day of the week."""
    return jsonify({'note': notes.get(person, todos.make(person, day_id))})


@api.post('/notes/<todo_id>/tasks/<item_id>/move')
@signed_in
def move_task(person, todo_id, item_id):
    """A task moved on to next week's to-do list."""
    next_id = todos.move_on(person, todo_id, item_id)
    return jsonify({'note': notes.get(person, todo_id), 'next': next_id})


@api.post('/notes/<note_id>/tasks/<item_id>/todo')
@signed_in
def action_item_to_todo(person, note_id, item_id):
    """A meeting's action item onto this person's to-do list of this week."""
    todo_id = todos.add_action_item(person, note_id, item_id)
    return jsonify({'note': notes.get(person, note_id), 'todo': todo_id})


@api.post('/notes/<todo_id>/tasks/<item_id>/back')
@signed_in
def bring_task_back(person, todo_id, item_id):
    """A task moved on, back on this week's list."""
    todos.bring_back(person, todo_id, item_id)
    return jsonify({'note': notes.get(person, todo_id)})


@api.get('/meetings')
@signed_in
def list_meetings(person):
    """The meetings they organise or are invited to, and whom they may invite."""
    return jsonify({'meetings': meetings.mine(person), 'invitable': meetings.invitable(person),
                    'repeats': meetings.REPEATS})


@api.post('/meetings')
@signed_in
def create_meeting(person):
    return jsonify({'meeting': meetings.create(person, _body())}), 201


@api.get('/meetings/<meeting_id>')
@signed_in
def get_meeting(person, meeting_id):
    return jsonify({'meeting': meetings.get(person, meeting_id)})


@api.put('/meetings/<meeting_id>')
@signed_in
def update_meeting(person, meeting_id):
    return jsonify({'meeting': meetings.update(person, meeting_id, _body())})


@api.get('/meetings/week')
@signed_in
def meetings_week(person):
    """The week of meetings from ?start= (a date in the week; this week when left out), for the Meetings tab."""
    raw = request.args.get('start', '').strip()
    try:
        start = date.fromisoformat(raw) if raw else meetings.today()
    except ValueError:
        raise ValueError('start must be YYYY-MM-DD')
    return jsonify(meetings.week(person, start))


@api.post('/meetings/<meeting_id>/dates/<day>')
@signed_in
def meeting_page(person, meeting_id, day):
    """A date's page, made now if it is not yet."""
    try:
        when = date.fromisoformat(day)
    except ValueError:
        raise ValueError('The date must be YYYY-MM-DD')
    return jsonify({'note': notes.get(person, meetings.page_for(person, meeting_id, when))})


@api.post('/meetings/<meeting_id>/end')
@signed_in
def end_meeting(person, meeting_id):
    """No more after today."""
    return jsonify({'meeting': meetings.end(person, meeting_id)})


# --- projects (app/projects.py) ---------------------------------------------------------

@api.get('/projects')
@signed_in
def list_projects(person):
    return jsonify({'projects': projects.mine(person), 'invitable': projects.invitable(person)})


@api.post('/projects')
@signed_in
def create_project(person):
    return jsonify({'project': projects.create(person, _body())}), 201


@api.get('/projects/pick')
@signed_in
def pick_from_projects(person):
    """The work packages and tasks of their projects, to put one on a page."""
    return jsonify({'projects': projects.pickable(person)})


@api.get('/projects/tasks')
@signed_in
def find_tasks(person):
    """The tasks of their projects matching ?q=, to tag one with @."""
    return jsonify({'tasks': projects.taggable(person, request.args.get('q', ''))})


@api.get('/projects/section')
@signed_in
def project_section(person):
    """A task or work package as a section for a page (?kind=task|workpackage&id=...)."""
    return jsonify({'section': projects.section(person, request.args.get('kind', ''), request.args.get('id', ''))})


@api.get('/projects/<project_id>')
@signed_in
def get_project(person, project_id):
    return jsonify({'project': projects.get(person, project_id)})


@api.post('/projects/<project_id>/gantt.pdf')
@signed_in
def gantt_pdf(person, project_id):
    """The Gantt chart the page drew (an SVG, in 'svg') as a PDF, with a table of the tasks."""
    pdf = projects.gantt_pdf(person, project_id, str(_body().get('svg') or ''))
    response = Response(pdf, mimetype='application/pdf')
    response.headers['Content-Disposition'] = 'attachment; filename="gantt.pdf"'
    response.headers['Cache-Control'] = 'private, no-store'
    return response


@api.put('/projects/<project_id>')
@signed_in
def update_project(person, project_id):
    return jsonify({'project': projects.update(person, project_id, _body())})


@api.delete('/projects/<project_id>')
@signed_in
def delete_project(person, project_id):
    projects.delete(person, project_id)
    return jsonify({'ok': True})


@api.post('/projects/<project_id>/members')
@signed_in
def add_project_member(person, project_id):
    return jsonify({'project': projects.add_member(person, project_id, str(_body().get('username') or ''))}), 201


@api.delete('/projects/<project_id>/members/<username>')
@signed_in
def remove_project_member(person, project_id, username):
    return jsonify({'project': projects.remove_member(person, project_id, username)})


@api.post('/projects/<project_id>/workpackages')
@signed_in
def add_workpackage(person, project_id):
    return jsonify({'project': projects.add_workpackage(person, project_id, _body())}), 201


@api.put('/workpackages/<wp_id>')
@signed_in
def update_workpackage(person, wp_id):
    return jsonify({'project': projects.update_workpackage(person, wp_id, _body())})


@api.delete('/workpackages/<wp_id>')
@signed_in
def delete_workpackage(person, wp_id):
    return jsonify({'project': projects.delete_workpackage(person, wp_id)})


@api.get('/workpackages/<wp_id>')
@signed_in
def get_workpackage(person, wp_id):
    return jsonify({'workpackage': projects.workpackage_ref(person, wp_id)})


@api.get('/tasks/<task_id>')
@signed_in
def get_task(person, task_id):
    return jsonify({'task': projects.task_ref(person, task_id)})


@api.get('/workpackages/<wp_id>/discussed')
@signed_in
def workpackage_discussed(person, wp_id):
    return jsonify({'discussed': projects.workpackage_discussed(person, wp_id)})


@api.post('/projects/<project_id>/tasks')
@signed_in
def add_task(person, project_id):
    return jsonify(projects.add_task(person, project_id, _body())), 201


@api.put('/tasks/<task_id>')
@signed_in
def update_task(person, task_id):
    return jsonify(projects.update_task(person, task_id, _body()))


@api.delete('/tasks/<task_id>')
@signed_in
def delete_task(person, task_id):
    return jsonify(projects.delete_task(person, task_id))


@api.get('/notes/<note_id>/children')
@signed_in
def get_children(person, note_id):
    return jsonify({'children': notes.children(person, note_id, previews=request.args.get('previews') == '1')})


@api.post('/notes')
@signed_in
def create_note(person):
    data = _body()
    note_id = notes.create(person, str(data.get('parent_id') or ''), str(data.get('title') or ''),
                           str(data.get('type') or 'page'), data.get('content'))
    note = notes.get(person, note_id)
    rspace.nudge(note.get('owner'))
    return jsonify({'note': note}), 201


@api.put('/notes/<note_id>')
@signed_in
def save_note(person, note_id):
    data = _body()
    note = notes.save(person, note_id, data.get('title'), data.get('content'), data.get('base_version'))
    # A page kept in step with RSpace goes there soon after it is saved (app/rspace.py).
    rspace.nudge(note.get('owner'))
    return jsonify({'note': note})


@api.post('/notes/<note_id>/copy')
@signed_in
def copy_note(person, note_id):
    return jsonify({'note': notes.get(person, notes.copy(person, note_id))}), 201


@api.delete('/notes/<note_id>')
@signed_in
def delete_note(person, note_id):
    notes.delete(person, note_id)
    rspace.nudge(person.username)
    return jsonify({'ok': True})


@api.post('/notes/<note_id>/attachments')
@signed_in
def add_attachments(person, note_id):
    files = [(f.filename or 'file', f.read(attachments.MAX_BYTES + 1)) for f in request.files.getlist('file')]
    return jsonify({'attachments': attachments.add(person, note_id, files)}), 201


@api.post('/notes/<note_id>/attachments/copy')
@signed_in
def copy_attachments(person, note_id):
    ids = _body().get('ids')
    return jsonify(attachments.copy_some(person, ids if isinstance(ids, list) else [], note_id))


@api.post('/notes/<parent_id>/import')
@signed_in
def import_notes(person, parent_id):
    """
    Notes exported from elsewhere (Markdown, HTML, text, Evernote .enex; loose, in a zip, or a
    folder chosen whole) put under this page with their folders kept (app/importing.py). A
    file's place in a chosen folder comes as the ``path`` sent beside it, in the same order.
    """
    uploads = request.files.getlist('file')
    paths = request.form.getlist('path')
    files = [((paths[i] if i < len(paths) and paths[i] else f.filename) or 'file', f.read())
             for i, f in enumerate(uploads)]
    result = importing.run(person, parent_id, files, (request.form.get('name') or '').strip() or None)
    return jsonify(result), 201


@api.get('/elab/protocols')
@signed_in
def elab_protocols(person):
    """The protocols in the lab's eLabJournal, for choosing which to import; nothing is imported by listing."""
    return jsonify(elab.protocols(person))


@api.post('/elab/import')
@signed_in
def elab_import(person):
    """The chosen eLab protocols into the lab's library; one imported before is brought up to date in place."""
    return jsonify(elab.run(person, _body().get('ids') or [])), 201


@api.get('/rspace')
@signed_in
def rspace_status(person):
    """
    The person's own RSpace connection as the notebook reads it from Lab Stocks (never the key), and how
    their pages stand: in step, waiting, in conflict, held, failed. The connection itself is made and
    changed in Lab Stocks, which the page asks directly.
    """
    rspace.remember(person.username, request.args.get('origin') or '', request.args.get('tz') or '')
    return jsonify(rspace.status(person))


@api.post('/rspace/sync')
@signed_in
def rspace_sync(person):
    """Sync now: a round for this person, started beside the request; GET /rspace says how it went."""
    rspace.remember(person.username, _body().get('origin') or '', _body().get('tz') or '')
    rspace.sync_now(person.username)
    return jsonify({'started': True}), 202


@api.get('/rspace/folders')
@signed_in
def rspace_folders(person):
    """The folders and notebooks of the person's RSpace Workspace, to choose which come in."""
    parent = request.args.get('parent')
    return jsonify(rspace.folders(person, int(parent) if parent and parent.isdigit() else None))


@api.post('/rspace/deletions')
@signed_in
def rspace_deletions(person):
    """Many pages deleted here at once: delete their documents in RSpace too, or keep them there."""
    body = _body()
    only = [str(n) for n in body['notes']] if isinstance(body.get('notes'), list) else None
    return jsonify({'pages': rspace.decide_deletions(person, str(body.get('action') or ''), only)})


@api.post('/notes/<note_id>/rspace')
@signed_in
def rspace_decide(person, note_id):
    """What its owner chooses for a page in conflict with, or held from, its document in RSpace."""
    rspace.decide(person, note_id, str(_body().get('action') or ''))
    return jsonify({'note': notes.get(person, note_id) if _alive(note_id) else None})


@api.get('/notes/<note_id>/rspace/compare')
@signed_in
def rspace_compare(person, note_id):
    """A page beside its document in RSpace as each reads now, what differs marked: to choose between them."""
    return jsonify(rspace.compare(person, note_id))


@api.post('/rspace/held/<int:doc_id>')
@signed_in
def rspace_held(person, doc_id):
    """
    A document held because it may be here already: 'link' it to the page named (note), or 'import'
    it as a page of its own. Done on the next round, which this starts; GET /rspace says how it went.
    """
    body = _body()
    kept = rspace.decide_held(person, doc_id, str(body.get('action') or ''), str(body.get('note') or '') or None)
    return jsonify({'kept': kept})


def _alive(note_id: str) -> bool:
    from app.db import connect
    with connect() as conn:
        return conn.execute('SELECT 1 FROM notes WHERE id = ? AND deleted_at IS NULL', (note_id,)).fetchone() is not None


@api.get('/chart/palettes')
@signed_in
def chart_palettes(person):
    """
    The colour sets a chart can take, for the chart editor: {sets: the suite's and ColorBrewer's, with their
    colours for 1 to 8 plotted columns; mine: the person's own, [{id, name, colors, shared}]; lab: those
    others in their lab have shared, [{id, name, colors, owner, by}]; in_lab: whether they have a lab to share with}.
    """
    return jsonify({'sets': palettes.table(content.MAX_SERIES), 'mine': palettes.mine(person), 'lab': palettes.lab(person),
                    'in_lab': bool(person.lab_ids)})


@api.post('/chart/palettes')
@signed_in
def save_chart_palette(person):
    """Keep a colour set of one's own, {name, colors, shared?}; under the name of one already kept, it replaces that."""
    body = _body()
    kept = palettes.save(person, body.get('name'), body.get('colors'), shared=_shared(body))
    return jsonify({'set': kept, 'mine': palettes.mine(person)}), 201


def _shared(body: dict):
    """Whether a colour set is to be shared with the lab: true, false, or None when the request does not say."""
    return bool(body['shared']) if isinstance(body.get('shared'), bool) else None


@api.put('/chart/palettes/<set_id>')
@signed_in
def change_chart_palette(person, set_id):
    """Change a colour set of one's own: {name, colors, shared?}, shared to share it with one's lab or stop."""
    body = _body()
    return jsonify({'set': palettes.save(person, body.get('name'), body.get('colors'), set_id, shared=_shared(body)),
                    'mine': palettes.mine(person)})


@api.delete('/chart/palettes/<set_id>')
@signed_in
def remove_chart_palette(person, set_id):
    palettes.remove(person, set_id)
    return jsonify({'mine': palettes.mine(person)})


@api.get('/notes/<note_id>/charts/<chart_id>/r.zip')
@signed_in
def chart_for_r(person, note_id, chart_id):
    """A saved chart's table as a CSV and its R code as chart.R, zipped, to open in RStudio."""
    import io
    name, data = notes.r_download(person, note_id, chart_id)
    response = send_file(io.BytesIO(data), mimetype='application/zip', as_attachment=True, download_name=name)
    response.headers['X-Content-Type-Options'] = 'nosniff'
    response.headers['Cache-Control'] = 'private, no-store'
    return response


@api.post('/chart')
@signed_in
def draw_chart(person):
    """
    A chart of a table, as the page has it now (saved or not): {svg, points}. Nothing is read
    or kept: the table comes with the request, so this shows only what the person already has.
    """
    body = _body()
    return jsonify(chart.draw(body.get('table'), body.get('chart')))


@api.get('/attachments/<att_id>')
@signed_in
def get_attachment(person, att_id):
    found = attachments.fetch(person, att_id)
    if request.args.get('view') is not None:
        viewed = _viewed(found)
        if viewed is not None:
            return viewed
    shown = (found['inline'] or found['preview']) and request.args.get('download') is None
    name = quote(found['filename'])
    response = Response(found['data'], mimetype=attachments.sent_as(found['mime']))
    response.headers['Content-Disposition'] = (f"{'inline' if shown else 'attachment'}; "
                                               f"filename*=UTF-8''{name}")
    # Never read as anything but what it is, and never run as a page. A PDF is
    # shown by the browser's own viewer, which a sandbox would block.
    response.headers['X-Content-Type-Options'] = 'nosniff'
    response.headers['Content-Security-Policy'] = ("default-src 'none'" if found['preview'] and shown
                                                    else "default-src 'none'; sandbox")
    response.headers['Cache-Control'] = 'private, max-age=86400'
    response.headers['ETag'] = found['sha256']
    if found['mime'] in attachments.VIDEO_TYPES:
        # A video is played from parts of it (Range), which Safari insists on.
        response.make_conditional(request, accept_ranges=True, complete_length=len(found['data']))
    return response


def _viewed(found):
    """A file shown in the browser: an office file as a PDF, a text file as plain text; None to send it as it is."""
    name = quote(found['filename'])
    text = viewer.as_text(found['kind'], found['data'])
    if text is not None:
        response = Response(text, mimetype='text/plain')
        response.headers['Content-Security-Policy'] = "default-src 'none'; sandbox"
    elif viewer.converted(found['kind']):
        try:
            pdf = viewer.as_pdf(found['sha256'], found['filename'], found['mime'], found['data'])
        except viewer.ViewerError as exc:
            return Response(f"{found['filename']} cannot be shown here: {exc}. Download it to open it in its program.",
                            status=502, mimetype='text/plain')
        response = Response(pdf, mimetype='application/pdf')
        response.headers['Content-Security-Policy'] = "default-src 'none'"
        name += '.pdf'
    else:
        return None
    response.headers['Content-Disposition'] = f"inline; filename*=UTF-8''{name}"
    response.headers['X-Content-Type-Options'] = 'nosniff'
    response.headers['Cache-Control'] = 'private, max-age=86400'
    return response


@api.get('/attachments/<att_id>/markup')
@signed_in
def get_markup(person, att_id):
    return jsonify(attachments.marked(person, att_id))


@api.get('/attachments/<att_id>/pages/<int:index>')
@signed_in
def markup_page(person, att_id, index):
    """A page of a PDF, as a picture for the mark-up editor to draw on."""
    response = Response(attachments.page_picture(person, att_id, index), mimetype='image/png')
    response.headers['Cache-Control'] = 'private, max-age=86400'
    return response


@api.post('/attachments/<att_id>/markup')
@signed_in
def save_markup(person, att_id):
    picture = request.files.get('picture')
    data = picture.read(attachments.MAX_BYTES + 1) if picture else b''
    return jsonify({'attachment': attachments.mark_up(person, att_id, data, request.form.get('marks', '[]'))}), 201


@api.delete('/attachments/<att_id>')
@signed_in
def remove_attachment(person, att_id):
    attachments.remove(person, att_id)
    return jsonify({'ok': True})


@api.get('/deleted')
@signed_in
def list_deleted(person):
    return jsonify({'deleted': notes.deleted(person)})


@api.get('/deleted/<note_id>')
@signed_in
def get_deleted(person, note_id):
    return jsonify({'note': notes.deleted_note(person, note_id)})


@api.post('/deleted/<note_id>/restore')
@signed_in
def restore_deleted(person, note_id):
    restored = notes.undelete(person, note_id)
    # Shown as its owner or the library sees it; if it is not theirs to open, only that it came back.
    try:
        return jsonify({'note': notes.get(person, restored)})
    except notes.Forbidden:
        return jsonify({'note': None, 'restored': restored})


@api.post('/branches/<branch_id>/move')
@signed_in
def move_branch(person, branch_id):
    data = _body()
    notes.move(person, branch_id, str(data.get('parent_id') or ''), data.get('position'))
    return jsonify({'ok': True})


@api.delete('/branches/<branch_id>')
@signed_in
def remove_branch(person, branch_id):
    notes.remove_placement(person, branch_id)
    return jsonify({'ok': True})


@api.post('/notes/<note_id>/placements')
@signed_in
def add_placement(person, note_id):
    notes.place_also(person, note_id, str(_body().get('parent_id') or ''))
    return jsonify({'note': notes.get(person, note_id)}), 201


@api.post('/notes/<note_id>/attributes')
@signed_in
def add_attribute(person, note_id):
    data = _body()
    attr = notes.add_attribute(person, note_id, str(data.get('type') or 'label'),
                               str(data.get('name') or ''), str(data.get('value') or ''))
    return jsonify({'attribute': attr}), 201


@api.delete('/attributes/<attr_id>')
@signed_in
def remove_attribute(person, attr_id):
    notes.remove_attribute(person, attr_id)
    return jsonify({'ok': True})


@api.get('/notes/<note_id>/revisions')
@signed_in
def list_revisions(person, note_id):
    return jsonify(notes.revisions(person, note_id))


@api.get('/notes/<note_id>/revisions/<int:number>')
@signed_in
def get_revision(person, note_id, number):
    return jsonify({'revision': notes.revision(person, note_id, number)})


@api.post('/notes/<note_id>/revisions/<int:number>/restore')
@signed_in
def restore_revision(person, note_id, number):
    return jsonify({'note': notes.restore(person, note_id, number)})


@api.post('/days')
@signed_in
def start_day(person):
    raw = str(_body().get('date') or '').strip()
    try:
        when = date.fromisoformat(raw) if raw else None
    except ValueError:
        raise ValueError('date must be YYYY-MM-DD')
    return jsonify({'note': notes.get(person, notes.day(person, when))}), 201


@api.post('/days/import')
@signed_in
def import_to_day(person):
    """
    A section from another tool - a figure and what it shows, such as a virtual
    digest or a plasmid map - put at the end of a day's page: form fields
    `section` (JSON) and `date` (YYYY-MM-DD, today when left out), and the
    `picture` files it shows, named in it 'picture', 'picture-2', ... in order.
    """
    try:
        section = json.loads(request.form.get('section') or '')
    except ValueError:
        raise ValueError('section must be JSON')
    raw = (request.form.get('date') or '').strip()
    try:
        when = date.fromisoformat(raw) if raw else None
    except ValueError:
        raise ValueError('date must be YYYY-MM-DD')
    pictures = [(f.filename or 'picture.png', f.read(attachments.MAX_BYTES + 1))
                for f in request.files.getlist('picture')]
    day_id = notes.import_to_day(person, section, pictures, when)
    return jsonify({'note': notes.get(person, day_id)}), 201


@api.get('/search')
@signed_in
def search(person):
    types = [t for t in request.args.get('types', '').split(',') if t]
    return jsonify({'notes': notes.search(person, request.args.get('q', ''), types or None,
                                          editable=request.args.get('editable') == '1',
                                          own=request.args.get('own') == '1')})


@api.get('/protocols')
@signed_in
def list_protocols(person):
    return jsonify({'protocols': notes.protocols(person, request.args.get('q', ''))})


@api.get('/favorites')
@signed_in
def list_favorites(person):
    return jsonify({'favorites': notes.favorites(person)})


@api.put('/favorites/<note_id>')
@signed_in
def add_favorite(person, note_id):
    notes.set_favorite(person, note_id, True)
    return jsonify({'favorites': notes.favorites(person)})


@api.delete('/favorites/<note_id>')
@signed_in
def remove_favorite(person, note_id):
    notes.set_favorite(person, note_id, False)
    return jsonify({'favorites': notes.favorites(person)})


@api.post('/protocols/<protocol_id>/use')
@signed_in
def use_protocol(person, protocol_id):
    """Use a protocol as a new page under `parent_id`, or under today's page when none is given."""
    parent = str(_body().get('parent_id') or '').strip() or None
    return jsonify({'note': notes.get(person, notes.use_protocol(person, protocol_id, parent))}), 201


@api.get('/protocols/<protocol_id>/snapshot')
@signed_in
def protocol_snapshot(person, protocol_id):
    return jsonify({'section': notes.protocol_snapshot(person, protocol_id)})


@api.get('/plasmids')
@signed_in
def find_plasmids(person):
    return jsonify({'plasmids': sources.plasmids(person, request.args.get('q', ''))})


@api.get('/mentions')
@signed_in
def find_mentions(person):
    """The notes linking to another tool's record (?type=track&id=...) that this person may open."""
    return jsonify({'notes': notes.linked_to(person, request.args.get('type', ''), request.args.get('id', ''))})


@api.get('/moclo/reactions')
@signed_in
def moclo_reactions(person):
    return jsonify({'saved': sources.saved_reactions(person)})


@api.get('/moclo/reactions/<item_id>/section')
@signed_in
def moclo_reaction_section(person, item_id):
    return jsonify({'section': sources.reaction_section(person, item_id)})


@api.get('/notes/<note_id>/shares')
@signed_in
def list_shares(person, note_id):
    return jsonify(notes.shares(person, note_id))


@api.post('/notes/<note_id>/shares')
@signed_in
def add_share(person, note_id):
    data = _body()
    return jsonify(notes.share(person, note_id, str(data.get('target_type') or ''),
                               str(data.get('target') or ''))), 201


@api.delete('/shares/<share_id>')
@signed_in
def remove_share(person, share_id):
    return jsonify(notes.unshare(person, share_id))


@api.post('/notes/<note_id>/export')
@signed_in
def start_export(person, note_id):
    data = _body()
    job = exporting.start(person, note_id, fmt=str(data.get('format') or 'pdf'),
                          children=data.get('children') is not False,
                          timezone=str(data.get('timezone') or ''), origin=str(data.get('origin') or ''),
                          base=request.script_root)
    return jsonify({'job': job}), 202


@api.get('/exports/<job_id>')
@signed_in
def export_status(person, job_id):
    return jsonify({'job': exporting.status(person, job_id)})


@api.get('/exports/<job_id>/file')
@signed_in
def export_file(person, job_id):
    found = exporting.result(person, job_id)
    response = send_file(found['path'], mimetype=found['mime'], as_attachment=True,
                         download_name=found['filename'])
    response.headers['X-Content-Type-Options'] = 'nosniff'
    response.headers['Cache-Control'] = 'private, no-store'
    return response


# --- add-ons --------------------------------------------------------------------------
# Programs on people's own computers that add to their notebook (app/addons.py). Only
# these routes are open to an add-on, and they are open to nothing else.

def _addon():
    addon_id = addons.calling_addon()
    if not addons.valid_id(addon_id):
        raise notes.Forbidden('This is for add-ons connected on the suite\'s dashboard')
    return addon_id


@api.get('/addons/hello')
@signed_in
def addon_hello(person):
    return jsonify(addons.hello(person, _addon()))


@api.get('/addons/targets')
@signed_in
def addon_targets(person):
    _addon()
    return jsonify(addons.targets(person, request.args.get('q', '')))


@api.post('/addons/entries')
@signed_in
def addon_entry(person):
    """An entry from an add-on: form field `entry` (JSON) and its `file` parts (app/addons.py)."""
    addon_id = _addon()
    try:
        entry = json.loads(request.form.get('entry') or '')
    except ValueError:
        raise ValueError('entry must be JSON')
    uploads = [(f.filename or 'file', f.read(attachments.MAX_BYTES + 1)) for f in request.files.getlist('file')]
    added = addons.add_entry(person, addon_id, entry, uploads)
    # A page kept in step with RSpace goes there soon after an add-on adds to it, as after a save.
    rspace.nudge(notes.get(person, added['page']).get('owner'))
    return jsonify(added), 201
