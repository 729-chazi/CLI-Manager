#!/usr/bin/env python3
"""jobs — 后台任务：长耗时操作（版本检查、升级）都以任务形式跑，前端轮询进度。"""
import threading
import time
import uuid


class Job:
    def __init__(self, kind, title):
        self.id = uuid.uuid4().hex[:12]
        self.kind = kind
        self.title = title
        self.status = "pending"     # pending | running | done | failed
        self.log = []
        self.started_at = time.time()
        self.ended_at = None
        self.result = None
        self.error = None
        self.progress = 0
        self.progress_total = 0
        self._lock = threading.Lock()

    def write(self, line):
        stamp = time.strftime("%H:%M:%S")
        with self._lock:
            self.log.append("[%s] %s" % (stamp, line))

    def set_progress(self, done, total):
        with self._lock:
            self.progress = done
            self.progress_total = total

    def to_dict(self, with_log=True):
        with self._lock:
            data = {
                "id": self.id,
                "kind": self.kind,
                "title": self.title,
                "status": self.status,
                "started_at": self.started_at,
                "ended_at": self.ended_at,
                "progress": self.progress,
                "progress_total": self.progress_total,
                "result": self.result,
                "error": self.error,
            }
            if with_log:
                data["log"] = list(self.log)
            return data


class JobManager:
    def __init__(self):
        self._jobs = {}
        self._order = []
        self._lock = threading.Lock()

    def create(self, kind, title):
        job = Job(kind, title)
        with self._lock:
            self._jobs[job.id] = job
            self._order.append(job.id)
            if len(self._order) > 200:
                oldest = self._order.pop(0)
                self._jobs.pop(oldest, None)
        return job

    def create_if_idle(self, kind, title, conflict_kinds):
        """Atomically create a job only if no active job matches conflict_kinds.

        Returns (job, None) on success, or (None, conflicting_job) if busy.
        """
        with self._lock:
            for jid in self._order:
                existing = self._jobs.get(jid)
                if not existing or existing.kind not in conflict_kinds:
                    continue
                with existing._lock:
                    is_active = existing.status in ("pending", "running")
                if is_active:
                    return None, existing
            job = Job(kind, title)
            self._jobs[job.id] = job
            self._order.append(job.id)
            if len(self._order) > 200:
                oldest = self._order.pop(0)
                self._jobs.pop(oldest, None)
            return job, None

    def submit(self, job, fn):
        """Run fn(job) on a worker thread; job status is maintained here."""
        def runner():
            with job._lock:
                job.status = "running"
            job.write("任务开始")
            try:
                result = fn(job)
                with job._lock:
                    job.result = result
                    job.status = "done"
                job.write("任务完成")
            except Exception as exc:  # noqa: BLE001
                with job._lock:
                    job.error = str(exc)
                    job.status = "failed"
                job.write("任务失败: %s" % exc)
            finally:
                with job._lock:
                    job.ended_at = time.time()

        thread = threading.Thread(target=runner, daemon=True)
        thread.start()
        return job

    def get(self, job_id):
        with self._lock:
            return self._jobs.get(job_id)

    def list(self):
        with self._lock:
            return [self._jobs[i].to_dict(with_log=False) for i in reversed(self._order)]

    def active(self):
        with self._lock:
            return [self._jobs[i] for i in self._order
                    if self._jobs[i].status in ("pending", "running")]
