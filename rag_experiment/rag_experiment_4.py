#libaires

import sqlite3
import sys
from ollama import chat

# other files
from build_rag import load_model, open_vector_database
from build_db import DB_PATH
from data_helpers import search_no_vector
from rag_helper import search
from models.generation import generate_llm_answer as ask_llm, start_llm
from models.generation import generate_llm_answer as generate_llm_answer, start_llm


NUM_CTX = 32768
MAX_STEPS = 6
SEARCH_RESULTS = 5
PREVIEW_CHARS = 200
MIN_VOTES = 50

GENRES = [
    "Action", "Adventure", "Animation", "Comedy", "Crime", "Documentary",
    "Drama", "Family", "Fantasy", "Foreign", "History", "Horror", "Music",
    "Mystery", "Romance", "Science Fiction", "TV Movie", "Thriller", "War",
    "Western",
]

# the tools are described as json, the same way an api is described.
# search goes to the vector database, the three others go to movies.db
SEARCH_TOOL = {
    "type": "function",
    "function": {
        "name": "search_movies",
        "description": "Search by plot, theme or mood and get short previews back. Use this for descriptions, not for names or years.",
        "parameters": {
            "type": "object",
            "properties": {
                "query": {
                    "type": "string",
                    "description": "Short keyword query, for example 'dalmatian dog movie'",
                },
            },
            "required": ["query"],
        },
    },
}

PERSON_TOOL = {
    "type": "function",
    "function": {
        "name": "find_by_person",
        "description": "Find the movies an actor or director worked on. Use this whenever the question mentions a person by name.",
        "parameters": {
            "type": "object",
            "properties": {
                "name": {
                    "type": "string",
                    "description": "Name of an actor or director, for example 'Leonardo DiCaprio'",
                },
            },
            "required": ["name"],
        },
    },
}

FILTER_TOOL = {
    "type": "function",
    "function": {
        "name": "filter_movies",
        "description": "List movies by genre, year and rating. Use this when the question asks for a kind of movie or a time period.",
        "parameters": {
            "type": "object",
            "properties": {
                "genre": {
                    "type": "string",
                    "description": "One genre",
                    "enum": GENRES,
                },
                "year_from": {"type": "integer", "description": "Earliest release year"},
                "year_to": {"type": "integer", "description": "Latest release year"},
                "min_rating": {"type": "number", "description": "Lowest average rating, from 0 to 10"},
            },
        },
    },
}

DETAILS_TOOL = {
    "type": "function",
    "function": {
        "name": "get_movie_details",
        "description": "Get the full record for one movie title, with overview, genres, cast, director and release date.",
        "parameters": {
            "type": "object",
            "properties": {
                "title": {
                    "type": "string",
                    "description": "The exact title of the movie, for example 'Toy Story'",
                },
            },
            "required": ["title"],
        },
    },
}

TOOLS = [SEARCH_TOOL, PERSON_TOOL, FILTER_TOOL, DETAILS_TOOL]


def movie_agent_prompt():
    return (
        "You are a movie assistant with access to a movie database.\n"
        "Work in steps. Pick the tool that fits the question, look at what comes back, "
        "and try another tool or other keywords if it does not answer the question.\n"
        "Names of people go to find_by_person, genres and years go to filter_movies, "
        "and descriptions of the plot go to search_movies.\n"
        "You have at most " + str(MAX_STEPS) + " tool calls.\n"
        "Only describe movies that came back from a tool. Do not invent movies.\n"
        "When you know the answer, reply in plain text without calling a tool."
    )


def as_int(value):
    try:
        return int(value)
    except (TypeError, ValueError):
        return None


def rows_as_text(rows):
    if not rows:
        return "nothing found"

    text = ""
    for row in rows:
        text = text + "- " + " | ".join(str(field) for field in row) + "\n"

    return text


def run_search(arguments, model, vector_db, state):
    query = arguments.get("query", "")

    # a small model tends to repeat itself, so push it towards new keywords
    if query.lower() in state["queries"]:
        return "you already searched for that, try different keywords"

    state["queries"].append(query.lower())

    # vector_db is None when the agent runs on the no vector baseline
    if vector_db is None:
        documents = [row["document"] for row in search_no_vector(query, top_k=SEARCH_RESULTS)]
    else:
        documents = search(vector_db, model, query, n_results=SEARCH_RESULTS)

    previews = ""
    for text in documents:
        state["retrieved"].append(text)
        previews = previews + "- " + text[:PREVIEW_CHARS] + "\n"

    return previews


def run_find_by_person(arguments, con):
    name = arguments.get("name", "")
    if name == "":
        return "give a name to look up"

    rows = con.execute(
        "SELECT DISTINCT m.title, m.release_year "
        "FROM movies m LEFT JOIN people p ON p.movie_id = m.movie_id "
        "WHERE p.name LIKE ? OR m.director LIKE ? "
        "ORDER BY m.vote_count DESC LIMIT 10",
        ("%" + name + "%", "%" + name + "%"),
    ).fetchall()

    return rows_as_text(rows)


def run_filter(arguments, con):
    where = ["m.vote_count >= ?"]
    params = [MIN_VOTES]

    genre = arguments.get("genre")
    if genre:
        where.append("g.name = ?")
        params.append(genre)

    year_from = as_int(arguments.get("year_from"))
    if year_from:
        where.append("m.release_year >= ?")
        params.append(year_from)

    year_to = as_int(arguments.get("year_to"))
    if year_to:
        where.append("m.release_year <= ?")
        params.append(year_to)

    min_rating = arguments.get("min_rating")
    if min_rating:
        where.append("m.vote_average >= ?")
        params.append(min_rating)

    rows = con.execute(
        "SELECT DISTINCT m.title, m.release_year, m.vote_average "
        "FROM movies m LEFT JOIN genres g ON g.movie_id = m.movie_id "
        "WHERE " + " AND ".join(where) + " "
        "ORDER BY m.vote_average DESC LIMIT 15",
        params,
    ).fetchall()

    return rows_as_text(rows)


def run_details(arguments, con):
    title = arguments.get("title", "")
    if title == "":
        return "give a title to look up"

    movie = con.execute(
        "SELECT movie_id, title, overview, release_date, director, vote_average "
        "FROM movies WHERE title = ? OR title LIKE ? "
        "ORDER BY vote_count DESC LIMIT 1",
        (title, "%" + title + "%"),
    ).fetchone()

    if movie is None:
        return "no movie with that title in the database"

    movie_id = movie[0]
    genres = con.execute("SELECT name FROM genres WHERE movie_id = ?", (movie_id,)).fetchall()
    people = con.execute("SELECT name FROM people WHERE movie_id = ? LIMIT 5", (movie_id,)).fetchall()

    parts = [
        str(movie[1]) + ".",
        str(movie[2]),
        "Genres: " + ", ".join(row[0] for row in genres) + ".",
        "Cast: " + ", ".join(row[0] for row in people) + ".",
        "Director: " + str(movie[4]) + ".",
        "Release date: " + str(movie[3]) + ".",
        "Average rating: " + str(movie[5]) + "/10.",
    ]

    return " ".join(parts)


def run_tool(call, model, vector_db, con, state):
    name = call.function.name
    arguments = call.function.arguments

    if name == "search_movies":
        return run_search(arguments, model, vector_db, state)

    if name == "find_by_person":
        output = run_find_by_person(arguments, con)
    elif name == "filter_movies":
        output = run_filter(arguments, con)
    elif name == "get_movie_details":
        output = run_details(arguments, con)
    else:
        return "unknown function"

    # everything the agent got to see is kept so metrics.py can score the run
    state["retrieved"].append(output)

    return output


def stream_chat(messages, tools=None):
    # the answer is printed while it arrives, and the tool calls are collected
    # so the assistant turn can be put back into the history afterwards
    stream = chat(
        model=MODEL,
        messages=messages,
        tools=tools,
        stream=True,
        options={"num_predict": MAX_TOKENS, "num_ctx": NUM_CTX, "temperature": 0},
    )

    content = ""
    tool_calls = []
    answer_started = False

    for part in stream:
        message = part["message"]

        if message.content:
            if not answer_started:
                print("\n[ANSWER]")
                answer_started = True
            print(message.content, end="", flush=True)
            content = content + message.content

        if message.tool_calls:
            tool_calls.extend(message.tool_calls)

    if answer_started:
        print()

    return content, tool_calls


def run_agent(user_query, model, vector_db, con):
    messages = [
        {"role": "system", "content": movie_agent_prompt()},
        {"role": "user", "content": user_query},
    ]

    state = {"queries": [], "trace": [], "retrieved": []}

    for step in range(MAX_STEPS):
        content, tool_calls = stream_chat(messages, TOOLS)
        messages.append({"role": "assistant", "content": content, "tool_calls": tool_calls})

        # no tool call means the model is done looking and this is the answer
        if not tool_calls:
            return content, state

        for call in tool_calls:
            print("[DEBUG]step", step + 1, call.function.name, call.function.arguments)
            state["trace"].append(call.function.name + " " + str(call.function.arguments))

            messages.append({
                "role": "tool",
                "tool_name": call.function.name,
                "content": run_tool(call, model, vector_db, con, state),
            })

    # the budget ran out, so ask for the best answer it can give with what it found
    messages.append({
        "role": "user",
        "content": "You are out of tool calls. Answer now with the movies you have found.",
    })

    content, tool_calls = stream_chat(messages)

    return content, state


if __name__ == "__main__":

    # "python rag_experiment_4.py novector" runs the same agent on the keyword
    # search from data_helpers instead of the vector database
    use_vector = "novector" not in sys.argv

    print("experiment 4 now running, retrieval:", "vector" if use_vector else "no vector")

    if not DB_PATH.exists():
        print("movies.db not found, run build_db.py first")
        raise SystemExit

    # both databases are already built, so the dataset is not loaded here
    vector_db = None
    if use_vector:
        vector_db = open_vector_database()
        if vector_db.count() == 0:
            print("the vector database is empty, run rag_experiment_1.py first")
            raise SystemExit

        print("vector database holds", vector_db.count(), "chunks")

    start_llm()

    # the embedding model is only needed when searching the vector database
    model = load_model() if use_vector else None
    con = sqlite3.connect(DB_PATH)

    while True:
        user_query = input("\nsearch (empty to stop): ")
        if user_query == "":
            break

        # the answer is printed by stream_chat while the model writes it
        answer, state = run_agent(user_query, model, vector_db, con)

        print("\n[STEPS]", len(state["trace"]))
        for line in state["trace"]:
            print(" -", line)

    con.close()
