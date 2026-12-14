"""Frames of one continuing scene must keep their place.

Regression for: a short storyline (e.g. one fight) was split into frames, some of which had
no recognised place word in their text; the place was reset at every blank line and never taken
from the analyzer's scene, so the image generator invented a different background per frame.

The text heuristic (PlaceIndex) only recognises some phrasings ("в Винтерфелле", "у стен ..."),
not others ("во двор Винтерфелла"), so the scene location from the analyzer is the reliable source."""
import unittest

from imagegen.script_analysis.storyboard import plan

UNRESOLVED = 'Обстановка по исходному фрагменту'


def _analysis(places, episodes):
    locations = [{'id': f'loc_{i}', 'name': name, 'description': 'Место действия.'}
                 for i, name in enumerate(places, 1)]
    people = [{'cast_id': 'ch_1', 'name': 'Джон', 'description': 'Воин.', 'entity_type': 'human',
               'identity_scope': 'individual', 'aliases': [], 'wardrobe': {'default': 'Плащ'}}]
    return {'characters': people, 'locations': locations, 'props': [],
            'scenes': episodes, 'analyzer_version': 'deepseek'}


def _frames(story, places, episodes, target):
    return plan(_analysis(places, episodes), story, target)['scenes']


def _episode(story, part, location=None):
    start = story.index(part)
    item = {'source_start': start, 'source_end': start + len(part), 'source_quote': part}
    if location:
        item.update(location=location, location_ref=location)
    return item


def _whole(story, location=None):
    return [_episode(story, story, location)]


def _frame_with(frames, fragment):
    return next(f for f in frames if fragment in f['source_quote'])


class StoryboardLocationContinuityTests(unittest.TestCase):
    def test_place_is_kept_across_paragraphs_without_a_place_word(self):
        story = ('Джон вошёл в Винтерфелл.\n\n'
                 'Он поднял меч и ударил по щиту.\n\n'
                 'Противник упал в грязь, и Джон отступил на шаг.')
        frames = _frames(story, ['Винтерфелл'], _whole(story), 3)
        self.assertEqual(len(frames), 3)
        self.assertEqual([f['location'] for f in frames], ['Винтерфелл'] * 3)

    def test_scene_location_fills_frames_without_a_place_word(self):
        story = 'Джон поднял меч. Он ударил по щиту. Противник упал в грязь.'
        frames = _frames(story, ['Винтерфелл'], _whole(story, 'Винтерфелл'), 3)
        self.assertEqual([f['location'] for f in frames], ['Винтерфелл'] * 3)

    def test_scene_location_covers_phrasings_the_text_heuristic_misses(self):
        story = 'Джон вышел во двор Винтерфелла. Он поднял меч. Противник упал.'
        frames = _frames(story, ['Винтерфелл'], _whole(story, 'Винтерфелл'), 3)
        self.assertEqual([f['location'] for f in frames], ['Винтерфелл'] * 3)

    def test_scene_location_wins_over_a_place_carried_from_a_previous_scene(self):
        first = 'Джон вошёл в Винтерфелл.'
        second = 'Он поднял меч и ударил по щиту. Противник упал.'
        story = first + '\n\n' + second
        episodes = [_episode(story, first, 'Винтерфелл'), _episode(story, second, 'Харренхолл')]
        frames = _frames(story, ['Винтерфелл', 'Харренхолл'], episodes, 3)
        self.assertEqual(_frame_with(frames, 'Джон вошёл')['location'], 'Винтерфелл')
        self.assertEqual(_frame_with(frames, 'Он поднял меч')['location'], 'Харренхолл')
        self.assertEqual(_frame_with(frames, 'Противник')['location'], 'Харренхолл')

    def test_markdown_separator_breaks_place_continuity(self):
        first = 'Джон вошёл в Винтерфелл.'
        second = 'Он поднял меч.'
        story = first + '\n\n---\n\n' + second
        frames = _frames(story, ['Винтерфелл'], [_episode(story, first), _episode(story, second)], 2)
        self.assertEqual(_frame_with(frames, 'Джон вошёл')['location'], 'Винтерфелл')
        self.assertEqual(_frame_with(frames, 'Он поднял меч')['location'], UNRESOLVED)

    def test_an_explicit_new_place_overrides_the_inherited_one(self):
        story = ('Джон вошёл в Винтерфелл.\n\n'
                 'Он поднял меч.\n\n'
                 'Потом Джон вошёл в Харренхолл.')
        frames = _frames(story, ['Винтерфелл', 'Харренхолл'], _whole(story), 3)
        self.assertEqual([f['location'] for f in frames], ['Винтерфелл', 'Винтерфелл', 'Харренхолл'])

    def test_unknown_place_stays_unresolved_and_is_flagged(self):
        story = 'Джон поднял меч. Он ударил по щиту.'
        frames = _frames(story, ['Винтерфелл'], _whole(story), 2)
        self.assertTrue(all(f['location'] == UNRESOLVED for f in frames))
        self.assertTrue(all(f['storyboard_frame']['location_unresolved'] for f in frames))

    def test_place_source_is_reported_for_each_frame(self):
        story = 'Джон вошёл в Винтерфелл. Он поднял меч. Он ударил по щиту.'
        frames = _frames(story, ['Винтерфелл'], _whole(story, 'Винтерфелл'), 3)
        sources = [f['storyboard_frame']['visual_source_context']['place_source'] for f in frames]
        self.assertEqual(sources[0], 'explicit')
        self.assertTrue(all(s in ('carried', 'scene') for s in sources[1:]), sources)


if __name__ == '__main__':
    unittest.main()
