"""Puts the fp16_add env and the shared env on sys.path for the review
pages' toy scripts. Owner: DV."""
import os
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, "..", "..", "..", "common", "dv", "env"))
sys.path.insert(0, os.path.join(HERE, "..", "env"))
