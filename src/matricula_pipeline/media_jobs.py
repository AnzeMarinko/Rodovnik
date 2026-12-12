"""Bounded local conversion workers with cancellation and abandoned-input cleanup."""

import fcntl
import logging
import shutil
import uuid
from concurrent.futures import ThreadPoolExecutor
from typing import BinaryIO

from werkzeug.datastructures import FileStorage

from .media import MediaRepository
from .normalization import CANCEL_CHECK, MediaError, normalize


class MediaJobs:
    def __init__(
        self, repository: MediaRepository, max_bytes: int, max_duration: float
    ) -> None:
        self.repository = repository
        self.max_bytes = max_bytes
        self.max_duration = max_duration
        self.work_root = repository.media_root / ".work"
        self.work_root.mkdir(exist_ok=True)
        self.executor = ThreadPoolExecutor(
            max_workers=2, thread_name_prefix="rodovnik-media"
        )
        for work in self.work_root.iterdir():
            if not work.is_dir():
                continue
            with (work / ".lock").open("a+b") as lock:
                try:
                    fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
                except BlockingIOError:
                    continue
                self.repository.job_status(
                    work.name, "error", "Prekinjena obdelava. Datoteko dodaj znova."
                )
                shutil.rmtree(work)

    def upload(
        self, tree_id: int, file: FileStorage, payload: dict[str, object]
    ) -> str:
        job_id = uuid.uuid4().hex
        work = self.work_root / job_id
        work.mkdir()
        lock = (work / ".lock").open("a+b")
        fcntl.flock(lock, fcntl.LOCK_EX)
        try:
            total = 0
            with (work / "input").open("wb") as target:
                while block := file.stream.read(1024 * 1024):
                    total += len(block)
                    if total > self.max_bytes:
                        raise MediaError(
                            "Datoteka presega nastavljeno omejitev velikosti."
                        )
                    target.write(block)
            if total == 0:
                raise MediaError("Izberi neprazno datoteko.")
            self.repository.begin_upload(tree_id, job_id, payload)
            self.executor.submit(self._run, tree_id, job_id, lock)
            return job_id
        except BaseException:
            lock.close()
            shutil.rmtree(work, ignore_errors=True)
            raise

    def _run(self, tree_id: int, job_id: str, lock: BinaryIO) -> None:
        work = self.work_root / job_id

        def cancelled() -> bool:
            job = self.repository.job(tree_id, job_id)
            return job is None or job["status"] == "cancelled"

        token = CANCEL_CHECK.set(cancelled)
        try:
            if cancelled():
                return
            self.repository.job_status(job_id, "processing")
            prepared = normalize(work / "input", work, self.max_duration)
            (work / "input").unlink(missing_ok=True)
            self.repository.publish(job_id, prepared)
        except MediaError as error:
            self.repository.job_status(job_id, "error", str(error))
        except Exception:
            logging.getLogger(__name__).exception("Local media processing failed")
            self.repository.job_status(
                job_id, "error", "Obdelava ni uspela. Obstoječe gradivo je ohranjeno."
            )
        finally:
            CANCEL_CHECK.reset(token)
            shutil.rmtree(work, ignore_errors=True)
            lock.close()
