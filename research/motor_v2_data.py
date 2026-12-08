"""Offline Online English extraction. Neither a glyph nor a repaired typo identifies a motor cause."""

from collections import Counter, defaultdict
import csv
from hashlib import sha256
from itertools import pairwise
import math
from pathlib import Path
from random import Random
from statistics import mean, median, pstdev

PROMPT_SALT = 'adatype-v2:holdout-prompt:'
IGNORE = {'Shift', 'CapsLock', 'Enter'}
KEY_ALIASES = {'spacebar': ' ', 'space': ' ', 'backspace': 'Backspace',
               'shift': 'Shift', 'capslock': 'CapsLock', 'enter': 'Enter'}
KEY_POSITIONS = {key: (index + offset, row)
                 for row, (keys, offset) in enumerate(
                     [('qwertyuiop', 0), ('asdfghjkl', .25), ('zxcvbnm', .75)])
                 for index, key in enumerate(keys)}
MAX_INTERVAL_MS = 5000
BLOCK_GAP_MS = 2000
MIN_OPPORTUNITIES = 100
MIN_ERROR_EXAMPLES = 5
MIN_ASSOCIATION_ERRORS = 30
MIN_ASSOCIATION_PEOPLE = 20


def fingerprint(value):
    return sha256(value.encode('utf-8')).hexdigest()


def canonical_prompt(text):
    return ' '.join(text.casefold().split()).rstrip('.')


def comparison_text(text):
    """Text comparison only. The recorded release lacks reliable case in raw keys."""
    return text.casefold().rstrip('.')


def keyboard_distance(first, second):
    left, right = KEY_POSITIONS.get(first.casefold()), KEY_POSITIONS.get(second.casefold())
    return None if left is None or right is None else math.dist(left, right)


def operation(target, observed, start, stop, left, right):
    expected, typed = target[start:stop], observed[left:right]
    if expected == typed:
        return None
    distance = keyboard_distance(expected, typed)
    if not expected:
        neighbor = observed[max(0, left - 1):left] + observed[right:right + 1]
        kind = 'duplicate' if typed.isalpha() and typed in neighbor else 'insertion'
    elif not typed:
        kind = 'deletion'
    elif len(expected) == 2:
        kind = 'transposition'
    elif expected.casefold() == typed.casefold():
        kind = 'capitalization'
    else:
        kind = 'substitution'
    return {'kind': kind, 'start': start, 'stop': stop, 'observed_start': left,
            'observed_stop': right, 'expected': expected, 'observed': typed,
            'keyboard_distance': distance, 'adjacent': distance is not None and distance <= 1.25}


def align(target, observed, *, case_sensitive=False):
    """Unit-cost adjacent-transposition alignment with a capped count of optimal paths."""
    if not case_sensitive:
        target, observed = target.casefold(), observed.casefold()
    if target == observed:
        return {'distance': 0, 'unique': True, 'operations': []}

    width = len(observed) + 1
    scores = [list(range(width))] + [[0] * width for _ in target]
    counts = [[1] * width] + [[1] + [0] * (width - 1) for _ in target]
    for i, expected in enumerate(target, 1):
        row, previous = scores[i], scores[i - 1]
        row[0] = i
        for j, typed in enumerate(observed, 1):
            diagonal = previous[j - 1] + (expected != typed)
            deletion, insertion = previous[j] + 1, row[j - 1] + 1
            best = min(diagonal, deletion, insertion)
            swapped = (i >= 2 and j >= 2 and expected != typed
                       and target[i - 2] == typed and expected == observed[j - 2])
            transpose = scores[i - 2][j - 2] + 1 if swapped else i + j + 1
            best = min(best, transpose)
            row[j] = best
            counts[i][j] = min(2, (counts[i - 1][j - 1] if diagonal == best else 0)
                               + (counts[i - 1][j] if deletion == best else 0)
                               + (counts[i][j - 1] if insertion == best else 0)
                               + (counts[i - 2][j - 2] if transpose == best else 0))

    i, j = len(target), len(observed)
    edits = []
    while i or j:
        score = scores[i][j]
        if i and j and scores[i - 1][j - 1] + (target[i - 1] != observed[j - 1]) == score:
            left, right = i - 1, j - 1
        elif (i >= 2 and j >= 2 and target[i - 2:i] == observed[j - 2:j][::-1]
              and target[i - 1] != observed[j - 1] and scores[i - 2][j - 2] + 1 == score):
            left, right = i - 2, j - 2
        elif i and scores[i - 1][j] + 1 == score:
            left, right = i - 1, j
        else:
            left, right = i, j - 1
        item = operation(target, observed, left, i, right, j)
        if item:
            edits.append(item)
        i, j = left, right
    return {'distance': scores[-1][-1], 'unique': counts[-1][-1] == 1,
            'operations': list(reversed(edits))}


def read_folds(path):
    folds = {}
    with Path(path).open(encoding='utf-8-sig', newline='') as stream:
        for row in csv.DictReader(stream):
            person, fold = row['Participant_ID'], int(row['fold'])
            if not 0 <= fold <= 4 or folds.setdefault(person, fold) != fold:
                raise ValueError('The Online English split file must assign each participant to one fold')
    return folds


def read_medication(path):
    if path is None:
        return {}
    with Path(path).open(encoding='utf-8-sig', newline='') as stream:
        return {row['TypingID']: int(row['MEDICATED']) for row in csv.DictReader(stream)}


def stamp(value):
    try:
        time = float(value)
    except (TypeError, ValueError):
        return None
    return time if math.isfinite(time) else None


def stroke_order(row):
    _, down, up, sequence = row
    measured = down if down is not None else up
    return (measured if measured is not None else math.inf, sequence)


def stroke_rows(raw):
    ordered = sorted(raw, key=stroke_order)
    start = next((down for _, down, _, _ in ordered if down is not None), 0)
    return [{'id': f's{index}', 'key': key, 'index': index,
             'down': round(down - start, 6) if down is not None else None,
             'up': round(up - start, 6) if up is not None else None}
            for index, (key, down, up, _) in enumerate(ordered)]


def stroke_events(strokes):
    events = []
    for stroke in strokes:
        for direction in ('down', 'up'):
            time = stroke[direction]
            if time is not None:
                events.append({'id': f"{stroke['id']}:{direction}", 'stroke_id': stroke['id'],
                               'key': stroke['key'], 'kind': direction, 'ms': time})
    # A zero-length observed hold can have a paired down and up at the same recorded
    # time. Preserve that observation; the synthetic generator validates separately.
    events.sort(key=lambda event: event['ms'])
    events.append({'id': 'end', 'kind': 'boundary', 'key': 'EndAttempt',
                   'ms': events[-1]['ms'] if events else 0})
    return events


def glyphs(strokes):
    return ''.join(stroke['key'] for stroke in strokes)


def time_between(first, second, starts_at='down'):
    if first[starts_at] is None or second['down'] is None:
        return None
    difference = second['down'] - first[starts_at]
    return round(difference, 6) if difference >= 0 else None


def repeat_label(previous, current, label):
    gap = time_between(previous, current, 'up')
    if gap is None:
        return None
    return {'event_id': f"{current['id']}:down", 'label': label, 'gap_ms': gap,
            'provenance': 'intentional_proxy' if label == 'intentional' else 'accidental_candidate'}


def anchored_burst(target, stack, burst):
    """Find a uniquely anchored edit before a trailing delete/retype episode.

    The release can identify an erased stroke. It cannot always tell us whether a
    single wrong glyph replaced the intended glyph or was entered before it.
    Preserve duplicate evidence and require a matching suffix to classify other
    cases. A one-character wrong-key repair is an explicitly ambiguous candidate.
    """
    before, erased, backspaces, following = burst
    prefix = before[:len(before) - len(erased)]
    start = len(prefix)
    if not erased or len(erased) != len(backspaces) or start >= len(target):
        return None
    if stack[:start] != prefix or not target.startswith(glyphs(prefix)):
        return None
    removed, suffix = glyphs(erased), stack[start:]
    matched = []
    for current, wanted in zip(suffix, target[start:]):
        if current['key'] != wanted or current['index'] <= backspaces[-1]['index']:
            break
        matched.append(current)
    if not matched or not following or matched[0] != following[0]:
        return None

    if len(erased) == 1 and prefix and removed == prefix[-1]['key'] and removed != target[start]:
        aligned = {'kind': 'duplicate', 'start': start, 'stop': start,
                   'expected': '', 'observed': removed, 'adjacent': False, 'keyboard_distance': None}
        label = repeat_label(prefix[-1], erased[0], 'accidental')
        if erased[0]['index'] == prefix[-1]['index'] + 1 and label:
            labels = [label]
        else:
            labels = []
        replacement = []
    else:
        labels = []
        replacements = []
        for length in range(max(1, len(erased) - 1), min(len(matched), len(erased) + 1) + 1):
            replacement = matched[:length]
            expected = glyphs(replacement)
            result = align(expected, removed)
            # A no-op retype or a shared trailing anchor locates both sides of the edit.
            if removed == expected or (removed[-1] == expected[-1]
                                       and result['unique'] and result['distance'] == 1):
                replacements.append((replacement, result))
        if len(replacements) != 1:
            if len(erased) == 1 and removed != matched[0]['key']:
                result = operation(target, removed, start, start + 1, 0, 1)
                return {'kind': 'ambiguous', 'candidate_kind': result['kind'], 'removed': removed,
                        'inserted': matched[0]['key'], 'start': start, 'stop': start + 1,
                        'delay_ms': time_between(erased[-1], backspaces[0]), 'backspaces': len(backspaces),
                        'event_ids': [f"{stroke['id']}:down" for stroke in erased],
                        'labels': []}
            return None
        replacement, result = replacements[0]
        if result['operations']:
            aligned = result['operations'][0].copy()
            aligned['start'] += start
            aligned['stop'] += start
        else:
            aligned = {'kind': 'retyped_correct', 'start': start, 'stop': start + len(replacement),
                       'expected': glyphs(replacement), 'observed': removed,
                       'adjacent': False, 'keyboard_distance': None}
    return {
        **aligned, 'removed': removed, 'inserted': glyphs(replacement),
        'buffer_start': start, 'buffer_stop': start + len(replacement),
        'delay_ms': time_between(erased[-1], backspaces[0]), 'backspaces': len(backspaces),
        'event_ids': [f"{stroke['id']}:down" for stroke in erased],
        'erased_strokes': erased, 'labels': labels,
    }


def replay(target, typed, strokes):
    stack, bursts = [], []
    backspaces, unsupported = 0, set()
    current_burst = None
    for stroke in strokes:
        key = stroke['key']
        if key in IGNORE:
            continue
        if key == 'Backspace':
            if current_burst is None or current_burst[3]:
                current_burst = (stack[:], [], [], [])
                bursts.append(current_burst)
            _, erased, deletes, _ = current_burst
            deletes.append(stroke)
            backspaces += 1
            if stack:
                erased.insert(0, stack.pop())
        elif len(key) == 1 and key.isprintable():
            stack.append(stroke)
            if current_burst is not None:
                current_burst[3].append(stroke)
        else:
            unsupported.add(key)

    text = glyphs(stack)
    if text == typed.casefold():
        level = 'casefold'
    elif ' '.join(text.split()) == ' '.join(typed.casefold().split()):
        level = 'whitespace'
    else:
        level = None
    if unsupported or level is None:
        return {'status': 'unsupported' if unsupported else 'mismatch', 'unsupported': sorted(unsupported),
                'backspace_count': backspaces, 'replay_level': level, 'repairs': [], 'repeat_labels': []}

    reference = comparison_text(target)
    repairs = [anchored_burst(reference, stack, burst) for burst in bursts]
    complete = all(repair is not None and repair['kind'] != 'ambiguous' for repair in repairs)
    repairs = [repair for repair in repairs if repair is not None]
    repeat_labels = [label for repair in repairs for label in repair['labels']]
    for index, (previous, current) in enumerate(pairwise(stack), 1):
        if (current['key'] in KEY_POSITIONS and previous['key'] == current['key']
                and text[:index + 1] == reference[:index + 1]
                and current['index'] == previous['index'] + 1):
            label = repeat_label(previous, current, 'intentional')
            if label:
                repeat_labels.append(label)

    first, right = stack[:], len(stack) + 1
    for repair in sorted(repairs, key=lambda item: item.get('buffer_start', -1), reverse=True):
        if not complete:
            break
        start, stop = repair['buffer_start'], repair['buffer_stop']
        if stop > right or start == right:
            complete = False
            break
        first[start:stop] = repair['erased_strokes']
        right = start
    for repair in repairs:
        repair.pop('erased_strokes', None)
        repair.pop('labels', None)
    details = {'status': 'verified', 'replay_level': level, 'unsupported': [],
               'backspace_count': backspaces, 'repairs': repairs, 'repeat_labels': repeat_labels,
               'repair_bursts': len(bursts), 'first_text': glyphs(first) if complete else None,
               'first_strokes': [stroke['id'] for stroke in first] if complete else None,
               'surviving_strokes': [stroke['id'] for stroke in stack], 'replayed_text': text}
    return details


def mark_chronology(records):
    """Order a person's responses by observed starts and flag conflicting intervals."""
    by_person = defaultdict(list)
    for record in records:
        record['chronology_ambiguous'] = record['started_ms'] is None
        by_person[record['person']].append(record)
    for attempts in by_person.values():
        attempts.sort(key=lambda row: (row['started_ms'] is None, row['started_ms'], row['attempt']))
        for previous, current in pairwise(attempts):
            start = current['started_ms']
            if start is None:
                continue
            if previous['started_ms'] == start or previous['last_down_ms'] > start:
                previous['chronology_ambiguous'] = current['chronology_ambiguous'] = True
        for ordinal, row in enumerate(attempts):
            row['chronology_index'] = ordinal


def is_truncated(target, typed):
    reference, response = comparison_text(target), comparison_text(typed)
    return (not response or abs(len(reference) - len(response)) > 10
            or reference.startswith(response) and len(reference) - len(response) > 5)


def load(csv_path, folds_path, medication_path=None):
    """Group by the composite source response key and seal the canonical prompt holdout."""
    folds, medication = read_folds(folds_path), read_medication(medication_path)
    groups = {}
    with Path(csv_path).open(encoding='utf-8-sig', newline='') as stream:
        for sequence, row in enumerate(csv.DictReader(stream)):
            identity = row['participant_id'], row['response_id']
            target, typed, diagnosis = row['sentence_content'], row['response_content'], row['diagnosis']
            group = groups.setdefault(identity, (target, typed, diagnosis, []))
            if group[:3] != (target, typed, diagnosis) or diagnosis not in {'0', '1'}:
                raise ValueError('Online English has conflicting metadata in a composite response group')
            key = row['key']
            group[3].append((KEY_ALIASES.get(key.casefold(), key.casefold()),
                             stamp(row['keydown']), stamp(row['keyup']), sequence))
    prompts = {canonical_prompt(group[0]) for group in groups.values()}
    holdout = set(sorted(prompts, key=lambda prompt: fingerprint(PROMPT_SALT + prompt))[:3])
    records = []
    while groups:
        (raw_person, response), (target, typed, diagnosis, raw) = groups.popitem()
        fold, prompt = folds.get(raw_person), canonical_prompt(target)
        if fold is None or fold != 4 and prompt in holdout:
            split = 'excluded'
        elif fold == 4:
            split = 'test_unseen' if prompt in holdout else 'test_familiar'
        else:
            split = 'dev' if fold == 3 else 'fit'
        strokes = stroke_rows(raw)
        observed_downs = [down for _, down, _, _ in raw if down is not None]
        result = replay(target, typed, strokes)
        truncated = is_truncated(target, typed)
        result['replay_status'] = result['status']
        if truncated:
            result['status'] = 'truncated'
        first = result.get('first_text')
        records.append({
            **result, 'person': fingerprint('online-english/person/' + raw_person)[:20],
            'attempt': fingerprint('online-english/response/' + raw_person + '/' + response)[:20],
            'cohort': 'parkinsons' if diagnosis == '1' else 'control',
            'medicated': medication.get(raw_person) if diagnosis == '1' else None,
            'fold': fold, 'split': split, 'prompt': prompt, 'target': target, 'typed': typed,
            'started_ms': min(observed_downs, default=None), 'last_down_ms': max(observed_downs, default=None),
            'strokes': strokes, 'events': stroke_events(strokes),
            'case_observable': False, 'timing_provenance': 'published_interpolated_unmarked',
            'final_alignment': None if truncated else align(comparison_text(target), comparison_text(typed)),
            'first_alignment': None if truncated or first is None else align(
                comparison_text(target), comparison_text(first)),
        })
    mark_chronology(records)
    records.sort(key=lambda item: (item['person'], item['chronology_index']))
    verify_partitions(records)
    return records


def verify_partitions(records):
    people, prompts, attempts = defaultdict(set), defaultdict(set), set()
    for record in records:
        if record['attempt'] in attempts:
            raise ValueError('Duplicate release response')
        attempts.add(record['attempt'])
        split = record['split']
        if split != 'excluded':
            people[split].add(record['person'])
            prompts[split].add(record['prompt'])
    fit, dev = people['fit'], people['dev']
    test = people['test_familiar'] | people['test_unseen']
    if fit & dev or fit & test or dev & test:
        raise ValueError('Participant leakage into held-out evaluation')
    if (prompts['fit'] | prompts['dev'] | prompts['test_familiar']) & prompts['test_unseen']:
        raise ValueError('Canonical-prompt leakage into unseen-prompt evaluation')


def training_operations(record):
    """Resolve repeated glyph placement only when a repair provides a stroke anchor."""
    alignment = record.get('first_alignment')
    if record['status'] != 'verified' or alignment is None:
        return None
    if alignment['unique']:
        operations = alignment['operations']
    else:
        final = record.get('final_alignment')
        if not final or not final['unique']:
            return None
        repaired = [item for item in record['repairs'] if item['kind'] != 'retyped_correct']
        operations = [*final['operations'], *repaired]
        if len(operations) != alignment['distance']:
            return None
    return operations


def timing_blocks(record):
    """Retain contiguous pairs with the current hold and previous-to-current DD gap."""
    result, block = [], []
    previous = None
    for stroke in record['strokes']:
        down, up = stroke['down'], stroke['up']
        printable = len(stroke['key']) == 1 and stroke['key'].isascii() and stroke['key'].isprintable()
        valid = printable and down is not None and up is not None and 0 < up - down <= MAX_INTERVAL_MS
        gap = time_between(previous, stroke) if valid and previous is not None else None
        if gap is None or not 0 < gap <= BLOCK_GAP_MS:
            if len(block) >= 8:
                result.append(block)
            block = []
        else:
            block.append([round(up - down, 6), gap])
            if len(block) == 32:
                result.append(block)
                block = []
        previous = stroke if valid else None
    if len(block) >= 8:
        result.append(block)
    return result


def error_positions(operations, length):
    return {min(operation['start'], length - 1) for operation in operations} if length else set()


def empty_donor(person, cohort):
    return {'person': person, 'cohort': cohort, 'blocks': [], 'same_key': [], 'edits': {},
            'repairs': [], 'opportunities': 0, 'error_count': 0, 'verified_attempts': 0,
            'observed_repair_count': 0, 'rate': None, 'repair_rate': None, 'cluster_rate': None}


def people_estimates(records):
    donors = {}
    for record in records:
        identifier = record['person']
        donor = donors.setdefault(identifier, empty_donor(identifier, record['cohort']))
        donor['blocks'].extend(timing_blocks(record))
        if record['status'] != 'verified':
            continue
        donor['verified_attempts'] += 1
        donor['same_key'].extend(row['gap_ms'] for row in record['repeat_labels']
                                 if row['label'] == 'intentional')
        for repair in record['repairs']:
            if repair['kind'] not in {'ambiguous', 'retyped_correct'} and repair['delay_ms'] is not None:
                donor['repairs'].append({key: repair[key] for key in
                                         ('kind', 'expected', 'observed', 'removed', 'inserted',
                                          'delay_ms', 'backspaces')})
        operations = training_operations(record)
        if operations is None:
            continue
        donor['opportunities'] += len(comparison_text(record['target']))
        donor['error_count'] += len(operations)
        donor['observed_repair_count'] += sum(repair['kind'] != 'retyped_correct'
                                              for repair in record['repairs'])
        for item in operations:
            donor['edits'].setdefault(item['kind'], []).append([item['expected'], item['observed']])
    for donor in donors.values():
        gaps = [pair[1] for block in donor['blocks'] for pair in block]
        donor['pace_ms'] = median(gaps) if gaps else None
        donor['variation_ms'] = pstdev(gaps) if len(gaps) >= 2 else None
        if donor['opportunities'] >= MIN_OPPORTUNITIES:
            donor['rate'] = donor['error_count'] / donor['opportunities']
        if donor['error_count'] >= MIN_ERROR_EXAMPLES:
            donor['repair_rate'] = min(1, donor['observed_repair_count'] / donor['error_count'])
    return donors


def balanced(sequences, cap, rng):
    """Each contributor gets the same quota, with resampling for sparse contributors."""
    return [item for sequence in sequences if sequence
            for item in (rng.sample(sequence, cap) if len(sequence) >= cap
                         else rng.choices(sequence, k=cap))]


def pooled_estimate(donors, cohort, rng):
    group = [donor for donor in donors.values() if donor['cohort'] == cohort]
    pooled = empty_donor(f'pooled-{cohort}', cohort)
    pooled['blocks'] = balanced([donor['blocks'] for donor in group], 16, rng)
    pooled['same_key'] = balanced([donor['same_key'] for donor in group], 16, rng)
    pooled['repairs'] = balanced([donor['repairs'] for donor in group], 6, rng)
    for kind in sorted({kind for donor in group for kind in donor['edits']}):
        pooled['edits'][kind] = balanced([donor['edits'].get(kind, []) for donor in group], 6, rng)
    for key in ('rate', 'repair_rate', 'pace_ms', 'variation_ms'):
        values = [donor[key] for donor in group if donor[key] is not None]
        pooled[key] = mean(values) if values else None
    for key in ('opportunities', 'error_count', 'verified_attempts', 'observed_repair_count'):
        pooled[key] = sum(donor[key] for donor in group)
    return pooled


def adjacent_error_summary(records):
    people = defaultdict(Counter)
    for record in records:
        operations = training_operations(record)
        if operations is None:
            continue
        length = len(comparison_text(record['target']))
        errors = error_positions(operations, length)
        counts = people[record['person']]
        counts.update({'positions': length, 'errors': len(errors),
                       'previous_error': sum(pos < length - 1 for pos in errors),
                       'after_error': sum(pos - 1 in errors for pos in errors)})
    return people


def cluster_estimate(training, development):
    fit, dev = (adjacent_error_summary(records) for records in (training, development))
    by_person_fit = [count['after_error'] / count['previous_error'] for count in fit.values()
                     if count['previous_error']]
    independent = [count['errors'] / count['positions'] for count in fit.values() if count['positions']]
    by_person_dev = [count['after_error'] / count['previous_error'] for count in dev.values()
                     if count['previous_error']]
    target = mean(by_person_dev) if by_person_dev else None
    conditional = mean(by_person_fit) if by_person_fit else None
    baseline = mean(independent) if independent else None
    observed_pairs = sum(count['after_error'] for count in fit.values())
    observed_people = sum(count['after_error'] > 0 for count in fit.values())
    supported = (observed_pairs >= MIN_ASSOCIATION_ERRORS and observed_people >= MIN_ASSOCIATION_PEOPLE)
    selected = (supported and target is not None and abs(conditional - target) < abs(baseline - target))
    return {'selected': 'clustered' if selected else 'independent',
            'fit_adjacent_error_pairs': observed_pairs, 'fit_people_with_adjacent_errors': observed_people,
            'fit_same_opportunity_rate': conditional, 'fit_independent_rate': baseline,
            'development_adjacent_error_rate': target, 'development_people': len(by_person_dev),
            'fit_support_gate': supported}


def quartile_bucket(value, cutoffs):
    return sum(value > boundary for boundary in cutoffs) if value is not None else None


def cutoffs(values):
    values = sorted(values)
    return [values[len(values) * index // 4] for index in (1, 2, 3)] if values else []


def observed_features(records):
    for record in records:
        operations = training_operations(record)
        if operations is None:
            continue
        target = comparison_text(record['target'])
        location = error_positions(operations, len(target))
        distances = [item['keyboard_distance'] for item in operations if item['keyboard_distance'] is not None]
        lookup = {stroke['id']: stroke for stroke in record['strokes']}
        first = [lookup[identity] for identity in record.get('first_strokes') or []]
        timing = [time_between(left, right) for left, right in pairwise(first)]
        observed_gaps = [gap for gap in timing if gap is not None]
        speed = median(observed_gaps) if observed_gaps else None
        # Map intended positions to the first-pass strokes only when all offsets are unique.
        alignment = record['first_alignment']
        by_position = {}
        if alignment and alignment['unique']:
            offset, start = 0, 0
            for item in alignment['operations']:
                for index in range(start, item['start']):
                    by_position[index] = index + offset
                observed_width = item['observed_stop'] - item['observed_start']
                expected_width = item['stop'] - item['start']
                if observed_width == expected_width == 1:
                    by_position[item['start']] = item['observed_start']
                offset += observed_width - expected_width
                start = item['stop']
            for index in range(start, len(target)):
                by_position[index] = index + offset
        yield record, target, location, distances, first, by_position, speed


def association_samples(records, thresholds=None):
    samples = defaultdict(list)
    distance_buckets = defaultdict(Counter)
    for record, target, errors, distances, first, mapping, speed in observed_features(records):
        for distance in distances:
            distance_buckets[record['cohort']]['adjacent' if distance <= 1.25 else 'nonadjacent'] += 1
        for index, key in enumerate(target):
            observed_index = mapping.get(index)
            key_hold, gap = None, None
            if observed_index is not None and 0 <= observed_index < len(first):
                stroke = first[observed_index]
                key_hold = time_between(stroke, {'down': stroke['up']})
                if observed_index:
                    gap = time_between(first[observed_index - 1], stroke)
            values = {'key': key, 'transition': target[index - 1:index + 1] if index else None,
                      'speed': speed, 'hold': key_hold, 'gap': gap}
            for feature, value in values.items():
                if value is None:
                    continue
                if thresholds and feature in thresholds:
                    value = quartile_bucket(value, thresholds[feature])
                samples[record['cohort'], feature].append((record['person'], value, index in errors))
    return samples, dict(distance_buckets)


def feature_scores(training, development):
    counts, participants = defaultdict(Counter), defaultdict(set)
    for person, key, error in training:
        counts[key].update({'opportunities': 1, 'errors': int(error)})
        if error:
            participants[key].add(person)
    total = sum(count['opportunities'] for count in counts.values())
    if not total or not development:
        return {'development_participants': 0, 'selected': False}
    base = sum(count['errors'] for count in counts.values()) / total
    eligible = {key for key, entries in counts.items() if entries['errors'] >= MIN_ASSOCIATION_ERRORS
                and len(participants[key]) >= MIN_ASSOCIATION_PEOPLE}
    scores = defaultdict(list)
    for person, key, error in development:
        observed = counts[key]
        predicted = observed['errors'] / observed['opportunities'] if key in eligible else base
        scores[person].append(((error - base) ** 2, (error - predicted) ** 2))
    baseline = mean(mean(x for x, _ in rows) for rows in scores.values())
    conditioned = mean(mean(y for _, y in rows) for rows in scores.values())
    return {'fit_error_count': sum(count['errors'] for count in counts.values()),
            'qualified_bins': len(eligible), 'development_participants': len(scores),
            'development_pooled_brier': baseline, 'development_conditioned_brier': conditioned,
            'development_gain': baseline - conditioned,
            'passes_screen': bool(eligible and conditioned < baseline),
            'selected': False,
            'selection_note': 'Exploratory screen. v2 does not make causal timing dependencies from post-keyup '
                              'or between-person observational associations.'}


def associations(training, development):
    fit, distances_fit = association_samples(training)
    dev, distances_dev = association_samples(development)
    results = {}
    for cohort, feature in sorted(fit):
        first, later = fit[cohort, feature], dev[cohort, feature]
        if feature in ('speed', 'hold', 'gap'):
            boundaries = cutoffs([value for _, value, _ in first])
            first = [(person, quartile_bucket(value, boundaries), error) for person, value, error in first]
            later = [(person, quartile_bucket(value, boundaries), error) for person, value, error in later]
        results.setdefault(cohort, {})[feature] = feature_scores(first, later)
    return {'fit_and_development': results, 'substitution_distance_fit': distances_fit,
            'substitution_distance_development': distances_dev}


def fit(records, seed=677):
    """Learn participant-balanced donor profiles exclusively from fit rows."""
    training = [record for record in records if record['split'] == 'fit']
    development = [record for record in records if record['split'] == 'dev']
    donors = people_estimates(training)
    if not donors:
        raise ValueError('No fitting participants. Check the official participant folds and raw file.')
    rng = Random(seed)
    pooled = {}
    clusters = {}
    for cohort in ('control', 'parkinsons'):
        pooled[cohort] = pooled_estimate(donors, cohort, rng)
        clusters[cohort] = cluster_estimate([row for row in training if row['cohort'] == cohort],
                                            [row for row in development if row['cohort'] == cohort])
        if clusters[cohort]['selected'] == 'clustered':
            pooled[cohort]['cluster_rate'] = clusters[cohort]['fit_same_opportunity_rate']
    for donor in donors.values():
        fallback = pooled[donor['cohort']]
        donor['cluster_rate'] = fallback['cluster_rate']
        donor['fallbacks'] = [key for key in ('blocks', 'same_key', 'edits', 'repairs', 'rate', 'repair_rate')
                              if donor[key] is None or isinstance(donor[key], (list, dict)) and not donor[key]]
    diagnostics = {'clustering': clusters, 'associations': associations(training, development),
                   'cohort_fit': {cohort: {**{key: donor[key] for key in
                                           ('opportunities', 'error_count', 'verified_attempts', 'rate',
                                            'repair_rate', 'observed_repair_count')},
                                          'participants': sum(p['cohort'] == cohort for p in donors.values()),
                                          'same_key_proxy_participants': sum(
                                              bool(p['same_key']) and p['cohort'] == cohort for p in donors.values()),
                                          'timing_donor_participants': sum(
                                              bool(p['blocks']) and p['cohort'] == cohort for p in donors.values())}
                                  for cohort, donor in pooled.items()}}
    return {'donors': donors, 'pooled': pooled['parkinsons'], 'pooled_by_cohort': pooled, 'diagnostics': diagnostics}


def audit(records):
    counts, people = defaultdict(Counter), defaultdict(set)
    for record in records:
        group = record['split'], record['cohort']
        count = counts[group]
        people[group].add(record['person'])
        count.update({'responses': 1, 'source_strokes': len(record['strokes']),
                      'backspaces': record['backspace_count'],
                      'repair_bursts': record.get('repair_bursts', 0),
                      'observed_repair_candidates': len(record['repairs']),
                      'unobserved_downs': sum(stroke['down'] is None for stroke in record['strokes']),
                      'unobserved_ups': sum(stroke['up'] is None for stroke in record['strokes']),
                      'chronology_ambiguous': record['chronology_ambiguous'],
                      'first_pass_reconstructed': record.get('first_text') is not None})
        count[f"status_{record['status']}"] += 1
        for label in record['repeat_labels']:
            count[label['provenance']] += 1
        for repair in record['repairs']:
            count[f"repair_kind_{repair['kind']}"] += 1
        final, first = record['final_alignment'], record['first_alignment']
        if final:
            count['final_alignment_ties'] += not final['unique']
            count.update('final_' + item['kind'] for item in final['operations'])
            count['final_adjacent_substitution'] += sum(item['kind'] == 'substitution' and item['adjacent']
                                                         for item in final['operations'])
        if first:
            count['first_alignment_ties'] += not first['unique']
        known = training_operations(record)
        if known is not None:
            count['labeled_first_pass_attempts'] += 1
            count['eligible_opportunities'] += len(comparison_text(record['target']))
            count.update('first_' + item['kind'] for item in known)
    reserved = sorted({record['prompt'] for record in records if record['split'] == 'test_unseen'})
    return {'cohorts': {f'{split}/{cohort}': {'participants': len(people[split, cohort]), **count}
                        for (split, cohort), count in sorted(counts.items())},
            'prompt_partitions': {split: len({row['prompt'] for row in records if row['split'] == split})
                                  for split in ('fit', 'dev', 'test_familiar', 'test_unseen')},
            'heldout_prompt_hashes': [fingerprint(PROMPT_SALT + text) for text in reserved],
            'source': 'Dhir et al. Online English event CSV, OSF ew34b',
            'timing_provenance': 'missing paired timestamps were interpolated upstream without row flags',
            'physical_repeat_ground_truth': False,
            'case_observable_from_keys': False}
