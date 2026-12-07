from dataclasses import dataclass, field


class ToolFailure(Exception):
    def __init__(self, code: str, message: str, outcome_unknown: bool = False):
        super().__init__(message)
        self.code, self.message, self.outcome_unknown = code, message, outcome_unknown

    def as_dict(self):
        return dict(ok=False, error=self.code, message=self.message, outcome_unknown=self.outcome_unknown)


@dataclass
class ImageResult:
    data: bytes
    mime_type: str = 'image/png'
    metadata: dict = field(default_factory=dict)
