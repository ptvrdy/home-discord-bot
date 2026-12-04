import random
import unittest
from unittest.mock import AsyncMock, MagicMock, patch

from services.dinner_vote import pick_winner, result_text, tally, vote_text

RECIPES = [
    {"title": "Chili", "discord_thread_id": 1},
    {"title": "Tacos", "discord_thread_id": 2},
    {"title": "Ramen", "discord_thread_id": 3},
]


class TallyTests(unittest.TestCase):
    def test_voters_grouped_by_option(self):
        votes = {10: ("Joe", 0), 11: ("Sam", 2), 12: ("Ali", 0)}
        self.assertEqual(tally(votes, 3), [["Joe", "Ali"], [], ["Sam"]])

    def test_no_votes_no_winner(self):
        self.assertIsNone(pick_winner({}, 3))

    def test_clear_winner(self):
        votes = {10: ("Joe", 1), 11: ("Sam", 1), 12: ("Ali", 0)}
        self.assertEqual(pick_winner(votes, 3), (1, False))

    def test_tie_is_broken_among_the_leaders_only(self):
        votes = {10: ("Joe", 0), 11: ("Sam", 2)}
        for seed in range(20):
            winner, tie = pick_winner(votes, 3, random.Random(seed))
            self.assertIn(winner, (0, 2))
            self.assertTrue(tie)


class TextTests(unittest.TestCase):
    def test_vote_text_lists_options_links_and_voters(self):
        text = vote_text(RECIPES, {10: ("sam", 1), 11: ("Joe", 1)})
        self.assertIn("1️⃣ **Chili** <#1>\n", text)
        self.assertIn("2️⃣ **Tacos** <#2> — Joe, sam", text)
        self.assertIn("Lock it in", text)

    def test_result_text_drops_instructions_and_names_the_winner(self):
        text = result_text(RECIPES, {10: ("Joe", 2)}, 2, False, "Joe")
        self.assertNotIn("When you're ready", text)
        self.assertIn("🏆 **Ramen** wins!", text)
        self.assertIn("Added to this week's dinners by Joe. <#3>", text)

    def test_result_text_mentions_a_tie(self):
        self.assertIn("It was a tie", result_text(RECIPES, {1: ("a", 0), 2: ("b", 1)}, 1, True, "a"))


def interaction(user_id=10, name="Joe"):
    inter = MagicMock()
    inter.user.id = user_id
    inter.user.display_name = name
    inter.response.edit_message = AsyncMock()
    inter.response.send_message = AsyncMock()
    return inter


class ButtonTests(unittest.IsolatedAsyncioTestCase):
    def make_view(self):
        from commands.dinner_vote_commands import DinnerVoteView, LockInButton, VoteButton
        view = DinnerVoteView(RECIPES)
        votes = [item for item in view.children if isinstance(item, VoteButton)]
        lock = next(item for item in view.children if isinstance(item, LockInButton))
        return view, votes, lock

    async def test_one_button_per_recipe_plus_lock(self):
        view, votes, lock = self.make_view()
        self.assertEqual(len(votes), 3)
        self.assertIsNotNone(lock)

    async def test_voting_again_changes_your_vote(self):
        view, votes, _ = self.make_view()
        await votes[0].callback(interaction())
        await votes[2].callback(interaction())
        self.assertEqual(view.votes, {10: ("Joe", 2)})

    async def test_lock_with_no_votes_adds_nothing(self):
        _, _, lock = self.make_view()
        inter = interaction()
        with patch("commands.dinner_vote_commands.add_meal_plan_item") as add:
            await lock.callback(inter)
        add.assert_not_called()
        self.assertIn("Nobody's voted", inter.response.send_message.call_args.args[0])

    async def test_lock_adds_the_winner_once(self):
        view, votes, lock = self.make_view()
        await votes[1].callback(interaction())
        with patch("commands.dinner_vote_commands.add_meal_plan_item") as add, \
                patch("commands.dinner_vote_commands.refresh_this_week", new=AsyncMock()) as refresh:
            first = interaction(11, "Sam")
            await lock.callback(first)
            await lock.callback(interaction(12, "Ali"))
        add.assert_called_once()
        self.assertEqual(add.call_args.args[1:4], ("dinner", "Tacos", "Sam"))
        self.assertIsNone(first.response.edit_message.call_args.kwargs["view"])
        refresh.assert_awaited_once()

    async def test_a_failed_add_can_be_retried(self):
        view, votes, lock = self.make_view()
        await votes[0].callback(interaction())
        with patch("commands.dinner_vote_commands.add_meal_plan_item", side_effect=RuntimeError("db")), \
                self.assertLogs("commands.dinner_vote_commands", "ERROR"):
            await lock.callback(interaction())
        self.assertFalse(view.locked)


class CommandTests(unittest.IsolatedAsyncioTestCase):
    async def test_too_few_recipes_is_a_private_note(self):
        from commands.dinner_vote_commands import DinnerVote
        cog = object.__new__(DinnerVote)
        inter = interaction()
        with patch("commands.dinner_vote_commands.get_random_recipes", return_value=RECIPES[:1]):
            await DinnerVote.dinner_vote.callback(cog, inter, None)
        self.assertTrue(inter.response.send_message.call_args.kwargs["ephemeral"])

    async def test_posts_a_public_vote(self):
        from commands.dinner_vote_commands import DinnerVote
        cog = object.__new__(DinnerVote)
        inter = interaction()
        with patch("commands.dinner_vote_commands.get_random_recipes", return_value=RECIPES):
            await DinnerVote.dinner_vote.callback(cog, inter, None)
        kwargs = inter.response.send_message.call_args.kwargs
        self.assertNotIn("ephemeral", kwargs)
        self.assertEqual(len(kwargs["view"].recipes), 3)


if __name__ == "__main__":
    unittest.main()
