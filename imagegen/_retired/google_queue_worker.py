"""Archived remote queue runner."""
import threading
from imagegen.google_queue import configured_queue


class GoogleQueueWorker:
    """Bounded polling resumes saved API requests, independently of generation."""
    def __init__(self, service):
        self.service = service
        self.stop_event = threading.Event()
        self.thread = None

    def start(self):
        if self.thread and self.thread.is_alive():
            return
        self.stop_event.clear()
        self.thread = threading.Thread(target=self.run,daemon=True,name='google-api-queue')
        self.thread.start()

    def stop(self):
        self.stop_event.set()
        if self.thread:
            self.thread.join(timeout=2)

    def run(self):
        while not self.stop_event.is_set():
            try:
                queue = configured_queue(self.service.root,self.service.settings())
                if queue is not None:
                    queue.run_once()
                    self.service.resume_google_image_reviews(queue)
                    self.service.resume_google_reference_reviews(queue)
                    self.service.resume_google_source_batches(queue)
            except Exception:
                # No credential-bearing exceptions or payloads in application logs.
                import logging
                logging.getLogger(__name__).warning('Google API queue unavailable; saved jobs retained.')
            self.stop_event.wait(2)


import json
import urllib.error
import urllib.request
from uuid import uuid4
from imagegen.google_queue import GoogleQueue, fingerprint


class LegacyGoogleDispatcher(GoogleQueue):
    def run_once(self, *, timeout=30, transport=None):
        job = self.claim(lease_seconds=max(240, timeout + 60))
        if not job:
            return None
        # Eight scene plans plus the full narration can take longer than the
        # short connectivity checks. Both direct and background dispatch must
        # use the same allowance; a competing worker must not shorten it.
        if job['category'] == 'source_plan':
            timeout = max(timeout, 120)
        # No redirects: credentials must never be forwarded to another host.
        class NoRedirect(urllib.request.HTTPRedirectHandler):
            def redirect_request(self, req, fp, code, msg, headers, newurl):
                return None
        if transport is None:
            transport = urllib.request.build_opener(NoRedirect()).open
        request = urllib.request.Request(job['url'], data=job['payload'].encode() if job['payload'] is not None else None,
                         headers={'Content-Type':'application/json','x-goog-api-key':self.keys[job['credential_hash']]})
        try:
            with transport(request, timeout=timeout) as response:
                raw = response.read()
            try:
                result = json.loads(raw.decode('utf-8'))
            except (ValueError,UnicodeError):
                self._finish(job,'error_response',reason='invalid_json')
                return self.inspect(job['id'])
            if not isinstance(result, dict):
                self._finish(job, 'error_response', reason='invalid_json_shape')
            elif 'error' in result:
                self._finish(job, 'error_response', reason='api_error_body')
            else:
                usage = result.get('usageMetadata') or {}
                actual = usage.get('promptTokenCount') if isinstance(usage, dict) else None
                actual = actual if type(actual) is int and actual >= 0 else None
                self._finish(job, 'succeeded', response=result, actual=actual)
        except urllib.error.HTTPError as error:
            body = error.read(16000).decode('utf-8', errors='replace')
            if error.code == 429:
                self._finish(job,'waiting_quota',until=self._retry_at(error.headers,body),reason='quota_429',cooldown=True)
            elif error.code in (401,403) or (error.code == 400 and any(x in body.upper() for x in ('API_KEY_INVALID','API KEY NOT VALID','API_KEY_EXPIRED'))):
                # Credential failures cannot multiply project quota. Disable the
                # credential, expose an access error; no endless retries.
                self._finish(job,'error_access',until=self.clock()+3600,reason='credential_rejected',credential=True)
            elif error.code in (500,502,503,504) and job['attempts'] < 3:
                self._finish(job,'retry_wait',until=self.clock()+min(60,5*2**job['attempts']),reason='temporary_api_error')
            else:
                self._finish(job,'error_request',reason='http_'+str(error.code))
        except (OSError, TimeoutError, ValueError, UnicodeError):
            self._finish(job,'transport_unknown',reason='no_confirmed_response')
        return self.inspect(job['id'])

    def submit(self, url, payload, *, project, model, category, context='', estimated=None):
        from imagegen.review_policy import category_enabled
        if not category_enabled(category):
            raise ValueError('Automatic visual review was cancelled by the user')
        self._validate_url(url,model,payload)
        serialized = json.dumps(payload, sort_keys=True, ensure_ascii=False, separators=(',', ':')) if payload is not None else None
        if estimated is None:
            from imagegen.google_token_budget import input_reservation
            estimated = input_reservation(payload, model)
        if type(estimated) is not int or estimated < 1:
            raise ValueError('A positive input-token reservation is required')
        identity = fingerprint({'url': url, 'payload': payload, 'model': model,
                                'project': project, 'category': category, 'context': context})
        now = self.clock()
        with self._db() as db:
            db.execute('BEGIN IMMEDIATE')
            row = db.execute('SELECT * FROM jobs WHERE identity=?', (identity,)).fetchone()
            if row:
                return row['id']
            job_id = str(uuid4())
            pause = db.execute('SELECT paused FROM project_pauses WHERE project=?',(project,)).fetchone()
            db.execute('''INSERT INTO jobs(id,identity,project,model,category,url,payload,estimated,
                          state,created,updated,paused) VALUES(?,?,?,?,?,?,?,?,?,?,?,?)''',
                       (job_id, identity, project, model, category, url, serialized, estimated,
                        'queued', now, now,pause['paused'] if pause else 0))
            return job_id
