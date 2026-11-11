"""Plain-English notes on what hyperparameters do when they go up or down.

This is a knowledge base of *meanings*, keyed by parameter name (shared across
models), with optional per-family overrides where the same name means
something different (``alpha`` in a linear model vs. a neural network,
``gamma`` in boosted trees vs. an SVM kernel).

It deliberately does not list models or decide which parameters exist: that
still comes entirely from the engine registries. A parameter without an entry
here simply gets no effect note, and the UI shows only what/range for it.

The audience is people who do not know machine learning, so every sentence
leans on practical consequences (accuracy on new data, speed, memory) rather
than on theory.
"""

from __future__ import annotations

import copy
from typing import Any

Effect = dict[str, Any]
"""One of four shapes, selected by the ``kind`` key.

``numeric``  ``{increase, decrease}`` for a size-like number;
``choice``   ``{options: {value: meaning}}`` for a pick-one parameter;
``toggle``   ``{on, off}`` for a boolean;
``note``     ``{text}`` for anything that is neither bigger/smaller nor a pick.
"""


def _e(increase: str, decrease: str) -> Effect:
    return {"kind": "numeric", "increase": increase, "decrease": decrease}


def _choice_map(options: dict[str, str]) -> Effect:
    return {"kind": "choice", "options": dict(options)}


def _toggle(on: str, off: str) -> Effect:
    return {"kind": "toggle", "on": on, "off": off}


def _note(text: str) -> Effect:
    return {"kind": "note", "text": text}


# Family labels match ``pycaret.api.catalogue.model_family``.
_TREES = "Trees & ensembles"
_LINEAR = "Linear models"
_SVM = "Support vector machines"
_NAIVE_BAYES = "Naive Bayes"
_NEURAL = "Neural networks"
_CLUSTERING = "Clustering"
_ANOMALY = "Anomaly detection"

_GENERIC: dict[str, Effect] = {
    # --- trees & ensembles ------------------------------------------------
    "n_estimators": _e(
        "Uses more trees, which usually makes predictions more stable and slightly more "
        "accurate, but training and predicting get slower and the model takes more memory. "
        "Gains flatten out after a while.",
        "Uses fewer trees, so it trains and predicts faster, but results are noisier and "
        "can be less accurate.",
    ),
    "max_depth": _e(
        "Lets each tree ask more questions, so it can capture finer patterns. Too high and "
        "the model memorises the training data (overfitting) and gets slower.",
        "Keeps each tree simple, which is faster and generalises better, but too low "
        "misses real patterns (underfitting).",
    ),
    "min_samples_split": _e(
        "Requires more rows before a branch may split, giving simpler, smoother models "
        "that overfit less. Too high and it underfits.",
        "Allows splitting small groups of rows, which fits the training data more tightly "
        "and risks overfitting.",
    ),
    "min_samples_leaf": _e(
        "Forces every final group to contain more rows, which smooths predictions and "
        "reduces overfitting. Too high and it underfits.",
        "Lets the model isolate very small groups of rows, which can memorise noise (overfitting).",
    ),
    "max_features": _e(
        "Lets each split look at more columns, so trees are individually stronger but more "
        "alike, and training is slower.",
        "Shows each split only a few columns, which makes trees more varied and training "
        "faster; too few can hide useful columns.",
    ),
    "max_leaf_nodes": _e(
        "Allows more final groups per tree, so it can fit finer detail but may overfit "
        "and trains slower.",
        "Caps the number of final groups, which keeps the model simple and fast but may underfit.",
    ),
    "min_impurity_decrease": _e(
        "Only splits when it clearly improves the fit, giving smaller trees that overfit "
        "less. Too high and almost nothing splits.",
        "Accepts splits that barely help, producing bigger trees that fit the training "
        "data more closely and may overfit.",
    ),
    "ccp_alpha": _e(
        "Prunes the trained tree harder, removing branches that add little. The model "
        "becomes simpler and overfits less, but too much underfits.",
        "Prunes less. At 0 the tree keeps every branch, which fits training data best but "
        "can overfit.",
    ),
    "max_samples": _e(
        "Gives each tree a larger share of the rows, so each tree is stronger but trees "
        "are more alike and training is slower.",
        "Gives each tree a smaller share of the rows, which is faster and adds variety "
        "but each tree sees less data.",
    ),
    "subsample": _e(
        "Trains each step on a larger share of the rows. More stable, but slower and more "
        "prone to overfitting.",
        "Trains each step on a smaller random share of the rows, which is faster and "
        "often reduces overfitting; too low adds noise.",
    ),
    "colsample_bytree": _e(
        "Lets each tree use more of the columns, so each tree is stronger but the model "
        "may overfit and trains slower.",
        "Lets each tree see only some columns, which adds variety, trains faster and "
        "often reduces overfitting.",
    ),
    "num_leaves": _e(
        "Allows more complex trees that fit finer detail, but raises the risk of "
        "overfitting and slows training.",
        "Keeps trees small and simple: faster and less overfitting, but may underfit.",
    ),
    "min_child_samples": _e(
        "Requires more rows in every final group, which smooths the model and reduces "
        "overfitting. Too high and it underfits.",
        "Allows tiny groups of rows, which can memorise noise (overfitting).",
    ),
    "min_child_weight": _e(
        "Requires more evidence before a group is created, so the model is more cautious "
        "and overfits less. Too high and it underfits.",
        "Allows groups backed by very little data, which fits more tightly and risks overfitting.",
    ),
    "reg_alpha": _e(
        "Penalises complexity harder (L1), pushing weak branches toward zero. This "
        "simplifies the model and reduces overfitting; too high underfits.",
        "Penalises complexity less, so the model fits the training data more closely.",
    ),
    "reg_lambda": _e(
        "Penalises large leaf values more strongly (L2), which smooths the model and "
        "reduces overfitting; too high underfits.",
        "Penalises less, so the model fits the training data more tightly and may overfit.",
    ),
    "learning_rate": _e(
        "Each new step corrects more of the previous mistakes, so training converges "
        "faster but can overshoot and overfit.",
        "Takes smaller, more careful steps: usually better results but needs more trees "
        "(n_estimators) and more training time.",
    ),
    # --- linear / SVM -----------------------------------------------------
    "C": _e(
        "Trusts the training data more and fits it tightly. Good if the model is too "
        "simple, but it can overfit noise.",
        "Applies stronger regularisation (a simpler, smoother model). Helps against "
        "overfitting, but too low underfits.",
    ),
    "alpha": _e(
        "Penalises large coefficients more, giving a simpler, more stable model that "
        "overfits less; too high underfits.",
        "Penalises less, so the model fits the training data more closely and may "
        "overfit. At 0 there is no penalty.",
    ),
    "l1_ratio": _e(
        "Moves the penalty toward L1, which sets unhelpful columns to exactly zero "
        "(automatic column selection).",
        "Moves the penalty toward L2, which shrinks all coefficients smoothly but keeps "
        "every column.",
    ),
    "tol": _e(
        "Stops training sooner once improvements get small: faster, but the fit may be "
        "slightly less precise.",
        "Keeps training until improvements are tiny: more precise but slower.",
    ),
    "max_iter": _e(
        "Allows more training rounds, which helps the model finish converging but takes longer.",
        "Stops training earlier: faster, but the model may not have converged yet "
        "(you may see a convergence warning).",
    ),
    "degree": _e(
        "Allows a more curved boundary (poly kernel only), which can fit complex shapes "
        "but overfits and trains slower.",
        "Keeps the boundary closer to a straight line: simpler and faster, but may underfit.",
    ),
    "epsilon": _e(
        "Ignores prediction errors up to a larger margin, giving a simpler model that "
        "is less sensitive to noise but less precise.",
        "Tolerates smaller errors, so the model follows the data more closely and may "
        "overfit noise.",
    ),
    "gamma": _e(
        "Makes each training row influence only its close neighbours, so the boundary "
        "becomes wigglier and can overfit.",
        "Makes each training row influence a wide area, giving a smoother boundary that "
        "may underfit.",
    ),
    # --- neighbours -------------------------------------------------------
    "n_neighbors": _e(
        "Averages over more nearby rows, giving smoother, more stable predictions; too "
        "high blurs real patterns (underfitting).",
        "Looks at fewer nearby rows, so predictions follow local detail closely but are "
        "noisy and can overfit.",
    ),
    "p": _e(
        "Uses a distance that penalises big gaps in a single column more (2 is the usual "
        "straight-line distance).",
        "At 1 distance is the sum of gaps per column (Manhattan), which is less affected "
        "by one extreme column.",
    ),
    "leaf_size": _e(
        "Uses larger search groups: builds the lookup structure faster but each lookup "
        "is slower. Results do not change.",
        "Uses smaller search groups: faster lookups but more memory and slower to build. "
        "Results do not change.",
    ),
    # --- naive bayes ------------------------------------------------------
    "var_smoothing": _e(
        "Adds more safety margin to each column's spread, which makes the model more "
        "tolerant of unusual values but less sharp.",
        "Trusts the observed spread more, which is sharper but fragile when a column "
        "barely varies.",
    ),
    # --- neural networks --------------------------------------------------
    "hidden_layer_sizes": _e(
        "Adds neurons or layers: the network can learn more complex patterns but "
        "trains slower and can overfit.",
        "Uses a smaller network: faster and less prone to overfitting, but may "
        "underfit complex patterns.",
    ),
    "learning_rate_init": _e(
        "Takes bigger learning steps: trains faster but can become unstable or miss the best fit.",
        "Takes smaller steps: more stable and often more accurate, but needs more iterations.",
    ),
    "batch_size": _e(
        "Learns from more rows per step, giving steadier updates and faster passes over "
        "the data, with more memory use.",
        "Learns from fewer rows per step: noisier updates (which can help generalise) "
        "but slower overall.",
    ),
    # --- clustering / anomaly --------------------------------------------
    "n_clusters": _e(
        "Splits the data into more, smaller groups. Too many splits real groups apart.",
        "Produces fewer, broader groups. Too few merges different groups together.",
    ),
    "eps": _e(
        "Treats rows farther apart as neighbours, so clusters grow and merge; too high "
        "gives one giant cluster.",
        "Requires rows to be very close, giving more small clusters and more rows "
        "labelled as noise.",
    ),
    "min_samples": _e(
        "Requires more rows to form a cluster, so only dense areas count and more rows "
        "are labelled as noise.",
        "Allows tiny clusters, so fewer rows are labelled as noise, but small random "
        "clumps may become clusters.",
    ),
    "contamination": _e(
        "Expects more rows to be unusual, so more rows are flagged as anomalies.",
        "Expects fewer unusual rows, so only the most extreme ones are flagged.",
    ),
    # --- general ----------------------------------------------------------
}

# (family, name) -> effect, for names whose meaning depends on the algorithm.
_FAMILY_OVERRIDES: dict[tuple[str, str], Effect] = {
    (_NEURAL, "alpha"): _e(
        "Penalises large weights more (L2), so the network is smoother and overfits "
        "less; too high underfits.",
        "Penalises less, so the network fits the training data more closely and may overfit.",
    ),
    (_NAIVE_BAYES, "alpha"): _e(
        "Adds more smoothing, so values never seen in training are not treated as "
        "impossible; too high blurs real differences.",
        "Smooths less, so the model relies more on exact counts and can be thrown off "
        "by unseen values.",
    ),
    (_TREES, "gamma"): _e(
        "Requires a bigger improvement before a branch may split, giving smaller, more "
        "cautious trees that overfit less.",
        "Allows splits that barely improve the fit, giving bigger trees that may overfit.",
    ),
    (_SVM, "gamma"): _e(
        "Makes each training row influence only its close neighbours, so the boundary "
        "becomes wigglier and can overfit.",
        "Makes each training row influence a wide area, giving a smoother boundary that "
        "may underfit.",
    ),
    (_NEURAL, "tol"): _e(
        "Stops training sooner once the score stops improving by this much: faster, "
        "but possibly less fitted.",
        "Keeps training through tiny improvements: more precise but slower.",
    ),
    (_NEURAL, "max_iter"): _e(
        "Allows more passes over the data, which helps the network finish learning "
        "but takes longer.",
        "Stops earlier: faster, but the network may not have finished learning.",
    ),
    (_CLUSTERING, "tol"): _e(
        "Stops once the group centres barely move: faster, but a little less exact.",
        "Keeps refining the group centres: more exact but slower.",
    ),
    (_ANOMALY, "n_neighbors"): _e(
        "Compares each row with more neighbours, which makes the anomaly score more "
        "stable but can hide small local oddities.",
        "Compares each row with only a few neighbours: more sensitive to local "
        "oddities but noisier.",
    ),
    (_CLUSTERING, "n_neighbors"): _e(
        "Considers more neighbours when linking rows, giving smoother, broader clusters.",
        "Considers fewer neighbours, so clusters follow local detail more closely.",
    ),
}


# Pick-one, on/off and "just a note" parameters: no bigger/smaller story.
_NON_NUMERIC: dict[str, Effect] = {
    "criterion": _choice_map(
        {
            "gini": "Measures how mixed the classes in a group are. Fast and the usual default.",
            "entropy": "Measures how unpredictable a group is. Gives very similar trees to gini.",
            "log_loss": "Same idea as entropy, expressed as probability error. Rarely changes results.",
            "squared_error": "Splits to minimise the average squared miss. The standard choice for numbers.",
            "absolute_error": "Splits to minimise the average miss, so a few extreme values matter "
            "less. Slower to train.",
            "friedman_mse": "Squared error with a correction that often helps boosting.",
            "poisson": "Suited to counts (0, 1, 2, ...); targets must not be negative.",
        }
    ),
    "penalty": _choice_map(
        {
            "l2": "Shrinks all coefficients smoothly. The usual default.",
            "l1": "Pushes unhelpful columns to exactly zero, which acts as automatic column selection.",
            "elasticnet": "Mixes l1 and l2; the l1_ratio setting controls the mix.",
            "None": "No penalty: fits the training data most tightly and can overfit.",
        }
    ),
    "solver": _choice_map(
        {
            "auto": "Lets the library pick a suitable method.",
            "lbfgs": "Reliable on small and medium data. A good default.",
            "adam": "Fast on large data; the usual default for neural networks.",
            "sgd": "Learns in small random steps. Needs tuning but scales to large data.",
            "liblinear": "Good for small data and l1 penalties; handles one class against the rest.",
            "newton-cg": "Accurate on small and medium data; supports l2 only.",
            "newton-cholesky": "Fast when there are many more rows than columns.",
            "sag": "Fast on large data; works best when columns are on similar scales.",
            "saga": "Like sag but also supports l1 and elasticnet penalties.",
            "svd": "Numerically stable; does not support shrinkage.",
            "lsqr": "Fast; works with shrinkage.",
            "eigen": "Works with shrinkage; slower when there are many columns.",
            "cholesky": "Exact method, fast on small and medium data.",
            "sparse_cg": "Iterative method for large data.",
        }
    ),
    "kernel": _choice_map(
        {
            "rbf": "Draws smooth curved boundaries. The usual default and a good first try.",
            "linear": "Draws straight boundaries. Fastest, and best when a line can separate the data.",
            "poly": "Draws polynomial curves; the degree setting controls how curved.",
            "sigmoid": "Draws S-shaped boundaries. Rarely the best choice.",
            "precomputed": "Expects you to supply a similarity table instead of raw columns.",
        }
    ),
    "weights": _choice_map(
        {
            "uniform": "Every neighbour counts equally.",
            "distance": "Closer neighbours count more than farther ones.",
        }
    ),
    "activation": _choice_map(
        {
            "relu": "Fast and works well in most cases. The usual default.",
            "tanh": "Smooth S-shaped output between -1 and 1.",
            "logistic": "Smooth S-shaped output between 0 and 1.",
            "identity": "No bending: makes the network behave like a linear model.",
        }
    ),
    "linkage": _choice_map(
        {
            "ward": "Merges the groups that increase spread the least. Gives compact, even groups.",
            "complete": "Judges groups by their two farthest members. Gives compact groups.",
            "average": "Judges groups by their average distance. A balanced middle ground.",
            "single": "Judges groups by their two closest members. Can chain groups into strands.",
        }
    ),
    "class_weight": _choice_map(
        {
            "balanced": "Gives rare classes more importance, which helps find them but can raise "
            "false alarms.",
            "balanced_subsample": "Like balanced, recomputed for each tree's resample.",
            "None": "Every row counts equally, which favours the most common class.",
        }
    ),
    "fit_intercept": _toggle(
        "The model learns a baseline value in addition to the column effects. Correct for most data.",
        "The model is forced through zero, which is only right if your data is already centred.",
    ),
    "bootstrap": _toggle(
        "Each tree trains on a random resample of the rows, which adds variety between trees and "
        "usually reduces overfitting.",
        "Every tree trains on all the rows, so trees are more alike and the model can overfit more.",
    ),
    "random_state": _note(
        "A seed for the random choices the model makes. Fix it to a number for reproducible "
        "results; leave it empty to get slightly different results each run."
    ),
}

# Same name, different meaning for these model families.
_FAMILY_NON_NUMERIC: dict[tuple[str, str], Effect] = {
    (_NEURAL, "learning_rate"): _choice_map(
        {
            "constant": "Keeps the learning step fixed. Simplest.",
            "invscaling": "Shrinks the step steadily as training goes on.",
            "adaptive": "Keeps the step until learning stalls, then lowers it.",
        }
    ),
}

_SGD_LEARNING_RATE = _choice_map(
    {
        "optimal": "Picks the step size automatically from the regularisation. The usual default.",
        "constant": "Keeps the learning step fixed (uses eta0).",
        "invscaling": "Shrinks the step steadily as training goes on.",
        "adaptive": "Keeps the step until learning stalls, then lowers it.",
    }
)

_LINEAR_L1 = _e(
    "Moves the penalty toward L1, which sets unhelpful columns to exactly zero. "
    "Only used with the elasticnet penalty.",
    "Moves the penalty toward L2, which shrinks all coefficients but keeps every column. "
    "Only used with the elasticnet penalty.",
)

_EPS_SAFEGUARD = _note(
    "A tiny numerical safeguard against dividing by zero. Leave it at the default unless you "
    "get numerical errors."
)
_ADAM_EPS = _note(
    "A tiny number that keeps the adam solver numerically stable. Leave it at the default."
)

# (estimator class name, parameter) -> note, or None to show no note at all.
# These cover estimators whose parameter of that name means something other
# than the generic note; resolved with the real class_def in the catalogue.
_CLASS_OVERRIDES: dict[tuple[str, str], Effect | None] = {
    ("PassiveAggressiveRegressor", "C"): _e(
        "Allows bigger corrections after each mistake, so it adapts faster but chases noise.",
        "Caps how big each correction can be, so it adapts slowly but stays steadier.",
    ),
    ("AutoARIMA", "alpha"): None,
    ("GradientBoostingRegressor", "alpha"): None,
    ("GradientBoostingClassifier", "alpha"): None,
    ("CBLOFForceToDouble", "alpha"): None,
    ("SOD", "alpha"): None,
    ("HBOS", "alpha"): None,
    ("HBOS", "tol"): None,
    ("SOS", "eps"): None,
    ("Lars", "eps"): _EPS_SAFEGUARD,
    ("LassoLars", "eps"): _EPS_SAFEGUARD,
    ("HuberRegressor", "epsilon"): _e(
        "Treats more rows as ordinary, so it is less robust to outliers (closer to plain "
        "linear regression).",
        "Treats more rows as outliers, so it is more robust to extreme values but may "
        "ignore real signal.",
    ),
    ("MLPClassifier", "epsilon"): _ADAM_EPS,
    ("MLPRegressor", "epsilon"): _ADAM_EPS,
    ("SGDClassifier", "epsilon"): _note(
        "The error size the model ignores or treats gently, used only by the huber and "
        "epsilon_insensitive losses. Has no effect with the default loss."
    ),
    ("LinearDiscriminantAnalysis", "tol"): _note(
        "Columns that carry almost no information (below this threshold) are dropped from the "
        "calculation. This is not a stopping rule; leave it at the default."
    ),
    ("QuadraticDiscriminantAnalysis", "tol"): _note(
        "Columns that carry almost no information (below this threshold) are treated as "
        "constant. This is not a stopping rule; leave it at the default."
    ),
    ("LinearRegression", "tol"): None,
    ("PCA", "tol"): None,
    ("OrthogonalMatchingPursuit", "tol"): _e(
        "Stops adding columns sooner, so the model uses fewer columns and is simpler but fits "
        "less tightly.",
        "Keeps adding columns until the leftover error is tiny, so the model fits more tightly "
        "and may overfit.",
    ),
    ("RANSACRegressor", "min_samples"): _e(
        "Fits each trial line on more randomly chosen rows, which is steadier but more likely "
        "to include an outlier in the sample.",
        "Fits each trial line on fewer rows, which is faster and more likely to find an "
        "outlier-free sample, but each trial line is noisier.",
    ),
    ("GaussianProcessClassifier", "kernel"): None,
    ("IForest", "max_features"): _e(
        "Each tree looks at more of the columns, which can find anomalies that depend on "
        "several columns but is slower.",
        "Each tree looks at fewer columns, which is faster and more varied.",
    ),
    ("BaseCdsDtForecaster", "degree"): _e(
        "Fits a more flexible, more curved trend before modelling, which can follow real bends "
        "but may chase noise.",
        "Fits a simpler, flatter trend, which is steadier but may miss real bends.",
    ),
    ("PolynomialTrendForecaster", "degree"): _e(
        "Fits a more flexible, more curved trend line, which can follow real bends but may "
        "chase noise.",
        "Fits a simpler, flatter trend line, which is steadier but may miss real bends.",
    ),
    ("SGDClassifier", "learning_rate"): _SGD_LEARNING_RATE,
    ("LogisticRegression", "l1_ratio"): _LINEAR_L1,
    ("SGDClassifier", "l1_ratio"): _LINEAR_L1,
}


def effect_for(
    name: str, family: str | None = None, class_name: str | None = None
) -> Effect | None:
    """Return the note for ``name``, or ``None`` if there is none that is safe to show.

    Resolution order: estimator-class override (which may be an explicit
    "no note"), family override, then the name-keyed note.

    Parameters
    ----------
    name : str
        The constructor argument name (e.g. ``"n_estimators"``).
    family : str, optional
        The model family from ``catalogue.model_family``.
    class_name : str, optional
        The estimator class name, for names that mean something else there.
    """
    if class_name is not None and (class_name, name) in _CLASS_OVERRIDES:
        found = _CLASS_OVERRIDES[(class_name, name)]
    elif family is not None and (family, name) in _FAMILY_NON_NUMERIC:
        found = _FAMILY_NON_NUMERIC[(family, name)]
    elif family is not None and (family, name) in _FAMILY_OVERRIDES:
        found = _FAMILY_OVERRIDES[(family, name)]
    else:
        found = _NON_NUMERIC.get(name) or _GENERIC.get(name)
    return None if found is None else copy.deepcopy(found)


def covered_names() -> frozenset[str]:
    """All parameter names with a generic note (for tests and tooling)."""
    return frozenset(_GENERIC) | frozenset(_NON_NUMERIC)
