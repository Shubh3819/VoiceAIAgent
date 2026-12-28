
import os

import psycopg
from dotenv import load_dotenv
from pymongo import MongoClient

load_dotenv()


def check_postgresql():
    print("\n--- Checking PostgreSQL ---")

    try:
        with psycopg.connect(
            host=os.getenv("POSTGRES_HOST"),
            port=os.getenv("POSTGRES_PORT"),
            dbname=os.getenv("POSTGRES_DB"),
            user=os.getenv("POSTGRES_USER"),
            password=os.getenv("POSTGRES_PASSWORD"),
            connect_timeout=5,
        ) as connection:

            with connection.cursor() as cursor:
                cursor.execute(
                    "SELECT current_database(), current_user;"
                )
                database, user = cursor.fetchone()

                print("PostgreSQL connected successfully!")
                print(f"Database: {database}")
                print(f"User: {user}")

    except Exception as error:
        print(f"PostgreSQL connection failed: {error}")


def check_mongodb():
    print("\n--- Checking MongoDB ---")

    client = None

    try:
        client = MongoClient(
            os.getenv("MONGODB_URI"),
            serverSelectionTimeoutMS=5000,
        )

        client.admin.command("ping")

        database_name = os.getenv("MONGODB_DATABASE")
        database = client[database_name]

        print("MongoDB connected successfully!")
        print(f"Database: {database_name}")
        print(f"Collections: {database.list_collection_names()}")

    except Exception as error:
        print(f"MongoDB connection failed: {error}")

    finally:
        if client:
            client.close()


if __name__ == "__main__":
    check_postgresql()
    check_mongodb()
