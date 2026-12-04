"""Dinner vote: Rosie suggests a few recipes, everyone votes, the winner goes
on this week's meal plan. Pure vote-counting and message text; the buttons
live in commands/dinner_vote_commands.py.
"""

import random

MEDAL = ["1️⃣", "2️⃣", "3️⃣", "4️⃣"]


def tally(votes: dict[int, tuple[str, int]], option_count: int) -> list[list[str]]:
    """votes: {user id: (display name, option index)}. Returns the voters'
    names for each option, in option order."""
    voters: list[list[str]] = [[] for _ in range(option_count)]
    for name, choice in votes.values():
        voters[choice].append(name)
    return voters


def pick_winner(
    votes: dict[int, tuple[str, int]], option_count: int, rng: random.Random | None = None
) -> tuple[int, bool] | None:
    """(winning option index, whether it was a tie Rosie broke), or None with
    no votes yet."""
    if not votes:
        return None
    counts = [len(names) for names in tally(votes, option_count)]
    best = max(counts)
    leaders = [index for index, count in enumerate(counts) if count == best]
    return (rng or random).choice(leaders), len(leaders) > 1


def vote_text(recipes: list[dict], votes: dict[int, tuple[str, int]]) -> str:
    """The vote message: each option with its post link and who picked it."""
    lines = ["🗳️ **What's for dinner?** Tap a number to vote; tap another to change your mind."]
    for index, (recipe, names) in enumerate(zip(recipes, tally(votes, len(recipes)))):
        who = f" — {', '.join(sorted(names, key=str.lower))}" if names else ""
        lines.append(f"{MEDAL[index]} **{recipe['title']}** <#{recipe['discord_thread_id']}>{who}")
    lines.append("When you're ready, **🍽️ Lock it in** adds the winner to this week's dinners.")
    return "\n".join(lines)


def result_text(recipes: list[dict], votes: dict[int, tuple[str, int]], winner: int, tie: bool, locked_by: str) -> str:
    recipe = recipes[winner]
    lines = [vote_text(recipes, votes).rsplit("\n", 1)[0]]  # the options and votes, minus the instructions
    if tie:
        lines.append(f"\n🎲 It was a tie, so Rosie broke it: **{recipe['title']}** wins!")
    else:
        lines.append(f"\n🏆 **{recipe['title']}** wins!")
    lines.append(f"Added to this week's dinners by {locked_by}. <#{recipe['discord_thread_id']}>")
    return "\n".join(lines)
