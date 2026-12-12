"""Minimal client for the Tencent HY 3D Studio web app.

The site has no public API; this package drives *your own* logged-in session
inside a real Chromium (via Playwright) and speaks the same JSON endpoints the
page uses. No cookie or password is ever copied out of the browser profile.

Pipeline: geometry -> texture -> rigging (bone binding) -> animation effects.
An MCP server (``hy3d-mcp``) exposes the same operations to MCP clients.
"""

__version__ = "0.1.0"
