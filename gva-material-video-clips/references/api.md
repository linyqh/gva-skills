# GVA open material API reference

## Auth

Send the API key in:

```text
X-API-Key: <full key>
```

Never save the full key in skill files. Prefer:

```bash
export GVA_API_KEY="gva_..."
```

## API base

The script expects `--api-base` to be the routable API prefix, not just the UI origin.

- Nginx/frontend deployment: `http://HOST:8080/api`
- Direct backend deployment: `http://HOST:8888`

The open endpoint path is appended after the base. For example:

```text
http://HOST:8080/api/open/material/search
http://HOST:8888/open/material/search
```

## Upload and analyze

```bash
curl -X POST "$API_BASE/open/material/uploadAndAnalyze" \
  -H "X-API-Key: $GVA_API_KEY" \
  -F "file=@/path/to/video.mp4" \
  -F "classId=0" \
  -F "metadata={}" \
  -F "options={}"
```

Important response fields:

- `data.file.ID`: uploaded material id
- `data.analysis.ID`: analysis id
- `data.analysis.status`: initial status
- `data.job.jobId`: queue job id

## Search

Full-text:

```bash
curl -X POST "$API_BASE/open/material/search" \
  -H "X-API-Key: $GVA_API_KEY" \
  -H "Content-Type: application/json" \
  -d '{"keyword":"rabbit police","page":1,"pageSize":10,"assetType":"video"}'
```

Semantic:

```bash
curl -X POST "$API_BASE/open/material/search" \
  -H "X-API-Key: $GVA_API_KEY" \
  -H "Content-Type: application/json" \
  -d '{"keyword":"girl wearing a rabbit police costume taking a selfie","semanticSearch":true,"page":1,"pageSize":10,"assetType":"video"}'
```

Important response fields:

- `data.list[].ID`: material id
- `data.list[].analysisStatus`: analysis state
- `data.list[].semanticMatches[]`: ranked scene/vector matches
- `semanticMatches[].startSec` and `endSec`: crop range candidates
- `semanticMatches[].score`: similarity score
- `semanticMatches[].textPreview`: truncated VLM/summary text

Terminal analysis statuses:

```text
succeeded, succeeded_without_vectors, completed, failed, cancelled, canceled
```
