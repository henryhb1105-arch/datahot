#!/usr/bin/env python3
"""Bounded local MLX worker; no global library patch and no fallback voice."""
from __future__ import annotations

import contextlib
import gc
import hashlib
import json
import os
from pathlib import Path
import select
import signal
import subprocess
import sys
import time

MAX_SESSION_CHUNKS = 4
MEMORY_LIMIT = 6 * 1024**3
CACHE_LIMIT = 0
APPROVED_MODEL_SHA256 = '821bb5ce6ca77c326d8c6e12d9fc22d98aaf9d4ccb40a2a23cb617d9c0ab9dc9'


def source_hash() -> str:
    return hashlib.sha256(Path(__file__).read_bytes()).hexdigest()


def model_config(path: str) -> dict:
    value = json.loads((Path(path) / 'config.json').read_text())
    quantization = value.get('quantization', {})
    if (value.get('tts_model_type') != 'base' or value.get('tts_model_size') != '0b6'
            or quantization.get('bits') != 4 or quantization.get('group_size') != 64):
        raise ValueError('MLX narration requires the reviewed 0.6B Base 4bit model')
    return value


def text_lookup(model_path, mx, np):
    """Gather exact, unquantized BF16 rows without materializing the table."""
    path = Path(model_path) / 'model.safetensors'
    with path.open('rb') as weights:
        size = int.from_bytes(weights.read(8), 'little')
        if not 0 < size <= 2**20:
            raise ValueError('unexpected weights header')
        table = json.loads(weights.read(size))['talker.model.text_embedding.weight']
        start, end = table['data_offsets']
        rows, width = table['shape']
        if (table['dtype'] != 'BF16' or (rows, width) != (151936, 2048)
                or start < 0 or end - start != rows * width * 2
                or size + 8 + end > path.stat().st_size):
            raise ValueError('unsupported text embedding')
        offset = 8 + size + start

    def lookup(tokens):
        ids = np.asarray(tokens)
        if (ids.dtype.kind not in 'iu' or ids.ndim != 2 or ids.shape[0] != 1
                or not 0 < ids.size <= 4096 or ids.min() < 0 or ids.max() >= rows):
            raise ValueError('unexpected text tokens')
        data = np.empty((*ids.shape, width), dtype=np.uint16)
        with path.open('rb', buffering=0) as weights:
            for i, token in enumerate(ids[0]):
                weights.seek(offset + int(token) * width * 2)
                if weights.readinto(data[0, i]) != width * 2:
                    raise ValueError('incomplete text embedding')
        return mx.array(data).view(mx.bfloat16)
    return lookup


def stage_model(model_path, mx, np):
    """Use upstream 0.5.5 modules and sanitation but materialize each stage only as needed."""
    from mlx_audio.tts.models.qwen3_tts import Model, ModelConfig
    from mlx_audio.tts.models.qwen3_tts.config import Qwen3TTSTokenizerConfig, filter_dict_for_dataclass
    from mlx_audio.tts.models.qwen3_tts.speech_tokenizer import Qwen3TTSSpeechTokenizer
    from mlx_audio.utils import apply_quantization
    from transformers import AutoTokenizer

    def mark(label):
        print(f'[tts-stage] {label}: active={mx.get_active_memory()} peak={mx.get_peak_memory()}', flush=True)

    path = Path(model_path)
    mark('imports')
    config = model_config(model_path)
    config['model_path'] = str(path)
    tokenizer = AutoTokenizer.from_pretrained(str(path), local_files_only=True)
    mark('text tokenizer')
    settings = ModelConfig.from_dict(config)
    vocab = settings.talker_config.text_vocab_size
    if vocab != 151936:
        raise ValueError('unsupported vocabulary')
    settings.talker_config.text_vocab_size = 1  # never allocate a full random lookup table
    model = Model(settings)
    settings.talker_config.text_vocab_size = vocab
    model.talker.model.text_embedding = text_lookup(path, mx, np)
    mark('talker initialized')
    weights = mx.load(str(path / 'model.safetensors'))
    del weights['talker.model.text_embedding.weight']
    weights = model.sanitize(weights)
    apply_quantization(model, config, weights, model.model_quant_predicate)
    model.load_weights(list(weights.items()), strict=True)
    del weights
    model.eval()
    model.tokenizer = tokenizer
    model.load_generate_config(json.loads((path/'generation_config.json').read_text()))
    mark('talker')

    codec_path = path/'speech_tokenizer'
    cfg = json.loads((codec_path/'config.json').read_text())
    codec = Qwen3TTSSpeechTokenizer(Qwen3TTSTokenizerConfig(**filter_dict_for_dataclass(Qwen3TTSTokenizerConfig, cfg)))
    mark('codec initialized')
    codec_weights = codec.sanitize(mx.load(str(codec_path/'model.safetensors')))
    codec.load_weights(list(codec_weights.items()), strict=False)
    del codec_weights
    codec.eval()
    # Unlike the upstream hook do not evaluate decoder, encoder and talker together.
    for quantizer in (codec.encoder_model.quantizer.rvq_first, codec.encoder_model.quantizer.rvq_rest):
        for layer in quantizer.vq.layers:
            layer.codebook.update_in_place()
    def encode_once(audio):
        codes = codec.encoder_model.encode(audio)
        mx.eval(codes)
        codec.encoder_model = None
        codec.encode = None
        gc.collect()
        mx.clear_cache()
        mark('reference encoded')
        return codes
    codec.encode = encode_once
    model.load_speech_tokenizer(codec)
    mark('codec')
    return model


def explicit_lengths(codes, upsample: int) -> list[int]:
    """This worker supplies one complete sequence, never a padded batch.

    Code zero is a real codec entry, not padding. Reject padded/invalid inputs
    instead of guessing their lengths or trimming generated speech.
    """
    if len(codes.shape) != 3 or codes.shape[0] != 1 or codes.shape[1] <= 0 or codes.shape[2] != 16:
        raise ValueError('expected a nonempty unpadded codec sequence')
    if upsample != 1920 or bool((codes < 0).any()):
        raise ValueError('invalid codec padding or sample expansion')
    return [int(codes.shape[1]) * upsample]


def reference_cut(total_frames: int, generated_frames: int, decoded_samples: int) -> int:
    """Cut at a codec-frame boundary, never a floating-point duration ratio."""
    if (not 0 < generated_frames < total_frames or decoded_samples != total_frames * 1920):
        raise ValueError('invalid reference or complete decoded length')
    return (total_frames - generated_frames) * 1920


def bounded_decode(tokenizer, audio_codes, mx):
    """Evaluate the reviewed 0.5.5 decoder graph at existing layer boundaries.

    Keep its original uncompiled operators and 300/25 window geometry. The
    compiled wrapper exposes the original bound method but is not mutable.
    Materializing each block member avoids retaining a whole upsampling graph.
    """
    decoder = getattr(getattr(tokenizer.decoder, 'chunked_decode', None), '__self__', None)
    names = ['DecoderInitialConv', *(['DecoderBlock'] * 4), 'DecoderOutputSnake', 'DecoderOutputConv']
    block_names = ['SnakeBeta', 'DecoderBlockUpsample', *(['DecoderResidualUnit'] * 3)]
    if (decoder is None or getattr(decoder, 'total_upsample', None) != 1920
            or tokenizer.decode_upsample_rate != 1920
            or [type(layer).__name__ for layer in decoder.decoder] != names
            or len(decoder.upsample) != 2
            or any([type(layer).__name__ for layer in group] != ['CausalTransposeConv1d', 'ConvNeXtBlock']
                   for group in decoder.upsample)
            or any([type(part).__name__ for part in layer.block] != block_names
                   for layer in decoder.decoder[1:5])):
        raise ValueError('unsupported MLX decoder structure')
    codes = mx.transpose(audio_codes, (0, 2, 1))
    windows = []
    for start in range(0, codes.shape[-1], 300):
        context = min(start, 25)
        window = codes[..., start-context:min(start+300, codes.shape[-1])]
        hidden = mx.transpose(decoder.quantizer.decode(window), (0, 2, 1))
        mx.eval(hidden)
        hidden = decoder.pre_conv(hidden)
        mx.eval(hidden)
        hidden = decoder.pre_transformer(hidden)
        mx.eval(hidden)
        for group in decoder.upsample:
            for layer in group:
                hidden = layer(hidden)
                mx.eval(hidden)
        # Everything after DecoderInitialConv is causal. Split only the
        # convolutional tail, *after* full-window attention and ConvNeXt.
        # Last conv looks back 6. At each decoder block, residuals look
        # back 6*(1+3+9)=78 samples, then going back through stride s
        # of the 2*s transpose convolution needs ceil((n+78)/s)+1 inputs.
        # Reversing strides 3,4,5 gives 6 -> 29 -> 28 -> 23. Use 32.
        for part in (decoder.decoder[0], *decoder.decoder[1].block):
            hidden = part(hidden)
            mx.eval(hidden)
        for begin in range(0, hidden.shape[1], 512):
            lookback = min(begin, 32)
            piece = hidden[:, begin-lookback:begin+512, :]
            for index, layer in enumerate(decoder.decoder[2:], 2):
                for part in (layer.block if index <= 4 else (layer,)):
                    piece = part(piece)
                    mx.eval(piece)
            waveform = mx.clip(mx.transpose(piece, (0, 2, 1)), -1.0, 1.0)
            first = max(context * 1920 - begin * 60, 0) + lookback * 60
            if first >= waveform.shape[2]:
                continue
            waveform = waveform[..., first:].squeeze(1)
            mx.eval(waveform)
            windows.append(waveform)
    complete = mx.concatenate(windows, axis=-1)
    mx.eval(complete)
    if complete.shape != (1, codes.shape[-1] * 1920):
        raise ValueError('codec output length does not match complete frames')
    return complete


class MlxSession:
    """One child, at most four sequential chunks; all exits reap its process group."""
    def __init__(self, worker: Path, expected_hash: str, runtime: Path):
        self.worker = worker
        self.expected_hash = expected_hash
        self.runtime = runtime
        self.process = None
        self.log = None
        self.buffer = b''
        self.count = 0

    def close(self) -> None:
        process, self.process = self.process, None
        if process is not None:
            if process.stdin:
                process.stdin.close()
            if process.poll() is None:
                try:
                    process.wait(timeout=2)
                except subprocess.TimeoutExpired:
                    try:
                        os.killpg(process.pid, signal.SIGKILL)
                    except ProcessLookupError:
                        pass
                    process.wait(timeout=10)
            if process.stdout:
                process.stdout.close()
        if self.log:
            self.log.close()
        self.log = None
        self.buffer = b''
        self.count = 0

    def synthesize(self, request: dict, output: Path, timeout: float) -> tuple[int, dict]:
        started = time.monotonic()
        try:
            if self.process is None:
                self.runtime.mkdir(parents=True, exist_ok=True, mode=0o700)
                self.log = (self.runtime / 'mlx-worker.log').open('ab')
                env = {**os.environ, 'HF_HUB_OFFLINE': '1', 'DATAHOT_TTS_MEMORY_GUARD_WORKER': '1'}
                self.process = subprocess.Popen(
                    [sys.executable, str(self.worker), '--serve', self.expected_hash],
                    stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=self.log,
                    env=env, start_new_session=True, bufsize=0,
                )
            self.process.stdin.write((json.dumps({**request, 'output': str(output)}) + '\n').encode())
            self.process.stdin.flush()
            while b'\n' not in self.buffer:
                remaining = timeout - (time.monotonic() - started)
                if remaining <= 0 or not select.select([self.process.stdout], [], [], remaining)[0]:
                    self.close()
                    return 124, {}
                chunk = os.read(self.process.stdout.fileno(), 65536)
                if not chunk:
                    self.close()
                    return 1, {}
                self.buffer += chunk
                if len(self.buffer) > 65536:
                    raise ValueError('oversized MLX worker response')
            line, self.buffer = self.buffer.split(b'\n', 1)
            result = json.loads(line)
            self.count += 1
            code = int(result.get('exit_code', 1))
            if code or self.count >= MAX_SESSION_CHUNKS:
                self.close()
            return code, result
        except BaseException:
            self.close()
            raise


def serve(expected_hash: str) -> int:
    if expected_hash != source_hash():
        return 76
    model = None
    settings = None
    for ordinal, line in enumerate(sys.stdin):
        if ordinal >= MAX_SESSION_CHUNKS:
            return 0
        started = time.monotonic()
        decoded = {}
        try:
            request = json.loads(line)
            current = (request['model_source'], request['reference_audio'], request['reference_text_file'])
            if settings is not None and settings != current:
                raise ValueError('worker configuration changed during session')
            with contextlib.redirect_stdout(sys.stderr):
                import mlx.core as mx
                import numpy as np
                import soundfile as sf
                mx.set_memory_limit(MEMORY_LIMIT)
                mx.set_cache_limit(CACHE_LIMIT)
                if model is None:
                    model_config(request['model_source'])
                    model = stage_model(request['model_source'], mx, np)
                    settings = current
                    def decode_complete(audio_codes):
                        print(f'[tts-stage] decoder start: active={mx.get_active_memory()} peak={mx.get_peak_memory()}', flush=True)
                        codes = np.array(audio_codes)
                        lengths = explicit_lengths(codes, model.speech_tokenizer.decode_upsample_rate)
                        model.talker = None
                        model.speaker_encoder = None
                        model.tokenizer = None
                        model._icl_cache.clear()
                        gc.collect()
                        mx.synchronize()
                        mx.clear_cache()
                        print(f'[tts-stage] talker released: active={mx.get_active_memory()} peak={mx.get_peak_memory()}', flush=True)
                        waveform = bounded_decode(model.speech_tokenizer, audio_codes, mx)
                        if waveform.shape[-1] != lengths[0]:
                            raise ValueError('codec output length does not match complete frames')
                        decoded.update(total_frames=codes.shape[1],full_samples=lengths[0],
                                       first_codes=codes[0,:,0],waveform=waveform)
                        return waveform, mx.array(lengths, dtype=mx.int32)

                    model.speech_tokenizer.decode = decode_complete
                seed = request['seed']
                if not isinstance(seed, int) or not 0 <= seed < 2**32:
                    raise ValueError('invalid synthesis seed')
                text = request['text']
                if not isinstance(text, str) or not text.strip():
                    raise ValueError('empty narration segment')
                mx.random.seed(seed)
                cap = max(384, len(text) * 6)
                part_count = 0
                tokens = 0
                for result in model.generate(
                    text=text, ref_audio=request['reference_audio'],
                    ref_text=Path(request['reference_text_file']).read_text().strip(),
                    lang_code='chinese', temperature=.22, top_k=18, top_p=.88,
                    repetition_penalty=1.5, max_tokens=cap, stream=False, verbose=False,
                ):
                    part_count += 1
                    tokens += result.token_count
                if part_count != 1 or tokens >= cap or tokens <= 0:
                    raise ValueError('incomplete or token-limited MLX narration')
                reference_frames = decoded['total_frames'] - tokens
                cut = reference_cut(decoded['total_frames'], tokens, decoded['full_samples'])
                # The upstream ICL proportional cut can round down one sample.
                # Use the unchanged complete decoder output and an exact frame cut.
                full_waveform = np.array(decoded['waveform'])
                if full_waveform.shape != (1, decoded['full_samples']):
                    raise ValueError('unexpected complete waveform shape')
                data = full_waveform[0, cut:]
                if len(data) != tokens * 1920:
                    raise ValueError('reference cut or generated audio length is invalid')
                if model.sample_rate != 24000 or not np.isfinite(data).all() or np.max(np.abs(data)) >= 1:
                    raise ValueError('invalid or clipped MLX waveform')
                sf.write(request['output'], data, model.sample_rate, subtype='PCM_16')
                metrics = {'status': 'ready', 'exit_code': 0, 'characters': len(text),
                           'duration_seconds': len(data) / model.sample_rate, 'seed': seed,
                           'generated_tokens': tokens, 'token_limit': cap,
                           'total_code_frames': decoded['total_frames'], 'reference_code_frames': reference_frames,
                           'full_decoded_samples': decoded['full_samples'], 'reference_cut_samples': cut,
                           'output_samples': len(data), 'zero_codes_total': int(np.sum(decoded['first_codes']==0)),
                           'zero_codes_generated': int(np.sum(decoded['first_codes'][reference_frames:]==0)),
                           'mlx_peak_bytes': mx.get_peak_memory(), 'worker_pid': os.getpid(),
                           'session_chunk': ordinal + 1, 'elapsed_seconds': time.monotonic() - started}
                model.speech_tokenizer.decode = None
                model = None
                result = None
                gc.collect()
                data = None; full_waveform = None; decoded.clear()
                mx.clear_cache()
            print(json.dumps(metrics), flush=True)
        except Exception as error:
            message = str(error).lower()
            reason = 'synthesis_error'
            details = {}
            if message == 'unsupported mlx decoder structure':
                reason = 'decoder_contract'
            elif message == 'incomplete or token-limited mlx narration':
                reason = 'token_limit' if tokens >= cap else 'incomplete_output'
                details = {'generated_tokens': tokens, 'token_limit': cap}
            elif message == 'invalid or clipped mlx waveform':
                reason = 'invalid_waveform'
                finite = bool(np.isfinite(data).all())
                details = {'sample_rate': model.sample_rate, 'finite': finite,
                           'wave_peak': float(np.max(np.abs(data))) if finite else None}
            elif message in {'codec output length does not match complete frames',
                             'unexpected complete waveform shape',
                             'invalid reference or complete decoded length',
                             'reference cut or generated audio length is invalid'}:
                reason = 'invalid_audio_length'
                details = {key: int(decoded[key]) for key in ('total_frames','full_samples') if key in decoded}
            elif 'out of memory' in message or 'memory limit' in message:
                reason = 'memory_limit'
            code = 77 if reason == 'token_limit' else (75 if reason == 'memory_limit' else 1)
            # Only stable categories and numeric guards cross the process boundary;
            # never include a model exception's text or the private voice prompt.
            print(json.dumps({'status': 'error', 'exit_code': code, 'error_type': type(error).__name__,
                              'reason': reason, 'details': details}), flush=True)
            return code
    return 0


if __name__ == '__main__':
    raise SystemExit(serve(sys.argv[2]) if len(sys.argv) == 3 and sys.argv[1] == '--serve' else 2)
