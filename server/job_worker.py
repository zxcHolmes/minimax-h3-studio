"""Single-threaded inference queue and engine lifecycle ownership."""

import concurrent.futures
import logging
import queue
import threading
import time
import traceback
from engine_errors import Canceled, MemoryPressure, QueueBusy
from runtime_memory import is_memory_error
from job_views import job_strength
from audio_tools_catalog import TOOLS
from model_catalog import DEFAULT_MUSIC_MODEL, RELAYVSR_MODELS

log = logging.getLogger("h3")


class Worker(threading.Thread):
    """Owns the engine; executes queued jobs strictly one at a time."""

    def __init__(self, store, engine, settings):
        super().__init__(daemon=True, name="h3-worker")
        self.settings = settings
        self.store = store
        self.engine = engine
        self.queue = queue.Queue()
        self.running_id = None
        self.speech_jobs = {}  # running pooled speech job id -> cancel requested
        self.audio_tool_cancel = None
        self.dictating = False
        self._idle_lock = threading.Lock()
        self.state = "loading"
        self.load_error = None
        self.loaded_at = None

    def run(self):
        try:
            t0 = time.perf_counter()
            self.engine.load()
            self.loaded_at = time.time()
            self.state = "ready"
            log.info("engine ready in %.1fs", time.perf_counter() - t0)
        except Exception:
            self.state = "error"
            self.load_error = traceback.format_exc()
            log.error("engine failed to load:\n%s", self.load_error)
            return
        for job_id in self.store.queued_ids():
            self.queue.put(job_id)
        while True:
            item = self.queue.get()
            if callable(item):
                item()
            else:
                self._run_one(item)
            if self.state == "error":
                return

    def is_idle(self):
        return (
            self.running_id is None
            and not self.speech_jobs
            and not self.dictating
            and not self.store.queued_ids()
        )

    def call_if_idle(self, fn, *, busy_error="jobs are running or queued", mark_dictating=False):
        """Schedule fn on the worker thread only while idle; raises QueueBusy otherwise."""
        with self._idle_lock:
            if self.dictating:
                raise QueueBusy("voice input is already in progress")
            if self.running_id is not None or self.speech_jobs or self.store.queued_ids():
                raise QueueBusy(busy_error)
            if mark_dictating:
                self.dictating = True
            future = concurrent.futures.Future()

            def task():
                recover_memory = False
                try:
                    result = fn()
                except Exception as exc:
                    recover_memory = is_memory_error(exc, getattr(self.engine, "mm", None))
                    if not recover_memory:
                        future.set_exception(exc)
                else:
                    future.set_result(result)
                finally:
                    if hasattr(self.engine, "memory") and not recover_memory:
                        try:
                            self.engine.memory.observe()
                        except Exception:
                            log.exception("failed to record GPU memory status")
                    if mark_dictating and not recover_memory:
                        with self._idle_lock:
                            self.dictating = False
                if recover_memory:
                    try:
                        if hasattr(self.engine, "memory"):
                            state = self.engine.memory.recover()
                            log.warning("idle task memory recovered: %s", state)
                        future.set_exception(
                            MemoryPressure(
                                "GPU memory exhausted. Cached models were released; try again."
                            )
                        )
                    except Exception:
                        self.state = "error"
                        self.load_error = (
                            "GPU memory recovery failed; restart the server before running more jobs."
                        )
                        log.exception("GPU recovery failed; stopping inference worker")
                        future.set_exception(MemoryPressure(self.load_error))
                    finally:
                        if mark_dictating:
                            with self._idle_lock:
                                self.dictating = False

            self.queue.put(task)
            return future

    def call(self, fn):
        """Run fn on the worker thread after the jobs queued before it; returns a concurrent Future."""
        future = concurrent.futures.Future()

        def task():
            try:
                future.set_result(fn())
            except Exception as exc:
                future.set_exception(exc)

        self.queue.put(task)
        return future

    def cancel(self, job_id):
        """Cancel one running job; pooled speech jobs stop only their own audio.cpp instance."""
        audio_tool = self.audio_tool_cancel
        if job_id in self.speech_jobs:
            self.speech_jobs[job_id] = True
            self.engine.audio_cpp.request_stop(owner=job_id)
        elif audio_tool is not None and audio_tool[0] == job_id:
            audio_tool[1].set()
        elif self.running_id == job_id:
            self.engine.cancel()

    def _next_speech(self):
        """Pop the queue head if it is a speech job (any speech model); keeps queue order."""
        with self.queue.mutex:
            while self.queue.queue:
                head = self.queue.queue[0]
                if callable(head):
                    return None
                job = self.store.get(head)
                if not job or job["status"] != "queued":
                    self.queue.queue.popleft()  # _run_one would skip it as well
                    continue
                if job["mode"] != "tts":
                    return None
                self.queue.queue.popleft()
                return job
        return None

    def _run_speech_batch(self, first):
        """Run consecutive queued speech jobs on the audio.cpp pool, one per instance, rolling."""
        task = self.engine.speech_task(first["audio_model"], first["audio_options"] or {})
        try:
            self.engine._prepare_task(task)
        except Exception:
            return False  # the single-job path reports the failure with memory recovery
        size = self.engine.audio_cpp.size
        self.running_id = first["id"]
        running, job = {}, first
        with concurrent.futures.ThreadPoolExecutor(size, thread_name_prefix="h3-speech") as pool:
            while True:
                while len(running) < size:
                    job = job or self._next_speech()
                    if not job:
                        break
                    self.speech_jobs[job["id"]] = False
                    running[pool.submit(self._run_speech, job)] = job["id"]
                    job = None
                if not running:
                    break
                done, _ = concurrent.futures.wait(list(running), timeout=0.5,
                                                  return_when=concurrent.futures.FIRST_COMPLETED)
                for future in done:
                    running.pop(future)
        self.running_id = None
        try:
            self.engine.memory.observe()
        except Exception:
            log.exception("failed to record GPU memory status")
        return True

    def _run_speech(self, job):
        job_id = job["id"]

        def check():
            if self.speech_jobs.get(job_id) or self.engine._cancel:
                raise Canceled()

        last = {"t": 0.0}

        def on_progress(stage, fraction):
            now = time.monotonic()
            if fraction in (0.0, 1.0) or now - last["t"] > 0.5:
                last["t"] = now
                self.store.update(job_id, stage=stage, progress=round(fraction, 3))

        self.store.update(job_id, status="running", started_at=time.time(), stage="encoding", progress=0.0)
        try:
            source = self.settings.uploads / job["input_media"] if job["input_media"] else None
            output = f"{job_id}.wav"
            result = self.engine.generate_speech(model=job["audio_model"], text=job["prompt"],
                options=job["audio_options"] or {}, source_path=source, seed=job["seed"],
                audio_path=self.settings.speech / output, on_progress=on_progress,
                prepared=True, check=check, owner=job_id)
            self.store.update(job_id, status="done", stage="done", progress=1.0, audio=output,
                duration=result["seconds"], result=result, finished_at=time.time())
            log.info("job %s done tts", job_id)
        except Canceled:
            self.store.update(job_id, status="canceled", finished_at=time.time())
            log.info("job %s canceled", job_id)
        except Exception:
            err = traceback.format_exc()
            self.store.update(job_id, status="failed", error=err[-4000:], finished_at=time.time())
            log.error("job %s failed:\n%s", job_id, err)
        finally:
            self.speech_jobs.pop(job_id, None)

    def _run_one(self, job_id):
        job = self.store.get(job_id)
        if not job or job["status"] != "queued":
            return
        pool = getattr(self.engine, "audio_cpp", None)
        if job["mode"] == "tts" and pool is not None and pool.size > 1 and self._run_speech_batch(job):
            return
        audio_cancel = threading.Event() if job["mode"] in TOOLS else None
        if audio_cancel is not None:
            self.audio_tool_cancel = (job_id, audio_cancel)
        self.running_id = job_id
        self.store.update(
            job_id,
            status="running",
            started_at=time.time(),
            stage="preprocessing" if audio_cancel is not None else (
                "loading" if job["mode"] in ("remove_background", "vision") else "encoding"
            ),
            progress=0.0,
        )
        last = {"t": 0.0}

        def on_progress(stage, fraction):
            now = time.monotonic()
            if fraction in (0.0, 1.0) or stage != last.get("stage") or now - last["t"] > 0.5:
                last.update(t=now, stage=stage)
                self.store.update(job_id, stage=stage, progress=round(fraction, 3))

        recover_memory = False
        video, thumb = f"{job_id}.mp4", f"{job_id}.jpg"
        try:
            if audio_cancel is not None:
                def check_audio():
                    if audio_cancel.is_set():
                        raise Canceled()

                output = f"{job_id}.wav"
                check_audio()
                result = self.engine.process_audio(self.settings, job, self.settings.music / output, on_progress, check_audio)
                self.store.update(job_id, status="done", stage="done", progress=1.0, audio=output,
                                  duration=result["seconds"], result=result, finished_at=time.time())
                log.info("job %s done %s", job_id, job["mode"])
                return

            if job["mode"] in ("tts", "asr"):
                options = job["audio_options"] or {}
                source = self.settings.uploads / job["input_media"] if job["input_media"] else None
                output = f"{job_id}.wav" if job["mode"] == "tts" else None
                if job["mode"] == "tts":
                    result = self.engine.generate_speech(model=job["audio_model"], text=job["prompt"], options=options,
                        source_path=source, seed=job["seed"], audio_path=self.settings.speech / output, on_progress=on_progress)
                else:
                    result = self.engine.transcribe(model=job["audio_model"], source_path=source, options=options,
                        folder=self.settings.transcripts, job_id=job_id, on_progress=on_progress)
                self.store.update(job_id, status="done", stage="done", progress=1.0, audio=output,
                    duration=result["seconds"], result=result, finished_at=time.time())
                log.info("job %s done %s", job_id, job["mode"])
                return
            if job["mode"] == "i23d":
                model = f"{job_id}.glb"
                result = self.engine.generate_3d(
                    image_path=self.settings.uploads / job["image"],
                    model_path=self.settings.models3d / model,
                    thumb_path=self.settings.thumbs / thumb,
                    seed=job["seed"],
                    **job["mesh_options"],
                    on_progress=on_progress,
                )
                self.store.update(
                    job_id,
                    status="done",
                    stage="done",
                    progress=1.0,
                    model_3d=model,
                    thumb=thumb,
                    result=result,
                    finished_at=time.time(),
                )
                log.info("job %s done %s", job_id, result)
                return
            if job["mode"] == "vision":
                output = self.settings.pictures / "vision" / job_id
                result = self.engine.analyze_image(
                    model=job["image_model"], task=job["preset"], query=job["prompt"],
                    source_path=self.settings.uploads / job["image"],
                    output_dir=output, on_progress=on_progress,
                )
                file = result["vision"].get("picture")
                picture = f"vision/{job_id}/{file}" if file else None
                self.store.update(
                    job_id, status="done", stage="done", progress=1.0,
                    picture=picture, result=result, finished_at=time.time(),
                )
                log.info("job %s done vision, %d objects", job_id, len(result["vision"]["objects"]))
                return
            if job["mode"] == "remove_background":
                picture = f"{job_id}.png"
                result = self.engine.remove_background(
                    model=job["image_model"],
                    source_path=self.settings.uploads / job["image"],
                    image_path=self.settings.pictures / picture,
                    thumb_path=self.settings.thumbs / thumb,
                    on_progress=on_progress,
                )
                self.store.update(
                    job_id, status="done", stage="done", progress=1.0,
                    picture=picture, thumb=thumb, result=result, finished_at=time.time(),
                )
                log.info("job %s done %s", job_id, result)
                return
            if job["mode"] in ("t2i", "i2i"):
                picture = f"{job_id}.png"
                result = self.engine.generate_image(
                    image_model=job["image_model"] or "moss",
                    ref_paths=[self.settings.uploads / name for name in job["refs"]],
                    prompt=job["prompt"],
                    width=job["width"],
                    height=job["height"],
                    seed=job["seed"],
                    image_path=self.settings.pictures / picture,
                    thumb_path=self.settings.thumbs / thumb,
                    on_progress=on_progress,
                )
                self.store.update(
                    job_id,
                    status="done",
                    stage="done",
                    progress=1.0,
                    picture=picture,
                    thumb=thumb,
                    result=result,
                    finished_at=time.time(),
                )
                log.info("job %s done %s", job_id, result)
                return
            if job["mode"] == "t2m":
                audio = f"{job_id}.mp3"
                result = self.engine.generate_music(
                    audio_model=job["audio_model"] or DEFAULT_MUSIC_MODEL,
                    caption=job["prompt"],
                    lyrics=job["lyrics"] or "",
                    duration=job["duration"],
                    seed=job["seed"],
                    audio_path=self.settings.music / audio,
                    on_progress=on_progress,
                )
                self.store.update(
                    job_id,
                    status="done",
                    stage="done",
                    progress=1.0,
                    audio=audio,
                    result=result,
                    finished_at=time.time(),
                )
                log.info("job %s done %s", job_id, result)
                return
            if job["mode"] == "upscale":
                # The source is a finished job of this server, or a video uploaded with the request.
                if job["source"]:
                    source = self.store.get(job["source"])
                    source_path = self.settings.videos / source["video"] if source and source["video"] else None
                else:
                    source_path = self.settings.uploads / job["input_media"] if job["input_media"] else None
                if not source_path or not source_path.is_file():
                    raise ValueError("the source video has been deleted")
                paths = dict(
                    source_path=source_path,
                    seed=job["seed"],
                    video_path=self.settings.videos / video,
                    thumb_path=self.settings.thumbs / thumb,
                    on_progress=on_progress,
                )
                # A job queued before SeedVR2, FlashVSR and the 4x factor were removed.
                if job["upscaler"] != "relayvsr" or job["preset"] not in RELAYVSR_MODELS:
                    raise ValueError("this upscale choice is no longer available")
                result = self.engine.relayvsr_video(target=job["preset"], **paths)
                self.store.update(
                    job_id,
                    status="done",
                    stage="done",
                    progress=1.0,
                    video=video,
                    thumb=thumb,
                    result=result,
                    finished_at=time.time(),
                )
                log.info("job %s done %s", job_id, result)
                return
            result = self.engine.generate(
                lora=job["lora"],
                prompt=job["prompt"],
                width=job["width"],
                height=job["height"],
                duration=job["duration"],
                seed=job["seed"],
                lora_strength=job_strength(job),
                sampler=job["sampler"],
                steps=job["steps"],
                video_vae=job.get("video_vae"),
                ref_video_resolution=job.get("ref_video_resolution"),
                image_path=self.settings.uploads / job["image"]
                if job["image"]
                else None,
                last_image_path=self.settings.uploads / job["last_image"]
                if job["last_image"]
                else None,
                ref_paths=[self.settings.uploads / name for name in job["refs"]],
                ref_video_paths=[
                    self.settings.uploads / name for name in job["ref_videos"]
                ],
                audio_path=self.settings.uploads / job["guide_audio"]
                if job["guide_audio"]
                else None,
                audio_start=job["audio_start"] or 0.0,
                video_path=self.settings.videos / video,
                thumb_path=self.settings.thumbs / thumb,
                on_progress=on_progress,
            )
            self.store.update(
                job_id,
                status="done",
                stage="done",
                progress=1.0,
                video=video,
                thumb=thumb,
                result=result,
                finished_at=time.time(),
            )
            log.info("job %s done %s", job_id, result)
        except Canceled:
            self.store.update(job_id, status="canceled", finished_at=time.time())
            log.info("job %s canceled", job_id)
        except Exception as exc:
            recover_memory = is_memory_error(exc, getattr(self.engine, "mm", None))
            err = traceback.format_exc()
            self.store.update(
                job_id, status="failed", error=err[-4000:], finished_at=time.time()
            )
            log.error("job %s failed:\n%s", job_id, err)
        finally:
            if hasattr(self.engine, "memory") and not recover_memory:
                try:
                    self.engine.memory.observe()
                except Exception:
                    log.exception("failed to record GPU memory status")
            self.running_id = None
            self.audio_tool_cancel = None
        # The except block must be exited first: traceback frames can otherwise
        # keep failed inference tensors alive while we try to release VRAM.
        if recover_memory:
            try:
                state = self.engine.memory.recover()
                self.store.update(
                    job_id,
                    error="GPU memory exhausted. Task stopped and cached models released. "
                    "Try fewer references, a smaller output, or close other GPU programs.",
                )
                log.warning("job %s memory recovered: %s", job_id, state)
            except Exception:
                self.state = "error"
                self.load_error = "GPU memory recovery failed; restart the server before running more jobs."
                log.exception("GPU recovery failed; stopping inference worker")
                self.store.update(job_id, error=self.load_error)
