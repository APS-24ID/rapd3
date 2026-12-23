"""NE-CAT's connector: the Authenticator is the home of its people and samples (ADR 0021).

It reads the Authenticator's database with an account that can only read (ADR 0009), and
asks for every change through the Authenticator's own HTTP interface, so that its checks
apply. To rapd3 it speaks only the interface in `docs/connector.md`.
"""
