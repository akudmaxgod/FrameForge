"""Exactly two logical passes; identical first two messages in both passes."""
from collections.abc import Callable
from contextlib import nullcontext
from dataclasses import asdict, dataclass, field
import hashlib
import json
import logging
import time
from pydantic import ValidationError
from .cache import DiskCache, script_key
from . import client as deepseek_client
from .client import JsonClient, is_chunk_phase, request_context
from .checks import check_analysis
from .chunking import CHUNK_THRESHOLD, split_script
from .errors import AnalysisError
from .invariants import normalize_registry, normalize_scenes
from .prompts import SYS_REGISTRY, SYS_SCENES, SYS_SCENES_CHUNK
from .schemas import Breakdown, Registry, Scene
from .stats import Stats

log = logging.getLogger(__name__)


@dataclass
class AnalysisResult:
    registry: Registry
    scenes: list[Scene]
    warnings: list[str] = field(default_factory=list)
    stats: Stats = field(default_factory=Stats)

    def to_dict(self) -> dict:
        return {"registry": self.registry.model_dump(), "scenes": [s.model_dump() for s in self.scenes],
                "warnings": self.warnings, "stats": asdict(self.stats)}


def structural_warnings(registry: Registry, scenes: list[Scene], script: str, known: list[str]) -> list[str]:
    """Model-free structural findings not yet in `known`. A failing check never breaks the analysis."""
    try:
        found = check_analysis(registry, scenes, script_length=len(script))
    except Exception:  # pragma: no cover - defensive: checks are advisory
        log.warning("structural_checks_failed", exc_info=True)
        return []
    return [w for w in found if w not in known]


def prefix_hash(messages: list[dict[str, str]]) -> str:
    return hashlib.sha256(json.dumps(messages[:2], ensure_ascii=False, separators=(",", ":")).encode("utf-8")).hexdigest()


class Analyzer:
    def __init__(self, client: JsonClient | None = None, cache: DiskCache | None = None, *, api_key: str | None = None):
        self.client = client
        self.cache = cache if cache is not None else DiskCache()
        self.api_key = api_key

    def analyze(self, script: str, *, use_cache: bool = True,
                on_progress: Callable[[str, int], None] | None = None, cache_only: bool = False,
                approve_retry: Callable[[str, str], bool] | None = None) -> AnalysisResult:
        if not isinstance(script, str) or not script.strip() or len(script) > 160_000:
            raise ValueError("Сценарий должен содержать от 1 до 160000 символов и не быть пустым.")
        started = time.perf_counter()
        key = script_key(script)
        stats = Stats()
        try:
            if use_cache:
                self.cache.ensure_writable()
            with self.cache.lock(key) if use_cache else nullcontext():
                warnings: list[str] = []
                data = self.cache.load(key) if use_cache else None
                if data is not None:
                    try:
                        registry = Registry.model_validate(data["registry"])
                        scenes = Breakdown.model_validate({"scenes": data["scenes"]}).scenes
                        cached_warnings = data["warnings"]
                        if not isinstance(cached_warnings, list) or any(not isinstance(w, str) for w in cached_warnings):
                            raise ValueError("invalid warnings")
                        registry, remap, fixes = normalize_registry(registry)
                        scenes, scene_fixes = normalize_scenes(scenes, registry, remap)
                        # Empty location is the documented unresolved-reference sentinel.
                        extra_fixes = [w for w in scene_fixes if "неизвестная локация ''" not in w]
                        if fixes or extra_fixes:
                            raise ValueError("cache invariants")
                        stats.result_cache_hit = True
                        if on_progress:
                            on_progress("Разбор загружен из локального кэша (SHA-256)", 95)
                        cached_warnings = [*cached_warnings, *structural_warnings(registry, scenes, script, cached_warnings)]
                        return self._finish(AnalysisResult(registry, scenes, list(cached_warnings), stats), key, started)
                    except (KeyError, ValueError, TypeError, ValidationError):
                        warnings.append("Повреждённый результат кэша отклонён; выполнен новый разбор.")
                        log.warning("cache_invalid script_hash=%s", key)
                if cache_only:
                    raise AnalysisError("Не найден базовый разбор этого сценария в кеше. Продолжение остановлено до обращения к DeepSeek.")
                checkpoint = self.cache.load_checkpoint(key) if use_cache else {}
                if checkpoint:
                    if not (checkpoint.get("pending") in ("A", "B", None) or is_chunk_phase(str(checkpoint.get("pending")))) or (
                        checkpoint.get("pending") != "A" and "registry" not in checkpoint
                    ):
                        raise AnalysisError("Контрольная точка DeepSeek повреждена. Платный запрос остановлен.")

                client = self.client or JsonClient(api_key=self.api_key, failed_dir=self.cache.directory.parent / "failures")
                try:
                    base = [{"role": "system", "content": SYS_REGISTRY},
                            {"role": "user", "content": "Сценарий:\n\n" + script}]
                    if "registry" in checkpoint:
                        try:
                            raw_registry = Registry.model_validate(checkpoint["registry"])
                        except ValidationError as error:
                            raise AnalysisError("Сохранённый реестр DeepSeek повреждён. Платный запрос остановлен.") from error
                        if on_progress:
                            on_progress("Глобальный реестр восстановлен из контрольной точки", 35)
                    else:
                        if on_progress:
                            on_progress("DeepSeek Flash: извлечение глобального реестра (проход 1/2)", 25)
                        raw_registry = self._ask(client, base, Registry, stats, key, "A",
                                                 checkpoint, use_cache, approve_retry)
                        from .repair import without_noise
                        raw_registry = without_noise(raw_registry, script)
                        if use_cache:
                            checkpoint = {"registry": raw_registry.model_dump(), "pending": None}
                            self.cache.save_checkpoint(key, checkpoint)
                    registry, remap, fixes = normalize_registry(raw_registry)
                    warnings.extend(fixes)
                    if len(script) > CHUNK_THRESHOLD:
                        raw_scenes = self._scenes_chunked(client, script, registry, raw_registry, stats, key,
                                                          checkpoint, use_cache, approve_retry, on_progress)
                    else:
                        if on_progress:
                            on_progress("DeepSeek Flash: разметка сцен сценария (проход 2/2)", 60)
                        continuation = base + [{"role": "assistant", "content": registry.model_dump_json()},
                                               {"role": "user", "content": SYS_SCENES + "\n\nИспользуй ТОЛЬКО id из реестра выше."}]
                        if prefix_hash(base) != prefix_hash(continuation):
                            raise AnalysisError("Внутренняя ошибка: изменён префикс второго прохода.")
                        raw_scenes = self._ask(client, continuation, Breakdown, stats, key, "B",
                                               checkpoint, use_cache, approve_retry).scenes
                    if on_progress:
                        on_progress("DeepSeek Flash: проверка инвариантов и целостности связей", 85)
                    scenes, fixes = normalize_scenes(raw_scenes, registry, remap)
                    warnings.extend(fixes)
                    warnings.extend(structural_warnings(registry, scenes, script, warnings))
                    result = AnalysisResult(registry, scenes, warnings, stats)
                    if use_cache:
                        try:
                            self.cache.save(key, result.to_dict())
                        except OSError:
                            warnings.append("Не удалось сохранить кэш; повторный запуск может стоить денег.")
                            log.warning("cache_write_failed script_hash=%s", key)
                        else:
                            try:
                                self.cache.clear_checkpoint(key)
                            except OSError:
                                log.warning("checkpoint_cleanup_failed script_hash=%s", key)
                    return self._finish(result, key, started)
                finally:
                    if self.client is None:
                        client.close()
        except AnalysisError as exc:
            stats.duration_ms = int((time.perf_counter() - started) * 1000)
            exc.stats = stats
            log.error("analysis_failed script_hash=%s stats=%s", key, json.dumps(asdict(stats)))
            raise

    def _scenes_chunked(self, client, script, registry, raw_registry, stats, key, checkpoint, use_cache,
                        approve_retry, on_progress) -> list[Scene]:
        """Scene pass for long scripts: one request per fragment with a compact registry and the tail of
        the previous scenes as context. Finished fragments are checkpointed, so a failure costs only the rest."""
        chunks = split_script(script)
        done: dict = dict(checkpoint.get("chunks") or {})
        state = {"registry": raw_registry.model_dump(), "chunks": done, "pending": checkpoint.get("pending")}
        system = SYS_SCENES_CHUNK + SYS_SCENES.split("\n", 1)[1]
        compact = json.dumps({
            "characters": [{"id": c.id, "name": c.name, "aliases": c.aliases} for c in registry.characters],
            "locations": [{"id": l.id, "name": l.name, "int_ext": l.int_ext} for l in registry.locations],
            "props": [{"id": p.id, "name": p.name} for p in registry.props],
        }, ensure_ascii=False, separators=(",", ":"))
        scenes: list[Scene] = []
        for number, chunk in enumerate(chunks, 1):
            phase = f"B{number}"
            if on_progress:
                on_progress(f"DeepSeek Flash: разметка сцен, часть {number} из {len(chunks)}",
                            60 + int(25 * (number - 1) / len(chunks)))
            if phase in done:
                try:
                    part = Breakdown.model_validate({"scenes": done[phase]}).scenes
                except ValidationError as error:
                    raise AnalysisError("Сохранённая часть разбора DeepSeek повреждена. Платный запрос остановлен.") from error
            else:
                tail = "".join(
                    f"- {s.heading}; место {s.location_id or 'не определено'}; участники {','.join(s.character_ids)}; {s.summary[:200]}\n"
                    for s in scenes[-2:])
                context = f"Контекст предыдущих сцен (не повторять):\n{tail}\n" if tail else ""
                messages = [{"role": "system", "content": system},
                            {"role": "user", "content": f"Реестр:\n{compact}\n\n{context}"
                                                        f"Фрагмент {number} из {len(chunks)}:\n\n{chunk}"}]
                part = self._ask(client, messages, Breakdown, stats, key, phase, state, use_cache, approve_retry).scenes
                done[phase] = [s.model_dump() for s in part]
                state["pending"] = None
                if use_cache:
                    self.cache.save_checkpoint(key, state)
            scenes.extend(part)
        return [s.model_copy(update={"index": i}) for i, s in enumerate(scenes)]

    def _ask(self, client, messages, schema, stats, key, phase, checkpoint, use_cache, approve_retry):
        if checkpoint.get("pending") == phase:
            from .repair import saved_answer
            from .stats import PRICE
            answer, size = saved_answer(self.cache.directory.parent / "failures", key, phase, schema)
            if answer:
                # Paid for in the run that refused it: about three characters to a token, so the ceiling still counts it.
                stats.cost_usd += (sum(len(m["content"]) for m in messages) * PRICE["in_miss"] + size * PRICE["out"]) / 3
                log.info("saved_answer_used phase=%s script_hash=%s", phase, key)
                return answer
            context = request_context(messages, schema, phase, key)
            if not approve_retry or not approve_retry(phase, context):
                raise AnalysisError(f"Проход {phase} ранее отправлен без сохранённого результата. "
                                    "Повтор DeepSeek требует подтверждения.")
        if use_cache:
            self.cache.save_checkpoint(key, {**checkpoint, "pending": phase})
        log.info("pass_start phase=%s script_hash=%s prefix_hash=%s", phase, key, prefix_hash(messages))
        requests_before = stats.requests
        try:
            return client.ask_json(messages, schema, stats, phase=phase, script_hash=key)
        except AnalysisError:
            # A local request guard can reject the payload before any dispatch.
            if use_cache and isinstance(client, deepseek_client.JsonClient) and stats.requests == requests_before:
                if checkpoint:
                    self.cache.save_checkpoint(key, checkpoint)
                else:
                    self.cache.clear_checkpoint(key)
            raise

    @staticmethod
    def _finish(result: AnalysisResult, key: str, started: float) -> AnalysisResult:
        result.stats.duration_ms = int((time.perf_counter() - started) * 1000)
        for warning in result.warnings:
            log.warning("invariant script_hash=%s warning=%s", key, warning)
        log.info("analysis_complete script_hash=%s scenes_count=%s stats=%s", key, len(result.scenes), json.dumps(asdict(result.stats)))
        return result


def analyze(script: str, *, use_cache: bool = True, api_key: str | None = None,
            on_progress: Callable[[str, int], None] | None = None, cache=None, cache_only=False,
            approve_retry: Callable[[str, str], bool] | None = None) -> AnalysisResult:
    return Analyzer(api_key=api_key, cache=cache).analyze(
        script, use_cache=use_cache, on_progress=on_progress, cache_only=cache_only, approve_retry=approve_retry
    )
