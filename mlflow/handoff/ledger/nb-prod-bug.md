# Notebooks on production, 2026-11-29 23:27 UTC (enabled ~4 min, then back to local)
Image mlflow-notebooks:rc-20fa74ef (branch at a2efbcae), app 365eb308. Chromium (Playwright) on the VPS, real origins app.mlflow.es + notebooks.mlflow.es.
Screens: qa-shots/nb-prod/01..03.
- Frame loads, service worker registered, kernel "Python (Pyodide)" reaches Idle (first load is slow: Pyodide download).
- Bridge: notebook -> app {type:ready}; app -> notebook load {path:"notebook.ipynb", content...}; result ok.
- GET https://notebooks.mlflow.es/api/contents/all.json -> 404 (JupyterLite says harmless).
- Every app -> notebook {type:"export", path:"notebook.ipynb"} makes the notebook side post
  {"type":"HANDLER","name":"throw","value":{"isError":true,"value":{"message":"l.slice(...).reduce is not a function","name":"TypeError"...}}}
  then still answers {id, ok:true, content:...}.
- JupyterLab shows the dialog "Cannot Save - Document is read-only" (export triggers a save of a document opened read-only?).
- A run-all-cells via window.jupyterapp.commands in the first visit did not produce outputs within ~2 min (cells showed [*]); second visit had an empty notebook (content pushed before the cells were written?).
Note: the app pushes path "notebook.ipynb" although the fix round said each push uses a fresh name notebook-N.ipynb.
