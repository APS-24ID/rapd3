"""What the hub says when it will not do as asked."""


class HubError(Exception):
    pass


class NotFound(HubError):
    pass


class JobStateError(HubError):
    """The change does not apply to a job in its present condition."""


class StaleReport(HubError):
    """A report about an attempt the sender does not hold: dropped, with a warning."""


class BadSettings(HubError, ValueError):
    pass


class Conflict(HubError):
    """The change would contradict what the hub already holds."""
