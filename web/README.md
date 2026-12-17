# Static leaderboard

No build or API keys are needed. From the repository root:

```sh
python -m http.server 8000
```

Open `http://localhost:8000/web/`. It reads the versioned `results/summary.json`.
On GitHub Pages the workflow copies the same HTML and JSON into one static
deployment artifact. No inference or scoring is done in the browser. Unknown
or undefined metrics render as N/A.
