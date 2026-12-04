"""Seasonal suggestions: lean random recipe picks toward what fits the time of
year (soups and stews in winter, grilling and salads in summer) without
ruling anything out. Pure - recipes in, recipes out.

A recipe counts as in season when its title has one of the season's
keywords. Titles only: ingredients are too noisy ("cornstarch" isn't corn,
and half of everything has a lemon in it).
"""

import random
import re
from datetime import date

# How many random recipes to draw from before weighting. Far more than the
# box holds today, so in practice every recipe is in the running.
SEASONAL_POOL = 500
# An in-season recipe is this many times as likely to be picked.
IN_SEASON_WEIGHT = 3

SEASON_EMOJI = {"winter": "❄️", "spring": "🌱", "summer": "☀️", "fall": "🍂"}

SEASON_KEYWORDS = {
    "winter": [
        "soup", "stew", "chili", "chowder", "bisque", "braise", "braised", "pot roast", "pot pie",
        "casserole", "ramen", "pho", "curry", "mac and cheese", "lasagna", "gratin", "short rib",
        "meatloaf", "dumpling", "gingerbread", "hot chocolate", "cocoa", "eggnog", "peppermint",
    ],
    "spring": [
        "asparagus", "pea", "lemon", "strawberry", "strawberries", "rhubarb", "radish",
        "artichoke", "leek", "pesto", "frittata", "quiche", "salad",
    ],
    "summer": [
        "grill", "grilled", "bbq", "barbecue", "burger", "salad", "corn", "tomato", "zucchini",
        "peach", "watermelon", "berry", "berries", "gazpacho", "ceviche", "kebab", "skewer",
        "cobbler", "popsicle", "ice cream", "lemonade", "slaw", "caprese",
    ],
    "fall": [
        "pumpkin", "butternut", "squash", "apple", "pear", "cider", "sweet potato", "maple",
        "pecan", "cranberry", "chili", "soup", "stew", "turkey", "stuffing", "brussels sprout",
        "mushroom", "pot pie",
    ],
}

_PATTERNS = {
    season: re.compile(r"\b(" + "|".join(re.escape(word) for word in words) + r")s?\b", re.IGNORECASE)
    for season, words in SEASON_KEYWORDS.items()
}


def season_for(day: date) -> str:
    """Meteorological seasons (northern hemisphere): winter is Dec-Feb."""
    return {12: "winter", 1: "winter", 2: "winter",
            3: "spring", 4: "spring", 5: "spring",
            6: "summer", 7: "summer", 8: "summer"}.get(day.month, "fall")


def in_season(title: str, day: date) -> bool:
    return bool(_PATTERNS[season_for(day)].search(title))


def seasonal_sample(recipes: list[dict], count: int, day: date, rng: random.Random | None = None) -> list[dict]:
    """Up to `count` distinct recipes, picked at random but with in-season
    ones IN_SEASON_WEIGHT times as likely. Weighted sampling without
    replacement (each recipe gets a random key u ** (1 / weight); the
    biggest keys win)."""
    rng = rng or random.Random()
    keyed = [
        (rng.random() ** (1 / (IN_SEASON_WEIGHT if in_season(recipe["title"], day) else 1)), index)
        for index, recipe in enumerate(recipes)
    ]
    keyed.sort(reverse=True)
    return [recipes[index] for _, index in keyed[:count]]
