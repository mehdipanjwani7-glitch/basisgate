class BasisGateError(Exception):
    """Base error; callers must not fall back to raw, ungated context."""


class InvalidPolicy(BasisGateError):
    pass


class CompileLimit(BasisGateError):
    """Indeterminate compilation, never an authorization grant."""


class NotAuthorized(BasisGateError):
    pass


class StaleTicket(NotAuthorized):
    pass


class Conflict(BasisGateError):
    pass
