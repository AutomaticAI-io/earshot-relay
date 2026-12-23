class ContractError(ValueError):
    """A content-free, stable contract refusal."""

    def __init__(self, path: str, code: str):
        self.path = path
        self.code = code
        super().__init__(f"{path}: {code}")
