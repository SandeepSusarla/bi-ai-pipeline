"""Fakes shared by the dlt tests."""


class FakeSnowflake:
    """Acts as both connection and cursor, and records the run-log statements."""

    def __init__(self):
        self.calls: list[tuple[str, tuple]] = []

    def cursor(self):
        return self

    def __enter__(self):
        return self

    def __exit__(self, *_args):
        return False

    def execute(self, statement, params=None):
        self.calls.append((statement.split()[0], params))
