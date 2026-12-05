import numpy as np
import pytest
from face_research.core import Policy, Tracker, identify, unit


def test_open_set_rejection_and_distinct_identity_ambiguity():
    policy = Policy()
    assert identify([1,0], {}, policy)["status"] == "empty_gallery"
    assert identify([0,1], {"P001":[1,0]}, policy)["status"] == "unknown"
    assert identify([1,0], {"P001":[1,0]}, policy)["participant"] == "P001"
    decision = identify([1,0], {"P001":[1,0], "P002":[.99,.01]}, policy)
    assert decision["status"] == "ambiguous" and decision["participant"] is None


@pytest.mark.parametrize("vector", [[0,0], [float('nan'),1], [float('inf'),0], []])
def test_invalid_vectors_fail_closed(vector):
    with pytest.raises(ValueError): unit(vector)


def obs(vector, box=None):
    return {"box": box or [10,10,100,100], "embedding": vector, "quality": {"reasons": []}}


def test_track_evidence_is_bounded_and_expires():
    tracker = Tracker()
    for i in range(30):
        track = tracker.update([obs([1,0])], i*.1)[0][1]
    assert len(track.vectors) == 12
    old_id = track.id
    new = tracker.update([obs([1,0])], 10)[0][1]
    assert new.id != old_id and new.good_count == 1


def test_geometry_collision_does_not_pool_incompatible_identity():
    tracker = Tracker()
    first = tracker.update([obs([1,0])], 0)[0][1]
    second = tracker.update([obs([0,1])], .3)[0][1]
    assert first.id != second.id
    np.testing.assert_allclose(second.template(), [0,1])


def test_multiple_faces_do_not_share_track_in_one_frame():
    tracker = Tracker()
    tracker.update([obs([1,0])], 0)
    tracks = tracker.update([obs([1,0]),obs([1,0])], .3)
    assert len({track.id for _,track in tracks}) == 2

