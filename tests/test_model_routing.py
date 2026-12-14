import copy
import unittest
from types import SimpleNamespace
from unittest.mock import patch
from imagegen import narrative_frame_focus as focus
from imagegen.story_visual_plan import anonymous_role, request_adapter, parent_document
from tests.test_source_review_resume import scene, proposal


class AnonymousRoleTests(unittest.TestCase):
    def item(self,story):
        data=scene(story,story);return focus.frame_input(story,parent_document(story,[data]),{**data,'narrative_beat':{'ordinal':1}})
    def test_geographical_qualifier_is_not_a_personal_name(self):
        item=self.item('Жители Кахокии строили насыпь.')
        self.assertTrue(anonymous_role('житель Кахокии',item))
        self.assertTrue(anonymous_role('археолог',item))
    def test_personal_names_and_named_professions_are_not_duplicated(self):
        item=self.item('Илья осматривал пациента. John Snow ждал.')
        for name in ('Илья','врач Илья','John Snow','worker John'):
            with self.subTest(name=name):self.assertFalse(anonymous_role(name,item))
    def test_actual_adapter_preserves_two_anonymous_place_qualified_slots(self):
        story='Жители Кахокии строили насыпь.';item=self.item(story)
        value=proposal(item,'насыпь');value['participants']=[{'name':'житель Кахокии','kind':'human','role':'actor','evidence':item['narration']} for _ in range(2)]
        value['visual_direction']='Two residents construct an earthen mound.'
        def request(*args,**kwargs):return {'frames':[copy.deepcopy(value)]}
        request.identity='fixture'
        with patch('imagegen.story_visual_plan.focus.client_request',return_value=request):
            result=request_adapter(SimpleNamespace(model='fixture'))('unused',[item])['frames'][0]
        self.assertEqual(len(result['participants']),2);self.assertNotEqual(result['participants'][0]['name'],result['participants'][1]['name'])
        focus.validate_focus(result,item,story)
    def test_same_named_person_is_not_changed_into_two_anonymous_people(self):
        story='Илья осматривал пациента.';item=self.item(story)
        value=proposal(item,'Илья');value['participants']=[{'name':'Илья','kind':'human','role':'actor','evidence':item['narration']} for _ in range(2)]
        value['subject_state']='living';value['visual_direction']='Two people stand in the room.'
        def request(*args,**kwargs):return {'frames':[copy.deepcopy(value)]}
        request.identity='fixture'
        with patch('imagegen.story_visual_plan.focus.client_request',return_value=request):
            result=request_adapter(SimpleNamespace(model='fixture'))('unused',[item])['frames'][0]
        self.assertEqual([p['name'] for p in result['participants']],['Илья','Илья'])
        with self.assertRaisesRegex(ValueError,'повторён'):focus.validate_focus(result,item,story)


if __name__=='__main__':unittest.main()
