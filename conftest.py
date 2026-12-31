"""Only tests/ is this project's test suite.

Keeping pytest from walking into the vendored Python runtime, the Android build output and
the tools keeps a plain `pytest` run fast and avoids collecting other projects' tests.
"""
collect_ignore = ["data", "desktop", "docs", "src", "tools"]
