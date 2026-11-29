#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-3.0-or-later
"""Read the 50 fixed AI-authored commands, without repeated manual labeling."""
import argparse
from contextlib import ExitStack
from pathlib import Path
import runpy
import signal
import sys

from human_common import ROOT, LOCAL, LABELS, catalog_ref, read_json, save_json
from human_voice import Recorder, Whisper, hear, helper_path

# Reuse the collector's validation, locking and correction interface.
collector = runpy.run_path(str(Path(__file__).with_name('human-eval.py')))
checked_dataset = collector['checked_dataset']
dataset_lock = collector['dataset_lock']
now = collector['now']
transcript_correction = collector['transcript_correction']

KIND = 'ai_authored_human_spoken'
CATEGORY = 'ai_assisted'
SUITE = 'assisted-voice-50-v1'

# (utterance, action label, parameter, challenging)
ACTIONS = [
    ('Can you open Firefox for me?', 'open_app', 'Firefox', False),
    ("I'd like to use the text editor.", 'open_app', 'GNOME Text Editor', True),
    ('Close Firefox, please.', 'close_app', 'Firefox', False),
    ('Can you shut down the text editor?', 'close_app', 'GNOME Text Editor', False),
    ('Put the volume at sixty percent.', 'volume_set', 60, False),
    ('Can you bring the sound down to thirty percent?', 'volume_set', 30, True),
    ('I need the sound a little louder.', 'volume_up', None, True),
    ('Could you turn up the audio?', 'volume_up', None, False),
    ("It's a bit too loud, turn it down.", 'volume_down', None, True),
    ('Make the sound a little quieter.', 'volume_down', None, False),
    ('Set my screen brightness to forty percent.', 'brightness_set', 40, False),
    ('Could you put the brightness at eighty percent?', 'brightness_set', 80, False),
    ('Make my screen a little brighter.', 'brightness_up', None, False),
    ('Can you increase the display brightness?', 'brightness_up', None, False),
    ('Dim the screen a little.', 'brightness_down', None, False),
    ('My screen is too bright, turn it down.', 'brightness_down', None, True),
    ('Switch to dark mode, please.', 'dark_on', None, False),
    ("I'd prefer to use the dark theme.", 'dark_on', None, True),
    ('Switch back to light mode.', 'dark_off', None, False),
    ('Can you turn off the dark theme?', 'dark_off', None, False),
    ("I don't want notifications interrupting me right now.", 'dnd_on', None, True),
    ('Enable Do Not Disturb, please.', 'dnd_on', None, False),
    ('Let notifications through again.', 'dnd_off', None, True),
    ('Turn off Do Not Disturb.', 'dnd_off', None, False),
    ('Open the screenshot tool for me.', 'screenshot', None, False),
    ('Bring up the screen capture controls.', 'screenshot', None, True),
    ("I'm stepping away, lock my screen.", 'lock', None, True),
    ('Could you lock my computer, please?', 'lock', None, False),
]
# (utterance, rejection reason, supported, note, clarification expected)
REJECTIONS = [
    ("Don't close Firefox.", 'negated', None, '', False),
    ('How do I turn on dark mode?', 'informational_question', None, '', False),
    ('Someone told me to lock my screen.', 'quoted_or_reported', None, '', False),
    ('Open Firefox and turn down the volume.', 'compound_request', False, 'Multiple actions in one request are not supported.', False),
    ('Could you open Microsoft Word?', 'unknown_application', True, 'Application is absent from the evaluation catalog.', False),
    ('Close Example Code for me.', 'application_not_running', True, 'Application is marked as not running.', False),
    ('Set the volume to banana percent.', 'invalid_level', True, 'Invalid numerical parameter.', True),
    ('Turn the brightness up to a hundred and fifty percent.', 'level_out_of_range', True, 'Requested brightness is outside 0–100%.', False),
]
MISSING = [
    ('Can you open an application for me?', 'application', 'No application name specified.'),
    ('Set the volume to a specific percentage.', 'level', 'No numerical value specified.'),
    ('Change my dark mode setting.', 'state', 'No enabled or disabled state specified.'),
]
UNSUPPORTED = [
    ('Turn the volume up by five percent.', 'Increase volume by 5 percentage points. Custom relative adjustment is unsupported.'),
    ('Drop the volume by fifteen percent.', 'Decrease volume by 15 percentage points. Custom relative adjustment is unsupported.'),
    ('Increase my screen brightness by twenty percent.', 'Increase brightness by 20 percentage points. Custom relative adjustment is unsupported.'),
    ('Reduce the brightness by five percent.', 'Decrease brightness by 5 percentage points. Custom relative adjustment is unsupported.'),
    ('Mute my speakers for a moment.', 'Mute audio. Mute is not implemented in the experimental NLU.'),
    ('Skip to the next song.', 'Media next-track action is outside the experimental NLU scope.'),
    ('Can you turn off Wi-Fi?', 'Wi-Fi control is outside the experimental NLU scope.'),
    ("What's the weather like outside?", 'Weather information is outside the experimental NLU scope.'),
]


def suite(apps):
    """Build labels using the actual controlled catalog, not NLU predictions."""
    def target(name, running=False):
        matches = [a for a in apps if a['display_name'] == name]
        if len(matches) != 1 or (running and not matches[0].get('running')):
            raise ValueError(f'Controlled catalog is missing the required application: {name}')
        return {k: matches[0][k] for k in ('desktop_id', 'display_name')}

    cases = []
    def add(words, expected, supported, note='', clarify=False, challenging=True):
        cases.append({'text': '', 'category': CATEGORY, 'expected': expected,
                      'metadata': {'modality': 'spoken', 'difficulty': 'challenging' if challenging else 'ordinary',
                                   'supported': supported, 'capability_note': note,
                                   'clarification_expected': clarify, 'wording_source': 'ai_assisted',
                                   'guided_case': len(cases) + 1,
                                   'speech': {'pending': True, 'intended_words': words}}})
    for words, label, param, hard in ACTIONS:
        family, *operation = LABELS[label]
        intent = {'intent': family}
        if family in ('open_app', 'close_app'):
            intent['application'] = target(param, family == 'close_app')
        elif family in ('volume', 'brightness'):
            intent['adjustment'] = {'kind': operation[0]}
            if operation[0] == 'set':
                intent['adjustment']['level'] = param
        elif operation:
            intent['state'] = operation[0]
        add(words, {'outcome': 'recognized', 'intention': intent}, True, challenging=hard)
    for words, reason, supported, note, clarify in REJECTIONS:
        add(words, {'outcome': 'rejected', 'reason': reason}, supported, note, clarify)
    target('Nightjar Console')
    add('Open Firefox or Nightjar Console.', {'outcome': 'ambiguous', 'ambiguity': {'kind': 'alternatives'}},
        True, 'Multiple alternative application targets.', True)
    add('Raise the monitor.', {'outcome': 'ambiguous', 'ambiguity': {'kind': 'intent'}},
        None, 'Physical movement or screen brightness adjustment.', True)
    candidates = sorted([target('GNOME Text Editor'), target('Example Code')], key=lambda a: a['desktop_id'])
    add('Can you open the editor?', {'outcome': 'ambiguous', 'ambiguity': {'kind': 'applications', 'candidates': candidates}},
        True, 'The editor alias matches two applications.', True)
    for words, parameter, note in MISSING:
        add(words, {'outcome': 'missing_parameters', 'parameter': parameter}, True, note, True)
    for words, note in UNSUPPORTED:
        add(words, {'outcome': 'unsupported'}, False, note)
    return cases


def words(case):
    return case['metadata']['speech']['intended_words']


def open_dataset(args, cases):
    """Keep matching existing recordings; never silently replace or mix labels."""
    path = args.dataset
    data = checked_dataset(args, path) if path.exists() else {
        'version': 1, 'provenance': {'kind': KIND, 'created_utc': now(), 'catalog': catalog_ref(args.catalog)},
        'examples': []}
    provenance = data.get('provenance') or {}
    if provenance.get('kind') not in ('independent_human', KIND):
        raise ValueError('Not an assisted voice collection dataset. Choose a new --dataset path.')
    if provenance.get('guided_suite', SUITE) != SUITE:
        raise ValueError('Dataset belongs to a different guided suite.')
    known = {words(case): case for case in cases}
    existing = {}
    for index, case in enumerate(data['examples'], 1):
        meta = case.get('metadata', {})
        intended = meta.get('speech', {}).get('intended_words')
        reference = known.get(intended)
        if (case.get('category') != CATEGORY or meta.get('modality') != 'spoken' or
                reference is None or case.get('expected') != reference['expected'] or intended in existing):
            raise ValueError(f'Existing row {index} is not a unique matching assisted case. '
                             'No changes saved; use a different --dataset or review the existing file.')
        if meta.get('guided_case', reference['metadata']['guided_case']) != reference['metadata']['guided_case']:
            raise ValueError(f'Existing row {index} has an inconsistent guided case ID.')
        existing[intended] = case
    # Only migrate provenance after checking ALL existing rows. Keep original
    # labels, raw audio transcripts, corrections and timestamps unchanged.
    provenance['kind'] = KIND
    provenance['guided_suite'] = SUITE
    provenance['catalog'] = catalog_ref(args.catalog)
    data['provenance'] = provenance
    for intended, case in existing.items():
        case['metadata']['wording_source'] = 'ai_assisted'
        case['metadata']['guided_case'] = known[intended]['metadata']['guided_case']
    return data, existing


def complete(case):
    speech = case['metadata']['speech']
    return not speech['pending'] and not speech.get('correction_pending', False)


def run(args):
    cases = suite(read_json(args.catalog))
    with dataset_lock(args.dataset):
        data, existing = open_dataset(args, cases)
        def save():
            save_json(args.dataset, data, lambda path: checked_dataset(args, path))
        # Validate all planned labels before accessing the microphone.
        import tempfile
        with tempfile.TemporaryDirectory(prefix='isle-guided-labels-') as tmp:
            planned = Path(tmp) / 'planned.json'
            save_json(planned, {'version': 1, 'provenance': data['provenance'], 'examples': cases},
                      lambda path: checked_dataset(args, path))
        done = sum(complete(case) for case in existing.values())
        print(f'{done}/{len(cases)} recordings already completed. AI-authored, human-spoken. No NLU results shown.')
        if done == len(cases):
            save()
            return
        print(f'Saving to {args.dataset}. Enter records; s skips until next session; q quits.')
        # Persist only after the user starts collection, not on --help.
        save()
        with ExitStack() as stack:
            recorder = Recorder(args.seconds)
            print('Loading the local Whisper model…', flush=True)
            whisper = Whisper(args, stack)
            print(f'Whisper ready on {whisper.device}.')
            for reference in cases:
                intended = words(reference)
                case = existing.get(intended)
                if case is not None and complete(case):
                    continue
                number = reference['metadata']['guided_case']
                print(f'\n[{number}/50] READ ALOUD: {intended}')
                if case is None or case['metadata']['speech']['pending']:
                    while True:
                        choice = input('Enter to record, s to skip, q to quit: ').strip().lower()
                        if choice in ('', 's', 'q'):
                            break
                    if choice == 'q':
                        break
                    if choice == 's':
                        continue
                    if case is None:
                        case = reference
                        case['metadata']['labeled_utc'] = now()
                        data['examples'].append(case)
                        existing[intended] = case
                        save()  # Expected label committed before microphone capture.
                    transcript, timing, _ = hear(recorder, whisper)
                    case['text'] = transcript
                    speech = case['metadata']['speech']
                    speech.update(timing, pending=False, whisper=whisper.config, correction_pending=True)
                    save()  # Raw transcript survives interruption during correction.
                speech = case['metadata']['speech']
                print('Whisper transcript:', repr(case['text']))
                corrected = transcript_correction(case['text'], intended)
                if corrected:
                    speech['corrected'] = corrected
                else:
                    speech.pop('corrected', None)
                speech.pop('correction_pending', None)
                save()
                done += 1
                print(f'Saved. {done}/50 complete.')
        print(f'Collection progress: {done}/50. Run this command again to resume.')


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--dataset', type=Path, default=LOCAL / 'assisted-voice.json')
    parser.add_argument('--binary', type=Path, default=ROOT / 'target/release/isle-local-nlu')
    parser.add_argument('--seconds', type=int, choices=range(1, 16), default=7)
    parser.add_argument('--whisper', default=helper_path())
    parser.add_argument('--whisper-model', choices=('tiny', 'base', 'small', 'medium'), default='small')
    parser.add_argument('--language', default='en')
    # The 50 labels assume the controlled test catalog (not real running apps).
    parser.set_defaults(catalog=ROOT / 'datasets/grammar-applications.json')
    args = parser.parse_args()
    args.binary = args.binary.resolve()
    signal.signal(signal.SIGTERM, collector['stop'])
    try:
        run(args)
    except (KeyboardInterrupt, EOFError):
        print('\nSession ended. Saved progress remains available; rerun to resume.')
        return 130
    except (ValueError, RuntimeError, OSError) as error:
        print(f'Error: {error}', file=sys.stderr)
        return 1
    return 0


if __name__ == '__main__':
    raise SystemExit(main())
