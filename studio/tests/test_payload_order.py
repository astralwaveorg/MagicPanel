import pytest
from studio.payload_order import arrange

@pytest.mark.parametrize("original,expected",[
    ("# title\r\npayload:\r\n  - '重复' # first\r\n  # section\r\n  - other\r\n  - 重复 # last",
     "# title\r\npayload:\r\n  - 重复 # last\r\n  # section\r\n  - '重复' # first\r\n  - other"),
    ('payload: ["beta", alpha, x] # inline\n','payload: [x, "beta", alpha] # inline\n'),
])
def test_move_original_tokens_preserves_comments_quotes_and_duplicates(original,expected):
    view=arrange({"content":original})
    p={"order":["2","0","1"],"stamp":view["stamp"]}
    assert arrange({"content":original,**p})["content"]==expected
    with pytest.raises(ValueError,match="正文已变化"):arrange({"content":original+"\n",**p})
    with pytest.raises(ValueError,match="保留所有规则"):arrange({"content":original,**p,"order":["0","0","1"]})
