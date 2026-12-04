import unittest
from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock, patch

import discord

from commands import recipe_commands
from commands.recipe_commands import find_stray_journal, sync_journal_message
from services.journal import JOURNAL_TITLE

ROSIE = 1
SOMEONE = 2


def _message(message_id, author_id, title=None):
    message = MagicMock()
    message.id = message_id
    message.author = SimpleNamespace(id=author_id)
    message.embeds = [SimpleNamespace(title=title)] if title else []
    message.edit = AsyncMock()
    return message


def _thread(history):
    thread = MagicMock(spec=discord.Thread)
    thread.id = 555
    thread.guild = SimpleNamespace(me=SimpleNamespace(id=ROSIE))

    async def iterate(*args, **kwargs):
        for message in history:
            yield message

    thread.history = MagicMock(side_effect=iterate)
    thread.send = AsyncMock(return_value=_message(999, ROSIE, JOURNAL_TITLE))
    thread.fetch_message = AsyncMock()
    return thread


class FindStrayJournalTests(unittest.IsolatedAsyncioTestCase):
    async def test_finds_rosies_old_journal(self):
        journal = _message(20, ROSIE, JOURNAL_TITLE)
        thread = _thread([_message(10, ROSIE, "🍒 Tomato Pasta"), journal, _message(30, SOMEONE)])
        self.assertIs(await find_stray_journal(thread), journal)

    async def test_ignores_someone_elses_message_with_that_title(self):
        thread = _thread([_message(20, SOMEONE, JOURNAL_TITLE)])
        self.assertIsNone(await find_stray_journal(thread))

    async def test_picks_the_newest_when_there_are_several(self):
        old, new = _message(20, ROSIE, JOURNAL_TITLE), _message(40, ROSIE, JOURNAL_TITLE)
        self.assertIs(await find_stray_journal(_thread([old, new])), new)

    async def test_none_when_there_is_no_journal(self):
        self.assertIsNone(await find_stray_journal(_thread([_message(10, ROSIE, "📖 Instructions")])))


class SyncJournalMessageTests(unittest.IsolatedAsyncioTestCase):
    async def _sync(self, thread, known_id):
        with patch.object(recipe_commands, "get_cooking_log_entries", return_value=[]), \
             patch.object(recipe_commands, "build_journal_embed", return_value="embed"), \
             patch.object(recipe_commands, "get_journal_message_id", return_value=known_id), \
             patch.object(recipe_commands, "set_journal_message_id") as remember:
            await sync_journal_message(thread)
        return remember

    async def test_an_untracked_empty_journal_is_filled_in_instead_of_posting_a_second(self):
        stray = _message(20, ROSIE, JOURNAL_TITLE)
        thread = _thread([stray])
        remember = await self._sync(thread, known_id=None)
        stray.edit.assert_awaited_once_with(embed="embed")
        thread.send.assert_not_awaited()
        remember.assert_called_once_with(555, 20)

    async def test_a_deleted_tracked_journal_falls_back_to_a_stray_one(self):
        stray = _message(20, ROSIE, JOURNAL_TITLE)
        thread = _thread([stray])
        thread.fetch_message.side_effect = discord.NotFound(MagicMock(status=404), "gone")
        await self._sync(thread, known_id=77)
        stray.edit.assert_awaited_once()
        thread.send.assert_not_awaited()

    async def test_posts_a_new_journal_when_there_is_none_to_reuse(self):
        thread = _thread([])
        remember = await self._sync(thread, known_id=None)
        thread.send.assert_awaited_once_with(embed="embed")
        remember.assert_called_once_with(555, 999)

    async def test_a_tracked_journal_is_edited_without_searching(self):
        tracked = _message(77, ROSIE, JOURNAL_TITLE)
        thread = _thread([])
        thread.fetch_message.return_value = tracked
        remember = await self._sync(thread, known_id=77)
        tracked.edit.assert_awaited_once_with(embed="embed")
        thread.history.assert_not_called()
        remember.assert_not_called()


if __name__ == "__main__":
    unittest.main()
