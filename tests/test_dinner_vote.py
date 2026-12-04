import random
import tempfile
import unittest
from pathlib import Path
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


MESSAGE_ID = 555


def interaction(user_id=10, name="Joe", message_id=MESSAGE_ID):
    inter = MagicMock()
    inter.user.id = user_id
    inter.user.display_name = name
    inter.message.id = message_id
    inter.response.edit_message = AsyncMock()
    inter.response.send_message = AsyncMock()
    return inter


class DatabaseTests(unittest.TestCase):
    def test_a_vote_round_trips_through_the_database(self):
        from datetime import datetime
        from services import database
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / "test.db"
            database.create_dinner_vote(1, [{**RECIPES[0], "ingredients": ["x"]}, RECIPES[1]], datetime(2026, 12, 3), path)
            database.save_dinner_votes(1, {10: ("Joe", 1)}, path)
            database.set_dinner_vote_locked(1, True, path)
            self.assertEqual(database.get_dinner_vote(1, path), {
                "recipes": RECIPES[:2], "votes": {10: ("Joe", 1)}, "locked": True,
            })
            self.assertIsNone(database.get_dinner_vote(2, path))


class ButtonTests(unittest.IsolatedAsyncioTestCase):
    """The buttons keep no state of their own: a dict stands in for the
    dinner_votes table, so these also show a vote surviving a restart (a
    brand-new view answering an old message)."""

    def setUp(self):
        self.table = {MESSAGE_ID: {"recipes": RECIPES, "votes": {}, "locked": False}}

        def get(message_id):
            row = self.table.get(message_id)
            return None if row is None else {**row, "votes": dict(row["votes"])}

        def save(message_id, votes):
            self.table[message_id]["votes"] = dict(votes)

        def lock(message_id, locked):
            self.table[message_id]["locked"] = locked

        module = "commands.dinner_vote_commands"
        for name, fake in (("get_dinner_vote", get), ("save_dinner_votes", save), ("set_dinner_vote_locked", lock)):
            patcher = patch(f"{module}.{name}", side_effect=fake)
            patcher.start()
            self.addCleanup(patcher.stop)

    def buttons(self):
        from commands.dinner_vote_commands import DinnerVoteView, LockInButton, VoteButton
        view = DinnerVoteView()  # fresh each time, like after a restart
        votes = [item for item in view.children if isinstance(item, VoteButton)]
        lock = next(item for item in view.children if isinstance(item, LockInButton))
        return votes, lock

    async def test_persistent_buttons(self):
        from commands.dinner_vote_commands import DinnerVoteView
        view = DinnerVoteView()
        self.assertIsNone(view.timeout)
        self.assertTrue(view.is_persistent())
        self.assertEqual(len(view.children), 4)

    async def test_voting_again_changes_your_vote(self):
        votes, _ = self.buttons()
        await votes[0].callback(interaction())
        votes, _ = self.buttons()
        await votes[2].callback(interaction())
        self.assertEqual(self.table[MESSAGE_ID]["votes"], {10: ("Joe", 2)})

    async def test_an_unknown_message_says_so(self):
        votes, lock = self.buttons()
        inter = interaction(message_id=999)
        await votes[0].callback(inter)
        self.assertIn("can't find this vote", inter.response.send_message.call_args.args[0])

    async def test_lock_with_no_votes_adds_nothing(self):
        _, lock = self.buttons()
        inter = interaction()
        with patch("commands.dinner_vote_commands.add_meal_plan_item") as add:
            await lock.callback(inter)
        add.assert_not_called()
        self.assertIn("Nobody's voted", inter.response.send_message.call_args.args[0])

    async def test_lock_adds_the_winner_once(self):
        votes, lock = self.buttons()
        await votes[1].callback(interaction())
        with patch("commands.dinner_vote_commands.add_meal_plan_item") as add, \
                patch("commands.dinner_vote_commands.refresh_this_week", new=AsyncMock()) as refresh:
            first = interaction(11, "Sam")
            await lock.callback(first)
            _, lock_after_restart = self.buttons()
            await lock_after_restart.callback(interaction(12, "Ali"))
        add.assert_called_once()
        self.assertEqual(add.call_args.args[1:4], ("dinner", "Tacos", "Sam"))
        self.assertIsNone(first.response.edit_message.call_args.kwargs["view"])
        refresh.assert_awaited_once()
        self.assertTrue(self.table[MESSAGE_ID]["locked"])

    async def test_votes_after_locking_are_refused(self):
        self.table[MESSAGE_ID]["locked"] = True
        votes, _ = self.buttons()
        inter = interaction()
        await votes[0].callback(inter)
        self.assertEqual(self.table[MESSAGE_ID]["votes"], {})
        self.assertIn("locked in", inter.response.send_message.call_args.args[0])

    async def test_a_failed_add_can_be_retried(self):
        votes, lock = self.buttons()
        await votes[0].callback(interaction())
        with patch("commands.dinner_vote_commands.add_meal_plan_item", side_effect=RuntimeError("db")), \
                self.assertLogs("commands.dinner_vote_commands", "ERROR"):
            await lock.callback(interaction())
        self.assertFalse(self.table[MESSAGE_ID]["locked"])


class CommandTests(unittest.IsolatedAsyncioTestCase):
    async def test_too_few_recipes_is_a_private_note(self):
        from commands.dinner_vote_commands import DinnerVote
        cog = object.__new__(DinnerVote)
        inter = interaction()
        with patch("commands.dinner_vote_commands.get_random_recipes", return_value=RECIPES[:1]), \
                patch("commands.dinner_vote_commands.create_dinner_vote") as create:
            await DinnerVote.dinner_vote.callback(cog, inter, None)
        self.assertTrue(inter.response.send_message.call_args.kwargs["ephemeral"])
        create.assert_not_called()

    async def test_posts_a_public_vote_and_saves_it(self):
        from commands.dinner_vote_commands import DinnerVote
        cog = object.__new__(DinnerVote)
        inter = interaction()
        inter.original_response = AsyncMock(return_value=MagicMock(id=777))
        with patch("commands.dinner_vote_commands.get_random_recipes", return_value=RECIPES), \
                patch("commands.dinner_vote_commands.create_dinner_vote") as create:
            await DinnerVote.dinner_vote.callback(cog, inter, None)
        kwargs = inter.response.send_message.call_args.kwargs
        self.assertNotIn("ephemeral", kwargs)
        self.assertEqual(len(kwargs["view"].children), 4)  # 3 options + Lock it in
        self.assertEqual(create.call_args.args[0], 777)
        self.assertEqual(len(create.call_args.args[1]), 3)


if __name__ == "__main__":
    unittest.main()
