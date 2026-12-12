from __future__ import annotations


class Hy3DError(RuntimeError):
    """Anything the CLI can report and exit cleanly on."""


class NotLoggedIn(Hy3DError):
    """The browser profile has no usable HY 3D session."""


class ApiError(Hy3DError):
    """The site answered, but not with what we expected."""

    def __init__(
        self,
        message: str,
        *,
        err_no: int | None = None,
        err_msg: str = "",
        status: int | None = None,
    ) -> None:
        super().__init__(message)
        self.err_no = err_no
        self.err_msg = err_msg
        self.status = status
