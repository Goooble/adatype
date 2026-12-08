"""Adapt the source-backed motor-v2 generator to live practice submissions."""
from dataclasses import dataclass, field
from json import JSONDecodeError
from pathlib import Path
from random import Random
from uuid import NAMESPACE_URL, uuid5

from motor_v2 import DEFAULT_OUT, ONLINE, ONLINE_SHA, ROOT, SIDE_CARS, VERSION, digest, read_json, seed_for
from motor_v2_sim import generate, settings as scenario_settings, verify

DEFAULT_FIT = DEFAULT_OUT / "fit.json"
REFERENCE_LOCK = ROOT / "analysis/AdaType-motor-v2-results/freeze.json"
GENERATOR = "research/motor_v2_sim.py"
SCENARIOS = ("typical", "bounce_fast", "os_repeat")
# Live typing surface and Attempt limits.
TEXT_LIMIT = 240
EVENT_LIMIT = 4000


@dataclass(frozen=True)
class SimulatedProfile:
    id: str
    cohort: str
    donor: dict = field(repr=False)
    config: dict = field(repr=False, default_factory=dict)


def verified_inputs(fit_path):
    fit_path = Path(fit_path)
    audit_path = fit_path.with_name("audit.json")
    lock_path = fit_path.with_name("freeze.json")
    if not lock_path.exists():
        lock_path = REFERENCE_LOCK
    try:
        lock = read_json(lock_path)
        audit = read_json(audit_path)
        hashes = {"fit.json": digest(fit_path), "audit.json": digest(audit_path)}
        generator_hash = digest(ROOT / GENERATOR)
        source_hashes = audit["sources"]
        sidecars = {expected for _, expected in SIDE_CARS.values()}
        matches = (
            lock["version"] == audit["version"] == VERSION
            and all(lock["inputs"][name] == hash_value for name, hash_value in hashes.items())
            and source_hashes[ONLINE] == ONLINE_SHA
            and sidecars.issubset(source_hashes.values())
            and audit["online_records_sha256"] == lock["inputs"]["online.jsonl"]
            and lock["sources"][GENERATOR] == generator_hash
        )
        config = scenario_settings(lock["config"])
    except FileNotFoundError as error:
        raise ValueError("Prepare motor-v2 audit and fit inputs before running live simulation") from error
    except (KeyError, AttributeError, TypeError, JSONDecodeError) as error:
        raise ValueError(f"Malformed motor-v2 provenance in {lock_path.name} or {audit_path.name}") from error
    if not matches:
        raise ValueError("The motor-v2 fit, audit, or generator differs from the recorded source-backed inputs")
    return {
        "fit_sha256": hashes["fit.json"],
        "audit_sha256": hashes["audit.json"],
        "generator_sha256": generator_hash,
        "online_english_sha256": ONLINE_SHA,
        "source": "https://osf.io/ean63/",
        "motor_v2_version": VERSION,
        "device_stress_config": config,
    }


def source_metadata(fit_path=DEFAULT_FIT):
    """Report the verified aggregate input identity and frozen scenario settings."""
    return verified_inputs(fit_path)


def load_profiles(count, seed, fit_path=DEFAULT_FIT, *, cohort="parkinsons"):
    """Select distinct empirical donors and expose synthetic evaluation IDs."""
    if count < 0:
        raise ValueError("Profile count must be nonnegative")
    if not count:
        return []
    metadata = verified_inputs(fit_path)
    bank = read_json(Path(fit_path))
    pooled = bank["pooled_by_cohort"].get(cohort)
    if not pooled or not pooled.get("same_key") or pooled.get("rate") is None:
        raise ValueError(f"No source-backed timing and error pool for cohort {cohort!r}")
    donors = [row for _, row in sorted(bank["donors"].items()) if row.get("cohort") == cohort and row.get("blocks")]
    if count > len(donors):
        raise ValueError(f"Requested {count} {cohort} profiles, but the fitted bank has {len(donors)} distinct donors")
    sampled = Random(seed_for(seed, cohort)).sample(donors, count)
    return [SimulatedProfile(
        id=str(uuid5(NAMESPACE_URL, f"adatype:live-practice:{seed}:{cohort}:{number}")),
        cohort=cohort, donor=donor | {"pooled": pooled}, config=metadata["device_stress_config"],
    ) for number, donor in enumerate(sampled)]


def simulate_attempt(profile, target, seed, *, scenario="typical", browser=None, bounce_settings=None,
                     suppress_repeats=False):
    """Supply the fields sent by the practice screen, excluding issuance and attempt IDs.

    Keep replay truth outside the API. Browser assistance, when enabled, runs
    the same TypeScript filter used by the live typing screen.
    """
    if scenario not in SCENARIOS:
        raise ValueError(f"Unknown live practice scenario: {scenario}")
    if not target or len(target) > TEXT_LIMIT:
        raise ValueError(f"Live practice needs a prompt of 1–{TEXT_LIMIT} characters")
    settings = bounce_settings or {}
    bounce_enabled = settings.get("enabled", False)
    if bounce_enabled and browser is None:
        raise ValueError("Enabled Bounce Keys requires an active BrowserBounce harness")

    generated = generate(target, profile.donor, seed, scenario, profile.config)
    verify(generated)
    origin = generated["events"][0]["ms"] if generated["events"] else 0
    events = [{"kind": event["kind"], "key": event["key"], "code": event["code"],
               "repeat": event["repeat"], "ms": event["ms"] - origin} for event in generated["events"]]
    threshold = settings.get("personal_ms")
    if threshold is None:
        threshold = settings.get("default_ms", 0)
    keys = settings.get("keys", {})
    blocked = set()
    if bounce_enabled:
        blocked, = browser.run(events, [{"threshold": threshold, "keys": keys}])

    physical, legacy = [], []
    shown = ""
    first_input = None
    blocked_keys = set()
    repairs = 0
    assisted = False
    for index, event in enumerate(events):
        kind, key, code = event["kind"], event["key"], event["code"]
        stamp, repeat = event["ms"], event["repeat"]
        stroke = {"kind": kind, "key": key, "code": code, "ms": stamp}
        if kind == "up":
            physical.append(stroke)
            if code in blocked_keys:
                blocked_keys.remove(code)
            elif first_input is not None:
                legacy.append({"kind": kind, "key": key, "ms": stamp - first_input})
            continue

        printable = len(key) == 1
        held = suppress_repeats and repeat and printable and key.isascii() and key.isalpha()
        bounced = index in blocked
        if not repeat and not printable and key != "Shift":
            blocked_keys.clear()
            physical.append({"kind": "boundary", "key": "key-context", "ms": stamp})
        stroke |= {"eligible": printable, "at_end": True, "repeat": repeat,
                   "decision": "bounce" if bounced else "held" if held else "accepted"}
        if printable and not repeat:
            stroke["threshold_ms"] = keys.get(code, threshold) if bounce_enabled else 0
        physical.append(stroke)
        assisted |= bounced or held
        if bounced:
            blocked_keys.add(code)
            continue

        starts = first_input is None and printable and not held and len(shown) < TEXT_LIMIT
        if starts:
            first_input = stamp
        if first_input is not None and code not in blocked_keys:
            legacy.append({"kind": kind, "key": key, "ms": stamp - first_input, "repeat": repeat})

        if key == "Backspace" and shown:
            start, removed, inserted, edit_kind = len(shown) - 1, shown[-1], "", "deleteContentBackward"
            repairs += 1
        elif printable and not held and len(shown) < TEXT_LIMIT:
            start, removed, inserted, edit_kind = len(shown), "", key, "insertText"
        else:
            continue
        shown = shown[:start] + inserted
        physical.append({"kind": "edit", "key": edit_kind, "ms": stamp,
                         "edit": {"start": start, "removed": removed, "inserted": inserted, "after": shown}})
        legacy.append({"kind": "edit", "key": edit_kind, "ms": stamp - first_input})

    finish = physical[-1]["ms"] if physical else 0
    text = shown.strip()
    return {
        "raw": text,
        "final": text,
        "elapsed_ms": max(1, round(finish - (first_input or 0))),
        "manual_corrections": repairs,
        "assistance_actions": 0,
        "assisted": assisted,
        "timing_method": "first_input",
        "completion": "manual",
        "events": legacy[:EVENT_LIMIT],
        "bounce_trace": {
            "version": 1,
            "session_id": profile.id,
            "generation": settings.get("generation", 0),
            "events": physical[:EVENT_LIMIT],
            "truncated": len(physical) > EVENT_LIMIT,
        },
    }
