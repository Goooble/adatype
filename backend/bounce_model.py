"""MAP estimates for a profile intercept and nested physical-key offsets."""
from collections import defaultdict
from math import exp, expm1, floor, log, log1p


# Prior standard deviations in log-odds units. The shared negative slope
# guarantees that each probability boundary can be sent as a single threshold.
PROFILE_SD = 1.5
KEY_SD = 1.0
GAP_SLOPE = 4.0
GAP_OFFSET_MS = 10.0


def logistic_terms(samples, intercept):
    loss = gradient = curvature = 0.0
    for baseline, label in samples:
        logit = baseline + intercept
        tail = exp(-abs(logit))
        probability = (1.0 if logit >= 0 else tail) / (1.0 + tail)
        loss += max(logit, 0.0) - label * logit + log1p(tail)
        gradient += probability - label
        curvature += tail / (1.0 + tail) ** 2
    return loss, gradient, curvature


def fit_offsets(groups):
    """Joint Newton fit with centered Gaussian priors on profile and key effects."""
    profile_precision = 1 / PROFILE_SD**2
    key_precision = 1 / KEY_SD**2
    profile = 0.0
    offsets = dict.fromkeys(groups, 0.0)

    def objective(person, keys):
        prior = profile_precision * person**2 + key_precision * sum(value**2 for value in keys.values())
        return prior / 2 + sum(logistic_terms(rows, person + keys[key])[0] for key, rows in groups.items())

    for _ in range(50):
        terms = {key: logistic_terms(rows, profile + offsets[key]) for key, rows in groups.items()}
        gradient = profile_precision * profile
        information = profile_precision
        for key, (_, residual, curvature) in terms.items():
            # Eliminate each key step from the joint Newton equations.
            weight = curvature / (curvature + key_precision)
            gradient += (1 - weight) * residual - weight * key_precision * offsets[key]
            information += weight * key_precision
        step = -gradient / information
        key_steps = {
            key: -(residual + key_precision * offsets[key] + curvature * step) / (curvature + key_precision)
            for key, (_, residual, curvature) in terms.items()
        }
        if max(abs(step), *(abs(value) for value in key_steps.values())) < 1e-6:
            break
        before = objective(profile, offsets)
        scale = 1.0
        while scale >= 1 / 1024:
            candidate = profile + scale * step
            candidate_keys = {key: value + scale * key_steps[key] for key, value in offsets.items()}
            if objective(candidate, candidate_keys) <= before:
                profile, offsets = candidate, candidate_keys
                break
            scale /= 2
        else:
            break
    return profile, offsets


def fit_thresholds(observations, default_ms, cap_ms, intentional_cost):
    """Block at P(accidental) > cost / (cost + 1), rounded down to whole ms."""
    scale = default_ms + GAP_OFFSET_MS
    prior_log_odds = log(intentional_cost)
    groups = defaultdict(list)
    for row in observations:
        gap = row["repeat_interval_ms"]
        baseline = prior_log_odds - GAP_SLOPE * log((gap + GAP_OFFSET_MS) / scale)
        groups[row["key"]].append((baseline, row["label"] == "accidental"))
    if not groups:
        return default_ms, {}
    profile, offsets = fit_offsets(groups)

    def threshold(offset):
        shift = offset / GAP_SLOPE
        # Clamp in log space before exponentiating.
        shift = min(shift, log((cap_ms + GAP_OFFSET_MS) / scale))
        return max(0, floor(default_ms + scale * expm1(shift) + 1e-9))

    return threshold(profile), {key: threshold(profile + offset) for key, offset in offsets.items()}
