"""The shared runner: the one way programs are started, and how a job is run.

`programs` starts and records every program a wrapper runs; `pipeline` says what
a pipeline declares and finds installed ones; `job` runs one job with a pipeline
and returns a sealed result or a stated failure.
"""
