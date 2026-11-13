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

Any shape may also carry ``condition``: the situation in which the parameter
applies at all ("solver is sgd"), shown to users as "Only used when ...".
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
    "kernel": _choice_map(
        {
            "rbf": "Draws smooth curved boundaries. The usual default and a good first try.",
            "linear": "Draws straight boundaries. Fastest, and best when a line can separate the data.",
            "poly": "Draws polynomial curves; the degree setting controls how curved.",
            "sigmoid": "Draws S-shaped boundaries. Rarely the best choice.",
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
    "Moves the penalty toward L1, which sets unhelpful columns to exactly zero.",
    "Moves the penalty toward L2, which shrinks all coefficients but keeps every column.",
)

_EPS_SAFEGUARD = _note(
    "A tiny numerical safeguard against dividing by zero. Leave it at the default unless you "
    "get numerical errors."
)
_ADAM_EPS = _note(
    "A tiny number that keeps the adam solver numerically stable. Leave it at the default."
)


_MLP_SOLVER = _choice_map(
    {
        "lbfgs": "Reliable on small datasets; ignores batch_size and the learning-rate settings.",
        "adam": "Fast on large datasets and the usual default.",
        "sgd": "Plain stochastic gradient descent. Needs tuning; the learning-rate settings apply here.",
    }
)

_RIDGE_SOLVER = _choice_map(
    {
        "auto": "Picks a method for you based on the data. The usual choice.",
        "svd": "Most stable, copes with nearly duplicated columns; slower on big data.",
        "cholesky": "Fast exact solution for small and medium data.",
        "lsqr": "Fast iterative method; a good choice for big data.",
        "sparse_cg": "Iterative method for large data.",
        "sag": "Iterative; fast on large data when columns share a similar scale.",
        "saga": "Like sag; best on large data with similarly scaled columns.",
        "lbfgs": "Only works together with positive=True (non-negative coefficients); "
        "otherwise it raises an error.",
    }
)

_LR_SOLVER = _choice_map(
    {
        "lbfgs": "Reliable on small and medium data; supports l2 and no penalty. The default.",
        "liblinear": "Good for small data; supports l1 and l2. Its one-class-against-the-rest "
        "handling of multiclass problems is deprecated in recent scikit-learn versions.",
        "newton-cg": "Accurate on small and medium data; supports l2 and no penalty.",
        "newton-cholesky": "Fast when there are many more rows than columns; supports l2 and no "
        "penalty; memory grows quickly with many columns.",
        "sag": "Fast on large data; supports l2 and no penalty.",
        "saga": "Fast on large data and the only one that supports every penalty, including "
        "elasticnet.",
    }
)

_LDA_SOLVER = _choice_map(
    {
        "svd": "The default. Stable and good with many columns, but cannot use shrinkage.",
        "lsqr": "Fast; supports shrinkage.",
        "eigen": "Supports shrinkage; slower with many columns.",
    }
)

_KERNEL_RIDGE_KERNEL = _choice_map(
    {
        "linear": "The default. Straight-line relationships only (behaves like ridge regression).",
        "rbf": "Smooth curved fits; gamma controls how wiggly.",
        "poly": "Polynomial curves; degree controls how curved.",
        "sigmoid": "S-shaped fits. Rarely the best choice.",
        "laplacian": "Like rbf but with sharper peaks; copes better with abrupt changes.",
        "cosine": "Compares the direction of rows rather than their size.",
    }
)

_OCSVM_KERNEL = _choice_map(
    {
        "rbf": "The default. Wraps the normal data in a smooth, flexible shape.",
        "linear": "Separates normal data from the rest with a flat boundary; fast but only suits "
        "simple shapes.",
        "poly": "Wraps the normal data in a polynomial curve; degree controls how curved.",
        "sigmoid": "S-shaped boundary. Rarely the best choice.",
    }
)

_IFOREST_BOOTSTRAP = _toggle(
    "Each tree draws its max_samples rows with replacement, so the same row can appear more "
    "than once in a tree.",
    "Each tree draws its max_samples rows without replacement, so no row repeats within a tree.",
)

_SPECTRAL_GAMMA = _e(
    "Makes similarity fade quickly with distance, so only very close rows are linked: clusters "
    "become smaller and more local, real groups may be split, and isolated rows can end up as "
    "tiny clusters of their own.",
    "Lets similarity reach farther, so clusters become broader and different groups may merge.",
)

_SPECTRAL_DEGREE = _e(
    "Uses a more strongly curved similarity measure between rows, which reacts more sharply to "
    "small differences.",
    "Uses a gentler similarity measure, which treats nearby rows more alike.",
)


_SVR_KERNEL = _choice_map(
    {
        "linear": "Fits a straight-line (flat) relationship. Fastest.",
        "rbf": "Fits a smooth curve. The usual default and a good first try.",
        "poly": "Fits a polynomial curve; degree controls how curved.",
        "sigmoid": "Fits an S-shaped curve. Rarely the best choice.",
    }
)

_REG_GAMMA = _e(
    "Makes each training row influence only nearby points, so the fitted curve becomes wigglier "
    "and can overfit.",
    "Makes each training row influence a wide area, giving a smoother fitted curve that may "
    "underfit.",
)

_REG_DEGREE = _e(
    "Allows a more curved fit (poly kernel only), which can follow complex shapes but overfits "
    "and trains slower.",
    "Keeps the fit closer to a straight line: simpler and faster, but may underfit.",
)

_MAX_ITER_UNLIMITED = _e(
    "Allows more training rounds, which helps the solver finish but takes longer. -1 means no "
    "limit.",
    "Stops earlier: faster, but the fit may be incomplete (you may see a convergence warning). "
    "-1, the default, means no limit.",
)

_IFOREST_MAX_SAMPLES = _e(
    "Each isolation tree sees more rows, which uses more memory and time. Larger is not "
    "necessarily better: small subsamples (around 256) are usually enough for isolation trees.",
    "Each isolation tree sees fewer rows, which is faster and adds variety between trees; "
    "too few can make the scores noisy.",
)

_RIDGE_ITER = (
    "solver is sparse_cg, lsqr, sag, saga or lbfgs (svd and cholesky ignore it; auto usually "
    "picks cholesky)"
)

# (estimator class name, parameter) -> text finishing "Only used when ...".
_CONDITIONS: dict[tuple[str, str], str] = {
    ("GradientBoostingClassifier", "tol"): "n_iter_no_change is set (early stopping)",
    ("GradientBoostingRegressor", "tol"): "n_iter_no_change is set (early stopping)",
    ("KernelRidge", "gamma"): "kernel is rbf, poly, sigmoid, laplacian or chi2 (the default "
    "linear kernel ignores it)",
    ("KernelRidge", "degree"): "kernel is poly",
    ("SVC", "gamma"): "kernel is rbf, poly or sigmoid (the linear kernel ignores it)",
    ("SVR", "gamma"): "kernel is rbf, poly or sigmoid (the linear kernel ignores it)",
    ("OCSVM", "gamma"): "kernel is rbf, poly or sigmoid (the linear kernel ignores it)",
    ("SVC", "degree"): "kernel is poly",
    ("SVR", "degree"): "kernel is poly",
    ("OCSVM", "degree"): "kernel is poly",
    ("OrthogonalMatchingPursuit", "tol"): "tol is set (the default is None); it then overrides "
    "n_nonzero_coefs",
    ("ExtraTreesClassifier", "max_samples"): "bootstrap is on",
    ("ExtraTreesRegressor", "max_samples"): "bootstrap is on",
    ("RandomForestClassifier", "max_samples"): "bootstrap is on",
    ("RandomForestRegressor", "max_samples"): "bootstrap is on",
    ("MLPClassifier", "learning_rate"): "solver is sgd",
    ("MLPRegressor", "learning_rate"): "solver is sgd",
    ("MLPClassifier", "learning_rate_init"): "solver is sgd or adam",
    ("MLPRegressor", "learning_rate_init"): "solver is sgd or adam",
    ("MLPClassifier", "batch_size"): "solver is not lbfgs",
    ("MLPRegressor", "batch_size"): "solver is not lbfgs",
    ("MLPClassifier", "epsilon"): "solver is adam",
    ("MLPRegressor", "epsilon"): "solver is adam",
    ("LinearDiscriminantAnalysis", "tol"): "solver is svd",
    ("LogisticRegression", "l1_ratio"): "penalty is elasticnet",
    ("SGDClassifier", "l1_ratio"): "penalty is elasticnet",
    (
        "SGDClassifier",
        "epsilon",
    ): "loss is huber, epsilon_insensitive or squared_epsilon_insensitive",
    ("Ridge", "tol"): _RIDGE_ITER,
    ("RidgeClassifier", "tol"): _RIDGE_ITER,
    ("Ridge", "max_iter"): _RIDGE_ITER,
    ("RidgeClassifier", "max_iter"): _RIDGE_ITER,
    ("DBSCAN", "p"): "metric is minkowski (the default, euclidean, ignores it)",
    ("OPTICS", "eps"): "cluster_method is dbscan (the default, xi, ignores it)",
    ("SpectralClustering", "gamma"): "affinity is rbf, poly, sigmoid, laplacian or chi2 "
    "(ignored for nearest_neighbors)",
    ("SpectralClustering", "degree"): "affinity is poly",
    ("SpectralClustering", "n_neighbors"): "affinity is nearest_neighbors",
}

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
        "The error size the model ignores or treats gently, used only by the huber, "
        "epsilon_insensitive and squared_epsilon_insensitive losses. Has no effect with the "
        "default loss."
    ),
    ("LinearDiscriminantAnalysis", "tol"): _note(
        "Directions in the data that carry almost no information (below this threshold) are "
        "discarded; this removes near-zero dimensions, not individual columns. It is not a "
        "stopping rule; leave it at the default."
    ),
    ("QuadraticDiscriminantAnalysis", "tol"): _note(
        "Only controls when a warning is raised about nearly constant or duplicated (collinear) "
        "columns. It does not change the predictions; leave it at the default."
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
        "several columns at once.",
        "Each tree looks at fewer columns, which is faster and more varied.",
    ),
    ("BaseCdsDtForecaster", "degree"): _e(
        "Fits a more flexible, more curved trend before modelling, which can follow real bends "
        "but may chase noise. From degree 2 up, the trend can shoot off wildly when forecasting "
        "beyond the data.",
        "Fits a simpler, flatter trend, which is steadier but may miss real bends.",
    ),
    ("PolynomialTrendForecaster", "degree"): _e(
        "Fits a more flexible, more curved trend line, which can follow real bends but may "
        "chase noise. From degree 2 up, the trend can shoot off wildly when forecasting beyond "
        "the data.",
        "Fits a simpler, flatter trend line, which is steadier but may miss real bends.",
    ),
    ("SGDClassifier", "learning_rate"): _SGD_LEARNING_RATE,
    ("MLPClassifier", "solver"): _MLP_SOLVER,
    ("MLPRegressor", "solver"): _MLP_SOLVER,
    ("Ridge", "solver"): _RIDGE_SOLVER,
    ("RidgeClassifier", "solver"): _RIDGE_SOLVER,
    ("LogisticRegression", "solver"): _LR_SOLVER,
    ("LinearDiscriminantAnalysis", "solver"): _LDA_SOLVER,
    ("KernelRidge", "kernel"): _KERNEL_RIDGE_KERNEL,
    ("OCSVM", "kernel"): _OCSVM_KERNEL,
    ("IForest", "bootstrap"): _IFOREST_BOOTSTRAP,
    ("IForest", "max_samples"): _IFOREST_MAX_SAMPLES,
    ("SVR", "kernel"): _SVR_KERNEL,
    ("SVR", "gamma"): _REG_GAMMA,
    ("KernelRidge", "gamma"): _REG_GAMMA,
    ("SVR", "degree"): _REG_DEGREE,
    ("KernelRidge", "degree"): _REG_DEGREE,
    ("SVC", "max_iter"): _MAX_ITER_UNLIMITED,
    ("SVR", "max_iter"): _MAX_ITER_UNLIMITED,
    ("OCSVM", "max_iter"): _MAX_ITER_UNLIMITED,
    ("SpectralClustering", "gamma"): _SPECTRAL_GAMMA,
    ("SpectralClustering", "degree"): _SPECTRAL_DEGREE,
    ("LogisticRegression", "l1_ratio"): _LINEAR_L1,
    ("SGDClassifier", "l1_ratio"): _LINEAR_L1,
}


# --- deep-learning MLPs (``pycaret.deep``, optional extras) ---------------
# Their family is "Neural networks", whose family-level ``learning_rate`` note
# describes scikit-learn's step *schedule* (a pick-one). Here ``learning_rate``
# is the step size itself, so every note for these estimators is keyed by class.
_DEEP_MLP_CLASSES = (
    "TorchMLPClassifier",
    "TorchMLPRegressor",
    "KerasMLPClassifier",
    "KerasMLPRegressor",
)

_DEEP_MLP_NOTES: dict[str, Effect] = {
    "hidden_layers": _note(
        "The shape of the network: one number per hidden layer, in order, for example 64,32 "
        "is a layer of 64 units followed by one of 32. More or wider layers can learn more "
        "complex patterns but train slower and overfit more easily."
    ),
    "activation": _choice_map(
        {
            "relu": "Fast and works well in most cases. The usual default.",
            "tanh": "Smooth S-shaped output between -1 and 1.",
            "sigmoid": "Smooth S-shaped output between 0 and 1. Can make deep networks "
            "learn slowly.",
            "elu": "Like relu but smooth below zero, which can make training steadier.",
            "selu": "Keeps the signal well scaled through many layers on its own.",
        }
    ),
    "optimizer": _choice_map(
        {
            "adam": "Adapts the step for every weight. A strong default.",
            "adamw": "Adam with decoupled weight decay, which often generalises a little "
            "better. Uses a weight_decay of 0.01 unless you set one; at 0 it is the same as adam.",
            "sgd": "Plain gradient descent. Needs a carefully chosen learning rate.",
            "rmsprop": "Adapts the step from recent gradients. A solid alternative to adam.",
        }
    ),
    "learning_rate": _e(
        "Takes bigger steps when updating the weights: trains faster but can become unstable "
        "or miss the best fit.",
        "Takes smaller steps: steadier and often more accurate, but needs more epochs.",
    ),
    "dropout": _e(
        "Switches off more units at random while training, which fights overfitting; too high "
        "and the network cannot learn enough.",
        "Switches off fewer units, so the network fits the training data more closely and may "
        "overfit. At 0 nothing is switched off.",
    ),
    "weight_decay": _e(
        "Penalises large weights more, giving a smoother network that overfits less; too high "
        "underfits.",
        "Penalises less, so the network fits the training data more closely. At 0 there is no "
        "penalty. Left empty, adamw uses 0.01 and the other optimizers use 0.",
    ),
    "epochs": _e(
        "Allows more passes over the data, which helps the network finish learning but takes "
        "longer and can overfit when early stopping is off.",
        "Stops after fewer passes: faster, but the network may not have finished learning.",
    ),
    "early_stopping": _toggle(
        "Keeps part of the training rows aside and stops once the network stops improving on "
        "them, keeping the best version. Saves time and limits overfitting.",
        "Trains on every training row for the full number of epochs.",
    ),
    "early_stopping_patience": _e(
        "Waits longer for an improvement before stopping, which tolerates noisy progress but "
        "trains longer.",
        "Stops sooner once progress stalls: faster, but may stop before the best result.",
    ),
    "validation_fraction": _e(
        "Keeps more rows aside to judge when to stop, which makes stopping more reliable but "
        "leaves fewer rows to learn from.",
        "Keeps fewer rows aside: more rows to learn from, but the stopping signal is noisier.",
    ),
    "device": _note(
        "Where the network trains: cpu (the default), cuda for a GPU, or auto to use a GPU "
        "when one is available."
    ),
}

_CLASS_OVERRIDES.update(
    {(cls, name): note for cls in _DEEP_MLP_CLASSES for name, note in _DEEP_MLP_NOTES.items()}
)
_CONDITIONS.update(
    {
        (cls, name): "early_stopping is on"
        for cls in _DEEP_MLP_CLASSES
        for name in ("early_stopping_patience", "validation_fraction")
    }
)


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
    if found is None:
        return None
    result = copy.deepcopy(found)
    condition = _CONDITIONS.get((class_name, name)) if class_name is not None else None
    if condition:
        result["condition"] = condition
    return result


def is_specific_effect(name: str, family: str | None, class_name: str | None) -> bool:
    """True when the note comes from a class or family override, not the shared name map."""
    return (class_name, name) in _CLASS_OVERRIDES or (family, name) in _FAMILY_NON_NUMERIC


def covered_names() -> frozenset[str]:
    """All parameter names with any note, generic or estimator-specific."""
    return (
        frozenset(_GENERIC)
        | frozenset(_NON_NUMERIC)
        | {n for (_, n) in _CLASS_OVERRIDES}
        | {n for (_, n) in _FAMILY_NON_NUMERIC}
    )
