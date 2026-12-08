"""Locate a media segment by observable sign components and ordered movement."""
import re
import unicodedata

CONFIRMED = 'practice_segment_located'
SHAPES = ('flat', 'hook', 'fist', 'pinch', 'spread', 'index', 'cup')
PLACES = ('neutral', 'face', 'chest', 'shoulder', 'side')
MOVES = ('up', 'down', 'inward', 'outward', 'arc', 'twist', 'contact', 'hold')
KINDS = ('course', 'reference')


def selected(value, menu, name):
    if value not in menu:
        raise ValueError(f'unrecognized {name}')
    return value


def movement(value, query=False):
    if not isinstance(value, list) or not 1 <= len(value) <= 12:
        raise ValueError('movement must contain 1–12 observed steps')
    allowed = (*MOVES, '?') if query else MOVES
    return tuple(selected(item, allowed, 'movement') for item in value)


def tags(value):
    from .journal import text
    if not isinstance(value, list) or not 1 <= len(value) <= 10:
        raise ValueError('labels must contain 1–10 gloss labels')
    result = []
    for item in value:
        stem = unicodedata.normalize('NFKC', text(item, 'gloss label', 38)).casefold()
        parts = re.findall(r'[^\W_]+', stem)
        if not parts:
            raise ValueError('gloss labels must contain a word')
        result.append(' '.join(parts))
    return sorted(set(result))


def clean(row):
    from .journal import identifier, integer
    start = integer(row.get('start_ms'), 0, 30 * 60 * 1000, 'start_ms')
    end = integer(row.get('end_ms'), 1, 30 * 60 * 1000, 'end_ms')
    if not 100 <= end - start <= 30000:
        raise ValueError('segment must last 100–30000 ms')
    return {'labels': tags(row.get('labels')), 'shape': selected(row.get('shape'), SHAPES, 'handshape'),
            'place': selected(row.get('place'), PLACES, 'location'), 'movement': movement(row.get('movement')),
            'variant': identifier(row.get('variant'), 'variant'), 'clip': identifier(row.get('clip'), 'clip'),
            'use': selected(row.get('use'), KINDS, 'use'), 'start_ms': start, 'end_ms': end}


def keys(item):
    result = {f'shape/{item["shape"]}', f'place/{item["place"]}'}
    result |= {f'gloss/{tag}' for tag in item['labels']}
    result |= {f'move/{step}' for step in item['movement']}
    result |= {f'pair/{a}/{b}' for a, b in zip(item['movement'], item['movement'][1:])}
    return result


def query(data):
    from .journal import identifier
    label = data.get('gloss')
    shape = data.get('shape')
    place = data.get('place')
    steps = movement(data['movement'], query=True) if data.get('movement') is not None else ()
    if label is not None:
        label = tags([label])[0]
    if shape is not None:
        selected(shape, SHAPES, 'handshape')
    if place is not None:
        selected(place, PLACES, 'location')
    if not any((label, shape, place, any(item != '?' for item in steps))):
        raise ValueError('at least one specific form or gloss cue is required')
    variant = data.get('variant')
    if variant is not None:
        identifier(variant, 'variant')
    use = data.get('use')
    if use:
        selected(use, KINDS, 'use')
    return {'gloss': label, 'shape': shape, 'place': place, 'movement': steps, 'variant': variant, 'use': use}


def terms(value):
    return [f'{name}/{value[name]}' for name in ('gloss', 'shape', 'place') if value[name]] + [
        f'move/{item}' for item in value['movement'] if item != '?'] + [
        f'pair/{a}/{b}' for a, b in zip(value['movement'], value['movement'][1:]) if '?' not in (a, b)]


def align(pattern, indexed):
    last = list(range(len(indexed) + 1))
    for position, needle in enumerate(pattern, 1):
        line = [position]
        for index, actual in enumerate(indexed, 1):
            cost = 0 if needle in ('?', actual) else 2
            line.append(min(last[index] + 1, line[index - 1] + 1, last[index - 1] + cost))
        last = line
    return last[-1]


def evaluate(hits, value):
    matches = []
    for hit, warnings in hits:
        row = hit.content
        if (value['variant'] and row['variant'] != value['variant']) or (value['use'] and row['use'] != value['use']):
            continue
        criteria = sum(value[name] is not None for name in ('gloss', 'shape', 'place'))
        fit = sum((value['gloss'] in row['labels'], value['shape'] == row['shape'], value['place'] == row['place']))
        distance = align(value['movement'], row['movement']) if value['movement'] else 0
        if fit < max(0, criteria - 1) or distance > 2 or (fit == 0 and not value['movement']):
            continue
        score = fit * 4 - (criteria - fit) * 3 - distance
        matches.append(dict(hit.evidence(), score=score, movement_cost=distance,
                            exact_cues=fit, expected_cues=criteria, warnings=warnings))
    matches.sort(key=lambda row: (-row['score'], row['variant'], row['clip'], row['start_ms'], row['id']))
    if not matches:
        outcome = 'no_described_sign_form'
    else:
        first = matches[0]
        tied = [item for item in matches if item['score'] == first['score']]
        observed = value['movement']
        if len({(item['variant'], item['clip'], item['start_ms']) for item in tied}) > 1:
            outcome = 'variant_confirmation_needed'
        elif (first['movement_cost'] or first['exact_cues'] != first['expected_cues'] or first['warnings']
              or '?' in observed or (not observed and first['exact_cues'] < 2)):
            outcome = 'partial_sign_description'
        else:
            outcome = CONFIRMED
    matches = matches[:12]
    return {'outcome': outcome, 'matches': matches, 'match_ids': [item['id'] for item in matches],
            'alignment': {'movement_steps': len(value['movement']), 'wildcards': value['movement'].count('?')}}


def inspect_timing(db, data):
    from .decisions import live_search
    result = live_search(db, data)
    groups = {}
    for row in result['matches']:
        groups.setdefault(row['clip'], []).append(row)
    collisions = []
    for clip, rows in sorted(groups.items()):
        active = []
        for current in sorted(rows, key=lambda row: (row['start_ms'], row['end_ms'], row['id'])):
            active = [row for row in active if row['end_ms'] > current['start_ms']]
            for row in active:
                end = min(row['end_ms'], current['end_ms'])
                if row['variant'] == current['variant'] and row['movement'] != current['movement']:
                    collisions.append({'clip': clip, 'from_ms': current['start_ms'], 'until_ms': end,
                                       'segments': [row['id'], current['id']]})
            active.append(current)
    return {'version': result['version'], 'overlap_conflicts': collisions, 'viewable_segments': result['match_ids']}
