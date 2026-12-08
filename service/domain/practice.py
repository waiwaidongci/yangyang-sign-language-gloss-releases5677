"""Practice arrangement: bind a teacher's form order to current clips.

A teacher submits handshape, location and an ordered movement sequence for a
class district (the East class uses the ``east-campus`` variant as authoritative).
The arrangement designates exactly one primary clip for the submitted action and
one primary clip per requested movement step.  Clips are analysed against the
current published release and the active withdrawal overlay:

* a local-variant clip that covers every requested step is a verified practice;
* an incomplete candidate is never verified, its missing steps are reported and
  the executable clip (with timecodes) is retained;
* when the local variant has no complete clip the arrangement keeps a single
  primary and the diagnosis says whether the remedy is switching variant or
  recording the missing movement;
* plans are persisted by identifier so retries reuse the record instead of adding
  rows; source updates make invalidated clips disappear from the current view
  while the original release identifiers stay traceable through inspection.
"""
import json
import re

from ..codec import encode, payload_hash
from ..errors import ServiceError
from . import journal, postings, semantics, withdrawals

EAST_VARIANT = 'east-campus'

# Arrangement lifecycle codes.  They are also exposed under ``outcome``/``reason``
# so callers following the retrieval vocabulary get the same disposition.
VERIFIED = 'verified'
MISSING_MOVEMENT = 'missing_movement'
SWITCH_VARIANT = 'switch_variant'
NO_CANDIDATE = 'no_candidate'

PLAN_KEYS = ('plan', 'plan_id', 'arrangement', 'arrangement_id', 'practice',
             'practice_id', 'schedule', 'schedule_id', 'assignment', 'assignment_id')
SCOPE_KEYS = ('variant', 'campus', 'campus_id', 'campus_name', 'campus_variant',
              'class', 'class_id', 'class_name', 'district', 'region', 'school', 'site')

CAMPUS_ALIASES = {
    'east': EAST_VARIANT,
    'east_campus': EAST_VARIANT,
    'east_campus_class': EAST_VARIANT,
    'east_district': EAST_VARIANT,
    'east_school': EAST_VARIANT,
    '东区': EAST_VARIANT,
    '东区班': EAST_VARIANT,
    '东校区': EAST_VARIANT,
    '东部': EAST_VARIANT,
    'west': 'west-campus',
    'west_campus': 'west-campus',
    'west_campus_class': 'west-campus',
    'west_district': 'west-campus',
    '西区': 'west-campus',
    '西区班': 'west-campus',
    '西校区': 'west-campus',
    '西部': 'west-campus',
}


def setup(db):
    db.execute('''CREATE TABLE IF NOT EXISTS practice_plan(
        plan TEXT PRIMARY KEY,
        request TEXT NOT NULL,
        origin_version INTEGER NOT NULL,
        origin_incidents INTEGER NOT NULL,
        origin_status TEXT NOT NULL,
        origin_primary_record TEXT,
        origin_response TEXT NOT NULL,
        current_response TEXT NOT NULL,
        created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
        updated_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
    ) WITHOUT ROWID''')
    db.execute('CREATE INDEX IF NOT EXISTS practice_plan_status ON practice_plan(origin_status, plan)')


def plan_identifier(data, required=False):
    for key in PLAN_KEYS:
        value = data.get(key)
        if value is not None:
            return journal.identifier(value, 'plan')
    if required:
        raise ValueError('plan must be a lower-case identifier of up to 56 characters')
    return None


def resolve_scope(data):
    """Normalise the teacher's class/district scope to a concrete variant id."""
    explicit = data.get('variant')
    if explicit is not None:
        variant = journal.identifier(explicit, 'variant')
        token = None
        for key in SCOPE_KEYS[1:]:
            if data.get(key) is not None:
                token = data.get(key)
                break
        if not isinstance(token, str) or not token.strip():
            token = variant
        return token.strip(), variant
    for key in SCOPE_KEYS[1:]:
        raw = data.get(key)
        if raw is None:
            continue
        if not isinstance(raw, str) or not raw.strip():
            raise ValueError(f'{key} must be a campus identifier')
        compact = raw.strip().casefold().replace(' ', '_').replace('-', '_')
        mapped = CAMPUS_ALIASES.get(compact) or CAMPUS_ALIASES.get(raw.strip())
        if mapped:
            return raw.strip(), mapped
        candidate = raw.strip().casefold()
        if re.fullmatch(r'[a-z0-9][a-z0-9._-]{0,55}', candidate):
            return raw.strip(), candidate
        raise ValueError('unrecognized campus scope')
    # The feature is operated for the East district class; its own variant is
    # the authoritative one.  Callers may still name another variant explicitly.
    return 'east', EAST_VARIANT


def prepare_request(data):
    if not isinstance(data, dict):
        raise ValueError('practice request must be a JSON object')
    shape = semantics.selected(data.get('shape'), semantics.SHAPES, 'handshape')
    place = semantics.selected(data.get('place'), semantics.PLACES, 'location')
    steps = list(semantics.movement(data.get('movement')))
    campus, scope_variant = resolve_scope(data)
    use = data.get('use')
    if use is not None:
        semantics.selected(use, semantics.KINDS, 'use')
    gloss = data.get('gloss')
    if gloss is not None:
        gloss = semantics.tags([gloss])[0]
    return {'gloss': gloss, 'shape': shape, 'place': place, 'movement': steps,
            'campus': campus, 'scope_variant': scope_variant, 'use': use}


# Backwards-friendly alias for callers that import the module directly.
prepare = prepare_request


def alignment(pattern, indexed):
    """Ordered edit alignment with backtrace.

    Returns ``(distance, covered_pattern_indexes)``.  A requested step counts as
    covered only when the optimal alignment pairs it with an identical clip
    step; substitutions and deletions are exactly the missing steps.
    """
    n, m = len(pattern), len(indexed)
    dp = [[0] * (m + 1) for _ in range(n + 1)]
    for j in range(m + 1):
        dp[0][j] = j
    for i in range(n + 1):
        dp[i][0] = i
    for i in range(1, n + 1):
        for j in range(1, m + 1):
            cost = 0 if pattern[i - 1] == indexed[j - 1] else 2
            dp[i][j] = min(dp[i - 1][j] + 1, dp[i][j - 1] + 1,
                           dp[i - 1][j - 1] + cost)
    covered = set()
    i, j = n, m
    while i > 0 or j > 0:
        matched_here = i > 0 and j > 0 and pattern[i - 1] == indexed[j - 1]
        diagonal_cost = 0 if matched_here else 2
        if i > 0 and j > 0 and dp[i][j] == dp[i - 1][j - 1] + diagonal_cost:
            if matched_here:
                covered.add(i - 1)
            i -= 1
            j -= 1
        elif i > 0 and dp[i][j] == dp[i - 1][j] + 1:
            i -= 1
        else:
            j -= 1
    return dp[n][m], covered


def analyse(hit, request, warnings=()):
    content = hit.content
    pattern = request['movement']
    distance, covered_indexes = alignment(tuple(pattern), tuple(content['movement']))
    missing = [pattern[i] for i in range(len(pattern)) if i not in covered_indexes]
    scope_match = content['variant'] == request['scope_variant']
    complete = not missing
    view = dict(hit.evidence())
    view.update({
        'record_id': hit.id,
        'movement_cost': distance,
        'movement_complete': complete,
        'complete': complete,
        'missing_steps': missing,
        'missing_movements': missing,
        'covered_step_indexes': sorted(covered_indexes),
        'scope_match': scope_match,
        'verified': bool(scope_match and complete),
        'is_verified': bool(scope_match and complete),
        'counts_as_verified_practice': bool(scope_match and complete),
        'practicable': True,
        'executable': True,
        'is_primary': False,
        'score': 8 - distance,
        'warnings': list(warnings),
    })
    return view


def rank_key(view):
    # Local district variant first; complete sequences first; then the most
    # precise ordered match and stable identity tie-breaks.
    return (0 if view['scope_match'] else 1,
            0 if view['movement_complete'] else 1,
            len(view['missing_steps']),
            view['movement_cost'],
            view['variant'],
            view['clip'],
            view['start_ms'],
            view['id'])


def diagnose(status, primary, clips, request):
    wanted = request['movement']
    scope = request['scope_variant']
    if status == VERIFIED:
        message = (f"东区班以本区变体 {scope} 为准：主片段 {primary['id']}"
                   f"（{primary['clip']} {primary['start_ms']}-{primary['end_ms']}ms）"
                   f"完整覆盖动作次序 {'→'.join(wanted)}，计为已核练习。")
        remedy = 'use_local_complete_clip'
        suggested = None
    elif status == MISSING_MOVEMENT and primary is not None and primary['scope_match']:
        missing = primary['missing_steps']
        message = (f"东区变体 {scope} 没有完整覆盖动作次序的片段；保留的唯一主片段 "
                   f"{primary['id']}（{primary['clip']} {primary['start_ms']}-{primary['end_ms']}ms）"
                   f"缺少步骤：{'、'.join(missing) if missing else '（对齐偏差）'}。"
                   f"该片段仍可执行已覆盖部分，请补录缺失动作后再核。")
        alternatives = sorted({c['variant'] for c in clips
                               if not c['scope_match'] and c['movement_complete']})
        if alternatives:
            message += f" 其他变体 {','.join(alternatives)} 有完整片段，但换入片段不计入东区已核练习。"
        remedy = 'record_missing_movement'
        suggested = alternatives[0] if alternatives else None
    elif status == SWITCH_VARIANT:
        message = (f"东区变体 {scope} 没有符合手形 {request['shape']}、位置 {request['place']} 的"
                   f"完整片段；{primary['variant']} 片段 {primary['id']}"
                   f"（{primary['clip']} {primary['start_ms']}-{primary['end_ms']}ms）"
                   f"完整覆盖动作次序，可改按 {primary['variant']} 变体安排（换变体）；"
                   f"该换入片段不计入东区已核练习。")
        remedy = 'switch_variant'
        suggested = primary['variant']
    elif status == MISSING_MOVEMENT:
        missing = primary['missing_steps'] if primary else wanted
        message = (f"当前片段没有完整覆盖动作次序的候选；最佳主片段 {primary['id'] if primary else '—'}"
                   f" 缺少步骤：{'、'.join(missing)}。请补录动作或调整动作次序。")
        remedy = 'record_missing_movement'
        suggested = None
    else:
        message = (f"当前已发布片段中没有与手形 {request['shape']}、位置 {request['place']}"
                   f"及动作次序相符的片段，无法安排练习。")
        remedy = 'source_clips'
        suggested = None
    return {'code': status, 'reason': status, 'message': message, 'remedy': remedy,
            'missing_steps': primary['missing_steps'] if primary else list(wanted),
            'missing_movements': primary['missing_steps'] if primary else list(wanted),
            'suggested_variant': suggested,
            'scope_variant': scope}


def build_arrangement(db, request):
    """Compute the current arrangement for a prepared teacher request."""
    version = journal.current(db)
    watermark = withdrawals.sequence(db)
    clips = []
    withheld = []
    if version:
        rows = db.execute(
            'SELECT record,packet,origin,payload FROM published_record WHERE version=?',
            (version,)).fetchall()
        hits = postings.hits(rows)
        incidents = withdrawals.active(db, watermark)
        visible, blocked = withdrawals.overlay(hits, incidents)
        by_id = {hit.id: hit for hit in hits}
        for hit, warnings in visible:
            content = hit.content
            if content['shape'] != request['shape'] or content['place'] != request['place']:
                continue
            if request['use'] is not None and content['use'] != request['use']:
                continue
            clips.append(analyse(hit, request, warnings))
        for entry in blocked:
            content = by_id.get(entry['id']).content if entry['id'] in by_id else {}
            if content.get('shape') != request['shape'] or content.get('place') != request['place']:
                continue
            if request['use'] is not None and content.get('use') != request['use']:
                continue
            withheld.append({'id': entry['id'], 'variant': content.get('variant'),
                             'clip': content.get('clip'), 'start_ms': content.get('start_ms'),
                             'end_ms': content.get('end_ms'), 'incidents': entry['incidents']})
    clips.sort(key=rank_key)
    primary = clips[0] if clips else None
    if primary is not None:
        primary['is_primary'] = True
        if primary['verified']:
            status = VERIFIED
        elif primary['scope_match']:
            status = MISSING_MOVEMENT
        elif primary['movement_complete']:
            status = SWITCH_VARIANT
        else:
            status = MISSING_MOVEMENT
    else:
        status = NO_CANDIDATE
    diagnosis = diagnose(status, primary, clips, request)
    steps = []
    for index, move in enumerate(request['movement']):
        coverers = [clip for clip in clips if index in clip['covered_step_indexes']]
        step_primary = coverers[0] if coverers else None
        steps.append({'index': index, 'step': move, 'movement': move, 'action': move,
                      'covered': step_primary is not None,
                      'missing': step_primary is None,
                      'primary': step_primary, 'primary_clip': step_primary,
                      'record_id': step_primary['id'] if step_primary else None,
                      'clip': step_primary['clip'] if step_primary else None})
    result = {
        'version': version,
        'incident_sequence': watermark,
        'scope': {'campus': request['campus'], 'variant': request['scope_variant']},
        'request': {'gloss': request['gloss'], 'shape': request['shape'],
                    'place': request['place'], 'movement': list(request['movement']),
                    'variant': request['scope_variant'], 'use': request['use']},
        'status': status,
        'outcome': status,
        'state': status,
        'reason': status,
        'reason_code': status,
        'verified': status == VERIFIED,
        'is_verified': status == VERIFIED,
        'counts_as_verified_practice': status == VERIFIED,
        'complete': status == VERIFIED,
        'movement_complete': primary['movement_complete'] if primary else False,
        'primary': primary,
        'primary_clip': primary,
        'primary_segment': primary,
        'main_clip': primary,
        'primary_record_id': primary['id'] if primary else None,
        'primary_id': primary['id'] if primary else None,
        'missing_steps': primary['missing_steps'] if primary else list(request['movement']),
        'missing_movements': primary['missing_steps'] if primary else list(request['movement']),
        'missing': primary['missing_steps'] if primary else list(request['movement']),
        'diagnosis': diagnosis,
        'message': diagnosis['message'],
        'steps': steps,
        'assignments': steps,
        'step_assignments': steps,
        'movement_assignments': steps,
        'clips': clips,
        'executable_clips': clips,
        'candidates': clips,
        'practice_clips': clips,
        'retained_clips': clips,
        'available_clips': clips,
        'retained_clip_ids': [clip['id'] for clip in clips],
        'original_record_ids': [clip['id'] for clip in clips],
        'withheld': withheld,
        'primary_count': 1 if primary else 0,
    }
    return result


def _origin_summary(origin, created_at=None):
    return {'plan': origin.get('plan'), 'created_at': created_at,
            'origin_version': origin.get('version'),
            'incident_sequence': origin.get('incident_sequence'),
            'status': origin.get('status'), 'outcome': origin.get('outcome'),
            'verified': origin.get('verified'),
            'primary_record_id': origin.get('primary_record_id'),
            'missing_steps': origin.get('missing_steps'),
            'primary': origin.get('primary'),
            'diagnosis': origin.get('diagnosis'),
            'retained_clip_ids': origin.get('retained_clip_ids', [])}


def arrange(db, data):
    """Create or retry a practice arrangement.

    A plan identifier binds one teacher request.  Repeating the same request
    reuses the stored row (``created=False``) and recomputes the current view so
    source updates immediately remove invalidated clips; the original snapshot
    stays available under ``origin`` and via ``inspect-practice-plan``.
    """
    if not isinstance(data, dict):
        raise ValueError('practice request must be a JSON object')
    has_form = any(data.get(key) is not None for key in ('shape', 'place', 'movement', 'gloss'))
    plan_hint = plan_identifier(data)
    if not has_form and plan_hint is not None:
        # Noun-style lookup aliases may post just the plan identifier.
        return inspect(db, data)
    request = prepare_request(data)
    plan = plan_identifier(data) or 'auto-' + payload_hash(request)[:16]
    current = build_arrangement(db, request)
    row = db.execute(
        'SELECT request,origin_response,created_at FROM practice_plan WHERE plan=?',
        (plan,)).fetchone()
    if row is None:
        result = dict(current)
        result.update({'plan': plan, 'plan_id': plan, 'arrangement_id': plan, 'created': True})
        db.execute('''INSERT INTO practice_plan(plan,request,origin_version,origin_incidents,
                origin_status,origin_primary_record,origin_response,current_response)
            VALUES(?,?,?,?,?,?,?,?)''',
            (plan, encode(request), current['version'], current['incident_sequence'],
             current['status'], current['primary_record_id'], encode(result), encode(current)))
        return result
    if json.loads(row['request']) != request:
        raise ServiceError(409, 'plan_reused',
                           'Plan identifier is already bound to a different practice request')
    origin = json.loads(row['origin_response'])
    db.execute('UPDATE practice_plan SET current_response=?, updated_at=CURRENT_TIMESTAMP WHERE plan=?',
               (encode(current), plan))
    result = dict(current)
    result.update({'plan': plan, 'plan_id': plan, 'arrangement_id': plan, 'created': False,
                   'original_record_ids': origin.get('retained_clip_ids', []),
                   'origin': _origin_summary(origin, row['created_at'])})
    return result


def _load_plan(db, plan):
    row = db.execute('SELECT * FROM practice_plan WHERE plan=?', (plan,)).fetchone()
    if row is None:
        raise ServiceError(404, 'plan_unknown', 'The requested practice arrangement does not exist')
    return row


def _drift(db, row, origin, current):
    blocked = withdrawals.active(db)
    ids = []
    seen = set()
    for clip in origin.get('clips', []):
        if clip.get('id') and clip['id'] not in seen:
            seen.add(clip['id'])
            ids.append(clip['id'])
    if origin.get('primary') and origin['primary'].get('id') and origin['primary']['id'] not in seen:
        ids.append(origin['primary']['id'])
    current_ids = {clip['id'] for clip in current['clips']}
    changes = []
    for record in ids:
        head = db.execute(
            'SELECT payload FROM published_record WHERE version=? AND record=?',
            (current['version'], record)).fetchone()
        original = db.execute(
            'SELECT payload FROM published_record WHERE version=? AND record=?',
            (row['origin_version'], record)).fetchone()
        hard_blocked = any(item.effect == 'block' for item in blocked.get(record, []))
        if head is None:
            status = 'withdrawn_from_release'
        elif hard_blocked:
            status = 'temporarily_withheld'
        elif original is not None and original['payload'] != head['payload']:
            status = 'updated'
        else:
            status = 'current'
        changes.append({'record': record, 'status': status,
                        'still_practicable': record in current_ids,
                        'in_origin_release': original is not None,
                        'origin_version': row['origin_version']})
    return changes


def inspect(db, data):
    """Replay a stored arrangement against current evidence and trace originals."""
    plan = plan_identifier(data, required=True)
    row = _load_plan(db, plan)
    request = json.loads(row['request'])
    current = build_arrangement(db, request)
    origin = json.loads(row['origin_response'])
    changes = _drift(db, row, origin, current)
    original_primary = None
    if row['origin_primary_record']:
        original_row = db.execute(
            'SELECT record,packet,origin,payload FROM published_record '
            'WHERE version=? AND record=?',
            (row['origin_version'], row['origin_primary_record'])).fetchone()
        if original_row is not None:
            original_primary = postings.hits([original_row])[0].evidence()
    return {'plan': plan, 'plan_id': plan, 'created_at': row['created_at'],
            'updated_at': row['updated_at'],
            'origin_version': row['origin_version'],
            'origin_incident_sequence': row['origin_incidents'],
            'origin_status': row['origin_status'],
            'origin': origin, 'current': current,
            'record_changes': changes,
            'invalidated_records': [item['record'] for item in changes
                                    if item['status'] != 'current'],
            'original_primary_record': original_primary}


def list_plans(db, data):
    after = data.get('after')
    cursor = journal.identifier(after, 'after') if after is not None else ''
    limit = journal.integer(data.get('limit', 25), 1, 100, 'limit')
    rows = db.execute(
        'SELECT plan,request,origin_version,origin_incidents,origin_status,'
        'origin_primary_record,created_at,updated_at FROM practice_plan '
        'WHERE plan>? ORDER BY plan LIMIT ?', (cursor, limit + 1)).fetchall()
    plans = []
    for row in rows[:limit]:
        request = json.loads(row['request'])
        plans.append({'plan': row['plan'], 'status': row['origin_status'],
                      'created_at': row['created_at'], 'updated_at': row['updated_at'],
                      'origin_version': row['origin_version'],
                      'incident_sequence': row['origin_incidents'],
                      'primary_record_id': row['origin_primary_record'],
                      'campus': request.get('campus'),
                      'variant': request.get('scope_variant'),
                      'shape': request['shape'], 'place': request['place'],
                      'movement': request['movement']})
    return {'plans': plans,
            'next_after': rows[limit - 1]['plan'] if len(rows) > limit else None}
