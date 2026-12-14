"""Examples of what changes if a resolver reads another wheel's declarations.

Wheel tags do not uniquely determine a marker environment. Use explicit,
repeatable examples, never the machine running this command.
"""

from __future__ import annotations

from dataclasses import dataclass

from packaging.markers import UndefinedComparison, UndefinedEnvironmentName
from packaging.specifiers import SpecifierSet

from .environments import samples
from .metadata import Declarations
from .model import InputError


@dataclass(frozen=True)
class Example:
    wheel: str
    target_group: str
    other_group: str
    environment: dict[str, str]
    target_only: tuple[str, ...]
    other_only: tuple[str, ...]
    other_accepts_python: bool
    other_declares_extra: bool


def _active(declarations: Declarations, env: dict[str, str]) -> set[str]:
    try:
        return {
            dep.requirement
            for dep in declarations.requires_dist
            if dep.marker is None or dep.marker.evaluate(environment=env, context="metadata")
        }
    except (ValueError, UndefinedComparison, UndefinedEnvironmentName) as exc:
        raise InputError("Cannot evaluate a Requires-Dist marker for the example") from exc


def find_example(
    filenames: tuple[str, ...],
    target_id: str,
    target: Declarations,
    other_id: str,
    other: Declarations,
) -> Example | None:
    """Find one difference for this group; the declaration check is exhaustive.

    A negative sample search must never turn unequal declarations into a pass.
    """
    target_python = SpecifierSet(target.requires_python or "")
    other_python = SpecifierSet(other.requires_python or "")
    # Try missing extras early. Apply base requirements even with an extra.
    extras = sorted(target.provides_extra, key=lambda x: x in other.provides_extra)
    budget = 25_000
    for filename, env in samples(filenames):
        python = env["python_full_version"]
        # Samples are final releases. Avoid prerelease inference, which can
        # try to parse an arbitrary equality string (===) as a version.
        if not target_python.contains(python, prereleases=True):
            continue
        accepts = other_python.contains(python, prereleases=True)
        base, alternate = _active(target, env), _active(other, env)
        for extra in ("", *extras):
            budget -= 1 + len(target.requires_dist) + len(other.requires_dist)
            if budget < 0:
                return None
            if extra:
                env["extra"] = extra
                left = base | _active(target, env)
                right = alternate | _active(other, env)
            else:
                left, right = base, alternate
            provided = not extra or extra in other.provides_extra
            if left != right or not accepts or not provided:
                return Example(
                    filename,
                    target_id,
                    other_id,
                    env,
                    tuple(sorted(left - right)),
                    tuple(sorted(right - left)),
                    accepts,
                    provided,
                )
    return None
