#!/usr/bin/env python3
"""Upload/search/crop GVA material videos.

This script intentionally uses only Python stdlib plus system curl/ffmpeg.
It prints a JSON summary and never prints the API key.
"""

from __future__ import annotations

import argparse
import json
import math
import os
from pathlib import Path
import shutil
import subprocess
import sys
import time
import urllib.error
import urllib.request


TERMINAL_STATUSES = {
    "succeeded",
    "succeeded_without_vectors",
    "completed",
    "failed",
    "cancelled",
    "canceled",
}


def fail(message: str, code: int = 1) -> None:
    print(json.dumps({"ok": False, "error": message}, ensure_ascii=False, indent=2), file=sys.stderr)
    raise SystemExit(code)


def require_tool(name: str) -> str:
    path = shutil.which(name)
    if not path:
        fail(f"required tool not found: {name}")
    return path


def normalize_api_base(raw: str) -> str:
    value = (raw or "").strip().rstrip("/")
    if not value:
        fail("missing --api-base or GVA_OPEN_API_BASE/GVA_API_BASE")
    if not (value.startswith("http://") or value.startswith("https://")):
        fail("--api-base must start with http:// or https://")
    return value


def api_url(base: str, path: str) -> str:
    return f"{base.rstrip('/')}/{path.lstrip('/')}"


def request_json(base: str, path: str, api_key: str, payload: dict, timeout: int) -> dict:
    body = json.dumps(payload, ensure_ascii=False).encode("utf-8")
    req = urllib.request.Request(
        api_url(base, path),
        data=body,
        headers={
            "Content-Type": "application/json",
            "X-API-Key": api_key,
        },
        method="POST",
    )
    try:
        with urllib.request.urlopen(req, timeout=timeout) as response:
            raw = response.read().decode("utf-8")
    except urllib.error.HTTPError as exc:
        raw = exc.read().decode("utf-8", errors="replace")
        fail(f"HTTP {exc.code} from {path}: {raw}")
    except urllib.error.URLError as exc:
        fail(f"request failed for {path}: {exc}")
    try:
        return json.loads(raw)
    except json.JSONDecodeError:
        fail(f"non-JSON response from {path}: {raw[:500]}")


def curl_quote(value: str) -> str:
    return '"' + value.replace("\\", "\\\\").replace('"', '\\"') + '"'


def upload_video(base: str, api_key: str, video: Path, class_id: int, metadata: str, options: str, timeout: int) -> dict:
    require_tool("curl")
    if not video.exists():
        fail(f"video not found: {video}")
    config = "\n".join(
        [
            "silent",
            "show-error",
            "request = POST",
            f"connect-timeout = {min(timeout, 30)}",
            f"max-time = {timeout}",
            f"url = {curl_quote(api_url(base, '/open/material/uploadAndAnalyze'))}",
            f"header = {curl_quote('X-API-Key: ' + api_key)}",
            f"form = {curl_quote('file=@' + str(video))}",
            f"form = {curl_quote('classId=' + str(class_id))}",
            f"form = {curl_quote('metadata=' + metadata)}",
            f"form = {curl_quote('options=' + options)}",
            "",
        ]
    )
    proc = subprocess.run(
        ["curl", "--config", "-"],
        input=config,
        text=True,
        capture_output=True,
        check=False,
    )
    if proc.returncode != 0:
        fail(f"curl upload failed: {proc.stderr.strip() or proc.stdout.strip()}")
    try:
        data = json.loads(proc.stdout)
    except json.JSONDecodeError:
        fail(f"non-JSON upload response: {proc.stdout[:500]}")
    if data.get("code") != 0:
        fail(f"upload API failed: {data.get('msg') or data}")
    return data


def search_materials(base: str, api_key: str, keyword: str, semantic: bool, asset_type: str, page_size: int, timeout: int) -> dict:
    payload = {
        "keyword": keyword,
        "page": 1,
        "pageSize": page_size,
        "assetType": asset_type,
    }
    if semantic:
        payload["semanticSearch"] = True
    data = request_json(base, "/open/material/search", api_key, payload, timeout)
    if data.get("code") != 0:
        fail(f"search API failed: {data.get('msg') or data}")
    return data


def find_material(search_response: dict, material_id: int | None) -> dict | None:
    items = ((search_response.get("data") or {}).get("list")) or []
    if material_id is None:
        return items[0] if items else None
    for item in items:
        try:
            if int(item.get("ID") or item.get("id")) == int(material_id):
                return item
        except (TypeError, ValueError):
            continue
    return None


def wait_for_analysis(
    base: str,
    api_key: str,
    material_id: int,
    status_keyword: str,
    asset_type: str,
    page_size: int,
    timeout_seconds: int,
    poll_interval: int,
    request_timeout: int,
) -> tuple[str, dict | None]:
    deadline = time.time() + timeout_seconds
    last_item = None
    while True:
        response = search_materials(base, api_key, status_keyword, False, asset_type, page_size, request_timeout)
        item = find_material(response, material_id)
        if item:
            last_item = item
            status = item.get("analysisStatus") or ""
            if status in TERMINAL_STATUSES:
                return status, item
        if time.time() >= deadline:
            return (last_item or {}).get("analysisStatus") or "timeout", last_item
        time.sleep(poll_interval)


def to_float(value, default: float | None = None) -> float | None:
    try:
        result = float(value)
        if math.isnan(result):
            return default
        return result
    except (TypeError, ValueError):
        return default


def choose_time_window(matches: list[dict], min_score_ratio: float, max_gap: float, padding: float, duration: float | None) -> tuple[float, float, list[dict]]:
    normalized = []
    for match in matches:
        start = to_float(match.get("startSec"))
        end = to_float(match.get("endSec"))
        score = to_float(match.get("score"), 0.0)
        if start is None or end is None or end <= start:
            continue
        normalized.append({**match, "startSec": start, "endSec": end, "score": score})
    if not normalized:
        fail("semantic search returned no usable time ranges")

    top = max(normalized, key=lambda item: item["score"])
    threshold = top["score"] * min_score_ratio
    selected = [top]
    window_start = top["startSec"]
    window_end = top["endSec"]

    changed = True
    while changed:
        changed = False
        for item in normalized:
            if item in selected or item["score"] < threshold:
                continue
            gap = max(item["startSec"] - window_end, window_start - item["endSec"], 0.0)
            if gap <= max_gap:
                selected.append(item)
                window_start = min(window_start, item["startSec"])
                window_end = max(window_end, item["endSec"])
                changed = True

    window_start = max(0.0, window_start - padding)
    window_end = window_end + padding
    if duration is not None:
        window_end = min(duration, window_end)
    if window_end <= window_start:
        fail(f"invalid crop window: {window_start} - {window_end}")
    selected.sort(key=lambda item: (item["startSec"], item["endSec"]))
    return window_start, window_end, selected


def probe_duration(video: Path) -> float | None:
    if not shutil.which("ffprobe"):
        return None
    proc = subprocess.run(
        [
            "ffprobe",
            "-v",
            "error",
            "-show_entries",
            "format=duration",
            "-of",
            "default=noprint_wrappers=1:nokey=1",
            str(video),
        ],
        text=True,
        capture_output=True,
        check=False,
    )
    if proc.returncode != 0:
        return None
    return to_float(proc.stdout.strip())


def has_encoder(name: str) -> bool:
    proc = subprocess.run(["ffmpeg", "-hide_banner", "-encoders"], text=True, capture_output=True, check=False)
    return proc.returncode == 0 and name in proc.stdout


def encoder_args(codec: str) -> list[str]:
    choice = codec
    if choice == "auto":
        if sys.platform == "darwin" and has_encoder("hevc_videotoolbox"):
            choice = "hevc_videotoolbox"
        elif has_encoder("libx265"):
            choice = "libx265"
        else:
            choice = "h264"

    if choice in {"hevc", "hevc_videotoolbox"}:
        return ["-c:v", "hevc_videotoolbox", "-b:v", "5000k", "-tag:v", "hvc1"]
    if choice == "libx265":
        return ["-c:v", "libx265", "-preset", "medium", "-crf", "24", "-tag:v", "hvc1"]
    if choice == "h264":
        return ["-c:v", "libx264", "-preset", "fast", "-crf", "18"]
    fail(f"unsupported --codec: {codec}")
    return []


def crop_video(video: Path, output: Path, start: float, end: float, codec: str) -> None:
    require_tool("ffmpeg")
    output.parent.mkdir(parents=True, exist_ok=True)
    duration = end - start
    args = [
        "ffmpeg",
        "-y",
        "-ss",
        f"{start:.3f}",
        "-i",
        str(video),
        "-t",
        f"{duration:.3f}",
        *encoder_args(codec),
        "-c:a",
        "aac",
        "-b:a",
        "128k",
        "-movflags",
        "+faststart",
        str(output),
    ]
    proc = subprocess.run(args, text=True, capture_output=True, check=False)
    if proc.returncode != 0:
        fail(f"ffmpeg crop failed: {proc.stderr[-2000:]}")


def make_preview(clip: Path, preview: Path) -> None:
    require_tool("ffmpeg")
    preview.parent.mkdir(parents=True, exist_ok=True)
    vf = "select='eq(n,60)+eq(n,240)+eq(n,420)',scale=360:-1,tile=3x1"
    proc = subprocess.run(
        ["ffmpeg", "-y", "-i", str(clip), "-vf", vf, "-frames:v", "1", "-update", "1", str(preview)],
        text=True,
        capture_output=True,
        check=False,
    )
    if proc.returncode != 0:
        fail(f"ffmpeg preview failed: {proc.stderr[-2000:]}")


def safe_name(value: str) -> str:
    keep = []
    for char in value.lower():
        if char.isascii() and char.isalnum():
            keep.append(char)
        elif char in {"-", "_", "."}:
            keep.append(char)
        elif char.isspace():
            keep.append("-")
    name = "".join(keep).strip("-_.")
    return name[:80] or "material-clip"


def main() -> None:
    parser = argparse.ArgumentParser(description="Upload/search/crop GVA material videos.")
    parser.add_argument("--api-base", default=os.environ.get("GVA_OPEN_API_BASE") or os.environ.get("GVA_API_BASE"))
    parser.add_argument("--api-key", default=os.environ.get("GVA_API_KEY"))
    parser.add_argument("--video", required=True, help="Local source video path used for upload and crop.")
    parser.add_argument("--keyword", required=True, help="Semantic scene description to search for.")
    parser.add_argument("--material-id", type=int, help="Existing material id. If omitted, upload the video first.")
    parser.add_argument("--class-id", type=int, default=0)
    parser.add_argument("--metadata", default="{}")
    parser.add_argument("--options", default="{}")
    parser.add_argument("--asset-type", default="video")
    parser.add_argument("--status-keyword", help="Full-text keyword for polling status. Defaults to source filename.")
    parser.add_argument("--page-size", type=int, default=10)
    parser.add_argument("--wait-timeout", type=int, default=600)
    parser.add_argument("--poll-interval", type=int, default=10)
    parser.add_argument("--request-timeout", type=int, default=60)
    parser.add_argument("--min-score-ratio", type=float, default=0.75)
    parser.add_argument("--max-gap", type=float, default=0.25)
    parser.add_argument("--padding", type=float, default=0.0)
    parser.add_argument("--start-sec", type=float, help="Manual crop start; skips semantic time selection.")
    parser.add_argument("--end-sec", type=float, help="Manual crop end; skips semantic time selection.")
    parser.add_argument("--codec", choices=["auto", "h264", "hevc", "hevc_videotoolbox", "libx265"], default="auto")
    parser.add_argument("--output-dir", default="outputs/clips")
    parser.add_argument("--output-file")
    parser.add_argument("--no-wait", action="store_true")
    parser.add_argument("--no-preview", action="store_true")
    args = parser.parse_args()

    if not args.api_key:
        fail("missing --api-key or GVA_API_KEY")
    base = normalize_api_base(args.api_base)
    video = Path(args.video).expanduser().resolve()
    if not video.exists():
        fail(f"video not found: {video}")

    material_id = args.material_id
    upload_summary = None
    if material_id is None:
        upload_response = upload_video(base, args.api_key, video, args.class_id, args.metadata, args.options, max(args.wait_timeout, 300))
        upload_data = upload_response.get("data") or {}
        file_data = upload_data.get("file") or {}
        analysis_data = upload_data.get("analysis") or {}
        material_id = int(file_data.get("ID") or file_data.get("id"))
        upload_summary = {
            "materialId": material_id,
            "analysisId": analysis_data.get("ID") or analysis_data.get("id"),
            "initialStatus": analysis_data.get("status"),
            "jobId": ((upload_data.get("job") or {}).get("jobId")),
        }

    analysis_status = None
    status_item = None
    if not args.no_wait:
        status_keyword = args.status_keyword or video.name
        analysis_status, status_item = wait_for_analysis(
            base,
            args.api_key,
            material_id,
            status_keyword,
            args.asset_type,
            args.page_size,
            args.wait_timeout,
            args.poll_interval,
            args.request_timeout,
        )
        if analysis_status not in TERMINAL_STATUSES:
            fail(f"analysis did not reach a terminal status within timeout; last status: {analysis_status}")
        if analysis_status not in {"succeeded", "succeeded_without_vectors", "completed"}:
            fail(f"analysis ended with non-success status: {analysis_status}")

    duration = probe_duration(video)
    semantic_response = None
    material = None
    selected_matches = []

    if args.start_sec is not None or args.end_sec is not None:
        if args.start_sec is None or args.end_sec is None:
            fail("both --start-sec and --end-sec are required for manual crop")
        start, end = args.start_sec, args.end_sec
    else:
        semantic_response = search_materials(base, args.api_key, args.keyword, True, args.asset_type, args.page_size, args.request_timeout)
        material = find_material(semantic_response, material_id)
        if not material:
            fail(f"semantic search did not return material id {material_id}")
        matches = material.get("semanticMatches") or []
        start, end, selected_matches = choose_time_window(matches, args.min_score_ratio, args.max_gap, args.padding, duration)

    output_dir = Path(args.output_dir).expanduser().resolve()
    if args.output_file:
        output = Path(args.output_file).expanduser().resolve()
    else:
        output = output_dir / f"{safe_name(args.keyword)}_material-{material_id}_{start:.3f}-{end:.3f}.mp4"
    crop_video(video, output, start, end, args.codec)

    preview = None
    if not args.no_preview:
        preview = output.with_suffix(".preview.jpg")
        make_preview(output, preview)

    result = {
        "ok": True,
        "apiBase": base,
        "upload": upload_summary,
        "materialId": material_id,
        "analysisStatus": analysis_status or ((status_item or {}).get("analysisStatus")),
        "keyword": args.keyword,
        "selectedWindow": {"startSec": round(start, 3), "endSec": round(end, 3), "durationSec": round(end - start, 3)},
        "selectedMatches": [
            {
                "sourceType": match.get("sourceType"),
                "sourceId": match.get("sourceId"),
                "startSec": match.get("startSec"),
                "endSec": match.get("endSec"),
                "score": match.get("score"),
                "textPreview": match.get("textPreview"),
            }
            for match in selected_matches
        ],
        "output": str(output),
        "preview": str(preview) if preview else None,
    }
    print(json.dumps(result, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
