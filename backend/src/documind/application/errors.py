class NotFound(ValueError):
    pass


class Conflict(ValueError):
    pass


class InvalidDocument(ValueError):
    pass


class FileTooLarge(InvalidDocument):
    pass


class ProviderUnavailable(RuntimeError):
    pass


class Unauthorized(ValueError):
    pass


class Forbidden(ValueError):
    pass


class ScannedPDF(InvalidDocument):
    pass
