"""Serializers of the popular lists."""

from rest_framework import serializers


class PopularSearchSerializer(serializers.Serializer):
    """A popular search: the keyword and how many times it was searched."""

    keyword = serializers.CharField(read_only=True)
    count = serializers.IntegerField(read_only=True)
