"""Process-local BLAS defaults, installed as an early frozen runtime hook."""
import os
os.environ.setdefault("OPENBLAS_NUM_THREADS", "1")
