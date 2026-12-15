"""Public-hosting support (D-180 to D-199): visitor keys, replay mode, caps, sessions, guards.

Nothing here runs unless ``THROUGHLINE_HOSTED=1`` (or a test builds the pieces directly), except
the security headers and the body size limit, which are always on.
"""
