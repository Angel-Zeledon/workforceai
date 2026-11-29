/**
 * Plain names for the steps of a fitted pipeline. The tree carries internal
 * ids ("_auto_impute_in"), sklearn class names and module paths; people see
 * words. The technical class name stays available in the step's details.
 */
type T = (key: string, options?: Record<string, unknown>) => string;

/** Internal step ids (named by the engine, not by the user). */
const BY_NAME: Record<string, string> = {
  _auto_impute_in: 'inputCheck',
  _auto_impute_out: 'fillLeftGaps',
  bool_to_int: 'boolToInt',
  auto_prepare: 'autoPrepare',
  _auto_scale: 'autoScale',
  _auto_non_negative: 'nonNegative',
};

/** Class names (without a leading underscore or a trailing "Transformer"). */
const BY_CLASS = new Set([
  'AutoImputer',
  'BoolToInt',
  'AutoFeaturePrep',
  'AutoScaler',
  'NonNegativeShift',
  'SimpleImputer',
  'KNNImputer',
  'IterativeImputer',
  'StandardScaler',
  'MinMaxScaler',
  'RobustScaler',
  'MaxAbsScaler',
  'Normalizer',
  'QuantileTransformer',
  'PowerTransformer',
  'Log1p',
  'OneHotEncoder',
  'OrdinalEncoder',
  'LabelEncoder',
  'FrequencyEncoder',
  'TargetEncoder',
  'TargetEncoding',
  'BinaryEncoding',
  'DateExtraction',
  'CyclicalEncoding',
  'Winsorization',
  'OutlierTreatment',
  'RenameColumns',
  'ChangeDtype',
  'TfidfVectorizer',
  'CountVectorizer',
  'TruncatedSVD',
  'PCA',
  'VarianceThreshold',
  'CorrelationRemoval',
  'ImportanceSelector',
  'ColumnTransformer',
  'FeatureUnion',
  'Pipeline',
]);

/** "LogisticRegression" -> "Logistic Regression". */
export function humanizeClass(cls: string): string {
  return cls
    .replace(/^_+/, '')
    .replace(/([a-z0-9])([A-Z])/g, '$1 $2')
    .replace(/([A-Z]+)([A-Z][a-z])/g, '$1 $2')
    .trim();
}

function classKey(cls: string): string {
  return cls.replace(/^_+/, '').replace(/Transformer$/, '');
}

/** The step in plain words: a known phrase, else the class name spaced out. */
export function plainStepName(node: { name: string; class: string }, t: T): string {
  const byName = BY_NAME[node.name];
  if (byName) return t(`diagram.plain.${byName}`);
  const key = classKey(node.class);
  if (BY_CLASS.has(key)) return t(`diagram.plain.${key}`);
  const bare = node.class.replace(/^_+/, '');
  if (BY_CLASS.has(bare)) return t(`diagram.plain.${bare}`);
  return humanizeClass(node.class);
}
