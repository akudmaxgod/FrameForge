import copy
import re
import unittest
from datetime import datetime, timezone
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

from imagegen.db import dump, now, uid
from imagegen.domain import DomainError
from imagegen.script_analysis.cache import DiskCache
from imagegen.script_analysis.client import JsonClient
from imagegen.script_analysis.errors import ProviderError, ResponseError
from imagegen.script_analysis.frame_cast import (ACTIONS, PROMPT, TOKENS_PER_FRAME, _clean_actions, _Story, acting, assign,
                                                      output_tokens, visible, worst_price)
from imagegen.script_analysis.stats import Stats
from imagegen.script_analysis.storyboard import plan
from imagegen.service import Service

QUOTES = ['Тирион сидел на судне.', 'Впереди был долгий путь к Дейнерис.', 'Он мог подумать об этом завтра.', 'Нед вспоминал сестру.']


def analysis(quotes=QUOTES):
    scenes, start = [], 0
    for n, q in enumerate(quotes, 1):
        scenes.append({'source_start': start, 'source_end': start + len(q), 'source_quote': q, 'beat': q, 'characters': ['Дейнерис'] if n == 2 else [],
                       'character_ids': [], 'location': 'Судно', 'location_ref': 'Судно', 'location_id': 'l1', 'population_policy': 'source_unspecified',
                       'population_count_basis': 'named_identity_registry', 'analysis_authority': 'deepseek-v2',
                       'storyboard_frame': {'semantic_episode': 1, 'position': n, 'interpretation_status': 'source_bound_draft'}})
        start += len(q) + 1
    return {'analyzer_version': 'deepseek', 'scenes': scenes, 'locations': [{'id': 'l1', 'name': 'Судно'}, {'id': 'l2', 'name': 'Башня'}],
            'characters': [{'id': i, 'name': n, 'description': d} for i, n, d in
                           (('t', 'Тирион', 'Мужчина'), ('d', 'Дейнерис', 'Женщина'), ('n', 'Нед', 'Мужчина'), ('l', 'Лианна', 'Женщина'))],
            'diagnostics': {'storyboard': {'semantic_episodes': [{'characters': ['Тирион'], 'location': 'Судно', 'beat': 'Тирион плывёт.'}]}}}


# The model names changes only: frames 2 and 3 are held by the code.
GOOD = {'f': [[1, [1]], [3, [1], '+'], [4, [3, 4], 'p@2']], 'a': [[2, 'Смотрит на реку']]}
NIGHT = datetime(2026, 12, 26, 20, tzinfo=timezone.utc)


class Client:
    def __init__(self, *answers): self.answers, self.asked = list(answers), []
    def ask_json(self, messages, schema, stats, *, phase, script_hash, output_tokens):
        self.asked.append(messages[1]['content'])
        stats.requests += 1; stats.cost_usd += .0011
        answer = self.answers.pop(0) if self.answers else {'f': []}
        if isinstance(answer, Exception): raise answer
        return schema.model_validate(answer)


class FrameCastTests(unittest.TestCase):
    def setUp(self):
        self.root = TemporaryDirectory(); self.addCleanup(self.root.cleanup)
        self.cache = DiskCache(Path(self.root.name) / 'cache')
        self.story = ' '.join(QUOTES)

    def run_pass(self, client, value=None, **more):
        return assign(value or analysis(), self.story, allowed=True, client=client, cache=self.cache, **more)

    def test_nothing_is_asked_when_switched_off(self):
        client, value = Client(GOOD), analysis()
        self.assertIs(assign(value, self.story, allowed=False, client=client, cache=self.cache), value)
        self.assertEqual(client.asked, [])

    def test_a_change_holds_until_the_next_one(self):
        result = self.run_pass(Client(GOOD)); s = result['scenes']
        self.assertEqual([x['characters'] for x in s], [['Тирион'], ['Тирион'], ['Тирион'], ['Нед', 'Лианна']])
        self.assertEqual(s[1]['mentioned_characters'], ['Дейнерис'])
        self.assertEqual([x['population_policy'] for x in s], ['source_reviewed_participants', 'source_reviewed_participants', 'source_group', 'source_reviewed_participants'])
        self.assertEqual([x['frame_cast']['show'] for x in s], ['', 'Смотрит на реку', '', ''])
        self.assertEqual(s[3]['frame_cast']['when'], 'past')
        self.assertEqual([x['location_id'] for x in s], ['l1', 'l1', 'l1', 'l2'])
        self.assertEqual((result['diagnostics']['frame_cast']['left'], result['diagnostics']['frame_cast']['check']), (0, []))
        self.assertGreater(result['deepseek_usage']['cost_usd'], 0)

    def test_second_run_is_free(self):
        self.run_pass(Client(GOOD)); again = Client()
        self.assertEqual(self.run_pass(again)['scenes'][1]['characters'], ['Тирион'])
        self.assertEqual(again.asked, [])

    def test_a_contradiction_is_asked_again_and_the_answer_holds(self):
        value = analysis(['Тирион сел за стол.', 'Лианна рассмеялась.', 'Она налила вина.', 'Стемнело.'])
        client = Client({'f': [[1, [1]]]}, {'f': [[2, [1, 4]]]})
        result = self.run_pass(client, value)
        self.assertIn('2? Лианна рассмеялась.', client.asked[1])
        self.assertEqual([s['characters'] for s in result['scenes']], [['Тирион']] + [['Тирион', 'Лианна']] * 3)
        self.assertEqual(result['diagnostics']['frame_cast']['check'], [])

    def test_a_contradiction_that_stays_is_shown_not_guessed(self):
        value = analysis(['Тирион сел за стол.', 'Лианна рассмеялась.'])
        for second in ({'f': [[2, [1]]]}, ProviderError('Нет ответа', 0)):
            with TemporaryDirectory() as other:
                result = assign(value, '', client=Client({'f': [[1, [1]]]}, second), cache=DiskCache(Path(other)))
            self.assertEqual(result['scenes'][1]['characters'], ['Тирион'])
            self.assertTrue(result['scenes'][1]['frame_cast']['check'])
            self.assertIn('Проверьте, кто виден, в кадрах: 2.', result['diagnostics']['warnings'][-1])

    def test_a_forgotten_scene_start_and_a_stale_cast_are_doubtful(self):
        value = analysis(['Шёл дождь.'] * 40)
        for s in value['scenes'][30:]: s['storyboard_frame']['semantic_episode'] = 2
        value['diagnostics']['storyboard']['semantic_episodes'] *= 2
        client = Client({'f': [[1, [1]]]}); self.run_pass(client, value)
        self.assertEqual([l.split('?')[0] for l in client.asked[1].splitlines() if re.match(r'\d+\? ', l)], ['16', '31'])

    def test_only_the_subject_of_a_verb_contradicts(self):
        people = analysis()['characters']
        for text, names in (('Нед вошёл в башню.', {'Нед'}), ('Впереди был путь к Лианне.', set()), ('Он думал о Неде.', set()),
                            ('Тирион уже ждал у ворот.', {'Тирион'}), ('Письмо от Дейнерис пришло утром.', set())):
            self.assertEqual(acting(text, people), names, text)

    def test_a_text_at_home_is_not_left_in_the_shop(self):
        value = analysis(['Тирион сел за стол.', 'Уже в башне он снял плащ.'])
        value['scenes'][1]['storyboard_frame']['visual_source_context'] = {'status': 'event', 'place': ['Башня', {}], 'place_source': 'explicit'}
        client = Client({'f': [[1, [1]]]}, {'f': [[2, [1], '@2']]})
        result = self.run_pass(client, value)
        self.assertIn('2? Уже в башне', client.asked[1])
        self.assertEqual([s['location'] for s in result['scenes']], ['Судно', 'Башня'])
        self.assertEqual(result['diagnostics']['frame_cast']['check'], [])

    def test_a_kettle_at_home_is_asked_about_but_the_answer_is_final(self):
        value = analysis(['Тирион вышел из лавки.', 'Дома он поставил чайник.'])
        value['locations'].append({'id': 'l3', 'name': 'Дом'})
        client = Client({'f': [[1, [1]]]}, {'f': [[2, [1], '@3']]})
        self.assertEqual([s['location'] for s in self.run_pass(client, value)['scenes']], ['Судно', 'Дом'])
        value['scenes'][0]['source_quote'] = 'Он вышел.'
        client = Client({'f': [[1, [1]]]}, {'f': [[2, [1]]]})
        self.assertEqual(self.run_pass(client, value)['diagnostics']['frame_cast']['check'], [])

    def test_people_beside_the_cast_are_allowed_by_the_text(self):
        result = self.run_pass(Client({'f': [[1, [1]]]}), analysis(['Тирион платит, следующий подвинул корзину.', 'Тирион вздохнул.']))
        self.assertEqual([s['population_policy'] for s in result['scenes']], ['source_group', 'source_reviewed_participants'])

    def test_the_editor_corrects_frames_the_code_did_not_doubt(self):
        value = analysis(['Тирион вышел.', 'В башне он сел.', 'Он уснул.', 'Он проснулся.'])
        value['scenes'][1]['storyboard_frame']['visual_source_context'] = {'status': 'event', 'place': ['Башня', {}], 'place_source': 'explicit'}
        client = Client({'f': [[1, [1, 2]]]}, {'f': [[2, [1], '@2'], [4, [1, 2]]]})
        result = self.run_pass(client, value); s = result['scenes']
        self.assertIn('= люди: 1,2; место: 1 Судно', client.asked[1])
        self.assertEqual([x['characters'] for x in s], [['Тирион', 'Дейнерис'], ['Тирион'], ['Тирион'], ['Тирион', 'Дейнерис']])
        self.assertEqual([x['location'] for x in s], ['Судно', 'Башня', 'Башня', 'Судно'])
        self.assertEqual(result['diagnostics']['frame_cast']['corrected'], 2)     # frames 2 and 3; the fourth is right again

    def test_the_editor_is_believed_only_when_the_text_supports_it(self):
        value = analysis(['Тирион вышел.', 'Вы ждёте ответа.', 'Уже дома он снял плащ.'])
        value['locations'].append({'id': 'l3', 'name': 'Дом'})
        value['characters'][0]['role'] = 'protagonist'
        client = Client({'f': [[1, [1]]]}, {'f': [[1, [1], '@2'], [2, [], 'p'], [3, [1], '@3']]})
        s = self.run_pass(client, value)['scenes']
        self.assertEqual([x['location'] for x in s], ['Судно', 'Судно', 'Дом'])
        self.assertEqual([x['characters'] for x in s], [['Тирион']] * 3)
        self.assertEqual(s[1]['frame_cast']['when'], 'now')

    def test_the_hero_returns_when_the_answer_forgets_everybody(self):
        s = self.run_pass(Client({'f': [[1, []]]}), analysis(['Коробка на столе.', 'Вы злитесь на себя.', 'Сумма небольшая.']))['scenes']
        self.assertEqual([x['characters'] for x in s], [['Тирион']] * 3)

    def test_one_odd_row_or_a_lost_answer_does_not_leave_the_hero_in_the_shop(self):
        value = analysis(['Тирион платит.', 'По дороге домой он молчал.', 'Дома он поставил чайник.', 'Он сел.'])
        value['locations'] += [{'id': 'l3', 'name': 'Дом'}, {'id': 'l4', 'name': 'Улица'}]
        value['characters'][0]['role'] = 'protagonist'
        client = Client({'f': [[1, [1, 2]], {'n': 2}, 'x', [3, 'a']], 'extra': 1}, ResponseError('Ответ оборван'), ResponseError('Ответ оборван'))
        s = self.run_pass(client, value)['scenes']
        self.assertEqual([x['location'] for x in s], ['Судно', 'Улица', 'Дом', 'Дом'])
        self.assertEqual([x['characters'] for x in s], [['Тирион', 'Дейнерис'], ['Тирион'], ['Тирион'], ['Тирион']])

    def test_the_editor_may_not_drop_who_acts_in_the_text(self):
        result = self.run_pass(Client({'f': [[1, [1]]]}, {'f': [[1, [2]]]}), analysis(['Тирион сел за стол.']))
        self.assertEqual(result['scenes'][0]['characters'], ['Тирион'])

    def test_repeated_and_studio_actions_give_way_to_the_text(self):
        value = analysis(['Он думал.'] * 5)
        client = Client({'f': [[1, [1]]], 'a': [[1, 'Стоит у кассы'], [2, 'Стоит у кассы.'], [3, 'Говорит в камеру'], [4, 'Сжимает карту в руке'], [5, 'Стоит у кассы']]})
        self.assertEqual([s['frame_cast']['show'] for s in self.run_pass(client, value)['scenes']], ['Стоит у кассы', '', '', 'Сжимает карту в руке', ''])

    def test_a_prison_cell_and_a_treaty_are_not_a_studio(self):
        lines = ['Тирион сидит в тюремной камере', 'Стражник вталкивает Тириона в камеру', 'Тирион подписывает договор', 'Лестница, ведущая в подвал', 'Зрители аплодируют Тириону']
        self.assertEqual(list(_clean_actions(dict(enumerate(lines, 1)), None).values()), lines)
        for line in ('Тирион смотрит в камеру', 'Ведущий машет рукой', 'Кнопка и просьба подписаться', 'He talks to the camera'):
            self.assertEqual(_clean_actions({1: line}, None), {}, line)

    def test_who_is_named_in_the_line_for_the_artist_is_drawn(self):
        people = analysis()['characters']
        for text, names in (('Нед и Лианна у стола, Нед задумчив', {'Нед', 'Лианна'}), ('Тирион у борта, Нед рядом', {'Тирион', 'Нед'}),
                            ('Тирион смотрит на Неда', {'Тирион', 'Нед'}), ('Тирион вспоминает Неда', {'Тирион'}), ('Тирион держит письмо от Неда', {'Тирион'}),
                            ('Тирион сидит, не глядя на Неда', {'Тирион'}), ('Плащ Неда на стуле', set()), ('Тирион обнимает Лианну', {'Тирион', 'Лианна'})):
            self.assertEqual(visible(text, people), names, text)

    def test_a_correction_does_not_run_over_the_text_of_the_next_frames(self):
        value = analysis(['Тирион сел за стол.', 'Он вздохнул.', 'Нед назвал сумму.', 'Он ждал.'])
        s = self.run_pass(Client({'f': [[1, [1, 3]]]}, {'f': [[2, [1]]]}), value)['scenes']
        self.assertIn('Нед', s[2]['characters'])

    def test_the_editor_sees_the_actions_and_replaces_weak_ones(self):
        value = analysis(['Тирион сел за стол.', 'Он думал.', 'Он всё ещё думал.', 'Он встал.'])
        lines = [[1, 'Тирион садится за стол'], [2, 'Тирион держит кубок у окна'], [3, 'Тирион держит кубок у окна'], [4, 'Тирион встаёт']]
        client = Client({'f': [[1, [1]]], 'a': lines}, {'f': [], 'a': [[3, 'Пальцы Тириона барабанят по столу']]})
        result = self.run_pass(client, value)
        self.assertIn('1 Тирион сел за стол. → Тирион садится за стол', client.asked[1])
        self.assertIn('3! Он всё ещё думал.', client.asked[1])
        self.assertEqual([s['frame_cast']['show'] for s in result['scenes']], [lines[0][1], lines[1][1], 'Пальцы Тириона барабанят по столу', lines[3][1]])
        self.assertEqual(result['diagnostics']['frame_cast']['without_actions'], 0)

    def test_the_place_follows_the_line_for_the_artist(self):
        value = analysis(['Тирион плыл.', 'Сумма удивила его.', 'Он помнил разговор.', 'Он молчал.'])
        lines = [[1, 'Тирион стоит на палубе'], [2, 'Тирион в башне считает монеты'], [3, 'Тирион вспоминает разговор в башне'], [4, 'Тирион закрывает глаза']]
        s = self.run_pass(Client({'f': [[1, [1, 2]]], 'a': lines}), value)['scenes']
        self.assertEqual([x['location'] for x in s], ['Судно', 'Башня', 'Судно', 'Судно'])
        self.assertEqual(s[1]['characters'], ['Тирион'])

    def places_of(self, places, episode, lines, rows=((1, [1]),), quotes=None):
        value = analysis(quotes or ['Он ждал.'] * len(lines))
        value['locations'] = [{'id': f'l{i}', 'name': name, 'description': about} for i, (name, about) in enumerate(places, 1)]
        value['characters'][0]['role'] = 'protagonist'
        value['diagnostics']['storyboard']['semantic_episodes'] = [{'characters': ['Тирион'], 'location': episode}]
        return self.run_pass(Client({'f': [list(r) for r in rows], 'a': [[n, a] for n, a in enumerate(lines, 1)]}), value)['scenes']

    def test_a_street_of_a_town_is_not_the_prison_yard(self):
        s = self.places_of((('Тифлис', 'Город в Грузии с парками'), ('Тюремный двор', 'Огороженная территория внутри тюрьмы')), 'Тифлис',
                           ['Тирион идёт по улице', 'Тирион держит книгу дома', 'Тирион пьёт воду'])
        self.assertEqual([x['location'] for x in s], ['Тифлис'] * 3)

    def test_a_cell_and_a_named_house_give_an_unknown_place_its_name(self):
        places = (('Острожная тюрьма', 'Тюрьма с камерами'), ('Особняк на Малой Никитской', 'Дом с садом'), ('Тифлис', 'Город'))
        s = self.places_of(places, 'Тифлис', ['Тирион в тюремной камере пишет показания', 'Тирион в гостиной особняка пьёт чай',
                                               'Тирион держит письмо из Острожной тюрьмы', 'Тирион вспоминает, как сидел в камере'],
                           rows=((1, [1, 3], '@0'),))
        self.assertEqual([x['location'] for x in s[:2]], ['Острожная тюрьма', 'Особняк на Малой Никитской'])
        self.assertEqual(s[0]['characters'], ['Тирион'])            # nobody else sits in the cell
        self.assertNotIn('Острожная тюрьма', [x['location'] for x in s[2:]])

    def test_a_company_does_not_stand_in_every_frame_of_a_long_record(self):
        lines = ['Тирион, Дейнерис, Нед и Лианна у стола', *[f'Тирион {what}' for what in ('пьёт вино', 'листает книгу', 'точит нож', 'гасит свечу', 'надевает плащ')]]
        s = self.places_of((('Башня', 'Старая башня'),), 'Башня', lines, rows=((1, [1, 2, 3, 4]),))
        self.assertEqual(len(s[0]['characters']), 4)
        self.assertEqual(s[-1]['characters'], ['Тирион'])

    def test_a_scene_does_not_drift_to_an_unknown_place(self):
        value = analysis(['Он снял товар.', 'Он ждал.', 'Он вздохнул.', 'Гость попрощался.', 'Он платит.'])
        value['locations'] = [{'id': 'l1', 'name': 'Магазин'}, {'id': 'l2', 'name': 'Улица'}]
        value['characters'][0]['role'] = 'protagonist'
        value['diagnostics']['storyboard']['semantic_episodes'] = [{'characters': ['Тирион', 'Нед'], 'location': 'Магазин'}]
        lines = [[1, 'Тирион ставит коробку на полку'], [2, 'Тирион опускает глаза'], [3, 'Тирион кладёт товар в корзину'], [4, 'Гость в плаще прощается у двери'], [5, 'Тирион прикладывает карту к терминалу']]
        rows = [[1, [1, 3], '@0'], [4, [1], '@0'], [5, [1], '@2']]
        s = self.run_pass(Client({'f': rows, 'a': lines}), value)['scenes']
        self.assertEqual([x['location'] for x in s], ['Магазин', 'Магазин', 'Магазин', 'Обстановка по исходному фрагменту', 'Магазин'])

    def test_the_next_time_is_not_the_next_buyer(self):
        s = self.run_pass(Client({'f': [[1, [1]]]}), analysis(['Так будет в следующий раз.', 'Следующий подвинул корзину.']))['scenes']
        self.assertEqual([x['frame_cast']['others'] for x in s], [False, True])

    def test_named_friends_are_not_joined_by_strangers(self):
        s = self.run_pass(Client({'f': [[1, [1, 3]], [2, [1]]]}), analysis(['Друзья сели за стол.', 'Друзья ушли.']))['scenes']
        self.assertEqual([x['frame_cast']['others'] for x in s], [False, True])

    def test_an_old_group_does_not_stay_in_the_frame(self):
        value = analysis(['Тирион ждал.'])
        value['characters'].append({'id': 'q', 'name': 'Очередь', 'description': 'Покупатели', 'entity_type': 'human', 'identity_scope': 'collective'})
        value['scenes'][0].update(source_groups=['Очередь', 'Рыбаки'])
        s = self.run_pass(Client({'f': [[1, [1]]]}), value)['scenes'][0]
        self.assertEqual(s['source_groups'], ['Рыбаки'])

    def test_an_empty_answer_for_a_scene_with_people_is_asked_again(self):
        client = Client({'f': [[1, []]]}, {'f': [[1, [1]]]})
        result = self.run_pass(client, analysis(['Вы достаёте карту.', 'Оплата прошла.']))
        self.assertEqual([s['characters'] for s in result['scenes']], [['Тирион'], ['Тирион']])

    def test_nobody_beside_a_text_about_a_person_is_not_an_empty_room(self):
        value = analysis(['Вы достаёте карту.', 'Часы тикали.'])
        value['diagnostics']['storyboard']['semantic_episodes'][0]['characters'] = ['Тирион', 'Нед']     # which of them is unknown
        result = self.run_pass(Client({'f': [[1, []]]}, {'f': [[1, []]]}), value)
        self.assertEqual([s['population_policy'] for s in result['scenes']], ['source_unspecified', 'object_only'])

    def test_a_queue_is_a_group_and_not_one_person(self):
        value = analysis(['Очередь ждала Тириона.'])
        value['characters'].append({'id': 'q', 'name': 'Очередь', 'description': 'Покупатели', 'entity_type': 'human', 'identity_scope': 'collective'})
        s = self.run_pass(Client({'f': [[1, [1, 5]]]}), value)['scenes'][0]
        self.assertEqual((s['characters'], s['source_groups'], s['population_policy']), (['Тирион'], ['Очередь'], 'source_group'))

    def test_bad_rows_are_dropped_and_reported(self):
        result = self.run_pass(Client({'f': [[1, [1, 1]], [2, [77]], [3, [1], '@9'], [4, [3]], [4], ['x', [1]], [99, [1]]]}))
        self.assertEqual(['frame_cast' in s for s in result['scenes']], [False, False, False, True])
        self.assertEqual(result['scenes'][1]['characters'], ['Дейнерис'])     # the free rules stay
        self.assertIn('в 3 кадрах', result['diagnostics']['warnings'][0])

    def test_the_model_decides_the_place_instead_of_the_words(self):
        value = analysis()
        value['scenes'][0].update(location='Башня', location_ref='Башня', location_id='l2')
        s = self.run_pass(Client({'f': [[1, [1]], [4, [3], 'p']]}), value)['scenes']
        self.assertEqual((s[0]['location'], s[0]['location_id']), ('Судно', 'l1'))
        self.assertEqual((s[3]['location_ref'], s[3]['location_id']), ('', None))      # the past is not on the ship

    def test_the_whole_analysis_stays_under_the_ceiling(self):
        value = analysis([f'Кадр номер {n} про то, что было дальше.' for n in range(1, 2401)])
        for spent in (0, .02, .0398, .05):
            client, value['deepseek_usage'] = Client(), {'cost_usd': spent}
            result = self.run_pass(client, copy.deepcopy(value))
            self.assertLessEqual(result['deepseek_usage']['cost_usd'], max(spent, .04))
            self.assertGreater(result['diagnostics']['frame_cast']['over_limit'], 0)
            self.assertIn('Потолок цены разбора: 0.04 $', result['diagnostics']['warnings'][-1])
            self.assertEqual(bool(client.asked), spent < .0398)

    def test_a_long_story_drops_the_action_before_it_drops_frames(self):
        value = analysis(['Он смотрел на экран и думал, почему всё так дорого стоит.'] * 1300)
        value['deepseek_usage'] = {'cost_usd': .012}
        result = self.run_pass(Client(), value)
        self.assertEqual(result['diagnostics']['frame_cast']['over_limit'], 0)
        (_, numbers, text), = _Story(analysis()).batches()
        full = worst_price(PROMPT + ACTIONS, text, output_tokens(len(numbers), TOKENS_PER_FRAME))
        for spent, short in ((0, False), (.04 - full * .98, True)):
            value = {**analysis(), 'deepseek_usage': {'cost_usd': spent}}
            self.assertEqual(self.run_pass(Client(), value)['diagnostics']['frame_cast']['short'], short)

    def test_a_long_story_gets_its_lines_before_the_editor(self):
        """719 frames once took all the money for the editor and left every frame without a line for the artist."""
        class Paid(Client):
            def ask_json(self, messages, schema, stats, *, phase, script_hash, output_tokens):
                prompt, text = messages[0]['content'], messages[1]['content']
                self.asked.append(prompt)
                numbers = [int(line.split()[0].strip('?!')) for line in text.split('Кадры:\n')[-1].splitlines() if line[:1].isdigit()]
                stats.cost_usd += worst_price(prompt, text, min(output_tokens, 30 * len(numbers)), NIGHT)
                return schema.model_validate({'f': [[numbers[0], [1]]], 'a': [[n, f'Тирион держит письмо номер {n}'] for n in numbers] if ACTIONS in prompt else []})
        value = analysis([f'Тирион плыл по широкой реке и думал о том, что ждёт его в городе номер {n}.' for n in range(1, 721)])
        value['deepseek_usage'] = {'cost_usd': .009}
        with patch('imagegen.script_analysis.frame_cast.is_peak', return_value=False):
            result = self.run_pass(Paid(), value)
        report = result['diagnostics']['frame_cast']
        self.assertGreater(report['actions'], 700)
        self.assertLessEqual(result['deepseek_usage']['cost_usd'], .04)

    def test_people_the_story_never_shows_are_not_paid_for(self):
        value = analysis()
        self.assertIn('Нед', _Story(value).registry)        # a short list stays whole
        value['characters'] += [{'id': f'g{n}', 'name': f'Люди, знавшие гостя {n}', 'description': 'Свидетели'} for n in range(50)]
        story = _Story(value)
        self.assertNotIn('знавшие гостя', story.registry)
        self.assertIn('Тирион', story.registry)
        self.assertEqual(story.numbers['Люди, знавшие гостя 0'], 5)     # the numbers of the others do not move

    def test_the_hero_of_a_long_scene_does_not_stay_when_the_story_leaves_him(self):
        quotes = ['Нед вошёл в башню.', 'Он поднял меч.', 'Нед погиб в тот же вечер.'] + [f'Человек в городе ждал вестей {n}.' for n in range(20)]
        value = analysis(quotes); value['scenes'][1]['characters'] = []
        value['diagnostics']['storyboard']['semantic_episodes'] = [{'characters': ['Нед'], 'location': 'Судно', 'beat': ''}]
        seen = [s['characters'] for s in self.run_pass(Client({'f': [[1, [3]], [2, []], [3, [3]], [4, []]]}), value)['scenes']]
        self.assertEqual(seen[:3], [['Нед']] * 3)
        self.assertEqual(seen[3:], [[]] * 20)
        # He comes in only at the end: the frames long before are not his.
        value = analysis([f'Человек в городе ждал вестей {n}.' for n in range(12)] + ['Нед вошёл в башню.'])
        value['scenes'][1]['characters'] = []
        value['diagnostics']['storyboard']['semantic_episodes'] = [{'characters': ['Нед'], 'location': 'Судно', 'beat': ''}]
        seen = [s['characters'] for s in self.run_pass(Client({'f': [[1, []], [13, [3]]]}), value)['scenes']]
        self.assertEqual(seen[0], [])
        self.assertEqual(seen[11:], [['Нед']] * 2)

    def test_a_story_without_years_is_decided_to_the_end(self):
        value = analysis(['Тирион и Нед сидели за столом.', 'К ним подошла Лианна.', 'Тирион и Нед молчали.'] + ['Они ждали.'] * 30)
        value['scenes'][1]['characters'] = []
        result = self.run_pass(Client({'f': [[1, [1, 3]], [2, [1, 3, 4]], [3, [1, 3]]]}), value)
        self.assertEqual(result['scenes'][0]['characters'], ['Тирион', 'Нед'])

    def test_who_rides_beside_him_in_a_flashback_is_alive(self):
        value = analysis(['Лианна вошла в башню.', 'Лианна умерла в башне.', 'Прошли годы.', 'Нед ехал рядом с Лианной по дороге.', 'Нед стоял рядом с Лианной у её могилы.'])
        value['scenes'][1]['characters'] = []
        seen = [s['characters'] for s in self.run_pass(Client({'f': [[1, [4]], [3, [3]], [4, [3, 4]]]}), value)['scenes']]
        self.assertEqual(seen[3], ['Нед', 'Лианна'])

    def test_peak_hours_cost_double(self):
        (_, numbers, text), = _Story(analysis(['Он смотрел на экран и думал, почему всё так дорого стоит.'] * 58)).batches()
        price = lambda when: worst_price(PROMPT + ACTIONS, text, output_tokens(len(numbers), TOKENS_PER_FRAME), when)
        self.assertLess(price(NIGHT), .003)      # 58 frames, an action in every one
        self.assertAlmostEqual(price(datetime(2026, 12, 28, 7, tzinfo=timezone.utc)), 2 * price(NIGHT))

    def test_whoever_acts_in_the_picture_is_in_the_picture(self):
        result = self.run_pass(Client({'f': [[1, [1]]], 'a': [[2, 'Нед протягивает Тириону письмо']]}))
        self.assertEqual(result['scenes'][1]['characters'], ['Тирион', 'Нед'])
        self.assertEqual(result['scenes'][1]['frame_cast']['show'], 'Нед протягивает Тириону письмо')

    def test_a_person_missing_for_a_frame_or_two_never_left(self):
        rows = {'f': [[1, [1, 3]], [2, [1]], [4, [1, 3]]]}
        quotes = ['Тирион сидел на судне.', 'Он молчал.', 'Он ждал.', 'Он встал.']
        self.assertEqual([x['characters'] for x in self.run_pass(Client(rows), analysis(quotes))['scenes']], [['Тирион', 'Нед']] * 4)
        rows = {'f': [[1, [1, 3]], [2, [1], '@2'], [4, [1, 3]]]}        # he went to another place alone
        self.assertEqual([len(x['characters']) for x in self.run_pass(Client(rows), analysis(['Тирион плыл.', *quotes[1:]]))['scenes']], [2, 1, 1, 2])

    def test_a_place_outside_the_list(self):
        s = self.run_pass(Client({'f': [[1, [1]], [2, [1], '@0'], [3, [1]]]}))['scenes']
        self.assertEqual([bool(x['location_id']) for x in s], [True, False, True, True])

    def test_things_keep_one_look_and_busy_places_their_visitors(self):
        answer = {'f': [[1, [1]]], 'a': [[1, 'Тирион держит кожаную сумку'], [2, 'Тирион прячет кожаную сумку']],
                  'o': [['кожаная сумка', 'чёрная с медной пряжкой'], ['кожаная сумка', 'белая'], 'мусор'], 'b': [1, 9]}
        result = self.run_pass(Client(answer)); s = result['scenes']
        self.assertEqual([x['frame_cast']['things'] for x in s[:3]], [{'кожаная сумка': 'чёрная с медной пряжкой'}] * 2 + [{}])
        self.assertTrue(all(x['frame_cast']['around'] for x in s))
        again = Client(); cached = self.run_pass(again)
        self.assertEqual((again.asked, cached['scenes']), ([], s))

    def test_the_most_doubtful_part_goes_first(self):
        value = analysis(['Тирион плыл.'] * 120)
        for n, s in enumerate(value['scenes']): s['characters'] = ['Тирион'] if n < 60 else ['Дейнерис']
        client = Client(); self.run_pass(client, copy.deepcopy(value))
        self.assertIn('\n1 ', client.asked[0])           # money for everything: the order of the story
        value['deepseek_usage'] = {'cost_usd': .0385}
        client = Client(); self.run_pass(client, value)
        self.assertIn('\n61 ', client.asked[0])

    def test_the_next_part_knows_who_was_seen_before(self):
        client = Client({'f': [[1, [1]], [50, [1, 3], '@2']]}); self.run_pass(client, analysis(['Тирион плыл.'] * 120))
        self.assertIn('К этому моменту видны: 1,3; место: Башня', client.asked[1])

    def test_the_time_of_day_reaches_the_frames(self):
        value = analysis(['Тирион сел.', 'Вечером он пил.', 'Он молчал.', 'Завтра утром он уйдёт.', 'Тирион встал.'])
        value['diagnostics']['storyboard']['semantic_episodes'] = [{'characters': ['Тирион'], 'location': 'Судно', 'time': 'ДЕНЬ'}, {'characters': ['Тирион'], 'location': 'Судно', 'time': 'ночь'}]
        value['scenes'][4]['storyboard_frame']['semantic_episode'] = 2
        s = self.run_pass(Client({'f': [[1, [1]]]}), value)['scenes']
        self.assertEqual([x['time'] for x in s], ['daytime', 'evening', 'evening', 'evening', 'night'])

    def test_a_child_is_drawn_as_a_child_only_in_that_scene(self):
        value = analysis(['Дейнерис бежала.', 'Она плакала.', 'Дейнерис правила.'])
        value['scenes'][2]['storyboard_frame']['semantic_episode'] = 2
        value['diagnostics']['storyboard']['semantic_episodes'] *= 2
        answer = {'f': [[1, [2]], [3, [2]]], 'l': [[1, 2, 'девочка пяти лет'], [2, 9, 'никто']], 'e': 'средневековое фэнтези'}
        s = self.run_pass(Client(answer), value)['scenes']
        self.assertEqual([x['frame_cast']['looks'] for x in s], [{'Дейнерис': 'девочка пяти лет'}] * 2 + [{}])
        self.assertEqual({x['frame_cast']['era'] for x in s}, {'средневековое фэнтези'})
        from imagegen.domain import compile_flow_prompt
        prompt = compile_flow_prompt({'mode': 'dynamic', 'style': 'ink illustration'}, s[0], [{'id': 'd', 'name': 'Дейнерис', 'description': 'Женщина'}])
        self.assertIn('In this moment @Дейнерис is: девочка пяти лет', prompt)
        self.assertNotIn('Preserve exact face', prompt)

    def long_story(self, count=60):
        quotes = [f'Тирион сделал шаг номер {n}.' for n in range(1, count + 1)]
        self.story = ' '.join(quotes)
        return analysis(quotes)

    def by_question(self, reply):
        """A model that answers by the kind of the question."""
        from imagegen.script_analysis import frame_cast as step
        kinds = {step.WHEN: 'when', step.WHO: 'who', step.START: 'start', step.FILL: 'fill', step.REVIEW: 'review', step.CHECK: 'check'}
        test = self
        class Model(Client):
            def ask_json(self, messages, schema, stats, **more):
                kind, text = kinds.get(messages[0]['content'], 'main'), messages[1]['content']
                self.asked.append((kind, text)); stats.requests += 1; stats.cost_usd += .0001
                answer = reply(kind, text, [int(n) for n in re.findall(r'^(\d+)[?!]* ', text.split('Кадры:\n')[-1], re.M)])
                if isinstance(answer, Exception): raise answer
                return schema.model_validate(answer)
        return Model()

    def test_country_and_time_change_along_the_story(self):
        def reply(kind, text, numbers):
            if kind == 'when': return {'f': [], 'e': [[1, 'Африка, 1960-е'], [40, 'США, 1998 год'], [99, 'мимо']]}
            return {'f': [[numbers[0], [1]]], 'a': [[n, f'Тирион поднимает предмет {n}'] for n in numbers], 'e': 'Африка, 1960-е'} if kind == 'main' else {'f': []}
        model = self.by_question(reply)
        result = self.run_pass(model, self.long_story())
        eras = [s['frame_cast']['era'] for s in result['scenes']]
        self.assertEqual((eras[0], eras[38], eras[39], eras[59]), ('Африка, 1960-е', 'Африка, 1960-е', 'США, 1998 год', 'США, 1998 год'))
        self.assertEqual([k for k, _ in model.asked].count('when'), 1)

    def test_money_for_the_country_and_the_years_is_kept(self):
        """Lines for the artist took everything, and every part told a genre instead of its country."""
        from unittest import mock
        from imagegen.script_analysis import frame_cast as step
        price = lambda prompt, *_: {step.WHEN: .004, step.PROMPT + step.NO_ACTIONS: .001}.get(prompt, .02)
        def reply(kind, text, numbers):
            return {'f': [], 'e': [[1, 'Англия, 1968']]} if kind == 'when' else {'f': [[numbers[0], [1]]] if numbers else [], 'e': 'историческая драма'}
        for spent, asked, count in ((.033, 1, 60), (.0375, 0, 59)):       # without money for both, who is seen comes first
            value = self.long_story(count); value["deepseek_usage"] = {'cost_usd': spent}
            model = self.by_question(reply)
            with mock.patch.object(step, 'worst_price', price):
                frames = self.run_pass(model, value)['scenes']
            self.assertEqual([k for k, _ in model.asked].count('when'), asked)
            self.assertTrue([k for k, _ in model.asked].count('main'))
            self.assertEqual({f['frame_cast']['era'] for f in frames}, {'Англия, 1968' if asked else ''})

    def test_a_prologue_shows_the_person_named_only_later(self):
        value = self.long_story()
        def quote(n, text):
            # The frames keep their places in the story.
            scene = value['scenes'][n - 1]
            scene.update(source_quote=text, beat=text)
        quote(2, 'Второго застрелили ученики.'); quote(3, 'Третий пережил всех.'); quote(4, 'Он молчал.'); quote(5, 'Дети стояли в ряд.'); quote(40, 'Неда застрелили ученики.')
        def reply(kind, text, numbers):
            if kind == 'when': return {'f': [], 'e': [[1, 'мир']]}
            if kind == 'who':
                # What was decided before is not shown: the model would only repeat it.
                self.assertIn('\n2? Второго застрелили ученики.', text); self.assertNotIn('\n7? ', text)
                self.assertRegex(text, r'Судьбы[^\n]*\n40 \(1\) Неда застрелили ученики.')
                return {'f': [[2, [3]], [4, []], [5, []], [7, [4]]], 'e': [[1, 'мир']], 'l': [[3, 1, 'глубокий старик, седой']]}
            return {'f': [[1, [1]]], 'a': [[n, f'Человек поднимает предмет {n}'] for n in numbers]} if kind == 'main' and 1 in numbers else {'f': []}
        frames = self.run_pass(self.by_question(reply), value)['scenes']
        # The fourth speaks of somebody, the seventh names its hero: both stay.
        self.assertEqual([frames[n - 1]['characters'] for n in (1, 2, 3, 4, 5, 6, 7)], [['Тирион'], ['Нед'], ['Тирион'], ['Тирион'], [], ['Тирион'], ['Тирион']])
        self.assertEqual([frames[n - 1]['frame_cast']['looks'] for n in (2, 3, 4)], [{}, {'Тирион': 'глубокий старик, седой'}, {}])
        self.assertEqual([n for n, s in enumerate(frames, 1) if s['frame_cast'].get('named')], [2, 5])

    def test_a_picture_of_the_wrong_person_is_drawn_again_and_the_others_stay(self):
        from unittest.mock import patch
        from imagegen.frame_refine import refine
        quotes = ['Тирион сел.', 'Второго застрелили.', 'Тирион встал.', 'Тирион ушёл.']
        with TemporaryDirectory() as root, patch('imagegen.script_analysis.frame_cast.ONE_TIME_FRAMES', 3):
            service = Service(Path(root))
            pid = service.create_project({'title': 'Путь', 'story': ' '.join(quotes), 'mode': 'dynamic', 'style': 'ink illustration'})['id']
            value, ids = analysis(quotes), []
            with service.db.transaction() as db:
                db.execute('UPDATE projects SET analysis_metadata=? WHERE id=?', (dump({'analyzer_version': 'deepseek', 'diagnostics': value['diagnostics']}), pid))
                for key, name in (('t', 'Тирион'), ('n', 'Нед')):
                    db.execute("INSERT INTO characters(id,project_id,name,description,wardrobe,cast_id,locked) VALUES(?,?,?,'Мужчина','{}',?,1)", ('db-' + key, pid, name, key))
                for n, data in enumerate(value['scenes'], 1):
                    ids.append(uid())
                    db.execute('INSERT INTO scenes(id,project_id,position,current_revision) VALUES(?,?,?,1)', (ids[-1], pid, n))
                    db.execute('INSERT INTO scene_revisions VALUES(?,1,?,?)', (ids[-1], dump({**data, 'characters': ['Тирион'], 'props': []}), now()))
                    if n < 4:
                        made = service.insert_generation(db, pid, 'scene', {}, scene_id=ids[-1], scene_revision=1)
                        db.execute("UPDATE generations SET state='succeeded' WHERE scene_id=?", (ids[-1],))
            def reply(kind, text, numbers):
                return {'f': [[2, [2]]]} if kind == 'who' else {'f': [[1, [1]]]} if kind == 'main' else {'f': []}
            refine(service, pid, client=self.by_question(reply))
            rows = {s['position']: s for s in service.detail(pid)['scenes']}
            self.assertEqual([rows[n]['current_revision'] for n in (1, 2, 3)], [1, 2, 1])
            self.assertEqual(rows[2]['data']['characters'], ['Нед'])

    def test_a_story_read_well_is_not_read_again(self):
        import copy
        from unittest.mock import patch
        def first(kind, text, numbers):
            if kind in ('when', 'who'): return ResponseError('Ответ оборван')
            return {'f': [[1, [1]], [30, [1, 3], '+@2'], [50, [], 'p@0']], 'e': 'США, 1960-е', 'l': [[3, 1, 'ранен']], 'o': [['кубок', 'медный']],
                    'a': [[n, f'Тирион поднимает кубок {n}'] for n in numbers if n != 40]} if kind == 'main' else {'f': []}
        value = self.long_story(); value['scenes'][1].update(source_quote='Второго застрелили.', beat='Второго застрелили.')
        done = self.run_pass(self.by_question(first), copy.deepcopy(value))
        previous = done['diagnostics'].pop('frame_cast')
        self.assertEqual(previous['without_actions'], 1)
        before = copy.deepcopy(done['scenes'])
        def second(kind, text, numbers):
            if kind == 'fill': self.assertRegex(text, '(?:строки для кадров|для каждого): 2, 40$|: 40$')
            if kind == 'who': return {'f': [[2, [4]]]}
            return {'f': [], 'e': [[1, 'Англия'], [30, 'США']]} if kind == 'when' else {'f': [], 'a': [[2, 'Лианна падает на снег'], [40, 'Дейнерис смотрит с башни']]}
        model = self.by_question(second)
        self.cache = type(self.cache)(self.cache.directory / 'second')
        with patch('imagegen.script_analysis.frame_cast.READ_WELL', {previous['version']}), patch('imagegen.script_analysis.frame_cast.VERSION', 'next'), patch('imagegen.script_analysis.frame_cast.TIME_KNOWN', set()), patch('imagegen.script_analysis.frame_cast.PROLOGUE_KNOWN', set()), patch('imagegen.script_analysis.frame_cast.START_KNOWN', set()):
            after = self.run_pass(model, done, previous=previous)
        # Asked twice, the line about somebody the narrator speaks of is taken with that person.
        self.assertEqual([k for k, _ in model.asked], ['when', 'who', 'start', 'fill', 'fill'])
        frames = after['scenes']
        self.assertEqual((frames[1]['characters'], frames[39]['characters'], frames[39]['frame_cast']['show']), (['Лианна'], ['Дейнерис'], 'Дейнерис смотрит с башни'))
        self.assertEqual(frames[1]['frame_cast']['show'], 'Лианна падает на снег')
        self.assertEqual((frames[0]['frame_cast']['era'], frames[45]['frame_cast']['era']), ('Англия', 'США'))
        for n in set(range(1, 61)) - {2, 40}:
            for key in ('characters', 'location'):
                self.assertEqual(frames[n - 1].get(key), before[n - 1].get(key), n)
            for key in ('show', 'when', 'others', 'around', 'things', 'looks'):
                self.assertEqual(frames[n - 1]['frame_cast'][key], before[n - 1]['frame_cast'][key], (n, key))

    def test_a_baby_is_not_a_baby_when_the_years_have_passed(self):
        value = analysis(['Дейнерис родилась.', 'Она спала.', 'В десять лет она окончила университет.', 'Она победила.'])
        value['diagnostics']['storyboard']['semantic_episodes'] = value['diagnostics']['storyboard']['semantic_episodes'][:1]
        for s in value['scenes']: s['storyboard_frame']['semantic_episode'] = 1
        frames = self.run_pass(Client({'f': [[1, [2]]], 'l': [[1, 2, 'младенец']]}), value)['scenes']
        self.assertEqual([bool(s['frame_cast']['looks']) for s in frames], [True, True, False, False])

    def test_a_long_story_is_asked_about_in_its_telling_lines(self):
        from imagegen.script_analysis.frame_cast import _Story
        quotes = [f'Ветер дул над пустым полем и гнал по дороге сухие листья, номер {n}.' for n in range(1, 301)]
        quotes[99], quotes[149], quotes[199] = 'Тирион вошёл.', 'Шёл 1998 год.', 'Второго застрелили.'
        value = analysis(quotes)
        for s in value['scenes']: s['storyboard_frame']['semantic_episode'] = 1
        story = _Story(value); asked = {2, 290}
        sent = {int(n) for n in re.findall(r'^(\d+)[?]? \(', story.outline({}, asked), re.M)}
        self.assertEqual(sent, {1, 2, 100, 150, 200, 290})

    def test_a_line_about_other_people_is_not_borrowed(self):
        client = Client({'f': [[1, [1]]], 'a': [[1, 'Тирион садится']]}, {'f': []}, {'f': [], 'a': [[2, 'Тирион смотрит в окно']]})
        frames = self.run_pass(client, analysis(['Тирион сел.', 'Он ждал.', 'Он встал.']), offered={2: 'Дейнерис смеётся', 3: 'Тирион встаёт'})['scenes']
        self.assertEqual([s['frame_cast']['show'] for s in frames], ['Тирион садится', 'Тирион смотрит в окно', 'Тирион встаёт'])
        self.assertEqual([s['characters'] for s in frames], [['Тирион']] * 3)

    def test_years_and_prologue_paid_for_in_a_copy_are_free(self):
        value = self.long_story(); value['scenes'][1].update(source_quote='Второго застрелили.', beat='Второго застрелили.')
        def reply(kind, text, numbers):
            if kind == 'when': return {'f': [], 'e': [[1, 'США']]}
            return {'f': [[1, [1]]], 'a': [[n, f'Человек поднимает предмет {n}'] for n in numbers]} if kind == 'main' else {'f': []}
        model = self.by_question(reply)
        shared = {'eras': {n: 'Англия' if n < 30 else 'США' for n in range(1, 61)}, 'prologue': {2: (['Нед'], {'Нед': 'старик'}), 9: (['Лианна'], {})}}
        frames = self.run_pass(model, value, shared=shared)['scenes']
        self.assertNotIn('who', [k for k, _ in model.asked])
        self.assertEqual((frames[1]['characters'], frames[1]['frame_cast']['looks'], frames[8]['characters']), (['Нед'], {'Нед': 'старик'}, ['Тирион']))
        self.assertEqual((frames[0]['frame_cast']['era'], frames[45]['frame_cast']['era']), ('Англия', 'США'))

    def test_the_opening_is_not_in_the_place_of_the_first_scene(self):
        from imagegen.domain import compile_flow_prompt
        value = self.long_story()
        value['scenes'][1].update(source_quote='Мы знаем этот зонтик.', beat='Мы знаем этот зонтик.')
        def reply(kind, text, numbers):
            if kind == 'when': return {'f': [], 'e': [[1, 'Восточная Европа, 1950-е']]}
            if kind == 'start':
                self.assertIn('(сейчас: ', text); self.assertIn('2? Мы знаем этот зонтик.', text)
                return {'f': [], 'e': [[2, 'штаб корпорации, США, 1960-е'], [50, 'мимо']], 'o': [['зонтик', 'эмблема корпорации: красно-белый восьмиугольник']]}
            return {'f': [[1, [1]]], 'a': [[n, 'Красно-белый зонтик над толпой' if n in (2, 40) else f'Тирион поднимает кубок {n}'] for n in numbers],
                    'o': [['красно-белый зонтик', 'раскрытый'], ['кубок', 'медный']]} if kind == 'main' else {'f': []}
        done = self.run_pass(self.by_question(reply), value); frames = done['scenes']
        self.assertEqual([frames[n - 1]['frame_cast']['era'] for n in (1, 2, 3, 50)],
                         ['Восточная Европа, 1950-е', 'штаб корпорации, США, 1960-е', 'Восточная Европа, 1950-е', 'Восточная Европа, 1950-е'])
        self.assertEqual((frames[1]['location'], frames[1]['frame_cast']['opened']), ('Обстановка по исходному фрагменту', True))
        self.assertNotEqual(frames[2]['location'], frames[1]['location'])
        # An emblem anywhere in the story, not only in the opening.
        for n in (2, 40):
            self.assertEqual(frames[n - 1]['frame_cast']['things'], {'зонтик': 'знак: эмблема корпорации: красно-белый восьмиугольник'})
        prompt = compile_flow_prompt({'mode': 'dynamic', 'style': 'ink illustration'}, frames[1], [])
        self.assertIn('«зонтик» here is only an emblem (эмблема корпорации: красно-белый восьмиугольник)', prompt)
        self.assertIn('Any car or truck is an American or West European make', prompt)
        self.assertNotIn('раскрытый', prompt)
        # Once known, it is not asked again and is not lost.
        model = self.by_question(lambda kind, text, numbers: {'f': []})
        again = self.run_pass(model, done, previous=done['diagnostics']['frame_cast'])['scenes'][1]
        self.assertNotIn('start', [k for k, _ in model.asked])
        self.assertEqual((again['location'], again['frame_cast']['era'], again['frame_cast']['opened'], list(again['frame_cast']['things'])),
                         ('Обстановка по исходному фрагменту', 'штаб корпорации, США, 1960-е', True, ['зонтик']))

    def test_only_frames_that_are_elsewhere_leave_their_place(self):
        from imagegen.script_analysis.frame_cast import _Story, _astray, _still_abroad
        value = analysis(['Мы пройдём путь от деревни до города.', 'Знак будет висеть на аптеках.', 'Он ушёл из дома.', 'Начнём с человека в снегу.'])
        value['locations'] = [{'id': 'v', 'name': 'Деревня в Европе'}, {'id': 'r', 'name': 'Руины в Африке'}]
        story, state = _Story(value), {n: ((), '@1') for n in range(1, 5)}
        rows = [[1, 'город, США'], [2, 'вся история, США, 1960-е'], [3, 'вся история'], [4, 'город, США']]
        self.assertEqual(_astray(story, state, rows, {}, [1, 2, 3, 4]), {2: 'США, 1960-е'})
        self.assertEqual(_astray(story, state, [[2, 'аптека, США']], {2: 'Вывеска в деревне'}, []), {})
        state = {1: ((), '@0'), 2: ((), '@0'), 3: ((), '@2'), 4: ((), '@0')}
        era = {1: 'США, 1968', 2: 'Африка, 1966', 3: 'США, 1968', 4: 'США, 1968'}
        self.assertEqual(_still_abroad(story, state, era, {1: 'Он пишет в руинах', 2: 'Он стоит в руинах', 3: 'Он сел в руинах', 4: 'Он пишет за столом'}), {1: {'руина'}})

    def test_the_dead_do_not_stand_among_the_living(self):
        import copy
        value = self.long_story(12)
        texts = {3: 'Нед Старк умер в том же году.', 4: 'Осталось двое.', 5: 'Они стояли над телом.', 6: 'Прошло время.', 8: 'За год до того Нед Старк вошёл в дом.', 9: 'Было тихо.', 11: 'Лианна едва не погибла.', 12: 'Стало светло.'}
        for n, text in texts.items():
            value['scenes'][n - 1].update(source_quote=text, beat=text)
        value['characters'] = [{**c, 'name': 'Нед Старк'} if c['name'] == 'Нед' else c for c in value['characters']]
        def reply(kind, text, numbers):
            if kind == 'when': return {'f': [], 'e': [[1, 'Англия, 1968']]}
            if kind == 'main':
                return {'f': [[n, [1, 3] if n < 10 else [1, 4]] for n in numbers], 'a': [[n, 'Тирион и Старк стоят рядом' if n in (4, 6) else f'Тирион и Старк поднимают кубок {n}' if n in (5, 9) else f'Они поднимают кубок {n}'] for n in numbers]}
            if kind == 'fill':
                self.assertIn('уже нет в живых: Нед Старк', text)
                return {'f': [], 'a': [[4, 'Старк машет рукой'], [6, 'Тирион смотрит в окно']]}
            return {'f': []}
        frames = self.run_pass(self.by_question(reply), value)['scenes']
        with_ned = [n for n, s in enumerate(frames, 1) if 'Нед Старк' in s['characters']]
        self.assertTrue({3, 5, 8, 9} <= set(with_ned), with_ned)
        self.assertFalse({4, 6, 7} & set(with_ned), with_ned)
        self.assertIn('Лианна', frames[11]['characters'])
        self.assertEqual((frames[3]['frame_cast']['show'], frames[5]['frame_cast']['show'], frames[5]['frame_cast']['late']), ('', 'Тирион смотрит в окно', True))

    def test_a_part_of_him_and_her_brother_are_in_view(self):
        from imagegen.script_analysis.frame_cast import visible
        cast = [{'name': name, 'aliases': [short]} for name, short in (('Джеймс Маркус', 'Маркус'), ('Алексия Эшфорд', 'Алексия'), ('Альфред Эшфорд', 'Альфред'))]
        self.assertEqual(visible('Глаза Маркуса открываются в темноте', cast), {'Джеймс Маркус'})
        self.assertEqual(visible('Альфред с обожанием смотрит на сестру Алексию', cast), {'Алексия Эшфорд', 'Альфред Эшфорд'})
        self.assertNotIn('Алексия Эшфорд', visible('Альфред смотрит на портрет сестры Алексии', cast))
        self.assertNotIn('Джеймс Маркус', visible('Альфред держит фото с лицом Маркуса', cast))

    def test_whoever_became_a_creature_is_not_beside_it(self):
        value = self.long_story(12)
        value['scenes'][3].update(source_quote='Нед Старк не умер, но и человеком быть перестал.', beat='')
        value['characters'] = [{**c, 'name': 'Нед Старк'} if c['name'] == 'Нед' else c for c in value['characters']]
        before = [dict(c) for c in value['characters']]
        def reply(kind, text, numbers):
            if kind == 'when': return {'f': [], 'e': [[1, 'Англия, 1968']]}
            if kind == 'main': return {'f': [[n, [1, 3]] for n in numbers], 'a': [[n, f'Они смотрят в окно {n}'] for n in numbers]}
            return {'f': []}
        def with_ned():
            return [n for n, s in enumerate(self.run_pass(self.by_question(reply), value)['scenes'], 1) if 'Нед Старк' in s['characters']]
        self.assertIn(6, with_ned())
        value['characters'] = [{**c, 'description': 'Существо, бывший лорд Нед Старк'} if c['name'] == 'Лианна' else c for c in before]
        self.assertFalse({5, 6, 7} & set(with_ned()))

    def drawn(self, people, rows, role=None):
        """Who is left in every frame: rows are (people, text of the narrator, line for the artist)."""
        from imagegen.script_analysis.frame_cast import _only_drawn
        value = analysis([text for _, text, _ in rows])
        value['characters'] = [{'id': str(i), 'name': name, 'aliases': aliases, 'description': about, 'role': 'supporting'}
                               for i, (name, aliases, about) in enumerate(people)]
        story = _Story(value)
        state = {n: (tuple(seen), '@2') for n, (seen, _, _) in enumerate(rows, 1)}
        _only_drawn(story, state, {n: line for n, (_, _, line) in enumerate(rows, 1)})
        self.assertTrue(all(marks.endswith('@2') for _, marks in state.values()), state)
        return [state[n][0] for n in sorted(state)]

    def test_the_line_for_the_artist_decides_who_is_in_the_picture(self):
        people = [('Иван Громов', ['шеф полиции'], 'Мужчина средних лет, начальник участка'), ('Пётр Лисин', ['Лисин'], 'Мужчина, учёный'),
                  ('Анна Лисина', ['Анна'], 'Женщина, врач')]
        cases = (
            ((1,), 'Представьте обычного патрульного.', 'Патрульный держит пистолет, спиной к баррикаде', ()),     # somebody else's part
            ((1,), 'Он держит оборону.', 'Патрульный стреляет из-за мешков', ()),
            ((2,), 'А потом пришли крысы.', 'Крысы бегут по канализации', ()),
            ((1, 2), 'Бумаги лежали на столе.', 'Стопка бумаг на столе, рядом лампа', ()),
            ((1, 2), 'Письмо осталось без ответа.', 'Пётр Лисин читает письмо', (2,)),
            ((1, 2), 'Письмо осталось без ответа.', 'Шеф полиции прячет письмо в ящик', (1,)),
            ((1, 2), 'Наступил вечер.', 'Учёный склонился над столом', (2,)),
            ((1, 2), 'Иван Громов вошёл.', 'Пётр Лисин поднимает голову', (1, 2)),       # the narrator tells that he acts here
            ((2, 3), 'Анна знала всё.', 'Анна смотрит на мужа', (2, 3)),
            ((2, 3), 'Наступил вечер.', 'Анна стоит рядом с Петром Лисиным', (2, 3)),
            ((1, 2), 'Наступил вечер.', 'Мужчина смотрит в окно', (1, 2)),                # it may be either of them
            ((1,), 'Наступил вечер.', 'Рука лежит на телефонной трубке', (1,)),
            ((1,), 'Наступил вечер.', 'Смотрит на реку', (1,)),
            ((1,), 'Наступил вечер.', 'Капитан сидит за столом', (1,)),                   # an unknown word for him is no proof
            ((2,), 'Король устал.', 'Король сидит на троне', (2,)),                       # the registry does not say that he is the king
            ((1, 2), 'Наступил вечер.', 'Шеф Громов читает письмо', (1,)),                # here the rank is his
            ((1,), 'Наступил вечер.', '', (1,)))
        for seen, text, line, left in cases:      # a filler keeps the neighbours apart
            quiet = ((), 'Шёл дождь.', '')
            rows = [quiet, quiet, ((1,), 'Представьте обычного патрульного.', '') if 'из-за' in line else quiet, (seen, text, line)]
            self.assertEqual(self.drawn(people, rows)[-1], left, line)

    def test_a_supporting_person_does_not_come_in_long_before_his_name(self):
        from imagegen.script_analysis.frame_cast import _not_yet
        texts = ['Город спал.', 'Мы откроем все папки.', 'Подпишитесь и поставьте лайк.'] + ['Шёл дождь.'] * 9 + ['Нед вошёл в башню.', 'Напишите в комментариях.', 'Он ушёл.']
        value = analysis(texts)
        for c in value['characters']: c['role'] = 'protagonist' if c['name'] == 'Тирион' else 'supporting'
        story, state = _Story(value), {n: ((1, 3), '') for n in range(1, len(texts) + 1)}
        out = _not_yet(story, state, set())
        self.assertEqual(sorted(out), [1, 2, 3, 4, 5, 6, 14])
        self.assertTrue(all(people == {3} for people in out.values()), out)
        self.assertEqual(sorted(_not_yet(story, state, {1, 2})), [3, 4, 5, 6, 14])         # the prologue question has named him there

    def test_a_leap_of_years_told_by_the_text_is_seen(self):
        from imagegen.script_analysis.frame_cast import _years_on
        texts = ['Город погиб.', 'Через пятнадцать лет он решит рассказать правду.', 'Его противник устроит бойню.', 'Правду скрывали снова.',
                 'Папка пролежала закрытой почти тридцать лет.', 'Её открыли в развалинах.', 'Если бы через двадцать лет он вернулся.', 'Через год стемнело.']
        value = analysis(texts)
        for s in value['scenes'][6:]: s['storyboard_frame']['semantic_episode'] = 2
        value['diagnostics']['storyboard']['semantic_episodes'] *= 2
        story = _Story(value)
        era = {n: 'США, 1998 год' for n in range(1, 9)}
        _years_on(story, era)
        self.assertEqual([era[n][5:9] for n in range(1, 9)], ['1998', '2013', '2013', '1998', '2028', '2028', '1998', '1998'])
        given = {**{n: 'США, 1998 год' for n in range(1, 9)}, 2: 'США, 2013 год'}      # the answer has it already
        _years_on(story, given)
        self.assertEqual(given[2], 'США, 2013 год')
        fantasy = {n: 'средневековое фэнтези' for n in range(1, 9)}
        _years_on(story, fantasy)
        self.assertEqual(set(fantasy.values()), {'средневековое фэнтези'})

    def test_a_capital_letter_does_not_lose_the_place(self):
        value = analysis(['Шёл дождь.'])
        value['diagnostics']['storyboard']['semantic_episodes'][0]['location'] = 'судно'
        self.assertEqual(_Story(value).episode(1)['location'], 'Судно')

    def test_one_line_is_one_moment(self):
        for line, kept in (('Симмонс держит ампулу, затем прячет её в сейф', 'Симмонс держит ампулу'), ('Он берёт меч и потом уходит', 'Он берёт меч'),
                           ('Затем он уходит', 'Затем он уходит')):
            self.assertEqual(_clean_actions({1: line}, None), {1: kept})

    def test_requests_to_the_viewer_are_known(self):
        from imagegen.script_analysis.frame_cast import _TO_VIEWER
        for text in ('Поддержите наш молодой канал.', 'Нажмите на колокольчик.', 'Оставьте комментарий.', 'Поделитесь роликом с друзьями.'):
            self.assertTrue(_TO_VIEWER.search(text), text)
        for text in ('Он позвонил в колокольчик.', 'Канал замёрз.', 'Он написал письмо.', 'Поддержите короля!'):
            self.assertFalse(_TO_VIEWER.search(text), text)

    def test_whoever_was_ruled_out_does_not_return_with_a_line(self):
        texts = ['Мы откроем все папки.'] + ['Шёл дождь.'] * 11 + ['Нед вошёл в башню.', 'Нед сел.']
        value = analysis(texts)
        for c in value['characters']: c['role'] = 'supporting'
        def reply(kind, text, numbers):
            if kind == 'main': return {'f': [[1, [3]]], 'a': [[n, f'Нед листает папку {n}'] for n in numbers]}
            if kind == 'fill':
                self.assertIn('здесь их нет: Нед', text)
                return {'f': [], 'a': [[1, 'Нед стоит у стола'], [2, 'Стопка папок на столе']]}
            return {'f': []}
        frames = self.run_pass(self.by_question(reply), value)['scenes']
        self.assertEqual([s['characters'] for s in frames[:2]], [[], []])
        self.assertEqual([s['frame_cast']['show'] for s in frames[:2]], ['', 'Стопка папок на столе'])
        self.assertEqual(frames[0]['frame_cast']['absent'], ['Нед'])
        self.assertEqual(frames[12]['characters'], ['Нед'])

    def test_twins_are_children_together(self):
        from types import SimpleNamespace
        from imagegen.script_analysis.frame_cast import _same_age, _twins
        story = SimpleNamespace(group=lambda i: False, characters=[
            {'name': 'Анна Берг', 'description': 'Девочка, родилась в 1971 году, близнец Карла. В 10 лет окончила школу.'},
            {'name': 'Карл Берг', 'description': 'Мужчина, близнец Анны.'},
            {'name': 'Ева Берг', 'description': 'Женщина, её гены взяты для создания близнецов.'}])
        self.assertEqual(_twins(story), (1, 2))
        looks = {2: {1: 'девочка двенадцати лет'}}
        _same_age(story, {1: ((1, 2), ''), 2: ((1, 2), ''), 3: ((1, 2), ''), 4: ((2,), '')}, looks, (1, 2), {1: 'США, 1981', 3: 'США, 1998'})
        self.assertEqual(looks, {1: {2: 'мальчик, 10 лет'}, 2: {1: 'девочка двенадцати лет', 2: 'мальчик, двенадцати лет'}})

    def test_the_girl_of_the_portrait_grows_up(self):
        from types import SimpleNamespace
        from imagegen.script_analysis.frame_cast import _grown_up, _same_age
        story = SimpleNamespace(group=lambda i: False, characters=[{'name': 'Анна', 'description': 'Девочка, родилась в 1971 году, близнец Карла. В 10 лет окончила школу.'},
                                                                   {'name': 'Карл', 'description': 'Мужчина, близнец Анны.'}])
        state = {1: ((1, 2), ''), 2: ((2,), ''), 3: ((1, 2), ''), 4: ((1,), ''), 5: ((2,), '')}
        era, looks = {n: 'США, 1998 год' if n > 3 else 'США, 1971 год' for n in state}, {}
        _same_age(story, state, looks, (1, 2), era)
        _grown_up(story, state, looks, era)
        self.assertEqual(looks, {n: {2: 'мальчик, 10 лет'} for n in (1, 2, 3)} | {4: {1: 'взрослая женщина, 27 лет, не ребёнок'}})

    def test_years_make_the_young_man_old(self):
        from types import SimpleNamespace
        from imagegen.script_analysis.frame_cast import _clean_actions, _grown_old
        story = SimpleNamespace(group=lambda i: False, text=lambda n: '', frames=[{}] * 5, characters=[
            {'name': 'Освальд', 'description': 'Мужчина, молодой аристократ в начале истории. В конце жизни в инвалидном кресле.'},
            {'name': 'Лиза', 'description': 'Девочка 14 лет, дочь архитектора.'}, {'name': 'Генри', 'description': 'Мужчина, учёный.'}])
        state = {n: ((1, 2, 3), '') for n in range(1, 6)}
        era = {1: 'Европа, 1950-е', 2: 'США, 1967 год', 3: 'США, 1960-е', 4: 'США, 1988 год', 5: 'Европа, 2006'}
        looks = {n: {2: 'девочка четырнадцати лет, в подвале'} for n in (2, 3, 4)}
        _grown_old(story, state, looks, era)
        self.assertNotIn(1, {**looks.get(1, {}), **looks[2], **looks[3]})
        self.assertIn('60 лет', looks[4][1])
        self.assertRegex(looks[5][1], 'глубокий старик, 78 лет.*в инвалидном кресле')
        self.assertEqual([looks[n][2] for n in (2, 3, 4)], ['девочка четырнадцати лет, в подвале'] * 2 + ['женщина 35 лет, в подвале'])
        self.assertFalse([1 for value in looks.values() if 3 in value])
        self.assertEqual(_clean_actions({1: 'Крис видит тело Спенсера и Вескера'}, story), {1: 'Крис видит Вескера и тело Спенсера'})

    def test_three_friends_and_the_count_get_their_portraits(self):
        from types import SimpleNamespace
        from imagegen.script_analysis.frame_cast import _surnamed, _trio
        texts = {8: 'Вторым был Эдвард Берг, человек из мира Освальда.', 9: 'Они ещё были друзьями.', 10: 'Чужие люди.'}
        story = SimpleNamespace(group=lambda i: False, text=lambda n: texts.get(n, ''), characters=[
            {'name': 'Освальд'}, {'name': 'Джеймс Рид'}, {'name': 'Эдвард Берг'}, {'name': 'Александр Берг'}])
        state = {n: ((1, 2, 3), '') for n in range(1, 7)} | {8: ((), ''), 9: ((), '+'), 10: ((), '+')}
        lines = {8: 'Граф Берг в старинном замке', 9: 'Трое друзей улыбаются друг другу', 10: 'Прохожие на улице'}
        _trio(story, state, lines, ())
        _surnamed(story, state, lines)
        self.assertEqual([state[n] for n in (8, 9, 10)], [((3,), ''), ((1, 2, 3), ''), ((), '+')])

    def test_a_year_that_jumps_there_and_back_is_a_remark(self):
        from types import SimpleNamespace
        from imagegen.script_analysis import frame_cast
        state = {n: ((1, 2), '') for n in range(1, 7)}
        era = {n: 'США, 2026' for n in state} | {3: 'США, 1998', 4: 'США, 1998'}
        frame_cast._same_years(SimpleNamespace(), state, era)
        self.assertEqual(set(era.values()), {'США, 2026'})
        era = {n: 'США, 1970' if n < 4 else 'США, 1988' for n in state}
        frame_cast._same_years(SimpleNamespace(), state, era)
        self.assertEqual((era[3], era[4]), ('США, 1970', 'США, 1988'))

    def test_the_victim_is_not_the_one_who_shoots(self):
        from imagegen.domain import compile_flow_prompt
        scene = {**analysis(['Второго застрелили.'])['scenes'][0], 'characters': ['Нед'], 'frame_cast': {'show': 'Нед застрелен учениками', 'era': 'Восточная Европа, 1950-е'}}
        prompt = compile_flow_prompt({'mode': 'dynamic', 'style': 'ink illustration'}, scene, [{'id': 'n', 'name': 'Нед', 'description': 'Мужчина'}])
        self.assertIn('@Нед is the victim here', prompt)
        self.assertIn('No parked cars or trucks', prompt)
        self.assertNotIn('Any car or truck', prompt)

    def test_the_place_of_a_moved_frame_is_not_a_country(self):
        from imagegen.script_analysis.frame_cast import _Story, _still_abroad
        value = analysis(['Знак висит всюду.', 'Он сел.', 'Он встал.'])
        value['locations'] = [{'id': 'm', 'name': 'Особняк в горах'}]
        era = {1: 'особняк, США, 1998', 2: 'США, 1998', 3: 'Африка, 1966'}
        self.assertEqual(_still_abroad(_Story(value), {n: ((), '@0') for n in era}, era, {3: 'Он смотрит на горы'}, {1: era[1]}), {})

    def test_the_story_fills_what_the_model_left_out(self):
        from imagegen.script_analysis.frame_cast import _Story, _complete, _leave
        value = analysis(['Мы знаем это зло.', 'Были друзья в Африке.', 'Он умер от руки созданного.', 'Начнём со снега.'] + [f'Шаг {n}.' for n in range(5, 13)])
        value['locations'] = [{'id': 'v', 'name': 'Деревня в Европе'}, {'id': 'z', 'name': 'Замок'}]
        story = _Story(value)
        state = {n: ((), '@1') for n in range(1, 5)} | {n: ((1, 3), '@2') for n in range(5, 9)} | {n: ((), '@0') for n in range(9, 13)}
        state[3] = (1, 3), '@1'
        era = {**{n: 'Европа, 1950-е' for n in range(1, 5)}, **{n: 'Европа, 2006' for n in range(5, 7)}, 7: 'Европа, 2006', 8: 'Африка, 1966', **{n: 'США, 1998' for n in range(9, 13)}}
        opened, spots = _complete(story, state, {3: 'вулкан, Африка, 2006'}, [1, 2, 3, 4], era, {})
        self.assertEqual((opened, spots), ({1: 'США, 1998', 2: 'Африка, 1966', 3: 'Европа, 2006'}, {3: 2}))
        self.assertEqual(_complete(story, state, {}, [1, 2, 3, 4], era, {}), ({}, {}))
        for line, left in (('Он пишет за столом в руинах', 'Он пишет за столом'), ('Он в старых руинах смотрит на портрет', 'Он смотрит на портрет'), ('Он у окна', 'Он у окна')):
            self.assertEqual(_leave(line, {'руина'}), left)

    def test_a_note_of_the_analyzer_does_not_spoil_a_ready_picture(self):
        from imagegen.service import _drawn
        cast = {'show': 'Он сел', 'era': 'США', 'refined': 2, 'version': 'a'}
        self.assertEqual(_drawn({'frame_cast': cast, 'animation': 1}), _drawn({'frame_cast': {**cast, 'refined': 4, 'version': 'b', 'opened': True}}))
        self.assertNotEqual(_drawn({'frame_cast': cast}), _drawn({'frame_cast': {**cast, 'era': 'Африка'}}))

    def test_frames_moved_by_an_earlier_version_are_asked_from_their_old_place(self):
        from imagegen.frame_refine import _close_opened
        with TemporaryDirectory() as root:
            service = Service(Path(root))
            pid, sid = service.create_project({'title': 'Путь', 'story': 'Он сел.', 'mode': 'dynamic', 'style': 'ink illustration'})['id'], uid()
            now_there = {'location': 'Обстановка', 'location_ref': '', 'location_id': None, 'frame_cast': {'version': 'frame-cast/18', 'show': 'Новая', 'era': 'США', 'opened': True}}
            with service.db.transaction() as db:
                db.execute('INSERT INTO scenes(id,project_id,position,current_revision) VALUES(?,?,1,2)', (sid, pid))
                db.execute('INSERT INTO scene_revisions VALUES(?,1,?,?)', (sid, dump({'location': 'Пещера', 'location_ref': 'Пещера', 'location_id': 'c', 'frame_cast': {'era': 'Европа'}}), now()))
                db.execute('INSERT INTO scene_revisions VALUES(?,2,?,?)', (sid, dump(now_there), now()))
            scenes = [{'id': sid, 'data': now_there}]
            _close_opened(service, scenes)
            self.assertEqual((scenes[0]['data']['location_id'], scenes[0]['data']['frame_cast']), ('c', {'version': 'frame-cast/18', 'show': 'Новая', 'era': 'Европа'}))

    def test_a_line_from_before_the_person_was_known_is_written_anew(self):
        import copy
        value = self.long_story(); value['scenes'][1].update(source_quote='И умер от руки созданного.', beat='И умер от руки созданного.')
        def first(kind, text, numbers):
            if kind == 'who': return {'f': [[2, [3, 4]]]}
            return {'f': [[1, [1]], [2, []], [3, [1]]], 'a': [[n, 'Старик под рукой чудовища' if n == 2 else f'Тирион поднимает кубок {n}'] for n in numbers]} if kind == 'main' else {'f': []}
        for line, expected in (('Нед и Лианна в тёмной комнате', 'Нед и Лианна в тёмной комнате'), (None, 'Старик под рукой чудовища')):
            def reply(kind, text, numbers):
                if kind != 'fill': return first(kind, text, numbers)
                self.assertIn('видны: Нед, Лианна', text)
                return {'f': [], 'a': [[2, line]] if line else []}
            self.cache = type(self.cache)(self.cache.directory / str(bool(line)))
            frame = self.run_pass(self.by_question(reply), copy.deepcopy(value))['scenes'][1]
            self.assertEqual((frame['characters'], frame['frame_cast']['show']), (['Нед', 'Лианна'], expected))

    def test_a_place_of_another_country_is_not_kept(self):
        from imagegen.script_analysis.frame_cast import _Story, _abroad
        value = analysis(['Он сел.', 'Он встал.', 'Он вспомнил руины в Африке.', 'Он ушёл.'])
        value['locations'] = [{'id': 'r', 'name': 'Руины в Африке'}, {'id': 'v', 'name': 'Деревня в Восточной Европе'}]
        state = {1: ((), '@1'), 2: ((), '+@1'), 3: ((), '@1'), 4: ((), '@2')}
        _abroad(_Story(value), state, {1: 'Африка, 1966', 2: 'США, 1968', 3: 'США, 1968', 4: 'Европа, 2006'})
        self.assertEqual([m for _, m in state.values()], ['@1', '+@0', '@1', '@2'])

    def test_a_copy_lends_its_years_and_its_prologue(self):
        from imagegen.frame_refine import _paid_elsewhere
        from imagegen.script_analysis.frame_cast import VERSION
        with TemporaryDirectory() as root:
            service, quotes = Service(Path(root)), ['Второй погиб.', 'Нед ждал.']
            pid = service.create_project({'title': 'Путь', 'story': ' '.join(quotes), 'mode': 'dynamic', 'style': 'ink illustration'})['id']
            with service.db.transaction() as db:
                db.execute('UPDATE projects SET analysis_metadata=? WHERE id=?', (dump({'diagnostics': {'frame_cast': {'version': VERSION}}}), pid))
                for n, data in enumerate(analysis(quotes)['scenes'], 1):
                    sid = uid()
                    db.execute('INSERT INTO scenes(id,project_id,position,current_revision) VALUES(?,?,?,1)', (sid, pid, n))
                    db.execute('INSERT INTO scene_revisions VALUES(?,1,?,?)', (sid, dump({**data, 'characters': ['Нед'], 'frame_cast': {'show': f'Нед {n}', 'era': f'век {n}', 'looks': {}, 'named': n == 1}}), now()))
            mine = [{'data': {'source_quote': q}} for q in quotes]
            self.assertEqual(_paid_elsewhere(service, 'other', mine), ({1: 'Нед 1', 2: 'Нед 2'}, {'eras': {1: 'век 1', 2: 'век 2'}, 'prologue': {1: (['Нед'], {})}}))
            self.assertEqual(_paid_elsewhere(service, pid, mine)[0], {})

    def test_twice_spoiled_part_is_asked_in_still_smaller_parts(self):
        from imagegen.script_analysis.errors import ResponseError
        def reply(kind, text, numbers):
            if kind != 'main': return {'f': []}
            return ResponseError('Невалидный JSON.') if len(numbers) > 16 and 45 in numbers else {'f': [[numbers[0], [1]]], 'a': [[n, f'Тирион поднимает предмет {n}'] for n in numbers]}
        done = self.run_pass(self.by_question(reply), self.long_story())['diagnostics']['frame_cast']
        self.assertEqual((done['left'], done['errors']), (0, []))

    def test_lines_still_missing_are_asked_in_small_parts(self):
        def reply(kind, text, numbers):
            if kind == 'main': return {'f': [[numbers[0], [1]]], 'a': []}
            empty = [int(n) for n in re.findall(r'^(\d+)\??! ', text, re.M)]
            return {'f': [], 'a': [[n, f'Тирион поднимает предмет {n}'] for n in empty] if len(empty) <= 12 else []} if kind == 'fill' else {'f': []}
        result = self.run_pass(self.by_question(reply), self.long_story())
        self.assertEqual(result['diagnostics']['frame_cast']['without_actions'], 0)

    def test_a_spoiled_answer_loses_only_its_own_frames(self):
        def reply(kind, text, numbers):
            if kind != 'main': return {'f': []}
            return ResponseError('Ответ оборван') if numbers[0] <= 60 else {'f': [[61, [1]]]}
        result = self.run_pass(self.by_question(reply), self.long_story(120))
        self.assertEqual(result['diagnostics']['frame_cast']['left'], 60)

    def test_a_cut_off_answer_is_asked_again_in_halves(self):
        client = Client(ResponseError('Ответ оборван'), {'f': [[1, [1]]]}, {'f': [[31, [1]]]}, {'f': [[61, [1]]]})
        done = self.run_pass(client, analysis(['Тирион плыл.'] * 120))['diagnostics']['frame_cast']
        self.assertEqual((done['left'], done['errors'], done['retried']), (0, [], 1))
        self.assertIn('\n30 Тирион', client.asked[1]); self.assertNotIn('\n31 Тирион', client.asked[1])
        self.assertIn('\n31 Тирион', client.asked[2])

    def test_frames_without_a_line_for_the_artist_are_asked_again(self):
        value = analysis(['Тирион сел за стол.', 'Он думал.', 'Он встал.'])
        client = Client({'f': [[1, [1]]], 'a': [[2, 'Тирион держит кубок']]}, {'f': []}, {'f': [], 'a': [[1, 'Тирион садится за стол']]}, {'f': [], 'a': [[3, 'Тирион встаёт']]})
        result = self.run_pass(client, value)
        self.assertEqual([s['frame_cast']['show'] for s in result['scenes']], ['Тирион садится за стол', 'Тирион держит кубок', 'Тирион встаёт'])
        self.assertIn('1! Тирион сел за стол.', client.asked[2]); self.assertIn('\n2 → Тирион держит кубок', client.asked[2]); self.assertNotIn('Люди:', client.asked[2])
        self.assertEqual(result['diagnostics']['frame_cast']['without_actions'], 0)
        again = Client(); self.run_pass(again, value); self.assertEqual(again.asked, [])

    def test_a_failed_request_keeps_the_breakdown(self):
        result = self.run_pass(Client(ProviderError('Нет ответа DeepSeek', 0)))
        self.assertEqual(len(result['scenes']), 4)
        self.assertIn('Нет ответа DeepSeek', result['diagnostics']['warnings'][-1])

    def test_without_a_key_the_breakdown_is_saved(self):
        from imagegen.script_analysis.errors import ConfigurationError
        with patch('imagegen.script_analysis.client.JsonClient', side_effect=ConfigurationError('Нет ключа')):
            result = assign(analysis(), self.story, cache=self.cache)
        self.assertEqual(result['diagnostics']['frame_cast']['left'], 4)
        self.assertIn('Нет ключа', result['diagnostics']['warnings'][-1])

    def test_the_client_refuses_frame_requests_unless_allowed(self):
        class Sdk: api_key = 'test'; max_retries = 0
        with self.assertRaisesRegex(ResponseError, 'не вызывался'):
            JsonClient(sdk=Sdk()).ask_json([{'role': 'user', 'content': 'x'}], None, Stats(), phase='D1', script_hash='x')

    def test_flow_task_shows_only_who_is_there(self):
        service = Service(Path(self.root.name))
        project = service.create_project({'title': 'Путь', 'story': self.story, 'mode': 'dynamic', 'style': 'ink illustration'})
        result = self.run_pass(Client(GOOD))
        with service.db.transaction() as db:
            db.execute('UPDATE projects SET analysis_metadata=? WHERE id=?', (dump({'diagnostics': result['diagnostics']}), project['id']))
            for c in result['characters']:
                (Path(self.root.name) / f"{c['id']}.png").write_bytes(b'offline portrait')
                db.execute('INSERT INTO characters(id,project_id,name,description,wardrobe,references_json,locked) VALUES(?,?,?,?,?,?,1)',
                           (c['id'], project['id'], c['name'], c['description'], '{}', dump({'portrait': 'a-' + c['id']})))
                job = service.insert_generation(db, project['id'], 'casting', {}, character_id=c['id'], character_revision=1)
                db.execute('INSERT INTO assets VALUES(?,?,?,?,?,?,?,?)', ('a-' + c['id'], project['id'], job, f"{c['id']}.png", c['id'], 512, 512, 16))
            for n, data in enumerate(result['scenes'], 1):
                sid = uid()
                db.execute('INSERT INTO scenes(id,project_id,position,current_revision) VALUES(?,?,?,1)', (sid, project['id'], n))
                db.execute('INSERT INTO scene_revisions VALUES(?,?,?,?)', (sid, 1, dump({**data, 'props': [], 'location_id': None}), now()))
        for continuity in (False, True):
            tasks = service.project_prompts(project['id'], automatic_continuity=continuity)['scenes']
            people = [[r['asset_id'] for r in t['references']] for t in tasks]
            self.assertEqual(people, [['a-t'], ['a-t'], ['a-t'], ['a-n', 'a-l']])
            self.assertIn('Draw exactly this: Смотрит на реку', tasks[1]['flow_prompt'])
            self.assertNotIn('Local narration context', tasks[1]['flow_prompt'])
            self.assertIn('never literal: «', tasks[1]['flow_prompt'])
            self.assertIn('not present: Дейнерис. Never draw them', tasks[1]['flow_prompt'])
            self.assertIn('This is a past event', tasks[3]['flow_prompt'])


class RefineProjectTests(unittest.TestCase):
    def test_deciding_again_never_loses_the_lines_for_the_artist(self):
        from imagegen.frame_refine import refine
        quotes = ['Тирион сел.', 'Он ждал.', 'Он встал.']
        lines = ['Тирион садится на скамью', 'Тирион смотрит в окно', 'Тирион встаёт, держась за стол']
        for lost, spent in ((False, .0399), (True, .0399), (False, .02), (True, .02)):      # lost: an earlier run has already emptied them
            with TemporaryDirectory() as root:
                service = Service(Path(root))
                pid = service.create_project({'title': 'Путь', 'story': ' '.join(quotes), 'mode': 'dynamic', 'style': 'ink illustration'})['id']
                value, ids = analysis(quotes), []
                with service.db.transaction() as db:
                    # The money of the first breakdown is already spent.
                    db.execute('UPDATE projects SET analysis_metadata=? WHERE id=?', (dump({'analyzer_version': 'deepseek', 'deepseek_usage': {'cost_usd': spent},
                               'diagnostics': {**value['diagnostics'], 'cost_usd': .01, 'frame_cast': {'version': 'frame-cast/1'}}}), pid))
                    db.execute("INSERT INTO characters(id,project_id,name,description,wardrobe,cast_id,locked) VALUES('db-t',?,'Тирион','Мужчина','{}','t',1)", (pid,))
                    for n, data in enumerate(value['scenes'], 1):
                        ids.append(uid())
                        db.execute('INSERT INTO scenes(id,project_id,position,current_revision) VALUES(?,?,?,?)', (ids[-1], pid, n, 2 if lost else 1))
                        for revision, show in ((1, lines[n - 1]), (2, ''))[:2 if lost else 1]:
                            db.execute('INSERT INTO scene_revisions VALUES(?,?,?,?)', (ids[-1], revision, dump({**data, 'props': [],
                                       'frame_cast': {'version': 'frame-cast/1', 'show': show, 'refined': 2 if lost else None, 'things': {'скамья': 'дубовая'} if show else {}}}), now()))
                if spent > .039:        # not a cent left: the step cannot run, the lines come back all the same
                    with self.assertRaisesRegex(Exception, 'DeepSeek'):
                        refine(service, pid, client=Client())
                else:
                    refine(service, pid, client=Client({'f': [[1, [1]]]}, {'f': []}))
                shown = [s['data']['frame_cast'] for s in sorted(service.detail(pid)['scenes'], key=lambda s: s['position'])]
                self.assertEqual([c['show'] for c in shown], lines)
                self.assertTrue(all(c['things'] for c in shown))

    def test_lines_paid_for_in_a_copy_of_the_story_are_free(self):
        from imagegen.frame_refine import refine
        quotes = ['Тирион сел.', 'Он ждал.', 'Он встал.']
        with TemporaryDirectory() as root:
            service = Service(Path(root))
            def project(texts, lines):
                pid = service.create_project({'title': 'Путь', 'story': ' '.join(texts), 'mode': 'dynamic', 'style': 'ink illustration'})['id']
                value = analysis(texts)
                with service.db.transaction() as db:
                    db.execute('UPDATE projects SET analysis_metadata=? WHERE id=?', (dump({'analyzer_version': 'deepseek',
                               'diagnostics': {**value['diagnostics'], 'frame_cast': {'version': 'frame-cast/15', 'left': 0}}}), pid))
                    db.execute("INSERT INTO characters(id,project_id,name,description,wardrobe,cast_id,locked) VALUES(?,?,'Тирион','Мужчина','{}',?,1)", (uid(), pid, uid()))
                    for n, data in enumerate(value['scenes'], 1):
                        sid = uid()
                        db.execute('INSERT INTO scenes(id,project_id,position,current_revision) VALUES(?,?,?,1)', (sid, pid, n))
                        db.execute('INSERT INTO scene_revisions VALUES(?,1,?,?)', (sid, dump({**data, 'characters': ['Тирион'], 'props': [],
                                   'frame_cast': {'version': 'frame-cast/15', 'when': 'now', 'show': lines[n - 1]}}), now()))
                return pid
            project(quotes, ['Тирион садится', 'Тирион смотрит в окно', 'Тирион держится за стол'])
            project(['Он ждал.', 'Другая история.', 'Совсем другая.'], ['Чужая строка', 'Лес', 'Поле'])
            pid, client = project(quotes, ['Тирион опускается на скамью', '', '']), Client()
            refine(service, pid, client=client)
            shown = [s['data']['frame_cast']['show'] for s in sorted(service.detail(pid)['scenes'], key=lambda s: s['position'])]
            self.assertEqual(shown, ['Тирион опускается на скамью', 'Тирион смотрит в окно', 'Тирион держится за стол'])
            self.assertEqual(client.asked, [])

    def test_only_untouched_frames_without_a_picture_change(self):
        from imagegen.frame_refine import outdated, refine, refine_started
        quotes = ['Тирион сел.', 'Он ждал.', 'Он встал.', 'Он ушёл.']
        with TemporaryDirectory() as root:
            service = Service(Path(root))
            project = service.create_project({'title': 'Путь', 'story': ' '.join(quotes), 'mode': 'dynamic', 'style': 'ink illustration'})
            pid, value, ids = project['id'], analysis(quotes), []
            value['scenes'][1]['storyboard_frame']['visual_source_context'] = {'status': 'event', 'place': ['Башня', {}], 'place_source': 'explicit'}
            with service.db.transaction() as db:
                db.execute('UPDATE projects SET analysis_metadata=? WHERE id=?', (dump({'analyzer_version': 'deepseek', 'diagnostics': value['diagnostics']}), pid))
                db.execute("INSERT INTO characters(id,project_id,name,description,wardrobe,cast_id,locked) VALUES('db-t',?,'Тирион','Мужчина','{}','t',1)", (pid,))
                for l in value['locations']:
                    db.execute('INSERT INTO locations(id,project_id,name,description) VALUES(?,?,?,?)', ('db-' + l['id'], pid, l['name'], ''))
                for n, data in enumerate(value['scenes'], 1):
                    ids.append(uid()); revision = 2 if n == 3 else 1      # the third frame was edited by hand
                    db.execute('INSERT INTO scenes(id,project_id,position,current_revision) VALUES(?,?,?,?)', (ids[-1], pid, n, revision))
                    db.execute('INSERT INTO scene_revisions VALUES(?,?,?,?)', (ids[-1], revision, dump({**data, 'characters': [], 'props': []}), now()))
                service.insert_generation(db, pid, 'scene', {}, scene_id=ids[3], scene_revision=1)       # its picture is on the way
            client = Client({'f': [[1, [1]]]}, {'f': [[2, [1], '@2']]})
            self.assertEqual(outdated(service), [])        # made before the step existed
            done = refine(service, pid, client=client)
            self.assertEqual((done['changed'], done['kept']), (2, 2))
            rows = {s['position']: s for s in service.detail(pid)['scenes']}
            self.assertEqual([rows[n]['data']['characters'] for n in (1, 2, 3, 4)], [['Тирион'], ['Тирион'], [], []])
            self.assertEqual(rows[1]['data']['character_ids'], ['db-t'])
            self.assertEqual((rows[2]['data']['location'], rows[2]['data']['location_id']), ('Башня', 'db-l2'))
            self.assertEqual(service.detail(pid)['characters'][0]['locked'], 1)
            self.assertEqual(outdated(service), [])
            with service.db.transaction() as db:
                old = {'analyzer_version': 'deepseek', 'diagnostics': {**value['diagnostics'], 'frame_cast': {'version': 'frame-cast/1'}}}
                db.execute('UPDATE projects SET analysis_metadata=? WHERE id=?', (dump(old), pid))
            self.assertEqual(outdated(service), [pid])
            refine_started(service, client=Client())
            self.assertEqual(outdated(service), [])
            again = Client()
            self.assertEqual(refine(service, pid, client=again)['changed'], 0)
            self.assertEqual(again.asked, [])
            with self.assertRaisesRegex(DomainError, 'только проект с разбором'):
                refine(service, service.create_project({'title': 'Пусто', 'story': 'Он ждал.', 'mode': 'dynamic', 'style': 'ink'})['id'])


class ManualEditTests(unittest.TestCase):
    def test_a_manual_edit_has_the_last_word(self):
        with TemporaryDirectory() as root:
            service = Service(Path(root))
            project = service.create_project({'title': 'Путь', 'story': 'Он ждал.', 'mode': 'dynamic', 'style': 'ink illustration'})
            sid = uid()
            data = {**analysis(['Он ждал.'])['scenes'][0], 'props': [], 'location_id': None, 'visible_people': 0,
                    'frame_cast': {'version': 'x', 'when': 'past', 'others': False, 'show': 'Сидит', 'check': True}}
            with service.db.transaction() as db:
                db.execute('INSERT INTO scenes(id,project_id,position,current_revision) VALUES(?,?,1,1)', (sid, project['id']))
                db.execute('INSERT INTO scene_revisions VALUES(?,1,?,?)', (sid, dump(data), now()))
            service.edit_scene(sid, {'beat': 'Он открывает дверь.'}, 1)
            decided = service.scene(sid)['data']['frame_cast']
            self.assertEqual((decided['check'], decided['show'], decided['when']), (False, '', 'now'))


class FreeRuleTests(unittest.TestCase):
    def frames(self, people):
        story = 'Тирион сидел на судне. Впереди был долгий путь к Дейнерис.'
        value = {**analysis([story]), 'diagnostics': {}}
        value['scenes'][0].update(characters=people, character_ids=[])
        return plan(value, story, 2)['scenes']

    def test_a_goal_is_not_a_participant(self):
        last = self.frames(['Тирион'])[-1]
        self.assertNotIn('Дейнерис', last['characters'])
        self.assertIn('Дейнерис', last['mentioned_characters'])

    def test_a_participant_of_the_scene_stays(self):
        self.assertIn('Дейнерис', self.frames(['Тирион', 'Дейнерис'])[-1]['characters'])


if __name__ == '__main__':
    unittest.main()
