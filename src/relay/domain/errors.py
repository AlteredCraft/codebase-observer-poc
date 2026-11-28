class DomainError(Exception):
    pass


class NotFound(DomainError):
    def __init__(self, kind: str, identifier: str) -> None:
        super().__init__(f"{kind} {identifier!r} not found")
        self.kind = kind
        self.identifier = identifier


class InvalidSignature(DomainError):
    pass


class ValidationFailed(DomainError):
    pass
