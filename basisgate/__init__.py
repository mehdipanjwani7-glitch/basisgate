"""BasisGate: declared evidence dependencies, shared witnesses, current authorization."""

from .circuit import Limits, Plan, PolicyView, Weight, Witness
from .errors import (
    BasisGateError,
    CompileLimit,
    Conflict,
    InvalidPolicy,
    NotAuthorized,
    StaleTicket,
)
from .expr import Ref, all_of, any_of, parse, source

__version__ = "0.1.0"
from .store import Context, Store

__all__ = [
    "BasisGateError",
    "CompileLimit",
    "Conflict",
    "Context",
    "InvalidPolicy",
    "Limits",
    "NotAuthorized",
    "Plan",
    "PolicyView",
    "Ref",
    "StaleTicket",
    "Store",
    "Weight",
    "Witness",
    "all_of",
    "any_of",
    "parse",
    "source",
]
