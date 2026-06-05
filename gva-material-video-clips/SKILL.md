---
name: gva-material-video-clips
description: Upload videos to a Gin-Vue-Admin (GVA) material analysis open API, run full-text or semantic material search, wait for analysis/vector readiness, and crop the best matching local video segment with ffmpeg. Use when the user asks to test a GVA material API key, upload and analyze a material video, search uploaded materials, semantically locate a described scene, or cut/export a clip from a searched video segment.
---

# GVA Material Video Clips

## Core Workflow

Use this skill for the GVA open material flow:

1. Upload a local video through `/open/material/uploadAndAnalyze`.
2. Poll `/open/material/search` until the uploaded material reaches a terminal analysis status.
3. Run semantic search with the user's scene description.
4. Select the best matching `semanticMatches` time window.
5. Crop the local source video with ffmpeg and produce a preview frame sheet.

Do not persist complete API keys in skill files, logs, or final answers. Prefer `GVA_API_KEY` in the shell environment.

## Quick Command

Read [references/api.md](references/api.md) when endpoint prefixes or deployment topology are unclear.

Run the bundled script:

```bash
export GVA_API_KEY="gva_..."
python3 ~/.codex/skills/gva-material-video-clips/scripts/gva_material_clip.py \
  --api-base "http://HOST:8080/api" \
  --video "/path/to/video.mp4" \
  --keyword "girl wearing a rabbit police costume taking a selfie" \
  --output-dir "./outputs/clips"
```

For an already-uploaded material, avoid re-uploading:

```bash
export GVA_API_KEY="gva_..."
python3 ~/.codex/skills/gva-material-video-clips/scripts/gva_material_clip.py \
  --api-base "http://HOST:8080/api" \
  --material-id 4 \
  --video "/path/to/original.mp4" \
  --keyword "girl wearing a rabbit police costume taking a selfie" \
  --output-dir "./outputs/clips"
```

## Endpoint Rules

Use an API base that already includes the reverse-proxy prefix:

- Frontend/nginx port: `http://HOST:8080/api`
- Direct Gin backend: `http://HOST:8888`

If POSTing to `http://HOST:8080/open/...` returns nginx `405 Not Allowed`, retry with `http://HOST:8080/api/open/...`.

## Selection Policy

When `semanticMatches` has multiple adjacent high-scoring scenes, crop the contiguous high-confidence window rather than only the top scene. The script expands from the highest-score match to neighboring matches whose scores are at least `--min-score-ratio` of the top score and whose time ranges touch or nearly touch.

Use `--start-sec` and `--end-sec` only when the user explicitly wants a manual time range or the API lacks usable semantic matches.

## Output Expectations

Report:

- The API base used, without the API key.
- Uploaded `materialId` and `analysisId` when available.
- Analysis status.
- Semantic match scores and selected start/end seconds.
- Output clip path and preview image path.

Show the clip or preview with absolute local paths when useful.
