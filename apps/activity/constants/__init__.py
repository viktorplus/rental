"""Rule numbers of the activity app: recorded searches and visits, the size of the popular lists."""

# The longest search that is recorded: the length of SearchRecord.keyword, a longer one is cut.
KEYWORD_MAX_LENGTH = 255
# A person opening the same listing again within this time is not recorded again.
VISIT_INTERVAL_HOURS = 24
# How many searches and listings the popular lists show.
POPULAR_LIMIT = 10
