#!/usr/bin/env python3
"""Generate cached DataHot narration audio with a local Qwen3-TTS Base model."""

from __future__ import annotations

import argparse
import ast
import errno
import fcntl
import gc
import hashlib
import json
import os
import re
import shutil
import signal
import subprocess
import sys
import tempfile
import time
import threading
import wave
from contextlib import contextmanager, nullcontext
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Callable, Iterable, Iterator

from lite_data import is_list_eligible
from audio_home import audio_category
from taxonomy import business_topics
from information_value import promotion_review_required
from pending_original import is_pending_original
from tts_text import (DEFAULT_MAX_CHARACTERS, TEXT_VERSION, SOURCE_TEXT_VERSION,
                      build_tts_script, build_narration_plan, narration_chunks, safe_narration_cuts, narration_hash)
import tts_mlx_worker
from tts_resources import ResourceGuard, ResourceDeferred, DEFERRED_EXIT, reason_for
from tts_publication import archived_tracks
from tts_mirror import mirrored_paths
from tts_freshness import first_today


ROOT = Path(__file__).resolve().parent.parent
SITE = ROOT / "site"
TZ = timezone(timedelta(hours=8))
DEFAULT_VOICE_VERSION = "datahot-anchor-v1"
DEFAULT_MAX_EVENTS_PER_RUN = 1
DEFAULT_LOCK_FILE = Path(tempfile.gettempdir()) / "datahot-tts.lock"
MANIFEST_VERSION = 1
SYNTHESIS_VERSION = 'qwen-1.7b-safe-clauses-v2'
DEFAULT_CACHE_DIR = Path.home() / '.datahot-tts' / 'cache' / 'source-v2'
MAX_AUDIO_BYTES = 300_000_000
MAX_SITE_BYTES = 850_000_000
MAX_ITEM_BYTES = 12_000_000
AUDIO_PATH_RE = re.compile(
    r"^audio/\d{4}/\d{2}/[a-f0-9]{12}-[a-f0-9]{12,64}\.mp3$"
)


@dataclass(frozen=True)
class NarrationJob:
    event_id: str
    text: str
    content_hash: str
    audio_path: str
    published: str
    source_hash: str = ''
    mode: str = 'summary'
    text_version: str = TEXT_VERSION
    plan: dict | None = None


class TTSAlreadyRunningError(RuntimeError):
    """Raised when another local narration process already owns the lock."""


@contextmanager
def tts_process_lock(path: Path) -> Iterator[None]:
    """Keep model loading single-instance across workflow and manual runs."""
    path.parent.mkdir(parents=True, exist_ok=True)
    handle = path.open("a+", encoding="utf-8")
    previous_term = None
    try:
        try:
            fcntl.flock(handle.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError as error:
            raise TTSAlreadyRunningError(
                f"another DataHot TTS process owns {path}"
            ) from error
        handle.seek(0)
        handle.truncate()
        handle.write(f"pid={os.getpid()}\n")
        handle.flush()
        if threading.current_thread() is threading.main_thread():
            previous_term=signal.getsignal(signal.SIGTERM)
            def terminate(_signum,_frame):
                raise KeyboardInterrupt('TTS termination requested')
            signal.signal(signal.SIGTERM,terminate)
        yield
    finally:
        if previous_term is not None:signal.signal(signal.SIGTERM,previous_term)
        try:
            fcntl.flock(handle.fileno(), fcntl.LOCK_UN)
        finally:
            handle.close()


def utc_now() -> datetime:
    return datetime.now(timezone.utc)


def empty_manifest(voice_version: str) -> dict:
    return {
        "version": MANIFEST_VERSION,
        "voice_version": voice_version,
        "text_version": TEXT_VERSION,
        "updated_at": None,
        "items": {},
    }


def load_manifest(path: Path, voice_version: str) -> dict:
    if not path.exists():
        return empty_manifest(voice_version)
    try:
        payload = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return empty_manifest(voice_version)
    if not isinstance(payload, dict) or not isinstance(payload.get("items"), dict):
        return empty_manifest(voice_version)
    # Top-level versions describe the writer, not every existing asset. Keep
    # previously playable entries until a complete replacement is committed.
    for entry in payload['items'].values():
        if isinstance(entry, dict):
            entry.setdefault('voice_version', payload.get('voice_version', voice_version))
            entry.setdefault('text_version', payload.get('text_version', TEXT_VERSION))
            entry.setdefault('narration_mode', 'legacy-summary')
    payload['voice_version'] = voice_version
    payload["version"] = MANIFEST_VERSION
    return payload


def write_manifest(path: Path, manifest: dict) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    payload = json.dumps(manifest, ensure_ascii=False, indent=2, sort_keys=True) + "\n"
    temporary = path.with_suffix(path.suffix + ".tmp")
    temporary.write_text(payload, encoding="utf-8")
    temporary.replace(path)


def _event_date(event: dict) -> datetime:
    raw = event.get("published") or event.get("first_seen") or ""
    try:
        value = datetime.fromisoformat(str(raw).replace("Z", "+00:00"))
    except (TypeError, ValueError):
        return datetime(1970, 1, 1, tzinfo=timezone.utc)
    if value.tzinfo is None:
        value = value.replace(tzinfo=TZ)
    return value.astimezone(timezone.utc)


def _audio_relative_path(event: dict, content_hash: str) -> str:
    value = _event_date(event).astimezone(TZ)
    return f"audio/{value:%Y/%m}/{event['event_id']}-{content_hash[:16]}.mp3"


def _ready_entry_matches(entry: object, content_hash: str, site_root: Path) -> bool:
    if not isinstance(entry, dict) or entry.get("status") != "ready":
        return False
    audio_path = str(entry.get("audio_path") or "")
    return bool(
        entry.get("content_hash") == content_hash
        and AUDIO_PATH_RE.fullmatch(audio_path)
        and (site_root / audio_path).is_file()
    )


def _balance_recent_narration(candidates, items, site_root):
    """Offer one comparable business story when recent audio is all technical.

    Only change the scan order. Existing plan/length, hash, cooldown, resource
    and queue checks still decide whether a job can run.
    """
    latest = _event_date(candidates[0])
    technical = 0
    choice = None
    for index, event in enumerate(candidates):
        age = latest - _event_date(event)
        if age > timedelta(days=6):
            break
        entry = items.get(event.get("event_id"))
        if isinstance(entry, dict) and entry.get("status") == "ready":
            audio = _safe_audio_file(site_root, str(entry.get("audio_path") or ""))
            if audio and audio.is_file():
                category = audio_category(event)
                if category == "business":
                    return
                technical += int(category == "technology")
        elif (choice is None and event.get("published") and age <= timedelta(days=2)
              and len(event.get("full_zh") or "") >= 700 and business_topics(event)):
            choice = index
    if technical >= 3 and choice:
        candidates.insert(0, candidates.pop(choice))


def select_jobs(
    events: Iterable[dict],
    manifest: dict,
    site_root: Path,
    voice_version: str,
    maximum: int = DEFAULT_MAX_CHARACTERS,
    max_events: int = DEFAULT_MAX_EVENTS_PER_RUN,
    profile: str = 'legacy',
    event_ids: tuple[str, ...] = (),
    synthesis_signature: str = '',
    pending_ids: tuple[str, ...] = (),
    deferred_ids: tuple[str, ...] = (),
    cooling_ids: tuple[str, ...] = (),
    prior_signature: str = "",
    backfill_limit: int | None = None,
) -> list[NarrationJob]:
    limit = max(0, max_events)
    if limit == 0:
        return []
    candidates = [event for event in events if is_list_eligible(event)
                  and (profile != 'source-v2' or (event.get('translation_status') != 'failed'
                       and not promotion_review_required(event) and not is_pending_original(event)))]
    candidates.sort(key=_event_date, reverse=True)
    automatic = profile == 'source-v2' and not event_ids
    recent = _event_date(candidates[0]) - timedelta(days=6) if candidates else None
    if automatic and candidates and not cooling_ids:
        _balance_recent_narration(candidates, manifest.get("items", {}), site_root)
    if pending_ids:
        rank={event_id:index for index,event_id in enumerate(pending_ids)}
        candidates.sort(key=lambda event:rank.get(str(event.get('event_id')),len(rank)))
    if cooling_ids and not event_ids:
        # Prefer a different eligible article, but never discard the only job.
        cooled = {key: index + 1 for index, key in enumerate(cooling_ids)}
        candidates.sort(key=lambda event: cooled.get(event.get('event_id'), 0))
    jobs = []
    # Reserve one place for a recent article if a batch of stranded jobs
    # would otherwise take every slot. A single-job run still resumes FIFO.
    front = [key for key in pending_ids if key not in cooling_ids][:max(1, limit - 1)]
    # Scan past short news without retaining the entire corpus of plans.
    # Stable ties preserve pending order and otherwise favor newer articles.
    def priority(job):
        if job.event_id in cooling_ids:
            return (6, 0)
        if job.event_id in pending_ids:
            return (0, 0) if job.event_id in front else (2, float('inf'))
        fresh = _event_date({'published': job.published}) >= recent
        size = len(job.text)
        if size < 700:
            return (4 if fresh else 5, 0)
        if not fresh:
            return (3, 0)
        if cooling_ids:
            return (1 if size <= 1800 else 2, size)
        return (1, 0)

    items = manifest.get("items", {})
    for event in candidates:
        event_id = str(event.get("event_id") or "")
        if not re.fullmatch(r"[a-f0-9]{12}", event_id):
            continue
        if event_ids and event_id not in event_ids:
            continue
        if not event_ids and event_id in deferred_ids:continue
        old = items.get(event_id, {})
        if (profile == 'source-v2' and not event_ids and event_id not in pending_ids
                and isinstance(old, dict) and old.get('status') == 'ready'
                and old.get('voice_version', manifest.get('voice_version')) != voice_version
                and _safe_audio_file(site_root,str(old.get('audio_path') or ''))
                and (site_root / old['audio_path']).is_file()):
            continue  # Voice adoption never silently re-records existing articles.
        if profile == 'source-v2' and not event_ids and event_id not in pending_ids and isinstance(old, dict) and old.get('status') == 'ready' and old.get('text_version',TEXT_VERSION)!=SOURCE_TEXT_VERSION and _safe_audio_file(site_root,str(old.get('audio_path') or '')) and (site_root / old['audio_path']).is_file():
            continue  # No surprise historical backfill when the profile changes.
        plan = build_narration_plan(event, target=maximum) if profile == 'source-v2' else None
        if (plan and prior_signature and not event_ids and isinstance(old, dict)
                and old.get('source_hash') == plan.source_hash
                and old.get('content_hash') and _ready_entry_matches(old, old['content_hash'], site_root)):
            continue  # Preserve published audio from earlier runs of the same article.
        if plan and plan.mode == 'summary':
            continue  # An unavailable Chinese body must never downgrade ready narration.
        text = plan.text if plan else build_tts_script(event, maximum=maximum)
        if len(text) < 80:
            continue
        version = SOURCE_TEXT_VERSION if plan else TEXT_VERSION
        content_hash = narration_hash(text, voice_version, version + synthesis_signature + (plan.source_hash if plan else ''))
        if _ready_entry_matches(items.get(event_id), content_hash, site_root):
            continue
        if plan and prior_signature and _ready_entry_matches(old, narration_hash(
                text, voice_version, version + prior_signature + plan.source_hash), site_root):
            continue
        excerpt_budget = backfill_limit if event_ids and backfill_limit else 4700
        if plan and len(text) > excerpt_budget + 100:
            # Compare the previous plan first: never regenerate a published
            # article solely because the excerpt budget changed.
            plan = build_narration_plan(event, target=maximum, excerpt_limit=excerpt_budget)
            text = plan.text
            content_hash = narration_hash(text, voice_version, version + synthesis_signature + plan.source_hash)
            if _ready_entry_matches(old, content_hash, site_root):
                continue
            if prior_signature and _ready_entry_matches(old, narration_hash(
                    text, voice_version, version + prior_signature + plan.source_hash), site_root):
                continue
        jobs.append(NarrationJob(
            event_id=event_id,
            text=text,
            content_hash=content_hash,
            audio_path=_audio_relative_path(event, content_hash),
            published=str(event.get("published") or event.get("first_seen") or ""),
            source_hash=plan.source_hash if plan else '', mode=plan.mode if plan else 'summary',
            text_version=version, plan=plan.to_dict() if plan else None,
        ))
        if automatic:
            jobs.sort(key=priority)
            del jobs[limit:]
        if len(jobs) >= limit:
            if not automatic or priority(jobs[-1])[0] == 0:
                break
            if not cooling_ids and priority(jobs[-1])[0] == 1:
                break
            # After pending jobs, candidates are published newest first.
            if event_id not in pending_ids and _event_date(event) < recent and priority(jobs[-1])[0] <= 3:
                break
    return jobs[:limit]


def daily_selection(events, manifest, root, voice, options, *, rescue=False):
    """Reserve the first slot for a new ID, never a re-recorded article."""
    today = first_today(manifest["items"], utc_now())
    published_ids = {row.get("event_id") for row in events}
    ready = any(key in published_ids and (root / item["audio_path"]).is_file()
                for key, item in today.items())
    if ready or not options["max_events"]:
        return [] if rescue else select_jobs(events, manifest, root, voice, **options)
    seen = set(manifest["items"])
    for folder in (root / "audio", root.parent / "archive"):
        seen.update(file.name[:12] for file in folder.rglob("*.mp3"))
    unrecorded = [e for e in events if e.get("event_id") not in seen]
    # The normal filter still excludes failed translations, missing text,
    # promotions, unsafe excerpts and deferred jobs. Scan older eligible
    # stories too. A second candidate can replace a failed first attempt.
    pool = select_jobs(unrecorded, manifest, root, voice,
                       **{**options, "max_events": max(options["max_events"], 6)})
    def rank(job):
        recent = utc_now() - _event_date({"published": job.published}) <= timedelta(days=6)
        return (job.event_id in options["cooling_ids"], not recent,
                not 700 <= len(job.text) <= 1800, job.mode != "full")
    pool.sort(key=rank)
    if not pool and not rescue:
        return select_jobs(events, manifest, root, voice, **options)
    return pool[:max(2, options["max_events"])]


def _safe_audio_file(site_root: Path, relative: str) -> Path | None:
    if not AUDIO_PATH_RE.fullmatch(relative):
        return None
    root = site_root.resolve()
    candidate = (site_root / relative).resolve()
    try:
        candidate.relative_to(root)
    except ValueError:
        return None
    return candidate


def prune_expired(
    manifest: dict,
    site_root: Path,
    retention_days: int,
    now: datetime | None = None,
    *, active_ids: frozenset[str] = frozenset(),
) -> list[str]:
    cutoff = (now or utc_now()) - timedelta(days=max(1, retention_days))
    removed = []
    for event_id, entry in list(manifest.get("items", {}).items()):
        if event_id in active_ids:
            continue
        try:
            generated = datetime.fromisoformat(str(entry.get("generated_at") or "").replace("Z", "+00:00"))
        except (TypeError, ValueError):
            continue
        if generated.tzinfo is None:
            generated = generated.replace(tzinfo=timezone.utc)
        if generated >= cutoff:
            continue
        audio_file = _safe_audio_file(site_root, str(entry.get("audio_path") or ""))
        if audio_file and audio_file.exists():
            audio_file.unlink()
        manifest["items"].pop(event_id, None)
        removed.append(event_id)
    return removed


def _release_accelerator_memory(torch_module: object, device: str) -> None:
    """Best-effort cleanup so repeated jobs do not retain accelerator caches."""
    gc.collect()
    try:
        if device.startswith("mps"):
            mps = getattr(torch_module, "mps", None)
            synchronize = getattr(mps, "synchronize", None)
            empty_cache = getattr(mps, "empty_cache", None)
            if callable(synchronize):
                synchronize()
            if callable(empty_cache):
                empty_cache()
        elif device.startswith("cuda"):
            cuda = getattr(torch_module, "cuda", None)
            empty_cache = getattr(cuda, "empty_cache", None)
            if callable(empty_cache):
                empty_cache()
    except Exception as error:  # cleanup must not hide a completed narration
        print(f"[tts] memory cleanup warning: {type(error).__name__}: {error}")


class QwenVoiceCloneBackend:
    def __init__(
        self,
        model_source: str,
        reference_audio: Path,
        reference_text: str,
        device: str = "auto",
    ) -> None:
        import soundfile as sf
        import torch
        from qwen_tts import Qwen3TTSModel

        if device == "auto":
            if torch.backends.mps.is_available():
                device = "mps"
            elif torch.cuda.is_available():
                device = "cuda:0"
            else:
                device = "cpu"
        dtype = torch.float16 if device != "cpu" else torch.float32
        self._sf = sf
        self._torch = torch
        self.device = device
        self.model = None
        self.prompt = None
        try:
            self.model = Qwen3TTSModel.from_pretrained(
                model_source,
                device_map=device,
                dtype=dtype,
                attn_implementation="sdpa",
            )
            self.prompt = self.model.create_voice_clone_prompt(
                ref_audio=str(reference_audio),
                ref_text=reference_text,
                x_vector_only_mode=False,
            )
        except Exception:
            self.close()
            raise

    def synthesize(self, text: str, output_wav: Path) -> float:
        wavs = None
        try:
            wavs, sample_rate = self.model.generate_voice_clone(
                text=text,
                language="Chinese",
                voice_clone_prompt=self.prompt,
                non_streaming_mode=True,
            )
            self._sf.write(output_wav, wavs[0], sample_rate)
            return len(wavs[0]) / sample_rate
        finally:
            wavs = None
            _release_accelerator_memory(self._torch, self.device)

    def close(self) -> None:
        self.prompt = None
        self.model = None
        _release_accelerator_memory(self._torch, self.device)


def encode_mp3(input_wav: Path, output_mp3: Path, bitrate: str = "64k") -> None:
    if not shutil.which("ffmpeg"):
        raise RuntimeError("ffmpeg is required to encode narration audio")
    output_mp3.parent.mkdir(parents=True, exist_ok=True)
    subprocess.run([
        "ffmpeg", "-y", "-v", "error", "-i", str(input_wav),
        "-af", "loudnorm=I=-16:LRA=11:TP=-1.5",
        "-ac", "1", "-ar", "24000", "-b:a", bitrate, str(output_mp3),
    ], check=True, timeout=120)


class GenerationDeadline(RuntimeError):
    pass


class ItemCapacityExceeded(ValueError):
    pass


@contextmanager
def generation_time_limit(seconds: float) -> Iterator[None]:
    """Bound model work, cache validation and encoding by one wall-clock timer."""
    if threading.current_thread() is not threading.main_thread():
        yield;return
    previous=signal.getsignal(signal.SIGALRM)
    def expired(_signum,_frame):raise GenerationDeadline('generation wall-clock budget reached')
    signal.signal(signal.SIGALRM,expired)
    prior_timer=signal.setitimer(signal.ITIMER_REAL,seconds)
    try:yield
    finally:
        signal.setitimer(signal.ITIMER_REAL,*prior_timer)
        signal.signal(signal.SIGALRM,previous)


def file_hash(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open('rb') as handle:
        # Fingerprinting the full MLX weights can populate 1.6 GiB of file
        # cache immediately before admission on a 16 GiB Mac. Read every byte
        # for the same SHA, but don't retain this one-pass read in the cache.
        if path.suffix == '.safetensors' and hasattr(fcntl, 'F_NOCACHE'):
            try:
                fcntl.fcntl(handle.fileno(), fcntl.F_NOCACHE, 1)
            except OSError:
                pass  # Optional I/O hint. Admission always checks actual RAM.
        for block in iter(lambda: handle.read(1024 * 1024), b''):
            digest.update(block)
    return digest.hexdigest()


def audio_info(path: Path, *, decode: bool = True) -> dict:
    result = subprocess.run(['ffprobe','-v','error','-show_entries',
        'format=duration:stream=sample_rate,channels','-of','json',str(path)],
        check=True, capture_output=True, text=True, timeout=30)
    data = json.loads(result.stdout)
    duration = float(data['format']['duration'])
    streams = data.get('streams') or []
    if duration <= 0 or len(streams) != 1 or int(streams[0]['channels']) != 1:
        raise ValueError('invalid narration audio stream')
    if decode:
        subprocess.run(['ffmpeg','-v','error','-xerror','-i',str(path),'-f','null','-'],
                       check=True, capture_output=True, timeout=60)
    return {'duration_seconds': duration, 'sample_rate': int(streams[0]['sample_rate']),
            'bytes': path.stat().st_size, 'sha256': file_hash(path)}


def synthesis_identity(args: argparse.Namespace) -> dict:
    """Fingerprint inputs that affect audio, never copy private voice material."""
    from importlib.metadata import version, PackageNotFoundError
    model = Path(args.model_source)
    mlx = getattr(args,'backend','qwen') == 'mlx'
    suffixes = {'.json','.safetensors','.bin','.txt','.model'} if mlx else {'.json','.safetensors','.bin'}
    model_files = [path for path in sorted(model.rglob('*')) if path.is_file() and path.suffix in suffixes]
    if not model_files:
        raise ValueError('local model has no fingerprintable weights/configuration')
    model_hash = hashlib.sha256()
    for path in model_files:
        model_hash.update(str(path.relative_to(model)).encode());model_hash.update(file_hash(path).encode())
    packages = {}
    for name in (['mlx','mlx-audio','soundfile','transformers'] if mlx else ['torch','qwen-tts','soundfile','transformers']):
        try: packages[name] = version(name)
        except PackageNotFoundError: packages[name] = 'unavailable'
    ffmpeg = subprocess.run(['ffmpeg','-version'],capture_output=True,text=True,check=True).stdout.splitlines()[0]
    chunk_source=Path(__file__).with_name('tts_text.py').read_text()
    chunk_nodes=[ast.dump(node,include_attributes=False) for node in ast.parse(chunk_source).body
                 if isinstance(node,ast.FunctionDef) and node.name in {'narration_chunks','safe_narration_cuts'}]
    identity = {'version':SYNTHESIS_VERSION, 'model_sha256':model_hash.hexdigest(),
            'worker_code_sha256':worker_code_hash(),
            'chunker_code_sha256':identity_hash({'functions':chunk_nodes}),
            'reference_audio_sha256':file_hash(args.reference_audio),
            'reference_text_sha256':file_hash(args.reference_text_file),
            'voice_version':args.voice_version,'device':args.device,'dtype':'float16' if args.device!='cpu' else 'float32',
            'attention':'sdpa','language':'Chinese','non_streaming_mode':False,
            'seed':'sha256-text-first-32-bits','do_sample':True,'max_tokens':'max(192,min(768,characters*6))',
            'chunk_characters':100,'pause_seconds':.14,'bitrate':args.bitrate,
            'encode':'mono-24000-loudnorm-I-16-LRA11-TP-1.5','ffmpeg':ffmpeg,'packages':packages,
            'guard':'repository-owned-isolated-worker-v2',
            'mps_high_watermark':os.getenv('PYTORCH_MPS_HIGH_WATERMARK_RATIO','0.65'),
            'mps_low_watermark':os.getenv('PYTORCH_MPS_LOW_WATERMARK_RATIO','0.50')}
    if mlx:
        from importlib.metadata import distribution
        tts_mlx_worker.model_config(args.model_source)
        if packages.get('mlx-audio') != '0.5.5' or packages.get('mlx') == 'unavailable':
            raise ValueError('reviewed MLX runtime unavailable; no fallback voice')
        if model_hash.hexdigest() != tts_mlx_worker.APPROVED_MODEL_SHA256:
            raise ValueError('MLX model fingerprint differs from reviewed voice')
        identity.update(version='qwen-06b-mlx-explicit-length-v1',backend='mlx',
            worker_code_sha256=tts_mlx_worker.source_hash(),dtype='4bit-group64-affine',
            attention='mlx',language='chinese',seed='42+article-chunk-index; retries inherit parent seed',
            do_sample=True,temperature=.22,top_k=18,top_p=.88,repetition_penalty=1.5,
            max_tokens='max(384,characters*6)',guard='repository-mlx-worker-four-chunks-v1',
            memory_limit=tts_mlx_worker.MEMORY_LIMIT,cache_limit=tts_mlx_worker.CACHE_LIMIT,
            decoder_length='explicit unpadded frames; zero is valid',
            max_session_chunks=tts_mlx_worker.MAX_SESSION_CHUNKS)
        library=distribution('mlx-audio')
        identity['mlx_synthesis_sources']={name:file_hash(Path(library.locate_file('mlx_audio/tts/models/qwen3_tts/'+name)))
            for name in ('qwen3_tts.py','speech_tokenizer.py')}
    return identity


def identity_hash(identity: dict) -> str:
    return hashlib.sha256(json.dumps(identity,sort_keys=True,separators=(',',':')).encode()).hexdigest()


def worker_code_hash() -> str:
    selected={node.name:ast.dump(node,include_attributes=False) for node in ast.parse(Path(__file__).read_text()).body
              if isinstance(node,(ast.FunctionDef,ast.ClassDef)) and node.name in {'QwenVoiceCloneBackend','chunk_worker','_release_accelerator_memory'}}
    return identity_hash(selected)


def worker_snapshot_source() -> str:
    """Self-contained worker: no imports from a mutable checkout during a run."""
    source=Path(__file__).read_text();tree=ast.parse(source)
    names={'identity_hash','worker_code_hash','QwenVoiceCloneBackend','chunk_worker','_release_accelerator_memory'}
    pieces=[ast.get_source_segment(source,node) for node in tree.body
            if isinstance(node,(ast.FunctionDef,ast.ClassDef)) and node.name in names]
    header='from __future__ import annotations\nimport argparse, ast, gc, hashlib, json\nfrom pathlib import Path\n'
    entry='''
if __name__ == '__main__':
    parser=argparse.ArgumentParser()
    parser.add_argument('--chunk-worker',type=Path,required=True)
    parser.add_argument('--chunk-output',type=Path,required=True)
    args=parser.parse_args()
    request=json.loads(args.chunk_worker.read_text())
    if request.get('expected_worker_sha256') != worker_code_hash():
        raise SystemExit(76)
    raise SystemExit(chunk_worker(args.chunk_worker,args.chunk_output))
'''
    return header+'\n\n'.join(pieces)+'\n'+entry


def _join_wavs(paths: list[Path], output: Path, pause_seconds: float = .14) -> float:
    with wave.open(str(paths[0]),'rb') as first:
        parameters=first.getparams()
    frames=0
    with wave.open(str(output),'wb') as target:
        target.setparams(parameters)
        silence=b'\x00' * (round(parameters.framerate*pause_seconds)*parameters.sampwidth*parameters.nchannels)
        for index,path in enumerate(paths):
            with wave.open(str(path),'rb') as source:
                actual=source.getparams()
                if (actual.nchannels,actual.sampwidth,actual.framerate)!=(parameters.nchannels,parameters.sampwidth,parameters.framerate):
                    raise ValueError('inconsistent cached chunk audio format')
                if index:target.writeframes(silence);frames+=len(silence)//parameters.sampwidth//parameters.nchannels
                target.writeframes(source.readframes(source.getnframes()));frames+=source.getnframes()
    return frames / parameters.framerate


def wait_for_admission(guard, deadline):
    """While unloaded, let short-lived allocations drain under watchdog."""
    # The model process has already exited. macOS can take over a minute
    # to reclaim headroom. Do not count that lag as a failed article.
    until = min(deadline - 150, time.monotonic() + 120)
    while True:
        try:
            guard.check(startup=True)
            return
        except ResourceDeferred as error:
            if (error.reason != 'memory_headroom' or reason_for(error.snapshot) is not None
                    or time.monotonic() + 5 > until):
                raise
            time.sleep(5)


def low_memory_parts(text: str, target: int = 60) -> list[str]:
    """Subdivide a logical B chunk, preserving complete clauses and numbers."""
    if len(text) <= target:
        return [text]
    cuts = [cut for cut in safe_narration_cuts(text)
            if len(text[:cut].strip()) >= 16 and len(text[cut:].strip()) >= 16]
    if not cuts:
        # A long indivisible phrase is safer than a broken term.
        return [text]
    def score(cut):
        return (max(0, cut - target, len(text) - cut - target),
                text[cut - 1] not in '。！？!?；;\n',
                abs(2 * cut - len(text)))
    cut = min(cuts, key=score)
    return low_memory_parts(text[:cut].strip(), target) + low_memory_parts(text[cut:].strip(), target)


# Decoder-only migration. Bind both endpoints to reviewed code, and derive
# the old hash by replacing that one field in the complete current identity.
PREVIOUS_B_WORKER = "b7165beaa337139e97549e57c0f7e093cdaca284d0cf5e1202b7ebc712489c3d"
EQUIVALENT_B_WORKER = "b6a3bf96f4759f7282d1028917abebf200058cc5a317bafba029c28625e1a659"


def prior_b_signature(identity: dict) -> str:
    if (identity.get("backend") != "mlx" or
            identity.get("worker_code_sha256") != EQUIVALENT_B_WORKER or
            tts_mlx_worker.source_hash() != EQUIVALENT_B_WORKER):
        return ""
    return identity_hash({**identity, "worker_code_sha256": PREVIOUS_B_WORKER})


def _article_chunks(text: str) -> list[str]:
    """Preserve ordinary chunk boundaries, including all existing seed indices."""
    try:
        return narration_chunks(text)
    except ValueError:
        if '、' not in text:
            raise
        # Only retry paragraphs the original splitter could not handle.
        # Keep every list item and its punctuation. An indivisible oversized
        # term still fails validation; there is no character slicing fallback.
        paragraphs = []
        for paragraph in text.splitlines():
            try:
                narration_chunks(paragraph)
            except ValueError:
                paragraph = re.sub(r'(?<!\d)、|、(?!\d)', '、\n', paragraph)
            paragraphs.append(paragraph)
        return narration_chunks('\n'.join(paragraphs))


def _known_token_limit(output: Path, expected: dict, characters: int, depth: int) -> bool:
    """Only replay an exact, deterministic B failure as a request to split."""
    cap = max(384, characters * 6)
    required = {**expected, 'exit_code': 77, 'reason': 'token_limit',
                'retry_depth': depth, 'characters': characters,
                'details': {'generated_tokens': cap, 'token_limit': cap}}
    failures = output.parents[2] / 'failures'
    for path in failures.glob(output.stem + '-*.json'):
        try:
            record = json.loads(path.read_text())
            if isinstance(record, dict) and all(record.get(k) == v for k, v in required.items()):
                return True
        except (OSError, ValueError):
            continue
    return False


class CachedChunkBackend:
    """One bounded child per chunk; cache survives checkout cleanup and retries."""
    def __init__(self, args: argparse.Namespace, identity: dict, deadline: float):
        self.args=args;self.identity=identity;self.deadline=deadline
        self.mlx = identity.get('backend') == 'mlx'
        self.session = None
        self.mlx_reload_after = 0.0
        self.signature=identity_hash(identity);self.cache_dir=args.cache_dir.expanduser()
        self.cache_dir.mkdir(parents=True,exist_ok=True,mode=0o700)
        self.cache_dir.chmod(0o700)
        self.hits=0;self.generated=0
        identities=self.cache_dir/'identities';identities.mkdir(exist_ok=True,mode=0o700)
        write_manifest(identities/(self.signature+'.json'),identity)
        self.prior_signature = prior_b_signature(identity)
        self.compatible_signatures = [self.prior_signature] if self.prior_signature else []
        generation={key:value for key,value in identity.items() if key!='chunker_code_sha256'}
        for path in identities.glob('*.json'):
            try:
                prior=json.loads(path.read_text())
                if path.stem!=self.signature and identity_hash(prior)==path.stem and {key:value for key,value in prior.items() if key!='chunker_code_sha256'}==generation:
                    self.compatible_signatures.append(path.stem)
            except (OSError,ValueError):continue
        self.worker_hash=tts_mlx_worker.source_hash() if self.mlx else worker_code_hash()
        if identity.get('worker_code_sha256',self.worker_hash)!=self.worker_hash:
            raise ValueError('worker changed after synthesis identity was computed')
        runtime=self.cache_dir/'runtime';runtime.mkdir(exist_ok=True,mode=0o700)
        source=Path(tts_mlx_worker.__file__).read_text() if self.mlx else worker_snapshot_source()
        self.worker_path=runtime/(hashlib.sha256(source.encode()).hexdigest()+'.py')
        if not self.worker_path.exists():
            temporary=self.worker_path.with_suffix('.tmp');temporary.write_text(source);temporary.chmod(0o600);temporary.replace(self.worker_path)
        if self.mlx:
            self.session=tts_mlx_worker.MlxSession(self.worker_path,self.worker_hash,runtime)

    def _mlx_synthesize(self, payload: dict, wav: Path) -> tuple[int, dict]:
        guard = getattr(self.args, 'resource_guard', None)
        # Every cache miss runs a fresh process and needs full admission.
        # Keep the independent watchdog active through the unload interval.
        wait_started = time.monotonic()
        while time.monotonic() < self.mlx_reload_after:
            if guard:guard.check()
            time.sleep(min(1, max(0, self.mlx_reload_after-time.monotonic())))
        if guard:wait_for_admission(guard, self.deadline)
        print(f'[tts] MLX model admission passed; unload_wait_seconds={time.monotonic()-wait_started:.3f}', flush=True)
        self.mlx_reload_after = 0.0
        remaining = self.deadline-time.monotonic()
        if remaining < 150:
            raise GenerationDeadline('generation wall-clock budget reached; completed chunks retained')
        code, metrics = self.session.synthesize(payload, wav, min(300, remaining-130))
        # The staged worker releases model weights after each segment. Reap
        # its interpreter and GPU driver state too, before the next admission.
        self.session.close()
        self.mlx_reload_after = time.monotonic()+4
        print('[tts] MLX session reaped; next model waits for unload interval and startup gate', flush=True)
        return code, metrics

    def mark_pending(self,job: NarrationJob) -> None:
        path=self.cache_dir/'pending'/f'{job.event_id}.json'
        previous={}
        try:previous=json.loads(path.read_text())
        except (OSError,ValueError):pass
        if not isinstance(previous, dict):
            previous = {}
        same=previous.get('content_hash')==job.content_hash
        if not same and self.prior_signature and previous.get('synthesis_signature') == self.prior_signature:
            same = previous.get('source_hash') == job.source_hash and previous.get('content_hash') == narration_hash(
                job.text, self.identity['voice_version'], job.text_version + self.prior_signature + job.source_hash)
        # Write before synthesis so hard watchdog exits count as attempts.
        # Completion removes this file; an interrupted job keeps every WAV.
        now = utc_now()
        attempts = previous.get('attempts', 1) if same else 0
        if not isinstance(attempts, int) or attempts < 0:
            attempts = 0
        retry = previous.get('retry_after')
        if same and isinstance(retry, str) and retry and retry <= now.isoformat():
            attempts = 0
        attempts += 1
        write_manifest(path,{'event_id':job.event_id,'content_hash':job.content_hash,
            'source_hash':job.source_hash,'synthesis_signature':self.signature,
            'started_at':previous.get('started_at') if same else now.isoformat(),
            'attempts': attempts,
            'retry_after': (now + timedelta(hours=12)).isoformat() if attempts >= 2 else ''})

    def mark_complete(self,job: NarrationJob) -> None:
        for state in ('pending','deferred'):
            path=self.cache_dir/state/f'{job.event_id}.json'
            if path.is_file():path.unlink()

    def mark_failed(self, job: NarrationJob, reason: str) -> None:
        """A failed render rotates immediately. Host deferrals never call this."""
        path = self.cache_dir / 'pending' / f'{job.event_id}.json'
        if not path.is_file():
            return
        record = json.loads(path.read_text())
        if record.get('content_hash') == job.content_hash:
            record['last_failure'] = reason
            record['retry_after'] = (utc_now() + timedelta(hours=12)).isoformat()
            write_manifest(path, record)

    def mark_deferred(self,job: NarrationJob) -> None:
        write_manifest(self.cache_dir/'deferred'/f'{job.event_id}.json',{
            'event_id':job.event_id,'content_hash':job.content_hash,'source_hash':job.source_hash,
            'synthesis_signature':self.signature,'reason':'per_article_capacity','started_at':utc_now().isoformat()})
        pending=self.cache_dir/'pending'/f'{job.event_id}.json'
        if pending.is_file():pending.unlink()

    def _cache_paths(self, text: str, seed: int | None=None) -> tuple[Path,Path,dict]:
        expected={'synthesis_signature':self.signature,'text_sha256':hashlib.sha256(text.encode()).hexdigest()}
        if self.mlx:
            if seed is None:raise ValueError('MLX cache requires the effective seed')
            expected['seed']=seed
        key=identity_hash(expected);directory=self.cache_dir/'segments'/key[:2]
        directory.mkdir(parents=True,exist_ok=True,mode=0o700)
        return directory/(key+'.wav'),directory/(key+'.json'),expected

    def _part(self,text: str,depth: int=0,seed: int | None=None,*,cache_only=False) -> Path | None:
        if getattr(self.args, 'resource_guard', None):
            self.args.resource_guard.check()
        output,meta,expected=self._cache_paths(text,seed)
        if not output.is_file():
            for signature in self.compatible_signatures:
                prior_expected={**expected,'synthesis_signature':signature};key=identity_hash(prior_expected)
                prior=self.cache_dir/'segments'/key[:2]/(key+'.wav')
                try:
                    record=json.loads(prior.with_suffix('.json').read_text())
                    if not all(record.get(k)==v for k,v in prior_expected.items()) or record.get('audio_sha256')!=file_hash(prior):continue
                    # Direct synthesis of identical text is independent of the
                    # article chunker. A legacy OOM join can only be reused when
                    # all possible retry boundaries remain identical and safe.
                    if not record.get('worker_metrics') and not record.get('verified_worker_code_sha256'):
                        if record.get('retry_boundary_sha256'):
                            if record['retry_boundary_sha256']!=self.identity.get('chunker_code_sha256'):continue
                        elif not _legacy_retry_boundaries_match(text):continue
                    audio_info(prior)
                    temporary=output.with_suffix('.tmp.wav');shutil.copyfile(prior,temporary);temporary.replace(output)
                    write_manifest(meta,{**record,**expected,'provenance_signature':signature})
                    break
                except (OSError,ValueError,subprocess.SubprocessError):continue
        if output.is_file() and meta.is_file():
            try:
                record=json.loads(meta.read_text())
                if all(record.get(k)==v for k,v in expected.items()) and record.get('audio_sha256')==file_hash(output):
                    audio_info(output);self.hits+=1;return output
            except (OSError,ValueError,subprocess.SubprocessError):pass
        # Reserve a separate deterministic seed for a token-limited,
        # indivisible MLX segment. Never label that WAV with the first seed.
        cuts = [cut for cut in safe_narration_cuts(text) if 16 <= cut <= len(text)-16]
        if self.mlx and not cuts and depth == 0:
            # Short complete sentences are preferable to resampling a long
            # utterance. Keep the stricter minimum for commas and whitespace.
            cuts = [i for i in safe_narration_cuts(text)
                    if 12 <= i <= len(text)-12 and text[i-1] in '。！？!?']
        fallback_seed = (seed ^ (1 << 30)) if self.mlx and depth < 2 and not cuts and seed < (1 << 30) else None
        if fallback_seed is not None:
            cached = self._part(text, depth=depth+1, seed=fallback_seed, cache_only=True)
            if cached is not None:
                return cached
        if cache_only:
            return None
        # Keep the normal seed, cache and first render. Only an actual MLX
        # token ceiling permits shorter (12–15 character) clause/word edges.
        # Prefer the later word edge on a tie, e.g. after "464 MiB", never
        # between a quantity and its unit. Whitespace does not count as text.
        token_cuts = cuts
        if self.mlx and not cuts and depth == 0:
            token_cuts = [i for i in reversed(safe_narration_cuts(text))
                          if min(len(text[:i].strip()), len(text[i:].strip())) >= 12]
        known_limit = (self.mlx and depth < 2 and bool(token_cuts)
                       and _known_token_limit(output, expected, len(text), depth))
        remaining=self.deadline-time.monotonic()
        if remaining < 150:raise GenerationDeadline('generation wall-clock budget reached; completed chunks retained')
        with tempfile.TemporaryDirectory(prefix='render-',dir=self.cache_dir) as raw:
            directory=Path(raw);request=directory/'request.json';wav=directory/'chunk.wav';log=directory/'worker.log'
            payload={'text':text,'model_source':self.args.model_source,
                'reference_audio':str(self.args.reference_audio),'reference_text_file':str(self.args.reference_text_file),
                'device':self.args.device,'expected_worker_sha256':self.worker_hash,'seed':seed}
            request.write_text(json.dumps(payload));request.chmod(0o600)
            env=os.environ.copy()
            # Suppress only the child's hidden monkeypatch: its OOM fallback
            # bisects words. Keep the same host MPS memory ceilings instead.
            env['DATAHOT_TTS_MEMORY_GUARD_WORKER']='1'
            env['PYTORCH_MPS_HIGH_WATERMARK_RATIO']=self.identity['mps_high_watermark']
            env['PYTORCH_MPS_LOW_WATERMARK_RATIO']=self.identity['mps_low_watermark']
            started=time.monotonic()
            metrics={}
            if self.mlx:
                if known_limit:
                    print('[tts] matched prior token ceiling; retrying validated boundaries', flush=True)
                    code = 77
                else:
                    code,metrics=self._mlx_synthesize(payload,wav)
                log.write_text(json.dumps(metrics)+'\n')
            else:
                with log.open('wb') as stream:
                    process=subprocess.Popen([sys.executable,str(self.worker_path),'--chunk-worker',str(request),'--chunk-output',str(wav)],
                        stdout=stream,stderr=subprocess.STDOUT,env=env,start_new_session=True)
                    try:
                        try:code=process.wait(timeout=min(300,remaining-130))
                        except subprocess.TimeoutExpired:code=124
                    finally:
                        if process.poll() is None:
                            try:os.killpg(process.pid,signal.SIGKILL)
                            except ProcessLookupError:pass
                            process.wait(timeout=10)
            if self.mlx and code and not known_limit:
                failures=self.cache_dir/'failures';failures.mkdir(exist_ok=True,mode=0o700)
                details=metrics.get('details',{})
                reason=metrics.get('reason','worker_timeout' if code==124 else 'worker_exit')
                record={**expected,'exit_code':code,'reason':reason,'retry_depth':depth,
                        'characters':len(text),'details':details,'at':utc_now().isoformat()}
                write_manifest(failures/f'{output.stem}-{time.time_ns()}.json',record)
                print(f'[tts] segment rejected reason={reason} details={json.dumps(details,sort_keys=True)} retry_depth={depth}',flush=True)
            if code in {75,77,124} and depth < 2:
                # Retry only at an existing clause/word boundary. Completed
                # halves are independently cached if another run must resume.
                # A token ceiling is never accepted as a complete sentence.
                if code == 77:
                    cuts = token_cuts
                if code == 77 and not cuts and fallback_seed is not None:
                    # Re-enter all admission, timeout and validation checks.
                    # The high seed bit prevents resampling a fallback.
                    return self._part(text, depth=depth+1, seed=fallback_seed)
                if cuts:
                    cut=min(cuts,key=lambda value:abs(value-len(text)/2))
                    left=self._part(text[:cut].strip(),depth+1,seed);right=self._part(text[cut:].strip(),depth+1,seed)
                    _join_wavs([left,right],wav)
                    metrics={}
                    code=0
            if code:raise RuntimeError(f'isolated synthesis failed (exit {code}); existing narration retained')
            for line in log.read_text(errors='replace').splitlines():
                if line.startswith('{'):
                    try:
                        candidate=json.loads(line)
                        if candidate.get('status')=='ready':metrics={key:candidate[key] for key in ('characters','duration_seconds','mps_peak_bytes','mlx_peak_bytes','seed','generated_tokens','token_limit','worker_pid','session_chunk','elapsed_seconds','total_code_frames','reference_code_frames','full_decoded_samples','reference_cut_samples','output_samples','zero_codes_total','zero_codes_generated') if key in candidate}
                    except ValueError:pass
            info=audio_info(wav)
            if info['sample_rate']!=24000:raise ValueError('unexpected narration sample rate')
            # Never cache a generation that likely stopped at the token ceiling.
            token_limit=max(384,len(text)*6) if self.mlx else max(192,min(768,len(text)*6))
            if info['duration_seconds']>=token_limit/12.5*.98:raise ValueError('possible token-limited narration ending')
            temporary=output.with_suffix('.tmp.wav');shutil.copyfile(wav,temporary);temporary.replace(output)
            write_manifest(meta,{**expected,'audio_sha256':info['sha256'],'duration_seconds':info['duration_seconds'],
                'worker_metrics':metrics,'retry_boundary_sha256':self.identity.get('chunker_code_sha256'),
                'elapsed_seconds':round(time.monotonic()-started,2)})
            self.generated+=1
            print(f'[tts] chunk ready characters={len(text)} seconds={info["duration_seconds"]:.1f} elapsed={time.monotonic()-started:.1f}',flush=True)
            return output

    def _article_parts(self, text: str) -> Iterator[Path]:
        # Preserve the logical 100-character key, old parent WAVs, and seed
        # sequence. As with token-limit retries, children inherit parent seed.
        for index, chunk in enumerate(_article_chunks(text)):
            seed = 42 + index if self.mlx else None
            pieces = low_memory_parts(chunk) if self.mlx else [chunk]
            if len(pieces) > 1:
                cached = self._part(chunk, seed=seed, cache_only=True)
                if cached is not None:
                    yield cached
                    continue
            for piece in pieces:
                yield self._part(piece, seed=seed)

    def synthesize(self,text: str,output_wav: Path) -> float:
        paths=[];seconds=0
        raw_bitrate=str(getattr(self.args,'bitrate','64k'))
        bits=int(raw_bitrate[:-1])*1000 if raw_bitrate.lower().endswith('k') else int(raw_bitrate)
        if bits<=0:raise ValueError('audio bitrate must be positive')
        for part in self._article_parts(text):
            paths.append(part)
            with wave.open(str(part),'rb') as source:seconds+=source.getnframes()/source.getframerate()+.14
            if seconds*bits/8 > MAX_ITEM_BYTES-64_000:
                raise ItemCapacityExceeded('complete narration would exceed per-article capacity')
        return _join_wavs(paths,output_wav)

    def close(self) -> None:
        if self.session:self.session.close()
        print(f'[tts] cache_hits={self.hits} ready_cache_parts={self.generated}',flush=True)


def _legacy_retry_boundaries_match(text: str,depth: int=0) -> bool:
    old=[m.end() for m in re.finditer(r'[。！？!?；;，,：:]|\s+',text) if 16<=m.end()<=len(text)-16]
    new=[cut for cut in safe_narration_cuts(text) if 16<=cut<=len(text)-16]
    if not old:return not new
    if not new:return False
    before=min(old,key=lambda value:abs(value-len(text)/2));after=min(new,key=lambda value:abs(value-len(text)/2))
    if before!=after:return False
    return depth>=2 or (_legacy_retry_boundaries_match(text[:after].strip(),depth+1) and _legacy_retry_boundaries_match(text[after:].strip(),depth+1))


def chunk_worker(request_path: Path,output: Path) -> int:
    request=json.loads(request_path.read_text())
    import torch
    torch.manual_seed(int(hashlib.sha256(request['text'].encode()).hexdigest()[:8],16))
    backend=None
    try:
        backend=QwenVoiceCloneBackend(request['model_source'],Path(request['reference_audio']),
            Path(request['reference_text_file']).read_text().strip(),device=request['device'])
        wavs,rate=backend.model.generate_voice_clone(text=request['text'],language='Chinese',
            voice_clone_prompt=backend.prompt,non_streaming_mode=False,
            max_new_tokens=max(192,min(768,len(request['text'])*6)),do_sample=True)
        backend._sf.write(output,wavs[0],rate,subtype='PCM_16')
        print(json.dumps({'status':'ready','characters':len(request['text']),
            'duration_seconds':len(wavs[0])/rate,
            'mps_peak_bytes':torch.mps.driver_allocated_memory() if request['device'].startswith('mps') else 0}),flush=True)
        return 0
    except RuntimeError as error:
        if 'out of memory' in str(error).lower():return 75
        return 1  # Do not leak reference material via third-party exceptions.
    finally:
        if backend:backend.close()


def published_capacity(site_root: Path, published_ref: str, *, active_ids=None, mirror=False) -> dict:
    """Union actual published files and local files; no sparse-checkout fiction."""
    result=subprocess.run(['git','ls-tree','-r','-l',published_ref],cwd=ROOT,
                          capture_output=True,text=True,check=True)
    files={}
    for line in result.stdout.splitlines():
        metadata,name=line.split('\t',1);parts=metadata.split()
        if parts[1]=='blob':files[name]=int(parts[3])
    if not files or 'data/latest.json' not in files:raise ValueError('published tree capacity baseline unavailable')
    for path in site_root.rglob('*'):
        if path.is_file():
            relative=path.relative_to(site_root).as_posix()
            files[relative]=max(files.get(relative,0),path.stat().st_size)
    if mirror:
        mirrored = mirrored_paths(site_root)
        # Include the receipt, which only exists in the staged output.
        files['data/tts-mirrors.json'] = max(files.get('data/tts-mirrors.json', 0),
            2 + sum(len(path) + 64 for path in mirrored))
        for path in mirrored:
            if files.get(path) == (site_root / path).stat().st_size:
                files.pop(path)
    else:
        for key, path in archived_tracks(site_root, active=active_ids).items():
            if f'e/{key}.html' not in files:
                files.pop(path, None)
    return {'site_bytes':sum(files.values()),'audio_bytes':sum(size for name,size in files.items() if name.startswith('audio/')),
            'published_ref':published_ref,'files':files}


def cooling_job_ids(cache_dir: Path, pending: tuple[str, ...]) -> tuple[str, ...]:
    """Only current, validated checkpoints may be demoted; oldest retry first."""
    now = utc_now()
    cooling = []
    for event_id in pending:
        try:
            record = json.loads((cache_dir.expanduser() / 'pending' / f'{event_id}.json').read_text())
            retry = datetime.fromisoformat(record.get('retry_after', ''))
            if now < retry <= now + timedelta(hours=12):
                cooling.append((retry, event_id))
        except (OSError, ValueError, TypeError, AttributeError):
            continue
    return tuple(key for _, key in sorted(cooling))


def resumable_job_ids(cache_dir: Path,events: list[dict],manifest: dict,site_root: Path,
                      voice_version: str,maximum: int,signature: str,record_dir: str='pending',prior_signature: str='') -> tuple[str,...]:
    """FIFO unfinished work only when current source and synthesis still match."""
    records=[]
    for path in (cache_dir.expanduser()/record_dir).glob('*.json'):
        try:
            record=json.loads(path.read_text());event_id=record.get('event_id','')
            if not re.fullmatch(r'[a-f0-9]{12}',event_id):continue
            recorded = record.get('synthesis_signature')
            if recorded != signature and not (prior_signature and recorded == prior_signature):
                continue
            jobs=select_jobs(events,manifest,site_root,voice_version,maximum,1,
                profile='source-v2',event_ids=(event_id,),synthesis_signature=recorded)
            if jobs and jobs[0].content_hash==record.get('content_hash') and jobs[0].source_hash==record.get('source_hash'):
                records.append((record.get('started_at') or '',event_id))
        except (OSError,ValueError,TypeError):continue
    return tuple(event_id for _,event_id in sorted(records))


def process_jobs(
    jobs: Iterable[NarrationJob],
    manifest: dict,
    site_root: Path,
    backend: QwenVoiceCloneBackend,
    voice_version: str,
    bitrate: str = "64k",
    now: Callable[[], datetime] = utc_now,
    capacity: dict | None = None,
    manifest_path: Path | None = None,
    failed_jobs: list[dict] | None = None,
    completion_limit: int | None = None,
) -> tuple[int, int]:
    completed = failed = 0
    for job in jobs:
        if completion_limit and completed >= completion_limit:
            break
        target = _safe_audio_file(site_root, job.audio_path)
        if target is None:
            raise ValueError(f"unsafe audio path: {job.audio_path}")
        try:
            if capacity and (capacity['audio_bytes']+MAX_ITEM_BYTES>MAX_AUDIO_BYTES or capacity['site_bytes']+MAX_ITEM_BYTES>MAX_SITE_BYTES):
                capacity['reserve_deferred'] = capacity.get('reserve_deferred', 0) + 1
                print(f'[tts] deferred {job.event_id}: published tree plus reserved audio exceeds capacity; existing assets retained')
                continue
            if isinstance(backend,CachedChunkBackend):backend.mark_pending(job)
            with tempfile.TemporaryDirectory(prefix="datahot-tts-") as directory:
                wav_path = Path(directory) / "speech.wav"
                mp3_path = Path(directory) / "speech.mp3"
                final_cache = final_meta = None
                cached = False
                if isinstance(backend,CachedChunkBackend):
                    final_cache=backend.cache_dir/'final'/f'{job.content_hash}.mp3'
                    final_meta=final_cache.with_suffix('.json')
                    if final_cache.is_file() and final_meta.is_file():
                        try:
                            record=json.loads(final_meta.read_text())
                            if record.get('source_hash')==job.source_hash and record.get('synthesis_signature')==backend.signature and record.get('audio_sha256')==file_hash(final_cache):
                                info=audio_info(final_cache);shutil.copyfile(final_cache,mp3_path);cached=True
                        except (OSError,ValueError,subprocess.SubprocessError):
                            cached=False
                if not cached:
                    backend.synthesize(job.text, wav_path)
                    if getattr(getattr(backend, 'args', None), 'resource_guard', None):
                        backend.args.resource_guard.check()
                    encode_mp3(wav_path, mp3_path, bitrate=bitrate)
                    info=audio_info(mp3_path)
                duration=info['duration_seconds']
                if info['bytes']>MAX_ITEM_BYTES:raise ItemCapacityExceeded('narration exceeds per-article byte budget')
                if capacity and (capacity['audio_bytes']+info['bytes']>MAX_AUDIO_BYTES or capacity['site_bytes']+info['bytes']>MAX_SITE_BYTES):
                    raise ValueError('narration exceeds published site capacity')
                if final_cache and not cached:
                    final_cache.parent.mkdir(parents=True,exist_ok=True,mode=0o700)
                    temporary=final_cache.with_suffix('.tmp.mp3');shutil.copyfile(mp3_path,temporary);temporary.replace(final_cache)
                    write_manifest(final_meta,{'source_hash':job.source_hash,'synthesis_signature':backend.signature,
                        'script_sha256':hashlib.sha256(job.text.encode()).hexdigest(),'audio_sha256':info['sha256'],
                        'bytes':info['bytes'],'duration_seconds':duration,'narration_mode':job.mode})
                target.parent.mkdir(parents=True, exist_ok=True)
                if getattr(getattr(backend, 'args', None), 'resource_guard', None):
                    backend.args.resource_guard.check()
                # A versioned URL must never be reused for different bytes.
                if target.exists() and file_hash(target) != info['sha256']:
                    raise ValueError("immutable recording already exists")
                # Same directory atomic rename; readers never see a partial MP3.
                temporary=target.with_suffix('.tmp.mp3');shutil.copyfile(mp3_path,temporary);temporary.replace(target)
            previous = manifest["items"].get(job.event_id, {})
            generated = now().isoformat()
            manifest["items"][job.event_id] = {
                "first_generated_at": previous.get("first_generated_at", previous.get("generated_at", generated)),
                "status": "ready",
                "content_hash": job.content_hash,
                "audio_path": job.audio_path,
                "duration_seconds": round(duration, 1),
                "characters": len(job.text),
                "generated_at": generated,
                "voice_version": voice_version,
                "text_version": job.text_version,
                "narration_mode": job.mode,
                "source_hash": job.source_hash,
                "audio_sha256": info['sha256'],
                "bytes": info['bytes'],
            }
            if capacity:
                increment=max(0,info['bytes']-capacity['files'].get(job.audio_path,0))
                capacity['audio_bytes']+=increment;capacity['site_bytes']+=increment
                capacity['files'][job.audio_path]=info['bytes']
            # Checkpoint each fully playable asset. A later deadline/failure
            # cannot discard earlier completed articles or legacy entries.
            if manifest_path:
                manifest['updated_at']=now().isoformat();write_manifest(manifest_path,manifest)
            if isinstance(backend,CachedChunkBackend):backend.mark_complete(job)
            completed += 1
            print(f"[tts] ready {job.event_id}: {duration:.1f}s -> {job.audio_path}")
        except GenerationDeadline:
            print('[tts] generation deadline reached; complete chunks kept for the next run',flush=True)
            raise ResourceDeferred('wall_clock_budget')
        except ItemCapacityExceeded:
            if isinstance(backend,CachedChunkBackend):backend.mark_deferred(job)
            print(f'[tts] deferred {job.event_id}: per-article capacity; retain existing audio and review a shorter complete selection')
        except Exception as error:  # individual failures must not block other articles
            if isinstance(error, OSError) and error.errno == errno.ENOSPC:
                raise ResourceDeferred('disk_write_failed') from error
            failed += 1
            # Emit only bounded categories, never article text or private paths.
            reason = type(error).__name__
            if str(error) == 'narration passage has no safe chunk boundary':
                reason = 'no_safe_boundary'
            elif str(error) in ('isolated synthesis failed (exit 77); existing narration retained',
                               'possible token-limited narration ending'):
                reason = 'token_limit'
            if failed_jobs is not None:
                failed_jobs.append({'event_id': job.event_id, 'reason': reason})
            if isinstance(backend, CachedChunkBackend):
                try:
                    backend.mark_failed(job, reason)
                except OSError as exc:
                    if exc.errno == errno.ENOSPC:
                        raise ResourceDeferred('disk_write_failed') from exc
                    print(f'[tts] failed to write retry state for {job.event_id}', flush=True)
            print(f"[tts] failed {job.event_id}: {reason}; existing narration retained")
    return completed, failed


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--data", type=Path, default=SITE / "data" / "latest.json")
    parser.add_argument("--manifest", type=Path, default=SITE / "data" / "tts-manifest.json")
    parser.add_argument("--site-root", type=Path, default=SITE)
    parser.add_argument("--voice-version", default=os.getenv("TTS_VOICE_VERSION", DEFAULT_VOICE_VERSION))
    parser.add_argument(
        "--max-events", type=int,
        default=int(os.getenv("TTS_MAX_EVENTS_PER_RUN", str(DEFAULT_MAX_EVENTS_PER_RUN))),
    )
    parser.add_argument("--max-characters", type=int, default=int(os.getenv("TTS_MAX_CHARACTERS", str(DEFAULT_MAX_CHARACTERS))))
    parser.add_argument("--retention-days", type=int, default=int(os.getenv("TTS_RETENTION_DAYS", "30")))
    parser.add_argument("--bitrate", default=os.getenv("TTS_AUDIO_BITRATE", "64k"))
    parser.add_argument("--model-source", default=os.getenv("TTS_MODEL_PATH", ""))
    parser.add_argument("--reference-audio", type=Path, default=Path(os.getenv("TTS_REFERENCE_AUDIO", ".")))
    parser.add_argument("--reference-text-file", type=Path, default=Path(os.getenv("TTS_REFERENCE_TEXT_FILE", ".")))
    parser.add_argument("--device", default=os.getenv("TTS_DEVICE", "auto"))
    parser.add_argument(
        "--lock-file", type=Path,
        default=Path(os.getenv("TTS_LOCK_FILE", str(DEFAULT_LOCK_FILE))),
    )
    parser.add_argument("--dry-run", action="store_true")
    parser.add_argument("--no-cleanup", action="store_true")
    parser.add_argument('--profile',choices=['legacy','source-v2'],default=os.getenv('TTS_PROFILE','legacy'))
    parser.add_argument('--backend',choices=['qwen','mlx'],default=os.getenv('TTS_BACKEND','qwen'))
    parser.add_argument('--event-ids',default=os.getenv('TTS_EVENT_IDS',''))
    parser.add_argument('--cache-dir',type=Path,default=Path(os.getenv('TTS_CACHE_DIR',str(DEFAULT_CACHE_DIR))))
    parser.add_argument('--max-runtime-seconds',type=int,default=2400)
    parser.add_argument('--published-ref',default='origin/gh-pages')
    parser.add_argument('--backfill-limit', type=int, choices=(1200, 1300, 1400, 1500),
                        help='Optional passage budget for explicitly selected backlog items only')
    parser.add_argument('--approved-plans',type=Path)
    parser.add_argument('--run-status',type=Path)
    parser.add_argument("--daily", action="store_true", help="Reserve the first slot for new articles")
    parser.add_argument("--mirror", action="store_true", help="Verify live audio replicas for Pages capacity")
    return parser.parse_args()


def main() -> int:
    if len(sys.argv)>1 and sys.argv[1]=='--chunk-worker':
        worker=argparse.ArgumentParser();worker.add_argument('--chunk-worker',type=Path,required=True);worker.add_argument('--chunk-output',type=Path,required=True)
        args=worker.parse_args()
        request=json.loads(args.chunk_worker.read_text())
        if request.get('expected_worker_sha256')!=worker_code_hash():return 76
        return chunk_worker(args.chunk_worker,args.chunk_output)
    args = parse_args()
    profile=getattr(args,'profile','legacy')
    if getattr(args,'backend','qwen')=='mlx' and profile!='source-v2':
        raise SystemExit('MLX requires the reviewed source-v2 narration profile')
    raw_ids=getattr(args,'event_ids','')
    if raw_ids and not re.fullmatch(r'[a-f0-9]{12}(?:,[a-f0-9]{12}){0,3}',raw_ids):
        raise SystemExit('--event-ids requires one to four comma-separated 12-hex event IDs')
    event_ids=tuple(dict.fromkeys(raw_ids.split(','))) if raw_ids else ()
    if getattr(args, 'backfill_limit', None) and not event_ids:
        raise SystemExit('--backfill-limit requires explicit article IDs')
    deadline=time.monotonic()+min(2400,max(30,getattr(args,'max_runtime_seconds',2400)))
    cache_dir = getattr(args, 'cache_dir', DEFAULT_CACHE_DIR)
    status_path = getattr(args, 'run_status', None) or cache_dir.expanduser()/'resources'/f'run-{time.time_ns()}-{os.getpid()}.json'
    # Never restart a cancelled/failed run, explicit selection or critical
    # pressure event. Only the unattended queue may retry a transient warning.
    auto = profile == 'source-v2' and getattr(args, 'backend', 'qwen') == 'mlx' and not event_ids and not args.dry_run
    try:
        with tts_process_lock(args.lock_file):
            return run_with_recovery(args, profile, event_ids, deadline, status_path, auto)
    except TTSAlreadyRunningError as error:
        raise SystemExit(f"[tts] refused concurrent run: {error}") from error


def run_with_recovery(args, profile, event_ids, deadline, status_path, auto):
    delays = iter((60, 120) if auto else ())
    while True:
        code, result = run_attempt(args, profile, event_ids, deadline, status_path)
        if (code != DEFERRED_EXIT or result.get('completed_articles') != 0
                or result.get('receipt_unavailable')
                or result.get('reason') not in ('memory_pressure', 'memory_headroom')
                or result.get('snapshot', {}).get('pressure') not in (1, 2)):
            return code
        delay = next(delays, None)
        if delay is None or time.monotonic() + delay + 150 >= deadline:
            return code
        # Worker and watchdog have both exited. Keep the single-instance
        # lock while cooling down; no new TTS process can race this retry.
        print(f'[tts] yielding for {delay}s before a fresh startup check', flush=True)
        time.sleep(delay)
        if time.monotonic() + 150 >= deadline:
            return code
        try:
            pressure = status_path.with_suffix('.pressure.json')
            if pressure.exists():
                pressure.replace(status_path.with_suffix(f'.before-{delay}.pressure.json'))
            shutil.copyfile(status_path, status_path.with_suffix(f'.before-{delay}.json'))
        except OSError:
            return code


def run_attempt(args, profile, event_ids, deadline, status_path):
    cache_dir = getattr(args, 'cache_dir', DEFAULT_CACHE_DIR)
    guard = ResourceGuard([args.site_root, cache_dir, Path(tempfile.gettempdir())], status_path)
    backend = None
    manifest = {}
    before = None
    completed = failed = 0
    failed_jobs = []
    try:
        with (nullcontext() if args.dry_run else guard), generation_time_limit(max(1,deadline-time.monotonic())):
            args.resource_guard = None if args.dry_run else guard
            payload=json.loads(args.data.read_text(encoding='utf-8'))
            manifest=load_manifest(args.manifest,args.voice_version)
            before = {key: dict(value) for key,value in manifest['items'].items()}
            if event_ids and not set(event_ids).issubset({str(event.get('event_id')) for event in payload.get('events',[]) if is_list_eligible(event)}):
                raise SystemExit('target event unavailable or ineligible; no audio changed')
            identity=synthesis_identity(args) if profile=='source-v2' else None
            signature=identity_hash(identity) if identity else ''
            prior = prior_b_signature(identity) if identity else ''
            pending=resumable_job_ids(args.cache_dir,payload.get('events',[]),manifest,args.site_root,
                args.voice_version,args.max_characters,signature,prior_signature=prior) if identity and not event_ids else ()
            deferred=resumable_job_ids(args.cache_dir,payload.get('events',[]),manifest,args.site_root,
                args.voice_version,args.max_characters,signature,'deferred',prior) if identity and not event_ids else ()
            cooling = cooling_job_ids(cache_dir, pending)
            if cooling:
                print(f'[tts] rotating unfinished jobs: {",".join(cooling)}')
            options = dict(
                maximum=args.max_characters,max_events=len(event_ids) if event_ids else args.max_events,
                profile=profile,event_ids=event_ids,synthesis_signature=signature,pending_ids=pending,deferred_ids=deferred,cooling_ids=cooling,prior_signature=prior,
                backfill_limit=getattr(args, "backfill_limit", None),
            )
            selection = (payload.get("events", []), manifest, args.site_root, args.voice_version)
            daily = identity and not event_ids and getattr(args,"daily",False)
            rescue = daily and os.environ.get("TTS_DAILY_RESCUE") == "true"
            limit = 1 if rescue else args.max_events
            if daily:
                jobs = daily_selection(*selection, options, rescue=rescue)
            else:
                jobs = select_jobs(*selection, **options)
            del selection
            # Only compact narration plans are used after selection. Drop
            # the entire site corpus before admitting any model into RAM.
            active_ids = frozenset(str(event['event_id']) for event in payload.get('events', [])
                                   if event.get('event_id'))
            del payload
            gc.collect()
            approved=getattr(args,'approved_plans',None)
            if approved:
                for job in jobs:
                    record=json.loads((approved/f'{job.event_id}.json').read_text())
                    if record['source_hash']!=job.source_hash or record['text']!=job.text:
                        raise SystemExit('source or narration differs from approved plan; review again before generation')
            if args.dry_run:
                print(json.dumps({'voice_version':args.voice_version,'jobs':[job.__dict__ for job in jobs]},ensure_ascii=False,indent=2));return 0, {}
            capacity = None
            if jobs:
                if not args.model_source or not args.reference_audio.is_file() or not args.reference_text_file.is_file():
                    raise SystemExit('local model, reference audio and transcript files are required')
                reference_text=args.reference_text_file.read_text().strip()
                if not reference_text:raise SystemExit('reference transcript is empty')
                capacity=published_capacity(args.site_root,args.published_ref,active_ids=active_ids,
                                            mirror=getattr(args,"mirror",False)) if identity else None
                wait_for_admission(guard, deadline)
                backend=CachedChunkBackend(args,identity,deadline) if identity else QwenVoiceCloneBackend(args.model_source,args.reference_audio,reference_text,device=args.device)
                try:
                    completed,failed=process_jobs(jobs,manifest,args.site_root,backend,args.voice_version,
                        bitrate=args.bitrate,capacity=capacity,manifest_path=args.manifest,failed_jobs=failed_jobs,
                        **({"completion_limit": limit} if daily else {}))
                    if daily and completed == limit:
                        jobs = jobs[:completed + failed]
                finally:backend.close()
            # Empty or missing input cannot establish which articles expired.
            removed = [] if args.no_cleanup or getattr(args,"mirror",False) or not active_ids else prune_expired(
                manifest, args.site_root, args.retention_days, active_ids=active_ids)
            if completed or removed:manifest['updated_at']=utc_now().isoformat()
            if identity:manifest['text_version']=SOURCE_TEXT_VERSION
            write_manifest(args.manifest,manifest)
    except ResourceDeferred as error:
        # Count only durable checkpoints, never an in-memory entry interrupted
        # between its assignment and atomic manifest replacement.
        try:
            durable = load_manifest(args.manifest, args.voice_version).get('items', {})
        except (OSError, ValueError, AttributeError):
            durable = {}
        complete = sum(value != before.get(key) and value.get('status') == 'ready'
                       for key,value in durable.items()) if before is not None else 0
        result = guard.result('deferred', reason=error.reason, snapshot=error.snapshot,
                     completed_articles=complete, failed_jobs=failed_jobs, cache_hits=getattr(backend,'hits',0),
                     new_cache_parts=getattr(backend,'generated',0))
        return DEFERRED_EXIT, result
    except GenerationDeadline:
        print('[tts] wall-clock budget reached; previous playable manifest and completed cache retained')
        guard.result('deferred', reason='wall_clock_budget', completed_articles=completed, failed_jobs=failed_jobs,
                     cache_hits=getattr(backend,'hits',0),new_cache_parts=getattr(backend,'generated',0))
        return DEFERRED_EXIT, {}
    # A normal return has only two non-error skips: the published reserve
    # before synthesis, or the per-article ceiling. Resource exits above are
    # separate; keep exit 0 for durable output and let the workflow read the receipt.
    skipped = len(jobs) - completed - failed
    status = 'failed' if failed else 'deferred' if skipped else 'completed'
    details = {}
    if skipped:
        reserved = (capacity or {}).get('reserve_deferred', 0)
        reasons = {}
        if reserved:
            reasons['published_capacity_reserve'] = reserved
            details.update(reserve_bytes=MAX_ITEM_BYTES,
                           audio_headroom_bytes=MAX_AUDIO_BYTES - capacity['audio_bytes'],
                           site_headroom_bytes=MAX_SITE_BYTES - capacity['site_bytes'])
        if skipped > reserved:
            reasons['per_article_capacity'] = skipped - reserved
        details['deferred_reasons'] = reasons
        if not failed:
            details['reason'] = next(iter(reasons)) if len(reasons) == 1 else 'multiple_capacity_limits'
    guard.result(status, planned_articles=len(jobs), completed_articles=completed, failed_articles=failed,
                 planned_ids=[job.event_id for job in jobs], failed_jobs=failed_jobs,
                 deferred_articles=skipped, cache_hits=getattr(backend,'hits',0),
                 new_cache_parts=getattr(backend,'generated',0), **details)
    print(f"[tts] completed={completed} failed={failed} deferred={skipped} pruned={len(removed)}")
    return (1 if failed and not completed else 0), {}


if __name__ == "__main__":
    raise SystemExit(main())
