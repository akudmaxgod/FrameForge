"""Rewrite a scene prompt that Google Flow refused under its content rules.

The bridge calls this on its own, so a refused frame is retried with a
softened prompt instead of stopping the story. The scene stays the same:
same people, place, framing and moment; only wording Flow tends to refuse
(nudity, gore, weapons aimed at people, minors in danger, real-person harm)
is replaced with a neutral, implied description.
"""
import hashlib
import json
from pathlib import Path

MAX_PROMPT = 4000
MAX_ATTEMPTS = 2

SYSTEM = (
    'You edit image prompts for Google Flow that were refused by its content policy. '
    'Return JSON {"prompt": "..."} with the same prompt rewritten so it passes the policy. '
    'Keep the language, structure, labels, quoted names, characters, place, camera, lighting and moment of the scene. '
    'Only change what could break the policy: nudity becomes tasteful clothing or covered silhouettes, '
    'blood and wounds become implied (shadow, aftermath, expressions), weapons are not aimed at people, '
    'violence is shown as tension before or after the act, no minors in danger, no sexual content, '
    'no hateful symbols. Attempt 2 must be noticeably more cautious than attempt 1. '
    'Do not add explanations. Keep it no longer than the original.'
)


class RewriteUnavailable(Exception):
    pass


def _cache(root):
    try:
        path = Path(root) / 'cache' / 'flow_safe_prompts'
        path.mkdir(parents=True, exist_ok=True)
        return path
    except (OSError, TypeError):
        return None


def soften(service, prompt, reason='', attempt=1, sdk_factory=None):
    prompt = str(prompt or '').strip()
    attempt = max(1, min(MAX_ATTEMPTS, int(attempt or 1)))
    if not prompt:
        raise RewriteUnavailable('пустой промпт')
    key = hashlib.sha256(f'{attempt}\n{prompt}'.encode('utf-8')).hexdigest()
    folder = _cache(getattr(service, 'root', None))
    cached = folder / f'{key}.txt' if folder else None
    if cached and cached.is_file():
        return cached.read_text(encoding='utf-8')
    from .material_search.ai_stock import api_key, make_sdk
    from .script_analysis.client import MODEL
    key_value = api_key(service)
    if not key_value:
        raise RewriteUnavailable('нет ключа DeepSeek')
    sdk = (sdk_factory or make_sdk)(key_value)
    try:
        response = sdk.chat.completions.create(
            model=MODEL, temperature=.2, response_format={'type': 'json_object'},
            extra_body={'thinking': {'type': 'disabled'}}, max_tokens=2000, stream=False,
            messages=[{'role': 'system', 'content': SYSTEM},
                      {'role': 'user', 'content': json.dumps(
                          {'attempt': attempt, 'flow_reason': str(reason or '')[:300], 'prompt': prompt},
                          ensure_ascii=False)}])
    except Exception as error:  # network, quota: the bridge keeps the frame for later
        raise RewriteUnavailable(str(error)[:200]) from None
    finally:
        close = getattr(sdk, 'close', None)
        if close:
            close()
    choice = response.choices[0] if response.choices else None
    try:
        text = str(json.loads(choice.message.content or '')['prompt']).strip()
    except (AttributeError, ValueError, KeyError, TypeError):
        raise RewriteUnavailable('ИИ вернул не промпт') from None
    if not text or text == prompt:
        raise RewriteUnavailable('ИИ не изменил промпт')
    text = text[:MAX_PROMPT]
    if cached:
        try:
            cached.write_text(text, encoding='utf-8')
        except OSError:
            pass
    return text
