/**
 * Starter notebooks for the in-browser (JupyterLite / Pyodide) backend.
 *
 * Only pandas, numpy, scikit-learn and matplotlib are used: those are the
 * packages the notebook site ships. The data cells read `data.csv`, the file
 * "Add data" creates (the user can pass another name).
 */

import type { Language } from '@/i18n';

export type TemplateId = 'blank' | 'explore' | 'model' | 'chart';

export const TEMPLATE_IDS: readonly TemplateId[] = ['blank', 'explore', 'model', 'chart'];

type Cell = { kind: 'md' | 'code'; text: string };

const COPY: Record<Language, Record<Exclude<TemplateId, 'blank'>, Cell[]>> = {
  en: {
    explore: [
      { kind: 'md', text: '# Explore my dataset\n\nUse **Add data** in the toolbar first: it puts your dataset in this notebook as `data.csv`. Everything runs in your browser.' },
      { kind: 'code', text: 'import pandas as pd\n\ndf = pd.read_csv("data.csv")\ndf.shape' },
      { kind: 'code', text: 'df.head()' },
      { kind: 'code', text: 'df.describe(include="all").T' },
      { kind: 'md', text: '## Missing values' },
      { kind: 'code', text: 'df.isna().sum().sort_values(ascending=False)' },
      { kind: 'md', text: '## Distribution of the numeric columns' },
      { kind: 'code', text: 'df.select_dtypes("number").hist(figsize=(10, 6), bins=20)' },
    ],
    model: [
      { kind: 'md', text: '# Simple model\n\nAdd your dataset with **Add data** (it becomes `data.csv`), then set `TARGET` to the column you want to predict.' },
      { kind: 'code', text: 'import pandas as pd\nfrom sklearn.model_selection import train_test_split\n\ndf = pd.read_csv("data.csv").dropna()\nTARGET = df.columns[-1]  # change me\nX = pd.get_dummies(df.drop(columns=[TARGET]))\ny = df[TARGET]\nX_train, X_test, y_train, y_test = train_test_split(X, y, test_size=0.2, random_state=0)\nTARGET' },
      { kind: 'code', text: 'from sklearn.ensemble import RandomForestClassifier, RandomForestRegressor\n\nis_class = y.dtype == object or y.nunique() <= 10\nmodel = (RandomForestClassifier if is_class else RandomForestRegressor)(n_estimators=100, random_state=0)\nmodel.fit(X_train, y_train)\nmodel.score(X_test, y_test)' },
      { kind: 'md', text: '`score` is accuracy for a classification target and R² for a numeric one.' },
      { kind: 'code', text: 'pd.Series(model.feature_importances_, index=X.columns).sort_values(ascending=False).head(10)' },
    ],
    chart: [
      { kind: 'md', text: '# Chart\n\nA plot you can change. Swap the data for your own with **Add data**.' },
      { kind: 'code', text: 'import numpy as np\nimport matplotlib.pyplot as plt\n\nx = np.linspace(0, 10, 200)\nplt.figure(figsize=(8, 4))\nplt.plot(x, np.sin(x), label="sin")\nplt.plot(x, np.cos(x), label="cos")\nplt.legend()\nplt.title("My chart")\nplt.show()' },
    ],
  },
  es: {
    explore: [
      { kind: 'md', text: '# Explorar mi dataset\n\nPrimero usa **Añadir datos** en la barra: deja tu dataset en este cuaderno como `data.csv`. Todo se ejecuta en tu navegador.' },
      { kind: 'code', text: 'import pandas as pd\n\ndf = pd.read_csv("data.csv")\ndf.shape' },
      { kind: 'code', text: 'df.head()' },
      { kind: 'code', text: 'df.describe(include="all").T' },
      { kind: 'md', text: '## Valores faltantes' },
      { kind: 'code', text: 'df.isna().sum().sort_values(ascending=False)' },
      { kind: 'md', text: '## Distribución de las columnas numéricas' },
      { kind: 'code', text: 'df.select_dtypes("number").hist(figsize=(10, 6), bins=20)' },
    ],
    model: [
      { kind: 'md', text: '# Modelo simple\n\nAñade tu dataset con **Añadir datos** (queda como `data.csv`) y cambia `TARGET` por la columna que quieres predecir.' },
      { kind: 'code', text: 'import pandas as pd\nfrom sklearn.model_selection import train_test_split\n\ndf = pd.read_csv("data.csv").dropna()\nTARGET = df.columns[-1]  # cámbialo\nX = pd.get_dummies(df.drop(columns=[TARGET]))\ny = df[TARGET]\nX_train, X_test, y_train, y_test = train_test_split(X, y, test_size=0.2, random_state=0)\nTARGET' },
      { kind: 'code', text: 'from sklearn.ensemble import RandomForestClassifier, RandomForestRegressor\n\nis_class = y.dtype == object or y.nunique() <= 10\nmodel = (RandomForestClassifier if is_class else RandomForestRegressor)(n_estimators=100, random_state=0)\nmodel.fit(X_train, y_train)\nmodel.score(X_test, y_test)' },
      { kind: 'md', text: '`score` es la exactitud si el objetivo es una clase y R² si es numérico.' },
      { kind: 'code', text: 'pd.Series(model.feature_importances_, index=X.columns).sort_values(ascending=False).head(10)' },
    ],
    chart: [
      { kind: 'md', text: '# Gráfico\n\nUn gráfico que puedes modificar. Cambia los datos por los tuyos con **Añadir datos**.' },
      { kind: 'code', text: 'import numpy as np\nimport matplotlib.pyplot as plt\n\nx = np.linspace(0, 10, 200)\nplt.figure(figsize=(8, 4))\nplt.plot(x, np.sin(x), label="seno")\nplt.plot(x, np.cos(x), label="coseno")\nplt.legend()\nplt.title("Mi gráfico")\nplt.show()' },
    ],
  },
};

function lines(text: string): string[] {
  const parts = text.split('\n');
  return parts.map((p, i) => (i < parts.length - 1 ? `${p}\n` : p));
}

/** An nbformat 4 notebook on the Pyodide kernel. */
export function templateNotebook(id: TemplateId, lang: Language): Record<string, unknown> {
  const cells = id === 'blank' ? [] : COPY[lang][id];
  return {
    cells: cells.map((c) =>
      c.kind === 'md'
        ? { cell_type: 'markdown', metadata: {}, source: lines(c.text) }
        : { cell_type: 'code', execution_count: null, metadata: {}, outputs: [], source: lines(c.text) },
    ),
    metadata: {
      kernelspec: { name: 'python', display_name: 'Python (Pyodide)', language: 'python' },
      language_info: { name: 'python' },
    },
    nbformat: 4,
    nbformat_minor: 4,
  };
}
