"""Deterministic contract repairs and approved DeepSeek review."""
import hashlib
import re

def overlay_request(subject):
    # A physical instrument pointer is part of an object, not a diagram overlay.
    clean=re.sub(r'стрелк[а-яё]*\s+(?:циферблат[а-яё]*|часов|часов[а-яё]*|компас[а-яё]*|манометр[а-яё]*|весов|прибора)', '',subject,flags=re.I)
    term=r'(?:текст[а-яё]*|подпис[а-яё]*|стрел[а-яё]*|надпис[а-яё]*|цифр[а-яё]*|график[а-яё]*)'
    clean=re.sub(r'без\s+'+term+r'(?:(?:\s*,\s*|\s+и\s+|\s+или\s+)'+term+r')*','',clean,flags=re.I)
    return bool(re.search(r'график|стрелк|строк[аиу].{0,35}(?:текст|слов)|призыв\s+(?:поставить|подпис)',clean,re.I))

def repair_contract(plan,known=None):
    known=known or {};assets={**known,**{a.key:a for a in plan.assets}}
    for shot in plan.shots:
        if shot.layout=='comparison' and len(shot.asset_keys)==1 and len(shot.labels)>=2:
            # Keep the supplied state and explanation; never fabricate a second image.
            shot.layout='hero_caption';shot.presentation_motion='none'
            shot.focus=shot.support_quote[:350]
        if shot.presentation_motion!='none' and (len(shot.asset_keys)!=1 or shot.layout=='comparison'):
            shot.presentation_motion='none'
        if shot.support_asset_key and (shot.support_asset_key not in assets or shot.support_asset_key in shot.asset_keys or len(shot.asset_keys)!=1 or shot.layout=='comparison'):
            shot.support_asset_key='';shot.support_cue_quote=''
        if shot.layout!='comparison' or len(shot.asset_keys)!=2:continue
        first,second=(assets.get(k) for k in shot.asset_keys)
        if not first or not second or first.identity.casefold()!=second.identity.casefold() or first.view.casefold()==second.view.casefold():continue
        # Already accepted illustrations are immutable. Derive a separate camera
        # specification for this comparison, preserving subject and state exactly.
        key=second.key[:49]+'_v_'+hashlib.sha256(first.view.encode()).hexdigest()[:10]
        aligned=assets.get(key) or second.model_copy(update={'key':key,'view':first.view},deep=True)
        if key not in assets:plan.assets.append(aligned);assets[key]=aligned
        shot.asset_keys[1]=key
    return plan

class LocalScienceReview:
    """Use the existing paid-request gate for every additional DeepSeek request."""
    def __init__(self, service):
        self.service = service

    def authorize_extra_pass(self, messages, schema, script_hash):
        from .paid_pass_approval import gate
        from .script_analysis.client import request_context
        return gate.request(str(self.service.root.resolve()), request_context(messages, schema, 'C', script_hash),
                            'Дополнительный проход научного монтажа')

    def generate_plan(self, payload, schema):
        from .script_analysis.errors import AnalysisError
        raise AnalysisError('Дополнительный проход DeepSeek не выполнен. Черновик и принятые кадры сохранены.')

    def ask_json(self, messages, schema, stats, *, phase, script_hash):
        import os
        from .script_analysis.client import JsonClient
        from .script_analysis.errors import AnalysisError
        permit = self.authorize_extra_pass(messages, schema, script_hash)
        if permit is None:
            raise AnalysisError('Проверка плана требует согласия на дополнительный проход DeepSeek. Черновик сохранён.')
        key = self.service.settings().get('deepseek_api_key') or os.environ.get('DEEPSEEK_API_KEY')
        client = JsonClient(api_key=key, authorization=permit)
        try:
            return client.ask_json(messages, schema, stats, phase=phase, script_hash=script_hash)
        finally:
            client.close()
