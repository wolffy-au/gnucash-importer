#!/usr/bin/env python3
"""Flag explicit relationships that look like ArchiMate *derived* relationships.

ArchiMate 3.2 §3.5 defines a derivation rule: given A --r1--> B --r2--> C, a
relationship A --r3--> C may be *derived* (not modelled) where r3 is implied
by the pair (r1, r2) per Appendix B.2's derivation rules (DR2, DR3, DR5, DR7,
DR8). Nothing stops a model from carrying both the two-hop chain *and* an
explicit direct relationship that duplicates what the chain already implies.
This script looks for that duplication so it can be flagged instead of
silently kept.

Computation is delegated to ``pyArchimate.derivation``, which implements
DR2/DR3/DR5/DR7/DR8 for the seven "certain" relationship types (Composition,
Aggregation, Assignment, Realization, Serving, Triggering, Flow) chained
through a single intermediate element. (Earlier revisions of this docstring
cited "spec 015-derived-relationships, GitHub issue #140" for this and issue
#146 for the extended scope below; neither reference is correct — no such
spec exists and both issue numbers point at unrelated work — so they've been
dropped rather than replaced with a guess.)

Extended scope (``include_dependency=True``) is enabled by default here:
Access, Influence, and Association also become eligible to
participate in chains, plus one additional best-effort rule from Appendix
B.3 (Influence-then-structural, forward, in-line, derives Influence). Access
and Association remain chainable but yield no derivation of their own —
see ``pyArchimate.derivation``'s module docstring for the full rationale.
Pass ``--strict`` to fall back to the narrower default (dependency types
excluded) if the extended scope turns out to be too noisy for a given model.

Specialization is out of scope for both modes: its derivation rule carries
generalisation semantics that chain discovery does not model.

Advisory only: exit 0 always. This is a warn-don't-block check, run
alongside `validate.py`, not a metamodel legality check.

Accepted exceptions: a finding that is a deliberate, reviewed
duplication rather than an authoring mistake can be recorded in
`ACCEPTED_EXCEPTIONS` below with a one-line reason,
instead of being removed from the source model. Accepted findings still
print (so the full picture stays visible) but are labelled `[accepted]` and
excluded from the "unexplained" count the exit summary is based on.

    scripts/model.sh check-derived [MODEL.xml] [--json] [--strict]

MODEL defaults to architecture/model/gnucash-importer.xml.
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

DEFAULT_MODEL = (
    Path(__file__).resolve().parents[4] / "architecture" / "model" / "gnucash-importer.xml"
)

try:
    from pyArchimate import Model
    from pyArchimate.derivation import find_duplicate_relationships
except ImportError:
    sys.stderr.write(
        "pyArchimate not importable — it's a dev dependency. Run via:\n"
        "  scripts/model.sh check-derived ...   (runs in the architecture/ Poetry env)\n"
    )
    raise SystemExit(2) from None


# --- Accepted exceptions ------------------------------------------------
#
# Exact (type, source name, target name) duplicates that were reviewed and
# kept deliberately, each with a one-line reason — e.g. a direct edge kept
# only because the C4 projection drops the intermediate element. Accepted
# findings still print, labelled `[accepted]`, but don't count as
# unexplained. Add a matching comment in architecture/model/relationships.yaml.
ACCEPTED_EXCEPTIONS: dict[tuple[str, str, str], str] = {
    (
        "Serving",
        "Cash Manager API",
        "Account Holder",
    ): "kept for the C4 container view: the REST API ApplicationInterface is dropped from the C4 projection, so this direct edge is the only one left there.",
}


def _accepted_reason(finding: dict) -> str | None:
    """Return the one-line reason a finding is an accepted exception, else None."""
    return ACCEPTED_EXCEPTIONS.get((finding["type"], finding["source"], finding["target"]))


def check(path: str, include_dependency: bool = True) -> dict:
    model = Model("check_derived")
    model.read(path)

    findings = []
    for duplicate in find_duplicate_relationships(model, include_dependency=include_dependency):
        rel = duplicate.relationship
        for chain in duplicate.implying_chains:
            via = chain.intermediate
            finding = {
                "relationship": rel.uuid,
                "type": rel.type,
                "source": chain.leg1.source.name,
                "target": chain.leg2.target.name,
                "via": via.name,
                "chain": f"{chain.leg1.type} then {chain.leg2.type}",
                "detail": (
                    f"{rel.type} {chain.leg1.source.name!r} -> "
                    f"{chain.leg2.target.name!r} duplicates the derived relationship "
                    f"already implied by {chain.leg1.type} -> {via.name!r} -> {chain.leg2.type}"
                ),
            }
            finding["accepted_reason"] = _accepted_reason(finding)
            findings.append(finding)

    unexplained = [f for f in findings if not f["accepted_reason"]]

    return {
        "path": path,
        "checked_relationships": len(model.rels_dict),
        "extended_scope": include_dependency,
        "findings": findings,
        "unexplained_count": len(unexplained),
        "clean": not unexplained,
    }


def main() -> int:
    ap = argparse.ArgumentParser(
        description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter
    )
    ap.add_argument("model", nargs="?", default=str(DEFAULT_MODEL))
    ap.add_argument("--json", action="store_true", help="machine-readable output")
    ap.add_argument(
        "--strict",
        action="store_true",
        help="use the narrower Appendix B.2 scope only (exclude Access/Influence/Association chaining)",
    )
    args = ap.parse_args()

    try:
        result = check(args.model, include_dependency=not args.strict)
    except Exception as exc:  # noqa: BLE001 - surface any loader/parse error
        if args.json:
            print(json.dumps({"path": args.model, "error": str(exc), "clean": False}))
        else:
            sys.stderr.write(f"could not load {args.model}: {exc}\n")
        return 2

    if args.json:
        print(json.dumps(result, indent=2))
    else:
        scope = "extended" if result["extended_scope"] else "strict"
        print(
            f"{result['path']}: {result['checked_relationships']} relationships checked ({scope} scope)"
        )
        if not result["findings"]:
            print("no likely-derived relationships found")
        else:
            accepted = [f for f in result["findings"] if f["accepted_reason"]]
            unexplained = [f for f in result["findings"] if not f["accepted_reason"]]
            print(
                f"{len(result['findings'])} possible derived relationship(s) found "
                f"({len(accepted)} accepted exception(s), {len(unexplained)} unexplained):"
            )
            for f in unexplained:
                print(f"  [{f['type']}] {f['detail']}")
            for f in accepted:
                print(f"  [{f['type']}] [accepted] {f['detail']} — {f['accepted_reason']}")

    return 0  # advisory only — never fails the build


if __name__ == "__main__":
    raise SystemExit(main())
