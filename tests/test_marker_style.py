import unittest
from unittest.mock import patch
from imagegen.domain import compile_flow_prompt,compile_prompt
from imagegen.service import Service
from imagegen.generation_scene import compile_wire
from imagegen.flow_prompt_budget import pack
from imagegen.visual_style import MARKER_PREFIX,WARM_PREFIX,is_marker_style

class MarkerStyleTests(unittest.TestCase):
    def project(self,mode='dynamic'):
        return dict(id='p',mode=mode,style=MARKER_PREFIX+', 2D hand-drawn educational illustration',story='Врач осматривает пациента.',world='Историческая клиника')
    def scene(self):
        return dict(beat='Врач сидит у стола.',source_quote='Врач сидит у стола.',characters=['Врач'],character_ids=['c'],visible_people=1,location='Кабинет',shot='medium shot')
    def character(self):
        return dict(id='c',name='Врач',description='Мужчина в очках',wardrobe={},locked=False,revision=1,references={})
    def test_flow_keeps_marker_language_without_photo_or_painterly_defaults(self):
        prompt=compile_flow_prompt(self.project(),self.scene(),[self.character()])
        self.assertIn('thick black outlines',prompt)
        self.assertIn('oversized white round heads',prompt)
        self.assertNotIn('cinematic photography',prompt)
        self.assertNotIn('painterly rendering',prompt)
        self.assertNotIn('Photorealistic, clean crisp focus',prompt)
    def test_casting_uses_cartoon_identity_and_white_background(self):
        service=Service.__new__(Service)
        prompt=service.casting_snapshot(self.project(),self.character(),profile={'width':768})['prompt']
        self.assertIn('pure white background',prompt)
        self.assertIn('Exactly one',prompt)
        self.assertNotIn('natural skin detail',prompt)
        self.assertNotIn('expressive brushwork',prompt)
    def test_empty_frame_has_no_character_style_instruction(self):
        scene=dict(beat='Пустой кабинет.',source_quote='Пустой кабинет.',characters=[],visible_people=0,location='Кабинет')
        prompt,_=compile_prompt(self.project(),scene,[],allow_unlocked=True)
        self.assertIn('no people or body parts',prompt)
        self.assertNotIn('oversized white round heads',prompt)
    def test_wire_preserves_marker_style_as_required_rendering(self):
        data=dict(participants=[],cast_bindings=[],required_artifacts=[],direction='A bowl on a table',action='Bowl rests',state='intact',place='Room',period='1800s',time_layer='historical',source_status='documented',source={'quote':'A bowl.'},setting_facts=[],setting_context={'quote':'A room.'},issues=[])
        with patch('imagegen.generation_scene.packet',return_value=data):
            wire=compile_wire(self.project(),{})
        self.assertIsNone(wire['error']);self.assertIn('2D marker illustration',wire['prompt'])
    def test_other_styles_keep_existing_photo_output(self):
        p=self.project();p['style']='Cinematic photorealism, natural skin texture'
        self.assertFalse(is_marker_style(p['style']))
        prompt=compile_flow_prompt(p,self.scene(),[self.character()])
        self.assertIn('cinematic photography',prompt)
    def test_illustration_mode_has_no_portrait_requirement(self):
        from imagegen.domain import DomainError
        service=Service.__new__(Service)
        with self.assertRaises(DomainError):
            service.casting_snapshot(self.project('illustration'),self.character(),profile={'width':768})

    def test_portrait_does_not_inherit_long_scene_style_or_lose_identity_at_bridge_limit(self):
        p=self.project();p['style']=MARKER_PREFIX+', '+('educational classroom scene with multiple people. '*80)
        c=self.character();c['description']='Мужчина в очках'
        prompt=Service.__new__(Service).casting_snapshot(p,c,profile={'width':768})['prompt']
        self.assertLessEqual(len(prompt),2100)
        self.assertTrue(prompt.startswith('SOLO IDENTITY REFERENCE ONLY. Exactly one person'))
        self.assertIn('Identity data: Мужчина в очках',prompt[:2200])
        self.assertNotIn('SHOT-SCALE RULE',prompt)
        self.assertNotIn('Wide/long/establishing',prompt)
        self.assertNotIn('educational classroom scene with multiple people',prompt)

    def test_oversized_portrait_identity_is_not_silently_truncated(self):
        from imagegen.domain import DomainError
        c=self.character();c['description']='Мужчина в очках '+('длинные волосы '*200)
        with self.assertRaises(DomainError):
            Service.__new__(Service).casting_snapshot(self.project(),c,profile={'width':768})

    def test_medical_story_and_closeup_hand_detail_survive_marker_simplification(self):
        prompt=compile_flow_prompt(self.project(),self.scene(),[self.character()])
        self.assertIn('Close-up arms and hands may have outlined volume',prompt)
        self.assertIn('Medical story visibility:',prompt)
        self.assertIn('never infer new signs from a diagnosis alone',prompt)
        self.assertNotIn('arms and legs drawn as single black strokes',prompt)
        self.assertNotIn('single-stroke black limbs',prompt)

    def test_portrait_request_names_the_person_and_not_their_story(self):
        from imagegen.portrait_contract import portrait_description as shown
        for text,wanted in (
            ('Молодая девушка 16 лет, обвинившая министра в преступлении.','Молодая девушка 16 лет.'),
            ('Мужчина средних лет, бывший военный прокурор, изучавший дело министра.','Мужчина средних лет, бывший военный прокурор.'),
            ('Мужчина, академик, арестованный и умерший в тюрьме.','Мужчина, академик.'),
            ('Мужчина, родственник Нины, в доме которого она жила.','Мужчина, родственник Нины.'),
            ('Женщина 30 лет, одетая в серое пальто; носит очки. После ареста отца был допрошен.','Женщина 30 лет, одетая в серое пальто; носит очки.'),
            ('Пожилая женщина, ослепшая к старости, с седыми волосами.','Пожилая женщина, ослепшая к старости, с седыми волосами.'),
            ('A tall man of 50, who was convicted of murder, grey beard.','A tall man of 50, grey beard.')):
            self.assertEqual(shown(text),wanted)
        c=self.character();c['description']='Мужчина 40 лет, обвинённый в убийстве.'
        for style in (self.project()['style'],'Realistic film photograph'):
            prompt=Service.__new__(Service).casting_snapshot({**self.project(),'style':style},c,profile={'width':768})['prompt']
            self.assertIn('Мужчина 40 лет',prompt);self.assertNotIn('убийств',prompt)

    def test_explicit_visible_illness_is_preserved_in_identity_reference(self):
        from imagegen.portrait_contract import identity_description
        c=self.character();c['description']='Мужчина. Опухшая левая щека. Бледная кожа.'
        identity=identity_description(c['description'])
        self.assertIn('Опухшая левая щека',identity)
        prompt=Service.__new__(Service).casting_snapshot(self.project(),c,profile={'width':768})['prompt']
        self.assertIn('Опухшая левая щека',prompt)
        self.assertIn('do not invent visible signs from a diagnosis alone',prompt)

class WarmLamplightTests(unittest.TestCase):
    def data(self,scene=None):
        base=MarkerStyleTests()
        project=base.project();project['style']=WARM_PREFIX+', 2D hand-drawn cartoon illustration'
        return project,scene or base.scene(),base.character()
    def test_frames_have_cream_faces_and_lamplight_not_white_heads(self):
        p,s,c=self.data()
        for prompt in (compile_flow_prompt(p,s,[c]),compile_prompt(p,s,[c],allow_unlocked=True)[0]):
            self.assertIn('WARM CREAM',prompt);self.assertIn('deep navy',prompt)
            self.assertNotIn('white round heads',prompt)
            self.assertNotIn('cinematic photography',prompt);self.assertNotIn('painterly aesthetic',prompt)
            self.assertNotIn('blank circles',prompt)
        self.assertLessEqual(len(pack(compile_flow_prompt(p,s,[c]))),3600)
    def test_empty_frame_keeps_the_light_without_people(self):
        p,s,_=self.data(dict(beat='Пустой кабинет.',source_quote='Пустой кабинет.',characters=[],visible_people=0,location='Кабинет'))
        prompt,_=compile_prompt(p,s,[],allow_unlocked=True)
        self.assertIn('golden pool',prompt);self.assertNotIn('perfectly round',prompt)
    def test_portrait_is_cream_and_fits(self):
        p,_,c=self.data()
        prompt=Service.__new__(Service).casting_snapshot(p,c,profile={'width':768})['prompt']
        self.assertIn('WARM CREAM',prompt);self.assertNotIn('Flat white head',prompt);self.assertLessEqual(len(prompt),2600)
    def test_wire_uses_the_warm_text(self):
        data=dict(participants=[],cast_bindings=[],required_artifacts=[],direction='A bowl on a table',action='Bowl rests',state='intact',place='Room',period='1800s',time_layer='historical',source_status='documented',source={'quote':'A bowl.'},setting_facts=[],setting_context={'quote':'A room.'},issues=[])
        p,_,_=self.data()
        with patch('imagegen.generation_scene.packet',return_value=data):wire=compile_wire(p,{})
        self.assertIsNone(wire['error']);self.assertIn('WARM CREAM',wire['prompt'])
    def test_figures_are_slim_and_seen_whole(self):
        p,s,c=self.data()
        frame=pack(compile_flow_prompt(p,s,[c]))
        portrait=Service.__new__(Service).casting_snapshot(p,c,profile={'width':768})['prompt']
        for prompt in (frame,portrait):
            self.assertIn('three heads tall',prompt);self.assertIn('Never stout',prompt)
            self.assertNotIn('oversized',prompt.casefold())
        self.assertIn('Follow the CAMERA',frame)
        old=MarkerStyleTests().project()
        self.assertNotIn('three heads tall',compile_flow_prompt(old,s,[c]))
    def test_crowd_and_staff_share_the_design(self):
        p,s,c=self.data();s=dict(s,visible_people=None,source_quote='Врач сидит. Сзади стоит очередь.')
        full=compile_flow_prompt(p,s,[c])
        for prompt in (full,pack(full)):
            self.assertIn('Any person',prompt);self.assertIn('SAME',prompt)
            # Naming a queue or staff in the style put them into every frame.
            self.assertNotIn('queue',prompt);self.assertNotIn('staff',prompt)
            self.assertNotIn('eclared people',prompt);self.assertNotIn('eclared visible people',prompt)
    def test_unnamed_hero_keeps_the_same_look(self):
        p,s,c=self.data(dict(beat='Может, перепутали коробки.',source_quote='Может, перепутали коробки.',characters=[],character_ids=[],location='Кабинет',population_policy='source_unspecified'))
        s['implied_cast']=[dict(name='Врач',look='blue coat; dark hair',main=True),dict(name='Кассир',look='red coat',main=False)]
        prompt=pack(compile_flow_prompt(p,s,[]))
        self.assertIn('if one is shown, is @Врач, the same person as in the attached reference: blue coat; dark hair. Never a stranger',prompt)
        self.assertIn('@Кассир (reference attached) belongs to this scene: show only if',prompt)
        long=pack(compile_flow_prompt(p,dict(s,beat='Может, перепутали коробки. '*60),[]))
        self.assertIn('No captions',long);self.assertIn('no panels',long);self.assertNotIn('voice trails',long)
        p['style']=MARKER_PREFIX+', x';self.assertIn('Never a stranger',compile_flow_prompt(p,s,[]))
    def test_every_frame_repeats_the_look_of_the_chosen_portrait(self):
        from imagegen.appearance_design import portrait_look
        look=portrait_look({'character_description':'Пожилой мужчина. Носит чёрную кепку. Любит чай.',
                            'appearance_design':{'features':['a plain long coat in burgundy']}})
        self.assertEqual(look,'Носит чёрную кепку; a plain long coat in burgundy')
        p,s,c=self.data();c['portrait_look']=look
        self.assertIn('@Врач always looks like this unless the current source changes it: '+look,compile_flow_prompt(p,s,[c]))
        self.assertLessEqual(len(portrait_look({'character_description':'пальто '*90,'appearance_design':{'features':['x'*100]*5}})),260)
    def test_cream_head_is_counted(self):
        from PIL import Image,ImageDraw
        from imagegen.portrait_contract import marker_head_count
        image=Image.new('RGB',(400,400),'#7a4a2a');d=ImageDraw.Draw(image)
        d.ellipse((120,80,280,240),fill='#F6E7C8',outline='black',width=5)
        d.ellipse((165,140,175,155),fill='black');d.ellipse((225,140,235,155),fill='black')
        self.assertEqual(marker_head_count(image,WARM_PREFIX),1);self.assertEqual(marker_head_count(image),0)
    def test_automatic_look_has_no_curls_strands_or_ochre(self):
        from imagegen.appearance_design import appearance_design
        import re
        for gender in (None,{'value':'female'}):
            for i in range(200):
                c={'id':str(i),'description':'Покупатель'}
                look=' '.join(appearance_design(c,gender,warm=True)['features'])
                self.assertIsNone(re.search('curl|wavy|tousled|spiky|ochre|mustard',look),look)
        c={'id':'1','description':'Мужчина, кудрявые волосы, жёлтое пальто'}
        self.assertEqual(len(appearance_design(c,None,warm=True)['features']),1)
        plain=[appearance_design({'id':str(i),'description':'x'}) for i in range(50)]
        self.assertTrue(any('curl' in ' '.join(d['features']) for d in plain))
        self.assertEqual({d['version'] for d in plain},{'cast-design/1'})
    def test_story_action_and_contrasting_clothes_are_requested(self):
        p,s,c=self.data();c['description']='Мужчина'
        portrait=Service.__new__(Service).casting_snapshot(p,c,profile={'width':768})
        self.assertEqual(portrait['appearance_design']['version'],'cast-design/2-warm')
        frame=compile_flow_prompt(p,s,[c])
        self.assertIn('thin black stick legs',frame);self.assertIn('standing and staring',frame)
        self.assertIn('named people stand out',frame)
