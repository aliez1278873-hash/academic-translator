"""Small synthetic checks for the source denominator; no paper or application needed."""
import re
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from baseline import make_masks, normalize, ranges, selections
from validate_source import expand, index


class SourceTest(unittest.TestCase):
    def test_offsets(self):
        raw = "ﬁne-\ngrain ex-\nample ,"
        text, back, deleted = normalize(raw, {raw.index("-")}, {})
        self.assertEqual(text, "fine-grain example,")
        self.assertEqual(back[:2], [[0, 1], [0, 1]])
        self.assertEqual({i for a,b in back + deleted for i in range(a,b)}, set(range(len(raw))))
        self.assertEqual(len(back), len(text))

    def test_masks(self):
        text = "GPU 1.5 kg, test x [2, 4]."
        spans = selections(text, "a", "B", {"formula": {"a": ["x"]}, "notes_anchor": {}})
        self.assertEqual([text[a:b] for a,b,_ in spans], ["x", "[2, 4]"])
        main, language, _ = make_masks(text, spans, re.compile(r"\bGPU\b"))
        for mask, expected in [(main, "GPU1.5kg,test."), (language, "kgtest")]:
            self.assertEqual("".join(c for c,v in zip(text,mask) if v), expected)
            self.assertEqual(expand(ranges(mask)), {i for i,v in enumerate(mask) if v})

    def test_bad_anchors(self):
        for token in ["missing", "[2]"]:
            with self.assertRaises(ValueError):
                selections("a [2]", "a", "B", {"formula":{"a":[token]}, "notes_anchor":{}})

    def test_unique(self):
        with self.assertRaises(ValueError):
            index([{"id":"a"}, {"id":"a"}])
        with self.assertRaises(ValueError):
            expand([[1,3],[2,4]])


if __name__ == "__main__":
    unittest.main()
