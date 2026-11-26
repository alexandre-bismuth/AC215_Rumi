"""A profile's time zone must be one the tz database knows; FastAPI answers 422 otherwise."""

import pytest
from models import Profile
from pydantic import ValidationError


def test_a_known_time_zone_is_kept_and_utc_is_the_default():
    profile = Profile(interests="retrieval", timezone="America/New_York")
    assert profile.timezone == "America/New_York"
    assert Profile(interests="retrieval").timezone == "UTC"


def test_an_unknown_time_zone_is_refused():
    with pytest.raises(ValidationError, match="unknown time zone"):
        Profile(interests="retrieval", timezone="Mars/Olympus")
