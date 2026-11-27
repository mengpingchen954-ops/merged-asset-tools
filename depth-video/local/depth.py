import argparse
import hashlib
import json
import math
import os
import re
import subprocess
import sys
import tempfile
from fractions import Fraction
from pathlib import Path

ROOT = Path(__file__).resolve().parent
FF = ["ffmpeg", "-hide_banner", "-nostdin", "-loglevel", "error"]
MAX_SHOT = 560
CALIBRATION = ROOT / "calibration.json"


class ConversionError(Exception):
    pass


def probe(path):
    result = subprocess.run(
        ["ffprobe", "-v", "error", "-show_streams", "-show_format", "-of", "json", str(path)],
        capture_output=True, encoding="utf-8", errors="replace", timeout=20, check=True,
    )
    meta = json.loads(result.stdout)
    stream = next((s for s in meta["streams"] if s["codec_type"] == "video" and not s.get("disposition", {}).get("attached_pic")), None)
    if stream is None:
        raise ConversionError("没有找到视频画面。")
    audio = next((s for s in meta["streams"] if s["codec_type"] == "audio"), None)
    w, h = stream["width"], stream["height"]
    rotation = next((s.get("rotation", 0) for s in stream.get("side_data_list", []) if "rotation" in s), 0)
    if abs(rotation) % 180 == 90:
        w, h = h, w
    fps = Fraction(stream.get("avg_frame_rate") or "0/1") if stream.get("avg_frame_rate") != "0/0" else Fraction(0)
    fps = min(fps, 60) if fps >= 1 else Fraction(30)
    duration = next((float(value) for value in (stream.get("duration"), meta["format"].get("duration"))
                     if value not in (None, "N/A")), 0.)
    if w < 16 or h < 16 or not math.isfinite(duration) or duration <= 0:
        raise ConversionError("无法读取视频尺寸或时长，请换一个可正常播放的视频。")
    declared = stream.get("nb_frames")
    total = int(declared) if declared and declared.isdigit() and stream.get("r_frame_rate") == str(fps) else max(1, round(duration * fps))
    return w + w % 2, h + h % 2, fps, duration, total, stream["index"], audio


def inspect_source(source, stream, fps, limit, w, h, crop, np):
    if crop and CALIBRATION.is_file():
        profile = json.loads(CALIBRATION.read_text(encoding="utf-8"))
        if source.stat().st_size == profile["size"]:
            with source.open("rb") as stream_file:
                if hashlib.file_digest(stream_file, "sha256").hexdigest() == profile["sha256"]:
                    return profile["box"], [n for n in profile["cuts"] if n < limit], "calibrated"

    box = (0, 0, w, h)
    if crop:
        # Fixed recorder chrome remains still while the video changes. Only trim
        # when both edge bands are clearly less dynamic than the adjoining image.
        data = subprocess.check_output(FF + ["-i", str(source), "-map", f"0:{stream}", "-an",
            "-vf", f"fps=2,scale=64:128:flags=area,format=gray", "-frames:v", str(min(32, max(1, math.ceil(float(limit / fps) * 2)))),
            "-threads", "1", "-c:v", "rawvideo", "-f", "rawvideo", "-"], timeout=60)
        if len(data) >= 6 * 64 * 128:
            sample = np.frombuffer(data, np.uint8).reshape(-1, 128, 64).astype(np.float32)
            movement = np.median(np.std(sample[:, :, 5:-5], axis=0), axis=1)

            def boundary(rows):
                center = float(np.median(rows[29:99]))
                if center < 8:
                    return 0
                quiet = max(1.6, center * .12)
                for edge in range(4, 25):
                    before, after = rows[:edge], rows[edge:edge + 6]
                    if np.mean(before < quiet) >= .88 and np.median(after) > quiet * 2:
                        return edge
                return 0

            top, bottom = boundary(movement), boundary(movement[::-1])
            if top and bottom:
                top, bottom = (2 * round(h * edge / 256) for edge in (top, bottom))
                box = (0, top, w, h - top - bottom)

    x, y, cw, ch = box
    expr = f"pad={w}:{h},crop={cw}:{ch}:{x}:{y},scale=192:192:flags=area,select='gt(scene,0.28)',metadata=print:key=lavfi.scene_score:file=-"
    scene_data = subprocess.check_output(FF + ["-t", str(float(limit / fps)), "-i", str(source),
        "-map", f"0:{stream}", "-an", "-filter_threads", "2", "-vf", expr, "-f", "null", "-"], timeout=180).decode("utf-8", "replace")
    events = [(round(float(t) * fps), float(score)) for t, score in re.findall(
        r"pts_time:([\d.e+-]+)\s+lavfi\.scene_score=([\d.]+)", scene_data)]
    min_gap = max(1, round(.55 * fps))
    cuts = []
    for n, score in sorted(events, key=lambda event: -event[1]):
        if min_gap <= n <= limit - min_gap and all(abs(n - existing) >= min_gap for existing in cuts):
            cuts.append(n)
    return box, sorted(cuts), "auto"


def shot_ends(cuts, total):
    start = 0
    for end in [*cuts, total]:
        while end - start > MAX_SHOT:
            start += MAX_SHOT
            yield start
        if end > start:
            yield end
            start = end


def load_model():
    os.environ["XFORMERS_DISABLED"] = "1"
    sys.path.insert(0, str(ROOT / "vendor"))
    try:
        import cv2
        import numpy as np
        import torch
        from video_depth_anything.video_depth import VideoDepthAnything
    except (ImportError, OSError) as exc:
        raise ConversionError("高质量模式需要 CUDA 版 PyTorch。请用 Start.cmd 启动，或查看使用说明。") from exc
    if not torch.cuda.is_available():
        raise ConversionError("未检测到可用的 NVIDIA CUDA 显卡。请确认显卡驱动，或用 Start.cmd 启动。")
    torch.set_num_threads(4)
    cv2.setNumThreads(2)
    model = VideoDepthAnything(encoder="vits", features=64, out_channels=[48, 96, 192, 384])
    model.load_state_dict(torch.load(ROOT / "models" / "video-depth-anything-small.pth", weights_only=True, map_location="cpu"))
    return cv2, np, torch, model.to("cuda").eval()


def process(source, output, crop=True, invert=False, audio=True, seconds=None, progress=lambda *_: None):
    source, output = Path(source), Path(output)
    w, h, fps, duration, declared, stream, audio_stream = probe(source)
    rate = str(fps)
    target = min(duration, float(seconds)) if seconds else duration
    total = min(declared, max(1, round(target * fps))) if seconds else declared
    progress("loading", 0, total)
    cv2, np, torch, model = load_model()
    progress("analyzing", 0, total)
    box, cuts, preset = inspect_source(source, stream, fps, total, w, h, crop, np)
    x, y, cw, ch = box
    ratio = min(384 / min(cw, ch), 684 / max(cw, ch))
    dw, dh = (max(16, 2 * round(side * ratio / 2)) for side in (cw, ch))
    if preset == "calibrated":
        dw, dh = 384, 684

    output.parent.mkdir(parents=True, exist_ok=True)
    decode = FF + ["-threads", "4", "-i", str(source), "-map", f"0:{stream}", "-an", "-filter_threads", "2",
        "-vf", f"fps={rate},pad={w}:{h},crop={cw}:{ch}:{x}:{y},scale={dw}:{dh}:flags=area",
        "-frames:v", str(total), "-pix_fmt", "rgb24", "-threads", "2", "-c:v", "rawvideo", "-f", "rawvideo", "-"]
    encode = FF + ["-y", "-f", "rawvideo", "-pixel_format", "gray", "-video_size", f"{w}x{h}", "-framerate", rate, "-i", "-"]
    if audio and audio_stream:
        encode += ["-i", str(source), "-map", "0:v:0", "-map", f"1:{audio_stream['index']}"]
        encode += ["-c:a", "copy"] if audio_stream["codec_name"] == "aac" else ["-c:a", "aac", "-b:a", "160k"]
        # Preserve the AAC packets for normal sources, trimming only if required.
        audio_duration = audio_stream.get("duration")
        if seconds or (audio_duration not in (None, "N/A") and float(audio_duration) > target + .1):
            encode += ["-t", str(target)]
        elif audio_duration in (None, "N/A"):
            encode += ["-shortest"]
    else:
        encode += ["-an"]
    encode += ["-map_metadata", "-1", "-map_chapters", "-1", "-filter_threads", "2", "-vf",
        "scale=in_range=full:out_range=limited,format=yuv420p,setsar=1", "-color_range", "tv",
        "-colorspace", "bt709", "-color_trc", "bt709", "-color_primaries", "bt709",
        "-c:v", "libx264", "-threads", "4", "-preset", "fast", "-crf", "15", "-movflags", "+faststart", str(output)]

    canvas = np.zeros((h, w), np.uint8)
    stride = dw * dh * 3
    count = 0
    with tempfile.TemporaryFile() as dec_log, tempfile.TemporaryFile() as enc_log:
        decoder = subprocess.Popen(decode, stdout=subprocess.PIPE, stderr=dec_log)
        encoder = None
        try:
            encoder = subprocess.Popen(encode, stdin=subprocess.PIPE, stderr=enc_log)
            progress("calibrated" if preset == "calibrated" else "running", 0, total)
            for end in shot_ends(cuts, total):
                data = decoder.stdout.read((end - count) * stride)
                if not data:
                    break
                if len(data) % stride:
                    raise ConversionError("视频包含损坏或不完整的画面。")
                frames = np.frombuffer(data, np.uint8).reshape(-1, dh, dw, 3)
                nframes = len(frames)
                start = count
                def advance(n):
                    progress("running", min(start + n, start + nframes - 1), total)
                with torch.inference_mode():
                    depths, _ = model.infer_video_depth(frames, float(fps), input_size=420, progress=advance)
                sample = depths[::max(1, len(depths) // 80), ::6, ::6]
                lo, hi = np.percentile(sample, (1, 99.6))
                if not np.isfinite((lo, hi)).all():
                    raise ConversionError("深度模型没有得到有效结果。")
                for frame in depths:
                    scaled = np.clip((frame - lo) / max(hi - lo, 1e-6), 0, 1)
                    if invert:
                        scaled = 1 - scaled
                    canvas[y:y + ch, x:x + cw] = (cv2.resize(scaled, (cw, ch), interpolation=cv2.INTER_LINEAR) * 255).round().astype(np.uint8)
                    encoder.stdin.write(canvas.tobytes())
                    count += 1
                del frames, data, depths, sample
                progress("running", count, total)
                if count < end:
                    break
            encoder.stdin.close()
            decoder_status, encoder_status = decoder.wait(), encoder.wait()
            if decoder_status or encoder_status or not count:
                raise ConversionError("视频读取或 MP4 导出失败。")
            progress("done", count, count)
        except (OSError, RuntimeError) as exc:
            for log in (dec_log, enc_log):
                log.seek(0)
                if detail := log.read(2000).decode("utf-8", "replace").strip():
                    print(detail, flush=True)
            if "out of memory" in str(exc).lower():
                raise ConversionError("显卡内存不足。请关闭占用显卡的软件，再重新转换。") from exc
            raise ConversionError("视频转换失败，请检查视频格式或重新启动工作台。") from exc
        finally:
            for child in (decoder, encoder):
                if child and child.poll() is None:
                    child.kill()
                    child.wait()
                if child:
                    for pipe in (child.stdin, child.stdout):
                        if pipe is not None:
                            pipe.close()


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("source")
    ap.add_argument("output")
    ap.add_argument("--seconds", type=int)
    ap.add_argument("--no-crop", action="store_true")
    args = ap.parse_args()
    process(args.source, args.output, crop=not args.no_crop, seconds=args.seconds,
            progress=lambda stage, n, total: print(stage, n, total, flush=True)
            if n == 0 or stage == "done" or n % 110 == 0 else None)
