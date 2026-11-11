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

from typing import TypedDict


class Effect(TypedDict):
    """What raising or lowering a parameter does."""

    increase: str
    decrease: str


def _e(increase: str, decrease: str) -> Effect:
    return {"increase": increase, "decrease": decrease}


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
    "bootstrap": _e(
        "Turning it on trains each tree on a random resample of the rows, which adds "
        "variety between trees and usually reduces overfitting.",
        "Turning it off trains every tree on all the rows, so trees are more alike and "
        "the model can overfit more.",
    ),
    "max_samples": _e(
        "Gives each tree a larger share of the rows, so each tree is stronger but trees "
        "are more alike and training is slower.",
        "Gives each tree a smaller share of the rows, which is faster and adds variety "
        "but each tree sees less data.",
    ),
    "criterion": _e(
        "This is a choice rather than a size: it selects how the model measures how good "
        "a split is. The default works well in most cases.",
        "Switching it rarely changes results much; try alternatives only if the default "
        "underperforms.",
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
    "penalty": _e(
        "This is a choice rather than a size: it selects how coefficients are penalised "
        "(l1 drops unhelpful columns, l2 shrinks them evenly, elasticnet mixes both).",
        "Choosing no penalty fits the data most tightly and can overfit.",
    ),
    "fit_intercept": _e(
        "On: the model learns a baseline value in addition to the column effects. "
        "Correct for most data.",
        "Off: the model is forced through zero, which is only right if your data is "
        "already centred.",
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
    "solver": _e(
        "This is a choice rather than a size: it selects the algorithm used to find the "
        "best fit. Some solvers are faster on big data, and some only support certain "
        "penalties.",
        "The default is a safe pick; change it mainly to fix a convergence warning or to "
        "use a penalty the default does not support.",
    ),
    "kernel": _e(
        "This is a choice rather than a size: it selects the shape of boundary the model "
        "can draw. linear is simple and fast; rbf and poly can capture curved "
        "patterns but are slower.",
        "Simpler kernels train faster and overfit less, but can miss curved relationships.",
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
    "weights": _e(
        "This is a choice rather than a size: uniform counts every neighbour equally, "
        "distance lets closer neighbours count more.",
        "uniform is simpler; distance usually helps when neighbours vary a lot in closeness.",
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
    "activation": _e(
        "This is a choice rather than a size: it selects the function each neuron "
        "applies. relu is the usual fast default.",
        "Changing it rarely matters much; try another only if training struggles.",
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
    "linkage": _e(
        "This is a choice rather than a size: it selects how the distance between two "
        "groups is measured when merging them (ward gives compact, even groups).",
        "Other options (single, complete, average) change cluster shapes; ward is the "
        "usual default.",
    ),
    "contamination": _e(
        "Expects more rows to be unusual, so more rows are flagged as anomalies.",
        "Expects fewer unusual rows, so only the most extreme ones are flagged.",
    ),
    # --- general ----------------------------------------------------------
    "class_weight": _e(
        "Setting it to balanced gives rare classes more importance, which helps find "
        "them but can raise false alarms.",
        "Leaving it empty treats every row equally, which favours the most common class.",
    ),
    "random_state": _e(
        "This is a seed rather than a size: any fixed number makes results repeatable "
        "between runs.",
        "Leaving it empty gives slightly different results each run.",
    ),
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
    (_NEURAL, "learning_rate"): _e(
        "This is a choice rather than a size: it selects how the step size changes "
        "during training (constant, invscaling or adaptive).",
        "constant is simplest; adaptive lowers the step automatically when learning stalls.",
    ),
    (_LINEAR, "learning_rate"): _e(
        "Where this is a schedule name, it selects how the step size changes during "
        "training; where it is a number, larger steps train faster but can overshoot.",
        "Smaller steps are more stable but need more iterations.",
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


def effect_for(name: str, family: str | None = None) -> Effect | None:
    """Return the increase/decrease note for ``name``, or ``None`` if not covered.

    Parameters
    ----------
    name : str
        The constructor argument name (e.g. ``"n_estimators"``).
    family : str, optional
        The model family from ``catalogue.model_family``; selects an override
        when the same name means something different there.
    """
    override = _FAMILY_OVERRIDES.get((family, name)) if family is not None else None
    found = override or _GENERIC.get(name)
    if found is None:
        return None
    return {"increase": found["increase"], "decrease": found["decrease"]}


def covered_names() -> frozenset[str]:
    """All parameter names with a generic note (for tests and tooling)."""
    return frozenset(_GENERIC)
