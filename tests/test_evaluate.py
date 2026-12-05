import pytest
from face_research.evaluate import evaluate


def row(passage,participant,enrolled,true,predicted,outcome):
    return dict(zip(['passage_id','participant_id','enrolled','true_id','predicted_id','outcome'],
                    [passage,participant,enrolled,true,predicted,outcome]))


def test_passage_denominator_keeps_failed_detection_and_unknowns():
    rows=[row('1','A','1','P001','P001','candidate'),row('2','A','1','P001','','failure'),
          row('3','B','1','P002','P001','candidate'),row('4','C','0','','P001','candidate'),
          row('5','D','0','','','unknown')]
    result=evaluate(rows,resamples=100)
    assert result['tpir']==pytest.approx(1/3)
    assert result['fpir']==.5
    assert result['enrolled_wrong_identity_rate']==pytest.approx(1/3)
    assert result['participant_count']==4


def test_repeated_frame_rows_cannot_share_passage_id():
    item=row('1','A','1','P001','P001','candidate')
    with pytest.raises(ValueError,match='unique'): evaluate([item,item],resamples=10)
