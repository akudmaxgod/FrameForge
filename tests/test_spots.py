import unittest

from imagegen.domain import compile_flow_prompt
from imagegen.spots import rooms


def project(rows, names=('Вера Климова',), gap=' '):
    story, start, scenes = gap.join(quote for quote, _ in rows), 0, []
    for n, (quote, show) in enumerate(rows, 1):
        scenes.append({'id': n, 'position': n, 'data': {'source_quote': quote, 'source_start': start, 'source_end': start + len(quote),
                       'location_ref': 'Больница', 'storyboard_frame': {'semantic_episode': 1}, 'frame_cast': {'show': show}}})
        start += len(quote) + len(gap)
    return {'story': story, 'scenes': scenes, 'characters': [{'name': name} for name in names]}


class RoomTests(unittest.TestCase):
    def test_next_frames_stay_in_the_room_and_keep_its_light(self):
        found = rooms(project([
            ('В подвале горел красный аварийный свет.', 'Подвал с красным светом'),
            ('У дальней стены стоял пациент.', 'Пациент стоит у дальней стены'),
            ('Вера подняла фонарик.', 'Вера поднимает фонарик'),
            ('Свет погас. Раздались шаги.', 'Темнота, шаги')]))
        self.assertEqual(found[2], 'подвал; the room itself: «В подвале горел красный аварийный свет.»')
        self.assertEqual(found[3], found[2])
        self.assertEqual(found[4], 'подвал')

    def test_door_memory_and_leaving_do_not_move_the_story(self):
        self.assertEqual(rooms(project([('Он показал на дверь в подвал.', ''), ('Вера кивнула.', '')])), {})
        self.assertEqual(rooms(project([('Она вспомнила, как в подвале было темно.', ''), ('Вера кивнула.', '')])), {})
        found = rooms(project([('Вера вошла в пустой холл.', 'Вера входит в холл'), ('Она огляделась.', 'Вера смотрит'),
                               ('Она вышла на улицу.', 'Вера у входа'), ('Шёл дождь.', 'Дождь')]))
        self.assertEqual(found, {2: 'холл'})

    def test_people_of_the_first_sentence_are_not_repeated(self):
        found = rooms(project([('В подвале при свете лампы его ждала Вера.', ''), ('Капала вода.', 'Капли')]))
        self.assertEqual(found[2], 'подвал')

    def test_the_room_reaches_the_picture(self):
        text = compile_flow_prompt({'style': 'ink', 'mode': 'dynamic', 'characters': [], 'locations': []},
                                   {'beat': 'A lamp.', 'location_ref': 'Больница', 'room': 'подвал', 'visible_people': False})
        self.assertIn('Setting: Больница, this very room: подвал', text)


if __name__ == '__main__':
    unittest.main()
