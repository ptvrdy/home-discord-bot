"""SQLite persistence for Rosie's Recipe Box."""

import json
import os
import sqlite3
from contextlib import contextmanager
from datetime import date, datetime
from pathlib import Path

from config.chores import DEFAULT_CHORES
from config.recipe_keywords import RECIPE_KEYWORDS
from models.recipe_card import Recipe
from services.recipe_tags import matches_keyword


# ROSIE_DATABASE_PATH lets a local dev bot use its own database file instead
# of the real one. Read at import time, so bot.py loads .env before importing.
DATABASE_PATH = Path(
    os.getenv("ROSIE_DATABASE_PATH")
    or Path(__file__).resolve().parents[1] / "data" / "rosies_recipe_box.db"
)


def _connect(database_path: Path = DATABASE_PATH) -> sqlite3.Connection:
    database_path.parent.mkdir(parents=True, exist_ok=True)
    connection = sqlite3.connect(database_path)
    connection.execute("PRAGMA foreign_keys = ON")
    return connection


@contextmanager
def _database_connection(database_path: Path = DATABASE_PATH):
    """Commit successful work and always release the SQLite file handle."""
    connection = _connect(database_path)
    try:
        yield connection
        connection.commit()
    except Exception:
        connection.rollback()
        raise
    finally:
        connection.close()


def _ensure_column(connection: sqlite3.Connection, table: str, column: str, column_type: str) -> None:
    """Add a column to an existing table if an earlier version of the schema lacks it."""
    existing_columns = {row[1] for row in connection.execute(f"PRAGMA table_info({table})")}
    if column not in existing_columns:
        connection.execute(f"ALTER TABLE {table} ADD COLUMN {column} {column_type}")


def initialize_database(database_path: Path = DATABASE_PATH) -> None:
    """Create the durable recipe-box tables when they do not yet exist."""
    with _database_connection(database_path) as connection:
        connection.executescript(
            """
            CREATE TABLE IF NOT EXISTS recipes (
                id INTEGER PRIMARY KEY,
                title TEXT NOT NULL,
                source_url TEXT NOT NULL,
                source_name TEXT,
                instructions TEXT,
                ingredients_json TEXT NOT NULL,
                prep_time TEXT,
                cook_time TEXT,
                total_time TEXT,
                total_minutes INTEGER,
                yields TEXT,
                image_url TEXT,
                human_status TEXT NOT NULL DEFAULT 'needs_review',
                discord_thread_id INTEGER UNIQUE,
                journal_message_id INTEGER,
                created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
            );

            CREATE TABLE IF NOT EXISTS recipe_tags (
                recipe_id INTEGER NOT NULL REFERENCES recipes(id) ON DELETE CASCADE,
                tag TEXT NOT NULL,
                PRIMARY KEY (recipe_id, tag)
            );

            CREATE TABLE IF NOT EXISTS cooking_log (
                id INTEGER PRIMARY KEY,
                recipe_id INTEGER NOT NULL REFERENCES recipes(id) ON DELETE CASCADE,
                made_at TEXT NOT NULL,
                activity TEXT NOT NULL,
                status TEXT NOT NULL,
                rating INTEGER,
                notes TEXT,
                next_time TEXT,
                author_name TEXT,
                created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
            );

            CREATE TABLE IF NOT EXISTS chores (
                id INTEGER PRIMARY KEY,
                name TEXT NOT NULL UNIQUE,
                threshold_days INTEGER NOT NULL,
                last_done_at TEXT,
                last_done_by TEXT,
                nudge_sent_at TEXT
            );

            CREATE TABLE IF NOT EXISTS chore_log (
                id INTEGER PRIMARY KEY,
                chore_id INTEGER NOT NULL REFERENCES chores(id) ON DELETE CASCADE,
                done_at TEXT NOT NULL,
                done_by TEXT NOT NULL,
                created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
            );

            CREATE TABLE IF NOT EXISTS bot_state (
                key TEXT PRIMARY KEY,
                value TEXT NOT NULL
            );

            CREATE TABLE IF NOT EXISTS booked_tasks (
                id INTEGER PRIMARY KEY,
                message_id INTEGER NOT NULL UNIQUE,
                channel_id INTEGER NOT NULL,
                task_name TEXT NOT NULL,
                event_id TEXT NOT NULL,
                calendar_id TEXT NOT NULL,
                booked_at TEXT NOT NULL,
                booked_by TEXT NOT NULL,
                completed_at TEXT,
                completed_by TEXT
            );

            CREATE TABLE IF NOT EXISTS wishlist_items (
                id INTEGER PRIMARY KEY,
                message_id INTEGER NOT NULL UNIQUE,
                channel_id INTEGER NOT NULL,
                title TEXT NOT NULL,
                url TEXT NOT NULL,
                image_url TEXT,
                price TEXT,
                added_by TEXT NOT NULL,
                added_at TEXT NOT NULL,
                bought_at TEXT,
                bought_by TEXT
            );

            CREATE TABLE IF NOT EXISTS meal_plan_items (
                id INTEGER PRIMARY KEY,
                week_start TEXT NOT NULL,
                meal_type TEXT NOT NULL,
                recipe_title TEXT NOT NULL,
                added_by TEXT NOT NULL,
                added_at TEXT NOT NULL
            );

            CREATE TABLE IF NOT EXISTS dinner_votes (
                message_id INTEGER PRIMARY KEY,
                recipes_json TEXT NOT NULL,
                votes_json TEXT NOT NULL DEFAULT '{}',
                locked INTEGER NOT NULL DEFAULT 0,
                created_at TEXT NOT NULL
            );

            CREATE TABLE IF NOT EXISTS vacations (
                id INTEGER PRIMARY KEY,
                start_date TEXT NOT NULL,
                end_date TEXT NOT NULL,
                created_by TEXT NOT NULL
            );

            CREATE TABLE IF NOT EXISTS tj_products (
                sku TEXT PRIMARY KEY,
                name TEXT NOT NULL,
                category TEXT,
                subcategory TEXT,
                price REAL,
                size TEXT,
                image_url TEXT,
                is_new INTEGER NOT NULL DEFAULT 0,
                first_seen TEXT NOT NULL,
                last_seen TEXT NOT NULL,
                discontinued_at TEXT
            );

            CREATE TABLE IF NOT EXISTS pantry_products (
                grocy_product_id INTEGER PRIMARY KEY,
                name TEXT NOT NULL,
                tj_sku TEXT,
                created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
            );

            CREATE TABLE IF NOT EXISTS pantry_aliases (
                alias TEXT PRIMARY KEY,
                grocy_product_id INTEGER NOT NULL,
                created_by TEXT,
                created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
            );

            CREATE TABLE IF NOT EXISTS og_imported_items (
                og_item_id TEXT NOT NULL,
                crossed_off_at TEXT NOT NULL,
                list_id TEXT NOT NULL,
                imported_at TEXT NOT NULL,
                PRIMARY KEY (og_item_id, crossed_off_at)
            );
            """
        )
        _ensure_column(connection, "recipes", "journal_message_id", "INTEGER")
        _ensure_column(connection, "cooking_log", "rating", "INTEGER")
        _ensure_column(connection, "cooking_log", "author_name", "TEXT")
        _ensure_column(connection, "chores", "keeps_counting_away", "INTEGER NOT NULL DEFAULT 0")
        connection.executemany(
            "INSERT OR IGNORE INTO chores (name, threshold_days) VALUES (?, ?)",
            DEFAULT_CHORES,
        )


def save_recipe(
    recipe: Recipe,
    discord_thread_id: int,
    database_path: Path = DATABASE_PATH,
) -> int:
    """Create or refresh a recipe record and return its database ID."""
    initialize_database(database_path)
    with _database_connection(database_path) as connection:
        connection.execute(
            """
            INSERT INTO recipes (
                title, source_url, source_name, instructions, ingredients_json,
                prep_time, cook_time, total_time, total_minutes, yields, image_url,
                human_status, discord_thread_id
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            ON CONFLICT(discord_thread_id) DO UPDATE SET
                title = excluded.title,
                source_name = excluded.source_name,
                instructions = excluded.instructions,
                ingredients_json = excluded.ingredients_json,
                prep_time = excluded.prep_time,
                cook_time = excluded.cook_time,
                total_time = excluded.total_time,
                total_minutes = excluded.total_minutes,
                yields = excluded.yields,
                image_url = excluded.image_url,
                human_status = excluded.human_status,
                discord_thread_id = excluded.discord_thread_id
            """,
            (
                recipe.title,
                recipe.source_url,
                recipe.source_name,
                recipe.instructions,
                json.dumps(recipe.ingredients),
                recipe.prep_time,
                recipe.cook_time,
                recipe.total_time,
                recipe.total_minutes,
                recipe.yields,
                recipe.image_url,
                next((tag for tag in recipe.tags if tag in {
                    "needs_review", "made_before", "make_again", "favorite",
                }), "needs_review"),
                discord_thread_id,
            ),
        )
        recipe_id = connection.execute(
            "SELECT id FROM recipes WHERE discord_thread_id = ?",
            (discord_thread_id,),
        ).fetchone()[0]
        connection.execute("DELETE FROM recipe_tags WHERE recipe_id = ?", (recipe_id,))
        connection.executemany(
            "INSERT INTO recipe_tags (recipe_id, tag) VALUES (?, ?)",
            [(recipe_id, tag) for tag in dict.fromkeys(recipe.tags)],
        )
        return recipe_id


def _set_human_status(connection: sqlite3.Connection, recipe_id: int, status: str) -> None:
    connection.execute(
        "UPDATE recipes SET human_status = ? WHERE id = ?",
        (status, recipe_id),
    )
    connection.execute(
        "DELETE FROM recipe_tags WHERE recipe_id = ? AND tag IN (?, ?, ?, ?)",
        (recipe_id, "needs_review", "made_before", "make_again", "favorite"),
    )
    connection.execute(
        "INSERT OR IGNORE INTO recipe_tags (recipe_id, tag) VALUES (?, ?)",
        (recipe_id, status),
    )


def update_recipe_status(
    discord_thread_id: int,
    status: str,
    database_path: Path = DATABASE_PATH,
) -> bool:
    """Update a recipe status, returning false for threads not yet in the database."""
    initialize_database(database_path)
    with _database_connection(database_path) as connection:
        recipe_row = connection.execute(
            "SELECT id FROM recipes WHERE discord_thread_id = ?",
            (discord_thread_id,),
        ).fetchone()
        if recipe_row is None:
            return False

        _set_human_status(connection, recipe_row[0], status)
        return True


def add_cooking_log(
    discord_thread_id: int,
    made_at: datetime,
    activity: str,
    status: str,
    notes: str | None,
    next_time: str | None,
    rating: int | None,
    author_name: str,
    database_path: Path = DATABASE_PATH,
) -> bool:
    """Store one journal entry, returning false for recipes imported before SQLite."""
    initialize_database(database_path)
    with _database_connection(database_path) as connection:
        recipe_row = connection.execute(
            "SELECT id FROM recipes WHERE discord_thread_id = ?",
            (discord_thread_id,),
        ).fetchone()
        if recipe_row is None:
            return False

        recipe_id = recipe_row[0]
        _set_human_status(connection, recipe_id, status)
        connection.execute(
            """
            INSERT INTO cooking_log (
                recipe_id, made_at, activity, status, notes, next_time, rating, author_name
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                recipe_id,
                made_at.isoformat(),
                activity,
                status,
                notes or None,
                next_time or None,
                rating,
                author_name,
            ),
        )
        return True


def get_cooking_log_entries(
    discord_thread_id: int,
    database_path: Path = DATABASE_PATH,
) -> list[dict]:
    """Return every journal entry for a recipe, oldest first."""
    initialize_database(database_path)
    with _database_connection(database_path) as connection:
        connection.row_factory = sqlite3.Row
        recipe_row = connection.execute(
            "SELECT id FROM recipes WHERE discord_thread_id = ?",
            (discord_thread_id,),
        ).fetchone()
        if recipe_row is None:
            return []

        rows = connection.execute(
            """
            SELECT made_at, activity, status, rating, notes, next_time, author_name
            FROM cooking_log
            WHERE recipe_id = ?
            ORDER BY made_at ASC
            """,
            (recipe_row["id"],),
        ).fetchall()
        return [dict(row) for row in rows]


def get_journaled_recipes(database_path: Path = DATABASE_PATH) -> list[dict]:
    """Recipes that have at least one journal entry (a review), with the ID of
    the Discord message that shows them (None if one was never posted) - what
    /check_recipes uses to find journal messages that were deleted."""
    initialize_database(database_path)
    with _database_connection(database_path) as connection:
        connection.row_factory = sqlite3.Row
        rows = connection.execute(
            """
            SELECT discord_thread_id, title, journal_message_id
            FROM recipes
            WHERE discord_thread_id IS NOT NULL
              AND EXISTS (SELECT 1 FROM cooking_log WHERE cooking_log.recipe_id = recipes.id)
            ORDER BY title
            """
        ).fetchall()
        return [dict(row) for row in rows]


def get_journal_message_id(
    discord_thread_id: int,
    database_path: Path = DATABASE_PATH,
) -> int | None:
    """Return the Discord message ID of a recipe's persistent journal message, if any."""
    initialize_database(database_path)
    with _database_connection(database_path) as connection:
        row = connection.execute(
            "SELECT journal_message_id FROM recipes WHERE discord_thread_id = ?",
            (discord_thread_id,),
        ).fetchone()
        return row[0] if row else None


def set_journal_message_id(
    discord_thread_id: int,
    journal_message_id: int,
    database_path: Path = DATABASE_PATH,
) -> None:
    """Remember which message holds a recipe's journal so future reviews can edit it."""
    initialize_database(database_path)
    with _database_connection(database_path) as connection:
        connection.execute(
            "UPDATE recipes SET journal_message_id = ? WHERE discord_thread_id = ?",
            (journal_message_id, discord_thread_id),
        )


def get_recipe_by_thread(
    discord_thread_id: int,
    database_path: Path = DATABASE_PATH,
) -> dict | None:
    """Return a recipe's full stored fields, keyed for rebuilding a Recipe object."""
    initialize_database(database_path)
    with _database_connection(database_path) as connection:
        connection.row_factory = sqlite3.Row
        row = connection.execute(
            "SELECT * FROM recipes WHERE discord_thread_id = ?",
            (discord_thread_id,),
        ).fetchone()
        if row is None:
            return None

        data = dict(row)
        data["ingredients"] = json.loads(data.pop("ingredients_json"))
        return data


def get_random_recipe(
    tag: str | None = None,
    database_path: Path = DATABASE_PATH,
) -> dict | None:
    """Return a random recipe's title and thread ID, optionally filtered by tag."""
    initialize_database(database_path)
    with _database_connection(database_path) as connection:
        connection.row_factory = sqlite3.Row
        if tag:
            row = connection.execute(
                """
                SELECT r.title, r.discord_thread_id
                FROM recipes r
                JOIN recipe_tags rt ON rt.recipe_id = r.id
                WHERE rt.tag = ?
                ORDER BY RANDOM()
                LIMIT 1
                """,
                (tag,),
            ).fetchone()
        else:
            row = connection.execute(
                "SELECT title, discord_thread_id FROM recipes ORDER BY RANDOM() LIMIT 1"
            ).fetchone()
        return dict(row) if row else None


def get_random_recipes(
    count: int,
    tag: str | None = None,
    database_path: Path = DATABASE_PATH,
) -> list[dict]:
    """Return up to `count` distinct random recipes (title, thread ID, and
    ingredients), optionally filtered by tag, for meal-plan-style suggestions."""
    initialize_database(database_path)
    with _database_connection(database_path) as connection:
        connection.row_factory = sqlite3.Row
        if tag:
            rows = connection.execute(
                """
                SELECT r.title, r.discord_thread_id, r.ingredients_json
                FROM recipes r
                JOIN recipe_tags rt ON rt.recipe_id = r.id
                WHERE rt.tag = ?
                ORDER BY RANDOM()
                LIMIT ?
                """,
                (tag, count),
            ).fetchall()
        else:
            rows = connection.execute(
                """
                SELECT title, discord_thread_id, ingredients_json
                FROM recipes
                ORDER BY RANDOM()
                LIMIT ?
                """,
                (count,),
            ).fetchall()

        results = []
        for row in rows:
            data = dict(row)
            data["ingredients"] = json.loads(data.pop("ingredients_json"))
            results.append(data)
        return results


def get_recipe_by_url(
    source_url: str,
    database_path: Path = DATABASE_PATH,
) -> dict | None:
    """Return a recipe's title and thread ID if this exact URL was already imported."""
    initialize_database(database_path)
    with _database_connection(database_path) as connection:
        connection.row_factory = sqlite3.Row
        row = connection.execute(
            "SELECT title, discord_thread_id FROM recipes WHERE source_url = ?",
            (source_url,),
        ).fetchone()
        return dict(row) if row else None


def get_recipes_needing_review(
    limit: int = 25,
    database_path: Path = DATABASE_PATH,
) -> list[dict]:
    """Return recipes still marked needs_review, oldest first."""
    initialize_database(database_path)
    with _database_connection(database_path) as connection:
        connection.row_factory = sqlite3.Row
        rows = connection.execute(
            """
            SELECT title, discord_thread_id
            FROM recipes
            WHERE human_status = 'needs_review'
            ORDER BY created_at ASC
            LIMIT ?
            """,
            (limit,),
        ).fetchall()
        return [dict(row) for row in rows]


def get_recipe_tags(
    discord_thread_id: int,
    database_path: Path = DATABASE_PATH,
) -> list[str]:
    """Return every tag (human status included) currently stored for a recipe."""
    initialize_database(database_path)
    with _database_connection(database_path) as connection:
        recipe_row = connection.execute(
            "SELECT id FROM recipes WHERE discord_thread_id = ?",
            (discord_thread_id,),
        ).fetchone()
        if recipe_row is None:
            return []

        rows = connection.execute(
            "SELECT tag FROM recipe_tags WHERE recipe_id = ?",
            (recipe_row[0],),
        ).fetchall()
        return [row[0] for row in rows]


def set_recipe_tags(
    discord_thread_id: int,
    tags: list[str],
    database_path: Path = DATABASE_PATH,
) -> bool:
    """Replace a recipe's non-human tags with exactly this set, leaving its
    human status tag (set via /review) untouched. Returns false for recipes
    not yet in the database."""
    initialize_database(database_path)
    with _database_connection(database_path) as connection:
        recipe_row = connection.execute(
            "SELECT id FROM recipes WHERE discord_thread_id = ?",
            (discord_thread_id,),
        ).fetchone()
        if recipe_row is None:
            return False

        recipe_id = recipe_row[0]
        connection.execute(
            "DELETE FROM recipe_tags WHERE recipe_id = ? AND tag NOT IN (?, ?, ?, ?)",
            (recipe_id, "needs_review", "made_before", "make_again", "favorite"),
        )
        connection.executemany(
            "INSERT OR IGNORE INTO recipe_tags (recipe_id, tag) VALUES (?, ?)",
            [(recipe_id, tag) for tag in dict.fromkeys(tags)],
        )
        return True


def _word_matches(text: str, word: str) -> bool:
    """If the word is a known recipe tag (e.g. "beef"), reuse the exact same
    include/exclude guardrails used for auto-tagging, so a search for "beef"
    doesn't match a recipe whose only beef-related text is "beef broth" - and
    also picks up synonyms like "ribeye" or "brisket" for free. Otherwise,
    fall back to a plain substring check."""
    if word in RECIPE_KEYWORDS:
        return matches_keyword(text, word)
    return word in text


def search_recipes(
    query: str,
    limit: int = 10,
    database_path: Path = DATABASE_PATH,
) -> list[dict]:
    """Find recipes where every word in the query matches somewhere in the
    title or ingredients - not necessarily together, and not necessarily in
    the same field, so "chicken thighs" matches a recipe titled "Slow Cooker
    Chicken" whose ingredients just say "thighs"."""
    initialize_database(database_path)
    words = [word.lower() for word in query.split()]
    if not words:
        return []

    with _database_connection(database_path) as connection:
        connection.row_factory = sqlite3.Row
        rows = connection.execute(
            "SELECT title, discord_thread_id, ingredients_json FROM recipes ORDER BY title"
        ).fetchall()

    matches = []
    for row in rows:
        ingredients_text = " ".join(json.loads(row["ingredients_json"]))
        combined_text = f"{row['title']} {ingredients_text}".lower()

        if all(_word_matches(combined_text, word) for word in words):
            matches.append({"title": row["title"], "discord_thread_id": row["discord_thread_id"]})
        if len(matches) >= limit:
            break

    return matches


def search_recipe_titles(
    query: str,
    limit: int = 25,
    database_path: Path = DATABASE_PATH,
) -> list[str]:
    """Return recipe titles containing the query text, for slash-command
    autocomplete (Discord caps autocomplete results at 25)."""
    initialize_database(database_path)
    with _database_connection(database_path) as connection:
        rows = connection.execute(
            "SELECT title FROM recipes WHERE title LIKE ? ORDER BY title LIMIT ?",
            (f"%{query}%", limit),
        ).fetchall()
        return [row[0] for row in rows]


def get_recipe_by_title(
    title: str,
    database_path: Path = DATABASE_PATH,
) -> dict | None:
    """Return a recipe's title and ingredients for an exact (case-insensitive)
    title match, used to resolve autocomplete picks into ingredient lists."""
    initialize_database(database_path)
    with _database_connection(database_path) as connection:
        connection.row_factory = sqlite3.Row
        row = connection.execute(
            "SELECT title, ingredients_json FROM recipes WHERE title = ? COLLATE NOCASE",
            (title,),
        ).fetchone()
        if row is None:
            return None
        return {"title": row["title"], "ingredients": json.loads(row["ingredients_json"])}


def get_cooking_stats(
    top_n: int = 5,
    database_path: Path = DATABASE_PATH,
) -> dict:
    """Aggregate the cooking-log history into household-wide stats: box size,
    review backlog, top-rated and most-cooked recipes, and how many entries
    each person has logged."""
    initialize_database(database_path)
    with _database_connection(database_path) as connection:
        connection.row_factory = sqlite3.Row

        total_recipes = connection.execute("SELECT COUNT(*) FROM recipes").fetchone()[0]
        needs_review_count = connection.execute(
            "SELECT COUNT(*) FROM recipes WHERE human_status = 'needs_review'"
        ).fetchone()[0]

        top_rated = connection.execute(
            """
            SELECT r.title, r.discord_thread_id,
                   AVG(cl.rating) AS avg_rating, COUNT(cl.rating) AS times_rated
            FROM recipes r
            JOIN cooking_log cl ON cl.recipe_id = r.id
            WHERE cl.rating IS NOT NULL
            GROUP BY r.id
            ORDER BY avg_rating DESC, times_rated DESC
            LIMIT ?
            """,
            (top_n,),
        ).fetchall()

        most_cooked = connection.execute(
            """
            SELECT r.title, r.discord_thread_id, COUNT(cl.id) AS times_made
            FROM recipes r
            JOIN cooking_log cl ON cl.recipe_id = r.id
            WHERE cl.activity = 'Made'
            GROUP BY r.id
            ORDER BY times_made DESC
            LIMIT ?
            """,
            (top_n,),
        ).fetchall()

        by_author = connection.execute(
            """
            SELECT author_name, COUNT(*) AS entry_count
            FROM cooking_log
            GROUP BY author_name
            ORDER BY entry_count DESC
            """
        ).fetchall()

        return {
            "total_recipes": total_recipes,
            "needs_review_count": needs_review_count,
            "top_rated": [dict(row) for row in top_rated],
            "most_cooked": [dict(row) for row in most_cooked],
            "by_author": [dict(row) for row in by_author],
        }


def get_all_chores(database_path: Path = DATABASE_PATH) -> list[dict]:
    """Return every chore, alphabetically, with its threshold and last-done history.
    "away" is the vacations that don't count toward its days since done."""
    initialize_database(database_path)
    periods = get_vacations(database_path)
    with _database_connection(database_path) as connection:
        connection.row_factory = sqlite3.Row
        rows = connection.execute("SELECT * FROM chores ORDER BY name").fetchall()
        return [{**dict(row), "away": [] if row["keeps_counting_away"] else periods} for row in rows]


def get_vacations(database_path: Path = DATABASE_PATH) -> list[tuple[date, date]]:
    """Every vacation, past and planned, as (leave date, back date). Past ones
    are kept: they still explain why a chore's count is lower."""
    initialize_database(database_path)
    with _database_connection(database_path) as connection:
        rows = connection.execute("SELECT start_date, end_date FROM vacations ORDER BY start_date").fetchall()
        return [(date.fromisoformat(start), date.fromisoformat(end)) for start, end in rows]


def save_vacation(start: date, end: date, created_by: str, database_path: Path = DATABASE_PATH) -> None:
    """Add a vacation, replacing any it overlaps - so entering new dates for a
    trip changes it rather than adding a second one."""
    initialize_database(database_path)
    with _database_connection(database_path) as connection:
        connection.execute(
            "DELETE FROM vacations WHERE start_date <= ? AND end_date >= ?", (end.isoformat(), start.isoformat())
        )
        connection.execute(
            "INSERT INTO vacations (start_date, end_date, created_by) VALUES (?, ?, ?)",
            (start.isoformat(), end.isoformat(), created_by),
        )


def cancel_vacation(today: date, database_path: Path = DATABASE_PATH) -> str | None:
    """Cancel the current or next vacation. One already under way ends today
    ("ended" - the days already away still count as away); one that hasn't
    started is removed ("removed"). None if there's nothing to cancel."""
    initialize_database(database_path)
    with _database_connection(database_path) as connection:
        row = connection.execute(
            "SELECT id, start_date FROM vacations WHERE end_date > ? ORDER BY start_date LIMIT 1",
            (today.isoformat(),),
        ).fetchone()
        if row is None:
            return None
        if date.fromisoformat(row[1]) < today:
            connection.execute("UPDATE vacations SET end_date = ? WHERE id = ?", (today.isoformat(), row[0]))
            return "ended"
        connection.execute("DELETE FROM vacations WHERE id = ?", (row[0],))
        return "removed"


def set_keeps_counting(
    choices: dict[str, bool], database_path: Path = DATABASE_PATH
) -> None:
    """{chore name: whether its days keep counting during a vacation}."""
    initialize_database(database_path)
    with _database_connection(database_path) as connection:
        connection.executemany(
            "UPDATE chores SET keeps_counting_away = ? WHERE name = ?",
            [(int(keeps), name) for name, keeps in choices.items()],
        )


def get_chore_names(database_path: Path = DATABASE_PATH) -> list[str]:
    """Return every chore name, for slash-command autocomplete."""
    initialize_database(database_path)
    with _database_connection(database_path) as connection:
        rows = connection.execute("SELECT name FROM chores ORDER BY name").fetchall()
        return [row[0] for row in rows]


def _recompute_chore_state(connection: sqlite3.Connection, chore_id: int) -> None:
    """Set a chore's last_done_at/last_done_by from its most recent chore_log
    entry (ranked by completion time, not insertion order - so a backdated
    entry logged out of order still resolves to the true most-recent
    completion), or clear both if no history remains. Always clears any
    pending nudge, since whatever it was warning about is being reassessed."""
    row = connection.execute(
        "SELECT done_at, done_by FROM chore_log WHERE chore_id = ? ORDER BY done_at DESC LIMIT 1",
        (chore_id,),
    ).fetchone()
    if row:
        connection.execute(
            "UPDATE chores SET last_done_at = ?, last_done_by = ?, nudge_sent_at = NULL WHERE id = ?",
            (row[0], row[1], chore_id),
        )
    else:
        connection.execute(
            "UPDATE chores SET last_done_at = NULL, last_done_by = NULL, nudge_sent_at = NULL WHERE id = ?",
            (chore_id,),
        )


def mark_chore_done(
    name: str,
    completed_by: str,
    done_at: datetime,
    database_path: Path = DATABASE_PATH,
) -> dict | None:
    """Log a chore completion (chore_log) and refresh the chore's
    current-state snapshot from its fullest history, not just this one entry
    - so backdating out of chronological order still resolves to the true
    most-recent completion. Matches the chore name case-insensitively.
    Returns the updated chore, or None if no chore has that name."""
    initialize_database(database_path)
    with _database_connection(database_path) as connection:
        connection.row_factory = sqlite3.Row
        chore_row = connection.execute(
            "SELECT id FROM chores WHERE name = ? COLLATE NOCASE", (name,)
        ).fetchone()
        if chore_row is None:
            return None

        chore_id = chore_row["id"]
        connection.execute(
            "INSERT INTO chore_log (chore_id, done_at, done_by) VALUES (?, ?, ?)",
            (chore_id, done_at.isoformat(), completed_by),
        )
        _recompute_chore_state(connection, chore_id)

        row = connection.execute("SELECT * FROM chores WHERE id = ?", (chore_id,)).fetchone()
        return dict(row)


def get_chore_log_entries(
    name: str,
    database_path: Path = DATABASE_PATH,
) -> list[dict]:
    """Return every logged completion for a chore, oldest first."""
    initialize_database(database_path)
    with _database_connection(database_path) as connection:
        connection.row_factory = sqlite3.Row
        chore_row = connection.execute(
            "SELECT id FROM chores WHERE name = ? COLLATE NOCASE", (name,)
        ).fetchone()
        if chore_row is None:
            return []

        rows = connection.execute(
            "SELECT done_at, done_by FROM chore_log WHERE chore_id = ? ORDER BY done_at ASC",
            (chore_row["id"],),
        ).fetchall()
        return [dict(row) for row in rows]


def get_chore_completions_by_person(database_path: Path = DATABASE_PATH) -> list[dict]:
    """Return [{"done_by": ..., "entry_count": ...}, ...] across every
    logged chore completion ever recorded, most active first."""
    initialize_database(database_path)
    with _database_connection(database_path) as connection:
        connection.row_factory = sqlite3.Row
        rows = connection.execute(
            """
            SELECT done_by, COUNT(*) AS entry_count
            FROM chore_log
            GROUP BY done_by
            ORDER BY entry_count DESC
            """
        ).fetchall()
        return [dict(row) for row in rows]


def get_chore_completions_between(
    start: datetime,
    end: datetime,
    database_path: Path = DATABASE_PATH,
) -> list[dict]:
    """Return every logged chore completion in [start, end), across every
    chore, joined with the chore's name and ordered chronologically - used
    for the weekly digest's "what got done last week" recap."""
    initialize_database(database_path)
    with _database_connection(database_path) as connection:
        connection.row_factory = sqlite3.Row
        rows = connection.execute(
            """
            SELECT chores.name AS chore_name, chore_log.done_at, chore_log.done_by
            FROM chore_log
            JOIN chores ON chores.id = chore_log.chore_id
            WHERE chore_log.done_at >= ? AND chore_log.done_at < ?
            ORDER BY chore_log.done_at ASC
            """,
            (start.isoformat(), end.isoformat()),
        ).fetchall()
        return [dict(row) for row in rows]


def undo_last_done(
    name: str,
    database_path: Path = DATABASE_PATH,
) -> dict | None:
    """Remove the most recently *logged* completion for a chore (the last
    /done run against it, ranked by insertion order rather than done_at, so
    undo always reverts your last action even if it was itself a backdated
    entry) and recompute the chore's current state from whatever history
    remains. Returns {"chore": <updated chore row>, "removed": {"done_at":
    ..., "done_by": ...}}, or None if the chore doesn't exist or has no
    logged history to undo."""
    initialize_database(database_path)
    with _database_connection(database_path) as connection:
        connection.row_factory = sqlite3.Row
        chore_row = connection.execute(
            "SELECT id FROM chores WHERE name = ? COLLATE NOCASE", (name,)
        ).fetchone()
        if chore_row is None:
            return None

        chore_id = chore_row["id"]
        last_entry = connection.execute(
            "SELECT id, done_at, done_by FROM chore_log WHERE chore_id = ? ORDER BY id DESC LIMIT 1",
            (chore_id,),
        ).fetchone()
        if last_entry is None:
            return None

        connection.execute("DELETE FROM chore_log WHERE id = ?", (last_entry["id"],))
        _recompute_chore_state(connection, chore_id)

        updated_chore = connection.execute(
            "SELECT * FROM chores WHERE id = ?", (chore_id,)
        ).fetchone()
        return {
            "chore": dict(updated_chore),
            "removed": {"done_at": last_entry["done_at"], "done_by": last_entry["done_by"]},
        }


def mark_nudge_sent(
    name: str,
    sent_at: datetime,
    database_path: Path = DATABASE_PATH,
) -> None:
    """Record that a nudge was just posted for a chore, so the nudge
    scheduler doesn't post about it again until it's done or the household
    timer resets."""
    initialize_database(database_path)
    with _database_connection(database_path) as connection:
        connection.execute(
            "UPDATE chores SET nudge_sent_at = ? WHERE name = ? COLLATE NOCASE",
            (sent_at.isoformat(), name),
        )


def get_state(key: str, database_path: Path = DATABASE_PATH) -> str | None:
    """Read a single value from the generic bot_state key/value store, used
    for small pieces of durable state that don't warrant their own table
    (e.g. which message ID the #this-week embed lives at)."""
    initialize_database(database_path)
    with _database_connection(database_path) as connection:
        row = connection.execute(
            "SELECT value FROM bot_state WHERE key = ?", (key,)
        ).fetchone()
        return row[0] if row else None


def set_state(key: str, value: str, database_path: Path = DATABASE_PATH) -> None:
    """Write a single value to the generic bot_state key/value store."""
    initialize_database(database_path)
    with _database_connection(database_path) as connection:
        connection.execute(
            """
            INSERT INTO bot_state (key, value) VALUES (?, ?)
            ON CONFLICT(key) DO UPDATE SET value = excluded.value
            """,
            (key, value),
        )


def record_booked_task(
    message_id: int,
    channel_id: int,
    task_name: str,
    event_id: str,
    calendar_id: str,
    booked_at: datetime,
    booked_by: str,
    database_path: Path = DATABASE_PATH,
) -> None:
    """Remember which calendar event a /task or /week confirmation message
    corresponds to - needed to resolve a later ✅ reaction or an "edit this
    task" context-menu action back to the right Google Calendar event, since
    neither carries that context on its own."""
    initialize_database(database_path)
    with _database_connection(database_path) as connection:
        connection.execute(
            """
            INSERT INTO booked_tasks
                (message_id, channel_id, task_name, event_id, calendar_id, booked_at, booked_by)
            VALUES (?, ?, ?, ?, ?, ?, ?)
            """,
            (message_id, channel_id, task_name, event_id, calendar_id, booked_at.isoformat(), booked_by),
        )


def get_booked_task(message_id: int, database_path: Path = DATABASE_PATH) -> dict | None:
    """Look up a booked task by its Discord confirmation message ID."""
    initialize_database(database_path)
    with _database_connection(database_path) as connection:
        connection.row_factory = sqlite3.Row
        row = connection.execute(
            "SELECT * FROM booked_tasks WHERE message_id = ?", (message_id,)
        ).fetchone()
        return dict(row) if row else None


def mark_task_completed(
    message_id: int,
    completed_at: datetime,
    completed_by: str,
    database_path: Path = DATABASE_PATH,
) -> dict | None:
    """Record a booked task as completed (via ✅ reaction). Returns the
    updated row, or None if there's no booked task for that message, or it's
    already marked completed (so a reaction can't double-fire)."""
    initialize_database(database_path)
    with _database_connection(database_path) as connection:
        connection.row_factory = sqlite3.Row
        cursor = connection.execute(
            """
            UPDATE booked_tasks
            SET completed_at = ?, completed_by = ?
            WHERE message_id = ? AND completed_at IS NULL
            """,
            (completed_at.isoformat(), completed_by, message_id),
        )
        if cursor.rowcount == 0:
            return None
        row = connection.execute(
            "SELECT * FROM booked_tasks WHERE message_id = ?", (message_id,)
        ).fetchone()
        return dict(row)


def get_open_booked_tasks(database_path: Path = DATABASE_PATH) -> list[dict]:
    """Every /task or /week booking that hasn't been marked done (no ✅ yet),
    oldest booking first - the "still to do" list behind the journal widget,
    and what the catch-up sweep re-checks for a ✅ Rosie missed (hence the
    message/channel IDs)."""
    initialize_database(database_path)
    with _database_connection(database_path) as connection:
        connection.row_factory = sqlite3.Row
        rows = connection.execute(
            """
            SELECT message_id, channel_id, task_name, event_id, calendar_id, booked_at, booked_by
            FROM booked_tasks
            WHERE completed_at IS NULL
            ORDER BY booked_at ASC
            """
        ).fetchall()
        return [dict(row) for row in rows]


def delete_booked_task(message_id: int, database_path: Path = DATABASE_PATH) -> None:
    """Forget a booked task - used when its calendar event is undone, so a
    stale message can no longer be marked completed or edited."""
    initialize_database(database_path)
    with _database_connection(database_path) as connection:
        connection.execute("DELETE FROM booked_tasks WHERE message_id = ?", (message_id,))


def delete_open_booked_task(message_id: int, database_path: Path = DATABASE_PATH) -> bool:
    """Forget an UNFINISHED booked task whose Discord message was deleted -
    with the message gone there's nothing left to ✅, so it would sit open
    forever. A completed task is deliberately kept: the weekly digest counts
    it, and tidying up chat shouldn't silently erase a week's completions.
    Returns whether a row was deleted."""
    initialize_database(database_path)
    with _database_connection(database_path) as connection:
        cursor = connection.execute(
            "DELETE FROM booked_tasks WHERE message_id = ? AND completed_at IS NULL", (message_id,)
        )
        return cursor.rowcount > 0


def record_wishlist_item(
    message_id: int,
    channel_id: int,
    title: str,
    url: str,
    image_url: str | None,
    price: str | None,
    added_by: str,
    added_at: datetime,
    database_path: Path = DATABASE_PATH,
) -> None:
    """Remember a wishlist link's posted message so a later ✅ reaction can be
    resolved back to it and marked bought."""
    initialize_database(database_path)
    with _database_connection(database_path) as connection:
        connection.execute(
            """
            INSERT INTO wishlist_items
                (message_id, channel_id, title, url, image_url, price, added_by, added_at)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (message_id, channel_id, title, url, image_url, price, added_by, added_at.isoformat()),
        )


def get_wishlist_item(message_id: int, database_path: Path = DATABASE_PATH) -> dict | None:
    """Look up a wishlist item by its Discord message ID."""
    initialize_database(database_path)
    with _database_connection(database_path) as connection:
        connection.row_factory = sqlite3.Row
        row = connection.execute(
            "SELECT * FROM wishlist_items WHERE message_id = ?", (message_id,)
        ).fetchone()
        return dict(row) if row else None


def mark_wishlist_item_bought(
    message_id: int,
    bought_at: datetime,
    bought_by: str,
    database_path: Path = DATABASE_PATH,
) -> dict | None:
    """Record a wishlist item as bought (via ✅ reaction). Returns the
    updated row, or None if there's no wishlist item for that message, or
    it's already marked bought (so a reaction can't double-fire)."""
    initialize_database(database_path)
    with _database_connection(database_path) as connection:
        connection.row_factory = sqlite3.Row
        cursor = connection.execute(
            """
            UPDATE wishlist_items
            SET bought_at = ?, bought_by = ?
            WHERE message_id = ? AND bought_at IS NULL
            """,
            (bought_at.isoformat(), bought_by, message_id),
        )
        if cursor.rowcount == 0:
            return None
        row = connection.execute(
            "SELECT * FROM wishlist_items WHERE message_id = ?", (message_id,)
        ).fetchone()
        return dict(row)


def get_open_wishlist_items(database_path: Path = DATABASE_PATH) -> list[dict]:
    """Every wishlist item not yet marked bought, oldest first - what
    /wishlist shows."""
    initialize_database(database_path)
    with _database_connection(database_path) as connection:
        connection.row_factory = sqlite3.Row
        rows = connection.execute(
            "SELECT * FROM wishlist_items WHERE bought_at IS NULL ORDER BY added_at ASC"
        ).fetchall()
        return [dict(row) for row in rows]


def add_meal_plan_item(
    week_start: date,
    meal_type: str,
    recipe_title: str,
    added_by: str,
    added_at: datetime,
    database_path: Path = DATABASE_PATH,
) -> None:
    """Add a recipe to this week's breakfast/lunch/dinner list - deliberately
    not tied to a specific day, since meal plans shift around (takeout,
    forgot to defrost something, etc.)."""
    initialize_database(database_path)
    with _database_connection(database_path) as connection:
        connection.execute(
            """
            INSERT INTO meal_plan_items (week_start, meal_type, recipe_title, added_by, added_at)
            VALUES (?, ?, ?, ?, ?)
            """,
            (week_start.isoformat(), meal_type, recipe_title, added_by, added_at.isoformat()),
        )


def get_meal_plan_items(week_start: date, database_path: Path = DATABASE_PATH) -> list[dict]:
    """Every recipe planned for the given week, in the order they were
    added - used to render the #this-week food section."""
    initialize_database(database_path)
    with _database_connection(database_path) as connection:
        connection.row_factory = sqlite3.Row
        rows = connection.execute(
            "SELECT * FROM meal_plan_items WHERE week_start = ? ORDER BY id ASC",
            (week_start.isoformat(),),
        ).fetchall()
        return [dict(row) for row in rows]


def clear_meal_plan(week_start: date, database_path: Path = DATABASE_PATH) -> int:
    """Remove every planned recipe for the given week. Returns how many rows
    were removed, so /meal_plan_clear can report whether there was anything
    to clear."""
    initialize_database(database_path)
    with _database_connection(database_path) as connection:
        cursor = connection.execute(
            "DELETE FROM meal_plan_items WHERE week_start = ?", (week_start.isoformat(),)
        )
        return cursor.rowcount


def create_dinner_vote(
    message_id: int,
    recipes: list[dict],
    created_at: datetime,
    database_path: Path = DATABASE_PATH,
) -> None:
    """Remember a /dinner_vote message's options, so its buttons keep working
    after a restart. recipes: [{title, discord_thread_id}]."""
    options = [{"title": r["title"], "discord_thread_id": r["discord_thread_id"]} for r in recipes]
    initialize_database(database_path)
    with _database_connection(database_path) as connection:
        connection.execute(
            "INSERT INTO dinner_votes (message_id, recipes_json, created_at) VALUES (?, ?, ?)",
            (message_id, json.dumps(options), created_at.isoformat()),
        )


def get_dinner_vote(message_id: int, database_path: Path = DATABASE_PATH) -> dict | None:
    """{recipes, votes: {user id: (display name, option index)}, locked}, or
    None for a message that isn't a saved vote."""
    initialize_database(database_path)
    with _database_connection(database_path) as connection:
        row = connection.execute(
            "SELECT recipes_json, votes_json, locked FROM dinner_votes WHERE message_id = ?",
            (message_id,),
        ).fetchone()
    if row is None:
        return None
    votes = {int(user_id): (name, index) for user_id, (name, index) in json.loads(row[1]).items()}
    return {"recipes": json.loads(row[0]), "votes": votes, "locked": bool(row[2])}


def save_dinner_votes(
    message_id: int,
    votes: dict[int, tuple[str, int]],
    database_path: Path = DATABASE_PATH,
) -> None:
    initialize_database(database_path)
    with _database_connection(database_path) as connection:
        connection.execute(
            "UPDATE dinner_votes SET votes_json = ? WHERE message_id = ?",
            (json.dumps({str(user_id): list(vote) for user_id, vote in votes.items()}), message_id),
        )


def set_dinner_vote_locked(message_id: int, locked: bool, database_path: Path = DATABASE_PATH) -> None:
    initialize_database(database_path)
    with _database_connection(database_path) as connection:
        connection.execute(
            "UPDATE dinner_votes SET locked = ? WHERE message_id = ?", (int(locked), message_id)
        )


def get_completed_tasks_between(
    start: datetime,
    end: datetime,
    database_path: Path = DATABASE_PATH,
) -> list[dict]:
    """Return every /task or /week booking marked completed (via the ✅
    reaction) in [start, end), ordered chronologically - the one-off-task
    counterpart to get_chore_completions_between(), used by the weekly
    digest."""
    initialize_database(database_path)
    with _database_connection(database_path) as connection:
        connection.row_factory = sqlite3.Row
        rows = connection.execute(
            """
            SELECT task_name, completed_at, completed_by
            FROM booked_tasks
            WHERE completed_at IS NOT NULL AND completed_at >= ? AND completed_at < ?
            ORDER BY completed_at ASC
            """,
            (start.isoformat(), end.isoformat()),
        ).fetchall()
        return [dict(row) for row in rows]


# --- Pantry (Grocy) + Trader Joe's catalog ---


def upsert_tj_products(
    rows: list[dict],
    seen_at: datetime,
    database_path: Path = DATABASE_PATH,
) -> dict:
    """Store a full catalog sync. Every row is inserted or refreshed; anything
    not in this sync is marked discontinued (not deleted - seasonal items come
    back). Returns {"added", "price_changed", "discontinued", "returned_skus"},
    where returned_skus are items that had been discontinued and reappeared."""
    initialize_database(database_path)
    seen = seen_at.isoformat()
    added = 0
    price_changed = 0
    returned_skus: list[str] = []

    with _database_connection(database_path) as connection:
        existing = {
            row[0]: (row[1], row[2])
            for row in connection.execute("SELECT sku, price, discontinued_at FROM tj_products")
        }
        for row in rows:
            previous = existing.get(row["sku"])
            if previous is None:
                added += 1
            else:
                previous_price, discontinued_at = previous
                if previous_price is not None and row["price"] is not None and previous_price != row["price"]:
                    price_changed += 1
                if discontinued_at:
                    returned_skus.append(row["sku"])

            connection.execute(
                """
                INSERT INTO tj_products (
                    sku, name, category, subcategory, price, size, image_url,
                    is_new, first_seen, last_seen, discontinued_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, NULL)
                ON CONFLICT(sku) DO UPDATE SET
                    name = excluded.name,
                    category = excluded.category,
                    subcategory = excluded.subcategory,
                    price = excluded.price,
                    size = excluded.size,
                    image_url = excluded.image_url,
                    is_new = excluded.is_new,
                    last_seen = excluded.last_seen,
                    discontinued_at = NULL
                """,
                (
                    row["sku"], row["name"], row.get("category"), row.get("subcategory"),
                    row.get("price"), row.get("size"), row.get("image_url"),
                    1 if row.get("is_new") else 0, seen, seen,
                ),
            )

        cursor = connection.execute(
            "UPDATE tj_products SET discontinued_at = ? WHERE last_seen < ? AND discontinued_at IS NULL",
            (seen, seen),
        )
        discontinued = cursor.rowcount

    return {
        "added": added,
        "price_changed": price_changed,
        "discontinued": discontinued,
        "returned_skus": returned_skus,
    }


def get_tj_catalog(database_path: Path = DATABASE_PATH) -> list[dict]:
    """Every currently-available catalog item, for matching."""
    initialize_database(database_path)
    with _database_connection(database_path) as connection:
        connection.row_factory = sqlite3.Row
        rows = connection.execute(
            "SELECT * FROM tj_products WHERE discontinued_at IS NULL ORDER BY name"
        ).fetchall()
        return [dict(row) for row in rows]


def get_tj_product(sku: str, database_path: Path = DATABASE_PATH) -> dict | None:
    initialize_database(database_path)
    with _database_connection(database_path) as connection:
        connection.row_factory = sqlite3.Row
        row = connection.execute("SELECT * FROM tj_products WHERE sku = ?", (sku,)).fetchone()
        return dict(row) if row else None


def search_tj_products(query: str, limit: int = 25, database_path: Path = DATABASE_PATH) -> list[dict]:
    """Catalog items whose name contains every word of the query, for
    autocomplete when fixing a product's TJ's match."""
    initialize_database(database_path)
    words = [word for word in query.lower().split() if word]
    sql = "SELECT sku, name, price FROM tj_products WHERE discontinued_at IS NULL"
    params: list = []
    for word in words:
        sql += " AND lower(name) LIKE ?"
        params.append(f"%{word}%")
    sql += " ORDER BY length(name) LIMIT ?"
    params.append(limit)
    with _database_connection(database_path) as connection:
        connection.row_factory = sqlite3.Row
        return [dict(row) for row in connection.execute(sql, params).fetchall()]


def get_new_tj_products(limit: int = 10, database_path: Path = DATABASE_PATH) -> list[dict]:
    """Items TJ's currently flags as new, newest-seen first."""
    initialize_database(database_path)
    with _database_connection(database_path) as connection:
        connection.row_factory = sqlite3.Row
        rows = connection.execute(
            """
            SELECT * FROM tj_products
            WHERE is_new = 1 AND discontinued_at IS NULL
            ORDER BY first_seen DESC, name
            LIMIT ?
            """,
            (limit,),
        ).fetchall()
        return [dict(row) for row in rows]


def record_pantry_product(
    grocy_product_id: int,
    name: str,
    tj_sku: str | None,
    database_path: Path = DATABASE_PATH,
) -> None:
    """Remember which TJ's item a Grocy product came from (for price/photo
    refreshes, "back at TJ's" alerts, and recall matching)."""
    initialize_database(database_path)
    with _database_connection(database_path) as connection:
        connection.execute(
            """
            INSERT INTO pantry_products (grocy_product_id, name, tj_sku) VALUES (?, ?, ?)
            ON CONFLICT(grocy_product_id) DO UPDATE SET name = excluded.name, tj_sku = excluded.tj_sku
            """,
            (grocy_product_id, name, tj_sku),
        )


def get_pantry_products(database_path: Path = DATABASE_PATH) -> list[dict]:
    initialize_database(database_path)
    with _database_connection(database_path) as connection:
        connection.row_factory = sqlite3.Row
        rows = connection.execute(
            """
            SELECT p.grocy_product_id, p.name, p.tj_sku, t.name AS tj_name, t.price AS tj_price,
                   t.image_url AS tj_image_url
            FROM pantry_products p
            LEFT JOIN tj_products t ON t.sku = p.tj_sku
            ORDER BY p.name
            """
        ).fetchall()
        return [dict(row) for row in rows]


def get_pantry_aliases(database_path: Path = DATABASE_PATH) -> dict[str, int]:
    """{normalized text: grocy product id} for every confirmed match."""
    initialize_database(database_path)
    with _database_connection(database_path) as connection:
        return {row[0]: row[1] for row in connection.execute("SELECT alias, grocy_product_id FROM pantry_aliases")}


def set_pantry_alias(
    alias: str,
    grocy_product_id: int,
    created_by: str | None = None,
    database_path: Path = DATABASE_PATH,
) -> None:
    """Teach Rosie that this (already-normalized) text means this product.
    A later confirmation for the same text replaces the earlier one."""
    if not alias:
        return
    initialize_database(database_path)
    with _database_connection(database_path) as connection:
        connection.execute(
            """
            INSERT INTO pantry_aliases (alias, grocy_product_id, created_by) VALUES (?, ?, ?)
            ON CONFLICT(alias) DO UPDATE SET
                grocy_product_id = excluded.grocy_product_id,
                created_by = excluded.created_by
            """,
            (alias, grocy_product_id, created_by),
        )


def get_imported_og_keys(database_path: Path = DATABASE_PATH) -> set[tuple[str, str]]:
    """(og_item_id, crossed_off_at) pairs already put away into the pantry."""
    initialize_database(database_path)
    with _database_connection(database_path) as connection:
        return {(row[0], row[1]) for row in connection.execute("SELECT og_item_id, crossed_off_at FROM og_imported_items")}


def record_og_imported(
    items: list[tuple[str, str]],
    list_id: str,
    imported_at: datetime,
    database_path: Path = DATABASE_PATH,
) -> None:
    initialize_database(database_path)
    with _database_connection(database_path) as connection:
        connection.executemany(
            """
            INSERT OR IGNORE INTO og_imported_items (og_item_id, crossed_off_at, list_id, imported_at)
            VALUES (?, ?, ?, ?)
            """,
            [(item_id, crossed_off_at, list_id, imported_at.isoformat()) for item_id, crossed_off_at in items],
        )


def forget_og_imported(og_item_ids: list[str], database_path: Path = DATABASE_PATH) -> None:
    """Drop put-away records for items that are back on the list (un-crossed),
    so the next time they're crossed off they're offered again - needed
    because OurGroceries may reuse an item's ID instead of creating a new one."""
    if not og_item_ids:
        return
    initialize_database(database_path)
    with _database_connection(database_path) as connection:
        connection.executemany(
            "DELETE FROM og_imported_items WHERE og_item_id = ?",
            [(item_id,) for item_id in og_item_ids],
        )


def get_all_recipes(tag: str | None = None, database_path: Path = DATABASE_PATH) -> list[dict]:
    """Every recipe's title, thread ID, and ingredients (optionally only one
    tag's), for scoring against what's in the pantry."""
    initialize_database(database_path)
    with _database_connection(database_path) as connection:
        connection.row_factory = sqlite3.Row
        if tag:
            rows = connection.execute(
                """
                SELECT r.title, r.discord_thread_id, r.ingredients_json
                FROM recipes r
                JOIN recipe_tags rt ON rt.recipe_id = r.id
                WHERE rt.tag = ?
                ORDER BY r.title
                """,
                (tag,),
            ).fetchall()
        else:
            rows = connection.execute(
                "SELECT title, discord_thread_id, ingredients_json FROM recipes ORDER BY title"
            ).fetchall()

        results = []
        for row in rows:
            data = dict(row)
            data["ingredients"] = json.loads(data.pop("ingredients_json"))
            results.append(data)
        return results

def get_recipe_sources(database_path: Path = DATABASE_PATH) -> list[dict]:
    """Each recipe's post ID, title and where it came from (source link and
    name) - what /check_recipes checks for source labels. A recipe with no post is skipped, since
    there's no card to update."""
    initialize_database(database_path)
    with _database_connection(database_path) as connection:
        connection.row_factory = sqlite3.Row
        rows = connection.execute(
            """
            SELECT discord_thread_id, title, source_url, source_name
            FROM recipes
            WHERE discord_thread_id IS NOT NULL
            ORDER BY title
            """
        ).fetchall()
        return [dict(row) for row in rows]


def update_recipe_source(
    discord_thread_id: int,
    source_name: str | None,
    source_url: str,
    database_path: Path = DATABASE_PATH,
) -> bool:
    """Change a recipe's source name and link and nothing else - not the full
    save_recipe(), which also rewrites tags and status. Returns whether a
    recipe was found."""
    initialize_database(database_path)
    with _database_connection(database_path) as connection:
        cursor = connection.execute(
            "UPDATE recipes SET source_name = ?, source_url = ? WHERE discord_thread_id = ?",
            (source_name, source_url, discord_thread_id),
        )
        return cursor.rowcount > 0


def delete_recipe_by_thread(discord_thread_id: int, database_path: Path = DATABASE_PATH) -> bool:
    """Remove a recipe whose forum post no longer exists - its tags and cooking
    log/reviews go with it (ON DELETE CASCADE). Permanent: callers back the
    database up first. Returns whether a recipe was deleted."""
    initialize_database(database_path)
    with _database_connection(database_path) as connection:
        cursor = connection.execute(
            "DELETE FROM recipes WHERE discord_thread_id = ?", (discord_thread_id,)
        )
        return cursor.rowcount > 0


def get_cooking_history(database_path: Path = DATABASE_PATH) -> list[dict]:
    """Every journal entry with its recipe's title and post - the raw material
    for Rosie Wrapped and "haven't had this in a while". Oldest first."""
    initialize_database(database_path)
    with _database_connection(database_path) as connection:
        connection.row_factory = sqlite3.Row
        rows = connection.execute(
            """
            SELECT r.title, r.discord_thread_id, r.human_status, r.created_at AS recipe_created_at,
                   cl.made_at, cl.activity, cl.status, cl.rating, cl.author_name
            FROM cooking_log cl
            JOIN recipes r ON r.id = cl.recipe_id
            ORDER BY cl.made_at ASC
            """
        ).fetchall()
        return [dict(row) for row in rows]


def get_recipe_overview(database_path: Path = DATABASE_PATH) -> list[dict]:
    """Every recipe's title, post, status, when it was saved, and its tags."""
    initialize_database(database_path)
    with _database_connection(database_path) as connection:
        connection.row_factory = sqlite3.Row
        rows = connection.execute(
            """
            SELECT r.id, r.title, r.discord_thread_id, r.human_status, r.created_at,
                   GROUP_CONCAT(t.tag) AS tags
            FROM recipes r
            LEFT JOIN recipe_tags t ON t.recipe_id = r.id
            GROUP BY r.id
            ORDER BY r.created_at ASC
            """
        ).fetchall()
        return [
            {**{key: row[key] for key in row.keys() if key not in ("id", "tags")},
             "tags": row["tags"].split(",") if row["tags"] else []}
            for row in rows
        ]


def get_chore_history(database_path: Path = DATABASE_PATH) -> list[dict]:
    """Every chore completion ever logged, with the chore's name. Oldest first."""
    initialize_database(database_path)
    with _database_connection(database_path) as connection:
        connection.row_factory = sqlite3.Row
        rows = connection.execute(
            """
            SELECT chores.name AS chore_name, chores.threshold_days, chore_log.done_at, chore_log.done_by
            FROM chore_log
            JOIN chores ON chores.id = chore_log.chore_id
            ORDER BY chore_log.done_at ASC
            """
        ).fetchall()
        return [dict(row) for row in rows]


def get_all_completed_tasks(database_path: Path = DATABASE_PATH) -> list[dict]:
    """Every /task or /week booking that was marked done. Oldest first."""
    initialize_database(database_path)
    with _database_connection(database_path) as connection:
        connection.row_factory = sqlite3.Row
        rows = connection.execute(
            """
            SELECT task_name, completed_at, completed_by
            FROM booked_tasks
            WHERE completed_at IS NOT NULL
            ORDER BY completed_at ASC
            """
        ).fetchall()
        return [dict(row) for row in rows]


def merge_pantry_products(remove_id: int, keep_id: int, database_path: Path = DATABASE_PATH) -> None:
    """After Grocy merges one product into another: point everything Rosie
    learned about the removed product at the kept one, and forget the
    removed product (the kept one's TJ's link wins)."""
    initialize_database(database_path)
    with _database_connection(database_path) as connection:
        connection.execute(
            "UPDATE pantry_aliases SET grocy_product_id = ? WHERE grocy_product_id = ?",
            (keep_id, remove_id),
        )
        connection.execute("DELETE FROM pantry_products WHERE grocy_product_id = ?", (remove_id,))