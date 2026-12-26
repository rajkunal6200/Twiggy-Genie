"""Local retrieval model for search planning. Never predicts purchase or cart actions."""
import math
import re
from collections import Counter
from functools import lru_cache

# Independent training examples. Labels map only to read-only menu searches.
examples = {
    "dosa": ["thin south indian crepe", "fermented crispy pancake", "crispy savoury crepes", "paper thin breakfast", "kurkura nashta"],
    "idli": ["soft steamed cakes", "steamed breakfast cakes", "fluffy south indian breakfast", "halka nashta"],
    "paratha": ["stuffed flatbread", "potato stuffed bread", "punjabi breakfast", "flat bread with potato"],
    "khichdi": ["warm home cooked comfort", "ghar jaisa khana", "homestyle soothing meal", "easy on my stomach", "ghar ki yaad"],
    "salad": ["fresh greens", "something leafy", "light leafy greens", "garden vegetables", "fresh veggies"],
    "thali": ["complete meal platter", "full meal with sides", "assorted indian platter", "pet bhar ke khana", "a little of everything"],
    "biryani": ["fragrant layered basmati", "aromatic layered basmati", "dum cooked basmati", "shahi daawat"],
    "brownie": ["fudgy baked treat", "cocoa cake", "chocolaty baked square", "fudgy cocoa squares"],
    "jamun": ["syrupy sweet balls", "syrup soaked dumplings", "syrupy mithai"],
    "puri": ["tangy street bites", "golgappe", "gol gappa", "puchka", "pani ke batashe"],
    "noodles": ["chinese chowmein", "chow mein", "stir fried strands", "chowmin"],
    "chaat": ["chatpata snack", "chatpati cheez", "tangy evening bites"],
}
routes = {
    "compare": ["give me a few choices", "help me decide between options", "what choices do i have", "show a few options", "teen option dikhao", "line up a few choices", "compare options"],
    "suggest": ["what would you recommend", "i could go for", "what do you suggest", "any recommendations", "what sounds good", "kuch suggest karo", "what should i try"],
}
ignore = set("a an some me the of my i want please under something in for to with and you from it".split())


def features(text):
    counts = Counter()
    for word in re.findall("[a-z]+", text.lower())[:60]:
        if word in ignore:
            continue
        counts[word] += 2
        padded = "^" + word + "$"
        for i in range(len(padded)-2):
            counts["#"+padded[i:i+3]] += 0.55
    return counts


def unit(counts, idf):
    values = {key: n * idf.get(key, 2.5) for key, n in counts.items()}
    norm = math.sqrt(sum(x*x for x in values.values())) or 1
    return {k:v/norm for k,v in values.items()}


@lru_cache(maxsize=1)
def fit():
    from commerce import dishes
    corpus = [(label, features(line)) for group in (examples,routes)
              for label, phrases in group.items() for line in phrases]
    names = sorted({d.name.lower().split(" (")[0] for d in dishes.values()})
    corpus.extend((name,features(name)) for name in names)
    freq = Counter(k for _, bag in corpus for k in bag)
    idf = {k:1+math.log((len(corpus)+1)/(n+1)) for k,n in freq.items()}
    return idf, [(label,unit(bag,idf)) for label,bag in corpus]


def predict(text, *, route=False):
    """Cosine nearest neighbour with an abstention margin for competing labels."""
    idf, docs = fit()
    query = unit(features(text),idf)
    scores = {}
    for label, doc in docs:
        if (label in routes) != route:
            continue
        score = sum(v*query.get(k,0) for k,v in doc.items())
        scores[label] = max(scores.get(label,0),score)
    first, second = sorted(scores,key=scores.get,reverse=True)[:2]
    if scores[first] < (0.55 if route else 0.49) or scores[first]-scores[second] < 0.07:
        return ""
    return first
