"""Metadata-only background analysis of imported media."""
import threading
import logging
from pathlib import Path
from typing import Any, Dict, Optional

from .db import dump, now, uid
from .domain import DomainError

logger = logging.getLogger(__name__)

class MediaAnalysis:
    """Coordinates metadata analysis of imported media segments."""

    def __init__(self, service):
        self.service = service
        self.db = service.db
        self._active_worker: Optional[threading.Thread] = None

    def start_job(self, project_id: str) -> Dict[str, Any]:
        """Start or resume background analysis job for project media segments."""
        self.service.project(project_id)

        # Check for already running job
        running = self.db.one(
            "SELECT * FROM media_analysis_jobs WHERE project_id=? AND state IN ('queued', 'running')",
            (project_id,)
        )
        if running:
            return self.get_job_status(project_id, running["id"])

        # Count pending segments
        pending_segments = self.db.all(
            "SELECT id FROM media_segments WHERE project_id=? AND analysis_status IN ('pending', 'failed')",
            (project_id,)
        )
        total_count = len(pending_segments)

        job_id = uid()
        t_now = now()
        with self.db.transaction() as conn:
            conn.execute("""
                INSERT INTO media_analysis_jobs(
                    id, project_id, state, progress, total_segments, processed_segments,
                    current_step, model, created_at, updated_at
                ) VALUES (?, ?, 'queued', 0.0, ?, 0, 'Ожидание запуска', 'metadata', ?, ?)
            """, (job_id, project_id, total_count, t_now, t_now))

        # Launch worker thread
        worker = threading.Thread(target=self._process_job, args=(project_id, job_id), daemon=True)
        worker.start()

        return self.get_job_status(project_id, job_id)

    def cancel_job(self, project_id: str, job_id: str) -> Dict[str, Any]:
        self.service.project(project_id)
        with self.db.transaction() as conn:
            conn.execute(
                "UPDATE media_analysis_jobs SET cancel_requested=1, state='cancelled', updated_at=? WHERE id=? AND project_id=?",
                (now(), job_id, project_id)
            )
        return self.get_job_status(project_id, job_id)

    def get_job_status(self, project_id: str, job_id: str) -> Dict[str, Any]:
        self.service.project(project_id)
        job = self.db.one("SELECT * FROM media_analysis_jobs WHERE id=? AND project_id=?", (job_id, project_id))
        if not job:
            raise DomainError("Задание анализа не найдено.", 404)
        return job

    def get_active_or_latest_job(self, project_id: str) -> Optional[Dict[str, Any]]:
        self.service.project(project_id)
        return self.db.one(
            "SELECT * FROM media_analysis_jobs WHERE project_id=? ORDER BY created_at DESC LIMIT 1",
            (project_id,)
        )

    def analyze_single_segment(self, segment):
        item = self.db.one("SELECT * FROM media_library_items WHERE id=?", (segment['item_id'],)) if segment.get('item_id') else None
        item = item or {}
        source = item.get('original_name') or item.get('title') or Path(item.get('file_path') or '').stem
        tags = ', '.join(filter(None, (source, item.get('description') or '')))
        return {'analysis_summary': ('По метаданным: ' + tags + '. ' if tags else '') +
                'Не проверено визуально.', 'scene_type': '', 'setting': '',
                'recommended_montage_roles': ['b-roll']}

    def _process_job(self, project_id: str, job_id: str) -> None:
        """Background worker thread processing pending segments sequentially."""
        try:
            with self.db.transaction() as conn:
                conn.execute(
                    "UPDATE media_analysis_jobs SET state='running', started_at=?, updated_at=? WHERE id=?",
                    (now(), now(), job_id)
                )

            # Query all pending segments for project
            segments = self.db.all(
                "SELECT * FROM media_segments WHERE project_id=? AND analysis_status IN ('pending', 'failed') ORDER BY created_at ASC",
                (project_id,)
            )

            total = len(segments)
            processed = 0

            for seg in segments:
                # Check for cancellation
                job = self.db.one("SELECT cancel_requested FROM media_analysis_jobs WHERE id=?", (job_id,))
                if job and job.get("cancel_requested"):
                    break

                seg_id = seg["id"]
                step_desc = f"Анализ отрезка {processed + 1} из {total}"
                with self.db.transaction() as conn:
                    conn.execute("""
                        UPDATE media_analysis_jobs SET
                            current_step=?, processed_segments=?, progress=?, updated_at=?
                        WHERE id=?
                    """, (step_desc, processed, round(processed / max(total, 1), 2), now(), job_id))

                try:
                    analysis = self.analyze_single_segment(seg)

                    with self.db.transaction() as conn:
                        conn.execute("""
                            UPDATE media_segments SET
                                analysis_status='completed',
                                analysis_summary=?,
                                dominant_subject=?,
                                scene_type=?,
                                setting=?,
                                period_epoch=?,
                                mood=?,
                                objects_json=?,
                                actions_json=?,
                                people_count=?,
                                visual_defects_json=?,
                                recommended_montage_roles_json=?,
                                analysis_model='metadata',
                                analysis_error=NULL,
                                updated_at=?
                            WHERE id=?
                        """, (
                            analysis.get("analysis_summary", ""),
                            analysis.get("dominant_subject", ""),
                            analysis.get("scene_type", "b-roll"),
                            analysis.get("setting", "interior"),
                            analysis.get("period_epoch", ""),
                            analysis.get("mood", ""),
                            dump(analysis.get("objects", [])),
                            dump(analysis.get("actions", [])),
                            int(analysis.get("people_count", 0)),
                            dump(analysis.get("visual_defects", [])),
                            dump(analysis.get("recommended_montage_roles", [])),
                            now(),
                            seg_id
                        ))
                except Exception as e:
                    logger.exception("Failed analyzing segment %s: %s", seg_id, e)
                    with self.db.transaction() as conn:
                        conn.execute("""
                            UPDATE media_segments SET
                                analysis_status='failed',
                                analysis_error=?,
                                updated_at=?
                            WHERE id=?
                        """, (str(e), now(), seg_id))

                processed += 1

            # Job finished
            with self.db.transaction() as conn:
                conn.execute("""
                    UPDATE media_analysis_jobs SET
                        state=CASE WHEN cancel_requested=1 THEN 'cancelled' ELSE 'completed' END,
                        error=(SELECT CASE WHEN COUNT(*)>0 THEN 'Не все материалы удалось проанализировать. Повторите анализ для неудачных отрезков.' ELSE NULL END FROM media_segments WHERE project_id=? AND analysis_status='failed'),
                        progress=1.0,
                        processed_segments=?,
                        current_step='Анализ завершён',
                        finished_at=?,
                        updated_at=?
                    WHERE id=?
                """, (project_id, processed, now(), now(), job_id))

        except Exception as e:
            logger.exception("Fatal error in media analysis job %s: %s", job_id, e)
            with self.db.transaction() as conn:
                conn.execute(
                    "UPDATE media_analysis_jobs SET state='failed', error=?, updated_at=? WHERE id=?",
                    (str(e), now(), job_id)
                )
