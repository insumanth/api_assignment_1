# Appendix A: How to Run

```bash
uv sync
cp .env.example .env
```

Then fill in the Prefect Cloud API key, account ID and workspace ID in `.env`.

| What | Command |
|---|---|
| Pipeline once | `uv run python -m hotel_dataops.flows.serve --once` |
| Pipeline every 2 minutes | `uv run python -m hotel_dataops.flows.serve` |
| 3.2 Application details | `uv run python -m hotel_dataops.api.show_app_details` |
| 3.3 API checks | `uv run python -m hotel_dataops.api.api_checks --trigger` |
| Dashboard + REST API | `uv run uvicorn hotel_dataops.api.app:app --port 8000` |
| Tests | `uv run pytest` |

# Appendix B: Code and Video Access

| Item | Link |
|---|---|
| Source code (GitHub) | {{repo_url}} |
| Project video (Google Drive) | {{video_url}} |
