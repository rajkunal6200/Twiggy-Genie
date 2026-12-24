"""Local constrained inference. The model can only rank menu search terms."""
import asyncio
import os
import re
from functools import lru_cache
from threading import Lock

path = os.getenv("TWIGGY_MODEL")
lock = Lock()


@lru_cache(maxsize=1)
def engine():
    from llama_cpp import Llama

    import atexit
    instance = Llama(model_path=path, n_ctx=96, n_batch=96, n_threads=2, n_threads_batch=2,
                 logits_all=True, use_mmap=True, verbose=False)
    atexit.register(instance.close)
    return instance


# Short culinary hints help a small model interpret informal English and Hinglish.
# These are ranking hints only. Never derive allergen or dietary claims from them.
hints = {
    "creamy": ("butter", "makhani", "custard", "rasmalai"),
    "crispy": ("dosa", "puri", "vada", "fry"),
    "crunchy": ("puri", "chaat", "chikki", "dosa"),
    "fresh": ("salad", "chaat", "fruit"),
    "refreshing": ("salad", "fruit", "lemon"),
    "comfort": ("khichdi", "makhani", "rice", "paratha"),
    "filling": ("thali", "biryani", "paratha", "rice"),
    "tangy": ("puri", "chaat", "lemon"),
    "sweet": ("gulab", "rasmalai", "brownie", "custard", "chikki"),
    "kurkura": ("puri", "dosa", "vada"),
    "crepe": ("dosa",),
    "cheese": ("paneer",),
}


def select(phrase, choices):
    """Score the same request conditioned on each eligible dish, without generating actions."""
    import numpy as np

    if not choices or not lock.acquire(blocking=False):
        return ""
    try:
        llm = engine()
        words = re.findall("[a-z]+", phrase.lower())[:16]
        tokens = llm.tokenize((" " + " ".join(words)).encode(), add_bos=False)[:28]
        if not tokens:
            return ""

        def score(name):
            prefix = llm.tokenize(f"The customer ordered {name} because they wanted something".encode())
            llm.reset()
            llm.eval(prefix + tokens)
            start = len(prefix) - 1
            logits = llm.scores[start:start + len(tokens)]
            # Mean conditional log probability. Normalise each token over the vocabulary.
            likelihood = np.mean(logits[range(len(tokens)), tokens] - np.logaddexp.reduce(logits, axis=1))
            affinity = sum(any(w in name.split() for w in hints.get(word, ())) for word in set(words))
            return float(likelihood) + 2 * affinity

        return max(choices, key=score)
    finally:
        lock.release()


async def rank(phrase, names, emit):
    if not path:
        return ""
    try:
        choice = await asyncio.wait_for(asyncio.to_thread(select, phrase, names), 6)
    except (TimeoutError, RuntimeError, OSError, ValueError, ImportError):
        return ""
    if choice:
        await emit(dict(model="SmolLM2", choice=choice))
    return choice
