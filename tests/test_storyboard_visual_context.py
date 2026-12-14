import tempfile
import unittest
from pathlib import Path

from imagegen.episode_continuity import prepare
from imagegen.worker import Worker
from imagegen.script_analysis.storyboard import plan
from imagegen.service import Service
from imagegen.source_contract import require_complete_coverage


class StoryboardVisualContextTests(unittest.TestCase):
    def test_relative_days_do_not_establish_an_era(self):
        from imagegen.script_analysis.visual_context import period

        self.assertIsNone(period('Сегодня жители по-прежнему ждут хлеба.', 0))
        self.assertIsNone(period('Today the villagers still await the king.', 0))
        self.assertEqual(period('В наши дни здесь музей.', 0)['layer'], 'modern')

    def test_named_sites_and_inflected_landmarks_preserve_source_evidence(self):
        from imagegen.script_analysis.visual_context import PlaceIndex
        index = PlaceIndex([{'name':s} for s in ('Ладога','Султан-Кала','Гяур-Кала','Мавзолей Санджара')])
        for text, place, quoted in (
                ('Вырос город, который называют Султан-Калой.', 'Султан-Кала','Султан-Калой'),
                ('Внутри Гяур-Калы археологи нашли фундамент.', 'Гяур-Кала','Гяур-Калы'),
                ('Другая постройка оазиса — Гяур-Кала.', 'Гяур-Кала','Гяур-Кала')):
            name, evidence = index.find(text, 19)
            self.assertEqual((name,evidence['quote']), (place,quoted))
            self.assertEqual(text[evidence['start']-19:evidence['end']-19],quoted)
        self.assertIsNone(index.find('Эту крепость сравнили с Гяур-Калой.',0))
        self.assertIsNone(index.find('Его мавзолей стоит у стены.',0))
        self.assertEqual(index.find('Его мавзолей стоит у стены.',0,
                         previous_text='Здание связано с именем Санджара.')[0],'Мавзолей Санджара')

    def test_city_mentions_and_historical_people_remain_source_bound_in_flow(self):
        story = (
            'В пятнадцатом веке Марк остановился в Вельске. '
            'Он сравнил эту пристань с причалом в Нарве. '
            'Дальше шла дорога к Пскову. '
            'Эти находки не означают, что жители ездили в Псков. '
            'Чашу, изготовленную в Твери, могли перепродать. '
            'Марк поднял парус; на этом берегу археологи продолжают искать следы людей, '
            'которые помогали ему. '
            'Нынешнее городище лежит рядом с селом Вольное. '
            'Старый порт уже не существует в том виде, который мог видеть Марк. '
            'В Невеле Ольга открыла ворота.')
        names = ['Вельск', 'Нарва', 'Псков', 'Тверь', 'село Вольное', 'Невель']
        locations = [{'id': 'loc_'+str(i), 'name': name, 'description':'Бережная реконструкция.'}
                     for i, name in enumerate(names,1)]
        people = [{'cast_id':'ch_1','name':'Марк', 'description':'Мужчина-путешественник.',
                   'entity_type':'human','identity_scope':'individual','aliases':[],'wardrobe':{'default':'Одежда по эпохе'}},
                  {'cast_id':'ch_2','name':'Ольга','description':'Женщина-сторож.',
                   'entity_type':'human','identity_scope':'individual','aliases':[],'wardrobe':{'default':'Одежда по эпохе'}}]
        episode = {'source_start':0,'source_end':len(story),'source_quote':story}
        analysis = plan({'characters':people,'locations':locations,'props':[],
                         'scenes':[episode],'analyzer_version':'deepseek'},story,22)
        require_complete_coverage(story,analysis['scenes'])

        def by_source(rows, fragment):
            return next(value for scene,value in zip(analysis['scenes'],rows)
                        if fragment.casefold() in scene['source_quote'].casefold())

        frames = analysis['scenes']
        self.assertEqual(by_source(frames,'Вельске')['location_ref'],'Вельск')
        self.assertEqual(by_source(frames,'в Нарве')['location_ref'],'Вельск')
        for part in ('к Пскову','ездили в Псков','в Твери'):
            self.assertNotIn(by_source(frames,part)['location_ref'], ('Нарва','Псков','Тверь'))
        self.assertNotIn('Марк',by_source(frames,'археологи')['characters'])
        may_see = next(frame for frame in frames if 'мог видеть' in frame['source_quote'])
        self.assertNotIn('Марк',may_see['characters'])
        self.assertIn('Марк',may_see['mentioned_characters'])
        self.assertEqual(by_source(frames,'В Невеле')['location_ref'],'Невель')

        with tempfile.TemporaryDirectory() as root:
            service = Service(Path(root))
            project = service.create_project({'title':'Вельск','story':story,'style':'Realism','mode':'objects'})
            with service.db.transaction() as db:
                job_id = service.insert_generation(db,project['id'],'analysis',
                    {'project':project,'profile':{},'target':22})
            job = service.db.one('SELECT * FROM generations WHERE id=?',(job_id,))
            Worker(service)._save_analysis(job,analysis,project['version'])
            detail = service.detail(project['id'],for_prompts=True)
            facts = prepare(detail,detail['scenes'])
            rows = service.project_prompts(project['id'],automatic_continuity=True)['scenes']
            self.assertEqual(len(facts),22)
            self.assertEqual(len(rows),22)
            self.assertIn('Physical setting: Вельск',by_source(rows,'в Нарве')['flow_prompt'])
            self.assertNotIn('Physical setting: Псков',by_source(rows,'ездили в Псков')['flow_prompt'])
            self.assertNotIn('Physical setting: Тверь',by_source(rows,'в Твери')['flow_prompt'])
            self.assertIn('Period and material culture: archaeological research',by_source(rows,'археологи')['flow_prompt'])
            self.assertNotIn('Visible identities: Марк',by_source(rows,'археологи')['flow_prompt'])
            self.assertIn('Mentioned only, out of the image: Марк',rows[frames.index(may_see)]['flow_prompt'])
            requirements={item['name'] for item in detail['flow_reference_requirements']}
            self.assertTrue({'Нарва','Псков','Тверь'}.isdisjoint(requirements))

