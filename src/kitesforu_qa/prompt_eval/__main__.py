"""Entry point: ``python -m kitesforu_qa.prompt_eval {packets,judge,unblind,instruments}``."""
import sys

from .cli import main

sys.exit(main())
