# gva-skills

Reusable Codex skills for Gin-Vue-Admin material workflows.

## Install

In Codex, ask:

```text
帮我安装 gva-material-video-clips：https://github.com/linyqh/gva-skills/tree/main/gva-material-video-clips
```

After installation, restart Codex so the new skill is picked up.

## Available Skills

- `gva-material-video-clips`: Upload a material video to the GVA open API, wait for analysis, run semantic search, and crop the best matching local clip with ffmpeg.

## Usage

```text
使用 $gva-material-video-clips 上传这个视频，检索“女孩穿兔子警官服装在镜头前自拍短视频”，并裁剪命中片段。
```

Set the API key as an environment variable when running script-based flows:

```bash
export GVA_API_KEY="gva_..."
```

Do not commit full API keys to this repository.
