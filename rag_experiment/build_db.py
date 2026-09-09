#libaires

import sqlite3
from pathlib import Path

import pandas as pd

# other files
from dataset import download_dataset, merge_datasets, parse_names, get_director
from build_rag import MAX_MOVIES

DB_PATH = Path(__file__).parent / "movies.db"
TOP_CAST = 10

SCHEMA = """
DROP TABLE IF EXISTS movies;
DROP TABLE IF EXISTS genres;
DROP TABLE IF EXISTS people;
DROP TABLE IF EXISTS keywords;

CREATE TABLE movies (
    movie_id     INTEGER PRIMARY KEY,
    title        TEXT NOT NULL,
    overview     TEXT,
    release_date TEXT,
    release_year INTEGER,
    runtime      REAL,
    vote_average REAL,
    vote_count   INTEGER,
    avg_rating   REAL,
    rating_count INTEGER,
    director     TEXT
);

CREATE TABLE genres   (movie_id INTEGER, name TEXT);
CREATE TABLE people   (movie_id INTEGER, name TEXT);
CREATE TABLE keywords (movie_id INTEGER, name TEXT);

CREATE INDEX ix_genres_name ON genres(name);
CREATE INDEX ix_people_name ON people(name);
CREATE INDEX ix_movies_year ON movies(release_year);
"""


def select_movies(df):
    # the same rows that build_rag puts into the vector database, so the two
    # databases hold the same movies. the sources have duplicated ids, and they
    # are dropped here so movie_id can be a primary key
    movies = df.dropna(subset=["title", "overview"]).head(MAX_MOVIES)
    return movies.drop_duplicates(subset="id")


def movie_table(movies):
    table = pd.DataFrame()
    table["movie_id"] = movies["id"].astype(int)
    table["title"] = movies["title"]
    table["overview"] = movies["overview"]
    table["release_date"] = movies["release_date"]
    table["release_year"] = pd.to_datetime(movies["release_date"], errors="coerce").dt.year.astype("Int64")
    table["runtime"] = movies["runtime"]
    table["vote_average"] = movies["vote_average"]
    table["vote_count"] = movies["vote_count"]
    table["avg_rating"] = movies["avg_rating"]
    table["rating_count"] = movies["rating_count"]
    table["director"] = [get_director(crew) for crew in movies["crew"]]

    return table


def name_table(movies, column, top_n=None):
    # genres, cast and keywords are all stored as json like strings in one cell,
    # so they are unpacked into one row per name
    rows = []
    for movie_id, value in zip(movies["id"].astype(int), movies[column]):
        for name in parse_names(value, top_n=top_n):
            rows.append((movie_id, name))

    return pd.DataFrame(rows, columns=["movie_id", "name"])


if __name__ == "__main__":

    print("building the metadata database")

    metadata_df, credits_df, keywords_df, links_df, ratings_df = download_dataset()
    df = merge_datasets(metadata_df, credits_df, keywords_df, links_df, ratings_df)

    movies = select_movies(df)
    print("movies selected:", len(movies))

    con = sqlite3.connect(DB_PATH)
    con.executescript(SCHEMA)

    movie_table(movies).to_sql("movies", con, if_exists="append", index=False)
    name_table(movies, "genres").to_sql("genres", con, if_exists="append", index=False)
    name_table(movies, "cast", top_n=TOP_CAST).to_sql("people", con, if_exists="append", index=False)
    name_table(movies, "keywords").to_sql("keywords", con, if_exists="append", index=False)

    con.commit()

    for table in ["movies", "genres", "people", "keywords"]:
        count = con.execute("SELECT COUNT(*) FROM " + table).fetchone()[0]
        print(table, "rows:", count)

    con.close()

    print("done, wrote", DB_PATH)
