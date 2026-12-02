"""Counting rules shared by the repositories of several apps."""

from django.db.models import Count


def count_people(user_path: str) -> Count:
    """Count the different people behind the records, by the path to their user ("user", "visits__user").

    One person repeating a search or a visit counts once; a deleted user leaves user NULL and counts nobody.
    Popular searches and views_count both count by it.
    """
    return Count(user_path, distinct=True)
