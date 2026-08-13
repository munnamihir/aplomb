"""Adapter for av-guard's RSS implementation.

An example of what a customer writes: roughly forty lines mapping their own
function signatures onto the three questions the suite asks. Nothing about the
implementation is exposed beyond the three numbers it returns.

av-guard is used here because it has two KNOWN defects, found by differential
testing against Intel's ad-rss-lib. If the suite cannot find them, the suite
does not work.
"""
import sys
from pathlib import Path

# av-guard must sit beside this repository. It is an OPTIONAL dependency used
# only by this example adapter and by the acceptance test that checks the suite
# rediscovers av-guard's two known defects. The suite itself has no
# dependencies at all.
_AVGUARD = Path(__file__).resolve().parents[2] / "av-guard"
if not (_AVGUARD / "guard").is_dir():
    raise ImportError(
        "av-guard not found at " + str(_AVGUARD) + ".\n"
        "This example adapter needs it as a sibling directory:\n"
        "    git clone https://github.com/munnamihir/av-guard.git\n"
        "The conformance suite itself does not require it.")
sys.path.insert(0, str(_AVGUARD))

from guard.params import RSSParams        # noqa: E402
from guard import rss                     # noqa: E402


def _params(d):
    """Map the suite's RSS-paper names onto av-guard's own names."""
    return RSSParams(
        rho=d["response_time"],
        a_max_accel_long=d["max_accel_long"],
        b_min_brake_long=d["min_brake_long"],
        b_max_brake_long=d["max_brake_long"],
        a_max_accel_lat=d["max_accel_lat"],
        b_min_brake_lat=d["min_brake_lat"],
        mu=d["lateral_fluctuation"],
    )


def same_direction(a, b, p):
    return rss.safe_distance_same_direction(v_rear=a, v_front=b, p=_params(p))


def opposite_direction(a, b, p):
    return rss.safe_distance_opposite_direction(v_ego=a, v_other=b, p=_params(p))


def lateral(a, b, p):
    # av-guard's lateral sign convention is opposite to the reference; the
    # adapter is the right place to absorb that, not the suite.
    return rss.safe_distance_lateral(v_left=-a, v_right=-b, p=_params(p))
